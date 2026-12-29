"""One anonymous staging health GET and offline review of two observations."""
import datetime as dt
import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import socket
import sys
import time

ORIGIN_SHA256 = "be578b938dbadacdc3be33d19cc250d954731fce24975fe63cb529c9ff83e8b5"
HOLD_SHA256 = "8c74fc1861858e18236c8068c1de924185bad33098d88024322c1339b69ff90f"
REPOSITORY = "micor-cjj-spec/matrix-prp"
STATUS = {"http": 200, "code": "SUCCESS", "status": "UP"}
MAX_SKEW = 90
MAX_AGE = 600


def require(ok, message):
    if not ok:
        raise ValueError(message)


def encode(data):
    return (json.dumps(data, sort_keys=True, separators=(",", ":"), allow_nan=False)
            + "\n").encode("ascii")


def unique(pairs):
    data = dict(pairs)
    require(len(data) == len(pairs), "duplicate field")
    return data


def origin():
    # Reuse only the pre-existing staging origin. Do not run the login client.
    source = Path("app/scripts/unified_staging_read_smoke.cjs").read_text("utf-8")
    matches = re.findall(r'^\s*const target="(https://[a-z0-9.-]+)";', source, re.M)
    require(len(matches) == 1, "unexpected target declaration")
    url = matches[0]
    require(hashlib.sha256(url.encode("ascii")).hexdigest() == ORIGIN_SHA256, "wrong origin")
    hold = Path("app/deploy/publication-hold.json").read_bytes()
    require(hashlib.sha256(hold).hexdigest() == HOLD_SHA256, "publication hold changed")
    return url.removeprefix("https://")


def binding(commit, run, attempt):
    require(re.fullmatch("[a-f0-9]{40}", commit), "bad commit")
    for n in run, attempt:
        require(re.fullmatch("[1-9][0-9]{0,19}", n), "bad run")
    return dict(repository=REPOSITORY, commit=commit, run=run, attempt=attempt,
                target="staging", check="public-health-v1")


def validate_body(raw, now):
    require(0 < len(raw) <= 8192, "unexpected response size")
    response = json.loads(raw, object_pairs_hook=unique)
    require(type(response) is dict and response.get("code") == STATUS["code"], "bad code")
    data = response.get("data")
    require(type(data) is dict and data.get("status") == STATUS["status"]
            and data.get("service") == "matrix-prp-backend"
            and data.get("apiContract") == "phase-1-runtime-api", "service mismatch")
    stamp = dt.datetime.fromisoformat(data["time"].replace("Z", "+00:00"))
    require(stamp.tzinfo is not None and abs(stamp.timestamp() - now) <= MAX_SKEW,
            "stale health response")
    return int(stamp.timestamp() * 1000)


def observe(role, context):
    require(role in ("read", "review"), "unknown role")
    client = http.client.HTTPSConnection(origin(), timeout=10)
    try:
        client.request("GET", "/api/health", headers={
            "Accept": "application/json", "Cache-Control": "no-cache, no-store"})
        with client.getresponse() as response:
            require(response.status == 200 and response.getheader("Location") is None
                    and response.headers.get_content_type() == "application/json",
                    "unexpected response")
            raw = response.read(8193)
    finally:
        client.close()
    now = int(time.time())
    return dict(**context, **STATUS, role=role, observed=now,
                serviceTimeMs=validate_body(raw, now))


def validate_record(raw, role, context, now):
    require(0 < len(raw) <= 2048, "bad record size")
    data = json.loads(raw, object_pairs_hook=unique)
    observed, stamp = data["observed"], data["serviceTimeMs"]
    require(type(observed) is int and type(stamp) is int and now-MAX_AGE <= observed <= now+5
            and abs(stamp - observed*1000) <= MAX_SKEW*1000, "invalid observation time")
    require(raw == encode(dict(**context, **STATUS, role=role, observed=observed,
                               serviceTimeMs=stamp)), "record mismatch")
    return data


def receipt(first, second, context, now):
    one = validate_record(first, "read", context, now)
    two = validate_record(second, "review", context, now)
    require(two["observed"] >= one["observed"]-5
            and two["serviceTimeMs"] > one["serviceTimeMs"], "no fresh independent response")
    return encode(dict(**context, **STATUS, first=one, second=two, decision="verified"))


def isolation():
    require(os.getuid() == os.getgid() == 65172, "bad review uid")
    require(not Path("/var/run/docker.sock").exists(), "unexpected docker socket")
    require(all(name == "lo" for _, name in socket.if_nameindex()), "unexpected network")
    status = dict(line.split(":", 1) for line in Path("/proc/self/status").read_text().splitlines()
                  if ":" in line)
    require(status["NoNewPrivs"].strip() == "1" and status["Seccomp"].strip() == "2"
            and all(int(status[k], 16) == 0 for k in
                    ("CapInh", "CapPrm", "CapEff", "CapBnd", "CapAmb")), "bad privileges")
    require(all(os.statvfs(p).f_flag & os.ST_RDONLY for p in ("/", "/review")), "writable input")


def main():
    role, commit, run, attempt = sys.argv[1:]
    ctx = binding(commit, run, attempt)
    if role in ("read", "review"):
        output = encode(observe(role, ctx))
    elif role == "compare":
        isolation()
        output = receipt(Path("first.json").read_bytes(), Path("second.json").read_bytes(),
                         ctx, int(time.time()))
    elif role == "verify":
        raw = Path("health-receipt.json").read_bytes()
        obj = json.loads(raw, object_pairs_hook=unique)
        expected = receipt(encode(obj["first"]), encode(obj["second"]), ctx, int(time.time()))
        require(raw == expected, "receipt mismatch")
        print("PASS staging health read, independent response and run binding")
        return
    else:
        raise ValueError("unsupported role")
    sys.stdout.buffer.write(output)


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print("Health review refused:", type(error).__name__, file=sys.stderr)
        sys.exit(1)
