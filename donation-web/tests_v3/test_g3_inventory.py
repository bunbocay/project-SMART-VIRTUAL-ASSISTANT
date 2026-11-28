"""G3-04 create_approved_lots and G3-05 read-side inventory tests.

G6's approval is simulated by setting approved_quantity and form status directly, the same
state G6 must produce before calling create_approved_lots in its own transaction.
"""
import pytest
from pydantic import ValidationError
from fastapi.testclient import TestClient
from app.v3 import database as db
from app.v3 import inventory_service as isvc
from app.v3.auth import create_admin
from app.v3.contracts import DonationReviewIn
from app.v3.service_errors import ServiceError
from main import app
from tests_v3.g3_helpers import food, notebook, login_as, count


@pytest.fixture(autouse=True)
def local(tmp_path, monkeypatch):
    monkeypatch.setattr(db, 'DB_PATH', tmp_path / 'v3.db')


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c


def make_donation(client, headers, lines):
    body = client.post('/api/v3/donations', json={'lines': lines}, headers=headers).json()
    return body['id'], [ln['id'] for ln in body['lines']]


def ensure_admin():
    with db.get_db() as c:
        exists = c.execute("SELECT 1 FROM users WHERE username='admin1'").fetchone()
    if not exists:
        create_admin('admin1', 'Admin', 'longpassword1')


def approve_in_db(form_id, approved_by_line):
    """Simulate G6 approval in one transaction: ADMIN review record, per-line approved_quantity,
    then form APPROVED. The DB trigger donor_approval_guard requires the review record first."""
    ensure_admin()
    with db.get_db(write=True) as c:
        admin_id = c.execute("SELECT id FROM users WHERE username='admin1'").fetchone()[0]
        revision = c.execute('SELECT revision FROM donation_forms WHERE id=?', (form_id,)).fetchone()[0]
        c.execute("INSERT INTO review_records(donation_id,revision,admin_id,source,decision,reason) "
                  "VALUES(?,?,?,'ADMIN','APPROVED','test approval')", (form_id, revision, admin_id))
        for line_id, qty in approved_by_line.items():
            c.execute('UPDATE donation_lines SET approved_quantity=? WHERE id=?', (qty, line_id))
        c.execute("UPDATE donation_forms SET status='APPROVED', approved_at='2026-11-25T00:00:00.000Z' WHERE id=?",
                  (form_id,))


def setup_approved(client, headers, lines, approved):
    form_id, line_ids = make_donation(client, headers, lines)
    approve_in_db(form_id, dict(zip(line_ids, approved)))
    return form_id, line_ids


def lot_dict(line_id, line, qty, **overrides):
    d = {'donation_line_id': line_id, 'item_type_id': line['item_type_id'], 'subtype': line['subtype'],
         'attributes': line['attributes'], 'quantity': qty, 'condition': line['condition'],
         'expiry_date': line.get('expiry_date')}
    d.update(overrides)
    return d


def create_lots(form_id, decision, lots):
    """Call the service the way G6 does: inside one write transaction, raising rolls back."""
    payload = DonationReviewIn(decision=decision, revision=1, lots=lots)
    with db.get_db(write=True) as c:
        return isvc.create_approved_lots(c, form_id, payload)


def admin_headers(client):
    ensure_admin()
    token = client.post('/api/v3/auth/login', json={'username': 'admin1', 'password': 'longpassword1'}).json()['access_token']
    return {'Authorization': f'Bearer {token}'}


def test_exact_split_creates_lots_visible_to_admin(client):
    donor = login_as(client, 'donor1', 'DONOR')
    form_id, (nb,) = setup_approved(client, donor, [notebook(5)], [5])
    ids = create_lots(form_id, 'APPROVED', [lot_dict(nb, notebook(5), 2), lot_dict(nb, notebook(5), 3)])
    assert len(ids) == 2
    rows = client.get('/api/v3/inventory', headers=admin_headers(client)).json()
    assert sorted(r['approved_quantity'] for r in rows) == [2, 3]
    assert all(r['available_quantity'] == r['approved_quantity'] for r in rows)
    assert all(r['status'] == 'AVAILABLE' for r in rows)


def test_sum_mismatch_rolls_back(client):
    donor = login_as(client, 'donor1', 'DONOR')
    form_id, (nb,) = setup_approved(client, donor, [notebook(5)], [5])
    with pytest.raises(ServiceError) as e:
        create_lots(form_id, 'APPROVED', [lot_dict(nb, notebook(5), 2)])  # 2 != 5
    assert e.value.status == 422
    assert count('SELECT count(*) FROM inventory_lots') == 0


def test_invalid_second_lot_rolls_back_first(client):
    donor = login_as(client, 'donor1', 'DONOR')
    form_id, (nb, fd) = setup_approved(client, donor, [notebook(5), food(qty=2)], [5, 2])
    good = lot_dict(nb, notebook(5), 5)
    bad = lot_dict(fd, food(qty=2), 2, attributes={**food()['attributes'], 'sealed': 'NO'})
    with pytest.raises(ServiceError):
        create_lots(form_id, 'APPROVED', [good, bad])
    assert count('SELECT count(*) FROM inventory_lots') == 0


def test_lot_cannot_change_attributes(client):
    donor = login_as(client, 'donor1', 'DONOR')
    form_id, (nb,) = setup_approved(client, donor, [notebook(5)], [5])
    changed = lot_dict(nb, notebook(5), 5, attributes={'paper_size': 'A5', 'pages': 100, 'blank_pages': 0})
    with pytest.raises(ServiceError) as e:
        create_lots(form_id, 'APPROVED', [changed])
    assert e.value.status == 422


def test_expired_food_is_not_put_into_stock(client):
    donor = login_as(client, 'donor1', 'DONOR')
    expired = food(expiry='2020-01-01', qty=2)
    form_id, (fd,) = setup_approved(client, donor, [expired], [2])
    with pytest.raises(ServiceError) as e:
        create_lots(form_id, 'APPROVED', [lot_dict(fd, expired, 2)])
    assert e.value.status == 422
    assert count('SELECT count(*) FROM inventory_lots') == 0


def test_unsealed_food_is_not_put_into_stock(client):
    donor = login_as(client, 'donor1', 'DONOR')
    unsealed = food(qty=2)
    unsealed['attributes'] = {**unsealed['attributes'], 'sealed': 'NO'}
    form_id, (fd,) = setup_approved(client, donor, [unsealed], [2])
    with pytest.raises(ServiceError):
        create_lots(form_id, 'APPROVED', [lot_dict(fd, unsealed, 2)])
    assert count('SELECT count(*) FROM inventory_lots') == 0


def test_unusable_cannot_reach_lot_payload(client):
    # LotIn only admits GOOD/USABLE, so UNUSABLE fails at the schema before the service runs.
    with pytest.raises(ValidationError):
        DonationReviewIn(decision='APPROVED', revision=1,
                         lots=[{'donation_line_id': 1, 'item_type_id': 'NOTEBOOK', 'subtype': 'GRID',
                                'attributes': {}, 'quantity': 1, 'condition': 'UNUSABLE'}])


def test_rejected_decision_creates_no_lots(client):
    donor = login_as(client, 'donor1', 'DONOR')
    form_id, (nb,) = setup_approved(client, donor, [notebook(5)], [5])
    assert create_lots(form_id, 'REJECTED', []) == []
    with pytest.raises(ServiceError):
        create_lots(form_id, 'REJECTED', [lot_dict(nb, notebook(5), 5)])
    assert count('SELECT count(*) FROM inventory_lots') == 0


def test_form_must_be_approved_first(client):
    donor = login_as(client, 'donor1', 'DONOR')
    form_id, (nb,) = make_donation(client, donor, [notebook(5)])
    with pytest.raises(ServiceError) as e:
        create_lots(form_id, 'APPROVED', [lot_dict(nb, notebook(5), 5)])
    assert e.value.status == 409
    assert count('SELECT count(*) FROM inventory_lots') == 0


def test_duplicate_creation_is_refused(client):
    donor = login_as(client, 'donor1', 'DONOR')
    form_id, (nb,) = setup_approved(client, donor, [notebook(5)], [5])
    create_lots(form_id, 'APPROVED', [lot_dict(nb, notebook(5), 5)])
    with pytest.raises(ServiceError) as e:
        create_lots(form_id, 'APPROVED', [lot_dict(nb, notebook(5), 5)])
    assert e.value.status == 409
    assert count('SELECT count(*) FROM inventory_lots') == 1


def test_inventory_routes_are_admin_only(client):
    donor = login_as(client, 'donor1', 'DONOR')
    assert client.get('/api/v3/inventory', headers=donor).status_code == 403
    admin = admin_headers(client)
    assert client.get('/api/v3/inventory', headers=admin).status_code == 200
    assert client.get('/api/v3/inventory/9999', headers=admin).status_code == 404


def test_inactive_item_type_refused_at_finalize(client):
    # T03: G6 approval must not create stock from a type switched off after the draft was saved.
    donor = login_as(client, 'donor1', 'DONOR')
    form_id, (nb,) = setup_approved(client, donor, [notebook(5)], [5])
    with db.get_db(write=True) as c:
        c.execute("UPDATE item_types SET active=0 WHERE id='NOTEBOOK'")
    with pytest.raises(ServiceError) as e:
        create_lots(form_id, 'APPROVED', [lot_dict(nb, notebook(5), 5)])
    assert e.value.status == 422
    assert count('SELECT count(*) FROM inventory_lots') == 0


def test_backpack_with_broken_straps_not_put_into_stock(client):
    # T12 / R1-04: a backpack whose straps are not intact must never become available stock.
    donor = login_as(client, 'donor1', 'DONOR')
    bag = {'item_type_id': 'BACKPACK', 'subtype': 'SCHOOL',
           'attributes': {'straps_intact': 'NO', 'zipper_works': 'YES'}, 'quantity': 2, 'condition': 'GOOD'}
    form_id, (bp,) = setup_approved(client, donor, [bag], [2])
    with pytest.raises(ServiceError) as e:
        create_lots(form_id, 'APPROVED', [lot_dict(bp, bag, 2)])
    assert e.value.status == 422
    assert count('SELECT count(*) FROM inventory_lots') == 0


def test_incomplete_pair_not_put_into_stock(client):
    # T12: one shoe of a pair is not stock.
    donor = login_as(client, 'donor1', 'DONOR')
    shoes = {'item_type_id': 'SHOES', 'subtype': 'SPORT',
             'attributes': {'size_eu': 42, 'complete_pair': 'NO'}, 'quantity': 1, 'condition': 'GOOD'}
    form_id, (sh,) = setup_approved(client, donor, [shoes], [1])
    with pytest.raises(ServiceError) as e:
        create_lots(form_id, 'APPROVED', [lot_dict(sh, shoes, 1)])
    assert e.value.status == 422
    assert count('SELECT count(*) FROM inventory_lots') == 0


def test_lots_for_a_revised_form_are_refused(client):
    # T13: the approval was for revision 1; the form was revised afterwards, so no lots may be created.
    donor = login_as(client, 'donor1', 'DONOR')
    form_id, (nb,) = setup_approved(client, donor, [notebook(5)], [5])
    payload = DonationReviewIn(decision='APPROVED', revision=2, lots=[lot_dict(nb, notebook(5), 5)])
    with pytest.raises(ServiceError) as e:
        with db.get_db(write=True) as c:
            isvc.create_approved_lots(c, form_id, payload)
    assert e.value.status == 409
    assert count('SELECT count(*) FROM inventory_lots') == 0
