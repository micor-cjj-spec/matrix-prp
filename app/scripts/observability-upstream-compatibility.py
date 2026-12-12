"""Isolated upstream-image compatibility against immutable canonical tests.
No deployed candidate, real data, source mutation, or shared runtime access.
"""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import types

BASE = "fb144920b0befbabcf86fbc8a38dc690a469f203"
PROM = "prom/prometheus-linux-amd64@sha256:295d34eaac6077215ba64a18e08775dfe634edbce2415dae00e907d561150d80"
GRAF = "grafana/grafana@sha256:0dcf4655bb133fe9f477dadc16c89b28d3da234b4598221ea693c391ac0d68b2"
PINS = {PROM:"sha256:6b80d1bfeb2301fb093d7ee42e312d017322b7b784b0c563a8e3850cd1227cba",
        GRAF:"sha256:3b3c2137b369800528bd8085ff938dc16c7f7e1966c005bdc67e6cfa09a1ba2f"}
OLD_PROM = "quay.io/prometheus/prometheus@sha256:aafa9d694e6a883c02db516d9f6e5b84e14195f49a2a6456a4cca815edda72b9"
OLD_GRAF = "grafana/grafana@sha256:81556409ba48b2b922e0adb69a2511337d8ba7578f11962eefa6149a2d815101"

def run(*args):
    return subprocess.check_output(args, text=True, timeout=300).strip()

def replace_once(source, old, new):
    if source.count(old) != 1:
        raise RuntimeError("source anchor mismatch: " + old[:100])
    return source.replace(old, new)

def load(path, name, substitutions=()):
    raw = path.read_bytes()
    blob = hashlib.sha1(b"blob " + str(len(raw)).encode() + b"\0" + raw).hexdigest()
    rel = str(path.relative_to(Path.cwd()))
    if run("git", "rev-parse", BASE + ":" + rel) != blob:
        raise RuntimeError("source blob mismatch")
    print("OBS_COMPAT_SOURCE="+rel+"|"+blob, flush=True)
    source = raw.decode()
    for old, new in substitutions:
        source = replace_once(source, old, new)
    module = types.ModuleType(name)
    module.__file__ = str(path)
    sys.modules[name] = module
    sys.path.insert(0, str(path.parent))
    exec(compile(source, str(path), "exec"), module.__dict__)
    return module

def main():
    if os.getenv("GITHUB_ACTIONS") != "true" or os.getenv("RUNNER_ENVIRONMENT") != "github-hosted":
        raise SystemExit("disposable hosted CI only")
    if len(sys.argv) != 2 or sys.argv[1] not in ("smoke", "capacity", "pilot", "p2", "alerts"):
        raise SystemExit("invalid fixed compatibility group")
    if run("git", "rev-parse", "HEAD") != BASE or run("git", "diff", "--name-only", "HEAD"):
        raise RuntimeError("canonical detached clean tree required")
    group = sys.argv[1]
    for ref, expected in PINS.items():
        if group in ("p2","alerts") and ref == GRAF:
            continue
        run("docker", "pull", "--platform", "linux/amd64", ref)
        image = json.loads(run("docker", "image", "inspect", ref))[0]
        if image["Id"] != expected or image["Os"] != "linux" or image["Architecture"] != "amd64" or ref not in image["RepoDigests"]:
            raise RuntimeError("scanned image identity mismatch")
        print("OBS_COMPAT_PIN="+ref+"|"+expected, flush=True)
    obs = Path.cwd() / "app/observability"
    if group in ("smoke", "capacity", "pilot"):
        smoke = load(obs/"ci_smoke.py", "ci_smoke", (
            ('"quay.io/prometheus/prometheus:v3.13.5"', repr(PROM)),
            ('"grafana/grafana:13.3.2"', repr(GRAF)),
            ('== "3.13.5"', '== "3.17.0"'),
            ('== "13.3.2"', '== "13.4.0"'),
        ))
        if group == "smoke":
            smoke.main()
        elif group == "capacity":
            load(obs/"ci_capacity.py", "compat_capacity").main()
        else:
            load(obs/"ci_pilot.py", "compat_pilot", (
                ('repo = tag.rsplit(":", 1)[0]', 'repo = tag.split("@")[0] if "@" in tag else tag.rsplit(":", 1)[0]'),
                ('== "3.13.5"', '== "3.17.0"'),
                ('== "13.3.2"', '== "13.4.0"'),
            )).main()
    elif group == "p2":
        load(obs/"integration/ci_integration.py", "compat_p2", ((OLD_PROM, PROM),)).main()
    else:
        load(obs/"p3/ci_alerts.py", "compat_alerts", ((OLD_PROM, PROM),)).main()
    if run("git", "diff", "--name-only", "HEAD"):
        raise RuntimeError("canonical source mutated")
    print("OBS_UPSTREAM_COMPAT="+group+":PASS; CI_ONLY", flush=True)

if __name__ == "__main__":
    main()
