# Git Commit Log — Group03 / F6U

**Course:** CSC10014 — Computational Thinking | **Lab:** 10 (Week 10)
**Project:** Intelligent Donation Allocation Assistant — Phase 2
**Repository:** https://github.com/bunbocay/project-SMART-VIRTUAL-ASSISTANT
**History snapshot:** December 11, 2026, 16:59:39 (UTC+07:00)

## 0. Team Contribution Summary

| Student ID | Full name | GitHub username | Feature / responsibility | Total commits | Contribution |
|---|---|---|---|---:|---:|
| 25127241 | Huỳnh Minh Thư | `bunbocay` | Team Leadership, Authentication, Authorization and User Interface | 11 | 16.67% |
| 25127530 | Nguyễn Võ Minh Trí | `Tonynakano` | Item Catalog, Input Normalization and AI Assistant | 11 | 16.67% |
| 25127501 | Trần Ngọc Hà Thành | `Quagmire261` | Donation, Image Evidence, Intake Counting and Inventory | 20 | 16.67% |
| 25127520 | Phạm Minh Tiến | `pmtien2541-svhcmus` | Recipient Requests, Tokens and Allocation Queue | 93 | 16.67% |
| 25127030 | Nguyễn Công Danh | `ncdanh2536-source` | Allocation Algorithms, Technical Coordination and System Integration | 30 | 16.67% |
| 25127092 | Nguyễn Duy Luân | `luan-cpp` | Administration, Independent Verification, Results and Reconciliation | 37 | 16.67% |
| | **Total** | | | **202** | **100%** |

#### Explanation of Equal Contribution Shares and Differences in Commit Counts

Although the six team members have different numbers of Git commits, the team unanimously agreed to assign an equal contribution share of 16.67% to each member. This decision considers the overall contribution of each member throughout the project rather than relying solely on the number of Git commits.

The differences in commit counts can be explained by the following factors:

- **Different commit practices:** Some members grouped multiple changes into a single commit, while others frequently committed individual files or smaller changes. Therefore, a higher commit count does not necessarily represent a greater workload.

- **Repeated revisions and improvements:** Some features were not fully completed in their initial implementations and required multiple rounds of correction, debugging, review, testing, and refinement. Consequently, several commits were created for the same functionality before it reached its final integrated version.

- **Contributions beyond source code:** Members also contributed to problem definition, computational thinking analysis, solution design, technical reports, presentation slides, documentation, system testing, code review, integration, team coordination, and demonstration video preparation. These activities are not always fully reflected in Git commit counts.

- **Early Git and GitHub learning process:** According to the team's clarification, Phạm Minh Tiến was initially less familiar with the team's Git and GitHub workflow. During the early development stage, he created several experimental branches and made frequent incremental commits while learning and refining his implementation. His recorded history includes 93 commits, of which 86 out of 91 non-merge commits changed only one file. These development practices partly explain his comparatively high commit count.

- **Large and consolidated commits:** Some members completed substantial implementations or integrated multiple changes within fewer commits. For example, one of Huỳnh Minh Thư's frontend finalization commits involved 117 changed files, while one of Nguyễn Công Danh's system integration commits involved 74 changed files. These figures illustrate differences in commit granularity rather than individual ownership of every changed file.

- **Collaborative development and testing:** The final system was developed through cooperation among all six members. In addition to their assigned features, members supported integration, debugging, and testing across different components. Huỳnh Minh Thư and Nguyễn Công Danh also conducted joint system-level testing during finalization.

For these reasons, Git commit counts are presented as transparent records of development activity, not as direct measurements of individual effort, workload, or contribution quality.

After considering technical implementation, documentation, presentation preparation, testing, integration, teamwork, and demonstration videos, the team agreed that all six members should receive equal contribution shares.

**Final agreed contribution: 16.67% per member, with an exact combined contribution of 100%.**

*Note: Each member's contribution is calculated as 100% divided equally by six. The displayed percentages sum to 100.02% solely due to rounding, while the actual total remains 100%.*

### 0.1 Work across project stages

| Member | Proposal and initial planning | MVP | Phase 1 | Phase 2 and finalization |
|---|---|---|---|---|
| Huỳnh Minh Thư | Team leadership, project topic and proposal preparation, task-assignment documentation. | Initial website interface, frontend integration and completion of MVP screens. | Registration/login, role-based access and UI shell; authentication rate limiting, frontend integration, tests and review-driven fixes. | Shared foundation commit, frontend redesign, Vietnamese localization, dynamic forms, modal fixes, donor UI integration, step-by-step A/B/C navigation, catalog visuals and UI tests. Joint system-level testing with Nguyễn Công Danh. |
| Nguyễn Võ Minh Trí | Project topic formulation; assigned to present and defend the proposal. | Inventory sorting/filtering, Gemini integration, parsing API, multiline input, validation and mock tests. | Draft parsing, catalog and AI routing, response validation and fixes. | Shared resolver, regional-term aliases, catalog overlays and donation intake text; coordination with shared AI gateway and integration work. |
| Trần Ngọc Hà Thành | Project topic formulation; assigned technical report, computational thinking analysis and algorithm comparison. | Item create/update/delete APIs and tests, donation forms and Donor API. | Donor drafts, image evidence, AI submission, admin inventory, status/revision handling, catalog constraints, rollback and temporary UI. | Intake counting and read APIs, inventory lot breakdown and quantity buckets, rollback tests and coordination with the administration feature; final UI coordinated with Thư. |
| Phạm Minh Tiến | Project topic formulation; assigned slide and presentation preparation. | Inventory display, Recipient API, router integration and tests. | Request and token services, recipient UI, queue and tests; additional support for catalog/AI and shared screens. | Request APIs and service, catalog widgets, recipient views, token holds, demand constraints, receipt confirmation, cancellation and regression tests. |
| Nguyễn Công Danh | Project topic formulation; assigned technical report, computational thinking analysis and solution exploration. | Update/soft-delete APIs, tests, CRUD integration, MVP foundation, compatibility and FCFS. | Compatibility graph, snapshots, algorithms A/B/C, metrics and alpha; shared foundation, cross-feature review and hardening, coordination with the administration/verifier feature and restoration of solver C. | Verified allocation, counted-stock compatibility, scheduler, benchmarks, review and integration of all six features; joint system-level testing with Thư; technical documentation, demo scripts/video review and final main/README preparation. |
| Nguyễn Duy Luân | Project topic formulation; assigned slide and presentation preparation. | Search/filtering, database/schema synchronization, independent FCFS verifier, run/history APIs and migration to Groq. | Admin review, verification and atomic approval, handover, metadata, token/commitment consistency, reconciliation and coordination with donation, recipient and allocation features. | Admin and feedback, notices and explanations, reports and reconciliation, commitment lifecycle/cancellation, blocker fixes, provenance, scheduled receipt and consistency testing. |

**Shared verification:** Thư and Danh jointly tested the integrated system, as confirmed by the team. This is included in both members' contribution summaries without adding commits or claiming a separate test count. Shared integration work does not transfer authorship of the original code.

### 0.2 Demonstration Videos

The following table presents all 18 demonstration videos in sequential order, including the responsible team member, the main features demonstrated, and the corresponding YouTube link.

| Video | Team Member | Feature Description | YouTube Link |
|---|---|---|---|
| Video 01 | Huỳnh Minh Thư | User registration, login, authentication, role-based access control, and user interface navigation. | [Watch Video 01](https://www.youtube.com/watch?v=cIAH6l_rdt4) |
| Video 02 | Nguyễn Võ Minh Trí | Item catalog, dynamic attributes, item searching, and Vietnamese regional-term normalization. | [Watch Video 02](https://www.youtube.com/watch?v=NzrWCKy7fQI) |
| Video 03 | Nguyễn Võ Minh Trí | AI-assisted data entry, offline-first mechanism, input validation, and AI usage quotas. | [Watch Video 03](https://www.youtube.com/watch?v=8z9P4fJb4dY) |
| Video 04 | Trần Ngọc Hà Thành | Donation form creation, image evidence upload, input validation, and submission for review. | [Watch Video 04](https://www.youtube.com/watch?v=a_OFY4CeXyw) |
| Video 05 | Trần Ngọc Hà Thành | Image evidence review, physical quantity verification, donation approval, rejection, and requests for additional evidence. | [Watch Video 05](https://www.youtube.com/watch?v=xzvM5jJnyJc) |
| Video 06 | Phạm Minh Tiến | Recipient request creation, item requirements, request approval, and allocation queue management. | [Watch Video 06](https://www.youtube.com/watch?v=vNNx3uTbYrc) |
| Video 07 | Phạm Minh Tiến | Token budget validation, item-group quantity constraints, request cancellation, and reserved token release. | [Watch Video 07](https://www.youtube.com/watch?v=b0bD8aqbahU) |
| Video 08 | Nguyễn Duy Luân | Administrator review, manual approval, rejection, and exceptional request handling. | [Watch Video 08](https://www.youtube.com/watch?v=geiWGdQteKM) |
| Video 09 | Nguyễn Công Danh | Supply-demand snapshots, compatibility graphs, incompatible pairs, allocation visualization, and result replay. | [Watch Video 09](https://www.youtube.com/watch?v=lfnzucYJM24) |
| Video 10 | Nguyễn Công Danh | Comparison of allocation algorithms A/B/C, evaluation metrics E/F/G/J, and the influence and validation of the alpha parameter. | [Watch Video 10](https://www.youtube.com/watch?v=XYqyv8M7elc) |
| Video 11 | Nguyễn Công Danh | Allocation proposal generation, verification results, and allocation history management. | [Watch Video 11](https://www.youtube.com/watch?v=TQ3ax1q_5F4) |
| Video 12 | Nguyễn Duy Luân | Allocation proposal review, approval or rejection, commitment creation, and inventory reservation. | [Watch Video 12](https://www.youtube.com/watch?v=pnT-3zM4e1U) |
| Video 13 | Trần Ngọc Hà Thành | Donor confirmation of item readiness for handover and commitment status updates. | [Watch Video 13](https://www.youtube.com/watch?v=VRekIXhRbgU) |
| Video 14 | Phạm Minh Tiến | Recipient receipt confirmation, commitment completion, token updates, and remaining demand management. | [Watch Video 14](https://www.youtube.com/watch?v=IpA2gsE3pTc) |
| Video 15 | Huỳnh Minh Thư | User notifications, read/unread status, and explanations of fulfilled requests, supply competition, and unmatched supply. | [Watch Video 15](https://www.youtube.com/watch?v=OGgDOtO8Jlg) |
| Video 16 | Nguyễn Duy Luân | System reporting, AI usage statistics, data export, and data reconciliation. | [Watch Video 16](https://www.youtube.com/watch?v=IZmw3UVx4DU) |
| Video 17 | Trần Ngọc Hà Thành | Supply replenishment, inventory management, partial item withdrawal, inventory lot locking, and stock availability validation. | [Watch Video 17](https://www.youtube.com/watch?v=R4adASxfLok) |
| Video 18 | Nguyễn Duy Luân | Four commitment cancellation modes and corresponding inventory, demand, and token state recovery. | [Watch Video 18](https://www.youtube.com/watch?v=ds0Dqco1yaQ) |
| **Total** | **6 team members** | **18 feature demonstration videos** | **18 YouTube links** |

#### Video Distribution Summary

| Student ID | Team Member | Assigned Videos | Total Videos |
|---|---|---|---:|
| 25127241 | Huỳnh Minh Thư | Video 01, 15 | 2 |
| 25127530 | Nguyễn Võ Minh Trí | Video 02, 03 | 2 |
| 25127501 | Trần Ngọc Hà Thành | Video 04, 05, 13, 17 | 4 |
| 25127520 | Phạm Minh Tiến | Video 06, 07, 14 | 3 |
| 25127030 | Nguyễn Công Danh | Video 09, 10, 11 | 3 |
| 25127092 | Nguyễn Duy Luân | Video 08, 12, 16, 18 | 4 |
| | **Total** | **Video 01–18** | **18** |

The demonstration series follows the integrated system workflow, from user registration and input preparation to donation approval, recipient requests, allocation algorithms, commitment processing, reporting, and state reconciliation.

The videos cover normal workflows and selected exceptional scenarios. All six team members participate in the demonstration series. Vietnamese narration using each member's real voice and Public or Unlisted YouTube visibility are required for the final submission.


## 1. Git History Summary

- **202 unique commits:** 169 non-merge and 33 merge.
- Author-date range: October 13 to December 11, 2026.
- Final recorded `main` commit: `2f00b22be4979c89cd69ddc9050c2e4230c7f600`.
- `main` alone contains 144 commits; 58 additional commits belong to collected branch history outside its ancestry.
- The collected history includes local branches, remote-tracking branches, archived and recovered refs, and tags. Each full SHA is counted once. It is a snapshot, not a live count of future GitHub changes.
- 193 commits were initially reachable; nine old commit objects were recovered locally. All 198 original hashes and four final commits are included; zero commits rely solely on archived text.
- Git author identity is used for attribution; known aliases of Tiến and Thành are consolidated. A commit with at least two parents is counted as a merge.

| Member | Non-merge | Merge | Total | Commit share | One-file non-merge commits | Maximum files in one non-merge |
|---|---:|---:|---:|---:|---:|---:|
| Huỳnh Minh Thư | 10 | 1 | 11 | 5.45% | 0 | 117 |
| Nguyễn Võ Minh Trí | 10 | 1 | 11 | 5.45% | 3 | 8 |
| Trần Ngọc Hà Thành | 15 | 5 | 20 | 9.90% | 3 | 14 |
| Phạm Minh Tiến | 91 | 2 | 93 | 46.04% | 86 | 38 |
| Nguyễn Công Danh | 18 | 12 | 30 | 14.85% | 4 | 74 |
| Nguyễn Duy Luân | 25 | 12 | 37 | 18.32% | 5 | 14 |
| **Total** | **169** | **33** | **202** | **100%** | **101** | — |

Commit share is rounded to two decimal places. The number of commits differs because members grouped work differently, including single-file edits, larger feature updates, tests, documentation and merges. The number of files or lines changed is not a measurement of individual effort. Individual summaries below explain these differences.

## 2. Individual Contributions and Complete Git Logs

All 202 commits are listed once, grouped by author and retaining each member's original log order. The compact log retains the full SHA, original author identity, author timestamp, complete original commit message (including any body) and first-parent/root change summary. For merge commits, parent hashes are shown. Repeated tree hashes, committer details, ref decorations and per-file statistics are omitted for readability. Original commit messages and their historical feature identifiers are preserved as evidence, including non-English messages.

### 2.1 Huỳnh Minh Thư — 25127241

**GitHub:** `bunbocay`  
**Git author aliases:** `bunbocay`  
**Feature:** Team Leadership, Authentication, Authorization and User Interface  
**Total commits:** 11 (10 non-merge, 1 merge) | **Contribution:** 16.67%

**Contribution by stage**

- Proposal: Team leadership, project topic and proposal preparation, task-assignment documentation.
- MVP: Initial website interface, frontend integration and completion of MVP screens.
- Phase 1: Registration/login, role-based access and UI shell; authentication rate limiting, frontend integration, tests and review-driven fixes.
- Phase 2: Shared foundation commit, frontend redesign, Vietnamese localization, dynamic forms, modal fixes, donor UI integration, step-by-step A/B/C navigation, catalog visuals and UI tests. Joint system-level testing with Nguyễn Công Danh.

**Commit overview:** The 11 commits cover repository initialization, proposal documentation, initial UI, MVP frontend, authentication and frontend integration, a PR merge, the shared Phase 2 foundation, and final UI improvements/tests. The foundation and integration commits may include shared work.

**Why the commit count differs:** Large UI and foundation changes were grouped into relatively few commits; the largest non-merge commit covers 117 files. System-level testing and coordination are not measured by commit count.

**Git commit log — 11 commits**

```text
commit 031139b08f9679cda0e3a3b4a89c85601818aa8c
Author: bunbocay <huynhminhthu280307@gmail.com>
Date:   2026-12-09T10:46:46+07:00
    feat(g1): final UI hardening, A/B/C step navigation, catalog visuals and UI tests
    117 files changed, 9760 insertions(+), 1261 deletions(-)

commit 29a67657bf0839916a3d33aa561e9c0e79b23403
Author: bunbocay <huynhminhthu280307@gmail.com>
Date:   2026-12-03T22:15:32+07:00
    feat(phase2-g1): complete UI redesign, modal fixes, i18n, dynamic forms and G3 UI integration
    29 files changed, 6590 insertions(+), 1017 deletions(-)

commit b3b71ec049e8c4bc4ab5054819123f743addbfd1
Author: bunbocay <huynhminhthu280307@gmail.com>
Date:   2026-12-02T19:21:31+07:00
    feat(phase2): add shared foundation contracts and staged schema
    34 files changed, 13369 insertions(+)

commit a3d74dcbcd20701ee045843035a7c75f9ade080e
Merge: bf507544dcd8b21b6082533cb030fda5b5a31edf fa7ad7ee161f4d3356ef85bbde547e8bdd8286fe
Author: bunbocay <huynhminhthu280307@gmail.com>
Date:   2026-11-30T16:30:59+07:00
    Merge pull request #16 from bunbocay/feat/g1-v3-final

    feat(g1): integrate V3 frontend shell, auth rate-limiting and R01-R12 fixes
    20 files changed, 8054 insertions(+), 56 deletions(-)

commit fa7ad7ee161f4d3356ef85bbde547e8bdd8286fe
Author: bunbocay <huynhminhthu280307@gmail.com>
Date:   2026-11-30T16:13:18+07:00
    feat(g1): finalize V3 frontend integration, auth rate-limit and R01-R12 fixes
    20 files changed, 8054 insertions(+), 56 deletions(-)

commit 736ef98a24de7aa402c173f1351ff3c18f218fd8
Author: bunbocay <huynhminhthu280307@gmail.com>
Date:   2026-11-26T22:55:31+07:00
    feature(g1): implement v3 auth, frontend shell, and auth tests
    15 files changed, 3573 insertions(+), 3 deletions(-)

commit e9160c2bf7f7b047c2850c39869c216b7a903f29
Author: bunbocay <huynhminhthu280307@gmail.com>
Date:   2026-11-20T12:46:05+07:00
    Finalize MVP frontend
    17 files changed, 3282 insertions(+), 713 deletions(-)

commit 088e5b5865863b8478ed1792dc14854e418addc2
Author: bunbocay <huynhminhthu280307@gmail.com>
Date:   2026-11-19T21:23:02+07:00
    Complete UI for website(Non-backend)
    64 files changed, 6910 insertions(+)

commit 01360d8650bf7c98da0a752d9c38c4d8d83dce0d
Author: bunbocay <huynhminhthu280307@gmail.com>
Date:   2026-11-04T13:27:40+07:00
    Them thu muc donation-web chua UserInterface vao nhanh moi
    7 files changed, 252 insertions(+)

commit f0a3dc9364f344606c4442c62c70b085a85473c5
Author: bunbocay <huynhminhthu280307@gmail.com>
Date:   2026-10-22T22:45:33+07:00
    First proposol
    8 files changed, 341 insertions(+)

commit 0e5344e80366c2797ee35f1f4793c617301f5488
Author: bunbocay <huynhminhthu280307@gmail.com>
Date:   2026-10-13T20:14:21+07:00
    Initial commit
    2 files changed, 69 insertions(+)

```

### 2.2 Nguyễn Võ Minh Trí — 25127530

**GitHub:** `Tonynakano`  
**Git author aliases:** `Tonynakano`  
**Feature:** Item Catalog, Input Normalization and AI Assistant  
**Total commits:** 11 (10 non-merge, 1 merge) | **Contribution:** 16.67%

**Contribution by stage**

- Proposal: Project topic formulation; assigned to present and defend the proposal.
- MVP: Inventory sorting/filtering, Gemini integration, parsing API, multiline input, validation and mock tests.
- Phase 1: Draft parsing, catalog and AI routing, response validation and fixes.
- Phase 2: Shared resolver, regional-term aliases, catalog overlays and donation intake text; coordination with shared AI gateway and integration work.

**Commit overview:** The 11 commits cover inventory sorting, AI integration and parsing, validation, catalog/resolver changes, fixes and a merge. Shared AI gateway work is not attributed solely to Trí.

**Why the commit count differs:** Commits are concentrated in AI and catalog tasks, sometimes combining code, tests and documentation; three non-merge commits touch one file.

**Git commit log — 11 commits**

```text
commit 2802448943898cf2ec6b768a0ffe0f5970b3f7e1
Author: Tonynakano <trinvm2k7@gmail.com>
Date:   2026-12-03T23:28:18+07:00
    docs(log): record g2-02 resolver commit
    1 file changed, 0 insertions(+), 0 deletions(-)

commit aa728cd84e0731e17d65604bd7cc9c5b7d6e1004
Author: Tonynakano <trinvm2k7@gmail.com>
Date:   2026-12-03T23:28:09+07:00
    feat(g2-02): unify catalog and intake text resolver with overlay rules
    4 files changed, 445 insertions(+), 19 deletions(-)

commit 61b770996f20b0867ad605ac1b8f02d86f2953fc
Merge: e8291860cbac87be5f4b508f40798d60b17fabb5 13a1612745229a9440116f6469d6fe1dd872117f
Author: Tonynakano <trinvm2k7@gmail.com>
Date:   2026-11-26T23:33:19+07:00
    feat(v3-g2): add initial draft parser service, router wiring, and G2 tests
    48 files changed, 2756 insertions(+), 68 deletions(-)

commit e8291860cbac87be5f4b508f40798d60b17fabb5
Author: Tonynakano <trinvm2k7@gmail.com>
Date:   2026-11-26T21:02:49+07:00
    Update AI service and G2 catalog/AI handling
    2 files changed, 5 insertions(+), 2 deletions(-)

commit 0ee1cb8af514f14b7b723a69fdffc49582e8df5b
Author: Tonynakano <trinvm2k7@gmail.com>
Date:   2026-11-20T00:11:12+07:00
    Fix AI response validation and fallback for MVP V2
    2 files changed, 237 insertions(+), 118 deletions(-)

commit 7f3563ce5c525ea6de663538157120aa063f0ce1
Author: Tonynakano <trinvm2k7@gmail.com>
Date:   2026-11-18T21:53:10+07:00
    TV5: Hoàn thiện module Gemini AI hỗ trợ phiếu nhiều dòng, validate chuẩn V2, pass 6/6 pytest
    2 files changed, 59 insertions(+), 80 deletions(-)

commit 38fd22408aced2226d628461945eab8be25c62ef
Author: Tonynakano <trinvm2k7@gmail.com>
Date:   2026-11-18T21:17:14+07:00
    TV5: Hoàn thiện module Gemini AI chuẩn Contract V2, thêm mock test toàn diện, pass 6/6 test cases
    4 files changed, 193 insertions(+), 108 deletions(-)

commit f1cc390134d07cf0d634c21ade6e6d18a2cb5f14
Author: Tonynakano <trinvm2k7@gmail.com>
Date:   2026-11-17T20:18:37+07:00
    TV5: Hoàn thành tích hợp Gemini AI, API parse, cấu hình main.py và chạy test passed
    4 files changed, 141 insertions(+)

commit 36a80307d00d55a3587a3c36be5d718154533495
Author: Tonynakano <trinvm2k7@gmail.com>
Date:   2026-11-05T22:27:47+07:00
    Add git commit log file for Lab 4 submission
    1 file changed, 0 insertions(+), 0 deletions(-)

commit f7287cfbc0c0c903f03e45854dad694a71db6efd
Author: Tonynakano <trinvm2k7@gmail.com>
Date:   2026-11-05T22:12:48+07:00
    Fix embedded git repository warning and update sorting inventory
    1 file changed, 1 insertion(+)

commit 1da4e2efd555759f863a401eeb1aa0393c47a432
Author: Tonynakano <trinvm2k7@gmail.com>
Date:   2026-11-05T22:04:37+07:00
    Add sorting and filtering features by Tri
    8 files changed, 0 insertions(+), 0 deletions(-)

```

### 2.3 Trần Ngọc Hà Thành — 25127501

**GitHub:** `Quagmire261`  
**Git author aliases:** `Ha Thanh`, `thanh hcmus`, `Quagmire261`  
**Feature:** Donation, Image Evidence, Intake Counting and Inventory  
**Total commits:** 20 (15 non-merge, 5 merge) | **Contribution:** 16.67%

**Contribution by stage**

- Proposal: Project topic formulation; assigned technical report, computational thinking analysis and algorithm comparison.
- MVP: Item create/update/delete APIs and tests, donation forms and Donor API.
- Phase 1: Donor drafts, image evidence, AI submission, admin inventory, status/revision handling, catalog constraints, rollback and temporary UI.
- Phase 2: Intake counting and read APIs, inventory lot breakdown and quantity buckets, rollback tests and coordination with the administration feature; final UI coordinated with Thư.

**Commit overview:** The 20 commits cover early item APIs, donor and inventory functionality, review-driven fixes, tests, intake counting and stock consistency, and five merges.

**Why the commit count differs:** Changes were grouped into donor/inventory development and review rounds; 15 non-merge commits and five merges capture both implementation and integration.

**Git commit log — 20 commits**

```text
commit 500ab3138c7d53fb2fc3659bd1e5d7d513e3620a
Author: Ha Thanh <tranngchathnh@gmail.com>
Date:   2026-12-03T20:56:20+07:00
    feat(phase2-g3): add lot bucket view and rollback tests for count gate

    - test_g3_approval_gate: rollback tests for a refused lot split and for a
      database failure between lot inserts; no lot, review or status survives
    - lot-buckets.js: pure breakdown of a lot (approved = available + blocked +
      reserved + delivered + withdrawn), mirrors g3_inventory_breakdown.py
    - admin-views: inventory rows show the blocked/ineligible bucket and flag
      lots whose numbers do not reconcile
    - tests_v3/js/lot-buckets.test.js: Node tests for the breakdown
    5 files changed, 1100 insertions(+), 6 deletions(-)

commit a21e0d7811b81732de085a533c8f02ff2a0ebc94
Author: Ha Thanh <tranngchathnh@gmail.com>
Date:   2026-12-03T18:54:42+07:00
    feat(phase2-g3): add intake count API, intake reads and lot breakdown

    Add the G3 backend for admin intake counting and inventory breakdown.

    - g3_intake_count: record_count with event_key replay, revision and state
      checks, declared-quantity and received_at validation (ADMIN only, history kept)
    - g3_intake_read: admin and owner intake read models; the owner view hides
      checker identity and internal notes
    - g3_intake_router: POST count, GET admin intake, GET owner intake under
      /api/v3/phase2; not mounted in main.py (integrator owns mounting)
    - g3_inventory_breakdown: per-lot read model over v_inventory_quantities
      (available, blocked_free, reserved, received, withdrawn); fails closed on
      inconsistent data
    - tests: count, read, router over HTTP, two-thread count race, lot breakdown
    13 files changed, 2177 insertions(+), 2 deletions(-)

commit 991317394d2763a168f06f67c14f03ad6e70d082
Merge: eaec389dce35138663c9e08d46a063f061d5eec0 b5f676a1f588141966816183dc00c423c54a8860
Author: Ha Thanh <tranngchathnh@gmail.com>
Date:   2026-12-03T18:40:41+07:00
    Merge remote-tracking branch 'origin/feature/phase2-g6-admin-feedback' into feature/phase2-g3-donor-intake
    13 files changed, 5534 insertions(+), 15 deletions(-)

commit 0bff5f0d5b7cb8623cb6d151a02a182dbe7e151d
Merge: 46737b49d2f29bec8d4b21cc18d4d68ed7363419 4012b6fc4c688aacec02d7c8e1b5382d615b3bb9
Author: thanh hcmus <tranngchathnh@gmail.com>
Date:   2026-11-28T23:33:38+07:00
    Merge pull request #11 from bunbocay/feat/g3-donor-inventory

    PR [G3-01..G3-06] Donor draft, ảnh, submit AI, kho (ADR07/08 tạm chốt)
    34 files changed, 3765 insertions(+), 30 deletions(-)

commit 4012b6fc4c688aacec02d7c8e1b5382d615b3bb9
Merge: 358c69715c6d5c50e9f4c535e09041b5c2cef708 05cbff9832d6f2c93257290cb22ac45d93ae6d26
Author: Ha Thanh <tranngchathnh@gmail.com>
Date:   2026-11-28T23:00:52+07:00
    Merge branch 'feat/g3-donor-inventory' of https://github.com/bunbocay/project-SMART-VIRTUAL-ASSISTANT into feat/g3-donor-inventory
    9 files changed, 339 insertions(+), 48 deletions(-)

commit 358c69715c6d5c50e9f4c535e09041b5c2cef708
Author: Ha Thanh <tranngchathnh@gmail.com>
Date:   2026-11-28T22:59:58+07:00
    add test_g3_r2_closeout.py
    1 file changed, 182 insertions(+)

commit 05cbff9832d6f2c93257290cb22ac45d93ae6d26
Merge: 05533bbd336f5fcd1b250ac7e96fadf2ecd804c2 89e3571dacdf98eb6aa91ba7bfd6e13b30527220
Author: thanh hcmus <tranngchathnh@gmail.com>
Date:   2026-11-28T22:25:53+07:00
    Merge pull request #14 from bunbocay/fix/v3-g3-completion

    fix(g3): complete RC1 donor and inventory hardening
    9 files changed, 339 insertions(+), 48 deletions(-)

commit 05533bbd336f5fcd1b250ac7e96fadf2ecd804c2
Author: Ha Thanh <tranngchathnh@gmail.com>
Date:   2026-11-28T20:45:32+07:00
    fix(g3): close Review Round 2 blockers and checklist R02-R13

    - R2-01: category OTHER no longer forces 'sealed'; sealed and complete_pair
      come from each item's required list
    - R2-02: image upload accepts expected_revision; a stale revision gets 409
      before any write
    - R2-03: G3 image guard reuses the G6 decode and dimension rule
      (MAX_IMAGE_DIMENSION = 10000)
    - R2-04: functional safety fields (SCHOOL_BAG, BACKPACK) are checked before
      AI; a missing field fails closed
    - R2-05: blank withdraw or block reason returns 422 and changes no stock
    - R2-06: catalog drift check covers name, category and unit; G6 approval
      refuses with CATALOG_CHANGED (409) and writes nothing
    - R09-R11, R13: tests for name change during AI, rollback of a bad second
      lot, G2 answer storage, and reserved-lot commitments
    - donor.js: 2xx status check, send expected_revision on upload, autocomplete
      first choice, PENDING_AI retry button, logout calls /auth/logout
    - inventory.js: logout calls /auth/logout
    - docs: rewrite G3 ADR07/ADR08 to match the current code
    - tests: add test_g3_r2_closeout.py (11 tests)
    8 files changed, 478 insertions(+), 19 deletions(-)

commit 384b05b73011632274b54e41edcf55e745d4d4d7
Author: Ha Thanh <tranngchathnh@gmail.com>
Date:   2026-11-28T19:08:19+07:00
    thanh commit
    9 files changed, 411 insertions(+), 22 deletions(-)

commit aec5b8d72f27097ab8115a422a6ab9fd43f71ab8
Author: Ha Thanh <tranngchathnh@gmail.com>
Date:   2026-11-28T15:16:20+07:00
    bonus
    5 files changed, 264 insertions(+), 93 deletions(-)

commit cbc2f0c3d87a7248ea5b334cbfd699a548afe56a
Author: Ha Thanh <tranngchathnh@gmail.com>
Date:   2026-11-28T14:59:45+07:00
    G3: wire V3AIService, block UNUSABLE at submit, revise with photos, recheck at finish, reconcile stuck submits
    10 files changed, 252 insertions(+), 42 deletions(-)

commit 6426d8aa29f7f546d4f682f31c0b9d8ccc70c315
Author: Ha Thanh <tranngchathnh@gmail.com>
Date:   2026-11-28T14:19:05+07:00
    fix(g3): enforce hard rules, image integrity and lot checks

    R1-01 (donation submit):
    - Refuse inactive catalog item types at create, revise and submit.
    - Block submit for unsafe lines: unsealed food, expired food, incomplete
      pair, broken functional flags. The AI is not called.
    - Detect catalog definition drift since the draft was saved; block submit.

    R1-02 (image integrity):
    - Verify uploads by decoding them, not only by magic bytes. Truncated
      images are refused.
    - Check the SHA-256 of stored files on read and on submit. A missing or
      changed file returns 409.

    R1-04 (create_approved_lots):
    - Refuse lots whose item type is inactive in the database (T03).
    - Require straps_intact, zipper_works, closure_works and works to be YES (T12).
    - Refuse lots when the form revision differs from the reviewed revision (409, T13).

    Tests: test_g3_donations.py, test_g3_media_submit.py (incl. pixel-bomb
    image, T04), test_g3_inventory.py.
    7 files changed, 285 insertions(+), 10 deletions(-)

commit b45cec3573fe946c4439d0c9160a13407b1f7121
Author: Ha Thanh <tranngchathnh@gmail.com>
Date:   2026-11-28T13:32:06+07:00
    chore: remove accidentally committed src code.zip
    1 file changed, 0 insertions(+), 0 deletions(-)

commit 7099e3b86a21d954403bcb35a9126dabe9a52ccf
Author: Ha Thanh <tranngchathnh@gmail.com>
Date:   2026-11-28T13:09:26+07:00
    fix(tests): read UTF-8 fixtures and static files explicitly for Windows
    2 files changed, 3 insertions(+), 3 deletions(-)

commit 38d0fdba5edf062f893299339722c70f66f1158e
Merge: 86c0edf0602e3d879a76b97d90f2e3bdcd7b12b1 46737b49d2f29bec8d4b21cc18d4d68ed7363419
Author: Ha Thanh <tranngchathnh@gmail.com>
Date:   2026-11-28T12:53:25+07:00
    Merge remote-tracking branch 'origin/integration/v3' into feat/g3-donor-inventory

    # Conflicts:
    #	donation-web/tests_v3/test_foundation.py
    48 files changed, 15798 insertions(+), 62 deletions(-)

commit 86c0edf0602e3d879a76b97d90f2e3bdcd7b12b1
Author: Ha Thanh <tranngchathnh@gmail.com>
Date:   2026-11-28T12:46:19+07:00
    fix(g3): enforce active catalog on create, revise and submit (R1-01)
    1 file changed, 0 insertions(+), 0 deletions(-)

commit a194185ef14fa3526e853f2a4a231fe3a48dcf26
Author: Ha Thanh <tranngchathnh@gmail.com>
Date:   2026-11-26T19:04:56+07:00
    G3: recover stuck PENDING_AI, purge rejected images after 30 days, temporary G3 UI
    9 files changed, 498 insertions(+), 15 deletions(-)

commit 169e3ee37bc1a8fa8168ddf026642982512e3cad
Author: Ha Thanh <tranngchathnh@gmail.com>
Date:   2026-11-26T18:23:19+07:00
    feat(g3): donor drafts, photo storage, AI submit flow and admin inventory

    - G3-01: multi-line donation drafts with owner checks and revisions
    - G3-02: photo upload and private read (magic bytes, 5 MB, 1-3 per line, consent)
    - G3-03: submit runs hard checks, calls AI outside the write transaction, sends to admin review
    - G3-04: create_approved_lots on the caller's connection, exact split, safety checks
    - G3-05: admin inventory list/detail, withdraw and block, audit events
    - Provisional ADR07/ADR08 decisions in docs/G3_ADR07_ADR08_TAM_CHOT.md (pending team sign-off)
    - Not included: G3-06 UI, real AI provider (G2), 30-day image cleanup, stuck PENDING_AI recovery
    14 files changed, 1301 insertions(+), 26 deletions(-)

commit 84d894061cd57f1be87808de5c5f1687b59195ec
Author: Ha Thanh <tranngchathnh@gmail.com>
Date:   2026-11-18T22:56:12+07:00
    thanh donor
    3 files changed, 507 insertions(+), 1 deletion(-)

commit 9b056cf6892410d1209af776b5b998ab7830ee90
Author: Ha Thanh <tranngchathnh@gmail.com>
Date:   2026-11-05T19:04:21+07:00
    Add create, edit, delete items API with tests and README
    10 files changed, 1008 insertions(+)

```

### 2.4 Phạm Minh Tiến — 25127520

**GitHub:** `pmtien2541-svhcmus`  
**Git author aliases:** `PMTien`, `pmtien2541-svhcmus`  
**Feature:** Recipient Requests, Tokens and Allocation Queue  
**Total commits:** 93 (91 non-merge, 2 merge) | **Contribution:** 16.67%

**Contribution by stage**

- Proposal: Project topic formulation; assigned slide and presentation preparation.
- MVP: Inventory display, Recipient API, router integration and tests.
- Phase 1: Request and token services, recipient UI, queue and tests; additional support for catalog/AI and shared screens.
- Phase 2: Request APIs and service, catalog widgets, recipient views, token holds, demand constraints, receipt confirmation, cancellation and regression tests.

**Commit overview:** The 93 commits include incremental changes to request/token services, UI, catalog widgets, shared modules, tests, integration fixes and two merges. The history also includes work on earlier Python and TypeScript branches.

**Why the commit count differs:** 86 of 91 non-merge commits change one file. This reflects frequent small edit/add commits rather than a larger agreed contribution share.

**Git commit log — 93 commits**

```text
commit a1574f60e06d47b25f1ed3bd83a7c90feaff6103
Author: PMTien <pmtien2541@clc.fitus.edu.vn>
Date:   2026-12-03T22:51:38+07:00
    edit3
    1 file changed, 433 insertions(+), 300 deletions(-)

commit 8da85f78f1a85ecb582fe56763227b1f492a48ec
Author: PMTien <pmtien2541@clc.fitus.edu.vn>
Date:   2026-12-03T22:51:10+07:00
    edit3
    1 file changed, 31 insertions(+), 3 deletions(-)

commit 2c9086bc40e49267bd82bce47a53cd5b37f9dd56
Author: PMTien <pmtien2541@clc.fitus.edu.vn>
Date:   2026-12-03T22:50:37+07:00
    edit3
    1 file changed, 75 insertions(+), 41 deletions(-)

commit d1766657ddc92cf4681dd108aa18dd92555ba0ea
Author: PMTien <pmtien2541@clc.fitus.edu.vn>
Date:   2026-12-03T22:49:32+07:00
    edit3
    1 file changed, 26 insertions(+), 5 deletions(-)

commit 53cd3afced0855a38b703cb1c4584c5732bdc5bc
Author: PMTien <pmtien2541@clc.fitus.edu.vn>
Date:   2026-12-03T22:48:53+07:00
    edit3
    1 file changed, 188 insertions(+), 52 deletions(-)

commit 013f47d2236a282a3d0cc2986303cf46b721f837
Author: PMTien <pmtien2541@clc.fitus.edu.vn>
Date:   2026-12-03T18:14:09+07:00
    edit2
    1 file changed, 746 insertions(+), 120 deletions(-)

commit b46f27ffa2be908ddcbb87cb559d81dc10a219b9
Author: PMTien <pmtien2541@clc.fitus.edu.vn>
Date:   2026-12-03T18:13:31+07:00
    edit2
    1 file changed, 47 insertions(+), 19 deletions(-)

commit c4ec135d744f8b5fc9368d53cf20807a004b20d9
Author: PMTien <pmtien2541@clc.fitus.edu.vn>
Date:   2026-12-03T18:12:43+07:00
    edit2
    1 file changed, 273 insertions(+), 85 deletions(-)

commit f217baec54c48f258214127f0399c37e4964348f
Author: PMTien <pmtien2541@clc.fitus.edu.vn>
Date:   2026-12-03T18:12:05+07:00
    edit2
    1 file changed, 158 insertions(+), 54 deletions(-)

commit 4f8a6c411947fdacfc48fcb4f0df19e5b37e2751
Author: PMTien <pmtien2541@clc.fitus.edu.vn>
Date:   2026-12-03T18:11:21+07:00
    edit2
    1 file changed, 50 insertions(+), 13 deletions(-)

commit aa1c74c01fa9fb86e0365beea88968b8237323c5
Author: PMTien <pmtien2541@clc.fitus.edu.vn>
Date:   2026-12-03T00:14:34+07:00
    add1
    1 file changed, 481 insertions(+)

commit 8955aaebe734548ccd2bfebea9540d8de4d9aecb
Author: PMTien <pmtien2541@clc.fitus.edu.vn>
Date:   2026-12-03T00:13:58+07:00
    edit1
    1 file changed, 62 insertions(+), 4 deletions(-)

commit d00e4cfec90e689c38d2738214bf49ee744c9bfa
Author: PMTien <pmtien2541@clc.fitus.edu.vn>
Date:   2026-12-03T00:13:01+07:00
    edit1
    1 file changed, 155 insertions(+)

commit 5d591661055fb69fd9a50c8d260a6a5b523d6e26
Author: PMTien <pmtien2541@clc.fitus.edu.vn>
Date:   2026-12-03T00:12:25+07:00
    edit1
    1 file changed, 135 insertions(+), 12 deletions(-)

commit 6a73be9d1204df595fe4f59de261f51f4eb9e8d4
Author: PMTien <pmtien2541@clc.fitus.edu.vn>
Date:   2026-12-03T00:11:45+07:00
    edit1
    1 file changed, 14 insertions(+)

commit d78aa56fb2d2996ef4ee46c01b3dfa8f659cc42c
Author: PMTien <pmtien2541@clc.fitus.edu.vn>
Date:   2026-12-03T00:10:38+07:00
    edit1
    1 file changed, 28 insertions(+)

commit 7a820eb38cb14f4cbdc2b322e007176af08f9211
Author: PMTien <pmtien2541@clc.fitus.edu.vn>
Date:   2026-11-28T18:02:49+07:00
    Fix npm command formatting in README

    Updated README to correct npm command formatting.
    1 file changed, 1 insertion(+), 1 deletion(-)

commit 15318130aedbda2e38010f852e03899c304d3e3b
Author: PMTien <pmtien2541@clc.fitus.edu.vn>
Date:   2026-11-28T17:40:45+07:00
    Update README with Terminal run instructions

    Add instructions for running the project in Terminal
    1 file changed, 1 insertion(+)

commit ddd75c59a371300debcc11b67d8532bc44c9d163
Author: PMTien <pmtien2541@clc.fitus.edu.vn>
Date:   2026-11-28T17:32:35+07:00
    Update README.md
    1 file changed, 1 insertion(+), 1 deletion(-)

commit 8f6bb602086924c14bfb8d36f4dc5298fa0157eb
Author: pmtien2541-svhcmus <chillegon279@gmail.com>
Date:   2026-11-28T17:31:16+07:00
    TYPESCRIPT
    38 files changed, 10787 insertions(+)

commit cb1350b8596b038361b6380e8a128db93b91b768
Author: PMTien <pmtien2541@clc.fitus.edu.vn>
Date:   2026-11-28T17:28:58+07:00
    Update project title in README.md
    1 file changed, 1 insertion(+), 1 deletion(-)

commit 5223e04bddb04357f954aa43ed390b001ddcd011
Author: pmtien2541-svhcmus <chillegon279@gmail.com>
Date:   2026-11-28T17:22:39+07:00
    PYTHON
    26 files changed, 4138 insertions(+)

commit d33511f224237ac4b226eecb747a05caf3a8830d
Author: PMTien <pmtien2541@clc.fitus.edu.vn>
Date:   2026-11-27T21:46:51+07:00
    edit
    1 file changed, 39 insertions(+), 66 deletions(-)

commit 726f0b2a089a9cf2318ffc795378ce54a7a04553
Author: PMTien <pmtien2541@clc.fitus.edu.vn>
Date:   2026-11-27T21:46:20+07:00
    edit
    1 file changed, 50 insertions(+), 79 deletions(-)

commit c54c53cdfad176286aeaf3e50ad49b781fd8e7fa
Author: PMTien <pmtien2541@clc.fitus.edu.vn>
Date:   2026-11-27T21:45:50+07:00
    add
    1 file changed, 157 insertions(+)

commit 90c3e5f008d82b40bc6b7f42beadbecb29678287
Author: PMTien <pmtien2541@clc.fitus.edu.vn>
Date:   2026-11-27T21:45:17+07:00
    add
    1 file changed, 92 insertions(+)

commit 72c013925b2e5c633a89d5b934f0a5e799c23582
Author: PMTien <pmtien2541@clc.fitus.edu.vn>
Date:   2026-11-27T21:43:11+07:00
    edit
    1 file changed, 10 insertions(+), 3 deletions(-)

commit 75644a8de0596602996aa3ed88df32415920a862
Author: PMTien <pmtien2541@clc.fitus.edu.vn>
Date:   2026-11-27T21:42:44+07:00
    edit
    1 file changed, 22 insertions(+), 18 deletions(-)

commit 5eec5283922d1b0e0c959298371a8e63cd5f3d0f
Author: PMTien <pmtien2541@clc.fitus.edu.vn>
Date:   2026-11-27T21:41:58+07:00
    edit
    1 file changed, 10 insertions(+), 3 deletions(-)

commit a49be5ee9d922f5826d1ae01af40b83025670ed5
Author: PMTien <pmtien2541@clc.fitus.edu.vn>
Date:   2026-11-27T21:40:45+07:00
    edit
    1 file changed, 3 insertions(+), 2 deletions(-)

commit e0263dacabf729bfd783c2d115501b6edecc12c9
Author: PMTien <pmtien2541@clc.fitus.edu.vn>
Date:   2026-11-27T21:39:43+07:00
    edit
    1 file changed, 15 insertions(+), 5 deletions(-)

commit 83d2be3930a6eea2e0189f0d0ece059d68370be9
Author: PMTien <pmtien2541@clc.fitus.edu.vn>
Date:   2026-11-27T21:39:14+07:00
    edit1
    1 file changed, 22 insertions(+), 1 deletion(-)

commit ab56710837d97670e86d4154561eed24c0897880
Author: PMTien <pmtien2541@clc.fitus.edu.vn>
Date:   2026-11-27T21:38:31+07:00
    Update index.html
    1 file changed, 24 insertions(+), 22 deletions(-)

commit aab64297ade5c38de0056d099226f5433de58d7a
Author: PMTien <pmtien2541@clc.fitus.edu.vn>
Date:   2026-11-27T21:36:48+07:00
    edit1
    1 file changed, 8 insertions(+)

commit 9797dda0ec04f327b73cc63b377baf1e31fbf5b6
Author: PMTien <pmtien2541@clc.fitus.edu.vn>
Date:   2026-11-27T17:29:45+07:00
    API_KEY_GROQ
    1 file changed, 7 insertions(+)

commit bd58c7dff408e07ef7b0b7bd1e8b262899eebe09
Author: PMTien <pmtien2541@clc.fitus.edu.vn>
Date:   2026-11-27T17:29:19+07:00
    add_API_KEY_AI
    1 file changed, 1 insertion(+), 1 deletion(-)

commit 38165468f13b6308a2a912dd09e67e3b9060ae2d
Author: PMTien <pmtien2541@clc.fitus.edu.vn>
Date:   2026-11-27T16:58:50+07:00
    edit3
    1 file changed, 19 insertions(+), 6 deletions(-)

commit 38f0db5f24459dd183431c72fa5f2222bfa7d94d
Author: PMTien <pmtien2541@clc.fitus.edu.vn>
Date:   2026-11-27T16:26:29+07:00
    add2
    1 file changed, 55 insertions(+)

commit 37c33f4bc84b1526846ed2a30c4d3a4efd87be3d
Author: PMTien <pmtien2541@clc.fitus.edu.vn>
Date:   2026-11-27T16:25:54+07:00
    add2
    2 files changed, 147 insertions(+)

commit 1de5f41d5d3a43092daad908659901b1df19f06b
Author: PMTien <pmtien2541@clc.fitus.edu.vn>
Date:   2026-11-27T16:25:15+07:00
    add2
    1 file changed, 81 insertions(+)

commit 42a1de1135d9138a9e2527bb5594188365b5b25f
Author: PMTien <pmtien2541@clc.fitus.edu.vn>
Date:   2026-11-27T16:23:51+07:00
    edited2
    1 file changed, 32 insertions(+), 18 deletions(-)

commit 2eb8fa5233fefcd41afe44e6037aa9a00c146773
Author: PMTien <pmtien2541@clc.fitus.edu.vn>
Date:   2026-11-27T16:15:44+07:00
    add1
    1 file changed, 217 insertions(+)

commit 91188c2ab16a1e31914a108653dff798c4ad4306
Author: PMTien <pmtien2541@clc.fitus.edu.vn>
Date:   2026-11-27T16:15:10+07:00
    Add files via upload
    1 file changed, 81 insertions(+)

commit d7af7f2a2c160db43f87eb7bb9cdfb9ce8a756fa
Author: PMTien <pmtien2541@clc.fitus.edu.vn>
Date:   2026-11-27T16:14:15+07:00
    add1
    1 file changed, 63 insertions(+)

commit f4a8f84f45b34f76f29029cc1f380d6d87267d63
Author: PMTien <pmtien2541@clc.fitus.edu.vn>
Date:   2026-11-27T16:12:53+07:00
    edit1
    1 file changed, 93 insertions(+)

commit eb861f6379efb09358b78d1039ab4f20a180d107
Author: PMTien <pmtien2541@clc.fitus.edu.vn>
Date:   2026-11-27T16:11:41+07:00
    edit1
    1 file changed, 493 insertions(+), 20 deletions(-)

commit 3659bb3dd896356739702a9a09efbade31025779
Author: PMTien <pmtien2541@clc.fitus.edu.vn>
Date:   2026-11-27T16:11:03+07:00
    edit1
    1 file changed, 554 insertions(+), 60 deletions(-)

commit 0d0d08c77069ef943a0b3307d752bc71d1b41ec1
Author: PMTien <pmtien2541@clc.fitus.edu.vn>
Date:   2026-11-27T16:10:27+07:00
    edit1
    1 file changed, 37 insertions(+), 4 deletions(-)

commit 1bc7c09e076e64a70661519b903718f655805659
Author: PMTien <pmtien2541@clc.fitus.edu.vn>
Date:   2026-11-27T16:10:03+07:00
    edit1

    Added validation for attributes and improved error handling in the catalog module.
    1 file changed, 365 insertions(+)

commit c2bc0a92fe4591b32b873c4dab71fe09b785aa49
Author: PMTien <pmtien2541@clc.fitus.edu.vn>
Date:   2026-11-27T14:39:21+07:00
    added
    1 file changed, 2 insertions(+)

commit 4ce93bff37926601b40860df76f7f2514a37183c
Author: PMTien <pmtien2541@clc.fitus.edu.vn>
Date:   2026-11-27T14:37:19+07:00
    added6
    1 file changed, 2 insertions(+)

commit 050b5401338cd337cea368458d714af331521a2b
Author: PMTien <pmtien2541@clc.fitus.edu.vn>
Date:   2026-11-26T23:50:14+07:00
    adđe_5
    1 file changed, 343 insertions(+)

commit 61a307cdf4b7070ec2a14b78925c22921aada820
Author: PMTien <pmtien2541@clc.fitus.edu.vn>
Date:   2026-11-26T23:49:45+07:00
    edited5
    1 file changed, 18 insertions(+), 3 deletions(-)

commit b4690c5649b9371ba2d3bb732f034ca8f6d371b3
Author: PMTien <pmtien2541@clc.fitus.edu.vn>
Date:   2026-11-26T22:51:18+07:00
    added3
    1 file changed, 99 insertions(+)

commit 93fdfb005c91861637ed2d0d3e5a4c96b7e459b4
Author: PMTien <pmtien2541@clc.fitus.edu.vn>
Date:   2026-11-26T22:50:51+07:00
    edited3
    1 file changed, 17 insertions(+), 7 deletions(-)

commit e4fb166473357e24bfee3215c84b7a41165bec2a
Author: PMTien <pmtien2541@clc.fitus.edu.vn>
Date:   2026-11-26T22:42:45+07:00
    added2
    1 file changed, 131 insertions(+)

commit a43cb40c207ede6939ad96edc8b88cb9a2889bd4
Author: PMTien <pmtien2541@clc.fitus.edu.vn>
Date:   2026-11-26T22:42:15+07:00
    edited2
    1 file changed, 42 insertions(+)

commit 35db891527dae93272dfc15324f5cb47de79b52a
Author: PMTien <pmtien2541@clc.fitus.edu.vn>
Date:   2026-11-26T22:41:42+07:00
    edited2
    1 file changed, 24 insertions(+), 10 deletions(-)

commit 1300912fe4b7d59e0484071f26de7b641425f21a
Author: PMTien <pmtien2541@clc.fitus.edu.vn>
Date:   2026-11-26T22:41:10+07:00
    edited2
    1 file changed, 256 insertions(+), 34 deletions(-)

commit 44ea1f56121c33bc05ea1082a17895a322790427
Author: PMTien <pmtien2541@clc.fitus.edu.vn>
Date:   2026-11-26T16:21:47Z
    add_4
    1 file changed, 146 insertions(+)

commit 1195b4b9a3c08d5d8c64ac34effcd4d644c0805b
Author: PMTien <pmtien2541@clc.fitus.edu.vn>
Date:   2026-11-26T16:21:23Z
    edited2
    1 file changed, 42 insertions(+), 12 deletions(-)

commit 8a01464d3ad66db34bac9fc2effd90c3bdf2e779
Author: PMTien <pmtien2541@clc.fitus.edu.vn>
Date:   2026-11-26T16:20:40Z
    edtied4
    1 file changed, 83 insertions(+), 22 deletions(-)

commit e7542e2c706cccdf4618395552a61940cb6a3626
Author: PMTien <pmtien2541@clc.fitus.edu.vn>
Date:   2026-11-26T16:20:12Z
    edited4
    1 file changed, 13 insertions(+), 2 deletions(-)

commit 31fd9c37235a3f04411cf91e9c0bac92ea290eee
Author: PMTien <pmtien2541@clc.fitus.edu.vn>
Date:   2026-11-26T16:19:39Z
    edited3
    1 file changed, 52 insertions(+), 8 deletions(-)

commit 303da69098d82c509aa329a7f1d5a50586680cfd
Author: PMTien <pmtien2541@clc.fitus.edu.vn>
Date:   2026-11-26T15:58:46Z
    added4
    1 file changed, 52 insertions(+)

commit 605ba71f1ab8b2db07a43f4796ab989bf9cafb5f
Author: PMTien <pmtien2541@clc.fitus.edu.vn>
Date:   2026-11-26T00:25:58+07:00
    supplement_2_test
    1 file changed, 41 insertions(+)

commit 7e18a1d3dbedcd5e9426021426da5c9270e550c7
Author: PMTien <pmtien2541@clc.fitus.edu.vn>
Date:   2026-11-26T00:25:11+07:00
    update_recipient_js
    1 file changed, 83 insertions(+), 10 deletions(-)

commit 0d0664501c7522da001ea18dcd0a40bbf584e42b
Author: PMTien <pmtien2541@clc.fitus.edu.vn>
Date:   2026-11-26T00:24:11+07:00
    update_request_service

    Updated docstring to reflect the refresh of pre-hold cost and modified token cost validation logic for request lines.
    1 file changed, 14 insertions(+), 2 deletions(-)

commit 0dbab39c6365371969aedac564ac7f3008650bb3
Author: PMTien <pmtien2541@clc.fitus.edu.vn>
Date:   2026-11-26T00:14:37+07:00
    update_test
    1 file changed, 107 insertions(+)

commit 888d1355d51b8e850197f47012bc8eee2a18712a
Author: PMTien <pmtien2541@clc.fitus.edu.vn>
Date:   2026-11-26T00:13:40+07:00
    fixed_request_service
    1 file changed, 1 insertion(+), 1 deletion(-)

commit 842fe0af9366d23853cf156afbaaffb39191c3ff
Author: PMTien <pmtien2541@clc.fitus.edu.vn>
Date:   2026-11-26T00:12:55+07:00
    fixed_token_service
    1 file changed, 64 insertions(+), 53 deletions(-)

commit 6c5087a38b2d53632bfa6cccb0f34c249a50bbdb
Author: PMTien <pmtien2541@clc.fitus.edu.vn>
Date:   2026-11-26T00:12:10+07:00
    fixed_token_service
    1 file changed, 87 insertions(+), 35 deletions(-)

commit 72a4f6b6a7d209990f2cab8745f2030f68dc25ee
Author: PMTien <pmtien2541@clc.fitus.edu.vn>
Date:   2026-11-26T00:11:25+07:00
    fixed_request.py
    1 file changed, 88 insertions(+), 22 deletions(-)

commit f0abc24fc94f91579d999afc1a3c3d646127594a
Author: PMTien <pmtien2541@clc.fitus.edu.vn>
Date:   2026-11-25T23:22:09+07:00
    add_services
    1 file changed, 240 insertions(+)

commit 8aca8cf26de2e383da16f285fddc14ed41b87f70
Author: PMTien <pmtien2541@clc.fitus.edu.vn>
Date:   2026-11-25T23:21:01+07:00
    add_request_services
    1 file changed, 0 insertions(+), 0 deletions(-)

commit c0e102c7242e9ccc330f0fd5ab5bb416532a9e0b
Author: PMTien <pmtien2541@clc.fitus.edu.vn>
Date:   2026-11-25T23:20:31+07:00
    add_services
    1 file changed, 499 insertions(+)

commit 84b3ba45288fc89e27de61d4c8813027410162b5
Author: PMTien <pmtien2541@clc.fitus.edu.vn>
Date:   2026-11-25T23:13:31+07:00
    add_test

    This file contains a comprehensive suite of tests for the G4 token submission process, including various scenarios such as AI assessment results, quota checks, and handling of family caps.
    1 file changed, 438 insertions(+)

commit 97c68d516edebee35e6645dc9e18b6c50256fa10
Author: PMTien <pmtien2541@clc.fitus.edu.vn>
Date:   2026-11-25T23:12:04+07:00
    add_test
    1 file changed, 244 insertions(+)

commit d2b89c99548945fa715e260a0b80e93a9e8f0880
Author: PMTien <pmtien2541@clc.fitus.edu.vn>
Date:   2026-11-25T23:07:58+07:00
    edited_test_foundation_py
    1 file changed, 2 insertions(+), 1 deletion(-)

commit e1d92177f57c4e75cba217986ee1757fc7701485
Author: PMTien <pmtien2541@clc.fitus.edu.vn>
Date:   2026-11-25T23:04:45+07:00
    Update links and script source in index.html
    1 file changed, 2 deletions(-)

commit 61f03832397026807f4d9ee069401f6263bdbfef
Author: PMTien <pmtien2541@clc.fitus.edu.vn>
Date:   2026-11-25T23:01:54+07:00
    add_recipient_js
    1 file changed, 267 insertions(+)

commit 2a5910051443b78e3e71e271bdf506ce0b345ea9
Author: PMTien <pmtien2541@clc.fitus.edu.vn>
Date:   2026-11-25T23:01:03+07:00
    Add recipient_index_html
    1 file changed, 75 insertions(+)

commit 62098a416e58c831c62a3ea1e5353a33c2f56fa2
Author: PMTien <pmtien2541@clc.fitus.edu.vn>
Date:   2026-11-25T22:59:07+07:00
    add_queue_js
    1 file changed, 109 insertions(+)

commit b3fd00937bafd568befb6d1ff46a31a40cae9367
Author: PMTien <pmtien2541@clc.fitus.edu.vn>
Date:   2026-11-25T22:49:04+07:00
    Added file index_queue
    1 file changed, 47 insertions(+)

commit 4c2b41798775c11e07558222c78033424a4bce81
Merge: 06b95773966f261d105c22ca0d8a97eb5b5bf80f ad99caff4c6ba3a4c3e3e7d6fae80fe530814df0
Author: PMTien <pmtien2541@clc.fitus.edu.vn>
Date:   2026-11-17T21:58:50+07:00
    Merge pull request #2 from bunbocay/feature/verification-storage

    feat(tv4): Luan - implement independent allocation verifier, run/history APIs and tests
    5 files changed, 1196 insertions(+), 1 deletion(-)

commit 1044a6a3581e6bc4a6da6123c68a94cbacca594a
Author: PMTien <pmtien2541@clc.fitus.edu.vn>
Date:   2026-11-17T21:52:34+07:00
    fixed

    Thêm 3 regression test: WAL (2 tham số, list và detail) và rollback journal DELETE
    Mutation test: bỏ BEGIN thì cả 3 test fail; có BEGIN thì pass
    1 file changed, 128 insertions(+)

commit 8cef9c6cf22238624853fb7ad7108945ecea055f
Author: PMTien <pmtien2541@clc.fitus.edu.vn>
Date:   2026-11-17T21:51:00+07:00
    fixed

    đọc nhất quán theo một current run trong GET" -m "GET /api/requests/ và /api/requests/{id} chạy mọi SELECT trong một read transaction (BEGIN trước câu đọc đầu tiên) để fulfillment_status và allocated_quantity luôn thuộc cùng một run khi TV4 đổi current run giữa chừng.

    Thêm _read_snapshot() trong app/api/requests.py, khôi phục docstring cho hai hàm GET
    1 file changed, 19 insertions(+), 3 deletions(-)

commit 2aa476f7f93b86b6ffd0b35b7757dbd74877db01
Author: PMTien <pmtien2541@clc.fitus.edu.vn>
Date:   2026-11-17T18:25:08+07:00
    Added test_request
    1 file changed, 162 insertions(+)

commit d109fceb85b1ea675305caf4e277b64be01dcb7d
Author: PMTien <pmtien2541@clc.fitus.edu.vn>
Date:   2026-11-17T18:24:14+07:00
    add router_request
    1 file changed, 2 insertions(+)

commit d390aadd5dc52db80238d14199635ae8a004acd7
Author: PMTien <pmtien2541@clc.fitus.edu.vn>
Date:   2026-11-17T18:21:41+07:00
    added recipient API
    1 file changed, 137 insertions(+)

commit 06b95773966f261d105c22ca0d8a97eb5b5bf80f
Merge: 09fe1939db3e7ae32d3b019730ee923744cbdd22 eadab36b6a454a584576eaf917f6917660b5b415
Author: PMTien <pmtien2541@clc.fitus.edu.vn>
Date:   2026-11-17T17:17:24+07:00
    Merge pull request #1 from bunbocay/feature/allocation

    Implement FCFS allocation engine and compatibility checks
    4 files changed, 391 insertions(+)

commit 6bc1c1a2568a676705ca2ab650b0dc96ecf9dcf4
Author: pmtien2541-svhcmus <chillegon279@gmail.com>
Date:   2026-11-15T14:17:25+07:00
    all
    15 files changed, 112 insertions(+), 17 deletions(-)

commit 4f653b7ded6f70a24db0121fa1311aea9c7df736
Author: pmtien2541-svhcmus <chillegon279@gmail.com>
Date:   2026-11-13T18:30:10+07:00
    Add folder static(display inventory) & edit app/api/create.py & edit db/database.pyyou can delete tests folder
    25 files changed, 1914 insertions(+)

```

### 2.5 Nguyễn Công Danh — 25127030

**GitHub:** `ncdanh2536-source`  
**Git author aliases:** `ncdanh2536-source`  
**Feature:** Allocation Algorithms, Technical Coordination and System Integration  
**Total commits:** 30 (18 non-merge, 12 merge) | **Contribution:** 16.67%

**Contribution by stage**

- Proposal: Project topic formulation; assigned technical report, computational thinking analysis and solution exploration.
- MVP: Update/soft-delete APIs, tests, CRUD integration, MVP foundation, compatibility and FCFS.
- Phase 1: Compatibility graph, snapshots, algorithms A/B/C, metrics and alpha; shared foundation, cross-feature review and hardening, coordination with the administration/verifier feature and restoration of solver C.
- Phase 2: Verified allocation, counted-stock compatibility, scheduler, benchmarks, review and integration of all six features; joint system-level testing with Thư; technical documentation, demo scripts/video review and final main/README preparation.

**Commit overview:** The 30 commits cover early CRUD, allocation foundations, algorithms, validation, cross-feature hardening, verified allocation, integration and final submission. The four final commits consist of two merges and two README updates.

**Why the commit count differs:** Foundation, algorithm and multi-feature changes were consolidated into larger commits; 12 are merges. Integrated code retains its original authorship.

**Git commit log — 30 commits**

```text
commit 2f00b22be4979c89cd69ddc9050c2e4230c7f600
Author: ncdanh2536-source <ncdanh2536@clc.fitus.edu.vn>
Date:   2026-12-11T14:10:45+07:00
    docs: add Groq API key setup instructions

    Added instructions for obtaining a Groq API key and configuring it in the project.
    1 file changed, 19 insertions(+)

commit a652f43e6e5d1e4c1e5aa141a6f33b210d5232ca
Author: ncdanh2536-source <ncdanh2536@clc.fitus.edu.vn>
Date:   2026-12-11T11:40:11+07:00
    docs: finalize cross-platform Phase 2 setup guide
    1 file changed, 243 insertions(+), 1 deletion(-)

commit 7eca4bf89368e20d2f23e6527e9098a5055287a3
Merge: b8c1d65d607fc4daedcd73c5317e30b8ed7105b0 78e4126837bc02ada00abc5284e372ee5ad5656d
Author: ncdanh2536-source <ncdanh2536@clc.fitus.edu.vn>
Date:   2026-12-11T10:38:53+07:00
    Merge pull request #21 from bunbocay/submission/final-main

    Final project submission — F6U
    367 files changed, 84431 insertions(+), 341 deletions(-)

commit 78e4126837bc02ada00abc5284e372ee5ad5656d
Merge: b8c1d65d607fc4daedcd73c5317e30b8ed7105b0 031139b08f9679cda0e3a3b4a89c85601818aa8c
Author: ncdanh2536-source <ncdanh2536@clc.fitus.edu.vn>
Date:   2026-12-11T10:29:02+07:00
    Merge final project source and clean submission repository
    367 files changed, 84431 insertions(+), 341 deletions(-)

commit dad0e95459ebe583be8cfbf86e73ab7aa1311fc8
Author: ncdanh2536-source <ncdanh2536@clc.fitus.edu.vn>
Date:   2026-12-04T23:05:33+07:00
    feat(phase2): integrate six modules
    74 files changed, 12715 insertions(+), 1078 deletions(-)

commit 88f1fd6280c0d3ad1b37253285e49ca294faa042
Author: ncdanh2536-source <ncdanh2536@clc.fitus.edu.vn>
Date:   2026-12-03T01:43:27+07:00
    fix(phase2-g5): harden verified allocation producer and scheduler
    8 files changed, 348 insertions(+), 16 deletions(-)

commit f70a7df728f08c912811b4de471b73b7e0b41380
Author: ncdanh2536-source <ncdanh2536@clc.fitus.edu.vn>
Date:   2026-12-02T23:44:16+07:00
    feat(phase2-g5): implement verified allocation and counted-stock compatibility
    12 files changed, 2802 insertions(+)

commit 5bea5e7ee03ba2ef70ca082b0f8b8efafe0e268d
Merge: a3d74dcbcd20701ee045843035a7c75f9ade080e 5cb503b119d9912be86886b19ad3e52e9a3c756f
Author: ncdanh2536-source <ncdanh2536@clc.fitus.edu.vn>
Date:   2026-11-30T17:31:38+07:00
    Merge pull request #17 from bunbocay/fix/v3-phase1-test-ready

    fix(v3): recover C solver and prepare phase 1 testing
    10 files changed, 573 insertions(+), 76 deletions(-)

commit 5cb503b119d9912be86886b19ad3e52e9a3c756f
Author: ncdanh2536-source <ncdanh2536@clc.fitus.edu.vn>
Date:   2026-11-30T17:19:09+07:00
    fix(v3): recover C solver and prepare phase 1 testing
    10 files changed, 573 insertions(+), 76 deletions(-)

commit 4c404e1aa40b54007a0e2cc709bfc77b56290246
Author: ncdanh2536-source <ncdanh2536@clc.fitus.edu.vn>
Date:   2026-11-29T01:26:04+07:00
    fix(v3): complete phase 1 G2-G6 integration closeout
    23 files changed, 522 insertions(+), 71 deletions(-)

commit 1482220075fc634a4d37090430a47209e677c07e
Author: ncdanh2536-source <ncdanh2536@clc.fitus.edu.vn>
Date:   2026-11-29T00:41:37+07:00
    fix(v3): harden G2-G6 cross-module validation and integration
    15 files changed, 554 insertions(+), 64 deletions(-)

commit 89e3571dacdf98eb6aa91ba7bfd6e13b30527220
Author: ncdanh2536-source <ncdanh2536@clc.fitus.edu.vn>
Date:   2026-11-28T22:23:17+07:00
    fix(g3): complete RC1 donor and inventory hardening
    9 files changed, 339 insertions(+), 48 deletions(-)

commit d1fdb4e8ac75b7c43e4c042d27fd0d3fefc9cad1
Author: ncdanh2536-source <ncdanh2536@clc.fitus.edu.vn>
Date:   2026-11-27T22:49:19+07:00
    fix(v3): integrate and harden G2 G4 G5 G6
    25 files changed, 1082 insertions(+), 285 deletions(-)

commit 13a1612745229a9440116f6469d6fe1dd872117f
Merge: 0c62157fc496e1be440e88a390c5cd96150e5024 871fc37cc444689d7900baa9689fc7ee414e9da4
Author: ncdanh2536-source <ncdanh2536@clc.fitus.edu.vn>
Date:   2026-11-25T23:05:07+07:00
    Merge pull request #9 from bunbocay/feature/v3-g5-allocation

    feat(allocation): implement V3 matching and allocation engines A B C
    16 files changed, 1418 insertions(+), 16 deletions(-)

commit 871fc37cc444689d7900baa9689fc7ee414e9da4
Author: ncdanh2536-source <ncdanh2536@clc.fitus.edu.vn>
Date:   2026-11-25T22:56:54+07:00
    feat(allocation): implement V3 matching and allocation engines A B C
    16 files changed, 1418 insertions(+), 16 deletions(-)

commit 0c62157fc496e1be440e88a390c5cd96150e5024
Author: ncdanh2536-source <ncdanh2536@clc.fitus.edu.vn>
Date:   2026-11-25T10:37:46+07:00
    chore: establish shared phase 1 V3 foundation
    34 files changed, 1132 insertions(+), 68 deletions(-)

commit 7dda5f781dc725914e3def004f019c3bb7d5f2fa
Merge: dc861b1ee2466556672c96f504d4872ae0af5958 e9160c2bf7f7b047c2850c39869c216b7a903f29
Author: ncdanh2536-source <ncdanh2536@clc.fitus.edu.vn>
Date:   2026-11-20T12:51:28+07:00
    Merge pull request #6 from bunbocay/feature/frontend-final

    Complete MVP Frontend and Live API Integration
    17 files changed, 3282 insertions(+), 713 deletions(-)

commit dc861b1ee2466556672c96f504d4872ae0af5958
Merge: e7d247ac7f9f1766104cad2c3145d15b81442f79 73f80c35199c05d00bd08852e77c64841e192e8e
Author: ncdanh2536-source <ncdanh2536@clc.fitus.edu.vn>
Date:   2026-11-20T05:38:54+07:00
    Merge pull request #5 from bunbocay/feature/ai

    TV5 - Gemini AI Assistant and Manual Fallback Integration
    5 files changed, 326 insertions(+)

commit 73f80c35199c05d00bd08852e77c64841e192e8e
Merge: ad29ae44f7d9f8ea8952c73ffd90cff6439a8035 e7d247ac7f9f1766104cad2c3145d15b81442f79
Author: ncdanh2536-source <ncdanh2536@clc.fitus.edu.vn>
Date:   2026-11-20T05:38:24+07:00
    Merge branch 'integration/mvp' into feature/ai
    9 files changed, 2149 insertions(+), 1 deletion(-)

commit e7d247ac7f9f1766104cad2c3145d15b81442f79
Merge: a025fadece93277bb4c51ce06c75b397252f43b9 c0eeaea6b43086013f59cad8e7ab26afe9f79cfa
Author: ncdanh2536-source <ncdanh2536@clc.fitus.edu.vn>
Date:   2026-11-20T05:34:25+07:00
    Merge pull request #4 from bunbocay/feature/donor

    TV1 - Donation Management and Virtual Inventory Integration
    3 files changed, 508 insertions(+)

commit ad29ae44f7d9f8ea8952c73ffd90cff6439a8035
Author: ncdanh2536-source <ncdanh2536@clc.fitus.edu.vn>
Date:   2026-11-20T05:30:02+07:00
    TV5: Fix Gemini environment configuration and V2 extraction prompt

    Updated the system prompt for data extraction to improve clarity and functionality.
    1 file changed, 13 insertions(+), 11 deletions(-)

commit c0eeaea6b43086013f59cad8e7ab26afe9f79cfa
Merge: 84d894061cd57f1be87808de5c5f1687b59195ec a025fadece93277bb4c51ce06c75b397252f43b9
Author: ncdanh2536-source <ncdanh2536@clc.fitus.edu.vn>
Date:   2026-11-20T05:22:44+07:00
    Merge branch 'integration/mvp' into feature/donor
    3 files changed, 448 insertions(+), 1 deletion(-)

commit eadab36b6a454a584576eaf917f6917660b5b415
Author: ncdanh2536-source <ncdanh2536@clc.fitus.edu.vn>
Date:   2026-11-17T16:51:55+07:00
    Implement FCFS allocation engine and compatibility checks
    4 files changed, 391 insertions(+)

commit 09fe1939db3e7ae32d3b019730ee923744cbdd22
Author: ncdanh2536-source <ncdanh2536@clc.fitus.edu.vn>
Date:   2026-11-17T01:36:24+07:00
    Remove unnecessary macOS metadata
    1 file changed, 0 insertions(+), 0 deletions(-)

commit 5d876994c10da7346f101eaf3f35101491182b56
Author: ncdanh2536-source <ncdanh2536@clc.fitus.edu.vn>
Date:   2026-11-17T01:33:14+07:00
    Integrate shared MVP foundation V2
    12 files changed, 980 insertions(+), 98 deletions(-)

commit a81eaa62e2e8637a46c2b9d31f84f1639d4baf21
Author: ncdanh2536-source <ncdanh2536@clc.fitus.edu.vn>
Date:   2026-11-13T20:05:10+07:00
    Integrate inventory CRUD APIs and tests
    6 files changed, 523 insertions(+)

commit 22d4229936dc805a1e9f87960f28b96a5da1d1f0
Merge: 781205ada5b914c99afd8bdd616f43e0aaec5978 f09571d20aba65fca87ee968cb4317c00c55d269
Author: ncdanh2536-source <ncdanh2536@clc.fitus.edu.vn>
Date:   2026-11-13T19:06:18+07:00
    Merge remote-tracking branch 'origin/feature/danh-edit-delete-items' into integration/inventory

    # Conflicts:
    #	.gitignore
    6 files changed, 525 insertions(+)

commit 781205ada5b914c99afd8bdd616f43e0aaec5978
Merge: 137189062e9634e543f59dfba7ffc9f09bbad40e 9b056cf6892410d1209af776b5b998ab7830ee90
Author: ncdanh2536-source <ncdanh2536@clc.fitus.edu.vn>
Date:   2026-11-13T19:01:24+07:00
    Merge remote-tracking branch 'origin/feature/thanh-add-edit-delete-items' into integration/inventory
    10 files changed, 1008 insertions(+)

commit 137189062e9634e543f59dfba7ffc9f09bbad40e
Merge: b8c1d65d607fc4daedcd73c5317e30b8ed7105b0 96fd6fb30b5b8d897c37e66e8539b8f1fe4dc55a
Author: ncdanh2536-source <ncdanh2536@clc.fitus.edu.vn>
Date:   2026-11-13T18:59:48+07:00
    Merge remote-tracking branch 'origin/feature/search-filter' into integration/inventory

    # Conflicts:
    #	.gitignore
    #	README.md
    15 files changed, 826 insertions(+)

commit f09571d20aba65fca87ee968cb4317c00c55d269
Author: ncdanh2536-source <ncdanh2536@clc.fitus.edu.vn>
Date:   2026-11-05T01:03:32+07:00
    Danh: Implement and test inventory edit and soft delete APIs
    6 files changed, 455 insertions(+)

```

### 2.6 Nguyễn Duy Luân — 25127092

**GitHub:** `luan-cpp`  
**Git author aliases:** `luan-cpp`  
**Feature:** Administration, Independent Verification, Results and Reconciliation  
**Total commits:** 37 (25 non-merge, 12 merge) | **Contribution:** 16.67%

**Contribution by stage**

- Proposal: Project topic formulation; assigned slide and presentation preparation.
- MVP: Search/filtering, database/schema synchronization, independent FCFS verifier, run/history APIs and migration to Groq.
- Phase 1: Admin review, verification and atomic approval, handover, metadata, token/commitment consistency, reconciliation and coordination with donation, recipient and allocation features.
- Phase 2: Admin and feedback, notices and explanations, reports and reconciliation, commitment lifecycle/cancellation, blocker fixes, provenance, scheduled receipt and consistency testing.

**Commit overview:** The 37 commits cover search/classification, database synchronization, verification, result APIs, admin workflows, reporting, commitment consistency, fixes and 12 PR merges.

**Why the commit count differs:** The history includes implementation, review-related fixes and a substantial number of PR merges; merges record integration, not exclusive ownership of the merged code.

**Git commit log — 37 commits**

```text
commit 0e78cbcd30c4615dc024c6f41919d92fc3f8d194
Merge: eaec389dce35138663c9e08d46a063f061d5eec0 93008214db6933ac9eb1218d043733641c82482f
Author: luan-cpp <duyluanvvv@gmail.com>
Date:   2026-12-03T23:35:57+07:00
    Merge pull request #20 from bunbocay/feature/phase2-g6-admin-feedback

    Feature/phase2 g6 admin feedback
    17 files changed, 8538 insertions(+), 21 deletions(-)

commit 93008214db6933ac9eb1218d043733641c82482f
Author: luan-cpp <duyluanvvv@gmail.com>
Date:   2026-12-03T23:33:32+07:00
    fix(g6): harden phase2 capture verification and scheduled receipt type check
    4 files changed, 243 insertions(+), 29 deletions(-)

commit f062649345e54fab94ca21eebba1cd6e5a6a8969
Author: luan-cpp <duyluanvvv@gmail.com>
Date:   2026-12-03T18:54:47+07:00
    fix(g6): resolve Round-2 review blockers R2-01..R2-04 and add acceptance suite
    12 files changed, 1339 insertions(+), 258 deletions(-)

commit 5a87659f9443926fcec724014f904095552f4dd3
Author: luan-cpp <duyluanvvv@gmail.com>
Date:   2026-12-03T14:31:33+07:00
    fix(g6): resolve Phase 2 review blockers G6-P0-01..05 and P1 items
    14 files changed, 2604 insertions(+), 901 deletions(-)

commit f1f5c515c71ea9c4638d099cec777c0cef29ccfd
Merge: b5f676a1f588141966816183dc00c423c54a8860 eaec389dce35138663c9e08d46a063f061d5eec0
Author: luan-cpp <duyluanvvv@gmail.com>
Date:   2026-12-03T08:06:36+07:00
    Merge remote-tracking branch 'origin/feature/phase2-foundation-rc0' into feature/phase2-g6-admin-feedback
    16 files changed, 3150 insertions(+), 16 deletions(-)

commit eaec389dce35138663c9e08d46a063f061d5eec0
Merge: b3b71ec049e8c4bc4ab5054819123f743addbfd1 88f1fd6280c0d3ad1b37253285e49ca294faa042
Author: luan-cpp <duyluanvvv@gmail.com>
Date:   2026-12-03T07:57:46+07:00
    Merge pull request #19 from bunbocay/feature/phase2-g5-allocation

    Feature/phase2 g5 allocation
    16 files changed, 3150 insertions(+), 16 deletions(-)

commit b5f676a1f588141966816183dc00c423c54a8860
Author: luan-cpp <duyluanvvv@gmail.com>
Date:   2026-12-02T21:35:28+07:00
    feat(phase2-g6): implement admin and feedback
    13 files changed, 5534 insertions(+), 15 deletions(-)

commit bf507544dcd8b21b6082533cb030fda5b5a31edf
Merge: 0bff5f0d5b7cb8623cb6d151a02a182dbe7e151d 4c404e1aa40b54007a0e2cc709bfc77b56290246
Author: luan-cpp <duyluanvvv@gmail.com>
Date:   2026-11-29T01:44:41+07:00
    Merge pull request #15 from bunbocay/fix/v3-phase1-closeout

    fix(v3): five-group hardening and phase 1 G2-G6 integration closeout
    29 files changed, 1063 insertions(+), 122 deletions(-)

commit 46737b49d2f29bec8d4b21cc18d4d68ed7363419
Merge: ccaa1cdefef0272c231a662cfaeaf358167050b3 d1fdb4e8ac75b7c43e4c042d27fd0d3fefc9cad1
Author: luan-cpp <duyluanvvv@gmail.com>
Date:   2026-11-27T23:46:27+07:00
    Merge pull request #13 from bunbocay/fix/v3-four-groups-rc1

    fix(v3): integrate and harden G2/G4/G5/G6 (RC1)
    25 files changed, 1082 insertions(+), 285 deletions(-)

commit ccaa1cdefef0272c231a662cfaeaf358167050b3
Author: luan-cpp <duyluanvvv@gmail.com>
Date:   2026-11-27T22:09:40+07:00
    chore(security): stop tracking .env and sanitize .env.example
    2 files changed, 1 insertion(+), 8 deletions(-)

commit 333effd71d809aef2046a256a078ed84eebff3b4
Author: luan-cpp <duyluanvvv@gmail.com>
Date:   2026-11-27T20:08:39+07:00
    fix(v3): fix at the api key
    2 files changed, 1 insertion(+), 8 deletions(-)

commit 253eaea5ffa72631fd85f3a464d3c47cd73b4901
Author: luan-cpp <duyluanvvv@gmail.com>
Date:   2026-11-27T19:55:23+07:00
    fix(v3): resolve post-merge integration issues
    12 files changed, 240 insertions(+), 31 deletions(-)

commit b166718faedcb5bd2457bb997b28027c304525d2
Merge: 7e01232122054372614d447b3e94dadc0f25e038 9797dda0ec04f327b73cc63b377baf1e31fbf5b6
Author: luan-cpp <duyluanvvv@gmail.com>
Date:   2026-11-27T19:22:17+07:00
    Merge pull request #12 from bunbocay/feature/v3-g2-ai

    Feature/v3 g2 ai
    15 files changed, 2373 insertions(+), 12 deletions(-)

commit 7e01232122054372614d447b3e94dadc0f25e038
Merge: c2bc0a92fe4591b32b873c4dab71fe09b785aa49 88539b23f53d7f661c8c15cdc7efcd51b59efe6d
Author: luan-cpp <duyluanvvv@gmail.com>
Date:   2026-11-27T18:57:12+07:00
    Merge pull request #7 from bunbocay/feature/v3-g6-admin

    feat(g6): implement admin reviews, verifier, atomic approval, handover, and reconciliation
    16 files changed, 9111 insertions(+), 28 deletions(-)

commit 88539b23f53d7f661c8c15cdc7efcd51b59efe6d
Author: luan-cpp <duyluanvvv@gmail.com>
Date:   2026-11-27T15:04:28+07:00
    fix(v3-g6): require Pillow for image decode and fail closed when unavailable
    3 files changed, 80 insertions(+), 19 deletions(-)

commit 464eabde9cd991f3963159f2b2a47e31659cb3e5
Author: luan-cpp <duyluanvvv@gmail.com>
Date:   2026-11-27T14:26:45+07:00
    fix(v3-g6): enforce strict RC1 provenance, live catalog/image checks, and fail-closed G3 wiring
    9 files changed, 1773 insertions(+), 743 deletions(-)

commit 0759e96aa9eccdb78031b9b64f1562cc369bf886
Author: luan-cpp <duyluanvvv@gmail.com>
Date:   2026-11-27T08:40:42+07:00
    fix(g6): enforce active policy_version, config/catalog/batch hashes, on-disk image check, blocked-lot handover guard, and wire real G4 port
    9 files changed, 630 insertions(+), 142 deletions(-)

commit 94330a9e076f3904f7f0ce1f6765f2c4695795b9
Merge: 05ed3a304639225e489260de263dc4ab89acd4d9 00ec7a0155dd2af9b659a6bf006a6c8ca4242548
Author: luan-cpp <duyluanvvv@gmail.com>
Date:   2026-11-27T07:30:50+07:00
    Merge remote-tracking branch 'origin/integration/v3' into feature/v3-g6-admin
    10 files changed, 3522 insertions(+), 22 deletions(-)

commit 00ec7a0155dd2af9b659a6bf006a6c8ca4242548
Merge: 13a1612745229a9440116f6469d6fe1dd872117f 050b5401338cd337cea368458d714af331521a2b
Author: luan-cpp <duyluanvvv@gmail.com>
Date:   2026-11-27T00:20:36+07:00
    Merge pull request #10 from bunbocay/feature/v3-g4-recipient

    Feature/v3 g4 recipient
    10 files changed, 3522 insertions(+), 22 deletions(-)

commit 05ed3a304639225e489260de263dc4ab89acd4d9
Author: luan-cpp <duyluanvvv@gmail.com>
Date:   2026-11-26T23:54:29+07:00
    test(g6): add real G5-to-G6 API approval integration tests for A/B/C, FIFO hash, empty graph, and batch guard
    1 file changed, 185 insertions(+)

commit b47f9779afd95eb51dd27c970a49cc681a08ae92
Merge: 02545d439e5c8df49d044d9de544d3270a99a6f3 13a1612745229a9440116f6469d6fe1dd872117f
Author: luan-cpp <duyluanvvv@gmail.com>
Date:   2026-11-26T23:43:40+07:00
    Merge remote-tracking branch 'origin/integration/v3' into feature/v3-g6-admin
    16 files changed, 1418 insertions(+), 16 deletions(-)

commit 02545d439e5c8df49d044d9de544d3270a99a6f3
Author: luan-cpp <duyluanvvv@gmail.com>
Date:   2026-11-26T23:42:21+07:00
    fix(g6): align G5 metadata, G4 release_tokens unit, port error mapping, and admin/results UI
    6 files changed, 787 insertions(+), 151 deletions(-)

commit f75e9013188c00b4eb4aa28b6e7a0054a47bb4b3
Author: luan-cpp <duyluanvvv@gmail.com>
Date:   2026-11-26T12:30:06+07:00
    fix(g6): enforce exact token hold, strict metadata, independent A/B/C verification, and reconciliation
    8 files changed, 2221 insertions(+), 813 deletions(-)

commit 747a2c94370da12f5c1bfc9f05efe2ec9fc013e7
Author: luan-cpp <duyluanvvv@gmail.com>
Date:   2026-11-25T21:43:36+07:00
    chore(g6): untrack Group03/.DS_Store
    1 file changed, 0 insertions(+), 0 deletions(-)

commit 890192aa7031b1704ba7efcd02943097f294eb62
Author: luan-cpp <duyluanvvv@gmail.com>
Date:   2026-11-25T21:40:08+07:00
    fix(g6): enforce exact token hold/settlement, cancel modes, active catalog, and reconciliation
    11 files changed, 1405 insertions(+), 322 deletions(-)

commit f592e214fcc3e12713721bafa7b7b817d2495cf5
Author: luan-cpp <duyluanvvv@gmail.com>
Date:   2026-11-25T20:08:32+07:00
    feat(g6): implement admin reviews, verifier, atomic approval, handover, and reconciliation
    12 files changed, 4220 insertions(+), 28 deletions(-)

commit b460ea72c84200b066991757c16c03a7240a5e6b
Author: luan-cpp <duyluanvvv@gmail.com>
Date:   2026-11-24T23:33:35+07:00
    feat(ai): switch AI service provider to Groq
    2 files changed, 17 insertions(+), 16 deletions(-)

commit a025fadece93277bb4c51ce06c75b397252f43b9
Merge: 4c2b41798775c11e07558222c78033424a4bce81 e3575f67537d76d9fc110e072c0162775922e1db
Author: luan-cpp <duyluanvvv@gmail.com>
Date:   2026-11-19T22:31:30+07:00
    Merge pull request #3 from bunbocay/feature/recipient

    Feature/recipient
    3 files changed, 445 insertions(+)

commit e3575f67537d76d9fc110e072c0162775922e1db
Merge: 1044a6a3581e6bc4a6da6123c68a94cbacca594a 4c2b41798775c11e07558222c78033424a4bce81
Author: luan-cpp <duyluanvvv@gmail.com>
Date:   2026-11-19T22:30:21+07:00
    Merge branch 'integration/mvp' into feature/recipient
    5 files changed, 1196 insertions(+), 1 deletion(-)

commit ad99caff4c6ba3a4c3e3e7d6fae80fe530814df0
Author: luan-cpp <duyluanvvv@gmail.com>
Date:   2026-11-17T20:07:36+07:00
    fix(tv4): enforce independent FCFS priority and lot order in verifier with regression tests
    3 files changed, 230 insertions(+), 12 deletions(-)

commit a16665393af88e4d15e1b365d5e3d81c6cf0aad8
Author: luan-cpp <duyluanvvv@gmail.com>
Date:   2026-11-17T18:46:06+07:00
    feat(tv4): Luan - implement independent allocation verifier, run/history APIs and tests
    5 files changed, 978 insertions(+), 1 deletion(-)

commit 96fd6fb30b5b8d897c37e66e8539b8f1fe4dc55a
Author: luan-cpp <duyluanvvv@gmail.com>
Date:   2026-11-10T11:54:33+07:00
    refactor: Luan - sync schema to app/db, seed db and pass all unitests
    2 files changed, 56 insertions(+), 42 deletions(-)

commit 367f996cd755cfe495b4564b84c639ff10c2dcbd
Author: luan-cpp <duyluanvvv@gmail.com>
Date:   2026-11-06T15:04:27+07:00
    fix(frontend): Luan - fix static path for app.js in index.html
    1 file changed, 1 insertion(+), 1 deletion(-)

commit fa3df749bd43a0de37f61879aaebdaa14275d0e1
Author: luan-cpp <duyluanvvv@gmail.com>
Date:   2026-11-06T08:36:12+07:00
    refactor(db): Luan - synchronize inventory.db and schema.sql with team standards
    6 files changed, 224 insertions(+), 105 deletions(-)

commit 590919013034eb553a9c4b7966715ea008fa9293
Author: luan-cpp <duyluanvvv@gmail.com>
Date:   2026-11-05T20:54:35+07:00
    Luân : Finalizing search and categorization feature, as well as the instructional the documentation
    12 files changed, 691 insertions(+)

commit b8c1d65d607fc4daedcd73c5317e30b8ed7105b0
Author: luan-cpp <duyluanvvv@gmail.com>
Date:   2026-10-22T22:59:08+07:00
    Remove contributions.md
    1 file changed, 16 deletions(-)

commit 473cf21ef4f160e97439c913fea87d6a55c24b66
Author: luan-cpp <duyluanvvv@gmail.com>
Date:   2026-10-22T19:46:03+07:00
    Create contributions.md

    Add weekly contributions report by luan-cpp
    1 file changed, 16 insertions(+)

```

## 3. Verification and Reproduction Notes

Sources: the team's previous complete English Git Commit Log, Git Bundle, verified hash lists, and assigned video list. The contribution summaries also retain the documented proposal assignments and the team's clarification about joint system testing. These summaries describe responsibilities and recorded changes; they do not claim that every assigned task or test result was independently observed. AI usage is declared separately.

Verification for this condensed edition: the bundle was imported into a separate local repository. Its 202 reachable hashes match both supplied hash lists and all 202 entries in the previous report. The original commit messages were compared directly with the Git objects; line endings were normalized for the Markdown presentation. Author attribution and merge counts were independently checked. The earlier report records successful bundle and repository integrity verification.

Reference commands for reproducing the history statistics from the collected repository (including recovered refs):

```bash
git rev-list --branches --remotes --tags --count
git rev-list --branches --remotes --tags --no-merges --count
git rev-list --branches --remotes --tags --merges --count
git shortlog -sne --branches --remotes --tags
git log --branches --remotes --tags --format=fuller --date=iso-strict --stat --summary
```

The compact log is the complete commit inventory, not a full patch dump. The detailed original log and private Git Bundle are retained as supporting evidence. Do not publish the bundle or unreviewed historical patches, because old repository history may contain credentials. The report represents the recorded snapshot; if new commits are made after the recorded main commit, update the history and statistics before submission.
