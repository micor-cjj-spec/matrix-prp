"""One fixed staging sample per invocation. No inbound socket or shell."""
import fcntl
import http.client
import json
import os
from pathlib import Path
import re
import selectors
import shutil
import stat
import subprocess
import tempfile
import time

ROOT = Path("/var/lib/prp-staging-ops")
PROJECT = "prp-mcp-stage"
ROLES = ("backend", "gateway")
KINDS = ("RESOURCES", "CONTAINERS", "HEALTH", "LOGS", "ALL")
STATES = ("created", "running", "paused", "restarting", "removing", "exited", "dead")
HEALTH = ("none", "starting", "healthy", "unhealthy")
FORMAT = ('{{.Id}} {{index .Config.Labels "com.docker.compose.project"}} '
          '{{index .Config.Labels "com.docker.compose.service"}} {{.HostConfig.Privileged}} '
          '{{.State.Status}} {{.RestartCount}} '
          '{{with index .State "Health"}}{{.Status}}{{else}}none{{end}} {{json .NetworkSettings.Ports}}')


def docker(*args, logs=False):
    # Bound combined Docker output including stderr. Never persist the source lines.
    with subprocess.Popen(["/usr/bin/docker", "--host", "unix:///var/run/docker.sock", *args],
                          stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT if logs else subprocess.DEVNULL,
                          env={"PATH": "/usr/bin:/bin", "HOME": "/nonexistent"}) as proc:
        try:
            end = time.monotonic() + 3
            data = bytearray()
            with selectors.DefaultSelector() as selector:
                selector.register(proc.stdout, selectors.EVENT_READ)
                while selector.select(max(0, end - time.monotonic())):
                    chunk = os.read(proc.stdout.fileno(), 16384)
                    if not chunk:
                        if proc.wait(timeout=max(0, end - time.monotonic())) == 0:
                            return data.decode("utf-8", errors="replace")
                        break
                    data.extend(chunk)
                    if len(data) > (524288 if logs else 8192) or time.monotonic() >= end:
                        break
            raise ValueError("unavailable")
        finally:
            if proc.poll() is None:
                proc.kill()


def inspect(role):
    if role not in ROLES:
        raise ValueError("role")
    row = docker("inspect", "--type", "container", "--format", FORMAT, PROJECT + "-" + role + "-1")
    cid, project, service, privileged, state, restarts, health, ports = row.strip().split(" ", 7)
    if not re.fullmatch("[0-9a-f]{64}", cid) or (project, service, privileged) != (PROJECT, role, "false"):
        raise ValueError("identity")
    if role == "gateway" and state == "running":
        if json.loads(ports).get("8080/tcp") != [{"HostIp": "127.0.0.1", "HostPort": "18081"}]:
            raise ValueError("binding")
    return cid, {role+"State": STATES.index(state), role+"Restarts": int(restarts),
                 role+"Health": HEALTH.index(health)}


def resources():
    def cpu():
        values = list(map(int, Path("/proc/stat").read_text().splitlines()[0].split()[1:9]))
        return sum(values), values[3] + values[4]
    t, idle = cpu()
    time.sleep(0.35)
    t2, idle2 = cpu()
    mem = {k: int(v) for k, v in re.findall(r"^(MemTotal|MemAvailable):\s+(\d+)", Path("/proc/meminfo").read_text(), re.M)}
    disk = shutil.disk_usage("/")
    return {"cpuPct": round(100*(1-(idle2-idle)/(t2-t))), "cores": os.cpu_count(),
            "load100": round(os.getloadavg()[0]*100), "memMiB": mem["MemTotal"]//1024,
            "availableMiB": mem["MemAvailable"]//1024, "diskMiB": disk.total//1048576,
            "freeMiB": disk.free//1048576}


def health():
    # A single fixed loopback route. No redirects or client-supplied addresses.
    start = time.monotonic()
    conn = http.client.HTTPConnection("127.0.0.1", 18081, timeout=3)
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


def log_counts(role, cid, minutes):
    if role not in ROLES or not re.fullmatch("[0-9a-f]{64}", cid) or minutes not in (5, 15, 60):
        raise ValueError("scope")
    lines = docker("logs", "--since", str(minutes)+"m", "--tail", "501", cid, logs=True).splitlines()
    counts = {"Lines": min(len(lines), 500), "Limited": int(len(lines) > 500),
              "Errors": 0, "Warnings": 0, "Timeouts": 0, "ServerErrors": 0}
    for line in lines[-500:]:
        for field, pattern in (("Errors", r"\b(?:error|fatal|panic|exception)\b|\[crit\]"),
                               ("Warnings", r"\bwarn(?:ing)?\b"), ("Timeouts", r"\b(?:timeout|timed out)\b"),
                               ("ServerErrors", r'"\s+5[0-9]{2}(?:\s|$)')):
            counts[field] += int(bool(re.search(pattern, line, re.I)))
    return {role+k: v for k, v in counts.items()}


def collect(kind, minutes):
    if kind not in KINDS or type(minutes) is not int or minutes not in (5, 15, 60):
        raise ValueError("request")
    values = {}
    failed = False
    if kind in ("RESOURCES", "ALL"):
        try:
            values.update(resources())
        except (OSError, ValueError, ArithmeticError, KeyError, IndexError):
            failed = True
    if kind != "RESOURCES":
        for role in ROLES:
            if kind == "HEALTH" and role != "gateway":
                continue
            try:
                cid, stats = inspect(role)
                if kind in ("CONTAINERS", "ALL"):
                    values.update(stats)
                if kind in ("LOGS", "ALL"):
                    try:
                        values.update(log_counts(role, cid, minutes))
                    except (ValueError, OSError, subprocess.SubprocessError):
                        failed = True
                if role == "gateway" and kind in ("HEALTH", "ALL"):
                    if stats["gatewayState"] != 1:
                        failed = True
                    else:
                        values.update(health())
            except (ValueError, OSError, KeyError, TypeError, AttributeError, subprocess.SubprocessError, http.client.HTTPException):
                failed = True
    return ("FAILED" if not values else "PARTIAL" if failed else "SUCCEEDED"), values


def bounded_read(path):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as f:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > 4096:
            raise ValueError("input")
        return json.loads(f.read(4097))


def once(root):
    out = root/"out"
    with (out/".lock").open("a") as lock:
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
        if result.exists() and bounded_read(result)["id"] == msg["id"]:
            return

        def emit(status, metrics):
            with tempfile.NamedTemporaryFile(mode="w", dir=out, delete=False) as f:
                json.dump(dict(msg, status=status, metrics=metrics, sampled=round(time.time()*1000)), f)
                os.fchmod(f.fileno(), 0o640)
            os.replace(f.name, result)

        emit("RUNNING", {})
        emit(*collect(msg["kind"], msg["minutes"]))


if __name__ == "__main__":
    try:
        once(ROOT)
    except Exception:
        raise SystemExit("Staging measurement unavailable") from None
