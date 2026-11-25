"""G4 Token policy & append-only ledger service."""
import json
from datetime import datetime, timezone
from sqlite3 import Connection
from zoneinfo import ZoneInfo
from fastapi import HTTPException
from app.v3.catalog import BY_ID
from app.v3.contracts import TokenOut

VN_TZ = ZoneInfo('Asia/Ho_Chi_Minh')


def local_period(now_utc: datetime | None = None) -> str:
    dt = now_utc or datetime.now(timezone.utc)
    return dt.astimezone(VN_TZ).strftime('%Y-%m')


def load_active_policy(conn: Connection) -> dict:
    rows = {
        r['key']: json.loads(r['value_json'])
        for r in conn.execute(
            "SELECT key, value_json FROM settings WHERE key IN ('policy_status','monthly_tokens','family_caps')"
        ).fetchall()
    }
    if rows.get('policy_status') != 'ACTIVE':
        raise HTTPException(409, 'Token policy is DRAFT and not yet active')
    monthly = rows.get('monthly_tokens')
    caps = rows.get('family_caps') or {}
    if type(monthly) is not int or monthly < 0:
        raise HTTPException(409, 'Invalid monthly_tokens policy configuration')
    if not isinstance(caps, dict):
        raise HTTPException(409, 'Invalid family_caps policy configuration')
    return {'monthly_tokens': monthly, 'family_caps': caps}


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
    target_period = period or local_period()
    existing = conn.execute(
        'SELECT request_line_id, kind, amount, period FROM token_events WHERE event_key=?',
        (event_key,),
    ).fetchone()
    if existing is not None:
        if (
            existing['request_line_id'] == request_line_id
            and existing['kind'] == kind
            and existing['amount'] == amount
            and existing['period'] == target_period
        ):
            return
        raise HTTPException(409, f'Conflicting token event_key: {event_key}')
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
) -> None:
    if not family_caps:
        return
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
        if item:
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
        (recipient_id, local_period()),
    ).fetchall()
    for row in consumed_rows:
        item = BY_ID.get(row['item_type_id'])
        if item and row['consumed'] > 0:
            fam = item.get('family', row['item_type_id'])
            counts[fam] = counts.get(fam, 0) + (row['consumed'] // row['token_cost'])

    if include_lines:
        for line in lines:
            item = BY_ID.get(line['item_type_id'])
            if item:
                fam = item.get('family', line['item_type_id'])
                counts[fam] = counts.get(fam, 0) + line['quantity']

    for fam, cap in family_caps.items():
        if counts.get(fam, 0) > cap:
            raise HTTPException(409, f'Family cap exceeded for {fam} (limit {cap})')


def validate_request_ready_for_approval(conn: Connection, request_id: int) -> None:
    """Verify active policy, non-negative balance, family caps, and exact line holds."""
    form = conn.execute('SELECT * FROM request_forms WHERE id=?', (request_id,)).fetchone()
    if form is None:
        raise HTTPException(404, 'Request form not found')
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
    for line in lines:
        expected_hold = line['token_cost'] * line['quantity']
        if line['held'] != expected_hold:
            raise HTTPException(
                409,
                f"Invalid token hold on line {line['id']}: held {line['held']}, expected {expected_hold}",
            )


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

    policy = load_active_policy(conn)
    _check_family_caps(conn, form['recipient_id'], lines, policy['family_caps'])
    balance = get_token_balance(conn, form['recipient_id'])
    required = sum(line['token_cost'] * line['quantity'] for line in lines)
    if required > balance.available:
        raise HTTPException(409, f'Insufficient tokens: need {required}, available {balance.available}')

    period = local_period()
    for line in lines:
        amount = line['token_cost'] * line['quantity']
        event_key = f"hold:req:{request_id}:rev:{form['revision']}:line:{line['id']}"
        record_token_event(conn, line['id'], 'HOLD', amount, event_key, period)


def settle_tokens(conn: Connection, request_line_id: int, received: int, event_key: str) -> None:
    if type(received) is not int or received <= 0:
        raise HTTPException(422, 'Received quantity must be positive')
    line = conn.execute('SELECT token_cost FROM request_lines WHERE id=?', (request_line_id,)).fetchone()
    if line is None:
        raise HTTPException(404, 'Request line not found')
    amount = received * line['token_cost']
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
    held = conn.execute(
        'SELECT held FROM v_token_held WHERE request_line_id=?',
        (request_line_id,),
    ).fetchone()
    if held is None or held['held'] < amount:
        raise HTTPException(409, 'Insufficient held tokens for release')
    record_token_event(conn, request_line_id, 'RELEASE', amount, event_key, local_period())
