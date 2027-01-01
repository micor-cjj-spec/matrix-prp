# G3-B — Repository-wide single-Owner source governance

Status: Owner-selected 2026-12-13; implementation candidate. Effective only after separately approved merge and verified enforcement. Owner decision: #301 comment 7674670078. Scope: source integration, not runtime or production authorization.

## Source integration contract

- Preserve protected main. Permit explicitly reviewed same-repository specialist branches as well as dev; dev is not the sole permitted source. External forks require separate review. Record repository, source branch, base, head, merge tree and allowed change scope.
- Require explicit Owner approval of the exact PR/head/base and reviewed merge tree, independent technical/security review evidence, no unresolved objections or changes requested, complete applicable CI and companion workflows. Separate GPT sessions using one GitHub identity are not independent platform identities; disclose reviewer independence limitations.
- Revalidate immediately before merge; changed head/base/tree invalidates prior approval until reviewed and explicitly renewed. Draft removal, CI success, general continuation, historical approval or local MCP B2 are not authorization.
- Use protected PR squash integration; prohibit direct/force pushes and bypass. Verify resulting main tree and main CI. Fail closed on missing or inconsistent evidence.
- Production publication, runtime writes, migration and ruleset changes require separate authorization. Preserve app/deploy/publication-hold.json. No source approval releases the hold.

## Enforcement and acceptance

Existing main ruleset strict required checks, resolved threads and squash are partial enforcement; approval count zero does not enforce Owner approval or independent review. Until a trusted execution path or actual platform controls demonstrate the following, G3 remains BLOCKED. Manual evidence is not equivalent to a platform-enforced control. Do not modify rulesets under this policy preparation authorization.

| Case | Expected result |
| --- | --- |
| Allowed source, exact approval, independent review, all CI | Eligible for separately authorized source merge |
| Missing approval | Deny |
| Stale head/base/tree approval | Deny |
| Unresolved objection or changes requested | Deny |
| Missing or failed applicable CI | Deny |
| Unknown source or scope | Deny |
| Direct or force push / bypass | Deny |
| Production publication while hold active | Deny |

Record exact configuration, test identity, UTC, evidence, expected/actual outcome and limitations. Use nonproduction or read-only probes where possible; never attempt unauthorized production publication or destructive push. Any enforcement change requires separate review and authorization.

## Scope alignment

Upon effective adoption, this policy supersedes the historical UI G3 dev-only source requirement. It does not waive existing MCP-specific security controls, collaboration migration controls, G1/G2 physical acceptance, artifact/rollback requirements or production gates. The collaboration SOLO-GOVERNANCE candidate is not repository-wide authorization. Coordinate serial integration with #301; do not modify active specialist candidates. Until effective, existing gates remain in force.
