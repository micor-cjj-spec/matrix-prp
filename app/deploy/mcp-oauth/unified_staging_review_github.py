"""Fixed GitHub read-only provenance collector for #533 review.

The supplied read_json must be an authenticated, trusted GitHub GET transport
in the eventual reviewed controller. This module deliberately has no CLI,
credentials, network client, execution callback or approval output. Fixture
readers prove only parsing and binding; they cannot authorize a live change.
"""
import re
from unified_staging_review_contract import REPO, REPO_ID, OWNER, HEAD, HOLD_BLOB

ROOT = "/repos/" + REPO
COMMENT_ID = 7654948983
CI_RUN_ID = 47629959206
APPROVAL_CREATED = "2026-12-12T15:53:25Z"
APPROVAL_BODY = """## Owner explicit nonproduction acceptance authorization — 2026-12-12 23:53 CST
Owner explicitly approved in this ChatGPT session: “批准 #533 非生产环境专项验收，允许临时切换测试路由、新增两个只读 Scope、执行双账号真实 ChatGPT 授权及撤销测试，完成后恢复原始环境。保留生产发布锁及安全门禁。”
Applies to [exact change request](https://github.com/micor-cjj-spec/matrix-prp/pull/533#issuecomment-7654752329), HEAD c89783f1c997d61e625d61bae5e9425b05f23933, isolated V30 DB and A/B fixtures, test-only route candidate, review/video read scopes, restoration after acceptance. This is **OWNER_SCOPE_APPROVED**, not B2 independent installation/recovery sign-off, not approval for production or PR merge, not a permission to alter safety governance. Preserve V31 and original grants, coordinate #149; no shared changes before applicable independent gate passes. No fabricated receipts."""


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def exact_id(value, expected):
    return type(value) is int and value == expected


def collect(read_json):
    """Check fixed GET results; return only sanitized review facts.

    Not proof that transport or current caller is trusted; the caller
    must establish that separately. No mutation or runtime authority.
    The Owner comment is historical scope approval, NOT a fresh
    single-use invocation or an independent recovery decision.
    """
    out = {"status": "BLOCKED", "deployment_permitted": False,
           "production_authorized": False, "b2_authorized": False,
           "fresh_invocation": False, "independent_review": False}
    try:
        repo = read_json(ROOT)
        require(exact_id(repo["id"], REPO_ID) and repo["full_name"] == REPO
                and exact_id(repo["owner"]["id"], OWNER)
                and repo["default_branch"] == "main", "REPO_MISMATCH")
        comment = read_json(ROOT + "/issues/comments/" + str(COMMENT_ID))
        require(exact_id(comment["id"], COMMENT_ID)
                and exact_id(comment["user"]["id"], OWNER)
                and comment["user"]["type"] == "User"
                and comment["author_association"] == "OWNER"
                and comment["issue_url"] ==
                    "https://api.github.com" + ROOT + "/issues/533"
                and comment["body"] == APPROVAL_BODY
                and comment["created_at"] == APPROVAL_CREATED
                and comment["updated_at"] == APPROVAL_CREATED,
                "OWNER_SCOPE_COMMENT_MISMATCH")
        pr = read_json(ROOT + "/pulls/533")
        require(exact_id(pr["number"], 533) and pr["state"] == "open"
                and pr["merged"] is False and pr["draft"] is False
                and pr["head"]["sha"] == HEAD
                and exact_id(pr["head"]["repo"]["id"], REPO_ID)
                and pr["base"]["ref"] == "main"
                and exact_id(pr["base"]["repo"]["id"], REPO_ID),
                "CANDIDATE_MISMATCH")
        ref = read_json(ROOT + "/git/ref/heads/main")
        main = ref["object"]["sha"]
        require(ref["ref"] == "refs/heads/main" and ref["object"]["type"] == "commit"
                and type(main) is str and re.fullmatch("[0-9a-f]{40}", main),
                "MAIN_REF_MISMATCH")
        hold = read_json(ROOT + "/contents/app/deploy/publication-hold.json?ref=" + main)
        require(hold["type"] == "file" and hold["sha"] == HOLD_BLOB
                and hold["path"] == "app/deploy/publication-hold.json",
                "HOLD_MISMATCH")
        run = read_json(ROOT + "/actions/runs/" + str(CI_RUN_ID))
        require(exact_id(run["id"], CI_RUN_ID) and run["head_sha"] == HEAD
                and run["event"] == "pull_request"
                and run["status"] == "completed" and run["conclusion"] == "success"
                and exact_id(run["repository"]["id"], REPO_ID)
                and run["path"] == ".github/workflows/ci.yml"
                and type(run["run_attempt"]) is int and run["run_attempt"] > 0,
                "CI_MISMATCH")
        # TOCTOU readback in the same evidence collection, not a durable
        # authorization. Any later invocation needs its own fresh checks.
        require(read_json(ROOT + "/git/ref/heads/main") == ref
                and read_json(ROOT + "/issues/comments/" + str(COMMENT_ID)) == comment
                and read_json(ROOT + "/pulls/533") == pr
                and read_json(ROOT + "/actions/runs/" + str(CI_RUN_ID)) == run,
                "EVIDENCE_CHANGED")
        out.update(status="REVIEW_FACTS_MATCH", main_sha=main, head_sha=HEAD,
                   owner_comment_id=COMMENT_ID, ci_run_id=CI_RUN_ID,
                   ci_run_attempt=run["run_attempt"], hold_blob=HOLD_BLOB)
    except ValueError as exc:
        if re.fullmatch("[A-Z_]+", str(exc)):
            out["reason"] = str(exc)
    except Exception:
        # Do not expose raw GitHub payloads, request errors or secrets.
        out["reason"] = "READ_OR_SCHEMA_ERROR"
    return out
