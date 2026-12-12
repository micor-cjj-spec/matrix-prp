# Observability V1 / read-only ops candidate (#450, #309)

Candidate base: `4397169413cd1c43844c7ac21fddc3016e5dfcba` (dev). Main inspected: `58f318e7fb51722b26a190ac4c19b44c74fbfae5`.

## Exact source preservation

- #451: `e8e5536f3d0dcdd2852f597a0402529332c24f42` (10 paths).
- #476: `ee34a882c5a1a2296303a1a751a7869eb661b760` (42 paths).
- #485: `b0c0521bf345231ac1562db66ef92746828466e3` (8 paths).
- #488: `c459ac4c56ebdd2be6808f9f7bac46995625714a` (3 paths).
- #493: `fea1d7e1bd83511710e1f768e5c26b3d826f3d78` (4 paths).
- #494: `e99996646c78ff1fd7678675bb7b926fa4eeada6` (4 paths).
- #515: `7a92c04959ae28613bf86f0abc1ddd42f6779deb` (7 paths).
- #424: `329ca6eb024ca3486e711fabc0ad2c428cde6221` (37 paths).
- #443: `3e7e3afcc8fd2ee5750a76bf3ff579c9f9fe6393` (3 paths).

All 118 source paths retain their original blob and file mode. Source branches remain untouched. Source heads are retained as commit parents for pinned historical CI dependencies. #515 supersedes the #495 workflow; #358 remains a separate historical fixed-readonly transport candidate and is not duplicated in this monitoring candidate.

## Acceptance boundaries

- Existing Prometheus/Grafana/Alertmanager, P2 health/metrics and official Grafana MCP fixtures are reused; no live credentials, endpoints, or notification destinations are added.
- All carried workflows are pull-request-only GitHub-hosted runner tests. Historical CI is not combined-head CI; rerun the combined candidate and inspect results.
- P1 target trial stopped after 19h28m31s due to IO pressure; no 24h acceptance. P4.3 OAuth/Tunnel real identity, dedicated realm, issuer/audience/Host/TLS and independent security acceptance remain open. Restore capacity blocked; no restart/cleanup of shared environments.
- #506/#541 owns command execution, task admission, dispatch and cancellation. Observability owns metrics, health, alert lifecycle and read-only investigation; no second executor or automatic remediation. Do not pass untrusted alert text into command execution.
- No deployment, production hold change, main/dev merge, external transfer, or shared host mutation. P5/P6 remain open.
