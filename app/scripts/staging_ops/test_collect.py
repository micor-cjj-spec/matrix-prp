import json
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

import collect as c


class CollectorTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        for d in ("in", "out"):
            (self.root/d).mkdir()
        self.message = dict(id="a"*32, kind="ALL", minutes=15, created=int(time.time()*1000))
        self.request = self.root/"in/request.json"
        self.response = self.root/"out/result.json"

    def send(self, **overrides):
        self.request.write_text(json.dumps(dict(self.message, **overrides)))
        c.once(self.root)

    @patch("collect.collect")
    def test_strict_input(self, sample):
        for bad in (dict(kind="SHELL"), dict(kind="logs"), dict(minutes=True), dict(minutes=75),
                    dict(id="../x"), dict(url="http://localhost"), dict(args=[])):
            with self.assertRaises(ValueError):
                self.send(**bad)
        self.send(created=0)
        self.request.unlink()
        self.request.symlink_to("/dev/null")
        with self.assertRaises(OSError):
            c.once(self.root)
        sample.assert_not_called()

    @patch("collect.collect")
    def test_single_sample(self, sample):
        def probe(kind, minutes):
            self.assertEqual(json.loads(self.response.read_text())["status"], "RUNNING")
            return "SUCCEEDED", {"http": 200, "up": 1, "latencyMs": 12}
        sample.side_effect = probe
        self.send(kind="HEALTH")
        self.send(kind="HEALTH")
        sample.assert_called_once_with("HEALTH", 15)
        self.assertEqual(json.loads(self.response.read_text())["status"], "SUCCEEDED")

    @patch("collect.docker")
    def test_log_details_never_leave_collector(self, docker):
        docker.return_value = ('WARN hidden\n'*501 + 'ERROR timeout token=secret\n" 503 10\n')
        out = c.log_counts("backend","b"*64,5)
        self.assertEqual(list(out.values()),[500,1,1,498,1,1])
        self.assertNotIn("secret",json.dumps(out))
        docker.assert_called_once_with("logs","--since","5m","--tail","501","b"*64,logs=True)

    @patch("collect.health")
    @patch("collect.docker")
    def test_wrong_identity_refused(self, docker, health):
        for s in ("other backend false", "prp-mcp-stage other false", "prp-mcp-stage backend true"):
            docker.return_value = "b"*64+" "+s+" running 0 healthy {}"
            self.assertEqual(c.collect("LOGS",15),("FAILED",{}))
        docker.return_value = "b"*64+" prp-mcp-stage gateway false running 0 healthy {}"
        self.assertEqual(c.collect("HEALTH",15),("FAILED",{}))
        health.assert_not_called()
        self.assertFalse(any(call.args[0]=="logs" for call in docker.call_args_list))

    @patch("collect.docker")
    def test_optional_health_is_not_a_success_signal(self, docker):
        docker.return_value = 'a'*64+' prp-mcp-stage gateway false running 0 none {"8080/tcp":[{"HostIp":"127.0.0.1","HostPort":"18081"}]}'
        _, row = c.inspect("gateway")
        self.assertEqual(row["gatewayHealth"], 0)
        self.assertIn('with index .State "Health"', docker.call_args.args[4])

    @patch("collect.docker")
    def test_roles_and_partial(self,docker):
        docker.side_effect = ["c"*64+" prp-mcp-stage backend false running 2 none {}", OSError()]
        status, data = c.collect("CONTAINERS",5)
        self.assertEqual(status,"PARTIAL")
        self.assertEqual(data,dict(backendState=1,backendRestarts=2,backendHealth=0))

    @patch("collect.docker")
    def test_resources_only(self, docker):
        status, data = c.collect("RESOURCES",15)
        self.assertEqual(status,"SUCCEEDED")
        self.assertIn(data["cpuPct"],range(101))
        self.assertGreaterEqual(data["memMiB"],data["availableMiB"])
        docker.assert_not_called()


if __name__ == "__main__":
    unittest.main()
