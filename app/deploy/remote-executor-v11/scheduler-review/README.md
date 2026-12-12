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

## E.2 offline admission implementation

`task_grant.py` implements the signed grant envelope, exact target/task/scope binding, local policy intersection, immutable grant identity, atomic job/nonce reservation and quota, expiry and durable revocation. It does not install an approval key, attach to live ingress, perform host commands or cancel running jobs. The signature tests mock the verifier; real CMS uses the existing pinned-signature verifier and must be exercised with a separately provisioned approval key before live acceptance. A trusted ingress must bind the independently authenticated job manifest to the admission record, and the host dispatcher must recheck revocation and expiry at claim. The local allowlist is independent of the grant and must exclude release-lock management and production deployment. A one-time approved scope may authorize multiple jobs without a new interactive prompt for each. Grant issuance and authenticated request integration remain separate work.

The scheduler additionally reuses the exact C.2 runtime file and unit pins, checks receiver/worker account idleness and absence of the handoff socket, and fails closed on pin drift. These checks complement the existing cooperative maintenance lock; they do not authorize host operations.

## E.2/E.4 durable admission-to-claim lifecycle (offline)

The same trusted local database now atomically binds a grant reservation to the actual canonical manifest and job, records lifecycle transitions, rechecks current local policy, expiry and revocation at claim, and denies reclaims. Legacy admission-only records cannot be dispatched. Cancel/revoke of queued jobs is terminal; running jobs become CANCEL_REQUESTED, not CANCELLED until the trusted runner confirms reaping. Uncertain results remain terminal for dispatch. The API is not an exposed endpoint: actual ingress identity verification, local storage permissions, production release separation, runtime process cancellation and signed result transport must be connected and tested before use. Host manifest admission accepts only exact scoped operations, not arbitrary shell. This increment does not add a live host execution path.

## E.3 initial fixed host adapter (review-only)

`host_ops.py` binds the durable host claim to a fixed independent local policy.
It implements host.info (kernel/architecture, no hostname), selected exact
remote-executor unit status, and restart of **only** a dedicated pinned
nonproduction canary unit that runs /usr/bin/true under a dynamic unprivileged
identity. The reviewed unit is not installed or enabled. The adapter has no
CLI, SSH entrypoint, sudoers rule, arbitrary executable/path/args or production
mutation capability. The controller must independently authenticate the ingress,
use a private GrantStore, and provision the approval pin; the actual integration
and installation are not included. Unit pin and current grant authorization
are checked before a mutable call. A restart timeout or uncertain manager
result is recorded as RECONCILE_REQUIRED, not retried or marked cancelled.
Revocation between claim and launch blocks the side effect; revocation after
launch is cancellation intent and does not undo an external side effect.
Lifecycle events support bounded pagination, not process stdout/stderr.
Tests use an actual read-only local uname and mocked systemctl, not target
host acceptance. No production deployment or arbitrary root command is approved.

## E.2/E.3 authenticated host task transport candidate

The review-only host_task_transport module composes existing CMS primitives,
independent GitHub Owner metadata checks, a separately signed task grant,
actual job admission, durable request replay claims, scoped cancellation and
signed/encrypted result queries. The new command namespace is deliberately
not wired to any live workflow, SSH service or production listener. It is
host-only and constrained by the existing fixed canary/read policy. The
controller must install trusted private storage, separate identities and
local authorization, then receive separate review and target acceptance.
A request consumed before a crash is not retried; fresh status requests
reconcile the known job ID. A fresh owner-authenticated query can retrieve a
terminal result after grant expiry or revocation without authorizing a job.
Tests exercise real OpenSSL CMS with ephemeral independent keys and fixture
GitHub records, including actual local read-only host info. No network access,
real credentials, target deployment or privileged production service restart.
