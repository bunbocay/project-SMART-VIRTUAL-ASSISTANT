import { NextRequest, NextResponse } from "next/server";
import { getMemoryStore } from "@/lib/store";
import { SESSION_COOKIE_NAME, toSessionUser } from "@/lib/auth";

export async function POST(req: NextRequest) {
  try {
    const body = await req.json();
    const identifier = String(body.identifier ?? "").trim().toLowerCase();
    const password = String(body.password ?? "");

    const store = getMemoryStore();
    const user = store.users.find(
      (u) =>
        (u.username.toLowerCase() === identifier || u.email.toLowerCase() === identifier) &&
        u.password === password
    );

    if (!user) {
      return NextResponse.json(
        { error: "Sai tên đăng nhập/email hoặc mật khẩu." },
        { status: 401 }
      );
    }

    const sessionUser = toSessionUser(user);
    const res = NextResponse.json({ user: sessionUser });
    res.cookies.set(SESSION_COOKIE_NAME, JSON.stringify(sessionUser), {
      path: "/",
      httpOnly: false,
      sameSite: "lax",
      maxAge: 60 * 60 * 24 * 7,
    });
    return res;
  } catch {
    return NextResponse.json({ error: "Không thể đăng nhập." }, { status: 400 });
  }
}
