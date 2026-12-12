"""Offline task-grant admission contract; NOT a live ingress or host executor.

A separately pinned approver key signs one grant for multiple jobs. A trusted
ingress must independently authenticate each request and bind its digest and
operation to the actual manifest. The grant store is for a trusted local
controller only; never expose its DB or revoke method to a caller.
"""
import hashlib
import sqlite3
import uuid
from contextlib import closing

from protocol import (canonical, parse, exact, integer, require, uuid4_text,
                      digest, cms_verify, validate_job)
import host_records

MAX_GRANT_SECONDS = 86400
MAX_JOBS = 64
MAX_HOST_QUEUED = 64
OWNER_ID = 123868412
# Explicit operation namespace; no wildcard, shell or executable path on host.
# Independent, installation-local policy further intersects every grant.
SANDBOX = frozenset({"sandbox.bash", "sandbox.python", "artifact.inspect"})
HOST = frozenset({"host.info", "host.service.status", "host.service.restart"}) | host_records.OPS


def scope_item(target, item):
    exact(item, "operation resource")
    op, resource = item["operation"], item["resource"]
    require(type(op) is str and type(resource) is str, "invalid scope")
    if target == "prp-staging":
        require(op in SANDBOX and resource == "sandbox", "wrong sandbox scope")
    elif target == "prp-host":
        require(op in HOST, "unsupported host operation")
        if op == "host.info":
            require(resource == "self", "wrong host resource")
        elif op in host_records.OPS:
            require(resource == host_records.RESOURCE, "wrong record resource")
        else:
            # Service names are exact opaque identifiers, not argv or globs.
            import re
            require(re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,119}\.service", resource)
                    is not None, "invalid service name")
    else:
        require(False, "unknown target")
    return (target, op, resource)


def validate_grant(grant, now):
    exact(grant, "version grantId taskId issuer target issuedAt expiresAt maxJobs scope")
    require(type(grant["version"]) is int and grant["version"] == 1, "wrong grant version")
    uuid4_text(grant["grantId"])
    uuid4_text(grant["taskId"])
    require(type(grant["issuer"]) is int and grant["issuer"] == OWNER_ID, "wrong issuer")
    integer(grant["issuedAt"], now - MAX_GRANT_SECONDS, now)
    integer(grant["expiresAt"], now + 1, grant["issuedAt"] + MAX_GRANT_SECONDS)
    integer(grant["maxJobs"], 1, MAX_JOBS)
    scope = grant["scope"]
    require(type(scope) is list and 1 <= len(scope) <= 16, "invalid scope size")
    entries = [scope_item(grant["target"], item) for item in scope]
    require(len(set(entries)) == len(entries), "duplicate scope")
    require(len(canonical(grant)) <= 8192, "oversized grant")
    return frozenset(entries)


def open_grant(signed, pinned_approver, now):
    # The trusted caller provisions a distinct approver pin out of band.
    # Do not use a certificate supplied by a job or the host receipt signer.
    raw = cms_verify(signed, pinned_approver)
    grant = parse(raw, limit=8192)
    require(canonical(grant) == raw, "noncanonical grant")
    validate_grant(grant, now)
    return grant


def validate_binding(binding, grant, now, policy):
    exact(binding, "grantId taskId target jobId nonce manifestSha256 operation resource")
    scope = validate_grant(grant, now)
    uuid4_text(binding["jobId"])
    digest(binding["manifestSha256"])
    import re
    require(type(binding["nonce"]) is str and
            re.fullmatch(r"[0-9a-f]{32}", binding["nonce"]) is not None, "invalid nonce")
    for key in ("grantId", "taskId", "target"):
        require(binding[key] == grant[key], "grant binding mismatch")
    entry = scope_item(binding["target"], {k: binding[k] for k in ("operation", "resource")})
    require(entry in scope and entry in policy, "out of scope or denied by local policy")


def validate_bound_job(binding, job, now):
    """Bind approval to actual canonical job bytes, not an asserted digest."""
    if binding["target"] == "prp-staging":
        validate_job(job, now)
        manifest = job["manifest"]
        require(binding["resource"] == "sandbox", "sandbox resource mismatch")
    else:
        exact(job, "version jobId nonce issuedAt expiresAt manifest manifestSha256")
        require(type(job["version"]) is int and job["version"] == 1, "wrong host job version")
        integer(job["issuedAt"], now - 300, now + 15)
        integer(job["expiresAt"], now + 1, job["issuedAt"] + 300)
        manifest = job["manifest"]
        if binding["operation"] in host_records.OPS:
            host_records.validate_manifest(manifest)
        else:
            exact(manifest, "target operation resource timeoutSeconds")
        integer(manifest["timeoutSeconds"], 1, 120)
        require(manifest["resource"] == binding["resource"], "host resource mismatch")
        scope_item(manifest["target"], {k: manifest[k] for k in ("operation", "resource")})
    require(all(job[k] == binding[k] for k in ("jobId", "nonce", "manifestSha256")),
            "job binding mismatch")
    require(manifest["target"] == binding["target"] and
            manifest["operation"] == binding["operation"], "manifest scope mismatch")
    require(hashlib.sha256(canonical(manifest)).hexdigest() == binding["manifestSha256"],
            "actual manifest digest mismatch")


class GrantStore:
    """Durable reservation/revocation; no retries or credit refund on failure.

    The DB must be installed in a trusted private directory. No caller may
    supply its path, approval pin or local policy. No network or subprocess
    other than the existing CMS verifier. A reservation is not execution.
    """

    def __init__(self, path):
        self.path = path
        with closing(sqlite3.connect(self.path, timeout=5)) as con, con:
            con.execute("CREATE TABLE IF NOT EXISTS grants (id TEXT PRIMARY KEY, digest TEXT NOT NULL)")
            con.execute("CREATE TABLE IF NOT EXISTS revoked (id TEXT PRIMARY KEY)")
            con.execute("""CREATE TABLE IF NOT EXISTS reservations (
                job_id TEXT PRIMARY KEY, nonce TEXT UNIQUE NOT NULL,
                grant_id TEXT NOT NULL, manifest_digest TEXT NOT NULL)""")
            con.execute("""CREATE TABLE IF NOT EXISTS admitted_jobs (
                id TEXT PRIMARY KEY, binding BLOB NOT NULL, job BLOB NOT NULL,
                grant BLOB NOT NULL, state TEXT NOT NULL, claim TEXT,
                result BLOB, updated INTEGER NOT NULL)""")
            con.execute("""CREATE TABLE IF NOT EXISTS lifecycle_events (
                seq INTEGER PRIMARY KEY AUTOINCREMENT, job_id TEXT NOT NULL,
                state TEXT NOT NULL, recorded INTEGER NOT NULL)""")

    def revoke(self, grant_id, clock=None):
        uuid4_text(grant_id)
        with closing(sqlite3.connect(self.path, timeout=5)) as con, con:
            con.execute("BEGIN IMMEDIATE")
            con.execute("INSERT OR IGNORE INTO revoked VALUES (?)", (grant_id,))
            # Only trusted local code may revoke. Do not falsely declare an
            # executing job cancelled before its process has actually stopped.
            import time
            now = int((clock or time.time)())
            rows = con.execute("""SELECT j.id,j.state FROM admitted_jobs j
                JOIN reservations r ON r.job_id=j.id WHERE r.grant_id=?
                AND j.state IN ('QUEUED','RUNNING')""", (grant_id,)).fetchall()
            for jid, state in rows:
                self._transition(con, jid,
                                 "CANCELLED" if state == "QUEUED" else "CANCEL_REQUESTED",
                                 now)

    def reserve(self, signed, pinned_approver, binding, policy, clock):
        """Legacy admission-only record; not dispatchable without actual job."""
        return self._reserve(signed, pinned_approver, binding, policy, clock, None)

    def reserve_job(self, signed, pinned_approver, binding, job, policy, clock):
        """Trusted ingress supplies an independently authenticated complete job."""
        require(type(job) is dict, "actual job required")
        return self._reserve(signed, pinned_approver, binding, policy, clock, job)

    @staticmethod
    def _transition(con, jid, state, now):
        con.execute("UPDATE admitted_jobs SET state=?,updated=? WHERE id=?", (state, now, jid))
        con.execute("INSERT INTO lifecycle_events(job_id,state,recorded) VALUES (?,?,?)",
                    (jid, state, now))

    def _reserve(self, signed, pinned_approver, binding, policy, clock, job):
        # Verify cryptographic approval before the transaction, then recheck
        # expiry after obtaining the write lock. Clock is trusted local time.
        grant = open_grant(signed, pinned_approver, int(clock()))
        fingerprint = hashlib.sha256(canonical(grant)).hexdigest()
        gid = grant["grantId"]
        with closing(sqlite3.connect(self.path, timeout=5)) as con, con:
            con.execute("BEGIN IMMEDIATE")
            now = int(clock())
            validate_binding(binding, grant, now, policy)
            if job is not None:
                validate_bound_job(binding, job, now)
                if binding["target"] == "prp-host":
                    # Dedicated host store: bound all queued jobs across
                    # grants in the same write transaction as admission.
                    queued = con.execute("""SELECT count(*) FROM admitted_jobs
                        WHERE state='QUEUED'""").fetchone()[0]
                    require(queued < MAX_HOST_QUEUED, "host queue capacity exhausted")
            require(con.execute("SELECT 1 FROM revoked WHERE id=?", (gid,)).fetchone()
                    is None, "grant revoked")
            con.execute("INSERT OR IGNORE INTO grants VALUES (?,?)", (gid, fingerprint))
            require(con.execute("SELECT digest FROM grants WHERE id=?", (gid,)).fetchone()[0]
                    == fingerprint, "grant identity changed")
            count = con.execute("SELECT count(*) FROM reservations WHERE grant_id=?",
                                (gid,)).fetchone()[0]
            require(count < grant["maxJobs"], "grant quota exhausted")
            # UNIQUE on job and nonce is atomic with the quota. No resubmission.
            try:
                con.execute("INSERT INTO reservations VALUES (?,?,?,?)",
                            (binding["jobId"], binding["nonce"], gid, binding["manifestSha256"]))
            except sqlite3.IntegrityError:
                require(False, "duplicate job or nonce")
            if job is not None:
                con.execute("INSERT INTO admitted_jobs VALUES (?,?,?,?,?,?,?,?)",
                            (binding["jobId"], canonical(binding), canonical(job),
                             canonical(grant), "QUEUED", None, None, now))
                con.execute("INSERT INTO lifecycle_events(job_id,state,recorded) VALUES (?,?,?)",
                            (binding["jobId"], "QUEUED", now))
        return binding["jobId"]

    @staticmethod
    def _record(con, jid):
        uuid4_text(jid)
        row = con.execute("""SELECT binding,job,grant,state,claim,result,updated
                             FROM admitted_jobs WHERE id=?""", (jid,)).fetchone()
        require(row is not None, "unknown admitted job")
        return row

    def claim(self, jid, policy, clock, *, expected_target=None):
        """Atomically recheck current scope, expiry and revocation at claim.
        Only trusted controller invokes this; a claim does not launch a process.
        A lost claim is never automatically replayed.
        """
        with closing(sqlite3.connect(self.path, timeout=5)) as con, con:
            con.execute("BEGIN IMMEDIATE")
            binding_raw, job_raw, grant_raw, state, _, _, _ = self._record(con, jid)
            if state != "QUEUED":
                return None
            binding, job, grant = map(parse, (binding_raw, job_raw, grant_raw))
            if expected_target is not None:
                require(binding["target"] == expected_target, "wrong runner target")
            now = int(clock())
            if con.execute("SELECT 1 FROM revoked WHERE id=?", (grant["grantId"],)).fetchone():
                self._transition(con, jid, "CANCELLED", now)
                return None
            if now >= min(grant["expiresAt"], job["expiresAt"]):
                self._transition(con, jid, "EXPIRED", now)
                return None
            validate_binding(binding, grant, now, policy)
            validate_bound_job(binding, job, now)
            row = con.execute("""SELECT r.nonce,r.grant_id,r.manifest_digest,g.digest
                FROM reservations r JOIN grants g ON g.id=r.grant_id WHERE r.job_id=?""",
                              (jid,)).fetchone()
            require(row == (binding["nonce"], grant["grantId"], binding["manifestSha256"],
                            hashlib.sha256(canonical(grant)).hexdigest()), "admission drift")
            token = uuid.uuid4().hex
            con.execute("UPDATE admitted_jobs SET claim=? WHERE id=?", (token, jid))
            self._transition(con, jid, "RUNNING", now)
            return {"job": job, "binding": binding, "claim": token}

    def launch_status(self, jid, claim, policy, clock):
        """Recheck the current claim before an external side effect.
        Revocation after this check is an in-flight cancellation request,
        not proof that an external side effect was prevented.
        """
        with closing(sqlite3.connect(self.path, timeout=5)) as con, con:
            con.execute("BEGIN IMMEDIATE")
            binding_raw, job_raw, grant_raw, state, token, _, _ = self._record(con, jid)
            require(type(claim) is str and claim == token, "wrong launch claim")
            if state == "CANCEL_REQUESTED":
                return "CANCEL_REQUESTED"
            require(state == "RUNNING", "no active launch claim")
            binding, job, grant = map(parse, (binding_raw, job_raw, grant_raw))
            now = int(clock())
            if con.execute("SELECT 1 FROM revoked WHERE id=?", (grant["grantId"],)).fetchone():
                self._transition(con, jid, "CANCEL_REQUESTED", now)
                return "CANCEL_REQUESTED"
            if now >= min(job["expiresAt"], grant["expiresAt"]):
                return "EXPIRED"
            validate_binding(binding, grant, now, policy)
            validate_bound_job(binding, job, now)
            return "READY"

    def events(self, jid, after=0, limit=100):
        """Bounded state history; no claim tokens, scripts, secrets or raw logs."""
        integer(after, 0, 2**63-1)
        integer(limit, 1, 100)
        with closing(sqlite3.connect(self.path, timeout=5)) as con:
            self._record(con, jid)
            rows = con.execute("""SELECT seq,state,recorded FROM lifecycle_events
                WHERE job_id=? AND seq>? ORDER BY seq LIMIT ?""",
                               (jid, after, limit)).fetchall()
            return [{"sequence": seq, "state": state, "recordedAt": at}
                    for seq, state, at in rows]

    def cancel(self, jid, clock):
        """Trusted local cancellation intent; running process needs real reaping."""
        with closing(sqlite3.connect(self.path, timeout=5)) as con, con:
            con.execute("BEGIN IMMEDIATE")
            state = self._record(con, jid)[3]
            next_state = {"QUEUED": "CANCELLED", "RUNNING": "CANCEL_REQUESTED"}.get(state)
            if next_state:
                self._transition(con, jid, next_state, int(clock()))
            return next_state or state

    def finish(self, jid, claim, state, result, clock):
        """Record a trusted runner's outcome, never accept caller's success claim.

        CANCELLED requires a prior cancellation request and a trusted runner
        that has actually reaped the entire task. Uncertain outcomes stay
        RECONCILE_REQUIRED. This offline API does not itself stop processes.
        """
        with closing(sqlite3.connect(self.path, timeout=5)) as con, con:
            con.execute("BEGIN IMMEDIATE")
            row = self._record(con, jid)
            require(row[3] in ("RUNNING", "CANCEL_REQUESTED") and
                    type(claim) is str and row[4] == claim, "invalid active claim")
            require(state in ("SUCCEEDED", "FAILED", "TIMED_OUT", "CANCELLED",
                              "RECONCILE_REQUIRED"), "invalid terminal state")
            if state == "RECONCILE_REQUIRED":
                require(result is None, "uncertain result must be null")
            else:
                exact(result, "exitCode summary")
                integer(result["exitCode"], -255, 255)
                require(type(result["summary"]) is str and
                        len(canonical(result)) <= 16384, "invalid result")
                require((result["exitCode"] == 0) == (state == "SUCCEEDED"), "exit mismatch")
            if state == "CANCELLED":
                require(row[3] == "CANCEL_REQUESTED", "cancel not requested")
            con.execute("UPDATE admitted_jobs SET result=? WHERE id=?",
                        (canonical(result) if result is not None else None, jid))
            self._transition(con, jid, state, int(clock()))

    def status(self, jid):
        """Trusted local snapshot; no claim token, raw job, grant or script."""
        with closing(sqlite3.connect(self.path, timeout=5)) as con:
            row = self._record(con, jid)
            return {"jobId": jid, "state": row[3], "updated": row[6],
                    "result": parse(row[5]) if row[5] is not None else None}
