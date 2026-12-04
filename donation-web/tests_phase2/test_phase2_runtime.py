"""End-to-end actual composition root, no dependency-overrides of business services.
Disposable V4 demo, local AI disabled, real login, real uploads and approvals.
"""
import io
from datetime import datetime, timezone, timedelta
from PIL import Image
from fastapi.testclient import TestClient
from app.v3 import database, donation_media
from app.v3.auth import create_admin
from scripts.phase2_create_demo import make_demo


def test_full_phase2_runtime_http(tmp_path, monkeypatch):
    path, cfg = make_demo(tmp_path/'demo')
    monkeypatch.setattr(database,'DB_PATH',path)
    monkeypatch.setattr(donation_media,'UPLOAD_DIR',path.parent/'uploads')
    monkeypatch.setenv('F6U_PHASE2_CONFIG',str(cfg))
    monkeypatch.setenv('F6U_PHASE2_TEST_ONLY','1')
    monkeypatch.delenv('GROQ_API_KEY',raising=False)
    from phase2_main import app
    password='Runtime-Test-Only-2026'
    create_admin('runtime_admin','Admin',password)
    with TestClient(app) as c:
        def call(method,url,who=None,status=200,**kw):
            r=c.request(method,'/api/v3'+url,headers={} if who is None else {'Authorization':'Bearer '+who},**kw)
            assert r.status_code==status, (url,r.status_code,r.text[:2000])
            return r.json() if r.content and 'json' in r.headers.get('content-type','') else r
        def login(name): return call('POST','/auth/login',json={'username':name,'password':password})['access_token']
        a=login('runtime_admin')
        for name,role in [('runtime_donor','DONOR'),('runtime_recipient','RECIPIENT')]:
            call('POST','/auth/register',status=201,json={'username':name,'display_name':name,'password':password,'role':role})
        d,r=login('runtime_donor'),login('runtime_recipient')
        assert call('GET','/health')['schema_version']==4
        # A healthy empty ACTIVE V4 must not be audited as V3. Preserve role checks.
        call('GET','/admin/reconciliation',status=401)
        call('GET','/admin/reconciliation',d,status=403)
        call('GET','/admin/reconciliation',r,status=403)
        assert call('GET','/admin/reconciliation',a)=={'ok':True,'schema_version':4,'issues':[]}
        assert c.get('/').status_code==200
        assert c.get('/static/v3/main.js').status_code==200
        assert len(call('GET','/phase2/catalog/presentation')['conditional_rules'])==6
        import json
        from pathlib import Path
        base=json.loads(Path('docs/phase2/OPENAPI_PHASE1_BASELINE.json').read_text())['paths']
        extra=json.loads(Path('docs/phase2/OPENAPI_PHASE2.json').read_text())['paths']
        assert set(app.openapi()['paths'])==set(base)|set(extra)
        assert call('GET','/phase2/ai/allowance',r)['limit'] is None
        call('POST','/phase2/ai/parse',r,json={'mode':'request','text':'Cần 2 cục gôm','operation_key':'runtime-draft-01'})
        line={'item_type_id':'ERASER','subtype':'GENERAL','attributes':{},'quantity':5,'condition':'GOOD','expiry_date':None}
        f=call('POST','/donations',d,status=201,json={'lines':[line]}); fid=f['id']; lid=f['lines'][0]['id']
        buf=io.BytesIO(); Image.new('RGB',(12,12),(12,50,60)).save(buf,format='PNG')
        call('POST',f'/donations/{fid}/lines/{lid}/images',d,status=201,files={'file':('proof.png',buf.getvalue(),'image/png')},data={'consent':'true','revision':str(f['revision'])})
        f=call('POST',f'/donations/{fid}/submit',d)
        assert f['status'] in ('PENDING_REVIEW','NEEDS_REVIEW')
        review={'decision':'APPROVED','reason':'Counted','revision':f['revision'],'lots':[dict(line,donation_line_id=lid,quantity=4)]}
        call('POST',f'/admin/reviews/donations/{fid}',a,status=409,json=review)
        count={'revision':f['revision'],'counted_quantity':4,'received_at':datetime.now(timezone.utc).isoformat().replace('+00:00','Z'),'event_key':'runtime-count-1','note':'Test'}
        call('POST',f'/phase2/admin/donations/{fid}/lines/{lid}/count',d,status=403,json=count)
        ct=call('POST',f'/phase2/admin/donations/{fid}/lines/{lid}/count',a,json=count)
        assert call('POST',f'/phase2/admin/donations/{fid}/lines/{lid}/count',a,json=count)['id']==ct['id']
        assert call('GET','/phase2/admin/donations/search',a)['total']==1
        assert call('POST',f'/admin/reviews/donations/{fid}',a,json=review)['status']=='APPROVED'
        assert call('GET',f'/phase2/donations/{fid}/intake',d)['lines'][0]['counted_quantity']==4
        assert sum(x['available_quantity'] for x in call('GET','/inventory',a))==4
        q=call('POST','/requests',r,status=201,json={'purpose':'Học tập','lines':[{'item_type_id':'ERASER','subtype':None,'requirements':{},'quantity':3,'min_condition':'USABLE'}]})
        q=call('POST',f"/requests/{q['id']}/submit",r)
        assert q['status']=='NEEDS_REVIEW'
        q=call('POST',f"/admin/reviews/requests/{q['id']}",a,json={'decision':'APPROVED','reason':'Valid','revision':q['revision']})
        assert q['status']=='APPROVED'
        cmp=call('GET','/allocation/compare',a)
        assert [sum(l['quantity'] for l in x['proposal']['lines']) for x in cmp['results']]==[3,3,3]
        run=call('POST','/allocation/runs',a,status=201,json={'algorithm':'B'})
        assert run['status']=='PROPOSED'
        run=call('POST',f"/admin/allocation/runs/{run['id']}/decision",a,json={'decision':'APPROVED','reason':'Verified'})
        assert run['status']=='APPROVED'
        results=call('GET','/results',r); assert sum(x['quantity'] for x in results)==3
        for i,x in enumerate(results):
            cid=x['commitment_id']; qty=x['quantity']
            call('POST',f'/commitments/{cid}/ready',d,json={'event_key':f'rdy-{i}','quantity':qty})
            result=call('POST',f'/commitments/{cid}/receive',r,json={'event_key':f'rcv-{i}','quantity':qty})
            assert result['received_quantity']==qty
        assert call('GET','/tokens',r)['held']==0
        notices=call('GET','/phase2/notices',r); assert notices['items']
        call('POST',f"/phase2/notices/{notices['items'][0]['id']}/read",r)
        call('GET','/phase2/me/reasons',r)
        call('GET','/phase2/admin/reasons',a)
        now=datetime.now(timezone.utc)
        period={'from_utc':(now-timedelta(days=1)).isoformat().replace('+00:00','Z'),'to_utc':now.isoformat().replace('+00:00','Z')}
        call('GET','/phase2/admin/reports',a,params=period)
        assert call('GET','/phase2/admin/reports/export',a,params={**period,'format':'csv'}).headers['content-type'].startswith('text/csv')
        call('GET','/phase2/admin/ai/usage',a)
        # Check the actual report, not just HTTP 200. Audit must be read-only.
        with database.get_db() as conn:
            before = list(conn.iterdump())
            key = conn.execute('SELECT storage_key FROM donation_images LIMIT 1').fetchone()[0]
        expected = {'ok':True,'schema_version':4,'issues':[]}
        assert call('GET','/admin/reconciliation',a)==expected
        assert call('GET','/admin/reconciliation',a)==expected
        with database.get_db() as conn:
            assert list(conn.iterdump())==before
        # Genuine evidence corruption in this disposable fixture must still be detected.
        image = donation_media.UPLOAD_DIR / key
        content = image.read_bytes()
        try:
            image.write_bytes(b'corrupt evidence for reconciliation test')
            broken = call('GET','/admin/reconciliation',a)
            assert broken['schema_version']==4 and broken['ok'] is False
            assert broken['issues'] and any('image' in issue.lower() or 'evidence' in issue.lower() for issue in broken['issues'])
            with database.get_db() as conn:
                assert list(conn.iterdump())==before
        finally:
            image.write_bytes(content)
        assert call('GET','/admin/reconciliation',a)==expected
        # Phase 2-specific failure: business token keys must not be reused by AI operations.
        # Insert only into this disposable DB, then remove the synthetic record.
        with database.get_db(write=True) as conn:
            token_key = conn.execute('SELECT event_key FROM token_events ORDER BY id LIMIT 1').fetchone()[0]
            uid = conn.execute("SELECT id FROM users WHERE username='runtime_recipient'").fetchone()[0]
            op_id = conn.execute(
                "INSERT INTO p2_ai_operations(user_id,operation_key,task,payload_hmac,period_local,status,draft_slot,created_at) "
                "VALUES(?,?,'DRAFT_REQUEST',?,?,'OFFLINE',0,?)",
                (uid, token_key, 'f'*64, now.date().isoformat(), now.isoformat()),
            ).lastrowid
        try:
            with database.get_db() as conn:
                tampered_before = list(conn.iterdump())
            broken = call('GET','/admin/reconciliation',a)
            assert broken['schema_version']==4 and broken['ok'] is False
            assert any('coupled to p2_ai_operations' in issue for issue in broken['issues'])
            with database.get_db() as conn:
                assert list(conn.iterdump())==tampered_before
        finally:
            with database.get_db(write=True) as conn:
                conn.execute('DELETE FROM p2_ai_operations WHERE id=?', (op_id,))
        assert call('GET','/admin/reconciliation',a)==expected


def test_g2_runtime_alias_and_provider_budget(tmp_path, monkeypatch):
    """Exercise actual local reservation and provider adapter with a synthetic SDK."""
    import json, sys
    from types import SimpleNamespace as NS
    from app.v3.phase2 import ai_gateway as gate
    from app.v3.phase2.alias_service import resolve
    from app.v3.phase2.contracts import AIDraftPhase2In
    from app.v3.phase2.errors import Phase2Error
    import pytest
    for word,tid in [('cục gôm','ERASER'),('cục tẩy','ERASER'),('cuốn tập','NOTEBOOK'),('mì ăn liền','INSTANT_NOODLES'),('bút mực bi','BALLPOINT_PEN'),('ba lô học sinh','BACKPACK'),('cặp đi học','SCHOOL_BAG')]:
        assert resolve(word)=={'status':'EXACT','ids':[tid]}
    for word in ['bì','bút mực','tap','vo']:
        assert resolve(word)['status']=='AMBIGUOUS'
    for word in ['tập thể dục','viết bài','bút máy','bút mực nước','áo gió']:
        assert resolve(word)['status']=='UNSUPPORTED'
    path,cfg=make_demo(tmp_path/'demo')
    raw=json.loads(cfg.read_text()); raw['ai']={'enabled':True,'draft_calls_per_user_per_local_day':1,'draft_reserve_fraction':0.5,'max_attempts_per_operation':1,'provider_limits_by_model':{'synthetic-text':{'daily_tokens':1000,'minute_requests':3,'minute_tokens':400,'reserve_tokens_per_attempt':100,'max_output_tokens':50}}}; cfg.write_text(json.dumps(raw))
    monkeypatch.setattr(database,'DB_PATH',path)
    monkeypatch.setenv('F6U_PHASE2_CONFIG',str(cfg));monkeypatch.setenv('F6U_PHASE2_TEST_ONLY','1');monkeypatch.setenv('GROQ_API_KEY','synthetic-not-real');monkeypatch.setenv('AI_MODEL','synthetic-text')
    with database.get_db(write=True) as c:
        uid=c.execute("INSERT INTO users(username,display_name,password_hash,role) VALUES('budget_test','Test','x','RECIPIENT')").lastrowid
    calls=[]
    def create(**kw):
        calls.append(kw['model']); assert kw['max_tokens']==50
        return NS(usage=NS(prompt_tokens=20,completion_tokens=10),choices=[NS(message=NS(content='{}'))])
    monkeypatch.setitem(sys.modules,'groq',NS(Groq=lambda **kw:NS(chat=NS(completions=NS(create=create)))))
    op,state=gate.reserve_operation(uid,'test-op','DRAFT_REQUEST',{'text':'synthetic'})
    assert state=='RESERVED'
    with database.get_db() as c: assert gate.read_allowance(c,uid).reserved==1
    gate.gateway_factory(op)('synthetic',1).chat.completions.create(model='synthetic-text')
    gate.finish_operation(op,'SUCCEEDED')
    assert calls==['synthetic-text']
    with database.get_db() as c:
        assert gate.read_allowance(c,uid).remaining==0
        assert tuple(c.execute('SELECT prompt_tokens,completion_tokens FROM p2_ai_attempts').fetchone())==(20,10)
        assert c.execute('SELECT count(*) FROM token_events').fetchone()[0]==0
    with pytest.raises(Phase2Error) as replay: gate.reserve_operation(uid,'test-op','DRAFT_REQUEST',{'text':'synthetic'})
    assert replay.value.status_code==409
    assert gate.reserve_operation(uid,'limit-op','DRAFT_REQUEST',{'text':'another'})==(None,'LIMITED')
    offline,source,status=gate.draft_for_user(AIDraftPhase2In(mode='request',text='Cần 2 cục gôm còn dùng được',operation_key='offline-key'),uid)
    assert source=='OFFLINE' and status=='OFFLINE' and len(calls)==1
    with pytest.raises(Phase2Error) as conflict: gate.draft_for_user(AIDraftPhase2In(mode='request',text='Cần 3 cục gôm',operation_key='offline-key'),uid)
    assert conflict.value.status_code==409


def test_reconciliation_phase1_http_contract_unchanged(tmp_path, monkeypatch):
    """Importing the Phase 2 app must not override the Phase 1 route."""
    from phase2_main import app as phase2_app
    from main import app as phase1_app
    assert phase1_app is not phase2_app
    monkeypatch.delenv('F6U_PHASE2_CONFIG', raising=False)
    monkeypatch.delenv('F6U_PHASE2_TEST_ONLY', raising=False)
    monkeypatch.setattr(database, 'DB_PATH', tmp_path/'v3.db')
    monkeypatch.setattr(donation_media, 'UPLOAD_DIR', tmp_path/'uploads')
    database.initialize()
    password = 'Runtime-V3-Test-2026'
    create_admin('reconcile_v3_admin', 'Admin', password)
    with TestClient(phase1_app) as client:
        login = client.post('/api/v3/auth/login', json={'username':'reconcile_v3_admin','password':password})
        assert login.status_code == 200
        headers = {'Authorization':'Bearer '+login.json()['access_token']}
        response = client.get('/api/v3/admin/reconciliation', headers=headers)
        assert response.status_code == 200
        assert response.json() == {'ok':True,'schema_version':3,'issues':[]}


def test_reconciliation_phase2_schema_guard(tmp_path, monkeypatch):
    """Do not turn schema damage into a false green dashboard."""
    import sqlite3
    path, cfg = make_demo(tmp_path/'demo')
    monkeypatch.setattr(database, 'DB_PATH', path)
    monkeypatch.setattr(donation_media, 'UPLOAD_DIR', path.parent/'uploads')
    monkeypatch.setenv('F6U_PHASE2_CONFIG', str(cfg))
    monkeypatch.setenv('F6U_PHASE2_TEST_ONLY', '1')
    monkeypatch.delenv('GROQ_API_KEY', raising=False)
    from phase2_main import app
    password = 'Runtime-V4-Test-2026'
    create_admin('reconcile_v4_admin', 'Admin', password)
    with TestClient(app) as client:
        login = client.post('/api/v3/auth/login', json={'username':'reconcile_v4_admin','password':password})
        assert login.status_code == 200
        headers = {'Authorization':'Bearer '+login.json()['access_token']}
        # Independently verify the auditor itself uses the strict trusted policy,
        # even when the auth dependency has already accepted the real runtime policy.
        import phase2_main
        with monkeypatch.context() as m:
            m.setattr(phase2_main, 'configured_loader', lambda conn: {})
            result = client.get('/api/v3/admin/reconciliation', headers=headers)
            assert result.status_code == 503
            assert result.json()['detail']['code'] == 'PHASE2_POLICY_UNSIGNED'
        with sqlite3.connect(path) as raw:
            raw.execute('DROP TRIGGER p2_form_count_guard')
        result = client.get('/api/v3/admin/reconciliation', headers=headers)
        assert result.status_code == 503
        assert result.json()['detail']['code'] == 'PHASE2_SCHEMA_INCOMPLETE'
