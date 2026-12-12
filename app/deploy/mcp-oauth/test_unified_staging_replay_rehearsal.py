"""Disposable SQLite tests only; never use a real host or approval."""
import concurrent.futures
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path

from test_unified_staging_review_contract import fixture, NOW
from unified_staging_replay_rehearsal import ReplayRehearsal, FILENAME


class ReplayTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="prp533-rehearsal-")
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name)

    def check_simulated(self, result):
        self.assertEqual(result["state"], "SIMULATED_CONSUMED")
        for field in ("deployment_permitted", "production_authorized",
                      "b2_authorized", "live_verified", "independent_review"):
            self.assertIs(result[field], False)

    def second(self):
        b = fixture()
        b["request"]["nonce"] = "34" * 16
        b["request"]["comment_id"] = 2
        b["recovery"]["nonce"] = b["request"]["nonce"]
        return b

    def test_restart_rejects_same_nonce(self):
        self.check_simulated(ReplayRehearsal(self.path).consume(fixture(), NOW))
        with self.assertRaisesRegex(ValueError, "NONCE_INVALID_OR_REPLAYED"):
            ReplayRehearsal(self.path).consume(fixture(), NOW + 1)

    def test_new_nonce_cannot_reuse_comment(self):
        ReplayRehearsal(self.path).consume(fixture(), NOW)
        b = self.second()
        b["request"]["comment_id"] = 1
        with self.assertRaisesRegex(ValueError, "COMMENT_ALREADY_CONSUMED"):
            ReplayRehearsal(self.path).consume(b, NOW + 1)

    def test_concurrent_connections_only_one_wins(self):
        def attempt(_):
            try:
                result = ReplayRehearsal(self.path).consume(fixture(), NOW)
                self.check_simulated(result)
                return True
            except ValueError as exc:
                self.assertEqual(str(exc), "NONCE_INVALID_OR_REPLAYED")
                return False
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(sum(pool.map(attempt, range(2))), 1)

    def test_invalid_bundle_does_not_consume(self):
        b = fixture()
        b["checks"]["rollback_watchdog"] = False
        with self.assertRaisesRegex(ValueError, "CHECK_NOT_PASS"):
            ReplayRehearsal(self.path).consume(b, NOW)
        self.check_simulated(ReplayRehearsal(self.path).consume(fixture(), NOW))

    def test_clock_rewind_rejected(self):
        ReplayRehearsal(self.path).consume(fixture(), NOW)
        with self.assertRaisesRegex(ValueError, "CLOCK_REWIND"):
            ReplayRehearsal(self.path).consume(self.second(), NOW - 1)
        self.check_simulated(ReplayRehearsal(self.path).consume(self.second(), NOW + 1))

    def test_foreign_database_refused(self):
        p = self.path / FILENAME
        p.touch(mode=0o600)
        with sqlite3.connect(p) as conn:
            conn.execute("CREATE TABLE unrelated(value TEXT)")
        with self.assertRaisesRegex(ValueError, "FOREIGN_DATABASE"):
            ReplayRehearsal(self.path).consume(fixture(), NOW)

    def test_tampered_schema_refused(self):
        ReplayRehearsal(self.path).consume(fixture(), NOW)
        with sqlite3.connect(self.path / FILENAME) as conn:
            conn.execute("CREATE VIEW extra AS SELECT * FROM consumed")
        with self.assertRaisesRegex(ValueError, "SCHEMA_MISMATCH"):
            ReplayRehearsal(self.path).consume(self.second(), NOW + 1)

    def test_symlink_refused(self):
        outside = self.path / "unrelated"
        outside.touch(mode=0o600)
        (self.path / FILENAME).symlink_to(outside)
        with self.assertRaisesRegex(ValueError, "UNSAFE_SCRATCH_FILE"):
            ReplayRehearsal(self.path)
        self.assertEqual(outside.stat().st_size, 0)

    def test_insecure_directory_refused(self):
        os.chmod(self.path, 0o755)
        with self.assertRaisesRegex(ValueError, "NOT_PRIVATE_SCRATCH"):
            ReplayRehearsal(self.path)

    def test_forged_ledger_refused(self):
        ReplayRehearsal(self.path).consume(fixture(), NOW)
        with sqlite3.connect(self.path / FILENAME) as conn:
            conn.execute("UPDATE consumed SET binding='bad'")
        with self.assertRaisesRegex(ValueError, "INVALID_LEDGER"):
            ReplayRehearsal(self.path).consume(self.second(), NOW + 1)


if __name__ == "__main__":
    unittest.main()
