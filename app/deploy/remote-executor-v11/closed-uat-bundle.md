# Offline review bundle for #506

This Linux-only check isolates the source dependencies of the read-only
`host.info/self` pilot. It has no installation step, activation step, network
request, or live event entrypoint. Run it from this directory in a trusted LF
checkout, as an unprivileged user. Keep outputs outside the checkout.

```sh
python3 -IB closed_uat_bundle.py
python3 -IB -m unittest discover -s . -p 'test_closed_uat_bundle.py' -v
```

The first command checks the source pins and reports the archive length and
SHA-256 entirely in memory. The tests create disposable copies. The optional
`--write PATH` mode creates one new local file exclusively. The optional
`--verify PATH` mode compares every byte with a fresh build from the same
reviewed sources. It never extracts or imports the supplied archive. Discard
incomplete output after any error. A digest alone does not establish origin.

## Inventory and review boundary

The manifest in `closed_uat_bundle.py` pins the raw bytes of 12 modules.
Eleven match `cea579af6f34d622dd0b108389a0efa189da5710`. Only
`host_ingress.py` has a new pin. The adapter refuses admission before
loading identities or opening the task store when independent verification
is unavailable. See [INGRESS.md](scheduler-review/INGRESS.md).
Three modules provide exact event
acquisition, read-only staging and the persistent outbox. Nine existing
dependencies include the ingress revision with the restricted admission hook.
The archive has fixed file ordering, timestamps and read-only file modes.

The archive has no ZIP entrypoint. Four imported modules retain individual
entrypoints (`bridge`, `executor`, `host_controller`, `host_ingress`). The broader
host policy includes service and record operations. The pilot guard applies
only on the restricted receipt path. Neither the ZIP nor its file modes
confine code at runtime. Keep it offline and never expose these
modules to SSH, a listener or a privileged runner. Do not overlay an existing
installation or run module entrypoints. The 17-file installer is unchanged.

Fixtures, publisher, workflow, service units, scheduler, secrets, approvals
and state are outside the inventory. The isolated import test starts a fresh
interpreter with only the archive and standard library. It uses the packaged
admission check with synthetic file inputs for an active legacy gate and
missing, malformed, expired or future leases. Each case must stop before
identity lookup, task store access, owner lookup or outbox use.
A valid synthetic lease also tests both admission paths with the packaged
verifier binding unchanged. Both must stop before accessing private state.

The test records selected Python audit events for file opens, database
connections, networking and process creation, including attempts whose
exceptions are caught. This is regression coverage only. It cannot establish
OS isolation, live lease state or delivery. A separate process checks
exclusive outbox initialization in a disposable directory.

A change to a pinned file requires reviewing its diff and dependencies before
updating the affected pin. The offline contract deliberately fails on drift.
No workflow uploads the ZIP as part of this change.
