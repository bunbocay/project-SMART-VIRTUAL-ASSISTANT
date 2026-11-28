export type UserRole = "donor" | "recipient" | "admin";

export interface UserAccount {
  id: number;
  username: string;
  display_name: string;
  email: string;
  password: string;
  role: UserRole;
  full_name?: string;
  id_card_number?: string;
  date_of_birth?: string;
  gender?: "male" | "female" | "other";
  created_at: string;
}

export type DeliveryMethod = "post_office" | "direct";

export type DonationTicketStatus =
  | "editable"
  | "locked"
  | "shipping"
  | "verifying"
  | "partial_rejected"
  | "rejected"
  | "warehoused"
  | "distributed"
  | "cancelled";

export type ItemVerificationStatus =
  | "pending"
  | "matched"
  | "quantity_mismatch"
  | "wrong_item"
  | "rejected";

export type DiscrepancyAction =
  | "none"
  | "awaiting_user_reply"
  | "missing_item_qr_issued"
  | "auto_updated_by_user"
  | "rejected_to_sender";

export type ReturnRequestStatus =
  | "pending_lock"
  | "locked"
  | "approved_shipping"
  | "returned"
  | "cancelled_by_user"
  | "rejected";

export type WarehouseItemStatus =
  | "available"
  | "temporarily_held"
  | "reserved"
  | "distributed";

export type RecipientStatus =
  | "draft"
  | "pending"
  | "needs_more_info"
  | "approved"
  | "rejected"
  | "suspended";

export type UrgencyLevel = "normal" | "soon" | "urgent";

export interface CharityEvent {
  id: number;
  name: string;
  description: string;
  donation_start_at: string;
  donation_end_at: string;
  return_start_at: string;
  return_end_at: string;
  request_start_at: string;
  request_end_at: string;
  distribution_date: string;
  max_request_tickets_per_user: number;
  max_items_per_ticket: number;
}

export interface Category {
  id: number;
  name: string;
  description: string;
}

export interface DonationTicketItem {
  id: number;
  donation_ticket_id: number;
  category_id: number;
  category_name?: string;
  verified_category_id?: number | null;
  verified_category_name?: string | null;
  item_name: string;
  verified_item_name?: string | null;
  declared_quantity: number;
  received_quantity: number | null;
  size: string | null;
  verified_size?: string | null;
  color: string | null;
  verified_color?: string | null;
  material: string | null;
  condition_note: string | null;
  verified_condition_note?: string | null;
  verification_status: ItemVerificationStatus;
  discrepancy_action: DiscrepancyAction;
  reject_reason: string | null;
  warehouse_item_id: number | null;
  image_url?: string;
  arrival_image_url?: string;
}

export interface DonationTicket {
  id: number;
  ticket_code: string;
  user_id: number;
  donor_username: string;
  donor_display_name: string;
  event_id: number;
  delivery_method: DeliveryMethod;
  status: DonationTicketStatus;
  edit_deadline: string | null;
  locked_at: string | null;
  qr_payload: string | null;
  admin_note: string | null;
  created_at: string;
  items: DonationTicketItem[];
}

export interface ReturnRequest {
  id: number;
  return_code: string;
  donation_ticket_id: number;
  ticket_code: string;
  donation_ticket_item_id: number | null;
  item_name?: string;
  user_id: number;
  return_address: string;
  reason: string | null;
  status: ReturnRequestStatus;
  lock_deadline: string;
  cancelled_at: string | null;
  created_at: string;
}

export interface WarehouseItem {
  id: number;
  event_id: number;
  category_id: number;
  category_name: string;
  item_name: string;
  quantity: number;
  size: string | null;
  color: string | null;
  material: string | null;
  condition_note: string | null;
  status: WarehouseItemStatus;
  created_at: string;
}

export interface RecipientApplication {
  id: number;
  application_code: string;
  user_id: number;
  full_name: string;
  date_of_birth: string;
  gender: "male" | "female" | "other";
  id_card_number: string;
  entity_type: "individual" | "family" | "school" | "shelter" | "organization";
  organization_name: string | null;
  province_name: string;
  district_name: string;
  ward_name: string;
  address_detail: string;
  circumstance_groups: string[];
  circumstance_description: string;
  support_needs: string[];
  expected_support_amount: number | null;
  support_purpose: string;
  urgency_level: UrgencyLevel;
  bank_name: string;
  bank_account_number: string;
  bank_account_holder: string;
  status: RecipientStatus;
  submitted_at: string | null;
  verification_note: string | null;
  reject_or_supplement_reason: string | null;
  trust_score: number;
  situation_images?: string[];
  intro_video_url?: string | null;
  requested_item?: {
    category_id: number;
    category_name: string;
    sub_category_id: string;
    sub_category_name: string;
    item_name: string;
    size: string | null;
    color: string | null;
    quantity: number;
  } | null;
}

export interface ReceiveTicket {
  id: number;
  receive_code: string;
  user_id: number;
  recipient_name: string;
  creator_full_name?: string;
  creator_id_card_number?: string;
  creator_date_of_birth?: string;
  creator_gender?: "male" | "female" | "other";
  category_id: number;
  category_name: string;
  sub_category_id: string;
  sub_category_name: string;
  item_name: string;
  size: string | null;
  color: string | null;
  quantity: number;
  note: string | null;
  circumstance_groups?: string[];
  circumstance_description?: string;
  situation_images?: string[];
  intro_video_url?: string | null;
  status: "editable" | "pending" | "needs_more_info" | "approved" | "distributed" | "rejected";
  edit_deadline: string | null;
  reject_reason?: string | null;
  admin_note?: string | null;
  created_at: string;
}

export interface HandoverRecord {
  id: number;
  receive_ticket_id: number;
  receive_code: string;
  recipient_user_id: number;
  recipient_name: string;
  donation_ticket_id: number | null;
  donation_ticket_code: string | null;
  donor_user_id: number | null;
  donor_display_name: string;
  donor_username: string;
  item_name: string;
  category_name: string;
  size: string | null;
  color: string | null;
  quantity: number;
  handed_over_at: string;
}
