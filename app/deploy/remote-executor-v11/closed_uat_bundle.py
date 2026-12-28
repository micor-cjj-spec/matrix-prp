"""Build or verify the offline #506 source snapshot. No install or dispatch."""
import argparse
import hashlib
import io
import os
from pathlib import Path
import stat
import zipfile


# LF sources from cea579af with direct owner lookup removed from admission.
# No discovery from the workspace, environment, or a supplied archive.
SOURCES = {
    "bridge.py": "9c41fe75a5a7766507a7a5659e26404668ebfccc133e409f7abd0048e0c5aa88",
    "executor.py": "a18bc246e6050e97a0b9e3d2d9c459b7d595cb62c04a04d765e6448919fc4b35",
    "host_controller.py": "606681ddb8a21a9c04a9a225c3630fb927614af4395ea3a7793cb371632368a6",
    "host_event_source.py": "b79c335ad33dcf30be936e5ab35d5076d7edfc7cb8f39d6a90b78838945030ea",
    "host_ingress.py": "61c53194fede33cf60e7b283f24ff98f502fa969bc537254e3240cdaadb21d71",
    "host_ops.py": "f7121f8bf6e32651347f29dfccf93a72f308c3335776cb489fa1cc6e1a393164",
    "host_readonly_receipts.py": "39bc4c4f95617cc2cc3900e59596be6e9e6e0bc94bc86f64c9fe032a26701639",
    "host_receipt_outbox.py": "8c9239efead712363c843c979b4a376d4eaa9beff949050a6bc13681b72775cb",
    "host_records.py": "fb4ada4042121ab308de8a814536cdcfd4d9a0276f04b2afe7407a5b652c2e75",
    "host_task_transport.py": "5e0f834a7d9e8cf69ef3e9f653842a8c9f561299ec08ba6371d103473abecc37",
    "protocol.py": "2dbc71f0e08133f7d96d2dcde1f98091689fd8c4fe98fc556b70e0d3c3f6c379",
    "task_grant.py": "b8b1a2ed69fcf64d7744f877a3cc138ed47e85b5718f2f1f98ced13807f0ead8"
}
ROOT = Path(__file__).resolve().parent
MAX_FILE = 1024 * 1024


def read_regular(path, limit):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= limit:
            raise ValueError("invalid input type or size")
        data = stream.read(limit + 1)
        if len(data) != info.st_size:
            raise ValueError("input length changed")
        return data


def snapshot():
    """Build only in memory until every approved source has been checked."""
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_STORED) as archive:
        for name, digest in sorted(SOURCES.items()):
            raw = read_regular(ROOT / name, MAX_FILE)
            if hashlib.sha256(raw).hexdigest() != digest:
                raise ValueError("unreviewed source: " + name)
            info = zipfile.ZipInfo(name, date_time=(2000, 1, 1, 0, 0, 0))
            info.create_system = 3
            info.external_attr = (stat.S_IFREG | 0o444) << 16
            archive.writestr(info, raw)
    return out.getvalue()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--write", type=Path, help="create a new local ZIP, never replace")
    mode.add_argument("--verify", type=Path, help="compare bytes without extracting")
    args = parser.parse_args(argv)
    try:
        data = snapshot()
        if args.write is not None:
            fd = os.open(args.write, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
            with os.fdopen(fd, "wb") as stream:
                stream.write(data)
        if args.verify is not None and read_regular(args.verify, len(data)) != data:
            raise ValueError("archive mismatch")
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    print(f"files={len(SOURCES)} bytes={len(data)} sha256={hashlib.sha256(data).hexdigest()}")


if __name__ == "__main__":
    main()
