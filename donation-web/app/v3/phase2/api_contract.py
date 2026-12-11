"""Offline API definition generator. Never import/register routes in main.py at foundation stage."""
from app.v3.phase2 import contracts as c
from app.v3.phase2 import CONTRACT_VERSION
import json
from pathlib import Path

# method, relative path, response DTO, request DTO, roles, status, query parameters
ROUTES = [
 ('GET','/catalog/presentation',c.CatalogPresentationOut,None,[],200,[]),
 ('GET','/admin/donations/search',c.DonationSearchOut,None,['ADMIN'],200,['q','donor_id','item_type_id','status','from_utc','to_utc','limit','offset']),
 ('GET','/admin/donations/{form_id}/intake',c.IntakeFormOut,None,['ADMIN'],200,[]),
 ('POST','/admin/donations/{form_id}/lines/{line_id}/count',c.IntakeCountOut,c.IntakeCountIn,['ADMIN'],200,[]),
 ('GET','/donations/{form_id}/intake',c.OwnerIntakeOut,None,['DONOR'],200,[]),
 ('GET','/notices',c.NoticePage,None,['DONOR','RECIPIENT'],200,['unread_only','limit','offset']),
 ('POST','/notices/{notice_id}/read',c.NoticeOut,None,['DONOR','RECIPIENT'],200,[]),
 ('GET','/me/reasons',c.OwnerReasonPage,None,['DONOR','RECIPIENT'],200,['item_type_id','limit','offset']),
 ('GET','/admin/reasons',c.ReasonPage,None,['ADMIN'],200,['run_id','entity_kind','item_type_id','limit','offset']),
 ('GET','/admin/reports',c.ReportOut,None,['ADMIN'],200,['from_utc','to_utc','item_type_id']),
 ('GET','/admin/reports/export',None,None,['ADMIN'],200,['from_utc','to_utc','item_type_id','format']),
 ('POST','/ai/parse',c.AIDraftPhase2Out,c.AIDraftPhase2In,['DONOR','RECIPIENT'],200,[]),
 ('GET','/ai/allowance',c.AIAllowanceOut,None,['DONOR','RECIPIENT'],200,[]),
 ('GET','/admin/ai/usage',c.AIUsageOut,None,['ADMIN'],200,['period_local']),
]
PREFIX='/api/v3/phase2'

def generate():
    schemas={}; paths={}
    def model_ref(model):
        schema=model.model_json_schema(ref_template='#/components/schemas/{model}')
        defs=schema.pop('$defs',{})
        for name,s in {**defs,model.__name__:schema}.items():
            if name in schemas and schemas[name]!=s: raise ValueError(f'Conflicting model {name}')
            schemas[name]=s
        return {'$ref':'#/components/schemas/'+model.__name__}
    def param(name,where):
        if name in ('form_id','line_id','notice_id','donor_id','run_id'): spec={'type':'integer','minimum':1}
        elif name=='limit': spec={'type':'integer','minimum':1,'maximum':100,'default':50}
        elif name=='offset': spec={'type':'integer','minimum':0,'default':0}
        elif name=='unread_only': spec={'type':'boolean','default':False}
        elif name=='format': spec={'type':'string','enum':['csv','json'],'default':'json'}
        elif name=='entity_kind': spec={'type':'string','enum':['LOT','REQUEST_LINE']}
        elif name in ('from_utc','to_utc'): spec={'type':'string','format':'date-time','description':'UTC ISO-8601 ending Z; half-open [from,to).'}
        elif name=='period_local': spec={'type':'string','format':'date'}
        else: spec={'type':'string','maxLength':200}
        return {'name':name,'in':where,'required':where=='path','schema':spec}
    import re
    for method,path,out,body,roles,status,queries in ROUTES:
        params=[param(n,'path') for n in re.findall(r'{(.*?)}',path)]+[param(n,'query') for n in queries]
        if path in ('/admin/reports','/admin/reports/export'):
            for q in params:
                if q['name'] in ('from_utc','to_utc'): q['required']=True
        content={'application/json':{'schema':model_ref(out)}} if out else {'text/csv':{'schema':{'type':'string'}},'application/json':{'schema':model_ref(c.ReportOut)}}
        op={'operationId':method.lower()+'_'+path.strip('/').replace('/','_').replace('{','').replace('}',''), 'x-roles':roles,'security':[{'bearerAuth':[]}] if roles else [],'parameters':params,'responses':{str(status):{'description':'Success','content':content}}}
        if body: op['requestBody']={'required':True,'content':{'application/json':{'schema':model_ref(body)}}}
        for code in (400,401,403,404,409,422,429,503):
            op['responses'][str(code)]={'description':'See API_CONTRACT.md','content':{'application/json':{'schema':{'type':'object','required':['detail'],'properties':{'detail':model_ref(c.ErrorDetail)}}}}}
        paths.setdefault(PREFIX+path,{})[method.lower()]=op
    return {'openapi':'3.1.0','info':{'title':'F6U Phase 2 Proposed API (not mounted)','version':CONTRACT_VERSION},'paths':paths,'components':{'schemas':schemas,'securitySchemes':{'bearerAuth':{'type':'http','scheme':'bearer'}}}}

if __name__=='__main__':
    print(json.dumps(generate(),ensure_ascii=False,indent=2))
