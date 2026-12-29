import datetime as dt
import json
import unittest
from unittest.mock import patch

import health


class HealthChecks(unittest.TestCase):
    def setUp(self):
        self.now = 1800000000
        self.ctx = health.binding("a"*40, "123", "1")
        self.base = dict(**self.ctx, **health.STATUS, role="read", observed=self.now,
                         serviceTimeMs=self.now * 1000)
        self.second = dict(self.base, role="review", serviceTimeMs=(self.now+1)*1000,
                           observed=self.now+1)
        self.sample = dict(code="SUCCESS", data=dict(service="matrix-prp-backend", status="UP",
                          apiContract="phase-1-runtime-api", time=dt.datetime.fromtimestamp(
                              self.now, dt.timezone.utc).isoformat(), private="must not leave"))
    def combine(self, **changes):
        return health.receipt(health.encode(dict(self.base, **changes)),
                              health.encode(self.second), self.ctx, self.now+2)

    def test_exact_healthy_observation(self):
        self.assertEqual(json.loads(self.combine())["decision"], "verified")
        self.assertEqual(health.validate_body(health.encode(self.sample), self.now),
                         self.now*1000)

    def test_wrong_run_role_target_or_extra_fields(self):
        for change in (dict(run="0"), dict(attempt="2"), dict(role="review"),
                       dict(commit="b"*40), dict(target="production"), dict(status="DOWN"),
                       dict(http=200.0), dict(secret="forbidden"), dict(observed=True)):
            with self.assertRaises(ValueError):
                self.combine(**change)

    def test_stale_or_replayed(self):
        for value in (self.second["serviceTimeMs"], self.now*1000+3000):
            with self.assertRaises(ValueError):
                self.combine(serviceTimeMs=value)
        with self.assertRaises(ValueError):
            self.combine(observed=self.now-601, serviceTimeMs=(self.now-601)*1000)
        with self.assertRaises(ValueError):
            health.validate_body(health.encode(self.sample), self.now+100)

    def test_malformed_or_ambiguous(self):
        for raw in (b"{}", b'{"code":"SUCCESS","code":"FAIL"}', b'x'*8193):
            with self.assertRaises(ValueError):
                health.validate_body(raw, self.now)
        self.sample["data"]["service"] = "other"
        with self.assertRaises(ValueError):
            health.validate_body(health.encode(self.sample), self.now)

    def test_no_follow_or_auth_and_redaction(self):
        with patch.object(health.http.client, "HTTPSConnection") as client, \
             patch.object(health.time, "time", return_value=self.now):
            connection = client.return_value
            r = connection.getresponse.return_value.__enter__.return_value
            r.status = 302
            with self.assertRaises(ValueError):
                health.observe("read", self.ctx)
            connection.request.assert_called_once_with("GET", "/api/health",
                headers={"Accept": "application/json", "Cache-Control": "no-cache, no-store"})
            r.read.assert_not_called()
            r.status = 200
            r.getheader.return_value = None
            r.headers.get_content_type.return_value = "application/json"
            r.read.return_value = health.encode(self.sample)
            self.assertEqual(health.observe("read", self.ctx), self.base)
            r.read.assert_called_once_with(8193)

    def test_unknown_origin_blocks_network(self):
        with patch.object(health.Path, "read_text", return_value='const target="https://invalid.invalid";'), \
             patch.object(health.http.client, "HTTPSConnection") as client:
            with self.assertRaises(ValueError):
                health.observe("read", self.ctx)
            client.assert_not_called()


if __name__ == "__main__":
    unittest.main()
