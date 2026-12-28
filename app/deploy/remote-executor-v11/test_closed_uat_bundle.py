"""Offline inventory and isolated imports for the read-only staging review."""
from contextlib import redirect_stderr, redirect_stdout
import hashlib
import io
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

import closed_uat_bundle as bundle


# Check import origins and selected Python audit events in a clean process.
# This is a regression check, not an operating-system sandbox.
SMOKE = """
import importlib, pathlib, sys
from unittest.mock import create_autospec, patch

archive = sys.argv[1]
stdlib = tuple(pathlib.Path(folder) for folder in sys.path)
denied = []

def offline(event, args):
    if event == 'open':
        path, mode, _ = args
        if isinstance(path, str) and mode in ('r', 'rb'):
            source = pathlib.Path(path)
            if path == archive or ('..' not in source.parts and any(p in source.parents for p in stdlib)):
                return
    elif not (event.startswith('socket.') or event in (
            'sqlite3.connect', 'subprocess.Popen', 'os.system', 'os.exec', 'os.posix_spawn')):
        return
    denied.append(event)
    raise AssertionError(event)

sys.addaudithook(offline)
sys.path.insert(0, archive)
import host_event_source
import host_readonly_receipts as pilot
import host_receipt_outbox as outbox
import host_ingress
from protocol import InvalidJob

for filename in sys.argv[2:]:
    module = importlib.import_module(filename[:-3])
    assert pathlib.Path(module.__file__) == pathlib.Path(archive) / filename

actor = dict(id=12345, login='test-publisher[bot]', type='Bot')
box = create_autospec(outbox.ReceiptOutbox, instance=True)
# Supply only the host file inputs. Exercise admission_enabled and lease_valid
# from the archive, including an expiry exactly on the boundary.
for legacy, lease in (
    (True, b'{}'),
    (False, FileNotFoundError()),
    (False, b'{'),
    (False, b'{"version":1,"issuedAt":100,"expiresAt":150}'),
    (False, b'{"version":1,"issuedAt":151,"expiresAt":200}'),
):
    with (patch.object(host_ingress.os.path, 'lexists', return_value=legacy) as gate,
          patch.object(host_ingress, 'read_private', side_effect=[lease]) as read,
          patch.object(host_ingress, 'identities') as keys,
          patch.object(host_ingress, 'request_store') as store,
          patch.object(host_ingress, '_OWNER_LOOKUP') as lookup):
        try:
            pilot.stage_readonly_event(b'{}', box, actor, clock=lambda: 150)
        except InvalidJob as exc:
            assert str(exc) == 'admission closed'
        else:
            raise AssertionError('closed admission accepted input')
        gate.assert_called_once_with('/etc/matrix-prp-chat-shell/execution.enabled')
        if legacy:
            read.assert_not_called()
        else:
            read.assert_called_once_with(host_ingress.LEASE, 0o600, 1024)
        keys.assert_not_called()
        store.assert_not_called()
        lookup.assert_not_called()
        assert not box.mock_calls
# A valid synthetic lease must still fail before any private access. Leave
# the packaged verifier binding untouched and exercise both admission paths.
with (patch.object(host_ingress.os.path, 'lexists', return_value=False),
      patch.object(host_ingress, 'read_private',
                   return_value=b'{"version":1,"issuedAt":100,"expiresAt":200}') as read,
      patch.object(host_ingress, 'identities') as keys,
      patch.object(host_ingress, 'request_store') as store,
      patch.object(host_ingress, 'accept') as accept):
    for attempt in (lambda: host_ingress.process_event(b'{}', clock=lambda: 150),
                    lambda: pilot.stage_readonly_event(b'{}', box, actor, clock=lambda: 150)):
        read.reset_mock()
        try:
            attempt()
        except InvalidJob as exc:
            assert str(exc) == 'independent verifier unavailable'
        else:
            raise AssertionError('admission without an independent verifier')
        read.assert_called_once_with(host_ingress.LEASE, 0o600, 1024)
        keys.assert_not_called()
        store.assert_not_called()
        accept.assert_not_called()
        assert not box.mock_calls
assert not denied, denied

# Exercise the hook itself with synthetic audit events and no real I/O.
for event, args in (
    ('open', ('outside.txt', 'r', 0)),
    ('open', (archive, 'w', 1)),
    ('sqlite3.connect', (':memory:',)),
    ('socket.connect', ()),
    ('subprocess.Popen', ()),
):
    try:
        sys.audit(event, *args)
    except AssertionError:
        assert denied.pop() == event
    else:
        raise AssertionError('audit check inactive')
"""


class ClosedBundleTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.path = self.root / "review.zip"

    def invoke(self, *args):
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            bundle.main(list(map(str, args)))

    def source_copy(self):
        src = self.root / "source"
        src.mkdir()
        for name in bundle.SOURCES:
            shutil.copyfile(bundle.ROOT / name, src / name)
        self.enterContext(patch.object(bundle, "ROOT", src))
        return src

    def test_exact_readonly_inventory(self):
        expected = {"bridge", "executor", "host_controller", "host_event_source", "host_ingress",
                    "host_ops", "host_readonly_receipts", "host_receipt_outbox", "host_records",
                    "host_task_transport", "protocol", "task_grant",
                    "readonly_evidence", "readonly_review"}
        with zipfile.ZipFile(io.BytesIO(bundle.snapshot())) as z:
            self.assertEqual(z.namelist(), sorted(x + ".py" for x in expected))
            for entry in z.infolist():
                self.assertEqual(entry.external_attr >> 16, stat.S_IFREG | 0o444)
                self.assertEqual(hashlib.sha256(z.read(entry)).hexdigest(), bundle.SOURCES[entry.filename])

    def test_reproducible_and_unlisted_files_ignored(self):
        original = bundle.snapshot()
        src = self.source_copy()
        for name in ("test_fixture.py", "recipient.key", "jobs.sqlite", "admission-lease.json",
                     "uat_receipt_bot.py", "host_receipt_publisher.py", "__main__.py"):
            (src / name).write_bytes(b"not part of this snapshot")
        os.utime(src / "host_ingress.py", (1, 1))
        self.assertEqual(bundle.snapshot(), original)

    def test_changed_or_missing_module_blocks_before_output(self):
        path = self.source_copy() / "host_ingress.py"
        path.write_bytes(path.read_bytes() + b"\n")
        with self.assertRaises(SystemExit):
            self.invoke("--write", self.path)
        self.assertFalse(self.path.exists())
        path.unlink()
        with self.assertRaises(FileNotFoundError):
            bundle.snapshot()

    def test_reject_symlink_and_fifo(self):
        path = self.source_copy() / "host_readonly_receipts.py"
        orig = path.rename(path.with_suffix(".original"))
        path.symlink_to(orig)
        with self.assertRaises(OSError):
            bundle.snapshot()
        path.unlink()
        os.mkfifo(path)
        with self.assertRaises(ValueError):
            bundle.snapshot()

    def test_dry_run_write_verify_and_no_replace(self):
        self.invoke()
        self.assertFalse(self.path.exists())
        self.invoke("--write", self.path)
        self.assertEqual(self.path.stat().st_mode & 0o077, 0)
        self.invoke("--verify", self.path)
        self.path.write_bytes(b"preserve")
        with self.assertRaises(SystemExit):
            self.invoke("--write", self.path)
        self.assertEqual(self.path.read_bytes(), b"preserve")

    def test_verify_rejects_changed_truncated_or_appended_data(self):
        data = bundle.snapshot()
        for variant in (b"X" + data[1:], data[:-1], data + b"unexpected"):
            self.path.write_bytes(variant)
            with self.assertRaises(SystemExit):
                self.invoke("--verify", self.path)

    def test_zip_imports_and_closed_admission_without_checkout(self):
        self.invoke("--write", self.path)
        subprocess.run([sys.executable, "-ISB", "-c", SMOKE, str(self.path), *bundle.SOURCES],
                       cwd=self.root, env={"LANG": "C", "PATH": "/usr/bin:/bin"},
                       check=True, timeout=20)
        self.assertEqual(list(self.root.iterdir()), [self.path])

    def test_zip_outbox_setup_is_separate_and_exclusive(self):
        self.invoke("--write", self.path)
        script = """
import pathlib, stat, sys
sys.path.insert(0, sys.argv[1])
from host_receipt_outbox import ReceiptOutbox

path = pathlib.Path.cwd() / 'receipt-outbox.sqlite'
ReceiptOutbox.initialize(path)
assert stat.S_IMODE(path.stat().st_mode) == 0o600
before = path.read_bytes()
try:
    ReceiptOutbox.initialize(path)
except FileExistsError:
    pass
else:
    raise AssertionError('existing outbox replaced')
assert before and path.read_bytes() == before
"""
        subprocess.run([sys.executable, "-ISB", "-c", script, str(self.path)],
                       cwd=self.root, env={"LANG": "C", "PATH": "/usr/bin:/bin"},
                       check=True, timeout=20)
