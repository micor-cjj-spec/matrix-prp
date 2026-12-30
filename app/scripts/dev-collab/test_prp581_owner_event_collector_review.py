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
def stamped(t):
    return datetime.datetime.fromtimestamp(t,datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def fixture():
    user={"id":c.OWNER_ID,"login":"fixture-owner"}
    body={"schema":c.SCHEMA,"repository_id":c.REPO_ID,"pr":c.PR,"head":c.HEAD,
          "base":c.BASE,"tree":c.TREE,"scope":c.SCOPE,"revoked":False,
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
         "GITHUB_RUN_ATTEMPT":"1","GITHUB_SHA":c.BASE}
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
        self.reject(lambda e,v:v.__setitem__("GITHUB_SHA",c.HEAD))

    def test_wrong_issue_event_owner_scope(self):
        for field,val in (("state","closed"),("locked",True),("author_association","MEMBER"),("title","other"),("number",0),("id",0)):
            self.reject(lambda e,v,f=field,x=val:e["issue"].__setitem__(f,x))
        self.reject(lambda e,v:e["sender"].__setitem__("id",9))
        self.reject(lambda e,v:e["issue"]["user"].__setitem__("id",9))
        self.reject(lambda e,v:e["repository"].__setitem__("id",9))
        self.reject(lambda e,v:e.__setitem__("action","edited"))
        self.reject(lambda e,v:e["issue"].__setitem__("pull_request",{}))

    def test_schema_expiry_and_nonce(self):
        for key,val in (("head","wrong"),("base","wrong"),("tree","wrong"),("scope","execute"),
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

    def test_exact_candidate_scope_and_parents(self):
        commit={"sha":c.HEAD,"tree":{"sha":c.TREE},"parents":[{"sha":c.BASE}]}
        diff={"ahead_by":1,"behind_by":0,"total_commits":1,"base_commit":{"sha":c.BASE},"merge_base_commit":{"sha":c.BASE},
              "files":[{"filename":c.DOC,"sha":c.DOC_BLOB,"status":"added","additions":37,"deletions":0,"changes":37}]}
        self.assertTrue(c.exact_candidate(commit,diff))
        self.assertFalse(c.exact_candidate({**commit,"parents":[]},diff))
        self.assertFalse(c.exact_candidate(commit,{**diff,"files":[]}))
        self.assertFalse(c.exact_candidate(commit,{**diff,"files":[{**diff["files"][0],"sha":"wrong"}]}))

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
        for marker in (f"github.sha == '{c.BASE}'","github.event.issue.locked == false",
                       "!github.event.issue.pull_request"):
            self.assertIn(marker,text)
            self.assertLess(text.index(marker),text.index("runs-on:"))
