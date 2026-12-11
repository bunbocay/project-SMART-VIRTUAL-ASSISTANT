"""Regression tests for the G3 Review Round 2 blockers (R2-01..R2-06 + donor.js 2xx check).

Reuses the fixture and helpers of the reviewer probe so both run against the same app wiring.
"""
import pytest
from io import BytesIO
from PIL import Image
from app.v3 import database as db, donation_media as media
from app.v3.catalog import BY_ID
from app.v3.review_service import MAX_IMAGE_DIMENSION as G6_MAX_DIMENSION
from tests_v3.g3_helpers import notebook, count
from tests_v3.test_g3_media_submit import png, upload
from tests_v3.test_g3_inventory import lot_dict
from tests_v3.test_external_g3_review import e, create, review, submit  # noqa: F401  (fixture + helpers)


def sample_attrs(item_id, **overrides):
    """Valid attributes for a catalog item: first enum value, minimum int, short text."""
    attrs = {}
    for key, spec in BY_ID[item_id]['attributes'].items():
        if spec['kind'] == 'enum':
            attrs[key] = spec['values'][0]
        elif spec['kind'] == 'int':
            attrs[key] = spec['min']
        else:
            attrs[key] = 'synthetic'
    attrs.update(overrides)
    return attrs


def line_for(item_id, attrs=None, **extra):
    return {'item_type_id': item_id, 'subtype': BY_ID[item_id]['subtypes'][0],
            'attributes': attrs if attrs is not None else sample_attrs(item_id),
            'condition': 'GOOD', 'quantity': 1, **extra}


def form_status(c, d, form_id):
    return c.get(f'/api/v3/donations/{form_id}', headers=d).json()['status']


# ---- R2-01: category OTHER must not force 'sealed' on non-hygiene items --------------------------

@pytest.mark.parametrize('item_id', ['BLANKET', 'PILLOW', 'MAT', 'BED_SHEET', 'TOWEL'])
def test_r2_01_non_hygiene_other_items_submit_and_approve(e, item_id):
    c, a, d, r = e
    assert 'sealed' not in BY_ID[item_id]['required']
    f = create(c, d, [line_for(item_id)])
    lid = f['lines'][0]['id']
    assert upload(c, d, f['id'], lid, png()).status_code == 201
    sub = submit(c, d, f)
    assert sub.status_code == 200, sub.text
    assert sub.json()['status'] == 'PENDING_REVIEW'
    rv = review(c, a, f, [lot_dict(lid, line_for(item_id), 1)])
    assert rv.status_code == 200, rv.text


@pytest.mark.parametrize('item_id', ['SOAP', 'TOOTHBRUSH', 'TOOTHPASTE'])
def test_r2_01_hygiene_sealed_no_or_missing_is_rejected_before_ai(e, item_id):
    c, a, d, r = e
    # sealed='NO' passes attribute validation and must be stopped by the hard rule before AI.
    f = create(c, d, [line_for(item_id, sample_attrs(item_id, sealed='NO'))])
    assert upload(c, d, f['id'], f['lines'][0]['id'], png()).status_code == 201
    res = submit(c, d, f)
    assert res.status_code == 422, res.text
    assert 'sealed' in res.text
    assert form_status(c, d, f['id']) == 'DRAFT'  # never reached PENDING_AI
    # sealed missing is refused even earlier, when the line is created (mandatory attribute).
    attrs = {k: v for k, v in sample_attrs(item_id).items() if k != 'sealed'}
    res = c.post('/api/v3/donations', headers=d, json={'lines': [line_for(item_id, attrs)]})
    assert res.status_code == 422, res.text


def test_r2_01_hygiene_sealed_yes_is_accepted(e):
    c, a, d, r = e
    f = create(c, d, [line_for('SOAP', sample_attrs('SOAP', sealed='YES'))])
    assert upload(c, d, f['id'], f['lines'][0]['id'], png()).status_code == 201
    assert submit(c, d, f).status_code == 200


# ---- R2-04: functional safety fields, SCHOOL_BAG and BACKPACK ----------------------------------

@pytest.mark.parametrize('item_id,field', [('SCHOOL_BAG', 'strap_intact'), ('SCHOOL_BAG', 'closure_works'),
                                           ('BACKPACK', 'straps_intact'), ('BACKPACK', 'zipper_works')])
def test_r2_04_defective_safety_field_is_rejected_before_ai(e, item_id, field):
    c, a, d, r = e
    f = create(c, d, [line_for(item_id, sample_attrs(item_id, **{field: 'NO'}))])
    assert upload(c, d, f['id'], f['lines'][0]['id'], png()).status_code == 201
    res = submit(c, d, f)
    assert res.status_code == 422, res.text
    assert field in res.text
    assert form_status(c, d, f['id']) == 'DRAFT'


def test_r2_04_missing_safety_field_fails_closed(e):
    c, a, d, r = e
    attrs = {k: v for k, v in sample_attrs('SCHOOL_BAG').items() if k != 'strap_intact'}
    f = create(c, d, [line_for('SCHOOL_BAG', attrs)])
    assert upload(c, d, f['id'], f['lines'][0]['id'], png()).status_code == 201
    assert submit(c, d, f).status_code == 422  # unknown is never treated as YES


def test_r2_04_safety_fields_are_the_g6_set():
    from app.v3.donation_service import FUNCTIONAL_FLAGS
    from app.v3.verification import FUNCTIONAL_SAFETY_FIELDS
    assert set(FUNCTIONAL_FLAGS) == set(FUNCTIONAL_SAFETY_FIELDS)
    assert {'strap_intact', 'straps_intact'} <= set(FUNCTIONAL_FLAGS)


# ---- R2-05: blank reasons never change stock ---------------------------------------------------

def approved_lot(c, a, d, qty=5):
    f = create(c, d, [notebook(qty)])
    lid = f['lines'][0]['id']
    assert upload(c, d, f['id'], lid, png()).status_code == 201
    assert submit(c, d, f).status_code == 200
    assert review(c, a, f, [lot_dict(lid, notebook(qty), qty)]).status_code == 200
    return c.get('/api/v3/inventory', headers=a).json()[0]


@pytest.mark.parametrize('reason', ['', '   ', '\n\t  '])
def test_r2_05_blank_withdraw_reason_is_422_and_changes_nothing(e, reason):
    c, a, d, r = e
    lot = approved_lot(c, a, d)
    res = c.post(f'/api/v3/inventory/{lot["id"]}/withdraw', headers=a, json={'quantity': 1, 'reason': reason})
    assert res.status_code == 422, res.text
    after = c.get('/api/v3/inventory', headers=a).json()[0]
    assert after['withdrawn_quantity'] == 0 and after['status'] == lot['status']
    assert count("SELECT count(*) FROM audit_events WHERE event='WITHDRAWN'") == 0


@pytest.mark.parametrize('reason', ['', '   ', '\n\t  '])
def test_r2_05_blank_block_reason_is_422_and_changes_nothing(e, reason):
    c, a, d, r = e
    lot = approved_lot(c, a, d)
    res = c.post(f'/api/v3/inventory/{lot["id"]}/block', headers=a, json={'reason': reason})
    assert res.status_code == 422, res.text
    assert c.get('/api/v3/inventory', headers=a).json()[0]['status'] == 'AVAILABLE'
    assert count("SELECT count(*) FROM audit_events WHERE event='BLOCKED'") == 0


def test_r2_05_valid_reason_is_trimmed_and_audited(e):
    c, a, d, r = e
    lot = approved_lot(c, a, d)
    res = c.post(f'/api/v3/inventory/{lot["id"]}/withdraw', headers=a, json={'quantity': 1, 'reason': '  damaged  '})
    assert res.status_code == 200, res.text
    assert count("SELECT count(*) FROM audit_events WHERE event='WITHDRAWN' AND detail_json LIKE '%\"reason\": \"damaged\"%'") == 1


# ---- R2-03: image dimension guard matches G6 --------------------------------------------------

def test_r2_03_dimension_limit_matches_g6_constant():
    assert media.MAX_IMAGE_DIMENSION == G6_MAX_DIMENSION == 10_000


def _png(width, height):
    b = BytesIO()
    Image.new('RGB', (width, height)).save(b, 'PNG')
    return b.getvalue()


def test_r2_03_edge_dimension_is_accepted(e):
    c, a, d, r = e
    f = create(c, d, [notebook(2)])
    res = upload(c, d, f['id'], f['lines'][0]['id'], _png(10000, 1))
    assert res.status_code == 201, res.text


@pytest.mark.parametrize('size', [(10001, 1), (1, 10001)])
def test_r2_03_over_dimension_is_rejected(e, size):
    c, a, d, r = e
    f = create(c, d, [notebook(2)])
    res = upload(c, d, f['id'], f['lines'][0]['id'], _png(*size))
    assert res.status_code == 422, res.text
    assert count('SELECT count(*) FROM donation_images') == 0


# ---- R2-02: an upload prepared for revision N must not attach to revision N+1 ------------------

def test_r2_02_add_image_refuses_stale_expected_revision(e):
    c, a, d, r = e
    f = create(c, d, [notebook(2)])
    lid = f['lines'][0]['id']
    c.patch(f'/api/v3/donations/{f["id"]}', headers=d, json={'lines': [notebook(3)]})  # now revision 2
    from app.v3 import donation_service as dsvc
    with db.get_db(write=True) as conn:
        with pytest.raises(Exception) as exc:
            dsvc.add_image(conn, _donor_id(conn), f['id'], lid,
                           'image/png', 10, 'x' * 64, 'k.png', expected_revision=1)
        assert getattr(exc.value, 'status_code', getattr(exc.value, 'status', None)) == 409
    assert count('SELECT count(*) FROM donation_images') == 0


def _donor_id(conn):
    return conn.execute("SELECT id FROM users WHERE username='donorx'").fetchone()[0]


# ---- R2-06: catalog drift on the name/category/unit columns, not only definition_json ----------

def test_r2_06_name_change_after_draft_blocks_submit(e):
    c, a, d, r = e
    f = create(c, d, [notebook(2)])
    assert upload(c, d, f['id'], f['lines'][0]['id'], png()).status_code == 201
    with db.get_db(write=True) as conn:
        conn.execute("UPDATE item_types SET name='Renamed' WHERE id='NOTEBOOK'")
    res = submit(c, d, f)
    assert res.status_code == 422, res.text
    assert 'catalog' in res.text
    assert form_status(c, d, f['id']) == 'DRAFT'


def test_r2_06_unit_drift_at_approval_rolls_back_all_lots(e):
    c, a, d, r = e
    f = create(c, d, [notebook(5)])
    lid = f['lines'][0]['id']
    assert upload(c, d, f['id'], lid, png()).status_code == 201
    assert submit(c, d, f).status_code == 200
    with db.get_db(write=True) as conn:
        conn.execute("UPDATE item_types SET unit='PIECE' WHERE id='NOTEBOOK'")
    res = review(c, a, f, [lot_dict(lid, notebook(5), 5)])
    assert res.status_code in (409, 422), res.text
    assert count('SELECT count(*) FROM inventory_lots') == 0
    with db.get_db() as conn:
        assert conn.execute('SELECT status FROM donation_forms WHERE id=?', (f['id'],)).fetchone()[0] == 'PENDING_REVIEW'


def test_r2_06_clean_catalog_still_approves(e):
    c, a, d, r = e
    f = create(c, d, [notebook(5)])
    lid = f['lines'][0]['id']
    assert upload(c, d, f['id'], lid, png()).status_code == 201
    assert submit(c, d, f).status_code == 200
    assert review(c, a, f, [lot_dict(lid, notebook(5), 5)]).status_code == 200
    assert count('SELECT count(*) FROM inventory_lots') == 1
