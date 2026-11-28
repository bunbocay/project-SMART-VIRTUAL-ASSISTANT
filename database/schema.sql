-- ============================================================================
-- HỆ THỐNG QUYÊN GÓP TỪ THIỆN THEO SỰ KIỆN - SQL SCHEMA (SQLite)
-- ============================================================================

CREATE TABLE IF NOT EXISTS users (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    username        TEXT NOT NULL UNIQUE,
    display_name    TEXT NOT NULL,
    email           TEXT NOT NULL UNIQUE,
    password        TEXT NOT NULL,
    role            TEXT NOT NULL CHECK (role IN ('donor', 'recipient', 'admin')),
    full_name       TEXT,
    id_card_number  TEXT UNIQUE,
    date_of_birth   TEXT,
    gender          TEXT,
    created_at      TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS events (
    id                           INTEGER PRIMARY KEY AUTOINCREMENT,
    name                         TEXT NOT NULL,
    description                  TEXT,
    donation_start_at            TEXT NOT NULL,
    donation_end_at              TEXT NOT NULL,
    return_start_at              TEXT NOT NULL,
    return_end_at                TEXT NOT NULL,
    request_start_at             TEXT NOT NULL,
    request_end_at               TEXT NOT NULL,
    distribution_date            TEXT NOT NULL,
    max_request_tickets_per_user INTEGER NOT NULL DEFAULT 2,
    max_items_per_ticket         INTEGER NOT NULL DEFAULT 5
);

CREATE TABLE IF NOT EXISTS warehouse_items (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id       INTEGER NOT NULL DEFAULT 1,
    category_id    INTEGER NOT NULL,
    category_name  TEXT NOT NULL,
    item_name      TEXT NOT NULL,
    quantity       INTEGER NOT NULL DEFAULT 1,
    size           TEXT,
    color          TEXT,
    material       TEXT,
    condition_note TEXT,
    status         TEXT NOT NULL CHECK (status IN ('available', 'temporarily_held', 'reserved', 'distributed')),
    created_at     TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS donation_tickets (
    id                 INTEGER PRIMARY KEY AUTOINCREMENT,
    ticket_code        TEXT NOT NULL UNIQUE,
    user_id            INTEGER NOT NULL REFERENCES users(id),
    donor_username     TEXT NOT NULL,
    donor_display_name TEXT NOT NULL,
    event_id           INTEGER NOT NULL DEFAULT 1,
    delivery_method    TEXT NOT NULL CHECK (delivery_method IN ('post_office', 'direct')),
    status             TEXT NOT NULL CHECK (status IN ('editable', 'locked', 'shipping', 'verifying', 'partial_rejected', 'rejected', 'warehoused', 'distributed', 'cancelled')),
    edit_deadline      TEXT,
    locked_at          TEXT,
    qr_payload         TEXT,
    admin_note         TEXT,
    created_at         TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS donation_ticket_items (
    id                      INTEGER PRIMARY KEY AUTOINCREMENT,
    donation_ticket_id      INTEGER NOT NULL REFERENCES donation_tickets(id) ON DELETE CASCADE,
    category_id             INTEGER NOT NULL,
    category_name           TEXT NOT NULL,
    verified_category_id    INTEGER,
    verified_category_name  TEXT,
    item_name               TEXT NOT NULL,
    verified_item_name      TEXT,
    declared_quantity       INTEGER NOT NULL,
    received_quantity       INTEGER,
    size                    TEXT,
    verified_size           TEXT,
    color                   TEXT,
    verified_color          TEXT,
    material                TEXT,
    condition_note          TEXT,
    verified_condition_note TEXT,
    verification_status     TEXT NOT NULL DEFAULT 'pending',
    reject_reason           TEXT,
    warehouse_item_id       INTEGER REFERENCES warehouse_items(id),
    image_url               TEXT,
    arrival_image_url       TEXT
);

CREATE TABLE IF NOT EXISTS receive_tickets (
    id                       INTEGER PRIMARY KEY AUTOINCREMENT,
    receive_code             TEXT NOT NULL UNIQUE,
    user_id                  INTEGER NOT NULL REFERENCES users(id),
    recipient_name           TEXT NOT NULL,
    category_id              INTEGER NOT NULL,
    category_name            TEXT NOT NULL,
    sub_category_id          TEXT NOT NULL,
    sub_category_name        TEXT NOT NULL,
    item_name                TEXT NOT NULL,
    size                     TEXT,
    color                    TEXT,
    quantity                 INTEGER NOT NULL DEFAULT 1,
    note                     TEXT,
    circumstance_groups      TEXT NOT NULL DEFAULT '[]',
    circumstance_description TEXT NOT NULL,
    situation_images         TEXT NOT NULL DEFAULT '[]',
    intro_video_url          TEXT,
    status                   TEXT NOT NULL CHECK (status IN ('editable', 'pending', 'needs_more_info', 'approved', 'distributed', 'rejected')),
    edit_deadline            TEXT,
    reject_reason            TEXT,
    admin_note               TEXT,
    created_at               TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS handovers (
    id                   INTEGER PRIMARY KEY AUTOINCREMENT,
    receive_ticket_id    INTEGER NOT NULL REFERENCES receive_tickets(id),
    receive_code         TEXT NOT NULL,
    recipient_user_id    INTEGER NOT NULL,
    recipient_name       TEXT NOT NULL,
    donation_ticket_id   INTEGER,
    donation_ticket_code TEXT,
    donor_user_id        INTEGER,
    donor_display_name   TEXT NOT NULL,
    donor_username       TEXT NOT NULL,
    item_name            TEXT NOT NULL,
    category_name        TEXT NOT NULL,
    size                 TEXT,
    color                TEXT,
    quantity             INTEGER NOT NULL,
    handed_over_at       TEXT NOT NULL
);
