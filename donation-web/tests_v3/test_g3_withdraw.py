"""G3-05 write side: Admin withdraw and block, with audit. ADR08 provisional rules."""
import pytest
from fastapi.testclient import TestClient
from app.v3 import database as db
from main import app
from tests_v3.g3_helpers import notebook, login_as, count
from tests_v3.test_g3_inventory import setup_approved, create_lots, admin_headers, lot_dict


@pytest.fixture(autouse=True)
def local(tmp_path, monkeypatch):
    monkeypatch.setattr(db, 'DB_PATH', tmp_path / 'v3.db')


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c


def one_lot(client, qty=5):
    donor = login_as(client, 'donor1', 'DONOR')
    form_id, (nb,) = setup_approved(client, donor, [notebook(qty)], [qty])
    ids = create_lots(form_id, 'APPROVED', [lot_dict(nb, notebook(qty), qty)])
    return ids[0]


def test_withdraw_reduces_available_and_is_audited(client):
    lot = one_lot(client)
    admin = admin_headers(client)
    r = client.post(f'/api/v3/inventory/{lot}/withdraw', json={'quantity': 2, 'reason': 'donor asked'}, headers=admin)
    assert r.status_code == 200, r.text
    assert r.json()['withdrawn_quantity'] == 2 and r.json()['available_quantity'] == 3
    with db.get_db() as c:
        events = c.execute("SELECT event FROM audit_events WHERE entity_type='inventory_lot'").fetchall()
    assert [e[0] for e in events] == ['WITHDRAWN']


def test_withdraw_beyond_free_stock_is_refused_and_unchanged(client):
    lot = one_lot(client)
    admin = admin_headers(client)
    r = client.post(f'/api/v3/inventory/{lot}/withdraw', json={'quantity': 6, 'reason': 'too much'}, headers=admin)
    assert r.status_code == 409
    assert count(f'SELECT withdrawn_quantity FROM inventory_lots WHERE id={lot}') == 0


def test_withdraw_requires_reason_and_positive_quantity(client):
    lot = one_lot(client)
    admin = admin_headers(client)
    assert client.post(f'/api/v3/inventory/{lot}/withdraw', json={'quantity': 1, 'reason': ''}, headers=admin).status_code == 422
    assert client.post(f'/api/v3/inventory/{lot}/withdraw', json={'quantity': 0, 'reason': 'x'}, headers=admin).status_code == 422


def test_donor_cannot_withdraw_or_block(client):
    lot = one_lot(client)
    donor = login_as(client, 'donor2', 'DONOR')
    assert client.post(f'/api/v3/inventory/{lot}/withdraw', json={'quantity': 1, 'reason': 'x'}, headers=donor).status_code == 403
    assert client.post(f'/api/v3/inventory/{lot}/block', json={'reason': 'x'}, headers=donor).status_code == 403


def test_block_then_withdraw_refused(client):
    lot = one_lot(client)
    admin = admin_headers(client)
    r = client.post(f'/api/v3/inventory/{lot}/block', json={'reason': 'quality check'}, headers=admin)
    assert r.status_code == 200 and r.json()['status'] == 'BLOCKED'
    assert client.post(f'/api/v3/inventory/{lot}/withdraw', json={'quantity': 1, 'reason': 'x'}, headers=admin).status_code == 409
    # Blocking again is refused, and no history is deleted.
    assert client.post(f'/api/v3/inventory/{lot}/block', json={'reason': 'again'}, headers=admin).status_code == 409
    assert count('SELECT count(*) FROM inventory_lots') == 1


def test_unknown_lot_is_404(client):
    admin = admin_headers(client)
    assert client.post('/api/v3/inventory/9999/withdraw', json={'quantity': 1, 'reason': 'x'}, headers=admin).status_code == 404
    assert client.post('/api/v3/inventory/9999/block', json={'reason': 'x'}, headers=admin).status_code == 404
