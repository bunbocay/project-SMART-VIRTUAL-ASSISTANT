# Acceptance gate — Phase 2 RC0 → RC1 → integration

This is a plan, not claimed completed implementation. Separate measured result, acceptance and estimate. RC0 foundation tests inspect DDL/DTO/alias consistency, not browser/live AI or business service integration. Preserve 793 regression tests. Report's 42 component checks are historical; reproduce independently where source/log available, do not add counts with overlapping suites. New features require actual test evidence.

| Gate | Owner/reviewer | Required evidence |
|---|---|---|
| A0 Baseline | Leader + integration reviewer | exact manifest, no existing files changed by foundation, branch from verified integration/v3, full regression log |
| A1 Contract freeze | G1–G6 | D2-01–12 signed; schema/API/metadata version; data dictionary; no unapproved type/range/threshold/AI quota |
| A2 Migration | Integrator + G3/G5/G6 | SQLite backup copy, nonempty old DB and fresh V4, FK/integrity, preserve row counts AND values, no fake count, no expired/blocked/wrong stock admitted, rollback, version check, legacy policy, old snapshots preserved |
| A3 Catalog/AI | G2 + G5/G3/G4 | exact/collision/ambiguity/negative context; 26 labeled examples (18/19 valid, 0 false confirm expected); independent dataset; 34 type rules/labels; no stale/unsafe; AI limit/fallback/no quota bypass; mock and live separated |
| A4 UI | G1 + each owner | browser walkthrough three roles, responsive, close/cancel/retry/error, language, dynamic fields, preview, no raw technical code/PII |
| A5 Intake | G3/G6 + G5 | 10→8 count/approve, no stock before count, overcount/overapprove denied, zero/stale/wrong role/replay/rollback, valid legacy policy, search owner/privacy |
| A6 Demand | G4 + G6 | token/family cap/current period/carry-over, concurrent submit, auto review conditions, partial receive/cancel, wrong owner, no AI point coupling |
| A7 Allocation | G5 + G6 | actual snapshot same 7 edges S-01, A9 B10 C10, 15 alpha reference match, no invalid proposal, new field constraints, C recovery, stale run, scheduler |
| A8 Feedback | G6 + G3/G4 | durable events and correct owner, 23 unique notices report subset, replay/dedup/recovery, no identities, 7 reasons, unsupported hypotheses not asserted |
| A9 Reports | G6 + G5 | exact stock/token reconciliation, blocked/withdrawn/cancelled edge cases, ratios/zero, CSV/JSON same frozen capture, alert thresholds signed, no penalties |
| A10 Full integrated | All | run new and old tests; web Donor→Admin→Recipient→batch→verify/approve→ready→receive/cancel→notices/report; live text/vision Groq separately; scheduler actual slot; migration & restore rehearsal; privacy/auth negative tests; no API keys/logs/db/private images in git |

## Test matrix examples to add at implementation (not passed by RC0)
- G1: close busy→failure→can close, backdrop/Esc focus, role navigation, network abort, stale dynamic form, error paths localized, count form readonly fields, quota/notice empty state.
- G2: cục gôm, cục tẩy, cuốn tập, mì ăn liền, bút mực bi, vở ô ly, ba lô học sinh, cặp đi học; tap/vo/bì ambiguity, tập thể dục/viết bài/unsupported; case/Unicode/word-boundary, mixed descriptions, quantity/size context, actual provider 429, provider invalid JSON, retry and in-flight global limits. Independent test examples not used to build alias.
- G3: count0/8/11, future/invalid UTC, wrong actor/state/line, old revision, exact and conflicting event replay, row removed, duplicate concurrent counts, approval before count/review, approved less than count, multi-lot sum, invalid photo, no false inventory on failure.
- G4: direct API hidden fields, negative/excess qty, token/family limit, cost lock, concurrent holds, unresolved hold next month, manual submit while AI unavailable, partial receive/cancel four reasons, same event replay and wrong owner.
- G5: 19/20/21 L min capacity, size range signed supply vs demand intersection, same family but distinct IDs, unsafe/missing attr, catalog drift, snapshot stale, legacy gate, zero edges, scarcity, alpha sweep, solver failure/recovery, independent verifier reject altered quantity/metadata.
- G6: count notice owner, READY before RECEIVED, two owner receipts, repeated read, duplicate events after restart, missing source notice rejected, partial receive/cancel, wrong owner, no leaking details, reason evidence incomplete, no demand/no supply/incompatible/competition/awaiting/fulfilled, alert boundary 25%/age/min sample, zero denom, CSV/JSON no formula injection or identities.

## Handover convention
For each gate owner: commit hash, file changes, contract version, dataset/fixture, command, expected/actual, pass/fail count, warnings and limitations, screenshots/browser logs where applicable. Reviewer verifies actual source/tests and documents acceptance separately. Do not write “100% complete” based on tests alone. Only one integration owner may change shared schema, after approval. No production keys/secrets/private images/real user DB in evidence. Keep test policy explicitly isolated, not production claims.
