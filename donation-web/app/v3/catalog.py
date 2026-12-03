"""Shared seed catalog. Proposed token weights, not an approved policy."""
import hashlib
import json
from app.common.contracts import normalize_name
from app.v3.rules.resolver import resolve_text #bonus resolve_text

CATALOG_VERSION = '2026-11-23-seed-v3'

def enum(*values): return {'kind':'enum','values':list(values)}
def integer(minimum=1, maximum=10000): return {'kind':'int','min':minimum,'max':maximum}
def text(): return {'kind':'text'}
BOOL=enum('YES','NO')
SIZE=enum('XS','S','M','L','XL','XXL')
AGE=enum('CHILD','ADULT')
CATALOG=[]
def add(id,name,cat,unit,cost,subtypes,attrs,aliases=(),family=None,required=()):
    CATALOG.append(dict(id=id,name=name,category=cat,unit=unit,token_cost=cost,subtypes=subtypes,attributes=attrs,aliases=list(aliases),family=family or id,required=list(required)))
S='SCHOOL_SUPPLIES'; C='CLOTHING'; F='PACKAGED_FOOD'; B='BEVERAGE'; O='OTHER'
add('BACKPACK','Balo',S,'PIECE',6,['KIDS','SCHOOL','GENERAL','LAPTOP'],{'size':enum('SMALL','MEDIUM','LARGE'),'capacity_l':integer(1,100),'water_resistance':enum('WATERPROOF','RESISTANT','NONE'),'laptop_compartment':BOOL,'max_laptop_inches':enum('13','14','15.6','17'),'straps_intact':BOOL,'zipper_works':BOOL},['ba lô'], 'BAG')
add('SCHOOL_BAG','Cặp xách',S,'PIECE',6,['HAND_CARRY','SHOULDER'],{'size':enum('SMALL','MEDIUM','LARGE'),'strap_intact':BOOL,'closure_works':BOOL},['cặp sách','cặp học sinh'],'BAG')
add('NOTEBOOK','Vở',S,'BOOK',1,['GRID','LINED','PLAIN'],{'paper_size':enum('A4','A5','B5'),'pages':integer(1,1000),'blank_pages':integer(0,1000)},['tập vở','quyển vở','tập'])
for id,name in [('TEXTBOOK','Sách giáo khoa'),('REFERENCE_BOOK','Sách tham khảo')]: add(id,name,S,'BOOK',2,['GENERAL'],{'title':text(),'grade':integer(1,12),'subject':text(),'edition':text()},required=['title'])
add('BALLPOINT_PEN','Bút bi',S,'PIECE',1,['CAPPED','RETRACTABLE'],{'ink_color':enum('BLUE','BLACK','RED','OTHER'),'works':BOOL},['viết bi'])
add('PENCIL','Bút chì',S,'PIECE',1,['WOOD','MECHANICAL'],{'lead_grade':text(),'lead_size_mm':enum('0.5','0.7','0.9')})
add('ERASER','Tẩy',S,'PIECE',1,['GENERAL'],{},['gôm'])
add('RULER','Thước',S,'PIECE',1,['STRAIGHT','SET'],{'length_cm':integer(1,100)},['thước kẻ'])
add('PENCIL_CASE','Hộp bút',S,'PIECE',2,['HARD','POUCH'],{'closure_works':BOOL,'size':enum('SMALL','MEDIUM','LARGE')},['túi bút'])
for id,name,cost,subs,extra,aliases in [('T_SHIRT','Áo thun',3,['SHORT_SLEEVE','LONG_SLEEVE'],{},['áo phông']),('SHIRT','Áo sơ mi',3,['SHORT_SLEEVE','LONG_SLEEVE'],{},[]),('JACKET','Áo khoác',5,['LIGHT','WARM'],{'water_resistance':enum('WATERPROOF','RESISTANT','NONE')},['áo ấm']),('TROUSERS','Quần dài',4,['FABRIC','JEANS','SPORT'],{},[]),('SHORTS','Quần ngắn',4,['GENERAL','SPORT'],{},[]),('SKIRT','Váy',4,['GENERAL'],{},[])]:
    add(id,name,C,'PIECE',cost,subs,{'age_group':AGE,'size':SIZE,'child_height_cm':integer(50,170),'material':text(),**extra},aliases)
for id,name,subs in [('SHOES','Giày',['SPORT','GENERAL']),('SANDALS','Dép',['SLIDE','SANDAL'])]: add(id,name,C,'PAIR',4,subs,{'size_eu':integer(15,50),'complete_pair':BOOL},family='FOOTWEAR',required=['size_eu','complete_pair'])
add('SOCKS','Tất',C,'PAIR',1,['SHORT','LONG'],{'age_group':AGE,'complete_pair':BOOL},['vớ'],required=['complete_pair'])
for id,name,cost,weights in [('INSTANT_NOODLES','Mì gói',1,('65','75','100')),('RICE','Gạo đóng gói',3,('1000',)),('BISCUITS','Bánh đóng gói',2,('100','200')),('CANNED_FOOD','Đồ hộp',2,('150','200','400'))]:
    add(id,name,F,'PACK',cost,['GENERAL'],{'net_g':enum(*weights),'sealed':BOOL,'product':text(),'allergens':text()},required=['net_g','sealed'])
for id,name,cost,vol in [('WATER','Nước đóng chai',1,('500',)),('UHT_MILK','Sữa tiệt trùng',2,('180','200')),('JUICE','Nước trái cây đóng hộp',2,('180','200'))]: add(id,name,B,'PACK',cost,['GENERAL'],{'volume_ml':enum(*vol),'sealed':BOOL,'product':text(),'allergens':text()},required=['volume_ml','sealed'])
for id,name,cost,subs,attrs in [('BLANKET','Chăn',8,['LIGHT','WARM'],{'size':enum('SINGLE','DOUBLE','KIDS')}),('PILLOW','Gối',4,['GENERAL'],{'size':enum('SMALL','MEDIUM','LARGE')}),('MAT','Chiếu',5,['GENERAL'],{'width_cm':integer(),'length_cm':integer(),'material':text()}),('BED_SHEET','Ga trải giường',5,['GENERAL'],{'width_cm':integer(),'length_cm':integer()}),('TOWEL','Khăn',2,['FACE','BATH'],{'width_cm':integer(),'length_cm':integer()})]: add(id,name,O,'PIECE',cost,subs,attrs)
for id,name,cost,attrs in [('SOAP','Xà phòng',1,{'net_g':integer()}),('TOOTHBRUSH','Bàn chải',1,{'age_group':AGE}),('TOOTHPASTE','Kem đánh răng',2,{'net_g':integer()})]: add(id,name,O,'PIECE',cost,['GENERAL'],{'sealed':BOOL,**attrs},required=['sealed'])
BY_ID={x['id']:x for x in CATALOG}
DEFAULT_SETTINGS={'monthly_tokens':20,'family_caps':{'BAG':1,'FOOTWEAR':1,'BLANKET':1,'JACKET':1},'schedule_local':'18:00','scheduled_algorithm':None,'policy_status':'DRAFT','min_expiry_days':None,'request_expiry_days':None}

def lookup(query):
    if not query or not str(query).strip():
        return CATALOG
    res = resolve_text(query, mode="lookup", catalog_items=CATALOG)
    ids = []
    for m in res["matched"]:
        if m["item_type_id"] not in ids:
            ids.append(m["item_type_id"])
    if not ids and not res["has_diacritics"] and not res["clarify"] and not res["out_of_catalog"]:
        for s in res["suggestions"]:
            if s["item_type_id"] not in ids:
                ids.append(s["item_type_id"])
    return [BY_ID[i] for i in ids if i in BY_ID] #match lookup(query)

def validate_attributes(item_type_id, subtype, attrs, *, supply):
    item=BY_ID.get(item_type_id)
    if item is None: raise ValueError('Unsupported item type')
    if subtype not in item['subtypes'] and (supply or subtype is not None): raise ValueError('Unsupported subtype')
    if not isinstance(attrs, dict): raise ValueError('Attributes must be a dict')
    for key,val in attrs.items():
        spec=item['attributes'].get(key)
        if spec is None: raise ValueError(f'Unknown attribute: {key}')
        if val is None and supply: continue  # unknown, never satisfies a required demand
        kind=spec['kind']
        if kind=='enum' and (not isinstance(val,str) or val not in spec['values']): raise ValueError(f'Invalid {key}')
        if kind=='int' and (type(val) is not int or not spec['min']<=val<=spec['max']): raise ValueError(f'Invalid {key}')
        if kind=='text' and (not isinstance(val,str) or not 1<=len(val.strip())<=150): raise ValueError(f'Invalid {key}')
    if supply and any(attrs.get(k) is None for k in item['required']): raise ValueError('Missing mandatory attribute')
    if attrs.get('blank_pages') is not None and attrs.get('pages') is not None and attrs['blank_pages']>attrs['pages']: raise ValueError('blank_pages exceeds pages')
    if attrs.get('laptop_compartment')=='NO' and attrs.get('max_laptop_inches') is not None: raise ValueError('Inconsistent laptop attributes')
    return item


CANONICAL_DISTINCTIONS = {
    'BACKPACK': 'Balo đeo vai (subtypes: KIDS/SCHOOL/GENERAL/LAPTOP, attrs: straps_intact, zipper_works, laptop_compartment). Khác SCHOOL_BAG; không gộp canonical ID.',
    'SCHOOL_BAG': 'Cặp xách/đeo chéo (subtypes: HAND_CARRY/SHOULDER, attrs: strap_intact, closure_works). Khác BACKPACK; chỉ chung family BAG cho quota.',
    'TEXTBOOK': 'Sách giáo khoa chính khóa; tách biệt với REFERENCE_BOOK.',
    'REFERENCE_BOOK': 'Sách tham khảo/bài tập bổ trợ; tách biệt với TEXTBOOK.',
    'T_SHIRT': 'Áo thun/áo phông cổ tròn hoặc polo mềm; tách biệt với SHIRT (áo sơ mi).',
    'SHIRT': 'Áo sơ mi có cúc/cổ; tách biệt với T_SHIRT.',
    'SHOES': 'Giày (SPORT/GENERAL); tách biệt với SANDALS.',
    'SANDALS': 'Dép/quai hậu (SLIDE/SANDAL); tách biệt với SHOES.',
}

# ADR06 candidate operators (mirrored from G5 compatibility draft; not auto-enforced as policy).
ATTRIBUTE_OPERATORS = {
    'capacity_l': 'gte',
    'pages': 'gte',
    'blank_pages': 'gte',
    'max_laptop_inches': 'gte_numeric_enum',
    'water_resistance': 'gte_ordinal',
    'sealed': 'safety_yes',
    'complete_pair': 'safety_yes',
    'straps_intact': 'safety_yes',
    'zipper_works': 'safety_yes',
    'closure_works': 'safety_yes',
    'strap_intact': 'safety_yes',
    'works': 'safety_yes',
}


def get_attribute_operator(key: str, spec: dict) -> str:
    if key in ATTRIBUTE_OPERATORS:
        return ATTRIBUTE_OPERATORS[key]
    if spec.get('kind') == 'text':
        return 'text_eq'
    return 'eq'


def request_safety_keys() -> tuple[str, ...]:
    return tuple(sorted(k for k, op in ATTRIBUTE_OPERATORS.items() if op == 'safety_yes'))


def donation_required_fields(item_type_id: str) -> tuple[str, ...]:
    """Required at submission, without mutating the seed or historical DTOs."""
    item = BY_ID[item_type_id]
    return tuple(dict.fromkeys([*item['required'], *(
        key for key in request_safety_keys() if key in item['attributes'])]))


def donation_unconfirmed_fields(item_type_id, attrs) -> tuple[str, ...]:
    """Missing or negative mandatory safety declarations are never inferred."""
    return tuple(key for key in donation_required_fields(item_type_id)
                 if (attrs.get(key) != 'YES' if key in request_safety_keys() else attrs.get(key) is None))


def read_intake_expiry_days(conn) -> int:
    """Existing DRAFT/legacy None permits zero buffer; invalid explicit values fail closed."""
    row = conn.execute("SELECT value_json FROM settings WHERE key='min_expiry_days'").fetchone()
    value = json.loads(row[0]) if row else None
    if value is None:
        return 0
    if type(value) is not int or not 0 <= value <= 36500:
        raise ValueError('Invalid min_expiry_days configuration')
    return value


def unconfirmed_functional_fields(item_type_id, attrs) -> tuple[str, ...]:
    """Operational G3 stock must explicitly confirm every defined functional flag.

    The pure matching model and historical snapshots retain their existing policy;
    this is a live-data admission/provenance check, not a new scoring rule.
    """
    item = BY_ID.get(item_type_id)
    if item is None:
        raise ValueError('Unsupported item type')
    return tuple(k for k in request_safety_keys() if k not in ('sealed', 'complete_pair')
                 and k in item['attributes'] and attrs.get(k) != 'YES')


def validate_request_requirements(item_type_id, subtype, requirements):
    """Reject demands that cannot be satisfied by any eligible safe supply.

    Optional demand fields remain optional. Historical response/snapshot DTOs
    remain readable so existing invalid demands can be cancelled.
    """
    item = validate_attributes(item_type_id, subtype, requirements, supply=False)
    for key in request_safety_keys():
        if key in requirements and requirements[key] != 'YES':
            raise ValueError(f'Request requirement {key} must be YES or omitted (safety rule)')
    return item


def get_dynamic_fields(item_type_id: str, *, mode: str = 'donation') -> dict:
    """Return canonical dynamic form/attribute schema for a catalog item without mutating BY_ID."""
    if mode not in ('donation', 'request'):
        raise ValueError('Unsupported mode')
    item = BY_ID.get(item_type_id)
    if item is None:
        raise ValueError('Unsupported item type')
    is_supply = mode == 'donation'
    required_set = set(donation_required_fields(item_type_id))
    fields = []
    for key, spec in item['attributes'].items():
        entry = {
            'key': key,
            'kind': spec['kind'],
            'required': is_supply and key in required_set,
            'allow_null': is_supply and key not in required_set,
            'operator': get_attribute_operator(key, spec),
        }
        if 'values' in spec:
            entry['values'] = (['YES'] if not is_supply and key in request_safety_keys() else list(spec['values']))
        if is_supply and key in request_safety_keys():
            entry['submit_requires'] = 'YES'
        if 'min' in spec:
            entry['min'] = spec['min']
        if 'max' in spec:
            entry['max'] = spec['max']
        fields.append(entry)
    return {
        'item_type_id': item['id'],
        'name': item['name'],
        'category': item['category'],
        'unit': item['unit'],
        'family': item['family'],
        'subtype': {
            'required': is_supply,
            'allow_null': not is_supply,
            'options': list(item['subtypes']),
        },
        'condition': {
            'field': 'condition' if is_supply else 'min_condition',
            'required': True,
            'options': ['GOOD', 'USABLE', 'UNUSABLE'] if is_supply else ['GOOD', 'USABLE'],
        },
        'expiry_date': {
            'applicable': is_supply,
            'required': is_supply and item['category'] in ('PACKAGED_FOOD', 'BEVERAGE'),
            'format': 'YYYY-MM-DD',
        },
        'fields': fields,
    }


def get_canonical_map() -> dict[str, dict]:
    """Read-only canonical summary map for G2-01/G2-02 without altering seed CATALOG/BY_ID."""
    result = {}
    for item in CATALOG:
        req = list(donation_required_fields(item['id']))
        req_set = set(req)
        opt = [k for k in item['attributes'] if k not in req_set]
        result[item['id']] = {
            'id': item['id'],
            'name': item['name'],
            'category': item['category'],
            'unit': item['unit'],
            'family': item['family'],
            'subtypes': list(item['subtypes']),
            'aliases': list(item['aliases']),
            'required_attributes': req,
            'optional_attributes': opt,
            'expiry_required_on_supply': item['category'] in ('PACKAGED_FOOD', 'BEVERAGE'),
            'distinction_note': CANONICAL_DISTINCTIONS.get(item['id']),
        }
    return result


def resolve_canonical(query: str) -> dict:
    """Resolve user query to canonical item(s) without arbitrary OTHER fallback."""
    q = normalize_name(query)
    if not q:
        return {"status": "AMBIGUOUS", "item_type_id": None, "candidates": [], "reason": "EMPTY_QUERY"}

    res = resolve_text(query, mode="resolve", catalog_items=CATALOG)
    if res["blocked"]:
        return {"status": "UNSUPPORTED", "item_type_id": None, "candidates": [], "reason": "FALSE_POSITIVE_GUARD"}
    if res["out_of_catalog"]:
        return {"status": "UNSUPPORTED", "item_type_id": None, "candidates": [], "reason": "OUT_OF_CATALOG"}
    if res["clarify"]:
        cands = [BY_ID[cid] for cid in res["clarify"][0]["candidates"] if cid in BY_ID]
        return {"status": "AMBIGUOUS", "item_type_id": None, "candidates": cands, "reason": "CLARIFY_REQUIRED"}

    matched_ids = list(dict.fromkeys(m["item_type_id"] for m in res["matched"] if m["item_type_id"] in BY_ID))
    if len(matched_ids) == 1:
        item = BY_ID[matched_ids[0]]
        return {"status": "EXACT", "item_type_id": item["id"], "candidates": [item], "reason": "EXACT_MATCH"}
    if len(matched_ids) > 1:
        return {"status": "AMBIGUOUS", "item_type_id": None, "candidates": [BY_ID[i] for i in matched_ids], "reason": "MULTIPLE_CANDIDATES"}

    # Nếu chỉ có gợi ý từ chuỗi không dấu -> không tự chốt EXACT
    sugg_ids = list(dict.fromkeys(s["item_type_id"] for s in res["suggestions"] if s["item_type_id"] in BY_ID))
    if sugg_ids:
        return {
            "status": "AMBIGUOUS",
            "item_type_id": None,
            "candidates": [BY_ID[i] for i in sugg_ids],
            "reason": "UNACCENTED_SUGGESTION_ONLY",
        }
    return {"status": "UNSUPPORTED", "item_type_id": None, "candidates": [], "reason": "NOT_IN_CATALOG"}


def _levenshtein(a: str, b: str) -> int:
    if len(a) < len(b):
        a, b = b, a
    row = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        new = [i]
        for j, y in enumerate(b, 1):
            new.append(min(row[j] + 1, new[-1] + 1, row[j - 1] + (x != y)))
        row = new
    return row[-1]


def _similarity_score(q: str, term: str) -> float:
    if q == term:
        return 1.0
    qs, ts = set(q.split()), set(term.split())
    jaccard = len(qs & ts) / len(qs | ts) if (qs or ts) else 0.0
    lev = 1.0 - (_levenshtein(q, term) / max(len(q), len(term), 1))
    return 0.6 * lev + 0.4 * jaccard


def suggest_catalog(query: str, *, limit: int = 5, active_ids: set[str] | None = None) -> dict:
    """Intake autocomplete/lookup with ADR06 similarity threshold and explicit confirmation."""
    q = normalize_name(query)
    if not q:
        return {
            'query': query,
            'status': 'EMPTY',
            'requires_confirmation': False,
            'confirmed_item_type_id': None,
            'suggested_item_type_id': None,
            'candidates': [],
        }
        
    res = resolve_text(query, mode="suggest", catalog_items=CATALOG)
    if res["blocked"] or res["out_of_catalog"]:
        return {
            "query": query,
            "status": "UNSUPPORTED",
            "requires_confirmation": False,
            "confirmed_item_type_id": None,
            "suggested_item_type_id": None,
            "candidates": [],
        }
    if res["clarify"]:
        clar_ids = [
            cid for cid in res["clarify"][0]["candidates"]
            if cid in BY_ID and (active_ids is None or cid in active_ids)
        ][:limit]
        cands = [
            {
                "id": BY_ID[cid]["id"],
                "name": BY_ID[cid]["name"],
                "label": f"{BY_ID[cid]['id']} — {BY_ID[cid]['name']}",
                "category": BY_ID[cid]["category"],
                "unit": BY_ID[cid]["unit"],
                "family": BY_ID[cid]["family"],
                "score": 0.7,
                "match_reason": "CLARIFY",
                "distinction_note": CANONICAL_DISTINCTIONS.get(cid),
            }
            for cid in clar_ids
        ]
        return {
            "query": query,
            "status": "AMBIGUOUS",
            "requires_confirmation": True,
            "confirmed_item_type_id": None,
            "suggested_item_type_id": None,
            "candidates": cands,
        }

    scored = []
    exact_ids = []
    substring_ids = []
    for item in CATALOG:
        if active_ids is not None and item["id"] not in active_ids:
            continue
        terms = [normalize_name(item['id'].replace('_', ' ')), normalize_name(item['name']), *(normalize_name(a) for a in item['aliases'])]
        best = max(_similarity_score(q, t) for t in terms if t)
        is_exact = q == normalize_name(item['id']) or any(q == t for t in terms)
        is_sub = any(q in normalize_name(v) for v in (item['name'], *item['aliases']))
        if is_exact:
            best = 1.0
            exact_ids.append(item['id'])
        elif is_sub:
            best = max(best, 0.85)
            substring_ids.append(item['id'])
        scored.append((best, is_exact, is_sub, item))

    scored.sort(key=lambda x: (-x[0], x[3]['id']))

    def _to_candidate(score, is_exact, is_sub, item):
        return {
            'id': item['id'],
            'name': item['name'],
            'label': f"{item['id']} — {item['name']}",
            'category': item['category'],
            'unit': item['unit'],
            'family': item['family'],
            'score': round(score, 4),
            'match_reason': 'EXACT' if is_exact else 'SUBSTRING' if is_sub else 'SIMILARITY',
            'distinction_note': CANONICAL_DISTINCTIONS.get(item['id']),
        }

    if len(exact_ids) == 1:
        top = next(x for x in scored if x[3]['id'] == exact_ids[0])
        return {
            'query': query,
            'status': 'EXACT',
            'requires_confirmation': False,
            'confirmed_item_type_id': top[3]['id'],
            'suggested_item_type_id': top[3]['id'],
            'candidates': [_to_candidate(*x) for x in scored[:limit] if x[0] >= 0.45],
        }

    if len(substring_ids) > 1:
        sub_cands = [_to_candidate(*x) for x in scored if x[2]][:limit]
        return {
            'query': query,
            'status': 'AMBIGUOUS',
            'requires_confirmation': True,
            'confirmed_item_type_id': None,
            'suggested_item_type_id': None,
            'candidates': sub_cands,
        }

    if len(substring_ids) == 1:
        top = next(x for x in scored if x[3]['id'] == substring_ids[0])
        return {
            'query': query,
            'status': 'SUGGEST_CONFIRMATION',
            'requires_confirmation': True,
            'confirmed_item_type_id': None,
            'suggested_item_type_id': top[3]['id'],
            'candidates': [_to_candidate(*x) for x in scored[:limit] if x[0] >= 0.45],
        }

    top_score = scored[0][0] if scored else 0.0
    second_score = scored[1][0] if len(scored) > 1 else 0.0
    if top_score >= 0.75 and (top_score - second_score) >= 0.10:
        return {
            'query': query,
            'status': 'SUGGEST_CONFIRMATION',
            'requires_confirmation': True,
            'confirmed_item_type_id': None,
            'suggested_item_type_id': scored[0][3]['id'],
            'candidates': [_to_candidate(*x) for x in scored[:limit] if x[0] >= 0.45],
        }

    close = [_to_candidate(*x) for x in scored[:limit] if x[0] >= 0.55]
    if close:
        return {
            'query': query,
            'status': 'AMBIGUOUS',
            'requires_confirmation': True,
            'confirmed_item_type_id': None,
            'suggested_item_type_id': None,
            'candidates': close,
        }

    return {
        'query': query,
        'status': 'UNSUPPORTED',
        'requires_confirmation': False,
        'confirmed_item_type_id': None,
        'suggested_item_type_id': None,
        'candidates': [],
    }


def build_line_payload(
    item_type_id: str,
    subtype: str | None,
    raw_attrs: dict,
    *,
    mode: str,
    quantity: int,
    condition: str,
    expiry_date: str | None = None,
    include_metadata: bool = True,
) -> dict:
    """Build normalized supply/demand line payload (set include_metadata=False for strict API schema)."""
    if mode not in ('donation', 'request'):
        raise ValueError('Unsupported mode')
    if not isinstance(raw_attrs, dict):
        raise ValueError('Attributes must be a dict')
    is_supply = mode == 'donation'
    if is_supply:
        attrs = {k: (None if v == '' else v) for k, v in raw_attrs.items()}
        item = validate_attributes(item_type_id, subtype, attrs, supply=True)
        payload = {
            'item_type_id': item['id'],
            'subtype': subtype,
            'attributes': attrs,
            'quantity': quantity,
            'condition': condition,
            'expiry_date': expiry_date,
        }
        if include_metadata:
            payload['category'] = item['category']
            payload['unit'] = item['unit']
        return payload
    reqs = {k: v for k, v in raw_attrs.items() if v is not None and v != ''}
    item = validate_request_requirements(item_type_id, subtype, reqs)
    payload = {
        'item_type_id': item['id'],
        'subtype': subtype,
        'requirements': reqs,
        'quantity': quantity,
        'min_condition': condition,
    }
    if include_metadata:
        payload['category'] = item['category']
        payload['unit'] = item['unit']
    return payload


def get_catalog_fingerprint() -> str:
    payload = json.dumps(BY_ID, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)
    return hashlib.sha256(payload.encode('utf-8')).hexdigest()


def definition_matches_seed(value, seed) -> bool:
    try:
        return json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False) == json.dumps(
            seed, sort_keys=True, separators=(',', ':'), allow_nan=False)
    except (TypeError, ValueError):
        return False


def read_catalog_sync_status(conn) -> dict:
    """Verify DB item_types seed matches Python CATALOG and read real DB policy_status."""
    rows = conn.execute(
        'SELECT id, name, category, unit, token_cost, definition_json, active FROM item_types ORDER BY id'
    ).fetchall()
    db_by_id = {r['id']: r for r in rows}
    mismatches: list[str] = []
    definition_mismatches: list[str] = []
    seed_cost_mismatches: list[str] = []

    for item_id, item in sorted(BY_ID.items()):
        row = db_by_id.get(item_id)
        if row is None:
            mismatches.append(f'missing:{item_id}')
            definition_mismatches.append(f'missing:{item_id}')
            continue
        try:
            db_def = json.loads(row['definition_json'])
        except (TypeError, ValueError):
            mismatches.append(f'invalid_json:{item_id}')
            definition_mismatches.append(f'invalid_json:{item_id}')
            continue
        structural = (any(row[k] != item[k] for k in ('name', 'category', 'unit')) or not definition_matches_seed(db_def, item))
        cost = row['token_cost'] != item['token_cost']
        if structural:
            definition_mismatches.append(f'divergent:{item_id}')
        if cost:
            seed_cost_mismatches.append(item_id)
        if structural or cost:
            mismatches.append(f'divergent:{item_id}')

    for extra_id in sorted(set(db_by_id) - set(BY_ID)):
        mismatches.append(f'extra:{extra_id}')
        definition_mismatches.append(f'extra:{extra_id}')

    policy_row = conn.execute("SELECT value_json FROM settings WHERE key='policy_status'").fetchone()
    policy_status = DEFAULT_SETTINGS['policy_status']
    if policy_row is not None:
        try:
            parsed = json.loads(policy_row['value_json'])
            if isinstance(parsed, str) and parsed.strip():
                policy_status = parsed.strip()
        except (TypeError, ValueError):
            policy_status = DEFAULT_SETTINGS['policy_status']

    return {
        'catalog_version': CATALOG_VERSION,
        'catalog_fingerprint': get_catalog_fingerprint(),
        'in_sync': len(mismatches) == 0,
        'mismatches': mismatches,
        'definition_in_sync': not definition_mismatches,
        'definition_mismatches': definition_mismatches,
        'seed_cost_mismatches': seed_cost_mismatches,
        'policy_status': policy_status,
        'item_count': len(CATALOG),
        'active_count': sum(1 for r in rows if r['active'] == 1),
    }


def catalog_drift(conn, item_type_id: str) -> str | None:
    """R2-06: the DB row must still match the canonical catalog item. Returns a reason, or None.
    Compares name/category/unit too: a unit change does not touch definition_json."""
    seed = BY_ID.get(item_type_id)
    row = conn.execute('SELECT name, category, unit, definition_json FROM item_types WHERE id=?',
                       (item_type_id,)).fetchone()
    if seed is None or row is None:
        return 'item type is no longer in the catalog'
    if (row['name'], row['category'], row['unit']) != (seed['name'], seed['category'], seed['unit']):
        return 'catalog name, category or unit changed since the draft was saved'
    try:
        definition = json.loads(row['definition_json'])
    except (TypeError, ValueError):
        return 'catalog definition is malformed'
    if not definition_matches_seed(definition, seed):
        return 'catalog definition changed since the draft was saved'
    return None

