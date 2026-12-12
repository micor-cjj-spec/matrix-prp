"""Review-only task authorization transport, using existing CMS primitives.

No SSH entrypoint, workflow, key installation, production or network dispatch.
An authenticated local controller may call accept() after provisioning
separate approver, recipient and receipt signer identities.
"""
import base64
import binascii
import hashlib
import hmac
import re
import sqlite3
import time
from contextlib import closing

from protocol import (REPOSITORY, MAX_CMS_PLAIN, MAX_CMS_DER, canonical, parse,
                      require, exact, integer, digest, uuid4_text, certificate_bytes,
                      cms_seal, cms_open, cms_sign, cms_verify,
                      validate_distinct_identities, _identity_op, InvalidJob)
from bridge import _owner, _github_timestamp, API_HOST, API_PREFIX
from task_grant import GrantStore
from host_ops import POLICY

ISSUE = 506
VERSION = 1
TARGET = "prp-host"
COMMAND = "/prp-host-task-v1"
RESULT = "/prp-host-task-result-v1"
MAX_COMMENT = 62000
MAX_SIGNED_GRANT = 16000
ACTIONS = frozenset({"submit", "status", "result", "cancel"})
STATES = frozenset({"QUEUED", "RUNNING", "CANCEL_REQUESTED", "SUCCEEDED",
                    "FAILED", "TIMED_OUT", "CANCELLED", "EXPIRED",
                    "RECONCILE_REQUIRED"})
TERMINAL = STATES - {"QUEUED", "RUNNING", "CANCEL_REQUESTED"}
TOKEN = re.compile(r"[A-Za-z0-9_-]{8,60000}")
HEX32 = re.compile(r"[0-9a-f]{32}")
COMMENT = re.compile(COMMAND + r" ([0-9a-f-]{36}) ([0-9a-f]{64}) ([A-Za-z0-9_-]{8,60000})\n?")
REPLY = re.compile(RESULT + r" ([0-9a-f-]{36}) ([A-Za-z0-9_-]{8,60000})\n?")


def encode(data):
    return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


def decode(value, limit):
    require(type(value) is str and TOKEN.fullmatch(value) is not None, "bad encoding")
    try:
        data = base64.b64decode(value + "=" * (-len(value) % 4), altchars=b"-_", validate=True)
    except (ValueError, binascii.Error) as exc:
        raise InvalidJob("bad encoding") from exc
    require(0 < len(data) <= limit and encode(data) == value, "bad encoding")
    return data


def _cert(value):
    require(type(value) is str, "bad reply certificate")
    try:
        return certificate_bytes(value.encode("ascii"))
    except UnicodeError as exc:
        raise InvalidJob("bad reply certificate") from exc


def validate(req, now):
    exact(req, "version target action requestId grantId taskId jobId manifestSha256 nonce issuedAt expiresAt replyCertificate binding job signedGrant")
    require(type(req["version"]) is int and req["version"] == VERSION
            and req["target"] == TARGET, "wrong protocol or target")
    require(type(req["action"]) is str and req["action"] in ACTIONS, "bad action")
    for k in ("requestId", "grantId", "taskId", "jobId"):
        uuid4_text(req[k])
    digest(req["manifestSha256"])
    require(type(req["nonce"]) is str and HEX32.fullmatch(req["nonce"]), "bad nonce")
    integer(req["issuedAt"], now-300, now+15)
    integer(req["expiresAt"], now+1, req["issuedAt"]+300)
    _cert(req["replyCertificate"])
    if req["action"] == "submit":
        b, j = req["binding"], req["job"]
        exact(b, "grantId taskId target jobId nonce manifestSha256 operation resource")
        require(all(req[k] == b[k] for k in
                    ("grantId", "taskId", "target", "jobId", "manifestSha256")),
                "binding mismatch")
        require(type(j) is dict and all(j.get(k) == req[k] for k in
                    ("jobId", "manifestSha256", "issuedAt", "expiresAt")),
                "job mismatch")
        require(b["nonce"] == j.get("nonce") and b["nonce"] != req["nonce"],
                "independent request and job nonces required")
        decode(req["signedGrant"], MAX_SIGNED_GRANT)
    else:
        require(all(req[k] is None for k in ("binding", "job", "signedGrant")),
                "query cannot submit or replace grant")
    require(len(canonical(req)) <= MAX_CMS_PLAIN, "oversized request")
    return req


def build_comment(req, recipient, now):
    validate(req, now)
    plain = canonical(req)
    body = COMMAND + " " + req["requestId"] + " " + hashlib.sha256(plain).hexdigest()
    body += " " + encode(cms_seal(plain, recipient))
    require(len(body) <= MAX_COMMENT, "oversized comment")
    return body


def decode_event(event, repository, ref, recipient, key, now):
    require(repository == REPOSITORY and ref == "refs/heads/main"
            and type(event) is dict and event.get("action") == "created"
            and event.get("repository", {}).get("full_name") == REPOSITORY,
            "wrong event context")
    comment, item = event.get("comment", {}), event.get("issue", {})
    require(_owner(event.get("sender")) and _owner(comment.get("user")) and
            comment.get("author_association") == "OWNER", "wrong actor")
    require(item.get("number") == ISSUE and item.get("state") == "open" and
            item.get("pull_request") is None, "wrong route")
    integer(comment.get("id"), 1, 2**63-1)
    body = comment.get("body")
    require(type(body) is str and len(body) <= MAX_COMMENT, "invalid comment")
    match = COMMENT.fullmatch(body)
    require(match is not None, "wrong command namespace")
    rid, md, cipher = match.groups()
    plain = cms_open(decode(cipher, MAX_CMS_DER), recipient, key)
    req = validate(parse(plain, limit=MAX_CMS_PLAIN), now)
    require(canonical(req) == plain and req["requestId"] == rid and
            hmac.compare_digest(hashlib.sha256(plain).hexdigest(), md),
            "request body mismatch")
    return req


def authenticate(event, req, lookup, clock):
    """Independent trusted GitHub API lookup, not client-forwarded proof."""
    require(callable(lookup), "independent owner lookup required")
    cid = event["comment"]["id"]
    issue, comment = lookup(ISSUE, cid)
    base = "https://" + API_HOST + API_PREFIX
    issue_url = base + "/issues/" + str(ISSUE)
    require(type(issue) is dict and issue.get("url") == issue_url
            and issue.get("number") == ISSUE and issue.get("state") == "open"
            and "pull_request" not in issue, "independent issue mismatch")
    require(type(comment) is dict and comment.get("id") == cid
            and comment.get("url") == base + "/issues/comments/" + str(cid)
            and comment.get("issue_url") == issue_url and _owner(comment.get("user"))
            and comment.get("author_association") == "OWNER"
            and comment.get("body") == event["comment"]["body"], "independent comment mismatch")
    now = int(clock())
    validate(req, now)
    created = _github_timestamp(comment.get("created_at"))
    updated = _github_timestamp(comment.get("updated_at"))
    require(created == updated and req["issuedAt"]-15 <= created < req["expiresAt"]
            and now-300 <= created <= now+15, "edited or stale approval")
    return cid


class RequestStore:
    """Trusted private DB only. Claim before action; never replay uncertainty.

    Request reservation is intentionally committed before the action. A crash
    may consume a request without completing its action; use a fresh status
    request, never re-submit the old job. No transaction spans an external
    action or CMS response publication.
    """

    def __init__(self, path):
        self.path = path
        self.grants = GrantStore(path)
        with closing(sqlite3.connect(path, timeout=5)) as con, con:
            con.execute("""CREATE TABLE IF NOT EXISTS host_requests (
                id TEXT PRIMARY KEY, nonce TEXT UNIQUE NOT NULL,
                comment_id INTEGER UNIQUE NOT NULL, job_id TEXT NOT NULL,
                action TEXT NOT NULL, digest TEXT NOT NULL, received INTEGER NOT NULL)""")
            con.execute("""CREATE TABLE IF NOT EXISTS host_nonces (
                nonce TEXT PRIMARY KEY, request_id TEXT NOT NULL, kind TEXT NOT NULL)""")
            # Review candidate has not been installed. Never silently upgrade a
            # pre-registry populated store and lose its replay evidence.
            count = con.execute("SELECT count(*) FROM host_requests").fetchone()[0]
            registered = con.execute("SELECT count(*) FROM host_nonces WHERE kind='request'").fetchone()[0]
            require(count == registered, "nonce registry reconciliation required")

    def claim(self, req, comment_id, clock):
        with closing(sqlite3.connect(self.path, timeout=5)) as con, con:
            con.execute("BEGIN IMMEDIATE")
            now = int(clock())
            validate(req, now)
            # Query/cancel authority is the independently authenticated owner,
            # not a still-valid grant. This permits revocation follow-up and
            # terminal result retrieval after the grant expires.
            if req["action"] != "submit":
                row = con.execute("SELECT binding FROM admitted_jobs WHERE id=?",
                                  (req["jobId"],)).fetchone()
                require(row is not None, "unknown job")
                binding = parse(row[0])
                require(all(binding[k] == req[k] for k in
                            ("grantId", "taskId", "target", "jobId", "manifestSha256")),
                        "query binding mismatch")
            # Reserve both kinds in the same write transaction, even if
            # subsequent grant admission fails or the controller crashes.
            # The dedicated store must not be shared with another ingress.
            nonces = [(req["nonce"], req["requestId"], "request")]
            if req["action"] == "submit":
                nonces.append((req["binding"]["nonce"], req["requestId"], "job"))
            for nonce, _, _ in nonces:
                require(con.execute("SELECT 1 FROM reservations WHERE nonce=?",
                                    (nonce,)).fetchone() is None, "nonce reused")
            try:
                con.executemany("INSERT INTO host_nonces VALUES (?,?,?)", nonces)
                con.execute("INSERT INTO host_requests VALUES (?,?,?,?,?,?,?)",
                            (req["requestId"], req["nonce"], comment_id,
                             req["jobId"], req["action"],
                             hashlib.sha256(canonical(req)).hexdigest(), now))
            except sqlite3.IntegrityError:
                require(False, "duplicate request")

    def apply(self, req, comment_id, approver, clock):
        # Only accept() calls this after independently authenticated event.
        self.claim(req, comment_id, clock)
        jid = req["jobId"]
        action = req["action"]
        if action == "submit":
            self.grants.reserve_job(decode(req["signedGrant"], MAX_SIGNED_GRANT),
                                    approver, req["binding"], req["job"], POLICY, clock)
        elif action == "cancel":
            self.grants.cancel(jid, clock)
        state = self.grants.status(jid)
        return state["state"], state["result"] if action == "result" else None


def _public(cert):
    pem = _identity_op(["x509", "-inform", "PEM", "-pubkey", "-noout"],
                       certificate_bytes(cert))
    return _identity_op(["pkey", "-pubin", "-inform", "PEM", "-outform", "DER"], pem)


def validate_response(response, req, now):
    exact(response, "version target action requestId grantId taskId jobId manifestSha256 nonce issuedAt state result")
    for k in ("version", "target", "action", "requestId", "grantId", "taskId",
              "jobId", "manifestSha256", "nonce"):
        require(type(response[k]) is type(req[k]) and response[k] == req[k],
                "response binding mismatch")
    integer(response["issuedAt"], max(req["issuedAt"]-15, now-300), now+15)
    state = response["state"]
    require(type(state) is str and state in STATES, "bad state")
    result = response["result"]
    if result is not None:
        require(req["action"] == "result" and state in TERMINAL, "unexpected result")
        exact(result, "exitCode summary")
        integer(result["exitCode"], -255, 255)
        require(type(result["summary"]) is str and len(canonical(result)) <= 16384
                and (result["exitCode"] == 0) == (state == "SUCCEEDED"), "invalid outcome")
    if req["action"] == "result" and state in {"SUCCEEDED", "FAILED", "TIMED_OUT"}:
        require(result is not None, "missing terminal result")
    require(len(canonical(response)) <= MAX_CMS_PLAIN-2048, "oversized response")
    return response


def accept(event, repository, ref, store, recipient, recipient_key,
           signer, signer_key, approver, lookup, clock=time.time):
    """Offline-callable authenticated controller, deliberately no live routing."""
    validate_distinct_identities(recipient, recipient_key, signer, signer_key)
    require(len({_public(c) for c in (recipient, signer, approver)}) == 3,
            "separate approver identity required")
    req = decode_event(event, repository, ref, recipient, recipient_key, int(clock()))
    require(_public(_cert(req["replyCertificate"])) not in
            {_public(c) for c in (recipient, signer, approver)}, "separate reply identity required")
    cid = authenticate(event, req, lookup, clock)
    state, result = store.apply(req, cid, approver, clock)
    response = {k: req[k] for k in ("version", "target", "action", "requestId",
                                    "grantId", "taskId", "jobId", "manifestSha256", "nonce")}
    response.update(issuedAt=int(clock()), state=state, result=result)
    validate_response(response, req, int(clock()))
    ciphertext = cms_seal(cms_sign(canonical(response), signer, signer_key),
                          _cert(req["replyCertificate"]))
    body = RESULT + " " + req["requestId"] + " " + encode(ciphertext)
    require(len(body) <= MAX_COMMENT, "oversized response")
    return body


def open_response(body, req, reply_key, pinned_signer, now):
    require(type(body) is str and len(body) <= MAX_COMMENT, "invalid response")
    match = REPLY.fullmatch(body)
    require(match is not None and match[1] == req["requestId"], "wrong response namespace")
    signed = cms_open(decode(match[2], MAX_CMS_DER), _cert(req["replyCertificate"]), reply_key)
    plain = cms_verify(signed, pinned_signer)
    response = validate_response(parse(plain, limit=MAX_CMS_PLAIN), req, now)
    require(canonical(response) == plain, "noncanonical response")
    return response
