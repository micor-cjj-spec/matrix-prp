#!/usr/bin/env python3
"""Client side of the V1.1 sandbox channel (issue #506).

Builds, encrypts, submits and reads back ONE approved sandbox job. It reuses
protocol.py so both ends share the same validation. It opens no gate, changes
no repository variable and never resends a request.

Linux or WSL only: protocol.py calls /usr/bin/openssl (3.x).
"""
import argparse
import base64
import binascii
from datetime import datetime, timezone
import email.utils
import fcntl
import hashlib
import hmac
import http.client
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parent))
from protocol import (InvalidJob, MAX_INLINE, OPENSSL, PART, REPOSITORY, TARGET,
                      canonical, certificate_bytes, manifest_sha256, open_receipt,
                      parse, require, seal_request, uuid4_text, validate_request)

API = "https://api.github.com"
ISSUE = 506
OWNER = "micor-cjj-spec"
OWNER_ID = 123868412
BOT_ID = 41898282  # github-actions[bot]
WORKFLOW = "remote-executor-v11.yml"
SWITCH = "PRP_REX_V11_ENABLED"
TOKEN_ENV = "PRP_REX_TOKEN"
TTL = 300  # protocol maximum
RESULT = re.compile(r"/prp-remote-result-v11 ([0-9a-f-]{36}) ([A-Za-z0-9_-]{8,60000})\n?")
GUARD = "_prp_guard.sh"
GUARD_MARGIN = 5
MAX_LIMIT = 120 - GUARD_MARGIN
TERMINAL = frozenset({"SUCCEEDED", "FAILED", "TIMED_OUT", "CANCELLED", "REJECTED",
                      "RECONCILE_REQUIRED"})
MAX_QUERIES = 3  # the server keeps every request forever, 1024 at most
MAX_BODY = 16 * 1024 * 1024

# Exit codes, stable for callers.
OK, REMOTE_FAILED, REFUSED, UNCERTAIN, PENDING, BLOCKED = range(6)


class Refused(Exception):
    """Nothing was sent, or GitHub definitely rejected it."""


class Uncertain(Exception):
    """The request may have run. Never resend it."""


class ApiError(Exception):
    def __init__(self, status):
        super().__init__("GitHub API status " + str(status))
        self.status = status  # None: no usable response

    @property
    def transient(self):
        return self.status is None or self.status == 429 or self.status >= 500


def say(text=""):
    print(text, file=sys.stderr, flush=True)


def iso(seconds):
    return datetime.fromtimestamp(seconds, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def from_iso(value):
    try:
        return int(datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ")
                   .replace(tzinfo=timezone.utc).timestamp())
    except (TypeError, ValueError):
        raise Refused("时间格式应为 2027-01-01T08:00:00Z") from None


def printable(text):
    """Remote output is untrusted: keep it from driving the terminal."""
    return "".join(c if c in "\n\t" or c.isprintable() else "\ufffd" for c in text)


# --- certificates -----------------------------------------------------------

def _openssl(args, data=None):
    try:
        p = subprocess.run([OPENSSL, *args], input=data, stdout=subprocess.PIPE,
                           stderr=subprocess.DEVNULL, timeout=30, cwd="/",
                           env={"PATH": "/usr/bin:/bin", "LANG": "C"}, check=False)
    except (OSError, subprocess.TimeoutExpired):
        raise Refused("无法运行 " + OPENSSL) from None
    if p.returncode != 0:
        raise Refused("OpenSSL 处理失败")
    return p.stdout


class Certificates:
    """The two PUBLIC server certificates, supplied out of band by the owner."""

    def __init__(self, folder, now):
        self.warnings = []
        self.info = {}
        keys = {}
        for name in ("recipient", "signer"):
            path = Path(folder) / (name + ".crt")
            try:
                raw = path.read_bytes()
            except OSError:
                raise Refused("缺少公钥证书：" + str(path)) from None
            try:
                certificate_bytes(raw)
            except InvalidJob:
                raise Refused("不是单张 PEM 公钥证书：" + str(path)) from None
            setattr(self, name, raw)
            keys[name] = _openssl(["x509", "-pubkey", "-noout"], raw)
            lines = _openssl(["x509", "-noout", "-dates", "-fingerprint", "-sha256"],
                             raw).decode("ascii").splitlines()
            fields = dict(line.split("=", 1) for line in lines)
            start, end = (int(email.utils.parsedate_to_datetime(
                self._rfc(fields[k])).timestamp()) for k in ("notBefore", "notAfter"))
            if not start <= now < end:
                raise Refused(name + ".crt 不在有效期内（到期 " + iso(end) + "）")
            days = (end - now) // 86400
            if days < 30:
                self.warnings.append(name + ".crt 还有 " + str(days) + " 天到期")
            self.info[name] = {"sha256": lines[-1].split("=", 1)[1], "notAfter": iso(end)}
        if keys["recipient"] == keys["signer"]:
            raise Refused("加密证书和签名证书必须是两把不同的密钥")

    @staticmethod
    def _rfc(value):  # "Feb 25 08:00:00 2027 GMT" -> RFC 2822
        month, day, clock, year, _ = value.split()
        return " ".join((day, month, year, clock, "+0000"))


def reply_identity():
    """One-time key that can read one reply."""
    with tempfile.TemporaryDirectory() as folder:
        key, cert = Path(folder) / "reply.key", Path(folder) / "reply.crt"
        _openssl(["req", "-new", "-x509", "-nodes", "-newkey", "rsa:3072", "-days", "2",
                  "-subj", "/CN=prp-rex-reply", "-keyout", str(key), "-out", str(cert)])
        return key.read_bytes(), cert.read_bytes()


# --- building a job ---------------------------------------------------------

def _file(path, raw):
    return {"path": path, "size": len(raw), "sha256": hashlib.sha256(raw).hexdigest(),
            "source": {"kind": "inline", "data": base64.b64encode(raw).decode("ascii")}}


def build_manifest(script, extra=(), args=(), limit=30, guard=True):
    """Deterministic for the same input, so its digest can be approved beforehand."""
    script = Path(script)
    kind = {".sh": "sandbox.bash", ".py": "sandbox.python"}.get(script.suffix)
    if kind is None:
        raise Refused("脚本必须是 .sh 或 .py")
    if type(limit) is not int or not 1 <= limit <= MAX_LIMIT:
        raise Refused("--timeout 应为 1 到 " + str(MAX_LIMIT) + " 秒")
    files = {}
    for path in (script, *map(Path, extra)):
        if PART.fullmatch(path.name) is None or path.name == GUARD:
            raise Refused("文件名只能用英文字母、数字和 _ . -：" + path.name)
        if path.name.lower() in (name.lower() for name in files):
            raise Refused("文件重名：" + path.name)
        try:
            files[path.name] = path.read_bytes()
        except OSError:
            raise Refused("读不到文件：" + str(path)) from None
    entry = script.name
    if b"\r\n" in files[entry]:
        raise Refused("脚本是 Windows 换行（CRLF），请先转成 LF")
    if guard:
        # A sandbox timeout leaves RECONCILE_REQUIRED, which blocks every later
        # job until someone reconciles it. Stop the script first, so that a slow
        # script is only an ordinary failure.
        run = ("/bin/bash --noprofile --norc --" if kind == "sandbox.bash"
               else "/usr/bin/python3 -I -B")
        files[GUARD] = ('exec /usr/bin/timeout -k 2 %d %s "${0%%/*}/%s" "$@"\n'
                        % (limit, run, entry)).encode("ascii")
        entry, kind = GUARD, "sandbox.bash"
    total = sum(map(len, files.values()))
    if total > MAX_INLINE:
        raise Refused("文件合计 %d 字节，超过上限 %d" % (total, MAX_INLINE))
    manifest = {"target": TARGET, "operation": kind,
                "files": [_file(name, raw) for name, raw in files.items()],
                "entrypoint": entry, "args": list(args),
                "timeoutSeconds": limit + GUARD_MARGIN}
    try:
        manifest_sha256(manifest)
    except InvalidJob as exc:
        raise Refused("任务不符合协议：" + str(exc)) from None
    return manifest


def describe(manifest):
    out = ["目标：" + manifest["target"] + "（隔离沙箱：不能联网，看不到宿主机文件）",
           "入口：" + manifest["entrypoint"] + "    沙箱时限：" + str(manifest["timeoutSeconds"]) + " 秒",
           "参数：" + (json.dumps(manifest["args"], ensure_ascii=False) if manifest["args"] else "无")]
    for item in manifest["files"]:
        raw = base64.b64decode(item["source"]["data"])
        out += ["", "--- %s（%d 字节，sha256 %s）" % (item["path"], item["size"], item["sha256"]),
                printable(raw.decode("utf-8", "replace")).rstrip("\n")]
    return "\n".join(out + ["", "批准码：" + manifest_sha256(manifest)])


def build_request(action, job_id, digest, now, reply_cert, manifest=None):
    nonce = uuid.uuid4().hex
    times = {"issuedAt": now, "expiresAt": now + TTL}
    job = None
    if action == "submit":
        job = {"version": 11, "jobId": job_id, "nonce": nonce, **times,
               "manifest": manifest, "manifestSha256": digest}
    return validate_request(
        {"version": 11, "target": TARGET, "action": action, "requestId": str(uuid.uuid4()),
         "jobId": job_id, "manifestSha256": digest, "nonce": nonce, **times,
         "replyCertificate": reply_cert.decode("ascii"), "job": job}, now)


def comment_text(req, recipient, now):
    cipher = base64.urlsafe_b64encode(seal_request(req, recipient, now)).decode("ascii").rstrip("=")
    return " ".join(("/prp-remote-v11-approve", req["jobId"],
                     hashlib.sha256(canonical(req)).hexdigest(), cipher))


def read_reply(body, req, key, signer, seen_at):
    """Decrypt, check the pinned signature and bind the reply to this request.

    seen_at is when the reply was published, not when it is read: the nonce
    already ties it to one request, so reading it late is harmless.
    """
    match = RESULT.fullmatch(body)
    require(match is not None and match.group(1) == req["requestId"], "not a reply to this request")
    text = match.group(2)
    try:
        cipher = base64.b64decode(text + "=" * (-len(text) % 4), altchars=b"-_", validate=True)
    except (ValueError, binascii.Error):
        raise InvalidJob("invalid reply encoding") from None
    return open_receipt(cipher, req, key, signer, seen_at)


# --- local records ----------------------------------------------------------

def _write(path, data):
    fd, temp = tempfile.mkstemp(dir=path.parent)  # mkstemp creates 0600
    try:
        with os.fdopen(fd, "wb") as out:
            out.write(data)
            out.flush()
            os.fsync(out.fileno())
        os.replace(temp, path)
    except BaseException:
        Path(temp).unlink(missing_ok=True)
        raise


class Job:
    """Private record, written before anything is sent, so a crash never
    turns into a second submission."""

    def __init__(self, folder):
        self.folder = Path(folder)
        try:
            self.data = json.loads((self.folder / "job.json").read_bytes())
        except (OSError, ValueError):
            raise Refused("找不到任务记录：" + self.folder.name) from None

    @classmethod
    def create(cls, state, manifest):
        job_id = str(uuid.uuid4())
        folder = state / job_id
        folder.mkdir(mode=0o700)
        _write(folder / "manifest.json", canonical(manifest))
        _write(folder / "job.json", canonical(
            {"jobId": job_id, "manifestSha256": manifest_sha256(manifest),
             "state": None, "result": None, "requests": []}))
        return cls(folder)

    @property
    def id(self):
        return self.data["jobId"]

    def save(self):
        _write(self.folder / "job.json", canonical(self.data))

    def _path(self, rid, suffix):
        return self.folder / (rid + suffix)

    def add(self, action, recipient, now):
        key, cert = reply_identity()
        manifest = (parse((self.folder / "manifest.json").read_bytes())
                    if action == "submit" else None)
        req = build_request(action, self.id, self.data["manifestSha256"], now, cert, manifest)
        body = comment_text(req, recipient, now)
        rid = req["requestId"]
        _write(self._path(rid, ".key"), key)
        _write(self._path(rid, ".request.json"), canonical(req))
        _write(self._path(rid, ".comment.txt"), body.encode("ascii"))
        entry = {"requestId": rid, "action": action, "status": "PREPARED", "issuedAt": now}
        self.data["requests"].append(entry)
        self.save()
        return entry

    def mark(self, entry, status):
        entry["status"] = status
        self.save()

    def body(self, entry):
        return self._path(entry["requestId"], ".comment.txt").read_text("ascii")

    def accept(self, entry, body, signer, seen_at):
        rid = entry["requestId"]
        req = json.loads(self._path(rid, ".request.json").read_bytes())
        receipt = read_reply(body, req, self._path(rid, ".key").read_bytes(), signer, seen_at)
        # A late reply to an early request must not hide a final state.
        if self.data["state"] not in TERMINAL or receipt["state"] in TERMINAL:
            self.data["state"] = receipt["state"]
        if receipt["result"] is not None:
            self.data["result"] = receipt["result"]
        self.mark(entry, "ANSWERED")
        self._path(rid, ".key").unlink()
        return receipt

    def open_entries(self):
        return [e for e in self.data["requests"] if e["status"] not in ("ANSWERED", "REJECTED")]

    @property
    def finished(self):
        """Terminal, and the output has been asked for."""
        return self.data["state"] in TERMINAL and (
            self.data["result"] is not None
            or any(e["action"] == "result" and e["status"] == "ANSWERED"
                   for e in self.data["requests"]))


def state_folder(path):
    path = Path(path)
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    info = path.stat()
    if info.st_uid != os.geteuid() or info.st_mode & 0o077:
        raise Refused("记录目录必须只有你自己能访问（chmod 700）：" + str(path))
    return path


def unresolved_twin(state, digest):
    """An earlier submission of the same content whose outcome is unknown."""
    for path in sorted(state.glob("*/job.json")):
        job = Job(path.parent)
        submits = [e for e in job.data["requests"] if e["action"] == "submit"]
        if (job.data["manifestSha256"] == digest and job.data["state"] not in TERMINAL
                and any(e["status"] != "REJECTED" for e in submits)):
            return job
    return None


# --- GitHub -----------------------------------------------------------------

class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *_):
        return None  # never forward the token to another host


class GitHub:
    def __init__(self, token, base=API, proxies=None):
        if not token or re.fullmatch(r"[A-Za-z0-9_.-]{16,4096}", token) is None:
            raise Refused("请用环境变量 " + TOKEN_ENV + " 提供仓库所有者的 GitHub 令牌")
        self._token = token
        self._base = base
        self._opener = urllib.request.build_opener(
            _NoRedirect(), urllib.request.ProxyHandler(proxies))
        self.skew = 0

    def now(self):
        """GitHub's clock. The server compares our timestamps with it."""
        return int(time.time() + self.skew)

    def _call(self, method, path, payload=None):
        request = urllib.request.Request(
            self._base + path, method=method,
            data=None if payload is None else json.dumps(payload).encode("utf-8"),
            headers={"Authorization": "Bearer " + self._token,
                     "Accept": "application/vnd.github+json",
                     "Content-Type": "application/json", "User-Agent": "prp-rex-client",
                     "X-GitHub-Api-Version": "2022-11-28", "Cache-Control": "no-cache"})
        try:
            with self._opener.open(request, timeout=20) as response:
                raw = response.read(MAX_BODY + 1)
                if len(raw) > MAX_BODY:
                    raise ApiError(None)
                date = response.headers.get("Date")
                if date:
                    self.skew = email.utils.parsedate_to_datetime(date).timestamp() - time.time()
                return json.loads(raw)
        except urllib.error.HTTPError as exc:
            exc.close()
            raise ApiError(exc.code) from None
        except (OSError, http.client.HTTPException, ValueError, TypeError):
            raise ApiError(None) from None

    def _repo(self, suffix):
        return "/repos/" + REPOSITORY + suffix

    def preflight(self):
        """Stop before publishing anything if the channel cannot answer."""
        try:
            user = self._call("GET", "/user")
            issue = self._call("GET", self._repo("/issues/" + str(ISSUE)))
        except ApiError as exc:
            raise Refused("GitHub 检查失败（" + str(exc.status or "网络不通") + "），没有发送任何内容") from None
        if user.get("id") != OWNER_ID or user.get("login") != OWNER:
            raise Refused("令牌不属于 " + OWNER + "，服务器只接受所有者的评论")
        if issue.get("state") != "open" or issue.get("locked"):
            raise Refused("Issue #" + str(ISSUE) + " 已关闭或锁定")
        try:
            switch = self._call("GET", self._repo("/actions/variables/" + SWITCH)).get("value")
        except ApiError as exc:
            say("提示：读不到仓库开关（%s），无法确认通道已打开。" % (exc.status or "网络"))
            return
        if switch != "true":
            raise Refused("通道是关闭的（" + SWITCH + "=" + str(switch) + "），没有发送任何内容")

    def post(self, body):
        return self._call("POST", self._repo("/issues/" + str(ISSUE) + "/comments"), {"body": body})

    def comments(self, since):
        found = []
        for page in range(1, 11):
            batch = self._call("GET", self._repo(
                "/issues/%d/comments?since=%s&per_page=100&page=%d" % (ISSUE, iso(since), page)))
            if type(batch) is not list:
                raise ApiError(None)
            found += batch
            if len(batch) < 100:
                break
        return found

    def recent_runs(self, since):
        data = self._call("GET", self._repo(
            "/actions/workflows/" + WORKFLOW + "/runs?event=issue_comment&per_page=10"))
        return [r for r in data.get("workflow_runs", []) if r.get("created_at", "") >= iso(since)]


class Session:
    """One request at a time: a second pending Actions run replaces the first."""

    def __init__(self, github, certs, sleep=time.sleep, poll=5):
        self.github, self.certs, self.sleep, self.poll = github, certs, sleep, poll

    def _tolerant(self, call, *args):
        try:
            return call(*args)
        except ApiError as exc:
            if exc.transient:
                return None
            raise Uncertain("读取评论被拒绝（%s）" % exc.status) from None

    def send(self, job, action):
        now = self.github.now()
        entry = job.add(action, self.certs.recipient, now)
        body = job.body(entry)
        job.mark(entry, "SENDING")
        try:
            self.github.post(body)
        except ApiError as exc:
            if not exc.transient:
                job.mark(entry, "REJECTED")
                raise Refused("GitHub 拒绝了这条评论（%s），没有发送" % exc.status) from None
            # The comment may exist although the answer was lost. Look, never repost.
            for _ in range(6):
                self.sleep(self.poll)
                found = self._tolerant(self.github.comments, now - 15) or []
                if any(c.get("body") == body for c in found):
                    break
            else:
                job.mark(entry, "UNCERTAIN")
                raise Uncertain("发送结果不明，评论列表里也没找到") from None
        job.mark(entry, "SENT")
        return entry

    def find_reply(self, job, entry):
        """Returns a verified receipt, or None when there is no answer yet."""
        prefix = "/prp-remote-result-v11 " + entry["requestId"] + " "
        for comment in self._tolerant(self.github.comments, entry["issuedAt"] - 15) or []:
            user = comment.get("user") or {}
            if (str(comment.get("body", "")).startswith(prefix)
                    and user.get("id") == BOT_ID and user.get("type") == "Bot"):
                try:
                    return job.accept(entry, comment["body"], self.certs.signer,
                                      from_iso(comment.get("created_at")))
                except InvalidJob:
                    raise Uncertain("收到回执，但解密或签名校验没通过，不要相信它的内容") from None
        return None

    def wait_reply(self, job, entry):
        # The server refuses an expired request, so later answers cannot come.
        while self.github.now() < entry["issuedAt"] + TTL + 60:
            receipt = self.find_reply(job, entry)
            if receipt is not None:
                return receipt
            self.sleep(self.poll)
        job.mark(entry, "UNCERTAIN")
        raise Uncertain("一直没有等到回执" + self._runs(entry["issuedAt"]))

    def _runs(self, since):
        try:
            runs = self.github.recent_runs(since - 5)
        except ApiError:
            return ""
        return "".join("\n  Actions 运行 %s：%s / %s" % (r.get("id"), r.get("status"), r.get("conclusion"))
                       for r in runs[:5])

    def collect(self, job, limit):
        """Ask for the result a few times only; every question is kept forever."""
        for wait in (20, max(30, limit), 60)[:MAX_QUERIES]:
            say("等待 %d 秒后取结果……" % wait)
            self.sleep(wait)
            self.wait_reply(job, self.send(job, "result"))
            if job.finished:
                break

    def resume(self, job):
        if all(e["status"] == "REJECTED" for e in job.data["requests"] if e["action"] == "submit"):
            raise Refused("这个任务没有发出去，可以重新提交")
        for entry in job.open_entries():
            if self.find_reply(job, entry) is None and self.github.now() < entry["issuedAt"] + TTL + 60:
                say("上一条请求还在有效期内，继续等它的回执。")
                self.wait_reply(job, entry)
        if not job.finished:
            self.wait_reply(job, self.send(job, "result"))


# --- commands ---------------------------------------------------------------

def report(job, as_json):
    """Print the outcome. stdout carries only remote output or JSON."""
    state, result = job.data["state"], job.data["result"]
    output = None
    if result is not None:
        try:
            output = parse(result["summary"].encode("ascii"))
        except (InvalidJob, UnicodeError):
            output = {"note": result["summary"]}
    if as_json:
        print(json.dumps({"jobId": job.id, "state": state,
                          "exitCode": None if result is None else result["exitCode"],
                          "output": output}, ensure_ascii=False, indent=2))
    elif output is not None:
        print(printable(output.get("stdout", "")), end="", flush=True)
        if output.get("stderr"):
            say("--- 远端 stderr ---\n" + printable(output["stderr"]))
        if output.get("truncated"):
            say("提示：输出被截断，stdout 和 stderr 各只保留前 1000 字节。")
        if "note" in output:
            say("远端说明：" + printable(output["note"]))
    say("任务 " + job.id + "：" + str(state)
        + ("" if result is None else "，退出码 " + str(result["exitCode"])))
    if result is not None and result["exitCode"] in (124, 137, -9):
        say("这个退出码通常表示脚本超过了 --timeout，被提前终止。")
    if state == "SUCCEEDED":
        return OK if result is not None else PENDING
    if state == "RECONCILE_REQUIRED":
        say("执行结果不确定，服务器会停止执行后面所有任务，直到人工核对。不要重新提交。")
        return BLOCKED
    if state in TERMINAL:
        if state == "CANCELLED":
            say("任务过期前没有被执行，多半是服务器的调度器没有启用。")
        return REMOTE_FAILED
    say("还没有最终结果。" + ("服务器已收到，但还没开始执行，请检查调度器。" if state == "VERIFIED" else "")
        + "稍后运行：fetch " + job.id)
    return PENDING


def approve(manifest, given):
    """Bind the go-ahead to exact content. Not proof of who gave it."""
    digest = manifest_sha256(manifest)
    if given is None:
        say(describe(manifest))
        if not sys.stdin.isatty():
            raise Refused("需要先由本人确认以上内容，再加 --approve <批准码> 运行")
        say("确认执行请输入批准码的前 12 位：")
        given = digest if hmac.compare_digest(sys.stdin.readline().strip(), digest[:12]) else ""
    if not hmac.compare_digest(given.encode("utf-8"), digest.encode("ascii")):
        raise Refused("批准码不匹配：内容变过，或批准的是另一份脚本")


def new_job(opts, state):
    manifest = build_manifest(opts.script, opts.file, opts.args, opts.timeout, not opts.no_guard)
    approve(manifest, opts.approve)
    twin = unresolved_twin(state, manifest_sha256(manifest))
    if twin is not None and not opts.allow_duplicate:
        raise Uncertain("同样内容的任务 %s 还没有结论，先运行：fetch %s" % (twin.id, twin.id))
    return manifest


def load_job(state, job_id):
    try:
        uuid4_text(job_id)
    except InvalidJob:
        raise Refused("任务编号格式不对") from None
    return Job(state / job_id)


def execute(opts, github=None, sleep=time.sleep):
    if opts.command == "plan":
        print(describe(build_manifest(opts.script, opts.file, opts.args, opts.timeout, not opts.no_guard)))
        return OK
    certs = Certificates(opts.certs, int(time.time()))
    for warning in certs.warnings:
        say("提示：" + warning)
    if opts.command == "certs":
        print(json.dumps(certs.info, indent=2))
        return OK
    state = state_folder(opts.state)
    with (state / ".lock").open("w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise Refused("另一个客户端正在使用这个记录目录") from None
        if opts.command in ("prepare", "query"):
            if opts.command == "prepare":
                job, action = Job.create(state, new_job(opts, state)), "submit"
            else:
                job, action = load_job(state, opts.job), opts.action
            entry = job.add(action, certs.recipient, int(time.time()))
            say("任务 %s：请在 5 分钟内用所有者账号把下面这一行原样发到 Issue #%d，只发一次。"
                % (job.id, ISSUE))
            print(job.body(entry))
            return OK
        if opts.command == "open":
            job = load_job(state, opts.job)
            body = (sys.stdin.read() if opts.comment == "-"
                    else Path(opts.comment).read_text("utf-8")).strip()
            match = RESULT.fullmatch(body)
            entry = next((e for e in job.open_entries()
                          if match and e["requestId"] == match.group(1)), None)
            if entry is None:
                raise Refused("这条回执不属于该任务，或者已经打开过")
            seen = from_iso(opts.commented_at) if opts.commented_at else int(time.time())
            try:
                job.accept(entry, body, certs.signer, seen)
            except InvalidJob as exc:
                hint = "；请用 --commented-at 填写评论的发布时间" if "stale" in str(exc) else ""
                raise Uncertain("回执校验没通过（" + str(exc) + "）" + hint) from None
            return report(job, opts.json)
        github = github or GitHub(os.environ.get(TOKEN_ENV))
        session = Session(github, certs, sleep)
        if opts.command == "run":
            manifest = new_job(opts, state)
            github.preflight()
            job = Job.create(state, manifest)
            say("任务 " + job.id + "：正在提交……")
            try:
                session.wait_reply(job, session.send(job, "submit"))
                session.collect(job, opts.timeout)
            except Uncertain as exc:
                raise Uncertain(str(exc) + "\n不要重新提交，稍后运行：fetch " + job.id) from None
        else:
            job = load_job(state, opts.job)
            if not job.finished:
                github.preflight()
                session.resume(job)
        return report(job, opts.json)


def parser():
    home = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state") / "prp-rex"
    top = argparse.ArgumentParser(prog="rex_client.py", description="PRP 远程沙箱客户端（V1.1，Issue #506）")
    top.add_argument("--certs", default=os.environ.get("PRP_REX_CERTS", str(home / "certs")),
                     help="放 recipient.crt 和 signer.crt 的目录")
    top.add_argument("--state", default=str(home / "jobs"), help="任务记录目录")
    sub = top.add_subparsers(dest="command", required=True)
    for name, text in (("plan", "显示将执行的内容和批准码，不联网"),
                       ("run", "提交、等待并取回结果"),
                       ("prepare", "只生成加密评论，由别的工具发布")):
        cmd = sub.add_parser(name, help=text)
        cmd.add_argument("script")
        cmd.add_argument("args", nargs="*", help="传给脚本的参数，以 - 开头时先写 --")
        cmd.add_argument("--file", action="append", default=[], help="一起发送的文件，可重复")
        cmd.add_argument("--timeout", type=int, default=30, help="脚本时限（秒），默认 30")
        cmd.add_argument("--no-guard", action="store_true", help="不加提前终止保护（不建议）")
        if name != "plan":
            cmd.add_argument("--approve", metavar="批准码")
            cmd.add_argument("--allow-duplicate", action="store_true",
                             help="同样内容的旧任务没有结论时仍新建")
        if name == "run":
            cmd.add_argument("--json", action="store_true")
    cmd = sub.add_parser("fetch", help="继续等待或重新取回已有任务的结果")
    cmd.add_argument("job")
    cmd.add_argument("--json", action="store_true")
    cmd = sub.add_parser("query", help="只生成查询评论，由别的工具发布")
    cmd.add_argument("job")
    cmd.add_argument("--action", choices=("result", "status"), default="result")
    cmd = sub.add_parser("open", help="解密并校验一条回执评论，不联网")
    cmd.add_argument("job")
    cmd.add_argument("comment", help="保存回执的文件，或 - 表示标准输入")
    cmd.add_argument("--commented-at", help="评论发布时间，例如 2027-01-01T08:00:00Z")
    cmd.add_argument("--json", action="store_true")
    sub.add_parser("certs", help="检查两张公钥证书并显示指纹")
    return top


def main(argv=None, **testing):
    opts = parser().parse_args(argv)
    try:
        return execute(opts, **testing)
    except Refused as exc:
        say("已拒绝：" + str(exc))
        return REFUSED
    except Uncertain as exc:
        say("结果不明：" + str(exc))
        return UNCERTAIN
    except InvalidJob as exc:
        say("已拒绝：不符合协议（" + str(exc) + "）")
        return REFUSED


if __name__ == "__main__":
    sys.exit(main())
