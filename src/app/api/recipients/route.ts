import { NextRequest, NextResponse } from "next/server";
import { getCurrentUser } from "@/lib/auth";
import { getMemoryStore } from "@/lib/store";
import { RecipientApplication, RecipientStatus } from "@/types/donation";

export async function GET() {
  const user = await getCurrentUser();
  if (!user || (user.role !== "recipient" && user.role !== "admin")) {
    return NextResponse.json(
      { error: "Chỉ có quyền tư cách khác mới được truy cập" },
      { status: 403 }
    );
  }

  const store = getMemoryStore();
  const recipients =
    user.role === "recipient"
      ? store.recipients.filter((r) => r.user_id === user.id)
      : store.recipients;

  return NextResponse.json({ recipients });
}

export async function POST(req: NextRequest) {
  const user = await getCurrentUser();
  if (!user || (user.role !== "recipient" && user.role !== "admin")) {
    return NextResponse.json(
      { error: "Chỉ tài khoản Người nhận quyên góp hoặc Admin (Mode chỉnh sửa) mới được tạo hồ sơ nhận hỗ trợ" },
      { status: 403 }
    );
  }

  try {
    const body = await req.json();
    const store = getMemoryStore();

    const isDraft = body.status === "draft";
    if (!isDraft) {
      if (!body.full_name || !body.id_card_number || !body.circumstance_description) {
        return NextResponse.json({ error: "Vui lòng điền đầy đủ thông tin bắt buộc" }, { status: 400 });
      }
      if (String(body.circumstance_description).trim().length < 200) {
        return NextResponse.json(
          { error: "Mô tả hoàn cảnh phải có tối thiểu 200 ký tự" },
          { status: 400 }
        );
      }
      if (!/^[0-9]{9}$|^[0-9]{12}$/.test(String(body.id_card_number).trim())) {
        return NextResponse.json({ error: "Số CCCD/CMND phải gồm 9 hoặc 12 chữ số" }, { status: 400 });
      }
      const duplicate = store.recipients.some(
        (r) => r.id_card_number === String(body.id_card_number).trim()
      );
      if (duplicate) {
        return NextResponse.json({ error: "Số CCCD/CMND đã tồn tại trên hệ thống" }, { status: 409 });
      }
    }

    const nextId = store.recipients.length > 0 ? Math.max(...store.recipients.map((r) => r.id)) + 1 : 1;
    const appCode = `RCP-2026-${String(100 + nextId).padStart(6, "0")}`;

    const newApp: RecipientApplication = {
      id: nextId,
      application_code: appCode,
      user_id: user.id,
      full_name: body.full_name?.trim() || "Chưa cập nhật",
      date_of_birth: body.date_of_birth || "1990-01-01",
      gender: body.gender || "other",
      id_card_number: body.id_card_number?.trim() || "",
      entity_type: body.entity_type || "individual",
      organization_name: body.organization_name?.trim() || null,
      province_name: body.province_name?.trim() || "",
      district_name: body.district_name?.trim() || "",
      ward_name: body.ward_name?.trim() || "",
      address_detail: body.address_detail?.trim() || "",
      circumstance_groups: Array.isArray(body.circumstance_groups) ? body.circumstance_groups : [],
      circumstance_description: body.circumstance_description?.trim() || "",
      support_needs: Array.isArray(body.support_needs) ? body.support_needs : [],
      expected_support_amount: body.expected_support_amount ? Number(body.expected_support_amount) : null,
      support_purpose: body.support_purpose?.trim() || "",
      urgency_level: body.urgency_level || "normal",
      bank_name: body.bank_name?.trim() || "",
      bank_account_number: body.bank_account_number?.trim() || "",
      bank_account_holder: body.bank_account_holder?.trim() || "",
      status: isDraft ? "draft" : "pending",
      submitted_at: isDraft ? null : new Date().toISOString(),
      verification_note: null,
      reject_or_supplement_reason: null,
      trust_score: 0,
      situation_images: Array.isArray(body.situation_images) ? body.situation_images.slice(0, 10) : [],
      intro_video_url: typeof body.intro_video_url === "string" ? body.intro_video_url.trim() || null : null,
      requested_item: body.requested_item && typeof body.requested_item === "object"
        ? {
            category_id: Number(body.requested_item.category_id),
            category_name: String(body.requested_item.category_name ?? ""),
            sub_category_id: String(body.requested_item.sub_category_id ?? ""),
            sub_category_name: String(body.requested_item.sub_category_name ?? ""),
            item_name: String(body.requested_item.item_name ?? ""),
            size: body.requested_item.size ? String(body.requested_item.size) : null,
            color: body.requested_item.color ? String(body.requested_item.color) : null,
            quantity: Math.max(1, Number(body.requested_item.quantity) || 1),
          }
        : null,
    };

    store.recipients.unshift(newApp);
    return NextResponse.json({ recipient: newApp }, { status: 201 });
  } catch {
    return NextResponse.json({ error: "Không thể lưu hồ sơ người nhận" }, { status: 400 });
  }
}

export async function PATCH(req: NextRequest) {
  const user = await getCurrentUser();
  if (!user || user.role !== "admin") {
    return NextResponse.json(
      { error: "Chỉ tài khoản Admin mới được duyệt hồ sơ người nhận" },
      { status: 403 }
    );
  }

  try {
    const body = await req.json();
    const store = getMemoryStore();
    const app = store.recipients.find((r) => r.id === Number(body.id));
    if (!app) {
      return NextResponse.json({ error: "Không tìm thấy hồ sơ người nhận" }, { status: 404 });
    }

    if (body.status) {
      app.status = body.status as RecipientStatus;
    }
    if (body.verification_note !== undefined) {
      app.verification_note = body.verification_note;
    }
    if (body.reject_or_supplement_reason !== undefined) {
      app.reject_or_supplement_reason = body.reject_or_supplement_reason;
    }
    if (body.status === "approved" && app.trust_score === 0) {
      app.trust_score = 80;
    }

    return NextResponse.json({ recipient: app });
  } catch {
    return NextResponse.json({ error: "Không thể cập nhật hồ sơ" }, { status: 400 });
  }
}
