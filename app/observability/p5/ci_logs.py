"""Run real Loki/Alloy on disposable GitHub-hosted runner; synthetic events only."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time
import urllib.parse
import urllib.request
import uuid
from projection import project

HERE = Path(__file__).resolve().parent
OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))
# Exact repository digests observed in first synthetic run 48995505190.
# Not a vulnerability clearance or live deployment approval.
IMAGES = {
    "loki": "grafana/loki@sha256:4c86f2ad5003304c8da84d29da2279b04eb999d716f8089c88e4fa4a44b0781e",
    "alloy": "grafana/alloy@sha256:74a1164f67d9ca7aa08e2d83cbe757bfcc1347376f89b90ac41ab1b668881ee9",
}
IMAGE_IDS = {
    "loki": "sha256:d19c30c3537546ddcc49f437eeb70d730e9eae7f87abeadd97fab83a1cd8844b",
    "alloy": "sha256:62e4d44f0ed5eb106d9110cba3c00f56739b7f4a7fc57e0d73465adf640340fa",
}

def run(*args, timeout=90):
    result = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
    if result.returncode:
        # All arguments/output here belong to isolated synthetic CI, never a real host.
        raise RuntimeError(f"{args[0]} {args[1]} exit={result.returncode}: {result.stderr[-3000:]}")
    return result.stdout.strip()

def check(ok, name):
    if not ok:
        raise AssertionError(name)
    print("OBS_P5_CASE=" + name + ":PASS", flush=True)

def inspect(container):
    return json.loads(run("docker", "inspect", container))[0]

def fetch(url):
    with OPENER.open(url, timeout=3) as response:
        return response.read(262144)

def eventually(fn, seconds=100):
    until = time.monotonic() + seconds
    while time.monotonic() < until:
        try:
            result = fn()
            if result:
                return result
        except (OSError, ValueError):
            pass
        time.sleep(2)
    raise AssertionError("bounded readiness or query timed out")

def main():
    if os.environ.get("GITHUB_ACTIONS") != "true" or os.environ.get("RUNNER_ENVIRONMENT") != "github-hosted":
        raise SystemExit("disposable GitHub-hosted runner required")
    token = uuid.uuid4().hex[:12]
    net = "p5-" + token
    names = {kind: net + "-" + kind for kind in IMAGES}
    created = []
    network_created = False
    with tempfile.TemporaryDirectory(prefix="p5-fixture-") as directory:
        fixture = Path(directory)
        fixture.chmod(0o755)
        good = [b'{"service":"backend","level":"INFO","event":"ready"}',
                b'{"service":"gateway","level":"ERROR","event":"upstream_unavailable"}']
        bad = [b'{"service":"backend","level":"INFO","event":"ready","token":"SYNTHETIC_SECRET"}',
               b'{"service":"backend","level":"INFO","event":"SYNTHETIC_SECRET"}']
        expected = {project(x) for x in good}
        check(None not in expected and len(expected) == 2 and all(project(x) is None for x in bad),
              "projection-positive-and-negative")
        (fixture / "safe.jsonl").write_text("\n".join(sorted(expected))+"\n", encoding="utf-8")
        (fixture / "safe.jsonl").chmod(0o444)
        # No raw fixture, source logs, sockets or host paths in the collector.
        check(set(p.name for p in fixture.iterdir()) == {"safe.jsonl"}, "projected-file-only")
        try:
            refs = {}
            for kind, tag in IMAGES.items():
                run("docker", "pull", "--platform", "linux/amd64", tag, timeout=300)
                image = json.loads(run("docker", "image", "inspect", tag))[0]
                check(image["Os"] == "linux" and image["Architecture"] == "amd64" and tag in image["RepoDigests"]
                      and image["Id"] == IMAGE_IDS[kind],
                      "resolved-image-" + kind)
                refs[kind] = image["Id"]
                print("OBS_P5_IMAGE="+kind+"|"+image["RepoDigests"][0]+"|"+image["Id"], flush=True)
            run("docker", "network", "create", "--internal", net)
            network_created = True
            check(json.loads(run("docker", "network", "inspect", net))[0]["Internal"], "internal-network")
            common = ["--network",net,"--user","65532:65532","--read-only","--cap-drop","ALL",
                      "--security-opt","no-new-privileges=true","--cpus","0.75","--pids-limit","128",
                      "--log-driver","local","--log-opt","max-size=2m","--log-opt","max-file=1",
                      "--log-opt","compress=false"]
            for kind, mem, command in [
                ("loki","512m",["--network-alias","loki","--tmpfs","/tmp/loki:rw,noexec,nosuid,nodev,size=128m,uid=65532,gid=65532,mode=0700",
                 "--mount",f"type=bind,src={HERE/'loki.yml'},dst=/etc/loki/ci.yml,readonly",
                 refs["loki"],"-config.file=/etc/loki/ci.yml"]),
                ("alloy","384m",["--tmpfs","/var/lib/alloy:rw,noexec,nosuid,nodev,size=32m,uid=65532,gid=65532,mode=0700",
                 "--mount",f"type=bind,src={HERE/'config.alloy'},dst=/etc/alloy/ci.alloy,readonly",
                 "--mount",f"type=bind,src={fixture},dst=/fixture,readonly",
                 refs["alloy"],"run","--storage.path=/var/lib/alloy","--server.http.listen-addr=127.0.0.1:12345","/etc/alloy/ci.alloy"]),
            ]:
                name = names[kind]
                # Separate create/start so daemon/OCI failures are diagnosable and failed-start containers are cleaned.
                cid = run("docker","create","--name",name,*common,"--memory",mem,"--memory-swap",mem,*command)
                created.append(name)
                check(inspect(name)["Id"] == cid, "created-"+kind)
                run("docker","start",name)
                data = inspect(name)
                host = data["HostConfig"]
                check(not host.get("PortBindings") and host["ReadonlyRootfs"] and not host["Privileged"]
                      and data["Config"]["User"] == "65532:65532", "boundary-"+kind)
                if kind == "loki":
                    address = data["NetworkSettings"]["Networks"][net]["IPAddress"]
                    url = "http://"+address+":3100"
                    eventually(lambda: fetch(url+"/ready").strip() == b"ready")
            def query():
                query_string = urllib.parse.urlencode({"query":'{job="prp-ops-synthetic"}',
                    "start":str(time.time_ns()-300_000_000_000),"end":str(time.time_ns()),"limit":"100"})
                result = json.loads(fetch(url+"/loki/api/v1/query_range?"+query_string))
                if result.get("status") != "success":
                    return None
                return {line for stream in result["data"]["result"] for _,line in stream["values"]}
            result = eventually(lambda: (lines if (lines := query()) and expected <= lines else None))
            check(result == expected and all("SYNTHETIC_SECRET" not in x for x in result),
                  "real-alloy-loki-exact-projection")
            for name in created:
                state = inspect(name)["State"]
                check(state["Running"] and not state["OOMKilled"], "running-"+name)
            print("OBS_P5_RESOURCES="+run("docker","stats","--no-stream","--format","{{.Name}}|{{.MemUsage}}|{{.CPUPerc}}",*created),flush=True)
            print("OBS_P5_SYNTHETIC_PIPELINE=PASS",flush=True)
        except Exception:
            for name in created:
                try:
                    state = inspect(name)["State"]
                    print("OBS_P5_DIAGNOSTIC="+json.dumps({"name":name,"status":state["Status"],
                          "exit":state["ExitCode"],"oom":state["OOMKilled"],"error":state.get("Error","")}),flush=True)
                    logs = subprocess.run(["docker","logs","--tail","40",name],capture_output=True,text=True,timeout=15)
                    print((logs.stdout+logs.stderr)[-4000:],flush=True)
                except (RuntimeError, OSError, subprocess.SubprocessError, ValueError, KeyError):
                    print("OBS_P5_DIAGNOSTIC_UNAVAILABLE="+name,flush=True)
            raise
        finally:
            failures = []
            for name in reversed(created):
                if subprocess.run(["docker","rm","-f","-v",name],capture_output=True).returncode:
                    failures.append(name)
            if network_created and subprocess.run(["docker","network","rm",net],capture_output=True).returncode:
                failures.append(net)
            if failures:
                raise RuntimeError("scoped disposable cleanup failed")

if __name__ == "__main__":
    main()
