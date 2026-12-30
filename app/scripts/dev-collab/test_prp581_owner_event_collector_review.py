import datetime
import importlib.util
import json
from pathlib import Path
import io
import unittest
from unittest.mock import patch

spec=importlib.util.spec_from_file_location("owner_event",Path(__file__).with_name("prp581-owner-event-collector.review.py"))
c=importlib.util.module_from_spec(spec);spec.loader.exec_module(c)

NOW=1760000000
HEAD="a"*40
LANDING="b"*40
TREE="c"*40
def stamped(t):
    return datetime.datetime.fromtimestamp(t,datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def fixture():
    user={"id":c.OWNER_ID,"login":"fixture-owner"}
    body={"schema":c.SCHEMA,"repository_id":c.REPO_ID,"pr":c.PR,"head":HEAD,"landing":LANDING,
          "base":c.BASE,"tree":TREE,"scope":c.SCOPE,"revoked":False,
          "issued_at":NOW-20,"expires_at":NOW+300,"nonce":"a"*32}
    event={"action":"opened","repository":{"id":c.REPO_ID,"full_name":c.REPOSITORY,"private":False,
           "default_branch":"main","owner":user.copy()},"sender":user.copy(),
           "issue":{"id":11,"number":13,"state":"open","locked":False,"author_association":"OWNER",
           "title":c.TITLE,"user":user.copy(),"created_at":stamped(NOW-10),"updated_at":stamped(NOW-10),
           "body":json.dumps(body)}}
    env={"GITHUB_ACTIONS":"true","GITHUB_EVENT_NAME":"issues","GITHUB_REF":"refs/heads/main",
         "GITHUB_REPOSITORY":c.REPOSITORY,"GITHUB_REPOSITORY_ID":str(c.REPO_ID),
         "GITHUB_REPOSITORY_OWNER_ID":str(c.OWNER_ID),"GITHUB_ACTOR_ID":str(c.OWNER_ID),
         "GITHUB_ACTOR":"fixture-owner","GITHUB_TRIGGERING_ACTOR":"fixture-owner",
         "GITHUB_RUN_ATTEMPT":"1","GITHUB_SHA":LANDING}
    return event,env


class OwnerEventFixtures(unittest.TestCase):
    def reject(self,change):
        e,v=fixture();change(e,v)
        result,reason=c.validate_event(e,v,NOW)
        self.assertIsNone(result);self.assertTrue(reason)

    def test_positive_fixture_no_authority(self):
        e,v=fixture();result,reason=c.validate_event(e,v,NOW)
        self.assertIsNotNone(result);self.assertIsNone(reason)
        self.assertTrue(c.current_issue_matches(result,e["issue"],NOW))
        report=c.blocked("fixture")
        for k in ("trustedApproval","mergeAuthorized","productionAuthorized","formalCiAuthorized","requiredCheckSatisfied","realRollback"):
            self.assertIs(report[k],False)

    def test_wrong_context_and_first_attempt(self):
        for k in fixture()[1]:
            self.reject(lambda e,v,k=k:v.__setitem__(k,"wrong"))
        self.reject(lambda e,v:v.__setitem__("GITHUB_SHA",HEAD))

    def test_wrong_issue_event_owner_scope(self):
        for field,val in (("state","closed"),("locked",True),("author_association","MEMBER"),("title","other"),("number",0),("id",0)):
            self.reject(lambda e,v,f=field,x=val:e["issue"].__setitem__(f,x))
        self.reject(lambda e,v:e["sender"].__setitem__("id",9))
        self.reject(lambda e,v:e["issue"]["user"].__setitem__("id",9))
        self.reject(lambda e,v:e["repository"].__setitem__("id",9))
        self.reject(lambda e,v:e.__setitem__("action","edited"))
        self.reject(lambda e,v:e["issue"].__setitem__("pull_request",{}))

    def test_schema_expiry_and_nonce(self):
        for key,val in (("head","wrong"),("landing","wrong"),("base","wrong"),("tree","wrong"),("scope","execute"),
            ("pr",2),("repository_id",1),("schema","wrong"),("revoked",True),
            ("nonce","bad"),("issued_at",NOW+1),("expires_at",NOW),("extra","x")):
            def mutate(e,v,k=key,x=val):
                b=json.loads(e["issue"]["body"]);b[k]=x;e["issue"]["body"]=json.dumps(b)
            self.reject(mutate)
        self.reject(lambda e,v:e["issue"].__setitem__("body",'{"schema":1,"schema":2}'))

    def test_current_issue_revoke_edit_and_expire(self):
        e,v=fixture();snap,_=c.validate_event(e,v,NOW)
        for key,val in (("state","closed"),("body","updated"),("updated_at",stamped(NOW)),
                        ("title","other"),("locked",True),("number",14)):
            self.assertFalse(c.current_issue_matches(snap,{**e["issue"],key:val},NOW))
        self.assertFalse(c.current_issue_matches(snap,e["issue"],NOW+300))

    def live_pr(self):
        return {"number":c.PR,"state":"closed","draft":False,"merged":True,"merged_at":stamped(NOW-60),
                "head":{"sha":HEAD,"repo":{"id":c.REPO_ID}},
                "base":{"ref":"main","sha":LANDING,"repo":{"id":c.REPO_ID}},
                "merge_commit_sha":LANDING}

    def comparisons(self):
        files=[{"filename":p,"sha":c.DOC_BLOB if p==c.DOC else "d"*40,
                "status":"added","additions":1,"deletions":0,"changes":1} for p in sorted(c.ALLOWED_PATHS)]
        old={"base_commit":{"sha":c.BASE},"merge_base_commit":{"sha":c.BASE},"behind_by":0,"files":files}
        return {**old,"ahead_by":2,"total_commits":2},{**old,"ahead_by":1,"total_commits":1}

    def commits(self):
        return ({"sha":HEAD,"tree":{"sha":TREE},"parents":[{"sha":c.SOURCE_PARENT}]},
                {"sha":LANDING,"tree":{"sha":TREE},"parents":[{"sha":c.BASE}]})

    def body(self):
        return json.loads(fixture()[0]["issue"]["body"])

    def test_exact_candidate_scope_and_parents(self):
        a,b=self.comparisons(); source,landing=self.commits(); body=self.body()
        self.assertTrue(c.exact_landing(source,landing,a,b,body))
        for src,squash,cmp1,cmp2 in (
            ({**source,"parents":[]},landing,a,b),(source,{**landing,"parents":[]},a,b),
            (source,{**landing,"tree":{"sha":HEAD}},a,b),(source,landing,{**a,"ahead_by":1},b),
            (source,landing,{**a,"merge_base_commit":{"sha":HEAD}},b),(source,landing,{**a,"files":[]},b),
            (source,landing,a,{**b,"files":[{**b["files"][0],"status":"modified"}]+b["files"][1:]}),
            (source,landing,a,{**b,"files":[{**b["files"][0],"sha":"e"*40}]+b["files"][1:]})
        ):
            self.assertFalse(c.exact_landing(src,squash,cmp1,cmp2,body))

    def test_live_merged_pr_and_dynamic_allowlist(self):
        pr=self.live_pr(); body=self.body()
        self.assertTrue(c.exact_pr(pr,body))
        for invalid in ({**pr,"merged":False},{**pr,"merged_at":stamped(NOW+1)},{**pr,"merged_at":""},{**pr,"draft":True},{**pr,"state":"open"},
                        {**pr,"merge_commit_sha":HEAD},{**pr,"head":{"sha":HEAD,"repo":{"id":9}}},
                        {**pr,"head":{"sha":"https://example.invalid","repo":{"id":c.REPO_ID}}}):
            self.assertFalse(c.exact_pr(invalid,body))
        api=c.FixedPublicGet(13)
        self.assertNotIn("/git/commits/"+HEAD,api.allowed)
        self.assertTrue(api.bind_pr(pr,body));self.assertIn("/git/commits/"+HEAD,api.allowed)
        self.assertIn("/compare/"+c.BASE+"..."+LANDING,api.allowed)

    def test_observe_reread_drift_no_authorization(self):
        e,env=fixture(); pr=self.live_pr(); src,land=self.commits(); a,b=self.comparisons()
        branch={"name":"main","protected":True,"commit":{"sha":LANDING}}
        class Fake:
            def __init__(self,values): self.values=iter(values);self.trace=[]
            def bind_pr(self,p,b): return c.exact_pr(p,b)
            def read(self,path): return next(self.values)
        base=[e["repository"],e["issue"],branch,pr,src,land,a,b,e["issue"],branch,pr]
        for index,change in ((None,None),(8,{**e["issue"],"state":"closed"}),
                             (9,{**branch,"commit":{"sha":HEAD}}),(10,{**pr,"merged":False})):
            values=list(base)
            if index is not None: values[index]=change
            with patch.object(c,"FixedPublicGet",return_value=Fake(values)),patch.object(c.time,"time",return_value=NOW):
                r=c.observe(e,env,NOW)
            self.assertEqual(r["state"],"BLOCKED")
            self.assertEqual(r["sourcePolicyLandingObserved"],index is None)
            for k in ("trustedApproval","mergeAuthorized","productionAuthorized","formalCiAuthorized","requiredCheckSatisfied","realRollback"):
                self.assertIs(r[k],False)
        with patch.object(c,"FixedPublicGet",return_value=Fake(base)),patch.object(c.time,"time",return_value=NOW+300):
            self.assertFalse(c.observe(e,env,NOW)["sourcePolicyLandingObserved"])

    def test_fixed_endpoint_and_redirect(self):
        api=c.FixedPublicGet(13)
        self.assertIsNone(api.read("https://example.invalid"))
        self.assertEqual(api.trace[-1]["result"],"endpoint-not-allowed")
        self.assertIsNone(c.NoRedirect().redirect_request(None,None,302,None,None,"https://example.invalid"))
        with self.assertRaises(ValueError):c.FixedPublicGet("13/other")

    def test_bounded_event_file(self):
        with patch.object(c.Path,"open",return_value=io.BytesIO(b"x"*(c.MAX_EVENT+1))):
            with self.assertRaises(ValueError):c.load_event("fixture-event.json")
        # Invalid event is rejected before any GET constructor.
        e,v=fixture();e["action"]="edited"
        with patch.object(c,"FixedPublicGet",side_effect=AssertionError("network")):
            self.assertEqual(c.observe(e,v,NOW)["state"],"BLOCKED")

    def test_blocked_exit_and_runner_guard(self):
        for reason in ("fixture","network_unavailable","expired_or_future_request","event_unavailable"):
            result=c.blocked(reason)
            self.assertFalse(result["advisoryFactCollectionSucceeded"])
            self.assertEqual(c.report_exit_code(result),1)
        # Even complete advisory observations never imply a successful gate.
        self.assertEqual(c.report_exit_code({**c.blocked("execution_authority_not_established"),
                                            "advisoryFactCollectionSucceeded":True}),1)
        workflow=Path(__file__).resolve().parents[3]/".github/workflows/prp581-owner-evidence-readonly-review.yml"
        text=workflow.read_text()
        for marker in ("fromJSON(github.event.issue.body).landing == github.sha","github.event.issue.locked == false",
                       "!github.event.issue.pull_request"):
            self.assertIn(marker,text)
            self.assertLess(text.index(marker),text.index("runs-on:"))
