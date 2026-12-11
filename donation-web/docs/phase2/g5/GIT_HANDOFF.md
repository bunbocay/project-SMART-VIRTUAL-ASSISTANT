# Push nhánh G5 an toàn (macOS/zsh)

**Update 03/12/2026:** This file describes the original additive RC0 package only. For the existing G5 branch, use the new patch package `G5_HARDENING.patch` and `APPLY_AND_PR.md` supplied separately. Do not reapply the original overlay or require all changes to be additions: owner files `allocation_service.py` and `scheduler.py` now have reviewed changes. The shared Foundation files are not altered except those two G5-owned implementation files.

Không upload FULL ZIP vào repo, không ghi đè code. Gói OVERLAY chỉ thêm file G5. Đọc START_HERE và INTEGRATION_HANDOFF. RC0 là ứng viên review, chưa phải Phase2 ACTIVE. Nếu remote foundation chưa tồn tại, thực hiện foundation PR trước; không tách G5 từ integration/v3 thuần. Không tự merge, không force-push.

```bash
cd ~/Desktop
git clone https://github.com/bunbocay/project-SMART-VIRTUAL-ASSISTANT.git F6U-Phase2-G5
cd F6U-Phase2-G5
git fetch origin --prune
git branch -r
```
Nếu `origin/integration/phase2` đã chứa **đúng** foundation RC0, tạo branch từ đó. Nếu chưa merge và nhóm đồng ý review stacked PR từ `origin/feature/phase2-foundation-rc0`, dùng nhánh đó. Không chạy cả hai lệnh:

```bash
# Chọn MỘT lệnh, tùy nhánh nền thật sự tồn tại và đã được nhóm xác nhận:
git switch -c feature/phase2-g5-allocation origin/integration/phase2
# HOẶC:
# git switch -c feature/phase2-g5-allocation origin/feature/phase2-foundation-rc0
```
Nếu branch tên trên đã tồn tại trên remote/local, dừng và kiểm tra lịch sử, không overwrite. Không tạo branch từ HEAD bất kỳ. Xác nhận clean `git status --short`, `git log -1 --oneline`, rồi áp dụng:

```bash
PACK=$(mktemp -d)
unzip -q "$HOME/Downloads/F6U_Phase2_G5_OVERLAY_RC0.zip" -d "$PACK"
python3 "$PACK/g5_apply.py" --repo "$PWD" --check
# CHỈ tiếp tục khi exact manifest và no collision:
python3 "$PACK/g5_apply.py" --repo "$PWD" --apply
git status --short
git add donation-web/app/v3/phase2/g5.py donation-web/app/v3/phase2/g5_benchmark.py donation-web/tests_phase2/test_g5_phase2.py donation-web/docs/phase2/g5
git diff --cached --name-status
git diff --cached --check
```
Mọi staged file phải là A. Manifest khác -> STOP; repo có khác biệt. Không dùng FULL ZIP ghi đè để lách check. Reviewer phải rebase/so sánh thay đổi hợp lệ, kiểm tra lại cả contract và tests.

```bash
cd donation-web
/opt/homebrew/bin/python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
node --version  # baseline frontend tests need Node.js
TEST_ROOT=$(mktemp -d)
export F6U_V3_DB_PATH="$TEST_ROOT/test-v3.db"
export F6U_V3_UPLOAD_DIR="$TEST_ROOT/uploads"
unset GROQ_API_KEY
python scripts/phase2_verify_baseline.py --repo ..
python -m pytest tests_phase2/test_g5_phase2.py -q
python -m pytest tests tests_v3 tests_phase2 -q
python -m app.v3.phase2.g5_benchmark --output "$TEST_ROOT/g5-benchmark.json" --repeats 3 --budget 10
```
Chỉ commit nếu tests đạt và đã review mọi staged file. Test này offline, không cần Groq key. Không chạy server hoặc scheduler trên PREPARED DB. Không add .venv, SQLite, upload, .env, credentials hay log cá nhân.

```bash
cd ..
git status --short
git diff --cached --name-status
git diff --cached --check
git commit -m "feat(phase2-g5): add counted-stock compatibility and verified allocation candidate"
git push -u origin feature/phase2-g5-allocation
```
PR base phải là đúng nhánh foundation đã chọn. Nếu stacked PR, base foundation feature branch để chỉ review G5; sau merge foundation retarget/rebase theo leader. Review G5/G6/G2/G3/G4. PR mô tả: preserves all baseline files; 78 G5 checks, original suites and core benchmark logs; no activation/wiring; blockers RC1 policy/cutover/G6 approval guard. Không claim website 100% complete. Chỉ một người được nhóm phân công merge sau review.
