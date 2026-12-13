"""Acquisition only: no network, credential, local state or dispatch."""
import unittest
import uuid
from unittest.mock import patch, Mock
from copy import deepcopy
from datetime import datetime, timezone

import host_event_source as s
from protocol import parse, InvalidJob
from host_task_transport import COMMAND

class EventSourceTests(unittest.TestCase):
    def setUp(self):
        self.base = "https://" + s.API_HOST + s.API_PREFIX
        self.now = 1797094400
        stamp = datetime.fromtimestamp(self.now, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        self.issue = {"url":self.base+"/issues/506", "number":506, "state":"open"}
        self.comment = {"id":42,"url":self.base+"/issues/comments/42",
                        "issue_url":self.base+"/issues/506",
                        "user":{"login":"micor-cjj-spec","id":123868412,"type":"User"},
                        "author_association":"OWNER", "created_at":stamp,"updated_at":stamp,
                        "body":COMMAND+" "+str(uuid.uuid4())+" "+"a"*64+" "+"B"*24}

    def test_exact_id_and_minimal_shape(self):
        lookup=Mock(return_value=(self.issue,self.comment))
        with patch.object(s.os,"getuid",return_value=1000), patch.object(s.os,"geteuid",return_value=1000):
            event=parse(s.acquire_exact(42,lambda:self.now,lookup))
        lookup.assert_called_once_with(506,42)
        self.assertEqual(event["sender"],self.comment["user"])
        self.assertEqual(event["comment"]["body"],self.comment["body"])
        self.assertEqual(set(event),{"action","repository","issue","sender","comment"})

    def test_root_denied_before_network(self):
        lookup=Mock()
        with patch.object(s.os,"getuid",return_value=0), patch.object(s.os,"geteuid",return_value=0):
            with self.assertRaises(InvalidJob):
                s.acquire_exact(42,lambda:self.now,lookup)
        lookup.assert_not_called()

    def test_wrong_owner_namespace_route_and_id(self):
        for key,value in (("user",{"id":9}),("author_association","MEMBER"),
                          ("body","/prp-remote-v11-approve example"),
                          ("issue_url",self.base+"/issues/277"),
                          ("id",43),("url",self.base+"/issues/comments/43")):
            c=deepcopy(self.comment)
            c[key]=value
            with self.subTest(key=key), self.assertRaises(InvalidJob):
                s.project_event(self.issue,c,42,self.now)

    def test_stale_and_edited_denied(self):
        with self.assertRaises(InvalidJob):
            s.project_event(self.issue,self.comment,42,self.now+301)
        c=deepcopy(self.comment)
        c["updated_at"]="2026-12-13T00:00:00Z"
        with self.assertRaises(InvalidJob):
            s.project_event(self.issue,c,42,self.now)

    def test_closed_issue_and_pr_denied(self):
        for change in ({"state":"closed"},{"pull_request":{}},{"number":277}):
            issue=dict(self.issue,**change)
            with self.assertRaises(InvalidJob):
                s.project_event(issue,self.comment,42,self.now)

if __name__=="__main__":
    unittest.main()
