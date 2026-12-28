"""Offline bot contract. No real GitHub session, host data, or publication."""
import contextlib
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import test_host_task_transport as fixtures
import uat_receipt_bot as bot
from host_receipt_outbox import COMMENT_URL, ISSUE_URL, OutboxError
from host_task_transport import RESULT, encode
from protocol import InvalidJob, cms_sign


class BotTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        class Local(fixtures.TransportTests):
            pass
        cls.addClassCleanup(Local.doClassCleanups)
        Local.setUpClass()
        fx = Local()
        cls.addClassCleanup(fx.doCleanups)
        fx.setUp()
        cls.fx = fx
        cls.request = fx.request()
        event = fx.event(cls.request)
        cls.issue, cls.comment = fx.records(event)
        cls.body = fx.accept(cls.request, event)

    def setUp(self):
        network = self.enterContext(patch("socket.socket.connect", side_effect=AssertionError))
        self.addCleanup(network.assert_not_called)
        self.now = self.fx.now
        self.approval = dict(runNumber=12, mainSha="d" * 40, requestCommentId=self.comment["id"],
                             requestId=self.request["requestId"], stagedAt=self.now,
                             expiresAt=self.now + 240, receiptSha256=self.digest(self.body))
        self.env = dict(bot.EXPECTED, GITHUB_RUN_NUMBER="12", GITHUB_SHA="d" * 40,
                        GITHUB_WORKFLOW_SHA="d" * 40)
        self.inputs = {"receipt": self.body}
        self.source = self.enterContext(patch.object(bot, "fetch_owner_approval",
                                                     return_value=(self.issue, self.comment)))
        self.ref = self.enterContext(patch.object(bot.GitHubProvider, "_metadata", return_value={
            "ref": "refs/heads/main", "object": {"type": "commit", "sha": "d" * 40}}))
        self.pub = self.enterContext(patch.object(bot, "ReceiptPublisher")).return_value
        self.pub.discover.return_value = [self.comment]
        stamp = self.comment["created_at"]
        self.posted = dict(id=98, url=COMMENT_URL + "98", issue_url=ISSUE_URL, user=bot.BOT.copy(),
                           body=self.body, created_at=stamp, updated_at=stamp)
        self.pub.post.return_value = self.posted
        self.pub.lookup.return_value = self.posted.copy()

    @staticmethod
    def digest(body):
        return hashlib.sha256(body.encode("ascii")).hexdigest()

    def publish(self):
        self.env["PRP_506_RECEIPT_APPROVAL"] = json.dumps(self.approval)
        return bot.publish(self.env, self.inputs, "offline-test-token", lambda: self.now)

    def test_comment_creation_must_precede_approval_expiry(self):
        from datetime import datetime, timezone
        self.approval["expiresAt"] = self.now + 1
        late = datetime.fromtimestamp(self.now + 1, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        self.pub.lookup.return_value.update(created_at=late, updated_at=late)
        with self.assertRaises(InvalidJob):
            self.publish()
        self.pub.post.assert_called_once()
        self.pub.lookup.assert_called_once_with(98)

    def test_real_envelope_exact_post_and_readback(self):
        self.assertEqual(self.publish(), 98)
        self.source.assert_called_once_with(506, self.comment["id"])
        self.ref.assert_called_once_with("/git/ref/heads/main")
        self.pub.post.assert_called_once_with(self.body)
        self.pub.lookup.assert_called_once_with(98)

    def test_context_denied_before_network(self):
        for name in self.env:
            with self.subTest(name=name), patch.dict(self.env, {name: "wrong"}), \
                    self.assertRaises(InvalidJob):
                self.publish()
        self.source.assert_not_called()
        self.pub.post.assert_not_called()

    def test_default_off_and_extra_input(self):
        with self.assertRaises(KeyError):
            bot.validate(self.env, self.inputs, self.now)
        self.inputs["issue"] = 277
        with self.assertRaises(InvalidJob):
            self.publish()
        self.source.assert_not_called()

    def test_exact_approval(self):
        for field, value in (("receiptSha256", "a" * 64), ("runNumber", 11),
                             ("mainSha", "b" * 40), ("requestCommentId", True),
                             ("requestId", "4b7c969a-b0e0-4ae8-8d57-fd3401e41513"),
                             ("stagedAt", self.now + 1), ("expiresAt", self.now),
                             ("expiresAt", self.now + 241), ("extra", True)):
            with self.subTest(field=field), patch.dict(self.approval, {field: value}), \
                    self.assertRaises(InvalidJob):
                self.publish()
        self.source.assert_not_called()

    def test_only_authenticated_envelope(self):
        signed = cms_sign(b"fixture", *self.fx.keys["signer"])
        for data in (b"plaintext-only", signed):
            body = RESULT + " " + self.request["requestId"] + " " + encode(data)
            self.inputs["receipt"] = body
            self.approval["receiptSha256"] = self.digest(body)
            with self.assertRaises((InvalidJob, subprocess.CalledProcessError)):
                self.publish()
        self.source.assert_not_called()

    def test_wrong_owner_edited_closed_or_mismatched_source(self):
        for issue, comment in (
                (dict(self.issue, state="closed"), self.comment),
                (self.issue, dict(self.comment, user=bot.BOT)),
                (self.issue, dict(self.comment, updated_at="2025-12-31T00:00:00Z")),
                (self.issue, dict(self.comment, body=self.fx.event(self.fx.request())["comment"]["body"]))):
            self.source.return_value = issue, comment
            with self.assertRaises(InvalidJob):
                self.publish()
        self.pub.post.assert_not_called()

    def test_duplicate_request_even_if_ciphertext_differs(self):
        self.pub.discover.return_value = [dict(self.posted, body=self.body[:-5] + "abcde")]
        with self.assertRaises(InvalidJob):
            self.publish()
        self.pub.post.assert_not_called()

    def test_incomplete_discovery(self):
        self.pub.discover.side_effect = OutboxError()
        with self.assertRaises(OutboxError):
            self.publish()
        self.pub.post.assert_not_called()

    def test_main_drift(self):
        self.ref.return_value["object"]["sha"] = "e" * 40
        with self.assertRaises(InvalidJob):
            self.publish()
        self.pub.post.assert_not_called()

    def test_approval_expires_during_lookup(self):
        def delay(*args):
            self.now += 240
            return []
        self.pub.discover.side_effect = delay
        with self.assertRaises(OutboxError):
            self.publish()
        self.pub.post.assert_not_called()

    def test_post_response_lost(self):
        self.pub.post.side_effect = TimeoutError()
        with self.assertRaises(OutboxError):
            self.publish()
        self.pub.post.assert_called_once()
        self.pub.lookup.assert_not_called()

    def test_wrong_author_or_readback(self):
        self.pub.post.return_value = dict(self.posted, user=self.fx.actor)
        with self.assertRaises(OutboxError):
            self.publish()
        self.pub.post.assert_called_once()
        self.pub.lookup.assert_not_called()

    def test_readback_must_match_route(self):
        self.pub.lookup.return_value = dict(self.posted, issue_url=ISSUE_URL + "0")
        with self.assertRaises(OutboxError):
            self.publish()
        self.pub.post.assert_called_once()

    def test_cli_redacts_errors(self):
        with tempfile.TemporaryDirectory() as tmp:
            event = Path(tmp) / "event.json"
            event.write_text(json.dumps({"inputs": self.inputs}))
            output = io.StringIO()
            with patch.dict(os.environ, GITHUB_EVENT_PATH=str(event), GH_TOKEN="offline-test-token"), \
                    patch.object(bot, "publish", side_effect=RuntimeError(self.body)), \
                    contextlib.redirect_stderr(output), contextlib.redirect_stdout(output):
                self.assertEqual(bot.main(), 2)
            self.assertEqual(output.getvalue().strip(), "RECEIPT_BLOCKED_OR_UNCERTAIN_DO_NOT_RESEND")

    def test_workflow_is_manual_only_and_never_loads_host_secrets(self):
        workflow = (Path(__file__).resolve().parents[3] / bot.WORKFLOW).read_text()
        self.assertIn("on:\n  workflow_dispatch:", workflow)
        for forbidden in ("pull_request", "issue_comment", "secrets.", "inputs.receipt",
                          "contents: write", "actions: write", "self-hosted", "ssh "):
            self.assertNotIn(forbidden, workflow)
        for required in ("permissions: {}", "issues: write", "persist-credentials: false",
                         "environment: remote-executor-v11-staging", "github.run_attempt == '1'",
                         "vars.PRP_REX_V11_ENABLED == 'false'", "vars.PRP_506_RECEIPT_APPROVAL != ''"):
            self.assertIn(required, workflow)
