# #552 snapshot evidence — disposable review only

This isolated test closes a specific technical gap in the historical review
contract: a backup and its table fingerprints must refer to the same
exported PostgreSQL snapshot, not independently supplied matching maps.
Uses one CI PostgreSQL service, synthetic databases, fixed commands, read-only
repeatable-read source transaction, pg_export_snapshot, pg_dump --snapshot,
pg_restore --exit-on-error, catalog-discovered tables and sorted row hashes.
Includes multiplicity, empty tables, column metadata, concurrent post-snapshot
write exclusion, changed rows, missing/extra tables and column drift negatives.
Unsupported relations (including sequences, views, partition/foreign tables,
RLS and unlogged tables) fail closed; actual Keycloak compatibility is unknown.
This is deliberately not a complete DDL/roles/grants/policy/JWKS fingerprint,
nor production-grade bounded streaming for arbitrary large databases.
No host installation, trust claim, approval, replay ledger, route change,
live recovery or actual OAuth authorization. Existing B2 and hold unchanged.
No new execution channel. #552 remains blocked until fixed host collector,
actual scope, resource, recovery and transaction controls are independently
reviewed/adopted and proven. Use only disposable CI fixture, not micor-server.
