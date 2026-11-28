-- ============================================================================
-- HỆ THỐNG QUYÊN GÓP TỪ THIỆN THEO SỰ KIỆN - DATABASE SCHEMA (PostgreSQL)
-- Nguồn thiết kế: thi_t_k_database_phi_u_quy_n_g_p_t_thi_n.md
-- ============================================================================

-- ----------------------------------------------------------------------------
-- 1. ENUM TYPES
-- ----------------------------------------------------------------------------

CREATE TYPE user_role_enum AS ENUM (
    'user',
    'staff',
    'admin'
);

CREATE TYPE delivery_method_enum AS ENUM (
    'post_office', -- Gửi qua bưu điện / đơn vị vận chuyển (kèm mã QR)
    'direct'       -- Gửi trực tiếp tại trụ sở / điểm tiếp nhận
);

CREATE TYPE donation_ticket_status_enum AS ENUM (
    'editable',         -- Mới tạo, đang cho phép người dùng chỉnh sửa
    'locked',           -- Đã khóa phiếu, không thể tự chỉnh sửa
    'shipping',         -- Đang trên đường vận chuyển tới trụ sở
    'verifying',        -- Đang được Admin/nhân viên kho kiểm tra thực tế
    'partial_rejected', -- Một số món bị từ chối, các món đạt chuẩn đã nhập kho
    'rejected',         -- Từ chối toàn bộ phiếu
    'warehoused',       -- Đã xác minh và nhập kho hoàn tất
    'distributed',      -- Toàn bộ đồ trong phiếu đã được trao tới người nhận
    'cancelled'         -- Phiếu đã bị hủy
);

CREATE TYPE item_verification_status_enum AS ENUM (
    'pending',           -- Chờ kiểm tra
    'matched',           -- Khớp hoàn toàn với khai báo
    'quantity_mismatch', -- Sai lệch số lượng
    'wrong_item',        -- Sai món đồ / không đúng mô tả
    'rejected'           -- Từ chối tiếp nhận
);

CREATE TYPE discrepancy_action_enum AS ENUM (
    'none',
    'awaiting_user_reply',   -- Đang chờ người quyên góp phản hồi xác nhận
    'missing_item_qr_issued',-- Đã cấp mã QR bổ sung để gửi phần còn thiếu
    'auto_updated_by_user',  -- Admin/người dùng cập nhật lại theo số lượng thực nhận
    'rejected_to_sender'     -- Từ chối và trả lại cho người gửi
);

CREATE TYPE image_stage_enum AS ENUM (
    'declared',  -- Ảnh người quyên góp tải lên lúc khai báo online
    'arrival',   -- Ảnh nhân viên kho chụp thực tế khi hàng tới trụ sở
    'warehouse'  -- Ảnh minh chứng món đồ đã được xếp vào kho
);

CREATE TYPE moderation_status_enum AS ENUM (
    'pending',
    'approved',
    'rejected'
);

CREATE TYPE return_request_status_enum AS ENUM (
    'pending_lock',      -- Chờ khóa (người dùng có thể hủy trong thời gian quy định)
    'locked',            -- Đã khóa phiếu trả hàng
    'approved_shipping', -- Đã duyệt và đang gửi trả lại hàng
    'returned',          -- Đã trả hàng thành công
    'cancelled_by_user', -- Người dùng hủy phiếu trả hàng (đồ quay lại kho available)
    'rejected'           -- Từ chối yêu cầu trả hàng
);

CREATE TYPE warehouse_item_status_enum AS ENUM (
    'available',        -- Sẵn sàng mở cho người nhận đăng ký
    'temporarily_held', -- Đang tạm giữ do phát sinh phiếu trả hàng
    'reserved',         -- Đã được thuật toán ghép cho một phiếu yêu cầu
    'distributed'       -- Đã trao tận tay người nhận
);

-- ----------------------------------------------------------------------------
-- 2. UTILITY FUNCTION: TỰ ĐỘNG CẬP NHẬT updated_at
-- ----------------------------------------------------------------------------

CREATE OR REPLACE FUNCTION set_updated_at()
RETURNS TRIGGER AS $$
BEGIN
    NEW.updated_at = NOW();
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

-- ----------------------------------------------------------------------------
-- 3. CÁC BẢNG NỀN TẢNG (FOUNDATION TABLES)
-- ----------------------------------------------------------------------------

-- 3.1. Bảng người dùng (users)
CREATE TABLE users (
    id            BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    username      VARCHAR(100) NOT NULL UNIQUE,
    display_name  VARCHAR(150) NOT NULL,
    email         VARCHAR(255) NOT NULL UNIQUE, -- Chỉ hiển thị cho Admin để đối soát
    password_hash VARCHAR(255),
    role          user_role_enum NOT NULL DEFAULT 'user',
    created_at    TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at    TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TRIGGER trg_users_updated_at
    BEFORE UPDATE ON users
    FOR EACH ROW EXECUTE FUNCTION set_updated_at();

-- 3.2. Bảng sự kiện quyên góp (events)
CREATE TABLE events (
    id                           BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name                         VARCHAR(255) NOT NULL,
    description                  TEXT,
    donation_start_at            TIMESTAMPTZ NOT NULL,
    donation_end_at              TIMESTAMPTZ NOT NULL,
    return_start_at              TIMESTAMPTZ NOT NULL,
    return_end_at                TIMESTAMPTZ NOT NULL,
    request_start_at             TIMESTAMPTZ NOT NULL,
    request_end_at               TIMESTAMPTZ NOT NULL,
    distribution_date            TIMESTAMPTZ NOT NULL,
    max_request_tickets_per_user INT NOT NULL DEFAULT 1 CHECK (max_request_tickets_per_user > 0),
    max_items_per_ticket         INT NOT NULL DEFAULT 5 CHECK (max_items_per_ticket > 0),
    created_at                   TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at                   TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT chk_event_timeline CHECK (
        donation_start_at < donation_end_at
        AND donation_end_at <= return_start_at
        AND return_start_at < return_end_at
        AND return_end_at <= request_start_at
        AND request_start_at < request_end_at
        AND request_end_at <= distribution_date
    )
);

CREATE TRIGGER trg_events_updated_at
    BEFORE UPDATE ON events
    FOR EACH ROW EXECUTE FUNCTION set_updated_at();

-- 3.3. Bảng danh mục món đồ (categories)
CREATE TABLE categories (
    id          BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name        VARCHAR(150) NOT NULL UNIQUE,
    description TEXT,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 3.4. Bảng kho đồ quyên góp (warehouse_items)
CREATE TABLE warehouse_items (
    id             BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    event_id       BIGINT NOT NULL REFERENCES events(id) ON DELETE RESTRICT,
    category_id    BIGINT NOT NULL REFERENCES categories(id) ON DELETE RESTRICT,
    item_name      VARCHAR(255) NOT NULL,
    quantity       INT NOT NULL DEFAULT 1 CHECK (quantity >= 0),
    size           VARCHAR(50),
    color          VARCHAR(50),
    material       VARCHAR(100),
    condition_note TEXT,
    status         warehouse_item_status_enum NOT NULL DEFAULT 'available',
    created_at     TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at     TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TRIGGER trg_warehouse_items_updated_at
    BEFORE UPDATE ON warehouse_items
    FOR EACH ROW EXECUTE FUNCTION set_updated_at();

-- ----------------------------------------------------------------------------
-- 4. CÁC BẢNG NGHIỆP VỤ PHIẾU QUYÊN GÓP (DONATION TICKET TABLES)
-- ----------------------------------------------------------------------------

-- 4.1. Bảng chính: Phiếu quyên góp (donation_tickets)
CREATE TABLE donation_tickets (
    id              BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    ticket_code     VARCHAR(50) NOT NULL UNIQUE,
    user_id         BIGINT NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
    event_id        BIGINT NOT NULL REFERENCES events(id) ON DELETE RESTRICT,
    delivery_method delivery_method_enum NOT NULL,
    status          donation_ticket_status_enum NOT NULL DEFAULT 'editable',
    edit_deadline   TIMESTAMPTZ,
    locked_at       TIMESTAMPTZ,
    qr_payload      TEXT,
    qr_code_url     VARCHAR(255),
    admin_note      TEXT,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TRIGGER trg_donation_tickets_updated_at
    BEFORE UPDATE ON donation_tickets
    FOR EACH ROW EXECUTE FUNCTION set_updated_at();

-- 4.2. Bảng chi tiết món đồ trong phiếu (donation_ticket_items)
CREATE TABLE donation_ticket_items (
    id                   BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    donation_ticket_id   BIGINT NOT NULL REFERENCES donation_tickets(id) ON DELETE CASCADE,
    category_id          BIGINT NOT NULL REFERENCES categories(id) ON DELETE RESTRICT,
    verified_category_id BIGINT REFERENCES categories(id) ON DELETE RESTRICT,
    item_name            VARCHAR(255) NOT NULL,
    declared_quantity    INT NOT NULL CHECK (declared_quantity > 0),
    received_quantity    INT CHECK (received_quantity >= 0),
    size                 VARCHAR(50),
    color                VARCHAR(50),
    material             VARCHAR(100),
    condition_note       TEXT,
    verification_status  item_verification_status_enum NOT NULL DEFAULT 'pending',
    discrepancy_action   discrepancy_action_enum NOT NULL DEFAULT 'none',
    reject_reason        TEXT,
    warehouse_item_id    BIGINT REFERENCES warehouse_items(id) ON DELETE SET NULL,
    created_at           TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at           TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TRIGGER trg_donation_ticket_items_updated_at
    BEFORE UPDATE ON donation_ticket_items
    FOR EACH ROW EXECUTE FUNCTION set_updated_at();

-- 4.3. Bảng hình ảnh minh chứng (donation_item_images)
CREATE TABLE donation_item_images (
    id                      BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    donation_ticket_item_id BIGINT NOT NULL REFERENCES donation_ticket_items(id) ON DELETE CASCADE,
    stage                   image_stage_enum NOT NULL,
    image_url               VARCHAR(255) NOT NULL,
    moderation_status       moderation_status_enum NOT NULL DEFAULT 'pending',
    uploaded_by             BIGINT NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
    created_at              TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 4.4. Bảng phiếu trả hàng (return_requests)
CREATE TABLE return_requests (
    id                      BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    return_code             VARCHAR(50) NOT NULL UNIQUE,
    donation_ticket_id      BIGINT NOT NULL REFERENCES donation_tickets(id) ON DELETE RESTRICT,
    donation_ticket_item_id BIGINT REFERENCES donation_ticket_items(id) ON DELETE RESTRICT,
    user_id                 BIGINT NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
    return_address          TEXT NOT NULL,
    reason                  TEXT,
    status                  return_request_status_enum NOT NULL DEFAULT 'pending_lock',
    lock_deadline           TIMESTAMPTZ NOT NULL,
    cancelled_at            TIMESTAMPTZ,
    created_at              TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at              TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TRIGGER trg_return_requests_updated_at
    BEFORE UPDATE ON return_requests
    FOR EACH ROW EXECUTE FUNCTION set_updated_at();

-- 4.5. Bảng lịch sử thao tác phiếu quyên góp (donation_ticket_logs)
CREATE TABLE donation_ticket_logs (
    id                 BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    donation_ticket_id BIGINT NOT NULL REFERENCES donation_tickets(id) ON DELETE CASCADE,
    actor_id           BIGINT REFERENCES users(id) ON DELETE SET NULL, -- NULL nếu do Cronjob/Hệ thống tự chạy
    action             VARCHAR(100) NOT NULL,
    old_value          JSONB,
    new_value          JSONB,
    created_at         TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- ----------------------------------------------------------------------------
-- 5. INDEXES TỐI ƯU TRUY VẤN & CRONJOB
-- ----------------------------------------------------------------------------

CREATE INDEX idx_donation_tickets_user_id ON donation_tickets(user_id);
CREATE INDEX idx_donation_tickets_event_status ON donation_tickets(event_id, status);
CREATE INDEX idx_donation_tickets_edit_deadline ON donation_tickets(edit_deadline)
    WHERE status = 'editable';

CREATE INDEX idx_donation_ticket_items_ticket_id ON donation_ticket_items(donation_ticket_id);
CREATE INDEX idx_donation_ticket_items_warehouse_id ON donation_ticket_items(warehouse_item_id)
    WHERE warehouse_item_id IS NOT NULL;

CREATE INDEX idx_donation_item_images_item_stage ON donation_item_images(donation_ticket_item_id, stage);

CREATE INDEX idx_return_requests_ticket_id ON return_requests(donation_ticket_id);
CREATE INDEX idx_return_requests_lock_deadline ON return_requests(lock_deadline)
    WHERE status = 'pending_lock';

CREATE INDEX idx_donation_ticket_logs_ticket_created ON donation_ticket_logs(donation_ticket_id, created_at DESC);

CREATE INDEX idx_warehouse_items_event_status ON warehouse_items(event_id, status);
