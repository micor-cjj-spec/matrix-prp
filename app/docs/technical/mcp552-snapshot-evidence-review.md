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
RLS and unlogged tables) fail closed; see the bounded disposable Keycloak evidence below.
This is deliberately not a complete DDL/roles/grants/policy/JWKS fingerprint,
nor production-grade bounded streaming for arbitrary large databases.
No host installation, trust claim, approval, replay ledger, route change,
live recovery or actual OAuth authorization. Existing B2 and hold unchanged.
No new execution channel. #552 remains blocked until fixed host collector,
actual scope, resource, recovery and transaction controls are independently
reviewed/adopted and proven. Use only disposable CI fixture, not micor-server.

## Original disposable Keycloak extension (PostgreSQL 16)
First fixture run 49012601207 PASS (exported snapshot, post-snapshot write
exclusion, mismatch cases). This extension reuses that implementation in a
second job: Keycloak 26.8.0 + PostgreSQL 16, synthetic realm and two users,
one optional client scope and mapper, source stopped before snapshot, fresh
restore and restart of the same version. Compare table contents, logical
column order/metadata, constraint/index definitions and quiescent sequence
state before/after dump and after restore. Non-MVCC sequence support is
limited to this dedicated stopped CI application, never a live realm.
Compare actual restored client/scope/mapper/user IDs and public JWKS via local
HTTP. No external identity, production credentials, actual policies/role
inventory, live host or mutation authority. Actual production-like inventory
and trusted transaction ledger remain unresolved. No change to B2 or hold.

## PostgreSQL 17.6 online recovery and authorization evidence

The actual staging catalog read-only witness (issue #552 comment 7667620783)
reported PostgreSQL 17.6 and 101 ordinary persistent tables, with no sequences
or RLS in the queried catalog. This is an inventory, not a recovery receipt.
Two isolated CI runs on exact review commits establish technical feasibility:

- c8e37cb0d2971833bbe7889a4d1847fb93666eb3, run 49078486681: 2/2 PASS,
  exported snapshot, post-snapshot write exclusion, drift rejection and
  Keycloak 101-table recovery with zero sequences while source remains online.
- 2b16467ab5e92a17d122cb5f40e0ec8740ecb9dd, run 49078858930: 1/1 PASS,
  same online recovery plus nonempty synthetic A/B realm/client role grants,
  group mappings and active PKCE client policy/profile parity.

Preserve original PostgreSQL 16 tests and the exact tested PG17 role/policy
script as a separate sibling. Both use the identical snapshot module.
The combined workflow adds PG17 jobs; it is still branch-only disposable CI.
This is not a comprehensive live role/grant/policy inventory, actual ChatGPT
authorization, production backup, independent recovery evidence or T-class
authority. Actual resource admission and a reviewed adopted controller remain
mandatory. No shared or production change, no B2 or publication hold change.
