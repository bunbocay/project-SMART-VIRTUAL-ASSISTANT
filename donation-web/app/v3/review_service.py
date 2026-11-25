"""Admin review workflows for Donor (mandatory) and Recipient (exception) forms (G6-01..03).

All multi-table mutations run inside a single ``get_db(write=True)`` transaction
and pass the active ``sqlite3.Connection`` directly to G3/G4 service ports.
"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from typing import Any

from app.v3.auth import utc
from app.v3.catalog import validate_attributes
from app.v3.contracts import (
    DonationLineOut,
    DonationOut,
    DonationReviewIn,
    RequestLineOut,
    RequestOut,
    ReviewIn,
    Supply,
)
from app.v3.database import get_db
from app.v3.ports import InventoryService, RequestService
from app.v3.verification import VN_TZ, VerificationError, check_supply_safety


class ReviewError(Exception):
    """Domain error mapped to HTTP status codes in the admin router."""

    def __init__(self, status_code: int, code: str, message: str) -> None:
        self.status_code = status_code
        self.code = code
        self.message = message
        super().__init__(f"[{code}] {message}")


def _vn_period_now() -> str:
    return datetime.now(VN_TZ).strftime("%Y-%m")


def _write_audit(
    conn: sqlite3.Connection,
    *,
    actor_id: int,
    entity_type: str,
    entity_id: int,
    event: str,
    detail: dict[str, Any],
) -> None:
    conn.execute(
        "INSERT INTO audit_events(actor_id, entity_type, entity_id, event, detail_json, created_at) "
        "VALUES(?, ?, ?, ?, ?, ?)",
        (actor_id, entity_type, entity_id, event, json.dumps(detail, ensure_ascii=False), utc()),
    )


def _read_setting(conn: sqlite3.Connection, key: str, default: Any = None) -> Any:
    row = conn.execute("SELECT value_json FROM settings WHERE key = ?", (key,)).fetchone()
    if row is None:
        return default
    return json.loads(row["value_json"])


class LocalInventoryPortAdapter:
    """Protocol-compliant fallback for G3 ``InventoryService`` until G3 merges."""

    def create_approved_lots(
        self,
        conn: sqlite3.Connection,
        donation_id: int,
        payload: DonationReviewIn,
    ) -> list[int]:
        now = utc()
        created_ids: list[int] = []
        for lot in payload.lots:
            cur = conn.execute(
                "INSERT INTO inventory_lots("
                "donation_line_id, item_type_id, subtype, attributes_json, condition, "
                "expiry_date, approved_quantity, created_at, updated_at"
                ") VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    lot.donation_line_id,
                    lot.item_type_id,
                    lot.subtype,
                    json.dumps(lot.attributes, ensure_ascii=False),
                    lot.condition,
                    lot.expiry_date,
                    lot.quantity,
                    now,
                    now,
                ),
            )
            assert cur.lastrowid is not None
            created_ids.append(int(cur.lastrowid))
        return created_ids


class LocalRequestPortAdapter:
    """Protocol-compliant fallback for G4 ``RequestService`` until G4 merges."""

    def hold_tokens(self, conn: sqlite3.Connection, request_id: int) -> None:
        raise NotImplementedError("Token holding belongs to G4 submission workflow")

    def enter_queue(self, conn: sqlite3.Connection, request_id: int, decision: ReviewIn) -> None:
        now = utc()
        conn.execute(
            "UPDATE request_lines SET approved_quantity = quantity, updated_at = ? "
            "WHERE request_id = ?",
            (now, request_id),
        )
        conn.execute(
            "UPDATE request_forms SET status = 'APPROVED', approved_at = ?, updated_at = ? "
            "WHERE id = ?",
            (now, now, request_id),
        )

    def settle_tokens(
        self,
        conn: sqlite3.Connection,
        request_line_id: int,
        received: int,
        event_key: str,
    ) -> None:
        if received <= 0:
            return
        line = conn.execute(
            "SELECT token_cost FROM request_lines WHERE id = ?",
            (request_line_id,),
        ).fetchone()
        if line is None:
            raise ReviewError(404, "REQUEST_LINE_NOT_FOUND", f"Request line {request_line_id} not found")
        held_row = conn.execute(
            "SELECT held FROM v_token_held WHERE request_line_id = ?",
            (request_line_id,),
        ).fetchone()
        held = int(held_row["held"]) if held_row else 0
        amount = min(held, received * int(line["token_cost"]))
        if amount <= 0:
            return
        conn.execute(
            "INSERT INTO token_events(request_line_id, kind, amount, event_key, period, created_at) "
            "VALUES(?, 'CONSUME', ?, ?, ?, ?)",
            (request_line_id, amount, event_key, _vn_period_now(), utc()),
        )

    def release_tokens(
        self,
        conn: sqlite3.Connection,
        request_line_id: int,
        quantity: int,
        event_key: str,
    ) -> None:
        if quantity <= 0:
            return
        existing = conn.execute(
            "SELECT amount FROM token_events WHERE event_key = ?",
            (event_key,),
        ).fetchone()
        if existing is not None:
            if int(existing["amount"]) != quantity:
                raise ReviewError(409, "EVENT_KEY_CONFLICT", f"Conflicting token event_key {event_key}")
            return
        conn.execute(
            "INSERT INTO token_events(request_line_id, kind, amount, event_key, period, created_at) "
            "VALUES(?, 'RELEASE', ?, ?, ?, ?)",
            (request_line_id, quantity, event_key, _vn_period_now(), utc()),
        )


def _load_donation_out(conn: sqlite3.Connection, form_id: int) -> DonationOut:
    form = conn.execute("SELECT * FROM donation_forms WHERE id = ?", (form_id,)).fetchone()
    if form is None:
        raise ReviewError(404, "DONATION_NOT_FOUND", f"Donation form {form_id} not found")
    rows = conn.execute(
        "SELECT * FROM donation_lines WHERE donation_id = ? ORDER BY line_order, id",
        (form_id,),
    ).fetchall()
    lines: list[DonationLineOut] = []
    for row in rows:
        img_rows = conn.execute(
            "SELECT id FROM donation_images WHERE donation_line_id = ? AND revision = ? ORDER BY id",
            (row["id"], form["revision"]),
        ).fetchall()
        lines.append(
            DonationLineOut(
                id=int(row["id"]),
                line_order=int(row["line_order"]),
                item_type_id=row["item_type_id"],
                subtype=row["subtype"],
                attributes=json.loads(row["attributes_json"]),
                quantity=int(row["quantity"]),
                condition=row["condition"],
                expiry_date=row["expiry_date"],
                approved_quantity=int(row["approved_quantity"]),
                image_ids=[int(r["id"]) for r in img_rows],
            )
        )
    return DonationOut(
        id=int(form["id"]),
        status=form["status"],
        revision=int(form["revision"]),
        created_at=form["created_at"],
        updated_at=form["updated_at"],
        approved_at=form["approved_at"],
        lines=lines,
    )


def _load_request_out(conn: sqlite3.Connection, form_id: int) -> RequestOut:
    form = conn.execute("SELECT * FROM request_forms WHERE id = ?", (form_id,)).fetchone()
    if form is None:
        raise ReviewError(404, "REQUEST_NOT_FOUND", f"Request form {form_id} not found")
    rows = conn.execute(
        "SELECT * FROM v_request_quantities WHERE request_id = ? ORDER BY line_order, id",
        (form_id,),
    ).fetchall()
    lines = [
        RequestLineOut(
            id=int(row["id"]),
            line_order=int(row["line_order"]),
            item_type_id=row["item_type_id"],
            subtype=row["subtype"],
            requirements=json.loads(row["requirements_json"]),
            quantity=int(row["quantity"]),
            min_condition=row["min_condition"],
            approved_quantity=int(row["approved_quantity"]),
            token_cost=int(row["token_cost"]),
            reserved_quantity=int(row["reserved_quantity"]),
            received_quantity=int(row["received_quantity"]),
            remaining_quantity=int(row["remaining_quantity"]),
        )
        for row in rows
    ]
    return RequestOut(
        id=int(form["id"]),
        purpose=form["purpose"],
        status=form["status"],
        revision=int(form["revision"]),
        created_at=form["created_at"],
        updated_at=form["updated_at"],
        approved_at=form["approved_at"],
        lines=lines,
    )


class ReviewService:
    """Orchestrates Admin mandatory Donor review and Recipient exception review."""

    def __init__(
        self,
        inventory_service: InventoryService | None = None,
        request_service: RequestService | None = None,
    ) -> None:
        self.inventory_service: InventoryService = inventory_service or LocalInventoryPortAdapter()
        self.request_service: RequestService = request_service or LocalRequestPortAdapter()

    # ------------------------------------------------------------------
    # G6-01 & G6-02: Donor reviews
    # ------------------------------------------------------------------
    def list_donation_reviews(self) -> list[DonationOut]:
        with get_db() as conn:
            rows = conn.execute(
                "SELECT id FROM donation_forms "
                "WHERE status IN ('PENDING_REVIEW', 'NEEDS_REVIEW') "
                "ORDER BY CASE status WHEN 'PENDING_REVIEW' THEN 0 ELSE 1 END, created_at, id"
            ).fetchall()
            return [_load_donation_out(conn, int(r["id"])) for r in rows]

    def get_donation_detail(self, form_id: int) -> DonationOut:
        with get_db() as conn:
            return _load_donation_out(conn, form_id)

    def review_donation(
        self,
        form_id: int,
        payload: DonationReviewIn,
        *,
        admin_id: int,
    ) -> DonationOut:
        with get_db(write=True) as conn:
            form = conn.execute("SELECT * FROM donation_forms WHERE id = ?", (form_id,)).fetchone()
            if form is None:
                raise ReviewError(404, "DONATION_NOT_FOUND", f"Donation form {form_id} not found")

            if form["status"] != "PENDING_REVIEW":
                raise ReviewError(
                    409,
                    "DONATION_NOT_REVIEWABLE",
                    f"Donation form {form_id} has status {form['status']!r}, expected 'PENDING_REVIEW'",
                )

            if int(form["revision"]) != payload.revision:
                raise ReviewError(
                    409,
                    "REVISION_MISMATCH",
                    f"Form revision is {form['revision']}, payload specified {payload.revision}",
                )

            existing_final = conn.execute(
                "SELECT id FROM review_records "
                "WHERE donation_id = ? AND revision = ? AND decision IN ('APPROVED', 'REJECTED')",
                (form_id, payload.revision),
            ).fetchone()
            if existing_final is not None:
                raise ReviewError(409, "DUPLICATE_FINAL_REVIEW", "Final review already recorded for this revision")

            assessment = conn.execute(
                "SELECT * FROM ai_assessments "
                "WHERE donation_id = ? AND revision = ? ORDER BY id DESC LIMIT 1",
                (form_id, payload.revision),
            ).fetchone()
            if assessment is None:
                raise ReviewError(
                    409,
                    "AI_ASSESSMENT_REQUIRED",
                    "No AI assessment recorded for the current revision",
                )

            reason = payload.reason.strip()
            now = utc()

            if payload.decision in ("NEEDS_REVIEW", "REJECTED"):
                if payload.lots:
                    raise ReviewError(
                        422,
                        "LOTS_NOT_ALLOWED",
                        f"Cannot specify lots when decision is {payload.decision}",
                    )
                if not reason:
                    raise ReviewError(422, "REASON_REQUIRED", "A non-empty reason is required")

                conn.execute(
                    "INSERT INTO review_records(donation_id, revision, admin_id, source, decision, reason, created_at) "
                    "VALUES(?, ?, ?, 'ADMIN', ?, ?, ?)",
                    (form_id, payload.revision, admin_id, payload.decision, reason, now),
                )
                conn.execute(
                    "UPDATE donation_forms SET status = ?, updated_at = ? WHERE id = ?",
                    (payload.decision, now, form_id),
                )
                _write_audit(
                    conn,
                    actor_id=admin_id,
                    entity_type="donation_form",
                    entity_id=form_id,
                    event=f"DONATION_REVIEW_{payload.decision}",
                    detail={"revision": payload.revision, "reason": reason},
                )
                return _load_donation_out(conn, form_id)

            # Decision == APPROVED
            if assessment["status"] == "UNAVAILABLE" and not reason:
                raise ReviewError(
                    422,
                    "MANUAL_REASON_REQUIRED",
                    "Explicit reason is required when approving under UNAVAILABLE AI assessment",
                )

            if not payload.lots:
                raise ReviewError(422, "LOTS_REQUIRED", "At least one approved lot is required for approval")

            line_rows = conn.execute(
                "SELECT * FROM donation_lines WHERE donation_id = ? ORDER BY line_order, id",
                (form_id,),
            ).fetchall()
            lines_by_id = {int(r["id"]): r for r in line_rows}

            min_expiry_cfg = _read_setting(conn, "min_expiry_days", 0)
            min_expiry_days = int(min_expiry_cfg) if isinstance(min_expiry_cfg, int) and min_expiry_cfg > 0 else 0
            today_vn = datetime.now(VN_TZ).date()

            qty_by_line: dict[int, int] = {}
            for idx, lot in enumerate(payload.lots):
                src = lines_by_id.get(lot.donation_line_id)
                if src is None:
                    raise ReviewError(
                        422,
                        "INVALID_DONATION_LINE",
                        f"Lot references donation_line_id={lot.donation_line_id} not belonging to form {form_id}",
                    )
                if src["condition"] == "UNUSABLE":
                    raise ReviewError(
                        422,
                        "UNUSABLE_SOURCE_LINE",
                        f"Cannot approve lots from UNUSABLE donation line {lot.donation_line_id}",
                    )
                if lot.item_type_id != src["item_type_id"]:
                    raise ReviewError(
                        422,
                        "CANONICAL_TYPE_MISMATCH",
                        f"Lot item_type_id {lot.item_type_id!r} != source line {src['item_type_id']!r}",
                    )

                try:
                    check_supply_safety(
                        Supply(
                            lot_id=idx + 1,
                            item_type_id=lot.item_type_id,
                            subtype=lot.subtype,
                            attributes=lot.attributes,
                            condition=lot.condition,
                            expiry_date=lot.expiry_date,
                            quantity=lot.quantity,
                        ),
                        today_vn,
                        min_expiry_days=min_expiry_days,
                    )
                except VerificationError as exc:
                    raise ReviewError(422, exc.code, str(exc)) from exc

                qty_by_line[lot.donation_line_id] = qty_by_line.get(lot.donation_line_id, 0) + lot.quantity

            for line_id, approved_qty in qty_by_line.items():
                src = lines_by_id[line_id]
                if approved_qty > int(src["quantity"]):
                    raise ReviewError(
                        422,
                        "APPROVED_EXCEEDS_QUANTITY",
                        f"Approved quantity {approved_qty} exceeds line {line_id} quantity {src['quantity']}",
                    )
                has_image = conn.execute(
                    "SELECT 1 FROM donation_images WHERE donation_line_id = ? AND revision = ? LIMIT 1",
                    (line_id, payload.revision),
                ).fetchone()
                if has_image is None:
                    raise ReviewError(
                        422,
                        "CURRENT_REVISION_IMAGE_REQUIRED",
                        f"Donation line {line_id} has no evidence image for revision {payload.revision}",
                    )

            # Trigger-safe sequence:
            # 1. review_records (ADMIN, APPROVED) -> unlocks donor_approval_guard
            # 2. donation_lines.approved_quantity + donation_forms APPROVED -> unlocks lot_insert_guard
            # 3. G3 create_approved_lots on the same conn
            # 4. verify exact totals & write audit_events
            conn.execute(
                "INSERT INTO review_records(donation_id, revision, admin_id, source, decision, reason, created_at) "
                "VALUES(?, ?, ?, 'ADMIN', 'APPROVED', ?, ?)",
                (form_id, payload.revision, admin_id, reason, now),
            )
            for line_id in lines_by_id:
                conn.execute(
                    "UPDATE donation_lines SET approved_quantity = ?, updated_at = ? WHERE id = ?",
                    (qty_by_line.get(line_id, 0), now, line_id),
                )
            conn.execute(
                "UPDATE donation_forms SET status = 'APPROVED', approved_at = ?, updated_at = ? WHERE id = ?",
                (now, now, form_id),
            )

            created_lot_ids = self.inventory_service.create_approved_lots(conn, form_id, payload)
            if len(created_lot_ids) != len(payload.lots):
                raise ReviewError(
                    500,
                    "LOT_CREATION_COUNT_MISMATCH",
                    f"Expected {len(payload.lots)} lots created, got {len(created_lot_ids)}",
                )

            # Post-check lot totals per line inside the same transaction
            for line_id, expected_qty in qty_by_line.items():
                actual_row = conn.execute(
                    "SELECT coalesce(sum(approved_quantity), 0) AS total "
                    "FROM inventory_lots WHERE donation_line_id = ?",
                    (line_id,),
                ).fetchone()
                if int(actual_row["total"]) != expected_qty:
                    raise ReviewError(
                        500,
                        "LOT_TOTAL_MISMATCH",
                        f"Lot sum {actual_row['total']} != approved_quantity {expected_qty} for line {line_id}",
                    )

            _write_audit(
                conn,
                actor_id=admin_id,
                entity_type="donation_form",
                entity_id=form_id,
                event="DONATION_REVIEW_APPROVED",
                detail={
                    "revision": payload.revision,
                    "reason": reason,
                    "lot_ids": created_lot_ids,
                    "approved_by_line": qty_by_line,
                },
            )
            return _load_donation_out(conn, form_id)

    # ------------------------------------------------------------------
    # G6-03: Recipient exception reviews
    # ------------------------------------------------------------------
    def list_request_reviews(self) -> list[RequestOut]:
        with get_db() as conn:
            rows = conn.execute(
                "SELECT id FROM request_forms WHERE status = 'NEEDS_REVIEW' ORDER BY created_at, id"
            ).fetchall()
            return [_load_request_out(conn, int(r["id"])) for r in rows]

    def get_request_detail(self, form_id: int) -> RequestOut:
        with get_db() as conn:
            return _load_request_out(conn, form_id)

    def review_request(
        self,
        form_id: int,
        payload: ReviewIn,
        *,
        admin_id: int,
    ) -> RequestOut:
        with get_db(write=True) as conn:
            form = conn.execute("SELECT * FROM request_forms WHERE id = ?", (form_id,)).fetchone()
            if form is None:
                raise ReviewError(404, "REQUEST_NOT_FOUND", f"Request form {form_id} not found")

            # Admin handles ONLY exception requests in NEEDS_REVIEW
            if form["status"] != "NEEDS_REVIEW":
                raise ReviewError(
                    409,
                    "REQUEST_NOT_IN_EXCEPTION_REVIEW",
                    f"Request form {form_id} has status {form['status']!r}, expected 'NEEDS_REVIEW'",
                )

            if int(form["revision"]) != payload.revision:
                raise ReviewError(
                    409,
                    "REVISION_MISMATCH",
                    f"Form revision is {form['revision']}, payload specified {payload.revision}",
                )

            existing_final = conn.execute(
                "SELECT id FROM review_records "
                "WHERE request_id = ? AND revision = ? AND decision IN ('APPROVED', 'REJECTED')",
                (form_id, payload.revision),
            ).fetchone()
            if existing_final is not None:
                raise ReviewError(409, "DUPLICATE_FINAL_REVIEW", "Final review already recorded for this revision")

            reason = payload.reason.strip()
            now = utc()

            if payload.decision == "NEEDS_REVIEW":
                if not reason:
                    raise ReviewError(422, "REASON_REQUIRED", "A non-empty reason is required")
                conn.execute(
                    "INSERT INTO review_records(request_id, revision, admin_id, source, decision, reason, created_at) "
                    "VALUES(?, ?, ?, 'ADMIN', 'NEEDS_REVIEW', ?, ?)",
                    (form_id, payload.revision, admin_id, reason, now),
                )
                conn.execute(
                    "UPDATE request_forms SET updated_at = ? WHERE id = ?",
                    (now, form_id),
                )
                _write_audit(
                    conn,
                    actor_id=admin_id,
                    entity_type="request_form",
                    entity_id=form_id,
                    event="REQUEST_REVIEW_NEEDS_REVIEW",
                    detail={"revision": payload.revision, "reason": reason},
                )
                return _load_request_out(conn, form_id)

            line_rows = conn.execute(
                "SELECT * FROM request_lines WHERE request_id = ? ORDER BY line_order, id",
                (form_id,),
            ).fetchall()
            if not line_rows:
                raise ReviewError(422, "EMPTY_REQUEST", f"Request form {form_id} has no lines")

            if payload.decision == "REJECTED":
                if not reason:
                    raise ReviewError(422, "REASON_REQUIRED", "A non-empty reason is required")
                conn.execute(
                    "INSERT INTO review_records(request_id, revision, admin_id, source, decision, reason, created_at) "
                    "VALUES(?, ?, ?, 'ADMIN', 'REJECTED', ?, ?)",
                    (form_id, payload.revision, admin_id, reason, now),
                )
                conn.execute(
                    "UPDATE request_forms SET status = 'REJECTED', updated_at = ? WHERE id = ?",
                    (now, form_id),
                )
                released: dict[int, int] = {}
                for row in line_rows:
                    line_id = int(row["id"])
                    held_row = conn.execute(
                        "SELECT held FROM v_token_held WHERE request_line_id = ?",
                        (line_id,),
                    ).fetchone()
                    held = int(held_row["held"]) if held_row else 0
                    if held > 0:
                        event_key = f"review-reject:req:{form_id}:r{payload.revision}:line:{line_id}"
                        self.request_service.release_tokens(conn, line_id, held, event_key)
                        released[line_id] = held

                _write_audit(
                    conn,
                    actor_id=admin_id,
                    entity_type="request_form",
                    entity_id=form_id,
                    event="REQUEST_REVIEW_REJECTED",
                    detail={"revision": payload.revision, "reason": reason, "released_tokens": released},
                )
                return _load_request_out(conn, form_id)

            # Decision == APPROVED: fail closed if token policy is still DRAFT
            policy_status = _read_setting(conn, "policy_status", "DRAFT")
            if policy_status == "DRAFT":
                raise ReviewError(
                    409,
                    "POLICY_DRAFT_BLOCKED",
                    "Cannot approve recipient request while token policy_status is DRAFT",
                )

            # Revalidate hard catalog rules + active token hold (Admin cannot bypass quota)
            for row in line_rows:
                item_row = conn.execute(
                    "SELECT active FROM item_types WHERE id = ?",
                    (row["item_type_id"],),
                ).fetchone()
                if item_row is None or int(item_row["active"]) != 1:
                    raise ReviewError(
                        422,
                        "INACTIVE_ITEM_TYPE",
                        f"Item type {row['item_type_id']!r} is inactive or missing",
                    )
                try:
                    validate_attributes(
                        row["item_type_id"],
                        row["subtype"],
                        json.loads(row["requirements_json"]),
                        supply=False,
                    )
                except ValueError as exc:
                    raise ReviewError(
                        422,
                        "INVALID_REQUEST_LINE",
                        f"Request line {row['id']} failed hard validation: {exc}",
                    ) from exc

                held_row = conn.execute(
                    "SELECT held FROM v_token_held WHERE request_line_id = ?",
                    (row["id"],),
                ).fetchone()
                held = int(held_row["held"]) if held_row else 0
                if held <= 0:
                    raise ReviewError(
                        409,
                        "TOKEN_HOLD_MISSING",
                        f"Request line {row['id']} has no held token quota; Admin cannot bypass quota",
                    )

            # Trigger-safe sequence:
            # 1. review_records (ADMIN, APPROVED) -> unlocks recipient_approval_guard
            # 2. G4 enter_queue on the same conn
            conn.execute(
                "INSERT INTO review_records(request_id, revision, admin_id, source, decision, reason, created_at) "
                "VALUES(?, ?, ?, 'ADMIN', 'APPROVED', ?, ?)",
                (form_id, payload.revision, admin_id, reason, now),
            )
            self.request_service.enter_queue(conn, form_id, payload)

            refreshed = conn.execute(
                "SELECT status, approved_at FROM request_forms WHERE id = ?",
                (form_id,),
            ).fetchone()
            if refreshed is None or refreshed["status"] != "APPROVED" or refreshed["approved_at"] is None:
                raise ReviewError(
                    500,
                    "ENTER_QUEUE_INCOMPLETE",
                    "RequestService.enter_queue did not transition form to APPROVED",
                )

            _write_audit(
                conn,
                actor_id=admin_id,
                entity_type="request_form",
                entity_id=form_id,
                event="REQUEST_REVIEW_APPROVED",
                detail={"revision": payload.revision, "reason": reason},
            )
            return _load_request_out(conn, form_id)