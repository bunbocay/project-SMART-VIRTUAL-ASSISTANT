"""G4 Request CRUD, Submit/AI flow, Exception Queue, Cancel, and Queue service."""
import inspect
import json
import os
from datetime import datetime, timedelta, timezone
from sqlite3 import Connection
from typing import Callable
from fastapi import HTTPException
from app.v3.catalog import read_catalog_sync_status, validate_request_requirements
from app.v3.contracts import (
    Assessment,
    Demand,
    RequestIn,
    RequestLineOut,
    RequestOut,
    ReviewIn,
)
from app.v3.phase2 import CONTRACT_VERSION, SCHEMA_VERSION as PHASE2_SCHEMA_VERSION
from app.v3.ports import AIService
from app.v3.token_service import (
    hold_tokens,
    release_tokens,
    settle_tokens,
    validate_request_ready_for_approval,
)

def _parse_timeout_seconds(raw: str | None, default: int = 120) -> int:
    if raw is None or not raw.strip():
        return default
    try:
        val = int(raw)
    except ValueError as exc:
        raise HTTPException(500, 'Invalid AI_SUBMIT_TIMEOUT_SECONDS configuration') from exc
    if val <= 0:
        raise HTTPException(500, 'AI_SUBMIT_TIMEOUT_SECONDS must be positive')
    return val


AI_SUBMIT_TIMEOUT_SECONDS = _parse_timeout_seconds(os.getenv('AI_SUBMIT_TIMEOUT_SECONDS'), 120)


class StalePendingRecoveryRequired(HTTPException):
    """Raised when a stale PENDING_AI retry fails hard/policy checks and must recover to NEEDS_REVIEW."""

    def __init__(self, status_code: int, detail: str, *, revision: int, attempt_at: str, reason: str):
        super().__init__(status_code=status_code, detail=detail)
        self.revision = revision
        self.attempt_at = attempt_at
        self.reason = reason


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%S.%fZ')


def _parse_utc(ts: str) -> datetime:
    try:
        dt = datetime.fromisoformat(ts.replace('Z', '+00:00'))
    except (TypeError, ValueError) as exc:
        raise HTTPException(409, 'Invalid request timestamp') from exc
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


def _next_attempt_timestamp(previous_ts: str | None = None) -> str:
    now_dt = datetime.now(timezone.utc)
    now = now_dt.strftime('%Y-%m-%dT%H:%M:%S.%fZ')
    if previous_ts is not None and now == previous_ts:
        now = (now_dt + timedelta(microseconds=1)).strftime('%Y-%m-%dT%H:%M:%S.%fZ')
    return now


def _record_audit(
    conn: Connection,
    actor_id: int | None,
    entity_type: str,
    entity_id: int,
    event: str,
    detail: dict,
) -> None:
    conn.execute(
        '''
        INSERT INTO audit_events(actor_id, entity_type, entity_id, event, detail_json)
        VALUES(?,?,?,?,?)
        ''',
        (actor_id, entity_type, entity_id, event, json.dumps(detail, ensure_ascii=False)),
    )


def _build_line_out(row) -> RequestLineOut:
    return RequestLineOut(
        id=row['id'],
        line_order=row['line_order'],
        item_type_id=row['item_type_id'],
        subtype=row['subtype'],
        requirements=json.loads(row['requirements_json']),
        quantity=row['quantity'],
        min_condition=row['min_condition'],
        approved_quantity=row['approved_quantity'],
        token_cost=row['token_cost'],
        reserved_quantity=row['reserved_quantity'],
        received_quantity=row['received_quantity'],
        remaining_quantity=row['remaining_quantity'],
    )


def _fetch_request_out(conn: Connection, form_row) -> RequestOut:
    lines = conn.execute(
        'SELECT * FROM v_request_quantities WHERE request_id=? ORDER BY line_order, id',
        (form_row['id'],),
    ).fetchall()
    return RequestOut(
        id=form_row['id'],
        purpose=form_row['purpose'],
        status=form_row['status'],
        revision=form_row['revision'],
        created_at=form_row['created_at'],
        updated_at=form_row['updated_at'],
        approved_at=form_row['approved_at'],
        lines=[_build_line_out(row) for row in lines],
    )


def _get_owned_form(conn: Connection, recipient_id: int, form_id: int):
    row = conn.execute('SELECT * FROM request_forms WHERE id=?', (form_id,)).fetchone()
    if row is None or row['recipient_id'] != recipient_id:
        raise HTTPException(404, 'Request form not found')
    return row


def resolve_effective_phase2_policy(conn: Connection, *, phase2_policy_loader: Callable | None = None):
    """V3 compatibility, or one strict V4 guard. Never accept a dictionary as policy."""
    version = conn.execute('PRAGMA user_version').fetchone()[0]
    has_meta = conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='p2_meta'").fetchone()
    if version == 3 and not has_meta:
        return None
    from app.v3.phase2.db_phase2 import verify_phase2_active
    from app.v3.phase2.errors import Phase2Error
    try:
        return verify_phase2_active(conn, policy_loader=phase2_policy_loader)['g5_policy']
    except Phase2Error as exc:
        raise HTTPException(409, f'{exc.code}: {exc.message}') from exc


def validate_phase2_request_line_rules(item_type_id, subtype, reqs, *, signed_policy=None):
    if signed_policy is None:
        return
    from app.v3.phase2.g5 import G5Policy, attribute_violations
    if not isinstance(signed_policy, G5Policy):
        raise ValueError('Invalid trusted Phase 2 policy')
    violations = attribute_violations(item_type_id, subtype, reqs, supply=False, policy=signed_policy)
    if violations:
        raise ValueError('Vi phạm quy tắc thuộc tính Phase 2: ' + ', '.join(violations))


def _validate_lines_hard_rules(
    conn: Connection,
    lines,
    *,
    phase2_policy_loader: Callable | None = None,
) -> None:
    if not read_catalog_sync_status(conn)['definition_in_sync']:
        raise HTTPException(409, 'CATALOG_DRIFT: canonical item definitions out of sync')
    if not lines:
        raise HTTPException(422, 'Request must have at least one line')
    signed_policy = resolve_effective_phase2_policy(conn, phase2_policy_loader=phase2_policy_loader)
    for line in lines:
        item = conn.execute(
            'SELECT id, active FROM item_types WHERE id=?',
            (line['item_type_id'],),
        ).fetchone()
        if item is None or item['active'] != 1:
            raise HTTPException(422, f"Item type {line['item_type_id']} is unavailable")
        try:
            reqs = json.loads(line['requirements_json'])
            validate_request_requirements(line['item_type_id'], line['subtype'], reqs)
            validate_phase2_request_line_rules(
                line['item_type_id'], line['subtype'], reqs, signed_policy=signed_policy
            )
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc


def _prepare_lines_rows(
    conn: Connection,
    payload: RequestIn,
    *,
    phase2_policy_loader: Callable | None = None,
) -> list[tuple]:
    signed_policy = resolve_effective_phase2_policy(conn, phase2_policy_loader=phase2_policy_loader)
    rows: list[tuple] = []
    for idx, line in enumerate(payload.lines, start=1):
        try:
            validate_phase2_request_line_rules(
                line.item_type_id, line.subtype, line.requirements, signed_policy=signed_policy
            )
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        item = conn.execute(
            'SELECT id, token_cost, active FROM item_types WHERE id=?',
            (line.item_type_id,),
        ).fetchone()
        if item is None or item['active'] != 1:
            raise HTTPException(422, f'Item type {line.item_type_id} is unavailable')
        rows.append(
            (
                idx,
                line.item_type_id,
                line.subtype,
                json.dumps(line.requirements, ensure_ascii=False),
                line.min_condition,
                line.quantity,
                item['token_cost'],
            )
        )
    return rows


def _insert_prepared_lines(conn: Connection, request_id: int, prepared: list[tuple], now: str) -> None:
    for idx, item_type_id, subtype, req_json, min_cond, qty, cost in prepared:
        conn.execute(
            '''
            INSERT INTO request_lines(
                request_id, line_order, item_type_id, subtype, requirements_json,
                min_condition, quantity, approved_quantity, cancelled_quantity,
                token_cost, created_at, updated_at
            ) VALUES(?,?,?,?,?,?,?,0,0,?,?,?)
            ''',
            (request_id, idx, item_type_id, subtype, req_json, min_cond, qty, cost, now, now),
        )


def create_request(
    conn: Connection,
    recipient_id: int,
    payload: RequestIn,
    *,
    phase2_policy_loader: Callable | None = None,
) -> RequestOut:
    purpose = payload.purpose.strip()
    if not purpose:
        raise HTTPException(422, 'Purpose is required')
    prepared = _prepare_lines_rows(conn, payload, phase2_policy_loader=phase2_policy_loader)
    now = utc_now()
    request_id = conn.execute(
        '''
        INSERT INTO request_forms(recipient_id, purpose, status, revision, created_at, updated_at)
        VALUES(?,?,'DRAFT',1,?,?)
        ''',
        (recipient_id, purpose, now, now),
    ).lastrowid
    _insert_prepared_lines(conn, request_id, prepared, now)
    form = conn.execute('SELECT * FROM request_forms WHERE id=?', (request_id,)).fetchone()
    return _fetch_request_out(conn, form)


def list_requests(conn: Connection, recipient_id: int) -> list[RequestOut]:
    forms = conn.execute(
        'SELECT * FROM request_forms WHERE recipient_id=? ORDER BY id DESC',
        (recipient_id,),
    ).fetchall()
    return [_fetch_request_out(conn, form) for form in forms]


def get_request(conn: Connection, recipient_id: int, form_id: int) -> RequestOut:
    form = _get_owned_form(conn, recipient_id, form_id)
    return _fetch_request_out(conn, form)


def revise_request(
    conn: Connection,
    recipient_id: int,
    form_id: int,
    payload: RequestIn,
    *,
    phase2_policy_loader: Callable | None = None,
) -> RequestOut:
    purpose = payload.purpose.strip()
    if not purpose:
        raise HTTPException(422, 'Purpose is required')
    form = _get_owned_form(conn, recipient_id, form_id)
    if form['status'] not in ('DRAFT', 'NEEDS_REVIEW'):
        raise HTTPException(409, f"Cannot revise request in status {form['status']}")

    old_lines = conn.execute(
        'SELECT l.id, COALESCE(h.held, 0) AS held FROM request_lines l LEFT JOIN v_token_held h ON h.request_line_id = l.id WHERE l.request_id=?',
        (form_id,),
    ).fetchall()
    has_events = conn.execute(
        '''
        SELECT 1 FROM token_events e
        JOIN request_lines l ON l.id = e.request_line_id
        WHERE l.request_id = ?
        LIMIT 1
        ''',
        (form_id,),
    ).fetchone()
    if has_events is not None:
        # Release any held tokens on old lines before replacing?
        # token_events has FK to request_lines, so we cannot DELETE old lines if token_events reference them.
        # Until revision-line preservation is needed, fail closed if ledger entries exist.
        held_total = sum(r['held'] for r in old_lines)
        raise HTTPException(
            409,
            f'Cannot replace lines with existing token ledger entries (held={held_total}); cancel and create a new request',
        )

    prepared = _prepare_lines_rows(conn, payload, phase2_policy_loader=phase2_policy_loader)
    now = utc_now()
    next_revision = form['revision'] + 1 if form['status'] == 'NEEDS_REVIEW' else form['revision']
    conn.execute(
        '''
        UPDATE request_forms
        SET purpose=?, status='DRAFT', revision=?, updated_at=?
        WHERE id=?
        ''',
        (purpose, next_revision, now, form_id),
    )
    conn.execute('DELETE FROM request_lines WHERE request_id=?', (form_id,))
    _insert_prepared_lines(conn, form_id, prepared, now)
    updated = conn.execute('SELECT * FROM request_forms WHERE id=?', (form_id,)).fetchone()
    return _fetch_request_out(conn, updated)


def prepare_submit(
    conn: Connection,
    recipient_id: int,
    form_id: int,
    *,
    timeout_seconds: int | None = None,
    phase2_policy_loader: Callable | None = None,
) -> RequestOut:
    """Validate hard rules, hold quota atomically, and transition DRAFT -> PENDING_AI (or recover stale PENDING_AI)."""
    form = _get_owned_form(conn, recipient_id, form_id)
    lines = conn.execute(
        'SELECT * FROM request_lines WHERE request_id=? ORDER BY line_order, id',
        (form_id,),
    ).fetchall()
    timeout = AI_SUBMIT_TIMEOUT_SECONDS if timeout_seconds is None else timeout_seconds
    if type(timeout) is not int or timeout <= 0:
        raise HTTPException(422, 'Submit timeout must be a positive integer')

    if form['status'] == 'DRAFT':
        _validate_lines_hard_rules(conn, lines, phase2_policy_loader=phase2_policy_loader)
        now = _next_attempt_timestamp(form['updated_at'])
        for line in lines:
            item_row = conn.execute(
                'SELECT token_cost FROM item_types WHERE id=?',
                (line['item_type_id'],),
            ).fetchone()
            if item_row is not None and item_row['token_cost'] != line['token_cost']:
                conn.execute(
                    'UPDATE request_lines SET token_cost=?, updated_at=? WHERE id=?',
                    (item_row['token_cost'], now, line['id']),
                )
        hold_tokens(conn, form_id)
        cur = conn.execute(
            "UPDATE request_forms SET status='PENDING_AI', updated_at=? WHERE id=? AND status='DRAFT' AND revision=?",
            (now, form_id, form['revision']),
        )
        if cur.rowcount != 1:
            raise HTTPException(409, 'Request state changed concurrently during submit')
        _record_audit(
            conn,
            recipient_id,
            'request_form',
            form_id,
            'REQUEST_SUBMITTED',
            {'revision': form['revision'], 'attempt_at': now},
        )
    elif form['status'] == 'PENDING_AI':
        elapsed = (datetime.now(timezone.utc) - _parse_utc(form['updated_at'])).total_seconds()
        if elapsed < timeout:
            raise HTTPException(409, f"Only DRAFT requests can be submitted (current: {form['status']})")
        try:
            _validate_lines_hard_rules(conn, lines, phase2_policy_loader=phase2_policy_loader)
            # Do not mutate token_cost on stale retry: HOLD already locked cost on this revision.
            hold_tokens(conn, form_id)
        except HTTPException as exc:
            raise StalePendingRecoveryRequired(
                exc.status_code,
                str(exc.detail),
                revision=form['revision'],
                attempt_at=form['updated_at'],
                reason=f'Stale retry blocked: {exc.detail}',
            ) from exc
        now = _next_attempt_timestamp(form['updated_at'])
        cur = conn.execute(
            "UPDATE request_forms SET updated_at=? WHERE id=? AND status='PENDING_AI' AND revision=? AND updated_at=?",
            (now, form_id, form['revision'], form['updated_at']),
        )
        if cur.rowcount != 1:
            raise HTTPException(409, 'Request state changed concurrently during stale recovery')
        _record_audit(
            conn,
            recipient_id,
            'request_form',
            form_id,
            'SUBMIT_RETRY_STALE',
            {
                'revision': form['revision'],
                'previous_attempt_at': form['updated_at'],
                'attempt_at': now,
            },
        )
    else:
        raise HTTPException(409, f"Only DRAFT requests can be submitted (current: {form['status']})")

    updated = conn.execute('SELECT * FROM request_forms WHERE id=?', (form_id,)).fetchone()
    return _fetch_request_out(conn, updated)


def finalize_ai_assessment(
    conn: Connection,
    form_id: int,
    expected_revision: int,
    assessment: Assessment,
    *,
    provider: str = 'groq',
    model: str = 'unknown',
    expected_attempt_at: str | None = None,
    phase2_policy_loader: Callable | None = None,
) -> RequestOut:
    """Record AI assessment and auto-approve PASS (no flags) or route to NEEDS_REVIEW."""
    form = conn.execute('SELECT * FROM request_forms WHERE id=?', (form_id,)).fetchone()
    if form is None:
        raise HTTPException(404, 'Request form not found')
    # Ignore stale or late AI responses if the form moved, revision changed, or attempt was superseded.
    if form['status'] != 'PENDING_AI' or form['revision'] != expected_revision:
        return _fetch_request_out(conn, form)
    if expected_attempt_at is not None and form['updated_at'] != expected_attempt_at:
        return _fetch_request_out(conn, form)

    attempt_at = form['updated_at']
    now = _next_attempt_timestamp(attempt_at)
    conn.execute(
        '''
        INSERT INTO ai_assessments(request_id, revision, status, provider, model, result_json, created_at)
        VALUES(?,?,?,?,?,?,?)
        ''',
        (
            form_id,
            expected_revision,
            assessment.status,
            provider,
            model,
            assessment.model_dump_json(),
            now,
        ),
    )

    if assessment.status == 'PASS' and not assessment.flags:
        lines = conn.execute(
            'SELECT * FROM request_lines WHERE request_id=? ORDER BY line_order, id',
            (form_id,),
        ).fetchall()
        try:
            validate_request_ready_for_approval(conn, form_id)
            _validate_lines_hard_rules(conn, lines, phase2_policy_loader=phase2_policy_loader)
        except HTTPException as exc:
            # Leave review_records(request_id, revision) free for Admin exception review
            cur = conn.execute(
                "UPDATE request_forms SET status='NEEDS_REVIEW', updated_at=? WHERE id=? AND status='PENDING_AI' AND revision=? AND updated_at=?",
                (now, form_id, expected_revision, attempt_at),
            )
            if cur.rowcount == 1:
                _record_audit(
                    conn,
                    None,
                    'request_form',
                    form_id,
                    'REQUEST_NEEDS_REVIEW',
                    {'revision': expected_revision, 'reason': 'hard_revalidation_failed', 'detail': str(exc.detail)},
                )
        else:
            conn.execute(
                '''
                INSERT INTO review_records(request_id, revision, source, decision, reason, created_at)
                VALUES(?,?,'AUTO','APPROVED','AI PASS',?)
                ''',
                (form_id, expected_revision, now),
            )
            cur = conn.execute(
                "UPDATE request_forms SET status='APPROVED', approved_at=?, updated_at=? WHERE id=? AND status='PENDING_AI' AND revision=? AND updated_at=?",
                (now, now, form_id, expected_revision, attempt_at),
            )
            if cur.rowcount != 1:
                raise HTTPException(409, 'Request state changed concurrently during finalize')
            conn.execute(
                'UPDATE request_lines SET approved_quantity=quantity, updated_at=? WHERE request_id=?',
                (now, form_id),
            )
            _record_audit(
                conn,
                None,
                'request_form',
                form_id,
                'REQUEST_AUTO_APPROVED',
                {'revision': expected_revision, 'provider': provider, 'model': model},
            )
    else:
        cur = conn.execute(
            "UPDATE request_forms SET status='NEEDS_REVIEW', updated_at=? WHERE id=? AND status='PENDING_AI' AND revision=? AND updated_at=?",
            (now, form_id, expected_revision, attempt_at),
        )
        if cur.rowcount == 1:
            _record_audit(
                conn,
                None,
                'request_form',
                form_id,
                'REQUEST_NEEDS_REVIEW',
                {'revision': expected_revision, 'ai_status': assessment.status},
            )

    updated = conn.execute('SELECT * FROM request_forms WHERE id=?', (form_id,)).fetchone()
    return _fetch_request_out(conn, updated)


def recover_failed_submit(
    conn: Connection,
    form_id: int,
    expected_revision: int,
    expected_attempt_at: str,
    *,
    reason: str = 'AI processing failed unexpectedly',
) -> RequestOut:
    """Recover a PENDING_AI form into NEEDS_REVIEW if finalize failed unexpectedly."""
    form = conn.execute('SELECT * FROM request_forms WHERE id=?', (form_id,)).fetchone()
    if form is None:
        raise HTTPException(404, 'Request form not found')
    if (
        form['status'] != 'PENDING_AI'
        or form['revision'] != expected_revision
        or form['updated_at'] != expected_attempt_at
    ):
        return _fetch_request_out(conn, form)

    now = _next_attempt_timestamp(expected_attempt_at)
    assessment = Assessment(
        status='UNAVAILABLE',
        summary=reason,
        flags=['submit_recovery'],
    )
    conn.execute(
        '''
        INSERT INTO ai_assessments(request_id, revision, status, provider, model, result_json, created_at)
        VALUES(?,?,?,?,?,?,?)
        ''',
        (
            form_id,
            expected_revision,
            assessment.status,
            'system',
            'recovery',
            assessment.model_dump_json(),
            now,
        ),
    )
    cur = conn.execute(
        "UPDATE request_forms SET status='NEEDS_REVIEW', updated_at=? WHERE id=? AND status='PENDING_AI' AND revision=? AND updated_at=?",
        (now, form_id, expected_revision, expected_attempt_at),
    )
    if cur.rowcount == 1:
        _record_audit(
            conn,
            None,
            'request_form',
            form_id,
            'SUBMIT_RECOVERY',
            {
                'revision': expected_revision,
                'attempt_at': expected_attempt_at,
                'reason': reason,
            },
        )
    updated = conn.execute('SELECT * FROM request_forms WHERE id=?', (form_id,)).fetchone()
    return _fetch_request_out(conn, updated)


def run_ai_outside_lock(form_out: RequestOut, ai_service: AIService | None) -> tuple[Assessment, str, str]:
    if ai_service is None:
        return (
            Assessment(
                status='UNAVAILABLE',
                summary='AI assessment service is not configured',
                flags=['ai_unavailable'],
            ),
            'none',
            'unconfigured',
        )
    try:
        assessment = ai_service.assess_request(form_out)
        if not isinstance(assessment, Assessment):
            # Boundary is strict even for custom/injected AI adapters.
            if not isinstance(assessment, dict) or set(assessment) != {'status', 'summary', 'flags'}:
                raise ValueError('Incomplete assessment')
            assessment = Assessment.model_validate(assessment)
        else:
            assessment = Assessment.model_validate(assessment.model_dump())
        if not assessment.summary.strip() or any(not f.strip() for f in assessment.flags):
            raise ValueError('Empty assessment summary or flag')
        meta = getattr(ai_service, 'last_metadata', None)
        meta_dict = meta if isinstance(meta, dict) else {}
        provider = str(meta_dict.get('provider') or getattr(ai_service, 'provider', 'groq'))
        model = str(meta_dict.get('model') or getattr(ai_service, 'model', 'configured'))
        return assessment, provider, model
    except Exception:
        meta = getattr(ai_service, 'last_metadata', None)
        meta_dict = meta if isinstance(meta, dict) else {}
        return (
            Assessment(
                status='UNAVAILABLE',
                summary='AI assessment failed or timed out',
                flags=['ai_unavailable'],
            ),
            str(meta_dict.get('provider') or getattr(ai_service, 'provider', 'groq')),
            str(meta_dict.get('model') or getattr(ai_service, 'model', 'error')),
        )


def enter_queue(
    conn: Connection,
    request_id: int,
    decision: ReviewIn,
    *,
    admin_id: int | None = None,
    phase2_policy_loader: Callable | None = None,
) -> RequestOut:
    """G6 Admin exception review entry point on shared connection."""
    form = conn.execute('SELECT * FROM request_forms WHERE id=?', (request_id,)).fetchone()
    if form is None:
        raise HTTPException(404, 'Request form not found')
    if form['revision'] != decision.revision:
        raise HTTPException(409, f"Revision mismatch: current is {form['revision']}")
    if form['status'] != 'NEEDS_REVIEW':
        raise HTTPException(409, f"Cannot review request in status {form['status']}")

    latest_assessment = conn.execute(
        'SELECT id, status FROM ai_assessments WHERE request_id=? AND revision=? ORDER BY id DESC LIMIT 1',
        (request_id, decision.revision),
    ).fetchone()
    if latest_assessment is None:
        raise HTTPException(409, 'AI assessment for current revision is required before admin review')
    if latest_assessment['status'] == 'UNAVAILABLE' and not (decision.reason and decision.reason.strip()):
        raise HTTPException(422, 'Reason is required when reviewing an UNAVAILABLE assessment')

    now = utc_now()
    if decision.decision == 'APPROVED':
        validate_request_ready_for_approval(conn, request_id, expected_revision=decision.revision)
        lines = conn.execute(
            'SELECT * FROM request_lines WHERE request_id=? ORDER BY line_order, id',
            (request_id,),
        ).fetchall()
        _validate_lines_hard_rules(conn, lines, phase2_policy_loader=phase2_policy_loader)

    if admin_id is not None:
        admin = conn.execute('SELECT id, role, active FROM users WHERE id=?', (admin_id,)).fetchone()
        if admin is None or admin['active'] != 1 or admin['role'] != 'ADMIN':
            raise HTTPException(403, 'Active ADMIN user is required')
        conn.execute(
            '''
            INSERT INTO review_records(request_id, revision, admin_id, source, decision, reason, created_at)
            VALUES(?,?,?,'ADMIN',?,?,?)
            ''',
            (request_id, decision.revision, admin_id, decision.decision, decision.reason, now),
        )
    else:
        existing_review = conn.execute(
            '''
            SELECT 1 FROM review_records
            WHERE request_id=? AND revision=? AND source='ADMIN' AND decision=?
            LIMIT 1
            ''',
            (request_id, decision.revision, decision.decision),
        ).fetchone()
        if existing_review is None:
            raise HTTPException(422, f'ADMIN review_record or admin_id is required for {decision.decision}')

    if decision.decision == 'APPROVED':
        conn.execute(
            'UPDATE request_lines SET approved_quantity=quantity, updated_at=? WHERE request_id=?',
            (now, request_id),
        )
        conn.execute(
            "UPDATE request_forms SET status='APPROVED', approved_at=?, updated_at=? WHERE id=?",
            (now, now, request_id),
        )
    elif decision.decision == 'REJECTED':
        conn.execute(
            "UPDATE request_forms SET status='REJECTED', updated_at=? WHERE id=?",
            (now, request_id),
        )
        lines = conn.execute(
            '''
            SELECT l.id, l.quantity, l.token_cost, COALESCE(h.held, 0) AS held
            FROM request_lines l
            LEFT JOIN v_token_held h ON h.request_line_id = l.id
            WHERE l.request_id = ?
            ''',
            (request_id,),
        ).fetchall()
        for line in lines:
            if line['held'] > 0:
                if line['held'] % line['token_cost'] != 0:
                    raise HTTPException(409, 'Held token ledger not divisible by token_cost: reconciliation required')
                qty_to_release = line['held'] // line['token_cost']
                if qty_to_release > 0:
                    release_tokens(
                        conn,
                        line['id'],
                        qty_to_release,
                        f"release:reject:req:{request_id}:rev:{decision.revision}:line:{line['id']}",
                    )
    else:
        conn.execute(
            "UPDATE request_forms SET status='NEEDS_REVIEW', updated_at=? WHERE id=?",
            (now, request_id),
        )

    updated = conn.execute('SELECT * FROM request_forms WHERE id=?', (request_id,)).fetchone()
    if admin_id is not None:
        _record_audit(
            conn,
            admin_id,
            'request_form',
            request_id,
            'REQUEST_ADMIN_REVIEWED',
            {'revision': decision.revision, 'decision': decision.decision},
        )
    return _fetch_request_out(conn, updated)


def cancel_request(conn: Connection, recipient_id: int, form_id: int) -> RequestOut:
    form = _get_owned_form(conn, recipient_id, form_id)
    status = form['status']
    if status in ('REJECTED', 'CANCELLED', 'CLOSED'):
        raise HTTPException(409, f'Request is already {status}')

    now = utc_now()
    if status == 'DRAFT':
        conn.execute(
            "UPDATE request_forms SET status='CANCELLED', updated_at=? WHERE id=?",
            (now, form_id),
        )
    elif status in ('PENDING_AI', 'NEEDS_REVIEW'):
        conn.execute(
            "UPDATE request_forms SET status='CANCELLED', updated_at=? WHERE id=?",
            (now, form_id),
        )
        lines = conn.execute(
            '''
            SELECT l.id, l.token_cost, COALESCE(h.held, 0) AS held
            FROM request_lines l
            LEFT JOIN v_token_held h ON h.request_line_id = l.id
            WHERE l.request_id = ?
            ''',
            (form_id,),
        ).fetchall()
        for line in lines:
            if line['held'] > 0:
                if line['held'] % line['token_cost'] != 0:
                    raise HTTPException(409, 'Held token ledger not divisible by token_cost: reconciliation required')
                qty_to_release = line['held'] // line['token_cost']
                if qty_to_release > 0:
                    release_tokens(
                        conn,
                        line['id'],
                        qty_to_release,
                        f"release:cancel:req:{form_id}:rev:{form['revision']}:line:{line['id']}",
                    )
    elif status == 'APPROVED':
        lines = conn.execute(
            'SELECT * FROM v_request_quantities WHERE request_id=? ORDER BY line_order, id',
            (form_id,),
        ).fetchall()
        has_open_commitments = any(line['reserved_quantity'] > 0 for line in lines)
        for line in lines:
            rem = line['remaining_quantity']
            if rem < 0:
                raise HTTPException(409, 'Negative remaining quantity: reconciliation required')
            if rem > 0:
                old_cancelled = line['cancelled_quantity']
                new_cancelled = old_cancelled + rem
                conn.execute(
                    'UPDATE request_lines SET cancelled_quantity=?, updated_at=? WHERE id=?',
                    (new_cancelled, now, line['id']),
                )
                release_tokens(
                    conn,
                    line['id'],
                    rem,
                    f"release:cancel:req:{form_id}:rev:{form['revision']}:line:{line['id']}:from:{old_cancelled}:to:{new_cancelled}",
                )
        if not has_open_commitments:
            held_rows = conn.execute(
                '''
                SELECT l.id, COALESCE(h.held, 0) AS held
                FROM request_lines l
                LEFT JOIN v_token_held h ON h.request_line_id = l.id
                WHERE l.request_id = ?
                ''',
                (form_id,),
            ).fetchall()
            if any(row['held'] != 0 for row in held_rows):
                raise HTTPException(409, 'Held token ledger mismatch on cancellation: reconciliation required')
            conn.execute(
                "UPDATE request_forms SET status='CANCELLED', updated_at=? WHERE id=?",
                (now, form_id),
            )
        else:
            conn.execute(
                'UPDATE request_forms SET updated_at=? WHERE id=?',
                (now, form_id),
            )

    updated = conn.execute('SELECT * FROM request_forms WHERE id=?', (form_id,)).fetchone()
    _record_audit(
        conn,
        recipient_id,
        'request_form',
        form_id,
        'REQUEST_CANCELLED',
        {
            'revision': form['revision'],
            'previous_status': status,
            'final_status': updated['status'],
        },
    )
    return _fetch_request_out(conn, updated)


def list_queue(conn: Connection) -> list[Demand]:
    if conn.execute('SELECT 1 FROM v_request_quantities WHERE remaining_quantity < 0 LIMIT 1').fetchone():
        raise RuntimeError('Negative remaining_quantity in request queue')
    rows = conn.execute(
        '''
        SELECT * FROM v_request_quantities
        WHERE remaining_quantity > 0
        ORDER BY approved_at, request_id, line_order, id
        '''
    ).fetchall()
    return [
        Demand(
            request_id=row['request_id'],
            request_line_id=row['id'],
            line_order=row['line_order'],
            approved_at=row['approved_at'],
            item_type_id=row['item_type_id'],
            subtype=row['subtype'],
            requirements=json.loads(row['requirements_json']),
            min_condition=row['min_condition'],
            quantity=row['remaining_quantity'],
        )
        for row in rows
    ]


class G4RequestService:
    """Real RequestService port implementation for cross-module (G6) integration."""

    def __init__(self, *, phase2_policy_loader: Callable | None = None):
        self._phase2_policy_loader = phase2_policy_loader

    def hold_tokens(self, conn: Connection, request_id: int) -> None:
        hold_tokens(conn, request_id)

    def enter_queue(
        self,
        conn: Connection,
        request_id: int,
        decision: ReviewIn,
        *,
        admin_id: int | None = None,
        phase2_policy_loader: Callable | None = None,
    ) -> RequestOut:
        loader = phase2_policy_loader if phase2_policy_loader is not None else self._phase2_policy_loader
        return enter_queue(
            conn,
            request_id,
            decision,
            admin_id=admin_id,
            phase2_policy_loader=loader,
        )

    def settle_tokens(self, conn: Connection, request_line_id: int, received: int, event_key: str) -> None:
        settle_tokens(conn, request_line_id, received, event_key)

    def release_tokens(self, conn: Connection, request_line_id: int, quantity: int, event_key: str) -> None:
        release_tokens(conn, request_line_id, quantity, event_key)

    def validate_for_manual_approval(
        self,
        conn: Connection,
        request_id: int,
        expected_revision: int | None = None,
    ) -> None:
        validate_request_ready_for_approval(conn, request_id, expected_revision=expected_revision)


request_service = G4RequestService()
