"""TV4 Allocation Run & Storage API endpoints (V2 contract)."""
from collections import defaultdict
from datetime import date
import json
import sqlite3
from typing import Any

from fastapi import APIRouter, HTTPException, status

from app.common.contracts import (
    AllocationInput,
    AllocationOutput,
    AllocationRunIn,
    DemandLine,
    InventoryLot,
    vietnam_today,
)
from app.db.database import get_db
from app.services.allocation_engine import allocate_fcfs
from app.services.verification import AllocationVerificationError, verify_allocation

router = APIRouter(prefix="/api/allocations", tags=["Allocations"])


def load_allocation_snapshot(conn: sqlite3.Connection) -> AllocationInput:
    """Read original inventory stock and all accepted request lines in a single snapshot."""
    item_rows = conn.execute(
        """
        SELECT id AS item_id, name, category, quantity,
               condition, status, is_active, expiry_date
        FROM items
        ORDER BY id ASC
        """
    ).fetchall()

    request_rows = conn.execute(
        """
        SELECT rf.id AS request_id,
               rl.id AS request_line_id,
               rl.line_order,
               rf.accepted_at,
               rl.name,
               rl.category,
               rl.quantity,
               rl.min_condition
        FROM request_lines AS rl
        JOIN request_forms AS rf ON rf.id = rl.request_id
        ORDER BY rf.accepted_at ASC, rf.id ASC, rl.line_order ASC, rl.id ASC
        """
    ).fetchall()

    items = [InventoryLot(**dict(row)) for row in item_rows]
    requests = [DemandLine(**dict(row)) for row in request_rows]
    return AllocationInput(items=items, requests=requests)


def _build_run_detail(
    run_row: sqlite3.Row,
    line_rows: list[sqlite3.Row],
) -> dict[str, Any]:
    """Reconstruct run detail payload from stored snapshot and allocation_lines."""
    try:
        snapshot_wrapper = json.loads(run_row["input_snapshot_json"])
        if not isinstance(snapshot_wrapper, dict) or "data" not in snapshot_wrapper:
            raise ValueError("Missing data key in snapshot wrapper")
        snapshot_input = AllocationInput.model_validate(snapshot_wrapper["data"])
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Stored run snapshot is corrupted or invalid.",
        ) from exc

    lines_out = [
        {
            "item_id": row["item_id"],
            "request_line_id": row["request_line_id"],
            "allocated_quantity": row["allocated_quantity"],
        }
        for row in line_rows
    ]

    allocated_by_req: dict[int, int] = defaultdict(int)
    for item in lines_out:
        allocated_by_req[item["request_line_id"]] += item["allocated_quantity"]

    requests_out = []
    total_requested = 0
    for req in snapshot_input.requests:
        alloc_qty = allocated_by_req.get(req.request_line_id, 0)
        rem_qty = req.quantity - alloc_qty
        if alloc_qty == 0:
            fulfillment_status = "UNFULFILLED"
        elif alloc_qty < req.quantity:
            fulfillment_status = "PARTIAL"
        else:
            fulfillment_status = "FULFILLED"

        total_requested += req.quantity
        requests_out.append(
            {
                "request_id": req.request_id,
                "request_line_id": req.request_line_id,
                "name": req.name,
                "category": req.category,
                "quantity": req.quantity,
                "allocated_quantity": alloc_qty,
                "remaining_quantity": rem_qty,
                "fulfillment_status": fulfillment_status,
            }
        )

    total_allocated = sum(item["allocated_quantity"] for item in lines_out)
    total_remaining = total_requested - total_allocated

    return {
        "id": run_row["id"],
        "algorithm": run_row["algorithm"],
        "created_at": run_row["created_at"],
        "is_current": run_row["is_current"],
        "lines": lines_out,
        "requests": requests_out,
        "totals": {
            "requested_quantity": total_requested,
            "allocated_quantity": total_allocated,
            "remaining_quantity": total_remaining,
        },
    }


@router.post("/run", status_code=status.HTTP_201_CREATED)
def run_allocation(payload: AllocationRunIn = AllocationRunIn()):
    """Execute full FCFS recompute, verify independently, and atomically store current run."""
    as_of: date = vietnam_today()

    try:
        with get_db(write=True) as conn:
            data = load_allocation_snapshot(conn)
            result: AllocationOutput = allocate_fcfs(data, as_of=as_of)
            verify_allocation(data, result, as_of=as_of)

            snapshot_wrapper = {
                "as_of": as_of.isoformat(),
                "data": data.model_dump(mode="json"),
            }
            snapshot_json = json.dumps(snapshot_wrapper, ensure_ascii=False)

            cursor = conn.execute(
                """
                INSERT INTO allocation_runs (algorithm, is_current, input_snapshot_json)
                VALUES (?, 0, ?)
                """,
                (payload.algorithm, snapshot_json),
            )
            run_id = cursor.lastrowid

            for line in result.lines:
                conn.execute(
                    """
                    INSERT INTO allocation_lines (run_id, item_id, request_line_id, allocated_quantity)
                    VALUES (?, ?, ?, ?)
                    """,
                    (run_id, line.item_id, line.request_line_id, line.allocated_quantity),
                )

            conn.execute("UPDATE allocation_runs SET is_current = 0 WHERE is_current = 1")
            conn.execute("UPDATE allocation_runs SET is_current = 1 WHERE id = ?", (run_id,))

            run_row = conn.execute(
                "SELECT id, algorithm, created_at, is_current, input_snapshot_json FROM allocation_runs WHERE id = ?",
                (run_id,),
            ).fetchone()
            line_rows = conn.execute(
                """
                SELECT item_id, request_line_id, allocated_quantity
                FROM allocation_lines
                WHERE run_id = ?
                ORDER BY id ASC
                """,
                (run_id,),
            ).fetchall()

            run_detail = _build_run_detail(run_row, line_rows)
    except AllocationVerificationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc

    return {"run": run_detail}


@router.get("/current")
def get_current_allocation():
    """Return the current active allocation proposal or {'run': None} if none exists."""
    with get_db() as conn:
        run_row = conn.execute(
            """
            SELECT id, algorithm, created_at, is_current, input_snapshot_json
            FROM allocation_runs
            WHERE is_current = 1
            """
        ).fetchone()

        if run_row is None:
            return {"run": None}

        line_rows = conn.execute(
            """
            SELECT item_id, request_line_id, allocated_quantity
            FROM allocation_lines
            WHERE run_id = ?
            ORDER BY id ASC
            """,
            (run_row["id"],),
        ).fetchall()

        return {"run": _build_run_detail(run_row, line_rows)}


@router.get("/runs")
def list_allocation_runs():
    """List historical allocation run summaries ordered from newest to oldest."""
    with get_db() as conn:
        rows = conn.execute(
            """
            SELECT id, algorithm, created_at, is_current
            FROM allocation_runs
            ORDER BY id DESC
            """
        ).fetchall()

    items = [dict(row) for row in rows]
    return {"items": items, "total": len(items)}


@router.get("/runs/{run_id}")
def get_allocation_run_by_id(run_id: int):
    """Reconstruct a historical allocation run from its stored snapshot."""
    with get_db() as conn:
        run_row = conn.execute(
            """
            SELECT id, algorithm, created_at, is_current, input_snapshot_json
            FROM allocation_runs
            WHERE id = ?
            """,
            (run_id,),
        ).fetchone()

        if run_row is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Allocation run {run_id} not found.",
            )

        line_rows = conn.execute(
            """
            SELECT item_id, request_line_id, allocated_quantity
            FROM allocation_lines
            WHERE run_id = ?
            ORDER BY id ASC
            """,
            (run_id,),
        ).fetchall()

        return {"run": _build_run_detail(run_row, line_rows)}