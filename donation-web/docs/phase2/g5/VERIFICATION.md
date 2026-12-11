# G5 RC0 verification — 02/12/2026

**Update 03/12/2026:** Results below are the original RC0 baseline. See `PRODUCER_HARDENING_2026-12-03.md` for the newer 20 tests, full regression, combined checks and benchmark. The earlier statement about no producer/scheduler wiring is superseded; actual activation remains pending.

Measured here in Linux, Python 3.13.5, SciPy 1.17.0 (not macOS/Python 3.12; verify on teammate's environment). No production database, secrets, images, live Groq or scheduler. Synthetic fixtures only.

- Original Phase 1 + foundation baseline: 817 passed, 3 warnings in 189.97 s.
- G5 new tests alone: 78 passed in 4.35 s (before final metadata helper refactor); all Phase 2 tests after refactor: 102 passed in 8.03 s.
- Final combined run of `python -m pytest tests tests_v3 tests_phase2 -q`: 895 passed, 3 warnings in 183.50 s. Distinct tests: 793 + 24 + 78. The 3 warnings are from the existing oversized image refusal tests; no skips/failures. See FULL_REGRESSION_LOG.txt.
- Benchmark: `python -m app.v3.phase2.g5_benchmark --output /tmp/g5-benchmark.json --repeats 3 --budget 10`: 60/60 verified. S01: 51 runs (A/B and 15 alpha values, 3 each); three synthetic scales: 9 additional runs. Each run uses real solve result + strict verifier, and separately compares the graph. S01 allocation counts A=9/B=10/C(.5)=10; 7 eligible pairs. Times are measured in this environment and not latency promises. Solver budget 10s in this experiment; existing default 30s unchanged. Larger C verification may validate metadata/feasibility without exact oracle; see verification_level. Not a full integrated or load test.
- Source preservation: original 213 foundation entries (including all 179 original Phase 1 files) byte-identical, no modifications/deletions. Additions confined to G5 module, benchmark, tests, docs; no shared schema or API changes. Test logs and benchmark results are synthetic evidence only.

The module is deliberately staged: RC0 policy remains unapproved, V4 initializer and production route/approval/scheduler wiring not changed. Tests verify active-mode guard on isolated test fixture only. G5/leader/G6 need shared sign-off, legacy/proposal-cutover rules, wiring and end-to-end tests. No claim of 100% live acceptance.
