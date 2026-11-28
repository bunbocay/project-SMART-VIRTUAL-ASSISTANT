import { NextRequest, NextResponse } from "next/server";
import { getCurrentUser } from "@/lib/auth";
import { COLOR_OPTIONS, findCatalogSelection, SIZE_OPTIONS } from "@/lib/catalog";
import { getMemoryStore } from "@/lib/store";
import { DonationTicket, DonationTicketStatus } from "@/types/donation";

function validateItemPayload(body: Record<string, unknown>) {
  const categoryId = Number(body.category_id);
  const subCategoryId = String(body.sub_category_id ?? "");
  const rawItemName = String(body.item_name ?? "").trim();
  const { main, sub, matchedItem } = findCatalogSelection(categoryId, subCategoryId, rawItemName);

  if (!main || !sub || !matchedItem) {
    return { error: "Vui lòng chọn đúng danh mục và tên món đồ từ danh sách đề xuất chuẩn." };
  }

  let validatedSize: string | null = null;
  if (sub.sizeType !== "none") {
    const requestedSize = String(body.size ?? "").trim();
    if (!SIZE_OPTIONS[sub.sizeType].includes(requestedSize)) {
      return { error: "Vui lòng chọn đúng kích cỡ (size) chuẩn từ danh sách." };
    }
    validatedSize = requestedSize;
  }

  let validatedColor: string | null = null;
  if (sub.hasColor) {
    const requestedColor = String(body.color ?? "").trim();
    if (!COLOR_OPTIONS.includes(requestedColor)) {
      return { error: "Vui lòng chọn đúng màu sắc chuẩn từ danh sách." };
    }
    validatedColor = requestedColor;
  }

  return {
    main,
    sub,
    matchedItem,
    validatedSize,
    validatedColor,
    quantity: Math.max(1, Number(body.declared_quantity) || 1),
    conditionNote: String(body.condition_note ?? "").trim() || "Còn tốt",
    imageUrl: typeof body.image_url === "string" && body.image_url ? body.image_url : undefined,
  };
}

function syncExpiredEditableTickets(tickets: DonationTicket[]) {
  const now = Date.now();
  for (const t of tickets) {
    if (t.status === "editable" && t.edit_deadline && new Date(t.edit_deadline).getTime() <= now) {
      t.status = "locked";
      t.locked_at = t.locked_at ?? t.edit_deadline;
    }
  }
}

export async function GET() {
  const user = await getCurrentUser();
  if (!user || (user.role !== "donor" && user.role !== "admin")) {
    return NextResponse.json(
      { error: "Chỉ có quyền tư cách khác mới được truy cập" },
      { status: 403 }
    );
  }

  const store = getMemoryStore();
  syncExpiredEditableTickets(store.tickets);
  if (user.role === "donor") {
    return NextResponse.json({
      tickets: store.tickets.filter((t) => t.user_id === user.id),
      warehouse: [],
    });
  }

  return NextResponse.json({
    tickets: store.tickets,
    warehouse: store.warehouse,
  });
}

export async function POST(req: NextRequest) {
  const user = await getCurrentUser();
  if (!user || (user.role !== "donor" && user.role !== "admin")) {
    return NextResponse.json(
      { error: "Chỉ tài khoản Người quyên góp hoặc Admin (Mode chỉnh sửa) mới được tạo phiếu quyên góp" },
      { status: 403 }
    );
  }

  try {
    const body = (await req.json()) as Record<string, unknown>;
    const validated = validateItemPayload(body);
    if ("error" in validated) {
      return NextResponse.json({ error: validated.error }, { status: 400 });
    }

    const store = getMemoryStore();
    const nextId = store.tickets.length > 0 ? Math.max(...store.tickets.map((t) => t.id)) + 1 : 1;
    const ticketCode = `DT-202611-${String(nextId).padStart(4, "0")}`;
    const now = new Date();
    const editDeadline = new Date(now.getTime() + 60 * 1000); // Mặc định cho phép sửa trong 1 phút

    const newTicket: DonationTicket = {
      id: nextId,
      ticket_code: ticketCode,
      user_id: user.id,
      donor_username: user.username,
      donor_display_name: user.display_name,
      event_id: 1,
      delivery_method: body.delivery_method === "direct" ? "direct" : "post_office",
      status: "editable",
      edit_deadline: editDeadline.toISOString(),
      locked_at: null,
      qr_payload: JSON.stringify({ ticket: ticketCode, eventId: 1 }),
      admin_note: null,
      created_at: now.toISOString(),
      items: [
        {
          id: nextId * 10 + 1,
          donation_ticket_id: nextId,
          category_id: validated.main.id,
          category_name: `${validated.main.name} › ${validated.sub.name}`,
          item_name: validated.matchedItem,
          declared_quantity: validated.quantity,
          received_quantity: null,
          size: validated.validatedSize,
          color: validated.validatedColor,
          material: typeof body.material === "string" ? body.material.trim() || null : null,
          condition_note: validated.conditionNote,
          verification_status: "pending",
          discrepancy_action: "none",
          reject_reason: null,
          warehouse_item_id: null,
          image_url: validated.imageUrl,
        },
      ],
    };

    store.tickets.unshift(newTicket);
    return NextResponse.json({ ticket: newTicket }, { status: 201 });
  } catch {
    return NextResponse.json({ error: "Dữ liệu phiếu quyên góp không hợp lệ" }, { status: 400 });
  }
}

export async function PATCH(req: NextRequest) {
  const user = await getCurrentUser();
  if (!user) {
    return NextResponse.json({ error: "Vui lòng đăng nhập" }, { status: 401 });
  }

  try {
    const body = (await req.json()) as Record<string, unknown>;
    const store = getMemoryStore();
    syncExpiredEditableTickets(store.tickets);

    if (body.action === "scan_qr") {
      if (user.role !== "admin") {
        return NextResponse.json(
          { error: "Chỉ tài khoản Admin mới được quét QR tiếp nhận phiếu" },
          { status: 403 }
        );
      }
      const code = String(body.ticket_code ?? "").trim();
      const scanned = store.tickets.find((t) => t.ticket_code === code);
      if (!scanned) {
        return NextResponse.json(
          { error: `Không tìm thấy phiếu quyên góp với mã QR "${code}".` },
          { status: 404 }
        );
      }
      if (scanned.status === "editable" || scanned.status === "locked" || scanned.status === "shipping") {
        scanned.status = "verifying";
        scanned.locked_at = scanned.locked_at ?? new Date().toISOString();
      }
      return NextResponse.json({ ticket: scanned });
    }

    const ticket = store.tickets.find((t) => t.id === Number(body.id));
    if (!ticket) {
      return NextResponse.json({ error: "Không tìm thấy phiếu quyên góp" }, { status: 404 });
    }

    // Chỉnh sửa phiếu bởi Người quyên góp (hoặc Admin ở Mode chỉnh sửa, chỉ khi status === 'editable')
    if (body.action === "edit_by_donor") {
      if (user.role !== "admin" && (user.role !== "donor" || ticket.user_id !== user.id)) {
        return NextResponse.json(
          { error: "Bạn không có quyền chỉnh sửa phiếu này" },
          { status: 403 }
        );
      }
      if (ticket.status !== "editable") {
        return NextResponse.json(
          { error: "Phiếu đã khóa hoặc đang xử lý, không thể chỉnh sửa" },
          { status: 400 }
        );
      }

      const validated = validateItemPayload(body);
      if ("error" in validated) {
        return NextResponse.json({ error: validated.error }, { status: 400 });
      }

      ticket.delivery_method = body.delivery_method === "direct" ? "direct" : "post_office";
      const item = ticket.items[0];
      if (item) {
        item.category_id = validated.main.id;
        item.category_name = `${validated.main.name} › ${validated.sub.name}`;
        item.item_name = validated.matchedItem;
        item.declared_quantity = validated.quantity;
        item.size = validated.validatedSize;
        item.color = validated.validatedColor;
        item.condition_note = validated.conditionNote;
        if (validated.imageUrl) {
          item.image_url = validated.imageUrl;
        }
      }

      return NextResponse.json({ ticket });
    }

    // Các thao tác quản trị kho dành riêng cho Admin
    if (user.role !== "admin") {
      return NextResponse.json(
        { error: "Chỉ tài khoản Admin mới được xác minh và nhập kho" },
        { status: 403 }
      );
    }

    if (body.action === "reject_ticket") {
      if (ticket.status === "warehoused" || ticket.status === "distributed" || ticket.status === "rejected") {
        return NextResponse.json(
          { error: "Phiếu này đã nhập kho hoặc đã xử lý xong, không thể từ chối." },
          { status: 400 }
        );
      }
      const reason =
        String(body.admin_note ?? "").trim() ||
        "Món đồ không đạt yêu cầu tiếp nhận hoặc sai mô tả.";
      const item = ticket.items[0];
      if (item) {
        item.verification_status = "rejected";
        item.discrepancy_action = "rejected_to_sender";
        item.reject_reason = reason;
        item.received_quantity = 0;
        if (typeof body.arrival_image_url === "string" && body.arrival_image_url) {
          item.arrival_image_url = body.arrival_image_url;
        }
      }
      ticket.status = "rejected";
      ticket.locked_at = ticket.locked_at ?? new Date().toISOString();
      ticket.admin_note = reason;
      return NextResponse.json({ ticket });
    }

    if (body.action === "verify_and_warehouse") {
      if (ticket.status === "warehoused" || ticket.status === "distributed" || ticket.status === "rejected") {
        return NextResponse.json(
          { error: "Phiếu này đã nhập kho hoặc đã xử lý xong, không thể xác minh lại." },
          { status: 400 }
        );
      }
      const receivedQty = Math.max(0, Number(body.received_quantity ?? ticket.items[0]?.declared_quantity ?? 1));
      const item = ticket.items[0];
      if (item) {
        item.received_quantity = receivedQty;
        if (body.verified_category_id && body.verified_sub_category_id && body.verified_item_name) {
          const { main, sub, matchedItem } = findCatalogSelection(
            Number(body.verified_category_id),
            String(body.verified_sub_category_id),
            String(body.verified_item_name).trim()
          );
          if (main && sub && matchedItem) {
            item.verified_category_id = main.id;
            item.verified_category_name = `${main.name} › ${sub.name}`;
            item.verified_item_name = matchedItem;
          }
        } else if (typeof body.verified_item_name === "string" && body.verified_item_name.trim()) {
          item.verified_item_name = body.verified_item_name.trim();
        }
        if (body.verified_size !== undefined) {
          item.verified_size = typeof body.verified_size === "string" ? body.verified_size.trim() || null : null;
        }
        if (body.verified_color !== undefined) {
          item.verified_color = typeof body.verified_color === "string" ? body.verified_color.trim() || null : null;
        }
        if (typeof body.verified_condition_note === "string") {
          item.verified_condition_note = body.verified_condition_note.trim() || null;
        }
        if (typeof body.arrival_image_url === "string" && body.arrival_image_url) {
          item.arrival_image_url = body.arrival_image_url;
        }
        if (receivedQty === 0) {
          item.verification_status = "rejected";
          item.reject_reason = String(body.admin_note ?? "") || "Không nhận được món đồ thực tế.";
          ticket.status = "rejected";
        } else if (receivedQty !== item.declared_quantity) {
          item.verification_status = "quantity_mismatch";
          item.discrepancy_action = (body.discrepancy_action as typeof item.discrepancy_action) || "auto_updated_by_user";
          ticket.status = "warehoused";
        } else {
          item.verification_status = "matched";
          ticket.status = "warehoused";
        }

        if (receivedQty > 0 && !item.warehouse_item_id) {
          const whId = store.warehouse.length > 0 ? Math.max(...store.warehouse.map((w) => w.id)) + 1 : 1;
          store.warehouse.unshift({
            id: whId,
            event_id: ticket.event_id,
            category_id: item.verified_category_id ?? item.category_id,
            category_name: item.verified_category_name ?? item.category_name ?? "Khác",
            item_name: item.verified_item_name ?? item.item_name,
            quantity: receivedQty,
            size: item.verified_size !== undefined ? item.verified_size : item.size,
            color: item.verified_color !== undefined ? item.verified_color : item.color,
            material: item.material,
            condition_note: item.verified_condition_note ?? item.condition_note,
            status: "available",
            created_at: new Date().toISOString(),
          });
          item.warehouse_item_id = whId;
        }
      }
      ticket.locked_at = ticket.locked_at ?? new Date().toISOString();
      if (typeof body.admin_note === "string") {
        ticket.admin_note = body.admin_note || ticket.admin_note;
      }
    } else if (body.status) {
      ticket.status = body.status as DonationTicketStatus;
      if (body.status === "locked") {
        ticket.locked_at = new Date().toISOString();
      }
      if (typeof body.admin_note === "string") {
        ticket.admin_note = body.admin_note;
      }
    }

    return NextResponse.json({ ticket });
  } catch {
    return NextResponse.json({ error: "Không thể cập nhật phiếu" }, { status: 400 });
  }
}
