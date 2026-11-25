"""G5 draft E/F/G. Recompute from feasible integer lines, never client metrics."""
from collections import defaultdict
from fractions import Fraction
from math import isfinite

from app.v3.compatibility import build_candidate_graph, validated_snapshot, MatchingInputError, MatchingContext
from app.v3.contracts import AllocationLine, Snapshot


def utility(r: Fraction) -> Fraction:
    if not 0 <= r <= 1:
        raise ValueError('Fill ratio out of range')
    return min(Fraction(8,5)*r, Fraction(6,5)*r+Fraction(1,10),
               Fraction(4,5)*r+Fraction(3,10), Fraction(2,5)*r+Fraction(3,5))


def _mean(values):
    values = list(values)
    return sum(values, Fraction(0)) / len(values) if values else Fraction(0)


def evaluate(snapshot: Snapshot, lines: list[AllocationLine], context: MatchingContext, *, alpha: float | None = None) -> dict[str, float]:
    """Feasibility + common metrics; not a proof of algorithm-specific correctness."""
    clean = validated_snapshot(snapshot, context)
    graph = build_candidate_graph(clean, context)
    valid_pairs = set(graph.edges)
    stock = {lot.lot_id: lot.quantity for lot in clean.items}
    need = {d.request_line_id: d.quantity for d in clean.requests}
    used, received = defaultdict(int), defaultdict(int)
    pairs = set()
    for line in lines:
        try:
            line = AllocationLine.model_validate(line.model_dump())
        except (ValueError, AttributeError, TypeError) as exc:
            raise MatchingInputError('Invalid allocation line') from exc
        pair = (line.lot_id, line.request_line_id)
        if pair in pairs:
            raise MatchingInputError('Duplicate allocation pair')
        if pair not in valid_pairs:
            raise MatchingInputError('Incompatible or unknown allocation pair')
        pairs.add(pair)
        used[line.lot_id] += line.quantity
        received[line.request_line_id] += line.quantity
        if used[line.lot_id] > stock[line.lot_id] or received[line.request_line_id] > need[line.request_line_id]:
            raise MatchingInputError('Allocation exceeds supply or demand')
    ratios = {qid: Fraction(received[qid], qty) for qid, qty in need.items()}
    requests = defaultdict(list)
    for demand in clean.requests:
        requests[demand.request_id].append(ratios[demand.request_line_id])
    request_ratios = [_mean(values) for values in requests.values()]
    full_line = _mean(int(r == 1) for r in ratios.values())
    full_request = _mean(int(r == 1) for r in request_ratios)
    e = (full_line + full_request) / 2
    f = (_mean(utility(r) for r in ratios.values()) + _mean(utility(r) for r in request_ratios)) / 2
    g = _mean(ratios.values())
    result = dict(E=e, F=f, G=g, full_line_rate=full_line, full_request_rate=full_request,
                  coverage_any_line=_mean(int(r > 0) for r in ratios.values()),
                  coverage_any_request=_mean(int(r > 0) for r in request_ratios),
                  mean_line_fill=g, mean_request_fill=_mean(request_ratios),
                  unmatched_line_count=len(graph.unmatched_line_ids))
    if alpha is not None:
        if type(alpha) not in (float, int) or not isfinite(alpha) or not 0 <= alpha <= 1:
            raise MatchingInputError('Invalid alpha')
        a = Fraction(str(alpha))
        result['J'] = a*e + (1-a)*f
    return {key: float(val) for key, val in result.items()}
