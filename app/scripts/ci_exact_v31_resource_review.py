#!/usr/bin/env python3
"""Temporary hosted-runner exact-image capacity rehearsal; never a host admission."""
import hashlib
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import threading
import time
import zipfile

P = pathlib.Path
CAPS = {"backend": 2048 * 2**20, "mysql": 768 * 2**20, "gateway": 128 * 2**20}
IDS = {
    "current": {"backend": "sha256:2ea0e1f8907ee00fd02e0ffe52b05dae43e28733c39681b0bcfb55c4dc6a7d0f",
                "gateway": "sha256:2734ee27413e9e0e939337f2a205ea40ddb9e4d96eca6be51d17f88c0e648548"},
    "old": {"backend": "sha256:885005f3b0cd8e6ea7e36ef53db5e5ddf4fb61a2cd5067240ae45a88cb6c1d54",
            "gateway": "sha256:59ee0f1fa749dafff6f1e7e5ad164218589ddc346739b7d4c06b89887d83f41b"},
}
REVISIONS = {"current": "86af885bd2a7d878774281d8aba384413cec8d54",
             "old": "f6c6abee715c2527231ce942bb3a9ae69528f66a"}
MYSQL = "sha256:1e675fcd2f5817c01d4f8ec4546d34b4508fe7462e333a93ee9a79ef252e9280"
HEAD = "9f1d0fb7dda5f9ad00b9f80b45e041516998a274"
TREE = "058cc32e2e0603da47409abde4661fdc5940d177"
E = os.environ
assert E.get("GITHUB_ACTIONS") == "true" and E.get("RUNNER_ENVIRONMENT") == "github-hosted"
assert E.get("RUNNER_OS") == "Linux" and E.get("GITHUB_REPOSITORY") == "micor-cjj-spec/matrix-prp"
assert E.get("GITHUB_REF") == "refs/heads/review/cicd-v2-evidence-replay-20261213"
assert not E.get("DOCKER_HOST") and not E.get("DOCKER_CONTEXT")
assert not any(k.startswith(("PRP_STAGE_", "COMPOSE_")) for k in E)
assert re.fullmatch(r"[1-9][0-9]*", E["GITHUB_RUN_ID"])
assert re.fullmatch(r"[1-9][0-9]*", E["GITHUB_RUN_ATTEMPT"])
assert P("/sys/fs/cgroup/cgroup.controllers").is_file()
root = P(E["RUNNER_TEMP"]) / "prp-resource-review"
src = P(sys.argv[1]).resolve()
assert src.is_dir() and root.is_dir()
os.umask(0o077)

def run(*args, capture=True, timeout=180, cwd=None):
    r = subprocess.run(args, stdout=subprocess.PIPE if capture else subprocess.DEVNULL,
                       stderr=subprocess.PIPE, text=True, check=False, timeout=timeout, cwd=cwd)
    if r.returncode:
        # Never print env, DB credentials, full inspect, or application response bodies.
        raise RuntimeError("command failed: " + args[0] + " " + args[1] + " (" + str(r.returncode) + ")")
    return r.stdout.strip() if capture else ""

def read_int(p):
    return int(p.read_text().strip())

def kv(p):
    return {k: int(v) for k, v in (line.split() for line in p.read_text().splitlines())}

def filehash(p):
    with p.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()

assert run("docker", "context", "show") == "default"
assert run("git", "-C", str(src), "rev-parse", "HEAD") == HEAD
assert run("git", "-C", str(src), "rev-parse", "HEAD^{tree}") == TREE
project = "prp-resource-ci-" + E["GITHUB_RUN_ID"] + "-" + E["GITHUB_RUN_ATTEMPT"]
for kind in ("ps", "volume", "network"):
    args = ["docker", kind, "-aq"] if kind == "ps" else ["docker", kind, "ls", "-q"]
    assert not run(*args, "--filter", "label=com.docker.compose.project=" + project)
work = src / "app/deploy/mcp-staging"
assert not (work / ".env").exists()
docker_root = P(run("docker", "info", "--format", "{{.DockerRootDir}}"))
assert docker_root.is_absolute() and docker_root.is_dir()
def mem_available():
    return int(next(s.split()[1] for s in P("/proc/meminfo").read_text().splitlines()
                    if s.startswith("MemAvailable:"))) * 1024
def disk_free():
    return {"root": shutil.disk_usage("/").free, "docker_root": shutil.disk_usage(docker_root).free}
def image_tag(group, svc):
    return "prp-mcp-review-" + ("api" if svc == "backend" else "web") + "-ci-only:" + REVISIONS[group][:12]

# Archive extraction is fixed-inventory and bounded by provider ZIP sizes.
for name, size, digest in (
    ("current.zip", 234954979, "f2e8d3de39d13f1175e70d9de954f593b48f6f130c87eee369a75a4f5dfacd2d"),
    ("retained.zip", 234944633, "7f266da9a15dda282102af3ed2aa17195c8ddd5ab6434f89dbfa64193f1195a5"),
):
    p = root / name
    assert p.stat().st_size == size and filehash(p) == digest
with zipfile.ZipFile(root / "retained.zip") as z:
    assert z.namelist() == ["previous.zip"] and z.getinfo("previous.zip").file_size == 234944495
    with z.open("previous.zip") as a, (root / "old.zip").open("xb") as b:
        shutil.copyfileobj(a, b, 1024 * 1024)
assert filehash(root / "old.zip") == "a2f1acc00d18ea20bc5d9893c9f6509b1fbe0f8383d636bcca5dddce500de90f"
for group in ("current", "old"):
    dst = root / group
    dst.mkdir(mode=0o700)
    with zipfile.ZipFile(root / (group + ".zip")) as z:
        names = z.namelist()
        assert set(names) == {"backend-image.tar.gz", "web-image.tar.gz", "REVIEW-MANIFEST.json", "SHA256SUMS"} and len(names) == 4
        for name in names:
            assert z.getinfo(name).file_size < 240_000_000
            with z.open(name) as a, (dst / name).open("xb") as b:
                shutil.copyfileobj(a, b, 1024 * 1024)
    m = json.loads((dst / "REVIEW-MANIFEST.json").read_text())
    assert m["status"] == "CI_REVIEW_ONLY_NO_RELEASE_AUTHORITY" and m["no_host_deployment"] and m["no_registry_push"]
    assert m["github_source_checkout_sha"] == REVISIONS[group]
    assert m["backend_image_id"] == IDS[group]["backend"] and m["gateway_image_id"] == IDS[group]["gateway"]
    expected = {
        "current": {"backend-image.tar.gz": "cdf95e38847cf1b7ae8ea7fd3ebebdfaa0440ebbf5e2c930dbef34a4a961ad67",
                    "web-image.tar.gz": "cc7a610e7266bf062a35b82d6f25b7fce2d882ffa2d37ad49071b565aaef2601"},
        "old": {"backend-image.tar.gz": "c0ca33bc238716e6920497f73d2d75436646bb4641ba19c0af8637ba13e994a4",
                "web-image.tar.gz": "d91a531e2a53fb87fc56209d7c7732b8175c6909ce9f6cde5bad4cf1394d2edc"},
    }[group]
    assert all(filehash(dst / n) == h for n, h in expected.items())

# Compose uses the original reviewed source, with only provisional limits
# and exact local image references overlaid. No external model or proxy test.
run("python3", "prepare_env.py", "--stage-host", "prp-test.micor.top", "--auth-host", "auth-test.micor.top", cwd=work)
run("python3", "check_env.py", "--env-file", ".env", cwd=work)
for group in ("current", "old"):
    overlay = {"services": {}}
    for svc, cap in CAPS.items():
        overlay["services"][svc] = {
            "image": "mysql:8.4" if svc == "mysql" else image_tag(group, svc),
            "pull_policy": "never", "mem_limit": cap, "memswap_limit": cap}
    (root / (group + ".json")).write_text(json.dumps(overlay))

def compose(group, *args, timeout=240):
    return run("docker", "compose", "--project-name", project, "--env-file", ".env", "-f", "compose.yaml",
               "-f", str(root / (group + ".json")), *args, cwd=work, timeout=timeout)
def sql(query):
    return compose("current", "exec", "-T", "mysql", "sh", "-c",
        'MYSQL_PWD="$MYSQL_ROOT_PASSWORD" exec mysql -uroot -N -B matrix_prp_mcp_stage -e "$1"', "sh", query)

rows = []
errors = []
lock = threading.Lock()
stop = threading.Event()
phase = "image_load"
def sample():
    record = {"phase": phase, "monotonic_ns": time.monotonic_ns(), "host_available_bytes": mem_available(),
              "disk_free_bytes": disk_free(), "services": {}}
    names = run("docker", "ps", "-q", "--no-trunc", "--filter", "label=com.docker.compose.project=" + project).splitlines()
    for name in names:
        try:
            fields = run("docker", "inspect", "--format",
                '{{.Id}} {{.State.Pid}} {{.Image}} {{.HostConfig.Memory}} {{.HostConfig.MemorySwap}} {{index .Config.Labels "com.docker.compose.service"}} {{.State.OOMKilled}} {{.RestartCount}}', name).split()
            ident, pid, image, cap, swap, svc, oom, restarts = fields
            assert svc in CAPS and svc not in record["services"] and ident == name
            cg = next(x.split(":", 2)[2] for x in P("/proc/" + pid + "/cgroup").read_text().splitlines() if x.startswith("0::"))
            c = P("/sys/fs/cgroup") / cg.lstrip("/")
            assert c.is_dir() and int(cap) == CAPS[svc] and int(swap) == CAPS[svc]
            data = {"container_id": ident, "image": image, "current": read_int(c / "memory.current"),
                    "peak": read_int(c / "memory.peak"), "limit": read_int(c / "memory.max"),
                    "swap_limit": read_int(c / "memory.swap.max"), "events": kv(c / "memory.events"),
                    "cpu": kv(c / "cpu.stat"), "pids": read_int(c / "pids.current"),
                    "oom_killed": oom == "true", "restart_count": int(restarts)}
            assert data["limit"] == CAPS[svc] and data["swap_limit"] == 0
            record["services"][svc] = data
        except (FileNotFoundError, ProcessLookupError, StopIteration):
            # Short-lived/recreated service may disappear between list/inspect.
            continue
    record["sampled_aggregate_current_bytes"] = sum(v["current"] for v in record["services"].values())
    with lock:
        rows.append(record)
    return record
def sampler():
    while not stop.is_set():
        try:
            sample()
        except Exception as ex:
            errors.append(type(ex).__name__ + ": " + str(ex))
        stop.wait(0.5)
def healthy():
    for _ in range(100):
        try:
            run("curl", "-fsS", "--max-time", "2", "-H", "Host: prp-test.micor.top",
                "http://127.0.0.1:18081/api/health", capture=False, timeout=3)
            return
        except RuntimeError:
            time.sleep(1)
    raise RuntimeError("health startup deadline")
def check_services(group):
    record = sample()
    assert set(record["services"]) == set(CAPS)
    for svc, item in record["services"].items():
        assert item["image"] == (MYSQL if svc == "mysql" else IDS[group][svc])
        assert not item["oom_killed"] and item["restart_count"] == 0
        assert item["events"]["oom"] == 0 and item["events"]["oom_kill"] == 0
    return record
def schema_ok():
    assert sql("SELECT version FROM flyway_schema_history WHERE success=1 ORDER BY installed_rank DESC LIMIT 1") == "31"
    assert sql("SELECT COUNT(*) FROM flyway_schema_history WHERE success=0") == "0"

result = {"source": "disposable_hosted_runner_resource_review", "candidate_head": HEAD, "tree": TREE,
          "source_oci_run": 49007151814, "source_oci_attempt": 1, "source_authenticated": False,
          "scope": "three_service_capped_startup_and_health_web_workload_no_proxy_no_model",
          "caps_bytes": CAPS, "proxy_measured": False, "shared_host_verified": False,
          "production_authorized": False, "deployment_authorized": False, "business_uat_verified": False,
          "baseline_after_archive_extraction": {"available_bytes": mem_available(), "disk_free_bytes": disk_free()},
          "phases": [], "result": "FAILED_OR_INCOMPLETE"}
thread = threading.Thread(target=sampler, daemon=True)
thread.start()
try:
    # Pull only the DB image and require the already-reviewed config identity.
    # Any drift blocks; never substitute another MySQL build.
    run("docker", "pull", "mysql:8.4", capture=False, timeout=180)
    assert run("docker", "image", "inspect", "-f", "{{.Id}}", "mysql:8.4") == MYSQL
    for group in ("current", "old"):
        for svc, archive in (("backend", "backend-image.tar.gz"), ("gateway", "web-image.tar.gz")):
            run("docker", "load", "--input", str(root / group / archive), capture=False, timeout=180)
            tag = image_tag(group, svc)
            assert run("docker", "image", "inspect", "-f", "{{.Id}}", tag) == IDS[group][svc]
            assert run("docker", "image", "inspect", "-f", '{{index .Config.Labels "org.opencontainers.image.revision"}}', tag) == REVISIONS[group]
            assert run("docker", "image", "inspect", "-f", '{{index .Config.Labels "prp.release-authorized"}}', tag) == "false"
    phase = "mysql_start"
    compose("current", "up", "-d", "--no-build", "--pull", "never", "mysql")
    mysql_id = compose("current", "ps", "-q", "mysql")
    for _ in range(100):
        try:
            if (run("docker", "inspect", "-f", "{{.State.Health.Status}}", mysql_id) == "healthy"
                    and sql("SELECT 1") == "1"):
                break
        except RuntimeError:
            pass
        time.sleep(1)
    else:
        raise RuntimeError("mysql startup deadline")
    for name, group in (("old_baseline", "old"), ("current", "current"), ("old_return", "old")):
        phase = name + "_startup"
        start = time.monotonic()
        compose(group, "up", "-d", "--no-deps", "--no-build", "--pull", "never", "--force-recreate", "backend", "gateway")
        healthy()
        schema_ok()
        assert compose(group, "ps", "-q", "mysql") == mysql_id
        ready = check_services(group)
        phase = name + "_workload"
        # Deliberately limited probe workload, not performance or UAT.
        for _ in range(30):
            for route in ("/api/health", "/prp/"):
                run("curl", "-fsS", "--max-time", "3", "-H", "Host: prp-test.micor.top",
                    "http://127.0.0.1:18081" + route, capture=False, timeout=4)
            time.sleep(0.25)
        schema_ok()
        end = check_services(group)
        assert compose(group, "ps", "-q", "mysql") == mysql_id
        result["phases"].append({"phase": name, "startup_to_probe_complete_seconds": round(time.monotonic()-start, 3),
                                "ready": ready, "end": end, "successful_http_probes": 60})
        phase = name + "_stop"
        compose(group, "stop", "gateway", "backend")
    assert len(result["phases"]) == 3
    result["result"] = "PASS_CI_ONLY"
finally:
    phase = "cleanup"
    try:
        compose("current", "down", "--volumes", "--remove-orphans")
        result["cleanup_verified"] = True
        for kind in ("ps", "volume", "network"):
            args = ["docker", kind, "-aq"] if kind == "ps" else ["docker", kind, "ls", "-q"]
            assert not run(*args, "--filter", "label=com.docker.compose.project=" + project)
    except Exception:
        result["cleanup_verified"] = False
        result["result"] = "FAILED_OR_INCOMPLETE"
        raise
    finally:
        stop.set()
        thread.join(timeout=10)
        (work / ".env").unlink(missing_ok=True)
        complete = [row for row in rows if set(row["services"]) == set(CAPS)]
        result["sample_count"] = len(rows)
        result["complete_three_service_sample_count"] = len(complete)
        result["sampled_complete_aggregate_peak_bytes"] = max((row["sampled_aggregate_current_bytes"] for row in complete), default=0)
        result["minimum_host_available_bytes"] = min((row["host_available_bytes"] for row in rows), default=0)
        result["minimum_disk_free_bytes"] = {k: min((row["disk_free_bytes"][k] for row in rows), default=0) for k in ("root", "docker_root")}
        result["sampling_errors"] = errors[:30]
        if errors or not complete or thread.is_alive():
            result["result"] = "FAILED_OR_INCOMPLETE"
        (root / "RESOURCE-REVIEW.json").write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
        (root / "RESOURCE-SAMPLES.json").write_text(json.dumps(rows, indent=2, sort_keys=True) + "\n")
assert result["result"] == "PASS_CI_ONLY"
print("EXACT_V31_THREE_SERVICE_CAPACITY_REVIEW=PASS_CI_ONLY")
