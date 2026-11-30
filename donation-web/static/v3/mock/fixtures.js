/**
 * Synthetic fixtures cho local dev preview (Mốc U2).
 * Khớp shape của app/v3/contracts.py (DonationOut, RequestOut, TokenOut, RunOut, ResultOut).
 * KHÔNG PHẢI chính sách thật, KHÔNG PHẢI kết quả thật, KHÔNG gọi API ghi DB.
 */

export const MOCK_USERS = {
  DONOR: { id: 101, username: "donor_demo", display_name: "Minh An (Mô phỏng)", role: "DONOR" },
  RECIPIENT: { id: 202, username: "recipient_demo", display_name: "Thanh Bình (Mô phỏng)", role: "RECIPIENT" },
  ADMIN: { id: 1, username: "admin_demo", display_name: "Quản trị F6U (Mô phỏng)", role: "ADMIN" },
};

export const MOCK_DONATIONS = [
  {
    id: 501,
    status: "PENDING_REVIEW",
    revision: 1,
    created_at: "2026-11-26T09:00:00Z",
    updated_at: "2026-11-26T09:15:00Z",
    approved_at: null,
    lines: [
      {
        id: 5011,
        line_order: 1,
        item_type_id: "NOTEBOOK",
        subtype: "LINED",
        attributes: { paper_size: "A5", pages: 100, blank_pages: 80 },
        quantity: 5,
        approved_quantity: 0,
        condition: "USABLE",
        expiry_date: null,
        image_ids: [901],
      },
      {
        id: 5012,
        line_order: 2,
        item_type_id: "BACKPACK",
        subtype: "SCHOOL",
        attributes: { size: "MEDIUM", laptop_compartment: "NO" },
        quantity: 1,
        approved_quantity: 0,
        condition: "GOOD",
        expiry_date: null,
        image_ids: [902],
      },
    ],
  },
  {
    id: 502,
    status: "APPROVED",
    revision: 1,
    created_at: "2026-11-25T13:00:00Z",
    updated_at: "2026-11-25T14:20:00Z",
    approved_at: "2026-11-25T14:20:00Z",
    lines: [
      {
        id: 5021,
        line_order: 1,
        item_type_id: "SHOES",
        subtype: "SNEAKERS",
        attributes: { size_eu: 39, complete_pair: "YES" },
        quantity: 2,
        approved_quantity: 2,
        condition: "GOOD",
        expiry_date: null,
        image_ids: [903],
      },
    ],
  },
];

export const MOCK_REQUESTS = [
  {
    id: 601,
    purpose: "Dụng cụ học tập cá nhân",
    status: "APPROVED",
    revision: 1,
    created_at: "2026-11-25T08:00:00Z",
    updated_at: "2026-11-25T08:05:00Z",
    approved_at: "2026-11-25T08:05:00Z",
    lines: [
      {
        id: 6011,
        line_order: 1,
        item_type_id: "NOTEBOOK",
        subtype: null,
        requirements: { paper_size: "A5" },
        quantity: 4,
        min_condition: "USABLE",
        approved_quantity: 4,
        token_cost: 1,
        reserved_quantity: 2,
        received_quantity: 1,
        remaining_quantity: 1,
      },
    ],
  },
];

export const MOCK_TOKEN_PREVIEW = {
  note: "Số minh họa bố cục — chính sách quota thực tế chờ ADR01/02",
  period: "2026-11",
  allowance: 20,
  held: 4,
  used: 3,
  available: 13,
};

export const MOCK_RUNS = [
  {
    id: 12,
    algorithm: "A",
    status: "PROPOSED",
    created_at: "2026-11-26T10:00:00Z",
    proposal: { algorithm: "A", lines: [{ lot_id: 101, request_line_id: 6011, quantity: 3 }], metrics: {} },
  },
  {
    id: 11,
    algorithm: "B",
    status: "STALE",
    created_at: "2026-11-25T16:30:00Z",
    proposal: { algorithm: "B", lines: [], metrics: {} },
  },
];

export const MOCK_RESULTS = [
  {
    commitment_id: 31,
    run_id: 12,
    lot_id: 101,
    request_line_id: 6011,
    item_type_id: "NOTEBOOK",
    quantity: 4,
    received_quantity: 1,
    cancelled_quantity: 1,
    reserved_quantity: 2,
    ready_at: "2026-11-26T10:05:00Z",
  },
];