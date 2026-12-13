"""Focused tests of default-off dispatch; no services, credentials or host changes."""
import contextlib
import json
import unittest
from unittest.mock import patch
import scheduler as s


class SchedulerTests(unittest.TestCase):
    def test_lease(self):
        def raw(a, b):
            return json.dumps({"version": 1, "issuedAt": a, "expiresAt": b}).encode()
        self.assertTrue(s.valid_lease(raw(100, 200), 150))
        for a, b, now in ((100, 200, 200), (100, 200, 99),
                          (100, 100, 100), (100, 86501, 150)):
            self.assertFalse(s.valid_lease(raw(a, b), now))
        self.assertFalse(s.valid_lease(b'{"version":1,"version":1,"issuedAt":100,"expiresAt":200}', 150))
        self.assertFalse(s.valid_lease(raw(True, 200), 150))

    def run_dispatch(self, *, enabled=(True, True), lock=True, idle=True, pending=True,
                     pins=True, accounts=True):
        with patch.object(s, "enabled", side_effect=enabled), \
             patch.object(s, "maintenance_lock", return_value=contextlib.nullcontext(lock)), \
             patch.object(s, "runtime_pins", return_value=pins), \
             patch.object(s, "accounts_idle", return_value=accounts), \
             patch.object(s, "units_idle", return_value=idle), \
             patch.object(s, "selector", return_value=pending), \
             patch.object(s, "cmd") as command:
            value = s.dispatch_once()
            return value, command

    def test_disabled(self):
        value, command = self.run_dispatch(enabled=(False,))
        self.assertEqual(value, "DISABLED")
        command.assert_not_called()

    def test_lock_busy(self):
        value, command = self.run_dispatch(lock=False)
        self.assertEqual(value, "BUSY")
        command.assert_not_called()

    def test_units_busy(self):
        value, command = self.run_dispatch(idle=False)
        self.assertEqual(value, "BUSY")
        command.assert_not_called()

    def test_runtime_drift(self):
        value, command = self.run_dispatch(pins=False)
        self.assertEqual(value, "RUNTIME_DRIFT")
        command.assert_not_called()

    def test_accounts_busy(self):
        value, command = self.run_dispatch(accounts=False)
        self.assertEqual(value, "BUSY")
        command.assert_not_called()

    def test_no_eligible_job(self):
        value, command = self.run_dispatch(pending=False)
        self.assertEqual(value, "IDLE")
        command.assert_not_called()

    def test_revoked_before_dispatch(self):
        value, command = self.run_dispatch(enabled=(True, False))
        self.assertEqual(value, "DISABLED_OR_BUSY")
        command.assert_not_called()

    def test_only_fixed_handoff(self):
        value, command = self.run_dispatch()
        self.assertEqual(value, "HANDOFF_INVOKED")
        command.assert_called_once_with("/usr/bin/systemctl", "start", s.HANDOFF, timeout=270)


if __name__ == "__main__":
    unittest.main()
