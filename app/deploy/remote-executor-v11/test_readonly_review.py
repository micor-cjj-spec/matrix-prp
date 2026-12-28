"""Offline end-to-end #506 review with disposable CMS, stores and fake API reads."""
import hashlib
import os
import unittest
import uuid
from unittest.mock import patch

import host_ingress as ingress
import host_ops
import host_readonly_receipts as pilot
import readonly_evidence as evidence
import readonly_review as review
import test_uat_receipt_handoff as handoff
from host_receipt_outbox import OutboxError
from protocol import InvalidJob, canonical, cms_verify, parse
from test_host_event_source import acquisition_identity


class ReviewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        class Local(handoff.Handoff):
            pass
        cls.fixture = Local
        cls.addClassCleanup(Local.doClassCleanups)
        Local.setUpClass()

    def setUp(self):
        h = self.h = self.fixture()
        self.addCleanup(h.doCleanups)
        h.setUp()
        self.fx = h.fx
        self.keys = h.fx.keys
        self.reviewer = self.keys["wrong"]  # independent disposable fifth identity
        self.files = {review.REVIEWER: self.reviewer[0],
                      ingress.LEASE: canonical(dict(version=1, issuedAt=h.fx.now,
                                                    expiresAt=h.fx.now + 1800))}
        def read(path, mode, limit):
            self.assertEqual(mode, 0o444 if path == review.REVIEWER else 0o600)
            if path not in self.files:
                raise FileNotFoundError()
            self.assertLessEqual(len(self.files[path]), limit)
            return self.files[path]
        self.enterContext(patch.object(ingress, "read_private", side_effect=read))
        actual = os.path.lexists
        self.enterContext(patch.object(os.path, "lexists", side_effect=lambda path:
                          False if path == "/etc/matrix-prp-chat-shell/execution.enabled"
                          else actual(path)))
        ids = (*self.keys["recipient"], *self.keys["signer"], self.keys["approver"][0])
        self.identities = self.enterContext(patch.object(ingress, "identities", return_value=ids))
        self.store = self.enterContext(patch.object(ingress, "request_store", return_value=h.fx.store))
        self.api = self.enterContext(patch.object(evidence, "fetch_owner_approval"))
        self.assertEqual(evidence.BOT, handoff.bot.BOT)

    def observe(self, purpose, item, comment):
        self.api.reset_mock()
        self.api.return_value = item, comment
        with acquisition_identity():
            proof = evidence.observe(purpose, comment["id"], *self.reviewer, self.fx.clock)
        self.api.assert_called_once_with(506, comment["id"])
        self.api.reset_mock()
        return proof

    def prepare(self, req):
        self.raw, self.item, self.comment = self.fx.acquire_fixture(req)
        self.approval = {k: req[k] for k in ("requestId", "taskId", "jobId", "grantId", "action")}
        self.approval.update(version=1, commentId=self.comment["id"], issuedAt=self.fx.now,
                             expiresAt=self.fx.now + 240, bodySha256=hashlib.sha256(
                                 self.comment["body"].encode("ascii")).hexdigest())
        self.files[review.APPROVAL] = canonical(self.approval)
        self.proof = self.observe("owner", self.item, self.comment)

    def stage(self):
        return pilot.stage_readonly_event(self.raw, self.h.box, evidence.BOT, self.fx.clock,
                                          proof=self.proof)

    def roundtrip(self, req, uncertain=False):
        self.prepare(req)
        h = self.h
        h.rid, h.staged, h.source = self.stage(), self.fx.now, (self.item, self.comment)
        self.api.assert_not_called()
        self.assertEqual(h.rid, req["requestId"])
        cid = h.simulate_bot()
        if uncertain:
            h.box.uncertain(h.rid)
        h.reopen("UNCERTAIN" if uncertain else "SENDING")
        h.no_resend()
        posted = h.comments[cid]
        proof = self.observe("receipt", self.item, posted)
        body = posted["body"]
        self.assertEqual(review.reconcile(h.box, h.rid, cid, body, proof, self.fx.clock), cid)
        h.reopen("PUBLISHED", cid)
        self.api.assert_not_called()
        h.no_resend()
        return req, body, proof

    def completion(self, entries):
        return review.verify_completion(entries, self.reviewer[0], self.keys["signer"][0],
                                        self.keys["reply"][1], self.fx.clock)

    def test_one_job_three_signed_reads_and_uncertain_recovery(self):
        req = self.fx.request()
        submit = self.roundtrip(req, True)
        with patch.object(host_ops.os, "uname", wraps=os.uname) as info:
            host_ops.run_host_job(self.fx.store.grants, req["jobId"], self.fx.clock)
            info.assert_called_once()
        status = self.roundtrip(self.fx.request("status", req))
        result = self.roundtrip(self.fx.request("result", req))
        self.assertEqual(self.completion([submit, status, result]),
                         {"receipts": 3, "state": "SUCCEEDED"})
        self.assertEqual(self.h.pub.post.call_count, 3)
        for sequence in ([submit, status], [submit, result, status], [submit, status, status],
                         [submit, status, (result[0], result[1], status[2])]):
            with self.assertRaises((InvalidJob, OutboxError)):
                self.completion(sequence)

    def test_restricted_reader_before_fixed_lookup_and_no_local_secrets(self):
        with patch.object(evidence, "_restricted_identity", return_value=False):
            with self.assertRaises(InvalidJob):
                evidence.observe("owner", 1, *self.reviewer, self.fx.clock)
        with patch.object(evidence, "_restricted_identity", return_value=True):
            for bad in (False, 0, -1, 2**63, "1"):
                with self.assertRaises(InvalidJob):
                    evidence.observe("receipt", bad, *self.reviewer, self.fx.clock)
            with self.assertRaises(InvalidJob):
                evidence.observe("unknown", 1, *self.reviewer, self.fx.clock)
        self.api.assert_not_called()
        self.identities.assert_not_called()
        self.store.assert_not_called()

    def test_bad_evidence_before_host_identities_and_stores(self):
        self.prepare(self.fx.request())
        signed = cms_verify(self.proof, self.reviewer[0])
        self.assertNotIn(self.comment["body"].encode(), signed)
        self.assertNotIn(b"PRIVATE", signed)
        previous = self.proof
        for invalid in (b"", previous[:-8], b"x" * (evidence.MAX_PROOF + 1), None):
            self.proof = invalid
            with self.assertRaises(InvalidJob):
                self.stage()
        self.proof = previous
        self.files[review.REVIEWER] = self.keys["signer"][0]
        with self.assertRaises(InvalidJob):
            self.stage()
        self.files[review.REVIEWER] = self.reviewer[0]
        self.fx.now += evidence.LIFETIME
        with self.assertRaises(InvalidJob):
            self.stage()
        self.identities.assert_not_called()
        self.store.assert_not_called()
        self.h.pub.post.assert_not_called()

    def test_edit_route_and_reviewer_timeouts_do_not_issue_proof(self):
        self.prepare(self.fx.request())
        for item, comment in (
                (dict(self.item, state="closed"), self.comment),
                (self.item, dict(self.comment, updated_at="2025-01-01T00:00:00Z")),
                (self.item, dict(self.comment, user=evidence.BOT))):
            with self.assertRaises(InvalidJob):
                self.observe("owner", item, comment)
        self.api.return_value = self.item, self.comment
        with acquisition_identity(), self.assertRaises(InvalidJob):
            times = iter([self.fx.now, self.fx.now + evidence.LIFETIME])
            evidence.observe("owner", self.comment["id"], *self.reviewer, lambda: next(times))
        self.identities.assert_not_called()

    def test_approval_cannot_extend_to_a_different_manifest_or_repeat(self):
        req = self.fx.request()
        manifest = req["job"]["manifest"]
        manifest["timeoutSeconds"] += 1
        for record in (req, req["binding"], req["job"]):
            record["manifestSha256"] = hashlib.sha256(canonical(manifest)).hexdigest()
        self.prepare(req)
        with self.assertRaises(InvalidJob):
            self.stage()
        self.store.assert_not_called()
        self.prepare(self.fx.request())
        rid = self.stage()
        with self.assertRaises(InvalidJob):
            self.stage()
        self.assertEqual(self.h.box.state(rid), ("READY", None))
        self.h.pub.post.assert_not_called()

    def test_late_revocation_of_lease_or_reviewer_and_expired_evidence(self):
        self.prepare(self.fx.request())
        saved = self.files.copy()
        def withdraw():
            change()
            return self.fx.store
        self.store.side_effect = withdraw
        for change in (lambda: self.files.update({ingress.LEASE: b"{}"}),
                       lambda: self.files.update({review.REVIEWER: self.keys["signer"][0]}),
                       lambda: setattr(self.fx, "now", self.fx.now + evidence.LIFETIME)):
            self.files.update(saved)
            self.store.reset_mock()
            with patch.object(self.fx.store, "apply") as apply, self.assertRaises(InvalidJob):
                self.stage()
            self.store.assert_called_once()
            apply.assert_not_called()

    def test_changed_event_missing_expired_or_wrong_local_approval(self):
        self.prepare(self.fx.request())
        original = self.raw
        self.raw = canonical(dict(parse(self.raw), action="edited"))
        with self.assertRaises(InvalidJob):
            self.stage()
        self.raw = original
        self.files.pop(review.APPROVAL)
        with self.assertRaises(FileNotFoundError):
            self.stage()
        for change in (dict(expiresAt=self.fx.now), dict(expiresAt=self.fx.now + 241),
                       dict(commentId=True), dict(bodySha256="a"*64), dict(extra=1),
                       dict(requestId=str(uuid.uuid4())), dict(action="cancel")):
            self.files[review.APPROVAL] = canonical(dict(self.approval, **change))
            with self.assertRaises(InvalidJob):
                self.stage()
        self.identities.assert_not_called()
        self.store.assert_not_called()

    def test_verified_request_cannot_change_scope_or_reuse_roles(self):
        req = self.fx.request()
        self.prepare(req)
        self.files[review.APPROVAL] = canonical(dict(self.approval, jobId=str(uuid.uuid4())))
        with self.assertRaises(InvalidJob):
            self.stage()
        self.reviewer = self.keys["approver"]
        self.files[review.REVIEWER] = self.reviewer[0]
        self.prepare(req)
        with self.assertRaises(InvalidJob):
            self.stage()
        self.store.assert_not_called()

    def test_withdrawal_after_database_open_prevents_commit(self):
        self.prepare(self.fx.request())
        def withdraw():
            self.files[review.APPROVAL] = canonical(dict(self.approval, action="status"))
            return self.fx.store
        self.store.side_effect = withdraw
        with patch.object(self.fx.store, "apply") as apply, self.assertRaises(InvalidJob):
            self.stage()
        self.store.assert_called_once()
        apply.assert_not_called()
        self.h.pub.post.assert_not_called()

    def test_invalid_or_wrong_purpose_receipt_does_not_rearm(self):
        self.prepare(self.fx.request())
        h = self.h
        h.rid, h.staged, h.source = self.stage(), self.fx.now, (self.item, self.comment)
        cid = h.simulate_bot()
        body = h.comments[cid]["body"]
        proof = self.observe("receipt", self.item, h.comments[cid])
        for wrong_id, wrong_proof in ((cid + 1, proof), (cid, self.proof)):
            with self.assertRaises((InvalidJob, OutboxError)):
                review.reconcile(h.box, h.rid, wrong_id, body, wrong_proof, self.fx.clock)
        h.reopen("SENDING")
        h.no_resend()
        self.fx.now += 241
        fresh = self.observe("receipt", self.item, h.comments[cid])
        review.reconcile(h.box, h.rid, cid, body, fresh, self.fx.clock)
        h.reopen("PUBLISHED", cid)
        h.pub.post.assert_called_once()


if __name__ == "__main__":
    unittest.main()
