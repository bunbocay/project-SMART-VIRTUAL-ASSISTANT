"""Proposed Phase 1 profile. Print by default; explicitly create NEW isolated DB only.
No production policy activation, schema migration or edits to existing databases.
After the group approves, use the same profile for a fresh agreed deployment DB.
"""
import argparse
import json
import os
from pathlib import Path
from app.v3.compatibility import POLICY_VERSION


def proposed_settings():
    return {
        'policy_status': 'ACTIVE', 'policy_version': 1,
        'known_token_policy_versions': [1],
        'monthly_tokens': 20,
        'family_caps': {'BAG': 1, 'FOOTWEAR': 1, 'BLANKET': 1, 'JACKET': 1},
        'g5_policy_version': POLICY_VERSION,
        'allocation_policy_version': POLICY_VERSION,
        'min_expiry_days': 7,
        'schedule_local': '18:00', 'scheduled_algorithm': 'B',
        'g5_scheduled_alpha': None, 'request_expiry_days': None,
    }


def create_isolated_db(path: Path):
    from app.v3 import database as db
    from app.v3.allocation_service import put_setting, context_from_connection
    from app.v3.token_service import load_active_policy
    path = path.expanduser().absolute()
    if path.exists() or path.is_symlink():
        raise ValueError('Choose a NEW isolated DB path; existing DB is never modified')
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    os.close(fd)
    old_path = db.DB_PATH
    try:
        db.DB_PATH = path.resolve()
        db.initialize()
        with db.get_db(write=True) as c:
            for k, v in proposed_settings().items(): put_setting(c, k, v)
            load_active_policy(c)
            context_from_connection(c)
            if c.execute('PRAGMA integrity_check').fetchone()[0] != 'ok' or c.execute('PRAGMA foreign_key_check').fetchone():
                raise RuntimeError('Fresh DB integrity failed')
    finally:
        db.DB_PATH = old_path
    return path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--create-isolated-db', type=Path)
    parser.add_argument('--accept-proposed-profile', action='store_true', help='Explicit demo/approved profile opt-in; no existing DB is changed')
    args = parser.parse_args()
    if args.create_isolated_db:
        if not args.accept_proposed_profile:
            parser.error('Explicit --accept-proposed-profile required (new isolated DB only)')
        try:
            path = create_isolated_db(args.create_isolated_db)
        except (ValueError, FileExistsError) as exc:
            parser.error(str(exc))
        print('Fresh isolated DB, proposed profile explicitly enabled:', path)
    else:
        print(json.dumps({'status': 'PROPOSED_NOT_APPLIED', 'settings': proposed_settings()}, indent=2))


if __name__ == '__main__': main()
