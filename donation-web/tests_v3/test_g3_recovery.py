"""G3 recovery: stuck PENDING_AI, release on unexpected failure, 30-day image purge, static UI pages."""
from datetime import datetime, timedelta, timezone
import pytest
from fastapi.testclient import TestClient
from app.v3 import database as db
from app.v3 import donation_media as media
from app.v3 import donation_service as dsvc
from app.v3.ai_provider import get_donation_ai
from app.v3.contracts import Assessment
from main import app
from tests_v3.g3_helpers import notebook, login_as, count
from tests_v3.test_g3_media_submit import FakeAI, use_ai, make_form, with_photos


@pytest.fixture(autouse=True)
def local(tmp_path, monkeypatch):
    monkeypatch.setattr(db, 'DB_PATH', tmp_path / 'v3.db')
    monkeypatch.setattr(media, 'UPLOAD_DIR', tmp_path / 'uploads')
    yield
    app.dependency_overrides.pop(get_donation_ai, None)


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c


def set_form(fid, status, updated_at):
    with db.get_db(write=True) as c:
        c.execute('UPDATE donation_forms SET status=?, updated_at=? WHERE id=?', (status, updated_at, fid))


def old_stamp(days=0, seconds=0):
    t = datetime.now(timezone.utc) - timedelta(days=days, seconds=seconds)
    return t.strftime('%Y-%m-%dT%H:%M:%S.%fZ')


def test_stuck_pending_ai_is_retried_after_stale_timeout(client):
    use_ai(FakeAI(Assessment(status='PASS', summary='ok', flags=[])))
    h = login_as(client, 'donor1', 'DONOR')
    fid, (line,) = make_form(client, h)
    with_photos(client, h, fid, line)
    set_form(fid, 'PENDING_AI', old_stamp(seconds=dsvc.STALE_AI_SECONDS + 60))
    r = client.post(f'/api/v3/donations/{fid}/submit', headers=h)
    assert r.status_code == 200, r.text
    assert r.json()['status'] == 'PENDING_REVIEW'


def test_fresh_pending_ai_is_not_resubmitted(client):
    use_ai(FakeAI(Assessment(status='PASS', summary='ok', flags=[])))
    h = login_as(client, 'donor1', 'DONOR')
    fid, (line,) = make_form(client, h)
    with_photos(client, h, fid, line)
    set_form(fid, 'PENDING_AI', old_stamp())
    assert client.post(f'/api/v3/donations/{fid}/submit', headers=h).status_code == 409


def test_unexpected_failure_after_pending_ai_releases_form(client, monkeypatch):
    use_ai(FakeAI(Assessment(status='PASS', summary='ok', flags=[])))
    h = login_as(client, 'donor1', 'DONOR')
    fid, (line,) = make_form(client, h)
    with_photos(client, h, fid, line)

    def boom(*a, **k):
        raise RuntimeError('db broke')
    monkeypatch.setattr(dsvc, 'finish_submit', boom)
    with pytest.raises(RuntimeError):
        client.post(f'/api/v3/donations/{fid}/submit', headers=h)
    assert count(f'SELECT count(*) FROM donation_forms WHERE id={fid} AND status=\'NEEDS_REVIEW\'') == 1
    assert count("SELECT count(*) FROM audit_events WHERE event='SUBMIT_RELEASED'") == 1


def test_release_does_not_touch_a_newer_attempt(client):
    h = login_as(client, 'donor1', 'DONOR')
    fid, _ = make_form(client, h)
    set_form(fid, 'PENDING_AI', old_stamp())
    with db.get_db(write=True) as c:
        dsvc.release_submit(c, 1, fid, 'some-other-attempt')
    assert count(f'SELECT count(*) FROM donation_forms WHERE id={fid} AND status=\'PENDING_AI\'') == 1


def test_purge_removes_old_rejected_images_only(client, tmp_path):
    h = login_as(client, 'donor1', 'DONOR')
    old_rej, (l1,) = make_form(client, h)
    keep_app, (l2,) = make_form(client, h)
    with_photos(client, h, old_rej, l1)
    with_photos(client, h, keep_app, l2)
    set_form(old_rej, 'REJECTED', old_stamp(days=31))
    set_form(keep_app, 'PENDING_REVIEW', old_stamp(days=400))  # not REJECTED/CANCELLED: must be kept
    assert len(list(media.UPLOAD_DIR.glob('*'))) == 2

    from app.v3.maintenance import purge_images
    assert purge_images() == 1
    assert count('SELECT count(*) FROM donation_images') == 1
    assert len(list(media.UPLOAD_DIR.glob('*'))) == 1
    assert count("SELECT count(*) FROM audit_events WHERE event='IMAGE_PURGED'") == 1


def test_purge_keeps_recent_rejections(client):
    h = login_as(client, 'donor1', 'DONOR')
    fid, (line,) = make_form(client, h)
    with_photos(client, h, fid, line)
    set_form(fid, 'REJECTED', old_stamp(days=5))
    from app.v3.maintenance import purge_images
    assert purge_images() == 0
    assert count('SELECT count(*) FROM donation_images') == 1


def test_ui_pages_are_served(client):
    for path in ['/static/v3/donor.html', '/static/v3/donor.js',
                 '/static/v3/inventory.html', '/static/v3/inventory.js']:
        assert client.get(path).status_code == 200, path
