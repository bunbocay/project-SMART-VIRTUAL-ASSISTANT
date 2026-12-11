# F6U V3 – G2/G4/G5/G6 integration candidate RC1

Base archive: `ccaa1cdefef0272c231a662cfaeaf358167050b3` (integration/v3, supplied by the group). This is an integration candidate, not a production release or a declaration that all six modules are accepted. Source of requirements: Phase 1 Implementation Handbook (10_TASKS/G2, G4, G5, G6), Unified Supplement, previous group reviews and current V3 contracts. Pending ADRs are not approved by this patch.

## Scope and invariants

- Donor and Recipient are individuals; Admin is separate. Requests and donations contain multiple independent lines, not predefined bundles. Only approved supply and eligible remaining demand enter G5. AI draft does not create, submit or approve a form. Donor AI does not replace Admin review; Recipient PASS requires valid assessment and deterministic business guards.
- Preserve catalog IDs, category/subtype/attribute definitions, contracts, ports, schema, token cost and quota settings, G5 A/B/C, metrics E/F/G/J, alpha, snapshots, scheduler, G6 independent verifier and results/commitment settlement. No production policy activated by this patch. Default DRAFT remains DRAFT.
- No real key, .env, database, generated uploads or dependency environment is part of the patch.

## Changes by group

### G2
- Catalog API uses DB active status and verifies seed consistency; rechecks after provider parsing. Catalog seed is unchanged. Exact identity and explicit attributes are preferred; similarity is only a suggestion, not a compatibility decision.
- `intake_text.py`: conservative deterministic extraction of multiple independent lines, quantity and measure separation, subtype and attribute evidence, ambiguous/unsupported inputs, negated condition. No automatic guessing of donation quantity/subtype/condition. For request, unspecified subtype is null and the existing USABLE default remains as documented. Unknown language can need manual clarification. This is not a universal natural-language grammar.
- AI parse validates the actual V3 model, checks explicit known lines against deterministic extraction, and asks for clarification if a READY response drops known information. Provider prompt includes catalog attribute schemas. Never persists automatically. Strict JSON rejects duplicate keys, nonfinite numbers and malformed assessment fields. PASS cannot contain flags. Missing/invalid provider output does not become PASS. SDK retry is bounded; no hidden SDK retry multiplier; no raw exception detail in logs.
- Image assessment validates the actual image decoder before transmission and fails closed for incomplete batches; temporary transport resource safeguards (10 files/15 MiB total, 5 MiB/file) are engineering limits, not newly approved donation policy. Larger batches need manual review. G3 must still own consent, image paths/revision and durable storage. G6 owns final evidence verification. No physical quality certification.
- Offline benchmark expands to 43 synthetic cases, including five full-line checks; remaining cases are primarily first item/status checks. Not Groq accuracy or representative real-world evaluation.

### G4
- Default Recipient router constructs real G2 service per request. G4 independently validates assessment structure; invalid output becomes UNAVAILABLE/NEEDS_REVIEW instead of APPROVED. Token and request lifecycle retained; no new quota or token pricing decision.
- Recipient/queue frontend uses safe DOM, current catalog controls and provisional session key shared with current standalone views. AI READY can populate editable multi-item draft, not save/submit/hold automatically. No use of missing G1 shared assets.

### G5
- Core allocation_engine, compatibility, metrics, snapshot, allocation_service, reporting, scheduler, benchmark preserved. Demo only creates missing parent folder.
- Standalone Admin allocation screen uses `items/requests` and `results[]`; displays three strategies with metrics and per-type units, shortage and proposal lines. Compare is read-only; creating run is separate explicit action and does not create commitments. G6 is still the approver. G1 will integrate final layout/session later.

### G6
- Core review, verification and result services unchanged. Two additive Admin-only read-only endpoints: `/api/v3/admin/reviews/{kind}/{form_id}/assessment` returns current-revision assessment (donations/requests); `/api/v3/admin/reconciliation` exposes existing reconciliation report. No existing response model changed. Review with G1/G3/G6 owners before final integration.
- Admin screen shows current assessment and uses authenticated existing G3 image endpoint. Evidence is not a replacement for backend guard. Reconciliation visible; standalone views use same provisional session key. Missing G3 stays fail closed; no new production adapter bypass.

## Regression strategy

Retained existing tests. Six cleanup regressions restored. Existing G2 fake image fixtures changed from signature-only bytes to actual decoded PNG because passing malformed bytes is not valid behavior; assertions on AI behavior retained. One old parser retry input now explicitly specifies subtype to honor no-guess requirement. Added `test_v3_four_group_integration.py` including mock provider malformed outputs, real API/SQLite lifecycle, 36 allocation/verifier combinations, four weighted cancellation modes, catalog drift/active, offline parser, image validation, SDK retry and safe DOM. Test fixture activation and synthetic quotas are not policy approvals.

## Remaining acceptance gates

- Real Groq text and vision with configured model and legitimate consent, evaluation on real labeled data, network error/limits and quota policy; no credentials shared or required for automated tests.
- G1 real browser HTTP end-to-end, final auth/session/navigation/UX and accessibility; current pages are standalone functional integration candidates, not final UI. G1 owns session/security ADR10.
- G3 latest implementation, photo consent, upload decoder/path handling, stock and provider composition via `get_donation_ai()` → `V3AIService`; do not merge historical G3 blindly. G3 still absent from base; no G3 implementation added in this patch. A separate probe may exercise an older G3 snapshot; not G3 acceptance.
- Shared ADRs for monthly token/family caps, policy versions, operators, timing, expiry and cancellation semantics; no activation without team approval. Test uses explicit fixture activation only.
- Python 3.12 clean install on group Mac, actual remote HEAD, migration on existing data, scheduler operation under chosen deployment and final six-group acceptance still need verification. Do not assume zero bugs. Review additive endpoints and provisional transport guards with owners.

## Local reproduction

From donation-web, in project .venv: `python -m pytest -q tests tests_v3`. No key required; unset GROQ_API_KEY for offline run. Benchmark: `python -c 'from app.v3.g2_benchmark import run_offline_benchmark; print(run_offline_benchmark())'`. For local browser: `python -m uvicorn main:app --host 127.0.0.1 --port 8000` then open `http://127.0.0.1:8000/`. Use a disposable local DB and existing project setup in START_HERE_V3.md. Do not activate policy in shared DB just to demo. No real key in Git.
