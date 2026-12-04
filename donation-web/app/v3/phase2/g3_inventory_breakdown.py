"""G3-05 inventory breakdown per lot (read-only, Phase 2 RC0 semantics, NOT MOUNTED).

Reads the existing V3 view v_inventory_quantities. No new table, no new route (the contract
lists no new inventory endpoint; existing inventory list/detail views keep their shapes).

Buckets per lot:
- available  : from the view (eligible, free, AVAILABLE status, approved donation, active type)
- reserved   : committed to recipients but not yet received
- received   : delivered to recipients (view column delivered_quantity)
- withdrawn  : withdrawn by Admin
- blocked_free: approved stock that is free but not available (ineligible or blocked lot)

Reconciliation (D2-08 CohortRow semantics):
  approved = available + blocked_free + reserved + received + withdrawn
blocked_free is derived as the remainder, so the identity holds by construction. A negative
remainder means the view and the lot disagree; that raises 409 instead of hiding it.
"""
from __future__ import annotations

from dataclasses import dataclass
import sqlite3

from app.v3.phase2.errors import Phase2Error


@dataclass(frozen=True)
class LotBreakdown:
    lot_id: int
    donation_line_id: int
    item_type_id: str
    subtype: str
    status: str
    approved: int
    available: int
    blocked_free: int
    reserved: int
    received: int
    withdrawn: int

    def reconciles(self) -> bool:
        return self.approved == self.available + self.blocked_free + self.reserved + self.received + self.withdrawn


def load_lot_breakdowns(conn: sqlite3.Connection, *, item_type_id: str | None = None) -> list[LotBreakdown]:
    sql = (
        "SELECT id, donation_line_id, item_type_id, subtype, status, approved_quantity, withdrawn_quantity,"
        " reserved_quantity, delivered_quantity, available_quantity"
        " FROM v_inventory_quantities"
    )
    params: list[object] = []
    if item_type_id is not None:
        sql += " WHERE item_type_id = ?"
        params.append(item_type_id)
    sql += " ORDER BY id"

    result: list[LotBreakdown] = []
    for row in conn.execute(sql, params).fetchall():
        approved = int(row["approved_quantity"])
        withdrawn = int(row["withdrawn_quantity"])
        reserved = int(row["reserved_quantity"])
        received = int(row["delivered_quantity"])
        available = int(row["available_quantity"])
        blocked_free = approved - withdrawn - reserved - received - available
        if blocked_free < 0:
            raise Phase2Error(
                409,
                "INCONSISTENT_INVENTORY",
                "Số liệu tồn kho không nhất quán giữa lô và cam kết. Cần đối soát trước khi tiếp tục.",
            )
        result.append(
            LotBreakdown(
                lot_id=int(row["id"]),
                donation_line_id=int(row["donation_line_id"]),
                item_type_id=str(row["item_type_id"]),
                subtype=str(row["subtype"]),
                status=str(row["status"]),
                approved=approved,
                available=available,
                blocked_free=blocked_free,
                reserved=reserved,
                received=received,
                withdrawn=withdrawn,
            )
        )
    return result
