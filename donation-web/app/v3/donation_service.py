"""G3 donor draft service (G3-01).

All functions receive the caller's connection and never commit. Router owns the transaction.
AI submit, image upload and approval are NOT here (G3-02/03, G6).
"""
import json
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo
from app.v3 import donation_media as media
from app.v3.contracts import Assessment, DonationIn, DonationOut, DonationLineOut
from app.v3.catalog import BY_ID, catalog_drift, validate_attributes, read_catalog_sync_status, read_intake_expiry_days  # drift check shared with G6
from app.v3.service_errors import ServiceError, StaleSubmit
from app.v3.verification import FUNCTIONAL_SAFETY_FIELDS  # one safety list shared with G6 (R2-04)

EDITABLE_STATUSES = ('DRAFT', 'NEEDS_REVIEW')


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%S.%fZ')


VN_TZ = ZoneInfo('Asia/Ho_Chi_Minh')
FOOD_CATEGORIES = ('PACKAGED_FOOD', 'BEVERAGE')
# R2-01: sealed / complete_pair are decided per item by catalog `required` (same rule G6 uses),
# not by category. Category OTHER mixes hygiene items (sealed required) with blankets etc. (not required).
FUNCTIONAL_FLAGS = tuple(sorted(FUNCTIONAL_SAFETY_FIELDS))


def _runtime_policy(conn):
    from app.v3.phase2.runtime import runtime_loader
    loader = runtime_loader()
    if loader is None:
        return None
    from app.v3.phase2.db_phase2 import verify_phase2_active
    return verify_phase2_active(conn, policy_loader=loader)['g5_policy']


def _check_catalog_active(conn, lines) -> None:
    policy = _runtime_policy(conn)
    # R1-01: the Python seed can differ from the DB; the DB flag decides.
    for line in lines:
        row = conn.execute('SELECT active FROM item_types WHERE id=?', (line.item_type_id,)).fetchone()
        if row is None or row['active'] != 1:
            raise ServiceError(422, f'Item type {line.item_type_id} is not active')
        if policy is not None:
            from app.v3.phase2.g5 import attribute_violations
            violations = attribute_violations(line.item_type_id, line.subtype, line.attributes, supply=True, policy=policy)
            if violations:
                raise ServiceError(422, 'Vi phạm quy tắc Phase 2: ' + ', '.join(violations))


def _hard_violations(conn, form_id: int) -> list[str]:
    """Hard rules re-read from the stored rows at submit: the catalog may have changed since the draft was saved."""
    today = datetime.now(VN_TZ).date()
    problems: list[str] = []
    policy = _runtime_policy(conn)
    try:
        expiry_buffer = read_intake_expiry_days(conn)
    except (ValueError, TypeError):
        return ['Invalid min_expiry_days configuration']
    if not read_catalog_sync_status(conn)['definition_in_sync']:
        problems.append('catalog definitions out of sync')
    rows = conn.execute(
        'SELECT dl.line_order, dl.item_type_id, dl.subtype, dl.attributes_json, dl.expiry_date, dl.condition, '
        'it.active, it.category, it.definition_json '
        'FROM donation_lines dl JOIN item_types it ON it.id=dl.item_type_id '
        'WHERE dl.donation_id=? ORDER BY dl.line_order', (form_id,)).fetchall()
    for r in rows:
        n = r['line_order']
        if r['active'] != 1:
            problems.append(f'line {n} uses an inactive item type')
            continue
        drift = catalog_drift(conn, r['item_type_id'])
        if drift:
            problems.append(f'line {n}: {drift}')
            continue
        seed = BY_ID[r['item_type_id']]
        attrs = json.loads(r['attributes_json'])
        try:
            validate_attributes(r['item_type_id'], r['subtype'], attrs, supply=True)
            if policy is not None:
                from app.v3.phase2.g5 import attribute_violations
                violations = attribute_violations(r['item_type_id'], r['subtype'], attrs, supply=True, policy=policy)
                if violations: raise ValueError(', '.join(violations))
        except ValueError as exc:
            problems.append(f'line {n}: {exc}')
            continue
        if r['condition'] == 'UNUSABLE':
            problems.append(f'line {n}: UNUSABLE items cannot be submitted for stock')
        elif r['category'] in FOOD_CATEGORIES and r['condition'] != 'GOOD':
            problems.append(f'line {n}: food and drink must be condition GOOD')
        expiry = r['expiry_date']
        if r['category'] in FOOD_CATEGORIES and expiry is None:
            problems.append(f'line {n}: expiry date is required for food and drink')
        buffer_days = expiry_buffer if r['category'] in FOOD_CATEGORIES else 0
        if expiry is not None and date.fromisoformat(expiry) < today + timedelta(days=buffer_days):
            problems.append(f'line {n}: item is expired or below minimum expiry buffer')
        if 'sealed' in seed['required'] and attrs.get('sealed') != 'YES':
            problems.append(f'line {n}: item must be sealed in original packaging')
        if 'complete_pair' in seed['required'] and attrs.get('complete_pair') != 'YES':
            problems.append(f'line {n}: pair is incomplete')
        # R2-04: fail closed. A safety field the item defines must be present and YES (unknown is not YES).
        for flag in FUNCTIONAL_FLAGS:
            if flag in seed['attributes'] and attrs.get(flag) != 'YES':
                problems.append(f'line {n}: {flag} is not YES')
    return problems


def _insert_lines(conn, form_id: int, payload: DonationIn) -> None:
    _check_catalog_active(conn, payload.lines)
    for order, line in enumerate(payload.lines, start=1):
        conn.execute(
            'INSERT INTO donation_lines(donation_id,line_order,item_type_id,subtype,attributes_json,'
            'condition,expiry_date,quantity) VALUES(?,?,?,?,?,?,?,?)',
            (form_id, order, line.item_type_id, line.subtype,
             json.dumps(line.attributes, ensure_ascii=False, sort_keys=True),
             line.condition, line.expiry_date, line.quantity),
        )


def load_form(conn, form_id: int, owner_id: int | None = None):
    """Return the form row. owner_id=None means no owner filter (Admin use only)."""
    if owner_id is None:
        row = conn.execute('SELECT * FROM donation_forms WHERE id=?', (form_id,)).fetchone()
    else:
        # Foreign owner gets 404, not 403, to avoid leaking existence (ADR10 proposal).
        row = conn.execute('SELECT * FROM donation_forms WHERE id=? AND donor_id=?',
                           (form_id, owner_id)).fetchone()
    if row is None:
        raise ServiceError(404, 'Donation form not found')
    return row


def create_draft(conn, donor_id: int, payload: DonationIn) -> int:
    now = utc_now()
    cur = conn.execute(
        "INSERT INTO donation_forms(donor_id,status,revision,created_at,updated_at) "
        "VALUES(?,'DRAFT',1,?,?)",
        (donor_id, now, now),
    )
    form_id = cur.lastrowid
    _insert_lines(conn, form_id, payload)
    audit(conn, donor_id, 'donation_form', form_id, 'CREATED', {'revision': 1, 'line_count': len(payload.lines)})
    return form_id


def revise_draft(conn, donor_id: int, form_id: int, payload: DonationIn) -> None:
    row = load_form(conn, form_id, donor_id)
    if row['status'] not in EDITABLE_STATUSES:
        raise ServiceError(409, f"Form in status {row['status']} cannot be edited")
    old_lines = conn.execute('SELECT * FROM donation_lines WHERE donation_id=? ORDER BY line_order', (form_id,)).fetchall()
    _check_catalog_active(conn, payload.lines)
    # G3-R1-03: lines are updated in place by line_order so line ids and photos of earlier revisions are
    # kept (history is never deleted). Photos of an older revision are not reused: submit and image_ids
    # only look at the current revision, so the donor uploads fresh evidence for the new content.
    for extra in old_lines[len(payload.lines):]:
        if conn.execute('SELECT 1 FROM donation_images WHERE donation_line_id=? LIMIT 1', (extra['id'],)).fetchone():
            raise ServiceError(409, f"Line {extra['line_order']} has photos and cannot be removed; keep it or cancel the form")
    before = [{'line_order': r['line_order'], 'item_type_id': r['item_type_id'], 'subtype': r['subtype'],
               'attributes': json.loads(r['attributes_json']), 'quantity': r['quantity'],
               'condition': r['condition'], 'expiry_date': r['expiry_date']} for r in old_lines]
    now = utc_now()
    for order, line in enumerate(payload.lines, start=1):
        args = (line.item_type_id, line.subtype, json.dumps(line.attributes, ensure_ascii=False, sort_keys=True),
                line.condition, line.expiry_date, line.quantity)
        if order <= len(old_lines):
            conn.execute('UPDATE donation_lines SET item_type_id=?,subtype=?,attributes_json=?,condition=?,'
                         'expiry_date=?,quantity=?,updated_at=? WHERE id=?', (*args, now, old_lines[order - 1]['id']))
        else:
            conn.execute('INSERT INTO donation_lines(donation_id,line_order,item_type_id,subtype,attributes_json,'
                         'condition,expiry_date,quantity) VALUES(?,?,?,?,?,?,?,?)', (form_id, order, *args))
    for extra in old_lines[len(payload.lines):]:
        conn.execute('DELETE FROM donation_lines WHERE id=?', (extra['id'],))
    conn.execute('UPDATE donation_forms SET revision=revision+1, updated_at=? WHERE id=?', (now, form_id))
    audit(conn, donor_id, 'donation_form', form_id, 'REVISED', {'from_revision': row['revision'], 'before': before})


def cancel_draft(conn, donor_id: int, form_id: int) -> None:
    row = load_form(conn, form_id, donor_id)
    # Donor may cancel any state it may also edit. Sent/approved forms need a policy decision (ADR08).
    if row['status'] not in EDITABLE_STATUSES:
        raise ServiceError(409, f"Only DRAFT or NEEDS_REVIEW forms can be cancelled, got {row['status']}")
    conn.execute("UPDATE donation_forms SET status='CANCELLED', updated_at=? WHERE id=?",
                 (utc_now(), form_id))
    audit(conn, donor_id, 'donation_form', form_id, 'CANCELLED',
          {'revision': row['revision'], 'from_status': row['status']})


def to_out(conn, row) -> DonationOut:
    lines = conn.execute(
        'SELECT * FROM donation_lines WHERE donation_id=? ORDER BY line_order', (row['id'],)).fetchall()
    out_lines = []
    for ln in lines:
        image_ids = [r['id'] for r in conn.execute(
            'SELECT id FROM donation_images WHERE donation_line_id=? AND revision=? ORDER BY id',
            (ln['id'], row['revision']))]
        out_lines.append(DonationLineOut(
            id=ln['id'], line_order=ln['line_order'], item_type_id=ln['item_type_id'],
            subtype=ln['subtype'], attributes=json.loads(ln['attributes_json']),
            quantity=ln['quantity'], condition=ln['condition'], expiry_date=ln['expiry_date'],
            approved_quantity=ln['approved_quantity'], image_ids=image_ids,
        ))
    return DonationOut(
        id=row['id'], status=row['status'], revision=row['revision'],
        created_at=row['created_at'], updated_at=row['updated_at'],
        approved_at=row['approved_at'], lines=out_lines,
    )


def list_forms(conn, donor_id: int) -> list[DonationOut]:
    rows = conn.execute('SELECT * FROM donation_forms WHERE donor_id=? ORDER BY id', (donor_id,)).fetchall()
    return [to_out(conn, r) for r in rows]


def audit(conn, actor_id: int | None, entity_type: str, entity_id: int, event: str, detail: dict | None = None) -> None:
    conn.execute(
        'INSERT INTO audit_events(actor_id,entity_type,entity_id,event,detail_json) VALUES(?,?,?,?,?)',
        (actor_id, entity_type, entity_id, event, json.dumps(detail or {}, ensure_ascii=False)))


def _require_line(conn, form_id: int, line_id: int):
    line = conn.execute('SELECT id FROM donation_lines WHERE id=? AND donation_id=?', (line_id, form_id)).fetchone()
    if line is None:
        raise ServiceError(404, 'Donation line not found')


def precheck_image(conn, donor_id: int, form_id: int, line_id: int) -> int:
    """Checks that need no write. Returns the form's current revision."""
    row = load_form(conn, form_id, donor_id)
    if row['status'] not in EDITABLE_STATUSES:
        raise ServiceError(409, f"Form in status {row['status']} cannot accept photos")
    _require_line(conn, form_id, line_id)
    count = conn.execute('SELECT count(*) FROM donation_images WHERE donation_line_id=? AND revision=?',
                         (line_id, row['revision'])).fetchone()[0]
    if count >= media.MAX_IMAGES_PER_LINE:
        raise ServiceError(409, f'Line already has {media.MAX_IMAGES_PER_LINE} photos at this revision')
    return row['revision']


def add_image(conn, donor_id: int, form_id: int, line_id: int, mime: str, byte_size: int,
              sha256: str, storage_key: str, expected_revision: int | None = None) -> int:
    """Runs in the caller's write transaction. R2-02: the revision the photo was prepared for must still be
    current, otherwise the photo would be attached to a newer revision it was never checked against."""
    revision = precheck_image(conn, donor_id, form_id, line_id)
    if expected_revision is not None and revision != expected_revision:
        raise ServiceError(409, 'Form was revised while the photo was uploading; please upload it again')
    cur = conn.execute(
        'INSERT INTO donation_images(donation_line_id,revision,storage_key,mime_type,byte_size,sha256,created_at) '
        'VALUES(?,?,?,?,?,?,?)',
        (line_id, revision, storage_key, mime, byte_size, sha256, utc_now()))
    audit(conn, donor_id, 'donation_image', cur.lastrowid, 'UPLOADED',
          {'form_id': form_id, 'line_id': line_id, 'revision': revision, 'byte_size': byte_size})
    return cur.lastrowid


def get_image_row(conn, user_id: int, is_admin: bool, form_id: int, line_id: int, image_id: int):
    if is_admin:
        load_form(conn, form_id)
    else:
        load_form(conn, form_id, user_id)
    row = conn.execute(
        'SELECT di.* FROM donation_images di JOIN donation_lines dl ON dl.id=di.donation_line_id '
        'WHERE di.id=? AND dl.id=? AND dl.donation_id=?', (image_id, line_id, form_id)).fetchone()
    if row is None:
        raise ServiceError(404, 'Image not found')
    return row


def _evidence_paths(conn, form_id: int, revision: int) -> list[str]:
    """Photos of the given revision: count per line, file present, hash unchanged (R1-02). Returns paths."""
    lines = conn.execute('SELECT id, line_order FROM donation_lines WHERE donation_id=? ORDER BY line_order',
                         (form_id,)).fetchall()
    paths: list[str] = []
    for ln in lines:
        stored = conn.execute(
            'SELECT storage_key, sha256 FROM donation_images WHERE donation_line_id=? AND revision=? ORDER BY id',
            (ln['id'], revision)).fetchall()
        if not (media.MIN_IMAGES_PER_LINE <= len(stored) <= media.MAX_IMAGES_PER_LINE):
            raise ServiceError(422, f"Line {ln['line_order']} needs "
                                    f"{media.MIN_IMAGES_PER_LINE}-{media.MAX_IMAGES_PER_LINE} photos at revision {revision}")
        for r in stored:
            media.verify_stored(r['storage_key'], r['sha256'])
        paths.extend(str(media.path_for(r['storage_key'])) for r in stored)
    return paths


def begin_submit(conn, donor_id: int, form_id: int):
    """Hard checks, then mark PENDING_AI. Returns (revision, form snapshot, image paths).
    The caller commits, then calls AI outside any write transaction."""
    row = load_form(conn, form_id, donor_id)
    if row['status'] == 'PENDING_AI' and _is_stale(row['updated_at']):
        pass  # an earlier attempt stopped mid-way (process died); allow a fresh attempt
    elif row['status'] not in EDITABLE_STATUSES:
        raise ServiceError(409, f"Form in status {row['status']} cannot be submitted")
    lines = conn.execute('SELECT id, line_order FROM donation_lines WHERE donation_id=? ORDER BY line_order',
                         (form_id,)).fetchall()
    if not lines:
        raise ServiceError(422, 'Form has no lines')
    # G3-01 / R1-01: hard rules are re-read from the stored rows, before any photo or AI step.
    problems = _hard_violations(conn, form_id)
    if problems:
        raise ServiceError(422, 'Form cannot be submitted: ' + '; '.join(problems[:5]))
    paths = _evidence_paths(conn, form_id, row['revision'])
    attempt = utc_now()  # this attempt's token; only the attempt holding it may finish or release
    conn.execute("UPDATE donation_forms SET status='PENDING_AI', updated_at=? WHERE id=?", (attempt, form_id))
    audit(conn, donor_id, 'donation_form', form_id, 'SUBMIT_STARTED', {'revision': row['revision']})
    fresh = load_form(conn, form_id, donor_id)
    return row['revision'], to_out(conn, fresh), paths, attempt


def finish_submit(conn, donor_id: int, form_id: int, revision: int, assessment: Assessment,
                  provider: str, model: str, attempt: str) -> DonationOut:
    """Record the AI result for the revision that was sent. Donor forms always go to Admin review."""
    row = load_form(conn, form_id, donor_id)
    if row['status'] != 'PENDING_AI' or row['revision'] != revision or row['updated_at'] != attempt:
        raise ServiceError(409, 'Form changed or was resubmitted during AI assessment')
    # Re-check what the AI looked at: the catalog or the photos may have changed while the call ran.
    try:
        problems = _hard_violations(conn, form_id)
        if not problems:
            _evidence_paths(conn, form_id, revision)
    except ServiceError as exc:
        problems = [exc.message]
    if problems:
        raise StaleSubmit(409, 'Evidence or catalog changed during AI assessment; result discarded: '
                          + '; '.join(problems[:3]))
    conn.execute(
        'INSERT INTO ai_assessments(donation_id,revision,status,provider,model,result_json,created_at) '
        'VALUES(?,?,?,?,?,?,?)',
        (form_id, revision, assessment.status, provider, model, assessment.model_dump_json(), utc_now()))
    conn.execute("UPDATE donation_forms SET status='PENDING_REVIEW', updated_at=? WHERE id=?", (utc_now(), form_id))
    audit(conn, donor_id, 'donation_form', form_id, 'AI_ASSESSED',
          {'revision': revision, 'ai_status': assessment.status})
    return to_out(conn, load_form(conn, form_id, donor_id))


STALE_AI_SECONDS = 300  # a PENDING_AI form older than this is treated as abandoned


def _parse_aware_timestamp(updated_at: str) -> datetime:
    try:
        started = datetime.fromisoformat(updated_at.replace('Z', '+00:00'))
        if started.tzinfo is None: raise ValueError('timezone required')
    except (AttributeError, TypeError, ValueError) as exc:
        raise ServiceError(409, 'Invalid donation timestamp; reconciliation required') from exc
    return started


def _is_stale(updated_at: str) -> bool:
    return (datetime.now(timezone.utc) - _parse_aware_timestamp(updated_at)).total_seconds() > STALE_AI_SECONDS


def release_submit(conn, donor_id: int, form_id: int, attempt: str) -> None:
    """Called when an attempt failed unexpectedly after PENDING_AI. Returns the form to editable state
    so the donor is not stuck. Does nothing if a newer attempt already owns the form."""
    row = load_form(conn, form_id, donor_id)
    if row['status'] == 'PENDING_AI' and row['updated_at'] == attempt:
        conn.execute("UPDATE donation_forms SET status='NEEDS_REVIEW', updated_at=? WHERE id=?", (utc_now(), form_id))
        audit(conn, donor_id, 'donation_form', form_id, 'SUBMIT_RELEASED', {})


PURGE_AFTER_DAYS = 30


def purge_expired_images(conn, days: int = PURGE_AFTER_DAYS, now: datetime | None = None) -> list[str]:
    """Delete image rows of REJECTED/CANCELLED forms older than `days`. Returns storage keys so the caller
    removes the files AFTER the transaction commits (files are not part of the DB rollback)."""
    cutoff = ((now or datetime.now(timezone.utc)) - timedelta(days=days)).strftime('%Y-%m-%dT%H:%M:%S.%fZ')
    rows = conn.execute(
        "SELECT di.id, di.storage_key, df.id AS form_id FROM donation_images di "
        "JOIN donation_lines dl ON dl.id=di.donation_line_id "
        "JOIN donation_forms df ON df.id=dl.donation_id "
        "WHERE df.status IN ('REJECTED','CANCELLED') AND df.updated_at < ?", (cutoff,)).fetchall()
    keys = []
    for r in rows:
        conn.execute('DELETE FROM donation_images WHERE id=?', (r['id'],))
        audit(conn, None, 'donation_image', r['id'], 'IMAGE_PURGED', {'form_id': r['form_id']})
        keys.append(r['storage_key'])
    return keys


def reconcile_stuck_submits(conn, older_than_seconds: int = STALE_AI_SECONDS) -> list[int]:
    """Return PENDING_AI forms abandoned for longer than the window to NEEDS_REVIEW (donor can resubmit).
    Safe to run repeatedly; never passes a form and never writes an assessment."""
    cutoff = datetime.now(timezone.utc) - timedelta(seconds=older_than_seconds)
    ids = []
    for row in conn.execute("SELECT id, updated_at FROM donation_forms WHERE status='PENDING_AI'"):
        try:
            if _parse_aware_timestamp(row['updated_at']) < cutoff:
                ids.append(row['id'])
        except ServiceError:
            # Corrupt timestamps need explicit reconciliation; no guessing.
            continue
    for fid in ids:
        conn.execute("UPDATE donation_forms SET status='NEEDS_REVIEW', updated_at=? WHERE id=?", (utc_now(), fid))
        audit(conn, None, 'donation_form', fid, 'SUBMIT_RECONCILED', {})
    return ids
