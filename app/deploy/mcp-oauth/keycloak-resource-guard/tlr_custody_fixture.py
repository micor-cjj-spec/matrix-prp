"""Review-only signed custody / fake-target recovery fixture. Never install on a host."""
import hashlib
import hmac
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest

KEYS = {r: ('public-fixture:' + r).encode() for r in ('owner', 'executor', 'witness', 'watchdog', 'anchor')}
RULES = {
    'reserve': ('owner', 'ABSENT', 'RESERVED'),
    'intent': ('executor', 'RESERVED', 'IN_FLIGHT'),
    'commit': ('witness', 'IN_FLIGHT', 'COMMITTED'),
    'rollback': ('watchdog', 'IN_FLIGHT', 'ROLLBACK_REQUIRED'),
    'restored': ('witness', 'ROLLBACK_REQUIRED', 'ROLLED_BACK'),
    'incident': ('witness', 'ROLLBACK_REQUIRED', 'INCIDENT'),
}
FIELDS = set('id tx nonce target policy rev kind role deadline evidence'.split())
GENESIS = '0' * 64


def canonical(x):
    return json.dumps(x, sort_keys=True, separators=(',', ':'), ensure_ascii=True).encode()


def mac(role, domain, x):
    return hmac.new(KEYS[role], domain.encode() + b'\0' + canonical(x), hashlib.sha256).hexdigest()


def sign(e):
    return mac(e['role'], 'event-v1', e)


def digest(x):
    return hashlib.sha256(canonical(x)).hexdigest()


def open_db(path):
    db = sqlite3.connect(path, isolation_level=None, timeout=5)
    db.execute('PRAGMA synchronous=FULL')
    return db


class Anchor:
    """Separate synthetic witness store; not an external production trust service."""
    def __init__(self, path):
        self.db = open_db(path)
        self.db.execute('CREATE TABLE IF NOT EXISTS anchor(seq INTEGER PRIMARY KEY, head TEXT, signature TEXT)')
        self.db.execute('INSERT OR IGNORE INTO anchor VALUES(0,?,?)', (GENESIS, mac('anchor', 'anchor-v1', [0, GENESIS])))

    def head(self):
        n, d, s = self.db.execute('SELECT seq,head,signature FROM anchor ORDER BY seq DESC LIMIT 1').fetchone()
        if not hmac.compare_digest(s, mac('anchor', 'anchor-v1', [n,d])):
            raise ValueError('ANCHOR_SIGNATURE')
        return n,d

    def append(self, previous, head):
        self.db.execute('BEGIN IMMEDIATE')
        try:
            if self.head() != previous:
                raise ValueError('ANCHOR_CAS')
            n = previous[0] + 1
            self.db.execute('INSERT INTO anchor VALUES(?,?,?)', (n,head,mac('anchor','anchor-v1',[n,head])))
            self.db.commit()
        except BaseException:
            self.db.rollback()
            raise


class Ledger:
    def __init__(self, path, anchor, clock):
        self.db, self.anchor, self.clock = open_db(path), anchor, clock
        self.db.execute('CREATE TABLE IF NOT EXISTS receipts(seq INTEGER PRIMARY KEY, envelope TEXT NOT NULL, signature TEXT NOT NULL, observed INTEGER NOT NULL, prev TEXT NOT NULL, head TEXT NOT NULL)')

    def derive(self, rows):
        phase, prev, binding, ids = 'ABSENT', GENESIS, None, set()
        for expected, (n, raw, sig, observed, old, head) in enumerate(rows, 1):
            e = json.loads(raw)
            if set(e) != FIELDS or any(type(e[k]) is not str or not e[k] for k in FIELDS - {'rev','deadline'}) or any(type(e[k]) is not int for k in ('rev','deadline')) or type(observed) is not int:
                raise ValueError('SCHEMA')
            if e['kind'] not in RULES or e['role'] != RULES[e['kind']][0] or not hmac.compare_digest(sig,sign(e)):
                raise ValueError('EVENT_SIGNATURE_ROLE')
            if (e['target'],e['policy']) != ('fixture:R02','review-only-v1') or n != expected or old != prev or e['rev'] != n-1 or e['id'] in ids:
                raise ValueError('BINDING_SEQUENCE')
            current = tuple(e[k] for k in ('tx','nonce','target','policy','deadline'))
            if n == 1:
                binding = current
                if not observed < e['deadline'] <= observed + 300:
                    raise ValueError('DEADLINE')
            if binding != current:
                raise ValueError('BINDING')
            _, before, after = RULES[e['kind']]
            if phase != before:
                raise ValueError('PHASE')
            if e['kind'] in ('intent','commit') and observed >= e['deadline']:
                raise ValueError('EXPIRED')
            calculated = digest([n,e,sig,observed,prev])
            if calculated != head:
                raise ValueError('CHAIN')
            phase,prev = after,head
            ids.add(e['id'])
        return phase,len(rows),prev,binding

    def rows(self):
        return self.db.execute('SELECT seq,envelope,signature,observed,prev,head FROM receipts ORDER BY seq').fetchall()

    def verified(self):
        s = self.derive(self.rows())
        if self.anchor.head() != s[1:3]:
            raise ValueError('ANCHOR_DIVERGENCE')
        return s

    def append(self, e, sig, fail_anchor=False):
        self.db.execute('BEGIN IMMEDIATE')
        try:
            phase,n,prev,_ = self.verified()
            observed = self.clock()
            row = (n+1,canonical(e).decode(),sig,observed,prev,digest([n+1,e,sig,observed,prev]))
            self.derive(self.rows()+[row])
            self.db.execute('INSERT INTO receipts VALUES(?,?,?,?,?,?)',row)
            self.db.commit()
        except BaseException:
            self.db.rollback()
            raise
        # A failed/ambiguous anchor append is never repaired automatically or allowed to authorize effects.
        if fail_anchor:
            raise RuntimeError('SIMULATED_ANCHOR_FAILURE')
        self.anchor.append((n,prev),row[-1])
        return self.verified()


class FakeTarget:
    """Fixed disposable SQLite value only; no Docker, Nginx or host access."""
    def __init__(self, path):
        self.db = open_db(path)
        self.db.execute('CREATE TABLE IF NOT EXISTS target(id INTEGER PRIMARY KEY, value TEXT, writes INTEGER)')
        self.db.execute("INSERT OR IGNORE INTO target VALUES(1,'ORIGINAL',0)")

    def read(self):
        return self.db.execute('SELECT value,writes FROM target WHERE id=1').fetchone()

    def apply(self, expected, value):
        c = self.db.execute('UPDATE target SET value=?, writes=writes+1 WHERE id=1 AND value=?',(value,expected))
        if c.rowcount != 1:
            raise ValueError('TARGET_DRIFT')


def recover(ledger, target, emit):
    phase,_,_,_ = ledger.verified()
    value,_ = target.read()
    if phase == 'IN_FLIGHT':
        emit('rollback')
    elif phase != 'ROLLBACK_REQUIRED':
        raise ValueError('RECOVERY_PHASE')
    if value == 'CANDIDATE':
        target.apply('CANDIDATE','ORIGINAL')
    elif value != 'ORIGINAL':
        emit('incident')
        raise ValueError('UNKNOWN_TARGET')
    if target.read()[0] != 'ORIGINAL':
        raise ValueError('RESTORE_NOT_VERIFIED')
    emit('restored')


class Tests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.p = Path(self.tmp.name)
        self.anchor = Anchor(self.p/'anchor.sqlite'); self.ledger = Ledger(self.p/'ledger.sqlite',self.anchor,lambda:100)
        self.target = FakeTarget(self.p/'target.sqlite')

    def tearDown(self):
        for x in (self.anchor,self.ledger,self.target): x.db.close()
        self.tmp.cleanup()

    def event(self, kind, rev, **kw):
        return dict(id=f'e{rev}',tx='t1',nonce='n1',target='fixture:R02',policy='review-only-v1',rev=rev,kind=kind,role=RULES[kind][0],deadline=200,evidence='fixture-only') | kw

    def emit(self, kind, **kw):
        e = self.event(kind,self.ledger.verified()[1],**kw)
        return self.ledger.append(e,sign(e))

    def intent(self):
        self.emit('reserve'); self.emit('intent')

    def test_custody_and_anchor(self):
        self.intent(); self.emit('commit')
        self.assertEqual(self.ledger.verified()[0],'COMMITTED')
        self.assertEqual(len(self.ledger.rows()),3)
        self.assertEqual(json.loads(self.ledger.rows()[1][1])['role'],'executor')

    def test_event_tampering(self):
        self.intent(); self.ledger.db.execute("UPDATE receipts SET envelope=replace(envelope,'fixture-only','changed') WHERE seq=2")
        with self.assertRaisesRegex(ValueError,'EVENT_SIGNATURE_ROLE'): self.ledger.verified()

    def test_anchor_truncation_detected(self):
        self.intent(); self.ledger.db.execute('DELETE FROM receipts WHERE seq=2')
        with self.assertRaisesRegex(ValueError,'ANCHOR_DIVERGENCE'): self.ledger.verified()

    def test_anchor_signature(self):
        self.emit('reserve'); self.anchor.db.execute("UPDATE anchor SET signature='bad' WHERE seq=1")
        with self.assertRaisesRegex(ValueError,'ANCHOR_SIGNATURE'): self.ledger.verified()

    def test_failed_anchor_blocks_recovery_and_effect(self):
        self.emit('reserve'); e=self.event('intent',1)
        with self.assertRaisesRegex(RuntimeError,'SIMULATED_ANCHOR_FAILURE'): self.ledger.append(e,sign(e),fail_anchor=True)
        with self.assertRaisesRegex(ValueError,'ANCHOR_DIVERGENCE'): recover(self.ledger,self.target,self.emit)
        self.assertEqual(self.target.read(),('ORIGINAL',0))

    def test_deadline(self):
        self.intent(); self.ledger.clock=lambda:200
        with self.assertRaisesRegex(ValueError,'EXPIRED'): self.emit('commit')

    def test_crash_before_effect(self):
        self.intent(); recover(self.ledger,self.target,self.emit)
        self.assertEqual(self.target.read(),('ORIGINAL',0))
        self.assertEqual(self.ledger.verified()[0],'ROLLED_BACK')

    def test_process_exit_after_effect(self):
        self.intent()
        child=subprocess.run([sys.executable,__file__,'--fake-crash',str(self.p)],capture_output=True,timeout=5)
        self.assertEqual(child.returncode,17,child.stderr)
        self.assertEqual(self.target.read(),('CANDIDATE',1))
        recover(self.ledger,self.target,self.emit)
        self.assertEqual(self.target.read(),('ORIGINAL',2))
        self.assertEqual(self.ledger.verified()[0],'ROLLED_BACK')

    def test_recover_after_rollback_intent(self):
        self.intent(); self.target.apply('ORIGINAL','CANDIDATE'); self.emit('rollback')
        recover(self.ledger,self.target,self.emit)
        self.assertEqual(self.target.read(),('ORIGINAL',2))

    def test_unknown_target_incident(self):
        self.intent(); self.target.apply('ORIGINAL','UNKNOWN')
        with self.assertRaisesRegex(ValueError,'UNKNOWN_TARGET'): recover(self.ledger,self.target,self.emit)
        self.assertEqual(self.target.read(),('UNKNOWN',1))
        self.assertEqual(self.ledger.verified()[0],'INCIDENT')

    def test_committed_not_rolled_back(self):
        self.intent(); self.target.apply('ORIGINAL','CANDIDATE'); self.emit('commit')
        with self.assertRaisesRegex(ValueError,'RECOVERY_PHASE'): recover(self.ledger,self.target,self.emit)
        self.assertEqual(self.target.read(),('CANDIDATE',1))


if __name__ == '__main__':
    if len(sys.argv)==3 and sys.argv[1]=='--fake-crash':
        p=Path(sys.argv[2]); a=Anchor(p/'anchor.sqlite'); l=Ledger(p/'ledger.sqlite',a,lambda:100)
        if l.verified()[0]!='IN_FLIGHT': raise SystemExit(3)
        FakeTarget(p/'target.sqlite').apply('ORIGINAL','CANDIDATE'); os._exit(17)
    unittest.main(verbosity=2)
