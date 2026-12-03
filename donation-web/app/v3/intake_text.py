"""Conservative offline intake extraction, not an approval or a matching policy.

Explicit fields only; unrecognised/ambiguous phrases require human confirmation.
The catalog remains the sole authority for IDs and attribute types.
"""
import re
import unicodedata
from app.v3.catalog import CATALOG, donation_unconfirmed_fields
from app.v3.rules.resolver import resolve_text


def normalize(text):
    return ''.join(c for c in unicodedata.normalize('NFD', text.lower()) if unicodedata.category(c) != 'Mn').replace('đ', 'd')


def word(text, phrase):
    return bool(re.search(r'(?<!\w)' + re.escape(phrase) + r'(?!\w)', text))


def find_items(text):
    original = unicodedata.normalize("NFC", text.lower())
    text = normalize(original)
    hits = []
    for item in CATALOG:
        for term in [item['id'].replace('_', ' '), item['name'], *item['aliases'], *({"INSTANT_NOODLES": ["gói mì" ]}.get(item["id"], []))]:
            for m in re.finditer(r'(?<!\w)' + re.escape(normalize(term)) + r'(?!\w)', text):
                segment = original[m.start():m.end()]
                # Vietnamese unaccented 'tay' is also 'hand' in xách tay, not an eraser.
                if item['id']=='ERASER' and normalize(segment)=='tay' and re.search(r'\bxach\s+$', text[:m.start()]):
                    continue
                # Accent-sensitive input must not turn vớ into vở or gói into gối.
                if any(ord(c) > 127 for c in segment) and segment != term.lower():
                    continue
                hits.append((m.start(), m.end(), item))
    # longest overlapping alias wins, distinct mentions remain separate
    selected = []
    for h in sorted(hits, key=lambda h: (-(h[1]-h[0]), h[0], h[2]['id'])):
        if not any(h[0] < x[1] and x[0] < h[1] for x in selected):
            # Equal-length identical span mapping to distinct IDs is ambiguous.
            if any(x[:2] == h[:2] and x[2]['id'] != h[2]['id'] for x in hits):
                return []
            selected.append(h)
    return sorted(selected, key=lambda h: h[0])


# Do not turn numbers belonging to size, date, page count or measurements into quantity.
_MEASURE = re.compile(r'^\s*(?:g|gram|kg|ml|l|lit|cm|mm|inch|inches|trang|pages?|tuoi)\b')
_NUMBER = re.compile(r'(?<![\w.])[-+]?\d+(?:[.,]\d+)?(?![\w.])')


def quantity(text):
    candidates = []
    for m in _NUMBER.finditer(text):
        before, tail = text[:m.start()], text[m.end():]
        if _MEASURE.match(tail) or re.search(r'(?:size|co|lop|kho|han|hsd)\s*$', before):
            continue
        if re.match(r'[-/]\d', tail) or re.search(r'\d[-/]$', before):
            continue
        candidates.append(m.group())
    if len(candidates) != 1 or not candidates[0].isdigit():
        return None
    q = int(candidates[0])
    return q if 1 <= q <= 100000 else None


_SUBTYPES = {
    'BACKPACK': {'LAPTOP': ['laptop'], 'KIDS': ['tre em','mam non'], 'SCHOOL': ['hoc sinh','di hoc'], 'GENERAL': ['pho thong','da dung']},
    'SCHOOL_BAG': {'HAND_CARRY':['xach tay'], 'SHOULDER':['deo cheo','deo vai']},
    'NOTEBOOK': {'GRID':['o ly','o li'], 'LINED':['ke ngang'], 'PLAIN':['khong dong','giay trang','khong ke']},
    'BALLPOINT_PEN': {'CAPPED':['co nap'], 'RETRACTABLE':['bam']},
    'PENCIL': {'WOOD':['go'], 'MECHANICAL':['kim','bam']},
    'RULER': {'STRAIGHT':['thang'], 'SET':['bo thuoc']},
    'PENCIL_CASE': {'HARD':['hop cung'], 'POUCH':['tui but']},
    'JACKET': {'WARM':['ao am','giu am'], 'LIGHT':['mong','nhe']},
    'TROUSERS': {'JEANS':['jeans','bo'], 'FABRIC':['vai'], 'SPORT':['the thao']},
    'SHORTS': {'SPORT':['the thao'], 'GENERAL':['thuong']},
    'SHOES': {'SPORT':['the thao'], 'GENERAL':['thuong']},
    'SANDALS': {'SLIDE':['dep le','dep quai ngang'], 'SANDAL':['quai hau','sandal']},
    'SOCKS': {'SHORT':['co ngan'], 'LONG':['co dai']},
    'BLANKET': {'WARM':['giu am','day'], 'LIGHT':['mong','nhe']},
    'TOWEL': {'FACE':['mat'], 'BATH':['tam']},
}
for _id in ('SHIRT','T_SHIRT'):
    _SUBTYPES[_id] = {'SHORT_SLEEVE':['tay ngan'], 'LONG_SLEEVE':['tay dai']}


def subtype(item, text, *, supply):
    found = {key for key, words in _SUBTYPES.get(item['id'], {}).items() if any(word(text, w) for w in words)}
    if len(found) == 1:
        return next(iter(found)), False
    if len(found) > 1:
        return None, True
    if supply and len(item['subtypes']) == 1:
        return item['subtypes'][0], False
    return None, supply


def condition(original, mode):
    n = normalize(original)
    if re.search(r'\b(?:khong con tot|khong tot|khong moi|khong con dung|hong|rach|unusable|vo hong)\b', n):
        return None  # do not infer whether still usable
    if re.search(r'\b(?:con dung tot|con tot|tam duoc|da qua su dung|da su dung|usable)\b', n) or re.search(r'\b(?:cũ|khá)\b', original.lower()):
        return 'USABLE'
    if re.search(r'\b(?:nguyen ven|chua dung|good|new)\b', n) or re.search(r'\b(?:mới|tốt)\b', original.lower()):
        return 'GOOD'
    return 'USABLE' if mode == 'request' else None


def attributes(item, text):
    attrs = {}
    specs = item['attributes']
    def put(key, value):
        if key in specs:
            attrs[key] = value
    if 'paper_size' in specs:
        for size in ('A4','A5','B5'):
            if word(text, size.lower()): put('paper_size', size)
    for key, pattern in [('pages',r'\b(\d+)\s*trang\b'),('capacity_l',r'\b(\d+)\s*(?:lit|l)\b'),('net_g',r'\b(\d+)\s*(?:g|gram)\b'),('volume_ml',r'\b(\d+)\s*ml\b'),('size_eu',r'\b(?:size|co)\s*(\d+)\b'),('max_laptop_inches',r'\b(13|14|15[.,]6|17)\s*(?:inch|inches)\b')]:
        m = re.search(pattern,text)
        if m and key in specs:
            put(key, int(m[1]) if specs[key]['kind']=='int' else m[1].replace(',','.'))
    if word(text,'khong chong nuoc'): put('water_resistance','NONE')
    elif word(text,'khang nuoc'): put('water_resistance','RESISTANT')
    elif word(text,'chong nuoc'): put('water_resistance','WATERPROOF')
    if word(text,'co ngan laptop'): put('laptop_compartment','YES')
    if word(text,'khong co ngan laptop'): put('laptop_compartment','NO')
    uncertain = re.search(r'\b(?:chua ro|khong ro|co the|hinh nhu|chua chac|khong chac)\b', text)
    if not uncertain and any(word(text,x) for x in ('niem phong','nguyen seal','sealed','chua mo')): put('sealed','YES')
    if any(word(text,x) for x in ('da mo','mat seal','khong niem phong','khong con niem phong','khong sealed','khong nguyen seal','chua niem phong','khong chua mo')): put('sealed','NO')
    if not uncertain and word(text,'du doi'): put('complete_pair','YES')
    if any(word(text,x) for x in ('thieu doi','khong du doi','khong thanh doi','chua du doi')): put('complete_pair','NO')
    for key, phrases in {
        'works': ('viet duoc', 'but hoat dong'),
        'straps_intact': ('quai con nguyen', 'quai nguyen ven'),
        'strap_intact': ('quai con nguyen', 'quai nguyen ven'),
        'zipper_works': ('khoa keo hoat dong', 'khoa keo con tot'),
        'closure_works': ('khoa dong mo hoat dong', 'khoa con tot'),
    }.items():
        # Conservative: a negation/uncertainty anywhere in this chunk prevents
        # positive inference. The donor can confirm manually instead.
        if not re.search(r'\b(?:khong|chua ro|khong ro|co the|hinh nhu|hong|dut|rach)\b', text):
            if any(word(text, phrase) for phrase in phrases): put(key, 'YES')
    for key, phrases in {
        'works':  ('khong viet duoc', 'khong hoat dong'),
        'straps_intact': ('quai bi hong', 'quai hong', 'quai dut'),
        'strap_intact': ('quai bi hong', 'quai hong', 'quai dut'),
        'zipper_works': ('khoa keo bi hong', 'khoa keo hong', 'khoa keo khong hoat dong'),
        'closure_works': ('khoa bi hong', 'khoa hong', 'khoa khong hoat dong'),
    }.items():
        if any(word(text, phrase) for phrase in phrases): put(key, 'NO')
    for phrase, value in [('co nho','SMALL'),('co vua','MEDIUM'),('co lon','LARGE')]:
        if word(text,phrase) and value in specs.get('size',{}).get('values',[]): put('size',value)
    m = re.search(r'\bsize\s*(xs|s|m|l|xl|xxl)\b',text)
    if m and m[1].upper() in specs.get('size',{}).get('values',[]): put('size',m[1].upper())
    return attrs


def extract(text, mode):
    """Return lines + missing fields. Offline only supports explicit common phrases."""
    norm = normalize(text)
    # Keep original accents for condition; separator matches use original text.
    if re.search(r'\b(?:hoac|hay)\b', norm):
        return [], ['lines.choice']
    chunks = re.split(r'\s+(?:và|va|cùng|cung)\s+|[;\n]+|,\s*(?=[+-]?\d+\s+(?!trang\b|g\b|ml\b|cm\b))', text, flags=re.I)
    # 'và' may join two safety confirmations, not two separate items. Merge
    # only explicit known qualifier-only chunks, never an unknown item.
    merged = []
    for chunk in chunks:
        if merged and normalize(chunk).strip(' ,.') in {
            'quai con nguyen','quai nguyen ven','khoa keo hoat dong','khoa keo con tot',
            'khoa dong mo hoat dong','khoa con tot','viet duoc','but hoat dong',
            'quai bi hong','quai hong','quai dut','khoa keo bi hong','khoa keo hong',
            'khoa keo khong hoat dong','khoa bi hong','khoa hong','khoa khong hoat dong',
            'khong viet duoc','khong hoat dong','du doi','khong du doi','niem phong','da mo',
        }:
            merged[-1] += ', ' + chunk
        else:
            merged.append(chunk)
    lines, missing = [], []
    for chunk in merged:
        n = normalize(chunk)
        hits = find_items(chunk)
        if len(hits) != 1:
            missing.append(f'lines.{len(lines)}.item_type_id')
            continue
        _, _, item = hits[0]
        i = len(lines)
        q = quantity(n)
        sub, ambiguous_sub = subtype(item,n,supply=mode=='donation')
        attrs = attributes(item,n)
        cond = condition(chunk,mode)
        if q is None: missing.append(f'lines.{i}.quantity')
        if ambiguous_sub: missing.append(f'lines.{i}.subtype')
        if cond is None: missing.append(f'lines.{i}.condition' if mode=='donation' else f'lines.{i}.min_condition')
        if mode=='donation':
            expiry = re.search(r'\b\d{4}-\d{2}-\d{2}\b',n)
            expiry = expiry[0] if expiry else None
            if item['category'] in ('PACKAGED_FOOD','BEVERAGE') and not expiry: missing.append(f'lines.{i}.expiry_date')
            for key in donation_unconfirmed_fields(item['id'], attrs):
                missing.append(f'lines.{i}.attributes.{key}')
            line = dict(item_type_id=item['id'],subtype=sub,quantity=q,attributes=attrs,condition=cond,expiry_date=expiry)
        else:
            line = dict(item_type_id=item['id'],subtype=sub,quantity=q,requirements=attrs,min_condition=cond)
        # Unknown meaningful qualifier -> do not claim READY. This is deliberately conservative.
        if re.search(r'\b(?:quan doi|chuyen dung|khong ro|chua ro|chua chac|khong chac|hinh nhu|co the|khoang|tam|hon|it nhat|toi da|khong qua)\b',n) or re.search(r'\bvài\b',chunk,re.I) or re.search(r'\bvai\s+(?:cai|chiec|quyen|doi|hop|goi)\b',n):
            missing.append(f'lines.{i}.confirmation')
        lines.append(line)
    return lines, list(dict.fromkeys(missing))

def find_items(text):
    if not text or not str(text).strip():
        return []
    res = resolve_text(text, mode="intake", catalog_items=CATALOG)
    # Có từ cần làm rõ hoặc ngoài catalog mà không có khớp rõ ràng -> tránh đoán bừa
    if not res["matched"] and (res["clarify"] or res["out_of_catalog"]):
        return []

    by_id = {item["id"]: item for item in CATALOG}
    hits = []
    for m in res["matched"]:
        item = by_id.get(m["item_type_id"])
        if item is not None:
            start, end = m["span"]
            hits.append((start, end, item))

    # Nếu đầu vào không dấu, chỉ lấy gợi ý khi không bị chặn/mơ hồ
    if not hits and not res["has_diacritics"] and not res["clarify"] and not res["out_of_catalog"] and not res["blocked"]:
        for s in res["suggestions"]:
            item = by_id.get(s["item_type_id"])
            if item is not None:
                start, end = s["span"]
                hits.append((start, end, item))

    selected = []
    for h in sorted(hits, key=lambda h: (-(h[1] - h[0]), h[0], h[2]["id"])):
        if not any(h[0] < x[1] and x[0] < h[1] for x in selected):
            if any(x[:2] == h[:2] and x[2]["id"] != h[2]["id"] for x in hits):
                return []
            selected.append(h)
    return sorted(selected, key=lambda h: h[0])

def prepare_text_for_ai(text: str) -> dict:
    res = resolve_text(text, mode="ai_norm", catalog_items=CATALOG)
    return {
        "normalized_text": res["normalized"],
        "matched_item_ids": [m["item_type_id"] for m in res["matched"]],
        "suggested_item_ids": [s["item_type_id"] for s in res["suggestions"]],
        "clarify_terms": res["clarify"],
        "out_of_catalog": res["out_of_catalog"],
        "blocked_phrases": res["blocked"],
    }
