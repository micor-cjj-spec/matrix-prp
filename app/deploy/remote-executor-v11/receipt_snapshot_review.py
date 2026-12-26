"""Read-only reconciliation of two consistent, trusted, offline SQLite copies.

Use snapshots from the same installation and cutoff. Missing receipts indicate
uncertainty, never permission to resend or repeat a task. No command execution,
network, keys, payload reads, database recovery, or changes to the copies.
"""
from contextlib import closing
from pathlib import Path
import sqlite3
from uuid import UUID


def _rows(path, table, columns):
    p = Path(path).resolve(strict=True)
    if not p.is_file() or any(Path(str(p) + s).exists() for s in ("-wal", "-journal", "-shm")):
        raise ValueError("standalone offline SQLite copy required")
    # Only frozen, standalone snapshots are supported. Read-only WAL opens
    # otherwise create shared-memory and log files alongside the input.
    with closing(sqlite3.connect(p.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        db.execute("PRAGMA query_only=ON")
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("BEGIN")
        if db.execute("SELECT type FROM sqlite_master WHERE name=?", (table,)).fetchone() != ("table",):
            raise ValueError("unexpected snapshot schema")
        if db.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
            raise ValueError("invalid SQLite snapshot")
        result = {}
        for rid, *values in db.execute("SELECT " + columns + " FROM " + table):
            if type(rid) is not str or str(UUID(rid)) != rid or rid in result:
                raise ValueError("invalid or duplicate request ID")
            result[rid] = values
        return result


def review(request_copy, receipt_copy):
    requests = _rows(request_copy, "host_requests", "id,action")
    return _review(requests, receipt_copy)


def _review(requests, receipt_copy):
    receipts = _rows(receipt_copy, "receipts", "id,state,attempted,comment_id")
    report = {}
    for rid in sorted(requests.keys() | receipts.keys()):
        if rid not in requests:
            report[rid] = "orphan_receipt"
            continue
        if requests[rid][0] not in ("submit", "cancel", "result", "status"):
            raise ValueError("unknown request type")
        if rid not in receipts:
            report[rid] = "missing_receipt"
            continue
        state, attempted, comment = receipts[rid]
        if (state not in ("READY", "SENDING", "UNCERTAIN", "PUBLISHED", "EXPIRED")
                or ((attempted is None) != (state in ("READY", "EXPIRED")))
                or ((comment is not None) != (state == "PUBLISHED"))
                or any(v is not None and (type(v) is not int or v <= 0)
                       for v in (attempted, comment))):
            report[rid] = "inconsistent"
        else:
            report[rid] = state
    return report


_JOB_STATES = frozenset({
    "QUEUED", "RUNNING", "CANCEL_REQUESTED", "SUCCEEDED", "FAILED",
    "TIMED_OUT", "CANCELLED", "EXPIRED", "RECONCILE_REQUIRED",
})


def review_gaps(request_copy, receipt_copy):
    """Map missing request IDs to (action, job state at snapshot cutoff).

    Requires a complete request ledger including admitted_jobs. A job may
    be shared by several requests. Its state cannot establish the outcome
    of any individual request, even when that state is terminal.
    """
    requests = _rows(request_copy, "host_requests", "id,action,job_id")
    report = _review(requests, receipt_copy)
    jobs = _rows(request_copy, "admitted_jobs", "id,state")
    gaps = {}
    for rid, category in report.items():
        if category != "missing_receipt":
            continue
        action, jid = requests[rid]
        if type(jid) is not str or str(UUID(jid)) != jid:
            raise ValueError("invalid job ID")
        state = "NO_JOB_RECORD"
        if jid in jobs:
            raw, = jobs[jid]
            state = raw if raw in _JOB_STATES else "UNKNOWN_STATE"
        gaps[rid] = (action, state)
    return gaps
