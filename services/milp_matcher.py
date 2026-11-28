"""MILP optimizer for matching pending receive tickets with available warehouse batches."""

from __future__ import annotations

from typing import Any
import numpy as np
from scipy.optimize import Bounds, LinearConstraint, milp


def optimize_warehouse_matching(
    warehouse_items: list[dict[str, Any]],
    receive_tickets: list[dict[str, Any]],
) -> dict[str, Any]:
    """Solve a 0-1 MILP to maximize fulfilled receive tickets without exceeding warehouse stock.

    Decision variable x[k] in {0, 1} represents assigning compatible (ticket i, warehouse j).
    Each ticket can be matched at most once; total quantity assigned from warehouse j <= stock_j.
    """
    avail = [w for w in warehouse_items if w.get("status") == "available" and int(w.get("quantity") or 0) > 0]
    pending = [r for r in receive_tickets if r.get("status") == "pending"]

    pairs: list[tuple[int, int, float, int]] = []
    for ti, rt in enumerate(pending):
        req_qty = max(1, int(rt.get("quantity") or 1))
        for wi, wh in enumerate(avail):
            if str(rt.get("item_name") or "").strip().lower() != str(wh.get("item_name") or "").strip().lower():
                continue
            if int(wh.get("quantity") or 0) < req_qty:
                continue
            score = 10.0 + float(req_qty)
            if rt.get("size") and wh.get("size") and rt["size"] == wh["size"]:
                score += 3.0
            if rt.get("color") and wh.get("color") and rt["color"] == wh["color"]:
                score += 2.0
            pairs.append((ti, wi, score, req_qty))

    if not pairs:
        return {"assignments": [], "total_score": 0.0, "matched_tickets": 0}

    n_vars = len(pairs)
    c = np.array([-p[2] for p in pairs], dtype=float)  # minimize -score
    integrality = np.ones(n_vars, dtype=int)
    bounds = Bounds(lb=np.zeros(n_vars), ub=np.ones(n_vars))

    rows: list[np.ndarray] = []
    ub_list: list[float] = []

    # Constraint 1: each receive ticket matched at most once
    for ti in range(len(pending)):
        row = np.zeros(n_vars, dtype=float)
        has_var = False
        for k, (pti, _, _, _) in enumerate(pairs):
            if pti == ti:
                row[k] = 1.0
                has_var = True
        if has_var:
            rows.append(row)
            ub_list.append(1.0)

    # Constraint 2: warehouse stock capacity
    for wi, wh in enumerate(avail):
        row = np.zeros(n_vars, dtype=float)
        has_var = False
        for k, (_, pwi, _, qty) in enumerate(pairs):
            if pwi == wi:
                row[k] = float(qty)
                has_var = True
        if has_var:
            rows.append(row)
            ub_list.append(float(wh["quantity"]))

    constraints = LinearConstraint(np.vstack(rows), lb=np.full(len(rows), -np.inf), ub=np.array(ub_list))
    res = milp(c=c, integrality=integrality, bounds=bounds, constraints=constraints)

    assignments = []
    if res.success and res.x is not None:
        for k, val in enumerate(res.x):
            if val > 0.5:
                ti, wi, score, qty = pairs[k]
                rt = pending[ti]
                wh = avail[wi]
                assignments.append({
                    "receive_ticket_id": rt["id"],
                    "receive_code": rt["receive_code"],
                    "recipient_name": rt["recipient_name"],
                    "warehouse_item_id": wh["id"],
                    "item_name": wh["item_name"],
                    "quantity": qty,
                    "size": wh.get("size"),
                    "color": wh.get("color"),
                    "score": score,
                })

    return {
        "assignments": assignments,
        "total_score": round(float(-res.fun), 2) if res.success and res.fun is not None else 0.0,
        "matched_tickets": len(assignments),
    }
