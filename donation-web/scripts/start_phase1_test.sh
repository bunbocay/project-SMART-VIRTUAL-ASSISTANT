#!/usr/bin/env bash
# Local disposable Phase 1 test session. No existing DB is modified.
set -euo pipefail
cd "$(dirname "$0")/.."
case "${1:-}" in
  '') export GROQ_API_KEY='' AI_VISION_MODEL=''; mode='offline (manual review fallback)' ;;
  --live-ai) mode='live AI opt-in (uses shell/.env configuration)' ;;
  *) echo 'Usage: bash scripts/start_phase1_test.sh [--live-ai]' >&2; exit 2 ;;
esac
if [ "$#" -gt 1 ]; then echo 'Only one optional flag is supported.' >&2; exit 2; fi
if [ ! -x .venv/bin/python ]; then
  echo 'Create .venv and install requirements.txt first; see docs/START_HERE_V3.md.' >&2
  exit 1
fi
DEMO_DIR="$(mktemp -d "${TMPDIR:-/tmp}/f6u-phase1.XXXXXX")"
export F6U_V3_DB_PATH="$DEMO_DIR/demo.sqlite"
export F6U_V3_UPLOAD_DIR="$DEMO_DIR/uploads"
printf 'Test mode: %s\nIsolated synthetic DB: %s\n' "$mode" "$F6U_V3_DB_PATH"
.venv/bin/python -m app.v3.phase1_policy --create-isolated-db "$F6U_V3_DB_PATH" --accept-proposed-profile
printf '\nCreate a local admin account (no preset password).\n'
.venv/bin/python -m app.v3.auth
printf '\nSave these variables if you want to reopen the same test DB or start the separate scheduler:\n'
printf 'export F6U_V3_DB_PATH=%q\nexport F6U_V3_UPLOAD_DIR=%q\n' "$F6U_V3_DB_PATH" "$F6U_V3_UPLOAD_DIR"
if [ "${1:-}" != '--live-ai' ]; then printf "export GROQ_API_KEY='' AI_VISION_MODEL=''\n"; fi
printf 'Open http://127.0.0.1:8000/ . This is a test instance, not physical-stock verification.\n'
exec .venv/bin/python -m uvicorn main:app --host 127.0.0.1 --port 8000
