"""Synthetic contract regressions; no network, credentials, or host operations."""
import copy
import json
import unittest

import unified_staging_review_contract as gate


NOW = 1797087600
NONCE = "12" * 16


def fixture():
    tables = {f"test_table_{i}": "a" * 64 for i in range(101)}
    recovery = {
        "target_hash": gate.TARGET_HASH, "nonce": NONCE,
        "captured_at": NOW - 60, "dump_sha256": "b" * 64,
        "source_tables": tables, "restored_tables": dict(tables),
    }
    for name in ("clients", "policy", "jwks"):
        recovery["source_" + name + "_hash"] = "c" * 64
        recovery["restored_" + name + "_hash"] = "c" * 64
    return {
        "mode": gate.MODE, "target": copy.deepcopy(gate.TARGET),
        "request": {"repository_id": gate.REPO_ID, "actor_id": gate.OWNER,
                    "comment_id": 1, "target_hash": gate.TARGET_HASH,
                    "nonce": NONCE, "requested_at": NOW - 120,
                    "expires_at": NOW + 120},
        "recovery": recovery, "checks": dict.fromkeys(gate.REQUIRED_CHECKS, True),
        "original_scopes": sorted(gate.ORIGINAL_SCOPES),
        "hold_blob": gate.HOLD_BLOB,
    }


class ReviewTest(unittest.TestCase):
    def verify(self, bundle, *, consistent=False, now=NOW, consumed=()):
        before = copy.deepcopy(bundle)
        result = gate.review(bundle, now, consumed)
        self.assertIs(result["consistent"], consistent, result)
        for name in ("live_verified", "deployment_permitted", "production_authorized",
                     "b2_authorized", "independent_review"):
            self.assertIs(result[name], False)
        self.assertEqual(before, bundle)
        return result

    def test_consistent_assertions_never_authorize(self):
        result = self.verify(fixture(), consistent=True)
        self.assertEqual(result["reason"], "CONSISTENT_ASSERTIONS_NOT_AUTHORITY")
        self.assertEqual(result["binding_sha256"], gate.digest(fixture()))

    def test_target_drift(self):
        for name, value in {
            "head": "0" * 40, "database": "matrix_prp", "new_port": 23080,
            "owner_ids": [1, 2], "writes_enabled": True, "ai_enabled": True,
            "route_file": "/etc/nginx/nginx.conf", "route_candidate": "a" * 64,
            "issuer": "https://auth.micor.top/realms/prp-mcp",
            "resource": "https://micor.top/api/mcp",
            "added_scopes": ["prp.write.create"], "pr": 534,
        }.items():
            with self.subTest(name=name):
                b = fixture()
                b["target"][name] = value
                self.verify(b)

    def test_no_production_or_override_fields(self):
        for name in ("approval", "execute", "receipt", "b2_authorized"):
            b = fixture()
            b[name] = True
            self.verify(b)

    def test_hold_and_original_scopes(self):
        b = fixture()
        b["hold_blob"] = ""
        self.verify(b)
        b = fixture()
        b["original_scopes"].pop()
        self.verify(b)
        b = fixture()
        b["original_scopes"][0] = b["original_scopes"][1]
        self.verify(b)

    def test_request_identity_and_binding(self):
        for name, value in {
            "actor_id": 1, "repository_id": 1, "comment_id": True,
            "nonce": "anything", "target_hash": "0" * 64,
        }.items():
            b = fixture()
            b["request"][name] = value
            self.verify(b)

    def test_expiry_future_and_replay(self):
        self.verify(fixture(), consumed=(NONCE,))
        self.verify(fixture(), now=NOW + 120)
        self.verify(fixture(), now=NOW - 121)
        self.verify(fixture(), now=True)
        b = fixture()
        b["request"]["expires_at"] = NOW + 3601
        self.verify(b)

    def test_recovery_freshness_and_binding(self):
        for name, value in {
            "captured_at": NOW - 3601, "nonce": "34" * 16,
            "target_hash": "0" * 64, "dump_sha256": "bad",
        }.items():
            b = fixture()
            b["recovery"][name] = value
            self.verify(b)
        b = fixture()
        b["recovery"]["captured_at"] = NOW + 1
        self.verify(b)

    def test_all_tables_required_and_equal(self):
        b = fixture()
        b["recovery"]["restored_tables"].pop("test_table_0")
        self.verify(b)
        b = fixture()
        b["recovery"]["restored_tables"]["test_table_0"] = "d" * 64
        self.verify(b)

    def test_client_policy_jwks_parity(self):
        for name in ("clients", "policy", "jwks"):
            b = fixture()
            b["recovery"]["restored_" + name + "_hash"] = "d" * 64
            self.verify(b)

    def test_all_safety_checks_true(self):
        for name in gate.REQUIRED_CHECKS:
            b = fixture()
            b["checks"][name] = False
            self.verify(b)
        b = fixture()
        b["checks"]["exact_images"] = 1
        self.verify(b)
        b = fixture()
        del b["checks"]["rollback_watchdog"]
        self.verify(b)

    def test_report_does_not_echo_untrusted_data(self):
        b = fixture()
        b["request"]["nonce"] = "DO_NOT_ECHO_SECRET"
        self.assertNotIn("DO_NOT_ECHO_SECRET", json.dumps(self.verify(b)))


if __name__ == "__main__":
    unittest.main()
