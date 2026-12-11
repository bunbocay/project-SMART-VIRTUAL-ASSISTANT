"""One conservative Phase 2 resolver using the G2 overlay and canonical seed.
Only explicit accented phrases (or an explicit canonical ID) can confirm.
Longer exact phrases outrank ambiguous short words. No canonical mutation.
"""
from collections import defaultdict
from functools import lru_cache
import re
from app.v3.catalog import CATALOG, BY_ID, CANONICAL_DISTINCTIONS
from app.v3.rules.resolver import normalize_nfc,strip_diacritics,load_overlay
from app.v3.phase2.presentation import validate_overlay

@lru_cache(maxsize=1)
def rules():
    candidates=validate_overlay(); g2=load_overlay()
    terms=defaultdict(set)
    for item in CATALOG:
        tid=item['id']
        for term in [item['name'],*item['aliases'],*candidates['exact_alias_candidates'].get(tid,[]),*g2['aliases'].get(tid,{}).get('accented',[])]:
            terms[normalize_nfc(term)].add(tid)
    ambiguous={normalize_nfc(k):set(v) for k,v in g2['clarify_terms'].items()}
    ambiguous.update({normalize_nfc(k):set(v) for k,v in candidates['clarify'].items()})
    guard=set(map(normalize_nfc,g2['false_positive_guards']+candidates['negative_context_examples']))
    unsupported=set(map(normalize_nfc,g2['out_of_catalog_terms']+candidates['unsupported_until_contract_review']))
    return terms,ambiguous,guard,unsupported

def resolve(query):
    text=normalize_nfc(query); plain=strip_diacritics(text); terms,amb,guards,unsupported=rules()
    if query.strip().upper() in BY_ID:
        return {'status':'EXACT','ids':[query.strip().upper()]}
    def match(phrase,hay): return bool(re.search(r'(?<!\w)'+re.escape(phrase)+r'(?!\w)',hay))
    if any(match(strip_diacritics(k),plain) for k in guards|unsupported) or re.search(r'\b(?:khong can|khong muon|khong cho|khong quyen gop)\b',plain):
        return {'status':'UNSUPPORTED','ids':[]}
    hits=[]
    for phrase,ids in terms.items():
        for m in re.finditer(r'(?<!\w)'+re.escape(phrase)+r'(?!\w)',text):
            hits.append((m.start(),m.end(),ids,'EXACT' if phrase!=strip_diacritics(phrase) else 'SUGGEST_CONFIRMATION'))
    for phrase,ids in amb.items():
        for m in re.finditer(r'(?<!\w)'+re.escape(phrase)+r'(?!\w)',text):
            hits.append((m.start(),m.end(),ids,'AMBIGUOUS'))
    # group same span, ambiguous supersedes exact; longest phrase wins.
    chosen=[]
    for a,b,_,_ in sorted(hits,key=lambda h:(-(h[1]-h[0]),h[0])):
        if any(a<y and x<b for x,y,*_ in chosen): continue
        group=[h for h in hits if h[:2]==(a,b)]
        ids=set().union(*(h[2] for h in group)); statuses={h[3] for h in group}
        status='AMBIGUOUS' if len(ids)>1 or 'AMBIGUOUS' in statuses else 'EXACT' if 'EXACT' in statuses else 'SUGGEST_CONFIRMATION'
        # “balo” itself is conventional spelling, but naked unaccented input is only suggestion.
        if status=='SUGGEST_CONFIRMATION' and text!=plain and text[a:b]=='balo': status='EXACT'
        chosen.append((a,b,ids,status))
    if chosen:
        ids=sorted(set().union(*(h[2] for h in chosen))); status='EXACT' if len(chosen)==1 and chosen[0][3]=='EXACT' else 'AMBIGUOUS' if len(ids)>1 or any(h[3]=='AMBIGUOUS' for h in chosen) else 'SUGGEST_CONFIRMATION'
        return {'status':status,'ids':ids}
    suggestions=set()
    for phrase,ids in terms.items():
        if match(strip_diacritics(phrase),plain): suggestions.update(ids)
    for phrase,ids in amb.items():
        if match(strip_diacritics(phrase),plain): suggestions.update(ids)
    return {'status':'SUGGEST_CONFIRMATION' if len(suggestions)==1 else 'AMBIGUOUS' if suggestions else 'UNSUPPORTED','ids':sorted(suggestions)}

def lookup_payload(query,limit,active):
    if not query.strip(): return dict(query=query,status='EMPTY',requires_confirmation=False,confirmed_item_type_id=None,suggested_item_type_id=None,candidates=[])
    result=resolve(query); ids=[i for i in result['ids'] if i in active][:limit]; status=result['status'] if ids else 'UNSUPPORTED'
    confirmed=ids[0] if status=='EXACT' and len(ids)==1 else None
    return dict(query=query,status=status,requires_confirmation=status not in ('EXACT','UNSUPPORTED'),confirmed_item_type_id=confirmed,suggested_item_type_id=ids[0] if len(ids)==1 else None,candidates=[dict(id=i,name=BY_ID[i]['name'],label=f"{i} — {BY_ID[i]['name']}",category=BY_ID[i]['category'],unit=BY_ID[i]['unit'],family=BY_ID[i]['family'],score=1.0 if confirmed else .75,match_reason='EXACT' if confirmed else 'SUGGESTION',distinction_note=CANONICAL_DISTINCTIONS.get(i)) for i in ids])
