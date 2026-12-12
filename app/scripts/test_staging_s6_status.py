import copy
import unittest

from staging_s6_status import project_s6, ENV, REPO
from staging_release_evidence_review import build_review
from test_release_evidence import fixture
from test_staging_release_evidence_review import projection

NOW = 1700001000


def dg(c):
    return "sha256:" + c * 64


def observation(report):
    c = report["candidate"]
    return {"schema_version": 2, "repository": REPO, "issue": 396,
            "environment": ENV, "source": "operator_report_claim",
            "evidence_comment_id": 123, "observed_at": NOW-20,
            "delivery_scope": "basic_environment", "delivery_status": "completed",
            "runtime_status": "running", "tree": "b"*40,
            "artifact_digest": c["artifact_digest"],
            "services": {
                "backend": {"source_commit": c["commit"], "config_digest": dg("1"),
                            "manifest_digest": dg("2")},
                "gateway": {"source_commit": c["commit"], "config_digest": dg("3"),
                            "manifest_digest": dg("4")},
            },
            "flyway_version": c["schema"], "flyway_failed": 0}


class S6StatusTests(unittest.TestCase):
    def setUp(self):
        self.report = build_review(fixture(True), projection())
        self.obs = observation(self.report)

    def check(self, report=None, obs=None):
        result = project_s6(self.report if report is None else report,
                            self.obs if obs is None else obs, NOW)
        self.assertEqual(result["status"], "blocked")
        self.assertEqual(result["original_full_acceptance"], "blocked")
        for key in ("source_authenticated", "stage_verified", "stage_deployment_authorized",
                    "deployment_authorized", "production_authorized", "live_verified"):
            self.assertIs(result[key], False)
        return result

    def test_basic_delivery_and_running_not_verified(self):
        result = self.check()
        self.assertEqual(result["delivery_status_claimed"], "completed")
        self.assertEqual(result["runtime_status"], "running")
        self.assertEqual(result["production_release_state"], "HELD")
        self.assertIn("S6_OCI_CANDIDATE_UNBOUND", result["findings"])
        self.assertFalse(result["candidate_correlation_claimed"])

    def test_mixed_sources_and_missing_manifest_explicit(self):
        self.obs["services"]["gateway"]["source_commit"] = "e"*40
        self.obs["services"]["gateway"]["manifest_digest"] = None
        self.obs["tree"] = None
        self.obs["artifact_digest"] = None
        result = self.check()
        for f in ("S6_MIXED_SERVICE_SOURCE_COMMITS", "S6_PLATFORM_MANIFEST_MISSING",
                  "S6_TREE_OR_ARCHIVE_UNBOUND"):
            self.assertIn(f, result["findings"])

    def test_stale_running_observation_not_current_running(self):
        self.obs["observed_at"] = NOW-901
        result = self.check()
        self.assertEqual(result["runtime_status"], "unknown")
        self.assertEqual(result["last_reported_runtime_status"], "running")
        self.assertIn("S6_OBSERVATION_STALE", result["findings"])

    def test_missing_service_and_flyway_failed(self):
        self.obs["services"]["backend"] = None
        self.obs["flyway_failed"] = 1
        result = self.check()
        self.assertIn("S6_SERVICE_IDENTITY_MISSING", result["findings"])
        self.assertIn("S6_FLYWAY_UNBOUND_OR_FAILED", result["findings"])

    def test_reject_forged_status_target_authority_and_future(self):
        for key, value in (("runtime_status", "verified"), ("environment", "production"),
                           ("stage_verified", True), ("observed_at", NOW+1),
                           ("schema_version", True), ("evidence_comment_id", True)):
            changed = copy.deepcopy(self.obs)
            changed[key] = value
            with self.assertRaises(ValueError):
                self.check(obs=changed)

    def test_config_id_cannot_substitute_manifest(self):
        image = self.obs["services"]["backend"]
        image["manifest_digest"] = image["config_digest"]
        with self.assertRaises(ValueError):
            self.check()

    def test_binding_deterministic_and_inputs_not_mutated(self):
        before = copy.deepcopy((self.report, self.obs))
        first = self.check()
        self.assertEqual(first, self.check())
        self.assertEqual((self.report, self.obs), before)
        self.obs["evidence_comment_id"] += 1
        self.assertNotEqual(first["binding_digest"], self.check()["binding_digest"])

    def test_report_uses_existing_review_entry(self):
        report = build_review(fixture(True), projection(), s6_observation=self.obs, s6_now=NOW)
        self.assertEqual(report["s6_status"]["status"], "blocked")
        self.assertEqual(report["state"], "HELD")
        self.assertIn("s6:S6_OCI_CANDIDATE_UNBOUND", report["blockers"])

    def test_clear_hold_not_release_authority(self):
        bundle = fixture(True)
        bundle["hold"]["state"] = "clear"
        report = build_review(bundle, projection(), s6_observation=self.obs, s6_now=NOW)
        self.assertEqual(report["s6_status"]["production_release_state"], "BLOCKED")
        self.assertFalse(report["production_authorized"])
