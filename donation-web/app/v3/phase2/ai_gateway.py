"""Shared optional Groq budget and telemetry gateway. No raw prompt/image storage.
Offline drafts are free; resource limits never touch business token_events.
Reserve before each actual attempt, release known unused reserve on completion;
unknown outcomes remain conservatively charged for that local day. No retry on
same operation key after an uncertain external call; use manual fallback.
"""
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo
import hashlib, hmac, json, os
from types import SimpleNamespace
from app.v3.database import get_db
from app.v3.contracts import AIDraftIn, AIDraftOut
from app.v3.phase2.contracts import AIAllowanceOut
from app.v3.phase2.errors import Phase2Error
from app.v3.phase2.runtime import runtime_config
from app.v3.phase2.db_phase2 import utc_now_z


def day(): return datetime.now(ZoneInfo('Asia/Ho_Chi_Minh')).date().isoformat()

def settings():
    return (runtime_config() or {}).get('ai') or {}

def read_allowance(c, user_id):
    cfg=settings(); limit=cfg.get('draft_calls_per_user_per_local_day') if cfg.get('enabled') else None
    used,reserved=c.execute("SELECT coalesce(sum(CASE WHEN status!='RESERVED' THEN draft_slot ELSE 0 END),0), coalesce(sum(CASE WHEN status='RESERVED' THEN draft_slot ELSE 0 END),0) FROM p2_ai_operations WHERE user_id=? AND period_local=?",(user_id,day())).fetchone()
    return AIAllowanceOut(period_local=day(),limit=limit,used=used,reserved=reserved,remaining=None if limit is None else max(0,limit-used-reserved))


def _secret():
    secret=os.getenv('F6U_PHASE2_AI_HMAC_KEY','')
    cfg=runtime_config()
    if not secret and cfg and cfg['status']=='TEST_ONLY':
        key=Path(os.environ['F6U_PHASE2_CONFIG']).expanduser().resolve().parent/'ai-hmac.key'
        if key.is_file(): secret=key.read_text(encoding='utf-8').strip()
    return secret


def _hmac(value):
    secret=_secret()
    if len(secret)<32: raise Phase2Error(503,'AI_NOT_CONFIGURED','Chưa thiết lập khóa kiểm chứng thao tác AI trên máy chủ.')
    return hmac.new(secret.encode(),json.dumps(value,sort_keys=True,ensure_ascii=False,separators=(',',':')).encode(),hashlib.sha256).hexdigest()


def _provider_enabled():
    return settings().get('enabled') is True and bool(os.getenv('GROQ_API_KEY','').strip()) and len(_secret())>=32


def _duplicate(old,task,hashed):
    if old['task']!=task or old['payload_hmac']!=hashed:
        raise Phase2Error(409,'EVENT_KEY_CONFLICT','Mã thao tác AI đã được dùng cho nội dung khác.')
    raise Phase2Error(409,'ALREADY_PROCESSED' if old['status']!='RESERVED' else 'AI_IN_FLIGHT','Thao tác AI đã được ghi nhận. Giữ nguyên bản nháp hiện có; không gọi lại nhà cung cấp.')


def record_offline(uid,key,task,payload):
    hashed=_hmac(payload)
    with get_db(write=True) as c:
        old=c.execute('SELECT * FROM p2_ai_operations WHERE user_id=? AND operation_key=?',(uid,key)).fetchone()
        if old: _duplicate(old,task,hashed)
        now=utc_now_z()
        c.execute("INSERT INTO p2_ai_operations(user_id,operation_key,task,payload_hmac,period_local,status,draft_slot,created_at,finished_at) VALUES(?,?,?,?,?,'OFFLINE',0,?,?)",(uid,key,task,hashed,day(),now,now))


def reserve_operation(uid,key,task,payload):
    hashed=_hmac(payload); is_draft=task.startswith('DRAFT_')
    with get_db(write=True) as c:
        old=c.execute('SELECT * FROM p2_ai_operations WHERE user_id=? AND operation_key=?',(uid,key)).fetchone()
        if old:
            _duplicate(old,task,hashed)
        if is_draft and not read_allowance(c,uid).remaining:
            now=utc_now_z()
            c.execute("INSERT INTO p2_ai_operations(user_id,operation_key,task,payload_hmac,period_local,status,draft_slot,created_at,finished_at) VALUES(?,?,?,?,?,'LIMITED',0,?,?)",(uid,key,task,hashed,day(),now,now))
            return None,'LIMITED'
        cur=c.execute("INSERT INTO p2_ai_operations(user_id,operation_key,task,payload_hmac,period_local,status,draft_slot,created_at) VALUES(?,?,?,?,?,'RESERVED',?,?)",(uid,key,task,hashed,day(),int(is_draft),utc_now_z()))
        return int(cur.lastrowid),'RESERVED'


def finish_operation(op,status):
    with get_db(write=True) as c:
        c.execute("UPDATE p2_ai_operations SET status=?,finished_at=?,draft_slot=CASE WHEN EXISTS(SELECT 1 FROM p2_ai_attempts WHERE operation_id=p2_ai_operations.id) THEN draft_slot ELSE 0 END WHERE id=? AND status='RESERVED'",(status,utc_now_z(),op))


def gateway_factory(op):
    """Adapter used by all three existing Groq paths, including retries."""
    def factory(api_key,timeout):
        from groq import Groq
        client=Groq(api_key=api_key,timeout=timeout,max_retries=0)
        def create(**kw):
            model=kw['model']; cfg=settings(); lim=cfg['provider_limits_by_model'].get(model)
            if lim is None: raise ValueError('Model not configured')
            with get_db(write=True) as c:
                row=c.execute('SELECT * FROM p2_ai_operations WHERE id=?',(op,)).fetchone()
                if row is None or row['status']!='RESERVED' or row['period_local']!=day(): raise ValueError('Operation expired')
                n=c.execute('SELECT count(*) FROM p2_ai_attempts WHERE operation_id=?',(op,)).fetchone()[0]+1
                if n>cfg['max_attempts_per_operation']: raise ValueError('Attempt limit reached')
                charged=c.execute("SELECT coalesce(sum(CASE WHEN a.prompt_tokens IS NOT NULL THEN a.prompt_tokens+a.completion_tokens WHEN a.status='FAILED' THEN 0 ELSE a.reserved_tokens END),0) FROM p2_ai_attempts a JOIN p2_ai_operations o ON o.id=a.operation_id WHERE o.period_local=? AND a.model=?",(day(),model)).fetchone()[0]
                limit=lim['daily_tokens']
                if row['task'].startswith('DRAFT_'): limit=int(limit*cfg['draft_reserve_fraction'])
                reserve=lim['reserve_tokens_per_attempt']
                minute_calls,minute_charged=c.execute("SELECT count(*),coalesce(sum(CASE WHEN prompt_tokens IS NOT NULL THEN prompt_tokens+completion_tokens ELSE reserved_tokens END),0) FROM p2_ai_attempts WHERE model=? AND julianday(started_at)>=julianday(?)-1.0/1440",(model,utc_now_z())).fetchone()
                if minute_calls>=lim['minute_requests'] or minute_charged+reserve>lim['minute_tokens']: raise ValueError('Provider minute budget limit reached')
                if charged+reserve>limit: raise ValueError('Provider budget limit reached')
                attempt=c.execute("INSERT INTO p2_ai_attempts(operation_id,attempt_no,model,reserved_tokens,status,started_at) VALUES(?,?,?,?,'RESERVED',?)",(op,n,model,reserve,utc_now_z())).lastrowid
            try:
                kw['max_tokens']=min(kw.get('max_tokens',lim['max_output_tokens']),lim['max_output_tokens'])
                completion=client.chat.completions.create(**kw)
            except Exception as exc:
                # Rate-limited attempts are known to be rejected; ambiguous network outcomes stay reserved.
                status='RATE_LIMITED' if getattr(exc,'status_code',None)==429 else 'UNKNOWN'
                with get_db(write=True) as c:
                    c.execute('UPDATE p2_ai_attempts SET status=?,finished_at=?,error_code=? WHERE id=?',(status,utc_now_z(),type(exc).__name__[:100],attempt))
                raise
            usage=getattr(completion,'usage',None); prompt=getattr(usage,'prompt_tokens',None); output=getattr(usage,'completion_tokens',None)
            if type(prompt) is not int or type(output) is not int or min(prompt,output)<0: prompt=output=None
            with get_db(write=True) as c:
                c.execute("UPDATE p2_ai_attempts SET status='SUCCEEDED',prompt_tokens=?,completion_tokens=?,finished_at=? WHERE id=?",(prompt,output,utc_now_z(),attempt))
            return completion
        return SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
    return factory


def draft_for_user(body,uid):
    from app.v3.phase2.g2_router import offline_draft
    from app.v3.ai_service import parse_draft
    offline=offline_draft(body)
    task='DRAFT_'+body.mode.upper(); payload={'mode':body.mode,'text':body.text}
    if offline.status=='READY' or not _provider_enabled():
        record_offline(uid,body.operation_key,task,payload)
        return offline,'OFFLINE' if offline.status!='UNAVAILABLE' else 'MANUAL','OFFLINE'
    # Explicit ambiguity/unsupported/no-accent inputs must be confirmed, not auto-mapped by a model.
    from app.v3.phase2.alias_service import resolve
    facts=resolve(body.text)
    if facts['status']!='EXACT':
        record_offline(uid,body.operation_key,task,payload)
        return offline,'OFFLINE' if offline.status!='UNAVAILABLE' else 'MANUAL','OFFLINE'
    op,status=reserve_operation(uid,body.operation_key,task,payload)
    if op is None: return offline,'OFFLINE' if offline.status!='UNAVAILABLE' else 'MANUAL',status
    result=parse_draft(AIDraftIn(mode=body.mode,text=body.text),client_factory=gateway_factory(op),allow_offline_fallback=False)
    status='SUCCEEDED' if result.status!='UNAVAILABLE' else 'FAILED'
    finish_operation(op,status)
    return (result,'GROQ',status) if status=='SUCCEEDED' else (offline,'OFFLINE' if offline.status!='UNAVAILABLE' else 'MANUAL',status)


class Phase2AIService:
    provider='groq'; model='unconfigured'
    def _assess(self,form,images=None):
        from app.v3.ai_provider import UnavailableAI
        from app.v3.ai_service import V3AIService
        donation=images is not None; task='ASSESS_DONATION' if donation else 'ASSESS_REQUEST'
        fallback=UnavailableAI().assess_donation(form,images) if donation else UnavailableAI().assess_request(form)
        if not _provider_enabled() or (donation and not os.getenv('AI_VISION_MODEL','').strip()): self.provider='none'; return fallback
        table,col=('donation_forms','donor_id') if donation else ('request_forms','recipient_id')
        with get_db() as c: uid=c.execute(f'SELECT {col} FROM {table} WHERE id=?',(form.id,)).fetchone()[0]
        key=f'{task}:{form.id}:{form.revision}:'+hashlib.sha256(form.updated_at.encode()).hexdigest()[:24]
        try:
            op,status=reserve_operation(uid,key,task,form.model_dump(mode='json'))
        except Phase2Error:
            self.provider='none'; return fallback
        if op is None: return fallback
        svc=V3AIService(client_factory=gateway_factory(op))
        result=svc.assess_donation(form,images) if donation else svc.assess_request(form)
        self.provider=svc.provider; self.model=svc.model
        finish_operation(op,'FAILED' if result.status=='UNAVAILABLE' else 'SUCCEEDED')
        return result
    def assess_donation(self,form,image_paths): return self._assess(form,image_paths)
    def assess_request(self,form): return self._assess(form)
