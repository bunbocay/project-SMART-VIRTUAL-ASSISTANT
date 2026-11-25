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
from app.v3.catalog import BY_ID, validate_attributes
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

ALLOWED_IMAGE_MIMES = frozenset({"image/jpeg", "image/png", "image/webp"})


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
        line_rows = conn.execute(
            "SELECT id, quantity, token_cost FROM request_lines WHERE request_id = ? ORDER BY id",
            (request_id,),
        ).fetchall()
        for row in line_rows:
            required = int(row["quantity"]) * int(row["token_cost"])
            held_row = conn.execute(
                "SELECT held FROM v_token_held WHERE request_line_id = ?",
                (row["id"],),
            ).fetchone()
            held = int(held_row["held"]) if held_row else 0
            if held < required:
                raise ReviewError(
                    409,
                    "INSUFFICIENT_TOKEN_HOLD",
                    f"Request line {row['id']} holds {held} tokens, requires {required}",
                )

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
            raise ReviewError(422, "INVALID_SETTLE_QUANTITY", "Settled received quantity must be positive")
        line = conn.execute(
            "SELECT token_cost FROM request_lines WHERE id = ?",
            (request_line_id,),
        ).fetchone()
        if line is None:
            raise ReviewError(404, "REQUEST_LINE_NOT_FOUND", f"Request line {request_line_id} not found")

        required_tokens = received * int(line["token_cost"])
        existing = conn.execute(
            "SELECT request_line_id, kind, amount FROM token_events WHERE event_key = ?",
            (event_key,),
        ).fetchone()
        if existing is not None:
            if (
                int(existing["request_line_id"]) == request_line_id
                and existing["kind"] == "CONSUME"
                and int(existing["amount"]) == required_tokens
            ):
                return
            raise ReviewError(409, "EVENT_KEY_CONFLICT", f"Conflicting token event_key {event_key}")

        held_row = conn.execute(
            "SELECT held FROM v_token_held WHERE request_line_id = ?",
            (request_line_id,),
        ).fetchone()
        held = int(held_row["held"]) if held_row else 0
        if held < required_tokens:
            raise ReviewError(
                409,
                "INSUFFICIENT_TOKEN_HOLD",
                f"Cannot settle {required_tokens} tokens on request line {request_line_id}; only {held} held",
            )

        conn.execute(
            "INSERT INTO token_events(request_line_id, kind, amount, event_key, period, created_at) "
            "VALUES(?, 'CONSUME', ?, ?, ?, ?)",
            (request_line_id, required_tokens, event_key, _vn_period_now(), utc()),
        )

    def release_tokens(
        self,
        conn: sqlite3.Connection,
        request_line_id: int,
        quantity: int,
        event_key: str,
    ) -> None:
        if quantity <= 0:
            raise ReviewError(422, "INVALID_RELEASE_QUANTITY", "Released token amount must be positive")
        existing = conn.execute(
            "SELECT request_line_id, kind, amount FROM token_events WHERE event_key = ?",
            (event_key,),
        ).fetchone()
        if existing is not None:
            if (
                int(existing["request_line_id"]) == request_line_id
                and existing["kind"] == "RELEASE"
                and int(existing["amount"]) == quantity
            ):
                return
            raise ReviewError(409, "EVENT_KEY_CONFLICT", f"Conflicting token event_key {event_key}")

        held_row = conn.execute(
            "SELECT held FROM v_token_held WHERE request_line_id = ?",
            (request_line_id,),
        ).fetchone()
        held = int(held_row["held"]) if held_row else 0
        if held < quantity:
            raise ReviewError(
                409,
                "INSUFFICIENT_TOKEN_HOLD",
                f"Cannot release {quantity} tokens on request line {request_line_id}; only {held} held",
            )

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
        *,
        strict_ports: bool = False,
    ) -> None:
        if strict_ports and (inventory_service is None or request_service is None):
            raise RuntimeError("Real G3 InventoryService and G4 RequestService are required when strict_ports=True")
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

                # Check catalog active state in DB (P1-01)
                item_db = conn.execute(
                    "SELECT active FROM item_types WHERE id = ?",
                    (lot.item_type_id,),
                ).fetchone()
                if item_db is None or int(item_db["active"]) != 1:
                    raise ReviewError(
                        422,
                        "INACTIVE_ITEM_TYPE",
                        f"Item type {lot.item_type_id!r} is inactive or missing in catalog",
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
                img_rows = conn.execute(
                    "SELECT id, storage_key, mime_type, byte_size, sha256 "
                    "FROM donation_images WHERE donation_line_id = ? AND revision = ?",
                    (line_id, payload.revision),
                ).fetchall()
                if not img_rows:
                    raise ReviewError(
                        422,
                        "CURRENT_REVISION_IMAGE_REQUIRED",
                        f"Donation line {line_id} has no evidence image for revision {payload.revision}",
                    )
                for img in img_rows:
                    if (
                        not img["storage_key"]
                        or img["mime_type"] not in ALLOWED_IMAGE_MIMES
                        or int(img["byte_size"]) <= 0
                        or len(img["sha256"]) != 64
                    ):
                        raise ReviewError(
                            422,
                            "INVALID_EVIDENCE_IMAGE",
                            f"Donation image {img['id']} has invalid metadata for revision {payload.revision}",
                        )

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

    def _validate_recipient_quota_and_holds(
        self,
        conn: sqlite3.Connection,
        form: sqlite3.Row,
        line_rows: list[sqlite3.Row],
    ) -> None:
        """Fail-closed validation of policy status, hard rules, exact token holds, allowance, and family caps."""
        policy_status = _read_setting(conn, "policy_status", "DRAFT")
        if policy_status != "ACTIVE":
            raise ReviewError(
                409,
                "POLICY_NOT_ACTIVE",
                f"Cannot approve recipient request while token policy_status is {policy_status!r}",
            )

        monthly_allowance = _read_setting(conn, "monthly_tokens", None)
        if type(monthly_allowance) is not int or monthly_allowance <= 0:
            raise ReviewError(
                409,
                "INVALID_TOKEN_POLICY",
                "Token policy monthly_tokens is missing or invalid",
            )

        family_caps = _read_setting(conn, "family_caps", {})
        if family_caps is not None and not isinstance(family_caps, dict):
            raise ReviewError(409, "INVALID_TOKEN_POLICY", "Token policy family_caps must be an object")

        recipient_id = int(form["recipient_id"])
        total_required_tokens = 0
        family_qty_in_form: dict[str, int] = {}

        for row in line_rows:
            line_id = int(row["id"])
            item_type_id = row["item_type_id"]
            item_row = conn.execute(
                "SELECT active, token_cost FROM item_types WHERE id = ?",
                (item_type_id,),
            ).fetchone()
            if item_row is None or int(item_row["active"]) != 1:
                raise ReviewError(
                    422,
                    "INACTIVE_ITEM_TYPE",
                    f"Item type {item_type_id!r} is inactive or missing",
                )

            try:
                validate_attributes(
                    item_type_id,
                    row["subtype"],
                    json.loads(row["requirements_json"]),
                    supply=False,
                )
            except ValueError as exc:
                raise ReviewError(
                    422,
                    "INVALID_REQUEST_LINE",
                    f"Request line {line_id} failed hard validation: {exc}",
                ) from exc

            qty = int(row["quantity"])
            cost = int(row["token_cost"])
            required_hold = qty * cost
            total_required_tokens += required_hold

            held_row = conn.execute(
                "SELECT held FROM v_token_held WHERE request_line_id = ?",
                (line_id,),
            ).fetchone()
            held = int(held_row["held"]) if held_row else 0
            if held < required_hold:
                raise ReviewError(
                    409,
                    "INSUFFICIENT_TOKEN_HOLD",
                    f"Request line {line_id} holds {held} tokens, but requires {required_hold} ({qty} x {cost})",
                )

            catalog_item = BY_ID.get(item_type_id)
            if catalog_item is not None:
                fam = catalog_item["family"]
                family_qty_in_form[fam] = family_qty_in_form.get(fam, 0) + qty

        # Check monthly quota across all active holds + current VN month consumption for recipient
        current_period = _vn_period_now()
        total_held_row = conn.execute(
            "SELECT coalesce(sum(held), 0) AS total_held FROM v_token_held WHERE recipient_id = ?",
            (recipient_id,),
        ).fetchone()
        total_held = int(total_held_row["total_held"]) if total_held_row else 0

        total_used_row = conn.execute(
            "SELECT coalesce(sum(e.amount), 0) AS total_used "
            "FROM token_events e "
            "JOIN request_lines ql ON ql.id = e.request_line_id "
            "JOIN request_forms rf ON rf.id = ql.request_id "
            "WHERE rf.recipient_id = ? AND e.kind = 'CONSUME' AND e.period = ?",
            (recipient_id, current_period),
        ).fetchone()
        total_used = int(total_used_row["total_used"]) if total_used_row else 0

        if total_held + total_used > monthly_allowance or total_required_tokens > monthly_allowance:
            raise ReviewError(
                409,
                "QUOTA_EXCEEDED",
                f"Recipient {recipient_id} token commitment ({total_held + total_used}) exceeds allowance ({monthly_allowance})",
            )

        # Check family caps if configured
        if isinstance(family_caps, dict):
            for fam, cap in family_caps.items():
                if type(cap) is not int or cap < 0:
                    continue
                same_fam_ids = [iid for iid, spec in BY_ID.items() if spec["family"] == fam]
                if not same_fam_ids:
                    continue
                placeholders = ",".join("?" for _ in same_fam_ids)
                open_other_row = conn.execute(
                    f"SELECT coalesce(sum(ql.approved_quantity - ql.cancelled_quantity), 0) AS open_qty "
                    f"FROM request_lines ql JOIN request_forms rf ON rf.id = ql.request_id "
                    f"WHERE rf.recipient_id = ? AND rf.id <> ? AND rf.status = 'APPROVED' "
                    f"AND ql.item_type_id IN ({placeholders})",
                    (recipient_id, int(form["id"]), *same_fam_ids),
                ).fetchone()
                existing_fam_qty = int(open_other_row["open_qty"]) if open_other_row else 0
                if existing_fam_qty + family_qty_in_form.get(fam, 0) > cap:
                    raise ReviewError(
                        409,
                        "FAMILY_CAP_EXCEEDED",
                        f"Family {fam!r} quantity exceeds cap {cap} for recipient {recipient_id}",
                    )

        # Delegate additional G4-specific validation if G4 real service exposes it
        validator = getattr(self.request_service, "validate_for_manual_approval", None)
        if callable(validator):
            validator(conn, int(form["id"]), int(form["revision"]))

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

            # Admin handles ONLY exception requests in NEEDS_REVIEW (never re-reviews auto-approved)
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

            # Decision == APPROVED: require current-revision AI assessment + strict quota & hold check (P0-01 & P1-04)
            assessment = conn.execute(
                "SELECT * FROM ai_assessments "
                "WHERE request_id = ? AND revision = ? ORDER BY id DESC LIMIT 1",
                (form_id, payload.revision),
            ).fetchone()
            if assessment is None:
                raise ReviewError(
                    409,
                    "AI_ASSESSMENT_REQUIRED",
                    "No AI assessment recorded for the current request revision",
                )
            if assessment["status"] == "UNAVAILABLE" and not reason:
                raise ReviewError(
                    422,
                    "MANUAL_REASON_REQUIRED",
                    "Explicit reason is required when approving under UNAVAILABLE AI assessment",
                )

            self._validate_recipient_quota_and_holds(conn, form, line_rows)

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

            # Postcondition verification on every line
            post_lines = conn.execute(
                "SELECT id, quantity, approved_quantity, token_cost FROM request_lines WHERE request_id = ?",
                (form_id,),
            ).fetchall()
            for pl in post_lines:
                if int(pl["approved_quantity"]) != int(pl["quantity"]):
                    raise ReviewError(
                        500,
                        "ENTER_QUEUE_QUANTITY_MISMATCH",
                        f"Line {pl['id']} approved_quantity {pl['approved_quantity']} != {pl['quantity']}",
                    )
                held_after = conn.execute(
                    "SELECT held FROM v_token_held WHERE request_line_id = ?",
                    (pl["id"],),
                ).fetchone()
                if not held_after or int(held_after["held"]) < int(pl["approved_quantity"]) * int(pl["token_cost"]):
                    raise ReviewError(
                        409,
                        "INSUFFICIENT_TOKEN_HOLD",
                        f"Postcondition hold check failed on request line {pl['id']}",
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