"""G6-06 extended read-only Phase 2 database & ledger reconciliation.

Preserves every Phase 1 V3 reconciliation check (commitments, run provenance,
approved evidence images, raw balances, bidirectional handover <-> token_events,
token hold invariants) on schema version 4, and adds Phase 2 checks for:
  - ``p2_meta`` & ``p2_legacy_lots`` state/policy integrity
  - ``p2_intake_counts`` <-> ``donation_lines`` <-> ``inventory_lots`` provenance
  - ``p2_notices`` deterministic event_key, real source, exact owner, and read_at order
  - ``p2_ai_operations`` / ``p2_ai_attempts`` integrity & isolation from ``token_events``
"""
from __future__ import annotations

import json
from pathlib import Path
import sqlite3
from typing import Any

from app.v3.allocation_service import canonical
from app.v3.compatibility import parse_timestamp
from app.v3.phase2 import CONTRACT_VERSION, SCHEMA_VERSION as PHASE2_SCHEMA_VERSION
from app.v3.phase2.db_phase2 import normalize_db_utc_z, utc_now_z
from app.v3.phase2.eligibility import evaluate_phase2_universe
from app.v3.phase2.errors import Phase2Error
from app.v3.phase2.g5 import G5Phase2Error, G5Policy, _count_proof, _source_rows
from app.v3.result_service import (
    REQUIRED_V3_OBJECTS,
    ReconciliationReport,
    _check_approved_run_provenance_readonly,
)
from app.v3.review_service import _read_setting, audit_approved_donation_evidence_readonly

REQUIRED_P2_OBJECTS = frozenset(
    {
        "p2_meta",
        "p2_legacy_lots",
        "p2_intake_counts",
        "p2_notices",
        "p2_ai_operations",
        "p2_ai_attempts",
    }
)


def reconcile_phase2_database(
    conn: sqlite3.Connection,
    *,
    require_active: bool = False,
    g5_policy: G5Policy | None = None,
    inventory_service: Any = None,
    upload_dir_override: Path | None = None,
) -> ReconciliationReport:
    """Read-only full V3 + Phase 2 invariant reconciliation on a v4 connection."""
    issues: list[str] = []

    integrity = conn.execute("PRAGMA integrity_check").fetchone()[0]
    if integrity != "ok":
        issues.append(f"PRAGMA integrity_check failed: {integrity}")

    fk_errors = conn.execute("PRAGMA foreign_key_check").fetchall()
    if fk_errors:
        issues.append(f"PRAGMA foreign_key_check returned {len(fk_errors)} violation(s)")

    version = int(conn.execute("PRAGMA user_version").fetchone()[0])
    if version != PHASE2_SCHEMA_VERSION:
        issues.append(f"Expected user_version={PHASE2_SCHEMA_VERSION}, got {version}")

    existing_objects = {
        row[0]
        for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type IN ('table', 'view')"
        ).fetchall()
    }
    missing_v3 = sorted(REQUIRED_V3_OBJECTS - existing_objects)
    missing_p2 = sorted(REQUIRED_P2_OBJECTS - existing_objects)
    if missing_v3 or missing_p2:
        if missing_v3:
            issues.append(f"Missing V3 tables/views: {', '.join(missing_v3)}")
        if missing_p2:
            issues.append(f"Missing Phase 2 tables: {', '.join(missing_p2)}")
        return ReconciliationReport(ok=False, schema_version=version, issues=issues)

    # 0. p2_meta check
    meta_rows = conn.execute("SELECT * FROM p2_meta").fetchall()
    meta = None
    if len(meta_rows) != 1 or int(meta_rows[0]["id"]) != 1:
        issues.append("p2_meta must contain exactly one row with id=1")
    else:
        meta = meta_rows[0]
        if meta["contract_version"] != CONTRACT_VERSION:
            issues.append(
                f"p2_meta contract_version is {meta['contract_version']!r}, expected {CONTRACT_VERSION!r}"
            )
        if require_active:
            if meta["state"] != "ACTIVE":
                issues.append(f"Phase 2 DB state is {meta['state']!r}, expected 'ACTIVE'")
            if meta["legacy_lot_policy"] not in ("GRANDFATHER", "REVERIFY"):
                issues.append(
                    f"Phase 2 ACTIVE DB requires signed legacy_lot_policy, got {meta['legacy_lot_policy']!r}"
                )

    # 1. All V3 core invariants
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
    issues.extend(
        audit_approved_donation_evidence_readonly(
            conn,
            inventory_service=inventory_service,
            upload_dir_override=upload_dir_override,
        )
    )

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

    # 2. Phase 2 count <-> non-legacy lot & approved donation line provenance
    non_legacy_uncounted_lots = conn.execute(
        "SELECT l.id FROM inventory_lots l "
        "JOIN donation_lines dl ON dl.id = l.donation_line_id "
        "JOIN donation_forms df ON df.id = dl.donation_id "
        "LEFT JOIN p2_legacy_lots leg ON leg.lot_id = l.id "
        "WHERE leg.lot_id IS NULL AND NOT EXISTS ("
        "  SELECT 1 FROM p2_intake_counts c "
        "  WHERE c.donation_id = df.id AND c.donation_line_id = dl.id "
        "  AND c.revision = df.revision AND c.item_type_id = dl.item_type_id "
        "  AND c.subtype = dl.subtype AND c.declared_quantity = dl.quantity "
        "  AND dl.approved_quantity <= c.counted_quantity"
        ")"
    ).fetchall()
    if non_legacy_uncounted_lots:
        issues.append(
            f"Non-legacy inventory_lots lacking valid p2_intake_counts provenance: {[r[0] for r in non_legacy_uncounted_lots]}"
        )

    # Every line of an APPROVED donation form that created non-legacy stock must have a count at form.revision
    partial_uncounted_forms = conn.execute(
        "SELECT DISTINCT df.id FROM donation_forms df "
        "JOIN donation_lines dl_any ON dl_any.donation_id = df.id "
        "JOIN inventory_lots l_any ON l_any.donation_line_id = dl_any.id "
        "LEFT JOIN p2_legacy_lots leg ON leg.lot_id = l_any.id "
        "WHERE df.status = 'APPROVED' AND leg.lot_id IS NULL AND EXISTS ("
        "  SELECT 1 FROM donation_lines d "
        "  WHERE d.donation_id = df.id AND NOT EXISTS ("
        "    SELECT 1 FROM p2_intake_counts c "
        "    WHERE c.donation_id = df.id AND c.donation_line_id = d.id "
        "    AND c.revision = df.revision AND c.declared_quantity = d.quantity "
        "    AND d.approved_quantity <= c.counted_quantity"
        "  )"
        ")"
    ).fetchall()
    if partial_uncounted_forms:
        issues.append(
            f"APPROVED Phase 2 donation_forms with uncounted lines: {[r[0] for r in partial_uncounted_forms]}"
        )

    non_admin_counts = conn.execute(
        "SELECT c.id FROM p2_intake_counts c "
        "LEFT JOIN users u ON u.id = c.checked_by "
        "WHERE u.id IS NULL OR u.role <> 'ADMIN'"
    ).fetchall()
    if non_admin_counts:
        issues.append(f"p2_intake_counts recorded by non-ADMIN user: {[r[0] for r in non_admin_counts]}")

    # 2b. Full G5 count snapshot/timestamp/actor + legacy cutoff + lot-to-source provenance check
    as_of_check = utc_now_z()
    src_rows = _source_rows(conn)
    legacy_rows = {
        int(r["lot_id"]): str(r["captured_at"])
        for r in conn.execute("SELECT lot_id, captured_at FROM p2_legacy_lots").fetchall()
    }
    prepared_at = str(meta["prepared_at"]) if meta is not None else None
    lot_meta_rows = conn.execute(
        "SELECT id, item_type_id, subtype, attributes_json, condition, expiry_date FROM inventory_lots ORDER BY id"
    ).fetchall()
    for lrow in lot_meta_rows:
        lid = int(lrow["id"])
        src = src_rows.get(lid)
        if src is None:
            issues.append(f"Lot {lid} missing source donation_line provenance")
            continue
        if lid in legacy_rows:
            if prepared_at is not None:
                try:
                    if (
                        parse_timestamp(src["lot_created"]) > parse_timestamp(legacy_rows[lid])
                        or parse_timestamp(legacy_rows[lid]) > parse_timestamp(prepared_at)
                    ):
                        issues.append(f"Legacy lot {lid} has invalid captured_at provenance relative to prepared_at")
                except Exception as exc:
                    issues.append(f"Legacy lot {lid} has invalid timestamp: {exc}")
        else:
            _, proof_err = _count_proof(conn, src, as_of_check)
            if proof_err is not None:
                issues.append(f"Non-legacy lot {lid} failed G5 count provenance check: {proof_err}")
        try:
            lot_attrs = json.loads(lrow["attributes_json"])
            src_attrs = json.loads(src["source_attributes"])
            if (
                lrow["item_type_id"] != src["source_type"]
                or lrow["subtype"] != src["source_subtype"]
                or canonical(lot_attrs) != canonical(src_attrs)
                or lrow["condition"] != src["source_condition"]
                or lrow["expiry_date"] != src["source_expiry"]
            ):
                issues.append(f"Lot {lid} attributes/metadata diverge from source donation_line")
        except Exception as exc:
            issues.append(f"Lot {lid} has corrupt attributes_json: {exc}")

    # 3. Phase 2 p2_notices source, ownership, and read_at timestamp order integrity
    bad_notice_times = conn.execute(
        "SELECT id, created_at, read_at FROM p2_notices WHERE read_at IS NOT NULL"
    ).fetchall()
    for ntr in bad_notice_times:
        try:
            if parse_timestamp(normalize_db_utc_z(str(ntr["read_at"]))) < parse_timestamp(
                normalize_db_utc_z(str(ntr["created_at"]))
            ):
                issues.append(f"p2_notices[{ntr['id']}] has read_at earlier than created_at")
        except Exception as exc:
            issues.append(f"p2_notices[{ntr['id']}] has invalid timestamp: {exc}")
    bad_notices = conn.execute(
        "SELECT n.id FROM p2_notices n WHERE "
        "n.event_key <> (n.source_kind || ':' || n.source_id) OR NOT ("
        "  (n.source_kind = 'INTAKE' AND n.type = 'INTAKE_COUNTED' AND EXISTS ("
        "    SELECT 1 FROM p2_intake_counts c JOIN donation_forms f ON f.id = c.donation_id "
        "    WHERE c.id = n.source_id AND f.donor_id = n.user_id"
        "  )) OR "
        "  (n.source_kind = 'REVIEW' AND EXISTS ("
        "    SELECT 1 FROM review_records r "
        "    LEFT JOIN donation_forms d ON d.id = r.donation_id "
        "    LEFT JOIN request_forms q ON q.id = r.request_id "
        "    WHERE r.id = n.source_id AND ("
        "      (n.type = 'DONATION_REVIEWED' AND d.donor_id = n.user_id) OR "
        "      (n.type = 'REQUEST_REVIEWED' AND q.recipient_id = n.user_id)"
        "    )"
        "  )) OR "
        "  (n.source_kind = 'ALLOCATION' AND n.type = 'ALLOCATION_APPROVED' AND EXISTS ("
        "    SELECT 1 FROM commitments c "
        "    JOIN allocation_lines a ON a.id = c.allocation_line_id "
        "    JOIN allocation_runs r ON r.id = a.run_id "
        "    JOIN request_lines l ON l.id = a.request_line_id "
        "    JOIN request_forms f ON f.id = l.request_id "
        "    WHERE c.id = n.source_id AND r.status = 'APPROVED' AND f.recipient_id = n.user_id"
        "  )) OR "
        "  (n.source_kind = 'HANDOVER' AND EXISTS ("
        "    SELECT 1 FROM handover_events e "
        "    JOIN commitments c ON c.id = e.commitment_id "
        "    JOIN allocation_lines a ON a.id = c.allocation_line_id "
        "    JOIN inventory_lots i ON i.id = a.lot_id "
        "    JOIN donation_lines d ON d.id = i.donation_line_id "
        "    JOIN donation_forms df ON df.id = d.donation_id "
        "    JOIN request_lines q ON q.id = a.request_line_id "
        "    JOIN request_forms rf ON rf.id = q.request_id "
        "    WHERE e.id = n.source_id AND ("
        "      (e.kind = 'READY' AND n.type = 'READY' AND rf.recipient_id = n.user_id) OR "
        "      (e.kind = 'RECEIVED' AND n.type = 'DONOR_RECEIPT' AND df.donor_id = n.user_id) OR "
        "      (e.kind = 'RECEIVED' AND n.type = 'RECIPIENT_RECEIPT' AND rf.recipient_id = n.user_id) OR "
        "      (e.kind = 'CANCELLED' AND n.type = 'CANCELLED' AND n.user_id IN (df.donor_id, rf.recipient_id))"
        "    )"
        "  ))"
        ")"
    ).fetchall()
    if bad_notices:
        issues.append(f"p2_notices with invalid source or owner: {[r[0] for r in bad_notices]}")

    # 4. AI quota ledger isolation from business token_events
    coupled_ai_tokens = conn.execute(
        "SELECT te.id FROM token_events te "
        "JOIN p2_ai_operations o ON o.operation_key = te.event_key"
    ).fetchall()
    if coupled_ai_tokens:
        issues.append(
            f"Business token_events illegally coupled to p2_ai_operations keys: {[r[0] for r in coupled_ai_tokens]}"
        )

    # 5. Optional read-only G5 policy eligibility parity check (never mutates balances)
    if g5_policy is not None and meta is not None and meta["state"] == "ACTIVE":
        try:
            evaluate_phase2_universe(conn, policy=g5_policy)
        except (Phase2Error, G5Phase2Error) as exc:
            issues.append(f"G5/G6 eligibility parity check failed: {exc}")

    return ReconciliationReport(ok=len(issues) == 0, schema_version=version, issues=issues)
