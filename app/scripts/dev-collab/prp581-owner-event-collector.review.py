"""Fixed Owner-event observation. REVIEW ONLY; no execution authority.

Transport and exact target checks follow the independently reviewed
fixed read-only collector principles. No caller URLs, token,
redirects, private input, workflow dispatch, write, or state transaction.
"""
import datetime
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = "https://api.github.com/repos/micor-cjj-spec/matrix-prp"
REPOSITORY = "micor-cjj-spec/matrix-prp"
REPO_ID = 1261866723
OWNER_ID = 123868412
PR = 582
SOURCE_PARENT = "4de91a2fddc869592cc2cfae07ff6cc191b9d4b2"
BASE = "41917030a10a0606c6c063979510dc3723b09e98"
DOC = "app/docs/technical/prp323-501-solo-owner-ci-only-governance-review.md"
DOC_BLOB = "691f86a50960dfde6d62ba0f3b58d73b7abf67c2"
ALLOWED_PATHS = frozenset((DOC, ".github/workflows/prp581-owner-evidence-readonly-review.yml",
    "app/docs/technical/prp581-owner-event-collector-review.md",
    "app/scripts/dev-collab/prp581-owner-event-collector.review.py",
    "app/scripts/dev-collab/test_prp581_owner_event_collector_review.py"))
TITLE = "[PRP582-ADOPTION-EVIDENCE-V2]"
SCHEMA = "prp582-adoption-evidence-v2"
SCOPE = "CI_ONLY_ADOPTION_OBSERVATION"
MAX_EVENT = 1024 * 1024
MAX_BODY = 2048
MAX_RESPONSE = 4 * 1024 * 1024
MAX_AGE = 600


def sha(value):
    return isinstance(value,str) and re.fullmatch(r"[0-9a-f]{40}",value) is not None


def blocked(reason):
    return {"state":"BLOCKED", "reason":reason, "advisoryFactCollectionSucceeded":False,"sourcePolicyLandingObserved":False,
            "trustedApproval":False,
            "mergeAuthorized":False,"productionAuthorized":False,
            "formalCiAuthorized":False,"requiredCheckSatisfied":False,"realRollback":False}


def obj(x):
    return isinstance(x,dict)


def positive(x):
    return type(x) is int and x > 0


def unique_pairs(pairs):
    data = {}
    for k,v in pairs:
        if k in data:
            raise ValueError("duplicate")
        data[k] = v
    return data


def utc_epoch(value):
    if not isinstance(value,str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z",value):
        raise ValueError("timestamp")
    return int(datetime.datetime.strptime(value,"%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=datetime.timezone.utc).timestamp())


def exact_repo(repo):
    return (obj(repo) and repo.get("id")==REPO_ID and repo.get("full_name")==REPOSITORY
            and repo.get("private") is False and repo.get("default_branch")=="main"
            and obj(repo.get("owner")) and repo["owner"].get("id")==OWNER_ID)


def exact_issue(issue):
    return (obj(issue) and positive(issue.get("id")) and positive(issue.get("number"))
            and 1<=issue["number"]<=10000000 and issue.get("state")=="open"
            and issue.get("locked") is False and issue.get("author_association")=="OWNER"
            and issue.get("title")==TITLE and "pull_request" not in issue
            and obj(issue.get("user")) and issue["user"].get("id")==OWNER_ID
            and isinstance(issue["user"].get("login"),str) and bool(issue["user"]["login"]))


def validate_event(event,env,now):
    """Fixture-testable observation predicate; no operational authority."""
    try:
        expected_env={"GITHUB_ACTIONS":"true","GITHUB_EVENT_NAME":"issues","GITHUB_REF":"refs/heads/main",
                      "GITHUB_REPOSITORY":REPOSITORY,"GITHUB_REPOSITORY_ID":str(REPO_ID),
                      "GITHUB_REPOSITORY_OWNER_ID":str(OWNER_ID),"GITHUB_ACTOR_ID":str(OWNER_ID),
                      "GITHUB_RUN_ATTEMPT":"1"}
        if not all(env.get(k)==v for k,v in expected_env.items()):
            return None,"runner_context"
        if not obj(event) or event.get("action")!="opened" or not exact_repo(event.get("repository")):
            return None,"event_repository_or_action"
        sender=event.get("sender"); issue=event.get("issue")
        if not obj(sender) or sender.get("id")!=OWNER_ID or not exact_issue(issue):
            return None,"owner_or_issue_scope"
        login=issue["user"]["login"]
        if sender.get("login")!=login or env.get("GITHUB_ACTOR")!=login or env.get("GITHUB_TRIGGERING_ACTOR")!=login:
            return None,"owner_context_mismatch"
        raw=issue.get("body")
        if not isinstance(raw,str) or not 0<len(raw.encode())<=MAX_BODY:
            return None,"body_size"
        b=json.loads(raw,object_pairs_hook=unique_pairs)
        expected={"schema":SCHEMA,"repository_id":REPO_ID,"pr":PR,"base":BASE,"scope":SCOPE,
                  "revoked":False}
        if not obj(b) or set(b)!=set(expected)|{"head","landing","tree","issued_at","expires_at","nonce"}:
            return None,"body_schema"
        if not all(type(b[k]) is type(v) and b[k]==v for k,v in expected.items()):
            return None,"fixed_scope_or_revoked"
        if not all(sha(b[k]) for k in ("head","landing","tree")) or b["landing"]!=env.get("GITHUB_SHA") or b["head"]==b["landing"] or b["landing"]==BASE:
            return None,"landing_or_sha_shape"
        if not isinstance(b["nonce"],str) or re.fullmatch(r"[0-9a-f]{32}",b["nonce"]) is None:
            return None,"nonce_shape"
        if not all(positive(x) for x in (b["issued_at"],b["expires_at"],now)):
            return None,"time_shape"
        created=utc_epoch(issue.get("created_at"))
        if issue.get("updated_at")!=issue.get("created_at"):
            return None,"event_issue_already_changed"
        if not (b["issued_at"]<=created<=now<b["expires_at"] and
                created-b["issued_at"]<=60 and b["expires_at"]-b["issued_at"]<=MAX_AGE):
            return None,"expired_or_future_request"
        return {"issue":issue,"body":b},None
    except (ValueError,TypeError,KeyError,OverflowError,RecursionError):
        return None,"malformed_event"


def current_issue_matches(snapshot,current,now):
    """Current read must be same open issue without edit/revocation/drift."""
    try:
        old=snapshot["issue"]; b=snapshot["body"]
        if not exact_issue(current):
            return False
        if not all(current.get(k)==old.get(k) for k in
                   ("id","number","title","body","state","locked","author_association","created_at","updated_at")):
            return False
        if current["user"].get("id")!=old["user"].get("id") or current["user"].get("login")!=old["user"].get("login"):
            return False
        return positive(now) and b["issued_at"]<=now<b["expires_at"] and b["revoked"] is False
    except (KeyError,TypeError,ValueError):
        return False


def exact_pr(pr, body):
    """Only the live fixed PR can nominate source and squash landing SHAs."""
    try:
        return (pr.get("number")==PR and pr.get("state")=="closed" and pr.get("draft") is False
                and pr.get("merged") is True and 0<utc_epoch(pr.get("merged_at"))<=body["issued_at"]
                and pr["head"]["sha"]==body["head"] and pr["merge_commit_sha"]==body["landing"]
                and pr["base"]["ref"]=="main" and pr["head"]["repo"]["id"]==REPO_ID
                and pr["base"]["repo"]["id"]==REPO_ID
                and sha(pr["head"]["sha"]) and sha(pr["merge_commit_sha"]))
    except (KeyError,TypeError,ValueError,AttributeError):
        return False


def compare_paths(compare,count):
    try:
        files=compare["files"]
        if not (isinstance(files,list) and len(files)==5 and compare["base_commit"]["sha"]==BASE
                and compare["merge_base_commit"]["sha"]==BASE and compare["ahead_by"]==count
                and compare["behind_by"]==0 and compare["total_commits"]==count):
            return None
        mapped={}
        for row in files:
            path=row["filename"]
            if (path in mapped or path not in ALLOWED_PATHS or row["status"]!="added"
                or row["deletions"]!=0 or not positive(row["additions"]) or row["changes"]!=row["additions"]
                or not sha(row["sha"])):
                return None
            mapped[path]=row["sha"]
        return mapped if set(mapped)==ALLOWED_PATHS and mapped[DOC]==DOC_BLOB else None
    except (KeyError,TypeError,AttributeError):
        return None


def exact_landing(source,landing,source_compare,landing_compare,body):
    try:
        if not (source["sha"]==body["head"] and landing["sha"]==body["landing"]
                and source["tree"]["sha"]==body["tree"]==landing["tree"]["sha"]
                and [x["sha"] for x in source["parents"]]==[SOURCE_PARENT]
                and [x["sha"] for x in landing["parents"]]==[BASE]):
            return False
        files=compare_paths(source_compare,2)
        return files is not None and files==compare_paths(landing_compare,1)
    except (KeyError,TypeError,AttributeError):
        return False


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,req,fp,code,msg,headers,newurl):
        return None


class FixedPublicGet:
    def __init__(self,issue_number):
        if not positive(issue_number) or issue_number>10000000:
            raise ValueError("issue_number")
        self.allowed={"","/issues/"+str(issue_number),"/branches/main","/pulls/582"}
        self.opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect())
        self.trace=[]
        self.failed=False

    def bind_pr(self,pr,body):
        if not exact_pr(pr,body):
            return False
        for value in (pr["head"]["sha"],pr["merge_commit_sha"]):
            self.allowed.update(("/git/commits/"+value,"/compare/"+BASE+"..."+value))
        return True

    def read(self,path):
        # No user-supplied URL/query, and no response redirects or follow-up.
        if self.failed or len(self.trace)>=11:
            return None
        if path not in self.allowed:
            self.trace.append({"status":None,"result":"endpoint-not-allowed"})
            self.failed=True
            return None
        row={"method":"GET","endpoint":path}
        try:
            req=urllib.request.Request(ROOT+path,method="GET",headers={
                "Accept":"application/vnd.github+json","User-Agent":"PRP-fixed-owner-evidence-review",
                "X-GitHub-Api-Version":"2022-11-28"})
            with self.opener.open(req,timeout=10) as resp:
                row["status"]=resp.status
                raw=resp.read(MAX_RESPONSE+1)
                if len(raw)>MAX_RESPONSE:
                    raise ValueError("response_limit")
                data=json.loads(raw,object_pairs_hook=unique_pairs)
                row["result"]="json"
                self.trace.append(row)
                return data
        except urllib.error.HTTPError as exc:
            row["status"]=exc.code;row["result"]="http_error"
        except (urllib.error.URLError,TimeoutError,OSError):
            row["status"]=None;row["result"]="network_unavailable"
        except (ValueError,TypeError,RecursionError):
            row["status"]=None;row["result"]="invalid_response"
        self.failed=True;self.trace.append(row);return None


def observe(event,env,now):
    snapshot,reason=validate_event(event,env,now)
    if snapshot is None:
        return blocked(reason)
    issue=snapshot["issue"]
    api=FixedPublicGet(issue["number"])
    body=snapshot["body"]
    repo=api.read(""); current=api.read("/issues/"+str(issue["number"]))
    branch=api.read("/branches/main"); pr=api.read("/pulls/582")
    def main_exact(x):
        return (obj(x) and x.get("name")=="main" and x.get("protected") is True
                and obj(x.get("commit")) and x["commit"].get("sha")==body["landing"])
    if not (exact_repo(repo) and current_issue_matches(snapshot,current,int(time.time()))
            and main_exact(branch) and api.bind_pr(pr,body)):
        return blocked("live_fixed_pr_or_landing_unverified")
    source=api.read("/git/commits/"+pr["head"]["sha"])
    landing=api.read("/git/commits/"+pr["merge_commit_sha"])
    source_compare=api.read("/compare/"+BASE+"..."+pr["head"]["sha"])
    landing_compare=api.read("/compare/"+BASE+"..."+pr["merge_commit_sha"])
    current_end=api.read("/issues/"+str(issue["number"]))
    branch_end=api.read("/branches/main"); pr_end=api.read("/pulls/582")
    now_end=int(time.time())
    observations={
        "repository_exact":exact_repo(repo),
        "issue_current_matches":current_issue_matches(snapshot,current,now_end)
            and current_issue_matches(snapshot,current_end,now_end),
        "current_protected_main_exact":main_exact(branch) and main_exact(branch_end),
        "merged_pr_exact":exact_pr(pr,body) and exact_pr(pr_end,body),
        "source_landing_tree_and_scope_exact":exact_landing(source,landing,source_compare,landing_compare,body),
    }
    report=blocked("execution_authority_not_established" if all(observations.values()) else "public_evidence_missing_or_drifted")
    report["observations"]=observations
    report["advisoryFactCollectionSucceeded"]=all(observations.values())
    report["sourcePolicyLandingObserved"]=all(observations.values())
    report["http"]=api.trace
    report["missing"]=["TRUSTED_APPROVAL_ADMISSION","DURABLE_NONCE_AND_REVOCATION_LEDGER",
        "TRUSTED_CLOCK","INDEPENDENT_REVIEW_IDENTITY","EXACT_CI_CHECK_OWNER_AND_COMPLETE_EVIDENCE",
        "REAL_INPUT_AND_EXECUTION_APPROVAL"]
    # Only necessary public identifiers and statuses; never body, nonce, user
    # token, raw API payload or exception content.
    report["issue_number"]=issue["number"]
    return report


def load_event(path):
    with Path(path).open("rb") as f:
        raw=f.read(MAX_EVENT+1)
    if not 0<len(raw)<=MAX_EVENT:
        raise ValueError("event_size")
    return json.loads(raw,object_pairs_hook=unique_pairs)


def main():
    if len(sys.argv)!=1:
        return blocked("caller_arguments_refused")
    try:
        event=load_event(os.environ["GITHUB_EVENT_PATH"])
        return observe(event,os.environ,int(time.time()))
    except (KeyError,OSError,ValueError,TypeError,AttributeError,RecursionError):
        return blocked("event_unavailable_or_malformed")


def report_exit_code(_report):
    # No successful formal/advisory workflow conclusion while actual admission
    # remains permanently blocked in this review candidate.
    return 1


if __name__=="__main__":
    report=main()
    print(json.dumps(report,indent=2,sort_keys=True))
    raise SystemExit(report_exit_code(report))
