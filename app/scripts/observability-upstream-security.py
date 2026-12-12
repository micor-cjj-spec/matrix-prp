"""Read-only public image security comparison; disposable hosted CI only."""
import json
import os
import re
import secrets
import subprocess
import sys

SCANNER = "ghcr.io/aquasecurity/trivy@sha256:8f6bb947dbc528902e11f2f5be52f7b519f6a39d5d148f41166f2040499768fb"
GROUPS = {
    "prometheus": {
        # Quay v3.13.6 returned manifest unknown in run 49002318013.
        # Official per-architecture Docker Hub regular images (not distroless).
        "prometheus-patch": "prom/prometheus-linux-amd64:v3.13.6",
        "prometheus-latest-patch": "prom/prometheus-linux-amd64:v3.13.7",
        # New stable minor series, comparison only; no production replacement.
        "prometheus-stable-minor": "prom/prometheus-linux-amd64:v3.17.0",
    },
    "grafana": {
        "grafana-patch": "grafana/grafana:13.3.3",
        "grafana-minor": "grafana/grafana:13.4.0",
    },
    "grafana-ubuntu": {
        "grafana-ubuntu": "grafana/grafana:13.4.0-ubuntu",
        "grafana-ubuntu-slim": "grafana/grafana:13.4.0-ubuntu-slim",
    },
    "supporting": {
        "alertmanager": "quay.io/prometheus/alertmanager:v0.28.1",
        "alertmanager-stable": "prom/alertmanager:v0.35.1",
        "blackbox-stable": "prom/blackbox-exporter-linux-amd64:v0.30.0",
        "blackbox": "quay.io/prometheus/blackbox-exporter@sha256:ea1c7aa3ef3f307cd03e85f34abb604478ccb90b567fc690da0cd9776da76b13",
    },
    "logs": {
        "loki": "grafana/loki@sha256:4c86f2ad5003304c8da84d29da2279b04eb999d716f8089c88e4fa4a44b0781e",
        "alloy": "grafana/alloy@sha256:74a1164f67d9ca7aa08e2d83cbe757bfcc1347376f89b90ac41ab1b668881ee9",
    },
}

def run(*args, timeout=480):
    p = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
    if p.returncode:
        raise RuntimeError(f"{args[0]} {args[1]} failed: {p.stderr[-2000:]}")
    return p.stdout.strip()

def main():
    if os.getenv("GITHUB_ACTIONS") != "true" or os.getenv("RUNNER_ENVIRONMENT") != "github-hosted":
        raise SystemExit("disposable hosted CI only")
    if len(sys.argv) != 2 or sys.argv[1] not in GROUPS:
        raise SystemExit("invalid fixed image group")
    cache = "obs450-upstream-" + secrets.token_hex(6)
    run("docker", "volume", "create", cache)
    try:
        run("docker", "pull", "--platform", "linux/amd64", SCANNER)
        for key, candidate in GROUPS[sys.argv[1]].items():
            run("docker", "pull", "--platform", "linux/amd64", candidate)
            image = json.loads(run("docker", "image", "inspect", candidate))[0]
            repo = candidate.split("@")[0] if "@" in candidate else candidate.rsplit(":", 1)[0]
            refs = [x for x in image["RepoDigests"] if x.split("@")[0] in (repo, "docker.io/"+repo)
                    and re.fullmatch(r"sha256:[0-9a-f]{64}", x.split("@")[-1])]
            if len(refs) != 1 or image["Os"] != "linux" or image["Architecture"] != "amd64":
                raise RuntimeError("unexpected image identity")
            ref = refs[0]
            if "@" in candidate and ref != candidate:
                raise RuntimeError("pinned digest mismatch")
            print("OBS_UPSTREAM_IMAGE="+key+"|"+ref+"|"+image["Id"], flush=True)
            raw = run("docker", "run", "--rm", "--platform", "linux/amd64", "--cap-drop", "ALL",
                "--security-opt", "no-new-privileges=true", "--mount", "type=volume,src="+cache+",dst=/cache",
                SCANNER, "image", "--image-src", "remote", "--platform", "linux/amd64", "--cache-dir", "/cache",
                "--scanners", "vuln", "--severity", "HIGH,CRITICAL", "--ignorefile", "/dev/null",
                "--format", "json", "--timeout", "7m", "--exit-code", "0", ref)
            report = json.loads(raw)
            targets = report.get("Results")
            if not isinstance(targets, list) or not targets:
                raise RuntimeError("no scanned targets")
            rows = set()
            for target in targets:
                for item in target.get("Vulnerabilities") or []:
                    row = tuple(str(x or "") for x in (target.get("Target"), item.get("Severity"),
                        item.get("VulnerabilityID"), item.get("PkgName"), item.get("InstalledVersion"), item.get("FixedVersion")))
                    rows.add(row)
            for row in sorted(rows):
                print("OBS_UPSTREAM_FINDING="+key+"|"+json.dumps(row), flush=True)
            print("OBS_UPSTREAM_COUNTS="+key+"|"+json.dumps({"targets":len(targets),
                "high_rows":sum(row[1]=="HIGH" for row in rows),
                "critical_rows":sum(row[1]=="CRITICAL" for row in rows),
                "unique_cves":len({row[2] for row in rows})}), flush=True)
        print("OBS_UPSTREAM_SCAN=EVIDENCE_ONLY; LIVE_APPROVAL=NO_GO", flush=True)
    finally:
        run("docker", "volume", "rm", cache)

if __name__ == "__main__":
    main()
