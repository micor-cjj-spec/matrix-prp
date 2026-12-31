import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import observer as o


class TestObserver(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        (self.root/"in").mkdir()
        (self.root/"out").mkdir()
        (self.root/"out"/".lock").touch(mode=0o444)
        self.request = self.root/"in"/"request.json"
        self.result = self.root/"out"/"result.json"
        self.msg = dict(id="a"*32, created=round(time.time()*1000)-500, kind="HEALTH", minutes=15)
        self.write()

    def write(self, **overrides):
        self.request.write_text(json.dumps({**self.msg, **overrides}))

    def read(self):
        return json.loads(self.result.read_text())

    def test_running_final_and_duplicate(self):
        def check():
            self.assertEqual(self.read()["status"], "RUNNING")
            return {"http": 200, "up": 1, "latencyMs": 13}
        with patch.object(o, "health", side_effect=check) as probe:
            o.once(self.root)
            o.once(self.root)
            probe.assert_called_once()
        self.assertEqual(self.read()["status"], "SUCCEEDED")
        self.assertEqual(self.result.stat().st_mode & 0o777, 0o640)
        self.assertEqual(self.read()["metrics"]["up"], 1)

    def test_replacement(self):
        with patch.object(o, "health", side_effect=lambda: self.write(id="b"*32) or {"up": 1}):
            o.once(self.root)
        self.assertEqual(self.read()["status"], "RUNNING")

    def test_bad_input(self):
        for changes in ({"id": "../"}, {"kind": "EXEC"}, {"minutes": True}, {"url": "override"}):
            self.write(**changes)
            with self.assertRaises(ValueError):
                o.once(self.root)
        self.request.unlink()
        self.request.symlink_to(self.root/"out"/".lock")
        with self.assertRaises(OSError):
            o.once(self.root)
        self.assertFalse(self.result.exists())

    def test_stale_and_future(self):
        for delta in (-61000, 5000):
            self.write(created=self.msg["created"]+delta)
            o.once(self.root)
        self.assertFalse(self.result.exists())

    def test_unavailable(self):
        for kind in ("LOGS", "CONTAINERS"):
            self.assertEqual(o.measure(kind), ("FAILED", {}))
        with patch.object(o, "health", side_effect=TimeoutError), patch.object(o, "resources", return_value={"cores": 4}):
            self.assertEqual(o.measure("ALL"), ("PARTIAL", {"cores": 4}))
            self.assertEqual(o.measure("HEALTH"), ("FAILED", {}))

    def test_no_redirect(self):
        with patch.object(o.http.client, "HTTPConnection") as new:
            conn = new.return_value
            response = conn.getresponse.return_value
            response.status = 302
            response.read.return_value = b""
            self.assertEqual(o.health()["up"], 0)
            conn.request.assert_called_once_with("GET", "/api/health", headers={
                "Host": "prp-test.micor.top", "Connection": "close"})
            conn.close.assert_called_once()
