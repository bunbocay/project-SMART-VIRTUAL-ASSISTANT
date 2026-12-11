# Phase 2 — integrated demo candidate, 2026-12-04

## Scope and authority
This candidate integrates G1–G6 on the supplied latest Foundation (already contains G5 and final G6). It uses a new disposable SQLite V4 database and an explicit server-side TEST_ONLY config. The source code is a candidate for the final Phase 2 branch, **not** a certification of production migration, real delivery, live Groq or a complete browser acceptance. The coordinator authorized selecting practical defaults for the demo; these are team-delegated decisions, not lecturer quotations or verified external provider quotas. All original specifications remain in this folder.

## Run on macOS (recommended Python 3.12, Node 22)
From repository root (contains `donation-web/`):

```bash
cd donation-web
uv python install 3.12
uv venv --python 3.12 --managed-python .venv
source .venv/bin/activate
uv pip install -r requirements.txt 'fastapi==0.128.2' 'pydantic==2.13.5'
python --version
node --version
```

Expect Python 3.12.x. Node is used for UI behavioral tests. Our Linux test runner uses Python 3.13.5 and Node 22.16.0; the user's Mac still needs a local run. Do not add `.venv`, DBs, uploads or secrets to Git.

### Tests first (without any Phase 2 runtime environment)
```bash
unset F6U_PHASE2_CONFIG F6U_PHASE2_TEST_ONLY F6U_PHASE2_AI_HMAC_KEY
unset GROQ_API_KEY
TEST_ROOT=$(mktemp -d)
export F6U_V3_DB_PATH="$TEST_ROOT/test-v3.db"
export F6U_V3_UPLOAD_DIR="$TEST_ROOT/uploads"
python -m pytest tests tests_v3 tests_phase2 -q
node --test tests_v3/js/*.test.js
python -m app.v3.phase2.g5_benchmark --output "$TEST_ROOT/benchmark.json" --repeats 3 --budget 10
```
Expected on compatible dependencies for the reconciliation-fix candidate: 1064 Python tests collected (793 Phase 1 + 271 Phase 2); JS 6 tests, benchmark 60/60. The two additional tests cover V3 HTTP compatibility and the V4 schema/policy guard. The expanded runtime test also asserts a clean V4 reconciliation, detects corrupt evidence and AI/business ledger coupling, and verifies read-only behavior. Do not skip failures, use `--tb=short` for review. Some existing image stress tests emit Pillow warnings. Report warnings separately from failures. Tests use temporary data and AI mocks, not a live key.

### Start integrated Phase 2 website
Create a **new** directory, outside the repository. This command refuses to overwrite an existing directory; it creates a separate fresh V3 seed then uses the already-existing migration to make V4, and activates the approved *demo profile* only there.
```bash
unset F6U_PHASE2_CONFIG F6U_PHASE2_TEST_ONLY F6U_PHASE2_AI_HMAC_KEY
DEMO_ROOT=$(mktemp -d)/demo
python -m scripts.phase2_create_demo --directory "$DEMO_ROOT"
export F6U_V3_DB_PATH="$DEMO_ROOT/demo-v4.db"
export F6U_V3_UPLOAD_DIR="$DEMO_ROOT/uploads"
export F6U_PHASE2_CONFIG="$DEMO_ROOT/phase2.json"
export F6U_PHASE2_TEST_ONLY=1
python -m app.v3.auth
python -m uvicorn phase2_main:app --host 127.0.0.1 --port 8000
```
Enter an admin username, display name and password (>=10 chars) when prompted. No default password. Open http://127.0.0.1:8000/ and register individual Donor and Recipient. In another terminal `curl http://127.0.0.1:8000/api/v3/health` must report schema_version 4 and stage phase2-candidate. `main:app` remains Phase 1, not the Phase 2 entrypoint. Avoid re-running the create command on an existing directory. Keep the printed directory path if resuming; export the same four environment variables next time. A local 64-hex HMAC secret is generated under the demo directory (`ai-hmac.key`, permission 0600); **never commit/share it**.

### Scheduled allocation
Default demo: B, 18:00 Asia/Ho_Chi_Minh. Manual allocation in Admin is always available according to policy; creates proposal only. For actual scheduled run, use a separate terminal with the same `.venv` and four exported runtime variables:
```bash
python -m app.v3.scheduler --watch
```
`--once` checks the current minute only; does not force a future schedule. Stop the worker with Ctrl+C. Scheduler is not automatically started by the server; no duplicate schedule task on reload. Test simulation and benchmark are not evidence that a live 18:00 run was observed.

## AI: local/manual workflow works without a Groq key
The demo defaults external AI disabled (`limit=null`, meaning not configured, not unlimited). Offline drafts do not consume a provider slot. Donor/recipient submissions without a usable provider go to manual Admin review; no fabricated PASS. Points and AI usage are separate. To use Groq text/vision, stop the server and scheduler, verify accessible model IDs and provider account limits in your console, then set the following in the local `phase2.json` under `ai` (replace placeholder strings with actual values). **No real key or real quota is supplied by this candidate**. Recommended demo policy is 5 draft operations/user/VN day, 0.5 maximum fraction of daily model tokens for draft operations (remaining capacity prioritized for assessment), 2 bounded attempts. Each model must have a verified daily token budget, minute request/token budgets and a conservative reserve per attempt incl. prompt/image/output. Reserve must be larger than output and not exceed both model budgets. These local caps may be lower than provider limits. A reservation is an estimate, not a provider-guaranteed cap; unknown usage stays charged conservatively.

```json
{
  "enabled": true,
  "draft_calls_per_user_per_local_day": 5,
  "draft_reserve_fraction": 0.5,
  "max_attempts_per_operation": 2,
  "provider_limits_by_model": {
    "REPLACE_WITH_VERIFIED_TEXT_MODEL_ID": {
      "daily_tokens": "REPLACE_WITH_INTEGER",
      "minute_tokens": "REPLACE_WITH_INTEGER",
      "minute_requests": "REPLACE_WITH_INTEGER",
      "reserve_tokens_per_attempt": "REPLACE_WITH_INTEGER",
      "max_output_tokens": "REPLACE_WITH_INTEGER"
    }
  }
}
```
Add a second entry if using a different verified vision model. Replace all quoted placeholder values with positive integer numbers. Do not enable AI without real limits. `AI_MODEL` and `AI_VISION_MODEL` must refer to configured IDs. In zsh, set the key without echoing it:
```zsh
read -s 'GROQ_API_KEY?Groq API key: '
export GROQ_API_KEY
export AI_MODEL='YOUR_VERIFIED_TEXT_MODEL_ID'
export AI_VISION_MODEL='YOUR_VERIFIED_VISION_MODEL_ID'
```
Restart server after config edit; runtime config is cached per process. Missing vision config goes to manual review. External attempts are atomically reserved and logged in existing AI tables, duplicate keys return controlled 409; 429/error falls back to local/manual. Usage shown is measured only when provider returns it. No raw prompts/images/secrets in quota records. Local/mock test validates the reservation adapter; real Groq SDK/network/text/vision remains a separate acceptance step. If no time for live setup, demonstrate offline/manual path honestly. Never type keys in a video or screenshot.

## Quick demo scenario
1. Donor creates a 5-unit eraser (GENERAL, GOOD) donation, uploads genuine item image with consent, submits. Search `cục gôm` or `cục tẩy` maps to ERASER; `bì` is ambiguous. Show no stock before approval.
2. Admin searches donor/form; record 4 counted; before count approval denied; approve 4, not 5. Donor sees declared 5 / count 4 / approved 4. Count/replay exact, no extra lot.
3. Recipient requests 3 erasers, submits; AI unavailable -> Admin review; approve if hard limits pass. Show points, queue.
4. Admin compares A/B/C, then creates B proposal. Verify proposal alone doesn't reserve/consume. Approve and show commitments; Donor READY, Recipient RECEIVED. Repeat operation safely. Show reconciliation and stock 1 remaining.
5. Owner sees notices/reasons; Admin reports date range ending <= now, export CSV/JSON; history may be INSUFFICIENT_EVIDENCE rather than unsupported explanation. Show alpha and S-01 benchmark separately (not infer complex fairness from simple scenario).
6. Run through all views on desktop/mobile, test close/ESC/retry and stale input; do not assert browser acceptance without real evidence. If a screen is broken, send the exact browser console/network/steps; do not change contracts to fix presentation.

## Final integration/release limits
No actual GitHub remote HEAD, real user data, real Groq account, or lecturer approval was available in this environment. The integration does not auto-migrate actual data or auto-start workers. For existing data, backup, prepare a separate V4 copy, verify integrity, obtain explicit release authorization, and use a reviewed non-test configuration; never change V3/V4 SQL manually to bypass guards. In a presentation clearly distinguish simulation vs physical action. Use the UI-only guide for subsequent visual refinements.
