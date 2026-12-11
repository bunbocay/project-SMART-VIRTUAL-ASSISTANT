# Shared Data & Database Contract (RC0)

## Existing V3 — preserve every field and table
`app/v3/schema.sql`, `contracts.py`, `catalog.py` là định nghĩa chính thức Phase 1. `OPENAPI_PHASE1_BASELINE.json` chụp 42 paths; `baseline_catalog.json` chụp đúng 34 types. Không đổi tên/kiểu/canonical/enum/timestamp/token cost. Cấu trúc sau dùng chính dữ liệu V3, không nhân đôi table:
| Domain | Existing source | Phase 2 relationship |
|---|---|---|
| Identity | users, sessions | role/owner server-derived, never client-selected ADMIN |
| Catalog | item_types, settings | seed fingerprint unchanged; overlay/labels external read-only metadata |
| Donor | donation_forms, donation_lines, donation_images | count associated with donation ID, line ID, revision, snapshot |
| Recipient | request_forms, request_lines | same requirements/token_cost locked, no raw AI cost |
| Assess/review | ai_assessments, review_records | same revision checks, provenance, no bypass |
| Supply | inventory_lots, v_inventory_quantities | count guard for new approvals; legacy flag separately |
| Demand | v_request_quantities | no new queue table |
| Allocation | allocation_runs, allocation_lines, commitments, v_commitment_quantities | reuse same run metadata/snapshot/graph/verifier |
| Events | token_events, v_token_held, handover_events, audit_events | reuse for feedback/report; immutable ledger |

## New definitions (SQLite, all prefixed p2_)
DDL in `app/v3/phase2/schema.sql`. New DB version 4 PREPARED only. SQL constraints are defense-in-depth; services must still authenticate, validate, use transaction and protect scope.

### p2_meta / p2_legacy_lots
- `p2_meta`: id=1, contract_version, state PREPARED/ACTIVE, prepared_at UTC, legacy_lot_policy nullable (GRANDFATHER/REVERIFY). No code activates now. Future startup must require version 4, state ACTIVE, signed policy, migration/catalog integrity.
- `p2_legacy_lots`: lot_id FK inventory_lots, captured_at UTC. All existing lots captured, zero new count events. Existing commitments remain legally represented; whether free stock can enter new snapshots must be signed off. Never invent an intake record or adjust balances to migrate.

### p2_intake_counts
| Field | Type/semantics |
|---|---|
| id | INTEGER PK server-generated |
| donation_id | INTEGER FK donation_forms, server from route |
| donation_line_id | INTEGER historical ID; deliberately NOT FK to mutable live donation_lines, since revision can remove/reuse line IDs; insert/approve trigger verifies form+line+revision+type |
| item_type_id | TEXT FK item_types, snapshot from live line |
| subtype | TEXT current approved candidate subtype |
| line_snapshot_json | JSON object server-captured from live DonationLineOut canonical fields incl quantity, condition, attributes, expiry, line_order; never trust caller or include image bytes |
| revision | INTEGER positive, equals live form revision |
| declared_quantity | INTEGER positive server-captured from donation_lines.quantity |
| counted_quantity | INTEGER 0..declared, one count per form+line+revision |
| checked_by | INTEGER FK users, active ADMIN from auth |
| received_at | UTC ISO-8601 Z, physical count time from Admin |
| recorded_at | UTC ISO-8601 Z generated server-side; received_at <= recorded_at, not future |
| event_key | TEXT 1..100 globally unique among count operations; same key+actor+form+line+revision+count+received_at+note -> replay original result; conflicting reuse 409 |
| note | TEXT <=500; plain text, internal Admin notes (do not expose to owner) |

State: count only PENDING_REVIEW after existing submit/assessment. Zero count is valid, no new stock. Count independent of existing approval transaction (count record survives later review rejection). Final APPROVED requires all current lines have current revision count (including 0), approved per line <= count <= declared. Review service already updates approved_quantity/status then calls create_approved_lots in same transaction; extend precheck and DB guards. Multiple lots per line summed; no extra stock. Existing image evidence and expiry/safety requirements still apply. Count != approval. Replay check before state/revision rejection for exact prior operation, returns original data not new write; other Admin replay policy require matching actor. When revised, prior count does not apply. Correcting an erroneous count in same revision is blocked by design until D2-06 agreed. Draft edit that deletes line preserves historical count, with snapshot. Services must reject mutation of approved source/count history. No change existing `DonationReviewIn`; count separate endpoint, final approval still POST existing review route.

### p2_notices
id PK, user_id FK owner, event_key deterministic `SOURCE_KIND:source_id`, type enum in DTO, source_kind INTAKE/REVIEW/HANDOVER/ALLOCATION, source_id integer (conditional FK guarded by trigger), optional item_type_id FK, quantity nonnegative/null, message sanitized text <=1000, created_at, read_at nullable. UNIQUE(user_id,event_key,type). source IDs: intake count ID; review_records.id; handover_events.id; commitments.id (not run id). Trigger checks real source and actual owner. `read_at` may only change null→timestamp, replay read returns existing. No deletes or cross-owner UI. Generate after business commit, from durable events via deterministic idempotent projection/retry (no in-memory-only hook). For projection failure, business write remains committed; next pull/backfill scan retries. Prevent pre-commit visibility; never claim receipt on proposal. No counterpart name/contact, raw notes, prompt or photos. Do not retroactively spam historical events; choose cutover at activation and explicit backfill procedure. Report fixture 23 notices =5 count+6 READY+6 donor receipt+6 recipient receipt; extra review/approval notices separate accepted scope D2-10. Recipients see review/approval/readiness/cancel/receipt per rule; donor see count/review/receipt/cancel; every notice derives from persisted source.

### p2_ai_operations / p2_ai_attempts (optional extension, no quota enabled)
`p2_ai_operations`: id PK; user_id auth owner (for assessment derive form owner); operation_key unique per owner; task DRAFT_DONATION/DRAFT_REQUEST/ASSESS_DONATION/ASSESS_REQUEST; payload_hmac 64 hex digest generated with server-side separate secret (not raw prompt or plain SHA of sensitive text); period_local YYYY-MM-DD VN; status RESERVED/SUCCEEDED/FAILED/LIMITED/OFFLINE/UNKNOWN; draft_slot 0/1 (only draft); created_at UTC, finished_at nullable. Stable operation key for one user click or one form revision/assessment attempt. No raw AI result stored here, keep existing ai_assessments. Duplicate identical in-flight 409; completed replay 409 ALREADY_PROCESSED and frontend retains draft; no repeat charge/call. Conflict payload same key 409. Assessments keep existing revision and retry checks.
`p2_ai_attempts`: id PK, operation_id FK, attempt_no positive unique within operation, model, reserved_tokens >=0 estimate, status RESERVED/SUCCEEDED/FAILED/RATE_LIMITED/UNKNOWN, prompt_tokens/completion_tokens nullable pair (actual usage response), started_at, finished_at, error_code sanitized. One attempt per actual provider call, including retry; offline call no provider attempt. Null usage = unknown, not zero, retain conservative reservation until policy resolution; no fabricated usage. Do not expose logs/prompt/hash to normal user. All business token_events unchanged. Limit decisions and reconciliation atomic `BEGIN IMMEDIATE`, network call outside write lock. Optional limits per model from configured verified console, no invented plan quotas. Policy status DRAFT; no actual blocking/usage logging implemented in RC0.

## Derived read-only data (no duplicate authoritative counters)
- ReasonOut + ReasonEvidence computed from snapshot/graph, commitments and current state. Retain `run_id` (optional), evaluated_at, source CURRENT_STATE/RUN_SNAPSHOT, evidence_complete, observed quantities/edge counts/missing fields. Owner response omits evidence from other accounts. No data write or policy change by reasons.
- Reports select cohort by lot creation/approval time in requested half-open UTC window; capture as_of in one read transaction. Current-state report of selected cohort, NOT historical reconstruction as-of past timestamp. Separate source unit per canonical ID; do not sum heterogeneous quantity. approved = available eligible + blocked_free + reserved + received + withdrawn. Compute available via same live eligibility policy/snapshot; blocked_free includes unallocated physically free but blocked/ineligible stock. committed_net=reserved+received (proposal D2-08). Received/approved and received/committed separate; if denominator zero use null (UI Không áp dụng); do not infer fraud. For alert use eligible/cohort policy and age at capture; report experimental thresholds not automatically active.
- No mutable `reports` or `reasons` tables needed; GET is read-only. JSON and CSV use same report builder, same capture per request; two separate requests can differ if DB changes. Test equivalence with frozen state/cutoff. CSV contract below; no CSV formula injection on text.

## Integration / versioning
1. Run `phase2_prepare_db.py` on stopped DB COPY. It preserves all existing schema objects and rows, records existing lots as legacy, sets version4. Re-running refuses target exists or version!=3. Restore original file/backup on failure; never downgrade PRAGMA. Fresh V4 bootstrap must run V3 DDL + seed + new DDL in reviewed unified initializer; existing initialize stays unchanged now.
2. G2 keeps alias metadata separate from seed; fingerprint/DB sync remains intact. If any true type/attribute shape/cost changes, migration must version catalog, preserve old `definition_json` meaning, metadata and locked costs; verifier on historical runs must not reinterpret under new rules. New pending data validate with signed rules; old data recheck policy before eligible; no blanket rewriting.
3. Integration owner implements and tests startup guard ACTIVE + sign-off, migration, seed, new router and service checks. Do not remove existing triggers/guards to make new tests pass. Old `/api/v3/...` routes must obey Phase 2 count/AI constraints after activation, no bypass by compatibility endpoint. Use same database and upload path for web/scheduler. Review activation checklist before switch.
