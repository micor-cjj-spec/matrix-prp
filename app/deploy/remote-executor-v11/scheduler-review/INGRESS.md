# Host task ingress boundary — review proposal

The previously accepted V1.1 SSH relay is unchanged: its workflow and
receiver accept the old V1.1 namespace, not the scoped host-task namespace.
Do not broaden the forced command or reuse its key as a host execution
credential. A separate unprivileged acquisition boundary can reuse the
existing fixed GitHub API metadata reader.

This change implements exact-comment acquisition only. It rejects root,
wrong routes, edited or stale comments, non-owner actors and wrong
namespaces. Output is acquisition data, not authoritative webhook evidence.
The existing host_ingress adapter must independently re-fetch and verify
the exact comment and CMS grant before admitting a fixed-scope operation.
There is no listener, timer, installation, key, credential, result publisher,
or execution entrypoint in this PR.

Remaining integration: independently review local admission boundary,
separate identity provisioning, authenticated request/receipt transport,
bounded one-shot actual acceptance, revocation and cleanup. Do not activate
or change publication hold based on acquisition tests.
