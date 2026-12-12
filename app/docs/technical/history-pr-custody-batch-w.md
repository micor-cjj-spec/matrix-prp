# Historical PR custody — batch W (#249 / #280)

Review-only integration baseline: `daf44bed072a7746bb9d00507a3622b14102a74e`. No workflow trigger, production gate, required check, main/dev ref or deployment configuration is changed.

- #249 `ecabf84c9b9a9520b3f9764a130f8d4ba4412705`: original inventory and six-issue document are exact Git blobs; the original nine-test contract is adapted to current push/impact branch sets, loopback HTTPS handler and strict TLS syntax. The historical source remains at its immutable original ref. The old direct-loopback diagnostic assertion and removal of obsolete triggers are not claimed equivalent: main currently has HTTPS diagnostics and still lists old branches; #323 must review these before closing #249.
- Current inventory covers all 32 CI definitions (34 runtime jobs including two matrix expansions) without skipping any jobs.
- #280 `99c04a5a2a57d6007f32b1c7c92c9c5614062599`: identical pinned SHA-512 was observed in five workflows (CI, legacy-v7 baseline upgrade, populated-v24 upgrade, producer-task MySQL IT, v28 backup-restore). The verifier is a reusable offline candidate, intentionally not wired to the wrapper or workflows; its checksum is inherited from #280, not independently revalidated against the current upstream archive. Fail closed on mismatch. #323 must choose a single verified acquisition path and prove it in CI before retiring fallback coverage. UI/browser changes remain separately open.
- Neither #249 nor #280 may be closed on the strength of this isolated review branch alone. No production acceptance claimed.

## Combined #501 integration

The main OAuth review-video matrix is now three modes; inventory covers 32 job definitions and 35 expanded CI jobs. Contract is added to the existing deployment-gate job. The existing `ci_prepare_maven_3916.sh` already uses the same pinned SHA-512 and the official Apache URL, with bounded download retry and verification before extraction. Retain the standalone historical verifier without introducing a second download path. Historical unresolved trigger, direct-loopback and UI/browser items remain separate; no blanket closure claim.
