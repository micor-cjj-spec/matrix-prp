# CI/CD V2 candidate consolidation (#323)

## Scope and source custody — 2026-12-12

Candidate is repository/offline review only, based on dev `4397169413cd1c43844c7ac21fddc3016e5dfcba`. This does not authorize any deployment, shared-environment write, credential registration, signer provisioning, or production release. Preserve publication-hold unchanged. No new workflow; reuse CI deployment-gate-tests and existing offline smoke workflow.

| Source | Exact historical HEAD | Disposition |
| --- | --- | --- |
| #449 (includes #447) | `ec9fcc8975c209c916922cba398685f2a0974c50` | Six original source/test/doc paths, with two additional negative intake tests; existing additive CI steps retained. Canonical review lineage; trust store remains empty. |
| #398 | `b70007badf3d2229dc0ed47d13105cd11be50f3c` | Four exact script/test blobs; synthetic tests added to existing CI rather than introducing historical dispatch workflow. Historical fixed ports and resource thresholds are screening only and do not cover the current 23080 ingress; do not run on host without separate authorization and target/pin review. |
| #456 | `94e209301dfbeaf3843e2b77830229ca84410cdd` | Six exact source/test/fixture/doc blobs and exact offline-only workflow additions. Explicit interactive operator adapter is retained for source review, not invoked by CI; its historical image pins must be refreshed and independently reviewed before any live use. |
| #448 | `671657efcc21df270bda574bcfbbd1c5579d683a` | Keep original branch and all four original blobs. Do not introduce competing intake/adapter: historical review found missing #430 witness path, unbound projection artifact digest and insufficient fixed smoke-count binding. Canonical #449 tests cover run/attempt, archive versus ZIP, candidate/images, restore and ordinary-owner/device/cleanup claims; extra fixed-count and duplicate-comment negatives added. Remaining adapter correlation, identity/findings and cross-module signed receipt mapping are follow-up review, not declared resolved. |
| #411 | `1b07b3d7d3aeeef5ebd70242ed4fa6787097ed3a` | Archived review-only four paths remain at exact historical ref; stale snapshot not promoted, validator never represented live state. |

## Evidence boundaries

#396 basic environment delivery completed, runtime running, original full acceptance BLOCKED. Backend c99a7e52c5e8957877435bb3ca07eb7a9365cac1 and Gateway 7c91309e9cc02cd6efc1826fdb6945e5304d81a8 are different source commits. Image config IDs are not OCI manifest digests; neither ZIP nor inner archive digest may substitute for manifest digest. Existing #396 read-only smoke 9 groups/11 checks, browser, dual-owner CRUD, isolated restore and backend rollback are historical evidence with individual target bindings, not a new exact candidate acceptance. Current #449 policy is constrained to its historical witness profile; cannot simply reuse claims for current candidate. #456 advisory output is not authenticated. Do not promote to VERIFIED or LIVE. No trust keys, replay store, remote or actual live execution is introduced by this consolidation.

## Remaining acceptance

1. Validate candidate exact-head/merge-tree CI, all existing offline tests and independent source/security review; do not carry old CI to changed HEAD.
2. Extend current evidence model to distinguish OCI platform manifest digest, image index digest (if applicable), image config digest, Actions ZIP digest and inner release archive digest; verify bytes and exact source/runtime correspondence in an approved isolated exercise.
3. Project S6 runtime and delivery states separately from full acceptance; bind all positive observations to exact candidate, target, evidence type, freshness, signer provenance and independent verification. Reject mixed source, stale, missing or unverifiable evidence. Reuse existing workflow and #323 release governance; no automatic privilege or deploy action.
4. Review historical PR closure only after the preserved source/test candidate is validated and any remaining unique semantics are dispositioned. Do not delete branches. No main/dev merge or live workflow enablement authorized here.

References: #396 closeout and #323 handoff, #448 reconciliation comment 7179743067, #411 archive comment 7654287473.

## OCI descriptor-byte review (follow-up)

The existing release evidence review now optionally includes an offline OCI
descriptor section. The independently reviewed expected policy names the
backend/gateway platform manifest, config digest and optional index digest.
The reviewer supplies ORIGINAL descriptor bytes (not reserialized JSON, a Docker
save manifest, the Actions ZIP, or the inner release archive). Verify each hash,
descriptor size/media type, unique selected platform, config revision label and
rootfs/layer inventory shape. Historical config-only IDs leave this gate missing.
MySQL is separately preserved under the existing database/runtime contract.

Before/after runtime observations are untrusted claims and must explicitly name
the same candidate commit/tree/archive/schema and both service manifest/config
digests. Missing, stale, changed or mixed observations cannot correlate. Byte
integrity does not establish registry origin, actual image layer bytes, build
provenance, live runtime identity, or a real UAT. No new workflow, registry
credential, trusted signer, deploy path or production authorization. A revision
label is a consistency claim, not a signed source attestation. Existing P3.6
review stays BLOCKED/HELD; even complete synthetic input cannot set VERIFIED.

## S6 v2 status projection (follow-up)

The existing build_review optionally accepts a version-2, sanitized operator
observation plus explicit evaluation time. It retains separate basic delivery
status (claim), current and last reported runtime status, full acceptance,
and production release state. The original #411 static blocked-only validator
is not reused as live input. Stale observations cannot assert current running.
Mixed service source commits, missing platform manifest digest, absent build
tree/archive binding, failed Flyway, missing OCI bytes/runtime correlation, or
incomplete business/database/read-smoke evidence produce explicit findings.
A completed basic environment does not make any gate pass. All source trust,
stage verification, production and deployment flags remain false; the output
hash provides only integrity. No workflow, collector activation, signer,
credential, or deployment changes. No current host state is inferred from CI.

## Existing CI artifact descriptor capture

The existing disposable OCI image workflow retains the prior Docker save review
bundle unchanged and uploads a separate, small descriptor evidence artifact.
The collector streams the exact reviewed archives; it never extracts paths or
synthesizes a manifest. If the archive includes an OCI layout, it preserves
the original content-addressed platform manifest/config and optional image
index bytes, verifies hashes/descriptor sizes/selected config ID and revision
label, and records checkout SHA/tree, run/attempt and archive digest. If the
archive is legacy Docker save, the platform manifest remains unavailable.
A partial, corrupt or ambiguous OCI layout fails closed. The layout root index
digest is not a registry index digest; registry manifest digest remains null
even when OCI-layout bytes match. This artifact is CI-only, contains no live
runtime observations, and is not a release approval or a deployment input.
No registry push, new workflow, shared staging modification or production hold
change. Existing archive names and REVIEW-MANIFEST contract remain unchanged.

## #448 adapter reconciliation

Reuse the existing JS P3.6 projector and smoke-case validator rather than the
competing historical adapter. Its new advisory intake output binds the inner
archive digest (never the GitHub ZIP), candidate tree and schema, expected run,
request vs result comments, observation window, and ordinary-account identity
claims; retain all original projection findings. P3.7.1 accepts this optional
pair of separately reviewed run context and normalized claim. Inconsistency
with the operator record, stale time, missing stage identity, wrong artifact
or incomplete ordinary identity cannot be reported as a matching claim.
The existing Python projection validation is shared. Full input is bound into
a new domain-separated digest when this optional review is used. Legacy v1
intake remains advisory and readable. No caller-supplied hash or identity
claim becomes authenticated; no source signature or live gate is granted.
Historical #448 code remains on its original branch; no branch deletion.

## Cross-evidence correlation correction

The combined P3.6 review joins already validated OCI and business-UAT
before/after observations by the same observation time and exact per-service
config digest. The legacy image field is not assumed to be a platform manifest.
Two individually consistent but different observations cannot establish S6
correlation. S6 rechecks the joined time window using its own evaluation clock
and requires the S6 observation to follow the after observation. CI inventory
run mismatch also invalidates the build correlation claim. The joined
sanitized observations are included in the S6 binding; all remain assertions,
not runtime authenticity or release authority.

## Exact exported OCI runtime review

The existing disposable OCI workflow re-reads the actual exported archives and
their original descriptors, confirms exact checkout/tree/run/attempt and inner
archive hashes, removes only the two reviewed tags, then loads those exact
archives. The existing disposable smoke script supports a fixed CI-only archive
mode using the same Compose/health/Flyway/route checks, with backend/gateway
pull disabled and Compose --no-build. Fresh synthetic MySQL and unique
run-attempt project remain isolated. Before/after sanitized container IDs and
config digests must be stable; backend/gateway must match the reviewed config
digests. The separate runtime receipt names the archive/manifest/config hashes,
checkout/tree and run/attempt. It establishes CI-only runtime consistency, not
registry authenticity, actual shared Staging or production authorization.
No deployment package witness, external credential or new workflow is created.
