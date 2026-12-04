"""G3 inventory service (G3-04 create_approved_lots, G3-05 read-only views).

create_approved_lots is called by G6 inside G6's own transaction (same connection).
This module never commits, never opens get_db, and never calls external services.
Block/withdraw (G3-05 write side) are implemented below; unblock/cancel stay with G6 (ADR08/09).
"""
import json
import sqlite3
from datetime import datetime, timedelta, timezone
from app.v3.catalog import BY_ID, read_catalog_sync_status, read_intake_expiry_days
from app.v3.contracts import DonationReviewIn, LotOut
from app.v3.donation_service import audit, catalog_drift, utc_now
from app.v3.phase2.intake_gate import verify_form_counts_for_approval, CountGateError
from app.v3.service_errors import ServiceError
from app.v3.verification import FUNCTIONAL_SAFETY_FIELDS

# Asia/Bangkok, same offset the inventory view uses for "today".
LOCAL_TZ = timezone(timedelta(hours=7))
FOOD_CATEGORIES = ('PACKAGED_FOOD', 'BEVERAGE')


def _today_local() -> str:
    return datetime.now(LOCAL_TZ).date().isoformat()


def _check_lot_against_line(
    lot,
    line,
    item,
    *,
    expiry_buffer=0,
    counted_quantity: int | None = None,
) -> None:
    """Lot must be an exact slice of the approved donation line. No canonical type change."""
    if counted_quantity is not None:
        if line['approved_quantity'] > counted_quantity:
            raise ServiceError(
                422,
                f"Approved quantity {line['approved_quantity']} on line {line['id']} exceeds counted quantity {counted_quantity}",
            )
        if lot.quantity > counted_quantity:
            raise ServiceError(
                422,
                f"Lot quantity {lot.quantity} on line {line['id']} exceeds counted quantity {counted_quantity}",
            )
    if lot.item_type_id != line['item_type_id'] or lot.subtype != line['subtype']:
        raise ServiceError(422, f"Lot type does not match donation line {line['id']}")
    if lot.attributes != json.loads(line['attributes_json']):
        # Attribute edits need a policy and audit (not decided), so reject instead of accepting.
        raise ServiceError(422, f"Lot attributes differ from donation line {line['id']}")
    if lot.expiry_date != line['expiry_date']:
        raise ServiceError(422, f"Lot expiry differs from donation line {line['id']}")
    if lot.condition != line['condition']:
        raise ServiceError(422, f"Lot condition differs from donation line {line['id']}")
    if line['condition'] == 'UNUSABLE':
        raise ServiceError(422, f"UNUSABLE line {line['id']} cannot enter inventory")

    # Apply the same configured admission buffer as G3 submit and G6 approval.
    attrs = lot.attributes
    if item['category'] in FOOD_CATEGORIES:
        if line['condition'] != 'GOOD':
            raise ServiceError(422, 'Food and drink must be condition GOOD')
        if not line['expiry_date'] or line['expiry_date'] < (datetime.now(LOCAL_TZ).date() + timedelta(days=expiry_buffer)).isoformat():
            raise ServiceError(422, f"Expired or missing expiry on line {line['id']}")
    elif line['expiry_date'] and line['expiry_date'] < _today_local():
        raise ServiceError(422, f"Expired item on line {line['id']}")
    if 'sealed' in item['required'] and attrs.get('sealed') != 'YES':
        raise ServiceError(422, f"Item on line {line['id']} must be sealed")
    if 'complete_pair' in item['required'] and attrs.get('complete_pair') != 'YES':
        raise ServiceError(422, f"Pair on line {line['id']} must be complete")
    # R1-04 / R2-04: functional flags. Unknown (absent) counts as unsafe: fail closed, never stock it.
    for flag in sorted(FUNCTIONAL_SAFETY_FIELDS):
        if flag in item['attributes'] and attrs.get(flag) != 'YES':
            raise ServiceError(422, f"{flag} on line {line['id']} must be YES")


def create_approved_lots(conn, donation_id: int, payload: DonationReviewIn) -> list[int]:
    form = conn.execute('SELECT * FROM donation_forms WHERE id=?', (donation_id,)).fetchone()
    if form is None:
        raise ServiceError(404, 'Donation form not found')

    # Non-approval decisions create no lots. G6 decides; we only refuse stray lots.
    if payload.decision != 'APPROVED':
        if payload.lots:
            raise ServiceError(422, 'Lots supplied for a non-APPROVED decision')
        return []

    if form['status'] != 'APPROVED':
        raise ServiceError(409, 'Donation must be APPROVED before creating lots')
    if payload.revision != form['revision']:
        raise ServiceError(409, 'Donation was revised after review; lots not created')
    if not read_catalog_sync_status(conn)['definition_in_sync']:
        raise ServiceError(409, 'catalog definitions out of sync')

    existing = conn.execute(
        'SELECT 1 FROM inventory_lots l JOIN donation_lines d ON d.id=l.donation_line_id '
        'WHERE d.donation_id=? LIMIT 1', (donation_id,)).fetchone()
    if existing:
        raise ServiceError(409, 'Lots already created for this donation')

    lines = {r['id']: r for r in conn.execute(
        'SELECT * FROM donation_lines WHERE donation_id=?', (donation_id,)).fetchall()}

    try:
        counted_by_line = verify_form_counts_for_approval(
            conn,
            form_id=donation_id,
            revision=form['revision'],
            lines_by_id=lines,
            approval_now_utc=form['approved_at'] or utc_now(),
        )
    except CountGateError as exc:
        raise ServiceError(exc.status_code, exc.message) from exc
    if counted_by_line is not None and not payload.lots:
        raise ServiceError(422, 'At least one approved lot is required for approval')

    try:
        expiry_buffer = read_intake_expiry_days(conn)
    except (ValueError, TypeError) as exc:
        raise ServiceError(409, 'Invalid min_expiry_days configuration') from exc
    totals: dict[int, int] = {}
    for lot in payload.lots:
        line = lines.get(lot.donation_line_id)
        if line is None:
            raise ServiceError(422, f"Line {lot.donation_line_id} does not belong to donation {donation_id}")
        item = BY_ID.get(line['item_type_id'])
        if item is None:
            raise ServiceError(422, 'Unsupported item type')
        # R1-04 / T03: the DB flag decides, not the Python seed; a type switched off after donation must not stock.
        active = conn.execute('SELECT active FROM item_types WHERE id=?', (line['item_type_id'],)).fetchone()
        if active is None or active['active'] != 1:
            raise ServiceError(422, f"Item type of line {line['id']} is not active")
        # R2-06: the catalog may have changed between submit and approval; refuse rather than stock a mismatch.
        drift = catalog_drift(conn, line['item_type_id'])
        if drift:
            raise ServiceError(409, f"Line {line['id']}: {drift}")
        counted_qty = counted_by_line[line['id']] if counted_by_line is not None else None
        _check_lot_against_line(lot, line, item, expiry_buffer=expiry_buffer, counted_quantity=counted_qty)
        totals[line['id']] = totals.get(line['id'], 0) + lot.quantity

    # Exact split: every approved line must be fully covered by its lots, no more, no less.
    for line_id, line in lines.items():
        got = totals.get(line_id, 0)
        if got != line['approved_quantity']:
            raise ServiceError(422, f"Lots for line {line_id} sum to {got}, approved is {line['approved_quantity']}")
        if counted_by_line is not None and got > counted_by_line[line_id]:
            raise ServiceError(422, f"Lots for line {line_id} sum to {got}, counted is {counted_by_line[line_id]}")

    now = utc_now()
    ids = []
    try:
        for lot in payload.lots:
            cur = conn.execute(
                'INSERT INTO inventory_lots(donation_line_id,item_type_id,subtype,attributes_json,condition,'
                'expiry_date,approved_quantity,withdrawn_quantity,status,created_at,updated_at) '
                "VALUES(?,?,?,?,?,?,?,0,'AVAILABLE',?,?)",
                (lot.donation_line_id, lot.item_type_id, lot.subtype,
                 json.dumps(lot.attributes, ensure_ascii=False, sort_keys=True),
                 lot.condition, lot.expiry_date, lot.quantity, now, now),
            )
            ids.append(cur.lastrowid)
    except Exception as exc:  # DB triggers (LOT_EXCEEDS_APPROVED, SOURCE_NOT_APPROVED) land here
        raise ServiceError(409, f'Lot insert rejected by database: {exc}') from exc
    return ids


def _lot_out(row) -> LotOut:
    return LotOut(
        id=row['id'], donation_line_id=row['donation_line_id'], item_type_id=row['item_type_id'],
        subtype=row['subtype'], attributes=json.loads(row['attributes_json']),
        condition=row['condition'], expiry_date=row['expiry_date'],
        approved_quantity=row['approved_quantity'], withdrawn_quantity=row['withdrawn_quantity'],
        reserved_quantity=row['reserved_quantity'], delivered_quantity=row['delivered_quantity'],
        available_quantity=row['available_quantity'], status=row['status'],
        created_at=row['created_at'], updated_at=row['updated_at'],
    )


def _phase2_eligible(conn, policy_loader):
    if conn.execute('PRAGMA user_version').fetchone()[0] != 4:
        return None
    from app.v3.phase2.eligibility import evaluate_phase2_universe
    from app.v3.phase2.errors import Phase2Error
    try:
        return evaluate_phase2_universe(conn, policy_loader=policy_loader).lots
    except Phase2Error as exc:
        raise ServiceError(exc.status_code, exc.message) from exc


def list_lots(conn, *, policy_loader=None) -> list[LotOut]:
    # Read from the view: it already hides lots whose source is not APPROVED or that are unsafe.
    rows = conn.execute('SELECT * FROM v_inventory_quantities ORDER BY id').fetchall()
    eligible = _phase2_eligible(conn, policy_loader)
    return [_lot_out(r) if eligible is None else _lot_out(r).model_copy(update={'available_quantity': eligible[r['id']].eligible_free}) for r in rows]


def get_lot(conn, lot_id: int, *, policy_loader=None) -> LotOut:
    row = conn.execute('SELECT * FROM v_inventory_quantities WHERE id=?', (lot_id,)).fetchone()
    if row is None:
        raise ServiceError(404, 'Lot not found')
    eligible = _phase2_eligible(conn, policy_loader)
    result = _lot_out(row)
    return result if eligible is None else result.model_copy(update={'available_quantity': eligible[lot_id].eligible_free})


def _lot_row(conn, lot_id: int):
    row = conn.execute('SELECT * FROM inventory_lots WHERE id=?', (lot_id,)).fetchone()
    if row is None:
        raise ServiceError(404, 'Lot not found')
    return row


def _clean_reason(reason: str | None) -> str:
    """R2-05: a reason must contain text. Stored trimmed so audit entries are meaningful."""
    cleaned = (reason or '').strip()
    if not cleaned:
        raise ServiceError(422, 'A non-blank reason is required')
    return cleaned


def withdraw_lot(conn, actor_id: int, lot_id: int, quantity: int, reason: str, *, policy_loader=None) -> LotOut:
    """Admin removes free stock. Never deletes history; trigger lot_withdrawal_guard caps it at free stock."""
    reason = _clean_reason(reason)
    row = _lot_row(conn, lot_id)
    if row['status'] != 'AVAILABLE':
        raise ServiceError(409, f"Lot in status {row['status']} cannot be withdrawn")
    try:
        conn.execute('UPDATE inventory_lots SET withdrawn_quantity=withdrawn_quantity+?, updated_at=? WHERE id=?',
                     (quantity, utc_now(), lot_id))
    except sqlite3.IntegrityError as exc:
        raise ServiceError(409, f'Withdrawal rejected: {exc}') from exc
    audit(conn, actor_id, 'inventory_lot', lot_id, 'WITHDRAWN', {'quantity': quantity, 'reason': reason})
    return get_lot(conn, lot_id, policy_loader=policy_loader)


def block_lot(conn, actor_id: int, lot_id: int, reason: str, *, policy_loader=None) -> LotOut:
    reason = _clean_reason(reason)
    row = _lot_row(conn, lot_id)
    if row['status'] != 'AVAILABLE':
        raise ServiceError(409, f"Lot in status {row['status']} cannot be blocked")
    conn.execute("UPDATE inventory_lots SET status='BLOCKED', updated_at=? WHERE id=?", (utc_now(), lot_id))
    audit(conn, actor_id, 'inventory_lot', lot_id, 'BLOCKED', {'reason': reason})
    return get_lot(conn, lot_id, policy_loader=policy_loader)
