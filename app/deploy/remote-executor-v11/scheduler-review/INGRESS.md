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

## Acquisition identity

Before each exact-comment lookup the collector checks the calling Linux
thread. Its real, effective, saved and filesystem IDs must agree within each
of UID and GID, and must be nonzero. Supplementary groups must be empty or
contain only the primary group. All five capability sets, including the
bounding set, must be empty. The thread must have NoNewPrivs set.

The check uses a bounded read of [thread status](https://man7.org/linux/man-pages/man5/proc_thread-self.5.html)
and the [Linux proc fields](https://docs.kernel.org/filesystems/proc.html).
Missing, malformed or ambiguous evidence blocks acquisition before lookup.
An ordinary non-root login may still have a nonempty bounding set.

This check is local to `acquire_exact`. Pure event projection has no network
side effects. Trusted admission, the dispatcher and the manual receipt job
have different trust boundaries. This guard neither grants access to the
host store nor verifies filesystem, network or service isolation. Keep those
controls independent and leave the legacy relay closed.

## Privileged admission stays offline

The admission adapter no longer imports the GitHub reader. No isolated
verifier is installed. With a valid lease and a bounded, parseable event,
both admission paths refuse the request before loading identity material,
opening the task store or staging a receipt. There is no event field,
environment variable or CLI switch that supplies verification.

Only offline tests substitute a synthetic lookup. They exercise the
independent authentication and late lease check. Production use requires
separate review of verifier identity, freshness, exact comment binding
and operating-system network isolation. Do not use the collector's result
as independent confirmation. This change supplies no transport and does
not restrict the network capabilities of an existing service.

Remaining integration: independently review local admission boundary,
separate identity provisioning, authenticated request/receipt transport,
bounded one-shot actual acceptance, revocation and cleanup. Do not activate
or change publication hold based on acquisition tests.
