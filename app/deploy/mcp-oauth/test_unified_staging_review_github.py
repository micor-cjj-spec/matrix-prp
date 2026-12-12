"""Test only fixed GET provenance with disposable synthetic responses."""
import copy
import unittest

import unified_staging_review_github as github
from unified_staging_review_contract import REPO, REPO_ID, OWNER, HEAD, HOLD_BLOB


ROOT = github.ROOT
MAIN = "58f318e7fb51722b26a190ac4c19b44c74fbfae5"
COMMENT = ROOT + "/issues/comments/" + str(github.COMMENT_ID)
PR = ROOT + "/pulls/533"
REF = ROOT + "/git/ref/heads/main"
HOLD = ROOT + "/contents/app/deploy/publication-hold.json?ref=" + MAIN
CI = ROOT + "/actions/runs/" + str(github.CI_RUN_ID)


def fixture():
    return {
        ROOT: {"id": REPO_ID, "full_name": REPO,
               "owner": {"id": OWNER}, "default_branch": "main"},
        COMMENT: {"id": github.COMMENT_ID, "user": {"id": OWNER, "type": "User"},
                  "author_association": "OWNER",
                  "issue_url": "https://api.github.com" + ROOT + "/issues/533",
                  "body": github.APPROVAL_BODY,
                  "created_at": github.APPROVAL_CREATED,
                  "updated_at": github.APPROVAL_CREATED},
        PR: {"number": 533, "state": "open", "merged": False, "draft": False,
             "head": {"sha": HEAD, "repo": {"id": REPO_ID}},
             "base": {"ref": "main", "repo": {"id": REPO_ID}}},
        REF: {"ref": "refs/heads/main", "object": {"type": "commit", "sha": MAIN}},
        HOLD: {"type": "file", "sha": HOLD_BLOB,
               "path": "app/deploy/publication-hold.json"},
        CI: {"id": github.CI_RUN_ID, "head_sha": HEAD, "event": "pull_request",
             "status": "completed", "conclusion": "success",
             "repository": {"id": REPO_ID}, "path": ".github/workflows/ci.yml",
             "run_attempt": 1},
    }


class GitHubReviewTests(unittest.TestCase):
    def check_result(self, reader, expected="BLOCKED"):
        result = github.collect(reader)
        self.assertEqual(result["status"], expected, result)
        for flag in ("deployment_permitted", "production_authorized",
                     "b2_authorized", "fresh_invocation", "independent_review"):
            self.assertIs(result[flag], False)
        return result

    def test_exact_gets_only_and_sanitized_readback(self):
        responses = fixture()
        seen = []

        def reader(path):
            seen.append(path)
            return copy.deepcopy(responses[path])

        out = self.check_result(reader, "REVIEW_FACTS_MATCH")
        self.assertEqual(seen, [ROOT, COMMENT, PR, REF, HOLD, CI, REF, COMMENT, PR, CI])
        self.assertEqual(out["head_sha"], HEAD)
        self.assertNotIn("body", out)

    def test_owner_comment_tampering(self):
        for field, value in {
            "body": "APPROVED",
            "author_association": "COLLABORATOR",
            "issue_url": "https://api.github.com" + ROOT + "/issues/149",
            "user": {"id": OWNER, "type": "Bot"},
            "updated_at": "2026-12-12T16:00:00Z",
            "id": 1,
        }.items():
            with self.subTest(field=field):
                responses = fixture()
                responses[COMMENT][field] = value
                self.check_result(responses.__getitem__)

    def test_wrong_repo_or_candidate(self):
        for path, field, value in (
            (ROOT, "id", 1), (ROOT, "owner", {"id": 1}),
            (PR, "head", {"sha": HEAD, "repo": {"id": 1}}),
            (PR, "state", "closed"), (PR, "draft", True),
            (PR, "merged", True), (PR, "base", {"ref": "dev", "repo": {"id": REPO_ID}}),
        ):
            with self.subTest(field=field):
                responses = fixture()
                responses[path][field] = value
                self.check_result(responses.__getitem__)

    def test_bad_ci_or_hold(self):
        for path, field, value in (
            (CI, "run_attempt", True), (CI, "head_sha", "0" * 40),
            (CI, "status", "queued"), (CI, "conclusion", "failure"),
            (CI, "event", "workflow_dispatch"),
            (CI, "path", ".github/workflows/unknown.yml"),
            (HOLD, "sha", "0" * 40), (HOLD, "type", "symlink"),
        ):
            with self.subTest(field=field):
                responses = fixture()
                responses[path][field] = value
                self.check_result(responses.__getitem__)

    def test_changed_evidence_between_reads(self):
        for target in (REF, COMMENT, PR, CI):
            responses = fixture()
            counts = {}

            def reader(path):
                counts[path] = counts.get(path, 0) + 1
                row = copy.deepcopy(responses[path])
                if path == target and counts[path] == 2:
                    if path == REF:
                        row["object"]["sha"] = "0" * 40
                    elif path == COMMENT:
                        row["body"] = "changed"
                    elif path == PR:
                        row["state"] = "closed"
                    else:
                        row["run_attempt"] = 2
                return row

            with self.subTest(target=target):
                self.check_result(reader)

    def test_transport_error_never_exposes_secrets(self):
        def reader(path):
            raise RuntimeError("PRIVATE_SECRET")
        result = self.check_result(reader)
        self.assertNotIn("PRIVATE_SECRET", str(result))


if __name__ == "__main__":
    unittest.main()
