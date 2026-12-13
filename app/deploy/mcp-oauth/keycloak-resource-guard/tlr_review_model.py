"""Review-only T-LR transition oracle, not an admission or execution controller.

The model has no host/network/filesystem operation interface, no real target
identities or trust anchor, and cannot issue an approval. It encodes the
R02/R03 linked-transaction boundary, not the full B2 or #552 OAuth gate.
"""
from dataclasses import dataclass, replace
import unittest


@dataclass(frozen=True)
class State:
    r02: str = "ABSENT"
    r03: str = "ABSENT"
    legacy_route: str = "ORIGINAL"
    runtime: str = "RUNNING"
    incident: bool = False


def step(s, event):
    """Pure transition oracle. Events are synthetic, not verified evidence."""
    if s.incident:
        raise ValueError("UNRESOLVED_INCIDENT")
    if event == "R02_RESERVE" and s.r02 == "ABSENT" and s.r03 == "ABSENT":
        return replace(s, r02="RESERVED")
    if event == "R02_COMMIT_VERIFIED" and s.r02 == "RESERVED":
        return replace(s, r02="COMMITTED", legacy_route="FAIL_CLOSED")
    if event == "R02_RESTORE_VERIFIED" and s.r02 == "RESERVED":
        return replace(s, r02="ROLLED_BACK", legacy_route="ORIGINAL")
    if event == "R03_RESERVE" and s.r02 == "COMMITTED" and s.r03 == "ABSENT" and s.legacy_route == "FAIL_CLOSED":
        return replace(s, r03="RESERVED")
    if event == "R03_STOP_VERIFIED" and s.r03 == "RESERVED":
        return replace(s, r03="COMMITTED", runtime="STOPPED")
    if event == "R03_RESTART_VERIFIED" and s.r03 == "RESERVED":
        return replace(s, r03="ROLLED_BACK", runtime="RUNNING")
    if event == "R03_RESTART_UNCERTAIN" and s.r03 == "RESERVED":
        return replace(s, r03="RECOVERY_REQUIRED", runtime="UNKNOWN", incident=True)
    if event == "R02_LINKED_COMPENSATION_VERIFIED" and s.r02 == "COMMITTED" and s.r03 in ("ABSENT", "ROLLED_BACK") and s.runtime == "RUNNING":
        return replace(s, r02="COMPENSATED", legacy_route="ORIGINAL")
    raise ValueError("INVALID_TRANSITION")


def uat_admission(mem_available_mib):
    """Resource arithmetic only; never an authorization or recovery receipt."""
    return type(mem_available_mib) is int and mem_available_mib >= 3456


class ReviewTests(unittest.TestCase):
    def ready(self):
        return step(step(State(), "R02_RESERVE"), "R02_COMMIT_VERIFIED")

    def test_r03_needs_r02_commit(self):
        for s in (State(), step(State(), "R02_RESERVE")):
            with self.assertRaises(ValueError):
                step(s, "R03_RESERVE")

    def test_failed_r03_keeps_r02(self):
        s = step(step(self.ready(), "R03_RESERVE"), "R03_RESTART_VERIFIED")
        self.assertEqual((s.r02, s.legacy_route, s.runtime), ("COMMITTED", "FAIL_CLOSED", "RUNNING"))

    def test_uncertain_restart_blocks_all(self):
        s = step(step(self.ready(), "R03_RESERVE"), "R03_RESTART_UNCERTAIN")
        self.assertTrue(s.incident)
        self.assertEqual(s.legacy_route, "FAIL_CLOSED")
        with self.assertRaises(ValueError):
            step(s, "R02_LINKED_COMPENSATION_VERIFIED")

    def test_compensation_explicit(self):
        s = step(step(self.ready(), "R03_RESERVE"), "R03_RESTART_VERIFIED")
        self.assertEqual(step(s, "R02_LINKED_COMPENSATION_VERIFIED").legacy_route, "ORIGINAL")

    def test_stopped_cannot_reexpose(self):
        s = step(step(self.ready(), "R03_RESERVE"), "R03_STOP_VERIFIED")
        with self.assertRaises(ValueError):
            step(s, "R02_LINKED_COMPENSATION_VERIFIED")

    def test_g00_does_not_undo_retirement(self):
        s = step(step(self.ready(), "R03_RESERVE"), "R03_STOP_VERIFIED")
        self.assertFalse(uat_admission(3061))
        self.assertFalse(uat_admission(3455))
        self.assertTrue(uat_admission(3456))
        self.assertEqual(s.legacy_route, "FAIL_CLOSED")
        self.assertEqual(s.runtime, "STOPPED")

    def test_no_second_reservation(self):
        s = step(self.ready(), "R03_RESERVE")
        with self.assertRaises(ValueError):
            step(s, "R03_RESERVE")

    def test_uncommitted_route_restoration(self):
        s = step(step(State(), "R02_RESERVE"), "R02_RESTORE_VERIFIED")
        self.assertEqual((s.r02, s.legacy_route), ("ROLLED_BACK", "ORIGINAL"))
        with self.assertRaises(ValueError):
            step(s, "R03_RESERVE")


if __name__ == "__main__":
    unittest.main()
