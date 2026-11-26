-- V3 foundation, independent from the V2 database. All timestamps UTC ISO 8601.
CREATE TABLE users (
 id INTEGER PRIMARY KEY, username TEXT NOT NULL COLLATE NOCASE UNIQUE,
 display_name TEXT NOT NULL, password_hash TEXT NOT NULL,
 role TEXT NOT NULL CHECK(role IN ('DONOR','RECIPIENT','ADMIN')),
 active INTEGER NOT NULL DEFAULT 1 CHECK(active IN (0,1)),
 created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
 updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);
CREATE TABLE sessions (
 token_hash TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id), expires_at TEXT NOT NULL,
 created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);
CREATE TABLE item_types (
 id TEXT PRIMARY KEY, name TEXT NOT NULL, category TEXT NOT NULL CHECK(category IN ('SCHOOL_SUPPLIES','CLOTHING','PACKAGED_FOOD','BEVERAGE','OTHER')),
 unit TEXT NOT NULL, token_cost INTEGER NOT NULL CHECK(typeof(token_cost)='integer' AND token_cost>0),
 definition_json TEXT NOT NULL CHECK(json_valid(definition_json)), active INTEGER NOT NULL DEFAULT 1 CHECK(active IN (0,1)),
 updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);
CREATE TABLE settings (key TEXT PRIMARY KEY, value_json TEXT NOT NULL CHECK(json_valid(value_json)), updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')));
CREATE TABLE donation_forms (
 id INTEGER PRIMARY KEY, donor_id INTEGER NOT NULL REFERENCES users(id),
 status TEXT NOT NULL DEFAULT 'DRAFT' CHECK(status IN ('DRAFT','PENDING_AI','PENDING_REVIEW','NEEDS_REVIEW','APPROVED','REJECTED','CANCELLED')),
 revision INTEGER NOT NULL DEFAULT 1 CHECK(revision>0), approved_at TEXT,
 created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')), updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
 CHECK(status!='APPROVED' OR approved_at IS NOT NULL)
);
CREATE TABLE donation_lines (
 id INTEGER PRIMARY KEY, donation_id INTEGER NOT NULL REFERENCES donation_forms(id), line_order INTEGER NOT NULL CHECK(line_order>0),
 item_type_id TEXT NOT NULL REFERENCES item_types(id), subtype TEXT NOT NULL,
 attributes_json TEXT NOT NULL CHECK(json_valid(attributes_json) AND json_type(attributes_json)='object'),
 condition TEXT NOT NULL CHECK(condition IN ('GOOD','USABLE','UNUSABLE')), expiry_date TEXT,
 quantity INTEGER NOT NULL CHECK(typeof(quantity)='integer' AND quantity>0),
 approved_quantity INTEGER NOT NULL DEFAULT 0 CHECK(typeof(approved_quantity)='integer' AND approved_quantity BETWEEN 0 AND quantity),
 created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')), updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
 UNIQUE(donation_id,line_order)
);
CREATE TABLE donation_images (
 id INTEGER PRIMARY KEY, donation_line_id INTEGER NOT NULL REFERENCES donation_lines(id), revision INTEGER NOT NULL,
 storage_key TEXT NOT NULL UNIQUE, mime_type TEXT NOT NULL CHECK(mime_type IN ('image/jpeg','image/png','image/webp')),
 byte_size INTEGER NOT NULL CHECK(byte_size>0), sha256 TEXT NOT NULL CHECK(length(sha256)=64),
 created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);
CREATE TABLE request_forms (
 id INTEGER PRIMARY KEY, recipient_id INTEGER NOT NULL REFERENCES users(id), purpose TEXT NOT NULL,
 status TEXT NOT NULL DEFAULT 'DRAFT' CHECK(status IN ('DRAFT','PENDING_AI','NEEDS_REVIEW','APPROVED','REJECTED','CANCELLED','CLOSED')),
 revision INTEGER NOT NULL DEFAULT 1 CHECK(revision>0), approved_at TEXT,
 created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')), updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
 CHECK(status!='APPROVED' OR approved_at IS NOT NULL)
);
CREATE TABLE request_lines (
 id INTEGER PRIMARY KEY, request_id INTEGER NOT NULL REFERENCES request_forms(id), line_order INTEGER NOT NULL CHECK(line_order>0),
 item_type_id TEXT NOT NULL REFERENCES item_types(id), subtype TEXT,
 requirements_json TEXT NOT NULL CHECK(json_valid(requirements_json) AND json_type(requirements_json)='object'),
 min_condition TEXT NOT NULL CHECK(min_condition IN ('GOOD','USABLE')),
 quantity INTEGER NOT NULL CHECK(typeof(quantity)='integer' AND quantity>0),
 approved_quantity INTEGER NOT NULL DEFAULT 0 CHECK(typeof(approved_quantity)='integer' AND approved_quantity BETWEEN 0 AND quantity),
 cancelled_quantity INTEGER NOT NULL DEFAULT 0 CHECK(typeof(cancelled_quantity)='integer' AND cancelled_quantity BETWEEN 0 AND approved_quantity),
 token_cost INTEGER NOT NULL CHECK(typeof(token_cost)='integer' AND token_cost>0),
 created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')), updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
 UNIQUE(request_id,line_order)
);
CREATE TABLE ai_assessments (
 id INTEGER PRIMARY KEY, donation_id INTEGER REFERENCES donation_forms(id), request_id INTEGER REFERENCES request_forms(id),
 revision INTEGER NOT NULL, status TEXT NOT NULL CHECK(status IN ('PASS','NEEDS_REVIEW','UNAVAILABLE')),
 provider TEXT NOT NULL, model TEXT NOT NULL, result_json TEXT NOT NULL CHECK(json_valid(result_json)),
 created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
 CHECK((donation_id IS NOT NULL)+(request_id IS NOT NULL)=1)
);
CREATE TABLE review_records (
 id INTEGER PRIMARY KEY, donation_id INTEGER REFERENCES donation_forms(id), request_id INTEGER REFERENCES request_forms(id),
 revision INTEGER NOT NULL, admin_id INTEGER REFERENCES users(id), source TEXT NOT NULL CHECK(source IN ('ADMIN','AUTO')),
 decision TEXT NOT NULL CHECK(decision IN ('APPROVED','NEEDS_REVIEW','REJECTED')), reason TEXT NOT NULL DEFAULT '',
 created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
 CHECK((donation_id IS NOT NULL)+(request_id IS NOT NULL)=1),
 CHECK((source='ADMIN' AND admin_id IS NOT NULL) OR (source='AUTO' AND admin_id IS NULL AND request_id IS NOT NULL))
);
CREATE TABLE inventory_lots (
 id INTEGER PRIMARY KEY, donation_line_id INTEGER NOT NULL REFERENCES donation_lines(id),
 item_type_id TEXT NOT NULL REFERENCES item_types(id), subtype TEXT NOT NULL,
 attributes_json TEXT NOT NULL CHECK(json_valid(attributes_json) AND json_type(attributes_json)='object'),
 condition TEXT NOT NULL CHECK(condition IN ('GOOD','USABLE')),
 expiry_date TEXT, approved_quantity INTEGER NOT NULL CHECK(typeof(approved_quantity)='integer' AND approved_quantity>0),
 withdrawn_quantity INTEGER NOT NULL DEFAULT 0 CHECK(typeof(withdrawn_quantity)='integer' AND withdrawn_quantity BETWEEN 0 AND approved_quantity),
 status TEXT NOT NULL DEFAULT 'AVAILABLE' CHECK(status IN ('AVAILABLE','BLOCKED','CLOSED')),
 created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')), updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);
CREATE TABLE allocation_runs (
 id INTEGER PRIMARY KEY, algorithm TEXT NOT NULL CHECK(algorithm IN ('A','B','C')),
 status TEXT NOT NULL DEFAULT 'PROPOSED' CHECK(status IN ('PROPOSED','APPROVED','REJECTED','STALE')),
 snapshot_json TEXT NOT NULL CHECK(json_valid(snapshot_json)), config_json TEXT NOT NULL DEFAULT '{}' CHECK(json_valid(config_json)),
 metrics_json TEXT NOT NULL DEFAULT '{}' CHECK(json_valid(metrics_json)),
 triggered_by TEXT NOT NULL CHECK(triggered_by IN ('MANUAL','SCHEDULED','BENCHMARK')),
 created_by INTEGER REFERENCES users(id), approved_by INTEGER REFERENCES users(id), approved_at TEXT,
 created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')), updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
 CHECK(status!='APPROVED' OR (approved_by IS NOT NULL AND approved_at IS NOT NULL))
);
CREATE TABLE allocation_lines (
 id INTEGER PRIMARY KEY, run_id INTEGER NOT NULL REFERENCES allocation_runs(id), lot_id INTEGER NOT NULL REFERENCES inventory_lots(id),
 request_line_id INTEGER NOT NULL REFERENCES request_lines(id), quantity INTEGER NOT NULL CHECK(typeof(quantity)='integer' AND quantity>0),
 UNIQUE(run_id,lot_id,request_line_id)
);
-- One commitment per approved proposal line; immutable original quantity.
CREATE TABLE commitments (
 id INTEGER PRIMARY KEY, allocation_line_id INTEGER NOT NULL UNIQUE REFERENCES allocation_lines(id),
 quantity INTEGER NOT NULL CHECK(typeof(quantity)='integer' AND quantity>0),
 received_quantity INTEGER NOT NULL DEFAULT 0 CHECK(typeof(received_quantity)='integer' AND received_quantity>=0),
 cancelled_quantity INTEGER NOT NULL DEFAULT 0 CHECK(typeof(cancelled_quantity)='integer' AND cancelled_quantity>=0),
 ready_at TEXT, created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')), updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
 CHECK(received_quantity+cancelled_quantity<=quantity)
);
-- Event ledger: HOLD/RELEASE/CONSUME, positive amounts; month of consumption in VN local time.
CREATE TABLE token_events (
 id INTEGER PRIMARY KEY, request_line_id INTEGER NOT NULL REFERENCES request_lines(id),
 kind TEXT NOT NULL CHECK(kind IN ('HOLD','RELEASE','CONSUME')), amount INTEGER NOT NULL CHECK(typeof(amount)='integer' AND amount>0),
 event_key TEXT NOT NULL UNIQUE, period TEXT NOT NULL CHECK(length(period)=7),
 created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);
CREATE TABLE handover_events (
 id INTEGER PRIMARY KEY, commitment_id INTEGER NOT NULL REFERENCES commitments(id), actor_id INTEGER NOT NULL REFERENCES users(id),
 kind TEXT NOT NULL CHECK(kind IN ('READY','RECEIVED','CANCELLED')), quantity INTEGER NOT NULL CHECK(typeof(quantity)='integer' AND quantity>=0),
 event_key TEXT NOT NULL UNIQUE, reason TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);
CREATE TABLE audit_events (
 id INTEGER PRIMARY KEY, actor_id INTEGER REFERENCES users(id), entity_type TEXT NOT NULL, entity_id INTEGER NOT NULL,
 event TEXT NOT NULL, detail_json TEXT NOT NULL DEFAULT '{}' CHECK(json_valid(detail_json)),
 created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);
CREATE INDEX ix_donation_owner ON donation_forms(donor_id,status);
CREATE INDEX ix_request_owner ON request_forms(recipient_id,status);
CREATE INDEX ix_queue ON request_forms(status,approved_at,id);
CREATE INDEX ix_lot_source ON inventory_lots(donation_line_id);
CREATE INDEX ix_allocation_lot ON allocation_lines(lot_id);
CREATE INDEX ix_allocation_request ON allocation_lines(request_line_id);
CREATE INDEX ix_token_line ON token_events(request_line_id);
CREATE VIEW v_commitment_quantities AS SELECT c.*, a.lot_id,a.request_line_id,a.run_id,
 c.quantity-c.received_quantity-c.cancelled_quantity AS reserved_quantity
 FROM commitments c JOIN allocation_lines a ON a.id=c.allocation_line_id;
CREATE VIEW v_inventory_quantities AS SELECT l.*, coalesce(c.reserved,0) AS reserved_quantity,coalesce(c.received,0) AS delivered_quantity,
 CASE WHEN l.status='AVAILABLE' AND f.status='APPROVED' AND t.active=1 AND
 (t.category NOT IN ('PACKAGED_FOOD','BEVERAGE') OR (l.condition='GOOD' AND l.expiry_date IS NOT NULL AND date(l.expiry_date,'+0 days')=l.expiry_date AND l.expiry_date>=date('now','+7 hours')))
 THEN l.approved_quantity-l.withdrawn_quantity-coalesce(c.reserved,0)-coalesce(c.received,0) ELSE 0 END AS available_quantity
 FROM inventory_lots l JOIN donation_lines d ON d.id=l.donation_line_id JOIN donation_forms f ON f.id=d.donation_id JOIN item_types t ON t.id=l.item_type_id
 LEFT JOIN (SELECT lot_id,sum(reserved_quantity) reserved,sum(received_quantity) received FROM v_commitment_quantities GROUP BY lot_id) c ON c.lot_id=l.id;
CREATE VIEW v_request_quantities AS SELECT q.*,f.approved_at,f.recipient_id,f.status AS form_status,
 coalesce(c.reserved,0) AS reserved_quantity,coalesce(c.received,0) AS received_quantity,
 CASE WHEN f.status='APPROVED' THEN q.approved_quantity-q.cancelled_quantity-coalesce(c.reserved,0)-coalesce(c.received,0) ELSE 0 END AS remaining_quantity
 FROM request_lines q JOIN request_forms f ON f.id=q.request_id
 LEFT JOIN (SELECT request_line_id,sum(reserved_quantity) reserved,sum(received_quantity) received FROM v_commitment_quantities GROUP BY request_line_id) c ON c.request_line_id=q.id;
CREATE VIEW v_token_held AS SELECT q.id AS request_line_id, f.recipient_id,
 coalesce(sum(CASE e.kind WHEN 'HOLD' THEN e.amount ELSE -e.amount END),0) AS held
 FROM request_lines q JOIN request_forms f ON f.id=q.request_id LEFT JOIN token_events e ON e.request_line_id=q.id GROUP BY q.id;
-- Basic defense in depth. Services still must validate attributes, review, policy and transaction.
CREATE TRIGGER donor_role BEFORE INSERT ON donation_forms WHEN (SELECT role FROM users WHERE id=NEW.donor_id) IS NOT 'DONOR' BEGIN SELECT RAISE(ABORT,'DONOR_ROLE_REQUIRED'); END;
CREATE TRIGGER recipient_role BEFORE INSERT ON request_forms WHEN (SELECT role FROM users WHERE id=NEW.recipient_id) IS NOT 'RECIPIENT' BEGIN SELECT RAISE(ABORT,'RECIPIENT_ROLE_REQUIRED'); END;
CREATE TRIGGER user_role_immutable BEFORE UPDATE OF role ON users WHEN NEW.role<>OLD.role BEGIN SELECT RAISE(ABORT,'ROLE_IMMUTABLE'); END;
CREATE TRIGGER lot_insert_guard BEFORE INSERT ON inventory_lots BEGIN
 SELECT CASE WHEN NOT EXISTS(SELECT 1 FROM donation_lines d JOIN donation_forms f ON f.id=d.donation_id WHERE d.id=NEW.donation_line_id AND f.status='APPROVED' AND d.item_type_id=NEW.item_type_id) THEN RAISE(ABORT,'SOURCE_NOT_APPROVED') END;
 SELECT CASE WHEN NEW.approved_quantity+coalesce((SELECT sum(approved_quantity) FROM inventory_lots WHERE donation_line_id=NEW.donation_line_id),0)>(SELECT approved_quantity FROM donation_lines WHERE id=NEW.donation_line_id) THEN RAISE(ABORT,'LOT_EXCEEDS_APPROVED') END;
END;
CREATE TRIGGER commitment_insert_guard BEFORE INSERT ON commitments BEGIN
 SELECT CASE WHEN NOT EXISTS(SELECT 1 FROM allocation_lines a JOIN allocation_runs r ON r.id=a.run_id WHERE a.id=NEW.allocation_line_id AND r.status='APPROVED' AND a.quantity=NEW.quantity) THEN RAISE(ABORT,'PROPOSAL_NOT_APPROVED') END;
 SELECT CASE WHEN NEW.quantity>(SELECT v.available_quantity FROM v_inventory_quantities v JOIN allocation_lines a ON a.lot_id=v.id WHERE a.id=NEW.allocation_line_id) THEN RAISE(ABORT,'SUPPLY_EXCEEDED') END;
 SELECT CASE WHEN NEW.quantity>(SELECT v.remaining_quantity FROM v_request_quantities v JOIN allocation_lines a ON a.request_line_id=v.id WHERE a.id=NEW.allocation_line_id) THEN RAISE(ABORT,'DEMAND_EXCEEDED') END;
 SELECT CASE WHEN NEW.received_quantity<>0 OR NEW.cancelled_quantity<>0 THEN RAISE(ABORT,'NEW_COMMITMENT_NOT_OPEN') END;
END;
CREATE TRIGGER commitment_update_guard BEFORE UPDATE ON commitments WHEN NEW.quantity<>OLD.quantity OR NEW.allocation_line_id<>OLD.allocation_line_id OR NEW.received_quantity<OLD.received_quantity OR NEW.cancelled_quantity<OLD.cancelled_quantity BEGIN SELECT RAISE(ABORT,'COMMITMENT_IMMUTABLE'); END;
CREATE TRIGGER commitment_no_delete BEFORE DELETE ON commitments BEGIN SELECT RAISE(ABORT,'KEEP_HISTORY'); END;
CREATE TRIGGER token_nonnegative BEFORE INSERT ON token_events WHEN NEW.kind<>'HOLD' AND NEW.amount>coalesce((SELECT held FROM v_token_held WHERE request_line_id=NEW.request_line_id),0) BEGIN SELECT RAISE(ABORT,'TOKEN_HOLD_EXCEEDED'); END;
CREATE TRIGGER token_no_update BEFORE UPDATE ON token_events BEGIN SELECT RAISE(ABORT,'TOKEN_LEDGER_IMMUTABLE'); END;
CREATE TRIGGER token_no_delete BEFORE DELETE ON token_events BEGIN SELECT RAISE(ABORT,'TOKEN_LEDGER_IMMUTABLE'); END;
-- Approval must be backed by a current-revision review. Services write review, approve,
-- create lots / queue in ONE write transaction. This does not replace service validation.
CREATE UNIQUE INDEX ux_final_donor_review ON review_records(donation_id,revision) WHERE donation_id IS NOT NULL AND decision IN ('APPROVED','REJECTED');
CREATE UNIQUE INDEX ux_final_request_review ON review_records(request_id,revision) WHERE request_id IS NOT NULL AND decision IN ('APPROVED','REJECTED');
CREATE TRIGGER review_admin_guard BEFORE INSERT ON review_records WHEN NEW.source='ADMIN' AND NOT EXISTS(SELECT 1 FROM users WHERE id=NEW.admin_id AND role='ADMIN' AND active=1) BEGIN SELECT RAISE(ABORT,'ADMIN_REQUIRED'); END;
CREATE TRIGGER auto_review_guard BEFORE INSERT ON review_records WHEN NEW.source='AUTO' AND (NEW.decision<>'APPROVED' OR NOT EXISTS(SELECT 1 FROM ai_assessments a JOIN request_forms f ON f.id=a.request_id WHERE a.request_id=NEW.request_id AND a.revision=NEW.revision AND f.revision=NEW.revision AND a.status='PASS' AND a.id=(SELECT max(id) FROM ai_assessments WHERE request_id=NEW.request_id AND revision=NEW.revision))) BEGIN SELECT RAISE(ABORT,'AUTO_REVIEW_REQUIRES_AI_PASS'); END;
CREATE TRIGGER donor_insert_approved BEFORE INSERT ON donation_forms WHEN NEW.status='APPROVED' BEGIN SELECT RAISE(ABORT,'REVIEW_REQUIRED'); END;
CREATE TRIGGER recipient_insert_approved BEFORE INSERT ON request_forms WHEN NEW.status='APPROVED' BEGIN SELECT RAISE(ABORT,'REVIEW_REQUIRED'); END;
CREATE TRIGGER donor_approval_guard BEFORE UPDATE OF status ON donation_forms WHEN NEW.status='APPROVED' AND NOT EXISTS(SELECT 1 FROM review_records r WHERE r.donation_id=NEW.id AND r.revision=NEW.revision AND r.source='ADMIN' AND r.decision='APPROVED') BEGIN SELECT RAISE(ABORT,'REVIEW_REQUIRED'); END;
CREATE TRIGGER recipient_approval_guard BEFORE UPDATE OF status ON request_forms WHEN NEW.status='APPROVED' AND NOT EXISTS(SELECT 1 FROM review_records r WHERE r.request_id=NEW.id AND r.revision=NEW.revision AND r.decision='APPROVED') BEGIN SELECT RAISE(ABORT,'REVIEW_REQUIRED'); END;
CREATE TRIGGER donor_owner_immutable BEFORE UPDATE OF donor_id ON donation_forms WHEN NEW.donor_id<>OLD.donor_id BEGIN SELECT RAISE(ABORT,'OWNER_IMMUTABLE'); END;
CREATE TRIGGER recipient_owner_immutable BEFORE UPDATE OF recipient_id ON request_forms WHEN NEW.recipient_id<>OLD.recipient_id BEGIN SELECT RAISE(ABORT,'OWNER_IMMUTABLE'); END;
CREATE TRIGGER lot_source_immutable BEFORE UPDATE ON inventory_lots WHEN NEW.donation_line_id<>OLD.donation_line_id OR NEW.item_type_id<>OLD.item_type_id OR NEW.approved_quantity<>OLD.approved_quantity BEGIN SELECT RAISE(ABORT,'LOT_SOURCE_IMMUTABLE'); END;
CREATE TRIGGER lot_withdrawal_guard BEFORE UPDATE OF withdrawn_quantity ON inventory_lots WHEN NEW.withdrawn_quantity+coalesce((SELECT sum(reserved_quantity+received_quantity) FROM v_commitment_quantities WHERE lot_id=OLD.id),0)>OLD.approved_quantity BEGIN SELECT RAISE(ABORT,'WITHDRAWAL_EXCEEDS_FREE_STOCK'); END;
CREATE TRIGGER request_cancel_guard BEFORE UPDATE OF cancelled_quantity ON request_lines WHEN NEW.cancelled_quantity+coalesce((SELECT sum(reserved_quantity+received_quantity) FROM v_commitment_quantities WHERE request_line_id=OLD.id),0)>NEW.approved_quantity BEGIN SELECT RAISE(ABORT,'CANCEL_EXCEEDS_OPEN_DEMAND'); END;
CREATE TRIGGER run_approval_admin BEFORE UPDATE OF status ON allocation_runs WHEN NEW.status='APPROVED' AND NOT EXISTS(SELECT 1 FROM users WHERE id=NEW.approved_by AND role='ADMIN' AND active=1) BEGIN SELECT RAISE(ABORT,'ADMIN_REQUIRED'); END;
CREATE TRIGGER run_insert_guard BEFORE INSERT ON allocation_runs WHEN NEW.status<>'PROPOSED' BEGIN SELECT RAISE(ABORT,'RUN_MUST_START_PROPOSED'); END;
CREATE TRIGGER run_terminal_guard BEFORE UPDATE ON allocation_runs WHEN OLD.status<>'PROPOSED' BEGIN SELECT RAISE(ABORT,'RUN_TERMINAL'); END;
CREATE TRIGGER allocation_line_insert_guard BEFORE INSERT ON allocation_lines WHEN (SELECT status FROM allocation_runs WHERE id=NEW.run_id)<>'PROPOSED' BEGIN SELECT RAISE(ABORT,'RUN_NOT_PROPOSED'); END;
CREATE TRIGGER allocation_line_update_guard BEFORE UPDATE ON allocation_lines WHEN (SELECT status FROM allocation_runs WHERE id=OLD.run_id)<>'PROPOSED' OR (SELECT status FROM allocation_runs WHERE id=NEW.run_id)<>'PROPOSED' BEGIN SELECT RAISE(ABORT,'RUN_NOT_PROPOSED'); END;
CREATE TRIGGER allocation_line_delete_guard BEFORE DELETE ON allocation_lines WHEN (SELECT status FROM allocation_runs WHERE id=OLD.run_id)<>'PROPOSED' BEGIN SELECT RAISE(ABORT,'RUN_NOT_PROPOSED'); END;
CREATE TRIGGER lot_no_delete BEFORE DELETE ON inventory_lots BEGIN SELECT RAISE(ABORT,'KEEP_HISTORY'); END;
