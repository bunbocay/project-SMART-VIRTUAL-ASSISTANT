"""G6-04 & G6-05 cohort reporting, CSV/JSON export, rolling 30d alerts, and Admin AI usage.

Shares exact lot eligibility and provenance evaluation with G5 via
``app.v3.phase2.eligibility.evaluate_phase2_universe`` (G6-P0-03).
Fails closed on missing/unsigned policy, invalid contract version, or invalid
``min_expiry_days`` configuration; never writes to stock or token ledgers.
"""
from __future__ import annotations

from collections import defaultdict
import csv
from datetime import date, datetime, timedelta, timezone
import io
import json
import math
from pathlib import Path
import sqlite3
from typing import Any, Callable, Mapping

from app.v3.catalog import BY_ID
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
    parse_utc_z,
)
from app.v3.phase2.eligibility import evaluate_phase2_universe
from app.v3.phase2.errors import Phase2Error
from app.v3.phase2.g5 import G5Policy
from app.v3.verification import VN_TZ

MAX_REPORT_WINDOW_DAYS = 366
CSV_COLUMNS_PATH = Path(__file__).resolve().parents[3] / "docs" / "phase2" / "report_csv_columns.json"

_CSV_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")
_REQUIRED_ENABLED_ALERT_KEYS = frozenset(
    {"enabled", "sample_unit", "sample_min", "minimum_age_days", "window_days", "receipt_rate_lt"}
)
_OPTIONAL_ALERT_PROVENANCE_KEYS = frozenset({"policy_version", "approved_by"})
_ALLOWED_ALERT_KEYS = _REQUIRED_ENABLED_ALERT_KEYS | _OPTIONAL_ALERT_PROVENANCE_KEYS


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


def _validate_signed_alert_policy(
    override: Mapping[str, Any] | None,
) -> dict[str, Any]:
    """Strictly validate explicit D2-07 alert config; NEVER merges policy.example.json defaults (R2-03)."""
    if override is None:
        return {"enabled": False}
    if not isinstance(override, Mapping):
        raise Phase2Error(503, "INVALID_ALERT_POLICY", "Cấu hình cảnh báo D2-07 không hợp lệ.")

    unknown_keys = set(override.keys()) - _ALLOWED_ALERT_KEYS
    if unknown_keys:
        raise Phase2Error(
            503,
            "INVALID_ALERT_POLICY",
            f"Cấu hình cảnh báo D2-07 chứa trường không được hỗ trợ: {', '.join(sorted(map(str, unknown_keys)))}.",
        )

    if "enabled" not in override or type(override["enabled"]) is not bool:
        raise Phase2Error(
            503,
            "INVALID_ALERT_POLICY",
            "Trường enabled của cấu hình cảnh báo D2-07 phải có kiểu boolean chính xác.",
        )

    if override["enabled"] is False:
        return {"enabled": False}

    missing_keys = _REQUIRED_ENABLED_ALERT_KEYS - set(override.keys())
    if missing_keys:
        raise Phase2Error(
            503,
            "INVALID_ALERT_POLICY",
            f"Cấu hình cảnh báo D2-07 thiếu tham số bắt buộc ({', '.join(sorted(missing_keys))}); không tự điền ngưỡng mẫu.",
        )

    for prov_key in _OPTIONAL_ALERT_PROVENANCE_KEYS:
        if prov_key in override:
            val = override[prov_key]
            if not isinstance(val, str) or not val.strip():
                raise Phase2Error(
                    503,
                    "INVALID_ALERT_POLICY",
                    f"Trường chứng thực {prov_key} của cấu hình cảnh báo phải là chuỗi không rỗng.",
                )

    sample_unit = override["sample_unit"]
    sample_min = override["sample_min"]
    min_age_days = override["minimum_age_days"]
    window_days = override["window_days"]
    threshold = override["receipt_rate_lt"]
    if (
        sample_unit not in ("LOT", "APPROVED_UNIT")
        or type(sample_min) is not int
        or not (1 <= sample_min <= 100_000)
        or type(min_age_days) is not int
        or not (0 <= min_age_days <= 365)
        or type(window_days) is not int
        or not (1 <= window_days <= 365)
        or window_days < min_age_days
        or not isinstance(threshold, (int, float))
        or isinstance(threshold, bool)
        or not math.isfinite(float(threshold))
        or not (0.0 < float(threshold) <= 1.0)
    ):
        raise Phase2Error(
            503,
            "INVALID_ALERT_POLICY",
            "Ngưỡng cấu hình cảnh báo D2-07 không hợp lệ.",
        )

    return {
        "enabled": True,
        "sample_unit": sample_unit,
        "sample_min": sample_min,
        "minimum_age_days": min_age_days,
        "window_days": window_days,
        "receipt_rate_lt": float(threshold),
    }


def build_cohort_report(
    conn: sqlite3.Connection,
    *,
    from_utc: str,
    to_utc: str,
    item_type_id: str | None = None,
    policy: G5Policy | None = None,
    policy_loader: Callable[[sqlite3.Connection], Any] | None = None,
    alert_policy: Mapping[str, Any] | None = None,
    as_of_utc: str | None = None,
) -> ReportOut:
    """Build current-state cohort report and rolling 30d alerts using G5 shared eligibility."""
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

    resolved_alert = _validate_signed_alert_policy(alert_policy)
    universe = evaluate_phase2_universe(
        conn,
        policy=policy,
        policy_loader=policy_loader,
        as_of_utc=as_of_utc,
    )
    as_of_str = universe.as_of_z
    as_of_dt = parse_utc_z(as_of_str, field_path="as_of_utc")

    if to_dt > as_of_dt:
        raise Phase2Error(
            422,
            "FUTURE_REPORT_WINDOW",
            "Thời điểm kết thúc báo cáo không được vượt quá thời điểm đối chiếu hiện tại.",
            ["to_utc"],
        )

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

    for ev in universe.lots.values():
        if item_type_id is not None and ev.item_type_id != item_type_id:
            continue
        lot_created_dt = parse_utc_z(ev.created_at_z)
        if not (from_dt <= lot_created_dt < to_dt):
            continue
        bucket = grouped[(ev.item_type_id, ev.unit)]
        bucket["lot_count"] += 1
        bucket["approved"] += ev.approved
        bucket["available"] += ev.eligible_free
        bucket["blocked_free"] += ev.blocked_free
        bucket["reserved"] += ev.reserved
        bucket["received"] += ev.received
        bucket["withdrawn"] += ev.withdrawn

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
    if resolved_alert["enabled"] is not True:
        return ReportOut(
            as_of=as_of_str,
            window_start=from_utc,
            window_end=to_utc,
            rows=cohort_rows,
            alerts=[],
            alert_status="NOT_CONFIGURED",
        )

    sample_unit = resolved_alert["sample_unit"]
    sample_min = int(resolved_alert["sample_min"])
    min_age_days = int(resolved_alert["minimum_age_days"])
    window_days = int(resolved_alert["window_days"])
    threshold = float(resolved_alert["receipt_rate_lt"])

    rolling_start_dt = as_of_dt - timedelta(days=window_days)
    matured_cutoff_dt = as_of_dt - timedelta(days=min_age_days)

    alert_groups: dict[str, dict[str, int]] = defaultdict(
        lambda: {"lot_count": 0, "approved": 0, "received": 0}
    )
    for ev in universe.lots.values():
        if item_type_id is not None and ev.item_type_id != item_type_id:
            continue
        lot_created_dt = parse_utc_z(ev.created_at_z)
        if not (rolling_start_dt <= lot_created_dt < as_of_dt):
            continue
        if lot_created_dt > matured_cutoff_dt:
            continue
        if not ev.provenance_valid:
            continue
        ag = alert_groups[ev.item_type_id]
        ag["lot_count"] += 1
        ag["approved"] += ev.approved
        ag["received"] += ev.received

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
