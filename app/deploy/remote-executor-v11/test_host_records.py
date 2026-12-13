"""Actual nonproduction CRUD and grant binding in a private temporary directory."""
import base64
import hashlib
import json
import os
from pathlib import Path
import tempfile
import unittest
import uuid
from unittest.mock import patch

import host_records as f
import host_ops as h
import task_grant as t
from protocol import canonical, InvalidJob


class RecordTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        patcher = patch.object(f, "ROOT", self.root)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.now = 150
        self.clock = lambda: self.now
        self.store = t.GrantStore(self.root / "grant.sqlite")
        self.grant = dict(version=1, grantId=str(uuid.uuid4()), taskId=str(uuid.uuid4()),
                          issuer=t.OWNER_ID, target="prp-host", issuedAt=100,
                          expiresAt=400, maxJobs=16,
                          scope=[dict(operation=op, resource=f.RESOURCE) for op in sorted(f.OPS)])
        mock = patch.object(t, "cms_verify", side_effect=lambda signed, cert: signed)
        mock.start()
        self.addCleanup(mock.stop)

    def manifest(self, action, content=None, expected=None):
        return dict(target="prp-host", operation="host.record."+action,
                    resource=f.RESOURCE, timeoutSeconds=10,
                    contentBase64=base64.b64encode(content).decode() if content is not None else None,
                    expectedSha256=expected)

    def admitted(self, m):
        binding = {k: self.grant[k] for k in ("grantId", "taskId", "target")}
        binding.update(jobId=str(uuid.uuid4()), nonce=uuid.uuid4().hex,
                       manifestSha256=hashlib.sha256(canonical(m)).hexdigest(),
                       operation=m["operation"], resource=m["resource"])
        job = {k: binding[k] for k in ("jobId", "nonce", "manifestSha256")}
        job.update(version=1, issuedAt=150, expiresAt=350, manifest=m)
        return self.store.reserve_job(canonical(self.grant), b"mock-pin", binding,
                                      job, h.POLICY, self.clock)

    def run_job(self, m, state="SUCCEEDED"):
        jid = self.admitted(m)
        result = h.run_host_job(self.store, jid, self.clock)
        self.assertEqual(result["state"], state)
        return json.loads(result["result"]["summary"]) if result["result"] else None

    def test_four_actual_operations_one_grant(self):
        self.assertEqual(self.run_job(self.manifest("read")), {"exists": False})
        a = self.run_job(self.manifest("create", b"one"))
        self.assertEqual((self.root / f.NAME).read_bytes(), b"one")
        self.assertEqual((self.root / f.NAME).stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.run_job(self.manifest("read"))["contentBase64"], "b25l")
        b = self.run_job(self.manifest("update", b"two", a["sha256"]))
        self.assertEqual((self.root / f.NAME).read_bytes(), b"two")
        self.assertEqual(self.run_job(self.manifest("delete", expected=b["sha256"])),
                         {"exists": False})
        self.assertFalse((self.root / f.NAME).exists())

    def test_existing_record_and_stale_digest_preserved(self):
        a = self.run_job(self.manifest("create", b"one"))
        self.assertEqual(self.run_job(self.manifest("create", b"other"), "FAILED"),
                         {"reason": "record_conflict"})
        for action, data in (("update", b"other"), ("delete", None)):
            self.assertEqual(self.run_job(self.manifest(action, data, "0"*64), "FAILED"),
                             {"reason": "record_conflict"})
        self.assertEqual((self.root / f.NAME).read_bytes(), b"one")
        self.assertEqual(a["sha256"], f.sha(b"one"))

    def test_wrong_scope_size_and_fields_denied(self):
        for m in ({**self.manifest("read"), "resource": "../../etc/passwd"},
                  self.manifest("create", b"x"*4097),
                  self.manifest("update", b"x"),
                  {**self.manifest("read"), "path": "/etc/passwd"}):
            with self.assertRaises(InvalidJob):
                self.admitted(m)

    def test_symlink_and_hardlink_not_read_or_written(self):
        target = self.root / "other"
        target.write_bytes(b"preserve")
        target.chmod(0o600)
        link = self.root / f.NAME
        link.symlink_to(target)
        self.assertEqual(self.run_job(self.manifest("read"), "FAILED"),
                         {"reason": "read_failed"})
        self.run_job(self.manifest("create", b"x"), "RECONCILE_REQUIRED")
        self.assertEqual(target.read_bytes(), b"preserve")
        link.unlink()
        os.link(target, link)
        self.run_job(self.manifest("read"), "FAILED")
        self.assertEqual(target.read_bytes(), b"preserve")

    def test_uncertain_write_not_replayed(self):
        jid = self.admitted(self.manifest("create", b"one"))
        with patch.object(f, "publish", side_effect=OSError("uncertain")) as publish:
            self.assertEqual(h.run_host_job(self.store, jid, self.clock)["state"],
                             "RECONCILE_REQUIRED")
            h.run_host_job(self.store, jid, self.clock)
            publish.assert_called_once()


if __name__ == "__main__":
    unittest.main()
