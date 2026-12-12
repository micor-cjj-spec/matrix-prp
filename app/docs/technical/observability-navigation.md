# P6 administrator navigation — offline candidate (#450)

This is an independent, default-unconfigured web/PWA navigation candidate so #545 can finish its immutable source regression. No server, production, shared environment or release-lock action.

- Existing admin-only route guard and administrator tools menu; no new business module or first-level navigation.
- Manual and first-entry basic GET /api/health via existing HTTP client. The static UP response indicates basic API reachability only; failures or invalid envelopes show unknown. No polling, raw diagnostic output, database claim or direct Prometheus request.
- Optional build-time VITE_PRP_OBSERVABILITY_GRAFANA_URL is a public HTTPS landing URL (not a token, secret, signed URL, or credential). Leave unset until separately authorized access exists. No default target, iframe, browser-side Grafana query, credential forwarding, or use of the PRP login as Grafana authorization. Grafana has independent access control. Browser navigation only with noopener/noreferrer.
- MCP and command execution remain independent: #450/#309 and #506 respectively. The screen makes no claim of a live connection.
- Existing GET /api/health/runtime is not used. Current SecurityConfig permits /api/health/** and RuntimeHealth includes absolute knowledge directory and active profiles; audit current callers and scope separately before changing existing health contracts. Do not expose additional details or modify shared probe configuration as part of P6.
- Acceptance: frontend tests, full build and admin/non-admin browser access check; actual Grafana link/authentication and endpoint health require approved nonproduction setup. No production approval.
