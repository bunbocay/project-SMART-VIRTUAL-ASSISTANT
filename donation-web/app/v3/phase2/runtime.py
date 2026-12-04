"""Explicit server-side runtime configuration. Never reads policy from user payload or example.
Phase 1 remains default; no schema or database activation is performed here.
"""
import json
import os
from functools import lru_cache
from pathlib import Path
from app.v3.phase2 import CONTRACT_VERSION

@lru_cache(maxsize=4)
def _read(path: str):
    from app.v3.phase2.g5 import G5Policy
    raw = json.loads(Path(path).read_text(encoding='utf-8'))
    if set(raw) != {'contract_version','status','approval_reference','g5_policy','aliases_enabled','alert','ai'}:
        raise ValueError('Explicit Phase 2 runtime configuration fields required')
    if raw['contract_version'] != CONTRACT_VERSION or raw['status'] not in ('APPROVED','TEST_ONLY'):
        raise ValueError('Phase 2 runtime configuration is not approved')
    if not isinstance(raw['approval_reference'], str) or not raw['approval_reference'].strip():
        raise ValueError('Approval reference required')
    if type(raw['aliases_enabled']) is not bool:
        raise ValueError('aliases_enabled must be boolean')
    raw['g5_policy'] = G5Policy.model_validate(raw['g5_policy'], strict=True)
    from app.v3.phase2.reports_service import _validate_signed_alert_policy
    _validate_signed_alert_policy(raw['alert'])
    ai=raw['ai']
    if not isinstance(ai,dict) or type(ai.get('enabled')) is not bool:
        raise ValueError('AI enabled must be explicitly boolean')
    if ai['enabled']:
        if set(ai) != {'enabled','draft_calls_per_user_per_local_day','provider_limits_by_model','draft_reserve_fraction','max_attempts_per_operation'}:
            raise ValueError('Complete AI budget required')
        if type(ai['draft_calls_per_user_per_local_day']) is not int or not 1<=ai['draft_calls_per_user_per_local_day']<=100: raise ValueError('Invalid draft limit')
        if type(ai['max_attempts_per_operation']) is not int or not 1<=ai['max_attempts_per_operation']<=3: raise ValueError('Invalid attempt limit')
        if type(ai['draft_reserve_fraction']) not in (float,int) or not 0<ai['draft_reserve_fraction']<1: raise ValueError('Invalid draft fraction')
        if not isinstance(ai['provider_limits_by_model'],dict) or not ai['provider_limits_by_model']: raise ValueError('Model budgets required')
        for model,lim in ai['provider_limits_by_model'].items():
            if not model or not isinstance(lim,dict) or set(lim)!={'daily_tokens','reserve_tokens_per_attempt','max_output_tokens','minute_requests','minute_tokens'} or any(type(v) is not int or v<=0 for v in lim.values()) or not lim['max_output_tokens']<lim['reserve_tokens_per_attempt']<=min(lim['daily_tokens'],lim['minute_tokens']):
                raise ValueError('Invalid model budget')
    elif set(ai)!={'enabled'}: raise ValueError('Disabled AI config must contain only enabled=false')
    return raw

def runtime_config():
    path = os.getenv('F6U_PHASE2_CONFIG','').strip()
    if not path:
        return None
    cfg = _read(str(Path(path).expanduser().resolve()))
    if cfg['status'] == 'TEST_ONLY':
        from app.v3 import database
        # Test config must be used only with its adjacent disposable V4 file.
        if os.getenv('F6U_PHASE2_TEST_ONLY') != '1' or database.DB_PATH != Path(path).expanduser().resolve().parent / 'demo-v4.db':
            raise ValueError('TEST_ONLY config requires the isolated demo-v4.db and explicit opt-in')
    return cfg

def configured_loader(conn):
    cfg = runtime_config()
    if cfg is None:
        raise ValueError('Missing trusted runtime config')
    return cfg['g5_policy'].checked()

def runtime_loader():
    return configured_loader if runtime_config() is not None else None
