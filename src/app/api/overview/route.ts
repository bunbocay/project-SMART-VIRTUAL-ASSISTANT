import { NextResponse } from "next/server";
import { safeQuery } from "@/lib/db";
import { getMemoryStore, SEED_CATEGORIES, SEED_EVENT } from "@/lib/store";

export async function GET() {
  const store = getMemoryStore();
  const dbEvents = await safeQuery("SELECT * FROM events ORDER BY id ASC LIMIT 1");
  const dbCategories = await safeQuery("SELECT * FROM categories ORDER BY id ASC");

  const event = dbEvents?.[0] ?? SEED_EVENT;
  const categories = dbCategories ?? SEED_CATEGORIES;

  return NextResponse.json({
    event,
    categories,
    stats: {
      totalTickets: store.tickets.length,
      warehousedItems: store.warehouse.filter((w) => w.status === "available").reduce((s, w) => s + w.quantity, 0),
      pendingRecipients: store.recipients.filter((r) => r.status === "pending").length,
      approvedRecipients: store.recipients.filter((r) => r.status === "approved").length,
      activeReturns: store.returns.filter((r) => r.status === "pending_lock" || r.status === "locked").length,
    },
    usingDatabase: Boolean(dbEvents),
  });
}
