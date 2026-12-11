"""Declarative label/alias candidates; never imported or applied by Phase 1 automatically."""
import json
from pathlib import Path
from app.common.contracts import normalize_name
from app.v3.catalog import CATALOG, BY_ID

OVERLAY_PATH=Path(__file__).with_name('catalog_overlay.json')
LABELS_PATH=Path(__file__).with_name('labels_vi.json')

def validate_overlay():
    overlay=json.loads(OVERLAY_PATH.read_text(encoding='utf-8'))
    exact={}
    for i in CATALOG:
        for alias in [i['id'], i['name'], *i['aliases']]:
            exact.setdefault(normalize_name(alias),set()).add(i['id'])
    for item_id, aliases in overlay['exact_alias_candidates'].items():
        if item_id not in BY_ID: raise ValueError('Unknown alias target')
        for alias in aliases:
            key=normalize_name(alias)
            if not key or exact.get(key,set())-{item_id}: raise ValueError(f'Conflicting alias: {alias}')
            exact.setdefault(key,set()).add(item_id)
    for alias, candidates in overlay['clarify'].items():
        if not candidates or any(x not in BY_ID for x in candidates): raise ValueError('Unknown clarification candidate')
        if normalize_name(alias) in exact: raise ValueError(f'Clarify conflicts with exact name: {alias}')
    for ids in overlay['display_groups'].values():
        if any(x not in BY_ID for x in ids): raise ValueError('Unknown presentation group item')
    return overlay
