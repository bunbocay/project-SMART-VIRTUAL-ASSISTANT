-- Additive RC0 staging schema. NEVER execute against running Phase 1 DB.
-- Existing tables, triggers, views and rows remain unchanged. user_version is set by migration tool.
CREATE TABLE p2_meta (
 id INTEGER PRIMARY KEY CHECK(id=1), contract_version TEXT NOT NULL,
 state TEXT NOT NULL CHECK(state IN ('PREPARED','ACTIVE')), prepared_at TEXT NOT NULL,
 legacy_lot_policy TEXT CHECK(legacy_lot_policy IN ('GRANDFATHER','REVERIFY'))
);
CREATE TABLE p2_legacy_lots (
 lot_id INTEGER PRIMARY KEY REFERENCES inventory_lots(id), captured_at TEXT NOT NULL
);
CREATE TABLE p2_intake_counts (
 id INTEGER PRIMARY KEY, donation_id INTEGER NOT NULL REFERENCES donation_forms(id),
 -- Historical line ID, intentionally not FK: V3 draft revisions may remove/reuse line IDs.
 donation_line_id INTEGER NOT NULL CHECK(typeof(donation_line_id)='integer' AND donation_line_id>0),
 item_type_id TEXT NOT NULL REFERENCES item_types(id), subtype TEXT NOT NULL,
 line_snapshot_json TEXT NOT NULL CHECK(json_valid(line_snapshot_json) AND json_type(line_snapshot_json)='object'),
 revision INTEGER NOT NULL CHECK(typeof(revision)='integer' AND revision>0),
 declared_quantity INTEGER NOT NULL CHECK(typeof(declared_quantity)='integer' AND declared_quantity>0),
 counted_quantity INTEGER NOT NULL CHECK(typeof(counted_quantity)='integer' AND counted_quantity BETWEEN 0 AND declared_quantity),
 checked_by INTEGER NOT NULL REFERENCES users(id), received_at TEXT NOT NULL, recorded_at TEXT NOT NULL,
 event_key TEXT NOT NULL UNIQUE CHECK(length(event_key) BETWEEN 1 AND 100),
 note TEXT NOT NULL DEFAULT '' CHECK(length(note)<=500),
 UNIQUE(donation_id,donation_line_id,revision),
 CHECK(julianday(received_at) IS NOT NULL AND julianday(recorded_at) IS NOT NULL AND julianday(received_at)<=julianday(recorded_at)),
 CHECK(substr(received_at,-1)='Z' AND substr(recorded_at,-1)='Z')
);
CREATE TRIGGER p2_count_guard BEFORE INSERT ON p2_intake_counts BEGIN
 SELECT CASE WHEN NOT EXISTS(SELECT 1 FROM users WHERE id=NEW.checked_by AND role='ADMIN' AND active=1) THEN RAISE(ABORT,'P2_ADMIN_REQUIRED') END;
 SELECT CASE WHEN NOT EXISTS(SELECT 1 FROM donation_lines d JOIN donation_forms f ON f.id=d.donation_id WHERE d.id=NEW.donation_line_id AND d.donation_id=NEW.donation_id AND d.item_type_id=NEW.item_type_id AND d.subtype=NEW.subtype AND d.quantity=NEW.declared_quantity AND f.revision=NEW.revision AND f.status='PENDING_REVIEW') THEN RAISE(ABORT,'P2_COUNT_WRONG_REVISION_OR_STATE') END;
END;
CREATE TRIGGER p2_count_no_update BEFORE UPDATE ON p2_intake_counts BEGIN SELECT RAISE(ABORT,'P2_KEEP_COUNT_HISTORY'); END;
CREATE TRIGGER p2_count_no_delete BEFORE DELETE ON p2_intake_counts BEGIN SELECT RAISE(ABORT,'P2_KEEP_COUNT_HISTORY'); END;
-- Future Phase 2 approval reuses existing V3 transaction; no new alternative allocator.
CREATE TRIGGER p2_lot_count_guard BEFORE INSERT ON inventory_lots BEGIN
 SELECT CASE WHEN NOT EXISTS(SELECT 1 FROM p2_intake_counts c JOIN donation_lines d ON d.id=c.donation_line_id JOIN donation_forms f ON f.id=d.donation_id WHERE c.donation_line_id=NEW.donation_line_id AND c.donation_id=d.donation_id AND c.item_type_id=d.item_type_id AND c.subtype=d.subtype AND c.revision=f.revision AND c.declared_quantity=d.quantity AND d.approved_quantity<=c.counted_quantity AND NEW.approved_quantity+coalesce((SELECT sum(approved_quantity) FROM inventory_lots WHERE donation_line_id=d.id),0)<=c.counted_quantity) THEN RAISE(ABORT,'P2_COUNT_REQUIRED_OR_EXCEEDED') END;
END;
-- Every line must be counted for a final approval, including zero-count rejected lines.
CREATE TRIGGER p2_form_count_guard BEFORE UPDATE OF status ON donation_forms WHEN OLD.status<>'APPROVED' AND NEW.status='APPROVED' BEGIN
 SELECT CASE WHEN EXISTS(SELECT 1 FROM donation_lines d WHERE d.donation_id=NEW.id AND NOT EXISTS(SELECT 1 FROM p2_intake_counts c WHERE c.donation_line_id=d.id AND c.donation_id=d.donation_id AND c.item_type_id=d.item_type_id AND c.subtype=d.subtype AND c.revision=NEW.revision AND c.declared_quantity=d.quantity AND c.counted_quantity>=d.approved_quantity)) THEN RAISE(ABORT,'P2_COUNT_REQUIRED_OR_EXCEEDED') END;
END;
CREATE TABLE p2_notices (
 id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id),
 event_key TEXT NOT NULL CHECK(length(event_key) BETWEEN 1 AND 180),
 type TEXT NOT NULL CHECK(type IN ('INTAKE_COUNTED','DONATION_REVIEWED','REQUEST_REVIEWED','ALLOCATION_APPROVED','READY','DONOR_RECEIPT','RECIPIENT_RECEIPT','CANCELLED')),
 source_kind TEXT NOT NULL CHECK(source_kind IN ('INTAKE','REVIEW','HANDOVER','ALLOCATION')),
 source_id INTEGER NOT NULL CHECK(typeof(source_id)='integer' AND source_id>0),
 item_type_id TEXT REFERENCES item_types(id), quantity INTEGER CHECK(quantity IS NULL OR (typeof(quantity)='integer' AND quantity>=0)),
 message TEXT NOT NULL CHECK(length(message) BETWEEN 1 AND 1000), created_at TEXT NOT NULL, read_at TEXT,
 UNIQUE(user_id,event_key,type),
 CHECK(read_at IS NULL OR (julianday(read_at) IS NOT NULL AND julianday(read_at)>=julianday(created_at))),
 CHECK(julianday(created_at) IS NOT NULL)
);
CREATE INDEX ix_p2_notice_owner ON p2_notices(user_id,id DESC);
CREATE TRIGGER p2_notice_update_guard BEFORE UPDATE ON p2_notices WHEN NEW.id<>OLD.id OR NEW.user_id<>OLD.user_id OR NEW.event_key<>OLD.event_key OR NEW.type<>OLD.type OR NEW.source_kind<>OLD.source_kind OR NEW.source_id<>OLD.source_id OR NEW.item_type_id IS NOT OLD.item_type_id OR NEW.quantity IS NOT OLD.quantity OR NEW.message<>OLD.message OR NEW.created_at<>OLD.created_at OR (OLD.read_at IS NOT NULL AND NEW.read_at IS NOT OLD.read_at) BEGIN SELECT RAISE(ABORT,'P2_NOTICE_IMMUTABLE'); END;
CREATE TRIGGER p2_notice_no_delete BEFORE DELETE ON p2_notices BEGIN SELECT RAISE(ABORT,'P2_KEEP_NOTICE_HISTORY'); END;
-- Optional AI quota extension: distinct from request token_events. No live Groq limits assumed.
CREATE TABLE p2_ai_operations (
 id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id),
 operation_key TEXT NOT NULL CHECK(length(operation_key) BETWEEN 1 AND 100),
 task TEXT NOT NULL CHECK(task IN ('DRAFT_DONATION','DRAFT_REQUEST','ASSESS_DONATION','ASSESS_REQUEST')),
 payload_hmac TEXT NOT NULL CHECK(length(payload_hmac)=64),
 period_local TEXT NOT NULL CHECK(length(period_local)=10),
 status TEXT NOT NULL CHECK(status IN ('RESERVED','SUCCEEDED','FAILED','LIMITED','OFFLINE','UNKNOWN')),
 draft_slot INTEGER NOT NULL CHECK(draft_slot IN (0,1)),
 created_at TEXT NOT NULL, finished_at TEXT,
 UNIQUE(user_id,operation_key),
 CHECK(draft_slot=0 OR task IN ('DRAFT_DONATION','DRAFT_REQUEST'))
);
CREATE INDEX ix_p2_ai_user_day ON p2_ai_operations(user_id,period_local,task);
CREATE TABLE p2_ai_attempts (
 id INTEGER PRIMARY KEY, operation_id INTEGER NOT NULL REFERENCES p2_ai_operations(id),
 attempt_no INTEGER NOT NULL CHECK(typeof(attempt_no)='integer' AND attempt_no>0),
 model TEXT NOT NULL CHECK(length(model)>0), reserved_tokens INTEGER NOT NULL CHECK(typeof(reserved_tokens)='integer' AND reserved_tokens>=0),
 status TEXT NOT NULL CHECK(status IN ('RESERVED','SUCCEEDED','FAILED','RATE_LIMITED','UNKNOWN')),
 prompt_tokens INTEGER CHECK(prompt_tokens IS NULL OR (typeof(prompt_tokens)='integer' AND prompt_tokens>=0)),
 completion_tokens INTEGER CHECK(completion_tokens IS NULL OR (typeof(completion_tokens)='integer' AND completion_tokens>=0)),
 started_at TEXT NOT NULL, finished_at TEXT, error_code TEXT,
 UNIQUE(operation_id,attempt_no), CHECK((prompt_tokens IS NULL)=(completion_tokens IS NULL))
);
CREATE INDEX ix_p2_ai_model_time ON p2_ai_attempts(model,started_at);
-- A notice references a real event and must belong to its business owner.
-- Service additionally projects only committed events and sanitizes all human-readable text.
CREATE TRIGGER p2_notice_source_guard BEFORE INSERT ON p2_notices BEGIN
 SELECT CASE WHEN NEW.event_key<>NEW.source_kind||':'||NEW.source_id THEN RAISE(ABORT,'P2_NOTICE_EVENT_KEY') END;
 SELECT CASE WHEN NOT (
 (NEW.source_kind='INTAKE' AND NEW.type='INTAKE_COUNTED' AND EXISTS(SELECT 1 FROM p2_intake_counts c JOIN donation_forms f ON f.id=c.donation_id WHERE c.id=NEW.source_id AND f.donor_id=NEW.user_id)) OR
 (NEW.source_kind='REVIEW' AND EXISTS(SELECT 1 FROM review_records r LEFT JOIN donation_forms d ON d.id=r.donation_id LEFT JOIN request_forms q ON q.id=r.request_id WHERE r.id=NEW.source_id AND ((NEW.type='DONATION_REVIEWED' AND d.donor_id=NEW.user_id) OR (NEW.type='REQUEST_REVIEWED' AND q.recipient_id=NEW.user_id)))) OR
 (NEW.source_kind='ALLOCATION' AND NEW.type='ALLOCATION_APPROVED' AND EXISTS(SELECT 1 FROM commitments c JOIN allocation_lines a ON a.id=c.allocation_line_id JOIN allocation_runs r ON r.id=a.run_id JOIN request_lines l ON l.id=a.request_line_id JOIN request_forms f ON f.id=l.request_id WHERE c.id=NEW.source_id AND r.status='APPROVED' AND f.recipient_id=NEW.user_id)) OR
 (NEW.source_kind='HANDOVER' AND EXISTS(SELECT 1 FROM handover_events e JOIN commitments c ON c.id=e.commitment_id JOIN allocation_lines a ON a.id=c.allocation_line_id JOIN inventory_lots i ON i.id=a.lot_id JOIN donation_lines d ON d.id=i.donation_line_id JOIN donation_forms df ON df.id=d.donation_id JOIN request_lines q ON q.id=a.request_line_id JOIN request_forms rf ON rf.id=q.request_id WHERE e.id=NEW.source_id AND ((e.kind='READY' AND NEW.type='READY' AND rf.recipient_id=NEW.user_id) OR (e.kind='RECEIVED' AND NEW.type='DONOR_RECEIPT' AND df.donor_id=NEW.user_id) OR (e.kind='RECEIVED' AND NEW.type='RECIPIENT_RECEIPT' AND rf.recipient_id=NEW.user_id) OR (e.kind='CANCELLED' AND NEW.type='CANCELLED' AND NEW.user_id IN (df.donor_id,rf.recipient_id)))))
 ) THEN RAISE(ABORT,'P2_NOTICE_SOURCE_OR_OWNER') END;
END;
