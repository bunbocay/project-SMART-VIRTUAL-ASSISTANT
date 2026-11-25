"""Shared seed catalog. Proposed token weights, not an approved policy."""
from app.common.contracts import normalize_name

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
    q=normalize_name(query)
    if not q: return CATALOG
    return [x for x in CATALOG if any(q in normalize_name(v) for v in [x['name'],*x['aliases']])]

def validate_attributes(item_type_id, subtype, attrs, *, supply):
    item=BY_ID.get(item_type_id)
    if item is None: raise ValueError('Unsupported item type')
    if subtype not in item['subtypes'] and (supply or subtype is not None): raise ValueError('Unsupported subtype')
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
