"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { PackagePlus, UserCheck, ShieldCheck, AlertCircle, LogIn, UserPlus } from "lucide-react";
import { useAuth } from "@/components/AuthProvider";
import { UserRole } from "@/types/donation";

const ROLE_CARDS: {
  role: UserRole;
  title: string;
  desc: string;
  icon: typeof PackagePlus;
}[] = [
  {
    role: "donor",
    title: "Người quyên góp",
    desc: "Truy cập Trang chủ Sự kiện và Quyên góp & Trả hàng (chỉ xem phiếu của chính mình).",
    icon: PackagePlus,
  },
  {
    role: "recipient",
    title: "Người nhận quyên góp",
    desc: "Truy cập Trang chủ Sự kiện và Đăng ký Người nhận (chỉ xem hồ sơ của chính mình).",
    icon: UserCheck,
  },
  {
    role: "admin",
    title: "Admin",
    desc: "Truy cập Trang chủ Sự kiện và Quản trị & Kho (duyệt hồ sơ, kiểm đếm nhập kho).",
    icon: ShieldCheck,
  },
];

const DEMO_ACCOUNTS = [
  { label: "Người quyên góp (minhtam_92)", identifier: "minhtam_92", role: "donor" as UserRole },
  { label: "Người nhận (lothimai)", identifier: "lothimai", role: "recipient" as UserRole },
  { label: "Admin (admin_kho)", identifier: "admin_kho", role: "admin" as UserRole },
];

export default function AuthPage() {
  const router = useRouter();
  const { refreshUser } = useAuth();
  const [mode, setMode] = useState<"register" | "login">("register");
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  // Register state
  const [displayName, setDisplayName] = useState("");
  const [username, setUsername] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [selectedRole, setSelectedRole] = useState<UserRole>("donor");

  // Thông tin người đại diện (chỉ khi chọn quyền recipient)
  const [repFullName, setRepFullName] = useState("");
  const [repIdCard, setRepIdCard] = useState("");
  const [repDob, setRepDob] = useState("1990-01-01");
  const [repGender, setRepGender] = useState<"male" | "female" | "other">("female");

  // Login state
  const [identifier, setIdentifier] = useState("");
  const [loginPassword, setLoginPassword] = useState("");

  function redirectByRole(role: UserRole) {
    if (role === "donor") router.push("/donate");
    else if (role === "recipient") router.push("/recipient");
    else router.push("/admin");
  }

  async function handleRegister(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    setSubmitting(true);
    try {
      const res = await fetch("/api/auth/register", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          display_name: displayName,
          username,
          email,
          password,
          role: selectedRole,
          ...(selectedRole === "recipient"
            ? {
                full_name: repFullName,
                id_card_number: repIdCard,
                date_of_birth: repDob,
                gender: repGender,
              }
            : {}),
        }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || "Đăng ký thất bại");
      await refreshUser();
      redirectByRole(data.user.role);
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setSubmitting(false);
    }
  }

  async function handleLogin(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    setSubmitting(true);
    try {
      const res = await fetch("/api/auth/login", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ identifier, password: loginPassword }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || "Đăng nhập thất bại");
      await refreshUser();
      redirectByRole(data.user.role);
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setSubmitting(false);
    }
  }

  async function quickDemoLogin(id: string) {
    setError(null);
    setSubmitting(true);
    try {
      const res = await fetch("/api/auth/login", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ identifier: id, password: "password123" }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || "Đăng nhập thất bại");
      await refreshUser();
      redirectByRole(data.user.role);
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="mx-auto max-w-2xl space-y-6">
      <div className="text-center">
        <h1 className="text-2xl font-bold text-slate-900">Tài khoản & Phân quyền Hệ thống</h1>
        <p className="mt-1 text-sm text-slate-500">
          Chọn đúng 1 trong 3 tư cách khi đăng ký để hệ thống cấp quyền truy cập tương ứng.
        </p>
      </div>

      <div className="flex rounded-2xl border border-slate-200 bg-white p-1.5 shadow-xs">
        <button
          type="button"
          onClick={() => {
            setMode("register");
            setError(null);
          }}
          className={`flex flex-1 items-center justify-center gap-2 rounded-xl py-2.5 text-sm font-semibold transition ${
            mode === "register" ? "bg-emerald-600 text-white" : "text-slate-600 hover:bg-slate-50"
          }`}
        >
          <UserPlus className="h-4 w-4" />
          Đăng ký tài khoản mới
        </button>
        <button
          type="button"
          onClick={() => {
            setMode("login");
            setError(null);
          }}
          className={`flex flex-1 items-center justify-center gap-2 rounded-xl py-2.5 text-sm font-semibold transition ${
            mode === "login" ? "bg-emerald-600 text-white" : "text-slate-600 hover:bg-slate-50"
          }`}
        >
          <LogIn className="h-4 w-4" />
          Đăng nhập
        </button>
      </div>

      {error && (
        <div className="flex items-center gap-2 rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800">
          <AlertCircle className="h-4 w-4 shrink-0" />
          {error}
        </div>
      )}

      {mode === "register" ? (
        <form
          onSubmit={handleRegister}
          className="space-y-5 rounded-3xl border border-slate-200 bg-white p-6 shadow-xs sm:p-8"
        >
          <div className="space-y-2">
            <label className="block text-sm font-semibold text-slate-800">
              Chọn quyền tư cách (chỉ chọn 1 trong 3) *
            </label>
            <div className="grid gap-3 sm:grid-cols-3">
              {ROLE_CARDS.map((card) => {
                const Icon = card.icon;
                const active = selectedRole === card.role;
                return (
                  <button
                    key={card.role}
                    type="button"
                    onClick={() => setSelectedRole(card.role)}
                    className={`flex flex-col items-start rounded-2xl border p-4 text-left transition ${
                      active
                        ? "border-emerald-600 bg-emerald-50/70 ring-2 ring-emerald-500/20"
                        : "border-slate-200 bg-white hover:border-slate-300"
                    }`}
                  >
                    <Icon className={`h-5 w-5 ${active ? "text-emerald-700" : "text-slate-400"}`} />
                    <span className="mt-2 text-sm font-bold text-slate-900">{card.title}</span>
                    <span className="mt-1 text-xs leading-relaxed text-slate-500">{card.desc}</span>
                  </button>
                );
              })}
            </div>
          </div>

          <div className="grid gap-4 sm:grid-cols-2">
            <div>
              <label className="mb-1 block text-xs font-medium text-slate-700">Tên hiển thị *</label>
              <input
                required
                value={displayName}
                onChange={(e) => setDisplayName(e.target.value)}
                placeholder="VD: Nguyễn Văn A"
                className="w-full rounded-xl border border-slate-300 px-3.5 py-2.5 text-sm focus:border-emerald-500 focus:outline-none"
              />
            </div>
            <div>
              <label className="mb-1 block text-xs font-medium text-slate-700">Username (duy nhất) *</label>
              <input
                required
                value={username}
                onChange={(e) => setUsername(e.target.value)}
                placeholder="VD: nguyenvana_99"
                className="w-full rounded-xl border border-slate-300 px-3.5 py-2.5 text-sm focus:border-emerald-500 focus:outline-none"
              />
            </div>
            <div>
              <label className="mb-1 block text-xs font-medium text-slate-700">Email *</label>
              <input
                type="email"
                required
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder="email@gmail.com"
                className="w-full rounded-xl border border-slate-300 px-3.5 py-2.5 text-sm focus:border-emerald-500 focus:outline-none"
              />
            </div>
            <div>
              <label className="mb-1 block text-xs font-medium text-slate-700">Mật khẩu (&ge; 6 ký tự) *</label>
              <input
                type="password"
                minLength={6}
                required
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                placeholder="••••••"
                className="w-full rounded-xl border border-slate-300 px-3.5 py-2.5 text-sm focus:border-emerald-500 focus:outline-none"
              />
            </div>
          </div>

          {selectedRole === "recipient" && (
            <div className="space-y-3 rounded-2xl border border-amber-200 bg-amber-50/50 p-4">
              <p className="text-xs font-bold uppercase tracking-wider text-amber-800">
                Thông tin Người đại diện (bắt buộc cho Người nhận quyên góp)
              </p>
              <div className="grid gap-3 sm:grid-cols-2">
                <div>
                  <label className="mb-1 block text-xs font-medium text-slate-700">
                    Họ và tên (theo CCCD) *
                  </label>
                  <input
                    required
                    value={repFullName}
                    onChange={(e) => setRepFullName(e.target.value)}
                    placeholder="VD: Nguyễn Thị Hoa"
                    className="w-full rounded-xl border border-slate-300 bg-white px-3.5 py-2 text-sm focus:border-emerald-500 focus:outline-none"
                  />
                </div>
                <div>
                  <label className="mb-1 block text-xs font-medium text-slate-700">
                    Số CCCD/CMND (9 hoặc 12 số) *
                  </label>
                  <input
                    required
                    value={repIdCard}
                    onChange={(e) => setRepIdCard(e.target.value)}
                    placeholder="012345678901"
                    className="w-full rounded-xl border border-slate-300 bg-white px-3.5 py-2 text-sm focus:border-emerald-500 focus:outline-none"
                  />
                </div>
                <div>
                  <label className="mb-1 block text-xs font-medium text-slate-700">Ngày sinh *</label>
                  <input
                    type="date"
                    required
                    value={repDob}
                    onChange={(e) => setRepDob(e.target.value)}
                    className="w-full rounded-xl border border-slate-300 bg-white px-3.5 py-2 text-sm focus:border-emerald-500 focus:outline-none"
                  />
                </div>
                <div>
                  <label className="mb-1 block text-xs font-medium text-slate-700">Giới tính *</label>
                  <select
                    value={repGender}
                    onChange={(e) => setRepGender(e.target.value as "male" | "female" | "other")}
                    className="w-full rounded-xl border border-slate-300 bg-white px-3.5 py-2 text-sm focus:border-emerald-500 focus:outline-none"
                  >
                    <option value="female">Nữ</option>
                    <option value="male">Nam</option>
                    <option value="other">Khác</option>
                  </select>
                </div>
              </div>
            </div>
          )}

          <button
            type="submit"
            disabled={submitting}
            className="w-full rounded-xl bg-emerald-600 py-3 text-sm font-semibold text-white transition hover:bg-emerald-700 disabled:opacity-50"
          >
            {submitting ? "Đang tạo tài khoản..." : "Đăng ký & Kích hoạt quyền"}
          </button>
        </form>
      ) : (
        <div className="space-y-6 rounded-3xl border border-slate-200 bg-white p-6 shadow-xs sm:p-8">
          <form onSubmit={handleLogin} className="space-y-4">
            <div>
              <label className="mb-1 block text-xs font-medium text-slate-700">Username hoặc Email *</label>
              <input
                required
                value={identifier}
                onChange={(e) => setIdentifier(e.target.value)}
                placeholder="minhtam_92"
                className="w-full rounded-xl border border-slate-300 px-3.5 py-2.5 text-sm focus:border-emerald-500 focus:outline-none"
              />
            </div>
            <div>
              <label className="mb-1 block text-xs font-medium text-slate-700">Mật khẩu *</label>
              <input
                type="password"
                required
                value={loginPassword}
                onChange={(e) => setLoginPassword(e.target.value)}
                placeholder="••••••"
                className="w-full rounded-xl border border-slate-300 px-3.5 py-2.5 text-sm focus:border-emerald-500 focus:outline-none"
              />
            </div>
            <button
              type="submit"
              disabled={submitting}
              className="w-full rounded-xl bg-emerald-600 py-3 text-sm font-semibold text-white transition hover:bg-emerald-700 disabled:opacity-50"
            >
              {submitting ? "Đang đăng nhập..." : "Đăng nhập"}
            </button>
          </form>

          <div className="border-t border-slate-100 pt-5">
            <p className="mb-2.5 text-xs font-semibold uppercase tracking-wider text-slate-400">
              Đăng nhập nhanh tài khoản mẫu để kiểm thử quyền
            </p>
            <div className="grid gap-2 sm:grid-cols-3">
              {DEMO_ACCOUNTS.map((acc) => (
                <button
                  key={acc.identifier}
                  type="button"
                  disabled={submitting}
                  onClick={() => quickDemoLogin(acc.identifier)}
                  className="rounded-xl border border-slate-200 bg-slate-50 px-3 py-2 text-xs font-medium text-slate-700 transition hover:border-emerald-400 hover:bg-emerald-50"
                >
                  {acc.label}
                </button>
              ))}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
