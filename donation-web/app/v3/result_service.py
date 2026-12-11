"""Allocation run decision, owner-scoped results, online handover, and reconciliation (G6-05..07).

All state transitions run inside ``get_db(write=True)`` and pass the active
connection directly to the G4 ``RequestService`` port for token settlement.
"""
from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Callable, Literal

from app.v3.auth import utc
from app.v3.catalog import BY_ID, catalog_drift, definition_matches_seed, unconfirmed_functional_fields, read_catalog_sync_status, read_intake_expiry_days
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
from app.v3.database import SCHEMA_VERSION, get_db
from app.v3.ports import RequestService
from app.v3.review_service import (
    LocalRequestPortAdapter,
    _read_setting,
    _vn_now,
    _write_audit,
    translate_port_error,
    audit_approved_donation_evidence_readonly,
)
from app.v3.verification import (
    HEX64_RE,
    AllocationVerifier,
    VerificationError,
    _digest_canonical,
    check_pair_compatibility,
    compute_catalog_hash,
)

CancelMode = Literal["REALLOCATE", "SUPPLY_WITHDRAWN", "DEMAND_WITHDRAWN", "BOTH_WITHDRAWN"]


class ResultError(Exception):
    """Domain error mapped to HTTP status codes in the admin router."""

    def __init__(self, status_code: int, code: str, message: str) -> None:
        self.status_code = status_code
        self.code = code
        self.message = message
        super().__init__(f"[{code}] {message}")


def _translate_result_port_error(exc: Exception, default_code: str) -> ResultError | None:
    if isinstance(exc, ResultError):
        return exc
    mapped = translate_port_error(exc, default_code)
    if mapped is not None:
        return ResultError(mapped.status_code, mapped.code, mapped.message)
    return None


class _StaleRunError(Exception):
    """Internal signal to roll back approval cleanly before marking a run STALE."""

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        self.message = message
        super().__init__(message)


def _verify_live_catalog_and_expiry(conn: sqlite3.Connection) -> tuple[frozenset[str], int]:
    """Independently verify live DB item_types definitions and min_expiry_days under write lock (R5-04)."""
    rows = conn.execute(
        "SELECT id, name, category, unit, active, definition_json FROM item_types ORDER BY id"
    ).fetchall()
    if {r["id"] for r in rows} != set(BY_ID.keys()):
        raise ResultError(
            409,
            "CATALOG_DRIFT",
            "Live item_types ID set differs from approved canonical catalog",
        )
    active_ids: set[str] = set()
    for row in rows:
        item_id = row["id"]
        expected = BY_ID[item_id]
        try:
            parsed_def = json.loads(row["definition_json"])
        except (TypeError, json.JSONDecodeError) as exc:
            raise ResultError(
                409,
                "CATALOG_DRIFT",
                f"Live item_types[{item_id!r}] has malformed definition_json",
            ) from exc
        if not definition_matches_seed(parsed_def, expected) or any(row[k] != expected[k] for k in ("name", "category", "unit")):
            raise ResultError(
                409,
                "CATALOG_DRIFT",
                f"Live item_types[{item_id!r}] drifted from canonical catalog definition",
            )
        if int(row["active"]) == 1:
            active_ids.add(item_id)

    db_expiry = _read_setting(conn, "min_expiry_days", None)
    if type(db_expiry) is not int or not (0 <= db_expiry <= 36500):
        raise ResultError(
            409,
            "INVALID_POLICY_CONFIG",
            "Approved integer min_expiry_days setting is missing or invalid",
        )
    return frozenset(active_ids), db_expiry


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
        "SELECT v.*, l.item_type_id, l.status AS lot_status, l.subtype AS lot_subtype, "
        "l.attributes_json AS lot_attributes_json, l.condition AS lot_condition, "
        "l.expiry_date AS lot_expiry_date, l.approved_quantity AS lot_approved_quantity, "
        "t.active AS item_active, df.donor_id, rf.recipient_id "
        "FROM v_commitment_quantities v "
        "JOIN inventory_lots l ON l.id = v.lot_id "
        "JOIN item_types t ON t.id = l.item_type_id "
        "JOIN donation_lines dl ON dl.id = l.donation_line_id "
        "JOIN donation_forms df ON df.id = dl.donation_id "
        "JOIN request_lines rl ON rl.id = v.request_line_id "
        "JOIN request_forms rf ON rf.id = rl.request_id "
        "WHERE v.id = ?",
        (commitment_id,),
    ).fetchone()


def _ensure_lot_safe_for_handover(
    conn: sqlite3.Connection,
    row: sqlite3.Row,
    *,
    clock: Callable[[], datetime] | None = None,
) -> None:
    """Block READY/RECEIVED handover when lot is BLOCKED, inactive, expired, or unsafe (ADR09)."""
    if row["lot_status"] != "AVAILABLE":
        raise ResultError(
            409,
            "LOT_BLOCKED_UNSAFE",
            f"Lot {row['lot_id']} has status {row['lot_status']!r}; handover is blocked pending admin resolution",
        )
    if int(row["item_active"]) != 1:
        raise ResultError(
            409,
            "INACTIVE_ITEM_TYPE",
            f"Item type {row['item_type_id']!r} is inactive; handover is blocked",
        )
    if not read_catalog_sync_status(conn)["definition_in_sync"]:
        raise ResultError(409, "CATALOG_DRIFT", "Live catalog definitions are out of sync; handover blocked")
    drift = catalog_drift(conn, row["item_type_id"])
    if drift:
        raise ResultError(409, "CATALOG_DRIFT", f"Lot {row['lot_id']}: {drift}")
    today_vn = _vn_now(clock).date()
    try:
        supply = Supply(
                lot_id=int(row["lot_id"]),
                item_type_id=row["item_type_id"],
                subtype=row["lot_subtype"],
                attributes=json.loads(row["lot_attributes_json"]),
                condition=row["lot_condition"],
                expiry_date=row["lot_expiry_date"],
                quantity=max(1, int(row["lot_approved_quantity"])),
        )
        missing = unconfirmed_functional_fields(supply.item_type_id, supply.attributes)
        if missing:
            raise ValueError(f'Unconfirmed functional fields: {", ".join(missing)}')
        # Revalidate against current demand too; no new transfer of a lot that
        # has become incompatible since approval. Cancellation remains available.
        line = conn.execute("SELECT * FROM v_request_quantities WHERE id=?", (row["request_line_id"],)).fetchone()
        if line is None or line["form_status"] != "APPROVED":
            raise ValueError('Committed demand is no longer APPROVED')
        demand = Demand(request_id=line["request_id"], request_line_id=line["id"],
                        line_order=line["line_order"], approved_at=line["approved_at"],
                        item_type_id=line["item_type_id"], subtype=line["subtype"],
                        requirements=json.loads(line["requirements_json"]),
                        min_condition=line["min_condition"], quantity=max(1, int(row["reserved_quantity"])))
        check_pair_compatibility(supply, demand, today_vn, min_expiry_days=read_intake_expiry_days(conn))
    except (VerificationError, ValueError, TypeError) as exc:
        raise ResultError(
            409,
            "LOT_UNSAFE_FOR_HANDOVER",
            f"Lot {row['lot_id']} failed live safety check for handover: {exc}",
        ) from exc


def _check_handover_idempotency(
    conn: sqlite3.Connection,
    *,
    commitment_id: int,
    actor_id: int,
    kind: str,
    quantity: int,
    reason: str,
    event_key: str,
    expected_mode: str | None = None,
) -> bool:
    """Return True if exact retry already processed; raise 409 on payload/mode mismatch."""
    existing = conn.execute(
        "SELECT commitment_id, actor_id, kind, quantity, reason "
        "FROM handover_events WHERE event_key = ?",
        (event_key,),
    ).fetchone()
    if existing is None:
        return False
    if (
        int(existing["commitment_id"]) != commitment_id
        or int(existing["actor_id"]) != actor_id
        or existing["kind"] != kind
        or int(existing["quantity"]) != quantity
        or existing["reason"] != reason
    ):
        raise ResultError(
            409,
            "EVENT_KEY_CONFLICT",
            f"event_key {event_key!r} already used for a different handover operation",
        )
    if expected_mode is not None:
        audit_row = conn.execute(
            "SELECT detail_json FROM audit_events "
            "WHERE entity_type = 'commitment' AND entity_id = ? AND event = 'HANDOVER_CANCELLED' "
            "AND json_extract(detail_json, '$.event_key') = ? ORDER BY id DESC LIMIT 1",
            (commitment_id, event_key),
        ).fetchone()
        if audit_row is not None:
            detail = json.loads(audit_row["detail_json"])
            recorded_mode = detail.get("mode")
            if recorded_mode is not None and recorded_mode != expected_mode:
                raise ResultError(
                    409,
                    "EVENT_KEY_CONFLICT",
                    f"event_key {event_key!r} already used with cancel mode {recorded_mode!r}",
                )
    return True


def _resolve_cancel_flags(
    mode: CancelMode | None,
    cancel_demand: bool,
    withdraw_supply: bool,
) -> tuple[CancelMode, bool, bool]:
    if mode is not None:
        if mode == "REALLOCATE":
            return ("REALLOCATE", False, False)
        if mode == "SUPPLY_WITHDRAWN":
            return ("SUPPLY_WITHDRAWN", False, True)
        if mode == "DEMAND_WITHDRAWN":
            return ("DEMAND_WITHDRAWN", True, False)
        if mode == "BOTH_WITHDRAWN":
            return ("BOTH_WITHDRAWN", True, True)
        raise ResultError(422, "INVALID_CANCEL_MODE", f"Unsupported cancel mode {mode!r}")

    if cancel_demand and withdraw_supply:
        return ("BOTH_WITHDRAWN", True, True)
    if cancel_demand:
        return ("DEMAND_WITHDRAWN", True, False)
    if withdraw_supply:
        return ("SUPPLY_WITHDRAWN", False, True)
    return ("REALLOCATE", False, False)


class ResultService:
    """Orchestrates atomic allocation approval, results visibility, and online handover."""

    def __init__(
        self,
        verifier: AllocationVerifier | None = None,
        request_service: RequestService | None = None,
        *,
        strict_ports: bool = False,
        clock: Callable[[], datetime] | None = None,
        db_factory: Callable[..., Any] | None = None,
        phase2_policy_loader: Callable[[sqlite3.Connection], Any] | None = None,
    ) -> None:
        if strict_ports and request_service is None:
            raise RuntimeError("Real G4 RequestService is required when strict_ports=True")
        self.clock = clock
        self.verifier = verifier or AllocationVerifier()
        self.request_service: RequestService = request_service or LocalRequestPortAdapter(clock=clock)
        self._db_factory: Callable[..., Any] = db_factory or get_db
        self._phase2_policy_loader: Callable[[sqlite3.Connection], Any] | None = phase2_policy_loader

    # ------------------------------------------------------------------
    # G6-05: Allocation run decision (PROPOSED -> APPROVED/REJECTED/STALE)
    # ------------------------------------------------------------------
    def _mark_run_stale(self, run_id: int, *, admin_id: int, code: str, message: str) -> None:
        with self._db_factory(write=True) as conn:
            now = utc()
            cur = conn.execute(
                "UPDATE allocation_runs SET status = 'STALE', updated_at = ? "
                "WHERE id = ? AND status = 'PROPOSED'",
                (now, run_id),
            )
            if cur.rowcount != 1:
                return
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
        phase2_policy_loader: Callable[[sqlite3.Connection], Any] | None = None,
    ) -> RunOut:
        reason = payload.reason.strip()
        effective_loader = phase2_policy_loader or self._phase2_policy_loader
        try:
            with self._db_factory(write=True) as conn:
                admin_row = conn.execute(
                    "SELECT 1 FROM users WHERE id = ? AND role = 'ADMIN' AND active = 1",
                    (admin_id,),
                ).fetchone()
                if admin_row is None:
                    raise ResultError(403, "ROLE_NOT_PERMITTED", "Active ADMIN actor is required")

                run = conn.execute("SELECT * FROM allocation_runs WHERE id = ?", (run_id,)).fetchone()
                if run is None:
                    raise ResultError(404, "RUN_NOT_FOUND", f"Allocation run {run_id} not found")

                triggered_by = run["triggered_by"]
                if triggered_by == "BENCHMARK":
                    raise ResultError(
                        409,
                        "BENCHMARK_NOT_APPROVABLE",
                        f"Benchmark run {run_id} cannot be decided as an operational allocation",
                    )
                if triggered_by not in ("MANUAL", "SCHEDULED"):
                    raise ResultError(
                        422,
                        "INVALID_TRIGGER",
                        f"Allocation run {run_id} has unsupported trigger {triggered_by!r}",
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
                db_version = int(conn.execute("PRAGMA user_version").fetchone()[0])
                g5_phase2_policy = None
                if db_version != SCHEMA_VERSION or effective_loader is not None:
                    from app.v3.phase2 import SCHEMA_VERSION as PHASE2_SCHEMA_VERSION
                    from app.v3.phase2.db_phase2 import verify_phase2_active
                    from app.v3.phase2.errors import Phase2Error

                    if db_version != PHASE2_SCHEMA_VERSION or effective_loader is None:
                        raise ResultError(
                            409,
                            "POLICY_NOT_ACTIVE",
                            "Phase 2 run approval requires ACTIVE V4 database and a trusted server policy loader",
                        )
                    try:
                        verified_env = verify_phase2_active(conn, policy_loader=effective_loader)
                    except Phase2Error as exc:
                        mapped_status = (
                            409
                            if exc.code
                            in (
                                "PHASE2_POLICY_NOT_ACTIVE",
                                "PHASE2_POLICY_UNSIGNED",
                                "PHASE2_POLICY_INVALID",
                                "PHASE2_POLICY_MISMATCH",
                                "PHASE2_POLICY_LOADER_FAILED",
                            )
                            else exc.status_code
                        )
                        raise ResultError(mapped_status, exc.code, exc.message) from exc
                    g5_phase2_policy = verified_env["g5_policy"]

                policy_status = _read_setting(conn, "policy_status", "DRAFT")
                if policy_status != "ACTIVE":
                    raise ResultError(
                        409,
                        "POLICY_NOT_ACTIVE",
                        f"Cannot approve allocation run while policy_status is {policy_status!r}",
                    )

                # R5-01/R5-02: require canonical g5_policy_version (no silent alias fallback)
                g5_ver = _read_setting(conn, "g5_policy_version", None)
                alloc_ver = _read_setting(conn, "allocation_policy_version", None)
                if not isinstance(g5_ver, str) or not g5_ver.strip():
                    raise ResultError(
                        409,
                        "MISSING_ACTIVE_POLICY_VERSION",
                        "Cannot approve allocation run without active g5_policy_version setting",
                    )
                if alloc_ver is not None and (not isinstance(alloc_ver, str) or alloc_ver != g5_ver):
                    raise ResultError(
                        409,
                        "INVALID_POLICY_CONFIG",
                        f"Conflicting g5_policy_version={g5_ver!r} and allocation_policy_version={alloc_ver!r}",
                    )

                # R5-04: verify live DB catalog integrity & approved min_expiry_days under same write lock
                active_types, db_expiry = _verify_live_catalog_and_expiry(conn)

                line_rows = conn.execute(
                    "SELECT id, lot_id, request_line_id, quantity "
                    "FROM allocation_lines WHERE run_id = ? ORDER BY id",
                    (run_id,),
                ).fetchall()

                try:
                    snapshot = Snapshot(**json.loads(run["snapshot_json"]))
                    config = json.loads(run["config_json"])
                    raw_metrics = json.loads(run["metrics_json"])
                    if not isinstance(config, dict) or not isinstance(raw_metrics, dict):
                        raise ValueError("config_json and metrics_json must be JSON objects")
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
                        metrics=raw_metrics,
                    )
                except Exception as exc:
                    raise ResultError(422, "CORRUPT_RUN_PAYLOAD", f"Invalid persisted run data: {exc}") from exc

                # 1. Strict independent policy, solver trace, trigger & RC1/Phase2 provenance verification
                if g5_phase2_policy is not None:
                    stamp = config.get("phase2_stamp")
                    if not isinstance(stamp, str) or not HEX64_RE.match(stamp):
                        raise ResultError(
                            409,
                            "PHASE2_UNSTAMPED_RUN",
                            f"Allocation run {run_id} lacks a valid Phase 2 provenance stamp; reviewed cutover required",
                        )

                try:
                    verified_metrics = self.verifier.verify_strict(
                        snapshot,
                        proposal,
                        config=config,
                        active_policy_version=g5_ver.strip(),
                        active_item_types=active_types,
                        triggered_by=triggered_by,
                    )
                except VerificationError as exc:
                    raise ResultError(422, exc.code, str(exc)) from exc

                if g5_phase2_policy is not None:
                    from app.v3.phase2.g5 import G5Phase2Error, verify_persisted_candidate

                    try:
                        verified_metrics = verify_persisted_candidate(
                            conn,
                            snapshot,
                            proposal,
                            config,
                            g5_phase2_policy,
                            triggered_by=triggered_by,
                        )
                    except VerificationError as exc:
                        raise ResultError(422, exc.code, str(exc)) from exc
                    except G5Phase2Error as exc:
                        err_code = str(exc)
                        if err_code == "PHASE2_STALE_OR_UNSTAMPED_RUN" or err_code.startswith("DEMAND_REQUIRES_REVIEW:"):
                            raise _StaleRunError("PHASE2_STALE_CAPTURE", err_code) from exc
                        raise ResultError(409, err_code, err_code) from exc

                # 1b. Persisted trigger provenance for SCHEDULED runs (no current wall-clock dependency)
                if triggered_by == "SCHEDULED":
                    if run["created_by"] is not None:
                        raise ResultError(
                            422,
                            "INVALID_SCHEDULED_ACTOR",
                            "Scheduled run must not record a user created_by actor",
                        )
                    receipt = _read_setting(conn, f"g5_receipt:{config['trigger_key']}", None)
                    if type(receipt) is not int or receipt != run_id:
                        raise ResultError(
                            422,
                            "MISSING_SCHEDULED_RECEIPT",
                            f"Scheduled run {run_id} lacks matching persisted receipt for {config['trigger_key']!r}",
                        )

                # 1c. Live min_expiry_days drift check (R5-04)
                if config["min_expiry_days"] != db_expiry:
                    raise _StaleRunError(
                        "STALE_POLICY_EXPIRY",
                        f"Run min_expiry_days={config['min_expiry_days']} differs from live setting {db_expiry}",
                    )

                # 2. Prevent approving two competing runs from the same batch_id
                batch_id = config["batch_id"]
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

                # 3. Fail closed if ANY raw supply/demand balance in DB is negative
                neg = conn.execute(
                    "SELECT 1 FROM inventory_lots l "
                    "LEFT JOIN (SELECT lot_id, sum(reserved_quantity) res, sum(received_quantity) rec "
                    "  FROM v_commitment_quantities GROUP BY lot_id) c ON c.lot_id = l.id "
                    "WHERE l.approved_quantity - l.withdrawn_quantity - coalesce(c.res, 0) - coalesce(c.rec, 0) < 0 "
                    "UNION ALL "
                    "SELECT 1 FROM request_lines q "
                    "LEFT JOIN (SELECT request_line_id, sum(reserved_quantity) res, sum(received_quantity) rec "
                    "  FROM v_commitment_quantities GROUP BY request_line_id) c ON c.request_line_id = q.id "
                    "WHERE q.approved_quantity - q.cancelled_quantity - coalesce(c.res, 0) - coalesce(c.rec, 0) < 0 "
                    "LIMIT 1"
                ).fetchone()
                if neg is not None:
                    raise ResultError(409, "NEGATIVE_BALANCE", "Negative raw balance detected; reconcile before approval")

                # 4. Live revalidation under write lock
                needed_supply: dict[int, int] = {}
                needed_demand: dict[int, int] = {}
                for row in line_rows:
                    lid = int(row["lot_id"])
                    rlid = int(row["request_line_id"])
                    qty = int(row["quantity"])
                    needed_supply[lid] = needed_supply.get(lid, 0) + qty
                    needed_demand[rlid] = needed_demand.get(rlid, 0) + qty

                today_vn = _vn_now(self.clock).date()
                legacy_reverify_only = False
                if conn.execute(
                    "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'p2_meta'"
                ).fetchone() is not None:
                    meta_row = conn.execute(
                        "SELECT legacy_lot_policy FROM p2_meta WHERE id = 1"
                    ).fetchone()
                    if meta_row is not None and meta_row["legacy_lot_policy"] == "REVERIFY":
                        legacy_reverify_only = True

                live_supplies: dict[int, Supply] = {}
                for lot_id, req_qty in needed_supply.items():
                    if legacy_reverify_only:
                        is_legacy = conn.execute(
                            "SELECT 1 FROM p2_legacy_lots WHERE lot_id = ?",
                            (lot_id,),
                        ).fetchone()
                        if is_legacy is not None:
                            raise _StaleRunError(
                                "STALE_SUPPLY",
                                f"Legacy lot {lot_id} requires re-verification under REVERIFY policy",
                            )
                    lot_row = conn.execute(
                        "SELECT v.*, t.active AS item_active "
                        "FROM v_inventory_quantities v "
                        "JOIN item_types t ON t.id = v.item_type_id "
                        "WHERE v.id = ?",
                        (lot_id,),
                    ).fetchone()
                    if lot_row is None or lot_row["status"] != "AVAILABLE" or int(lot_row["item_active"]) != 1:
                        raise _StaleRunError("STALE_SUPPLY", f"Lot {lot_id} is no longer AVAILABLE/active")
                    avail = int(lot_row["available_quantity"])
                    if avail < req_qty:
                        raise _StaleRunError(
                            "STALE_SUPPLY",
                            f"Lot {lot_id} live available {avail} < required {req_qty}",
                        )
                    live_attrs = json.loads(lot_row["attributes_json"])
                    if not isinstance(live_attrs, dict):
                        raise _StaleRunError("STALE_COMPATIBILITY", f"Lot {lot_id} attributes are invalid")
                    missing = unconfirmed_functional_fields(lot_row["item_type_id"], live_attrs)
                    if missing:
                        raise _StaleRunError("STALE_COMPATIBILITY", f"Lot {lot_id} unconfirmed functional fields: {', '.join(missing)}")
                    live_supplies[lot_id] = Supply(
                        lot_id=lot_id,
                        item_type_id=lot_row["item_type_id"],
                        subtype=lot_row["subtype"],
                        attributes=live_attrs,
                        condition=lot_row["condition"],
                        expiry_date=lot_row["expiry_date"],
                        quantity=avail,
                    )

                live_demands: dict[int, Demand] = {}
                for req_line_id, req_qty in needed_demand.items():
                    req_row = conn.execute(
                        "SELECT v.*, t.active AS item_active "
                        "FROM v_request_quantities v "
                        "JOIN item_types t ON t.id = v.item_type_id "
                        "WHERE v.id = ?",
                        (req_line_id,),
                    ).fetchone()
                    if req_row is None or req_row["form_status"] != "APPROVED" or int(req_row["item_active"]) != 1:
                        raise _StaleRunError(
                            "STALE_DEMAND",
                            f"Request line {req_line_id} is no longer APPROVED/active",
                        )
                    rem = int(req_row["remaining_quantity"])
                    if rem < req_qty:
                        raise _StaleRunError(
                            "STALE_DEMAND",
                            f"Request line {req_line_id} live remaining {rem} < required {req_qty}",
                        )
                    open_unreceived = (
                        int(req_row["approved_quantity"])
                        - int(req_row["cancelled_quantity"])
                        - int(req_row["received_quantity"])
                    )
                    expected_open_hold = open_unreceived * int(req_row["token_cost"])
                    held_row = conn.execute(
                        "SELECT held FROM v_token_held WHERE request_line_id = ?",
                        (req_line_id,),
                    ).fetchone()
                    held = int(held_row["held"]) if held_row else 0
                    if held != expected_open_hold:
                        raise _StaleRunError(
                            "STALE_DEMAND_HOLD",
                            f"Request line {req_line_id} holds {held} tokens; exact open hold is {expected_open_hold}",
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
                            min_expiry_days=db_expiry,
                            active_item_types=active_types,
                        )
                    except VerificationError as exc:
                        raise _StaleRunError("STALE_COMPATIBILITY", str(exc)) from exc

                # 5. Atomic commit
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
                        "batch_id": batch_id,
                        "policy_version": config["policy_version"],
                        "verification_level": verified_metrics.verification_level,
                        "commitment_ids": commitment_ids,
                        "verified_total_allocated": verified_metrics.total_allocated,
                        "verified_metrics": verified_metrics.to_reported_dict(),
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
        with self._db_factory() as conn:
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
        with self._db_factory(write=True) as conn:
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

            _ensure_lot_safe_for_handover(conn, row, clock=self.clock)

            reserved = int(row["reserved_quantity"])
            if reserved <= 0:
                raise ResultError(409, "COMMITMENT_NOT_OPEN", "Commitment has no open reserved quantity")
            if row["ready_at"] is not None:
                raise ResultError(409, "ALREADY_READY", "Commitment is already marked ready")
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
        with self._db_factory(write=True) as conn:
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

            _ensure_lot_safe_for_handover(conn, row, clock=self.clock)

            if row["ready_at"] is None:
                raise ResultError(409, "COMMITMENT_NOT_READY", "Commitment must be marked READY before receipt")

            reserved = int(row["reserved_quantity"])
            if payload.quantity > reserved:
                raise ResultError(
                    409,
                    "EXCEEDS_RESERVED_QUANTITY",
                    f"Received quantity {payload.quantity} exceeds open reserved quantity {reserved}",
                )

            req_line_id = int(row["request_line_id"])
            line_row = conn.execute(
                "SELECT token_cost FROM request_lines WHERE id = ?",
                (req_line_id,),
            ).fetchone()
            if line_row is None:
                raise ResultError(404, "REQUEST_LINE_NOT_FOUND", f"Request line {req_line_id} not found")

            expected_tokens = payload.quantity * int(line_row["token_cost"])
            held_before_row = conn.execute(
                "SELECT held FROM v_token_held WHERE request_line_id = ?",
                (req_line_id,),
            ).fetchone()
            held_before = int(held_before_row["held"]) if held_before_row else 0
            if held_before < expected_tokens:
                raise ResultError(
                    409,
                    "INSUFFICIENT_TOKEN_HOLD",
                    f"Request line {req_line_id} holds {held_before} tokens, requires {expected_tokens} to settle receipt",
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
            token_event_key = f"handover-receive:{payload.event_key}"
            try:
                self.request_service.settle_tokens(
                    conn,
                    req_line_id,
                    payload.quantity,
                    token_event_key,
                )
            except Exception as exc:
                mapped = _translate_result_port_error(exc, "REQUEST_PORT_ERROR")
                if mapped is not None:
                    raise mapped from exc
                raise

            te_row = conn.execute(
                "SELECT request_line_id, kind, amount FROM token_events WHERE event_key = ?",
                (token_event_key,),
            ).fetchone()
            if (
                te_row is None
                or int(te_row["request_line_id"]) != req_line_id
                or te_row["kind"] != "CONSUME"
                or int(te_row["amount"]) != expected_tokens
            ):
                raise ResultError(
                    409,
                    "TOKEN_SETTLEMENT_MISMATCH",
                    f"RequestService.settle_tokens did not persist exact CONSUME event ({expected_tokens} tokens)",
                )
            held_after_row = conn.execute(
                "SELECT held FROM v_token_held WHERE request_line_id = ?",
                (req_line_id,),
            ).fetchone()
            held_after = int(held_after_row["held"]) if held_after_row else 0
            if held_before - held_after != expected_tokens:
                raise ResultError(
                    409,
                    "TOKEN_SETTLEMENT_MISMATCH",
                    f"Expected {expected_tokens} tokens consumed, actual delta {held_before - held_after}",
                )

            _write_audit(
                conn,
                actor_id=recipient_id,
                entity_type="commitment",
                entity_id=commitment_id,
                event="HANDOVER_RECEIVED",
                detail={
                    "quantity": payload.quantity,
                    "event_key": payload.event_key,
                    "reason": reason,
                    "consumed_tokens": expected_tokens,
                },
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
        mode: CancelMode | None = None,
        cancel_demand: bool = False,
        withdraw_supply: bool = False,
    ) -> ResultOut:
        reason = payload.reason.strip()
        if not reason:
            raise ResultError(422, "REASON_REQUIRED", "Cancellation reason is required")

        resolved_mode, do_cancel_demand, do_withdraw_supply = _resolve_cancel_flags(
            mode, cancel_demand, withdraw_supply
        )

        with self._db_factory(write=True) as conn:
            admin_row = conn.execute(
                "SELECT 1 FROM users WHERE id = ? AND role = 'ADMIN' AND active = 1",
                (admin_id,),
            ).fetchone()
            if admin_row is None:
                raise ResultError(403, "ROLE_NOT_PERMITTED", "Active ADMIN actor is required")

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
                expected_mode=resolved_mode,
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

            released_tokens = 0
            if do_cancel_demand:
                req_line_id = int(row["request_line_id"])
                line_row = conn.execute(
                    "SELECT token_cost FROM request_lines WHERE id = ?",
                    (req_line_id,),
                ).fetchone()
                if line_row is None:
                    raise ResultError(404, "REQUEST_LINE_NOT_FOUND", f"Request line {req_line_id} not found")
                token_cost = int(line_row["token_cost"])
                required_release = payload.quantity * token_cost

                held_before_row = conn.execute(
                    "SELECT held FROM v_token_held WHERE request_line_id = ?",
                    (req_line_id,),
                ).fetchone()
                held_before = int(held_before_row["held"]) if held_before_row else 0
                if held_before < required_release:
                    raise ResultError(
                        409,
                        "INSUFFICIENT_TOKEN_HOLD",
                        f"Request line {req_line_id} holds {held_before} tokens, requires {required_release} to release",
                    )

                conn.execute(
                    "UPDATE request_lines SET cancelled_quantity = cancelled_quantity + ?, updated_at = ? "
                    "WHERE id = ?",
                    (payload.quantity, now, req_line_id),
                )
                release_key = f"handover-cancel:{payload.event_key}"
                try:
                    self.request_service.release_tokens(
                        conn,
                        req_line_id,
                        payload.quantity,
                        release_key,
                    )
                except Exception as exc:
                    mapped = _translate_result_port_error(exc, "REQUEST_PORT_ERROR")
                    if mapped is not None:
                        raise mapped from exc
                    raise

                te_row = conn.execute(
                    "SELECT request_line_id, kind, amount FROM token_events WHERE event_key = ?",
                    (release_key,),
                ).fetchone()
                if (
                    te_row is None
                    or int(te_row["request_line_id"]) != req_line_id
                    or te_row["kind"] != "RELEASE"
                    or int(te_row["amount"]) != required_release
                ):
                    raise ResultError(
                        409,
                        "TOKEN_RELEASE_MISMATCH",
                        f"RequestService.release_tokens did not persist exact RELEASE event ({required_release} tokens)",
                    )
                held_after_row = conn.execute(
                    "SELECT held FROM v_token_held WHERE request_line_id = ?",
                    (req_line_id,),
                ).fetchone()
                held_after = int(held_after_row["held"]) if held_after_row else 0
                if held_before - held_after != required_release:
                    raise ResultError(
                        409,
                        "TOKEN_RELEASE_MISMATCH",
                        f"Expected {required_release} tokens released, actual delta {held_before - held_after}",
                    )
                released_tokens = required_release

            if do_withdraw_supply:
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
                    "mode": resolved_mode,
                    "quantity": payload.quantity,
                    "event_key": payload.event_key,
                    "reason": reason,
                    "cancel_demand": do_cancel_demand,
                    "withdraw_supply": do_withdraw_supply,
                    "released_tokens": released_tokens,
                },
            )
            updated = _load_result_row(conn, commitment_id)
            assert updated is not None
            return _row_to_result_out(updated)


# ----------------------------------------------------------------------
# G6-07: Read-only full database & bidirectional ledger reconciliation
# ----------------------------------------------------------------------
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


def _check_approved_run_provenance_readonly(conn: sqlite3.Connection) -> list[str]:
    """Read-only provenance audit for APPROVED allocation_runs (never mutates DB)."""
    issues: list[str] = []
    expected_cat_hash = compute_catalog_hash()
    rows = conn.execute(
        "SELECT id, algorithm, triggered_by, config_json FROM allocation_runs WHERE status = 'APPROVED'"
    ).fetchall()
    for row in rows:
        rid = int(row["id"])
        try:
            cfg = json.loads(row["config_json"])
        except (TypeError, json.JSONDecodeError):
            issues.append(f"APPROVED allocation_run {rid} has malformed config_json")
            continue
        if not isinstance(cfg, dict):
            issues.append(f"APPROVED allocation_run {rid} config_json is not a JSON object")
            continue
        req_fields = (
            "config_hash",
            "catalog_hash",
            "state_hash",
            "snapshot_hash",
            "batch_id",
            "trigger_key",
            "policy_version",
            "active_item_ids",
        )
        missing_fields = [k for k in req_fields if k not in cfg]
        if missing_fields:
            issues.append(f"APPROVED allocation_run {rid} missing provenance fields: {', '.join(missing_fields)}")
            continue
        cfg_hash = cfg.get("config_hash")
        meta_wo = {k: v for k, v in cfg.items() if k != "config_hash"}
        try:
            recomputed = _digest_canonical(meta_wo)
        except (TypeError, ValueError):
            issues.append(f"APPROVED allocation_run {rid} has non-canonical config_json")
            continue
        if not isinstance(cfg_hash, str) or not HEX64_RE.match(cfg_hash) or cfg_hash != recomputed:
            issues.append(f"APPROVED allocation_run {rid} has config_hash mismatch")
        if cfg.get("catalog_hash") != expected_cat_hash:
            issues.append(f"APPROVED allocation_run {rid} has catalog_hash mismatch")
    return issues


def reconcile_database(conn: sqlite3.Connection | None = None) -> ReconciliationReport:
    """Read-only reconciliation of schema, raw balances, provenance, handover events, and bidirectional token ledger."""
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

    # 1. Approved allocation runs <-> commitments, batch uniqueness & provenance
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

    dup_batches = conn.execute(
        "SELECT json_extract(config_json, '$.batch_id') AS bid, count(*) AS cnt "
        "FROM allocation_runs "
        "WHERE status = 'APPROVED' AND json_extract(config_json, '$.batch_id') IS NOT NULL "
        "GROUP BY bid HAVING cnt > 1"
    ).fetchall()
    if dup_batches:
        issues.append(f"Multiple APPROVED runs share batch_id: {[r[0] for r in dup_batches]}")

    issues.extend(_check_approved_run_provenance_readonly(conn))
    issues.extend(audit_approved_donation_evidence_readonly(conn))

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

    # 4. Raw supply & demand balances
    raw_neg_lots = conn.execute(
        "SELECT l.id FROM inventory_lots l "
        "LEFT JOIN (SELECT lot_id, sum(reserved_quantity) res, sum(received_quantity) rec "
        "FROM v_commitment_quantities GROUP BY lot_id) c ON c.lot_id = l.id "
        "WHERE l.approved_quantity - l.withdrawn_quantity - coalesce(c.res, 0) - coalesce(c.rec, 0) < 0"
    ).fetchall()
    if raw_neg_lots:
        issues.append(f"Negative raw free supply on lots: {[r[0] for r in raw_neg_lots]}")

    raw_neg_reqs = conn.execute(
        "SELECT q.id FROM request_lines q "
        "LEFT JOIN (SELECT request_line_id, sum(reserved_quantity) res, sum(received_quantity) rec "
        "FROM v_commitment_quantities GROUP BY request_line_id) c ON c.request_line_id = q.id "
        "WHERE q.approved_quantity - q.cancelled_quantity - coalesce(c.res, 0) - coalesce(c.rec, 0) < 0"
    ).fetchall()
    if raw_neg_reqs:
        issues.append(f"Negative raw open demand on request_lines: {[r[0] for r in raw_neg_reqs]}")

    neg_comm = conn.execute("SELECT id FROM v_commitment_quantities WHERE reserved_quantity < 0").fetchall()
    if neg_comm:
        issues.append(f"Negative reserved_quantity on commitments: {[r[0] for r in neg_comm]}")

    neg_tokens = conn.execute("SELECT request_line_id FROM v_token_held WHERE held < 0").fetchall()
    if neg_tokens:
        issues.append(f"Negative held tokens on request_lines: {[r[0] for r in neg_tokens]}")

    # 5. Handover events <-> commitments reconciliation
    handover_mismatch = conn.execute(
        "SELECT c.id FROM commitments c "
        "LEFT JOIN ("
        "  SELECT commitment_id, "
        "    sum(CASE WHEN kind = 'RECEIVED' THEN quantity ELSE 0 END) AS ev_rec, "
        "    sum(CASE WHEN kind = 'CANCELLED' THEN quantity ELSE 0 END) AS ev_can, "
        "    sum(CASE WHEN kind = 'READY' THEN 1 ELSE 0 END) AS ev_ready "
        "  FROM handover_events GROUP BY commitment_id"
        ") h ON h.commitment_id = c.id "
        "WHERE c.received_quantity <> coalesce(h.ev_rec, 0) "
        "OR c.cancelled_quantity <> coalesce(h.ev_can, 0) "
        "OR (c.ready_at IS NOT NULL AND coalesce(h.ev_ready, 0) = 0) "
        "OR (c.ready_at IS NULL AND coalesce(h.ev_ready, 0) > 0)"
    ).fetchall()
    if handover_mismatch:
        issues.append(f"Commitment counters mismatch handover_events: {[r[0] for r in handover_mismatch]}")

    # 6. Bidirectional handover_events <-> token_events linkage
    missing_consume = conn.execute(
        "SELECT h.id FROM handover_events h "
        "JOIN commitments c ON c.id = h.commitment_id "
        "JOIN allocation_lines al ON al.id = c.allocation_line_id "
        "JOIN request_lines rl ON rl.id = al.request_line_id "
        "LEFT JOIN token_events te ON te.event_key = ('handover-receive:' || h.event_key) "
        "WHERE h.kind = 'RECEIVED' AND h.quantity > 0 AND ("
        "te.id IS NULL OR te.kind <> 'CONSUME' OR te.request_line_id <> rl.id "
        "OR te.amount <> h.quantity * rl.token_cost"
        ")"
    ).fetchall()
    if missing_consume:
        issues.append(f"RECEIVED handover_events missing exact CONSUME token_events: {[r[0] for r in missing_consume]}")

    orphan_consume = conn.execute(
        "SELECT te.id FROM token_events te "
        "LEFT JOIN handover_events h ON ('handover-receive:' || h.event_key) = te.event_key "
        "AND h.kind = 'RECEIVED' "
        "WHERE te.kind = 'CONSUME' AND te.event_key LIKE 'handover-receive:%' AND h.id IS NULL"
    ).fetchall()
    if orphan_consume:
        issues.append(f"Orphan handover CONSUME token_events without RECEIVED handover: {[r[0] for r in orphan_consume]}")

    orphan_cancel_release = conn.execute(
        "SELECT te.id FROM token_events te "
        "LEFT JOIN handover_events h ON ('handover-cancel:' || h.event_key) = te.event_key "
        "AND h.kind = 'CANCELLED' "
        "WHERE te.kind = 'RELEASE' AND te.event_key LIKE 'handover-cancel:%' AND h.id IS NULL"
    ).fetchall()
    if orphan_cancel_release:
        issues.append(f"Orphan handover RELEASE token_events without CANCELLED handover: {[r[0] for r in orphan_cancel_release]}")

    # 7. Token hold consistency on APPROVED & terminal request forms
    terminal_with_hold = conn.execute(
        "SELECT q.id FROM request_lines q "
        "JOIN request_forms rf ON rf.id = q.request_id "
        "JOIN v_token_held th ON th.request_line_id = q.id "
        "WHERE rf.status IN ('REJECTED', 'CANCELLED') AND th.held <> 0"
    ).fetchall()
    if terminal_with_hold:
        issues.append(f"Terminal REJECTED/CANCELLED request_lines still hold tokens: {[r[0] for r in terminal_with_hold]}")

    policy_status = _read_setting(conn, "policy_status", "DRAFT")
    approved_req_count = int(
        conn.execute("SELECT count(*) FROM request_forms WHERE status = 'APPROVED'").fetchone()[0]
    )
    if approved_req_count > 0 and policy_status != "ACTIVE":
        issues.append(
            f"POLICY_UNVERIFIED: {approved_req_count} APPROVED request_forms exist while policy_status={policy_status!r}"
        )
    elif policy_status == "ACTIVE":
        hold_mismatch = conn.execute(
            "SELECT q.id FROM request_lines q "
            "JOIN request_forms rf ON rf.id = q.request_id "
            "LEFT JOIN (SELECT request_line_id, sum(received_quantity) AS rec "
            "FROM v_commitment_quantities GROUP BY request_line_id) c ON c.request_line_id = q.id "
            "LEFT JOIN v_token_held th ON th.request_line_id = q.id "
            "WHERE rf.status = 'APPROVED' "
            "AND coalesce(th.held, 0) <> (q.approved_quantity - q.cancelled_quantity - coalesce(c.rec, 0)) * q.token_cost"
        ).fetchall()
        if hold_mismatch:
            issues.append(f"Token hold mismatch on approved request_lines: {[r[0] for r in hold_mismatch]}")

    return ReconciliationReport(ok=len(issues) == 0, schema_version=version, issues=issues)