# Test evidence — Phase 1 integrated test candidate (30/11/2026)

## Baseline and scope

Input: `project-SMART-VIRTUAL-ASSISTANT-integration-v3 (4).zip`, ZIP comment `a3d74dcbcd20701ee045843035a7c75f9ade080e`, SHA-256 `ad32084ed1dd755ed1dfbb7df52522612cd53ce69e8c858ee74785edb7e8f4ec`. The baseline post-merge run recorded 769 pass. This correction preserves Phase 1 business rules and existing tests; no Phase 2 functionality or production policy activation. The ZIP comment is baseline metadata, not independent verification of the current GitHub HEAD. The correction is an offline patch; GitHub merge and Mac verification remain team actions.

## FIX-G5-C-01 and G1 timeout consistency

Reproduction: `fixtures/v3_c_multitype_regression.json` is the original synthetic API-derived snapshot, fixed as_of, 5 lots, 6 request lines, 7 compatible edges. Previously C returned `C_SOLVER_STATUS_2 at G` for alpha=.45,.5,.55,.6,.7,.75,.8; the other 8/15 alpha values succeeded. The earlier exact finite oracle established feasible optimal allocations; this was not an infeasible original problem. Turning presolve off in an independent diagnostic recovered all 7 cases. This is evidence of an interaction with presolve and floating-point lexicographic objective locks, not proof of a general HiGHS defect.

Correction: start C with presolve enabled. If a stage after a successful solve reports status 2, retry the **identical** model once without presolve, with remaining time from the same overall deadline; keep presolve disabled for subsequent stages of that invocation. Do not retry primary infeasibility, timeout/other status, or a failed recovery. Record `presolve_recovery_stages` in metadata; successful stage trace and independent verifier checks remain unchanged. No changes to A, B, objective E/F/G/J, hard compatibility, tie order, lock tolerances, schema, token ledger, or verifier. If the solver still fails, the request remains fail-closed (503 and no run/commitment mutation). The SPA compare timeout is now 70 s (B and C each have a 30 s budget, plus overhead); Run now remains 35 s, ordinary calls 20 s. The client timeout is not a guarantee of a response time.

## Independent checks and regression

Environment: Linux, Python 3.13.5, SciPy 1.17.0, FastAPI 0.128.2, Pydantic 2.13.5, pytest 9.0.2, httpx 0.28.1, Node 22.16.0. No live Groq. All database/imagery test fixtures synthetic. Tests ran with the final code; docs were updated separately.

| Check | Measured result |
|---|---|
| Existing baseline | 769 passed (prior post-merge review) |
| New C regression and API cases | 23 passed in 4.43s |
| First full suite, solver fix only | 792 passed, 3 warnings, 134.06s |
| New executable Node timeout test | 1 passed |
| Final full suite including both fixes | **793 passed, 3 warnings, 134.54s** |
| JS syntax | 22/22 files |
| Original multi-type snapshot | 15/15 C OPTIMAL; all J, G, exact pairs match independent enumeration; 7 recoveries at G |
| Additional tiny seeded fixtures | 60/60 C OPTIMAL; exact oracle agrees, 2 profiles x 6 seeds x 5 alpha values |
| Scale smoke | 25/25 completed: A/B 10 heuristic, C 15 OPTIMAL; 12–500 units, 5–20 lots, 6–30 demand lines, sparse/dense, 5s per run |
| New API flows (B and C separately) | real routes, SQLite, 5 lots and 6 lines; compare no writes, forced solver failure 503 no writes and lease cleared, then successful retry; independent approval, ready/receive/idempotency, owner checks, tokens and reconciliation/FK/integrity pass |
| Isolated startup script | synthetic CLI admin, Uvicorn health 200, login 200, root/module HTTP 200, alias lookup, active test profile; default DB byte-identical before/after |
| Browser | Direct Chromium navigation blocked by environment (`ERR_BLOCKED_BY_ADMINISTRATOR`); not accepted browser E2E |

The three warnings are expected Pillow warnings from tests deliberately attempting images over the pixel limit. Small-oracle experiments test the chosen finite fixtures, not a global optimality proof for all inputs. Scale smoke is not a production load benchmark. A/B heuristics are not globally optimal claims. Timing is measured in this environment, not promised on Mac. See raw logs, JSON and diagnostic scripts in the external handoff pack. The 793 tests do not include these separately counted stress calls; do not add the counts together as pytest results.

Run locally from donation-web:
```bash
GROQ_API_KEY='' AI_VISION_MODEL='' .venv/bin/python -m pytest -q
.venv/bin/python -m pytest -q tests_v3/test_g5_c_presolve_recovery.py tests_v3/test_g1_allocation_timeout.py
```

## Release gates still open

Review PR and verify exact merged commit, repeat test suite on Mac Python 3.12 with Node, run all three roles in browser on a new DB, test live Groq text/vision and failure handling with verified local model/key, approve actual policy, run scheduler worker, and record final evidence. No claim of physical stock verification; approved online supply only. Phase 2 is a separate decision/implementation. Tests passing is not acceptance. See `START_HERE_V3.md` for T01–T12.
