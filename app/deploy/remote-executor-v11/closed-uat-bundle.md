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

The manifest in `closed_uat_bundle.py` pins the raw bytes of 12 modules at
`ecaef77e8db1c922e42ce9dadde66ae3dc59240f`. Three modules provide exact event
acquisition, read-only staging and the persistent outbox. Nine existing
dependencies include the ingress revision with the restricted admission hook.
The archive has fixed file ordering, timestamps and read-only file modes.

Existing dependencies include broader host operations and legacy worker
code. File selection and read-only file modes do not enforce operation scope.
The archive has no ZIP entrypoint. Keep it offline and never expose these
modules to SSH, a listener or a privileged runner. Do not overlay an existing
installation or run module entrypoints. The 17-file installer is unchanged.

Fixtures, publisher, workflow, service units, scheduler, secrets, approvals
and state are outside the inventory. The isolated import test starts a fresh
interpreter with only the archive and standard library. It simulates a closed
admission decision and checks that no identity, task store or receipt is used.
This does not establish live readiness, actual host lease state or delivery.

A change to a pinned file requires reviewing its diff and dependencies before
updating the affected pin. The offline contract deliberately fails on drift.
No workflow uploads the ZIP as part of this change.
