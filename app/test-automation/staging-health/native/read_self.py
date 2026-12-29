"""Single local read. No request parser, credentials, host mounts or network."""
import json
import os
from pathlib import Path
import socket
import time


def check(value):
    if not value:
        raise RuntimeError("self check refused")


def read_self():
    check(os.getuid() == os.getgid() == 65172)
    check(not Path("/var/run/docker.sock").exists())
    check(all(name == "lo" for _, name in socket.if_nameindex()))
    check(all(os.statvfs(p).f_flag & os.ST_RDONLY for p in ("/", "/check")))
    fields = dict(line.split(":", 1) for line in Path("/proc/self/status").read_text().splitlines()
                  if ":" in line)
    check(fields["NoNewPrivs"].strip() == "1" and fields["Seccomp"].strip() == "2")
    check(all(int(fields[k], 16) == 0 for k in ("CapInh", "CapPrm", "CapEff", "CapBnd", "CapAmb")))
    # Same fixed os.uname fields as host.info/self. No host identifiers leave the process.
    info = os.uname()
    check(info.sysname == "Linux" and info.machine == "x86_64" and 0 < len(info.release) < 256)
    print(json.dumps(dict(linux=True, x64=True, kernelReleasePresent=True, isolated=True,
                          observed=int(time.time())), separators=(",", ":")))


if __name__ == "__main__":
    read_self()
