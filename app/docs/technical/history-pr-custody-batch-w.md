# Historical PR custody — batch W (#249 / #280)

Review-only integration baseline: `daf44bed072a7746bb9d00507a3622b14102a74e`. No workflow trigger, production gate, required check, main/dev ref or deployment configuration is changed.

- #249 `ecabf84c9b9a9520b3f9764a130f8d4ba4412705`: original inventory and six-issue document are exact Git blobs; the original nine-test contract is adapted to current push/impact branch sets, loopback HTTPS handler and strict TLS syntax. The historical source remains at its immutable original ref. The old direct-loopback diagnostic assertion and removal of obsolete triggers are not claimed equivalent: main currently has HTTPS diagnostics and still lists old branches; #323 must review these before closing #249.
- Current inventory covers all 32 CI definitions (34 runtime jobs including two matrix expansions) without skipping any jobs.
- #280 `99c04a5a2a57d6007f32b1c7c92c9c5614062599`: identical pinned SHA-512 was observed in five workflows (CI, legacy-v7 baseline upgrade, populated-v24 upgrade, producer-task MySQL IT, v28 backup-restore). The verifier is a reusable offline candidate, intentionally not wired to the wrapper or workflows; its checksum is inherited from #280, not independently revalidated against the current upstream archive. Fail closed on mismatch. #323 must choose a single verified acquisition path and prove it in CI before retiring fallback coverage. UI/browser changes remain separately open.
- Neither #249 nor #280 may be closed on the strength of this isolated review branch alone. No production acceptance claimed.

## Batch AD — current-main reconciliation

Base 7935b58884c86fffbf08f0a074ae70c6bc36bccb; original #249 history retained as parent, W review assets copied to existing PR. Current main CI has 32 job definitions and 35 runtime jobs (three PKCE modes, two Keycloak versions). The inventory and assertions are updated accordingly. A PR-only focused workflow runs the actual Node contract; no existing workflow, job gating or production permissions changed. The former direct-loopback diagnostic and historical trigger removal are still distinct proposals; retain their source at original #249, do not override current TLS/proxy/retry behavior. The historical deploy-workflow contract already exists in current main with updated trigger assertion; do not replace it. The original #280 checksum verifier remains offline, not a claim of independent official checksum verification. #280 UI assets still require separate disposition. No actual production operation authorized.

## Batch AQ — engineering regression convergence

The combined #92/#94/#249/#354 candidate adds `frontend-interaction-regressions` to L2 because it runs synthetic Chromium E2E as well as unit tests. Current CI has 33 definitions and 36 runtime jobs; all existing jobs and required status contexts are retained. The inventory is classification only, not an execution bypass or new branch protection rule. The previous inventory and custody document are retained in the original parent. The historical source gate template remains inert (`.example`). No production activation or deployment is authorized.

## Combined #501 integration

The main OAuth review-video matrix is now three modes; inventory at that historical checkpoint covered 32 job definitions and 35 expanded CI jobs; superseded by the Batch AQ 33-definition / 36-job inventory above. Contract is added to the existing deployment-gate job. The existing `ci_prepare_maven_3916.sh` already uses the same pinned SHA-512 and the official Apache URL, with bounded download retry and verification before extraction. Retain the standalone historical verifier without introducing a second download path. Historical unresolved trigger, direct-loopback and UI/browser items remain separate; no blanket closure claim.
