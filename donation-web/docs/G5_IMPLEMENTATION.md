# F6U G5 – Compatibility, Matching & Allocation Engine

**Release candidate G5 RC1** | 25/11/2026 | base `0c62157` (V3 Foundation, as shown in user's Git log) | target branch `feature/v3-g5-allocation`.

This is working G5 code for the candidate ADR `g5-spec-1.0-rc1`, not approval of the ADR, not a production rollout, and not final integration with all six modules. Read `G5_ADR_DRAFT.md`, Handbook G5 and Unified Supplement before reviewing. The original V3 schema, Pydantic contract, ports, database initializer, catalog, main and all G1/G2/G3/G4/G6 files remain unchanged. The only changed pre-existing files are `app/v3/snapshot.py`, `app/v3/routers/allocation.py`, `requirements.txt`, `tests_v3/test_foundation.py` (the obsolete 501 assertion now expects intentional draft-policy 409). No real DB or secret in this delivery.

## 1. Scope and ownership

| Work package | RC1 implementation | Remaining acceptance |
|---|---|---|
| G5-01 | ADR candidate with mathematical examples and interfaces | Sign-off by G2/G3/G4/G6 as applicable; group confirms schedule, expiry and token policy. |
| G5-02 | `compatibility.py`: strict catalog validation, reason codes, hard gates, NFC/alias similarity, candidate graph | G2 aligns catalog and operators; G6 independent matching must agree. |
| G5-03 | `allocation_engine.py`: deterministic FIFO greedy A | Verify with G6 independent replay. |
| G5-04 | Same file: scarcity-aware fair greedy B and global MILP C (E/F/J, G, alpha, exact lexicographic integer tie stages) | G6 policy replay/independent verification and benchmark on Mac. |
| G5-05 | `snapshot.py`, `allocation_service.py`, `allocation_reporting.py`, `routers/allocation.py`: snapshot/context, proposals, metadata, list/detail/compare, lease, idempotency, stale checks, per-type and per-line report | G3/G4 source view/contract integration, G6 final approval revalidation and one winner per batch. |
| G5-06 | `scheduler.py`: optional standalone worker, durable SQLite lease/slot receipt, same manual orchestration, draft gate, no catch-up | Group approval of scheduler config and operational deployment; G6 approval checks. |
| G5-07 | `benchmark.py`, `static/v3/allocation/`, `g5_demo.py`, test suite and evidence | G1 binds final shared frontend/auth, browser acceptance, repeat benchmarks and all-group E2E. |

No fixed bundles; one request may receive many individual types and lots. G5 does not edit actual stock, request, token, commitment or handover quantities. Approval and its transaction belong to G6, hard quota and request intake to G4. G2 owns canonical catalog/AI; G5 does not use LLM to solve allocation.

## 2. Algorithm and metric contract

A follows FIFO (UTC instant, request_id, line_order, request_line_id), lots ascending ID. B chooses least-filled feasible request, then scarcity (# distinct residual compatible lots), then FIFO; chooses least-filled feasible line, then scarcity/line order; selects lot with fewest other feasible lines then ID, assigns one standard unit. Safe batching only with one active line. C solves sparse MILP on compatible lot-line edges (not unit-by-unit variables), binary completion variables and piecewise linear concave utilities. For C: maximize J=alpha E+(1-alpha)F; then G, lexicographic FIFO fill, lexicographic pair quantity. E/F average line-level and request-level terms, G mean line fill, see ADR for exact equations. Default comparison alpha=.5 (not automatic scheduled config). A/B reject alpha; C requires finite [0,1]. All demand lines including impossible ones stay in denominator. Empty denominator returns zero. Fairness is across requests and lines, not people. C is optimal **according to solver status and numeric tolerance** for this model, not an exact mathematical proof for all large cases, and not necessarily better on both E and F separately. B/A are heuristics.

Engine `solve(snapshot, RunIn, MatchingContext, time_limit=30.) -> EngineResult` with `proposal: Proposal` and `metadata: dict`; `AllocationEngine(context).propose(snapshot, config)` matches V3 port. `seed_context(min_expiry_days=...)` is intended for fixture/offline tests. `evaluate` recomputes quantities and E/F/G/J independently of solver utility variables; it is not a substitute for G6 independent verifier. `suggest_name` returns suggestions for G2 intake, never creates cross-canonical edges or bypasses hard requirements. Unknown optional supply attribute never satisfies a specified requirement. Food expiry evaluated on VN local date. Known nonfunctional fields fail closed. G2 must confirm hygiene, allergy and functional safety rules before activation (matching allergen text does not certify allergy safety).

C budget includes all stages; configured 30 seconds default. Timeout, invalid rounded solution, numerical objective discrepancy, missing/unsupported context or solver failure must not persist a purported optimal proposal. No fallback A/B masquerading as C. Tie-break may increase runtime with many lots/lines; keep recorded stage trace, gap and bound. In metadata `solver_version` is SciPy package version (HiGHS via SciPy; not an independently retrieved native HiGHS build number). G6 must not accept solver metadata alone as proof.

## 3. Run API (Admin-only, existing contracts preserved)

| Endpoint | Behaviour |
|---|---|
| GET `/api/v3/allocation/snapshot` | Current approved supply/remaining demand in one DB read transaction. |
| POST `/api/v3/allocation/runs` | `{"algorithm":"A"}`, `{"algorithm":"B"}`, `{"algorithm":"C","alpha":0.5}`; create or reuse an idempotent PROPOSED run; returns existing `RunOut`. Does not approve. |
| GET `/api/v3/allocation/runs?limit=100&offset=0` | RunOut history; cap page size 200. |
| GET `/api/v3/allocation/runs/{id}` | Existing RunOut. |
| GET `/api/v3/allocation/runs/{id}/context` | **New extension**; config, snapshot, trigger, structured report when current catalog version matches. |
| GET `/api/v3/allocation/compare?alpha=0.5` | **New extension**; A/B/C on one snapshot, per-type/line/lot analysis, unmatched IDs and same-type mismatch reasons; no rows persisted, never approvable. C failure reported explicitly without fabricated result. |

HTTP 401 unauthenticated, 403 non-Admin, 409 policy inactive/lease conflict/stale or changed config, 422 invalid algorithm config/matching data, 404 missing run, 503 engine failure/time budget. Unexpected DB/coding errors are not reported as success. Existing RunOut response fields unchanged. New endpoints and settings are proposals for shared review; no migration or schema edits introduced. G1/G6 should review the new read endpoints before merge.

`allocation_runs.snapshot_json`: immutable captured Snapshot. `allocation_lines`: only positive quantity unique pair. `config_json`: `algorithm`, `alpha`, `policy_version`, `matching_version`, `objective_version`, `catalog_hash`, `catalog_context` (seed definition snapshot, no PII), `active_item_ids`, `min_expiry_days`, `batch_id`, `trigger_key`, `state_hash`, `snapshot_hash`, `config_hash`, `attribute_operators`, `matching_rules`, `tie_policy`, solver status/version/time/gap/stage trace/tolerances when applicable. `config_hash` SHA-256 of canonical JSON excluding itself, `snapshot_hash` SHA-256 canonical Snapshot. Canonical JSON uses sorted keys, no NaN, UTF-8, separators comma/colon. `metrics_json`: numeric E/F/G/J where applicable plus line/request fill/full/coverage/unmatched metrics from ADR. Avoid mixing units in a raw summed score. Reports show types and units separately.

## 4. Durable coordination without schema migration (candidate shared decision)

G5 uses existing `settings` and `allocation_runs.config_json` in SQLite transactions. No new table/index; G6 must review this design. `g5_run_lease` is a DB-backed owner + expiry (120s) under BEGIN IMMEDIATE. Compute outside write lock, recheck lease, current actor/policy and snapshot state in final write transaction; persist run and lines atomically. Lost lease or changed state => reject and rerun; errors release owned lease. Same state (supply/demand, local day, catalog/matching context) has same `batch_id`; reuse original snapshot including as_of across alternatives. Same algorithm + alpha in same batch returns previous run (even if terminal; choose new state or approved retry policy, do not create duplicate silently). Scheduled local slot receipt is stored in settings (`g5_receipt:schedule:YYYY-MM-DD:HH:MM`) so restart/repeated ticks/manual matching alternative do not duplicate a run. Scheduled receipts are written in the same transaction as a new proposal or reuse. No catch-up outside slot minute. Lease expiration allows recovery, but a stale worker cannot write after loss of ownership. Direct external SQL writers bypass service rules; G6 must enforce batch approval under its own write lock. Existing DB schema alone does not guarantee batch uniqueness, immutable proposed rows or token policy. Do not enable production until G6 can independently verify and all owners have agreed.

**Settings:** shared `policy_status` must be `ACTIVE`, `min_expiry_days` explicit nonnegative integer; `g5_policy_version` must exactly equal `g5-spec-1.0-rc1` only after acceptance (not set by patch). `schedule_local` from shared settings (18:00 is proposal); `scheduled_algorithm` A/B/C, default null; `g5_scheduled_alpha` explicit for C. A/B do not use alpha. Catalog must match reviewed code/DB definitions; active flags captured. If G2 changes catalog, fail closed until code/catalog/DB migration are agreed. No auto scheduler in `main.py`; run separate trusted process with `python -m app.v3.scheduler --watch` **only after approved config and integration**. `--once` checks current VN minute. Production settings ownership, expiry and token decisions require group confirmation, not arbitrary manual SQL. Demo script activates policy only in an exclusively created isolated synthetic DB; never run against existing inventory.

## 5. Handoff to G6 / G2 / G1

G6: independently validate policy version, alpha/null, matching context/version, snapshot/config hashes, complete integer feasibility, E/F/G/J, expected A/B replay and C solver status/bound/gap/tie metadata. C independent exact enumerator on tiny fixtures; solver status not proof by itself. Revalidate current live balances/catalog/expiry/approved request revisions and relevant quota policy under write lock; approve at most one per batch; reject BENCHMARK/stale/tampered data; no silent truncation. `attribute_operators` carries legacy gte keys for integer minima; `matching_rules` documents `max_laptop_inches` numeric ordered, water resistance ordered, and normalized text equality. G6 round-2 old verifier still needs those independent operators and objective-specific checks. Never accept a proposal merely because G5 stored it. Keep G6 service and tests in its branch, not this patch.

G2: align canonical item IDs, definition JSON, aliases, active flags, operator/safety semantics, suggestion thresholds. G3/G4: views must return only approved usable supply / approved remaining demand, with valid quantity, timestamp, revision/policy. G4 keeps token ledger; G5 must not recalculate token quota. G1: integrate `static/v3/allocation/` components and shared auth/client; prototype intentionally separate under `/static/v3/allocation/index.html`, token memory only, no inline HTML of API text, red-white theme, larger text. It uses real API, not hardcoded results. G6 owns approve/reject UI actions. No final navigation change in G1's files. Reports label proposals as not yet approved.

## 6. Run locally (Python 3.12.16 / uv-managed on user's Mac)

From repository root, apply patch with provided helper (see package README), then:

```sh
cd donation-web
source .venv/bin/activate
python --version
python -m pip install -r requirements.txt
python -m pip check
python -m pytest -q tests tests_v3
```

For offline benchmark (no DB or Groq; synthetic only):

```sh
python -m app.v3.benchmark --quick --output /tmp/f6u_g5_quick.json
python -m app.v3.benchmark --output /tmp/f6u_g5_full.json
# More rigorous runs: --sweep --repeats 3; can take substantial time.
```

For actual UI using an isolated demo DB, in Terminal at donation-web:

```sh
DEMO_DIR=$(mktemp -d)
DEMO_DB="$DEMO_DIR/g5_demo.db"
python -m app.v3.g5_demo --db "$DEMO_DB"
F6U_V3_DB_PATH="$DEMO_DB" python -m uvicorn main:app --port 8001
```

Choose password at prompt (input invisible); username `demo_admin`. Open `http://127.0.0.1:8001/static/v3/allocation/index.html`. Choose compare with alpha 0.2 and 0.5. Expected A gives 4/0; B 2/2; C 2/2 at .2, 4/0 at .5. Run buttons create PROPOSED only, stock not deducted. Demo has synthetic review/AI/token fixture records; not evidence of real AI or full Donor/Recipient intake. Stop server Ctrl+C. Don't commit demo DB or use it as approved real data. The default DB remains unchanged and policy should remain DRAFT until owners approve. If 8001 busy choose 8002. No Groq key needed.

## 7. Testing and evidence

- Baseline 232 tests; RC1 adds 64 tests (includes parametric cases). `pytest` full suite on Linux/Python 3.13.5 + SciPy 1.17.0: **296 passed** before final packaging. Tests: matching/safety/expiry/NFC/alias/invalid inputs, FIFO/ties, exact small C oracle 12 seeds × 5 alpha values (60 comparisons), B independent residual recompute 12 seeds, multi-line/no combo, 5000 units/2 edges, no edge, timeout, metrics integrity, API/auth, persistence/idempotency, no reservation, stale/cross-trigger race, demo isolation. Test assertions intentionally replace 501 with 409 DRAFT in foundation test.
- Benchmark evidence JSON in `docs/g5_evidence/`: 5-second stress budget (two C timeouts recorded), 30-second 5000-unit and 100-lot profiles. See JSON actual seed/edges/metrics/time; earlier benchmark measured engine before reporting-only refinements. One sample per profile, not robust p95/SLA. No claim about all large inputs; Mac needs benchmark. Exact alpha tie-break can be expensive. C fails cleanly when budget exceeded. Use repeats for report.
- Separate throwaway overlay of G5 with Luân's latest ZIP, at intermediate G5 revision: 309 tests passed (260 base/G6 + 49 G5), plus three external happy-path G5 API → G6 decision tests passed (A/B/C). This was not a real Git merge or proof of G6 policy-complete verification. Final overlay results documented separately if rerun. G1–G4 not available for integration; UI JS syntax checked, actual browser not yet tested. No production policy activation or remote verification. No live AI call. No end-to-end completion claim.

## 8. Merge gate

1. Check patch manifest on `feature/v3-g5-allocation`, run all tests on Mac, compare actual UI on demo DB. 2. Review ADR with G2/G3/G4/G6 and G1, lock policy/config/metadata and schedule. 3. Coordinate shared requirements/settings/API extensions; do not overwrite DB/schema or other groups. 4. Run independent G6 adverse tests (empty/partial wrong A, wrong B order, tampered C alpha/E/F/G, wrong context, stale snapshot, two alternatives approve, expired stock, quota), complete G3/G4/G1 integration and benchmark. 5. Commit only intended files; no DB/env/key. PR to `integration/v3` with evidence, no direct merge into main. Definition of done is actual verified requirements, not test count alone.

**Final overlay update:** the final G5 code with the latest provided Luân ZIP plus three external API smoke cases passed **327 tests** (232 baseline, 28 G6, 64 G5, 3 smoke) in 19.85s on Linux. Log and external smoke example in evidence; the smoke source is stored as `.py.txt` intentionally so it is not collected in the standalone G5 branch. Standalone final 296 tests in 10.53s. JS syntax checked with `node --check`, no browser run. Container uses preinstalled dependencies; `pip check` also reports an unrelated global moviepy/Pillow conflict outside F6U; check the isolated Mac environment. Do not equate 327 tests with completed G6 or integrated G1–G4.
