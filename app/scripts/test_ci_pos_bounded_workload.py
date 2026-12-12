import unittest
from unittest.mock import patch
from ci_pos_bounded_workload import guard, contains, api

class WorkloadContract(unittest.TestCase):
    def test_guard_rejects_before_any_docker(self):
        with patch.dict("os.environ", {}, clear=True), patch("ci_pos_bounded_workload.command") as cmd:
            with self.assertRaises(RuntimeError):
                guard("/tmp", "wrong", {})
            cmd.assert_not_called()

    def test_fixed_loopback_path_rejects_external_target(self):
        with patch("ci_pos_bounded_workload.http.client.HTTPConnection") as conn:
            for path in ("https://example.com/api", "//example.com/api", "/api/https://example.com"):
                with self.assertRaises(RuntimeError):
                    api("GET", path)
            conn.assert_not_called()

    def test_owner_rows_use_identity_not_display_title(self):
        self.assertTrue(contains([{"id": 4, "title": "same"}], 4))
        self.assertFalse(contains([{"id": 5, "title": "same"}], 4))

if __name__ == "__main__":
    unittest.main()
