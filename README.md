# Intelligent Donation Allocation Assistant (F6U) — Phase 2 Setup & Run

**Course:** CSC10014 — Computational Thinking | **Team:** Group03 — F6U

This repository contains the complete Phase 2 demonstration source, including the independent checking tools. The instructions below create a new, isolated demo database; they do not migrate or overwrite existing data.

## 1. Prerequisites

- Git (or download the repository ZIP).
- Python **3.12** (verified on macOS with 3.12.16; also tested on Linux with 3.13.5). Install from [python.org](https://www.python.org/downloads/) or use [uv](https://docs.astral.sh/uv/). Do not use Python 3.10: the pinned SciPy dependency requires a newer Python.
- Node.js **22** (optional for running the website; required for JavaScript tests) (verified with 22.23.5 on macOS). Download from [nodejs.org](https://nodejs.org/). No `npm install` or `node_modules` is required by the checked-in JavaScript tests.
- Internet access for installing dependencies; optional Groq account for live AI.
- A modern desktop browser (Chrome, Edge, Firefox or Safari). The default server listens only on the same computer (`127.0.0.1`); phones and tablets cannot access that address on the host computer. This guide does not expose the demo to a LAN or the public internet.
- Recommended: a supported 64-bit Python 3.12 installation with compatible dependency wheels. macOS and Linux execution have been checked; Windows PowerShell instructions are provided but have not been independently executed on Windows.

## 2. Download and set up

Clone the final branch:

```bash
git clone --branch main https://github.com/bunbocay/project-SMART-VIRTUAL-ASSISTANT.git
cd project-SMART-VIRTUAL-ASSISTANT/donation-web
```

Alternatively, download **Code → Download ZIP** on `main`, extract it and open a terminal in its `donation-web` directory.

Create and activate an isolated virtual environment. Choose one operating system.

**macOS / Linux (bash or zsh)**

```bash
python3.12 -m venv .venv
source .venv/bin/activate
```

If you use uv instead:

```bash
uv python install 3.12.16
uv venv --python 3.12.16 --managed-python .venv
source .venv/bin/activate
```

**Windows (PowerShell)**

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
```

If PowerShell blocks activation, use `Set-ExecutionPolicy -Scope Process RemoteSigned` for the current terminal only, then activate again.

With the environment active, install the verified compatible dependency versions on any platform:

```bash
python -m pip install -r requirements.txt "fastapi==0.128.2" "pydantic==2.13.5"
python -m pip check
python --version
```

If you intend to run the JavaScript tests, also check `node --version`.

## 3. Optional automated verification (before launching the demo)

Use a separate fresh terminal with `.venv` active inside `donation-web/`, without a live Groq key. Close the test terminal after testing and open a new one for Section 4. Do not run tests against an existing demo or personal database.

**macOS / Linux**

```bash
unset F6U_PHASE2_CONFIG F6U_PHASE2_TEST_ONLY F6U_PHASE2_AI_HMAC_KEY
TEST_ROOT=$(mktemp -d)
export F6U_V3_DB_PATH="$TEST_ROOT/test-v3.db"
export F6U_DB_PATH="$TEST_ROOT/test-v2.db"
export F6U_V3_UPLOAD_DIR="$TEST_ROOT/uploads"
export GROQ_API_KEY=''
export AI_VISION_MODEL=''
```

**Windows PowerShell**

```powershell
Remove-Item Env:F6U_PHASE2_CONFIG, Env:F6U_PHASE2_TEST_ONLY, Env:F6U_PHASE2_AI_HMAC_KEY -ErrorAction SilentlyContinue
$TestRoot = Join-Path ([System.IO.Path]::GetTempPath()) ("f6u-test-" + [guid]::NewGuid())
New-Item -ItemType Directory -Path $TestRoot | Out-Null
$env:F6U_V3_DB_PATH = Join-Path $TestRoot "test-v3.db"
$env:F6U_DB_PATH = Join-Path $TestRoot "test-v2.db"
$env:F6U_V3_UPLOAD_DIR = Join-Path $TestRoot "uploads"
# Use a clean checkout without a local .env containing credentials.
Remove-Item Env:GROQ_API_KEY, Env:AI_VISION_MODEL -ErrorAction SilentlyContinue
```

If a local `.env` contains a real key, use a separate clean checkout for offline regression.

Run:

```bash
python -m pytest tests tests_v3 tests_phase2 -q -rs
```

If Node.js is installed, run the JavaScript tests as well:

```bash
node --test tests_v3/js/lot-buckets.test.js
```

Recorded for the demonstration source: **1,072 Python tests passed** (4 warnings on macOS; 3 warnings on the subsequent Linux check) and **6 JavaScript tests passed** on Linux. These are historical results, not a guarantee of future runs or live-provider acceptance.

## 4. Create and run a fresh Phase 2 demo

Start from `donation-web/` with `.venv` active. A new isolated directory is required. The examples below create a uniquely named directory under `F6U-Demos` in your home folder, outside Git, so it can be reused after restarting. The script creates a V3 seed, prepares its V4 copy, and activates the test-only demo policy. Do **not** run `phase2_prepare_db.py` separately for this fresh-demo workflow.

### macOS / Linux

```bash
unset F6U_PHASE2_CONFIG F6U_PHASE2_TEST_ONLY F6U_PHASE2_AI_HMAC_KEY
mkdir -p "$HOME/F6U-Demos"
DEMO_ROOT="$(mktemp -d "$HOME/F6U-Demos/run.XXXXXX")/demo"
python -m scripts.phase2_create_demo --directory "$DEMO_ROOT"

export F6U_V3_DB_PATH="$DEMO_ROOT/demo-v4.db"
export F6U_V3_UPLOAD_DIR="$DEMO_ROOT/uploads"
export F6U_PHASE2_CONFIG="$DEMO_ROOT/phase2.json"
export F6U_PHASE2_TEST_ONLY=1

echo "Save this demo path: $DEMO_ROOT"
python -m app.v3.auth
python -m uvicorn phase2_main:app --host 127.0.0.1 --port 8001
```

### Windows PowerShell

```powershell
Remove-Item Env:F6U_PHASE2_CONFIG, Env:F6U_PHASE2_TEST_ONLY, Env:F6U_PHASE2_AI_HMAC_KEY -ErrorAction SilentlyContinue
$DemoRoot = Join-Path (Join-Path $HOME "F6U-Demos") ("demo-" + [guid]::NewGuid())
python -m scripts.phase2_create_demo --directory "$DemoRoot"
if ($LASTEXITCODE -ne 0) { throw "Demo initialization failed; stop here." }

$env:F6U_V3_DB_PATH = Join-Path $DemoRoot "demo-v4.db"
$env:F6U_V3_UPLOAD_DIR = Join-Path $DemoRoot "uploads"
$env:F6U_PHASE2_CONFIG = Join-Path $DemoRoot "phase2.json"
$env:F6U_PHASE2_TEST_ONLY = "1"

Write-Host "Save this demo path: $DemoRoot"
python -m app.v3.auth
if ($LASTEXITCODE -ne 0) { throw "Admin creation failed; stop here." }
python -m uvicorn phase2_main:app --host 127.0.0.1 --port 8001
```

Run each setup command in order; if any command fails, stop and resolve the error before continuing. When prompted by `app.v3.auth`, choose an Admin username, display name and password of at least 10 characters; repeat the password. There is no shared default Admin password. Create Donor and Recipient accounts using the website registration screen.

Open:

- Website: [http://127.0.0.1:8001/](http://127.0.0.1:8001/)
- Health check: [http://127.0.0.1:8001/api/v3/health](http://127.0.0.1:8001/api/v3/health)

The health check should report `status: ok`, `schema_version: 4`, `stage: phase2-candidate` and `acceptance: pending`. The last field reflects the candidate status, not a startup error. Use `phase2_main:app`, not the Phase 1 `main:app`.

## 5. Resume the existing demo

Stop the server with Ctrl+C. Keep the exact demo path printed in Section 4. Do not run the creation or Admin command again for the same demo.

Open a new terminal in `donation-web/`. Replace the example path with the actual saved demo directory.

**macOS / Linux**

```bash
source .venv/bin/activate
DEMO_ROOT="/absolute/path/to/saved/demo"
unset F6U_PHASE2_AI_HMAC_KEY
export F6U_V3_DB_PATH="$DEMO_ROOT/demo-v4.db"
export F6U_V3_UPLOAD_DIR="$DEMO_ROOT/uploads"
export F6U_PHASE2_CONFIG="$DEMO_ROOT/phase2.json"
export F6U_PHASE2_TEST_ONLY=1
python -m uvicorn phase2_main:app --host 127.0.0.1 --port 8001
```

**Windows PowerShell**

```powershell
.\.venv\Scripts\Activate.ps1
$DemoRoot = "C:\path\to\saved\demo"
Remove-Item Env:F6U_PHASE2_AI_HMAC_KEY -ErrorAction SilentlyContinue
$env:F6U_V3_DB_PATH = Join-Path $DemoRoot "demo-v4.db"
$env:F6U_V3_UPLOAD_DIR = Join-Path $DemoRoot "uploads"
$env:F6U_PHASE2_CONFIG = Join-Path $DemoRoot "phase2.json"
$env:F6U_PHASE2_TEST_ONLY = "1"
python -m uvicorn phase2_main:app --host 127.0.0.1 --port 8001
```

If you enabled live AI using shell variables rather than `.env`, restore those private variables in the new terminal as well. For the optional scheduler use the same configuration in a separate terminal.

## 6. AI mode: offline and optional live Groq

The fresh demo defaults to **external AI disabled** (`ai.enabled: false` in `phase2.json`). The local/manual workflow can run without a Groq API key. Submissions without a usable AI provider go to manual Admin review as appropriate; offline operation does not fabricate successful provider assessments.

### How to obtain a Groq API key

1. Visit [Groq Console](https://console.groq.com/) and sign in or create an account.
2. Open [API Keys](https://console.groq.com/keys).
3. Click **Create API Key** and copy your generated key.
4. Check the [supported models](https://console.groq.com/docs/models) and [rate limits](https://console.groq.com/docs/rate-limits).
5. Copy `donation-web/.env.example` to `donation-web/.env`.
6. Configure your API key and model IDs:

```dotenv
GROQ_API_KEY=YOUR_OWN_GROQ_API_KEY
AI_MODEL=YOUR_VERIFIED_TEXT_MODEL_ID
AI_VISION_MODEL=YOUR_VERIFIED_VISION_MODEL_ID
```

Continue with the Phase 2 AI configuration instructions below.

Never commit or share your actual API key or local `.env` file.

To enable live Groq for the AI-assisted flows shown in the demonstration:

1. Stop the server and any scheduler worker.
2. In the generated demo directory, edit `phase2.json` under `ai`. Enable AI and provide the complete budget configuration for each verified text/vision model. The required fields are `enabled`, `draft_calls_per_user_per_local_day`, `draft_reserve_fraction`, `max_attempts_per_operation`, and `provider_limits_by_model`. Use `draft_calls_per_user_per_local_day` from 1 to 100, `draft_reserve_fraction` strictly between 0 and 1, and `max_attempts_per_operation` from 1 to 3. Each model requires positive integer values for `daily_tokens`, `minute_tokens`, `minute_requests`, `reserve_tokens_per_attempt`, and `max_output_tokens`. The reserve must be larger than max output and no larger than either token budget. See the exact example and constraints in [Integrated Demo Run — AI configuration](donation-web/docs/phase2/INTEGRATED_DEMO_RUN.md#ai-localmanual-workflow-works-without-a-groq-key). Do not guess provider quotas or leave placeholder values.
3. Copy `.env.example` to a private `.env` in `donation-web/` if it does not already exist. Set `GROQ_API_KEY`, `AI_MODEL` and `AI_VISION_MODEL` to your own key and verified accessible model IDs, matching the model-budget entries. In macOS/Linux run `unset GROQ_API_KEY AI_MODEL AI_VISION_MODEL` if old shell variables would override the `.env`; in PowerShell use `Remove-Item Env:GROQ_API_KEY, Env:AI_MODEL, Env:AI_VISION_MODEL -ErrorAction SilentlyContinue`. The app loads `.env` without overriding existing environment variables.
4. Keep the generated `ai-hmac.key` next to the demo configuration (the test-only runtime can read this key). Restart the server with the same four Phase 2 variables.
5. Verify the live text/vision operations with actual provider responses and usage evidence. Missing vision configuration or provider failures may lead to fallback/manual review.

Never commit or share the API key, `.env`, `ai-hmac.key`, local demo configuration, databases or uploads. No real API key or account-specific limits are distributed. Live AI availability depends on the provider account and network.

## 7. Optional scheduled allocation

Manual comparison and allocation proposals can be run through Admin. The default demo schedule is Algorithm B at 18:00 (Asia/Ho_Chi_Minh). To enable scheduled execution, open a separate terminal with `.venv` active and the same four Phase 2 environment variables, then run:

```bash
python -m app.v3.scheduler --watch
```

The web server does not start this worker automatically. Stop it with Ctrl+C. `--once` only checks the current minute; it does not force a scheduled run.

## 8. Troubleshooting

| Symptom | What to check |
| --- | --- |
| `python3.12` or `py -3.12` not found | Install Python 3.12 (or use the uv alternative on macOS/Linux). Confirm the activated environment with `python --version`. |
| Dependency install fails | Use Python 3.12 with matching 64-bit wheels and the versions in Section 2. Do not silently change project dependencies to bypass an error. |
| `Explicit F6U_PHASE2_CONFIG required` or TEST_ONLY error | Set all four variables in Section 4 or 5 in the same terminal before startup. Point to the actual `phase2.json` and its adjacent `demo-v4.db`. |
| Demo directory already exists | Resume it using Section 5, or create a new unique directory. Do not overwrite the existing database. |
| Port 8001 already in use | Stop the old local server or choose another unused port (for example, 8002) and use the corresponding browser URL. |
| AI unavailable or manual review required | The default demo is offline. For live AI, verify the API key, exact accessible model IDs and budget configuration in Section 6. |
| `node` not found | Install Node.js 22 if running JavaScript tests. It is not required to start the Python web server. |

## 9. Project structure

| Path | Purpose |
| --- | --- |
| `donation-web/app/` | Backend and business logic |
| `donation-web/static/` | Website frontend, bundled assets and checking tools |
| `donation-web/scripts/` | Demo initialization and maintenance |
| `donation-web/fixtures/` | Synthetic test fixtures |
| `donation-web/tests/`, `tests_v3/`, `tests_phase2/` (under `donation-web/`) | Automated regression tests |
| `donation-web/docs/` | Technical specifications, contracts and supporting evidence |
| `donation-web/requirements.txt` | Python dependencies |
| `donation-web/phase2_main.py` | Phase 2 application entry point |

More technical details: [Integrated Demo Run](donation-web/docs/phase2/INTEGRATED_DEMO_RUN.md), [Phase 2 master specification](donation-web/docs/phase2/MASTER_SPEC.md).

The demo uses synthetic data and a test-only policy configuration. Automated tests and recorded demonstration flows are not a certification of production deployment, live AI availability, or real-world donation delivery.
