"""Offline end-to-end tests for rex_client.py.

The server half is the project's real code: relay_sender and relay_receiver over
pipes, the SQLite ledger, OpenSSL CMS and run_sandbox. Only GitHub is replaced,
by an HTTP server on 127.0.0.1. Any other connection fails the test.

By default the worker runs the synthetic scripts with local bash/python. Set
PRP_REX_TEST_ROOTFS to a minimal root filesystem (with an empty /input) to run
them through the project's real Bubblewrap command line instead.
"""
import base64
import contextlib
from datetime import datetime, timezone
import hashlib
import http.server
import io
import json
import os
from pathlib import Path
import re
import socket
import stat
import subprocess
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest
from unittest import mock
from urllib.parse import parse_qs, urlsplit

import bridge
import executor
import protocol
import rex_client as client

TOKEN = "synthetic_token_0123456789"
ROOTFS = os.environ.get("PRP_REX_TEST_ROOTFS")
REPO = "/repos/" + protocol.REPOSITORY
OWNER = {"login": bridge.OWNER, "id": bridge.OWNER_ID, "type": "User"}
BOT = {"login": "github-actions[bot]", "id": client.BOT_ID, "type": "Bot"}
REAL_TIME = time.time
REAL_CONNECT = socket.socket.connect


def local_only(self, address):
    if not (isinstance(address, tuple) and address[0] == "127.0.0.1"):
        raise AssertionError("network access attempted: " + repr(address))
    return REAL_CONNECT(self, address)


def setUpModule():
    patcher = mock.patch.object(socket.socket, "connect", local_only)
    patcher.start()
    unittest.addModuleCleanup(patcher.stop)


def identity(folder, name, days=90):
    key, cert = Path(folder) / (name + ".key"), Path(folder) / (name + ".crt")
    subprocess.run(["/usr/bin/openssl", "req", "-new", "-x509", "-nodes", "-newkey", "rsa:2048",
                    "-days", str(days), "-subj", "/CN=synthetic-" + name,
                    "-keyout", str(key), "-out", str(cert)], check=True,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=30)
    return cert.read_bytes(), key.read_bytes()


class Clock:
    """Real time plus an offset that only sleep() moves."""

    def __init__(self):
        self.offset = 0
        self.slept = []

    def time(self):
        return REAL_TIME() + self.offset

    def sleep(self, seconds):
        self.slept.append(seconds)
        self.offset += seconds


class FakeGitHub:
    """Issue #506, the repository switch and the Actions relay."""

    def __init__(self, folder, recipient, signer):
        self.recipient, self.signer = recipient, signer
        self.ledger = executor.Ledger(folder)
        self.comments = []
        self.posts = 0
        self.requests = []       # (method, path)
        self.user = OWNER
        self.issue_state = "open"
        self.switch = "true"     # None: variable not readable
        self.relay_on = True     # False: the Actions run never answers
        self.scheduler_after = 0  # queries to leave unserved; None: never runs
        self.post_mode = "ok"    # ok | lost_answer | lost_request | HTTP status
        self.failing_reads = 0
        self.redirect_to = None
        self.rewrite = None      # change the relay's answer
        outer = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def answer(self, status, value, headers=()):
                raw = json.dumps(value).encode("utf-8")
                self.send_response(status)
                for name, content in headers:
                    self.send_header(name, content)
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_GET(self):
                outer.get(self)

            def do_POST(self):
                outer.post(self, json.loads(self.rfile.read(int(self.headers["Content-Length"]))))

        self.http = http.server.HTTPServer(("127.0.0.1", 0), Handler)
        self.base = "http://127.0.0.1:%d" % self.http.server_port
        threading.Thread(target=self.http.serve_forever, daemon=True).start()

    def close(self):
        self.http.shutdown()
        self.http.server_close()

    # GitHub API
    def get(self, h):
        url = urlsplit(h.path)
        self.requests.append(("GET", url.path))
        if h.headers.get("Authorization") != "Bearer " + TOKEN:
            return h.answer(401, {})
        if self.redirect_to:
            return h.answer(302, {}, [("Location", self.redirect_to)])
        if url.path == "/user":
            return h.answer(200, self.user)
        if url.path == REPO + "/issues/506":
            return h.answer(200, {"number": 506, "state": self.issue_state, "locked": False})
        if url.path == REPO + "/actions/variables/PRP_REX_V11_ENABLED":
            if self.switch is None:
                return h.answer(403, {})
            return h.answer(200, {"name": "PRP_REX_V11_ENABLED", "value": self.switch})
        if url.path == REPO + "/actions/workflows/remote-executor-v11.yml/runs":
            return h.answer(200, {"workflow_runs": [
                {"id": 77, "status": "completed", "conclusion": "cancelled",
                 "created_at": client.iso(time.time())}]})
        if url.path == REPO + "/issues/506/comments":
            if self.failing_reads:
                self.failing_reads -= 1
                return h.answer(502, {})
            query = parse_qs(url.query)
            size, page = int(query["per_page"][0]), int(query["page"][0])
            found = [c for c in self.comments if c["updated_at"] >= query["since"][0]]
            return h.answer(200, found[(page - 1) * size:page * size])
        return h.answer(404, {})

    def post(self, h, payload):
        self.requests.append(("POST", h.path))
        self.posts += 1
        if type(self.post_mode) is int:
            return h.answer(self.post_mode, {})
        if self.post_mode == "lost_request":
            h.close_connection = True
            return None
        comment = self.add(OWNER, payload["body"])
        self.relay(comment)
        if self.post_mode == "lost_answer":
            self.post_mode = "ok"
            h.close_connection = True
            return None
        return h.answer(201, comment)

    def add(self, user, body):
        now = client.iso(time.time())
        number = 1000 + len(self.comments)
        base = "https://" + bridge.API_HOST + bridge.API_PREFIX
        comment = {"id": number, "url": base + "/issues/comments/" + str(number),
                   "issue_url": base + "/issues/506", "user": user, "body": body,
                   "author_association": "OWNER" if user is OWNER else "NONE",
                   "created_at": now, "updated_at": now}
        self.comments.append(comment)
        return comment

    # Actions runner and server, both the project's own code
    def relay(self, comment):
        if not self.relay_on or not comment["body"].startswith("/prp-remote-v11-approve "):
            return
        event = {"action": "created", "repository": {"full_name": protocol.REPOSITORY},
                 "sender": OWNER, "issue": {"number": 506, "state": "open"}, "comment": comment}
        base = "https://" + bridge.API_HOST + bridge.API_PREFIX
        item = {"url": base + "/issues/506", "number": 506, "state": "open"}
        to_server, from_runner = os.pipe()
        to_runner, from_server = os.pipe()
        files = [os.fdopen(fd, mode, buffering=0) for fd, mode in
                 ((to_server, "rb"), (from_runner, "wb"), (to_runner, "rb"), (from_server, "wb"))]
        server_in, runner_out, runner_in, server_out = files

        def server():
            with contextlib.suppress(protocol.InvalidJob, OSError), server_out:
                bridge.relay_receiver(
                    server_in, server_out, issue=506, ledger=self.ledger,
                    recipient_cert=self.recipient[0], recipient_key=self.recipient[1],
                    signer_cert=self.signer[0], signer_key=self.signer[1],
                    approval_lookup=lambda *_: (item, comment))

        thread = threading.Thread(target=server)
        thread.start()
        try:
            with tempfile.TemporaryDirectory() as scratch:
                answer = bridge.relay_sender(
                    event, protocol.REPOSITORY, "refs/heads/main", 506, runner_in, runner_out,
                    close_input=runner_out.close, provider=None,
                    approved_producers=frozenset(), scratch=scratch)
        except (protocol.InvalidJob, OSError):
            return  # a red run publishes nothing
        finally:
            runner_out.close()
            thread.join(30)
            for stream in files:
                stream.close()
        self.add(BOT, self.rewrite(answer) if self.rewrite else answer)
        self.schedule()

    def schedule(self):
        if self.scheduler_after is None:
            return
        if self.scheduler_after:
            self.scheduler_after -= 1
            return
        selected = executor.next_verified(self.ledger)
        if selected is None:
            return
        patches = [mock.patch.object(executor, "sandbox_preflight", lambda: None)]
        if ROOTFS:
            patches.append(mock.patch.object(executor, "SANDBOX_ROOT", Path(ROOTFS)))
        else:
            patches.append(mock.patch.object(executor, "sandbox_argv", self.local_argv))
        with contextlib.ExitStack() as stack:
            for patch in patches:
                stack.enter_context(patch)
            executor.run_sandbox(self.ledger, *selected)

    @staticmethod
    def local_argv(manifest, folder):
        entry = str(Path(folder) / manifest["entrypoint"])
        run = (["/bin/bash", "--noprofile", "--norc", "--"]
               if manifest["operation"] == "sandbox.bash" else ["/usr/bin/python3", "-I", "-B"])
        return [*run, entry, *manifest["args"]]

    def sent(self, action=None):
        out = []
        for comment in self.comments:
            if comment["user"] is OWNER and comment["body"].startswith("/prp-remote-v11-approve "):
                text = comment["body"].split(" ")[3]
                raw = base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))
                req = json.loads(protocol.cms_open(raw, *self.recipient))
                if action in (None, req["action"]):
                    out.append(req)
        return out


class ClientCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.keys = Path(folder.name)
        cls.recipient, cls.signer, cls.stranger = (
            identity(cls.keys, name) for name in ("recipient", "signer", "stranger"))

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.certs = self.root / "certs"
        self.certs.mkdir()
        (self.certs / "recipient.crt").write_bytes(self.recipient[0])
        (self.certs / "signer.crt").write_bytes(self.signer[0])
        self.state = self.root / "jobs"
        self.clock = Clock()
        patcher = mock.patch("time.time", self.clock.time)
        patcher.start()
        self.addCleanup(patcher.stop)
        ledger = self.root / "ledger"
        ledger.mkdir(mode=0o700)
        self.hub = FakeGitHub(ledger, self.recipient, self.signer)
        self.addCleanup(self.hub.close)

    def script(self, text, name="job.sh"):
        path = self.root / name
        path.write_text(text)
        return path

    def call(self, *argv, online=True, sleep=None, stdin="", tty=False):
        """Returns (exit code, stdout, stderr)."""
        testing = {"sleep": sleep or self.clock.sleep}
        if online:
            testing["github"] = client.GitHub(TOKEN, self.hub.base, proxies={})
        out, err = io.StringIO(), io.StringIO()
        source = io.StringIO(stdin)
        source.isatty = lambda: tty
        with mock.patch("sys.stdin", source), contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(err):
            code = client.main(["--certs", str(self.certs), "--state", str(self.state),
                                *map(str, argv)], **testing)
        self.assertNotIn(TOKEN, out.getvalue() + err.getvalue())
        return code, out.getvalue(), err.getvalue()

    def digest(self, *argv):
        code, out, _ = self.call("plan", *argv, online=False)
        self.assertEqual(code, client.OK)
        return re.search(r"批准码：([0-9a-f]{64})", out).group(1)

    def run_job(self, *argv, **options):
        return self.call("run", "--approve", self.digest(*argv), *argv, **options)

    def only_job(self):
        names = [p.name for p in self.state.iterdir() if p.is_dir()]
        self.assertEqual(len(names), 1)
        return names[0]


class RoundTrip(ClientCase):
    def test_bash_with_arguments(self):
        script = self.script('echo "hello $1"\necho "warn" >&2\n')
        code, out, err = self.run_job(script, "--", "--world now")
        self.assertEqual((code, out), (client.OK, "hello --world now\n"), err)
        self.assertIn("warn", err)
        self.assertEqual([r["action"] for r in self.hub.sent()], ["submit", "result"])

    def test_python_with_second_file(self):
        script = self.script("import pathlib, sys\n"
                             "print(pathlib.Path(__file__).with_name('data.txt').read_text(), sys.argv[1])\n",
                             "job.py")
        data = self.script("forty-two", "data.txt")
        code, out, err = self.run_job("--file", data, script, "x")
        self.assertEqual((code, out), (client.OK, "forty-two x\n"), err)

    def test_without_guard_uses_native_operation(self):
        code, out, err = self.run_job("--no-guard", self.script("print('native')\n", "job.py"))
        self.assertEqual((code, out), (client.OK, "native\n"), err)
        self.assertEqual(self.hub.sent("submit")[0]["job"]["manifest"]["operation"], "sandbox.python")

    def test_json_output(self):
        script = self.script("echo '中文'\n")
        code, out, _ = self.call("run", "--json", "--approve", self.digest(script), script)
        value = json.loads(out)
        self.assertEqual((code, value["state"], value["exitCode"], value["output"]["stdout"]),
                         (client.OK, "SUCCEEDED", 0, "中文\n"))

    def test_remote_failure_keeps_exit_code(self):
        code, _, err = self.run_job(self.script("echo bad >&2; exit 3\n"))
        self.assertEqual(code, client.REMOTE_FAILED)
        self.assertIn("退出码 3", err)
        self.assertIn("bad", err)

    def test_long_output_is_reported_as_truncated(self):
        code, out, err = self.run_job(self.script("printf 'x%.0s' {1..5000}\n"))
        self.assertEqual((code, len(out)), (client.OK, 1000))
        self.assertIn("截断", err)

    def test_output_cannot_drive_the_terminal(self):
        _, out, _ = self.run_job(self.script(r"printf 'a\033[31mb\r\xe2\x80\xaec\n'" + "\n"))
        self.assertEqual(out, "a\ufffd[31mb\ufffd\ufffdc\n")

    def test_public_issue_never_shows_plaintext(self):
        self.run_job(self.script("echo SECRET_MARKER_$((40+2))\n"))
        everything = "\n".join(c["body"] for c in self.hub.comments)
        decoded = b"".join(base64.urlsafe_b64decode(w + "=" * (-len(w) % 4))
                           for c in self.hub.comments for w in c["body"].split(" ")[-1:])
        for text in ("SECRET_MARKER", "job.sh", "echo"):
            self.assertNotIn(text, everything)
            self.assertNotIn(text.encode(), decoded)

    def test_comment_matches_an_independent_openssl_decryption(self):
        """Does not rely on any project code to read what the client wrote."""
        script = self.script("echo ok\n")
        _, body, _ = self.call("prepare", "--approve", self.digest(script), script, online=False)
        prefix, job_id, digest, cipher = body.strip().split(" ")
        raw = base64.urlsafe_b64decode(cipher + "=" * (-len(cipher) % 4))
        plain = subprocess.run(
            ["/usr/bin/openssl", "cms", "-decrypt", "-binary", "-inform", "DER",
             "-recip", str(self.keys / "recipient.crt"), "-inkey", str(self.keys / "recipient.key")],
            input=raw, stdout=subprocess.PIPE, check=True).stdout
        self.assertEqual(prefix, "/prp-remote-v11-approve")
        self.assertEqual(hashlib.sha256(plain).hexdigest(), digest)
        req = json.loads(plain)
        self.assertEqual((req["jobId"], req["target"], req["expiresAt"] - req["issuedAt"]),
                         (job_id, "prp-staging", 300))
        sent = {f["path"]: base64.b64decode(f["source"]["data"]) for f in req["job"]["manifest"]["files"]}
        self.assertEqual(sent["job.sh"], b"echo ok\n")


class SlowScripts(ClientCase):
    def test_guard_keeps_the_queue_usable(self):
        code, _, err = self.run_job("--timeout", "1", self.script("sleep 30\n"))
        self.assertEqual(code, client.REMOTE_FAILED)
        self.assertIn("退出码 124", err)
        self.assertEqual(self.run_job(self.script("echo next\n", "next.sh"))[:2], (client.OK, "next\n"))

    def test_guard_also_stops_a_script_that_ignores_termination(self):
        code, _, err = self.run_job("--timeout", "1", self.script("trap '' TERM\nwhile :; do sleep 1; done\n"))
        self.assertEqual(code, client.REMOTE_FAILED)
        self.assertRegex(err, "退出码 (137|-9)\n")  # depends on the timeout(1) build; bwrap adds 128
        self.assertIn("提前终止", err)

    def test_without_guard_a_timeout_blocks_later_jobs(self):
        """The reason the guard is on by default."""
        code, _, err = self.run_job("--no-guard", "--timeout", "1", self.script("sleep 30\n"))
        self.assertEqual(code, client.BLOCKED)
        self.assertIn("不要重新提交", err)
        self.assertEqual(self.run_job(self.script("echo next\n", "next.sh"))[0], client.PENDING)


class Approval(ClientCase):
    def refused(self, result, text):
        self.assertEqual(result[0], client.REFUSED, result)
        self.assertIn(text, result[2])
        self.assertEqual((self.hub.posts, self.hub.comments), (0, []))

    def test_no_approval_shows_content_and_sends_nothing(self):
        result = self.call("run", self.script("echo visible\n"))
        self.refused(result, "--approve")
        self.assertIn("echo visible", result[2])

    def test_changed_script_needs_new_approval(self):
        script = self.script("echo one\n")
        digest = self.digest(script)
        script.write_text("echo two\n")
        self.refused(self.call("run", "--approve", digest, script), "批准码不匹配")

    def test_changed_arguments_or_limit_need_new_approval(self):
        script = self.script("echo one\n")
        digest = self.digest(script)
        self.refused(self.call("run", "--approve", digest, script, "extra"), "批准码不匹配")
        self.refused(self.call("run", "--approve", digest, "--timeout", "31", script), "批准码不匹配")

    def test_typed_confirmation(self):
        script = self.script("echo typed\n")
        digest = self.digest(script)
        self.refused(self.call("run", script, tty=True, stdin="y\n"), "批准码不匹配")
        code, out, _ = self.call("run", script, tty=True, stdin=digest[:12] + "\n")
        self.assertEqual((code, out), (client.OK, "typed\n"))

    def test_hidden_direction_marks_are_visible_in_the_preview(self):
        _, out, _ = self.call("plan", self.script("echo a\u202eb\n"), online=False)
        self.assertIn("echo a\ufffdb", out)


class BeforeSending(ClientCase):
    def refused(self, text):
        code, _, err = self.run_job(self.script("echo no\n"))
        self.assertEqual(code, client.REFUSED)
        self.assertIn(text, err)
        self.assertEqual(self.hub.posts, 0)
        self.assertEqual([p for p in self.state.iterdir() if p.is_dir()], [])

    def test_closed_channel(self):
        self.hub.switch = "false"
        self.refused("通道是关闭的")

    def test_wrong_account(self):
        self.hub.user = {"login": "someone", "id": 1, "type": "User"}
        self.refused("令牌不属于")

    def test_closed_issue(self):
        self.hub.issue_state = "closed"
        self.refused("已关闭")

    def test_redirect_is_not_followed(self):
        other = FakeGitHub.__new__(FakeGitHub)
        seen = []

        class Trap(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                seen.append(self.headers.get("Authorization"))

            def log_message(self, *_):
                pass
        other.http = http.server.HTTPServer(("127.0.0.1", 0), Trap)
        threading.Thread(target=other.http.serve_forever, daemon=True).start()
        self.addCleanup(other.close)
        self.hub.redirect_to = "http://127.0.0.1:%d/" % other.http.server_port
        self.refused("GitHub 检查失败")
        self.assertEqual(seen, [])

    def test_unreadable_switch_only_warns(self):
        self.hub.switch = None
        code, out, err = self.run_job(self.script("echo yes\n"))
        self.assertEqual((code, out), (client.OK, "yes\n"))
        self.assertIn("读不到仓库开关", err)

    def test_missing_token(self):
        with mock.patch.dict(os.environ, {"GH_TOKEN": TOKEN}):
            os.environ.pop(client.TOKEN_ENV, None)
            code, _, err = self.run_job(self.script("echo no\n"), online=False)
        self.assertEqual(code, client.REFUSED)
        self.assertIn(client.TOKEN_ENV, err)

    def test_invalid_input(self):
        cases = [(self.script("x" * 8200), "超过上限"),
                 (self.script("echo\r\n", "dos.sh"), "CRLF"),
                 (self.script("x", "job.txt"), ".sh 或 .py"),
                 (self.script("x", "bad name.sh"), "文件名"),
                 (self.root / "missing.sh", "读不到文件")]
        for path, text in cases:
            with self.subTest(text):
                code, _, err = self.call("plan", path, online=False)
                self.assertEqual(code, client.REFUSED)
                self.assertIn(text, err)
        for limit in ("0", "116"):
            self.assertEqual(self.call("plan", "--timeout", limit, self.script("x"), online=False)[0],
                             client.REFUSED)


class NeverTwice(ClientCase):
    """Whatever breaks, one approval leads to at most one submission."""

    def test_lost_answer_finds_the_comment(self):
        self.hub.post_mode = "lost_answer"
        code, out, _ = self.run_job(self.script("echo once\n"))
        self.assertEqual((code, out), (client.OK, "once\n"))
        self.assertEqual(len(self.hub.sent("submit")), 1)

    def test_lost_request_is_not_repeated(self):
        self.hub.post_mode = "lost_request"
        script = self.script("echo once\n")
        code, _, err = self.run_job(script)
        self.assertEqual((code, self.hub.posts), (client.UNCERTAIN, 1))
        self.assertIn("不要重新提交", err)
        self.hub.post_mode = "ok"
        code, _, err = self.run_job(script)
        self.assertEqual((code, self.hub.posts), (client.UNCERTAIN, 1))
        self.assertIn("fetch " + self.only_job(), err)

    def test_definite_rejection_allows_a_new_attempt(self):
        self.hub.post_mode = 403
        script = self.script("echo again\n")
        self.assertEqual(self.run_job(script)[0], client.REFUSED)
        code, _, err = self.call("fetch", self.only_job())
        self.assertEqual(code, client.REFUSED)
        self.assertIn("可以重新提交", err)
        self.hub.post_mode = "ok"
        self.assertEqual(self.run_job(script)[:2], (client.OK, "again\n"))

    def test_silent_run_ends_as_uncertain(self):
        self.hub.relay_on = False
        code, _, err = self.run_job(self.script("echo once\n"))
        self.assertEqual((code, self.hub.posts), (client.UNCERTAIN, 1))
        self.assertIn("cancelled", err)
        self.assertLess(self.clock.offset, 400)

    def test_interrupted_client_resumes_without_resubmitting(self):
        def interrupt(_):
            raise KeyboardInterrupt
        with self.assertRaises(KeyboardInterrupt):
            self.run_job(self.script("echo resumed\n"), sleep=interrupt)
        code, out, _ = self.call("fetch", self.only_job())
        self.assertEqual((code, out), (client.OK, "resumed\n"))
        self.assertEqual(len(self.hub.sent("submit")), 1)

    def test_finished_job_is_shown_again_without_network(self):
        self.run_job(self.script("echo done\n"))
        before = len(self.hub.requests)
        code, out, _ = self.call("fetch", self.only_job())
        self.assertEqual((code, out, len(self.hub.requests)), (client.OK, "done\n", before))

    def test_temporary_read_errors_are_tolerated(self):
        self.hub.failing_reads = 3
        self.assertEqual(self.run_job(self.script("echo ok\n"))[:2], (client.OK, "ok\n"))

    def test_second_client_is_kept_out(self):
        import fcntl
        script = self.script("echo no\n")
        digest = self.digest(script)
        client.state_folder(self.state)
        with (self.state / ".lock").open("w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            code, _, err = self.call("run", "--approve", digest, script)
        self.assertEqual((code, self.hub.posts), (client.REFUSED, 0))
        self.assertIn("另一个客户端", err)


class Scheduling(ClientCase):
    def test_late_scheduler(self):
        self.hub.scheduler_after = 1
        self.assertEqual(self.run_job(self.script("echo late\n"))[:2], (client.OK, "late\n"))
        self.assertEqual(len(self.hub.sent("result")), 2)

    def test_stopped_scheduler_is_diagnosed_with_few_queries(self):
        self.hub.scheduler_after = None
        code, _, err = self.run_job(self.script("echo never\n"))
        self.assertEqual(code, client.PENDING)
        self.assertIn("检查调度器", err)
        self.assertEqual(len(self.hub.sent("result")), client.MAX_QUERIES)
        self.clock.sleep(400)  # the job itself expires and can no longer start
        code, _, err = self.call("fetch", self.only_job())
        self.assertEqual(code, client.REMOTE_FAILED)
        self.assertIn("调度器没有启用", err)

    def test_client_clock_ahead_of_github(self):
        fast = SimpleNamespace(time=lambda: self.clock.time() + 120, sleep=None)
        with mock.patch.object(client, "time", fast):
            code, out, err = self.run_job(self.script("echo skew\n"))
        self.assertEqual((code, out), (client.OK, "skew\n"), err)


class Forgery(ClientCase):
    def reseal(self, text, signer, change=None):
        """An attacker who can publish comments and knows the reply certificate."""
        req = self.hub.sent()[-1]
        receipt = {k: req[k] for k in ("version", "target", "action", "requestId",
                                       "jobId", "manifestSha256", "nonce")}
        receipt.update(issuedAt=int(time.time()), state="VERIFIED", result=None, **(change or {}))
        signed = protocol.cms_sign(protocol.canonical(receipt), *signer)
        cipher = protocol.cms_seal(signed, req["replyCertificate"].encode("ascii"))
        return " ".join((text.split(" ")[0], req["requestId"],
                         base64.urlsafe_b64encode(cipher).decode("ascii").rstrip("=")))

    def untrusted(self, rewrite):
        self.hub.rewrite = rewrite
        code, out, err = self.run_job(self.script("echo real\n"))
        self.assertEqual((code, out), (client.UNCERTAIN, ""))
        self.assertIn("不要相信", err)

    def test_wrong_signer(self):
        self.untrusted(lambda text: self.reseal(text, self.stranger))

    def test_signer_certificate_of_the_recipient(self):
        self.untrusted(lambda text: self.reseal(text, self.recipient))

    def test_correct_signature_for_another_request(self):
        self.untrusted(lambda text: self.reseal(text, self.signer, {"nonce": "0" * 32}))

    def test_damaged_ciphertext(self):
        self.untrusted(lambda text: text[:-20] + ("A" * 20 if not text.endswith("A" * 20) else "B" * 20))

    def test_control_resealing_with_the_real_signer_is_accepted(self):
        """Shows that the cases above fail for the intended reason."""
        self.hub.rewrite = lambda text: (self.reseal(text, self.signer)
                                         if self.hub.sent()[-1]["action"] == "submit" else text)
        self.assertEqual(self.run_job(self.script("echo real\n"))[:2], (client.OK, "real\n"))

    def test_other_accounts_are_ignored(self):
        def add_noise(text):
            self.hub.add({"login": "github-actions[bot]", "id": 5, "type": "User"},
                         text[:60] + "AAAAAAAAAAAA")
            return text
        self.hub.rewrite = add_noise
        self.assertEqual(self.run_job(self.script("echo real\n"))[:2], (client.OK, "real\n"))


class OtherTransport(ClientCase):
    """prepare / query / open: another tool publishes and copies the comments."""

    def publish(self, body):
        self.hub.relay(self.hub.add(OWNER, body.rstrip("\n")))
        return self.hub.comments[-1]

    def test_full_exchange_without_token(self):
        script = self.script("echo offline\n")
        code, body, _ = self.call("prepare", "--approve", self.digest(script), script, online=False)
        self.assertEqual(code, client.OK)
        job = self.only_job()
        code, _, err = self.call("open", job, "-", online=False, stdin=self.publish(body)["body"])
        self.assertEqual(code, client.PENDING)
        self.assertIn(job, err)
        _, body, _ = self.call("query", job, online=False)
        reply = self.root / "reply.txt"
        reply.write_text(self.publish(body)["body"] + "\n")
        self.assertEqual(self.call("open", job, reply, online=False)[:2], (client.OK, "offline\n"))
        self.assertEqual(self.call("open", job, reply, online=False)[0], client.REFUSED)

    def test_reply_read_much_later(self):
        script = self.script("echo later\n")
        _, body, _ = self.call("prepare", "--approve", self.digest(script), script, online=False)
        comment = self.publish(body)
        self.clock.sleep(7200)
        code, _, err = self.call("open", self.only_job(), "-", online=False, stdin=comment["body"])
        self.assertEqual(code, client.UNCERTAIN)
        self.assertIn("--commented-at", err)
        code, _, _ = self.call("open", self.only_job(), "-", "--commented-at", comment["created_at"],
                               online=False, stdin=comment["body"])
        self.assertEqual(code, client.PENDING)

    def test_reply_of_another_job(self):
        bodies = []
        for name in ("a.sh", "b.sh"):
            script = self.script("echo %s\n" % name, name)
            _, body, _ = self.call("prepare", "--approve", self.digest(script), script, online=False)
            bodies.append(body)
        second = bodies[1].split(" ")[1]
        code, _, err = self.call("open", second, "-", online=False, stdin=self.publish(bodies[0])["body"])
        self.assertEqual(code, client.REFUSED)
        self.assertIn("不属于该任务", err)


class LocalFiles(ClientCase):
    def test_records_are_private_and_hold_no_token_or_used_key(self):
        self.run_job(self.script("echo ok\n"))
        folder = self.state / self.only_job()
        self.assertEqual(stat.S_IMODE(folder.stat().st_mode), 0o700)
        for path in folder.iterdir():
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600, path.name)
            self.assertNotIn(TOKEN.encode(), path.read_bytes())
            self.assertNotIn(b"PRIVATE KEY", path.read_bytes())

    def test_shared_folder_is_refused(self):
        self.state.mkdir(mode=0o755)
        self.state.chmod(0o755)
        code, _, err = self.run_job(self.script("echo no\n"))
        self.assertEqual((code, self.hub.posts), (client.REFUSED, 0))
        self.assertIn("chmod 700", err)

    def test_job_id_cannot_leave_the_folder(self):
        self.assertEqual(self.call("fetch", "../certs")[0], client.REFUSED)

    def test_certificates(self):
        code, out, _ = self.call("certs", online=False)
        expected = subprocess.run(["/usr/bin/openssl", "x509", "-noout", "-fingerprint", "-sha256",
                                   "-in", str(self.keys / "signer.crt")], stdout=subprocess.PIPE,
                                  check=True).stdout.decode().strip().split("=")[1]
        self.assertEqual((code, json.loads(out)["signer"]["sha256"]), (client.OK, expected))

    def test_certificate_problems(self):
        good = (self.certs / "signer.crt").read_bytes()
        cases = {"同一把": (self.recipient[0], "两把不同的密钥"),
                 "私钥": (self.signer[1], "不是单张 PEM"),
                 "两张": (good + good, "不是单张 PEM")}
        for name, (raw, text) in cases.items():
            with self.subTest(name):
                (self.certs / "signer.crt").write_bytes(raw)
                code, _, err = self.call("certs", online=False)
                self.assertEqual(code, client.REFUSED)
                self.assertIn(text, err)
        (self.certs / "signer.crt").unlink()
        self.assertIn("缺少公钥证书", self.call("certs", online=False)[2])

    def test_certificate_expiry(self):
        self.clock.sleep(70 * 86400)
        self.assertIn("天到期", self.call("certs", online=False)[2])
        self.clock.sleep(30 * 86400)
        code, _, err = self.call("certs", online=False)
        self.assertEqual(code, client.REFUSED)
        self.assertIn("不在有效期内", err)


if __name__ == "__main__":
    unittest.main()
