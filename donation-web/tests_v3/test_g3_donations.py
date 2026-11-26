"""G3-01 donor draft tests: CRUD, ownership, revision, rollback, no inventory side effects."""
import pytest
from fastapi.testclient import TestClient
from app.v3 import database as db
from app.v3.catalog import CATALOG
from main import app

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


def test_submit_without_photos_is_422_not_stub(client):
    # G3-03 is implemented: submit now checks the photo rule before calling AI.
    h = login_as(client, 'donor1', 'DONOR')
    fid = client.post('/api/v3/donations', json={'lines': [notebook()]}, headers=h).json()['id']
    assert client.post(f'/api/v3/donations/{fid}/submit', headers=h).status_code == 422
