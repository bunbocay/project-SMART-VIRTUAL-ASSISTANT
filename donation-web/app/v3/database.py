"""Independent V3 SQLite database. Never implicitly import unreviewed V2 data."""
import json, os, sqlite3
from contextlib import contextmanager
from pathlib import Path
from app.v3.catalog import CATALOG, DEFAULT_SETTINGS
BASE=Path(__file__).resolve().parents[2]
DB_PATH=Path(os.getenv('F6U_V3_DB_PATH', str(BASE/'data'/'inventory_v3.db'))).expanduser().resolve()
SCHEMA_VERSION=3
SCHEMA_PATH=Path(__file__).with_name('schema.sql')

def connect():
    c=sqlite3.connect(DB_PATH,timeout=15)
    c.row_factory=sqlite3.Row
    c.execute('PRAGMA foreign_keys=ON')
    return c

def initialize():
    DB_PATH.parent.mkdir(parents=True,exist_ok=True)
    c=connect()
    try:
        c.execute('BEGIN IMMEDIATE')
        version=c.execute('PRAGMA user_version').fetchone()[0]
        if version==SCHEMA_VERSION:
            if not c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='inventory_lots'").fetchone(): raise RuntimeError('Invalid V3 schema')
            c.commit(); return
        if version!=0 or c.execute("SELECT 1 FROM sqlite_master WHERE name NOT LIKE 'sqlite_%' LIMIT 1").fetchone():
            raise RuntimeError('Refusing to overwrite existing/non-V3 DB; choose a fresh F6U_V3_DB_PATH')
        statement=''
        for line in SCHEMA_PATH.read_text(encoding='utf-8').splitlines(keepends=True):
            statement+=line
            if sqlite3.complete_statement(statement): c.execute(statement); statement=''
        if any(x.strip() and not x.lstrip().startswith('--') for x in statement.splitlines()): raise RuntimeError('Incomplete schema')
        for i in CATALOG:
            c.execute('INSERT INTO item_types(id,name,category,unit,token_cost,definition_json) VALUES(?,?,?,?,?,?)',(i['id'],i['name'],i['category'],i['unit'],i['token_cost'],json.dumps(i,ensure_ascii=False)))
        for k,v in DEFAULT_SETTINGS.items(): c.execute('INSERT INTO settings(key,value_json) VALUES(?,?)',(k,json.dumps(v)))
        c.execute('PRAGMA user_version=3')
        if c.execute('PRAGMA foreign_key_check').fetchone(): raise RuntimeError('Foreign key check failed')
        c.commit()
    except Exception: c.rollback(); raise
    finally: c.close()

@contextmanager
def get_db(*,write=False):
    from app.v3.phase2.runtime import runtime_loader
    loader = runtime_loader()
    if loader is not None:
        from app.v3.phase2.db_phase2 import get_phase2_db
        with get_phase2_db(write=write, policy_loader=loader) as c:
            yield c
        return
    initialize()
    c=connect()
    try:
        c.execute('BEGIN IMMEDIATE' if write else 'BEGIN')
        yield c
        c.commit()
    except Exception: c.rollback(); raise
    finally: c.close()

if __name__=='__main__':
    with get_db() as c: print(f'V3 {DB_PATH}:',c.execute('PRAGMA integrity_check').fetchone()[0])
