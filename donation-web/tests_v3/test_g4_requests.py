import pytest
from fastapi.testclient import TestClient
from app.v3 import database as db
from app.v3.auth import create_admin
from main import app


@pytest.fixture(autouse=True)
def local_db(tmp_path, monkeypatch):
    monkeypatch.setattr(db, 'DB_PATH', tmp_path / 'v3_g4.db')


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c


def register_and_login(client: TestClient, username: str, role: str) -> dict[str, str]:
    payload = {
        'username': username,
        'display_name': username,
        'password': 'local-test-pass-123',
        'role': role,
    }
    assert client.post('/api/v3/auth/register', json=payload).status_code == 201
    res = client.post(
        '/api/v3/auth/login',
        json={'username': username, 'password': payload['password']},
    )
    assert res.status_code == 200
    return {'Authorization': 'Bearer ' + res.json()['access_token']}


def admin_headers(client: TestClient, username: str = 'g4admin') -> dict[str, str]:
    create_admin(username, 'G4 Admin', 'local-test-pass-123')
    res = client.post(
        '/api/v3/auth/login',
        json={'username': username, 'password': 'local-test-pass-123'},
    )
    assert res.status_code == 200
    return {'Authorization': 'Bearer ' + res.json()['access_token']}


def sample_request_payload() -> dict:
    return {
        'purpose': 'Need school supplies for new semester',
        'lines': [
            {
                'item_type_id': 'NOTEBOOK',
                'subtype': None,
                'requirements': {'paper_size': 'A5'},
                'quantity': 5,
                'min_condition': 'USABLE',
            },
            {
                'item_type_id': 'BACKPACK',
                'subtype': 'SCHOOL',
                'requirements': {'laptop_compartment': 'YES'},
                'quantity': 1,
                'min_condition': 'GOOD',
            },
        ],
    }


def test_create_list_detail_draft_and_server_token_cost(client):
    r1 = register_and_login(client, 'rec1', 'RECIPIENT')
    res = client.post('/api/v3/requests', headers=r1, json=sample_request_payload())
    assert res.status_code == 201
    body = res.json()
    assert body['status'] == 'DRAFT'
    assert body['revision'] == 1
    assert body['approved_at'] is None
    assert len(body['lines']) == 2
    assert body['lines'][0]['line_order'] == 1
    assert body['lines'][0]['subtype'] is None
    assert body['lines'][0]['token_cost'] == 1
    assert body['lines'][0]['remaining_quantity'] == 0
    assert body['lines'][1]['line_order'] == 2
    assert body['lines'][1]['token_cost'] == 6

    listed = client.get('/api/v3/requests', headers=r1)
    assert listed.status_code == 200
    assert [x['id'] for x in listed.json()] == [body['id']]

    detail = client.get(f"/api/v3/requests/{body['id']}", headers=r1)
    assert detail.status_code == 200
    assert detail.json()['id'] == body['id']


def test_draft_validation_and_inactive_item(client):
    r1 = register_and_login(client, 'rec1', 'RECIPIENT')

    bad_purpose = sample_request_payload()
    bad_purpose['purpose'] = '   '
    assert client.post('/api/v3/requests', headers=r1, json=bad_purpose).status_code == 422

    bad_null_req = {
        'purpose': 'Study',
        'lines': [
            {
                'item_type_id': 'BACKPACK',
                'subtype': None,
                'requirements': {'size': None},
                'quantity': 1,
                'min_condition': 'USABLE',
            }
        ],
    }
    assert client.post('/api/v3/requests', headers=r1, json=bad_null_req).status_code == 422

    with db.get_db(write=True) as conn:
        conn.execute("UPDATE item_types SET active=0 WHERE id='NOTEBOOK'")
    assert client.post('/api/v3/requests', headers=r1, json=sample_request_payload()).status_code == 422


def test_owner_cross_access_and_role_permissions(client):
    r1 = register_and_login(client, 'rec1', 'RECIPIENT')
    r2 = register_and_login(client, 'rec2', 'RECIPIENT')
    donor = register_and_login(client, 'donor1', 'DONOR')
    admin = admin_headers(client)

    created = client.post('/api/v3/requests', headers=r1, json=sample_request_payload()).json()
    form_id = created['id']

    assert client.get('/api/v3/requests', headers=r2).json() == []
    assert client.get(f'/api/v3/requests/{form_id}', headers=r2).status_code == 404
    assert client.patch(f'/api/v3/requests/{form_id}', headers=r2, json=sample_request_payload()).status_code == 404

    assert client.post('/api/v3/requests', headers=donor, json=sample_request_payload()).status_code == 403
    assert client.get('/api/v3/requests', headers=admin).status_code == 403
    assert client.get('/api/v3/queue', headers=r1).status_code == 403
    assert client.get('/api/v3/queue').status_code == 401


def test_revise_draft_needs_review_and_immutable_approved(client):
    r1 = register_and_login(client, 'rec1', 'RECIPIENT')
    created = client.post('/api/v3/requests', headers=r1, json=sample_request_payload()).json()
    form_id = created['id']

    revised_payload = {
        'purpose': 'Updated purpose',
        'lines': [
            {
                'item_type_id': 'PENCIL',
                'subtype': 'WOOD',
                'requirements': {},
                'quantity': 3,
                'min_condition': 'USABLE',
            }
        ],
    }
    res = client.patch(f'/api/v3/requests/{form_id}', headers=r1, json=revised_payload)
    assert res.status_code == 200
    assert res.json()['revision'] == 1
    assert res.json()['status'] == 'DRAFT'
    assert len(res.json()['lines']) == 1
    assert res.json()['lines'][0]['item_type_id'] == 'PENCIL'

    with db.get_db(write=True) as conn:
        conn.execute("UPDATE request_forms SET status='NEEDS_REVIEW' WHERE id=?", (form_id,))
    res2 = client.patch(f'/api/v3/requests/{form_id}', headers=r1, json=sample_request_payload())
    assert res2.status_code == 200
    assert res2.json()['revision'] == 2
    assert res2.json()['status'] == 'DRAFT'

    for locked_status in ('PENDING_AI', 'REJECTED', 'CANCELLED', 'CLOSED'):
        with db.get_db(write=True) as conn:
            conn.execute('UPDATE request_forms SET status=? WHERE id=?', (locked_status, form_id))
        assert client.patch(f'/api/v3/requests/{form_id}', headers=r1, json=revised_payload).status_code == 409

    with db.get_db(write=True) as conn:
        conn.execute(
            "INSERT INTO ai_assessments(request_id, revision, status, provider, model, result_json) VALUES(?, 2, 'PASS', 'test', 'test', '{}')",
            (form_id,),
        )
        conn.execute(
            "INSERT INTO review_records(request_id, revision, source, decision) VALUES(?, 2, 'AUTO', 'APPROVED')",
            (form_id,),
        )
        conn.execute(
            "UPDATE request_forms SET status='APPROVED', approved_at='2026-11-25T10:00:00.000Z' WHERE id=?",
            (form_id,),
        )
    assert client.patch(f'/api/v3/requests/{form_id}', headers=r1, json=revised_payload).status_code == 409


def test_queue_only_approved_remaining_and_sorted_without_supply(client):
    r1 = register_and_login(client, 'rec1', 'RECIPIENT')
    admin = admin_headers(client)

    draft_id = client.post('/api/v3/requests', headers=r1, json=sample_request_payload()).json()['id']
    assert client.get('/api/v3/queue', headers=admin).json() == []

    approved_earlier = client.post('/api/v3/requests', headers=r1, json=sample_request_payload()).json()['id']
    approved_later = client.post('/api/v3/requests', headers=r1, json=sample_request_payload()).json()['id']

    with db.get_db(write=True) as conn:
        for req_id, approved_at in [
            (approved_later, '2026-11-25T11:00:00.000Z'),
            (approved_earlier, '2026-11-25T09:00:00.000Z'),
        ]:
            conn.execute(
                "INSERT INTO ai_assessments(request_id, revision, status, provider, model, result_json) VALUES(?, 1, 'PASS', 'test', 'test', '{}')",
                (req_id,),
            )
            conn.execute(
                "INSERT INTO review_records(request_id, revision, source, decision) VALUES(?, 1, 'AUTO', 'APPROVED')",
                (req_id,),
            )
            conn.execute(
                "UPDATE request_forms SET status='APPROVED', approved_at=? WHERE id=?",
                (approved_at, req_id),
            )
            conn.execute(
                'UPDATE request_lines SET approved_quantity=quantity WHERE request_id=?',
                (req_id,),
            )

    queue = client.get('/api/v3/queue', headers=admin).json()
    assert len(queue) == 4
    assert [q['request_id'] for q in queue] == [
        approved_earlier,
        approved_earlier,
        approved_later,
        approved_later,
    ]
    assert [q['line_order'] for q in queue] == [1, 2, 1, 2]
    assert all(q['request_id'] != draft_id for q in queue)
    assert 'recipient_id' not in queue[0]


def test_g4_static_ui_served_without_secrets(client):
    for path in (
        '/static/v3/recipient/index.html',
        '/static/v3/recipient/recipient.js',
        '/static/v3/queue/index.html',
        '/static/v3/queue/queue.js',
    ):
        res = client.get(path)
        assert res.status_code == 200
        assert 'localStorage' not in res.text
        assert 'GROQ_API_KEY' not in res.text
