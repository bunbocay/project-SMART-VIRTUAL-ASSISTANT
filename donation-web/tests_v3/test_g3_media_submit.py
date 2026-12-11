"""G3-02 photo rules and G3-03 submit with AI. Provisional ADR07 values (see docs/G3_ADR07_ADR08_TAM_CHOT.md)."""
from io import BytesIO
import pytest
from PIL import Image
from fastapi.testclient import TestClient
from app.v3 import database as db
from app.v3 import donation_media as media
from app.v3.ai_provider import get_donation_ai
from app.v3.contracts import Assessment
from main import app
from tests_v3.g3_helpers import food, notebook, login_as, count


def _decodable(fmt):
    buf = BytesIO()
    Image.new('RGB', (8, 8), (10, 120, 200)).save(buf, fmt)
    return buf.getvalue()


def png(size=None):
    """Real, decodable PNG. Pass size only for oversize tests (raw bytes, rejected before decoding)."""
    return _decodable('PNG') if size is None else b'\x89PNG\r\n\x1a\n' + b'\x00' * size


def jpg(size=None):
    return _decodable('JPEG') if size is None else b'\xff\xd8\xff\xe0' + b'\x00' * size


def webp(size=None):
    return _decodable('WEBP') if size is None else b'RIFF' + b'\x00\x00\x00\x00' + b'WEBP' + b'\x00' * size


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


def make_form(client, headers, lines=None):
    body = client.post('/api/v3/donations', json={'lines': lines or [notebook()]}, headers=headers).json()
    return body['id'], [ln['id'] for ln in body['lines']]


def upload(client, headers, form_id, line_id, data=b'', mime='image/png', consent='true'):
    return client.post(f'/api/v3/donations/{form_id}/lines/{line_id}/images',
                       files={'file': ('whatever.exe', data, mime)}, data={'consent': consent}, headers=headers)


def stored_files():
    return list(media.UPLOAD_DIR.glob('*')) if media.UPLOAD_DIR.exists() else []


# ---------- G3-02 upload and read ----------

def test_upload_jpeg_png_webp_ok_and_stored_privately(client):
    h = login_as(client, 'donor1', 'DONOR')
    fid, (line,) = make_form(client, h)
    for data, mime in [(png(), 'image/png'), (jpg(), 'image/jpeg'), (webp(), 'image/webp')]:
        r = upload(client, h, fid, line, data, mime)
        assert r.status_code == 201, r.text
        assert r.json()['revision'] == 1
    assert len(stored_files()) == 3
    for f in stored_files():
        assert f.stem.isalnum() and len(f.stem) == 32  # server UUID, not the client's filename
        assert 'whatever' not in f.name


def test_consent_is_required(client):
    h = login_as(client, 'donor1', 'DONOR')
    fid, (line,) = make_form(client, h)
    assert upload(client, h, fid, line, png(), consent='false').status_code == 422
    assert stored_files() == []


def test_fake_image_rejected_by_magic_bytes(client):
    h = login_as(client, 'donor1', 'DONOR')
    fid, (line,) = make_form(client, h)
    r = upload(client, h, fid, line, b'<html>not an image</html>', mime='image/png')
    assert r.status_code == 422
    assert stored_files() == []
    assert count('SELECT count(*) FROM donation_images') == 0


def test_oversized_image_rejected(client):
    h = login_as(client, 'donor1', 'DONOR')
    fid, (line,) = make_form(client, h)
    r = upload(client, h, fid, line, png(media.MAX_IMAGE_BYTES))  # header + size > 5 MB
    assert r.status_code == 413
    assert stored_files() == []


def test_fourth_photo_on_a_line_is_refused(client):
    h = login_as(client, 'donor1', 'DONOR')
    fid, (line,) = make_form(client, h)
    for _ in range(media.MAX_IMAGES_PER_LINE):
        assert upload(client, h, fid, line, png()).status_code == 201
    assert upload(client, h, fid, line, png()).status_code == 409
    assert count('SELECT count(*) FROM donation_images') == media.MAX_IMAGES_PER_LINE


def test_truncated_image_is_refused(client):
    h = login_as(client, 'donor1', 'DONOR')
    fid, (line,) = make_form(client, h)
    assert upload(client, h, fid, line, png()[:40]).status_code == 422
    assert count('SELECT count(*) FROM donation_images') == 0


def _stored_key(img_id):
    with db.get_db() as c:
        return c.execute('SELECT storage_key FROM donation_images WHERE id=?', (img_id,)).fetchone()[0]


def test_missing_stored_file_is_409_on_read_and_submit(client):
    h = login_as(client, 'donor1', 'DONOR')
    fid, (line,) = make_form(client, h)
    img = upload(client, h, fid, line, png()).json()['id']
    media.path_for(_stored_key(img)).unlink()
    assert client.get(f'/api/v3/donations/{fid}/lines/{line}/images/{img}', headers=h).status_code == 409
    assert client.post(f'/api/v3/donations/{fid}/submit', headers=h).status_code == 409
    assert count(f"SELECT count(*) FROM donation_forms WHERE id={fid} AND status='DRAFT'") == 1


def test_file_changed_on_disk_is_409(client):
    h = login_as(client, 'donor1', 'DONOR')
    fid, (line,) = make_form(client, h)
    img = upload(client, h, fid, line, png()).json()['id']
    media.path_for(_stored_key(img)).write_bytes(jpg())  # valid bytes, but the hash no longer matches
    assert client.get(f'/api/v3/donations/{fid}/lines/{line}/images/{img}', headers=h).status_code == 409


def test_read_image_owner_and_admin_only(client):
    owner = login_as(client, 'donor1', 'DONOR')
    other = login_as(client, 'donor2', 'DONOR')
    recipient = login_as(client, 'rec1', 'RECIPIENT')
    fid, (line,) = make_form(client, owner)
    img = upload(client, owner, fid, line, png()).json()['id']
    url = f'/api/v3/donations/{fid}/lines/{line}/images/{img}'
    assert client.get(url, headers=owner).status_code == 200
    assert client.get(url, headers=owner).content == png()
    assert client.get(url, headers=other).status_code == 404
    assert client.get(url, headers=recipient).status_code == 403
    assert client.get(url).status_code == 401


def test_other_donor_cannot_upload(client):
    owner = login_as(client, 'donor1', 'DONOR')
    other = login_as(client, 'donor2', 'DONOR')
    fid, (line,) = make_form(client, owner)
    assert upload(client, other, fid, line, png()).status_code == 404
    assert stored_files() == []


# ---------- G3-03 submit with AI ----------

class FakeAI:
    provider = 'fake'
    model = 'fake-vision-1'

    def __init__(self, result=None, error=None):
        self.result, self.error = result, error

    def assess_donation(self, form, image_paths):
        if self.error:
            raise self.error
        return self.result


def use_ai(fake):
    app.dependency_overrides[get_donation_ai] = lambda: fake


def with_photos(client, h, fid, line, n=1):
    for _ in range(n):
        assert upload(client, h, fid, line, png()).status_code == 201


def test_submit_without_photos_is_refused(client):
    h = login_as(client, 'donor1', 'DONOR')
    fid, _ = make_form(client, h)
    assert client.post(f'/api/v3/donations/{fid}/submit', headers=h).status_code == 422
    assert count("SELECT count(*) FROM donation_forms WHERE status='PENDING_AI'") == 0


def test_submit_with_pass_goes_to_admin_review_not_approved(client):
    use_ai(FakeAI(Assessment(status='PASS', summary='looks ok', flags=[])))
    h = login_as(client, 'donor1', 'DONOR')
    fid, (line,) = make_form(client, h)
    with_photos(client, h, fid, line)
    r = client.post(f'/api/v3/donations/{fid}/submit', headers=h)
    assert r.status_code == 200, r.text
    assert r.json()['status'] == 'PENDING_REVIEW'
    assert count("SELECT count(*) FROM ai_assessments WHERE status='PASS' AND provider='fake'") == 1
    assert count('SELECT count(*) FROM inventory_lots') == 0


def test_submit_with_needs_review_is_recorded(client):
    use_ai(FakeAI(Assessment(status='NEEDS_REVIEW', summary='unclear', flags=['blurry'])))
    h = login_as(client, 'donor1', 'DONOR')
    fid, (line,) = make_form(client, h)
    with_photos(client, h, fid, line)
    assert client.post(f'/api/v3/donations/{fid}/submit', headers=h).json()['status'] == 'PENDING_REVIEW'
    assert count("SELECT count(*) FROM ai_assessments WHERE status='NEEDS_REVIEW'") == 1


def test_ai_exception_becomes_unavailable_never_pass(client):
    use_ai(FakeAI(error=TimeoutError('provider timeout')))
    h = login_as(client, 'donor1', 'DONOR')
    fid, (line,) = make_form(client, h)
    with_photos(client, h, fid, line)
    r = client.post(f'/api/v3/donations/{fid}/submit', headers=h)
    assert r.status_code == 200 and r.json()['status'] == 'PENDING_REVIEW'
    assert count("SELECT count(*) FROM ai_assessments WHERE status='UNAVAILABLE'") == 1
    assert count("SELECT count(*) FROM ai_assessments WHERE status='PASS'") == 0


def test_default_provider_is_g2_and_unavailable_without_key(client):
    h = login_as(client, 'donor1', 'DONOR')
    fid, (line,) = make_form(client, h)
    with_photos(client, h, fid, line)
    r = client.post(f'/api/v3/donations/{fid}/submit', headers=h)
    assert r.status_code == 200
    assert count("SELECT count(*) FROM ai_assessments WHERE status='UNAVAILABLE' AND provider='groq'") == 1


def test_no_edit_or_second_submit_while_pending(client):
    use_ai(FakeAI(Assessment(status='PASS', summary='ok', flags=[])))
    h = login_as(client, 'donor1', 'DONOR')
    fid, (line,) = make_form(client, h)
    with_photos(client, h, fid, line)
    assert client.post(f'/api/v3/donations/{fid}/submit', headers=h).status_code == 200
    assert client.post(f'/api/v3/donations/{fid}/submit', headers=h).status_code == 409
    assert client.patch(f'/api/v3/donations/{fid}', json={'lines': [notebook(9)]}, headers=h).status_code == 409


def test_edit_allowed_with_photos_but_old_photos_not_reused(client):
    # G3-R1-03: editing is allowed now; the old photos stay as history but are not reused.
    h = login_as(client, 'donor1', 'DONOR')
    fid, (line,) = make_form(client, h)
    with_photos(client, h, fid, line)
    r = client.patch(f'/api/v3/donations/{fid}', json={'lines': [notebook(9)]}, headers=h)
    assert r.status_code == 200 and r.json()['lines'][0]['image_ids'] == []


def test_audit_events_written_for_upload_and_submit(client):
    use_ai(FakeAI(Assessment(status='PASS', summary='ok', flags=[])))
    h = login_as(client, 'donor1', 'DONOR')
    fid, (line,) = make_form(client, h)
    with_photos(client, h, fid, line)
    client.post(f'/api/v3/donations/{fid}/submit', headers=h)
    with db.get_db() as c:
        events = [r[0] for r in c.execute('SELECT event FROM audit_events ORDER BY id').fetchall()]
    assert 'UPLOADED' in events and 'SUBMIT_STARTED' in events and 'AI_ASSESSED' in events


def test_too_many_pixels_refused(client):
    # T04: a small file that declares a huge image (pixel bomb) is refused before any decode.
    h = login_as(client, 'donor1', 'DONOR')
    fid, (line,) = make_form(client, h)
    buf = BytesIO()
    Image.new('L', (6000, 5000)).save(buf, 'PNG')  # 30 M pixels, above the 25 M provisional limit
    r = upload(client, h, fid, line, buf.getvalue())
    assert r.status_code == 422
    assert stored_files() == []
