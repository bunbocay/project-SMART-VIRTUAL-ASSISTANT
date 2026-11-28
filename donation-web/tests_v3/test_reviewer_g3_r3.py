from datetime import date,timedelta
from tests_v3.test_external_g3_review import e,create,review,submit
from tests_v3.g3_helpers import notebook,count,login_as
from tests_v3.test_g3_media_submit import png,upload
from tests_v3.test_g3_inventory import lot_dict
from tests_v3.test_v3_four_group_integration import fake_groq
from app.v3 import database as db, donation_media as media
from app.v3.catalog import CATALOG
import pytest

def payload_for(item):
    attrs={}
    for key,spec in item['attributes'].items():
        attrs[key]=spec['values'][0] if spec['kind']=='enum' else spec['min'] if spec['kind']=='int' else 'synthetic'
    line=dict(item_type_id=item['id'],subtype=item['subtypes'][0],attributes=attrs,quantity=2,condition='GOOD')
    if item['category'] in ('PACKAGED_FOOD','BEVERAGE'):
        line['expiry_date']=(date.today()+timedelta(days=60)).isoformat()
    return line

def test_34_types_one_multi_line_form_and_partial_approval(e):
    c,a,d,r=e
    lines=[payload_for(i) for i in CATALOG]; assert len(lines)==34
    f=create(c,d,lines)
    for ln in f['lines']:
        u=upload(c,d,f['id'],ln['id'],png()); assert u.status_code==201,(ln['item_type_id'],u.text)
    resp=submit(c,d,f); assert resp.status_code==200,resp.text
    assert resp.json()['status']=='PENDING_REVIEW'; assert count('SELECT count(*) FROM inventory_lots')==0
    lots=[lot_dict(ln['id'],line,1) for ln,line in zip(f['lines'],lines)]
    bad=review(c,a,f,lots[:-1]+[lot_dict(f['lines'][-1]['id'],lines[-1],3)])
    assert bad.status_code==422,bad.text; assert count('SELECT count(*) FROM inventory_lots')==0
    good=review(c,a,f,lots); assert good.status_code==200,good.text
    assert count('SELECT sum(approved_quantity) FROM inventory_lots')==34
    assert count('SELECT sum(approved_quantity) FROM donation_lines')==34
    with db.get_db() as con:
        assert con.execute('PRAGMA foreign_key_check').fetchall()==[]
        assert con.execute('PRAGMA integrity_check').fetchone()[0]=='ok'

def test_race_during_decode_before_revision_capture_legacy(e,monkeypatch):
    c,a,d,r=e; f=create(c,d,[notebook(2)]); lid=f['lines'][0]['id']; orig=media.verify_image
    def verify_and_edit(*args):
        orig(*args)
        res=c.patch(f'/api/v3/donations/{f["id"]}',headers=d,json={'lines':[notebook(5)]}); assert res.status_code==200,res.text
    monkeypatch.setattr(media,'verify_image',verify_and_edit)
    res=upload(c,d,f['id'],lid,png())
    print('legacy race decode:',res.status_code,res.text,'images',count('SELECT count(*) FROM donation_images'))
    assert res.status_code==409 and count('SELECT count(*) FROM donation_images')==0

def test_race_during_decode_with_explicit_revision(e,monkeypatch):
    c,a,d,r=e; f=create(c,d,[notebook(2)]); lid=f['lines'][0]['id']; orig=media.verify_image
    def verify_and_edit(*args):
        orig(*args)
        res=c.patch(f'/api/v3/donations/{f["id"]}',headers=d,json={'lines':[notebook(5)]}); assert res.status_code==200,res.text
    monkeypatch.setattr(media,'verify_image',verify_and_edit)
    res=c.post(f'/api/v3/donations/{f["id"]}/lines/{lid}/images',headers=d,files={'file':('x.png',png(),'image/png')},data={'consent':'true','expected_revision':'1'})
    assert res.status_code==409,res.text; assert count('SELECT count(*) FROM donation_images')==0
    assert not list(media.UPLOAD_DIR.glob('*'))

def test_cross_role_and_owner_image_access(e):
    c,a,d,r=e; d2=login_as(c,'anotherdonor','DONOR'); f=create(c,d,[notebook(2)]); lid=f['lines'][0]['id']
    res=upload(c,d,f['id'],lid,png()); assert res.status_code==201
    path=f'/api/v3/donations/{f["id"]}/lines/{lid}/images/{res.json()["id"]}'
    assert c.get(path,headers=d).status_code==200
    assert c.get(path,headers=a).status_code==200
    assert c.get(path,headers=d2).status_code==404
    assert c.get(path,headers=r).status_code==403
    assert c.get(path).status_code==401
    assert upload(c,d2,f['id'],lid,png()).status_code==404
    assert count('SELECT count(*) FROM donation_images')==1

@pytest.mark.parametrize('raw',[{'status':'PASS','summary':'ok','flags':[123]},{'status':'PASS','summary':'ok'},{'status':'PASS','summary':'ok','flags':['contradiction']}])
def test_donor_malformed_or_flagged_ai_no_auto_stock(e,monkeypatch,raw):
    c,a,d,r=e; fake_groq(monkeypatch,raw); monkeypatch.setenv('AI_VISION_MODEL','synthetic-vision')
    f=create(c,d,[notebook(2)]); assert upload(c,d,f['id'],f['lines'][0]['id'],png()).status_code==201
    resp=submit(c,d,f); assert resp.status_code==200,resp.text
    assert resp.json()['status']=='PENDING_REVIEW'; assert count('SELECT count(*) FROM inventory_lots')==0
    assert count("SELECT count(*) FROM ai_assessments WHERE status='PASS'")==0

@pytest.mark.parametrize('algorithm,alpha',[('A',None),('B',None),('C',0.5)])
def test_multi_donor_multi_item_multi_lot_full_workflow(e,monkeypatch,algorithm,alpha):
    from app.v3.result_service import reconcile_database
    c,a,d,r=e; d2=login_as(c,'donorsecond','DONOR'); r2=login_as(c,'recipientsecond','RECIPIENT')
    fake_groq(monkeypatch,{'status':'PASS','summary':'synthetic','flags':[]}); monkeypatch.setenv('AI_VISION_MODEL','synthetic-vision')
    owners={}
    for donor,lines in [(d,[notebook(2),dict(item_type_id='BLANKET',subtype='WARM',attributes={'size':'SINGLE'},quantity=2,condition='GOOD')]),(d2,[notebook(2)])]:
        f=create(c,donor,lines)
        for ln in f['lines']: assert upload(c,donor,f['id'],ln['id'],png()).status_code==201
        assert submit(c,donor,f).json()['status']=='PENDING_REVIEW'
        result=review(c,a,f,[lot_dict(ln['id'],line,line['quantity']) for ln,line in zip(f['lines'],lines)]); assert result.status_code==200,result.text
        for ln in f['lines']: owners[ln['id']]=donor
    recipients={}
    for recipient,items in [(r,[('NOTEBOOK',3),('BLANKET',1)]),(r2,[('NOTEBOOK',1),('BLANKET',1)])]:
        req=c.post('/api/v3/requests',headers=recipient,json={'purpose':'synthetic','lines':[{'item_type_id':i,'quantity':q,'min_condition':'USABLE','requirements':{},'subtype':None} for i,q in items]}); assert req.status_code==201,req.text
        rr=c.post(f'/api/v3/requests/{req.json()["id"]}/submit',headers=recipient); assert rr.status_code==200 and rr.json()['status']=='APPROVED',rr.text
        for ln in rr.json()['lines']: recipients[ln['id']]=recipient
    run=c.post('/api/v3/allocation/runs',headers=a,json={'algorithm':algorithm,'alpha':alpha}); assert run.status_code==201,run.text
    assert count('SELECT count(*) FROM commitments')==0
    rv=c.post(f'/api/v3/admin/allocation/runs/{run.json()["id"]}/decision',headers=a,json={'decision':'APPROVED'}); assert rv.status_code==200,rv.text
    with db.get_db() as conn:
        rows=conn.execute('SELECT c.id,c.quantity,al.request_line_id,l.donation_line_id FROM commitments c JOIN allocation_lines al ON c.allocation_line_id=al.id JOIN inventory_lots l ON al.lot_id=l.id').fetchall()
    assert sum(row['quantity'] for row in rows)==6
    for row in rows:
        cid=row['id']; q=row['quantity']; donor=owners[row['donation_line_id']]; rec=recipients[row['request_line_id']]
        assert c.post(f'/api/v3/commitments/{cid}/ready',headers=donor,json={'quantity':q,'event_key':f'rd{cid}'}).status_code==200
        assert c.post(f'/api/v3/commitments/{cid}/receive',headers=rec,json={'quantity':q,'event_key':f'rc{cid}'}).status_code==200
    assert c.get('/api/v3/tokens',headers=r).json()['used']==11
    assert c.get('/api/v3/tokens',headers=r2).json()['used']==9
    assert reconcile_database().ok
    with db.get_db() as conn: assert not conn.execute('PRAGMA foreign_key_check').fetchall()
