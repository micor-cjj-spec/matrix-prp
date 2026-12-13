"""Real CMS integration against local fixtures; no live network/target writes."""
import copy
import hashlib
import subprocess
import tempfile
import unittest
import uuid
from datetime import datetime, timezone
from pathlib import Path

from protocol import canonical, cms_sign, InvalidJob, REPOSITORY
import host_task_transport as t
import host_ops
import task_grant as g


class TransportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.temp.cleanup)
        cls.keys = {}
        for name in ("recipient", "signer", "approver", "reply", "wrong"):
            cert = Path(cls.temp.name) / (name + ".crt")
            key = Path(cls.temp.name) / (name + ".key")
            subprocess.run(["/usr/bin/openssl", "req", "-x509", "-newkey", "rsa:2048",
                            "-nodes", "-days", "1", "-subj", "/CN=test-" + name,
                            "-keyout", str(key), "-out", str(cert)],
                           check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            cls.keys[name] = (cert.read_bytes(), key.read_bytes())

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = t.RequestStore(Path(tmp.name) / "private.sqlite")
        self.now = 1800000000
        self.clock = lambda: self.now
        self.actor = {"id": g.OWNER_ID, "login": "micor-cjj-spec", "type": "User"}
        self.counter = 1
        self.grant = dict(version=1, grantId=str(uuid.uuid4()), taskId=str(uuid.uuid4()),
                          issuer=g.OWNER_ID, target=t.TARGET, issuedAt=self.now-1,
                          expiresAt=self.now+600, maxJobs=3,
                          scope=[dict(operation="host.info", resource="self")])
        self.signed_grant = cms_sign(canonical(self.grant), *self.keys["approver"])

    def request(self, action="submit", old=None, wrong_approver=False):
        if old is None:
            manifest = dict(target=t.TARGET, operation="host.info",
                            resource="self", timeoutSeconds=10)
            binding = {k: self.grant[k] for k in ("grantId", "taskId", "target")}
            binding.update(jobId=str(uuid.uuid4()), nonce=uuid.uuid4().hex,
                           manifestSha256=hashlib.sha256(canonical(manifest)).hexdigest(),
                           operation="host.info", resource="self")
            job = {k: binding[k] for k in ("jobId", "nonce", "manifestSha256")}
            job.update(version=1, issuedAt=self.now, expiresAt=self.now+240, manifest=manifest)
            signed = (cms_sign(canonical(self.grant), *self.keys["wrong"])
                      if wrong_approver else self.signed_grant)
            req = {k: binding[k] for k in ("grantId", "taskId", "target",
                                            "jobId", "manifestSha256")}
            req.update(binding=binding, job=job, signedGrant=t.encode(signed))
        else:
            req = {k: old[k] for k in ("grantId", "taskId", "target",
                                      "jobId", "manifestSha256")}
            req.update(binding=None, job=None, signedGrant=None)
        req.update(version=t.VERSION, action=action, requestId=str(uuid.uuid4()),
                   nonce=uuid.uuid4().hex, issuedAt=self.now, expiresAt=self.now+240,
                   replyCertificate=self.keys["reply"][0].decode("ascii"))
        return req

    def event(self, req):
        body = t.build_comment(req, self.keys["recipient"][0], self.now)
        self.counter += 1
        return {"action": "created", "repository": {"full_name": REPOSITORY},
                "sender": self.actor.copy(), "issue": {"number": t.ISSUE, "state": "open"},
                "comment": {"id": self.counter, "body": body, "user": self.actor.copy(),
                            "author_association": "OWNER"}}

    def records(self, event):
        stamp = datetime.fromtimestamp(self.now, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        base = "https://" + t.API_HOST + t.API_PREFIX
        url = base + "/issues/" + str(t.ISSUE)
        c = event["comment"].copy()
        c.update(url=base + "/issues/comments/" + str(c["id"]), issue_url=url,
                 created_at=stamp, updated_at=stamp)
        return {"url": url, "number": t.ISSUE, "state": "open"}, c

    def accept(self, req, event=None, records=None):
        event = event or self.event(req)
        records = records or self.records(event)
        return t.accept(event, REPOSITORY, "refs/heads/main", self.store,
                        *self.keys["recipient"], *self.keys["signer"],
                        self.keys["approver"][0], lambda i, c: records, self.clock)

    def reply(self, req, event=None):
        return t.open_response(self.accept(req, event), req,
                               self.keys["reply"][1], self.keys["signer"][0], self.now)

    def test_real_signed_grant_submit_execute_and_read_result(self):
        first = self.request()
        self.assertEqual(self.reply(first)["state"], "QUEUED")
        second = self.request()
        self.assertEqual(self.reply(second)["state"], "QUEUED")
        host_ops.run_host_job(self.store.grants, first["jobId"], self.clock)
        host_ops.run_host_job(self.store.grants, second["jobId"], self.clock)
        for req in (first, second):
            query = self.request("result", req)
            receipt = self.reply(query)
            self.assertEqual(receipt["state"], "SUCCEEDED")
            self.assertEqual(receipt["result"]["exitCode"], 0)
        # One grant authorized two distinct jobs without a second signature.
        self.assertEqual(first["grantId"], second["grantId"])
        self.assertEqual(first["signedGrant"], second["signedGrant"])

    def test_replay_and_cancel(self):
        req = self.request()
        event = self.event(req)
        self.reply(req, event)
        with self.assertRaises(InvalidJob):
            self.reply(req, event)
        cancel = self.request("cancel", req)
        self.assertEqual(self.reply(cancel)["state"], "CANCELLED")
        self.assertIsNone(self.store.grants.claim(req["jobId"], host_ops.POLICY, self.clock))

    def test_cross_kind_nonce_reserved_even_if_admission_fails(self):
        bad = self.request(wrong_approver=True)
        with self.assertRaises(InvalidJob):
            self.reply(bad)
        fresh = self.request()
        fresh["nonce"] = bad["binding"]["nonce"]
        with self.assertRaises(InvalidJob):
            self.reply(fresh)
        fresh = self.request()
        fresh["binding"]["nonce"] = bad["nonce"]
        fresh["job"]["nonce"] = bad["nonce"]
        with self.assertRaises(InvalidJob):
            self.reply(fresh)

    def test_wrong_grant_signer(self):
        req = self.request(wrong_approver=True)
        with self.assertRaises(InvalidJob):
            self.reply(req)

    def test_independent_owner_and_edited_comment(self):
        req = self.request()
        event = self.event(req)
        issue, comment = self.records(event)
        comment["user"] = {"id": 42, "login": "other", "type": "User"}
        with self.assertRaises(InvalidJob):
            self.accept(req, event, (issue, comment))
        issue, comment = self.records(event)
        comment["updated_at"] = "2027-01-15T00:00:00Z"
        with self.assertRaises(InvalidJob):
            self.accept(req, event, (issue, comment))

    def test_reply_pinned_signer_and_request_binding(self):
        req = self.request()
        response = self.accept(req)
        with self.assertRaises(InvalidJob):
            t.open_response(response, req, self.keys["reply"][1],
                            self.keys["wrong"][0], self.now)
        other = self.request()
        with self.assertRaises(InvalidJob):
            t.open_response(response, other, self.keys["reply"][1],
                            self.keys["signer"][0], self.now)


    def acquire_fixture(self, req):
        # Two distinct lookups: acquisition is never authoritative admission.
        from unittest.mock import Mock, patch
        import host_event_source as source

        event = self.event(req)
        issue, comment = self.records(event)
        lookup = Mock(return_value=(issue, comment))
        with patch.object(source.os, "getuid", return_value=1000), \
             patch.object(source.os, "geteuid", return_value=1000):
            raw = source.acquire_exact(comment["id"], self.clock, lookup)
        lookup.assert_called_once_with(t.ISSUE, comment["id"])
        return raw, issue, comment

    def admit_fixture(self, raw, issue, comment, lease=(True, True)):
        # Isolated fixture identities and private temporary SQLite only.
        # No live lease, listener, network, privileged process or publisher.
        from unittest.mock import Mock, patch
        import host_ingress as ingress

        lookup = Mock(return_value=(issue, comment))
        keys = (*self.keys["recipient"], *self.keys["signer"],
                self.keys["approver"][0])
        with patch.object(ingress, "admission_enabled", side_effect=lease), \
             patch.object(ingress, "identities", return_value=keys), \
             patch.object(ingress, "request_store", return_value=self.store), \
             patch.object(ingress, "fetch_owner_approval", lookup):
            receipt = ingress.process_event(raw, self.clock)
        lookup.assert_called_once_with(t.ISSUE, comment["id"])
        return receipt

    def test_composed_readonly_acquisition_admission_and_receipt(self):
        # Real CMS, exact acquisition, independent verification, private
        # fixture store and existing fixed host.info operation only.
        for _ in range(2):
            req = self.request()
            raw, issue, comment = self.acquire_fixture(req)
            receipt = self.admit_fixture(raw, issue, comment)
            accepted = t.open_response(receipt, req, self.keys["reply"][1],
                                       self.keys["signer"][0], self.now)
            self.assertEqual(accepted["state"], "QUEUED")
            host_ops.run_host_job(self.store.grants, req["jobId"], self.clock)
            query = self.request("result", req)
            raw, issue, comment = self.acquire_fixture(query)
            receipt = self.admit_fixture(raw, issue, comment)
            result = t.open_response(receipt, query, self.keys["reply"][1],
                                     self.keys["signer"][0], self.now)
            self.assertEqual(result["state"], "SUCCEEDED")
            self.assertEqual(result["result"]["exitCode"], 0)

    def test_composed_acquisition_does_not_override_changed_owner(self):
        req = self.request()
        raw, issue, comment = self.acquire_fixture(req)
        changed = copy.deepcopy(comment)
        changed["user"] = {"id": 42, "login": "other", "type": "User"}
        with self.assertRaises(InvalidJob):
            self.admit_fixture(raw, issue, changed)
        # Original verified fixture remains admissible after denial.
        receipt = self.admit_fixture(raw, issue, comment)
        self.assertEqual(t.open_response(receipt, req, self.keys["reply"][1],
                         self.keys["signer"][0], self.now)["state"], "QUEUED")

    def test_composed_late_lease_denial_and_replay(self):
        req = self.request()
        raw, issue, comment = self.acquire_fixture(req)
        with self.assertRaises(InvalidJob):
            self.admit_fixture(raw, issue, comment, lease=(True, False))
        receipt = self.admit_fixture(raw, issue, comment)
        self.assertEqual(t.open_response(receipt, req, self.keys["reply"][1],
                         self.keys["signer"][0], self.now)["state"], "QUEUED")
        with self.assertRaises(InvalidJob):
            self.admit_fixture(raw, issue, comment)

    def test_query_wrong_binding_and_tampered_manifest(self):
        req = self.request()
        self.reply(req)
        q = self.request("status", req)
        q["taskId"] = str(uuid.uuid4())
        with self.assertRaises(InvalidJob):
            self.reply(q)
        bad = self.request()
        bad["job"]["manifest"]["timeoutSeconds"] = 11
        with self.assertRaises(InvalidJob):
            self.reply(bad)


if __name__ == "__main__":
    unittest.main()
