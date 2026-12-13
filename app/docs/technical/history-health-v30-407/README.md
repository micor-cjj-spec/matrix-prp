# Historical Health V30 disposable staging QA #407 — source custody only

Original abd757cef0685bf103aab1fa6ff961b9ebaea7bf; main 7935b58884c86fffbf08f0a074ae70c6bc36bccb; historical unified-stage source c99a7e52c5e8957877435bb3ca07eb7a9365cac1. All 54 changed paths inventoried: 35 exact in main, 19 differing/missing blobs preserved byte-for-byte as inert .example attachments. 44 original paths are exact in either main or the historical unified-stage source. Original disposable Health V30 HTTP smoke and old staging template/tests remain available without replacing current V31 runtime or current Health source. Historical full CI45198457717 (34/34), disposable HTTP smoke45198457778, static Compose45198457660 and synthetic restoration45198457617 are evidence for the original commit only. #396 was closed under adjusted basic delivery scope, not original full acceptance. #260/#262 own release and physical device acceptance; #323 owns current artifact/rollback contract. No new runtime, grant, environment, SQL, deployment workflow or production hold change. Do not execute archived artifacts or treat old smoke results as current production evidence. Further use of old label/source/owner-isolation cases requires review against current tests; archive disposition is not a claim of behavioral equivalence.

| Original path | SHA | Disposition |
|---|---|---|
| `.github/workflows/health-v30-synthetic-backup-restore.yml` | `5e173c7a0d598bd0db3550f3e1cbd89645f6696e` | `exact in main` |
| `.github/workflows/prp-unified-staging-compose-review.yml` | `02cc27f5a335f809609b9385f29dadf79c89164e` | `app/docs/technical/history-health-v30-407/.github/workflows/prp-unified-staging-compose-review.yml.example (also exact in historical unified stage)` |
| `.github/workflows/prp-unified-staging-runtime-smoke.yml` | `4a0e1f02480c33e9e73f567dde1ea8f5d0af6bfb` | `app/docs/technical/history-health-v30-407/.github/workflows/prp-unified-staging-runtime-smoke.yml.example` |
| `app/backend/src/main/java/com/matrix/prp/wellness/WellnessAiChangeController.java` | `0a26aebee10c4762b427738b83a98157f5edea13` | `exact in main` |
| `app/backend/src/main/java/com/matrix/prp/wellness/WellnessAiChangeService.java` | `d6d8e757c427677e08c3245187c145b6be2710e1` | `app/docs/technical/history-health-v30-407/app/backend/src/main/java/com/matrix/prp/wellness/WellnessAiChangeService.java.example` |
| `app/backend/src/main/java/com/matrix/prp/wellness/WellnessAiDraftService.java` | `b64b25a565f2379756e53876c906d8889ece6018` | `exact in main` |
| `app/backend/src/main/java/com/matrix/prp/wellness/WellnessController.java` | `23abc68d9e2ba11b4bb7d1fa587a5bed822705a0` | `exact in main` |
| `app/backend/src/main/java/com/matrix/prp/wellness/WellnessLabelVerificationController.java` | `03e2c48540ae614bb39c57ffd14d218d369550ca` | `exact in main` |
| `app/backend/src/main/java/com/matrix/prp/wellness/WellnessLabelVerificationService.java` | `e06ff3dac5fbc3e5ab4096f0903ce288f6de42b9` | `exact in main` |
| `app/backend/src/main/java/com/matrix/prp/wellness/WellnessMealBatchIntent.java` | `60446254995e5ba62bc17635a0a5142887cf0c9e` | `exact in main` |
| `app/backend/src/main/java/com/matrix/prp/wellness/WellnessModels.java` | `f44d96fdd1fd9d1f920da6e32a3e2b9552997bde` | `exact in main` |
| `app/backend/src/main/java/com/matrix/prp/wellness/WellnessNutritionDetailsController.java` | `5f0df96353d5a67f2af454c7c49662b0731f729e` | `exact in main` |
| `app/backend/src/main/java/com/matrix/prp/wellness/WellnessNutritionDetailsService.java` | `c63edf29eb1306a577ca53e8816417f462eb4c98` | `exact in main` |
| `app/backend/src/main/java/com/matrix/prp/wellness/WellnessNutritionEvidence.java` | `b2a2583d51fc49eabbee30b6e1a584f132a3f26c` | `exact in main` |
| `app/backend/src/main/java/com/matrix/prp/wellness/WellnessService.java` | `dcf641d6981a3477fe37b277a76dd960b984c6cf` | `app/docs/technical/history-health-v30-407/app/backend/src/main/java/com/matrix/prp/wellness/WellnessService.java.example` |
| `app/backend/src/main/resources/db/migration/V30__wellness_analysis_details.sql` | `7d3083c084df531165301b90e75c6adb2dcd9e46` | `exact in main` |
| `app/backend/src/test/java/com/matrix/prp/FlywayV28ToV29IT.java` | `247da7a240d43311788199e702538d6c889fa780` | `exact in main` |
| `app/backend/src/test/java/com/matrix/prp/IsolatedV28BackupRestoreMcpV29IT.java` | `4d5044d7eb7c4e23c0da7d7d22fa16873c778c71` | `exact in main` |
| `app/backend/src/test/java/com/matrix/prp/IsolatedV29BackupRestoreWellnessV30IT.java` | `532a1fe2e268e90b6f87de6bac1401954a36a1a9` | `exact in main` |
| `app/backend/src/test/java/com/matrix/prp/WellnessDatabaseIT.java` | `fe6f4106858e81b1beb1a870f825561f8cf0b802` | `app/docs/technical/history-health-v30-407/app/backend/src/test/java/com/matrix/prp/WellnessDatabaseIT.java.example` |
| `app/backend/src/test/java/com/matrix/prp/mcp/McpWellnessV2NutritionBoundaryTests.java` | `21f43c558169d41ddd43cacd89b1f8eb06ab8950` | `exact in main` |
| `app/backend/src/test/java/com/matrix/prp/wellness/WellnessAiChangeTests.java` | `541fac6a29f20d80e8a7bdbb8fc48e9091b23a40` | `app/docs/technical/history-health-v30-407/app/backend/src/test/java/com/matrix/prp/wellness/WellnessAiChangeTests.java.example` |
| `app/backend/src/test/java/com/matrix/prp/wellness/WellnessMealBatchFlowTests.java` | `66a36eec520e3d44d888eda98dc09a074c588cf9` | `app/docs/technical/history-health-v30-407/app/backend/src/test/java/com/matrix/prp/wellness/WellnessMealBatchFlowTests.java.example (also exact in historical unified stage)` |
| `app/backend/src/test/java/com/matrix/prp/wellness/WellnessMealBatchIntentTests.java` | `210fd4a140a06e3b8f8169e84cc6cfe5d74422b8` | `exact in main` |
| `app/backend/src/test/java/com/matrix/prp/wellness/WellnessNutritionDetailsServiceTests.java` | `f374b0ff608756bb185b77de81b4664a88f51a19` | `exact in main` |
| `app/backend/src/test/java/com/matrix/prp/wellness/WellnessNutritionEvidenceTests.java` | `ceb864575dd50429d4f6aba093bdbb69f0a21b5a` | `exact in main` |
| `app/config/mcp-capabilities.json` | `2b21ac716d7ac396defc0ae531656d36a33512b7` | `app/docs/technical/history-health-v30-407/app/config/mcp-capabilities.json.example` |
| `app/deploy/mcp-production-health/ci_health_backend.py` | `bb69d19f4f0a0bc6317258ab932f7485c532020e` | `exact in main` |
| `app/deploy/mcp-staging/ci_verify_container_images.sh` | `48c5b8c2f2014713238a68dea6e3a13585d591a4` | `app/docs/technical/history-health-v30-407/app/deploy/mcp-staging/ci_verify_container_images.sh.example (also exact in historical unified stage)` |
| `app/deploy/mcp-staging/review_production_flyway_history.py` | `104f53ba4c28100839709a6f2aa071e37bda8b72` | `exact in main` |
| `app/deploy/mcp-staging/test_review_production_flyway_history.py` | `f7f8a3cec83c1b4b205ceb4326dc8f69bdceb609` | `exact in main` |
| `app/deploy/mcp-staging/test_verify_oci_migration_jar.py` | `257a597d5aec3229e040143477fd8b3f915b9f6e` | `exact in main` |
| `app/deploy/mcp-staging/verify_oci_migration_jar.py` | `d8a930a955da553f515165112b946cd4cf271251` | `exact in main` |
| `app/deploy/migration-policy.json` | `af424751416d665a6304381e7546e1f8fc4a5b49` | `exact in main` |
| `app/deploy/unified-staging/.env.example` | `4530063da58673ab914fd25c862e737e84050fec` | `app/docs/technical/history-health-v30-407/app/deploy/unified-staging/.env.example.example (also exact in historical unified stage)` |
| `app/deploy/unified-staging/README.md` | `e6f0972766241a7a574090c123480508f684d2ca` | `app/docs/technical/history-health-v30-407/app/deploy/unified-staging/README.md.example (also exact in historical unified stage)` |
| `app/deploy/unified-staging/check_env.py` | `e8555d4c922cab58dc8ef998be6de4d833bed3a2` | `app/docs/technical/history-health-v30-407/app/deploy/unified-staging/check_env.py.example (also exact in historical unified stage)` |
| `app/deploy/unified-staging/compose.review.yaml` | `f07c3921153736bfd6e60f2fe707aac6d47ec8f6` | `app/docs/technical/history-health-v30-407/app/deploy/unified-staging/compose.review.yaml.example (also exact in historical unified stage)` |
| `app/deploy/unified-staging/health_v30_synthetic_smoke.py` | `96bb3fa502a867237731f96072f1d7ac2cf75c77` | `app/docs/technical/history-health-v30-407/app/deploy/unified-staging/health_v30_synthetic_smoke.py.example` |
| `app/deploy/unified-staging/nginx.conf.template` | `5e0b25d2d86b126856a5a7f1cf642c9d2bfa50f0` | `app/docs/technical/history-health-v30-407/app/deploy/unified-staging/nginx.conf.template.example (also exact in historical unified stage)` |
| `app/deploy/unified-staging/smoke_disposable.sh` | `a30a0f07080b4d97a45e32c2662b93396a89208a` | `app/docs/technical/history-health-v30-407/app/deploy/unified-staging/smoke_disposable.sh.example` |
| `app/deploy/unified-staging/test_check_env.py` | `768c2d8259bfbb73d71f4c087f4be6e375f52112` | `app/docs/technical/history-health-v30-407/app/deploy/unified-staging/test_check_env.py.example (also exact in historical unified stage)` |
| `app/web/scripts/meal-photo.test.mjs` | `5b5a9bb3944336d0784103687e70e85d5351ccd2` | `exact in main` |
| `app/web/scripts/wellness-date.test.mjs` | `a883fca3bc14665446fa946b6c91d3ece66defc9` | `exact in main` |
| `app/web/scripts/wellness-secondary-write.test.mjs` | `ecb83abda725d0bce9a825c3753f896c626019fa` | `exact in main` |
| `app/web/src/api/wellness.ts` | `5d7781acf526a795cc116add9a6dbf580c9ae541` | `exact in main` |
| `app/web/src/components/wellness/MealPhotoPrivacyEditor.vue` | `821a48f9b925dc87e5033da9a8f60b025c9f46f7` | `exact in main` |
| `app/web/src/components/wellness/WellnessAiChange.vue` | `44a929245823400e4f54f54d2f3d30717758b5c2` | `exact in main` |
| `app/web/src/components/wellness/WellnessAiRecorder.vue` | `0004183692191e2b7ff32beb0b9a507611e3e8e7` | `exact in main` |
| `app/web/src/utils/mealPhoto.ts` | `e0a9c1de70ab91bd14ddbc62aee96ef94a6b13e7` | `exact in main` |
| `app/web/src/utils/wellnessDate.ts` | `48abce75bd37afdced35f4ec045883412d573129` | `exact in main` |
| `app/web/src/views/ChatView.vue` | `17f275ade96303cd8198fb57580ecb7c6fae9728` | `exact in main` |
| `app/web/src/views/DashboardView.vue` | `af4c4ad11955b3c7d815674b8257a2b722aa2c81` | `app/docs/technical/history-health-v30-407/app/web/src/views/DashboardView.vue.example` |
| `app/web/src/views/WellnessView.vue` | `c537ef69b26a7f378984882a96448eec51fbfab2` | `app/docs/technical/history-health-v30-407/app/web/src/views/WellnessView.vue.example` |
