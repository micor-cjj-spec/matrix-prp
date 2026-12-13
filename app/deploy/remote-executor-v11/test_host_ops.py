"""Offline host adapter and authorization lifecycle integration, no live writes."""
import hashlib
import json
import subprocess
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

from protocol import canonical, InvalidJob
import host_ops as h
import task_grant as g


class HostOpsTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = g.GrantStore(Path(tmp.name) / "grants.sqlite")
        self.now = 150
        self.clock = lambda: self.now
        mock = patch.object(g, "cms_verify", side_effect=lambda signed, cert: signed)
        mock.start()
        self.addCleanup(mock.stop)

    def job(self, op, resource, policy=None, target="prp-host"):
        grant = dict(version=1, grantId=str(uuid.uuid4()), taskId=str(uuid.uuid4()),
                     issuer=g.OWNER_ID, target=target, issuedAt=100, expiresAt=300,
                     maxJobs=2, scope=[dict(operation=op, resource=resource)])
        manifest = dict(target=target, operation=op, resource=resource, timeoutSeconds=10)
        binding = {k: grant[k] for k in ("grantId", "taskId", "target")}
        binding.update(operation=op, resource=resource, jobId=str(uuid.uuid4()),
                       nonce=uuid.uuid4().hex,
                       manifestSha256=hashlib.sha256(canonical(manifest)).hexdigest())
        job = {k: binding[k] for k in ("jobId", "nonce", "manifestSha256")}
        job.update(version=1, issuedAt=150, expiresAt=300, manifest=manifest)
        jid = self.store.reserve_job(canonical(grant), b"mock-pin", binding, job,
                                     h.POLICY if policy is None else policy, self.clock)
        return jid, grant["grantId"]

    def test_actual_local_host_info_read_only(self):
        jid, _ = self.job("host.info", "self")
        with patch.object(h, "_systemctl") as cmd:
            answer = h.run_host_job(self.store, jid, self.clock)
        cmd.assert_not_called()
        self.assertEqual(answer["state"], "SUCCEEDED")
        self.assertEqual(set(json.loads(answer["result"]["summary"])),
                         {"system", "release", "machine"})
        self.assertEqual([e["state"] for e in self.store.events(jid)],
                         ["QUEUED", "RUNNING", "SUCCEEDED"])
        self.assertEqual(len(self.store.events(jid, limit=1)), 1)

    def test_fixed_status_command(self):
        jid, _ = self.job("host.service.status", h.CANARY)
        expected = "LoadState=loaded\nActiveState=active\nSubState=exited\nResult=success\n"
        with patch.object(h.subprocess, "run") as run:
            run.return_value.stdout = expected
            self.assertEqual(h.run_host_job(self.store, jid, self.clock)["state"], "SUCCEEDED")
        self.assertEqual(run.call_args.args[0],
                         (h.SYSTEMCTL, "--no-pager", "--no-ask-password", "show",
                          "-pLoadState", "-pActiveState", "-pSubState", "-pResult", "--", h.CANARY))

    def test_no_production_restart_even_if_admitted_under_other_policy(self):
        policy = {("prp-host", "host.service.restart", "nginx.service")}
        jid, _ = self.job("host.service.restart", "nginx.service", policy)
        with patch.object(h, "_systemctl") as cmd, self.assertRaises(InvalidJob):
            h.run_host_job(self.store, jid, self.clock)
        cmd.assert_not_called()
        self.assertEqual(self.store.status(jid)["state"], "QUEUED")

    def test_canary_exact_command_and_outcome(self):
        jid, _ = self.job("host.service.restart", h.CANARY)
        with patch.object(h, "_pin_canary"), patch.object(h, "_systemctl") as cmd, \
             patch.object(h, "_status", return_value={"ActiveState": "active", "Result": "success"}):
            self.assertEqual(h.run_host_job(self.store, jid, self.clock)["state"], "SUCCEEDED")
            cmd.assert_called_once_with("restart", "--", h.CANARY, timeout=10)
            h.run_host_job(self.store, jid, self.clock)
            self.assertEqual(cmd.call_count, 1)

    def test_timeout_is_uncertain_no_replay(self):
        jid, _ = self.job("host.service.restart", h.CANARY)
        with patch.object(h, "_pin_canary"), patch.object(h, "_systemctl",
                side_effect=subprocess.TimeoutExpired("systemctl", 10)) as cmd:
            self.assertEqual(h.run_host_job(self.store, jid, self.clock)["state"], "RECONCILE_REQUIRED")
            h.run_host_job(self.store, jid, self.clock)
            self.assertEqual(cmd.call_count, 1)

    def test_revoke_between_claim_and_launch(self):
        jid, gid = self.job("host.service.restart", h.CANARY)
        with patch.object(h, "_pin_canary",
                          side_effect=lambda **_: self.store.revoke(gid, self.clock)), \
             patch.object(h, "_systemctl") as cmd:
            self.assertEqual(h.run_host_job(self.store, jid, self.clock)["state"], "CANCELLED")
            cmd.assert_not_called()

    def test_late_dispatch_lease_blocks_restart(self):
        jid, _ = self.job("host.service.restart", h.CANARY)
        with patch.object(h, "_pin_canary"), patch.object(h, "_systemctl") as cmd:
            result = h.run_host_job(self.store, jid, self.clock,
                                    launch_guard=lambda: False)
            self.assertEqual(result["state"], "FAILED")
            self.assertEqual(json.loads(result["result"]["summary"]),
                             {"reason": "dispatch_lease_closed"})
            cmd.assert_not_called()

    def test_pin_drift_blocks_restart(self):
        jid, _ = self.job("host.service.restart", h.CANARY)
        with patch.object(h, "_pin_canary", side_effect=InvalidJob("drift")), \
             patch.object(h, "_systemctl") as cmd:
            self.assertEqual(h.run_host_job(self.store, jid, self.clock)["state"], "FAILED")
            cmd.assert_not_called()

    def test_review_unit_matches_embedded_pin(self):
        review = Path(__file__).parent / "scheduler-review" / h.CANARY
        self.assertEqual(review.read_bytes(), h.CANARY_BYTES)


if __name__ == "__main__":
    unittest.main()
