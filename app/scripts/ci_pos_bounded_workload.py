"""Bounded authenticated POS workload for the existing hosted resource review.

Import only in the isolated evidence harness after its exact-image checks.
No model invocation, no shared host, no user data, no independent deployment.
The caller owns the disposable project and its cleanup.
"""
import concurrent.futures
import http.client
import json
import os
import re
import secrets
import stat
import subprocess
import time
from pathlib import Path

REPO = "micor-cjj-spec/matrix-prp"
HEAD = "427cb62f241c3d057c40784145f97d84466fb7d8"
TREE = "d3b92889b08c786b8ec043b0f465cac178aa49bc"
SERVICES = {"backend": 768, "mysql": 768, "gateway": 128}


def check(condition, reason):
    if not condition:
        raise RuntimeError(reason)


def command(*args):
    return subprocess.check_output(args, text=True, timeout=10).strip()


def guard(work, project, expected_images):
    e = os.environ
    check(e.get("GITHUB_ACTIONS") == "true" and e.get("RUNNER_ENVIRONMENT") == "github-hosted"
          and e.get("RUNNER_OS") == "Linux" and e.get("GITHUB_REPOSITORY") == REPO
          and e.get("GITHUB_REF") == "refs/heads/review/cicd-v2-evidence-replay-20261213"
          and not e.get("DOCKER_HOST") and not e.get("DOCKER_CONTEXT")
          and not any(k.startswith(("PRP_STAGE_", "COMPOSE_")) for k in e),
          "not approved disposable evidence context")
    run, attempt = e["GITHUB_RUN_ID"], e["GITHUB_RUN_ATTEMPT"]
    check(all(re.fullmatch("[1-9][0-9]*", v) for v in (run, attempt)), "invalid run")
    check(project == f"prp-resource-ci-{run}-{attempt}", "wrong project")
    work = Path(work).resolve(strict=True)
    check(work.is_relative_to(Path(e["RUNNER_TEMP"]).resolve(strict=True)), "wrong checkout path")
    check(command("git", "-C", str(work), "rev-parse", "HEAD") == HEAD and
          command("git", "-C", str(work), "rev-parse", "HEAD^{tree}") == TREE, "wrong source")
    check(command("docker", "context", "show") == "default", "nonlocal Docker")
    check(set(expected_images) == set(SERVICES), "incomplete image identity")
    ids = command("docker", "ps", "-q", "--no-trunc", "--filter",
                  "label=com.docker.compose.project=" + project).splitlines()
    check(len(ids) == 3, "wrong service count")
    observed = set()
    for cid in ids:
        fields = command("docker", "inspect", "-f",
            '{{.Id}} {{.Image}} {{index .Config.Labels "com.docker.compose.project"}} {{index .Config.Labels "com.docker.compose.service"}} {{.HostConfig.Memory}} {{.HostConfig.MemorySwap}}', cid).split()
        check(len(fields) == 6, "bad inspection")
        ident, image, owner, svc, limit, swap = fields
        check(ident == cid and owner == project and svc in SERVICES and svc not in observed
              and re.fullmatch("sha256:[0-9a-f]{64}", image) and image == expected_images[svc]
              and int(limit) == int(swap) == SERVICES[svc]*2**20, "unexpected image/cap")
        observed.add(svc)
        if svc == "gateway":
            check(command("docker", "port", cid, "8080/tcp") == "127.0.0.1:18081",
                  "gateway is not exact loopback")
    f = work / ".env"
    check(f.is_file() and not f.is_symlink() and stat.S_IMODE(f.stat().st_mode) == 0o600,
          "unexpected credentials file")
    vals = dict(line.split("=",1) for line in f.read_text().splitlines()
                if line and not line.startswith("#"))
    check(vals["PRP_STAGE_PUBLIC_HOST"] == "prp-test.micor.top"
          and vals["PRP_STAGE_MCP_ENABLED"] == vals["PRP_STAGE_OAUTH_ENABLED"]
          == vals["PRP_STAGE_FIRST_PARTY_LINK_ENABLED"] == "false", "unexpected security mode")
    return vals["PRP_STAGE_ADMIN_USERNAME"], vals["PRP_STAGE_ADMIN_PASSWORD"]


def api(method, path, token=None, payload=None, expected=200):
    # No redirect, proxy, environment-selected origin or caller-provided host.
    check(path.startswith("/api/") and not path.startswith("//") and "://" not in path, "bad path")
    headers = {"Host": "prp-test.micor.top", "Accept": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    body = None
    if payload is not None:
        body = json.dumps(payload).encode()
        headers["Content-Type"] = "application/json"
    c = http.client.HTTPConnection("127.0.0.1", 18081, timeout=10)
    try:
        c.request(method, path, body, headers)
        resp = c.getresponse()
        raw = resp.read(2_000_001)
        check(len(raw) <= 2_000_000, "response too large")
        check(resp.status == expected, f"unexpected HTTP {resp.status} for {method} {path}")
        if expected == 200:
            result = json.loads(raw)
            check(result["code"] == "SUCCESS", "application error")
            return result["data"]
    finally:
        c.close()


def contains(rows, ident):
    return any(r["id"] == ident for r in rows)


def create_owner(admin, suffix):
    code = api("POST", "/api/auth/invitations", admin, {})["code"]
    username, password = "ci_pos_" + suffix, secrets.token_urlsafe(24)
    reg = api("POST", "/api/auth/register", payload={
        "username": username, "password": password, "displayName": "CI synthetic", "invitationCode": code})
    login = api("POST", "/api/auth/login", payload={"username": username, "password": password})
    check(reg["user"]["id"] == login["user"]["id"] and not login["user"]["administrator"], "not ordinary owner")
    user = api("GET", "/api/users/me", login["token"])
    check(user["id"] == login["user"]["id"] and not user["administrator"], "owner mismatch")
    return login["token"], user["id"]


def exercise_owner(token, other, suffix, rounds):
    for i in range(rounds):
        key = f"ci-{suffix}-{i:03d}"
        goal = {"title": "CI synthetic goal " + key, "description": None, "domain": "work",
                "priority": "medium", "successCriteria": None, "targetDate": None, "requestKey": key}
        g = api("POST", "/api/goals", token, goal)
        gid = g["id"]
        check(api("POST", "/api/goals", token, goal)["id"] == gid, "goal replay mismatch")
        api("GET", f"/api/goals/{gid}", other, expected=404)
        check(contains(api("GET", "/api/goals", token), gid), "goal missing")
        check(not contains(api("GET", "/api/goals", other), gid), "foreign goal visible")
        cand = {"predicate": "PREFERS", "value": "CI synthetic preference " + key,
                "validFrom": None, "validTo": None, "sensitivity": "RESTRICTED",
                "requestKey": key + "-memory"}
        check(api("POST", "/api/memory/ai-candidates/inspect", token, [cand])[0]["disposition"] == "NEW",
              "candidate already exists")
        item = api("POST", "/api/memory/ai-candidates", token, [cand])[0]
        mid = item["id"]
        check(item["status"] == "PENDING" and item["sensitivity"] == "RESTRICTED"
              and item["origin"] == "AI_CANDIDATE", "candidate auto-confirmed")
        check(contains(api("GET", "/api/memory/candidates", token), mid), "pending missing")
        check(not contains(api("GET", "/api/memory", token), mid), "pending exported")
        api("GET", f"/api/memory/{mid}", other, expected=404)
        api("POST", f"/api/memory/{mid}/confirm", other, expected=404)
        check(api("POST", f"/api/memory/{mid}/confirm", token)["status"] == "CONFIRMED", "confirm failed")
        check(not contains(api("GET", "/api/memory", token), mid), "restricted exported")
        check(contains(api("GET", "/api/memory/private", token), mid), "confirmed private missing")
        check(not contains(api("GET", "/api/memory/private", other), mid), "foreign memory visible")
    return rounds


def run_workload(work, project, expected_images):
    # Exactly 2 ordinary synthetic accounts, 10 rounds each, 2 concurrent workers.
    username, password = guard(work, project, expected_images)
    admin = api("POST", "/api/auth/login", payload={"username": username, "password": password})
    check(admin["user"]["administrator"], "bootstrap not admin")
    tag = secrets.token_hex(6)
    a, aid = create_owner(admin["token"], tag+"a")
    b, bid = create_owner(admin["token"], tag+"b")
    check(aid != bid, "owners not distinct")
    start = time.monotonic()
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        jobs = [pool.submit(exercise_owner, a, b, tag+"a", 10),
                pool.submit(exercise_owner, b, a, tag+"b", 10)]
        check(sum(job.result() for job in jobs) == 20, "workload incomplete")
    # Caller must check resource counters and dispose all three services/volumes.
    return {"result": "PASS_CI_ONLY", "candidate_head": HEAD, "tree": TREE,
            "owners": 2, "concurrent_workers": 2, "rounds": 20,
            "elapsed_seconds": round(time.monotonic()-start, 3),
            "goal_idempotency": True, "owner_isolation": True,
            "candidate_pending_then_explicit_confirm": True, "restricted_default_excluded": True,
            "model_invocation_tested": False, "proxy_measured": False,
            "host_admission_verified": False, "business_uat_verified": False,
            "production_authorized": False}
