"""Offline actual-manifest admission and durable lifecycle regressions."""
import base64
import hashlib
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

from protocol import canonical, InvalidJob
import task_grant as t


class LifecycleTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "grants.sqlite"
        self.store = t.GrantStore(self.path)
        self.now = 150
        self.clock = lambda: self.now
        self.grant = dict(version=1, grantId=str(uuid.uuid4()), taskId=str(uuid.uuid4()),
                          issuer=t.OWNER_ID, target="prp-staging",
                          issuedAt=100, expiresAt=400, maxJobs=8,
                          scope=[dict(operation="sandbox.bash", resource="sandbox")])
        self.policy = {("prp-staging", "sandbox.bash", "sandbox")}
        mock = patch.object(t, "cms_verify", side_effect=lambda signed, cert: signed)
        mock.start()
        self.addCleanup(mock.stop)

    def new_job(self):
        payload = b"echo harmless\n"
        manifest = dict(target="prp-staging", operation="sandbox.bash",
                        files=[dict(path="task.sh", size=len(payload),
                                    sha256=hashlib.sha256(payload).hexdigest(),
                                    source=dict(kind="inline", data=base64.b64encode(payload).decode()))],
                        entrypoint="task.sh", args=[], timeoutSeconds=10)
        binding = {k: self.grant[k] for k in ("grantId", "taskId", "target")}
        binding.update(jobId=str(uuid.uuid4()), nonce=uuid.uuid4().hex,
                       manifestSha256=hashlib.sha256(canonical(manifest)).hexdigest(),
                       operation="sandbox.bash", resource="sandbox")
        job = {k: binding[k] for k in ("jobId", "nonce", "manifestSha256")}
        job.update(version=11, issuedAt=150, expiresAt=350, manifest=manifest)
        return binding, job

    def reserve(self, b, j):
        return self.store.reserve_job(canonical(self.grant), b"mock-pin", b, j,
                                      self.policy, self.clock)

    def queued(self):
        b, j = self.new_job()
        return self.reserve(b, j)

    def test_real_manifest_digest_and_scope(self):
        b, j = self.new_job()
        j["manifest"]["timeoutSeconds"] = 20
        with self.assertRaises(InvalidJob):
            self.reserve(b, j)
        b, j = self.new_job()
        b["operation"] = "artifact.inspect"
        with self.assertRaises(InvalidJob):
            self.reserve(b, j)

    def test_claim_and_finish_no_replay(self):
        jid = self.queued()
        claim = self.store.claim(jid, self.policy, self.clock)
        self.assertIsNone(self.store.claim(jid, self.policy, self.clock))
        result = {"exitCode": 0, "summary": "ok"}
        with self.assertRaises(InvalidJob):
            self.store.finish(jid, "wrong", "SUCCEEDED", result, self.clock)
        self.store.finish(jid, claim["claim"], "SUCCEEDED", result, self.clock)
        self.assertEqual(self.store.status(jid)["result"], result)
        self.assertIsNone(self.store.claim(jid, self.policy, self.clock))

    def test_revoke_queued_and_running_persists(self):
        first, second = self.queued(), self.queued()
        claim = self.store.claim(first, self.policy, self.clock)
        self.store.revoke(self.grant["grantId"], self.clock)
        reopened = t.GrantStore(self.path)
        self.assertEqual(reopened.status(first)["state"], "CANCEL_REQUESTED")
        self.assertEqual(reopened.status(second)["state"], "CANCELLED")
        self.assertIsNone(reopened.claim(second, self.policy, self.clock))
        reopened.finish(first, claim["claim"], "CANCELLED",
                        {"exitCode": -15, "summary": "trusted runner reaped"}, self.clock)
        self.assertEqual(reopened.status(first)["state"], "CANCELLED")

    def test_expiry_and_policy_recheck(self):
        jid = self.queued()
        with self.assertRaises(InvalidJob):
            self.store.claim(jid, set(), self.clock)
        self.now = 350
        self.assertIsNone(self.store.claim(jid, self.policy, self.clock))
        self.assertEqual(self.store.status(jid)["state"], "EXPIRED")

    def test_cancel_uncertain_no_replay(self):
        jid = self.queued()
        token = self.store.claim(jid, self.policy, self.clock)["claim"]
        with self.assertRaises(InvalidJob):
            self.store.finish(jid, token, "CANCELLED",
                              {"exitCode": -15, "summary": "no intent"}, self.clock)
        self.assertEqual(self.store.cancel(jid, self.clock), "CANCEL_REQUESTED")
        self.store.finish(jid, token, "RECONCILE_REQUIRED", None, self.clock)
        self.assertEqual(self.store.status(jid)["state"], "RECONCILE_REQUIRED")
        self.assertIsNone(self.store.claim(jid, self.policy, self.clock))

    def test_legacy_reservation_not_claimable(self):
        b, _ = self.new_job()
        jid = self.store.reserve(canonical(self.grant), b"mock-pin", b, self.policy, self.clock)
        with self.assertRaises(InvalidJob):
            self.store.claim(jid, self.policy, self.clock)


if __name__ == "__main__":
    unittest.main()
