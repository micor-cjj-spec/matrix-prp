# Historical UI V2 integrated QA #280 — archive only

Original 99c04a5a2a57d6007f32b1c7c92c9c5614062599; baseline 7935b58884c86fffbf08f0a074ae70c6bc36bccb. All 25 changed paths inventoried: 8 exact in main, 17 differing/missing blobs preserved byte-for-byte as inert .example attachments. The old preview/screenshot runner and its workflow, pinned Maven checksums, historical UI variants and legacy OAuth fixtures are preserved, not installed or selected as the current product. UI source already integrated via #454; later accessibility/current candidate work remains #364/#390/#381/#501. The offline checksum verifier is separately retained by #249; no independent current upstream checksum confirmation is claimed. Do not replace newer UI or OAuth code or enable a historical workflow merely to make a duplicate PR green. If an old screenshot coverage case is still needed, adapt only that case to current UI and CI in the appropriate specialist after review. Physical iPhone UAT remains separate. This is explicit archival disposition, not a claim all old behavior is implemented. No host, state, workflow trigger or release authority changed.

| Original path | SHA | Disposition |
|---|---|---|
| `.github/workflows/ci.yml` | `6c50334e790d4fe78557308b8629a148ad08bfc8` | `app/docs/technical/history-ui-v2-qa-280/.github/workflows/ci.yml.example` |
| `.github/workflows/feature-impact.yml` | `4a25428b7350eb6f2aae6e837a04e3dbfa379b65` | `app/docs/technical/history-ui-v2-qa-280/.github/workflows/feature-impact.yml.example` |
| `.github/workflows/mcp-legacy-v7-baseline-upgrade-review.yml` | `b6a221a6d159d8725630e01fed917ace0bd28755` | `app/docs/technical/history-ui-v2-qa-280/.github/workflows/mcp-legacy-v7-baseline-upgrade-review.yml.example` |
| `.github/workflows/mcp-populated-v24-upgrade-review.yml` | `dac2dbc98e369d1ed31e9c95821f8f43c92acbe4` | `app/docs/technical/history-ui-v2-qa-280/.github/workflows/mcp-populated-v24-upgrade-review.yml.example` |
| `.github/workflows/mcp-producer-task-mysql-it.yml` | `f62177ddf0dca5d843e9e3f5f5db12675b76efd5` | `app/docs/technical/history-ui-v2-qa-280/.github/workflows/mcp-producer-task-mysql-it.yml.example` |
| `.github/workflows/mcp-v28-backup-restore-v29-review.yml` | `d4b994e9a47c057f3a3b2fa187468293bcffbe02` | `app/docs/technical/history-ui-v2-qa-280/.github/workflows/mcp-v28-backup-restore-v29-review.yml.example` |
| `.github/workflows/ui-v2-chromium-smoke.yml` | `bd49425b2ab08b27ce76ddbc3fe70cdfd2a2dbbc` | `app/docs/technical/history-ui-v2-qa-280/.github/workflows/ui-v2-chromium-smoke.yml.example` |
| `app/deploy/mcp-oauth/ci_pkce_browser.py` | `cd49a0a032f050b9ff18d95c6267f3e8fcea1b4f` | `app/docs/technical/history-ui-v2-qa-280/app/deploy/mcp-oauth/ci_pkce_browser.py.example` |
| `app/deploy/mcp-oauth/test_full_e2e_ci.sh` | `6eb4f2efff5277228e390fab1f89512b12d04739` | `app/docs/technical/history-ui-v2-qa-280/app/deploy/mcp-oauth/test_full_e2e_ci.sh.example` |
| `app/docs/PRP-UI-V2-QUIET-INTELLIGENCE.md` | `bbcc861dee580297ca70b68d9f3e658fb7a85d22` | `app/docs/technical/history-ui-v2-qa-280/app/docs/PRP-UI-V2-QUIET-INTELLIGENCE.md.example` |
| `app/mobile/src/pages.json` | `4cddc987e6fb211770109d644daef90327685ca8` | `exact in main` |
| `app/mobile/src/pages/ai/index.vue` | `b18f74ac32bef393e6487a2596926bb64ae9f0b2` | `exact in main` |
| `app/mobile/src/pages/video/index.vue` | `0bd984d4b4e59f2cf03a319dece3b28f4be2d384` | `exact in main` |
| `app/mobile/src/styles/main.css` | `8bd06fb9c7c232d46aa39e61a62c2d450f4f86b5` | `exact in main` |
| `app/scripts/ui-v2-feature-preservation.test.mjs` | `9fbc0ea3a010b539561e1abb870f23f4597e40e7` | `app/docs/technical/history-ui-v2-qa-280/app/scripts/ui-v2-feature-preservation.test.mjs.example` |
| `app/scripts/ui_v2_browser_smoke.py` | `8b3e816828f39a67cf6617ffbed178e92f602a26` | `app/docs/technical/history-ui-v2-qa-280/app/scripts/ui_v2_browser_smoke.py.example` |
| `app/web/package.json` | `722e7417141c9f0c1a68ec762707906e15b3d4bb` | `exact in main` |
| `app/web/src/layouts/AppLayout.vue` | `9e80f4f9f52c31cf5ece2c9c07efaafc3e6ff7d9` | `app/docs/technical/history-ui-v2-qa-280/app/web/src/layouts/AppLayout.vue.example` |
| `app/web/src/main.ts` | `ac33c1bcdcf4c18729bce9b082aa21e951bf11f3` | `app/docs/technical/history-ui-v2-qa-280/app/web/src/main.ts.example.b64` (base64 of original UTF-8 bytes) |
| `app/web/src/styles/quiet-intelligence-modules-v2.css` | `e84f8915a58b8a83bd900aefc6fa73010f71e3f9` | `exact in main` |
| `app/web/src/styles/quiet-intelligence-v2.css` | `0ff28d92065e64a4f0a5c9674c8f24c4aa0df56d` | `app/docs/technical/history-ui-v2-qa-280/app/web/src/styles/quiet-intelligence-v2.css.example` |
| `app/web/src/views/AppsView.vue` | `07bbe4c447718ed29dd785caa2f1a0239097faf0` | `exact in main` |
| `app/web/src/views/DashboardView.vue` | `c5ff45d64b1ed71ab7e312879a549bbe51205b6c` | `app/docs/technical/history-ui-v2-qa-280/app/web/src/views/DashboardView.vue.example` |
| `app/web/src/views/LearningView.vue` | `1be8a0f5eafeffd23ab1f4078cc96c6b149255fe` | `exact in main` |
| `app/web/src/views/WellnessView.vue` | `77bc10125f6f92e3e99c261141dc00247f8710b8` | `app/docs/technical/history-ui-v2-qa-280/app/web/src/views/WellnessView.vue.example` |

The historical `main.ts` blob has a terminal blank line. Its UTF-8 source is now encoded as base64 (decode with `base64 -d` into a separate review location); original Git blob ac33c1bcdcf4c18729bce9b082aa21e951bf11f3 remains in the retained parent. This avoids `git diff --check` failure without disabling the check.
