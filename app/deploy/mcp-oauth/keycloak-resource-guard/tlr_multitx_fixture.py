"""Review-only synthetic multi-transaction ledger. No host operations or real authority."""
import hashlib
import hmac
import json
import sqlite3
import tempfile
import threading
import unittest
from pathlib import Path

KEYS = {r: ('fixture-only:' + r).encode() for r in ('owner', 'executor', 'witness', 'watchdog')}
RULES = {
    'reserve': ('owner', 'ABSENT', 'RESERVED'),
    'intent': ('executor', 'RESERVED', 'IN_FLIGHT'),
    'verify': ('witness', 'IN_FLIGHT', 'VERIFIED'),
    'commit': ('witness', 'VERIFIED', 'COMMITTED'),
    'rollback': ('watchdog', None, 'ROLLBACK_REQUIRED'),
    'restored': ('witness', 'ROLLBACK_REQUIRED', 'ROLLED_BACK'),
    'uncertain': ('witness', 'ROLLBACK_REQUIRED', 'INCIDENT'),
}
FIELDS = set('id tx nonce op target predecessor kind role rev deadline evidence'.split())
TARGETS = {'R02': 'fixture:route', 'R03': 'fixture:runtime', 'COMP': 'fixture:route'}


def canonical(obj):
    return json.dumps(obj, sort_keys=True, separators=(',', ':')).encode()


def sign(e):
    return hmac.new(KEYS[e['role']], b'TLR-MULTI-FIXTURE-v1\0' + canonical(e), hashlib.sha256).hexdigest()


class Ledger:
    def __init__(self, path, clock, revoked=()):
        self.clock, self.revoked = clock, frozenset(revoked)
        self.db = sqlite3.connect(path, isolation_level=None, timeout=5)
        self.db.execute('PRAGMA synchronous=FULL')
        self.db.executescript('''
        CREATE TABLE IF NOT EXISTS tx(id TEXT PRIMARY KEY, nonce TEXT UNIQUE, op TEXT UNIQUE, target TEXT, predecessor TEXT, phase TEXT, rev INTEGER, deadline INTEGER, digest TEXT);
        CREATE TABLE IF NOT EXISTS receipt(id TEXT PRIMARY KEY, tx TEXT, rev INTEGER, prev TEXT, digest TEXT UNIQUE, phase TEXT, UNIQUE(tx,rev));
        ''')

    def close(self):
        self.db.close()

    def state(self, tx):
        return self.db.execute('SELECT phase,rev,digest FROM tx WHERE id=?', (tx,)).fetchone()

    def apply(self, e, signature):
        if set(e) != FIELDS or any(type(e[k]) is not str or not e[k] for k in FIELDS - {'rev','deadline','predecessor'}) or type(e['predecessor']) is not str or any(type(e[k]) is not int for k in ('rev','deadline')):
            raise ValueError('SCHEMA')
        if e['role'] not in KEYS or e['role'] in self.revoked or not hmac.compare_digest(sign(e), signature):
            raise ValueError('SIGNER')
        if TARGETS.get(e['op']) != e['target'] or e['kind'] not in RULES:
            raise ValueError('TARGET')
        role, before, after = RULES[e['kind']]
        if e['role'] != role:
            raise ValueError('ROLE')
        self.db.execute('BEGIN IMMEDIATE')
        try:
            now = self.clock()
            if type(now) is not int:
                raise ValueError('CLOCK')
            if self.db.execute('SELECT 1 FROM receipt WHERE id=?', (e['id'],)).fetchone():
                raise ValueError('REPLAY')
            if self.db.execute("SELECT 1 FROM tx WHERE phase='INCIDENT'").fetchone():
                raise ValueError('INCIDENT')
            row = self.db.execute('SELECT nonce,op,target,predecessor,phase,rev,deadline,digest FROM tx WHERE id=?', (e['tx'],)).fetchone()
            binding = (e['nonce'],e['op'],e['target'],e['predecessor'])
            if e['kind'] == 'reserve':
                if row or self.db.execute('SELECT 1 FROM tx WHERE nonce=? OR op=?', (e['nonce'],e['op'])).fetchone():
                    raise ValueError('REPLAY')
                if e['rev'] != 0 or not now < e['deadline'] <= now + 300:
                    raise ValueError('DEADLINE')
                if self.db.execute("SELECT 1 FROM tx WHERE phase IN ('RESERVED','IN_FLIGHT','VERIFIED','ROLLBACK_REQUIRED')").fetchone():
                    raise ValueError('BUSY')
                route = self.db.execute("SELECT phase,digest FROM tx WHERE op='R02'").fetchone()
                runtime = self.db.execute("SELECT phase,digest FROM tx WHERE op='R03'").fetchone()
                if e['op'] == 'R02' and e['predecessor'] != '':
                    raise ValueError('LINK')
                if e['op'] != 'R02' and route != ('COMMITTED',e['predecessor']):
                    raise ValueError('LINK')
                if e['op'] == 'R03' and self.db.execute("SELECT 1 FROM tx WHERE op='COMP'").fetchone():
                    raise ValueError('COMPENSATION')
                if e['op'] == 'COMP' and runtime is not None and runtime[0] != 'ROLLED_BACK':
                    raise ValueError('RUNTIME')
                phase, rev, prev = 'ABSENT', 0, 'GENESIS'
                self.db.execute('INSERT INTO tx VALUES(?,?,?,?,?,?,?,?,?)', (e['tx'],*binding,phase,rev,e['deadline'],prev))
            else:
                if not row or row[:4] != binding or row[6] != e['deadline']:
                    raise ValueError('BINDING')
                phase, rev, _, prev = row[4:]
                if rev != e['rev'] or (before is not None and phase != before):
                    raise ValueError('STALE')
                if e['kind'] == 'rollback' and phase not in ('RESERVED','IN_FLIGHT','VERIFIED'):
                    raise ValueError('STALE')
                if e['kind'] in ('intent','verify','commit') and now >= e['deadline']:
                    raise ValueError('EXPIRED')
            digest = hashlib.sha256(canonical([prev,e,after,now])).hexdigest()
            self.db.execute('INSERT INTO receipt VALUES(?,?,?,?,?,?)', (e['id'],e['tx'],rev+1,prev,digest,after))
            cur = self.db.execute('UPDATE tx SET phase=?,rev=?,digest=? WHERE id=? AND rev=?', (after,rev+1,digest,e['tx'],rev))
            if cur.rowcount != 1:
                raise ValueError('CAS')
            self.db.commit()
            return digest
        except BaseException:
            self.db.rollback()
            raise


class Tests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / 'db.sqlite'
        self.now = 100
        self.ledger = Ledger(self.path, lambda: self.now)

    def tearDown(self):
        self.ledger.close()
        self.tmp.cleanup()

    def event(self, kind='reserve', rev=0, op='R02', **kw):
        return dict(id=f'{op}:{kind}',tx=op,nonce='nonce:'+op,op=op,target=TARGETS[op],predecessor='',kind=kind,role=RULES[kind][0],rev=rev,deadline=200,evidence='synthetic-witness') | kw

    def apply(self, kind='reserve', rev=0, op='R02', **kw):
        e = self.event(kind,rev,op,**kw)
        return self.ledger.apply(e,sign(e))

    def route(self):
        self.apply(); self.apply('intent',1); self.apply('verify',2)
        return self.apply('commit',3)

    def test_cross_tx_nonce_and_event_replay(self):
        link = self.route()
        for kw in ({'nonce':'nonce:R02'},{'id':'R02:reserve'}):
            with self.assertRaisesRegex(ValueError,'REPLAY'):
                self.apply(op='R03',predecessor=link,**kw)

    def test_link_required(self):
        with self.assertRaisesRegex(ValueError,'LINK'):
            self.apply(op='R03')
        self.route()
        with self.assertRaisesRegex(ValueError,'LINK'):
            self.apply(op='R03',predecessor='wrong')

    def test_r03_rollback_does_not_undo_route(self):
        link = self.route()
        self.apply(op='R03',predecessor=link)
        self.apply('intent',1,'R03',predecessor=link)
        self.apply('rollback',2,'R03',predecessor=link)
        self.apply('restored',3,'R03',predecessor=link)
        self.assertEqual(self.ledger.state('R02'),('COMMITTED',4,link))
        self.apply(op='COMP',predecessor=link)

    def test_cannot_reexpose_stopped_runtime(self):
        link = self.route()
        for rev, kind in enumerate(('reserve','intent','verify','commit')):
            self.apply(kind,rev,'R03',predecessor=link)
        with self.assertRaisesRegex(ValueError,'RUNTIME'):
            self.apply(op='COMP',predecessor=link)

    def test_no_retirement_after_compensation(self):
        link = self.route()
        for rev, kind in enumerate(('reserve','intent','verify','commit')):
            self.apply(kind,rev,'COMP',predecessor=link)
        with self.assertRaisesRegex(ValueError,'COMPENSATION'):
            self.apply(op='R03',predecessor=link)

    def test_crash_reopen_and_incident(self):
        self.apply(); self.apply('intent',1)
        self.ledger.close(); self.ledger = Ledger(self.path,lambda:self.now)
        self.assertEqual(self.ledger.state('R02')[0],'IN_FLIGHT')
        self.apply('rollback',2); self.apply('uncertain',3)
        with self.assertRaisesRegex(ValueError,'INCIDENT'):
            self.apply(op='R03')

    def test_clock_inside_transaction(self):
        self.apply(); self.apply('intent',1); self.apply('verify',2)
        self.now=200
        with self.assertRaisesRegex(ValueError,'EXPIRED'):
            self.apply('commit',3)
        self.apply('rollback',3)

    def test_revoked_and_tampered_signer(self):
        e = self.event(); sig = sign(e); e['evidence']='changed'
        with self.assertRaisesRegex(ValueError,'SIGNER'):
            self.ledger.apply(e,sig)
        self.ledger.close(); self.ledger = Ledger(self.path,lambda:self.now,revoked=('owner',))
        with self.assertRaisesRegex(ValueError,'SIGNER'):
            self.apply()

    def test_concurrent_commit_watchdog(self):
        self.apply(); self.apply('intent',1); self.apply('verify',2)
        barrier=threading.Barrier(2); outcomes=[]
        def worker(kind):
            db=Ledger(self.path,lambda:100)
            e=self.event(kind,3)
            try:
                barrier.wait(timeout=5); db.apply(e,sign(e)); outcomes.append('WIN')
            except ValueError as err:
                outcomes.append(str(err))
            finally:
                db.close()
        threads=[threading.Thread(target=worker,args=(k,)) for k in ('commit','rollback')]
        for t in threads: t.start()
        for t in threads: t.join(10)
        self.assertEqual(sorted(outcomes),['STALE','WIN'])
        self.assertIn(self.ledger.state('R02')[0],('COMMITTED','ROLLBACK_REQUIRED'))
        self.assertEqual(self.ledger.db.execute('SELECT COUNT(*) FROM receipt').fetchone()[0],4)

    def test_strict_type_and_role(self):
        for kw, reason in (({'rev':False},'SCHEMA'),({'role':'executor'},'ROLE')):
            with self.assertRaisesRegex(ValueError,reason):
                self.apply(**kw)


if __name__ == '__main__':
    unittest.main(verbosity=2)
