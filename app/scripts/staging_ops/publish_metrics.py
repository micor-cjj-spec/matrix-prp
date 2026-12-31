"""One-way staging telemetry. No task input, listener, application mounts or arguments."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

# Run with python3 -IB. Only this administrator-owned directory supplies modules.
sys.path.insert(0, str(Path(__file__).resolve().parent))
import collect


DESTINATION = Path("/var/lib/prp-staging-metrics")
WINDOWS = (5, 15, 60)
UNAVAILABLE = (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError)


def sample():
    payload = dict(version=1, sampled=round(time.time()*1000), containers={},
                   windows={str(m): {} for m in WINDOWS})
    for role in collect.ROLES:
        try:
            cid, state = collect.inspect(role)
            logs = {}
            for minutes in WINDOWS:
                try:
                    counts = collect.log_counts(role, cid, minutes)
                    logs[str(minutes)] = {k.removeprefix(role): v for k, v in counts.items()}
                except UNAVAILABLE:
                    continue
            # Discard the entire role if identity, state or restart count changed.
            if (cid, state) != collect.inspect(role):
                continue
        except UNAVAILABLE:
            continue
        payload["containers"][role] = {k.removeprefix(role): v for k, v in state.items()}
        for window, row in logs.items():
            payload["windows"][window][role] = row
    return payload


def publish():
    payload = sample()
    if not 0 <= round(time.time()*1000)-payload["sampled"] <= 25000:
        raise ValueError("sample age")
    with tempfile.NamedTemporaryFile(dir=DESTINATION, mode="w", delete=False) as handle:
        try:
            json.dump(payload, handle, separators=(",", ":"))
            handle.flush()
            os.fchmod(handle.fileno(), 0o640)
            os.fsync(handle.fileno())
            os.replace(handle.name, DESTINATION/"snapshot.json")
        finally:
            Path(handle.name).unlink(missing_ok=True)


if __name__ == "__main__":
    if len(sys.argv) != 1 or os.geteuid() == 0:
        raise SystemExit("Dedicated unprivileged process required")
    try:
        publish()
    except Exception:
        raise SystemExit("Staging metrics unavailable") from None
