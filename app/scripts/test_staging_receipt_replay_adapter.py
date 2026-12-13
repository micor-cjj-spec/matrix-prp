import copy
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor

import staging_receipt_replay_adapter as adapter
import staging_receipt_replay_rehearsal as ledger
import test_staging_authenticated_receipts as signed


class AdapterTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        signed.SignedReceiptTests.setUpClass()
        cls.addClassCleanup(signed.SignedReceiptTests.tearDownClass)

    def setUp(self):
        self.fixture = signed.SignedReceiptTests()
        self.candidate, self.projection, self.bundle = self.fixture.bundle()
        self.trust = self.fixture.trust_store
        self.temp = tempfile.TemporaryDirectory(prefix=ledger.PREFIX)
        self.addCleanup(self.temp.cleanup)
        ledger.create(self.temp.name)

    def attempt(self, bundle=None, candidate=None, projection=None, now=signed.NOW,
                trust=None):
        return adapter.review_and_reserve(
            self.temp.name, self.candidate if candidate is None else candidate,
            self.projection if projection is None else projection,
            self.bundle if bundle is None else bundle, now,
            self.trust if trust is None else trust)

    def test_valid_reservation_never_authorizes(self):
        result = self.attempt()
        self.assertEqual(result["reserved"], 6)
        self.assertTrue(result["binding_digest"].startswith("sha256:"))
        self.assertFalse(result["deployment_authorized"])
        self.assertFalse(result["review"]["durable_replay_protection"])
        self.assertEqual(result["review"]["state"], "BLOCKED")

    def test_replay(self):
        self.attempt()
        with self.assertRaisesRegex(ValueError, "NONCE_REPLAY"):
            self.attempt()

    def test_invalid_signature_does_not_consume(self):
        bad = copy.deepcopy(self.bundle)
        bad["risk_review"]["signature"] = "AA=="
        with self.assertRaises(ValueError):
            self.attempt(bundle=bad)
        self.attempt()

    def test_wrong_candidate_does_not_consume(self):
        bad = {**self.candidate, "commit": "f" * 40}
        with self.assertRaises(ValueError):
            self.attempt(candidate=bad)
        self.attempt()

    def test_signed_semantic_failure_does_not_consume(self):
        bad = copy.deepcopy(self.bundle)
        env = bad["runtime_observation"]
        env["payload"]["rollback_readiness"]["status"] = "fail"
        self.fixture.resign("runtime_observation", env)
        with self.assertRaises(ValueError):
            self.attempt(bundle=bad)
        self.attempt()

    def test_missing_and_non_synthetic_trust(self):
        with self.assertRaisesRegex(ValueError, "SYNTHETIC_TRUST_ONLY"):
            self.attempt(trust={})
        bad = dict(self.trust)
        key = next(iter(bad))
        bad["real-key"] = bad.pop(key)
        with self.assertRaisesRegex(ValueError, "SYNTHETIC_TRUST_ONLY"):
            self.attempt(trust=bad)
        self.attempt()

    def test_expiry_boundary_does_not_consume(self):
        bad = copy.deepcopy(self.bundle)
        env = bad["risk_review"]
        env["expires_at"] = signed.NOW
        self.fixture.resign("risk_review", env)
        with self.assertRaises(ValueError):
            self.attempt(bundle=bad)
        self.attempt()

    def test_concurrent_signed_bundle_one_winner(self):
        def run(_):
            try:
                self.attempt()
                return "win"
            except ValueError as exc:
                return str(exc)
        with ThreadPoolExecutor(max_workers=4) as pool:
            outcomes = list(pool.map(run, range(4)))
        self.assertEqual(outcomes.count("win"), 1)
        self.assertEqual(outcomes.count("NONCE_REPLAY"), 3)


if __name__ == "__main__":
    unittest.main()
