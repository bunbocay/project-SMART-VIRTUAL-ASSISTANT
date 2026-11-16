-- F6U MVP common schema V2 (draft for group review).
-- New DB: initialize via app.db.database. Existing DB: migrate via same module.
-- Never copy a binary .db over another member's data.
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS donation_forms (
    id INTEGER PRIMARY KEY,
    donor_name TEXT NOT NULL CHECK (length(trim(donor_name)) BETWEEN 1 AND 100),
    accepted_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%f','now'))
);

CREATE TABLE IF NOT EXISTS donation_lines (
    id INTEGER PRIMARY KEY,
    donation_id INTEGER NOT NULL REFERENCES donation_forms(id) ON DELETE RESTRICT,
    line_order INTEGER NOT NULL CHECK (typeof(line_order)='integer' AND line_order > 0),
    name TEXT NOT NULL CHECK (length(trim(name)) BETWEEN 1 AND 100),
    category TEXT NOT NULL CHECK (category IN ('SCHOOL_SUPPLIES','CLOTHING','PACKAGED_FOOD','BEVERAGE','OTHER')),
    quantity INTEGER NOT NULL CHECK (typeof(quantity)='integer' AND quantity > 0),
    condition TEXT NOT NULL CHECK (condition IN ('GOOD','USABLE','NEEDS_REVIEW','UNUSABLE')),
    expiry_date TEXT,
    UNIQUE (donation_id, line_order)
);

-- Original inventory columns/checks retained; nullable provenance added.
CREATE TABLE IF NOT EXISTS items (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL CHECK (length(trim(name)) BETWEEN 1 AND 100),
    category TEXT NOT NULL CHECK (category IN ('SCHOOL_SUPPLIES','CLOTHING','PACKAGED_FOOD','BEVERAGE','OTHER')),
    quantity INTEGER NOT NULL CHECK (quantity >= 0 AND typeof(quantity) = 'integer'),
    condition TEXT NOT NULL CHECK (condition IN ('GOOD','USABLE','NEEDS_REVIEW','UNUSABLE')),
    status TEXT NOT NULL CHECK (status IN ('AVAILABLE','BLOCKED')),
    expiry_date TEXT,
    is_active INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0,1)),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    donation_line_id INTEGER REFERENCES donation_lines(id) ON DELETE RESTRICT,
    CHECK (status <> 'AVAILABLE' OR condition IN ('GOOD','USABLE')),
    CHECK (status <> 'AVAILABLE' OR category NOT IN ('PACKAGED_FOOD','BEVERAGE') OR expiry_date IS NOT NULL)
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_items_donation_line ON items(donation_line_id);

CREATE TABLE IF NOT EXISTS request_forms (
    id INTEGER PRIMARY KEY,
    recipient_name TEXT NOT NULL CHECK (length(trim(recipient_name)) BETWEEN 1 AND 100),
    organization TEXT NOT NULL CHECK (length(trim(organization)) BETWEEN 1 AND 150),
    accepted_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%f','now'))
);
CREATE TABLE IF NOT EXISTS request_lines (
    id INTEGER PRIMARY KEY,
    request_id INTEGER NOT NULL REFERENCES request_forms(id) ON DELETE RESTRICT,
    line_order INTEGER NOT NULL CHECK (typeof(line_order)='integer' AND line_order > 0),
    name TEXT NOT NULL CHECK (length(trim(name)) BETWEEN 1 AND 100),
    category TEXT NOT NULL CHECK (category IN ('SCHOOL_SUPPLIES','CLOTHING','PACKAGED_FOOD','BEVERAGE','OTHER')),
    quantity INTEGER NOT NULL CHECK (typeof(quantity)='integer' AND quantity > 0),
    min_condition TEXT NOT NULL CHECK (min_condition IN ('GOOD','USABLE')),
    UNIQUE (request_id,line_order)
);

CREATE TABLE IF NOT EXISTS allocation_runs (
    id INTEGER PRIMARY KEY,
    algorithm TEXT NOT NULL CHECK (length(trim(algorithm)) > 0),
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%f','now')),
    is_current INTEGER NOT NULL DEFAULT 0 CHECK (is_current IN (0,1)),
    -- JSON snapshot of input lots and request lines, including those with no allocations.
    -- Validated/serialized by application; preserves reproducible historical inputs.
    input_snapshot_json TEXT NOT NULL CHECK (length(trim(input_snapshot_json)) > 0)
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_one_current_run ON allocation_runs(is_current) WHERE is_current = 1;
CREATE TABLE IF NOT EXISTS allocation_lines (
    id INTEGER PRIMARY KEY,
    run_id INTEGER NOT NULL REFERENCES allocation_runs(id) ON DELETE RESTRICT,
    item_id INTEGER NOT NULL REFERENCES items(id) ON DELETE RESTRICT,
    request_line_id INTEGER NOT NULL REFERENCES request_lines(id) ON DELETE RESTRICT,
    allocated_quantity INTEGER NOT NULL CHECK (typeof(allocated_quantity)='integer' AND allocated_quantity > 0),
    UNIQUE (run_id,item_id,request_line_id)
);
CREATE INDEX IF NOT EXISTS ix_runs_lines_item ON allocation_lines(item_id,run_id);
CREATE INDEX IF NOT EXISTS ix_runs_lines_request ON allocation_lines(request_line_id,run_id);
CREATE INDEX IF NOT EXISTS ix_request_fifo ON request_forms(accepted_at,id);

-- Current plan only; past runs never contribute to reserved quantity.
CREATE VIEW IF NOT EXISTS v_inventory_quantities AS
SELECT i.*, COALESCE(r.reserved_quantity,0) AS reserved_quantity,
       CASE WHEN i.is_active=1 AND i.status='AVAILABLE' AND i.condition IN ('GOOD','USABLE')
                 AND (i.category NOT IN ('PACKAGED_FOOD','BEVERAGE') OR (
                   i.expiry_date GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'
                   AND date(i.expiry_date,'+0 days') = i.expiry_date
                   AND i.expiry_date >= date('now','+7 hours')
                 ))
            THEN MAX(0,i.quantity-COALESCE(r.reserved_quantity,0)) ELSE 0 END AS available_quantity
FROM items i LEFT JOIN (
    SELECT l.item_id,SUM(l.allocated_quantity) AS reserved_quantity
    FROM allocation_lines l JOIN allocation_runs a ON a.id=l.run_id
    WHERE a.is_current=1 GROUP BY l.item_id
) r ON r.item_id=i.id;
CREATE VIEW IF NOT EXISTS v_request_quantities AS
SELECT q.*, COALESCE(r.allocated_quantity,0) AS allocated_quantity,
       q.quantity-COALESCE(r.allocated_quantity,0) AS remaining_quantity
FROM request_lines q LEFT JOIN (
    SELECT l.request_line_id,SUM(l.allocated_quantity) AS allocated_quantity
    FROM allocation_lines l JOIN allocation_runs a ON a.id=l.run_id
    WHERE a.is_current=1 GROUP BY l.request_line_id
) r ON r.request_line_id=q.id;

-- Defensive guard for legacy PATCH/DELETE and direct writes: freeze lots in current proposal.
CREATE TRIGGER IF NOT EXISTS trg_protect_current_item
BEFORE UPDATE ON items
WHEN (NEW.name IS NOT OLD.name OR NEW.category IS NOT OLD.category OR
      NEW.quantity IS NOT OLD.quantity OR NEW.condition IS NOT OLD.condition OR
      NEW.status IS NOT OLD.status OR NEW.expiry_date IS NOT OLD.expiry_date OR
      NEW.is_active IS NOT OLD.is_active OR NEW.donation_line_id IS NOT OLD.donation_line_id)
     AND EXISTS (SELECT 1 FROM allocation_lines l JOIN allocation_runs a ON a.id=l.run_id
                 WHERE a.is_current=1 AND l.item_id=OLD.id)
BEGIN
    SELECT RAISE(ABORT,'ITEM_IN_CURRENT_ALLOCATION');
END;
