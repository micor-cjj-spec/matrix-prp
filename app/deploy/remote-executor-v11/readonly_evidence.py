"""Independent, short-lived evidence of one exact public #506 read.

The reviewer runs separately from collection, publication and admission.
Only observe() reads GitHub. No private host material or database belongs
in the review process. Its dedicated signing identity is provisioned separately.
"""
import hashlib
import time

from bridge import fetch_owner_approval, _github_timestamp
from host_event_source import _restricted_identity, project_event
from host_receipt_outbox import COMMENT_URL, ISSUE_URL, actor_tuple, receipt_id
from host_task_transport import ISSUE, MAX_COMMENT
from protocol import (REPOSITORY, canonical, cms_sign, cms_verify, exact,
                      integer, parse, require)

BOT = {"id": 41898282, "login": "github-actions[bot]", "type": "Bot"}
LIFETIME = 30
DOMAIN = "prp-506-readonly-observation-v1"
MAX_PROOF = 16384


def _check(kind, item, comment, cid, now):
    integer(cid, 1, 2**63 - 1)
    require(kind in ("owner", "receipt"), "unknown readback purpose")
    if kind == "owner":
        project_event(item, comment, cid, now)
    else:
        require(type(item) is dict and item.get("url") == ISSUE_URL
                and type(item.get("number")) is int and item["number"] == ISSUE
                and item.get("state") == "open" and "pull_request" not in item,
                "wrong receipt route")
        require(type(comment) is dict and type(comment.get("id")) is int
                and comment["id"] == cid and comment.get("url") == COMMENT_URL + str(cid)
                and comment.get("issue_url") == ISSUE_URL
                and actor_tuple(comment.get("user")) == actor_tuple(BOT),
                "wrong receipt author or route")
        receipt_id(comment.get("body"))
        # A new observation may settle an older uncertain publication.
        created = _github_timestamp(comment.get("created_at"))
        require(created == _github_timestamp(comment.get("updated_at"))
                and created <= now + 15, "edited or future receipt")


def _record(kind, item, comment, cid, now):
    _check(kind, item, comment, cid, now)
    actor = {k: comment["user"][k] for k in ("id", "login", "type")}
    return dict(domain=DOMAIN, repository=REPOSITORY, issue=ISSUE, purpose=kind,
                observedAt=now, commentId=cid, author=actor,
                createdAt=comment["created_at"],
                bodySha256=hashlib.sha256(comment["body"].encode("ascii")).hexdigest())


def observe(kind, comment_id, reviewer_cert, reviewer_key, clock=time.time):
    """Only a fresh fixed-route GET can produce a signed observation."""
    integer(comment_id, 1, 2**63 - 1)
    require(kind in ("owner", "receipt") and _restricted_identity(),
            "restricted independent reviewer required")
    start = int(clock())
    item, comment = fetch_owner_approval(ISSUE, comment_id)
    now = int(clock())
    integer(now, start, start + LIFETIME - 1)
    record = _record(kind, item, comment, comment_id, now)
    signed = cms_sign(canonical(record), reviewer_cert, reviewer_key)
    require(len(signed) <= MAX_PROOF, "oversized observation")
    return signed


def fresh(observed, now):
    integer(observed, now - LIFETIME + 1, now)


def verify(proof, pinned_cert, kind, body, now):
    """Rebuild only signed fields and fixed route constants. No network."""
    require(type(proof) is bytes and 0 < len(proof) <= MAX_PROOF
            and type(body) is str and 0 < len(body) <= MAX_COMMENT,
            "invalid observation size")
    raw = cms_verify(proof, pinned_cert)
    data = parse(raw, limit=2048)
    exact(data, "domain repository issue purpose observedAt commentId author createdAt bodySha256")
    fresh(data["observedAt"], now)
    cid = data["commentId"]
    integer(cid, 1, 2**63 - 1)
    item = dict(url=ISSUE_URL, number=ISSUE, state="open")
    comment = dict(id=cid, url=COMMENT_URL + str(cid), issue_url=ISSUE_URL,
                   user=data["author"], body=body, created_at=data["createdAt"],
                   updated_at=data["createdAt"])
    if kind == "owner":
        comment["author_association"] = "OWNER"
    expected = _record(kind, item, comment, cid, data["observedAt"])
    require(raw == canonical(expected), "observation binding mismatch")
    return item, comment, data["observedAt"]
