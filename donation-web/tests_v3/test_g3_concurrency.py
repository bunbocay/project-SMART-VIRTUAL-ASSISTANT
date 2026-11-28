"""D08 / D14: edit-vs-submit races and repeated submit. Single-writer SQLite: second request must lose cleanly."""
import threading
import pytest
from fastapi.testclient import TestClient
from app.v3 import database as db
from app.v3 import donation_media as media
from app.v3.ai_provider import get_donation_ai
from app.v3.contracts import Assessment
from main import app
from tests_v3.g3_helpers import notebook, login_as, count
from tests_v3.test_g3_media_submit import png


@pytest.fixture(autouse=True)
def local(tmp_path, monkeypatch):
    monkeypatch.setattr(db, 'DB_PATH', tmp_path / 'v3.db')
    monkeypatch.setattr(media, 'UPLOAD_DIR', tmp_path / 'uploads')
    yield
    app.dependency_overrides.pop(get_donation_ai, None)


@pytest.fixture
def c():
    with TestClient(app) as cl:
        yield cl


def _ready(c):
    h = login_as(c, 'donor1', 'DONOR')
    r = c.post('/api/v3/donations', json={'lines': [notebook()]}, headers=h)
    fid, lid = r.json()['id'], r.json()['lines'][0]['id']
    c.post(f'/api/v3/donations/{fid}/lines/{lid}/images', headers=h, data={'consent': 'true'},
           files={'file': ('a.png', png(), 'image/png')})
    return h, fid, lid


def test_edit_during_ai_call_is_refused_and_result_not_applied(c):
    h, fid, lid = _ready(c)
    seen = {}

    class EditingAI:
        provider, model = 'fake', 'fake'
        def assess_donation(self, form, paths):
            seen['edit'] = c.patch(f'/api/v3/donations/{fid}', json={'lines': [notebook(9)]}, headers=h).status_code
            return Assessment(status='PASS', summary='ok', flags=[])
    app.dependency_overrides[get_donation_ai] = EditingAI
    assert c.post(f'/api/v3/donations/{fid}/submit', headers=h).status_code == 200
    assert seen['edit'] == 409                                   # PENDING_AI is locked against edits
    assert count('SELECT quantity FROM donation_lines') == 5     # old content untouched


def test_second_submit_during_ai_call_is_409_and_only_one_assessment(c):
    h, fid, lid = _ready(c)
    seen = {}

    class ReentrantAI:
        provider, model = 'fake', 'fake'
        def assess_donation(self, form, paths):
            seen['second'] = c.post(f'/api/v3/donations/{fid}/submit', headers=h).status_code
            return Assessment(status='NEEDS_REVIEW', summary='x', flags=['F'])
    app.dependency_overrides[get_donation_ai] = ReentrantAI
    assert c.post(f'/api/v3/donations/{fid}/submit', headers=h).status_code == 200
    assert seen['second'] == 409
    assert count('SELECT count(*) FROM ai_assessments') == 1
    assert count("SELECT count(*) FROM donation_forms WHERE status='PENDING_REVIEW'") == 1


def test_parallel_submits_produce_one_assessment(c):
    h, fid, lid = _ready(c)
    app.dependency_overrides[get_donation_ai] = lambda: type('A', (), {
        'provider': 'fake', 'model': 'fake',
        'assess_donation': lambda self, f, p: Assessment(status='PASS', summary='ok', flags=[])})()
    codes = []
    ts = [threading.Thread(target=lambda: codes.append(c.post(f'/api/v3/donations/{fid}/submit', headers=h).status_code)) for _ in range(4)]
    [t.start() for t in ts]; [t.join() for t in ts]
    assert codes.count(200) == 1 and set(codes) <= {200, 409}
    assert count('SELECT count(*) FROM ai_assessments') == 1
