"""G3 Review Round 2, remaining items: R2-02 (revision from the client), R2-03 (G6 image guard reused
by G3), R2-06 (G6 refuses approval when the catalog changed, with its own error code).
"""
from io import BytesIO
import pytest
from PIL import Image
from app.v3 import database as db, donation_media as media
from app.v3 import review_service as rs
from app.v3.catalog import BY_ID, catalog_drift
from app.v3.service_errors import ServiceError
from tests_v3.g3_helpers import notebook, count
from tests_v3.test_g3_media_submit import png, upload
from tests_v3.test_g3_inventory import lot_dict
from tests_v3.test_external_g3_review import e, create, review, submit  # noqa: F401


def upload_files():
    return list(media.UPLOAD_DIR.glob('*')) if media.UPLOAD_DIR.exists() else []


def post_upload(c, d, form_id, line_id, data, **extra):
    return c.post(f'/api/v3/donations/{form_id}/lines/{line_id}/images',
                  files={'file': ('x', data, 'image/png')}, data={'consent': 'true', **extra}, headers=d)


def _img(fmt, size, mode='RGB'):
    b = BytesIO()
    Image.new(mode, size).save(b, fmt)
    return b.getvalue()


# ---- R2-02: the client may send the revision it is showing ---------------------------------------

def test_r2_02_stale_expected_revision_is_refused_before_any_write(e):
    c, a, d, r = e
    f = create(c, d, [notebook(2)])
    lid = f['lines'][0]['id']
    assert c.patch(f'/api/v3/donations/{f["id"]}', headers=d, json={'lines': [notebook(3)]}).status_code == 200  # revision 2
    res = post_upload(c, d, f['id'], lid, png(), expected_revision='1')
    assert res.status_code == 409, res.text
    assert count('SELECT count(*) FROM donation_images') == 0
    assert upload_files() == []


def test_r2_02_current_expected_revision_is_accepted(e):
    c, a, d, r = e
    f = create(c, d, [notebook(2)])
    res = post_upload(c, d, f['id'], f['lines'][0]['id'], png(), expected_revision=str(f['revision']))
    assert res.status_code == 201, res.text


def test_r2_02_clients_that_send_no_revision_still_work(e):
    c, a, d, r = e
    f = create(c, d, [notebook(2)])
    assert upload(c, d, f['id'], f['lines'][0]['id'], png()).status_code == 201


# ---- R2-03: G3 accepts exactly what G6 accepts (same guard, same answer) ------------------------

def _corrupt_png():
    raw = bytearray(_img('PNG', (4, 4)))
    raw[len(raw) // 2] ^= 0xFF  # flip one byte inside the compressed body
    return bytes(raw)


CASES = [
    ('image/png', lambda: _img('PNG', (10000, 1)), 'valid PNG at dimension limit'),
    ('image/png', lambda: _img('PNG', (10001, 1)), 'PNG over dimension limit'),
    ('image/png', lambda: _img('PNG', (5001, 5001)), 'PNG over pixel limit'),
    ('image/png', lambda: _img('PNG', (10000, 2500)), 'PNG exactly at pixel limit'),
    ('image/png', lambda: _img('PNG', (1, 10001)), 'PNG tall over dimension limit'),
    ('image/png', lambda: _corrupt_png(), 'PNG with corrupted body'),
    ('image/png', lambda: png()[:40], 'PNG truncated'),
    ('image/jpeg', lambda: _img('JPEG', (10000, 1)), 'valid JPEG at dimension limit'),
    ('image/jpeg', lambda: _img('JPEG', (10001, 1)), 'JPEG over dimension limit'),
    ('image/webp', lambda: _img('WEBP', (10000, 1)), 'valid WebP at dimension limit'),
    ('image/webp', lambda: _img('WEBP', (10001, 1)), 'WebP over dimension limit'),
]


@pytest.mark.parametrize('mime,make,label', CASES, ids=[c[2] for c in CASES])
def test_r2_03_g3_guard_agrees_with_g6(mime, make, label):
    data = make()
    try:
        rs._decode_and_verify_image_bytes(mime, data, 0)  # G6 oracle: the approval-time rule
        g6_ok = True
    except rs.ReviewError:
        g6_ok = False
    try:
        media.verify_image(data, mime)
        g3_ok = True
    except ServiceError:
        g3_ok = False
    assert g3_ok == g6_ok, f'{label}: G6 accepts={g6_ok}, G3 accepts={g3_ok}'


def test_r2_03_over_dimension_photo_is_refused_at_upload_not_at_approval(e):
    c, a, d, r = e
    f = create(c, d, [notebook(2)])
    res = post_upload(c, d, f['id'], f['lines'][0]['id'], _img('PNG', (10001, 1)))
    assert res.status_code == 422, res.text
    assert count('SELECT count(*) FROM donation_images') == 0


# ---- R2-06: G6 approval refuses a catalog change with its own code and writes nothing ----------

def test_r2_06_approval_after_catalog_change_is_refused_with_code_and_no_writes(e):
    c, a, d, r = e
    f = create(c, d, [notebook(5)])
    lid = f['lines'][0]['id']
    assert upload(c, d, f['id'], lid, png()).status_code == 201
    assert submit(c, d, f).status_code == 200
    with db.get_db(write=True) as conn:
        conn.execute("UPDATE item_types SET unit='PIECE' WHERE id='NOTEBOOK'")
    res = review(c, a, f, [lot_dict(lid, notebook(5), 5)])
    assert res.status_code == 409, res.text
    assert 'CATALOG_CHANGED' in res.text
    assert count("SELECT count(*) FROM review_records WHERE decision='APPROVED'") == 0
    assert count('SELECT count(*) FROM inventory_lots') == 0
    with db.get_db() as conn:
        assert conn.execute('SELECT status FROM donation_forms WHERE id=?', (f['id'],)).fetchone()[0] == 'PENDING_REVIEW'
        assert conn.execute('SELECT approved_quantity FROM donation_lines WHERE id=?', (lid,)).fetchone()[0] == 0


def test_r2_06_catalog_drift_helper_is_shared_by_g3_and_g6():
    from app.v3 import donation_service, inventory_service
    assert donation_service.catalog_drift is catalog_drift
    assert inventory_service.catalog_drift is catalog_drift
    assert rs.catalog_drift is catalog_drift
    assert BY_ID['NOTEBOOK']['unit'] == 'BOOK'
