#!/usr/bin/env python3
"""Prepare an OFFLINE copy of an existing V3 SQLite database; never activate Phase 2."""
from __future__ import annotations
import argparse
import os
import sqlite3
from pathlib import Path
from datetime import datetime, timezone

ROOT = Path(__file__).resolve().parents[1]
DDL = ROOT / 'app/v3/phase2/schema.sql'
VERSION = 'phase2-rc0-2026-12-02'
BASE_DDL = ROOT / 'app/v3/schema.sql'

def schema_signature(conn):
    return conn.execute("SELECT type,name,tbl_name,sql FROM sqlite_master WHERE name NOT LIKE 'sqlite_%' ORDER BY type,name").fetchall()

def integrity(conn):
    if conn.execute('PRAGMA integrity_check').fetchall() != [('ok',)] or conn.execute('PRAGMA foreign_key_check').fetchone():
        raise RuntimeError('Database integrity/FK check failed')

def prepare(source: Path, target: Path):
    source, target = source.resolve(strict=True), target.resolve()
    if source == target or target.exists(): raise ValueError('Target must be a NEW file, distinct from source')
    if not source.is_file(): raise ValueError('Source must be a file')
    expected = sqlite3.connect(':memory:')
    try:
        expected.executescript(BASE_DDL.read_text(encoding='utf-8'))
        expected_schema = schema_signature(expected)
    finally:
        expected.close()
    src = sqlite3.connect(source.as_uri()+'?mode=ro', uri=True)
    dst = None; created = False
    try:
        src.execute('PRAGMA query_only=ON'); src.execute('PRAGMA foreign_keys=ON')
        # Validate the backup snapshot below, not a separate pre-backup state.
        target.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(target, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        os.close(fd)
        created = True
        dst = sqlite3.connect(target)
        src.backup(dst)
        dst.execute('PRAGMA foreign_keys=ON')
        if dst.execute('PRAGMA user_version').fetchone()[0]!=3 or schema_signature(dst)!=expected_schema:
            raise RuntimeError('Not the exact Phase 1 V3 schema; refuse migration')
        integrity(dst)
        names = [r[1] for r in expected_schema if r[0]=='table']
        before = {n:dst.execute(f'SELECT count(*) FROM "{n}"').fetchone()[0] for n in names}
        dst.execute('BEGIN IMMEDIATE')
        statement = ''
        for line in DDL.read_text(encoding='utf-8').splitlines(keepends=True):
            statement += line
            if sqlite3.complete_statement(statement):
                dst.execute(statement); statement = ''
        if statement.strip(): raise RuntimeError('Incomplete Phase 2 DDL')
        now = datetime.now(timezone.utc).isoformat().replace('+00:00','Z')
        dst.execute("INSERT INTO p2_meta VALUES(1,?,'PREPARED',?,NULL)",(VERSION,now))
        dst.execute('INSERT INTO p2_legacy_lots SELECT id,? FROM inventory_lots',(now,))
        dst.execute('PRAGMA user_version=4')
        if {n:dst.execute(f'SELECT count(*) FROM "{n}"').fetchone()[0] for n in names}!=before:
            raise RuntimeError('Baseline counts changed')
        after_schema = [x for x in schema_signature(dst) if not x[1].startswith(('p2_','ix_p2_'))]
        if after_schema!=expected_schema: raise RuntimeError('Baseline schema changed')
        integrity(dst); dst.commit()
        return {'state':'PREPARED','user_version':4,'legacy_lots':before['inventory_lots'],'baseline_tables':len(names)}
    except BaseException:
        if dst is not None: dst.rollback(); dst.close(); dst=None
        if created: target.unlink(missing_ok=True)
        raise
    finally:
        if dst is not None: dst.close()
        src.close()

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--source',required=True,type=Path); p.add_argument('--target',required=True,type=Path)
    a=p.parse_args()
    print(prepare(a.source,a.target))
    print('Prepared only. Do NOT start V3 or scheduler with this DB. Keep original and upload directory private.')
