"""Pure G5 candidate matching (ADR06 draft). No database, network or AI calls.

The seed context is for offline development only. Live catalog/settings and policy
activation belong to the later orchestration step. Do not use this as approval.
"""
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timezone
from fractions import Fraction
import json
import unicodedata
from zoneinfo import ZoneInfo

from app.v3.catalog import BY_ID, validate_attributes
from app.v3.contracts import Demand, Snapshot, Supply

POLICY_VERSION = 'g5-spec-1.0-rc1'
VN = ZoneInfo('Asia/Ho_Chi_Minh')
FOOD = frozenset(('PACKAGED_FOOD', 'BEVERAGE'))
FUNCTIONAL = frozenset(('straps_intact', 'zipper_works', 'closure_works', 'strap_intact', 'works'))
MIN_NUMERIC = frozenset(('capacity_l', 'pages', 'blank_pages', 'max_laptop_inches'))
WATER = {'NONE': 0, 'RESISTANT': 1, 'WATERPROOF': 2}


class MatchingInputError(ValueError):
    """Malformed input/context, distinct from a valid incompatible pair."""


def _catalog_json():
    return json.dumps(BY_ID, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)


@dataclass(frozen=True)
class MatchingContext:
    catalog_json: str
    active_item_ids: frozenset[str]
    min_expiry_days: int
    policy_version: str = POLICY_VERSION

    def __post_init__(self):
        if type(self.min_expiry_days) is not int or not 0 <= self.min_expiry_days <= 36500:
            raise MatchingInputError('min_expiry_days must be an explicit nonnegative integer <= 36500')
        if self.policy_version != POLICY_VERSION:
            raise MatchingInputError('Unsupported draft matching policy')
        # Deliberately fail closed rather than use a changed catalog with the old validator.
        if self.catalog_json != _catalog_json():
            raise MatchingInputError('Catalog differs from reviewed seed; coordinate G2 integration')
        if not isinstance(self.active_item_ids, frozenset) or not self.active_item_ids <= BY_ID.keys():
            raise MatchingInputError('Invalid active item IDs')


def seed_context(*, min_expiry_days: int, active_item_ids=None) -> MatchingContext:
    """Synthetic/seed-only context; explicit expiry threshold; no production activation."""
    return MatchingContext(_catalog_json(), frozenset(BY_ID if active_item_ids is None else active_item_ids), min_expiry_days)


def _check_context(context):
    if not isinstance(context, MatchingContext) or context.catalog_json != _catalog_json():
        raise MatchingInputError('Missing or stale catalog context')


def parse_timestamp(value: str) -> datetime:
    try:
        if not isinstance(value, str):
            raise ValueError('Expected string')
        instant = datetime.fromisoformat(value)
        if instant.tzinfo is None or instant.utcoffset() is None:
            raise ValueError('Timezone required')
        return instant.astimezone(timezone.utc)
    except (ValueError, OverflowError) as exc:
        raise MatchingInputError(f'Invalid timezone-aware timestamp: {value!r}') from exc


def fifo_key(demand: Demand):
    return (parse_timestamp(demand.approved_at), demand.request_id, demand.line_order, demand.request_line_id)


def normalize_text(value: str) -> str:
    return unicodedata.normalize('NFC', ' '.join(unicodedata.normalize('NFC', value).casefold().split()))


def _expiry(value):
    if value is None:
        return None
    try:
        parsed = date.fromisoformat(value)
        if parsed.isoformat() != value:
            raise ValueError('Expected YYYY-MM-DD')
        return parsed
    except (TypeError, ValueError) as exc:
        raise MatchingInputError('Invalid expiry date, expected YYYY-MM-DD') from exc


def _validate_supply(supply):
    item = validate_attributes(supply.item_type_id, supply.subtype, supply.attributes, supply=True)
    expiry = _expiry(supply.expiry_date)
    if item['category'] in FOOD and expiry is None:
        raise MatchingInputError('Food/beverage expiry required')
    return item, expiry


def _validate_demand(demand):
    return validate_attributes(demand.item_type_id, demand.subtype, demand.requirements, supply=False)


def validated_snapshot(snapshot: Snapshot, context: MatchingContext) -> Snapshot:
    """Strictly revalidate even previously constructed/mutated Pydantic models."""
    _check_context(context)
    try:
        clean = Snapshot.model_validate(snapshot.model_dump())
        as_of = parse_timestamp(clean.as_of)
        orders = set()
        request_times = {}
        for lot in clean.items:
            _validate_supply(lot)
        for demand in clean.requests:
            _validate_demand(demand)
            when = parse_timestamp(demand.approved_at)
            if when > as_of:
                raise MatchingInputError('Demand approved after snapshot')
            if request_times.setdefault(demand.request_id, when) != when:
                raise MatchingInputError('Inconsistent approved_at within request')
            key = (demand.request_id, demand.line_order)
            if key in orders:
                raise MatchingInputError('Duplicate line_order within request')
            orders.add(key)
        return clean
    except (ValueError, TypeError, AttributeError, OverflowError) as exc:
        if isinstance(exc, MatchingInputError):
            raise
        raise MatchingInputError(str(exc)) from exc


@dataclass(frozen=True)
class MatchResult:
    compatible: bool
    reason: str
    attribute: str | None = None


def _no(reason, attribute=None):
    return MatchResult(False, reason, attribute)


def _matches(supply, demand, local_day, context):
    if supply.item_type_id != demand.item_type_id:
        return _no('TYPE_MISMATCH')
    if supply.item_type_id not in context.active_item_ids:
        return _no('INACTIVE_TYPE')
    item = BY_ID[supply.item_type_id]
    if demand.subtype is not None and supply.subtype != demand.subtype:
        return _no('SUBTYPE_MISMATCH')
    if demand.min_condition == 'GOOD' and supply.condition != 'GOOD':
        return _no('CONDITION_TOO_LOW')
    attrs = supply.attributes
    if item['category'] in FOOD and supply.condition != 'GOOD':
        return _no('UNSAFE', 'condition')
    if 'sealed' in item['required'] and attrs.get('sealed') != 'YES':
        return _no('UNSAFE', 'sealed')
    if 'complete_pair' in item['required'] and attrs.get('complete_pair') != 'YES':
        return _no('UNSAFE', 'complete_pair')
    for key in sorted(FUNCTIONAL):
        if attrs.get(key) == 'NO':
            return _no('UNSAFE', key)
    expiry = _expiry(supply.expiry_date)
    if expiry is not None:
        days_left = (expiry - local_day).days
        if days_left < 0:
            return _no('EXPIRED')
        if item['category'] in FOOD and days_left < context.min_expiry_days:
            return _no('EXPIRY_TOO_SOON')
    for key, required in sorted(demand.requirements.items()):
        value = attrs.get(key)
        if value is None:
            return _no('UNKNOWN_ATTRIBUTE', key)
        if key in MIN_NUMERIC:
            ok = Fraction(value) >= Fraction(required)
        elif key == 'water_resistance':
            ok = WATER[value] >= WATER[required]
        elif item['attributes'][key]['kind'] == 'text':
            ok = normalize_text(value) == normalize_text(required)
        else:
            ok = value == required
        if not ok:
            return _no('ATTRIBUTE_MISMATCH', key)
    return MatchResult(True, 'COMPATIBLE')


def match_pair(supply: Supply, demand: Demand, *, as_of: str, context: MatchingContext) -> MatchResult:
    """Explain one pair. Invalid inputs raise, never become a successful match."""
    snap = validated_snapshot(Snapshot(as_of=as_of, items=[supply], requests=[demand]), context)
    return _matches(snap.items[0], snap.requests[0], parse_timestamp(as_of).astimezone(VN).date(), context)


@dataclass(frozen=True)
class CandidateGraph:
    edges: tuple[tuple[int, int], ...]  # (lot_id, request_line_id)
    unmatched_line_ids: tuple[int, ...]
    rejected_same_type: tuple[tuple[int, int, MatchResult], ...]


def build_candidate_graph(snapshot: Snapshot, context: MatchingContext) -> CandidateGraph:
    """Index canonical types before pair checks; do not materialize cross-type edges."""
    clean = validated_snapshot(snapshot, context)
    local_day = parse_timestamp(clean.as_of).astimezone(VN).date()
    lots = defaultdict(list)
    for lot in sorted(clean.items, key=lambda x: x.lot_id):
        lots[lot.item_type_id].append(lot)
    edges, unmatched, rejected = [], [], []
    for demand in sorted(clean.requests, key=fifo_key):
        found = False
        for lot in lots[demand.item_type_id]:
            result = _matches(lot, demand, local_day, context)
            if result.compatible:
                edges.append((lot.lot_id, demand.request_line_id))
                found = True
            else:
                rejected.append((lot.lot_id, demand.request_line_id, result))
        if not found:
            unmatched.append(demand.request_line_id)
    return CandidateGraph(tuple(sorted(edges)), tuple(sorted(unmatched)), tuple(sorted(rejected)))


def _levenshtein(a, b):
    if len(a) < len(b):
        a, b = b, a
    row = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        new = [i]
        for j, y in enumerate(b, 1):
            new.append(min(row[j] + 1, new[-1] + 1, row[j - 1] + (x != y)))
        row = new
    return row[-1]


@dataclass(frozen=True)
class NameSuggestion:
    item_type_id: str | None
    candidates: tuple[tuple[str, float], ...]
    reason: str


def suggest_name(query: str, context: MatchingContext) -> NameSuggestion:
    """Intake suggestion only, not an allocation edge or auto-accepted type."""
    _check_context(context)
    if not isinstance(query, str) or len(query) > 4000:
        raise MatchingInputError('Expected name text of at most 4000 characters')
    q = normalize_text(query)
    if not q:
        return NameSuggestion(None, (), 'EMPTY_QUERY')
    if len(q) > 150:
        return NameSuggestion(None, (), 'CLARIFICATION_REQUIRED')
    scores = []
    for key in sorted(context.active_item_ids):
        item = BY_ID[key]
        best = Fraction(0)
        for raw in (item['name'], *item['aliases']):
            alias = normalize_text(raw)
            if q == alias:
                best = Fraction(1)
                break
            qs, ts = set(q.split()), set(alias.split())
            j = Fraction(len(qs & ts), len(qs | ts))
            l = 1 - Fraction(_levenshtein(q, alias), max(len(q), len(alias), 1))
            best = max(best, Fraction(3, 5)*l + Fraction(2, 5)*j)
        scores.append((key, best))
    scores.sort(key=lambda v: (-v[1], v[0]))
    candidates = tuple((k, float(v)) for k, v in scores[:5])
    if scores:
        key, score = scores[0]
        gap = score - (scores[1][1] if len(scores) > 1 else 0)
        if score == 1 and gap > 0:
            return NameSuggestion(key, candidates, 'EXACT_NAME_OR_ALIAS')
        if score >= Fraction(3, 4) and gap >= Fraction(1, 10):
            return NameSuggestion(key, candidates, 'SUGGEST_CONFIRMATION')
    return NameSuggestion(None, candidates, 'CLARIFICATION_REQUIRED')
