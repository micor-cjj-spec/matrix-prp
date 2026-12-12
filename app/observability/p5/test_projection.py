import json
import unittest
from projection import project

class ProjectionTests(unittest.TestCase):
    def test_fixed_projection(self):
        raw = b'{"service":"backend","level":"INFO","event":"ready"}'
        self.assertEqual(project(raw), '{"event":"ready","level":"INFO","service":"backend"}')

    def test_reject_sensitive_and_unknown_fields(self):
        for key in ("authorization", "token", "cookie", "password", "jdbc", "message",
                    "health", "finance", "request", "url", "stacktrace", "user"):
            item = {"service":"backend", "level":"INFO", "event":"ready", key:"SYNTHETIC_SECRET"}
            self.assertIsNone(project(json.dumps(item).encode()), key)

    def test_reject_bad_values_and_syntax(self):
        cases = [
            b'{"service":"backend","level":"INFO","event":"raw secret"}',
            b'{"service":"backend","level":"INFO","event":"scrape_failed"}',
            b'{"service":"backend","level":"INFO","event":"ready","event":"startup"}',
            b'{"service":["backend"],"level":"INFO","event":"ready"}',
            b'{"service":"backend","level":"DEBUG","event":"ready"}',
            b'{"service":"backend","level":"INFO","event":"ready"} trailing',
            b'\xff', b'[]', b'null', b' ' * 4097, b'',
        ]
        for raw in cases:
            self.assertIsNone(project(raw))
