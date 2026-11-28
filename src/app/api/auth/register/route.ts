import { NextRequest, NextResponse } from "next/server";
import { getMemoryStore } from "@/lib/store";
import { SESSION_COOKIE_NAME, toSessionUser } from "@/lib/auth";
import { UserAccount, UserRole } from "@/types/donation";

const ALLOWED_ROLES: UserRole[] = ["donor", "recipient", "admin"];

export async function POST(req: NextRequest) {
  try {
    const body = await req.json();
    const username = String(body.username ?? "").trim();
    const displayName = String(body.display_name ?? "").trim();
    const email = String(body.email ?? "").trim().toLowerCase();
    const password = String(body.password ?? "");
    const role = body.role as UserRole;

    if (!username || !displayName || !email || password.length < 6) {
      return NextResponse.json(
        { error: "Vui lòng nhập đầy đủ tên đăng nhập, tên hiển thị, email và mật khẩu (>= 6 ký tự)." },
        { status: 400 }
      );
    }

    if (!ALLOWED_ROLES.includes(role)) {
      return NextResponse.json(
        { error: "Vui lòng chọn đúng 1 trong 3 quyền: Người quyên góp, Người nhận quyên góp hoặc Admin." },
        { status: 400 }
      );
    }

    const store = getMemoryStore();
    if (store.users.some((u) => u.username.toLowerCase() === username.toLowerCase())) {
      return NextResponse.json({ error: "Tên đăng nhập (username) đã tồn tại." }, { status: 409 });
    }
    if (store.users.some((u) => u.email.toLowerCase() === email)) {
      return NextResponse.json({ error: "Email đã được đăng ký cho tài khoản khác." }, { status: 409 });
    }

    let repFields: Pick<
      UserAccount,
      "full_name" | "id_card_number" | "date_of_birth" | "gender"
    > = {};
    if (role === "recipient") {
      const fullName = String(body.full_name ?? "").trim();
      const idCard = String(body.id_card_number ?? "").trim();
      const dob = String(body.date_of_birth ?? "").trim();
      const gender = body.gender as "male" | "female" | "other";
      if (!fullName || !idCard || !dob || !["male", "female", "other"].includes(gender)) {
        return NextResponse.json(
          { error: "Vui lòng điền đầy đủ Thông tin người đại diện (Họ tên, CCCD, Ngày sinh, Giới tính)." },
          { status: 400 }
        );
      }
      if (!/^[0-9]{9}$|^[0-9]{12}$/.test(idCard)) {
        return NextResponse.json(
          { error: "Số CCCD/CMND phải gồm 9 hoặc 12 chữ số." },
          { status: 400 }
        );
      }
      if (store.users.some((u) => u.id_card_number === idCard)) {
        return NextResponse.json(
          { error: "Số CCCD/CMND đã được đăng ký cho tài khoản khác." },
          { status: 409 }
        );
      }
      repFields = {
        full_name: fullName,
        id_card_number: idCard,
        date_of_birth: dob,
        gender,
      };
    }

    const nextId = store.users.length > 0 ? Math.max(...store.users.map((u) => u.id)) + 1 : 1;
    const newUser: UserAccount = {
      id: nextId,
      username,
      display_name: displayName,
      email,
      password,
      role,
      ...repFields,
      created_at: new Date().toISOString(),
    };

    store.users.push(newUser);
    const sessionUser = toSessionUser(newUser);
    const res = NextResponse.json({ user: sessionUser }, { status: 201 });
    res.cookies.set(SESSION_COOKIE_NAME, JSON.stringify(sessionUser), {
      path: "/",
      httpOnly: false,
      sameSite: "lax",
      maxAge: 60 * 60 * 24 * 7,
    });
    return res;
  } catch {
    return NextResponse.json({ error: "Không thể đăng ký tài khoản." }, { status: 400 });
  }
}
