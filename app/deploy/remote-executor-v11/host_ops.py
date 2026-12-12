"""Trusted-local host operations candidate; no live receiver or root-shell CLI.

Only explicit fixed operations on locally reviewed resources are implemented.
Never accept an executable, shell, environment, service name wildcard or
host policy from a remote request. No production service mutation is enabled.
"""
import os
import stat
import subprocess
import time
from pathlib import Path

from protocol import canonical, require, InvalidJob
import host_records

CANARY = "prp-remote-host-canary.service"
CANARY_PATH = Path("/etc/systemd/system") / CANARY
CANARY_BYTES = "[Unit]\nDescription=PRP remote host operations nonproduction canary\nDefaultDependencies=no\n\n[Service]\nType=oneshot\nRemainAfterExit=yes\nDynamicUser=yes\nNoNewPrivileges=yes\nCapabilityBoundingSet=\nProtectSystem=strict\nProtectHome=yes\nPrivateTmp=yes\nUMask=0077\nTimeoutStartSec=10s\nTimeoutStopSec=10s\nExecStart=/usr/bin/true\n".encode("ascii")
READ_UNITS = frozenset({
    CANARY, "prp-remote-executor-v11.service", "prp-remote-v11-handoff.service",
    "prp-remote-v11-scheduler.service",
})
POLICY = frozenset({
    ("prp-host", "host.info", "self"),
    ("prp-host", "host.service.restart", CANARY),
} | {("prp-host", "host.service.status", u) for u in READ_UNITS}
  | {("prp-host", op, host_records.RESOURCE) for op in host_records.OPS})
SYSTEMCTL = "/usr/bin/systemctl"
ENV = {"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "LANG": "C"}
STATUS_FIELDS = ("LoadState", "ActiveState", "SubState", "Result")
PIN_FIELDS = ("FragmentPath", "DropInPaths", "NeedDaemonReload", "Names",
              "PropagatesStopTo", "ConsistsOf", "BoundBy", "RequiredBy", "WantedBy")


def _systemctl(*args, timeout):
    return subprocess.run((SYSTEMCTL, "--no-pager", "--no-ask-password", *args),
                          check=True, capture_output=True, text=True,
                          cwd="/", env=ENV, timeout=timeout).stdout


def _show(unit, fields, timeout):
    require(unit in READ_UNITS, "unreviewed service")
    output = _systemctl("show", *("-p" + p for p in fields), "--", unit,
                        timeout=timeout)
    require(len(output) <= 8192, "oversized systemd metadata")
    props = {}
    for line in output.splitlines():
        k, sep, v = line.partition("=")
        require(sep == "=" and k in fields and k not in props, "unexpected metadata")
        props[k] = v
    require(set(props) == set(fields), "missing systemd metadata")
    return props


def _pin_canary(timeout):
    require(os.geteuid() == 0, "canary restart requires local operator")
    for parent in CANARY_PATH.parents:
        info = parent.lstat()
        require(stat.S_ISDIR(info.st_mode) and info.st_uid == 0
                and not info.st_mode & 0o022, "untrusted canary parent")
    fd = os.open(CANARY_PATH, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(stream.fileno())
        require(stat.S_ISREG(info.st_mode) and info.st_uid == 0
                and info.st_nlink == 1 and not info.st_mode & 0o022,
                "untrusted canary unit")
        require(stream.read(len(CANARY_BYTES)+1) == CANARY_BYTES, "canary pin mismatch")
    props = _show(CANARY, PIN_FIELDS, timeout)
    require(props["FragmentPath"] == str(CANARY_PATH) and
            props["DropInPaths"] == "" and props["NeedDaemonReload"] == "no" and
            props["Names"] == CANARY and
            all(props[p] == "" for p in PIN_FIELDS[4:]), "canary unit drift")


def _status(unit, timeout):
    result = _show(unit, STATUS_FIELDS, timeout)
    require(result["LoadState"] == "loaded", "unit not loaded")
    return result


def _finish(store, jid, token, state, code, summary, clock):
    result = None if state == "RECONCILE_REQUIRED" else {
        "exitCode": code, "summary": canonical(summary).decode("ascii")}
    store.finish(jid, token, state, result, clock)
    return store.status(jid)


def run_host_job(store, jid, clock=time.time, *, launch_guard=None):
    """One trusted local claim and one fixed operation. No exposed endpoint.

    The caller must be the installed, authenticated controller with a private
    GrantStore. The immutable POLICY above is independent of signed grants.
    Do not re-run uncertain operations. A systemctl timeout may leave a manager
    job running; record uncertainty, not successful cancellation.
    """
    claimed = store.claim(jid, POLICY, clock, expected_target="prp-host")
    if claimed is None:
        return store.status(jid)
    token = claimed["claim"]
    m = claimed["job"]["manifest"]
    op, resource = m["operation"], m["resource"]
    timeout = m["timeoutSeconds"]
    # A failed preflight before invoking a side effect is a definite failure.
    try:
        require((m["target"], op, resource) in POLICY, "unreviewed operation")
        if op == "host.service.restart":
            _pin_canary(timeout=min(timeout, 10))
        launch = store.launch_status(jid, token, POLICY, clock)
    except (InvalidJob, OSError, subprocess.SubprocessError):
        return _finish(store, jid, token, "FAILED", 1, {"reason": "preflight_denied"}, clock)
    if launch == "CANCEL_REQUESTED":
        return _finish(store, jid, token, "CANCELLED", -15,
                       {"reason": "cancelled_before_launch"}, clock)
    if launch != "READY":
        return _finish(store, jid, token, "FAILED", 1,
                       {"reason": "authorization_expired"}, clock)
    # The installed dispatcher supplies its independently bounded local
    # lease guard. Check after the claim and all potentially slow preflight.
    # This is not a promise of undoing a side effect after launch.
    if launch_guard is not None and not launch_guard():
        return _finish(store, jid, token, "FAILED", 1,
                       {"reason": "dispatch_lease_closed"}, clock)
    try:
        if op == "host.info":
            info = os.uname()
            result = {"system": info.sysname, "release": info.release, "machine": info.machine}
        elif op == "host.service.status":
            result = _status(resource, timeout)
        elif op in host_records.OPS:
            result = host_records.operate(m)
        elif op == "host.service.restart":
            # The only mutable operation is a dedicated pinned no-op canary.
            # Do not pass a caller-chosen service into the restart argv.
            _systemctl("restart", "--", CANARY, timeout=timeout)
            result = _status(CANARY, timeout=min(timeout, 10))
            require(result["ActiveState"] == "active" and
                    result["Result"] == "success", "restart outcome uncertain")
        else:
            raise InvalidJob("unknown operation")
    except host_records.RecordConflict:
        return _finish(store, jid, token, "FAILED", 1, {"reason": "record_conflict"}, clock)
    except (InvalidJob, OSError, subprocess.SubprocessError):
        if op == "host.service.restart" or op in host_records.WRITES:
            return _finish(store, jid, token, "RECONCILE_REQUIRED", None, None, clock)
        return _finish(store, jid, token, "FAILED", 1, {"reason": "read_failed"}, clock)
    return _finish(store, jid, token, "SUCCEEDED", 0, result, clock)
