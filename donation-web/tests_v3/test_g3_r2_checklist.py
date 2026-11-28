"""Checklist R02-R07, R09, R13 from G3 Review Round 2 (see the review doc, section 5).

Interleavings are deterministic: a hook inside media.store() runs a second request before the
first request reaches its write transaction. That reproduces the race without threads.
"""
import hashlib
import json
from io import BytesIO
import pytest
from PIL import Image
from app.v3 import database as db, donation_media as media, inventory_service
from app.v3.contracts import Assessment, LotIn
from app.v3.routers import donations as droutes
from app.v3.service_errors import ServiceError
from main import app
from tests_v3.g3_helpers import notebook, food, count
from tests_v3.test_g3_media_submit import png, upload
from tests_v3.test_g3_inventory import lot_dict
from tests_v3.test_g4_token_submit import notebook_payload
from tests_v3.test_external_g3_review import e, create, review, submit  # noqa: F401
from tests_v3.test_v3_four_group_integration import fake_groq
from tests_v3.test_g3_r2_fixes import sample_attrs, line_for, approved_lot


def upload_files():
    return list(media.UPLOAD_DIR.glob('*')) if media.UPLOAD_DIR.exists() else []


def form_json(c, d, form_id):
    return c.get(f'/api/v3/donations/{form_id}', headers=d).json()


def hook_store(monkeypatch, action):
    """Run `action()` once, after the first file is stored and before its write transaction.
    One-shot: the action itself may upload, which would otherwise re-enter this hook forever."""
    orig = media.store
    fired = []

    def wrapped(*args):
        result = orig(*args)
        if not fired:
            fired.append(True)
            action()
        return result
    monkeypatch.setattr(media, 'store', wrapped)


# ---- R02: food/drink and expiry are refused before AI and before stock ----------------------

def test_r02_expired_food_refused_before_ai(e):
    c, a, d, r = e
    f = create(c, d, [food(expiry='2020-01-01')])
    assert upload(c, d, f['id'], f['lines'][0]['id'], png()).status_code == 201
    res = submit(c, d, f)
    assert res.status_code == 422, res.text
    assert 'expired' in res.text
    assert form_json(c, d, f['id'])['status'] == 'DRAFT'
    assert count('SELECT count(*) FROM ai_assessments') == 0
    assert count('SELECT count(*) FROM inventory_lots') == 0


def test_r02_food_not_good_refused_before_ai(e):
    c, a, d, r = e
    line = food()
    line['condition'] = 'USABLE'
    f = create(c, d, [line])
    assert upload(c, d, f['id'], f['lines'][0]['id'], png()).status_code == 201
    res = submit(c, d, f)
    assert res.status_code == 422, res.text
    assert 'condition GOOD' in res.text
    assert count('SELECT count(*) FROM ai_assessments') == 0


def test_r02_food_without_expiry_refused_before_ai(e):
    c, a, d, r = e
    # Refused when the line is created ("Expiry required"), so nothing can reach AI or stock.
    res = c.post('/api/v3/donations', headers=d, json={'lines': [food(expiry=None)]})
    assert res.status_code == 422, res.text
    assert 'Expiry' in res.text
    assert count('SELECT count(*) FROM ai_assessments') == 0


# ---- R03: upload interleaved with edit / cancel / submit -----------------------------------

def test_r03_edit_race_leaves_no_stale_image_and_no_file(e, monkeypatch):
    c, a, d, r = e
    f = create(c, d, [notebook(2)])
    lid = f['lines'][0]['id']

    def edit():
        assert c.patch(f'/api/v3/donations/{f["id"]}', headers=d, json={'lines': [notebook(5)]}).status_code == 200
    hook_store(monkeypatch, edit)
    assert upload(c, d, f['id'], lid, png()).status_code == 409
    assert count('SELECT count(*) FROM donation_images') == 0
    assert upload_files() == []
    body = form_json(c, d, f['id'])
    assert body['revision'] == 2 and body['lines'][0]['image_ids'] == []


def test_r03_cancel_race_refuses_upload_and_cleans_file(e, monkeypatch):
    c, a, d, r = e
    f = create(c, d, [notebook(2)])
    lid = f['lines'][0]['id']

    def cancel():
        assert c.post(f'/api/v3/donations/{f["id"]}/cancel', headers=d).status_code == 200
    hook_store(monkeypatch, cancel)
    assert upload(c, d, f['id'], lid, png()).status_code == 409
    assert count('SELECT count(*) FROM donation_images') == 0
    assert upload_files() == []
    assert form_json(c, d, f['id'])['status'] == 'CANCELLED'


def test_r03_submit_race_refuses_upload_and_cleans_file(e, monkeypatch):
    c, a, d, r = e
    f = create(c, d, [notebook(2)])
    lid = f['lines'][0]['id']
    assert upload(c, d, f['id'], lid, png()).status_code == 201  # first photo is valid at revision 1

    def sub():
        assert submit(c, d, f).status_code == 200  # no AI key -> UNAVAILABLE, still PENDING_REVIEW
    hook_store(monkeypatch, sub)
    assert upload(c, d, f['id'], lid, png()).status_code == 409
    assert count('SELECT count(*) FROM donation_images') == 1
    assert len(upload_files()) == 1  # only the first photo's file, no orphan from the refused upload


# ---- R04: concurrent uploads never exceed the per-line cap, no orphan files ----------------

def test_r04_competing_upload_fills_cap_and_loser_is_refused_without_orphan(e, monkeypatch):
    c, a, d, r = e
    f = create(c, d, [notebook(2)])
    lid = f['lines'][0]['id']
    assert upload(c, d, f['id'], lid, png()).status_code == 201
    assert upload(c, d, f['id'], lid, png()).status_code == 201  # two photos stored

    # A third upload (the loser) is stored; before its write runs, a fourth takes the last slot.
    # Cap is 3 per line: the loser must be refused with 409, its file removed.
    def winner():
        assert upload(c, d, f['id'], lid, png()).status_code == 201
    hook_store(monkeypatch, winner)
    res = upload(c, d, f['id'], lid, png())
    assert res.status_code == 409, res.text
    assert count('SELECT count(*) FROM donation_images') == media.MAX_IMAGES_PER_LINE
    assert len(upload_files()) == media.MAX_IMAGES_PER_LINE  # no orphan from the refused upload


# ---- R05: image rejection is consistent, nothing reaches stock -----------------------------

def test_r05_pixel_overflow_rejected(e):
    c, a, d, r = e
    f = create(c, d, [notebook(2)])
    b = BytesIO()
    Image.new('RGB', (5001, 5001)).save(b, 'PNG')  # 25,010,001 px, each side within 10000
    res = upload(c, d, f['id'], f['lines'][0]['id'], b.getvalue())
    assert res.status_code == 422, res.text
    assert count('SELECT count(*) FROM donation_images') == 0


def test_r05_malformed_png_rejected(e):
    c, a, d, r = e
    f = create(c, d, [notebook(2)])
    res = upload(c, d, f['id'], f['lines'][0]['id'], png()[:40])  # valid signature, truncated body
    assert res.status_code == 422, res.text
    assert upload_files() == []


def test_r05_missing_decoder_fails_closed(e, monkeypatch):
    c, a, d, r = e
    f = create(c, d, [notebook(2)])
    monkeypatch.setattr(media, 'Image', None)
    res = upload(c, d, f['id'], f['lines'][0]['id'], png())
    assert res.status_code == 503, res.text
    assert count('SELECT count(*) FROM donation_images') == 0
    assert upload_files() == []


# ---- R06: valid JPEG/PNG/WebP at the limits are accepted with the right hash and revision ----

def _encoded(fmt, size):
    b = BytesIO()
    Image.new('RGB', size).save(b, fmt)
    return b.getvalue()


@pytest.mark.parametrize('fmt,mime,size', [
    ('JPEG', 'image/jpeg', (10000, 1)),
    ('WEBP', 'image/webp', (10000, 1)),
    ('PNG', 'image/png', (10000, 2500)),  # exactly 25,000,000 px: the pixel limit itself
])
def test_r06_valid_limit_images_are_accepted(e, fmt, mime, size):
    c, a, d, r = e
    f = create(c, d, [notebook(2)])
    data = _encoded(fmt, size)
    res = upload(c, d, f['id'], f['lines'][0]['id'], data, mime=mime)
    assert res.status_code == 201, res.text
    with db.get_db() as conn:
        row = conn.execute('SELECT sha256, revision, mime_type FROM donation_images').fetchone()
    assert row['sha256'] == hashlib.sha256(data).hexdigest()
    assert row['revision'] == f['revision']
    assert row['mime_type'] == mime


# ---- R07: SCHOOL_BAG / BACKPACK: YES is accepted; port refuses an unsafe lot -----------------

@pytest.mark.parametrize('item_id', ['SCHOOL_BAG', 'BACKPACK'])
def test_r07_all_safety_fields_yes_is_accepted(e, item_id):
    c, a, d, r = e
    attrs = sample_attrs(item_id)
    for k in ('strap_intact', 'straps_intact', 'closure_works', 'zipper_works'):
        if k in attrs:
            attrs[k] = 'YES'
    f = create(c, d, [line_for(item_id, attrs)])
    assert upload(c, d, f['id'], f['lines'][0]['id'], png()).status_code == 201
    res = submit(c, d, f)
    assert res.status_code == 200, res.text


def test_r07_port_refuses_unsafe_lot(e):
    """The G3 port's own safety rule refuses an unsafe SCHOOL_BAG lot, even if G6 passes it.
    Called directly: a DB trigger blocks setting an unreviewed form to APPROVED by SQL."""
    from app.v3.catalog import BY_ID
    unsafe = sample_attrs('SCHOOL_BAG', strap_intact='NO', closure_works='YES')
    line = {'id': 1, 'item_type_id': 'SCHOOL_BAG', 'subtype': 'HAND_CARRY',
            'attributes_json': json.dumps(unsafe, sort_keys=True), 'condition': 'GOOD', 'expiry_date': None}
    lot = LotIn(**lot_dict(1, line_for('SCHOOL_BAG', unsafe), 1))
    with pytest.raises(ServiceError) as exc:
        inventory_service._check_lot_against_line(lot, line, BY_ID['SCHOOL_BAG'])
    assert 'strap_intact' in exc.value.message
    # Same line with every safety field YES passes the port rule.
    safe = sample_attrs('SCHOOL_BAG', strap_intact='YES', closure_works='YES')
    line['attributes_json'] = json.dumps(safe, sort_keys=True)
    inventory_service._check_lot_against_line(LotIn(**lot_dict(1, line_for('SCHOOL_BAG', safe), 1)), line, BY_ID['SCHOOL_BAG'])


# ---- R09: catalog drift while the AI call is running fails closed ---------------------------

class _DriftingAI:
    def __init__(self, mutate):
        self.mutate = mutate

    def assess_donation(self, snapshot, paths):
        self.mutate()
        return Assessment.model_validate({'status': 'PASS', 'summary': 'synthetic', 'flags': []})


@pytest.mark.parametrize('mutation', [
    "UPDATE item_types SET unit='PIECE' WHERE id='NOTEBOOK'",
    "UPDATE item_types SET active=0 WHERE id='NOTEBOOK'",
])
def test_r09_catalog_drift_during_ai_is_discarded(e, mutation):
    c, a, d, r = e
    f = create(c, d, [notebook(5)])
    assert upload(c, d, f['id'], f['lines'][0]['id'], png()).status_code == 201

    def mutate():
        with db.get_db(write=True) as conn:
            conn.execute(mutation)
    app.dependency_overrides[droutes.get_donation_ai] = lambda: _DriftingAI(mutate)
    try:
        res = submit(c, d, f)
    finally:
        app.dependency_overrides.pop(droutes.get_donation_ai, None)
    assert res.status_code == 409, res.text
    assert count("SELECT count(*) FROM ai_assessments") == 0
    assert form_json(c, d, f['id'])['status'] != 'PENDING_REVIEW'


# ---- R13: reserved and received stock: no negative quantities, G4/G6 flow stays intact ------

def _reserved_lot(c, a, d, r, monkeypatch):
    fake_groq(monkeypatch, {'status': 'PASS', 'summary': 'synthetic test', 'flags': []})
    monkeypatch.setenv('AI_VISION_MODEL', 'synthetic-vision')
    lot = approved_lot(c, a, d, qty=5)
    req = c.post('/api/v3/requests', headers=r, json=notebook_payload(2))
    assert req.status_code == 201, req.text
    assert c.post(f'/api/v3/requests/{req.json()["id"]}/submit', headers=r).status_code == 200
    run = c.post('/api/v3/allocation/runs', headers=a, json={'algorithm': 'A', 'alpha': None})
    assert run.status_code == 201, run.text
    assert c.post(f'/api/v3/admin/allocation/runs/{run.json()["id"]}/decision', headers=a,
                  json={'decision': 'APPROVED'}).status_code == 200
    return lot


def test_r13_withdraw_above_free_stock_is_refused_and_never_negative(e, monkeypatch):
    c, a, d, r = e
    _reserved_lot(c, a, d, r, monkeypatch)
    lot = c.get('/api/v3/inventory', headers=a).json()[0]
    assert lot['reserved_quantity'] > 0
    too_much = lot['available_quantity'] + 1
    res = c.post(f'/api/v3/inventory/{lot["id"]}/withdraw', headers=a,
                 json={'quantity': too_much, 'reason': 'synthetic'})
    assert res.status_code in (409, 422), res.text
    after = c.get('/api/v3/inventory', headers=a).json()[0]
    assert after['withdrawn_quantity'] == lot['withdrawn_quantity']
    assert after['reserved_quantity'] == lot['reserved_quantity']
    assert after['available_quantity'] >= 0


def test_r13_withdraw_exact_free_stock_leaves_zero_not_negative(e, monkeypatch):
    c, a, d, r = e
    _reserved_lot(c, a, d, r, monkeypatch)
    lot = c.get('/api/v3/inventory', headers=a).json()[0]
    free = lot['available_quantity']
    if free > 0:
        res = c.post(f'/api/v3/inventory/{lot["id"]}/withdraw', headers=a,
                     json={'quantity': free, 'reason': 'synthetic'})
        assert res.status_code == 200, res.text
    after = c.get('/api/v3/inventory', headers=a).json()[0]
    assert after['available_quantity'] == 0
    assert after['reserved_quantity'] == lot['reserved_quantity']  # commitments untouched by stock actions
