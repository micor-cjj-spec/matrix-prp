import unittest
from unittest.mock import patch
from ci_v31_resource_review import summarize, guard


class ResourceReviewTests(unittest.TestCase):
    def row(self, cid, current, peak, oom=0):
        return {"id": cid, "project": "synthetic", "service": "backend",
                "image": "sha256:" + "a"*64, "limit": 1000, "current": current,
                "peak": peak, "events": {"oom": oom, "oom_kill": 0}}

    def sample(self, rows, available=100, free=100, races=0):
        return {"rows": rows, "available": available, "temp_free": free,
                "docker_free": free, "races": races}

    def test_nonconcurrent_peaks_are_not_aggregate_peak(self):
        s = summarize([self.sample([]),
            self.sample([self.row("a", 80, 90), self.row("b", 10, 10)], 80, 95),
            self.sample([self.row("a", 20, 90), self.row("b", 70, 75)], 70, 85, 1)])
        self.assertEqual(s["sampled_aggregate_current_max"], 90)
        self.assertEqual(s["sum_individual_observed_peaks"], 165)
        self.assertEqual(s["host_available_min"], 70)
        self.assertEqual(s["docker_free_min"], 85)
        self.assertEqual(s["container_read_races"], 1)

    def test_container_recreation_keeps_individual_records(self):
        s = summarize([self.sample([self.row("old", 10, 15)]),
                       self.sample([self.row("new", 20, 25, 1)])])
        self.assertEqual(len(s["containers"]), 2)
        self.assertEqual(s["sampled_aggregate_current_max"], 20)
        self.assertEqual(sum(c["events_max"]["oom"] for c in s["containers"]), 1)

    def test_identity_drift_fails(self):
        a = self.row("a", 1, 2)
        b = {**a, "limit": 99}
        with self.assertRaises(ValueError):
            summarize([self.sample([a]), self.sample([b])])

    def test_empty_observations_fail(self):
        with self.assertRaises(ValueError):
            summarize([])

    def test_non_ci_guard_rejects_before_docker(self):
        with patch.dict("os.environ", {}, clear=True), patch("ci_v31_resource_review.command") as cmd:
            with self.assertRaises(ValueError):
                guard()
            cmd.assert_not_called()


if __name__ == "__main__":
    unittest.main()
