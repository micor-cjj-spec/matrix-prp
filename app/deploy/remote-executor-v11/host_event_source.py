"""Read-only, unprivileged exact-comment acquisition for host-task review.

This is not a listener, job consumer, SSH command, admission or dispatcher.
The trusted admission boundary must still independently fetch and verify
the event, decrypt CMS, validate its signed grant, and enforce local policy.
No private key, write token, local job database or host service is accessed.
"""
import os
import time

from bridge import API_HOST, API_PREFIX, _github_timestamp, _owner, fetch_owner_approval
from host_task_transport import COMMENT, ISSUE, MAX_COMMENT
from protocol import REPOSITORY, canonical, integer, require, uuid4_text

MAX_EVENT = 128 * 1024
_MAX_STATUS = 16 * 1024
_CAPS = (b"CapInh", b"CapPrm", b"CapEff", b"CapBnd", b"CapAmb")
_FIELDS = frozenset((*_CAPS, b"Uid", b"Gid", b"Groups", b"NoNewPrivs"))


def _restricted_identity():
    """Fail closed before lookup. Inspect this Linux thread, not just the process leader."""
    uid, gid = os.geteuid(), os.getegid()
    if uid <= 0 or gid <= 0 or os.getuid() != uid or os.getgid() != gid:
        return False
    try:
        with open("/proc/thread-self/status", "rb") as stream:
            raw = stream.read(_MAX_STATUS + 1)
    except OSError:
        return False
    if len(raw) > _MAX_STATUS or not raw.endswith(b"\n"):
        return False
    fields = {}
    for line in raw.split(b"\n"):
        name, sep, value = line.partition(b":")
        if name in _FIELDS:
            if not sep or name in fields:
                return False
            fields[name] = value.split()
    if fields.keys() != _FIELDS:
        return False
    # Real, effective, saved and filesystem IDs must all agree. A dedicated
    # collector needs no supplementary group other than its primary group.
    group = str(gid).encode("ascii")
    return (fields[b"Uid"] == [str(uid).encode("ascii")] * 4
            and fields[b"Gid"] == [group] * 4
            and fields[b"Groups"] in ([], [group])
            and fields[b"NoNewPrivs"] == [b"1"]
            and all(fields[k] == [b"0000000000000000"] for k in _CAPS))


def project_event(issue, comment, comment_id, now):
    integer(comment_id, 1, 2**63-1)
    base = "https://" + API_HOST + API_PREFIX
    issue_url = base + "/issues/" + str(ISSUE)
    require(type(issue) is dict and issue.get("url") == issue_url
            and type(issue.get("number")) is int and issue["number"] == ISSUE
            and issue.get("state") == "open" and "pull_request" not in issue,
            "wrong issue")
    require(type(comment) is dict and type(comment.get("id")) is int
            and comment["id"] == comment_id
            and comment.get("url") == base + "/issues/comments/" + str(comment_id)
            and comment.get("issue_url") == issue_url
            and _owner(comment.get("user"))
            and comment.get("author_association") == "OWNER", "wrong comment")
    body = comment.get("body")
    require(type(body) is str and len(body) <= MAX_COMMENT, "wrong body size")
    match = COMMENT.fullmatch(body)
    require(match is not None, "wrong namespace")
    uuid4_text(match[1])
    created = _github_timestamp(comment.get("created_at"))
    updated = _github_timestamp(comment.get("updated_at"))
    require(created == updated and now-300 <= created <= now+15,
            "edited or stale comment")
    # Build minimal acquisition data; this is not an authentic webhook.
    # No caller-supplied actor, target URL, ref, or filesystem path.
    actor = {k: comment["user"][k] for k in ("id", "login", "type")}
    event = {"action": "created", "repository": {"full_name": REPOSITORY},
             "issue": {"number": ISSUE, "state": "open"},
             "sender": actor,
             "comment": {"id": comment_id, "user": actor,
                         "author_association": "OWNER", "body": body}}
    raw = canonical(event)
    require(len(raw) <= MAX_EVENT, "oversized event")
    return raw


def acquire_exact(comment_id, clock=time.time, lookup=fetch_owner_approval):
    integer(comment_id, 1, 2**63-1)
    require(_restricted_identity(), "unprivileged acquisition required")
    issue, comment = lookup(ISSUE, comment_id)
    return project_event(issue, comment, comment_id, int(clock()))
