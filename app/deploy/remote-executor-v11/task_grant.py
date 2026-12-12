"""Offline task-grant admission contract; NOT a live ingress or host executor.

A separately pinned approver key signs one grant for multiple jobs. A trusted
ingress must independently authenticate each request and bind its digest and
operation to the actual manifest. The grant store is for a trusted local
controller only; never expose its DB or revoke method to a caller.
"""
import hashlib
import sqlite3
from contextlib import closing

from protocol import (canonical, parse, exact, integer, require, uuid4_text,
                      digest, cms_verify)

MAX_GRANT_SECONDS = 86400
MAX_JOBS = 64
OWNER_ID = 123868412
# Explicit operation namespace; no wildcard, shell or executable path on host.
# Independent, installation-local policy further intersects every grant.
SANDBOX = frozenset({"sandbox.bash", "sandbox.python", "artifact.inspect"})
HOST = frozenset({"host.info", "host.service.status", "host.service.restart"})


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

    def revoke(self, grant_id):
        uuid4_text(grant_id)
        with closing(sqlite3.connect(self.path, timeout=5)) as con, con:
            con.execute("BEGIN IMMEDIATE")
            con.execute("INSERT OR IGNORE INTO revoked VALUES (?)", (grant_id,))

    def reserve(self, signed, pinned_approver, binding, policy, clock):
        # Verify cryptographic approval before the transaction, then recheck
        # expiry after obtaining the write lock. Clock is trusted local time.
        grant = open_grant(signed, pinned_approver, int(clock()))
        fingerprint = hashlib.sha256(canonical(grant)).hexdigest()
        gid = grant["grantId"]
        with closing(sqlite3.connect(self.path, timeout=5)) as con, con:
            con.execute("BEGIN IMMEDIATE")
            validate_binding(binding, grant, int(clock()), policy)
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
        return binding["jobId"]
