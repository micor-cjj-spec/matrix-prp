"""Review-only handoff for a dedicated host.info/self pilot.

No listener, polling, credential provisioning, job dispatch or automatic send.
The trusted caller supplies a private, independently provisioned outbox and
a local publisher pin. Neither may come from the submitted event.
"""
import hashlib
import sqlite3
import time

import host_ingress
from host_receipt_outbox import OutboxError, ReceiptOutbox, actor_tuple, receipt_id
from host_task_transport import TARGET
from protocol import canonical, require
from task_grant import OWNER_ID


# One exact pilot manifest. Query requests have no manifest of their own.
# RequestStore independently checks their digest against the stored binding.
_MANIFEST = {"target": TARGET, "operation": "host.info", "resource": "self",
             "timeoutSeconds": 10}
_DIGEST = hashlib.sha256(canonical(_MANIFEST)).hexdigest()


class PendingReceipt(OutboxError):
    """Admission may have committed. Reconcile by ID, never resubmit."""

    def __init__(self, request_id):
        self.request_id = request_id
        super().__init__("receipt pending reconciliation")


class _ReadOnlyStore:
    def __init__(self, box):
        self.box = box
        self.request_id = None

    def restrict(self, guarded):
        self.guarded = guarded
        return self

    def apply(self, req, comment_id, approver, clock):
        require(req["action"] in ("submit", "status", "result")
                and req["manifestSha256"] == _DIGEST,
                "outside read-only pilot")
        if req["action"] == "submit":
            binding = req["binding"]
            require(binding["operation"] == "host.info" and binding["resource"] == "self"
                    and req["job"].get("manifest") == _MANIFEST,
                    "unexpected read-only manifest")
        self.box.check_ready()
        try:
            result = self.guarded.apply(req, comment_id, approver, clock)
        except (sqlite3.Error, OSError):
            # Reservation, job admission and status read use separate transactions.
            # A storage error cannot tell the caller which commits succeeded.
            raise PendingReceipt(req["requestId"]) from None
        self.request_id = req["requestId"]
        return result


def _pin(actor):
    uid, login, kind = actor_tuple(actor)
    require(kind == "Bot" and uid != OWNER_ID, "independent pilot publisher required")
    return {"id": uid, "login": login, "type": kind}


def stage_readonly_event(raw, box, publisher, clock=time.time, *, proof=None):
    """Stage the authenticated response only. Return no plaintext or keys."""
    pin = _pin(publisher)
    require(isinstance(box, ReceiptOutbox), "pilot outbox required")
    guard = _ReadOnlyStore(box)
    try:
        if proof is None:
            body = host_ingress._accept_event(raw, clock, guard.restrict)
        else:
            from readonly_evidence import BOT
            from readonly_review import _accept_readonly
            require(pin == BOT, "fixed pilot publisher required")
            body = _accept_readonly(raw, proof, guard, clock)
        rid = guard.request_id
        if receipt_id(body) != rid or box.stage(body, pin) != rid:
            raise OutboxError("unexpected receipt identity")
    except Exception:
        # Preserve preflight errors, denials and uncertain store outcomes.
        # Once apply returns, signing or staging errors also need reconciliation.
        if guard.request_id is None:
            raise
        raise PendingReceipt(guard.request_id) from None
    return rid


def publish_readonly_once(box, rid, publisher, post):
    """Separate publisher boundary. Compare the local pin before claiming.

    The local pin is not proof of the credential's remote identity. The
    outbox still checks the actual returned author and comment metadata.
    """
    return box.publish_once(rid, post, expected_publisher=_pin(publisher))
