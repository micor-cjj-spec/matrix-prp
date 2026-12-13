"""Offline controller tests; no target changes or service starts."""
import contextlib
import hashlib
import sqlite3
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

from protocol import canonical, InvalidJob
from host_task_transport import RequestStore
import host_controller as c
import task_grant as t


class ControllerTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.store = RequestStore(Path(temp.name) / "jobs.sqlite").grants
        self.now = 150
        self.clock = lambda: self.now
        self.grant = dict(version=1, grantId=str(uuid.uuid4()), taskId=str(uuid.uuid4()),
                          issuer=t.OWNER_ID, target="prp-host", issuedAt=100,
                          expiresAt=400, maxJobs=8,
                          scope=[dict(operation="host.info", resource="self")])
        patcher = patch.object(t, "cms_verify", side_effect=lambda value, _: value)
        patcher.start()
        self.addCleanup(patcher.stop)

    def job(self):
        manifest = dict(target="prp-host", operation="host.info",
                        resource="self", timeoutSeconds=10)
        binding = {k: self.grant[k] for k in ("grantId", "taskId", "target")}
        binding.update(jobId=str(uuid.uuid4()), nonce=uuid.uuid4().hex,
                       manifestSha256=hashlib.sha256(canonical(manifest)).hexdigest(),
                       operation="host.info", resource="self")
        job = {k: binding[k] for k in ("jobId", "nonce", "manifestSha256")}
        job.update(version=1, issuedAt=150, expiresAt=350, manifest=manifest)
        return self.store.reserve_job(canonical(self.grant), b"mock-pin",
                                      binding, job, c.POLICY, self.clock)

    def dispatch(self, enabled=(True, True, True), acquired=True):
        with patch.object(c, "enabled", side_effect=enabled), \
             patch.object(c, "locked", return_value=contextlib.nullcontext(acquired)), \
             patch.object(c, "checked_store", return_value=self.store):
            return c.dispatch_once(self.clock)

    def test_exact_store_schema_and_populated_database(self):
        c.verify_store_schema(self.store.path)
        jid = self.job()
        c.verify_store_schema(self.store.path)
        self.assertEqual(self.store.status(jid)["state"], "QUEUED")

    def test_store_rejects_additional_trigger_and_table(self):
        with contextlib.closing(sqlite3.connect(self.store.path)) as con, con:
            con.execute("""CREATE TRIGGER unexpected AFTER INSERT ON grants
                           BEGIN SELECT 1; END""")
        with self.assertRaisesRegex(InvalidJob, "schema drift"):
            c.verify_store_schema(self.store.path)
        with contextlib.closing(sqlite3.connect(self.store.path)) as con, con:
            con.execute("DROP TRIGGER unexpected")
            con.execute("CREATE TABLE unexpected (id INTEGER)")
        with self.assertRaisesRegex(InvalidJob, "schema drift"):
            c.verify_store_schema(self.store.path)

    def test_store_rejects_missing_unique_constraint(self):
        with contextlib.closing(sqlite3.connect(self.store.path)) as con, con:
            con.execute("DROP TABLE host_requests")
            con.execute("""CREATE TABLE host_requests (
                id TEXT PRIMARY KEY, nonce TEXT NOT NULL,
                comment_id INTEGER UNIQUE NOT NULL, job_id TEXT NOT NULL,
                action TEXT NOT NULL, digest TEXT NOT NULL, received INTEGER NOT NULL)""")
        with self.assertRaisesRegex(InvalidJob, "schema drift"):
            c.verify_store_schema(self.store.path)

    def test_checked_store_drift_denied_before_writable_initialization(self):
        with contextlib.closing(sqlite3.connect(self.store.path)) as con, con:
            con.execute("CREATE VIEW unexpected AS SELECT id FROM grants")
        with patch.object(c.os, "geteuid", return_value=0), \
             patch.object(c, "DATABASE", self.store.path), \
             patch.object(c, "trusted_directory"), \
             patch.object(c, "private_file"), \
             patch.object(c, "GrantStore") as initialize:
            with self.assertRaisesRegex(InvalidJob, "schema drift"):
                c.checked_store()
            initialize.assert_not_called()

    def test_lease_invalid_or_expired(self):
        def lease(a, b):
            return canonical(dict(version=1, issuedAt=a, expiresAt=b))
        self.assertTrue(c.lease_valid(lease(100, 200), 150))
        for a, b, n in ((100, 200, 200), (100, 200, 99), (100, 86501, 150)):
            self.assertFalse(c.lease_valid(lease(a, b), n))
        self.assertFalse(c.lease_valid(b'{"version":1,"version":1}', 150))

    def test_disabled_and_busy_no_store_access(self):
        with patch.object(c, "checked_store") as store:
            with patch.object(c, "enabled", return_value=False):
                self.assertEqual(c.dispatch_once(self.clock), "DISABLED")
            with patch.object(c, "enabled", return_value=True), \
                 patch.object(c, "locked", return_value=contextlib.nullcontext(False)):
                self.assertEqual(c.dispatch_once(self.clock), "BUSY")
            store.assert_not_called()

    def test_two_distinct_actual_read_only_jobs_then_idle(self):
        first, second = self.job(), self.job()
        self.assertEqual(self.dispatch(), "JOB_SUCCEEDED")
        self.assertEqual(self.dispatch(), "JOB_SUCCEEDED")
        self.assertEqual(self.dispatch(), "IDLE")
        for jid in (first, second):
            self.assertEqual(self.store.status(jid)["state"], "SUCCEEDED")

    def test_revoked_lease_before_dispatch(self):
        jid = self.job()
        self.assertEqual(self.dispatch(enabled=(True, False)), "DISABLED")
        self.assertEqual(self.store.status(jid)["state"], "QUEUED")

    def test_late_lease_closure_after_claim(self):
        jid = self.job()
        with patch("host_ops.os.uname") as uname:
            self.assertEqual(self.dispatch(enabled=(True, True, False)), "JOB_FAILED")
            uname.assert_not_called()
        self.assertIn("dispatch_lease_closed", self.store.status(jid)["result"]["summary"])

    def test_capacity_across_grants_and_recovery(self):
        with patch.object(t, "MAX_HOST_QUEUED", 2):
            a = self.job()
            self.grant["grantId"] = str(uuid.uuid4())
            b = self.job()
            self.grant["grantId"] = str(uuid.uuid4())
            with self.assertRaises(InvalidJob):
                self.job()
            self.assertEqual(self.store.cancel(a, self.clock), "CANCELLED")
            third = self.job()
        self.assertEqual(self.store.status(b)["state"], "QUEUED")
        self.assertEqual(self.store.status(third)["state"], "QUEUED")

    def test_running_or_uncertain_blocks_next(self):
        jid, other = self.job(), self.job()
        token = self.store.claim(jid, c.POLICY, self.clock)["claim"]
        self.assertEqual(self.dispatch(), "BLOCKED_ACTIVE_OR_UNCERTAIN")
        self.store.finish(jid, token, "RECONCILE_REQUIRED", None, self.clock)
        self.assertEqual(self.dispatch(), "BLOCKED_ACTIVE_OR_UNCERTAIN")
        self.assertEqual(self.store.status(other)["state"], "QUEUED")

    def test_expired_queue_does_not_run(self):
        jid = self.job()
        self.now = 350
        self.assertEqual(self.dispatch(), "JOB_EXPIRED")
        self.assertEqual(self.store.status(jid)["state"], "EXPIRED")


if __name__ == "__main__":
    unittest.main()
