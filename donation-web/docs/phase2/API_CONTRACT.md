# API contract — Phase 2 RC0, not mounted

Base API `/api/v3` unchanged; exact baseline OpenAPI in `OPENAPI_PHASE1_BASELINE.json`. New endpoints proposed under `/api/v3/phase2`; schema in `app/v3/phase2/contracts.py` and generated `OPENAPI_PHASE2.json`. No production routes currently registered. Existing auth bearer token remains; roles server-derived. No actor_id/owner_id from user on mutations. All timestamps UTC ISO 8601 Z, local day Asia/Ho_Chi_Minh for quota. IDs positive integer, offset≥0, limit 1..100 default50. Unknown fields rejected by DTO. New endpoints use errors `{ "detail": {"code":"REVISION_MISMATCH","message":"Phiếu đã thay đổi. Vui lòng tải lại.","field_paths":["revision"]} }`; existing API error shapes stay compatible; UI handles both. 401 session invalid, 403 wrong role, 404 missing/not-owned (avoid enumeration), 409 conflict/stale/duplicate, 422 invalid values, 429 local rate limit, 503 dependency unavailable. No traceback, prompt, secret or technical keys in human display. `field_paths` for UI mapping only.

| Method + path (prefix /api/v3/phase2) | Role | Body/query → response | Owner |
|---|---|---|---|
| GET /catalog/presentation | public same as catalog | labels, display groups, conditional rules and signed ranges/null, versions, policy status | G2/G1 |
| GET /admin/donations/search | Admin | q (display name/username/ID string), donor_id, item_type_id, status, from_utc/to_utc, limit/offset → DonationSearchOut | G3/G6 |
| GET /admin/donations/{form_id}/intake | Admin | → IntakeFormOut all current lines | G3 |
| POST /admin/donations/{form_id}/lines/{line_id}/count | Admin | IntakeCountIn → IntakeCountOut, 200 on valid new or exact replay | G3/G6 |
| GET /donations/{form_id}/intake | Donor owner | → OwnerIntakeOut, no internal note/actor | G3 |
| GET /notices | Donor/Recipient | unread_only, limit/offset → NoticePage | G6 |
| POST /notices/{notice_id}/read | owner | no body → NoticeOut, replay returns same read_at | G6 |
| GET /me/reasons | owner | item_type_id, limit/offset → OwnerReasonPage | G6/G4/G3 |
| GET /admin/reasons | Admin | run_id, entity_kind, item_type_id, limit/offset → ReasonPage | G6/G5 |
| GET /admin/reports | Admin | required from_utc/to_utc, optional item_type_id → ReportOut | G6 |
| GET /admin/reports/export | Admin | same query, format csv/json → downloadable CSV/JSON | G6 |
| POST /ai/parse | Donor/Recipient | AIDraftPhase2In(mode,text,operation_key) → AIDraftPhase2Out | G2 |
| GET /ai/allowance | Donor/Recipient | → AIAllowanceOut (local day) | G2 |
| GET /admin/ai/usage | Admin | period_local optional defaults today VN → AIUsageOut | G2/G6 |

Search with parameterized queries, stable ORDER BY created_at DESC,id DESC; `q` exact ID when numeric or escaped substring for username/display_name; no SQL wildcard injection, no cross-user access. `status` must valid DonationOut enum, `item_type_id` known; dates optional paired and UTC, `from<to`. Report date window required half-open, max window chosen and documented by integration PR (reject invalid or excessive request, don't quietly truncate). Admin read only. Notices order id DESC, owner filter always before pagination; unread_count total for owner, not page; reason order stable entity kind/id; no other owner's evidence. API owner reasons only current owner's donation lots or request lines; text explain no demand/no supply/mismatch/competition/confirmation/unknown, no identities or hidden data. Owner sees counted null if legacy/no count, zero iff actual zero. Admin count requires exact line in current form. New endpoint accepts `event_key`, `revision`, `counted_quantity`, `received_at`, `note`; derive all else, ensure recorded_at server UTC and exact replay. For review existing `POST /api/v3/admin/reviews/donations/{form_id}` still accepts DonationReviewIn. Add count gate in service plus schema guard; no new approval API or duplicate owner workflow.

Example count:
```json
{"event_key":"count-10-1-r1","revision":1,"counted_quantity":8,"received_at":"2026-12-02T05:00:00Z","note":"Kiểm đếm tại điểm tiếp nhận"}
```
Return CountOut `id`, `donation_id`, `donation_line_id`, `item_type_id`, `subtype`, revision, declared/count, checked_by, received/recorded timestamps, event_key, note. 409 COUNT_ALREADY_RECORDED / EVENT_KEY_CONFLICT / REVISION_MISMATCH / DONATION_NOT_REVIEWABLE; 422 COUNT_EXCEEDS_DECLARED / INVALID_RECEIVED_AT. Final approval before count or exceeding count: 409 COUNT_REQUIRED or 422 APPROVAL_EXCEEDS_COUNT. No lot before approval.

## Existing endpoints that must be reused (do not rename or add duplicate business service)
- `/auth/register`, `/auth/login`, `/auth/me`, `/auth/logout` under `/api/v3`: role-specific shell and authorization unchanged.
- `/catalog`, `/catalog/lookup`, `/catalog/{item_type_id}/fields`, `/catalog/version`: extend read-only metadata/lookup behavior via overlay; existing shapes preserved. New presentation endpoint supplies labels and conditional rules; no change canonical item IDs.
- `/ai/parse`: legacy endpoint must use same shared budget/alias guard after activation; new endpoint includes operation key for safe replay. Don't allow old endpoint to bypass limits. Existing `AIDraftOut` remains original shape; UI translates missing_fields, not raw paths. Assessment calls from submit share separate global capacity and no draft quota.
- `/donations`, `/donations/{form_id}` PATCH/GET, `/cancel`, `/submit`, `/lines/{line_id}/images`, image GET, inventory list/detail/withdraw/block: preserve old role/ownership/revision and image checks. Add count status via new read endpoints.
- `/requests`, detail/PATCH, submit/cancel, `/tokens`, `/queue`: preserve token rules and review fallback. UI show points not Groq tokens.
- `/allocation/snapshot`, `/allocation/runs`, run detail/context, `/allocation/compare`, `/admin/allocation/runs/{run_id}/decision`: same DTOs/metrics; signed intake eligibility and attributes in snapshot/verification; no new algorithm.
- `/results`, `/commitments/{id}/ready`, `/commitments/{id}/receive`, `/admin/commitments/{id}/cancel`, `/admin/reconciliation`, `/admin/reviews/...`: use actual persisted states to project notices, never fake receipt. Do not modify return contracts without coordinated review.

## Report CSV
UTF-8 with header defined in `report_csv_columns.json`, rows record_type META/COHORT/ALERT. META carries capture as_of/window_start/window_end/alert_status even when no data; COHORT each item type unit and reconciled quantities/ratios; ALERT each alert incl sample unit/count and ratio; blank nullable ratios (JSON null). Include same metadata columns on all rows. Sort canonical item_type_id, then alert type. No mixed totals; user-provided cells escaped if spreadsheet formula-like. CSV/JSON generated from same read model; test roundtrip with frozen DB. Export does not write business quantities, auto punish or reveal identities.
