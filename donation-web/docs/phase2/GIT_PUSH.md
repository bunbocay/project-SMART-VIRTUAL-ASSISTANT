# Safe Git handoff — Mac / zsh

Use the overlay ZIP to apply only new files. Full source ZIP is for offline reference/testing, not a replacement of a repository. Do not push directly to main or integration/v3. Have leader/reviewer approve RC0 before teammates branch. The ZIP does not prove current remote commit; check manually and compare manifest.

```bash
# In a NEW local clone (choose your own folder)
git clone --branch integration/v3 --single-branch https://github.com/bunbocay/project-SMART-VIRTUAL-ASSISTANT.git F6U-Phase2-Foundation
cd F6U-Phase2-Foundation
git status --short
git log -1 --oneline
git switch -c feature/phase2-foundation-rc0
# Unzip overlay OUTSIDE repo. Adjust actual download path.
PACK=$(mktemp -d)
unzip -q "$HOME/Downloads/F6U_Phase2_Foundation_OVERLAY_RC0.zip" -d "$PACK"
python3 "$PACK/phase2_apply.py" --repo "$PWD" --check
# Proceed only after exact match and no collision.
python3 "$PACK/phase2_apply.py" --repo "$PWD" --apply
git status --short
# Only stage the new paths; never `git add .` blindly.
git add donation-web/app/v3/phase2 donation-web/docs/phase2 donation-web/tests_phase2 donation-web/scripts/phase2_prepare_db.py donation-web/scripts/phase2_verify_baseline.py
git diff --cached --name-status
git diff --cached --stat
git diff --cached --check
# Every staged path should be A, no M/D/R of existing Phase 1.
# Test in isolated env. If Python 3.12 installed with Homebrew:
cd donation-web
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python scripts/phase2_verify_baseline.py --repo ..
python -m pytest tests_phase2 -q
python -m pytest tests tests_v3 -q
cd ..
git status --short
git diff --cached --name-status
git commit -m "docs(phase2): add shared foundation contracts and staged schema"
git push -u origin feature/phase2-foundation-rc0
```

If manifest fails: STOP, no `--force`, no overwriting from ZIP. Remote has a different baseline or local work. Ask reviewer compare source and rebase foundation onto new baseline by reviewed PR, regenerate manifest/OpenAPI if necessary. If `.venv` or Python unavailable choose installed 3.12; do not commit env, DB, uploads, secrets. Use configured GitHub credentials, no PAT in URL.

Create PR base `integration/v3` (or new agreed `integration/phase2` branch from exact baseline, preferably keep Phase1 stable), compare `feature/phase2-foundation-rc0`. Reviewer checks only additions, policy DRAFT, tests, no keys; merge once approved, ideally to new `integration/phase2` created by leader at verified baseline, not mutate Phase1 unnecessarily. Each teammate then fetches agreed integration branch and creates separate feature branch: `feature/phase2-g1-ux`, `feature/phase2-g2-catalog-ai`, `feature/phase2-g3-intake`, `feature/phase2-g4-recipient`, `feature/phase2-g5-allocation`, `feature/phase2-g6-feedback`. No direct push to integration. Shared definitions changed only by separate reviewed contract PR. Do not run web with PREPARED version4 DB. Integration owner activates only after all gates signed.
