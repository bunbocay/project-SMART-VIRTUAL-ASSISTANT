import { NextRequest, NextResponse } from "next/server";
import { getCurrentUser } from "@/lib/auth";
import { getMemoryStore } from "@/lib/store";
import { ReturnRequest } from "@/types/donation";

export async function GET() {
  const user = await getCurrentUser();
  if (!user || (user.role !== "donor" && user.role !== "admin")) {
    return NextResponse.json(
      { error: "Chỉ có quyền tư cách khác mới được truy cập" },
      { status: 403 }
    );
  }

  const store = getMemoryStore();
  const returns =
    user.role === "donor"
      ? store.returns.filter((r) => r.user_id === user.id)
      : store.returns;

  return NextResponse.json({ returns });
}

export async function POST(req: NextRequest) {
  const user = await getCurrentUser();
  if (!user || user.role !== "donor") {
    return NextResponse.json(
      { error: "Chỉ tài khoản Người quyên góp mới được tạo phiếu trả hàng" },
      { status: 403 }
    );
  }

  try {
    const body = await req.json();
    const store = getMemoryStore();
    const ticket = store.tickets.find(
      (t) => t.ticket_code === body.ticket_code?.trim() && t.user_id === user.id
    );
    if (!ticket) {
      return NextResponse.json(
        { error: "Không tìm thấy mã phiếu quyên góp thuộc tài khoản của bạn" },
        { status: 404 }
      );
    }

    const nextId = store.returns.length > 0 ? Math.max(...store.returns.map((r) => r.id)) + 1 : 1;
    const now = new Date();
    const lockDeadline = new Date(now.getTime() + 24 * 60 * 60 * 1000);
    const firstItem = ticket.items[0] ?? null;

    if (firstItem?.warehouse_item_id) {
      const wh = store.warehouse.find((w) => w.id === firstItem.warehouse_item_id);
      if (wh) wh.status = "temporarily_held";
    }

    const newReturn: ReturnRequest = {
      id: nextId,
      return_code: `RR-202611-${String(nextId).padStart(4, "0")}`,
      donation_ticket_id: ticket.id,
      ticket_code: ticket.ticket_code,
      donation_ticket_item_id: firstItem?.id ?? null,
      item_name: firstItem?.item_name,
      user_id: user.id,
      return_address: body.return_address?.trim() || "Chưa cung cấp địa chỉ",
      reason: body.reason?.trim() || null,
      status: "pending_lock",
      lock_deadline: lockDeadline.toISOString(),
      cancelled_at: null,
      created_at: now.toISOString(),
    };

    store.returns.unshift(newReturn);
    return NextResponse.json({ returnRequest: newReturn }, { status: 201 });
  } catch {
    return NextResponse.json({ error: "Không thể tạo phiếu trả hàng" }, { status: 400 });
  }
}

export async function PATCH(req: NextRequest) {
  const user = await getCurrentUser();
  if (!user || user.role !== "donor") {
    return NextResponse.json(
      { error: "Chỉ tài khoản Người quyên góp mới được hủy phiếu trả hàng của mình" },
      { status: 403 }
    );
  }

  try {
    const body = await req.json();
    const store = getMemoryStore();
    const rr = store.returns.find((r) => r.id === Number(body.id) && r.user_id === user.id);
    if (!rr) {
      return NextResponse.json(
        { error: "Không tìm thấy phiếu trả hàng thuộc tài khoản của bạn" },
        { status: 404 }
      );
    }

    if (body.action === "cancel_by_user") {
      rr.status = "cancelled_by_user";
      rr.cancelled_at = new Date().toISOString();

      const ticket = store.tickets.find((t) => t.id === rr.donation_ticket_id);
      const whId = ticket?.items[0]?.warehouse_item_id;
      if (whId) {
        const wh = store.warehouse.find((w) => w.id === whId);
        if (wh && wh.status === "temporarily_held") {
          wh.status = "available";
        }
      }
    }

    return NextResponse.json({ returnRequest: rr });
  } catch {
    return NextResponse.json({ error: "Không thể cập nhật phiếu trả hàng" }, { status: 400 });
  }
}
