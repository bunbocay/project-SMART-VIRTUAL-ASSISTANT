import {
  SEED_CATEGORIES,
  SEED_EVENT,
  SEED_HANDOVERS,
  SEED_RECEIVE_TICKETS,
  SEED_RECIPIENTS,
  SEED_RETURNS,
  SEED_TICKETS,
  SEED_WAREHOUSE,
} from "./seed-data";
import {
  DonationTicket,
  HandoverRecord,
  ReceiveTicket,
  RecipientApplication,
  ReturnRequest,
  UserAccount,
  WarehouseItem,
} from "@/types/donation";

const SEED_USERS: UserAccount[] = [
  {
    id: 101,
    username: "minhtam_92",
    display_name: "Nguyễn Minh Tâm",
    email: "minhtam92@gmail.com",
    password: "password123",
    role: "donor",
    created_at: "2026-11-01T08:00:00+07:00",
  },
  {
    id: 201,
    username: "lothimai",
    display_name: "Lò Thị Mai",
    email: "lothimai@gmail.com",
    password: "password123",
    role: "recipient",
    full_name: "Lò Thị Mai",
    id_card_number: "014188001234",
    date_of_birth: "1988-05-14",
    gender: "female",
    created_at: "2026-11-02T08:00:00+07:00",
  },
  {
    id: 1,
    username: "admin_kho",
    display_name: "Quản trị viên Kho",
    email: "admin@tamlongvang.vn",
    password: "password123",
    role: "admin",
    created_at: "2026-10-01T08:00:00+07:00",
  },
];

interface MemoryStore {
  users: UserAccount[];
  tickets: DonationTicket[];
  warehouse: WarehouseItem[];
  returns: ReturnRequest[];
  recipients: RecipientApplication[];
  receiveTickets: ReceiveTicket[];
  handovers: HandoverRecord[];
}

declare global {
  var __donationMemoryStore: MemoryStore | undefined;
}

export function getMemoryStore(): MemoryStore {
  if (!global.__donationMemoryStore) {
    const tickets = structuredClone(SEED_TICKETS);
    const receiveTickets = structuredClone(SEED_RECEIVE_TICKETS);
    const defaultDeadline = new Date(Date.now() + 60 * 1000).toISOString();
    for (const t of tickets) {
      if (t.status === "editable") {
        t.edit_deadline = defaultDeadline;
      }
    }
    for (const rt of receiveTickets) {
      if (rt.status === "editable") {
        rt.edit_deadline = defaultDeadline;
      }
    }

    global.__donationMemoryStore = {
      users: structuredClone(SEED_USERS),
      tickets,
      warehouse: structuredClone(SEED_WAREHOUSE),
      returns: structuredClone(SEED_RETURNS),
      recipients: structuredClone(SEED_RECIPIENTS),
      receiveTickets,
      handovers: structuredClone(SEED_HANDOVERS),
    };
  }
  return global.__donationMemoryStore;
}

export { SEED_CATEGORIES, SEED_EVENT };
