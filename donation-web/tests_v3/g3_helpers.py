"""Shared helpers for G3 tests (not a test module)."""
from app.v3 import database as db
from app.v3.catalog import CATALOG

FOOD = next(x for x in CATALOG if x['category'] == 'PACKAGED_FOOD')


def food_attrs(sealed='YES'):
    return {'net_g': FOOD['attributes']['net_g']['values'][0], 'sealed': sealed, 'product': 'Mi', 'allergens': 'none'}


def notebook(qty=5):
    return {'item_type_id': 'NOTEBOOK', 'subtype': 'GRID',
            'attributes': {'paper_size': 'A4', 'pages': 100, 'blank_pages': 0}, 'quantity': qty, 'condition': 'GOOD'}


def food(expiry='2030-01-01', qty=2):
    return {'item_type_id': FOOD['id'], 'subtype': 'GENERAL', 'attributes': food_attrs(),
            'quantity': qty, 'condition': 'GOOD', 'expiry_date': expiry}


def login_as(client, username, role):
    client.post('/api/v3/auth/register', json={'username': username, 'display_name': username,
                                              'password': 'longpassword1', 'role': role})
    r = client.post('/api/v3/auth/login', json={'username': username, 'password': 'longpassword1'})
    return {'Authorization': f"Bearer {r.json()['access_token']}"}


def count(sql):
    with db.get_db() as c:
        return c.execute(sql).fetchone()[0]
