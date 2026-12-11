"""Create NEW isolated Phase 2 demo with the user-authorized final demo policy.
Never mutates an existing DB, never copies secrets. Existing schema and migration reused.
Run from donation-web: python -m scripts.phase2_create_demo --directory /new/path
"""
import argparse, json, sqlite3, os, secrets
from pathlib import Path
from app.v3.phase1_policy import create_isolated_db
from app.v3.phase2 import CONTRACT_VERSION
from app.v3.phase2.db_phase2 import utc_now_z, get_phase2_db
from app.v3.phase2.notices_service import configure_notice_cutover, ALL_D2_10_NOTICE_TYPES
from scripts.phase2_prepare_db import prepare
from app.v3.phase2.g5 import G5Policy

def make_demo(directory):
    directory=Path(directory).expanduser().resolve()
    directory.mkdir(mode=0o700,parents=True,exist_ok=False)
    src=directory/'demo-v3.db'; dst=directory/'demo-v4.db'; config=directory/'phase2.json'
    create_isolated_db(src); prepare(src,dst)
    data={'contract_version':CONTRACT_VERSION,'status':'TEST_ONLY','approval_reference':'Team-delegated demo policy 2026-12-04; not lecturer sign-off','aliases_enabled':True,'g5_policy':{'legacy_lot_policy':'GRANDFATHER','adult_child_exclusive':True,'wood_pencil_exclusive':True,'capacity_ranges':{'SMALL':{'low':1,'high':19},'MEDIUM':{'low':20,'high':35},'LARGE':{'low':36,'high':100}}},'alert':{'enabled':True,'sample_unit':'LOT','sample_min':10,'minimum_age_days':7,'window_days':30,'receipt_rate_lt':0.25},'ai':{'enabled':False}}
    policy=G5Policy.model_validate(data['g5_policy'])
    with sqlite3.connect(dst) as c:
        c.row_factory=sqlite3.Row; c.execute('PRAGMA foreign_keys=ON'); c.execute('BEGIN IMMEDIATE')
        c.execute("UPDATE p2_meta SET state='ACTIVE',legacy_lot_policy=? WHERE id=1",(policy.legacy_lot_policy,))
        configure_notice_cutover(c,cutoff_utc=utc_now_z(),enabled_types=ALL_D2_10_NOTICE_TYPES)
    with get_phase2_db(db_path=dst,policy_loader=lambda c:policy): pass
    config.write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n');config.chmod(0o600)
    key=directory/'ai-hmac.key'; key.write_text(secrets.token_hex(32)+'\n'); key.chmod(0o600)
    return dst,config

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--directory',type=Path,required=True);a=p.parse_args();db,cfg=make_demo(a.directory)
    import shlex
    print('NEW isolated demo created. Run the following from donation-web:')
    print('export F6U_V3_DB_PATH='+shlex.quote(str(db)))
    print('export F6U_V3_UPLOAD_DIR='+shlex.quote(str(db.parent/'uploads')))
    print('export F6U_PHASE2_CONFIG='+shlex.quote(str(cfg)))
    print('export F6U_PHASE2_TEST_ONLY=1')
    print('python -m app.v3.auth # create Admin account; do not commit credentials')
    print('python -m uvicorn phase2_main:app --host 127.0.0.1 --port 8000')
