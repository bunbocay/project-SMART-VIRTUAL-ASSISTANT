"""Allocation run decision, owner-scoped results, and online handover (G6-05 & G6-06).

All state transitions run inside ``get_db(write=True)`` and pass the active
connection directly to the G4 ``RequestService`` port for token settlement.
"""
from __future__ import annotations
from dataclasses import dataclass
from app.v3.database import SCHEMA_VERSION, get_db

import json
import sqlite3
from datetime import datetime
from typing import Any

from app.v3.auth import utc
from app.v3.contracts import (
    AllocationLine,
    DecisionIn,
    Demand,
    HandoverIn,
    Proposal,
    ResultOut,
    RunOut,
    Snapshot,
    Supply,
    UserOut,
)
from app.v3.database import get_db
from app.v3.ports import RequestService
from app.v3.review_service import LocalRequestPortAdapter, _read_setting, _write_audit
from app.v3.verification import (
    VN_TZ,
    AllocationVerifier,
    VerificationError,
    check_pair_compatibility,
)


class ResultError(Exception):
    """Domain error mapped to HTTP status codes in the admin router."""

    def __init__(self, status_code: int, code: str, message: str) -> None:
        self.status_code = status_code
        self.code = code
        self.message = message
        super().__init__(f"[{code}] {message}")


class _StaleRunError(Exception):
    """Internal signal to roll back approval cleanly before marking a run STALE."""

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        self.message = message
        super().__init__(message)


def _load_run_out(conn: sqlite3.Connection, run_id: int) -> RunOut:
    run = conn.execute("SELECT * FROM allocation_runs WHERE id = ?", (run_id,)).fetchone()
    if run is None:
        raise ResultError(404, "RUN_NOT_FOUND", f"Allocation run {run_id} not found")
    line_rows = conn.execute(
        "SELECT lot_id, request_line_id, quantity FROM allocation_lines WHERE run_id = ? ORDER BY id",
        (run_id,),
    ).fetchall()
    raw_metrics = json.loads(run["metrics_json"])
    metrics = {k: float(v) for k, v in raw_metrics.items() if isinstance(v, (int, float)) and not isinstance(v, bool)}
    proposal = Proposal(
        algorithm=run["algorithm"],
        lines=[
            AllocationLine(
                lot_id=int(r["lot_id"]),
                request_line_id=int(r["request_line_id"]),
                quantity=int(r["quantity"]),
            )
            for r in line_rows
        ],
        metrics=metrics,
    )
    return RunOut(
        id=int(run["id"]),
        algorithm=run["algorithm"],
        status=run["status"],
        created_at=run["created_at"],
        proposal=proposal,
    )


def _row_to_result_out(row: sqlite3.Row) -> ResultOut:
    return ResultOut(
        commitment_id=int(row["id"]),
        run_id=int(row["run_id"]),
        lot_id=int(row["lot_id"]),
        request_line_id=int(row["request_line_id"]),
        item_type_id=row["item_type_id"],
        quantity=int(row["quantity"]),
        received_quantity=int(row["received_quantity"]),
        cancelled_quantity=int(row["cancelled_quantity"]),
        reserved_quantity=int(row["reserved_quantity"]),
        ready_at=row["ready_at"],
    )


def _load_result_row(conn: sqlite3.Connection, commitment_id: int) -> sqlite3.Row | None:
    return conn.execute(
        "SELECT v.*, l.item_type_id, df.donor_id, rf.recipient_id "
        "FROM v_commitment_quantities v "
        "JOIN inventory_lots l ON l.id = v.lot_id "
        "JOIN donation_lines dl ON dl.id = l.donation_line_id "
        "JOIN donation_forms df ON df.id = dl.donation_id "
        "JOIN request_lines rl ON rl.id = v.request_line_id "
        "JOIN request_forms rf ON rf.id = rl.request_id "
        "WHERE v.id = ?",
        (commitment_id,),
    ).fetchone()


def _check_handover_idempotency(
    conn: sqlite3.Connection,
    *,
    commitment_id: int,
    actor_id: int,
    kind: str,
    quantity: int,
    reason: str,
    event_key: str,
) -> bool:
    """Return True if exact retry already processed; raise 409 on payload mismatch."""
    existing = conn.execute(
        "SELECT commitment_id, actor_id, kind, quantity, reason "
        "FROM handover_events WHERE event_key = ?",
        (event_key,),
    ).fetchone()
    if existing is None:
        return False
    if (
        int(existing["commitment_id"]) == commitment_id
        and int(existing["actor_id"]) == actor_id
        and existing["kind"] == kind
        and int(existing["quantity"]) == quantity
        and existing["reason"] == reason
    ):
        return True
    raise ResultError(
        409,
        "EVENT_KEY_CONFLICT",
        f"event_key {event_key!r} already used for a different handover operation",
    )


class ResultService:
    """Orchestrates atomic allocation approval, results visibility, and online handover."""

    def __init__(
        self,
        verifier: AllocationVerifier | None = None,
        request_service: RequestService | None = None,
    ) -> None:
        self.verifier = verifier or AllocationVerifier()
        self.request_service: RequestService = request_service or LocalRequestPortAdapter()

    # ------------------------------------------------------------------
    # G6-05: Allocation run decision (PROPOSED -> APPROVED/REJECTED/STALE)
    # ------------------------------------------------------------------
    def _mark_run_stale(self, run_id: int, *, admin_id: int, code: str, message: str) -> None:
        with get_db(write=True) as conn:
            row = conn.execute("SELECT status FROM allocation_runs WHERE id = ?", (run_id,)).fetchone()
            if row is None or row["status"] != "PROPOSED":
                return
            now = utc()
            conn.execute(
                "UPDATE allocation_runs SET status = 'STALE', updated_at = ? WHERE id = ?",
                (now, run_id),
            )
            _write_audit(
                conn,
                actor_id=admin_id,
                entity_type="allocation_run",
                entity_id=run_id,
                event="ALLOCATION_RUN_STALE",
                detail={"code": code, "reason": message},
            )

    def _insert_commitments(
        self,
        conn: sqlite3.Connection,
        line_rows: list[sqlite3.Row],
        now: str,
    ) -> list[int]:
        commitment_ids: list[int] = []
        for row in line_rows:
            cur = conn.execute(
                "INSERT INTO commitments(allocation_line_id, quantity, created_at, updated_at) "
                "VALUES(?, ?, ?, ?)",
                (int(row["id"]), int(row["quantity"]), now, now),
            )
            assert cur.lastrowid is not None
            commitment_ids.append(int(cur.lastrowid))
        return commitment_ids

    def decide_run(
        self,
        run_id: int,
        payload: DecisionIn,
        *,
        admin_id: int,
    ) -> RunOut:
        reason = payload.reason.strip()
        try:
            with get_db(write=True) as conn:
                run = conn.execute("SELECT * FROM allocation_runs WHERE id = ?", (run_id,)).fetchone()
                if run is None:
                    raise ResultError(404, "RUN_NOT_FOUND", f"Allocation run {run_id} not found")

                if run["triggered_by"] == "BENCHMARK":
                    raise ResultError(
                        409,
                        "BENCHMARK_NOT_APPROVABLE",
                        f"Benchmark run {run_id} cannot be decided as an operational allocation",
                    )

                if run["status"] != "PROPOSED":
                    raise ResultError(
                        409,
                        "RUN_TERMINAL",
                        f"Allocation run {run_id} is already {run['status']!r}",
                    )

                now = utc()
                if payload.decision == "REJECTED":
                    conn.execute(
                        "UPDATE allocation_runs SET status = 'REJECTED', updated_at = ? WHERE id = ?",
                        (now, run_id),
                    )
                    _write_audit(
                        conn,
                        actor_id=admin_id,
                        entity_type="allocation_run",
                        entity_id=run_id,
                        event="ALLOCATION_RUN_REJECTED",
                        detail={"reason": reason},
                    )
                    return _load_run_out(conn, run_id)

                # Decision == APPROVED
                line_rows = conn.execute(
                    "SELECT id, lot_id, request_line_id, quantity "
                    "FROM allocation_lines WHERE run_id = ? ORDER BY id",
                    (run_id,),
                ).fetchall()

                try:
                    snapshot = Snapshot(**json.loads(run["snapshot_json"]))
                    config: dict[str, Any] = json.loads(run["config_json"])
                    raw_metrics: dict[str, Any] = json.loads(run["metrics_json"])
                    metrics_dict = {
                        k: float(v)
                        for k, v in raw_metrics.items()
                        if isinstance(v, (int, float)) and not isinstance(v, bool)
                    }
                    proposal = Proposal(
                        algorithm=run["algorithm"],
                        lines=[
                            AllocationLine(
                                lot_id=int(r["lot_id"]),
                                request_line_id=int(r["request_line_id"]),
                                quantity=int(r["quantity"]),
                            )
                            for r in line_rows
                        ],
                        metrics=metrics_dict,
                    )
                except Exception as exc:
                    raise ResultError(422, "CORRUPT_RUN_PAYLOAD", f"Invalid persisted run data: {exc}") from exc

                # 1. Independent offline verification against persisted snapshot & config
                try:
                    verified_metrics = self.verifier.verify_with_config(snapshot, proposal, config=config)
                except VerificationError as exc:
                    raise ResultError(422, exc.code, str(exc)) from exc

                # 2. Prevent approving two competing runs from the same batch_id
                batch_id = config.get("batch_id")
                if batch_id is not None:
                    competing = conn.execute(
                        "SELECT id FROM allocation_runs "
                        "WHERE id <> ? AND status = 'APPROVED' "
                        "AND json_extract(config_json, '$.batch_id') = ? LIMIT 1",
                        (run_id, batch_id),
                    ).fetchone()
                    if competing is not None:
                        raise _StaleRunError(
                            "BATCH_ALREADY_APPROVED",
                            f"Batch {batch_id!r} already has approved run {competing['id']}",
                        )

                # 3. Fail closed if any active balance in DB is negative
                neg = conn.execute(
                    "SELECT 1 FROM v_inventory_quantities WHERE available_quantity < 0 "
                    "UNION ALL "
                    "SELECT 1 FROM v_request_quantities WHERE remaining_quantity < 0 LIMIT 1"
                ).fetchone()
                if neg is not None:
                    raise ResultError(409, "NEGATIVE_BALANCE", "Negative balance detected; reconcile before approval")

                # 4. Live revalidation under write lock (guards against TOCTOU & live expiry)
                needed_supply: dict[int, int] = {}
                needed_demand: dict[int, int] = {}
                for row in line_rows:
                    lid = int(row["lot_id"])
                    rlid = int(row["request_line_id"])
                    qty = int(row["quantity"])
                    needed_supply[lid] = needed_supply.get(lid, 0) + qty
                    needed_demand[rlid] = needed_demand.get(rlid, 0) + qty

                min_expiry_cfg = config.get("min_expiry_days")
                if min_expiry_cfg is None:
                    min_expiry_cfg = _read_setting(conn, "min_expiry_days", 0)
                min_expiry_days = (
                    int(min_expiry_cfg) if isinstance(min_expiry_cfg, int) and min_expiry_cfg > 0 else 0
                )
                attr_ops = config.get("attribute_operators")
                effective_ops = attr_ops if isinstance(attr_ops, dict) else self.verifier.attribute_operators
                today_vn = datetime.now(VN_TZ).date()

                live_supplies: dict[int, Supply] = {}
                for lot_id, req_qty in needed_supply.items():
                    lot_row = conn.execute(
                        "SELECT * FROM v_inventory_quantities WHERE id = ?",
                        (lot_id,),
                    ).fetchone()
                    if lot_row is None or lot_row["status"] != "AVAILABLE":
                        raise _StaleRunError("STALE_SUPPLY", f"Lot {lot_id} is no longer AVAILABLE")
                    avail = int(lot_row["available_quantity"])
                    if avail < req_qty:
                        raise _StaleRunError(
                            "STALE_SUPPLY",
                            f"Lot {lot_id} live available {avail} < required {req_qty}",
                        )
                    live_supplies[lot_id] = Supply(
                        lot_id=lot_id,
                        item_type_id=lot_row["item_type_id"],
                        subtype=lot_row["subtype"],
                        attributes=json.loads(lot_row["attributes_json"]),
                        condition=lot_row["condition"],
                        expiry_date=lot_row["expiry_date"],
                        quantity=avail,
                    )

                live_demands: dict[int, Demand] = {}
                for req_line_id, req_qty in needed_demand.items():
                    req_row = conn.execute(
                        "SELECT * FROM v_request_quantities WHERE id = ?",
                        (req_line_id,),
                    ).fetchone()
                    if req_row is None or req_row["form_status"] != "APPROVED":
                        raise _StaleRunError(
                            "STALE_DEMAND",
                            f"Request line {req_line_id} is no longer APPROVED",
                        )
                    rem = int(req_row["remaining_quantity"])
                    if rem < req_qty:
                        raise _StaleRunError(
                            "STALE_DEMAND",
                            f"Request line {req_line_id} live remaining {rem} < required {req_qty}",
                        )
                    live_demands[req_line_id] = Demand(
                        request_id=int(req_row["request_id"]),
                        request_line_id=req_line_id,
                        line_order=int(req_row["line_order"]),
                        approved_at=req_row["approved_at"],
                        item_type_id=req_row["item_type_id"],
                        subtype=req_row["subtype"],
                        requirements=json.loads(req_row["requirements_json"]),
                        min_condition=req_row["min_condition"],
                        quantity=rem,
                    )

                for row in line_rows:
                    try:
                        check_pair_compatibility(
                            live_supplies[int(row["lot_id"])],
                            live_demands[int(row["request_line_id"])],
                            today_vn,
                            min_expiry_days=min_expiry_days,
                            attribute_operators=effective_ops,
                        )
                    except VerificationError as exc:
                        raise _StaleRunError("STALE_COMPATIBILITY", str(exc)) from exc

                # 5. Atomic commit: APPROVED first (unlocks commitment_insert_guard), then all commitments
                conn.execute(
                    "UPDATE allocation_runs "
                    "SET status = 'APPROVED', approved_by = ?, approved_at = ?, updated_at = ? "
                    "WHERE id = ?",
                    (admin_id, now, now, run_id),
                )
                commitment_ids = self._insert_commitments(conn, line_rows, now)

                _write_audit(
                    conn,
                    actor_id=admin_id,
                    entity_type="allocation_run",
                    entity_id=run_id,
                    event="ALLOCATION_RUN_APPROVED",
                    detail={
                        "reason": reason,
                        "commitment_ids": commitment_ids,
                        "verified_total_allocated": verified_metrics.total_allocated,
                    },
                )
                return _load_run_out(conn, run_id)
        except _StaleRunError as stale:
            self._mark_run_stale(run_id, admin_id=admin_id, code=stale.code, message=stale.message)
            raise ResultError(409, stale.code, stale.message) from stale

    # ------------------------------------------------------------------
    # G6-06: Owner-scoped results & online handover
    # ------------------------------------------------------------------
    def list_results(self, user: UserOut) -> list[ResultOut]:
        with get_db() as conn:
            base_sql = (
                "SELECT v.*, l.item_type_id "
                "FROM v_commitment_quantities v "
                "JOIN inventory_lots l ON l.id = v.lot_id "
                "JOIN donation_lines dl ON dl.id = l.donation_line_id "
                "JOIN donation_forms df ON df.id = dl.donation_id "
                "JOIN request_lines rl ON rl.id = v.request_line_id "
                "JOIN request_forms rf ON rf.id = rl.request_id "
            )
            if user.role == "ADMIN":
                rows = conn.execute(base_sql + "ORDER BY v.id").fetchall()
            elif user.role == "DONOR":
                rows = conn.execute(base_sql + "WHERE df.donor_id = ? ORDER BY v.id", (user.id,)).fetchall()
            elif user.role == "RECIPIENT":
                rows = conn.execute(base_sql + "WHERE rf.recipient_id = ? ORDER BY v.id", (user.id,)).fetchall()
            else:
                raise ResultError(403, "ROLE_NOT_PERMITTED", f"Unsupported role {user.role!r}")
            return [_row_to_result_out(r) for r in rows]

    def mark_ready(
        self,
        commitment_id: int,
        payload: HandoverIn,
        *,
        donor_id: int,
    ) -> ResultOut:
        reason = payload.reason.strip()
        with get_db(write=True) as conn:
            row = _load_result_row(conn, commitment_id)
            if row is None or int(row["donor_id"]) != donor_id:
                raise ResultError(404, "COMMITMENT_NOT_FOUND", f"Commitment {commitment_id} not found")

            if _check_handover_idempotency(
                conn,
                commitment_id=commitment_id,
                actor_id=donor_id,
                kind="READY",
                quantity=payload.quantity,
                reason=reason,
                event_key=payload.event_key,
            ):
                return _row_to_result_out(row)

            reserved = int(row["reserved_quantity"])
            if reserved <= 0:
                raise ResultError(409, "COMMITMENT_NOT_OPEN", "Commitment has no open reserved quantity")
            if row["ready_at"] is not None:
                raise ResultError(409, "ALREADY_READY", "Commitment is already marked ready")
            # ADR09 open: schema has single ready_at timestamp (no ready_quantity column)
            if payload.quantity != reserved:
                raise ResultError(
                    422,
                    "PARTIAL_READY_NOT_SUPPORTED",
                    f"Ready quantity must equal full open reserved quantity ({reserved}) until ADR09 is finalized",
                )

            now = utc()
            conn.execute(
                "INSERT INTO handover_events(commitment_id, actor_id, kind, quantity, event_key, reason, created_at) "
                "VALUES(?, ?, 'READY', ?, ?, ?, ?)",
                (commitment_id, donor_id, payload.quantity, payload.event_key, reason, now),
            )
            conn.execute(
                "UPDATE commitments SET ready_at = ?, updated_at = ? WHERE id = ?",
                (now, now, commitment_id),
            )
            _write_audit(
                conn,
                actor_id=donor_id,
                entity_type="commitment",
                entity_id=commitment_id,
                event="HANDOVER_READY",
                detail={"quantity": payload.quantity, "event_key": payload.event_key, "reason": reason},
            )
            updated = _load_result_row(conn, commitment_id)
            assert updated is not None
            return _row_to_result_out(updated)

    def mark_received(
        self,
        commitment_id: int,
        payload: HandoverIn,
        *,
        recipient_id: int,
    ) -> ResultOut:
        reason = payload.reason.strip()
        with get_db(write=True) as conn:
            row = _load_result_row(conn, commitment_id)
            if row is None or int(row["recipient_id"]) != recipient_id:
                raise ResultError(404, "COMMITMENT_NOT_FOUND", f"Commitment {commitment_id} not found")

            if _check_handover_idempotency(
                conn,
                commitment_id=commitment_id,
                actor_id=recipient_id,
                kind="RECEIVED",
                quantity=payload.quantity,
                reason=reason,
                event_key=payload.event_key,
            ):
                return _row_to_result_out(row)

            if row["ready_at"] is None:
                raise ResultError(409, "COMMITMENT_NOT_READY", "Commitment must be marked READY before receipt")

            reserved = int(row["reserved_quantity"])
            if payload.quantity > reserved:
                raise ResultError(
                    409,
                    "EXCEEDS_RESERVED_QUANTITY",
                    f"Received quantity {payload.quantity} exceeds open reserved quantity {reserved}",
                )

            now = utc()
            conn.execute(
                "INSERT INTO handover_events(commitment_id, actor_id, kind, quantity, event_key, reason, created_at) "
                "VALUES(?, ?, 'RECEIVED', ?, ?, ?, ?)",
                (commitment_id, recipient_id, payload.quantity, payload.event_key, reason, now),
            )
            conn.execute(
                "UPDATE commitments SET received_quantity = received_quantity + ?, updated_at = ? WHERE id = ?",
                (payload.quantity, now, commitment_id),
            )
            self.request_service.settle_tokens(
                conn,
                int(row["request_line_id"]),
                payload.quantity,
                f"handover-receive:{payload.event_key}",
            )
            _write_audit(
                conn,
                actor_id=recipient_id,
                entity_type="commitment",
                entity_id=commitment_id,
                event="HANDOVER_RECEIVED",
                detail={"quantity": payload.quantity, "event_key": payload.event_key, "reason": reason},
            )
            updated = _load_result_row(conn, commitment_id)
            assert updated is not None
            return _row_to_result_out(updated)

    def cancel_commitment(
        self,
        commitment_id: int,
        payload: HandoverIn,
        *,
        admin_id: int,
        cancel_demand: bool = False,
        withdraw_supply: bool = False,
    ) -> ResultOut:
        reason = payload.reason.strip()
        if not reason:
            raise ResultError(422, "REASON_REQUIRED", "Cancellation reason is required")

        with get_db(write=True) as conn:
            row = _load_result_row(conn, commitment_id)
            if row is None:
                raise ResultError(404, "COMMITMENT_NOT_FOUND", f"Commitment {commitment_id} not found")

            if _check_handover_idempotency(
                conn,
                commitment_id=commitment_id,
                actor_id=admin_id,
                kind="CANCELLED",
                quantity=payload.quantity,
                reason=reason,
                event_key=payload.event_key,
            ):
                return _row_to_result_out(row)

            reserved = int(row["reserved_quantity"])
            if payload.quantity > reserved:
                raise ResultError(
                    409,
                    "EXCEEDS_RESERVED_QUANTITY",
                    f"Cancel quantity {payload.quantity} exceeds open reserved quantity {reserved}",
                )

            now = utc()
            conn.execute(
                "INSERT INTO handover_events(commitment_id, actor_id, kind, quantity, event_key, reason, created_at) "
                "VALUES(?, ?, 'CANCELLED', ?, ?, ?, ?)",
                (commitment_id, admin_id, payload.quantity, payload.event_key, reason, now),
            )
            conn.execute(
                "UPDATE commitments SET cancelled_quantity = cancelled_quantity + ?, updated_at = ? WHERE id = ?",
                (payload.quantity, now, commitment_id),
            )

            # Reason-specific side effects: only release tokens if demand itself is cancelled.
            released_tokens = 0
            if cancel_demand:
                req_line_id = int(row["request_line_id"])
                conn.execute(
                    "UPDATE request_lines SET cancelled_quantity = cancelled_quantity + ?, updated_at = ? "
                    "WHERE id = ?",
                    (payload.quantity, now, req_line_id),
                )
                line_row = conn.execute(
                    "SELECT token_cost FROM request_lines WHERE id = ?",
                    (req_line_id,),
                ).fetchone()
                held_row = conn.execute(
                    "SELECT held FROM v_token_held WHERE request_line_id = ?",
                    (req_line_id,),
                ).fetchone()
                held = int(held_row["held"]) if held_row else 0
                token_cost = int(line_row["token_cost"]) if line_row else 1
                released_tokens = min(held, payload.quantity * token_cost)
                if released_tokens > 0:
                    self.request_service.release_tokens(
                        conn,
                        req_line_id,
                        released_tokens,
                        f"handover-cancel:{payload.event_key}",
                    )

            if withdraw_supply:
                conn.execute(
                    "UPDATE inventory_lots SET withdrawn_quantity = withdrawn_quantity + ?, updated_at = ? "
                    "WHERE id = ?",
                    (payload.quantity, now, int(row["lot_id"])),
                )

            _write_audit(
                conn,
                actor_id=admin_id,
                entity_type="commitment",
                entity_id=commitment_id,
                event="HANDOVER_CANCELLED",
                detail={
                    "quantity": payload.quantity,
                    "event_key": payload.event_key,
                    "reason": reason,
                    "cancel_demand": cancel_demand,
                    "withdraw_supply": withdraw_supply,
                    "released_tokens": released_tokens,
                },
            )
            updated = _load_result_row(conn, commitment_id)
            assert updated is not None
            return _row_to_result_out(updated)

REQUIRED_V3_OBJECTS = frozenset(
    {
        "users",
        "sessions",
        "item_types",
        "settings",
        "donation_forms",
        "donation_lines",
        "donation_images",
        "request_forms",
        "request_lines",
        "ai_assessments",
        "review_records",
        "inventory_lots",
        "allocation_runs",
        "allocation_lines",
        "commitments",
        "token_events",
        "handover_events",
        "audit_events",
        "v_commitment_quantities",
        "v_inventory_quantities",
        "v_request_quantities",
        "v_token_held",
    }
)


@dataclass(frozen=True)
class ReconciliationReport:
    ok: bool
    schema_version: int
    issues: list[str]


def reconcile_database(conn: sqlite3.Connection | None = None) -> ReconciliationReport:
    """Verify V3 schema version, foreign keys, approved run commitments, and non-negative balances."""
    if conn is None:
        with get_db() as owned_conn:
            return reconcile_database(owned_conn)

    issues: list[str] = []

    integrity = conn.execute("PRAGMA integrity_check").fetchone()[0]
    if integrity != "ok":
        issues.append(f"PRAGMA integrity_check failed: {integrity}")

    fk_errors = conn.execute("PRAGMA foreign_key_check").fetchall()
    if fk_errors:
        issues.append(f"PRAGMA foreign_key_check returned {len(fk_errors)} violation(s)")

    version = int(conn.execute("PRAGMA user_version").fetchone()[0])
    if version != SCHEMA_VERSION:
        issues.append(f"Expected user_version={SCHEMA_VERSION}, got {version}")

    existing_objects = {
        row[0]
        for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type IN ('table', 'view')"
        ).fetchall()
    }
    missing = sorted(REQUIRED_V3_OBJECTS - existing_objects)
    if missing:
        issues.append(f"Missing V3 tables/views: {', '.join(missing)}")
        return ReconciliationReport(ok=False, schema_version=version, issues=issues)

    # 1. Approved allocation runs <-> commitments 1-to-1 invariant
    missing_commitments = conn.execute(
        "SELECT al.id FROM allocation_lines al "
        "JOIN allocation_runs r ON r.id = al.run_id "
        "LEFT JOIN commitments c ON c.allocation_line_id = al.id "
        "WHERE r.status = 'APPROVED' AND (c.id IS NULL OR c.quantity <> al.quantity)"
    ).fetchall()
    if missing_commitments:
        issues.append(
            f"Approved allocation_lines missing/mismatched commitments: {[r[0] for r in missing_commitments]}"
        )

    orphan_commitments = conn.execute(
        "SELECT c.id FROM commitments c "
        "JOIN allocation_lines al ON al.id = c.allocation_line_id "
        "JOIN allocation_runs r ON r.id = al.run_id "
        "WHERE r.status <> 'APPROVED'"
    ).fetchall()
    if orphan_commitments:
        issues.append(f"Commitments attached to non-APPROVED runs: {[r[0] for r in orphan_commitments]}")

    # 2. Approved donor forms <-> review_records & lot sums
    unreviewed_donors = conn.execute(
        "SELECT df.id FROM donation_forms df "
        "WHERE df.status = 'APPROVED' AND ("
        "df.approved_at IS NULL OR NOT EXISTS ("
        "SELECT 1 FROM review_records rr WHERE rr.donation_id = df.id "
        "AND rr.revision = df.revision AND rr.source = 'ADMIN' AND rr.decision = 'APPROVED'"
        "))"
    ).fetchall()
    if unreviewed_donors:
        issues.append(f"Approved donation_forms lacking ADMIN review: {[r[0] for r in unreviewed_donors]}")

    mismatched_lots = conn.execute(
        "SELECT dl.id FROM donation_lines dl "
        "JOIN donation_forms df ON df.id = dl.donation_id "
        "LEFT JOIN (SELECT donation_line_id, sum(approved_quantity) AS lot_sum "
        "FROM inventory_lots GROUP BY donation_line_id) ls ON ls.donation_line_id = dl.id "
        "WHERE (df.status = 'APPROVED' AND coalesce(ls.lot_sum, 0) <> dl.approved_quantity) "
        "OR (df.status <> 'APPROVED' AND coalesce(ls.lot_sum, 0) <> 0)"
    ).fetchall()
    if mismatched_lots:
        issues.append(f"Donation lines with lot sum mismatch: {[r[0] for r in mismatched_lots]}")

    # 3. Approved request forms <-> review_records
    unreviewed_requests = conn.execute(
        "SELECT rf.id FROM request_forms rf "
        "WHERE rf.status = 'APPROVED' AND ("
        "rf.approved_at IS NULL OR NOT EXISTS ("
        "SELECT 1 FROM review_records rr WHERE rr.request_id = rf.id "
        "AND rr.revision = rf.revision AND rr.decision = 'APPROVED'"
        "))"
    ).fetchall()
    if unreviewed_requests:
        issues.append(f"Approved request_forms lacking review record: {[r[0] for r in unreviewed_requests]}")

    # 4. Non-negative balances across views & token ledger
    neg_inv = conn.execute("SELECT id FROM v_inventory_quantities WHERE available_quantity < 0").fetchall()
    if neg_inv:
        issues.append(f"Negative available_quantity on lots: {[r[0] for r in neg_inv]}")

    neg_req = conn.execute("SELECT id FROM v_request_quantities WHERE remaining_quantity < 0").fetchall()
    if neg_req:
        issues.append(f"Negative remaining_quantity on request_lines: {[r[0] for r in neg_req]}")

    neg_comm = conn.execute("SELECT id FROM v_commitment_quantities WHERE reserved_quantity < 0").fetchall()
    if neg_comm:
        issues.append(f"Negative reserved_quantity on commitments: {[r[0] for r in neg_comm]}")

    neg_tokens = conn.execute("SELECT request_line_id FROM v_token_held WHERE held < 0").fetchall()
    if neg_tokens:
        issues.append(f"Negative held tokens on request_lines: {[r[0] for r in neg_tokens]}")

    return ReconciliationReport(ok=len(issues) == 0, schema_version=version, issues=issues)