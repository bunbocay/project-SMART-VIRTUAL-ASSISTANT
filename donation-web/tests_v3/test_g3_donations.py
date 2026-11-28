"""G3-01 donor draft tests: CRUD, ownership, revision, rollback, no inventory side effects."""
import pytest
from fastapi.testclient import TestClient
from app.v3 import database as db
from app.v3.catalog import CATALOG
from main import app
from app.v3.ai_provider import get_donation_ai
from app.v3.contracts import Assessment

FOOD = next(x for x in CATALOG if x['category'] == 'PACKAGED_FOOD')


def food_attrs(sealed='YES'):
    return {'net_g': FOOD['attributes']['net_g']['values'][0], 'sealed': sealed, 'product': 'Mi', 'allergens': 'none'}


def notebook(qty=5):
    return {'item_type_id': 'NOTEBOOK', 'subtype': 'GRID', 'attributes': {'paper_size': 'A4', 'pages': 100, 'blank_pages': 0},
            'quantity': qty, 'condition': 'GOOD'}


def food(expiry='2030-01-01', qty=2):
    return {'item_type_id': FOOD['id'], 'subtype': 'GENERAL', 'attributes': food_attrs(),
            'quantity': qty, 'condition': 'GOOD', 'expiry_date': expiry}


@pytest.fixture(autouse=True)
def local(tmp_path, monkeypatch):
    monkeypatch.setattr(db, 'DB_PATH', tmp_path / 'v3.db')


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c


def login_as(client, username, role):
    client.post('/api/v3/auth/register', json={'username': username, 'display_name': username,
                                              'password': 'longpassword1', 'role': role})
    r = client.post('/api/v3/auth/login', json={'username': username, 'password': 'longpassword1'})
    return {'Authorization': f"Bearer {r.json()['access_token']}"}


def count(sql):
    with db.get_db() as c:
        return c.execute(sql).fetchone()[0]


def test_donor_creates_multiline_draft_without_stock(client):
    h = login_as(client, 'donor1', 'DONOR')
    r = client.post('/api/v3/donations', json={'lines': [notebook(), food()]}, headers=h)
    assert r.status_code == 201, r.text
    body = r.json()
    assert body['status'] == 'DRAFT' and body['revision'] == 1
    assert [ln['line_order'] for ln in body['lines']] == [1, 2]
    assert all(ln['approved_quantity'] == 0 for ln in body['lines'])
    assert all(ln['image_ids'] == [] for ln in body['lines'])
    assert count('SELECT count(*) FROM inventory_lots') == 0


def test_recipient_and_anonymous_are_refused(client):
    recipient = login_as(client, 'rec1', 'RECIPIENT')
    assert client.post('/api/v3/donations', json={'lines': [notebook()]}, headers=recipient).status_code == 403
    assert client.post('/api/v3/donations', json={'lines': [notebook()]}).status_code == 401


def test_client_cannot_choose_donor_id(client):
    h = login_as(client, 'donor1', 'DONOR')
    r = client.post('/api/v3/donations', json={'donor_id': 999, 'lines': [notebook()]}, headers=h)
    assert r.status_code == 422


def test_invalid_second_line_stores_nothing(client):
    h = login_as(client, 'donor1', 'DONOR')
    bad = notebook()
    bad['subtype'] = 'NOT_A_SUBTYPE'
    r = client.post('/api/v3/donations', json={'lines': [notebook(), bad]}, headers=h)
    assert r.status_code == 422
    assert count('SELECT count(*) FROM donation_forms') == 0
    assert count('SELECT count(*) FROM donation_lines') == 0


def test_food_without_expiry_is_rejected(client):
    h = login_as(client, 'donor1', 'DONOR')
    line = food()
    del line['expiry_date']
    assert client.post('/api/v3/donations', json={'lines': [line]}, headers=h).status_code == 422


def test_other_donor_gets_404_not_403(client):
    owner = login_as(client, 'donor1', 'DONOR')
    other = login_as(client, 'donor2', 'DONOR')
    fid = client.post('/api/v3/donations', json={'lines': [notebook()]}, headers=owner).json()['id']
    assert client.get(f'/api/v3/donations/{fid}', headers=other).status_code == 404
    assert client.patch(f'/api/v3/donations/{fid}', json={'lines': [notebook(9)]}, headers=other).status_code == 404
    assert client.get('/api/v3/donations', headers=other).json() == []
    assert len(client.get('/api/v3/donations', headers=owner).json()) == 1


def test_patch_replaces_lines_and_bumps_revision(client):
    h = login_as(client, 'donor1', 'DONOR')
    fid = client.post('/api/v3/donations', json={'lines': [notebook(1)]}, headers=h).json()['id']
    r = client.patch(f'/api/v3/donations/{fid}', json={'lines': [notebook(7), food()]}, headers=h)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body['revision'] == 2 and len(body['lines']) == 2
    assert body['lines'][0]['quantity'] == 7


def test_patch_refused_once_not_editable(client):
    h = login_as(client, 'donor1', 'DONOR')
    fid = client.post('/api/v3/donations', json={'lines': [notebook()]}, headers=h).json()['id']
    with db.get_db(write=True) as c:
        c.execute("UPDATE donation_forms SET status='PENDING_REVIEW' WHERE id=?", (fid,))
    assert client.patch(f'/api/v3/donations/{fid}', json={'lines': [notebook(9)]}, headers=h).status_code == 409


def test_cancel_draft_then_no_further_edit(client):
    h = login_as(client, 'donor1', 'DONOR')
    fid = client.post('/api/v3/donations', json={'lines': [notebook()]}, headers=h).json()['id']
    r = client.post(f'/api/v3/donations/{fid}/cancel', headers=h)
    assert r.status_code == 200 and r.json()['status'] == 'CANCELLED'
    assert client.patch(f'/api/v3/donations/{fid}', json={'lines': [notebook(9)]}, headers=h).status_code == 409


def test_inactive_item_type_refused_on_create_revise_and_submit(client):
    # R1-01 regression: an item type switched off in the DB must block every write path.
    h = login_as(client, 'donor_inactive', 'DONOR')
    fid = client.post('/api/v3/donations', json={'lines': [notebook()]}, headers=h).json()['id']
    with db.get_db(write=True) as c:
        c.execute("UPDATE item_types SET active=0 WHERE id='NOTEBOOK'")
    assert client.post('/api/v3/donations', json={'lines': [notebook()]}, headers=h).status_code == 422
    assert client.patch(f'/api/v3/donations/{fid}', json={'lines': [notebook(9)]}, headers=h).status_code == 422
    assert client.post(f'/api/v3/donations/{fid}/submit', headers=h).status_code == 422
    # Refused writes roll back: the old draft is still DRAFT with its original quantity.
    assert count(f"SELECT count(*) FROM donation_forms WHERE id={fid} AND status='DRAFT'") == 1
    assert count(f"SELECT quantity FROM donation_lines WHERE donation_id={fid}") == 5


def _shoes(complete_pair='NO'):
    return {'item_type_id': 'SHOES', 'subtype': 'SPORT', 'attributes': {'size_eu': 42, 'complete_pair': complete_pair},
            'quantity': 1, 'condition': 'GOOD'}


def _backpack(straps='NO'):
    return {'item_type_id': 'BACKPACK', 'subtype': 'SCHOOL', 'attributes': {'straps_intact': straps, 'zipper_works': 'YES'},
            'quantity': 1, 'condition': 'GOOD'}


class _CountingAI:
    provider = 'fake'
    model = 'fake'

    def __init__(self):
        self.calls = 0

    def assess_donation(self, form, image_paths):
        self.calls += 1
        return Assessment(status='PASS', summary='ok')


@pytest.mark.parametrize('line,reason', [
    ({**food(), 'attributes': food_attrs(sealed='NO')}, 'must be sealed'),
    (food(expiry='2020-01-01'), 'is expired'),
    (_shoes(complete_pair='NO'), 'pair is incomplete'),
    (_backpack(straps='NO'), 'straps_intact is not YES'),
], ids=['unsealed_food', 'expired_food', 'incomplete_pair', 'unsafe_strap'])
def test_unsafe_lines_block_submit_before_ai(client, line, reason):
    # G3-01 / D04 / T12: a draft may be saved, but submit must refuse hard-rule violations and never call AI.
    h = login_as(client, 'donor1', 'DONOR')
    fid = client.post('/api/v3/donations', json={'lines': [line]}, headers=h).json()['id']
    fake = _CountingAI()
    app.dependency_overrides[get_donation_ai] = lambda: fake
    try:
        r = client.post(f'/api/v3/donations/{fid}/submit', headers=h)
    finally:
        app.dependency_overrides.pop(get_donation_ai, None)
    assert r.status_code == 422 and reason in r.text, r.text  # the rule itself, not the photo check
    assert fake.calls == 0
    assert count(f"SELECT count(*) FROM donation_forms WHERE id={fid} AND status='DRAFT'") == 1


def test_catalog_definition_drift_blocks_submit(client):
    h = login_as(client, 'donor1', 'DONOR')
    fid = client.post('/api/v3/donations', json={'lines': [notebook()]}, headers=h).json()['id']
    with db.get_db(write=True) as c:
        c.execute("UPDATE item_types SET definition_json='{}' WHERE id='NOTEBOOK'")
    r = client.post(f'/api/v3/donations/{fid}/submit', headers=h)
    assert r.status_code == 422 and 'definition changed' in r.text


def test_submit_without_photos_is_422_not_stub(client):
    # G3-03 is implemented: submit now checks the photo rule before calling AI.
    h = login_as(client, 'donor1', 'DONOR')
    fid = client.post('/api/v3/donations', json={'lines': [notebook()]}, headers=h).json()['id']
    assert client.post(f'/api/v3/donations/{fid}/submit', headers=h).status_code == 422
