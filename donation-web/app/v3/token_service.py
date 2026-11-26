"""G4 Token policy & append-only ledger service."""
import json
from datetime import datetime, timezone
from sqlite3 import Connection
from zoneinfo import ZoneInfo
from fastapi import HTTPException
from app.v3.catalog import BY_ID, CATALOG
from app.v3.contracts import TokenOut

VN_TZ = ZoneInfo('Asia/Ho_Chi_Minh')
VALID_FAMILIES = {item.get('family', item['id']) for item in CATALOG}


def local_period(now_utc: datetime | None = None) -> str:
    dt = now_utc or datetime.now(timezone.utc)
    return dt.astimezone(VN_TZ).strftime('%Y-%m')


def load_active_policy(conn: Connection) -> dict:
    rows = {
        r['key']: r['value_json']
        for r in conn.execute(
            "SELECT key, value_json FROM settings WHERE key IN ('policy_status','monthly_tokens','family_caps','policy_version')"
        ).fetchall()
    }
    if 'policy_status' not in rows or 'monthly_tokens' not in rows or 'family_caps' not in rows:
        raise HTTPException(409, 'Incomplete token policy configuration')
    try:
        status = json.loads(rows['policy_status'])
        monthly = json.loads(rows['monthly_tokens'])
        caps = json.loads(rows['family_caps'])
    except (TypeError, json.JSONDecodeError) as exc:
        raise HTTPException(409, 'Malformed token policy JSON configuration') from exc

    policy_version = 1
    if 'policy_version' in rows:
        try:
            policy_version = json.loads(rows['policy_version'])
        except (TypeError, json.JSONDecodeError) as exc:
            raise HTTPException(409, 'Malformed policy_version configuration') from exc
        if type(policy_version) is not int or policy_version <= 0:
            raise HTTPException(409, 'Invalid policy_version configuration')

    if status != 'ACTIVE':
        raise HTTPException(409, 'Token policy is DRAFT and not yet active')
    if type(monthly) is not int or monthly < 0:
        raise HTTPException(409, 'Invalid monthly_tokens policy configuration')
    if not isinstance(caps, dict):
        raise HTTPException(409, 'Invalid family_caps policy configuration')
    for fam, cap in caps.items():
        if fam not in VALID_FAMILIES:
            raise HTTPException(409, f'Unknown family in family_caps: {fam}')
        if type(cap) is not int or cap < 0:
            raise HTTPException(409, f'Invalid family_caps limit for {fam}')
    return {'monthly_tokens': monthly, 'family_caps': caps, 'policy_version': policy_version}


def get_token_balance(conn: Connection, recipient_id: int, period: str | None = None) -> TokenOut:
    policy = load_active_policy(conn)
    target_period = period or local_period()
    held_row = conn.execute(
        'SELECT COALESCE(SUM(held), 0) AS total_held FROM v_token_held WHERE recipient_id=?',
        (recipient_id,),
    ).fetchone()
    used_row = conn.execute(
        '''
        SELECT COALESCE(SUM(e.amount), 0) AS total_used
        FROM token_events e
        JOIN request_lines l ON l.id = e.request_line_id
        JOIN request_forms f ON f.id = l.request_id
        WHERE f.recipient_id = ? AND e.kind = 'CONSUME' AND e.period = ?
        ''',
        (recipient_id, target_period),
    ).fetchone()
    allowance = policy['monthly_tokens']
    held = held_row['total_held']
    used = used_row['total_used']
    available = allowance - used - held
    if available < 0:
        raise HTTPException(409, 'Negative token balance: reconciliation required')
    return TokenOut(
        period=target_period,
        allowance=allowance,
        held=held,
        used=used,
        available=available,
    )


def _lookup_existing_event(
    conn: Connection,
    event_key: str,
    request_line_id: int,
    kind: str,
    amount: int,
    period: str | None = None,
) -> bool:
    existing = conn.execute(
        'SELECT request_line_id, kind, amount, period FROM token_events WHERE event_key=?',
        (event_key,),
    ).fetchone()
    if existing is None:
        return False
    period_matches = period is None or existing['period'] == period
    if (
        existing['request_line_id'] == request_line_id
        and existing['kind'] == kind
        and existing['amount'] == amount
        and period_matches
    ):
        return True
    raise HTTPException(409, f'Conflicting token event_key: {event_key}')


def record_token_event(
    conn: Connection,
    request_line_id: int,
    kind: str,
    amount: int,
    event_key: str,
    period: str | None = None,
) -> None:
    if type(amount) is not int or amount <= 0:
        raise HTTPException(422, 'Token event amount must be a positive integer')
    if _lookup_existing_event(conn, event_key, request_line_id, kind, amount, period):
        return
    target_period = period or local_period()
    conn.execute(
        '''
        INSERT INTO token_events(request_line_id, kind, amount, event_key, period)
        VALUES(?,?,?,?,?)
        ''',
        (request_line_id, kind, amount, event_key, target_period),
    )


def _check_family_caps(
    conn: Connection,
    recipient_id: int,
    lines: list,
    family_caps: dict,
    *,
    include_lines: bool = True,
    period: str | None = None,
) -> None:
    if not family_caps:
        return
    target_period = period or local_period()
    counts: dict[str, int] = {}
    held_rows = conn.execute(
        '''
        SELECT l.item_type_id, l.token_cost, h.held
        FROM v_token_held h
        JOIN request_lines l ON l.id = h.request_line_id
        WHERE h.recipient_id = ? AND h.held > 0
        ''',
        (recipient_id,),
    ).fetchall()
    for row in held_rows:
        item = BY_ID.get(row['item_type_id'])
        if item is None:
            raise HTTPException(409, f"Unknown item_type_id in held ledger: {row['item_type_id']}")
        if row['held'] % row['token_cost'] != 0:
            raise HTTPException(409, 'Held token ledger not divisible by token_cost: reconciliation required')
        fam = item.get('family', row['item_type_id'])
        counts[fam] = counts.get(fam, 0) + (row['held'] // row['token_cost'])

    consumed_rows = conn.execute(
        '''
        SELECT l.item_type_id, l.token_cost, COALESCE(SUM(e.amount), 0) AS consumed
        FROM token_events e
        JOIN request_lines l ON l.id = e.request_line_id
        JOIN request_forms f ON f.id = l.request_id
        WHERE f.recipient_id = ? AND e.kind = 'CONSUME' AND e.period = ?
        GROUP BY l.id
        ''',
        (recipient_id, target_period),
    ).fetchall()
    for row in consumed_rows:
        if row['consumed'] > 0:
            item = BY_ID.get(row['item_type_id'])
            if item is None:
                raise HTTPException(409, f"Unknown item_type_id in consumed ledger: {row['item_type_id']}")
            if row['consumed'] % row['token_cost'] != 0:
                raise HTTPException(409, 'Consumed token ledger not divisible by token_cost: reconciliation required')
            fam = item.get('family', row['item_type_id'])
            counts[fam] = counts.get(fam, 0) + (row['consumed'] // row['token_cost'])

    if include_lines:
        for line in lines:
            item = BY_ID.get(line['item_type_id'])
            if item is None:
                raise HTTPException(422, f"Unknown item_type_id: {line['item_type_id']}")
            fam = item.get('family', line['item_type_id'])
            counts[fam] = counts.get(fam, 0) + line['quantity']

    for fam, cap in family_caps.items():
        if counts.get(fam, 0) > cap:
            raise HTTPException(409, f'Family cap exceeded for {fam} (limit {cap})')


def _load_known_policy_versions(conn: Connection, active_policy_version: int) -> set[int]:
    row = conn.execute(
        "SELECT value_json FROM settings WHERE key='known_token_policy_versions'"
    ).fetchone()
    known = {active_policy_version}
    if row is None:
        return known
    try:
        parsed = json.loads(row['value_json'])
    except (TypeError, json.JSONDecodeError) as exc:
        raise HTTPException(409, 'Malformed known_token_policy_versions configuration') from exc
    if not isinstance(parsed, list) or not parsed or any(type(v) is not int or v <= 0 for v in parsed):
        raise HTTPException(409, 'Invalid known_token_policy_versions configuration')
    known.update(parsed)
    return known


def _validate_token_cost_lock(conn: Connection, form, lines: list, policy: dict) -> None:
    lock_row = conn.execute(
        '''
        SELECT detail_json FROM audit_events
        WHERE entity_type='request_form' AND entity_id=? AND event='TOKEN_COST_LOCKED'
        ORDER BY id DESC LIMIT 1
        ''',
        (form['id'],),
    ).fetchone()
    if lock_row is None:
        has_new_flow_hold = (
            conn.execute(
                '''
                SELECT 1 FROM token_events e
                JOIN request_lines l ON l.id = e.request_line_id
                WHERE l.request_id = ? AND e.kind = 'HOLD' AND e.event_key LIKE 'hold:req:%'
                LIMIT 1
                ''',
                (form['id'],),
            ).fetchone()
            is not None
        )
        if has_new_flow_hold:
            raise HTTPException(409, 'TOKEN_COST_PROVENANCE_UNVERIFIED')
        return
    try:
        lock_detail = json.loads(lock_row['detail_json'])
    except (TypeError, json.JSONDecodeError) as exc:
        raise HTTPException(409, 'TOKEN_COST_PROVENANCE_UNVERIFIED') from exc
    if not isinstance(lock_detail, dict):
        raise HTTPException(409, 'TOKEN_COST_PROVENANCE_UNVERIFIED')

    locked_rev = lock_detail.get('revision')
    if type(locked_rev) is not int or locked_rev <= 0 or locked_rev != form['revision']:
        raise HTTPException(409, 'TOKEN_COST_PROVENANCE_UNVERIFIED')

    locked_ver = lock_detail.get('policy_version')
    known_versions = _load_known_policy_versions(conn, policy['policy_version'])
    if type(locked_ver) is not int or locked_ver <= 0 or locked_ver not in known_versions:
        raise HTTPException(409, 'TOKEN_COST_PROVENANCE_UNVERIFIED')

    locked_costs = lock_detail.get('line_costs')
    if not isinstance(locked_costs, dict):
        raise HTTPException(409, 'TOKEN_COST_PROVENANCE_UNVERIFIED')

    expected_keys = {str(line['id']) for line in lines}
    if set(locked_costs.keys()) != expected_keys:
        raise HTTPException(409, 'TOKEN_COST_PROVENANCE_UNVERIFIED')

    for line in lines:
        cost = locked_costs.get(str(line['id']))
        if type(cost) is not int or cost <= 0 or type(line['token_cost']) is not int or cost != line['token_cost']:
            raise HTTPException(409, 'TOKEN_COST_PROVENANCE_UNVERIFIED')


def validate_request_ready_for_approval(
    conn: Connection,
    request_id: int,
    expected_revision: int | None = None,
) -> None:
    """Verify active policy, non-negative balance, family caps, provenance lock, and exact line holds."""
    form = conn.execute('SELECT * FROM request_forms WHERE id=?', (request_id,)).fetchone()
    if form is None:
        raise HTTPException(404, 'Request form not found')
    if expected_revision is not None and form['revision'] != expected_revision:
        raise HTTPException(409, 'Request revision mismatch')
    lines = conn.execute(
        '''
        SELECT l.*, COALESCE(h.held, 0) AS held
        FROM request_lines l
        LEFT JOIN v_token_held h ON h.request_line_id = l.id
        WHERE l.request_id = ?
        ORDER BY l.line_order, l.id
        ''',
        (request_id,),
    ).fetchall()
    if not lines:
        raise HTTPException(422, 'Request form has no lines')

    policy = load_active_policy(conn)
    get_token_balance(conn, form['recipient_id'])
    _check_family_caps(conn, form['recipient_id'], lines, policy['family_caps'], include_lines=False)
    _validate_token_cost_lock(conn, form, lines, policy)

    for line in lines:
        expected_hold = line['token_cost'] * line['quantity']
        if line['held'] != expected_hold:
            raise HTTPException(
                409,
                f"Invalid token hold on line {line['id']}: held {line['held']}, expected {expected_hold}",
            )


validate_for_manual_approval = validate_request_ready_for_approval


def hold_tokens(conn: Connection, request_id: int) -> None:
    form = conn.execute('SELECT * FROM request_forms WHERE id=?', (request_id,)).fetchone()
    if form is None:
        raise HTTPException(404, 'Request form not found')
    lines = conn.execute(
        'SELECT * FROM request_lines WHERE request_id=? ORDER BY line_order, id',
        (request_id,),
    ).fetchall()
    if not lines:
        raise HTTPException(422, 'Request form has no lines')

    expected = [
        (line['id'], line['token_cost'] * line['quantity'], f"hold:req:{request_id}:rev:{form['revision']}:line:{line['id']}")
        for line in lines
    ]
    existing_count = 0
    for line_id, amount, event_key in expected:
        if _lookup_existing_event(conn, event_key, line_id, 'HOLD', amount):
            existing_count += 1
    if existing_count == len(expected):
        policy = load_active_policy(conn)
        _validate_token_cost_lock(conn, form, lines, policy)
        return
    if existing_count > 0:
        raise HTTPException(409, 'Partial HOLD ledger state: reconciliation required')

    period = local_period()
    policy = load_active_policy(conn)
    _check_family_caps(conn, form['recipient_id'], lines, policy['family_caps'], period=period)
    balance = get_token_balance(conn, form['recipient_id'], period=period)
    required = sum(amount for _, amount, _ in expected)
    if required > balance.available:
        raise HTTPException(409, f'Insufficient tokens: need {required}, available {balance.available}')

    for line_id, amount, event_key in expected:
        record_token_event(conn, line_id, 'HOLD', amount, event_key, period)

    conn.execute(
        '''
        INSERT INTO audit_events(actor_id, entity_type, entity_id, event, detail_json)
        VALUES(?, 'request_form', ?, 'TOKEN_COST_LOCKED', ?)
        ''',
        (
            form['recipient_id'],
            request_id,
            json.dumps(
                {
                    'revision': form['revision'],
                    'policy_version': policy.get('policy_version', 1),
                    'line_costs': {str(line['id']): line['token_cost'] for line in lines},
                },
                ensure_ascii=False,
            ),
        ),
    )


def settle_tokens(conn: Connection, request_line_id: int, received: int, event_key: str) -> None:
    if type(received) is not int or received <= 0:
        raise HTTPException(422, 'Received quantity must be positive')
    line = conn.execute('SELECT token_cost FROM request_lines WHERE id=?', (request_line_id,)).fetchone()
    if line is None:
        raise HTTPException(404, 'Request line not found')
    amount = received * line['token_cost']
    if _lookup_existing_event(conn, event_key, request_line_id, 'CONSUME', amount):
        return
    held = conn.execute(
        'SELECT held FROM v_token_held WHERE request_line_id=?',
        (request_line_id,),
    ).fetchone()
    if held is None or held['held'] < amount:
        raise HTTPException(409, 'Insufficient held tokens for settlement')
    record_token_event(conn, request_line_id, 'CONSUME', amount, event_key, local_period())


def release_tokens(conn: Connection, request_line_id: int, quantity: int, event_key: str) -> None:
    if type(quantity) is not int or quantity <= 0:
        raise HTTPException(422, 'Release quantity must be positive')
    line = conn.execute('SELECT token_cost FROM request_lines WHERE id=?', (request_line_id,)).fetchone()
    if line is None:
        raise HTTPException(404, 'Request line not found')
    amount = quantity * line['token_cost']
    if _lookup_existing_event(conn, event_key, request_line_id, 'RELEASE', amount):
        return
    held = conn.execute(
        'SELECT held FROM v_token_held WHERE request_line_id=?',
        (request_line_id,),
    ).fetchone()
    if held is None or held['held'] < amount:
        raise HTTPException(409, 'Insufficient held tokens for release')
    record_token_event(conn, request_line_id, 'RELEASE', amount, event_key, local_period())
