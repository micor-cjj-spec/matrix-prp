# P5 safe operational logs — disposable CI experiment (#450)

Use Loki + Alloy, not a new logging backend. Only fixed operational enums enter this trial: service, level, event. Unknown fields/values, malformed/duplicate JSON, oversized inputs, arbitrary text and personal/credential fields are rejected before any file is written. The collector reads a single projected synthetic file, not Docker logs, journal, application log directories or business data. No real event producer or host collector is installed.

The first CI resolved official Loki 3.7.11 and Alloy 1.22.1 tags to actual pulled digests/IDs. Follow-up CI pins both observed repository digests and platform image IDs, separates container creation/start and reports bounded synthetic-only daemon/OCI diagnostics. This is not prior immutable digest approval or vulnerability clearance. Internal Docker network, no published ports, nonroot containers, read-only root, no Docker socket, bounded memory/CPU/tmpfs, no external data sink. Actual Loki queries must return exactly the projected synthetic messages; raw negative fixture values are never written. No Grafana MCP log tool expansion. First run 48995505190 passed all projection tests and image resolution, then Docker run returned 125 before container readiness; stderr was not retained and exact cause is unknown.

TSDB v13 filesystem test config sets 72h retention, limits streams/ingestion/entry size, uses compactor and tiny disposable tmpfs. CI observes resource snapshots and cleanup; it does not prove retention deletion, persistent positions, crash durability, continuous RSS, production sizing or authenticated multi-tenant query isolation. The auth-disabled configuration is CI ONLY.

Actual deployment remains blocked: previous P1 same-host pilot stopped early on I/O pressure. Prefer independent monitoring capacity; size by observed projected event rate, bytes/day, compression, compaction, cardinality and peaks. Proposed initial 3-day retention and bounded disk budget are review inputs, not approval or hard storage guarantees. Before real collection, explicitly review producer schema, enforce access/auth/TLS, prove no raw-log bypass, verify exact image digests and security, measure retention/restart/capacity, and validate independent Grafana access. Do not capture tokens, cookies, credentials, connection strings, raw financial or health records, business bodies, stack traces, or upload external logs. No host installation, service change, production hold edit or remote execution.

References:
- https://grafana.com/docs/alloy/latest/reference/components/loki/loki.source.file/
- https://grafana.com/docs/loki/latest/configure/examples/configuration-examples/
- https://grafana.com/docs/loki/latest/operations/storage/retention/
- https://github.com/grafana/loki/releases/tag/v3.7.11
- https://github.com/grafana/alloy/releases/tag/v1.22.1
