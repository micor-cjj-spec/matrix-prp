import json
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

import observer
import publish_metrics as source


class FeedTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.file = self.root/"snapshot.json"
        self.created = round(time.time()*1000) - 100
        for mock in (patch.object(source, "DESTINATION", self.root),
                     patch.object(observer, "FEED", self.file),
                     patch.object(source.collect, "docker", side_effect=self.docker)):
            mock.start()
            self.addCleanup(mock.stop)
        source.publish()

    @staticmethod
    def docker(*args, logs=False):
        if logs:
            if args[0] != "logs" or args[-1] not in ("a"*64, "b"*64):
                raise AssertionError("scope")
            return 'WARN PRIVATE\n' * int(args[2][:-1]) + 'ERROR timeout secret\n" 503 0\n'
        if args[-1] == "prp-mcp-stage-gateway-1":
            return "a"*64+' prp-mcp-stage gateway false running 1 none {"8080/tcp":[{"HostIp":"127.0.0.1","HostPort":"18081"}]}'
        if args[-1] != "prp-mcp-stage-backend-1":
            raise AssertionError("role")
        return "b"*64+" prp-mcp-stage backend false running 2 healthy {}"

    def measure(self, kind, minutes=15):
        return observer.measure(kind, minutes, self.created)

    def test_windows_redaction_permissions(self):
        self.assertEqual(self.file.stat().st_mode & 0o777, 0o640)
        for token in ("PRIVATE", "secret", "a"*64):
            self.assertNotIn(token, self.file.read_text())
        for minutes in (5, 15, 60):
            status, data = self.measure("LOGS", minutes)
            self.assertEqual(status, "SUCCEEDED")
            self.assertEqual(len(data), 12)
            self.assertEqual(data["backendWarnings"], minutes)
            self.assertEqual(data["gatewayServerErrors"], 1)
            self.assertEqual(data["backendErrors"], 1)
            self.assertEqual(data["backendTimeouts"], 1)
        status, data = self.measure("CONTAINERS")
        self.assertEqual((status, len(data)), ("SUCCEEDED", 6))
        self.assertEqual(data["backendRestarts"], 2)
        self.assertEqual(data["gatewayHealth"], 0)

    def test_all(self):
        host = dict(cores=4, cpuPct=0, memMiB=1, availableMiB=1, diskMiB=8, freeMiB=1, load100=0)
        with patch.object(observer, "resources", return_value=host), patch.object(
                observer, "health", return_value=dict(http=200, latencyMs=1, up=1)):
            status, data = self.measure("ALL")
            self.assertEqual((status, len(data)), ("SUCCEEDED", 28))

    def test_unsafe_documents(self):
        payload = json.loads(self.file.read_text())
        cases = [
            {"version": True}, {"version": 3}, {"extra": "private"},
            {"windows": {}}, {"containers": {"production": {}}},
            {"containers": {"backend": dict(State=True, Health=0, Restarts=1)}},
            {"containers": {"gateway": dict(State=1, Health=0, Restarts=-1)}},
        ]
        for changes in cases:
            self.file.write_text(json.dumps({**payload, **changes}))
            self.assertEqual(self.measure("CONTAINERS"), ("FAILED", {}))
        payload["windows"]["5"]["backend"]["Warnings"] = 500
        self.file.write_text(json.dumps(payload))
        self.assertEqual(self.measure("LOGS", 5), ("FAILED", {}))
        for raw in ('{"version":1,"version":1}', "x"*4097):
            self.file.write_text(raw)
            with self.assertRaises(ValueError):
                observer.bounded_read(self.file)

    def test_missing_stale_future_prequeue(self):
        doc = json.loads(self.file.read_text())
        with patch.object(observer.time, "monotonic", side_effect=[0, 36]*4):
            for stamp in (self.created-1, self.created-60000, self.created+60000, None):
                if stamp is None:
                    self.file.unlink()
                else:
                    self.file.write_text(json.dumps(dict(doc, sampled=stamp)))
                self.assertEqual(self.measure("LOGS"), ("FAILED", {}))

    def test_replacement_and_unavailable(self):
        original = source.collect.inspect
        rows = [original("backend"), original("backend"), original("gateway"), original("gateway")]
        rows[1] = ("f"*64, rows[1][1])
        with patch.object(source.collect, "inspect", side_effect=rows):
            source.publish()
        status, values = self.measure("CONTAINERS")
        self.assertEqual(status, "PARTIAL")
        self.assertNotIn("backendState", values)
        self.assertEqual(self.measure("LOGS")[0], "PARTIAL")
        with patch.object(source.collect, "log_counts", side_effect=OSError):
            source.publish()
        self.assertEqual(self.measure("LOGS"), ("FAILED", {}))
        self.assertEqual(self.measure("CONTAINERS")[0], "SUCCEEDED")
