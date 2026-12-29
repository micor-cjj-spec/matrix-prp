import hashlib
from pathlib import Path
import tempfile
import unittest
import zipfile

from audit import unpack


class ArchiveTests(unittest.TestCase):
    def test_single_bound_file(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "data.zip"
            for name, size in (("first.json", 30), ("../first.json", 30), ("first.json", 2049)):
                with zipfile.ZipFile(path, "w") as z:
                    z.writestr(name, b"x"*size)
                digest = "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()
                with self.assertRaises(ValueError):
                    unpack(path, "first.json", digest+"0")
                if size == 30 and name == "first.json":
                    self.assertEqual(unpack(path, name, digest), b"x"*size)
                else:
                    with self.assertRaises(ValueError):
                        unpack(path, "first.json", digest)
