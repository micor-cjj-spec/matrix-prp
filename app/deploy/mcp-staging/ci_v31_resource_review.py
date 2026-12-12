"""Read-only measurement around the existing exact-archive CI rehearsal.

No Docker mutations here except invoking the original, guarded smoke script.
No credentials, database contents, raw process environment or paths in receipts.
A sampled peak is a lower bound, not production capacity approval.
"""
import json
import os
import re
import subprocess
import time
from pathlib import Path

ROOT = Path("/sys/fs/cgroup")
REPO = "micor-cjj-spec/matrix-prp"
BRANCH = "feat/personal-os-v31-main-promotion-20261127"
ID = re.compile(r"[0-9a-f]{64}")
EVENTS = ("low", "high", "max", "oom", "oom_kill", "oom_group_kill")


def command(*args):
    return subprocess.check_output(args, text=True, timeout=10).strip()


def guard():
    e = os.environ
    if not (e.get("GITHUB_ACTIONS") == "true" and
            e.get("RUNNER_ENVIRONMENT") == "github-hosted" and
            e.get("RUNNER_OS") == "Linux" and e.get("GITHUB_REPOSITORY") == REPO and
            e.get("GITHUB_EVENT_NAME") == "pull_request" and
            e.get("PRP_CI_V31_ROLLBACK_REQUIRED") == "YES" and
            not e.get("DOCKER_HOST") and not e.get("DOCKER_CONTEXT") and
            not any(k.startswith(("PRP_STAGE_", "COMPOSE_")) for k in e)):
        raise ValueError("not isolated PR501 rehearsal")
    p = json.loads(Path(e["GITHUB_EVENT_PATH"]).read_text())["pull_request"]
    if (p["number"], p["head"]["repo"]["full_name"], p["head"]["ref"]) != (501, REPO, BRANCH):
        raise ValueError("not exact same-repository PR")
    run, attempt = e["GITHUB_RUN_ID"], e["GITHUB_RUN_ATTEMPT"]
    if not all(re.fullmatch(r"[1-9][0-9]*", x) for x in (run, attempt)):
        raise ValueError("invalid run identity")
    if command("docker", "context", "show") != "default" or not (ROOT / "cgroup.controllers").is_file():
        raise ValueError("unsupported Docker or cgroup context")
    checkout = command("git", "rev-parse", "HEAD")
    if checkout != e.get("GITHUB_SHA"):
        raise ValueError("checkout mismatch")
    temp = Path(e["RUNNER_TEMP"]).resolve(strict=True)
    docker_root = Path(command("docker", "info", "--format", "{{.DockerRootDir}}")).resolve(strict=True)
    projects = (f"prp-mcp-oci-ci-{run}-{attempt}", f"prp-mcp-v31-restore-ci-{run}-{attempt}")
    return checkout, command("git", "rev-parse", "HEAD^{tree}"), temp, docker_root, projects


def mem_available():
    for line in Path("/proc/meminfo").read_text().splitlines():
        if line.startswith("MemAvailable:"):
            return int(line.split()[1]) * 1024
    raise ValueError("MemAvailable unavailable")


def disk_free(path):
    s = os.statvfs(path)
    return s.f_bavail * s.f_frsize


def read_container(cid, project):
    if not ID.fullmatch(cid):
        raise ValueError("invalid container ID")
    fields = command("docker", "inspect", "-f",
        '{{.Id}} {{.Image}} {{.State.Pid}} {{index .Config.Labels "com.docker.compose.project"}} {{index .Config.Labels "com.docker.compose.service"}}',
        cid).split()
    if len(fields) != 5 or fields[0] != cid or fields[3] != project or fields[4] not in ("backend", "gateway", "mysql"):
        raise ValueError("unexpected container identity")
    if not re.fullmatch(r"sha256:[0-9a-f]{64}", fields[1]):
        raise ValueError("invalid image identity")
    pid = int(fields[2])
    if pid <= 0:
        raise FileNotFoundError("container stopped")
    cg = [x.split(":", 2)[2] for x in Path(f"/proc/{pid}/cgroup").read_text().splitlines() if x.startswith("0::")]
    if len(cg) != 1:
        raise ValueError("not cgroup v2")
    path = (ROOT / cg[0].lstrip("/")).resolve(strict=True)
    if not path.is_relative_to(ROOT) or path == ROOT:
        raise ValueError("invalid cgroup path")
    limit = (path / "memory.max").read_text().strip()
    events = dict(x.split() for x in (path / "memory.events").read_text().splitlines())
    if not {"oom", "oom_kill", "max"} <= events.keys():
        raise ValueError("missing cgroup event counters")
    return {"id": cid, "project": project, "service": fields[4], "image": fields[1],
            "current": int((path / "memory.current").read_text()),
            "peak": int((path / "memory.peak").read_text()),
            "limit": None if limit == "max" else int(limit),
            "events": {k: int(events[k]) for k in EVENTS if k in events}}


def sample(projects, temp, docker_root):
    rows, misses = [], 0
    for p in projects:
        ids = command("docker", "ps", "--no-trunc", "-q", "--filter", f"label=com.docker.compose.project={p}")
        for cid in ids.splitlines():
            try:
                rows.append(read_container(cid, p))
            except (FileNotFoundError, ProcessLookupError, subprocess.CalledProcessError):
                # During recreation, a container can vanish between list and read.
                misses += 1
    return {"available": mem_available(), "temp_free": disk_free(temp),
            "docker_free": disk_free(docker_root), "rows": rows, "races": misses}


def summarize(samples):
    if not samples:
        raise ValueError("no resource samples")
    containers = {}
    for sample_row in samples:
        for c in sample_row["rows"]:
            key = c["id"]
            if key not in containers:
                containers[key] = {k: c[k] for k in ("id", "project", "service", "image", "limit")}
                containers[key].update({"samples": 0, "observed_current_max": 0, "observed_cgroup_peak_max": 0,
                                        "events_max": {}})
            out = containers[key]
            if any(out[k] != c[k] for k in ("project", "service", "image", "limit")):
                raise ValueError("container identity or limit drift")
            out["samples"] += 1
            out["observed_current_max"] = max(out["observed_current_max"], c["current"])
            out["observed_cgroup_peak_max"] = max(out["observed_cgroup_peak_max"], c["peak"])
            for k, v in c["events"].items():
                out["events_max"][k] = max(v, out["events_max"].get(k, 0))
    return {"sample_count": len(samples), "container_read_races": sum(s["races"] for s in samples),
            "sampled_aggregate_current_max": max(sum(c["current"] for c in s["rows"]) for s in samples),
            "sum_individual_observed_peaks": sum(c["observed_cgroup_peak_max"] for c in containers.values()),
            "host_available_min": min(s["available"] for s in samples),
            "runner_temp_free_start": samples[0]["temp_free"],
            "runner_temp_free_min": min(s["temp_free"] for s in samples),
            "docker_free_start": samples[0]["docker_free"],
            "docker_free_min": min(s["docker_free"] for s in samples),
            "containers": sorted(containers.values(), key=lambda c: c["id"])}


def main():
    checkout, tree, temp, docker_root, projects = guard()
    script = Path(__file__).resolve().with_name("smoke_disposable.sh")
    samples = [sample(projects, temp, docker_root)]
    if samples[0]["rows"]:
        raise ValueError("expected fresh disposable projects")
    start = time.monotonic()
    child = subprocess.Popen(["bash", str(script), "--review-archive"])
    try:
        while child.poll() is None:
            time.sleep(1)
            samples.append(sample(projects, temp, docker_root))
        if child.returncode:
            return child.returncode
    except BaseException:
        # The original smoke script owns cleanup; do not kill or mutate other projects.
        child.wait()
        raise
    evidence = temp / "prp-reviewed-oci-runtime"
    import hashlib
    receipts = {}
    for name in ("OCI-RUNTIME-REVIEW.json", "V31-RESTORE-REVIEW.json", "V31-ROLLBACK-REVIEW.json"):
        raw = (evidence / name).read_bytes()
        data = json.loads(raw)
        if (data["checkout_commit"], data["checkout_tree"], data["result"]) != (checkout, tree, "PASS_CI_ONLY"):
            raise ValueError("rehearsal receipt mismatch")
        if (data["run_id"], data["run_attempt"]) != (int(os.environ["GITHUB_RUN_ID"]), int(os.environ["GITHUB_RUN_ATTEMPT"])):
            raise ValueError("rehearsal run mismatch")
        receipts[name] = (data, "sha256:" + hashlib.sha256(raw).hexdigest())
    runtime, restore, rollback = (receipts[n][0] for n in receipts)
    expected = {v["container_id"] for v in runtime["before"]["services"].values()}
    expected.add(restore["restored_mysql_id"])
    expected.update(p[k] for p in rollback["phases"] for k in ("backend_id", "gateway_id"))
    summary = summarize(samples)
    seen = {c["id"] for c in summary["containers"]}
    missing = sorted(expected - seen)
    if missing:
        raise ValueError("expected runtime/rollback containers not all sampled")
    if any(c["events_max"].get(k, 0) for c in summary["containers"] for k in ("oom", "oom_kill", "oom_group_kill")):
        raise ValueError("observed OOM event")
    result = {"schema_version": 1, "source": "disposable_ci_v31_resource_observation",
              "result": "OBSERVED_CI_ONLY", "checkout_commit": checkout, "checkout_tree": tree,
              "run_id": int(os.environ["GITHUB_RUN_ID"]), "run_attempt": int(os.environ["GITHUB_RUN_ATTEMPT"]),
              "duration_seconds": round(time.monotonic() - start, 3),
              "sample_interval_requested_seconds": 1,
              "receipt_digests": {n: v[1] for n, v in receipts.items()},
              "expected_container_coverage": True, **summary,
              "scope": "archive load, disposable startup, synthetic restore and rollback health checks",
              "representative_business_workload_verified": False,
              "proxy_resource_peak_verified": False, "host_admission_verified": False,
              "shared_stage_verified": False, "production_authorized": False,
              "deployment_authorized": False}
    with (evidence / "V31-RESOURCE-REVIEW.json").open("x") as f:
        json.dump(result, f, indent=2, sort_keys=True)
        f.write("\n")
    print("V31_RESOURCE_OBSERVATION=CI_ONLY")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
