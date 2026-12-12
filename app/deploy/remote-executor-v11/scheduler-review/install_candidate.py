"""Reviewed closed-state installation candidate. No activation, keys or ingress.

Run only locally from a trusted, reviewed checkout. The package is read from
one exact Git commit, not the working tree. Installation refuses to overwrite
anything and requires the same bytes on current main. No service is started,
enabled or reloaded; no production files, GitHub variables, sudoers or SSH
configuration are written. A separate review is required for live admission.
"""
import argparse
import contextlib
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess

PREFIX = "app/deploy/remote-executor-v11/"
REVIEW = PREFIX + "scheduler-review/"
REPO = "micor-cjj-spec/matrix-prp"
HOLD = "a6b2d96412701189378ecc727b59cad837d7ad2a"
INSTALLER = REVIEW + "install_candidate.py"
HOST = "opt/matrix-prp-remote-host-v1/"
SYSTEMD = "etc/systemd/system/"
CONFIG = "etc/matrix-prp-remote-host-v1"
STATE = "var/lib/matrix-prp-remote-host-v1"
MAX_FILE = 1024 * 1024
LOCK = Path("/run/lock/prp-p75c1-local.lock")
HEX40 = re.compile(r"[0-9a-f]{40}")
FILES = {
    **{PREFIX + name: HOST + name for name in
       ("protocol.py", "executor.py", "bridge.py", "task_grant.py",
        "host_ops.py", "host_task_transport.py", "host_controller.py", "host_records.py",
        "host_ingress.py")},
    REVIEW + "dispatch-entry.py": HOST + "dispatch-entry.py",
    REVIEW + "admission-entry.py": HOST + "admission-entry.py",
    PREFIX + "scheduler.py": "usr/local/libexec/prp-rex-v11-scheduler.py",
    **{REVIEW + name: SYSTEMD + name for name in
       ("prp-remote-v11-scheduler.service", "prp-remote-v11-scheduler.timer",
        "prp-remote-host-dispatch.service", "prp-remote-host-dispatch.timer",
        "prp-remote-host-canary.service")},
}
NEW_DIRS = {HOST.rstrip("/"): 0o755, CONFIG: 0o700, STATE: 0o700}
GATES = (
    "/etc/matrix-prp-chat-shell/execution.enabled",
    "/etc/matrix-prp-remote-executor-v11/receiver.enabled",
    "/etc/matrix-prp-remote-executor-v11/worker.enabled",
    "/etc/matrix-prp-remote-executor-v11/sandbox.enabled",
    "/etc/matrix-prp-remote-executor-v11/scheduler-lease.json",
)
OLD_UNITS = ("prp-remote-executor-v11.service",
             "prp-remote-v11-handoff.service", "prp-rex-d-acceptance.service")


def need(ok, reason):
    if not ok:
        raise RuntimeError(reason)


def git(repo, *args):
    return subprocess.run(
        ("/usr/bin/git", "--no-replace-objects", "-C", str(repo), *args),
        check=True, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        timeout=15, env={"PATH": "/usr/bin:/bin", "LANG": "C",
                         "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null",
                         "GIT_NO_REPLACE_OBJECTS": "1"}).stdout


def check_commit(repo, commit):
    need(type(commit) is str and HEX40.fullmatch(commit), "exact commit required")
    need(git(repo, "rev-parse", "--verify", commit+"^{commit}").strip()
         == commit.encode("ascii"), "commit identity mismatch")


def blob_id(raw):
    return hashlib.sha1(b"blob "+str(len(raw)).encode("ascii")+b"\0"+raw).hexdigest()


def tracked_blob(repo, commit, name):
    line = git(repo, "ls-tree", "-z", commit, "--", name)
    match = re.fullmatch(rb"100644 blob ([0-9a-f]{40})\t([^\0]+)\0", line)
    need(match is not None and match[2] == name.encode("ascii"), "not a regular tracked file")
    size = int(git(repo, "cat-file", "-s", match[1].decode("ascii")))
    need(0 < size <= MAX_FILE, "invalid package file size")
    raw = git(repo, "cat-file", "blob", match[1].decode("ascii"))
    need(len(raw) == size and blob_id(raw) == match[1].decode("ascii"), "blob mismatch")
    return raw


def bundle(repo, commit):
    check_commit(repo, commit)
    hold = tracked_blob(repo, commit, "app/deploy/publication-hold.json")
    need(blob_id(hold) == HOLD, "publication hold drift")
    result = {}
    for source, dest in FILES.items():
        raw = tracked_blob(repo, commit, source)
        if source.endswith(".py"):
            compile(raw, source, "exec")
        result[dest] = raw
    return result


def plan(files):
    need(set(files) == set(FILES.values()), "unexpected package inventory")
    return [{"destination": "/"+name, "bytes": len(raw),
             "sha256": hashlib.sha256(raw).hexdigest(), "mode": "0644"}
            for name, raw in sorted(files.items())]


def trusted_dir(path, uid):
    s = path.lstat()
    need(stat.S_ISDIR(s.st_mode) and s.st_uid == uid and not s.st_mode & 0o022,
         "untrusted install directory")


def trusted_chain(root, path, uid):
    need(path == root or root in path.parents, "outside installation root")
    for part in (path, *path.parents):
        trusted_dir(part, uid)
        if part == root:
            break


def preflight_layout(root, files, uid):
    plan(files)
    for relative in NEW_DIRS:
        p = root / relative
        trusted_chain(root, p.parent, uid)
        need(not os.path.lexists(p), "new directory already exists")
    for relative in files:
        p = root / relative
        if relative.startswith(HOST):
            need(p.parent == root / HOST, "unexpected host layout")
        else:
            trusted_chain(root, p.parent, uid)
        need(not os.path.lexists(p), "destination already exists")


def write_new(path, raw, mode):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, mode)
    with os.fdopen(fd, "wb") as out:
        os.fchmod(out.fileno(), mode)
        out.write(raw)
        out.flush()
        os.fsync(out.fileno())
    fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def install_layout(root, files, uid):
    """Fixed destinations; test uses a disposable local root, CLI never does."""
    preflight_layout(root, files, uid)
    for relative, mode in NEW_DIRS.items():
        p = root / relative
        p.mkdir(mode=mode)
        p.chmod(mode)
    for relative, raw in sorted(files.items()):
        path = root / relative
        trusted_chain(root, path.parent, uid)
        write_new(path, raw, 0o644)
    for relative, raw in files.items():
        p = root / relative
        s = p.lstat()
        need(stat.S_ISREG(s.st_mode) and s.st_uid == uid and s.st_nlink == 1
             and stat.S_IMODE(s.st_mode) == 0o644 and p.read_bytes() == raw,
             "installed file verification failed")


def output(*args):
    return subprocess.run(args, check=True, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL, text=True, timeout=20).stdout.strip()


@contextlib.contextmanager
def maintenance_lock():
    # Same cooperative lock used by C.1/C.2 and the V1.1 scheduler.
    fd = os.open(LOCK, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try:
        info = os.fstat(fd)
        need(stat.S_ISREG(info.st_mode) and info.st_uid == 0 and
             info.st_nlink == 1 and stat.S_IMODE(info.st_mode) == 0o600,
             "untrusted maintenance lock")
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        current = LOCK.lstat()
        need((current.st_dev, current.st_ino) == (info.st_dev, info.st_ino),
             "maintenance lock replaced")
        yield
    finally:
        os.close(fd)


def host_preflight(repo, candidate, files):
    need(os.geteuid() == 0, "local root operator required")
    need(all(not os.path.lexists(p) for p in GATES), "existing execution gate open")
    main = output("gh", "api", "repos/"+REPO+"/commits/main", "--jq", ".sha")
    check_commit(repo, main)
    need(bundle(repo, main) == files, "candidate not present on current main")
    need(tracked_blob(repo, main, INSTALLER) == tracked_blob(repo, candidate, INSTALLER)
         == Path(__file__).read_bytes(), "installer provenance mismatch")
    need(output("gh", "variable", "get", "PRP_REX_V11_ENABLED", "-R", REPO) == "false",
         "relay must remain closed")
    for unit in OLD_UNITS:
        state = output("/usr/bin/systemctl", "show", "-p", "ActiveState", "--value", unit)
        need(state == "inactive", "existing executor not idle")
    # No competing job or locally loaded preexisting new unit.
    jobs = output("/usr/bin/systemctl", "list-jobs", "--no-legend", "--no-pager")
    new_units = [Path(p).name for p in files if p.startswith(SYSTEMD)]
    for unit in (*OLD_UNITS, *new_units):
        need(not any(unit in line.split() for line in jobs.splitlines()), "unit job pending")
    for unit in new_units:
        state = output("/usr/bin/systemctl", "show", "-p", "LoadState", "--value", unit)
        need(state == "not-found", "new unit already loaded")
    preflight_layout(Path("/"), files, 0)
    return main


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, required=True)
    parser.add_argument("--commit", required=True)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--plan", action="store_true")
    mode.add_argument("--install-closed", action="store_true")
    args = parser.parse_args()
    files = bundle(args.repo, args.commit)
    print(json.dumps({"commit": args.commit, "files": plan(files)}, indent=2))
    if args.plan:
        print("REX_INSTALL_PLAN=PASS")
        return
    need(os.geteuid() == 0, "local root operator required")
    # Local explicitly invoked closed-state installation only. An unexpected
    # partial write must be inspected; do not blindly overwrite on retry.
    os.umask(0o077)
    with maintenance_lock():
        main_sha = host_preflight(args.repo, args.commit, files)
        install_layout(Path("/"), files, 0)
        need(all(not os.path.lexists(p) for p in GATES), "gate changed during install")
        need(not os.path.lexists("/"+CONFIG+"/dispatch-lease.json"), "unexpected lease")
        need(not os.path.lexists("/"+STATE+"/jobs.sqlite"), "unexpected database")
        need(output("gh", "variable", "get", "PRP_REX_V11_ENABLED", "-R", REPO)
             == "false", "relay changed during install")
    print("REX_INSTALL_MAIN="+main_sha)
    print("REX_INSTALL_CLOSED=PASS")
    print("REX_ACTIVATION=NOT_PERFORMED")


if __name__ == "__main__":
    main()
