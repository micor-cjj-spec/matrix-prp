"""Acquisition only: no network, credential, local state or dispatch."""
import unittest
import uuid
from unittest.mock import patch, Mock, mock_open
from contextlib import contextmanager
from copy import deepcopy
from datetime import datetime, timezone

import host_event_source as s
from protocol import parse, InvalidJob
from host_task_transport import COMMAND


STATUS = b"""Name:   fixture
Uid:    1000 1000 1000 1000
Gid:    2000 2000 2000 2000
Groups:
CapInh: 0000000000000000
CapPrm: 0000000000000000
CapEff: 0000000000000000
CapBnd: 0000000000000000
CapAmb: 0000000000000000
NoNewPrivs: 1
"""


@contextmanager
def acquisition_identity(status=STATUS, uid=1000, euid=1000, gid=2000, egid=2000):
    # Replace only kernel inputs. Keep the packaged decision and lookup ordering.
    with patch.object(s.os, "getuid", return_value=uid), \
            patch.object(s.os, "geteuid", return_value=euid), \
            patch.object(s.os, "getgid", return_value=gid), \
            patch.object(s.os, "getegid", return_value=egid), \
            patch.object(s, "open", mock_open(read_data=status), create=True) as reader:
        yield reader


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
        with acquisition_identity() as reader:
            event=parse(s.acquire_exact(42,lambda:self.now,lookup))
        reader.assert_called_once_with("/proc/thread-self/status", "rb")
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

    def denied(self):
        lookup = Mock(side_effect=AssertionError("unexpected lookup"))
        with self.assertRaisesRegex(InvalidJob, "unprivileged acquisition required"):
            s.acquire_exact(42, lambda: self.now, lookup)
        lookup.assert_not_called()

    def test_primary_group_is_allowed(self):
        with acquisition_identity(STATUS.replace(b"Groups:", b"Groups: 2000")):
            self.assertTrue(s._restricted_identity())

    def test_root_group_and_mismatched_ids_denied_before_status_read(self):
        for ids in (dict(gid=0, egid=0), dict(uid=0), dict(euid=0),
                    dict(uid=1001), dict(gid=2001), dict(egid=2001)):
            with self.subTest(ids=ids), acquisition_identity(**ids) as reader:
                self.denied()
                reader.assert_not_called()

    def test_all_four_ids_and_supplementary_groups(self):
        for value in (b"1000", b"2000"):
            for pos in range(4):
                values = [value] * 4
                values[pos] = b"0"
                raw = STATUS.replace(b" ".join([value]*4), b" ".join(values))
                with self.subTest(value=value, pos=pos), acquisition_identity(raw):
                    self.denied()
        for groups in (b"0", b"2001", b"2000 2001"):
            with self.subTest(groups=groups), acquisition_identity(STATUS.replace(b"Groups:", b"Groups: "+groups)):
                self.denied()

    def test_all_capability_sets_and_no_new_privileges(self):
        for name in (b"CapInh", b"CapPrm", b"CapEff", b"CapBnd", b"CapAmb"):
            for value in (b"0000000000000001", b"8000000000000000", b"0", b"not-hex"):
                raw = STATUS.replace(name+b": 0000000000000000", name+b": "+value)
                with self.subTest(name=name, value=value), acquisition_identity(raw):
                    self.denied()
        with acquisition_identity(STATUS.replace(b"NoNewPrivs: 1", b"NoNewPrivs: 0")):
            self.denied()

    def test_unavailable_duplicate_truncated_and_oversized_status(self):
        with acquisition_identity() as reader:
            reader.side_effect = PermissionError
            self.denied()
        for raw in (b"", STATUS[:-1], STATUS.replace(b"Groups:\n", b""),
                    STATUS + b"Groups:\n", STATUS + b"NoNewPrivs: 1\n",
                    STATUS + b"X" * s._MAX_STATUS + b"\n"):
            with self.subTest(size=len(raw)), acquisition_identity(raw):
                self.denied()

    def test_status_is_rechecked_for_each_acquisition(self):
        lookup = Mock(return_value=(self.issue, self.comment))
        with acquisition_identity():
            s.acquire_exact(42, lambda: self.now, lookup)
        with acquisition_identity(STATUS.replace(b"Groups:", b"Groups: 0")):
            with self.assertRaises(InvalidJob):
                s.acquire_exact(42, lambda: self.now, lookup)
        lookup.assert_called_once_with(506, 42)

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
