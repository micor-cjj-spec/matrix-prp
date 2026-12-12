# P0 after D — durable scheduling increment

D actual remote sandbox E2E and teardown accepted in #506 comment 7654211168.
This increment replaces only the temporary D polling controller with a fixed,
installable systemd timer. Existing protocol, authentication, receiver, ledger,
worker, one-shot Handoff, GitHub workflow and publication hold are unchanged.

Install candidate only after targeted review and actual host verification.
The scheduler script is installed separately under /usr/local/libexec, not in
the three-file pinned runtime source directory. Timer remains disabled and
no lease or execution gate is created by this PR. A root-owned, mode 0600,
single-link scheduler-lease.json with version=1, issuedAt and expiresAt Unix
seconds gates scheduling for at most 24 hours. Missing, invalid, expired or
revoked lease stops new dispatch. Existing three V1.1 gates must also be open
with exact contents. The legacy V1 gate must stay closed. The scheduler never
changes repository variables or gates and does not accept caller arguments.
Use the existing shared maintenance lock. Query the read-only ledger under the
receiver UID, reuse next_verified and start only the existing Handoff service.
The existing authoritative claim prevents duplicate execution.

The scheduling lease is NOT a task authorization or a proof of chat approval,
and removing it does not stop an already-running job or close receiver ingress.
For full task revocation the later controller must revoke ingress independently
and handle active jobs. A failed/uncertain handoff is not a successful run.
Installation must verify existing unit/source trust pins and no override drift,
preserve production hold, and test actual multi-job dispatch and revocation.

## Next increment: real host operations

The legacy V1 drops privileges to prp-shell; V1.1 sandbox has no host root
access. Neither is a host-admin facility. Reuse CMS, independent GitHub actor
authentication, nonces, ledger, result transport and Handoff pattern, but
introduce explicit host operation scope and task-level authorization before
privileged execution. A bounded task grant must bind target, privilege scope,
task identifier, issuer, expiry and revocation; per-job nonce/digest remain
mandatory, not an extra human prompt. Add durable logs/status/cancel and
reconciliation without replaying uncertain jobs. Keep host operations separate
from existing sandbox units and protect production deployment authorization at
a trusted boundary that host root cannot override. GitHub owner identity alone
is not independent cryptographic evidence of a chat approval. Do not claim
unrestricted privileged execution or a bypass of release control from this PR.

Acceptance: existing D evidence is reused. Test two distinct fresh sandbox jobs
on one authorized scheduler window, signed results, expiration/revocation,
idle cleanup and production continuity. No repeat of C.1/C.2/D one-shot tests.
