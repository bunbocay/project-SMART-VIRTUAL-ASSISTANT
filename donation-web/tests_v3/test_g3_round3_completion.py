"""Independent regression for early upload capture and decoder availability."""
import pytest
from app.v3 import donation_media as media
from app.v3.review_service import ReviewError
from tests_v3.test_external_g3_review import e, create
from tests_v3.g3_helpers import notebook, count
from tests_v3.test_g3_media_submit import png, upload


@pytest.mark.parametrize('explicit', [False, True])
def test_cancel_during_decode_cleans_staged_file(e, monkeypatch, explicit):
    c, a, d, r = e
    f = create(c, d, [notebook(2)])
    lid = f['lines'][0]['id']
    original = media.verify_image
    def decode_then_cancel(*args):
        original(*args)
        res = c.post(f'/api/v3/donations/{f["id"]}/cancel', headers=d)
        assert res.status_code == 200, res.text
    monkeypatch.setattr(media, 'verify_image', decode_then_cancel)
    data = {'consent': 'true'}
    if explicit:
        data['expected_revision'] = str(f['revision'])
    res = c.post(f'/api/v3/donations/{f["id"]}/lines/{lid}/images', headers=d,
                 files={'file': ('x.png', png(), 'image/png')}, data=data)
    assert res.status_code == 409, res.text
    assert count('SELECT count(*) FROM donation_images') == 0
    assert count("SELECT count(*) FROM audit_events WHERE event='UPLOADED'") == 0
    assert not list(media.UPLOAD_DIR.glob('*'))


def test_stale_revision_rejected_before_decoder(e, monkeypatch):
    c, a, d, r = e
    f = create(c, d, [notebook(2)])
    lid = f['lines'][0]['id']
    assert c.patch(f'/api/v3/donations/{f["id"]}', headers=d,
                   json={'lines': [notebook(5)]}).status_code == 200
    def no_decode(*args):
        pytest.fail('stale request reached decoder')
    monkeypatch.setattr(media, 'verify_image', no_decode)
    res = c.post(f'/api/v3/donations/{f["id"]}/lines/{lid}/images', headers=d,
                 files={'file': ('x.png', png(), 'image/png')},
                 data={'consent':'true', 'expected_revision':str(f['revision'])})
    assert res.status_code == 409, res.text
    assert count('SELECT count(*) FROM donation_images') == 0
    assert not list(media.UPLOAD_DIR.glob('*'))


def test_shared_decoder_unavailable_preserves_503(e, monkeypatch):
    c, a, d, r = e
    f = create(c, d, [notebook(2)])
    def unavailable(*args):
        raise ReviewError(503, 'IMAGE_DECODER_UNAVAILABLE', 'decoder unavailable')
    monkeypatch.setattr(media, 'verify_evidence_bytes', unavailable)
    res = upload(c, d, f['id'], f['lines'][0]['id'], png())
    assert res.status_code == 503, res.text
    assert count('SELECT count(*) FROM donation_images') == 0
    assert not list(media.UPLOAD_DIR.glob('*'))


def test_create_and_cancel_audit_authoritative_once(e):
    from app.v3 import database as db
    import json
    c, a, d, r = e
    f = create(c, d, [notebook(2)])
    me = c.get('/api/v3/auth/me', headers=d).json()['id']
    cancel_path = f'/api/v3/donations/{f["id"]}/cancel'
    assert c.post(cancel_path, headers=r).status_code == 403
    assert c.post(cancel_path, headers=d).status_code == 200
    assert c.post(cancel_path, headers=d).status_code == 409
    with db.get_db() as conn:
        events = conn.execute("SELECT actor_id,event,detail_json FROM audit_events WHERE entity_type='donation_form' AND entity_id=? ORDER BY id", (f['id'],)).fetchall()
        assert [(x['actor_id'], x['event']) for x in events] == [(me, 'CREATED'), (me, 'CANCELLED')]
        assert json.loads(events[0]['detail_json']) == {'revision': 1, 'line_count': 1}
        assert json.loads(events[1]['detail_json']) == {'revision': 1, 'from_status': 'DRAFT'}
        assert conn.execute('SELECT status FROM donation_forms WHERE id=?', (f['id'],)).fetchone()[0] == 'CANCELLED'


def test_cancel_audit_failure_rolls_back(e, monkeypatch):
    from app.v3 import donation_service as dsvc, database as db
    c, a, d, r = e
    f = create(c, d, [notebook(2)])
    original = dsvc.audit
    def fail_cancel(conn, actor_id, entity_type, entity_id, event, detail=None):
        if event == 'CANCELLED':
            raise RuntimeError('synthetic audit failure')
        return original(conn, actor_id, entity_type, entity_id, event, detail)
    monkeypatch.setattr(dsvc, 'audit', fail_cancel)
    res = c.post(f'/api/v3/donations/{f["id"]}/cancel', headers=d)
    assert res.status_code == 500
    assert c.get(f'/api/v3/donations/{f["id"]}', headers=d).json()['status'] == 'DRAFT'
    assert count("SELECT count(*) FROM audit_events WHERE event='CANCELLED'") == 0
