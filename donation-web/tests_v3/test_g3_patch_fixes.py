"""Regression tests for the G3 review fixes: default G2 wiring, UNUSABLE gate, revise with photos,
submit re-check, reconcile, cancel of NEEDS_REVIEW, Pillow fail-closed."""
import os
import pytest
from fastapi.testclient import TestClient
from app.v3 import database as db
from app.v3 import donation_media as media
from app.v3 import donation_service as dsvc
from app.v3.ai_provider import get_donation_ai
from app.v3.ai_service import V3AIService
from app.v3.contracts import Assessment
from main import app
from tests_v3.g3_helpers import notebook, login_as, count
from tests_v3.test_g3_media_submit import png


@pytest.fixture(autouse=True)
def local(tmp_path, monkeypatch):
    monkeypatch.setattr(db, 'DB_PATH', tmp_path / 'v3.db')
    monkeypatch.setattr(media, 'UPLOAD_DIR', tmp_path / 'uploads')
    monkeypatch.delenv('GROQ_API_KEY', raising=False)
    monkeypatch.delenv('AI_VISION_MODEL', raising=False)
    yield
    app.dependency_overrides.pop(get_donation_ai, None)


@pytest.fixture
def c():
    with TestClient(app) as cl:
        yield cl


def _form(c, h, line=None):
    r = c.post('/api/v3/donations', json={'lines': [line or notebook()]}, headers=h)
    return r.json()['id'], r.json()['lines'][0]['id']


def _upload(c, h, fid, lid):
    return c.post(f'/api/v3/donations/{fid}/lines/{lid}/images', headers=h, data={'consent': 'true'},
                  files={'file': ('a.png', png(), 'image/png')})


def test_default_ai_is_g2_and_without_key_is_unavailable(c):
    assert isinstance(get_donation_ai(), V3AIService)
    h = login_as(c, 'donor1', 'DONOR')
    fid, lid = _form(c, h); _upload(c, h, fid, lid)
    r = c.post(f'/api/v3/donations/{fid}/submit', headers=h)
    assert r.status_code == 200 and r.json()['status'] == 'PENDING_REVIEW'
    assert count("SELECT count(*) FROM ai_assessments WHERE status='UNAVAILABLE' AND provider='groq'") == 1


def test_unusable_line_is_blocked_at_submit(c):
    h = login_as(c, 'donor1', 'DONOR')
    n = notebook(); n['condition'] = 'UNUSABLE'
    fid, lid = _form(c, h, n); _upload(c, h, fid, lid)
    r = c.post(f'/api/v3/donations/{fid}/submit', headers=h)
    assert r.status_code == 422 and 'UNUSABLE' in r.json()['detail']
    assert count("SELECT count(*) FROM donation_forms WHERE status='DRAFT'") == 1


def test_revise_with_photos_keeps_history_and_requires_new_photos(c):
    h = login_as(c, 'donor1', 'DONOR')
    fid, lid = _form(c, h); _upload(c, h, fid, lid)
    r = c.patch(f'/api/v3/donations/{fid}', json={'lines': [notebook(3)]}, headers=h)
    assert r.status_code == 200
    body = r.json()
    assert body['revision'] == 2 and body['lines'][0]['id'] == lid and body['lines'][0]['quantity'] == 3
    assert body['lines'][0]['image_ids'] == []                      # old photo not reused
    assert count('SELECT count(*) FROM donation_images') == 1        # but not deleted
    assert count("SELECT count(*) FROM audit_events WHERE event='REVISED'") == 1
    r = c.post(f'/api/v3/donations/{fid}/submit', headers=h)
    assert r.status_code == 422                                      # needs fresh photos for revision 2
    assert _upload(c, h, fid, lid).status_code == 201
    assert c.post(f'/api/v3/donations/{fid}/submit', headers=h).status_code == 200


def test_revise_cannot_drop_a_line_that_has_photos(c):
    h = login_as(c, 'donor1', 'DONOR')
    r = c.post('/api/v3/donations', json={'lines': [notebook(), notebook(2)]}, headers=h)
    fid, l2 = r.json()['id'], r.json()['lines'][1]['id']
    _upload(c, h, fid, l2)
    r = c.patch(f'/api/v3/donations/{fid}', json={'lines': [notebook()]}, headers=h)
    assert r.status_code == 409
    assert count('SELECT count(*) FROM donation_lines') == 2


def test_photo_changed_during_ai_call_discards_result_and_releases_form(c):
    h = login_as(c, 'donor1', 'DONOR')
    fid, lid = _form(c, h); _upload(c, h, fid, lid)

    class TamperingAI:
        provider, model = 'fake', 'fake'
        def assess_donation(self, form, paths):
            open(paths[0], 'ab').write(b'tamper')
            return Assessment(status='PASS', summary='ok', flags=[])
    app.dependency_overrides[get_donation_ai] = TamperingAI
    r = c.post(f'/api/v3/donations/{fid}/submit', headers=h)
    assert r.status_code == 409
    assert count('SELECT count(*) FROM ai_assessments') == 0
    assert count("SELECT count(*) FROM donation_forms WHERE status='NEEDS_REVIEW'") == 1


def test_reconcile_returns_abandoned_pending_ai_to_needs_review(c):
    h = login_as(c, 'donor1', 'DONOR')
    fid, _ = _form(c, h)
    with db.get_db(write=True) as conn:
        conn.execute("UPDATE donation_forms SET status='PENDING_AI', updated_at='2020-01-01T00:00:00.000000Z' WHERE id=?", (fid,))
    with db.get_db(write=True) as conn:
        assert dsvc.reconcile_stuck_submits(conn) == [fid]
    with db.get_db(write=True) as conn:
        assert dsvc.reconcile_stuck_submits(conn) == []              # idempotent
    assert count("SELECT count(*) FROM donation_forms WHERE status='NEEDS_REVIEW'") == 1
    assert count('SELECT count(*) FROM ai_assessments') == 0


def test_needs_review_form_can_be_cancelled_but_pending_review_cannot(c):
    h = login_as(c, 'donor1', 'DONOR')
    fid, _ = _form(c, h)
    with db.get_db(write=True) as conn:
        conn.execute("UPDATE donation_forms SET status='NEEDS_REVIEW' WHERE id=?", (fid,))
    assert c.post(f'/api/v3/donations/{fid}/cancel', headers=h).json()['status'] == 'CANCELLED'
    fid2, _ = _form(c, h)
    with db.get_db(write=True) as conn:
        conn.execute("UPDATE donation_forms SET status='PENDING_REVIEW' WHERE id=?", (fid2,))
    assert c.post(f'/api/v3/donations/{fid2}/cancel', headers=h).status_code == 409


def test_missing_decoder_fails_closed_with_503(c, monkeypatch):
    monkeypatch.setattr(media, 'Image', None)
    h = login_as(c, 'donor1', 'DONOR')
    fid, lid = _form(c, h)
    assert _upload(c, h, fid, lid).status_code == 503
    assert not os.path.exists(media.UPLOAD_DIR) or not os.listdir(media.UPLOAD_DIR)
