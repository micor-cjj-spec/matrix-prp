"""Offline staging artifact review. This step has no App secret or token."""
import hashlib
import json
from pathlib import Path
import sys
import time
import zipfile

import health


def unpack(path, name, digest):
    raw = path.read_bytes()
    health.require(0 < len(raw) <= 8192 and
                   "sha256:" + hashlib.sha256(raw).hexdigest() == digest, "wrong digest")
    with zipfile.ZipFile(path) as archive:
        health.require(archive.namelist() == [name] and 0 < archive.getinfo(name).file_size <= 2048,
                       "unexpected archive")
        return archive.read(name)


def compare(meta, ctx, now):
    health.require(meta["appId"] == 6448625 and meta["installId"] == 198961965
                   and meta["tokenRevoked"] is True and meta["repo"] == ctx["repository"]
                   and meta["sha"] == ctx["commit"] and str(meta["id"]) == ctx["run"]
                   and str(meta["attempt"]) == ctx["attempt"], "wrong run")
    files = {}
    for name in ("first.json", "health-receipt.json"):
        entry = meta["artifacts"][name]
        files[name] = unpack(Path(name + ".zip"), name, entry["digest"])
        entry["sha256"] = hashlib.sha256(files[name]).hexdigest()
    raw = files["health-receipt.json"]
    obj = json.loads(raw, object_pairs_hook=health.unique)
    expected = health.receipt(files["first.json"], health.encode(obj["second"]), ctx, now)
    health.require(raw == expected, "receipt mismatch")
    for job, key in zip(meta["jobs"], ("first", "second")):
        health.require(job["start"] - 5000 <= obj[key]["observed"]*1000 <= job["end"] + 5000,
                       "outside job time")
    return dict(meta, scope="staging-public-health-only", result="verified", verifiedAt=now,
                serviceIntervalMs=obj["second"]["serviceTimeMs"]-obj["first"]["serviceTimeMs"])


if __name__ == "__main__":
    try:
        context = health.binding(*sys.argv[1:])
        report = compare(json.loads(Path("audit-input.json").read_bytes()), context, int(time.time()))
        with Path("app-review.json").open("xb") as output:
            output.write(health.encode(report))
        print("PASS independent App staging health receipt review")
    except Exception as exc:
        print("Refused staging evidence", type(exc).__name__, file=sys.stderr)
        sys.exit(1)
