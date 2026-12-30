import copy
import tempfile
import unittest
from pathlib import Path
from review_oci_runtime import receipt, snapshot


def dg(c):
    return "sha256:" + c * 64


class ReviewOciRuntimeTests(unittest.TestCase):
    def setUp(self):
        self.plan = {"images": {"backend": {"config_digest": dg("a")},
                                "gateway": {"config_digest": dg("b")}}}
        self.before = {"observed_at": 100, "services": {
            "backend": {"container_id": "1"*64, "config_digest": dg("a")},
            "gateway": {"container_id": "2"*64, "config_digest": dg("b")},
            "mysql": {"container_id": "3"*64, "config_digest": dg("c")}}}
        self.after = copy.deepcopy(self.before)
        self.after["observed_at"] = 110

    def check(self):
        return receipt(self.plan, self.before, self.after, 30, 0, 111)

    def test_exact_runtime_is_ci_only(self):
        result = self.check()
        self.assertEqual(result["result"], "PASS_CI_ONLY")
        for key in ("shared_stage_verified", "business_uat_verified", "production_authorized",
                    "deployment_authorized", "registry_manifest_verified", "source_authenticated"):
            self.assertIs(result[key], False)

    def test_rebuilt_image_rejected_even_when_stable(self):
        for obs in (self.before, self.after):
            obs["services"]["backend"]["config_digest"] = dg("d")
        with self.assertRaises(ValueError):
            self.check()

    def test_container_recreated_or_database_changed(self):
        self.after["services"]["mysql"]["container_id"] = "4"*64
        with self.assertRaises(ValueError):
            self.check()

    def test_stale_or_out_of_order(self):
        self.after["observed_at"] = 99
        with self.assertRaises(ValueError):
            self.check()

    def test_flyway_failure_blocks(self):
        with self.assertRaises(ValueError):
            receipt(self.plan, self.before, self.after, 30, 1, 111)

    def test_snapshot_strict_running_and_distinct_services(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "snapshot"
            rows = ["100"] + [f"{k} {v['container_id']} {v['config_digest']} true"
                              for k,v in self.before["services"].items()]
            path.write_text("\n".join(rows) + "\n")
            self.assertEqual(snapshot(path), self.before)
            for changed in (rows[:-1], rows[:-1] + [rows[-1].replace("true", "false")],
                            rows[:-1] + [rows[1]]):
                path.write_text("\n".join(changed) + "\n")
                with self.assertRaises(ValueError):
                    snapshot(path)
