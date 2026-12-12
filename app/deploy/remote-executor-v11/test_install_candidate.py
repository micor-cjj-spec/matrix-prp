"""Package inventory and closed layout tests in a disposable directory."""
import importlib.util
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

HERE = Path(__file__).parent
spec = importlib.util.spec_from_file_location(
    "install_candidate", HERE / "scheduler-review" / "install_candidate.py")
i = importlib.util.module_from_spec(spec)
spec.loader.exec_module(i)


class InstallerTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        for name in ("opt", "etc/systemd/system", "var/lib", "usr/local/libexec"):
            (self.root / name).mkdir(parents=True, exist_ok=True)
        self.files = {dest: b"reviewed fixture\n" for dest in i.FILES.values()}
        self.uid = os.geteuid()

    def test_complete_fixed_inventory(self):
        for source in i.FILES:
            path = HERE / source.removeprefix(i.PREFIX)
            self.assertTrue(path.is_file(), source)
        self.assertEqual(len(i.plan(self.files)), 17)

    def test_closed_layout_and_no_overwrite(self):
        i.install_layout(self.root, self.files, self.uid)
        for name, raw in self.files.items():
            self.assertEqual((self.root / name).read_bytes(), raw)
        for name in (i.CONFIG, i.STATE):
            self.assertEqual((self.root / name).stat().st_mode & 0o777, 0o700)
        self.assertFalse((self.root / i.CONFIG / "dispatch-lease.json").exists())
        self.assertFalse((self.root / i.STATE / "jobs.sqlite").exists())
        with self.assertRaises(RuntimeError):
            i.install_layout(self.root, self.files, self.uid)

    def test_preexisting_file_prevents_all_writes(self):
        name = next(p for p in self.files if p.startswith(i.SYSTEMD))
        existing = self.root / name
        existing.write_bytes(b"preserve")
        with self.assertRaises(RuntimeError):
            i.install_layout(self.root, self.files, self.uid)
        self.assertEqual(existing.read_bytes(), b"preserve")
        self.assertFalse((self.root / i.HOST).exists())

    def test_symlink_parent_and_extra_file_denied(self):
        (self.root / "opt").rmdir()
        (self.root / "opt").symlink_to(self.root / "var")
        with self.assertRaises(RuntimeError):
            i.install_layout(self.root, self.files, self.uid)
        with self.assertRaises(RuntimeError):
            i.plan({**self.files, "etc/ssh/sshd_config": b"no"})

    def test_git_blob_identity_and_mode(self):
        raw = b"reviewed fixture\n"
        sha = i.blob_id(raw)
        name = i.PREFIX + "protocol.py"
        line = ("100644 blob "+sha+"\t"+name+"\0").encode()
        with patch.object(i, "git", side_effect=[line, str(len(raw)).encode(), raw]):
            self.assertEqual(i.tracked_blob(self.root, "a"*40, name), raw)
        bad = line.replace(b"100644", b"120000")
        with patch.object(i, "git", return_value=bad), self.assertRaises(RuntimeError):
            i.tracked_blob(self.root, "a"*40, name)
        with patch.object(i, "git", side_effect=[line, str(len(raw)).encode(), b"x"*len(raw)]):
            with self.assertRaises(RuntimeError):
                i.tracked_blob(self.root, "a"*40, name)


if __name__ == "__main__":
    unittest.main()
