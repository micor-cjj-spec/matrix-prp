# Historical UI V2 pinch-zoom integration QA #364 — source custody only

Original 213cc003d246e0fbecae2e4e10405b6578cb584e; baseline 7935b58884c86fffbf08f0a074ae70c6bc36bccb. All 75 changed paths inventoried: 37 exact in main and 38 differing/missing blobs preserved byte-for-byte as inert .example attachments. The actual three runtime zoom changes (index.html, global main.css and main.ts) are EXACT in main. Current feature-preservation and chat-layout regression tests retain zoom permissions, safe-area viewport, negative controls and 16px input safeguard, plus newer zoom-normalized keyboard/panning tests. The old broad Chromium/WebKit screenshot runner is absent in main and retained explicitly, not installed or claimed equivalent; the current focused UI browser test remains untouched. The old composite carries historical Health V30, OAuth, CI and collaboration changes; do not reintroduce stale versions or treat this snapshot as a candidate for execution. #381 retains physical-device G1/G2 checklist. #262 owns actual iPhone and release acceptance; #260 owns health release; #396 basic delivery scope is completed, original full acceptance remains blocked. No new deployment or approval, no existing workflow, source, state, permission or production hold change. This archive is a proposed disposition, not a claim all historical behaviors are implemented.

| Original path | SHA | Disposition |
|---|---|---|
| `.github/workflows/ci.yml` | `09cbcce026b8280651440dd6f28865c6886b37fd` | `app/docs/technical/history-ui-v2-zoom-364/.github/workflows/ci.yml.example` |
| `.github/workflows/health-v2-stage-readiness-review.yml` | `86c1807071b282b01d089560024646ac1dec71f3` | `app/docs/technical/history-ui-v2-zoom-364/.github/workflows/health-v2-stage-readiness-review.yml.example` |
| `.github/workflows/ui-v2-chromium-smoke.yml` | `bd49425b2ab08b27ce76ddbc3fe70cdfd2a2dbbc` | `app/docs/technical/history-ui-v2-zoom-364/.github/workflows/ui-v2-chromium-smoke.yml.example` |
| `.github/workflows/ui-v2-source-acceptance.yml` | `8d1008bd4b8411f9ce7410da42e185a75a8076c7` | `app/docs/technical/history-ui-v2-zoom-364/.github/workflows/ui-v2-source-acceptance.yml.example` |
| `.github/workflows/wellness-v29-backup-restore-v30-review.yml` | `e48560e998d1a52054ae1b0a5c3692f85609c508` | `app/docs/technical/history-ui-v2-zoom-364/.github/workflows/wellness-v29-backup-restore-v30-review.yml.example` |
| `app/backend/mvnw` | `8692122e24b9ca8eefb9f6c7e3dbd1bc659cbd1e` | `app/docs/technical/history-ui-v2-zoom-364/app/backend/mvnw.example` |
| `app/backend/src/main/java/com/matrix/prp/wellness/WellnessAiDraftService.java` | `b64b25a565f2379756e53876c906d8889ece6018` | `exact in main` |
| `app/backend/src/main/java/com/matrix/prp/wellness/WellnessController.java` | `23abc68d9e2ba11b4bb7d1fa587a5bed822705a0` | `exact in main` |
| `app/backend/src/main/java/com/matrix/prp/wellness/WellnessLabelVerificationController.java` | `03e2c48540ae614bb39c57ffd14d218d369550ca` | `exact in main` |
| `app/backend/src/main/java/com/matrix/prp/wellness/WellnessLabelVerificationService.java` | `e06ff3dac5fbc3e5ab4096f0903ce288f6de42b9` | `exact in main` |
| `app/backend/src/main/java/com/matrix/prp/wellness/WellnessMealBatchIntent.java` | `60446254995e5ba62bc17635a0a5142887cf0c9e` | `exact in main` |
| `app/backend/src/main/java/com/matrix/prp/wellness/WellnessModels.java` | `f44d96fdd1fd9d1f920da6e32a3e2b9552997bde` | `exact in main` |
| `app/backend/src/main/java/com/matrix/prp/wellness/WellnessNutritionDetailsController.java` | `5f0df96353d5a67f2af454c7c49662b0731f729e` | `exact in main` |
| `app/backend/src/main/java/com/matrix/prp/wellness/WellnessNutritionDetailsService.java` | `c63edf29eb1306a577ca53e8816417f462eb4c98` | `exact in main` |
| `app/backend/src/main/java/com/matrix/prp/wellness/WellnessNutritionEvidence.java` | `b2a2583d51fc49eabbee30b6e1a584f132a3f26c` | `exact in main` |
| `app/backend/src/main/java/com/matrix/prp/wellness/WellnessService.java` | `dcf641d6981a3477fe37b277a76dd960b984c6cf` | `app/docs/technical/history-ui-v2-zoom-364/app/backend/src/main/java/com/matrix/prp/wellness/WellnessService.java.example` |
| `app/backend/src/main/resources/db/migration/V30__wellness_analysis_details.sql` | `7d3083c084df531165301b90e75c6adb2dcd9e46` | `exact in main` |
| `app/backend/src/test/java/com/matrix/prp/FlywayMigrationIT.java` | `3d6173289c640a04cccd2d406ee2f12cccdfc5d4` | `app/docs/technical/history-ui-v2-zoom-364/app/backend/src/test/java/com/matrix/prp/FlywayMigrationIT.java.example` |
| `app/backend/src/test/java/com/matrix/prp/FlywayV28ToV29IT.java` | `247da7a240d43311788199e702538d6c889fa780` | `exact in main` |
| `app/backend/src/test/java/com/matrix/prp/IsolatedV28BackupRestoreMcpV29IT.java` | `4d5044d7eb7c4e23c0da7d7d22fa16873c778c71` | `exact in main` |
| `app/backend/src/test/java/com/matrix/prp/IsolatedV29BackupRestoreWellnessV30IT.java` | `60cc56e9a05021a6d312bb1976c5d8a8c0434c76` | `app/docs/technical/history-ui-v2-zoom-364/app/backend/src/test/java/com/matrix/prp/IsolatedV29BackupRestoreWellnessV30IT.java.example` |
| `app/backend/src/test/java/com/matrix/prp/McpWellnessDatabaseIT.java` | `c42c7d93f5bbb9bb0c1ad15a97477e33a175cc9e` | `app/docs/technical/history-ui-v2-zoom-364/app/backend/src/test/java/com/matrix/prp/McpWellnessDatabaseIT.java.example` |
| `app/backend/src/test/java/com/matrix/prp/WellnessDatabaseIT.java` | `fe6f4106858e81b1beb1a870f825561f8cf0b802` | `app/docs/technical/history-ui-v2-zoom-364/app/backend/src/test/java/com/matrix/prp/WellnessDatabaseIT.java.example` |
| `app/backend/src/test/java/com/matrix/prp/mcp/McpWellnessV2NutritionBoundaryTests.java` | `21f43c558169d41ddd43cacd89b1f8eb06ab8950` | `exact in main` |
| `app/backend/src/test/java/com/matrix/prp/wellness/WellnessMealBatchFlowTests.java` | `66a36eec520e3d44d888eda98dc09a074c588cf9` | `app/docs/technical/history-ui-v2-zoom-364/app/backend/src/test/java/com/matrix/prp/wellness/WellnessMealBatchFlowTests.java.example` |
| `app/backend/src/test/java/com/matrix/prp/wellness/WellnessMealBatchIntentTests.java` | `210fd4a140a06e3b8f8169e84cc6cfe5d74422b8` | `exact in main` |
| `app/backend/src/test/java/com/matrix/prp/wellness/WellnessNutritionDetailsServiceTests.java` | `f374b0ff608756bb185b77de81b4664a88f51a19` | `exact in main` |
| `app/backend/src/test/java/com/matrix/prp/wellness/WellnessNutritionEvidenceTests.java` | `ceb864575dd50429d4f6aba093bdbb69f0a21b5a` | `exact in main` |
| `app/config/mcp-capabilities.json` | `64f2a13abc140a5e46e5c95fb4e1ba9d8275d4da` | `app/docs/technical/history-ui-v2-zoom-364/app/config/mcp-capabilities.json.example` |
| `app/deploy/health-v2/README.md` | `50bce4eccbcdf552e820029fe7718537e64ac561` | `app/docs/technical/history-ui-v2-zoom-364/app/deploy/health-v2/README.md.example` |
| `app/deploy/health-v2/readiness_audit.py` | `fa4babfe7132974c32c9078e8e8eb02d29ebb938` | `app/docs/technical/history-ui-v2-zoom-364/app/deploy/health-v2/readiness_audit.py.example` |
| `app/deploy/health-v2/test_readiness_audit.py` | `78e751e0f598ce5f2637c3d01de740ae989c594d` | `app/docs/technical/history-ui-v2-zoom-364/app/deploy/health-v2/test_readiness_audit.py.example` |
| `app/deploy/mcp-oauth/ci_browser_pairing_flow.py` | `748f7c91ec61c27059238e93a0c34c881aec715b` | `app/docs/technical/history-ui-v2-zoom-364/app/deploy/mcp-oauth/ci_browser_pairing_flow.py.example` |
| `app/deploy/mcp-oauth/ci_first_party_link_e2e.py` | `b4ef897a793fdd7a115d9211519e3a3180b22780` | `app/docs/technical/history-ui-v2-zoom-364/app/deploy/mcp-oauth/ci_first_party_link_e2e.py.example` |
| `app/deploy/mcp-oauth/ci_pkce_browser.py` | `11f38afc0cb42a3e776dec802bfc797064af0ffb` | `app/docs/technical/history-ui-v2-zoom-364/app/deploy/mcp-oauth/ci_pkce_browser.py.example` |
| `app/deploy/mcp-oauth/ci_signed_code_refresh.py` | `5126c18dfd2c051a49cfdf22b1cd6631d1500e23` | `app/docs/technical/history-ui-v2-zoom-364/app/deploy/mcp-oauth/ci_signed_code_refresh.py.example` |
| `app/deploy/mcp-oauth/test_ci_callback.py` | `2850de1865d32ce3a029faa939f93c3ab8fc3e4d` | `app/docs/technical/history-ui-v2-zoom-364/app/deploy/mcp-oauth/test_ci_callback.py.example` |
| `app/deploy/mcp-oauth/test_full_e2e_ci.sh` | `380b97e0b3d9e23c1a9f0f2bd6bffa61ce19fdec` | `app/docs/technical/history-ui-v2-zoom-364/app/deploy/mcp-oauth/test_full_e2e_ci.sh.example` |
| `app/deploy/mcp-production-health/ci_health_backend.py` | `220ff58e3e4146e7583a98f7b9a0adcdae5a469e` | `app/docs/technical/history-ui-v2-zoom-364/app/deploy/mcp-production-health/ci_health_backend.py.example` |
| `app/deploy/mcp-staging/ci_verify_container_images.sh` | `48c5b8c2f2014713238a68dea6e3a13585d591a4` | `app/docs/technical/history-ui-v2-zoom-364/app/deploy/mcp-staging/ci_verify_container_images.sh.example` |
| `app/deploy/mcp-staging/review_production_flyway_history.py` | `6d150f47e12cf268d42478a7565ed3295ab518e6` | `app/docs/technical/history-ui-v2-zoom-364/app/deploy/mcp-staging/review_production_flyway_history.py.example` |
| `app/deploy/mcp-staging/test_review_production_flyway_history.py` | `2e704d2cfe5708c56b7146a6e0c4e16218616740` | `app/docs/technical/history-ui-v2-zoom-364/app/deploy/mcp-staging/test_review_production_flyway_history.py.example` |
| `app/deploy/mcp-staging/test_verify_oci_migration_jar.py` | `257a597d5aec3229e040143477fd8b3f915b9f6e` | `exact in main` |
| `app/deploy/mcp-staging/verify_oci_migration_jar.py` | `d8a930a955da553f515165112b946cd4cf271251` | `exact in main` |
| `app/deploy/migration-policy.json` | `af424751416d665a6304381e7546e1f8fc4a5b49` | `exact in main` |
| `app/docs/PRP-UI-V2-QUIET-INTELLIGENCE.md` | `006edd2b1b98f17c639c2007c9192de3d9fc5440` | `exact in main` |
| `app/docs/ai-notes/2026-11-13-wellness-v2-source-data-design.md` | `2200019469cc71d900dae14ddb4fc1f456fe6793` | `app/docs/technical/history-ui-v2-zoom-364/app/docs/ai-notes/2026-11-13-wellness-v2-source-data-design.md.example` |
| `app/mobile/src/pages.json` | `4cddc987e6fb211770109d644daef90327685ca8` | `exact in main` |
| `app/mobile/src/pages/ai/index.vue` | `b18f74ac32bef393e6487a2596926bb64ae9f0b2` | `exact in main` |
| `app/mobile/src/pages/video/index.vue` | `0bd984d4b4e59f2cf03a319dece3b28f4be2d384` | `exact in main` |
| `app/mobile/src/styles/main.css` | `8bd06fb9c7c232d46aa39e61a62c2d450f4f86b5` | `exact in main` |
| `app/scripts/dev-collab/core.mjs` | `044202613fa14cfe299a7c816aa4a559f1b89ecd` | `app/docs/technical/history-ui-v2-zoom-364/app/scripts/dev-collab/core.mjs.example` |
| `app/scripts/dev-collab/core.test.mjs` | `a7803c252cf0422926ad98aabbc20111d1b51955` | `app/docs/technical/history-ui-v2-zoom-364/app/scripts/dev-collab/core.test.mjs.example` |
| `app/scripts/ui-v2-feature-preservation.test.mjs` | `8329dfa0725c3bd197940433268a3dc6b1b7e516` | `app/docs/technical/history-ui-v2-zoom-364/app/scripts/ui-v2-feature-preservation.test.mjs.example` |
| `app/scripts/ui_v2_browser_smoke.py` | `a5652c21d540270e55e82239915a5e534e75a64b` | `app/docs/technical/history-ui-v2-zoom-364/app/scripts/ui_v2_browser_smoke.py.example` |
| `app/web/index.html` | `101f3efd0e77c46cf01e368ab2c9e6e4982adfa4` | `exact in main` |
| `app/web/package.json` | `6f227f3911f9a1bb21bf05f7c9324315898d1a8b` | `app/docs/technical/history-ui-v2-zoom-364/app/web/package.json.example` |
| `app/web/scripts/chat-session-layout.test.mjs` | `fdd4d7f9dc61c6daccc820c54d3eacee682927ae` | `app/docs/technical/history-ui-v2-zoom-364/app/web/scripts/chat-session-layout.test.mjs.example` |
| `app/web/scripts/meal-photo.test.mjs` | `5b5a9bb3944336d0784103687e70e85d5351ccd2` | `exact in main` |
| `app/web/scripts/wellness-date.test.mjs` | `5cb8c0f869d814d37217c8c5da8dcaa15e45bdfe` | `app/docs/technical/history-ui-v2-zoom-364/app/web/scripts/wellness-date.test.mjs.example` |
| `app/web/src/api/wellness.ts` | `5d7781acf526a795cc116add9a6dbf580c9ae541` | `exact in main` |
| `app/web/src/components/wellness/MealPhotoPrivacyEditor.vue` | `821a48f9b925dc87e5033da9a8f60b025c9f46f7` | `exact in main` |
| `app/web/src/components/wellness/WellnessAiRecorder.vue` | `6333e4e31b0ed62a83e408c6f38b544ef61bcad2` | `app/docs/technical/history-ui-v2-zoom-364/app/web/src/components/wellness/WellnessAiRecorder.vue.example` |
| `app/web/src/layouts/AppLayout.vue` | `9e80f4f9f52c31cf5ece2c9c07efaafc3e6ff7d9` | `app/docs/technical/history-ui-v2-zoom-364/app/web/src/layouts/AppLayout.vue.example` |
| `app/web/src/main.ts` | `b23c1478452765a12800564799c2e59dae0b9e35` | `exact in main` |
| `app/web/src/styles/main.css` | `21e47602d2eda664886d376b953986bfc4f9d5a0` | `exact in main` |
| `app/web/src/styles/quiet-intelligence-modules-v2.css` | `e84f8915a58b8a83bd900aefc6fa73010f71e3f9` | `exact in main` |
| `app/web/src/styles/quiet-intelligence-v2.css` | `b1d4d8376b6661dc57dbbe3e0f9652181b0a34c1` | `exact in main` |
| `app/web/src/utils/mealPhoto.ts` | `e0a9c1de70ab91bd14ddbc62aee96ef94a6b13e7` | `exact in main` |
| `app/web/src/utils/wellnessDate.ts` | `48abce75bd37afdced35f4ec045883412d573129` | `exact in main` |
| `app/web/src/views/AppsView.vue` | `07bbe4c447718ed29dd785caa2f1a0239097faf0` | `exact in main` |
| `app/web/src/views/ChatView.vue` | `17f275ade96303cd8198fb57580ecb7c6fae9728` | `exact in main` |
| `app/web/src/views/DashboardView.vue` | `f0c7c41d1bee77ae892a4e2695b03f5c9e689c86` | `app/docs/technical/history-ui-v2-zoom-364/app/web/src/views/DashboardView.vue.example` |
| `app/web/src/views/LearningView.vue` | `1be8a0f5eafeffd23ab1f4078cc96c6b149255fe` | `exact in main` |
| `app/web/src/views/WellnessView.vue` | `5321b5d839fd17fbb02df1e87cc8dab4c92583d3` | `app/docs/technical/history-ui-v2-zoom-364/app/web/src/views/WellnessView.vue.example` |
