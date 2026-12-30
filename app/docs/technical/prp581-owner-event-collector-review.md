# Fixed Owner issue evidence collection — local review candidate

REVIEW ONLY / NOT ACTIVE / NO AUTHORIZATION. This narrow new workflow
would observe a single fixed public #581 evidence-request schema. It is
not a state writer, an approval/merge/check publisher, an executor or a
deployment gate. It does not modify existing workflows or use the
collaboration App. Deployment, event triggering and budget/runner
admission require separate explicit review and authorization.

Only the opened issue event is subscribed; a job-level default-branch,
immutable repository/Owner sender/author/actor, exact title and fixed
schema/target guard must match before a standard hosted job can start.
Unmatched issues may still create skipped workflow records; malformed
JSON may fail expression evaluation, not create a hosted execution.
Locked issues, pull-request issues and the wrong fixed default-branch
SHA are rejected at job-level before hosted execution.
Checkout is pinned and credentials are not persisted. Only contents:read
is needed for checkout; published evidence uses public unauthenticated
HTTPS GET with fixed origin, allowlisted endpoints and response/request
bounds; no secret or token is passed to the verifier. The unique title
does not match the existing collaboration request convention.

The strict bounded event parser verifies a fixed request schema, exact
candidate, timestamp/nonce shape, open state and immutable Owner context.
It rereads the current issue and current main/PR/commit/compare before
reporting only minimal public advisory facts. Editing, closing, locking,
expiry, changed scope or mismatched source denies the observation.
Neither a captured event nor a body field is an authorization receipt.
No event body, nonce, raw API response or secret is emitted.

The current exact #581 allowlist is tied to the current main base. If this
workflow were formally merged, main would change; this old pin must
therefore fail closed before runner dispatch until a separately approved
exact candidate and allowlist refresh. There is deliberately no arbitrary target selector.
It cannot satisfy exact current CI/checkout/check-publisher evidence or
any authoritative gate. Missing durable nonce/revocation ledger, trusted
clock, trusted independent review and admission all remain BLOCKED.
All authorization fields stay false. A complete advisory fact collection
can be labelled separately, but this candidate always reports BLOCKED
and exits nonzero; it is not a required check or a green admission gate.
Existing six-role/S6/T/P/D,
#506, publication hold and actual platform protections are unchanged.

Local tests only: python3 -B -m unittest discover -s app/scripts/dev-collab -p 'test_prp581_owner_event_collector_review.py'.
