"""G3-03 concurrent count writes on a real file database (two connections, two threads).

Each writer mirrors get_phase2_db(write=True): BEGIN IMMEDIATE, service call, COMMIT or ROLLBACK.
"""
from __future__ import annotations

import sqlite3
import threading
from pathlib import Path

from _g3_seed import ADMIN, FORM, LINE_A, make_file_db
from app.v3.phase2.contracts import IntakeCountIn
from app.v3.phase2.errors import Phase2Error
from app.v3.phase2.g3_intake_count import record_count

NOW = "2026-12-03T06:00:00.000000Z"


def _write(path: Path, event_key: str, counted: int, barrier: threading.Barrier, results: list, idx: int) -> None:
    conn = sqlite3.connect(path, timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        barrier.wait()
        conn.execute("BEGIN IMMEDIATE")
        out = record_count(
            conn,
            actor_id=ADMIN,
            form_id=FORM,
            line_id=LINE_A,
            payload=IntakeCountIn(
                event_key=event_key,
                revision=1,
                counted_quantity=counted,
                received_at="2026-12-02T05:00:00Z",
                note="",
            ),
            now_utc=NOW,
        )
        conn.commit()
        results[idx] = ("ok", out.id)
    except Phase2Error as exc:
        conn.rollback()
        results[idx] = ("error", exc.code)
    except Exception as exc:  # pragma: no cover - surfaced by the assertion below
        conn.rollback()
        results[idx] = ("crash", repr(exc))
    finally:
        conn.close()


def _run_two(path: Path, first: tuple[str, int], second: tuple[str, int]) -> list:
    barrier = threading.Barrier(2)
    results: list = [None, None]
    threads = [
        threading.Thread(target=_write, args=(path, first[0], first[1], barrier, results, 0)),
        threading.Thread(target=_write, args=(path, second[0], second[1], barrier, results, 1)),
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=60)
    return results


def _rows(path: Path) -> int:
    conn = sqlite3.connect(path)
    try:
        return int(conn.execute("SELECT count(*) FROM p2_intake_counts").fetchone()[0])
    finally:
        conn.close()


def test_two_different_counts_for_same_line_one_wins(tmp_path):
    path = tmp_path / "race.db"
    make_file_db(path)
    results = _run_two(path, ("count-100-1-a", 8), ("count-100-1-b", 7))
    kinds = sorted(r[0] for r in results)
    assert kinds == ["error", "ok"], results
    loser = next(r for r in results if r[0] == "error")
    assert loser[1] == "COUNT_ALREADY_RECORDED"
    assert _rows(path) == 1


def test_same_event_key_same_payload_both_get_one_original_row(tmp_path):
    path = tmp_path / "replay_race.db"
    make_file_db(path)
    results = _run_two(path, ("count-100-1-same", 8), ("count-100-1-same", 8))
    assert all(r[0] == "ok" for r in results), results
    assert results[0][1] == results[1][1]
    assert _rows(path) == 1


def test_same_event_key_different_payload_is_a_conflict_not_a_second_row(tmp_path):
    path = tmp_path / "conflict_race.db"
    make_file_db(path)
    results = _run_two(path, ("count-100-1-x", 8), ("count-100-1-x", 6))
    kinds = sorted(r[0] for r in results)
    assert kinds == ["error", "ok"], results
    loser = next(r for r in results if r[0] == "error")
    assert loser[1] == "EVENT_KEY_CONFLICT"
    assert _rows(path) == 1
