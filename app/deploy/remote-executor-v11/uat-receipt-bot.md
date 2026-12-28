# PRP #506 staging receipt review

Status: candidate for independent review only. Do not enable the relay or send a live message during review.

The proposed manual workflow publishes one preapproved encrypted receipt for the fixed host.info/self staging pilot. No SSH identity, server address, signing key or host job is supplied to the workflow. The only destination is the existing public issue #506. The token is the temporary GitHub Actions job token. The expected bot is github-actions[bot] (41898282). The job requests contents read for the reviewed checkout and issues write for the comment. GitHub does not scope that permission to one issue, so the code fixes and checks the route.

## Approval contract

The staging controller remains responsible for a single durable claim on the real host outbox, including the publisher pin. A reviewed operator must obtain the exact encrypted body from that claim and bind it to a separate per-run approval. Never use a raw command, personal data, credential, plaintext result or private key. Treat the event data and public comment as permanently observable.

The host library exposes `claim_with_metadata(request_id, expected_publisher=...)` for this handoff. It checks the local publisher pin, validates the stored digest and commits the same single-use claim as `claim()`. Use its `body` as the workflow input, `digest` for `receiptSha256` and `staged` for `stagedAt`. Queue delay consumes the original approval window. An expired claim returns no data. A crash after claiming requires read-only reconciliation. This library call does not create approvals, invoke Actions or install a controller.

The only input is the complete encrypted receipt string, without a trailing newline. The repository variable PRP_506_RECEIPT_APPROVAL must be absent outside an approved window. It is a strict JSON object with these fields:

| Field | Required value |
| --- | --- |
| runNumber | Exact positive workflow run number for one attempt. A different run or rerun is refused. |
| mainSha | Reviewed main commit, also the workflow commit. |
| requestCommentId | Positive integer identifying the original owner request on #506. |
| requestId | Canonical UUIDv4 of that request, distinct from the job ID. |
| receiptSha256 | Lowercase SHA-256 of the exact ASCII body from the trusted claim. |
| stagedAt | Integer Unix time when the host staged that receipt. |
| expiresAt | Integer Unix time no later than 240 seconds after staging. |

The workflow must run from protected main on a GitHub-hosted runner as the repository owner, with PRP_REX_V11_ENABLED explicitly false. Approval is checked again before a POST. Clear the approval after the attempt even if no comment is visible. A missed run number or time window is a stop condition. Never renew approval to retry an uncertain publication.

## Evidence and limits

The host checks creation time against the original staging deadline even
when the claim was delayed. The bot also checks creation time against the
approved expiry on the POST response and independent readback. A late or
ambiguous result cannot be retried. The [read-only verification contract](scheduler-review/INGRESS.md)
describes separate review and recipient checks.

The bot validates the outer CMS encoding and approval digest. Only a trusted outbox can establish the receipt's origin and only the intended recipient can decrypt and check the inner signed response. A GitHub owner identity does not independently establish chat approval. The bot reads the original owner comment and rejects closed issues, stale or edited requests, mismatched IDs, changed main and incomplete or duplicate discovery results. The bounded discovery page is an additional check, not an exactly-once ledger.

The job's temporary SQLite copy checks the returned bot, route, body, timestamps and exact comment readback. It is discarded at exit. A successful run emits the confirmed comment ID. The controller must independently read that ID and reconcile its own durable record. A missing response, timeout, cancellation or readback error leaves the host claim uncertain. Reconcile by read-only lookup, never a blind second POST.

No workflow dispatch, public test comment, host installation, new secret or production change is part of this PR. Automated tests use local synthetic data and mocked GitHub transport only.
