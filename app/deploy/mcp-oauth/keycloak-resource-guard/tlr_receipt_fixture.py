"""Disposable review fixture only. No production keys, authority or host actions."""
import hashlib
import hmac
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

KEYS = {role: ('synthetic-only-' + role).encode() for role in ('owner', 'witness', 'watchdog')}
RULES = {
    'RESERVE': ('owner', 'ABSENT', 'RESERVED'),
    'COMMIT': ('witness', 'RESERVED', 'COMMITTED'),
    'ROLLBACK_INTENT': ('watchdog', 'RESERVED', 'ROLLBACK_REQUIRED'),
    'RESTORE': ('witness', 'ROLLBACK_REQUIRED', 'ROLLED_BACK'),
}


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':')).encode()


def sign(event):
    return hmac.new(KEYS[event['role']], b'TLR-FIXTURE-v1\0' + canonical(event), hashlib.sha256).hexdigest()


class Ledger:
    def __init__(self, path):
        self.db = sqlite3.connect(path, isolation_level=None, timeout=5)
        self.db.execute('PRAGMA synchronous=FULL')
        self.db.executescript('''CREATE TABLE IF NOT EXISTS state(id INTEGER PRIMARY KEY CHECK(id=1), phase TEXT, rev INTEGER, deadline INTEGER, nonce TEXT, chain TEXT);
        INSERT OR IGNORE INTO state VALUES(1,'ABSENT',0,0,'','GENESIS');
        CREATE TABLE IF NOT EXISTS receipts(event_id TEXT PRIMARY KEY, rev INTEGER UNIQUE, previous TEXT, digest TEXT, phase TEXT);''')

    def apply(self, e, signature, now):
        # now and verifier are synthetic; a live controller must supply both from trusted sources.
        if set(e) != {'id','role','kind','target','rev','deadline','nonce'} or e['role'] not in KEYS:
            raise ValueError('SCHEMA')
        if not hmac.compare_digest(sign(e), signature):
            raise ValueError('SIGNATURE')
        if e['target'] != 'fixture:R02' or e['kind'] not in RULES:
            raise ValueError('TARGET')
        role, before, after = RULES[e['kind']]
        if role != e['role']:
            raise ValueError('ROLE')
        self.db.execute('BEGIN IMMEDIATE')
        try:
            phase, rev, deadline, nonce, chain = self.db.execute('SELECT phase,rev,deadline,nonce,chain FROM state WHERE id=1').fetchone()
            if self.db.execute('SELECT 1 FROM receipts WHERE event_id=?', (e['id'],)).fetchone():
                raise ValueError('REPLAY')
            if phase != before or rev != e['rev']:
                raise ValueError('STALE')
            if e['kind'] == 'RESERVE':
                if not e['nonce'] or not now < e['deadline'] <= now + 300:
                    raise ValueError('DEADLINE')
                deadline, nonce = e['deadline'], e['nonce']
            elif (deadline, nonce) != (e['deadline'], e['nonce']):
                raise ValueError('BINDING')
            if e['kind'] == 'COMMIT' and now >= deadline:
                raise ValueError('EXPIRED')
            digest = hashlib.sha256(canonical([chain,e,after])).hexdigest()
            self.db.execute('INSERT INTO receipts VALUES(?,?,?,?,?)', (e['id'],rev+1,chain,digest,after))
            cur = self.db.execute('UPDATE state SET phase=?,rev=?,deadline=?,nonce=?,chain=? WHERE id=1 AND rev=?', (after,rev+1,deadline,nonce,digest,rev))
            if cur.rowcount != 1:
                raise ValueError('CAS')
            self.db.commit()
            return digest
        except BaseException:
            self.db.rollback()
            raise


class Tests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / 'ledger.sqlite'
        self.ledger = Ledger(self.path)

    def tearDown(self):
        self.ledger.db.close()
        self.temp.cleanup()

    def event(self, kind='RESERVE', role='owner', rev=0, ident='e1', **changes):
        return dict(id=ident,role=role,kind=kind,target='fixture:R02',rev=rev,deadline=200,nonce='n1') | changes

    def apply(self, e, now=100):
        return self.ledger.apply(e, sign(e), now)

    def test_tampering(self):
        e = self.event()
        signature = sign(e)
        e['deadline'] = 201
        with self.assertRaisesRegex(ValueError, 'SIGNATURE'):
            self.ledger.apply(e, signature, 100)

    def test_role_target(self):
        for event, reason in [(self.event(role='witness'),'ROLE'),(self.event(target='other'),'TARGET')]:
            with self.assertRaisesRegex(ValueError, reason):
                self.apply(event)

    def test_replay(self):
        e = self.event()
        self.apply(e)
        with self.assertRaisesRegex(ValueError, 'REPLAY'):
            self.apply(e)

    def test_binding(self):
        self.apply(self.event())
        with self.assertRaisesRegex(ValueError, 'BINDING'):
            self.apply(self.event('COMMIT','witness',1,'e2',nonce='other'))

    def test_expired_commit(self):
        self.apply(self.event())
        with self.assertRaisesRegex(ValueError, 'EXPIRED'):
            self.apply(self.event('COMMIT','witness',1,'e2'),200)

    def test_stale_watchdog_after_commit(self):
        self.apply(self.event())
        self.apply(self.event('COMMIT','witness',1,'e2'))
        with self.assertRaisesRegex(ValueError, 'STALE'):
            self.apply(self.event('ROLLBACK_INTENT','watchdog',1,'e3'))

    def test_persisted_rollback_and_chain(self):
        first = self.apply(self.event())
        second = self.apply(self.event('ROLLBACK_INTENT','watchdog',1,'e2'),201)
        self.ledger.db.close()
        self.ledger = Ledger(self.path)
        third = self.apply(self.event('RESTORE','witness',2,'e3'),202)
        self.assertEqual(self.ledger.db.execute('SELECT previous,digest FROM receipts ORDER BY rev').fetchall(), [('GENESIS',first),(first,second),(second,third)])
        self.assertEqual(self.ledger.db.execute('SELECT phase FROM state').fetchone()[0], 'ROLLED_BACK')

    def test_rollback_intent_excludes_commit(self):
        self.apply(self.event())
        self.apply(self.event('ROLLBACK_INTENT','watchdog',1,'e2'))
        with self.assertRaisesRegex(ValueError, 'STALE'):
            self.apply(self.event('COMMIT','witness',1,'e3'))


if __name__ == '__main__':
    unittest.main(verbosity=2)
