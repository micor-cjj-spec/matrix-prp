import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

import staging_receipt_replay_rehearsal as ledger


def batch(prefix="test", offset=0):
    return [(f"{prefix}-nonce-{n:08d}", "sha256:" + f"{n:064x}")
            for n in range(offset, offset + 6)]


class ReplayTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix=ledger.PREFIX)
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        ledger.create(self.root)

    def reserve(self, rows=None, now=100):
        return ledger.reserve(self.root, batch() if rows is None else rows, now)

    def test_no_authority(self):
        result = self.reserve()
        self.assertEqual(result["reserved"], 6)
        self.assertTrue(all(v is False for k,v in result.items()
                            if k not in {"state", "reserved"}))

    def test_reopen_and_changed_digest_replay(self):
        self.reserve()
        other = [(n, "sha256:" + "f"*64) for n,_ in batch()]
        with self.assertRaisesRegex(ValueError, "NONCE_REPLAY"):
            self.reserve(other, 101)

    def test_partial_overlap_is_atomic(self):
        self.reserve()
        fresh = batch("fresh")
        with self.assertRaisesRegex(ValueError, "NONCE_REPLAY"):
            self.reserve(fresh[:5]+batch()[:1], 101)
        self.reserve(fresh, 101)

    def test_duplicate_and_malformed(self):
        for rows in (batch()[:5]+batch()[:1], batch()[:5],
                     batch()[:5]+[("short", "bad")]):
            with self.assertRaises(ValueError):
                self.reserve(rows)
        self.reserve()

    def test_concurrent_one_winner(self):
        def attempt(_):
            try:
                self.reserve()
                return "win"
            except ValueError as e:
                return str(e)
        with ThreadPoolExecutor(max_workers=8) as pool:
            outcomes = list(pool.map(attempt, range(8)))
        self.assertEqual(outcomes.count("win"), 1)
        self.assertEqual(outcomes.count("NONCE_REPLAY"), 7)

    def test_cross_process_one_winner(self):
        code = ("import sys, staging_receipt_replay_rehearsal as l; "
                "from test_staging_receipt_replay_rehearsal import batch; "
                "\ntry: l.reserve(sys.argv[1],batch(),100)"
                "\nexcept ValueError as e: sys.exit(23 if str(e)=='NONCE_REPLAY' else 24)")
        procs = [subprocess.Popen([sys.executable,"-c",code,str(self.root)])
                 for _ in range(4)]
        codes = [p.wait(timeout=10) for p in procs]
        self.assertEqual(sorted(codes), [0,23,23,23])

    def test_process_exit_rolls_back(self):
        code = ('import sqlite3,os,sys; d=sqlite3.connect(sys.argv[1]);'
                'd.execute("BEGIN IMMEDIATE");'
                'd.execute("INSERT INTO consumed VALUES (?,?)",(sys.argv[2],sys.argv[3]));'
                'os._exit(19)')
        p = subprocess.run([sys.executable,"-c",code,str(self.root/ledger.NAME),*batch()[0]])
        self.assertEqual(p.returncode, 19)
        self.reserve()

    def test_rewound_clock_and_capacity(self):
        self.reserve(now=101)
        with self.assertRaisesRegex(ValueError, "CLOCK_REWOUND"):
            self.reserve(batch("fresh"), 100)
        with patch.object(ledger, "MAX_ROWS", 6):
            with self.assertRaisesRegex(ValueError, "LEDGER_FULL"):
                self.reserve(batch("fresh"), 102)
        self.reserve(batch("fresh"), 102)

    def test_missing_and_duplicate_creation(self):
        with self.assertRaises(FileExistsError):
            ledger.create(self.root)
        (self.root/ledger.NAME).unlink()
        with self.assertRaises(FileNotFoundError):
            self.reserve()

    def test_symlink_public_file_rejected(self):
        path = self.root/ledger.NAME
        path.chmod(0o644)
        with self.assertRaisesRegex(ValueError, "INVALID_REHEARSAL_FILE"):
            self.reserve()
        path.unlink()
        target = self.root/"other"
        target.touch(mode=0o600)
        path.symlink_to(target)
        with self.assertRaisesRegex(ValueError, "INVALID_REHEARSAL_FILE"):
            self.reserve()


if __name__ == "__main__":
    unittest.main()
