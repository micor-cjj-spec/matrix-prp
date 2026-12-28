"""Offline, locally approved #506 admission and independent receipt review.

Only the fixed read-only staging adapter calls the admission helper. No
dispatch, polling, command, publication, remote configuration or credential
installation. The general controller stays closed.
"""
import hashlib
import time

import host_ingress as ingress
import host_task_transport as transport
from host_event_source import project_event
from host_receipt_outbox import MAX_AGE, ReceiptOutbox, receipt_id, timestamp
from protocol import (REPOSITORY, canonical, certificate_bytes, digest, exact,
                      integer, parse, require, uuid4_text)
import readonly_evidence as evidence

REVIEWER = ingress.CONFIG / "readonly-reviewer.crt"
APPROVAL = ingress.CONFIG / "readonly-approval.json"


def _reviewer():
    return certificate_bytes(ingress.read_private(REVIEWER, 0o444, 5000))


def _approval(now):
    raw = ingress.read_private(APPROVAL, 0o600, 2048)
    value = parse(raw, limit=2048)
    exact(value, "version action requestId jobId taskId grantId commentId bodySha256 issuedAt expiresAt")
    integer(value["version"], 1, 1)
    integer(value["issuedAt"], now - MAX_AGE + 1, now)
    integer(value["expiresAt"], now + 1, value["issuedAt"] + MAX_AGE)
    integer(value["commentId"], 1, 2**63 - 1)
    for field in ("requestId", "jobId", "taskId", "grantId"):
        uuid4_text(value[field])
    digest(value["bodySha256"])
    require(value["action"] in ("submit", "status", "result")
            and value["requestId"] != value["jobId"], "invalid local approval")
    return value


class _Reservation:
    """Delay all task database access until evidence and scope pass."""
    def __init__(self, approval, reviewer, observed):
        self.approval = approval
        self.reviewer = reviewer
        self.observed = observed

    def check(self, clock):
        require(ingress.admission_enabled(clock) and _reviewer() == self.reviewer
                and _approval(int(clock())) == self.approval, "local review withdrawn")
        evidence.fresh(self.observed, int(clock()))

    def apply(self, req, comment_id, approver, clock):
        require(comment_id == self.approval["commentId"] and
                all(req[key] == self.approval[key] for key in
                    ("action", "requestId", "jobId", "taskId", "grantId")),
                "request outside local approval")
        require(transport._public(transport._cert(req["replyCertificate"])) !=
                transport._public(self.reviewer), "separate reply identity required")
        self.check(clock)
        store = ingress.request_store()
        self.check(clock)
        return store.apply(req, comment_id, approver, clock)


def _accept_readonly(raw, proof, guard, clock):
    from host_readonly_receipts import _ReadOnlyStore
    require(type(guard) is _ReadOnlyStore, "fixed pilot scope required")
    require(ingress.admission_enabled(clock), "admission closed")
    event = parse(raw, limit=ingress.MAX_EVENT)
    require(type(event) is dict and type(event.get("comment")) is dict,
            "invalid acquisition")
    body = event["comment"].get("body")
    require(type(body) is str and body.isascii() and 0 < len(body) <= transport.MAX_COMMENT,
            "invalid comment")
    approval = _approval(int(clock()))
    require(approval["bodySha256"] == hashlib.sha256(body.encode("ascii")).hexdigest(),
            "unapproved comment")
    reviewer = _reviewer()
    item, comment, observed = evidence.verify(proof, reviewer, "owner", body, int(clock()))
    cid = approval["commentId"]
    require(raw == project_event(item, comment, cid, int(clock()))
            and transport.COMMENT.fullmatch(body)[1] == approval["requestId"],
            "acquisition differs from approved observation")
    reservation = _Reservation(approval, reviewer, observed)
    reservation.check(clock)
    recipient, key, signer, signing_key, approver = ingress.identities()
    require(transport._public(reviewer) not in
            {transport._public(cert) for cert in (recipient, signer, approver)},
            "separate reviewer identity required")

    def lookup(issue, comment_id):
        require(issue == transport.ISSUE and comment_id == cid, "unexpected lookup")
        evidence.fresh(observed, int(clock()))
        return item, comment

    return transport.accept(event, REPOSITORY, "refs/heads/main", guard.restrict(reservation),
                            recipient, key, signer, signing_key, approver, lookup, clock)


def reconcile(box, request_id, comment_id, body, proof, clock=time.time):
    """Settle an existing durable claim. No claim, post, retry or decryption."""
    require(isinstance(box, ReceiptOutbox) and receipt_id(body) == request_id,
            "wrong receipt")
    integer(comment_id, 1, 2**63 - 1)
    _, comment, observed = evidence.verify(proof, _reviewer(), "receipt", body, int(clock()))
    require(comment["id"] == comment_id, "unexpected readback")

    def lookup(cid):
        require(cid == comment_id, "unexpected receipt lookup")
        evidence.fresh(observed, int(clock()))
        return comment

    return box.reconcile(request_id, comment_id, lookup)


def verify_completion(entries, reviewer, signer, reply_key, clock=time.time):
    """Recipient-only check on three fresh readbacks. Return no host details.

    Entries contain the recipient's original request, published body and a
    fresh independent observation. Neither certificate comes from the entries.
    """
    from host_readonly_receipts import _DIGEST, _MANIFEST
    require(type(entries) in (tuple, list) and len(entries) == 3,
            "three receipts required")
    reviewer_id, signer_id = transport._public(reviewer), transport._public(signer)
    require(reviewer_id != signer_id, "reviewer must be independent")
    ids, nonces, comments = set(), set(), set()
    binding = None
    for entry, action, state in zip(
            entries, ("submit", "status", "result"), ("QUEUED", "SUCCEEDED", "SUCCEEDED")):
        require(type(entry) in (tuple, list) and len(entry) == 3, "bad receipt entry")
        req, body, proof = entry
        require(type(req) is dict, "invalid original request")
        integer(req.get("issuedAt"), 1, int(clock()) + 15)
        # Validate the original envelope at issuance. Receipt age and the
        # independent observation have their own clocks.
        transport.validate(req, req["issuedAt"])
        current = (req["jobId"], req["taskId"], req["grantId"], req["replyCertificate"])
        if binding is None:
            binding = current
            require(req["action"] == "submit" and req["job"].get("manifest") == _MANIFEST
                    and transport._public(transport._cert(current[-1])) not in
                    (reviewer_id, signer_id), "wrong submission or reply identity")
            nonces.add(req["binding"]["nonce"])
        require(req["action"] == action and req["manifestSha256"] == _DIGEST
                and current == binding and req["requestId"] != req["jobId"]
                and req["requestId"] not in ids and req["nonce"] not in nonces,
                "inconsistent request sequence")
        ids.add(req["requestId"])
        nonces.add(req["nonce"])
        _, comment, observed = evidence.verify(proof, reviewer, "receipt", body, int(clock()))
        require(comment["id"] not in comments, "duplicate receipt comment")
        comments.add(comment["id"])
        response = transport.open_response(body, req, reply_key, signer, int(clock()))
        evidence.fresh(observed, int(clock()))
        require(response["state"] == state and
                response["issuedAt"] <= timestamp(comment["created_at"]) + 15,
                "incomplete pilot")
    return {"receipts": 3, "state": "SUCCEEDED"}
