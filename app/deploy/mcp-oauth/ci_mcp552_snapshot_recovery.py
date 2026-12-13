#!/usr/bin/env python3
"""Disposable PostgreSQL snapshot/restore witness for #552. NOT a live gate.

Fixed synthetic databases in one disposable CI service; no credentials or
row content emitted. No host, Keycloak, Nginx, real owner or approval access.
Reject unsupported relation types rather than claim full coverage. Table
fingerprints are not a full DDL, sequence, role, grant or JWKS audit.
"""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
from contextlib import contextmanager

SOURCE = "mcp552_fixture_source"
RESTORED = "mcp552_fixture_restored"
MAX_TABLES = 512
MAX_ROWS = 100000
HEX = re.compile(r"[a-f0-9]{64}")
SNAPSHOT = re.compile(r"[0-9A-Fa-f]+-[0-9A-Fa-f]+-[0-9]+")
SETTINGS = """SET LOCAL search_path=pg_catalog;
SET LOCAL TimeZone='UTC'; SET LOCAL DateStyle='ISO, YMD';
SET LOCAL IntervalStyle='iso_8601'; SET LOCAL bytea_output='hex';
SET LOCAL extra_float_digits=3; SET LOCAL standard_conforming_strings=on;
SET LOCAL statement_timeout='30s';"""
CATALOG = """SELECT json_build_array(n.nspname,c.relname,c.relkind,c.relpersistence,
c.relrowsecurity,c.relforcerowsecurity)::text
FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
WHERE n.nspname NOT IN ('pg_catalog','information_schema')
AND n.nspname NOT LIKE 'pg_toast%' AND n.nspname NOT LIKE 'pg_temp_%'
AND c.relkind IN ('r','p','f','m','v','S')
ORDER BY n.nspname COLLATE "C",c.relname COLLATE "C";"""

def require(ok, reason):
    if not ok:
        raise RuntimeError(reason)

def ident(s):
    require(type(s) is str and 0 < len(s.encode("utf-8")) <= 63 and
            "\x00" not in s and "\n" not in s and "\r" not in s, "IDENTIFIER")
    return '"' + s.replace('"', '""') + '"'

def literal(s):
    return "'" + s.replace("'", "''") + "'"

def digest_lines(lines):
    h = hashlib.sha256()
    for line in lines:
        h.update(line.encode("ascii") + b"\n")
    return h.hexdigest()

def service():
    cid = os.environ.get("MCP552_DISPOSABLE_PG", "")
    require(os.environ.get("GITHUB_ACTIONS") == "true" and
            os.environ.get("RUNNER_ENVIRONMENT") == "github-hosted" and
            re.fullmatch("[a-f0-9]{64}", cid), "DISPOSABLE_CI_REQUIRED")
    return cid

def command(*args):
    return ["docker", "exec", "-i", service(), *args]

def run(*args, data=None, stdout=subprocess.PIPE):
    p = subprocess.run(command(*args), input=data, stdout=stdout,
                       stderr=subprocess.DEVNULL, timeout=90)
    require(p.returncode == 0, "DISPOSABLE_COMMAND_FAILED")
    return p.stdout

def psql(db, sql):
    require(db in (SOURCE, RESTORED, "postgres"), "FIXED_DATABASE")
    return run("psql","-X","-qAt","-v","ON_ERROR_STOP=1","-U","postgres",
               "-d",db,"-c",sql)

class Session:
    def __init__(self, db):
        require(db in (SOURCE, RESTORED), "FIXED_DATABASE")
        self.p = subprocess.Popen(command("psql","-X","-qAt","-v",
                                  "ON_ERROR_STOP=1","-U","postgres","-d",db),
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.DEVNULL, text=True,
                                  encoding="utf-8", bufsize=1)
        self.n = 0
    def query(self, sql, limit=MAX_ROWS+2):
        self.n += 1
        end = "MCP552_QUERY_END_" + str(self.n)
        self.p.stdin.write(sql + "\n\\echo " + end + "\n")
        self.p.stdin.flush()
        out = []
        while True:
            line = self.p.stdout.readline()
            require(line != "", "PSQL_SESSION_FAILED")
            line = line.rstrip("\n")
            if line == end:
                return out
            out.append(line)
            require(len(out) <= limit, "RESULT_BOUND_EXCEEDED")
    def close(self):
        if self.p.poll() is None:
            try:
                self.p.stdin.write("ROLLBACK;\n\\q\n")
                self.p.stdin.flush()
                self.p.wait(timeout=5)
            except (OSError, subprocess.TimeoutExpired):
                self.p.kill()
                self.p.wait(timeout=5)
        self.p.stdin.close()
        self.p.stdout.close()

@contextmanager
def snapshot(db):
    s = Session(db)
    try:
        s.query("BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;\n" + SETTINGS)
        token = s.query("SELECT pg_export_snapshot();")
        require(len(token) == 1 and SNAPSHOT.fullmatch(token[0]), "SNAPSHOT")
        yield s, token[0]
    finally:
        s.close()

def inventory(s, *, quiescent_sequences=False):
    raw = s.query(CATALOG, MAX_TABLES+1)
    require(0 < len(raw) <= MAX_TABLES, "TABLE_COUNT_BOUND")
    result = {}
    for row in raw:
        schema, table, kind, persistence, rls, force_rls = json.loads(row)
        qname = ident(schema)+"."+ident(table)
        key = (schema, table)
        require(key not in result, "DUPLICATE_TABLE")
        # Sequences are non-MVCC; only a stopped synthetic application with
        # exclusive access can use this optional CI mode. Compare before/after
        # dump as well as restore. The flag is NOT proof of host quiescence.
        if kind == "S" and persistence == "p" and quiescent_sequences:
            metadata = s.query("SELECT json_build_array(seqtypid::regtype::text,"
                               "seqstart,seqincrement,seqmax,seqmin,seqcache,seqcycle)::text "
                               "FROM pg_sequence WHERE seqrelid="+literal(qname)+"::regclass;")
            value = s.query("SELECT json_build_array(last_value,is_called)::text FROM "+qname+";")
            require(len(metadata)==len(value)==1, "SEQUENCE_STATE")
            result[key] = ("sequence", metadata[0], value[0])
            continue
        require(kind == "r" and persistence == "p" and
                not rls and not force_rls, "UNSUPPORTED_RELATION")
        # Include physical column order and formatted type, nullability,
        # generated/identity flags and defaults. Deliberately not full DDL.
        cols = s.query("SELECT json_build_array(row_number() OVER(ORDER BY attnum),attname,"
                       "format_type(atttypid,atttypmod),attnotnull,"
                       "attidentity,attgenerated,"
                       "pg_get_expr(d.adbin,d.adrelid))::text "
                       "FROM pg_attribute a LEFT JOIN pg_attrdef d "
                       "ON d.adrelid=a.attrelid AND d.adnum=a.attnum "
                       "WHERE a.attrelid="+literal(qname)+"::regclass "
                       "AND attnum>0 AND NOT attisdropped ORDER BY attnum;", 1600)
        require(bool(cols), "NO_COLUMNS")
        # Hash each canonical row first, sort fixed-length hashes in C
        # collation, retain multiplicity (including duplicates). No row data
        # travels to the controller. LIMIT is a fail-closed fixture bound.
        hashes = s.query("SELECT encode(sha256(convert_to(row_to_json(t)::text,"
                         "'UTF8')),'hex') COLLATE \"C\" AS h FROM "+qname+
                         " AS t ORDER BY h LIMIT "+str(MAX_ROWS+1)+";")
        require(len(hashes) <= MAX_ROWS and all(HEX.fullmatch(h) for h in hashes),
                "ROW_BOUND_OR_HASH")
        definitions = s.query("SELECT json_build_array('constraint',conname,"
                              "pg_get_constraintdef(oid,true),convalidated)::text "
                              "FROM pg_constraint WHERE conrelid="+literal(qname)+"::regclass "
                              "UNION ALL SELECT json_build_array('index',i.relname,"
                              "pg_get_indexdef(x.indexrelid),x.indisvalid)::text "
                              "FROM pg_index x JOIN pg_class i ON i.oid=x.indexrelid "
                              "WHERE x.indrelid="+literal(qname)+"::regclass;", 4096)
        schema_hash = hashlib.sha256(json.dumps([cols,sorted(definitions)],
            ensure_ascii=True,separators=(",",":")).encode("ascii")).hexdigest()
        result[key] = (len(hashes), digest_lines(hashes), schema_hash)
    return result

def require_match(a,b):
    require(a == b, "CATALOG_OR_TABLE_FINGERPRINT_MISMATCH")

def expect_mismatch(a,b):
    try:
        require_match(a,b)
    except RuntimeError as exc:
        require(str(exc) == "CATALOG_OR_TABLE_FINGERPRINT_MISMATCH", "WRONG_FAILURE")
    else:
        raise RuntimeError("MISMATCH_NOT_REJECTED")

def main():
    service()
    psql("postgres","CREATE DATABASE "+SOURCE+";")
    psql("postgres","CREATE DATABASE "+RESTORED+";")
    psql(SOURCE, """CREATE SCHEMA fixture;
CREATE TABLE fixture.rows(id integer, payload text, at timestamptz, data bytea);
INSERT INTO fixture.rows VALUES (1,'synthetic', '2026-12-13 02:00+08', decode('00ff','hex')),
(1,'synthetic', '2026-12-13 02:00+08',decode('00ff','hex')),(2,NULL,NULL,NULL);
CREATE TABLE fixture."odd""name"(x text NOT NULL DEFAULT 'synthetic');
CREATE TABLE fixture.empty_table(x integer);""")
    with tempfile.TemporaryDirectory(prefix="mcp552-fixture-") as temp:
        dump = Path(temp)/"snapshot.dump"
        with snapshot(SOURCE) as (s,token):
            original = inventory(s)
            require(len(original)==3, "FIXTURE_INVENTORY")
            # Prove pg_dump shares the exported snapshot, not a later view.
            psql(SOURCE,"INSERT INTO fixture.rows VALUES (3,'post snapshot',NULL,NULL);")
            with dump.open("wb") as f:
                run("pg_dump","-U","postgres","-d",SOURCE,"-Fc",
                    "--snapshot="+token,stdout=f)
            require_match(original,inventory(s))
        raw = dump.read_bytes()
        require(raw.startswith(b"PGDMP") and len(raw)<8*1024*1024,"DUMP_FORMAT_BOUND")
        run("pg_restore","-U","postgres","-d",RESTORED,"--exit-on-error",
            data=raw)
        with snapshot(RESTORED) as (s,_):
            require_match(original,inventory(s))
        with snapshot(SOURCE) as (s,_):
            expect_mismatch(original,inventory(s))
        # Same cardinality, different value; empty-table and extra-table drift.
        psql(RESTORED,"UPDATE fixture.rows SET payload='changed' WHERE id=2;")
        with snapshot(RESTORED) as (s,_):
            expect_mismatch(original,inventory(s))
        psql(RESTORED,"UPDATE fixture.rows SET payload=NULL WHERE id=2; DROP TABLE fixture.empty_table;")
        with snapshot(RESTORED) as (s,_):
            expect_mismatch(original,inventory(s))
        psql(RESTORED,"CREATE TABLE fixture.empty_table(x integer); CREATE TABLE fixture.extra(x int);")
        with snapshot(RESTORED) as (s,_):
            expect_mismatch(original,inventory(s))
        psql(RESTORED,"DROP TABLE fixture.extra; ALTER TABLE fixture.empty_table ADD COLUMN y text;")
        with snapshot(RESTORED) as (s,_):
            expect_mismatch(original,inventory(s))
        psql(RESTORED,"CREATE SEQUENCE fixture.unsupported;")
        with snapshot(RESTORED) as (s,_):
            try:
                inventory(s)
            except RuntimeError as exc:
                require(str(exc)=="UNSUPPORTED_RELATION","WRONG_UNSUPPORTED_FAILURE")
            else:
                raise RuntimeError("UNSUPPORTED_NOT_REJECTED")
        print("MCP552_EXPORTED_SNAPSHOT_RESTORE=PASS")
        print("MCP552_POST_SNAPSHOT_WRITE_EXCLUDED=PASS")
        print("MCP552_DATA_MISSING_EXTRA_COLUMN_DRIFT_DENIED=PASS")
        print("MCP552_UNSUPPORTED_RELATION_DENIED=PASS")
        print("MCP552_LIVE_AUTHORITY=FALSE")
        print("MCP552_FIXTURE_DUMP_SHA256="+hashlib.sha256(raw).hexdigest())

if __name__=="__main__":
    main()
