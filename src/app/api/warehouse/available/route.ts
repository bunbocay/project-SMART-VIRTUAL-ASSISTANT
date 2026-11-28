import { NextResponse } from "next/server";
import { getCurrentUser } from "@/lib/auth";
import { getMemoryStore } from "@/lib/store";

export async function GET() {
  const user = await getCurrentUser();
  if (!user || (user.role !== "recipient" && user.role !== "admin")) {
    return NextResponse.json(
      { error: "Chỉ có quyền tư cách khác mới được truy cập" },
      { status: 403 }
    );
  }

  const store = getMemoryStore();
  const availableItems = store.warehouse.filter(
    (w) => w.status === "available" && w.quantity > 0
  );

  return NextResponse.json({ items: availableItems });
}
