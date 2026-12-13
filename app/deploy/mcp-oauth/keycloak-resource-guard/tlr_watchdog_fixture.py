"""Review-only independent watchdog for a disposable SQLite target. Never deploy."""
import hashlib
import hmac
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest

KEY = b'public-fixture-recovery-key'


def signature(p):
    return hmac.new(KEY, json.dumps(p, sort_keys=True, separators=(',', ':')).encode(), hashlib.sha256).hexdigest()


def db(p):
    c = sqlite3.connect(p, isolation_level=None, timeout=5)
    c.execute('PRAGMA synchronous=FULL')
    return c


class Guard:
    def __init__(self, root):
        self.root = Path(root)
        self.g = db(self.root / 'guard.db')
        self.t = db(self.root / 'fake.db')
        self.g.execute('CREATE TABLE IF NOT EXISTS permit(id INTEGER PRIMARY KEY, body TEXT, sig TEXT, phase TEXT)')
        self.g.execute('CREATE TABLE IF NOT EXISTS receipt(n INTEGER PRIMARY KEY, outcome TEXT, observed TEXT)')
        self.t.execute('CREATE TABLE IF NOT EXISTS target(id INTEGER PRIMARY KEY, identity TEXT, route TEXT, runtime TEXT, writes INTEGER)')
        self.t.execute("INSERT OR IGNORE INTO target VALUES(1,'fixture-R02','ORIGINAL','RUNNING',0)")

    def close(self):
        self.g.close(); self.t.close()

    def state(self):
        return self.t.execute('SELECT identity,route,runtime,writes FROM target').fetchone()

    def arm(self, p, sig):
        self.g.execute('BEGIN IMMEDIATE')
        try:
            if set(p) != {'tx','target','deadline','recovery'} or p['target'] != 'fixture-R02' or p['recovery'] != 'restore-original-if-running' or not hmac.compare_digest(signature(p), sig) or not time.time() < p['deadline'] <= time.time()+10:
                raise ValueError('PERMIT')
            self.g.execute('INSERT INTO permit VALUES(1,?,?,?)', (json.dumps(p),sig,'ARMED'))
            self.g.commit()
        except BaseException:
            self.g.rollback(); raise

    def permit(self):
        raw,sig,phase = self.g.execute('SELECT body,sig,phase FROM permit WHERE id=1').fetchone()
        p=json.loads(raw)
        if not hmac.compare_digest(signature(p),sig) or p['target']!='fixture-R02':
            raise ValueError('PERMIT')
        return p,phase

    def record(self, outcome):
        self.g.execute('UPDATE permit SET phase=? WHERE id=1',(outcome,))
        self.g.execute('INSERT INTO receipt(outcome,observed) VALUES(?,?)',(outcome,json.dumps(self.state())))

    def effect(self, crash=False):
        self.g.execute('BEGIN IMMEDIATE')
        try:
            p,phase=self.permit()
            if phase!='ARMED' or time.time()>=p['deadline'] or not (self.root/'ready').is_file() or not (self.root/'primary.ok').is_file() or self.state()[:3]!=('fixture-R02','ORIGINAL','RUNNING'):
                raise ValueError('ADMISSION')
            self.g.execute("UPDATE permit SET phase='IN_FLIGHT' WHERE id=1")
            self.t.execute("UPDATE target SET route='CANDIDATE',writes=writes+1 WHERE id=1")
            if crash: os._exit(17)
            self.g.commit()
        except BaseException:
            self.g.rollback(); raise

    def decide(self, commit=False):
        self.g.execute('BEGIN IMMEDIATE')
        try:
            p,phase=self.permit(); now=time.time(); identity,route,runtime,_=self.state()
            if commit:
                if phase!='IN_FLIGHT' or now>=p['deadline'] or not (self.root/'primary.ok').is_file() or (identity,route,runtime)!=('fixture-R02','CANDIDATE','RUNNING'):
                    raise ValueError('COMMIT')
                self.record('COMMITTED')
            elif phase in ('COMMITTED','ROLLED_BACK','INCIDENT'):
                pass
            elif now < p['deadline']:
                raise ValueError('EARLY')
            elif identity!=p['target'] or runtime!='RUNNING' or route not in ('ORIGINAL','CANDIDATE'):
                self.record('INCIDENT')
            else:
                if route=='CANDIDATE':
                    self.t.execute("UPDATE target SET route='ORIGINAL',writes=writes+1 WHERE id=1")
                self.record('ROLLED_BACK')
            self.g.commit()
        except BaseException:
            self.g.rollback(); raise


def watch(root):
    g=Guard(root); p,_=g.permit()
    (g.root/'ready').touch()
    time.sleep(max(0,p['deadline']-time.time())+0.01)
    g.decide(); g.close()


class Tests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.root=Path(self.tmp.name); self.g=Guard(self.root); self.children=[]
        (self.root/'primary.ok').touch()

    def tearDown(self):
        for child in self.children:
            if child.poll() is None: child.kill()
            child.wait(timeout=5)
        self.g.close(); self.tmp.cleanup()

    def arm(self, delay=2.5):
        p=dict(tx='fixture-tx',target='fixture-R02',deadline=time.time()+delay,recovery='restore-original-if-running')
        self.g.arm(p,signature(p))
        child=subprocess.Popen([sys.executable,__file__,'watch',str(self.root)])
        self.children.append(child)
        until=time.monotonic()+5
        while not (self.root/'ready').exists() and time.monotonic()<until: time.sleep(0.005)
        self.assertTrue((self.root/'ready').exists())
        return child

    def finish(self, child, phase):
        self.assertEqual(child.wait(timeout=8),0); self.assertEqual(self.g.permit()[1],phase)

    def test_primary_loss_after_effect(self):
        c=self.arm(); self.g.effect(); (self.root/'primary.ok').unlink(); self.finish(c,'ROLLED_BACK')
        self.assertEqual(self.g.state()[1:],('ORIGINAL','RUNNING',2))

    def test_executor_process_death_after_effect(self):
        c=self.arm(4.0); r=subprocess.run([sys.executable,__file__,'crash',str(self.root)],timeout=5)
        self.assertEqual(r.returncode,17); self.finish(c,'ROLLED_BACK'); self.assertEqual(self.g.state()[3],2)

    def test_committed_preserved(self):
        c=self.arm(); self.g.effect(); self.g.decide(commit=True); (self.root/'primary.ok').unlink(); self.finish(c,'COMMITTED')
        self.assertEqual(self.g.state()[1],'CANDIDATE')

    def test_unknown_target_no_write(self):
        c=self.arm(); self.g.effect(); self.g.t.execute("UPDATE target SET identity='other'"); self.finish(c,'INCIDENT'); self.assertEqual(self.g.state()[3],1)

    def test_stopped_runtime_no_reexposure(self):
        c=self.arm(); self.g.effect(); self.g.t.execute("UPDATE target SET runtime='STOPPED'"); self.finish(c,'INCIDENT'); self.assertEqual(self.g.state()[1],'CANDIDATE')

    def test_expired_commit(self):
        c=self.arm(); self.g.effect(); self.finish(c,'ROLLED_BACK')
        with self.assertRaisesRegex(ValueError,'COMMIT'): self.g.decide(commit=True)

    def test_tampered_permit(self):
        p=dict(tx='fixture-tx',target='fixture-R02',deadline=time.time()+1,recovery='restore-original-if-running')
        with self.assertRaisesRegex(ValueError,'PERMIT'): self.g.arm(p,'bad')

    def test_no_primary_no_effect(self):
        c=self.arm(); (self.root/'primary.ok').unlink()
        with self.assertRaisesRegex(ValueError,'ADMISSION'): self.g.effect()
        self.finish(c,'ROLLED_BACK'); self.assertEqual(self.g.state()[3],0)

    def test_recovery_idempotent(self):
        c=self.arm(); self.g.effect(); self.finish(c,'ROLLED_BACK'); self.g.decide()
        self.assertEqual(self.g.state()[3],2); self.assertEqual(self.g.g.execute('SELECT COUNT(*) FROM receipt').fetchone()[0],1)


if __name__=='__main__':
    if len(sys.argv)==3 and sys.argv[1]=='watch': watch(sys.argv[2]); sys.exit(0)
    if len(sys.argv)==3 and sys.argv[1]=='crash': Guard(sys.argv[2]).effect(crash=True); sys.exit(3)
    unittest.main(verbosity=2)
