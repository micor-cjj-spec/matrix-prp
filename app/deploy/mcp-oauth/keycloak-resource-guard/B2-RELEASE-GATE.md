# B2: evidence inventory and no-go until an independent approval

Status as of 2026-10-26: **NO-GO for any shared-Keycloak installation,
public Nginx change, `main` merge or production PRP MCP activation.**
No GitHub Actions artifact, host script, synthetic OAuth client or admin
REST response may replace an explicitly approved live change transaction.

## Owner-governed source integration — scoped policy amendment

**Effective only after explicit Owner adoption of this exact amendment and
its normal protected-branch integration into main. Until then the original
NO-GO above remains authoritative.** This section distinguishes source
integration from installation and live acceptance; it does not authorize an
installation, create an approval receipt, or declare B2 passed.

Matrix PRP is a single-Owner project. For the S (source integration) class
defined in [the MCP solo governance review](UNIFIED-STAGING-SOLO-GOVERNANCE-REVIEW.md),
the authenticated Owner is the sole human decision-maker. A second
independent human approval is not a prerequisite for S-class changes after
this amendment becomes effective. Automated evidence is not represented as
independent human approval. The Owner explicitly accepts the residual
self-review risk. This is not a change to the GitHub ruleset.

S-class scope is limited to source, documentation and CI-only tests whose
integration does not activate new MCP capabilities or change active
authorization, resource routing, production deployment, secret handling,
shared database state or runtime execution authority. A source change that
alters an already enabled security boundary is not automatically S-class
merely because it is merged through GitHub. Verify behavior with the
existing flags and configurations as well as the default-off case.

Before any S-class merge:
- Bind the authenticated Owner's explicit approval to the exact PR, head,
  target branch, operation class and reviewed change scope; reread the
  current approval and PR. General project approval is not a merge request.
- Verify the complete changed-path set and actual behavior, current main,
  exact-head required CI, review findings and applicable branch protection.
  Require all applicable checks, no unresolved objections, no forced push,
  and no bypass. If the base or candidate changes, revalidate before merging.
- Preserve publication-hold.json and existing disabled-by-default
  capabilities. Verify post-merge CI; source acceptance is not production
  or live OAuth acceptance.
- Record actual merge SHA and evidence. Track every outstanding live
  obligation separately; do not close the parent requirement prematurely.

For the policy adoption itself, use a separately explicit Owner decision
on the exact amendment and the normal protected repository review/merge
path; the draft does not self-authorize. No active gate verifier,
installation workflow, credentials or release controller is changed by this
amendment.

**T (test runtime), P (production), and D (data-subject consent) are not
authorized by S-class approval.** All original live B2 controls, including
the existing independently witnessed installation/recovery evidence, remain
in force until a separately adopted and tested replacement applies to that
exact target. The proposed #552 nonproduction controller is not active.
No fabricated legacy receipts, no live Keycloak/Nginx/DB changes, no
production publication, no relaxation of owner isolation or user consent.
For original guard-installation PRs #95/#113 and any actual guard activation,
the original NO-GO and release requirements below remain in force. In
particular, this amendment is not an approval for #533 or #546 to merge,
and does not make any previously missing live evidence unnecessary.

## Technical work already demonstrated

The operator-reported, SHA-pinned script at commit
`c79f6515d2611ce0d77a8901808a01be896242d7`
restored a disposable **101-table PostgreSQL** snapshot and started a
separate Keycloak **26.8.0** with an exact-client configurable
Client Policy SPI. Original **13 OAuth clients** survived unchanged.
Issuer signing public keys matched the active Realm; the audience mapper
was exercised and rolled back. Signed synthetic task-read tokens,
correct-resource refresh, rotation/replay denial, revocation,
foreign/duplicate/blank resource denial and finance-scope escalation
denial all passed. Synthetic user and policies were removed, clone
resources cleaned, V2 HEAD unchanged, script exit 0.

This is **not** evidence of a production ChatGPT OAuth connection.
The restored clone used a synthetic password grant to get its first
refresh token; independently tested Authorization Code + PKCE +
`private_key_jwt` is only CI evidence, not a real ChatGPT session.

## Private restored 13-client **exact-two** rehearsal added — 2026-10-28

Draft PR #113 also contains an improved version of
`verify_restored_realm_spi_clone.sh`, adding a **clone-only** operation
after the original pinned 101-table PostgreSQL snapshot has been restored
into a newly created, internal-network Keycloak/PostgreSQL pair. It uses
the immutable reviewed `review_exact_client_registrations.py` source
at `602e2e6a91a2b072fc9f025272081c2f5c04376c` and requires **exactly
13 preserved original clients**, rather than CI's 13 synthetic legacy
fixtures. It will refuse to proceed if either official target client
already exists.

In the private clone, it proposes and verifies exactly
`https://chatgpt.com/oauth/client.json` and `prp-first-party-link`,
including exact HTTPS redirects, PKCE S256, JWKS, grant restrictions,
optional task-only/offline scopes, and exact resource audience; checks
the original 13 full Admin-client representations, all scope records,
and original policy/profile documents for drift; deletes the two
clone additions in a `finally` section and checks everything has
returned to its original state. The operator's production/staging
Keycloak network and database are **never mutation targets**.
The existing clone script also destroys only its own temporary
containers, network, volume and private files when the rehearsal ends.

**Verified in GitHub Actions on 2026-10-28:** static script and three
Python heredoc syntax checks, plus four offline simulation tests that
execute the actual extracted Python block against a no-network fake
13-client Admin API (two successful creates/deletes; failure after
first create must roll back; cardinality drift must fail before write).
The existing disposable Keycloak 26.8.0/26.8.1 smoke tests remain green:

- [Keycloak disposable CI #40655771523](https://github.com/micor-cjj-spec/matrix-prp/actions/runs/40655771523) — SUCCESS, both versions
- [Offline CIMD/security contract #40655771468](https://github.com/micor-cjj-spec/matrix-prp/actions/runs/40655771468) — SUCCESS

**Evidence boundary:** this improved restored-snapshot **host** script
has **NOT been run against the user's actual historical PostgreSQL
dump in this turn**. GitHub CI only executes offline fake-API tests and
separately runs fresh ephemeral synthetic client environments.
No fresh current-Realm snapshot or independent restore attestation
has been obtained, and neither receipt is generated by this test.
The historical dump hash was `PASS` in a prior host read-only run;
`approved_install` and `fresh_b2_restore` remain `MISSING`.
This additional rehearsal is NOT release approval, and does not
authorize a shared-Keycloak install, Nginx change or production PRP
migration. The altered host script may be used only after the
responsible operator separately reviews the exact source commit,
host/resource impact and isolation/rollback contract.

## Operator-executed historical backup clone acceptance — 2026-10-28

**This previously proposed clone rehearsal has now actually run successfully**
on `micor-server`, using the immutable Git source at
`d81826cfaed2e31d5028940fa79f488ca35cb2e2`
(`verify_restored_realm_spi_clone.sh`). The user supplied complete
terminal output, including the final sentinel and an overall exit code
of zero:

| Operator-reported actual check | Actual result |
| --- | --- |
| Host JDK21 / Maven compile | `PASS`; selected existing PRP JVM |
| SPI candidate security JUnit and structure | `PASS` / `PASS` |
| Candidate JAR SHA256 | `ccce0bbdd0f258032b12531698a4da469c48d907550d0457620054d84ff97315` |
| Private PostgreSQL restore | `RESTORED_TABLES=101` |
| Private Keycloak startup / OIDC | `CLONE_KEYCLOAK_READY=YES`; `RESTORED_OIDC_HTTP=200` |
| Restored signing public JWKS versus active Realm | `RESTORED_SIGNING_PUBLIC_JWKS_MATCH_LIVE=YES` |
| Original client inventory | `CLONE_EXISTING_CLIENTS=13` |
| Existing audience mapper repair + rollback | both `PASS` |
| Exact two additional clients in **historical restored clone only** | `RESTORED_13_CLIENT_EXACT_TWO_CREATES=PASS_PRIVATE_CLONE_ONLY` |
| Exact two-client rollback | `RESTORED_13_CLIENT_EXACT_TWO_ROLLBACK=PASS_PRIVATE_CLONE_ONLY` |
| Original 13 client identity and policy preservation | `CLONE_ORIGINAL_13_CLIENTS_UNMODIFIED=YES`; `CLONE_RESTORED_13_CLIENT_INVENTORY_PRESERVED=YES` |
| Client policy SPI / synthetic signed resource JWT / refresh rotation | `PASS` |
| Wrong resource, privileged scope, token replay and revocation controls | `PASS`; missing resource was `REJECTED` |
| Restore of temporary clone Realm settings, policy and users | `PASS` |
| Live Keycloak change | `ACTIVE_REALM_CHANGED=NO` |
| Cleanup of isolated clone container/network/volume | `CLONE_CLEANUP_RESOURCE_STATUS=0` |
| Script success | `CLONE_SCRIPT_EXIT_STATUS=0`; outer `RESTORE REHEARSAL COMPLETE` |
| Authorized independent recovery acceptance | **NOT COMPLETED**; `B2_RECOVERY_GATE=NOT_COMPLETED` |
| B2 receipt generated | **NO**; `RESTORED_EXACT_CLIENT_B2_RECEIPT=NOT_ISSUED` |

This demonstrates **successful operator execution against the exact
pinned historical PostgreSQL backup**; it substantially exceeds synthetic
CI testing. It does **not** prove that the **present** active Keycloak
database and signing material have been freshly captured/restored since
the snapshot, nor constitute an independently approved B2 receipt.
The previous separate inventory reported both
`approved_install=MISSING` and `fresh_b2_restore=MISSING`.
These stay blocked unless actually changed by the original authorized
approval and recovery controllers. No ephemeral CLI test should issue,
forge, copy or backdate those receipts.

**Next release dependency** is an independently witnessed fresh backup
and restore of the *current* test Realm and corresponding signing state,
a scoped G0/B2 change authorization, and a reviewed live policy/route
baseline. Only then may an authorized operator register the two exact
clients, with post-change genuine ChatGPT OAuth, PRP owner linking and
`prp_tasks_list` acceptance. Production PRP V24, Nginx and current
test Realm have not been changed by this rehearsal.

## New current-Realm PostgreSQL backup candidate — source only (2026-10-28)

The exact historical 101-table / 13-client clone rehearsal passed,
but **its historical snapshot cannot establish fresh recovery of the
currently running Realm**. The next necessary evidence is a new,
time-specific, confidential backup of the current *test* Keycloak DB,
followed by independently supervised isolated restore and signing
key verification. It must not touch PRP production MySQL.

Draft PR #113 now contains
`app/deploy/mcp-oauth/keycloak-resource-guard/capture_current_keycloak_review.sh`.
This is an **operator-opt-in, backup-only** candidate, not an installer.
The script refuses any invocation other than `--capture-current`,
requires authorized root, running PRP + expected test Keycloak and
PostgreSQL containers, a known PostgreSQL container image, a root-owned
non-group-writable backup parent, at least 2,000,000 KiB available RAM
and 15,000,000 KiB disk. It creates an unpredictable **new directory**
under `/root/prp-mcp-backups` with root-only permissions (0700), runs
`pg_dump -w -Fc` against the container's actual configured DB role and
database without exposing either name or credentials, parses the result
with `pg_restore --list`, verifies `PGDMP` and file mode 0600, then
outputs only the file path, SHA256 and byte count. On an incomplete
capture it attempts to remove only its own temporary output and fails
closed. No input from another untrusted database or file is accepted.

The dump is sensitive and should **remain on the operator's encrypted,
access-controlled machine/approved backup storage**; never attach or
upload its bytes to GitHub issues, PR comments or ChatGPT. The dump
includes Keycloak data such as users, identity material and possibly
private signing keys. Access is restricted even though its SHA256 is
not a secret. Review operational overhead and retention under the
original change process.

**Remaining requirements even after this capture reports success:**
the generated dump is not an independently verified *restore*, does
not prove that restored Keycloak signing keys and clients match the
live realm, cannot attest live session/token continuity, and does not
generate `fresh-b2-restore.safe.json` or
`approved-install.safe.json`. Both original independent approvers
and original gate validators remain mandatory before any Realm client
registration or Nginx change. An operator must separately approve
the bounded backup operation and the later private restoration; do
not treat this repository artifact or CI as such authorization.

## Actual current test Realm snapshot CAPTURED — 2026-10-28

The operator executed SHA-pinned opt-in `capture_current_keycloak_review.sh`
at `2496c9bc3eab4f45e26943af002a4096058586e2` on `micor-server`.
It completed with these **operator-observed**, non-secret receipt facts:

| Check | Result |
| --- | --- |
| `CURRENT_KEYCLOAK_BACKUP` | `CAPTURED_AND_ARCHIVE_PARSED` |
| `BACKUP_BYTES` | `268204` |
| `BACKUP_SHA256` | `52b67c64a8e37679cd5b3999057cd035b2c198ce6e57cf4a7dcbcc494a45e8bd` |
| Private root-only backup file | `/root/prp-mcp-backups/keycloak-current-review-ET1EMnba/keycloak-current.dump` |
| Capture outer shell | `BACKUP CAPTURE COMPLETE` |
| Current backup **restored** | **NO** |
| Current-signing-key clone parity | **NO** |
| B2 receipts / deployment permission | **NO / NO** |

This source-verified current archive is stronger evidence than the
previous historical `snapshot-4G42atvf` alone, but `pg_restore --list`
is a **parse test, not a recovery**. The dump contains sensitive
Keycloak user/identity/signing data. Leave it on its protected server
or approved private backup storage; never upload the dump itself to
GitHub, ChatGPT or other public systems.

The historical-restored-clone verifier now supports opt-in
`--current-snapshot`, pinned to **exactly** the current path and digest
above; it rejects non-private permissions/symlinked parent and
unsupported paths/flags before any Docker creation. It retains
the existing immutable historical mode and uses the prior isolated
Docker namespace, 13-client preservation checks, two exact create
and rollback tests, issuer signing JWKS parity, and cleanup controls.
This is a **private technical rehearsal**, not an independently signed
fresh B2 recovery receipt. It must be run and reviewed separately,
and may reveal new drift from the old historical snapshot.

**All original gate outputs remain authoritative:** neither
`approved-install.safe.json` nor `fresh-b2-restore.safe.json`
was issued by this archive capture. Even if current-snapshot clone
later reports PASS, G0/B2 stay NO-GO until the original approvers and
independent controllers accept the actual recovery and install
transaction. No active client installation or live PRP changes
follow from the stored backup alone.

## Current snapshot recovery technical result — PASS (operator-reported 2026-10-28)

**Supersedes prior sections stating that the current snapshot was captured
but not restored.** The operator subsequently ran the exact
`--current-snapshot` clone script at
`cf8471cc70493d45b81115add5f32970fff6871e`. Actual PostgreSQL
restoration: **101 tables**; recovered Keycloak **OIDC 200** and public
signing JWKS match active; original **13 clients** preserved; exactly
two reviewed OAuth clients created and rolled back in the **isolated
clone only**; full synthetic refresh/resource/security checks passed;
cleanup `0`; script exit `0`. No active Realm was modified.

See [full current-snapshot technical acceptance record](CURRENT-KEYCLOAK-RESTORE-TECHNICAL-ACCEPTANCE-20261028.md)
for exact operator output labels, source SHA, backup SHA, and evidence
boundaries. This is **actual current-snapshot technical restoration**,
not merely the historical rehearsal or CI synthetic fixture.

However `B2_RECOVERY_GATE=NOT_COMPLETED`,
`RESTORED_EXACT_CLIENT_B2_RECEIPT=NOT_ISSUED`, and the last inventory's
`approved_install=MISSING` / `fresh_b2_restore=MISSING` remain
unchanged. **No independent sign-off or release authorization resulted
from this technical pass.** The authorized original reviewer should
evaluate and attest this evidence as applicable; the assistant must
not invent or submit receipts. Do not repeat the same restore loop
without a new review requirement or observed drift.

## B2 independent installation / recovery evidence

The pre-existing operator gate expects the following named receipts
**on the host**, both last reported missing; these exact paths follow
`app/deploy/mcp-oauth-stage/README.md`:

- `/root/prp-mcp-cimd-stage-b/host-guard/approved-install.safe.json`
- `/root/prp-mcp-cimd-stage-b/host-guard/fresh-b2-restore.safe.json`

Never generate, copy, reuse or invent receipts to make the guard pass.
Only the actual independent installer/recovery reviewer or approved gate
should supply them after authentic approval and recovery verification.
File presence, permissions, and timestamps do not independently prove
provenance, scope, freshness or acceptance. A prior recovery run on an
ephemeral Realm **does not auto-issue** a B2 recovery receipt.

`b2_evidence_inventory.py` checks only lstat metadata for the two
specific expected files, their parent directory and the known backup
artifact. It refuses symlinks and unsafe metadata but **always** says
`deployment_permitted: false` and
`b2_authorization: BLOCKED_UNTIL_INDEPENDENT_REVIEW`, even when both
files are present. It never opens their contents, prints credentials,
writes JSON, alters Nginx, reads the live Realm or contacts MySQL.
The CI tests verify no fake file can change that decision.

### Operator-only read-only command (after review)

Use a pinned GitHub commit from PR #113, keeping the V2 worktree as-is:

```sh
V2=/root/matrix-prp-mcp-v2-staging
PIN=REPLACE_WITH_VERIFIED_FULL_PR113_HEAD
FILE=app/deploy/mcp-oauth/keycloak-resource-guard/b2_evidence_inventory.py
git -C "$V2" fetch --no-tags origin test/mcp-authcode-privatejwt-refresh-20261024
test "$(git -C "$V2" rev-parse FETCH_HEAD)" = "$PIN"
git -C "$V2" show "$PIN:$FILE" | python3 -
```

The output is a read-only inventory; **it is not an install approval**.
Do not post receipt contents or secrets to GitHub. If the receipts remain
missing or have unsafe permissions, stop. Do not execute any live
Keycloak Admin REST write or Nginx reload.

## Remaining independent release gates

1. Verify actual B2 change authorization and a separate freshly completed
   recovery gate using their original approver and signing/provenance
   checks; no automatic conversion of clone CI into approval.
2. Review exact candidate JAR SHA, policy targeting, `client-attributes`
   condition and the mapper diff; document restore and *reversible*
   downgrade on the active test Realm, with 13-client safety checks.
3. Review exact public DNS/TLS, Host/SNI/Authority, Nginx allowlist
   (only the necessary `/api/mcp/clients/pairing` and identity-link
   routes, not `/api/**`), canonical resource and issuer metadata.
4. Separately confirm this ChatGPT account is entitled to configure the
   custom MCP connection, the actual callback and registration method,
   and that its real refresh request is compatible with the authorization
   server resource policy; do not assume behavior from synthetic clients.
5. Real owner-authorized PRP test-user pairing, authenticated read-only
   `prp_tasks_list`, wrong-user denial and revocation. Keep write tools
   disabled, do not merge Draft PR #95/#113 or deploy production until
   a separate explicit release decision.

## Latest V2 raw-URI candidate handoff — 2026-10-27

The operator-reported persisted candidate at
`/root/prp-mcp-cimd-stage-b/review-only-v2-guard-20261027-rawuri-01`
passed its fixed-SHA256, isolated Nginx syntax and loopback-only
HTTP/TLS matrix. The new review-only test-vhost SHA256 is
`9210c70352be9633bb72de18bb803c72b4629cfa173dd8667d8d091420bbbbfc`;
the companion main-vhost review SHA256 is unchanged at
`da227c0f6be8c9342d8830cbbe2e76372e4083bff51768c490a0e60c6b18828b`.
These are **not** the old guard-only test-vhost hashes and **not** an
installed six-file active Nginx inventory.

For evidence boundaries, a prechange/postchange acceptance matrix,
rollback hazards, unresolved public-network tests, actual OAuth gates and
the required independent G0–G4 decisions, see
[`V2-RAW-URI-INDEPENDENT-CHANGE-REVIEW-20261027.md`](V2-RAW-URI-INDEPENDENT-CHANGE-REVIEW-20261027.md).
The latest B2 read-only inventory still reports **both independent
receipts missing**. No new signed approval, policy install, original
controller reconciliation or B2 authorization follows from these tests.

This document deliberately provides **no installation command**.
