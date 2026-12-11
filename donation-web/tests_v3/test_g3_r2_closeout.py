"""Closing the remaining G3 Review Round 2 checklist items: R09 (name drift during AI), R10 (rollback after
a bad second lot), R11 (G2 answers: PASS, malformed, missing key), R13 (commitments: ready, receive, cancel,
block of a reserved lot). Invariants are asserted; where policy is undecided the test says so.
"""
import pytest
from app.v3 import database as db
from app.v3.result_service import reconcile_database
from app.v3.routers import donations as droutes
from app.v3.contracts import Assessment
from main import app
from tests_v3.g3_helpers import notebook, count
from tests_v3.test_g3_media_submit import png, upload
from tests_v3.test_g3_inventory import lot_dict
from tests_v3.test_g4_token_submit import notebook_payload
from tests_v3.test_v3_four_group_integration import fake_groq
from tests_v3.test_external_g3_review import e, create, review, submit  # noqa: F401


def form_status(c, d, form_id):
    return c.get(f'/api/v3/donations/{form_id}', headers=d).json()['status']


# ---- R09: a name change while the AI call runs is discarded, same as unit/inactive ----------

class _Mutating:
    def __init__(self, sql):
        self.sql = sql

    def assess_donation(self, snapshot, paths):
        with db.get_db(write=True) as conn:
            conn.execute(self.sql)
        return Assessment.model_validate({'status': 'PASS', 'summary': 'synthetic', 'flags': []})


@pytest.mark.parametrize('sql', [
    "UPDATE item_types SET name='Renamed notebook' WHERE id='NOTEBOOK'",
    "UPDATE item_types SET category='OTHER' WHERE id='NOTEBOOK'",
])
def test_r09_name_or_category_change_during_ai_is_discarded(e, sql):
    c, a, d, r = e
    f = create(c, d, [notebook(5)])
    assert upload(c, d, f['id'], f['lines'][0]['id'], png()).status_code == 201
    app.dependency_overrides[droutes.get_donation_ai] = lambda: _Mutating(sql)
    try:
        res = submit(c, d, f)
    finally:
        app.dependency_overrides.pop(droutes.get_donation_ai, None)
    assert res.status_code == 409, res.text
    assert count('SELECT count(*) FROM ai_assessments') == 0
    assert form_status(c, d, f['id']) != 'PENDING_REVIEW'


# ---- R10: second lot with wrong attributes rolls back everything; a corrected approval succeeds ----

def test_r10_bad_second_lot_rolls_back_all_then_corrected_approval_succeeds(e):
    c, a, d, r = e
    f = create(c, d, [notebook(5), notebook(3)])
    lids = [x['id'] for x in f['lines']]
    for lid in lids:
        assert upload(c, d, f['id'], lid, png()).status_code == 201
    assert submit(c, d, f).status_code == 200
    bad = review(c, a, f, [lot_dict(lids[0], notebook(5), 5),
                           lot_dict(lids[1], notebook(3), 3, attributes={'paper_size': 'A5', 'pages': 100, 'blank_pages': 0})])
    assert bad.status_code == 422, bad.text
    assert count("SELECT count(*) FROM review_records WHERE decision='APPROVED'") == 0
    assert count('SELECT count(*) FROM inventory_lots') == 0
    assert form_status(c, d, f['id']) == 'PENDING_REVIEW'
    with db.get_db() as conn:
        assert conn.execute('SELECT COALESCE(SUM(approved_quantity),0) FROM donation_lines').fetchone()[0] == 0
    good = review(c, a, f, [lot_dict(lids[0], notebook(5), 5), lot_dict(lids[1], notebook(3), 3)])
    assert good.status_code == 200, good.text
    assert count('SELECT sum(approved_quantity) FROM inventory_lots') == 8
    assert count("SELECT count(*) FROM review_records WHERE decision='APPROVED'") == 1
    again = review(c, a, f, [lot_dict(lids[0], notebook(5), 5)])
    assert again.status_code == 409, again.text
    assert count('SELECT count(*) FROM inventory_lots') == 2  # no duplicate lots from the repeat


# ---- R11: G2 answers are stored exactly; no answer ever stocks anything ---------------------------

@pytest.mark.parametrize('raw,expected', [
    ({'status': 'PASS', 'summary': 'synthetic test', 'flags': []}, 'PASS'),
    ({'status': 'NEEDS_REVIEW', 'summary': 'blurry photo', 'flags': ['blurry']}, 'NEEDS_REVIEW'),
    ('this is not json at all', 'UNAVAILABLE'),
    ({'status': 'PASS', 'summary': 'x', 'flags': ['unexpected']}, 'NEEDS_REVIEW'),  # invalid PASS: never stored as PASS
])
def test_r11_g2_answer_is_stored_and_never_stocks(e, monkeypatch, raw, expected):
    c, a, d, r = e
    fake_groq(monkeypatch, raw)
    monkeypatch.setenv('AI_VISION_MODEL', 'synthetic-vision')
    f = create(c, d, [notebook(5)])
    assert upload(c, d, f['id'], f['lines'][0]['id'], png()).status_code == 201
    res = submit(c, d, f)
    assert res.status_code == 200, res.text
    assert res.json()['status'] == 'PENDING_REVIEW'
    with db.get_db() as conn:
        stored = conn.execute('SELECT status FROM ai_assessments ORDER BY id DESC LIMIT 1').fetchone()[0]
    assert stored == expected
    assert count('SELECT count(*) FROM inventory_lots') == 0


def test_r11_missing_key_is_unavailable_and_stocks_nothing(e, monkeypatch):
    c, a, d, r = e
    monkeypatch.delenv('GROQ_API_KEY', raising=False)
    monkeypatch.delenv('AI_VISION_MODEL', raising=False)
    f = create(c, d, [notebook(5)])
    assert upload(c, d, f['id'], f['lines'][0]['id'], png()).status_code == 201
    assert submit(c, d, f).json()['status'] == 'PENDING_REVIEW'
    with db.get_db() as conn:
        assert conn.execute('SELECT status FROM ai_assessments ORDER BY id DESC LIMIT 1').fetchone()[0] == 'UNAVAILABLE'
    assert count('SELECT count(*) FROM inventory_lots') == 0


# ---- R13: reserved and delivered stock: no negative quantities; block and cancel behave -----------

def _reserved(c, a, d, r, monkeypatch, qty=5, need=2):
    fake_groq(monkeypatch, {'status': 'PASS', 'summary': 'synthetic test', 'flags': []})
    monkeypatch.setenv('AI_VISION_MODEL', 'synthetic-vision')
    f = create(c, d, [notebook(qty)])
    lid = f['lines'][0]['id']
    assert upload(c, d, f['id'], lid, png()).status_code == 201
    assert submit(c, d, f).status_code == 200
    assert review(c, a, f, [lot_dict(lid, notebook(qty), qty)]).status_code == 200
    req = c.post('/api/v3/requests', headers=r, json=notebook_payload(need))
    assert req.status_code == 201, req.text
    assert c.post(f'/api/v3/requests/{req.json()["id"]}/submit', headers=r).json()['status'] == 'APPROVED'
    run = c.post('/api/v3/allocation/runs', headers=a, json={'algorithm': 'A', 'alpha': None})
    assert run.status_code == 201, run.text
    assert c.post(f'/api/v3/admin/allocation/runs/{run.json()["id"]}/decision', headers=a,
                  json={'decision': 'APPROVED'}).status_code == 200
    with db.get_db() as conn:
        return [(row['id'], row['quantity']) for row in conn.execute('SELECT id, quantity FROM commitments ORDER BY id')]


def _lot(c, a):
    return c.get('/api/v3/inventory', headers=a).json()[0]


def test_r13_ready_then_receive_moves_stock_to_delivered_without_negative(e, monkeypatch):
    c, a, d, r = e
    commitments = _reserved(c, a, d, r, monkeypatch)
    assert commitments, 'approved allocation must create commitments'
    before = _lot(c, a)
    cid, q = commitments[0]
    assert c.post(f'/api/v3/commitments/{cid}/ready', headers=d, json={'quantity': q, 'event_key': f'rdy-{cid}'}).status_code == 200
    assert c.post(f'/api/v3/commitments/{cid}/receive', headers=r, json={'quantity': q, 'event_key': f'rcv-{cid}'}).status_code == 200
    after = _lot(c, a)
    assert after['delivered_quantity'] == before['delivered_quantity'] + q
    assert after['reserved_quantity'] == before['reserved_quantity'] - q
    assert after['available_quantity'] >= 0 and after['reserved_quantity'] >= 0
    assert reconcile_database().ok


def test_r13_admin_cancel_releases_reservation_without_negative(e, monkeypatch):
    c, a, d, r = e
    commitments = _reserved(c, a, d, r, monkeypatch)
    cid, q = commitments[0]
    before = _lot(c, a)
    res = c.post(f'/api/v3/admin/commitments/{cid}/cancel', headers=a,
                 json={'event_key': f'cnl-{cid}', 'quantity': q, 'reason': 'synthetic'})
    assert res.status_code in (200, 409, 422), res.text  # policy on reallocation is G6's; never a 500
    after = _lot(c, a)
    assert after['reserved_quantity'] >= 0 and after['available_quantity'] >= 0
    assert after['withdrawn_quantity'] == before['withdrawn_quantity']
    if res.status_code == 200:
        assert after['reserved_quantity'] <= before['reserved_quantity']
    assert reconcile_database().ok


def test_r13_block_of_reserved_lot_keeps_counts_non_negative_and_blocks_withdraw(e, monkeypatch):
    """Current code allows blocking a reserved lot (policy not decided). The invariants must still hold."""
    c, a, d, r = e
    _reserved(c, a, d, r, monkeypatch)
    lot = _lot(c, a)
    res = c.post(f'/api/v3/inventory/{lot["id"]}/block', headers=a, json={'reason': 'synthetic safety check'})
    assert res.status_code in (200, 409), res.text
    after = _lot(c, a)
    assert after['reserved_quantity'] == lot['reserved_quantity']
    assert after['available_quantity'] >= 0
    if res.status_code == 200:
        w = c.post(f'/api/v3/inventory/{lot["id"]}/withdraw', headers=a, json={'quantity': 1, 'reason': 'synthetic'})
        assert w.status_code == 409, w.text
