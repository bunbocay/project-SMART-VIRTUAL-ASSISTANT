import { NextRequest, NextResponse } from "next/server";
import { getCurrentUser } from "@/lib/auth";
import { getMemoryStore } from "@/lib/store";
import { HandoverRecord, ReceiveTicket } from "@/types/donation";

function syncExpiredReceiveTickets(list: ReceiveTicket[]) {
  const now = Date.now();
  for (const t of list) {
    if (t.status === "editable" && t.edit_deadline && new Date(t.edit_deadline).getTime() <= now) {
      t.status = "pending";
    }
  }
}

export async function GET() {
  const user = await getCurrentUser();
  if (!user || (user.role !== "recipient" && user.role !== "admin")) {
    return NextResponse.json(
      { error: "Chỉ có quyền tư cách khác mới được truy cập" },
      { status: 403 }
    );
  }

  const store = getMemoryStore();
  syncExpiredReceiveTickets(store.receiveTickets);

  const list = (
    user.role === "recipient"
      ? store.receiveTickets.filter((t) => t.user_id === user.id)
      : store.receiveTickets
  ).map((t) => {
    const creator = store.users.find((u) => u.id === t.user_id);
    return {
      ...t,
      creator_full_name: creator?.full_name ?? t.recipient_name,
      creator_id_card_number: creator?.id_card_number,
      creator_date_of_birth: creator?.date_of_birth,
      creator_gender: creator?.gender,
    };
  });

  return NextResponse.json({ receiveTickets: list });
}

export async function POST(req: NextRequest) {
  const user = await getCurrentUser();
  if (!user || (user.role !== "recipient" && user.role !== "admin")) {
    return NextResponse.json(
      { error: "Chỉ tài khoản Người nhận quyên góp hoặc Admin (Mode chỉnh sửa) mới được tạo phiếu nhận quyên góp" },
      { status: 403 }
    );
  }

  try {
    const body = await req.json();
    const itemName = String(body.item_name ?? "").trim();
    const circumstanceDesc = String(body.circumstance_description ?? "").trim();
    if (!itemName) {
      return NextResponse.json({ error: "Vui lòng chọn món đồ cần nhận từ kho." }, { status: 400 });
    }
    if (circumstanceDesc.length < 200) {
      return NextResponse.json(
        { error: "Mô tả hoàn cảnh phải có tối thiểu 200 ký tự." },
        { status: 400 }
      );
    }

    const store = getMemoryStore();
    const nextId =
      store.receiveTickets.length > 0
        ? Math.max(...store.receiveTickets.map((t) => t.id)) + 1
        : 1;

    const now = new Date();
    const editDeadline = new Date(now.getTime() + 60 * 1000); // Mặc định 1 phút chỉnh sửa

    const ticket: ReceiveTicket = {
      id: nextId,
      receive_code: `RT-202611-${String(nextId).padStart(4, "0")}`,
      user_id: user.id,
      recipient_name: user.display_name,
      category_id: Number(body.category_id) || 1,
      category_name: String(body.category_name ?? ""),
      sub_category_id: String(body.sub_category_id ?? ""),
      sub_category_name: String(body.sub_category_name ?? ""),
      item_name: itemName,
      size: body.size ? String(body.size) : null,
      color: body.color ? String(body.color) : null,
      quantity: Math.max(1, Number(body.quantity) || 1),
      note: body.note ? String(body.note).trim() || null : null,
      circumstance_groups: Array.isArray(body.circumstance_groups) ? body.circumstance_groups : [],
      circumstance_description: circumstanceDesc,
      situation_images: Array.isArray(body.situation_images) ? body.situation_images.slice(0, 10) : [],
      intro_video_url: typeof body.intro_video_url === "string" ? body.intro_video_url.trim() || null : null,
      status: "editable",
      edit_deadline: editDeadline.toISOString(),
      reject_reason: null,
      created_at: now.toISOString(),
    };

    store.receiveTickets.unshift(ticket);
    return NextResponse.json({ receiveTicket: ticket }, { status: 201 });
  } catch {
    return NextResponse.json({ error: "Không thể tạo phiếu nhận quyên góp" }, { status: 400 });
  }
}

export async function PATCH(req: NextRequest) {
  const user = await getCurrentUser();
  if (!user) {
    return NextResponse.json({ error: "Vui lòng đăng nhập" }, { status: 401 });
  }

  try {
    const body = await req.json();
    const store = getMemoryStore();
    syncExpiredReceiveTickets(store.receiveTickets);

    // Admin quét ảnh QR phiếu nhận quyên góp ở Kho để trừ kho và chuyển trạng thái Đã trao tay
    if (body.action === "handover_by_qr") {
      if (user.role !== "admin") {
        return NextResponse.json(
          { error: "Chỉ tài khoản Admin mới được đối chiếu QR xuất kho." },
          { status: 403 }
        );
      }

      const code = String(body.receive_code ?? "").trim();
      const rt = store.receiveTickets.find((t) => t.receive_code === code);
      if (!rt) {
        return NextResponse.json(
          { error: `Không tìm thấy phiếu nhận quyên góp với mã QR "${code}".` },
          { status: 404 }
        );
      }
      if (rt.status === "distributed") {
        return NextResponse.json(
          { error: `Phiếu ${rt.receive_code} đã được trao tay trước đó.` },
          { status: 400 }
        );
      }
      if (rt.status !== "approved") {
        return NextResponse.json(
          { error: `Phiếu ${rt.receive_code} chưa ở trạng thái Đã tiếp nhận nên không thể xuất kho.` },
          { status: 400 }
        );
      }

      const whItem =
        store.warehouse.find(
          (w) =>
            w.status === "available" &&
            w.quantity >= rt.quantity &&
            w.item_name === rt.item_name &&
            (!rt.size || w.size === rt.size) &&
            (!rt.color || w.color === rt.color)
        ) ??
        store.warehouse.find(
          (w) =>
            w.status === "available" &&
            w.quantity >= rt.quantity &&
            w.item_name === rt.item_name
        );

      if (!whItem) {
        return NextResponse.json(
          { error: `Kho không đủ số lượng "${rt.item_name}" khả dụng để trao tay.` },
          { status: 400 }
        );
      }

      whItem.quantity -= rt.quantity;
      if (whItem.quantity <= 0) {
        whItem.quantity = rt.quantity;
        whItem.status = "distributed";
        whItem.condition_note = `${whItem.condition_note ? `${whItem.condition_note} • ` : ""}Đã trao tay (${rt.receive_code})`;
      } else {
        const nextWhId =
          store.warehouse.length > 0 ? Math.max(...store.warehouse.map((w) => w.id)) + 1 : 1;
        store.warehouse.unshift({
          ...whItem,
          id: nextWhId,
          quantity: rt.quantity,
          status: "distributed",
          condition_note: `${whItem.condition_note ? `${whItem.condition_note} • ` : ""}Đã trao tay (${rt.receive_code})`,
          created_at: new Date().toISOString(),
        });
      }

      const linkedDonation =
        store.tickets.find((t) => t.items[0]?.warehouse_item_id === whItem.id) ??
        store.tickets.find(
          (t) => t.status === "warehoused" && t.items[0]?.item_name === whItem.item_name
        ) ??
        null;

      if (linkedDonation) {
        linkedDonation.status = "distributed";
      }

      rt.status = "distributed";

      const nextHandoverId =
        store.handovers.length > 0 ? Math.max(...store.handovers.map((h) => h.id)) + 1 : 1;
      const handover: HandoverRecord = {
        id: nextHandoverId,
        receive_ticket_id: rt.id,
        receive_code: rt.receive_code,
        recipient_user_id: rt.user_id,
        recipient_name: rt.recipient_name,
        donation_ticket_id: linkedDonation?.id ?? null,
        donation_ticket_code: linkedDonation?.ticket_code ?? null,
        donor_user_id: linkedDonation?.user_id ?? null,
        donor_display_name: linkedDonation?.donor_display_name ?? "Nhà hảo tâm ẩn danh",
        donor_username: linkedDonation?.donor_username ?? "nha_hao_tam",
        item_name: rt.item_name,
        category_name: `${rt.category_name} › ${rt.sub_category_name}`,
        size: rt.size,
        color: rt.color,
        quantity: rt.quantity,
        handed_over_at: new Date().toISOString(),
      };
      store.handovers.unshift(handover);

      return NextResponse.json({ receiveTicket: rt, handover, warehouseItem: whItem });
    }

    const ticket = store.receiveTickets.find((t) => t.id === Number(body.id));
    if (!ticket) {
      return NextResponse.json({ error: "Không tìm thấy phiếu nhận quyên góp" }, { status: 404 });
    }

    if (body.action === "edit_by_recipient" || body.action === "supplement_by_recipient") {
      if (user.role !== "admin" && (user.role !== "recipient" || ticket.user_id !== user.id)) {
        return NextResponse.json({ error: "Bạn không có quyền chỉnh sửa phiếu này" }, { status: 403 });
      }
      if (body.action === "edit_by_recipient" && ticket.status !== "editable") {
        return NextResponse.json(
          { error: "Phiếu đã hết thời gian chỉnh sửa hoặc đã chuyển sang chờ duyệt." },
          { status: 400 }
        );
      }
      if (body.action === "supplement_by_recipient" && ticket.status !== "needs_more_info") {
        return NextResponse.json(
          { error: "Phiếu này không ở trạng thái Yêu cầu bổ sung." },
          { status: 400 }
        );
      }

      const itemName = String(body.item_name ?? "").trim();
      const circumstanceDesc = String(body.circumstance_description ?? "").trim();
      if (!itemName) {
        return NextResponse.json({ error: "Vui lòng chọn món đồ cần nhận từ kho." }, { status: 400 });
      }
      if (circumstanceDesc.length < 200) {
        return NextResponse.json(
          { error: "Mô tả hoàn cảnh phải có tối thiểu 200 ký tự." },
          { status: 400 }
        );
      }

      ticket.category_id = Number(body.category_id) || ticket.category_id;
      ticket.category_name = String(body.category_name ?? ticket.category_name);
      ticket.sub_category_id = String(body.sub_category_id ?? ticket.sub_category_id);
      ticket.sub_category_name = String(body.sub_category_name ?? ticket.sub_category_name);
      ticket.item_name = itemName;
      ticket.size = body.size ? String(body.size) : null;
      ticket.color = body.color ? String(body.color) : null;
      ticket.quantity = Math.max(1, Number(body.quantity) || 1);
      ticket.note = body.note ? String(body.note).trim() || null : null;
      ticket.circumstance_groups = Array.isArray(body.circumstance_groups)
        ? body.circumstance_groups
        : ticket.circumstance_groups;
      ticket.circumstance_description = circumstanceDesc;
      if (Array.isArray(body.situation_images)) {
        ticket.situation_images = body.situation_images.slice(0, 10);
      }
      ticket.intro_video_url =
        typeof body.intro_video_url === "string" ? body.intro_video_url.trim() || null : null;

      if (body.action === "supplement_by_recipient") {
        ticket.status = "pending";
      }

      return NextResponse.json({ receiveTicket: ticket });
    }

    if (user.role !== "admin") {
      return NextResponse.json(
        { error: "Chỉ tài khoản Admin mới được duyệt hoặc từ chối phiếu nhận quyên góp" },
        { status: 403 }
      );
    }

    if (
      body.status === "approved" ||
      body.status === "needs_more_info" ||
      body.status === "rejected" ||
      body.status === "distributed"
    ) {
      if (ticket.status !== "pending") {
        return NextResponse.json(
          { error: "Phiếu này đã được xử lý, không thể chọn lại tình trạng." },
          { status: 400 }
        );
      }
      ticket.status = body.status;
      if (typeof body.admin_note === "string" && body.admin_note.trim()) {
        ticket.admin_note = body.admin_note.trim();
      } else if (body.status === "needs_more_info" && !ticket.admin_note) {
        ticket.admin_note = "Vui lòng bổ sung thêm thông tin hoàn cảnh hoặc hình ảnh minh chứng.";
      }
      if (body.status === "rejected") {
        ticket.reject_reason =
          String(body.reject_reason ?? "").trim() ||
          "Hồ sơ hoặc số lượng yêu cầu chưa phù hợp với đợt phân phối.";
      }
    }

    return NextResponse.json({ receiveTicket: ticket });
  } catch {
    return NextResponse.json({ error: "Không thể cập nhật phiếu nhận quyên góp" }, { status: 400 });
  }
}
