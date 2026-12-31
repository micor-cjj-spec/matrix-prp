"""Non-root staging worker. Fixed probes only, no Docker API, log access or shell."""
import fcntl
import http.client
import json
import os
from pathlib import Path
import re
import shutil
import signal
import stat
import tempfile
import threading
import time

ROOT = Path("/exchange")
KINDS = ("RESOURCES", "HEALTH", "ALL", "CONTAINERS", "LOGS")


def resources():
    def cpu():
        values = list(map(int, Path("/proc/stat").read_text().splitlines()[0].split()[1:9]))
        return sum(values), values[3] + values[4]
    t, idle = cpu()
    time.sleep(5)
    t2, idle2 = cpu()
    mem = {k: int(v) for k, v in re.findall(r"^(MemTotal|MemAvailable):\s+(\d+)", Path("/proc/meminfo").read_text(), re.M)}
    disk = shutil.disk_usage("/")
    return {"cpuPct": round(100*(1-(idle2-idle)/(t2-t))), "cores": os.cpu_count(),
            "load100": round(os.getloadavg()[0]*100), "memMiB": mem["MemTotal"]//1024,
            "availableMiB": mem["MemAvailable"]//1024, "diskMiB": disk.total//1048576,
            "freeMiB": disk.free//1048576}


def health():
    # A single fixed private staging route. No redirects or client-supplied addresses.
    start = time.monotonic()
    conn = http.client.HTTPConnection("prp-mcp-stage-gateway-1", 8080, timeout=3)
    try:
        conn.request("GET", "/api/health", headers={"Host": "prp-test.micor.top", "Connection": "close"})
        response = conn.getresponse()
        payload = response.read(4097)
        up = False
        if response.status == 200 and len(payload) <= 4096:
            doc = json.loads(payload)
            up = (doc.get("code") == "SUCCESS" and doc.get("data", {}).get("status") == "UP"
                  and doc["data"].get("service") == "matrix-prp-backend")
        return {"http": response.status, "up": int(up), "latencyMs": round((time.monotonic()-start)*1000)}
    finally:
        conn.close()


LIMITS = {
    "CONTAINERS": {"State": 6, "Restarts": 2147483647, "Health": 3},
    "LOGS": {"Lines": 500, "Limited": 1, "Errors": 500, "Warnings": 500,
             "Timeouts": 500, "ServerErrors": 500},
}
FEED = Path("/telemetry/snapshot.json")


def unique(items):
    result = dict(items)
    if len(result) != len(items):
        raise ValueError("duplicate")
    return result


def snapshot(kind, minutes, created):
    # Optional feed. Only a sample started after enqueue may satisfy this task.
    if not FEED.parent.is_dir():
        return {}
    deadline = time.monotonic() + 35
    while True:
        try:
            doc = bounded_read(FEED)
            if (type(doc) is not dict or set(doc) != {"version", "sampled", "containers", "windows"}
                    or type(doc["version"]) is not int or doc["version"] != 1
                    or type(doc["sampled"]) is not int):
                raise ValueError("format")
            age = round(time.time()*1000) - doc["sampled"]
            if doc["sampled"] >= created and 0 <= age <= 30000:
                break
        except FileNotFoundError:
            pass
        if time.monotonic() >= deadline:
            return {}
        time.sleep(0.5)
    windows = doc["windows"]
    if type(windows) is not dict or set(windows) != {"5", "15", "60"}:
        raise ValueError("windows")
    selected = {}
    groups = [("CONTAINERS", doc["containers"], True)]
    groups.extend(("LOGS", values, key == str(minutes)) for key, values in windows.items())
    for scope, rows, current in groups:
        if type(rows) is not dict or not rows.keys() <= {"backend", "gateway"}:
            raise ValueError("targets")
        for role, row in rows.items():
            if type(row) is not dict or row.keys() != LIMITS[scope].keys():
                raise ValueError("group")
            for field, maximum in LIMITS[scope].items():
                value = row[field]
                if type(value) is not int or not 0 <= value <= maximum:
                    raise ValueError("value")
                if scope == "LOGS" and field not in ("Lines", "Limited") and value > row["Lines"]:
                    raise ValueError("count")
                if current and kind in ("ALL", scope):
                    selected[role+field] = value
    return selected


def measure(kind, minutes=15, created=None):
    metrics = {}
    for scope, probe in (("RESOURCES", resources), ("HEALTH", health)):
        if kind in (scope, "ALL"):
            try:
                metrics.update(probe())
            except (OSError, ValueError, TypeError, KeyError, ArithmeticError,
                    AttributeError, RecursionError, http.client.HTTPException):
                continue
    if kind in ("CONTAINERS", "LOGS", "ALL") and created is not None:
        try:
            metrics.update(snapshot(kind, minutes, created))
        except (OSError, ValueError, TypeError, KeyError, RecursionError):
            pass
    if not metrics:
        return "FAILED", {}
    sizes = {"ALL": 28, "CONTAINERS": 6, "LOGS": 12, "HEALTH": 3, "RESOURCES": 7}
    return ("SUCCEEDED" if len(metrics) == sizes[kind] else "PARTIAL"), metrics


def bounded_read(path):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as f:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > 4096:
            raise ValueError("input")
        return json.loads(f.read(4097), object_pairs_hook=unique)


def once(root):
    out = root/"out"
    fd = os.open(out/".lock", os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as lock:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise ValueError("lock")
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        request = root/"in"/"request.json"
        if not request.exists():
            return
        msg = bounded_read(request)
        if not isinstance(msg, dict) or set(msg) != {"id", "kind", "minutes", "created"}:
            raise ValueError("shape")
        if not isinstance(msg["id"], str) or not re.fullmatch("[a-f0-9]{32}", msg["id"]):
            raise ValueError("id")
        if type(msg["created"]) is not int or not 0 <= round(time.time()*1000)-msg["created"] < 60000:
            return
        if msg["kind"] not in KINDS or type(msg["minutes"]) is not int or msg["minutes"] not in (5, 15, 60):
            raise ValueError("scope")
        result = out/"result.json"
        if result.exists():
            last = bounded_read(result)
            if last["id"] == msg["id"] or last["created"] >= msg["created"]:
                return

        def emit(status, metrics):
            with tempfile.NamedTemporaryFile(mode="w", dir=out, delete=False) as f:
                try:
                    json.dump(dict(msg, status=status, metrics=metrics, sampled=round(time.time()*1000)), f)
                    os.fchmod(f.fileno(), 0o640)
                    f.flush()
                    os.fsync(f.fileno())
                    if bounded_read(request) == msg:
                        os.replace(f.name, result)
                        return True
                    return False
                finally:
                    Path(f.name).unlink(missing_ok=True)

        if emit("RUNNING", {}):
            emit(*measure(msg["kind"], msg["minutes"], msg["created"]))


def main():
    flags = dict(line.split(":", 1) for line in Path("/proc/self/status").read_text().splitlines() if ":" in line)
    if (os.geteuid() != 65283 or os.getegid() != 65283 or int(flags["CapEff"], 16)
            or int(flags["NoNewPrivs"]) != 1 or Path("/var/run/docker.sock").exists()
            or os.access(FEED.parent, os.W_OK) or os.access(ROOT/"in", os.W_OK) or not os.access(ROOT/"out", os.W_OK)):
        raise SystemExit("Invalid staging worker isolation")
    stopped = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stopped.set())
    failed = False
    while not stopped.is_set():
        try:
            once(ROOT)
            failed = False
        except (OSError, ValueError, KeyError, TypeError, RecursionError):
            if not failed:
                print("Staging exchange unavailable", flush=True)
            failed = True
        stopped.wait(1)


if __name__ == "__main__":
    main()
