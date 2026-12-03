from functools import lru_cache
import json
from pathlib import Path
import re
import unicodedata

_OVERLAY_PATH = Path(__file__).resolve().with_name("catalog_overlay.json")
_WORD_BOUNDARY_TEMPLATE = r"(?<!\w){phrase}(?!\w)"


def normalize_nfc(text: str) -> str:
    if not isinstance(text, str):
        return ""
    cleaned = re.sub(r"\s+", " ", unicodedata.normalize("NFC", text).strip().lower())
    return cleaned


def strip_diacritics(text: str) -> str:
    decomposed = unicodedata.normalize("NFD", normalize_nfc(text))
    without_marks = "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn")
    return without_marks.replace("đ", "d")


def is_accented_input(text: str) -> bool:
    norm = normalize_nfc(text)
    return norm != strip_diacritics(norm)


@lru_cache(maxsize=1)
def load_overlay(path: Path = _OVERLAY_PATH) -> dict:
    with path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def _find_spans(haystack: str, phrase: str) -> list[tuple[int, int]]:
    if not phrase:
        return []
    pattern = re.compile(_WORD_BOUNDARY_TEMPLATE.format(phrase=re.escape(phrase)))
    return [(match.start(), match.end()) for match in pattern.finditer(haystack)]


def _overlaps(start: int, end: int, occupied: list[tuple[int, int]]) -> bool:
    return any(start < occ_end and occ_start < end for occ_start, occ_end in occupied)


def resolve_text(text: str, *, mode: str = "resolve", catalog_items: list[dict] | None = None) -> dict:
    """Unified resolver for lookup, suggest_catalog, resolve_canonical, intake_text, and AI prep."""
    overlay = load_overlay()
    norm_accented = normalize_nfc(text)
    norm_plain = strip_diacritics(norm_accented)
    has_diacritics = is_accented_input(norm_accented)

    if not norm_accented:
        return {
            "query": text,
            "normalized": "",
            "has_diacritics": False,
            "matched": [],
            "suggestions": [],
            "clarify": [],
            "out_of_catalog": [],
            "blocked": [],
        }

    allowed_ids = {item["id"] for item in catalog_items} if catalog_items is not None else None

    blocked: list[dict] = []
    blocked_spans: list[tuple[int, int]] = []
    for guard in sorted(overlay.get("false_positive_guards", []), key=len, reverse=True):
        guard_norm = normalize_nfc(guard)
        for start, end in _find_spans(norm_accented, guard_norm):
            if not _overlaps(start, end, blocked_spans):
                blocked_spans.append((start, end))
                blocked.append({"phrase": guard_norm, "span": [start, end], "reason": "FALSE_POSITIVE_GUARD"})

    out_of_catalog: list[dict] = []
    ooc_spans: list[tuple[int, int]] = []
    for term in sorted(overlay.get("out_of_catalog_terms", []), key=len, reverse=True):
        term_norm = normalize_nfc(term)
        for start, end in _find_spans(norm_accented, term_norm):
            if not _overlaps(start, end, blocked_spans + ooc_spans):
                ooc_spans.append((start, end))
                out_of_catalog.append({"term": term_norm, "span": [start, end], "status": "UNSUPPORTED_OUT_OF_CATALOG"})

    clarify: list[dict] = []
    clarify_spans: list[tuple[int, int]] = []
    for term, candidates in sorted(overlay.get("clarify_terms", {}).items(), key=lambda kv: len(kv[0]), reverse=True):
        term_norm = normalize_nfc(term)
        target_haystack = norm_accented if is_accented_input(term_norm) else norm_plain
        for start, end in _find_spans(target_haystack, term_norm):
            if not _overlaps(start, end, blocked_spans + ooc_spans + clarify_spans):
                clarify_spans.append((start, end))
                filtered_cands = [c for c in candidates if allowed_ids is None or c in allowed_ids]
                clarify.append({"term": term_norm, "span": [start, end], "candidates": filtered_cands})

    accented_entries: list[tuple[str, str]] = []
    plain_entries: list[tuple[str, str]] = []
    for item_id, buckets in overlay.get("aliases", {}).items():
        if allowed_ids is not None and item_id not in allowed_ids:
            continue
        for alias in buckets.get("accented", []):
            a_norm = normalize_nfc(alias)
            if a_norm:
                accented_entries.append((a_norm, item_id))
        for alias in buckets.get("unaccented", []):
            p_norm = strip_diacritics(alias)
            if p_norm:
                plain_entries.append((p_norm, item_id))

    accented_entries.sort(key=lambda pair: (-len(pair[0]), pair[1], pair[0]))
    plain_entries.sort(key=lambda pair: (-len(pair[0]), pair[1], pair[0]))

    occupied_spans = list(blocked_spans + ooc_spans + clarify_spans)
    matched: list[dict] = []
    suggestions: list[dict] = []

    if has_diacritics:
        for phrase, item_id in accented_entries:
            for start, end in _find_spans(norm_accented, phrase):
                if not _overlaps(start, end, occupied_spans):
                    occupied_spans.append((start, end))
                    matched.append({
                        "item_type_id": item_id,
                        "phrase": phrase,
                        "span": [start, end],
                        "match_type": "EXACT_ACCENTED_BOUNDARY",
                    })
        for phrase, item_id in plain_entries:
            for start, end in _find_spans(norm_plain, phrase):
                if not _overlaps(start, end, occupied_spans):
                    suggestions.append({
                        "item_type_id": item_id,
                        "phrase": phrase,
                        "span": [start, end],
                        "match_type": "SUGGEST_UNACCENTED",
                    })
    else:
        for phrase, item_id in plain_entries:
            for start, end in _find_spans(norm_plain, phrase):
                if not _overlaps(start, end, occupied_spans):
                    suggestions.append({
                        "item_type_id": item_id,
                        "phrase": phrase,
                        "span": [start, end],
                        "match_type": "SUGGEST_UNACCENTED",
                    })

    matched.sort(key=lambda item: item["span"][0])
    suggestions.sort(key=lambda item: item["span"][0])

    return {
        "query": text,
        "mode": mode,
        "normalized": norm_accented,
        "has_diacritics": has_diacritics,
        "matched": matched,
        "suggestions": suggestions,
        "clarify": clarify,
        "out_of_catalog": out_of_catalog,
        "blocked": blocked,
    }