"""Integrated disposable controller review. No live adapters or real authority."""
import fcntl
import hashlib
import hmac
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path

KEY = b'public-review-key-not-for-deployment'
PLANS = {'R02': ('ORIGINAL/RUNNING', 'CLOSED/RUNNING'),
         'R03': ('CLOSED/RUNNING', 'CLOSED/STOPPED'),
         'COMP': ('CLOSED/RUNNING', 'ORIGINAL/RUNNING')}
ACTIVE = ('ARMED', 'INTENT', 'ROLLBACK')


def encode(x):
    return json.dumps(x, sort_keys=True, separators=(',', ':'))


def mac(domain, x):
    return hmac.new(KEY, (domain + '\0' + encode(x)).encode(), hashlib.sha256).hexdigest()


def db(path):
    c = sqlite3.connect(path, isolation_level=None, timeout=5)
    c.execute('PRAGMA synchronous=FULL')
    return c


class Controller:
    def __init__(self, root):
        self.root = Path(root)
        self.g = db(self.root / 'guard.db')
        self.t = db(self.root / 'target.db')
        self.g.executescript('CREATE TABLE IF NOT EXISTS tx(op TEXT PRIMARY KEY, nonce TEXT UNIQUE, permit TEXT, sig TEXT, phase TEXT); CREATE TABLE IF NOT EXISTS journal(seq INTEGER PRIMARY KEY, body TEXT, sig TEXT);')
        self.t.execute('CREATE TABLE IF NOT EXISTS target(id INTEGER PRIMARY KEY, identity TEXT, value TEXT, writes INTEGER)')
        self.t.execute("INSERT OR IGNORE INTO target VALUES(1,'fixture','ORIGINAL/RUNNING',0)")

    def close(self):
        self.g.close(); self.t.close()

    @contextmanager
    def locked(self):
        with open(self.root / 'execution.lock', 'a+b') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            self.verify()
            yield

    def observed(self):
        return self.t.execute('SELECT identity,value,writes FROM target WHERE id=1').fetchone()

    def phase(self, op):
        row = self.g.execute('SELECT phase FROM tx WHERE op=?', (op,)).fetchone()
        return row[0] if row else None

    def verify(self):
        prev = 'GENESIS'; states = {}; nonces = set(); permits = {}
        for expected, (n, raw, sig) in enumerate(self.g.execute('SELECT seq,body,sig FROM journal ORDER BY seq'), 1):
            b = json.loads(raw)
            if n != expected or b['prev'] != prev or not hmac.compare_digest(sig, mac('receipt', b)):
                raise ValueError('JOURNAL')
            op, phase = b['op'], b['phase']
            permit_sig = b.get('permit_sig')
            if type(permit_sig) is not str or not permit_sig or (op in permits and permits[op] != permit_sig):
                raise ValueError('PERMIT_BINDING')
            permits[op] = permit_sig
            before = states.get(op)
            allowed = {None: ('ARMED',), 'ARMED': ('INTENT','ROLLBACK'), 'INTENT': ('COMMITTED','ROLLBACK'), 'ROLLBACK': ('ROLLED_BACK','INCIDENT')}
            if phase not in allowed.get(before, ()):
                raise ValueError('TRANSITION')
            states[op] = phase; prev = sig
        for op, nonce, raw, sig, phase in self.g.execute('SELECT * FROM tx'):
            p = json.loads(raw)
            if p['op'] != op or p['nonce'] != nonce or nonce in nonces or phase != states.pop(op, None) or not hmac.compare_digest(sig, mac('permit', p)):
                raise ValueError('CUSTODY')
            if not hmac.compare_digest(sig, permits.pop(op, '')):
                raise ValueError('PERMIT_BINDING')
            nonces.add(nonce)
        if states or permits:
            raise ValueError('MISSING_TX')

    def record(self, op, phase):
        row = self.g.execute('SELECT sig FROM journal ORDER BY seq DESC LIMIT 1').fetchone()
        permit_sig = self.g.execute('SELECT sig FROM tx WHERE op=?', (op,)).fetchone()[0]
        b = dict(op=op, phase=phase, permit_sig=permit_sig, observed=self.observed(), prev=row[0] if row else 'GENESIS')
        self.g.execute('UPDATE tx SET phase=? WHERE op=?', (phase,op))
        self.g.execute('INSERT INTO journal(body,sig) VALUES(?,?)', (encode(b),mac('receipt',b)))

    @contextmanager
    def transaction(self):
        self.g.execute('BEGIN IMMEDIATE')
        try:
            yield
            self.g.commit()
        except BaseException:
            self.g.rollback(); raise

    def reserve(self, p, sig, now):
        with self.locked(), self.transaction():
            op = p['op']
            if set(p) != {'op','nonce','target','deadline','policy'} or op not in PLANS or p['target'] != 'fixture' or p['policy'] != 'review-v1' or type(p['deadline']) is not int or not now < p['deadline'] <= now+300 or not hmac.compare_digest(sig,mac('permit',p)):
                raise ValueError('PERMIT')
            if self.g.execute("SELECT 1 FROM tx WHERE phase IN ('ARMED','INTENT','ROLLBACK','INCIDENT')").fetchone():
                raise ValueError('BUSY')
            if op != 'R02' and self.phase('R02') != 'COMMITTED':
                raise ValueError('LINK')
            if op == 'R03' and self.phase('COMP') is not None:
                raise ValueError('COMPENSATED')
            if op == 'COMP' and self.phase('R03') not in (None,'ROLLED_BACK'):
                raise ValueError('RUNTIME')
            if self.observed()[:2] != ('fixture', PLANS[op][0]):
                raise ValueError('DRIFT')
            self.g.execute('INSERT INTO tx VALUES(?,?,?,?,?)',(op,p['nonce'],encode(p),sig,'ARMED'))
            self.record(op,'ARMED')

    def deadline(self, op):
        return json.loads(self.g.execute('SELECT permit FROM tx WHERE op=?',(op,)).fetchone()[0])['deadline']

    def mutate(self, before, after):
        if self.t.execute('UPDATE target SET value=?,writes=writes+1 WHERE id=1 AND identity=? AND value=?',(after,'fixture',before)).rowcount != 1:
            raise ValueError('DRIFT')

    def effect(self, op, now, crash=False):
        with self.locked():
            if self.phase(op) != 'ARMED' or now >= self.deadline(op) or not (self.root/'primary.ok').is_file():
                raise ValueError('ADMISSION')
            before, after = PLANS[op]
            if self.observed()[:2] != ('fixture',before):
                raise ValueError('DRIFT')
            with self.transaction(): self.record(op,'INTENT')
            self.mutate(before,after)
            if crash: os._exit(17)

    def commit(self, op, now):
        with self.locked(), self.transaction():
            if self.phase(op) != 'INTENT' or now >= self.deadline(op) or not (self.root/'primary.ok').is_file() or self.observed()[:2] != ('fixture',PLANS[op][1]):
                raise ValueError('COMMIT')
            self.record(op,'COMMITTED')

    def recover(self, op, now, crash=False):
        with self.locked():
            phase = self.phase(op)
            if phase in ('COMMITTED','ROLLED_BACK','INCIDENT'): return
            if phase not in ACTIVE or now < self.deadline(op): raise ValueError('RECOVERY')
            if phase != 'ROLLBACK':
                with self.transaction(): self.record(op,'ROLLBACK')
            before, after = PLANS[op]
            identity, value, _ = self.observed()
            if identity != 'fixture' or value not in (before,after):
                with self.transaction(): self.record(op,'INCIDENT')
                return
            if value == after: self.mutate(after,before)
            if crash: os._exit(18)
            if self.observed()[:2] != ('fixture',before): raise ValueError('RESTORE')
            with self.transaction(): self.record(op,'ROLLED_BACK')


class Tests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.root=Path(self.tmp.name)
        (self.root/'primary.ok').touch(); self.c=Controller(self.root)

    def tearDown(self):
        self.c.close(); self.tmp.cleanup()

    def arm(self,op='R02',nonce=None):
        p=dict(op=op,nonce=nonce or op,target='fixture',deadline=200,policy='review-v1')
        self.c.reserve(p,mac('permit',p),100)

    def finish(self,op='R02'):
        self.arm(op); self.c.effect(op,101); self.c.commit(op,102)

    def child(self, mode, op='R02'):
        return subprocess.run([sys.executable,__file__,mode,str(self.root),op],timeout=10,capture_output=True).returncode

    def test_durable_intent_after_executor_exit(self):
        self.arm(); self.assertEqual(self.child('effect'),17)
        self.assertEqual(self.c.phase('R02'),'INTENT')
        self.assertEqual(self.c.observed()[1],'CLOSED/RUNNING')
        (self.root/'primary.ok').unlink()
        self.assertEqual(self.child('recover'),0)
        self.assertEqual(self.c.observed()[1:],('ORIGINAL/RUNNING',2))

    def test_watchdog_restart_after_rollback_effect(self):
        self.arm(); self.c.effect('R02',101)
        self.assertEqual(self.child('recover-crash'),18)
        self.assertEqual(self.c.phase('R02'),'ROLLBACK')
        self.assertEqual(self.child('recover'),0)
        self.assertEqual(self.c.phase('R02'),'ROLLED_BACK')
        self.assertEqual(self.c.observed()[3-1],2)

    def test_committed_preserved(self):
        self.finish(); self.assertEqual(self.child('recover'),0)
        self.assertEqual(self.c.observed()[1],'CLOSED/RUNNING')

    def test_r03_recovery_and_compensation(self):
        self.finish(); self.arm('R03'); self.c.effect('R03',101); self.c.recover('R03',200)
        self.assertEqual(self.c.phase('R02'),'COMMITTED')
        self.assertEqual(self.c.observed()[1],'CLOSED/RUNNING')
        self.finish('COMP'); self.assertEqual(self.c.observed()[1],'ORIGINAL/RUNNING')

    def test_compensation_blocked_stopped(self):
        self.finish(); self.finish('R03')
        with self.assertRaisesRegex(ValueError,'RUNTIME'): self.arm('COMP')

    def test_no_r03_after_compensation(self):
        self.finish(); self.finish('COMP')
        with self.assertRaisesRegex(ValueError,'COMPENSATED'): self.arm('R03')

    def test_cross_nonce(self):
        self.finish()
        with self.assertRaises(sqlite3.IntegrityError): self.arm('R03','R02')

    def test_unknown_state(self):
        self.arm(); self.c.effect('R02',101); self.c.t.execute("UPDATE target SET value='UNKNOWN'")
        self.c.recover('R02',200); self.assertEqual(self.c.phase('R02'),'INCIDENT')
        self.assertEqual(self.c.observed()[2],1)
        with self.assertRaisesRegex(ValueError,'BUSY'): self.arm('R03')

    def test_journal_tamper(self):
        self.arm(); self.c.g.execute("UPDATE journal SET sig='bad'")
        with self.assertRaisesRegex(ValueError,'JOURNAL'): self.c.effect('R02',101)

    def test_valid_alternate_permit_rejected(self):
        self.arm()
        p=dict(op='R02',nonce='alternate',target='fixture',deadline=250,policy='review-v1')
        self.c.g.execute('UPDATE tx SET nonce=?,permit=?,sig=? WHERE op=?',(p['nonce'],encode(p),mac('permit',p),'R02'))
        with self.assertRaisesRegex(ValueError,'PERMIT_BINDING'): self.c.verify()
        self.assertEqual(self.c.observed(),('fixture','ORIGINAL/RUNNING',0))

    def test_committed_permit_custody_rejected(self):
        self.finish()
        p=dict(op='R02',nonce='alternate',target='fixture',deadline=250,policy='review-v1')
        self.c.g.execute('UPDATE tx SET nonce=?,permit=?,sig=? WHERE op=?',(p['nonce'],encode(p),mac('permit',p),'R02'))
        with self.assertRaisesRegex(ValueError,'PERMIT_BINDING'): self.c.verify()
        self.assertEqual(self.c.observed(),('fixture','CLOSED/RUNNING',1))

    def test_primary_failure_and_late_commit(self):
        self.arm(); self.c.effect('R02',101); (self.root/'primary.ok').unlink()
        with self.assertRaisesRegex(ValueError,'COMMIT'): self.c.commit('R02',200)
        self.c.recover('R02',200); self.assertEqual(self.c.phase('R02'),'ROLLED_BACK')


if __name__=='__main__':
    if len(sys.argv)==4:
        mode,root,op=sys.argv[1:]; c=Controller(root)
        if mode=='effect': c.effect(op,101,True)
        elif mode in ('recover','recover-crash'): c.recover(op,200,mode=='recover-crash')
        else: raise SystemExit(3)
        c.close(); raise SystemExit(0)
    unittest.main(verbosity=2)
