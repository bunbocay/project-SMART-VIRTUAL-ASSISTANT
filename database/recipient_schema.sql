-- ============================================================================
-- PHIẾU ĐĂNG KÝ NGƯỜI NHẬN QUYÊN GÓP (RECIPIENT) - DATABASE SCHEMA (PostgreSQL)
-- Nguồn thiết kế: phieu-recipient.md
-- Lưu ý: Chạy file này sau `database/schema.sql` (sử dụng chung bảng `users`
-- và hàm trigger `set_updated_at()`).
-- ============================================================================

-- ----------------------------------------------------------------------------
-- 1. CẬP NHẬT BẢNG `users` ĐỂ HỖ TRỢ XÁC THỰC TÀI KHOẢN RECIPIENT
-- ----------------------------------------------------------------------------

ALTER TABLE users
    ADD COLUMN IF NOT EXISTS phone_number      VARCHAR(15) UNIQUE,
    ADD COLUMN IF NOT EXISTS email_verified_at TIMESTAMPTZ,
    ADD COLUMN IF NOT EXISTS phone_verified_at TIMESTAMPTZ;

ALTER TABLE users
    DROP CONSTRAINT IF EXISTS chk_users_phone_format;

ALTER TABLE users
    ADD CONSTRAINT chk_users_phone_format
    CHECK (phone_number IS NULL OR phone_number ~ '^[0-9]{10}$');

-- ----------------------------------------------------------------------------
-- 2. ENUM TYPES CHO HỒ SƠ NGƯỜI NHẬN QUYÊN GÓP
-- ----------------------------------------------------------------------------

CREATE TYPE gender_enum AS ENUM (
    'male',   -- Nam
    'female', -- Nữ
    'other'   -- Khác
);

CREATE TYPE guardian_relationship_enum AS ENUM (
    'parent',      -- Cha/mẹ
    'grandparent', -- Ông/bà
    'relative',    -- Người thân
    'sponsor'      -- Người bảo trợ
);

CREATE TYPE recipient_entity_type_enum AS ENUM (
    'individual',   -- Cá nhân
    'family',       -- Gia đình
    'school',       -- Trường học
    'shelter',      -- Mái ấm, trung tâm bảo trợ
    'organization'  -- Tổ chức
);

CREATE TYPE urgency_level_enum AS ENUM (
    'normal', -- Bình thường
    'soon',   -- Cần sớm
    'urgent'  -- Khẩn cấp
);

CREATE TYPE recipient_status_enum AS ENUM (
    'draft',           -- Nháp: đang điền dở, chưa gửi
    'pending',         -- Chờ duyệt: đã gửi, đợi Admin xác minh
    'needs_more_info', -- Cần bổ sung: Admin yêu cầu thêm giấy tờ
    'approved',        -- Đã duyệt: được phép tạo chiến dịch gây quỹ
    'rejected',        -- Bị từ chối: không đạt, được gửi hồ sơ mới
    'suspended'        -- Tạm khóa: có dấu hiệu vi phạm/tố cáo
);

CREATE TYPE recipient_document_type_enum AS ENUM (
    'id_card_front',                -- Ảnh CCCD mặt trước
    'id_card_back',                 -- Ảnh CCCD mặt sau
    'selfie_with_id',               -- Ảnh chân dung cầm CCCD
    'avatar',                       -- Ảnh đại diện công khai
    'guardian_id_card',             -- Ảnh CCCD người giám hộ
    'org_license',                  -- Giấy phép hoạt động / MST của tổ chức
    'local_authority_confirmation', -- Giấy xác nhận của chính quyền địa phương
    'circumstance_proof',           -- Giấy tờ chứng minh hoàn cảnh (bệnh án, hộ nghèo...)
    'situation_photo',              -- Hình ảnh thực tế hoàn cảnh (tối đa 10 ảnh)
    'intro_video',                  -- Video giới thiệu (tối đa 3 phút)
    'bank_card_or_statement'        -- Ảnh chụp thẻ / sao kê tài khoản
);

-- ----------------------------------------------------------------------------
-- 3. BẢNG CHÍNH: HỒ SƠ ĐĂNG KÝ NGƯỜI NHẬN (recipient_applications)
-- ----------------------------------------------------------------------------

CREATE TABLE recipient_applications (
    id                           BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    application_code             VARCHAR(50) NOT NULL UNIQUE, -- VD: RCP-2026-000123
    user_id                      BIGINT NOT NULL REFERENCES users(id) ON DELETE RESTRICT,

    -- Mục 2: Thông tin người đại diện
    full_name                    VARCHAR(150),
    date_of_birth                DATE,
    gender                       gender_enum,
    id_card_number               VARCHAR(20) UNIQUE,
    id_card_issue_date           DATE,
    id_card_issue_place          VARCHAR(255),

    -- Mục 3: Thông tin người giám hộ (nếu dưới 18 tuổi hoặc không đủ năng lực)
    has_guardian                 BOOLEAN NOT NULL DEFAULT FALSE,
    guardian_full_name           VARCHAR(150),
    guardian_relationship        guardian_relationship_enum,
    guardian_id_card_number      VARCHAR(20),
    guardian_phone               VARCHAR(15),

    -- Mục 4: Loại đối tượng và địa chỉ
    entity_type                  recipient_entity_type_enum,
    organization_name            VARCHAR(255),
    tax_code_or_license          VARCHAR(100),
    province_name                VARCHAR(100),
    district_name                VARCHAR(100),
    ward_name                    VARCHAR(100),
    address_detail               TEXT,
    household_member_count       INT CHECK (household_member_count IS NULL OR household_member_count > 0),

    -- Mục 5: Hoàn cảnh và nhu cầu
    circumstance_groups          TEXT[], -- VD: {'serious_illness', 'poor_household'}
    circumstance_description     TEXT,
    monthly_avg_income           NUMERIC(15, 2) CHECK (monthly_avg_income IS NULL OR monthly_avg_income >= 0),
    support_needs                TEXT[], -- VD: {'cash', 'medical'}
    expected_support_amount      NUMERIC(15, 2) CHECK (expected_support_amount IS NULL OR expected_support_amount >= 0),
    support_purpose              TEXT,
    urgency_level                urgency_level_enum NOT NULL DEFAULT 'normal',

    -- Mục 6: Thông tin người xác nhận / giới thiệu
    referrer_info                TEXT, -- Họ tên, chức vụ, SĐT để Admin liên hệ xác minh

    -- Mục 7: Thông tin nhận tiền
    bank_name                    VARCHAR(150),
    bank_account_number          VARCHAR(50),
    bank_account_holder          VARCHAR(150),
    bank_branch                  VARCHAR(150),
    e_wallet_phone               VARCHAR(15), -- MoMo, ZaloPay (tùy chọn)

    -- Mục 8: Cài đặt quyền riêng tư và cam kết
    mask_sensitive_info          BOOLEAN NOT NULL DEFAULT TRUE,
    show_donor_names             BOOLEAN NOT NULL DEFAULT TRUE,
    pledge_truthful_info         BOOLEAN NOT NULL DEFAULT FALSE,
    pledge_proper_fund_use       BOOLEAN NOT NULL DEFAULT FALSE,
    agreed_terms_privacy         BOOLEAN NOT NULL DEFAULT FALSE,

    -- Mục 9: Trạng thái & Quản trị
    status                       recipient_status_enum NOT NULL DEFAULT 'draft',
    submitted_at                 TIMESTAMPTZ,
    reviewed_by                  BIGINT REFERENCES users(id) ON DELETE SET NULL,
    reviewed_at                  TIMESTAMPTZ,
    verification_note            TEXT,
    reject_or_supplement_reason  TEXT,
    trust_score                  INT NOT NULL DEFAULT 0 CHECK (trust_score >= 0),

    created_at                   TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at                   TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    -- Ràng buộc định dạng CCCD/CMND (9 hoặc 12 chữ số)
    CONSTRAINT chk_recipient_id_card_format CHECK (
        id_card_number IS NULL OR id_card_number ~ '^[0-9]{9}$|^[0-9]{12}$'
    ),
    -- Ràng buộc khi gửi hồ sơ (không còn là nháp) phải cam kết đủ 3 mục & mô tả >= 200 ký tự
    CONSTRAINT chk_recipient_submit_requirements CHECK (
        status = 'draft' OR (
            full_name IS NOT NULL
            AND date_of_birth IS NOT NULL
            AND gender IS NOT NULL
            AND id_card_number IS NOT NULL
            AND entity_type IS NOT NULL
            AND circumstance_description IS NOT NULL
            AND char_length(circumstance_description) >= 200
            AND bank_name IS NOT NULL
            AND bank_account_number IS NOT NULL
            AND bank_account_holder IS NOT NULL
            AND pledge_truthful_info = TRUE
            AND pledge_proper_fund_use = TRUE
            AND agreed_terms_privacy = TRUE
        )
    ),
    -- Ràng buộc thông tin tổ chức khi chọn school / shelter / organization
    CONSTRAINT chk_recipient_org_required CHECK (
        status = 'draft'
        OR entity_type NOT IN ('school', 'shelter', 'organization')
        OR (organization_name IS NOT NULL AND tax_code_or_license IS NOT NULL)
    ),
    -- Ràng buộc thông tin người giám hộ khi has_guardian = TRUE
    CONSTRAINT chk_recipient_guardian_required CHECK (
        has_guardian = FALSE OR status = 'draft' OR (
            guardian_full_name IS NOT NULL
            AND guardian_relationship IS NOT NULL
            AND guardian_id_card_number IS NOT NULL
            AND guardian_phone IS NOT NULL
        )
    )
);

CREATE TRIGGER trg_recipient_applications_updated_at
    BEFORE UPDATE ON recipient_applications
    FOR EACH ROW EXECUTE FUNCTION set_updated_at();

-- ----------------------------------------------------------------------------
-- 4. BẢNG GIẤY TỜ & HÌNH ẢNH MINH CHỨNG (recipient_documents)
-- ----------------------------------------------------------------------------

CREATE TABLE recipient_documents (
    id               BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    application_id   BIGINT NOT NULL REFERENCES recipient_applications(id) ON DELETE CASCADE,
    doc_type         recipient_document_type_enum NOT NULL,
    file_url         VARCHAR(500) NOT NULL,
    mime_type        VARCHAR(100),
    file_size_bytes  BIGINT CHECK (file_size_bytes IS NULL OR file_size_bytes > 0),
    duration_seconds INT CHECK (duration_seconds IS NULL OR (duration_seconds > 0 AND duration_seconds <= 180)),      -- Video tối đa 3 phút
    is_encrypted     BOOLEAN NOT NULL DEFAULT TRUE, -- Giấy tờ cá nhân được lưu mã hóa, không công khai
    is_public        BOOLEAN NOT NULL DEFAULT FALSE,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT chk_recipient_doc_image_size CHECK (
        doc_type = 'intro_video' OR file_size_bytes IS NULL OR file_size_bytes <= 5242880 -- Ảnh/PDF tối đa 5MB
    )
);

-- ----------------------------------------------------------------------------
-- 5. BẢNG LỊCH SỬ XỬ LÝ HỒ SƠ (recipient_application_logs)
-- ----------------------------------------------------------------------------

CREATE TABLE recipient_application_logs (
    id             BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    application_id BIGINT NOT NULL REFERENCES recipient_applications(id) ON DELETE CASCADE,
    actor_id       BIGINT REFERENCES users(id) ON DELETE SET NULL,
    action         VARCHAR(100) NOT NULL, -- VD: created_draft, submitted, needs_more_info, approved, rejected, suspended
    old_status     recipient_status_enum,
    new_status     recipient_status_enum,
    note           TEXT,
    created_at     TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- ----------------------------------------------------------------------------
-- 6. INDEXES TỐI ƯU TRUY VẤN
-- ----------------------------------------------------------------------------

CREATE INDEX idx_recipient_applications_user_id ON recipient_applications(user_id);
CREATE INDEX idx_recipient_applications_status ON recipient_applications(status);
CREATE INDEX idx_recipient_applications_urgency_status ON recipient_applications(urgency_level, status)
    WHERE status IN ('pending', 'approved');
CREATE INDEX idx_recipient_documents_app_type ON recipient_documents(application_id, doc_type);
CREATE INDEX idx_recipient_application_logs_app_created ON recipient_application_logs(application_id, created_at DESC);
