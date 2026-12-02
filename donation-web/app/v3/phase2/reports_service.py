"""G6-04 & G6-05 cohort reporting, CSV/JSON export, rolling 30d alerts, and Admin AI usage.

Implements D2-07 (LOT sample unit, rolling 30d UTC window, age >= 7d, >= 10 lots,
received/approved < 25%, review-only), D2-08 (committed_net = reserved + received,
exact CohortRow stock reconciliation, formula-safe CSV), and D2-09 (Admin AI usage
aggregate isolated from business token_events).
"""
from __future__ import annotations

from collections import defaultdict
import csv
from datetime import date, datetime, timedelta, timezone
import io
import json
from pathlib import Path
import sqlite3
from typing import Any, Mapping

from app.v3.catalog import BY_ID, read_intake_expiry_days, unconfirmed_functional_fields, validate_attributes
from app.v3.contracts import Supply
from app.v3.phase2.contracts import (
    AIUsageOut,
    AIUsageRow,
    AlertOut,
    CohortRow,
    ReportOut,
)
from app.v3.phase2.db_phase2 import (
    has_table,
    load_labels_vi,
    normalize_db_utc_z,
    parse_utc_z,
    utc_now_z,
)
from app.v3.phase2.errors import Phase2Error
from app.v3.verification import VN_TZ, check_supply_safety

MAX_REPORT_WINDOW_DAYS = 366
POLICY_EXAMPLE_PATH = Path(__file__).with_name("policy.example.json")
CSV_COLUMNS_PATH = Path(__file__).resolve().parents[3] / "docs" / "phase2" / "report_csv_columns.json"
ALERT_POLICY_SETTING_KEY = "p2_alert_policy"

_CSV_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def load_csv_columns() -> list[str]:
    return json.loads(CSV_COLUMNS_PATH.read_text(encoding="utf-8"))


def _sanitize_csv_text(value: str) -> str:
    """Escape spreadsheet formula-injection prefixes on text cells."""
    if not value:
        return ""
    stripped = value.lstrip(" ")
    if value.startswith(_CSV_FORMULA_PREFIXES) or stripped.startswith(_CSV_FORMULA_PREFIXES):
        return "'" + value
    return value


def _item_vi(item_type_id: str) -> str:
    labels = load_labels_vi()
    return labels["item"].get(item_type_id, BY_ID[item_type_id]["name"])


def _read_min_expiry_days(conn: sqlite3.Connection) -> int:
    try:
        return read_intake_expiry_days(conn)
    except Exception:
        return 0


def _resolve_alert_policy(
    conn: sqlite3.Connection,
    override: Mapping[str, Any] | None,
) -> dict[str, Any]:
    default_cfg = json.loads(POLICY_EXAMPLE_PATH.read_text(encoding="utf-8"))["alert"]
    if override is not None:
        merged = {**default_cfg, **dict(override)}
        return merged

    if has_table(conn, "p2_meta"):
        meta = conn.execute("SELECT state FROM p2_meta WHERE id = 1").fetchone()
        if meta is not None and meta["state"] == "ACTIVE":
            row = conn.execute(
                "SELECT value_json FROM settings WHERE key = ?",
                (ALERT_POLICY_SETTING_KEY,),
            ).fetchone()
            if row is not None:
                parsed = json.loads(row["value_json"])
                if isinstance(parsed, dict):
                    return {**default_cfg, **parsed}
    return dict(default_cfg)


def _lot_has_alert_provenance(
    conn: sqlite3.Connection,
    lot_row: sqlite3.Row,
    *,
    legacy_ids: set[int],
    has_counts_table: bool,
) -> bool:
    """Verify approval provenance and complete attribute evidence for D2-07 cohort alerts."""
    if lot_row["form_status"] != "APPROVED":
        return False
    review_ok = conn.execute(
        "SELECT 1 FROM review_records "
        "WHERE donation_id = ? AND revision = ? AND source = 'ADMIN' AND decision = 'APPROVED' "
        "LIMIT 1",
        (int(lot_row["donation_id"]), int(lot_row["form_revision"])),
    ).fetchone()
    if review_ok is None:
        return False
    try:
        attrs = json.loads(lot_row["attributes_json"])
        if not isinstance(attrs, dict):
            return False
        validate_attributes(str(lot_row["item_type_id"]), lot_row["subtype"], attrs, supply=True)
    except Exception:
        return False
    if unconfirmed_functional_fields(str(lot_row["item_type_id"]), attrs):
        return False

    lid = int(lot_row["id"])
    if has_counts_table and lid not in legacy_ids:
        cnt = conn.execute(
            "SELECT counted_quantity, declared_quantity, item_type_id, subtype "
            "FROM p2_intake_counts "
            "WHERE donation_id = ? AND donation_line_id = ? AND revision = ?",
            (
                int(lot_row["donation_id"]),
                int(lot_row["donation_line_id"]),
                int(lot_row["form_revision"]),
            ),
        ).fetchone()
        if (
            cnt is None
            or cnt["item_type_id"] != lot_row["item_type_id"]
            or cnt["subtype"] != lot_row["subtype"]
            or int(lot_row["line_approved_quantity"]) > int(cnt["counted_quantity"])
        ):
            return False
    return True


def build_cohort_report(
    conn: sqlite3.Connection,
    *,
    from_utc: str,
    to_utc: str,
    item_type_id: str | None = None,
    alert_policy: Mapping[str, Any] | None = None,
    as_of_utc: str | None = None,
) -> ReportOut:
    """Build current-state cohort report and rolling 30d alerts in one consistent read capture."""
    from_dt = parse_utc_z(from_utc, field_path="from_utc")
    to_dt = parse_utc_z(to_utc, field_path="to_utc")
    if from_dt >= to_dt:
        raise Phase2Error(
            422,
            "INVALID_REPORT_WINDOW",
            "Thời điểm bắt đầu phải nhỏ hơn thời điểm kết thúc (cửa sổ nửa mở [from_utc, to_utc)).",
            ["from_utc", "to_utc"],
        )
    if (to_dt - from_dt) > timedelta(days=MAX_REPORT_WINDOW_DAYS):
        raise Phase2Error(
            422,
            "REPORT_WINDOW_TOO_LARGE",
            f"Khoảng thời gian truy vấn báo cáo không được vượt quá {MAX_REPORT_WINDOW_DAYS} ngày.",
            ["from_utc", "to_utc"],
        )
    if item_type_id is not None and item_type_id not in BY_ID:
        raise Phase2Error(
            422,
            "UNKNOWN_ITEM_TYPE",
            "Loại vật phẩm không nằm trong danh mục chuẩn.",
            ["item_type_id"],
        )

    if as_of_utc is not None:
        as_of_dt = parse_utc_z(as_of_utc, field_path="as_of_utc")
        as_of_str = as_of_utc
    else:
        as_of_dt = datetime.now(timezone.utc)
        as_of_str = as_of_dt.strftime("%Y-%m-%dT%H:%M:%S.%fZ")

    if to_dt > as_of_dt:
        raise Phase2Error(
            422,
            "FUTURE_REPORT_WINDOW",
            "Thời điểm kết thúc báo cáo không được vượt quá thời điểm đối chiếu hiện tại.",
            ["to_utc"],
        )

    min_expiry_days = _read_min_expiry_days(conn)
    local_day = as_of_dt.astimezone(VN_TZ).date()

    legacy_reverify = False
    legacy_ids: set[int] = set()
    if has_table(conn, "p2_meta") and has_table(conn, "p2_legacy_lots"):
        meta = conn.execute("SELECT legacy_lot_policy FROM p2_meta WHERE id = 1").fetchone()
        if meta is not None and meta["legacy_lot_policy"] == "REVERIFY":
            legacy_reverify = True
        legacy_ids = {
            int(r[0]) for r in conn.execute("SELECT lot_id FROM p2_legacy_lots").fetchall()
        }
    has_counts_table = has_table(conn, "p2_intake_counts")

    all_lots = conn.execute(
        "SELECT v.*, dl.donation_id, dl.approved_quantity AS line_approved_quantity, "
        "df.status AS form_status, df.revision AS form_revision, "
        "t.unit AS item_unit, t.active AS item_active "
        "FROM v_inventory_quantities v "
        "JOIN donation_lines dl ON dl.id = v.donation_line_id "
        "JOIN donation_forms df ON df.id = dl.donation_id "
        "JOIN item_types t ON t.id = v.item_type_id "
        "ORDER BY v.id"
    ).fetchall()

    # 1. Cohort rows within [from_utc, to_utc)
    grouped: dict[tuple[str, str], dict[str, int]] = defaultdict(
        lambda: {
            "lot_count": 0,
            "approved": 0,
            "available": 0,
            "blocked_free": 0,
            "reserved": 0,
            "received": 0,
            "withdrawn": 0,
        }
    )

    for row in all_lots:
        tid = str(row["item_type_id"])
        if item_type_id is not None and tid != item_type_id:
            continue
        lot_created_z = normalize_db_utc_z(str(row["created_at"]))
        lot_created_dt = parse_utc_z(lot_created_z)
        if not (from_dt <= lot_created_dt < to_dt):
            continue

        lid = int(row["id"])
        approved_q = int(row["approved_quantity"])
        withdrawn_q = int(row["withdrawn_quantity"])
        reserved_q = int(row["reserved_quantity"])
        received_q = int(row["delivered_quantity"])
        phys_free = approved_q - withdrawn_q - reserved_q - received_q
        if phys_free < 0:
            raise Phase2Error(
                409,
                "NEGATIVE_LOT_BALANCE",
                f"Phát hiện số dư âm trên lô #{lid}; cần đối soát trước khi xuất báo cáo.",
            )

        eligible_free = 0
        if (
            phys_free > 0
            and row["status"] == "AVAILABLE"
            and row["form_status"] == "APPROVED"
            and int(row["item_active"]) == 1
            and not (legacy_reverify and lid in legacy_ids)
        ):
            try:
                attrs = json.loads(row["attributes_json"])
                if isinstance(attrs, dict) and not unconfirmed_functional_fields(tid, attrs):
                    check_supply_safety(
                        Supply(
                            lot_id=lid,
                            item_type_id=tid,
                            subtype=row["subtype"],
                            attributes=attrs,
                            condition=row["condition"],
                            expiry_date=row["expiry_date"],
                            quantity=phys_free,
                        ),
                        local_day,
                        min_expiry_days=min_expiry_days,
                    )
                    eligible_free = phys_free
            except Exception:
                eligible_free = 0

        blocked_free = phys_free - eligible_free
        unit = str(row["item_unit"])
        bucket = grouped[(tid, unit)]
        bucket["lot_count"] += 1
        bucket["approved"] += approved_q
        bucket["available"] += eligible_free
        bucket["blocked_free"] += blocked_free
        bucket["reserved"] += reserved_q
        bucket["received"] += received_q
        bucket["withdrawn"] += withdrawn_q

    cohort_rows: list[CohortRow] = []
    for (tid, unit), b in sorted(grouped.items(), key=lambda kv: kv[0]):
        approved_sum = b["approved"]
        received_sum = b["received"]
        committed_net = b["reserved"] + received_sum
        cohort_rows.append(
            CohortRow(
                item_type_id=tid,
                unit=unit,
                lot_count=b["lot_count"],
                approved=approved_sum,
                available=b["available"],
                blocked_free=b["blocked_free"],
                reserved=b["reserved"],
                received=received_sum,
                withdrawn=b["withdrawn"],
                committed_net=committed_net,
                received_over_approved=(received_sum / approved_sum) if approved_sum > 0 else None,
                received_over_committed=(received_sum / committed_net) if committed_net > 0 else None,
            )
        )

    # 2. Rolling 30-day UTC cohort alerts (D2-07)
    resolved_alert = _resolve_alert_policy(conn, alert_policy)
    if not bool(resolved_alert.get("enabled")) or resolved_alert.get("sample_unit") not in ("LOT", "APPROVED_UNIT"):
        return ReportOut(
            as_of=as_of_str,
            window_start=from_utc,
            window_end=to_utc,
            rows=cohort_rows,
            alerts=[],
            alert_status="NOT_CONFIGURED",
        )

    sample_unit = resolved_alert["sample_unit"]
    sample_min = int(resolved_alert.get("sample_min", 10))
    min_age_days = int(resolved_alert.get("minimum_age_days", 7))
    window_days = int(resolved_alert.get("window_days", 30))
    threshold = float(resolved_alert.get("receipt_rate_lt", 0.25))

    rolling_start_dt = as_of_dt - timedelta(days=window_days)
    matured_cutoff_dt = as_of_dt - timedelta(days=min_age_days)

    alert_groups: dict[str, dict[str, int]] = defaultdict(
        lambda: {"lot_count": 0, "approved": 0, "received": 0}
    )
    for row in all_lots:
        tid = str(row["item_type_id"])
        if item_type_id is not None and tid != item_type_id:
            continue
        lot_created_z = normalize_db_utc_z(str(row["created_at"]))
        lot_created_dt = parse_utc_z(lot_created_z)
        # Rolling window [as_of - 30d, as_of) AND matured age >= 7*24h
        if not (rolling_start_dt <= lot_created_dt < as_of_dt):
            continue
        if lot_created_dt > matured_cutoff_dt:
            continue
        if not _lot_has_alert_provenance(
            conn,
            row,
            legacy_ids=legacy_ids,
            has_counts_table=has_counts_table,
        ):
            continue
        ag = alert_groups[tid]
        ag["lot_count"] += 1
        ag["approved"] += int(row["approved_quantity"])
        ag["received"] += int(row["delivered_quantity"])

    alerts: list[AlertOut] = []
    for tid in sorted(alert_groups):
        ag = alert_groups[tid]
        cohort_count = ag["lot_count"] if sample_unit == "LOT" else ag["approved"]
        approved_sum = ag["approved"]
        received_sum = ag["received"]
        if cohort_count < sample_min or approved_sum <= 0:
            continue
        rate = received_sum / approved_sum
        if rate < threshold:
            unit_label = "lô" if sample_unit == "LOT" else "đơn vị duyệt"
            alerts.append(
                AlertOut(
                    item_type_id=tid,
                    cohort_count=cohort_count,
                    sample_unit=sample_unit,
                    received_over_approved=rate,
                    message=(
                        f"Cảnh báo rà soát vận hành: Nhóm {_item_vi(tid)} có tỷ lệ xác nhận nhận/đã duyệt "
                        f"đạt {rate:.1%} trên {cohort_count} {unit_label} đủ tuổi (>= {min_age_days} ngày) "
                        f"trong cửa sổ trượt {window_days} ngày UTC (ngưỡng < {threshold:.0%}). "
                        f"Chỉ dùng để quản trị viên rà soát quy trình, không suy diễn gian lận."
                    ),
                )
            )

    return ReportOut(
        as_of=as_of_str,
        window_start=from_utc,
        window_end=to_utc,
        rows=cohort_rows,
        alerts=alerts,
        alert_status="EVALUATED",
    )


def export_report_csv(report: ReportOut) -> str:
    """Serialize a captured ``ReportOut`` to UTF-8 CSV matching ``report_csv_columns.json``."""
    columns = load_csv_columns()
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=columns, lineterminator="\n")
    writer.writeheader()

    shared_meta = {
        "as_of": _sanitize_csv_text(report.as_of),
        "window_start": _sanitize_csv_text(report.window_start),
        "window_end": _sanitize_csv_text(report.window_end),
        "alert_status": _sanitize_csv_text(report.alert_status),
    }

    # Always emit META row first, even when rows and alerts are empty
    writer.writerow(
        {
            col: shared_meta.get(col, "META" if col == "record_type" else "")
            for col in columns
        }
    )

    for row in sorted(report.rows, key=lambda r: r.item_type_id):
        writer.writerow(
            {
                "record_type": "COHORT",
                **shared_meta,
                "item_type_id": _sanitize_csv_text(row.item_type_id),
                "unit": _sanitize_csv_text(row.unit),
                "lot_count": row.lot_count,
                "approved": row.approved,
                "available": row.available,
                "blocked_free": row.blocked_free,
                "reserved": row.reserved,
                "received": row.received,
                "withdrawn": row.withdrawn,
                "committed_net": row.committed_net,
                "received_over_approved": (
                    "" if row.received_over_approved is None else row.received_over_approved
                ),
                "received_over_committed": (
                    "" if row.received_over_committed is None else row.received_over_committed
                ),
                "cohort_count": "",
                "sample_unit": "",
                "message": "",
            }
        )

    for alert in sorted(report.alerts, key=lambda a: (a.item_type_id, a.sample_unit)):
        writer.writerow(
            {
                "record_type": "ALERT",
                **shared_meta,
                "item_type_id": _sanitize_csv_text(alert.item_type_id),
                "unit": _sanitize_csv_text(BY_ID[alert.item_type_id]["unit"]),
                "lot_count": "",
                "approved": "",
                "available": "",
                "blocked_free": "",
                "reserved": "",
                "received": "",
                "withdrawn": "",
                "committed_net": "",
                "received_over_approved": alert.received_over_approved,
                "received_over_committed": "",
                "cohort_count": alert.cohort_count,
                "sample_unit": _sanitize_csv_text(alert.sample_unit),
                "message": _sanitize_csv_text(alert.message),
            }
        )

    return buf.getvalue()


def get_admin_ai_usage(
    conn: sqlite3.Connection,
    *,
    period_local: str | None = None,
    now_utc: str | None = None,
) -> AIUsageOut:
    """Admin-only AI usage aggregate per (model, task) for a VN local day (D2-09).

    Never touches ``token_events`` and never exposes raw prompts, HMAC digests, or secrets.
    """
    if period_local is None:
        ref_dt = parse_utc_z(now_utc, field_path="now_utc") if now_utc is not None else datetime.now(timezone.utc)
        target_day = ref_dt.astimezone(VN_TZ).date().isoformat()
    else:
        if not isinstance(period_local, str) or len(period_local) != 10:
            raise Phase2Error(
                422,
                "INVALID_PERIOD_LOCAL",
                "Ngày thống kê phải có định dạng YYYY-MM-DD.",
                ["period_local"],
            )
        try:
            parsed_date = date.fromisoformat(period_local)
        except ValueError as exc:
            raise Phase2Error(
                422,
                "INVALID_PERIOD_LOCAL",
                "Ngày thống kê không hợp lệ.",
                ["period_local"],
            ) from exc
        if parsed_date.isoformat() != period_local:
            raise Phase2Error(
                422,
                "INVALID_PERIOD_LOCAL",
                "Ngày thống kê phải có định dạng YYYY-MM-DD.",
                ["period_local"],
            )
        target_day = period_local

    if not (has_table(conn, "p2_ai_operations") and has_table(conn, "p2_ai_attempts")):
        return AIUsageOut(period_local=target_day, items=[])

    rows = conn.execute(
        "SELECT a.model AS model, o.task AS task, "
        "count(a.id) AS attempts, "
        "coalesce(sum(a.prompt_tokens), 0) AS known_prompt_tokens, "
        "coalesce(sum(a.completion_tokens), 0) AS known_completion_tokens, "
        "sum(CASE WHEN a.prompt_tokens IS NULL OR a.completion_tokens IS NULL THEN 1 ELSE 0 END) AS unknown_usage_attempts, "
        "coalesce(sum(CASE WHEN a.prompt_tokens IS NULL AND a.status <> 'FAILED' THEN a.reserved_tokens ELSE 0 END), 0) AS reserved_tokens "
        "FROM p2_ai_attempts a "
        "JOIN p2_ai_operations o ON o.id = a.operation_id "
        "WHERE o.period_local = ? "
        "GROUP BY a.model, o.task "
        "ORDER BY a.model ASC, o.task ASC",
        (target_day,),
    ).fetchall()

    items = [
        AIUsageRow(
            model=str(r["model"]),
            task=r["task"],
            attempts=int(r["attempts"]),
            known_prompt_tokens=int(r["known_prompt_tokens"]),
            known_completion_tokens=int(r["known_completion_tokens"]),
            unknown_usage_attempts=int(r["unknown_usage_attempts"]),
            reserved_tokens=int(r["reserved_tokens"]),
        )
        for r in rows
    ]
    return AIUsageOut(period_local=target_day, items=items)
