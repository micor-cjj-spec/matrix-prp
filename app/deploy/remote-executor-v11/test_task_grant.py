"""Offline grant admission tests, no real approval key, host action or live DB."""
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch
from protocol import canonical, InvalidJob
import task_grant as t


class TaskGrantTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = t.GrantStore(Path(self.temp.name) / "grants.sqlite")
        self.grant = dict(version=1, grantId=str(uuid.uuid4()), taskId=str(uuid.uuid4()),
                          issuer=t.OWNER_ID, target="prp-staging",
                          issuedAt=100, expiresAt=200, maxJobs=2,
                          scope=[dict(operation="sandbox.bash", resource="sandbox")])
        self.policy = {("prp-staging", "sandbox.bash", "sandbox")}
        self.now = 150
        self.mock = patch.object(t, "cms_verify", side_effect=lambda signed, cert: signed)
        self.mock.start()
        self.addCleanup(self.mock.stop)

    def binding(self, **updates):
        b = {k: self.grant[k] for k in ("grantId", "taskId", "target")}
        b.update(jobId=str(uuid.uuid4()), nonce=uuid.uuid4().hex,
                 manifestSha256="a"*64, operation="sandbox.bash", resource="sandbox")
        b.update(updates)
        return b

    def reserve(self, binding):
        return self.store.reserve(canonical(self.grant), b"test-pin", binding,
                                  self.policy, lambda: self.now)

    def test_multiple_jobs_then_quota(self):
        for _ in range(2):
            b = self.binding()
            self.assertEqual(self.reserve(b), b["jobId"])
        with self.assertRaises(InvalidJob):
            self.reserve(self.binding())

    def test_replay_and_revocation(self):
        first = self.binding()
        self.reserve(first)
        with self.assertRaises(InvalidJob):
            self.reserve(first)
        with self.assertRaises(InvalidJob):
            self.reserve(self.binding(nonce=first["nonce"]))
        self.store.revoke(self.grant["grantId"])
        with self.assertRaises(InvalidJob):
            self.reserve(self.binding())

    def test_scope_target_and_policy(self):
        for b in (self.binding(operation="sandbox.python"),
                  self.binding(taskId=str(uuid.uuid4())),
                  self.binding(target="prp-host")):
            with self.assertRaises(InvalidJob):
                self.reserve(b)
        self.policy.clear()
        with self.assertRaises(InvalidJob):
            self.reserve(self.binding())

    def test_expiry_and_immutable_identity(self):
        self.reserve(self.binding())
        self.grant["maxJobs"] = 3
        with self.assertRaises(InvalidJob):
            self.reserve(self.binding())
        self.grant["maxJobs"] = 2
        self.now = 200
        with self.assertRaises(InvalidJob):
            self.reserve(self.binding())

    def test_host_scope_not_shell_and_exact_service(self):
        self.grant.update(target="prp-host",
                          scope=[dict(operation="host.service.status", resource="prp-test.service")])
        self.policy = {("prp-host", "host.service.status", "prp-test.service")}
        b = self.binding(operation="host.service.status", resource="prp-test.service")
        self.reserve(b)
        with self.assertRaises(InvalidJob):
            self.reserve(self.binding(operation="host.service.restart", resource="prp-test.service"))
        self.grant["scope"] = [dict(operation="host.service.status", resource="*.service")]
        with self.assertRaises(InvalidJob):
            self.reserve(b)

    def test_signature_failure_and_noncanonical(self):
        with patch.object(t, "cms_verify", side_effect=InvalidJob("signature")):
            with self.assertRaises(InvalidJob):
                self.reserve(self.binding())
        with self.assertRaises(InvalidJob):
            self.store.reserve(canonical(self.grant)+b" ", b"test-pin", self.binding(),
                               self.policy, lambda: self.now)


if __name__ == "__main__":
    unittest.main()
