"""One manually approved, already encrypted staging receipt. No host access.

The controller owns the durable claim. This job checks a separately pinned
outbox digest and uses a temporary copy only to verify publication metadata.
It cannot decrypt the result or authenticate the inner signer on its own.
"""
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

from bridge import GitHubProvider, fetch_owner_approval
from host_event_source import project_event
from host_receipt_outbox import MAX_AGE, ReceiptOutbox, receipt_id, timestamp
from host_receipt_publisher import ReceiptPublisher
from host_task_transport import COMMENT, ISSUE, RESULT, decode
from protocol import (MAX_CMS_DER, OPENSSL, REPOSITORY, commit, digest, exact,
                      integer, parse, require, uuid4_text)

BOT = {"id": 41898282, "login": "github-actions[bot]", "type": "Bot"}
WORKFLOW = ".github/workflows/prp-506-uat-receipt.yml"
EXPECTED = {
    "GITHUB_ACTIONS": "true", "RUNNER_ENVIRONMENT": "github-hosted",
    "GITHUB_EVENT_NAME": "workflow_dispatch", "GITHUB_RUN_ATTEMPT": "1",
    "GITHUB_REPOSITORY": REPOSITORY, "GITHUB_REPOSITORY_ID": "1261866723",
    "GITHUB_REF": "refs/heads/main", "GITHUB_REF_PROTECTED": "true",
    "GITHUB_WORKFLOW_REF": REPOSITORY + "/" + WORKFLOW + "@refs/heads/main",
    "GITHUB_ACTOR": "micor-cjj-spec", "GITHUB_ACTOR_ID": "123868412",
    "GITHUB_TRIGGERING_ACTOR": "micor-cjj-spec", "PRP_REX_V11_ENABLED": "false",
}


def check_window(approval, now):
    start = approval["stagedAt"]
    integer(start, 1, now)
    integer(approval["expiresAt"], now + 1, start + MAX_AGE)


def check_envelope(body):
    # Reject plaintext, arbitrary base64, trailing bytes and signed-only CMS.
    # OpenSSL only parses the public outer envelope. No secret material here.
    raw = decode(body.split(" ")[2], MAX_CMS_DER)

    def inspect(*args):
        return subprocess.run([OPENSSL, "cms", "-cmsout", "-inform", "DER", *args],
                              input=raw, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                              check=True, timeout=5, env={"LANG": "C"}).stdout

    require(inspect("-outform", "DER") == raw, "noncanonical envelope")
    header = inspect("-print").splitlines()[:2]
    require(len(header) == 2 and b"(1.2.840.113549.1.9.16.1.23)" in header[1],
            "authenticated envelope required")


def validate(env, inputs, now):
    require(all(env.get(k) == v for k, v in EXPECTED.items()), "wrong runner context")
    approval = parse(env["PRP_506_RECEIPT_APPROVAL"].encode("ascii"), limit=1024)
    exact(approval, "runNumber mainSha requestCommentId requestId receiptSha256 stagedAt expiresAt")
    integer(approval["runNumber"], 1, 2**63 - 1)
    integer(approval["requestCommentId"], 1, 2**63 - 1)
    commit(approval["mainSha"])
    digest(approval["receiptSha256"])
    uuid4_text(approval["requestId"])
    check_window(approval, now)
    require(str(approval["runNumber"]) == env.get("GITHUB_RUN_NUMBER")
            and approval["mainSha"] == env.get("GITHUB_SHA") == env.get("GITHUB_WORKFLOW_SHA"),
            "wrong dispatch")
    exact(inputs, "receipt")
    body = inputs["receipt"]
    require(receipt_id(body) == approval["requestId"] and
            hashlib.sha256(body.encode("ascii")).hexdigest() == approval["receiptSha256"],
            "receipt does not match approval")
    check_envelope(body)
    return approval, body


def publish(env, inputs, token, clock=time.time):
    approval, body = validate(env, inputs, int(clock()))
    rid = approval["requestId"]
    cid = approval["requestCommentId"]
    publisher = ReceiptPublisher(token)
    issue, comment = fetch_owner_approval(ISSUE, cid)
    project_event(issue, comment, cid, int(clock()))
    require(COMMENT.fullmatch(comment["body"])[1] == rid, "wrong source request")
    created = timestamp(comment["created_at"])
    require(created <= approval["stagedAt"] + 15, "request newer than receipt")
    # A bounded duplicate check supplements the durable claim. It cannot
    # establish global absence, and an ambiguous outcome never permits retry.
    for item in publisher.discover(created - 15):
        text = item.get("body")
        require(type(text) is str and not text.startswith(RESULT + " " + rid),
                "existing or ambiguous receipt")
    ref = GitHubProvider(token)._metadata("/git/ref/heads/main")
    require(ref.get("ref") == "refs/heads/main" and ref["object"]["type"] == "commit"
            and ref["object"]["sha"] == approval["mainSha"], "main changed")

    def send_once(value):
        check_window(approval, int(clock()))
        return within_approval(publisher.post(value))

    def within_approval(comment):
        require(type(comment) is dict
                and timestamp(comment.get("created_at")) < approval["expiresAt"],
                "publication outside approval")
        return comment

    with tempfile.TemporaryDirectory() as tmp:
        box = ReceiptOutbox.initialize(Path(tmp) / "receipt-outbox.sqlite", clock)
        box.stage(body, BOT)
        posted = box.publish_once(rid, send_once, expected_publisher=BOT)
        integer(posted, 1, 2**63 - 1)
        return box.reconcile(rid, posted, lambda cid: within_approval(publisher.lookup(cid)))


def main():
    try:
        with open(os.environ["GITHUB_EVENT_PATH"], "rb") as stream:
            event = parse(stream.read(524289), limit=524288)
        posted = publish(os.environ, event["inputs"], os.environ.pop("GH_TOKEN"))
    except Exception:
        print("RECEIPT_BLOCKED_OR_UNCERTAIN_DO_NOT_RESEND", file=sys.stderr)
        return 2
    print("RECEIPT_CONFIRMED", posted)
    return 0


if __name__ == "__main__":
    sys.exit(main())
