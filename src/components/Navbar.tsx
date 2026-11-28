"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useState } from "react";
import {
  HeartHandshake,
  PackagePlus,
  UserCheck,
  ShieldCheck,
  Home,
  LogIn,
  LogOut,
  AlertTriangle,
  X,
  SlidersHorizontal,
} from "lucide-react";
import { useAuth } from "@/components/AuthProvider";
import { UserRole } from "@/types/donation";

const NAV_ITEMS: {
  href: string;
  label: string;
  icon: typeof Home;
  allowedRoles: UserRole[] | "all";
}[] = [
  { href: "/", label: "Trang chủ Sự kiện", icon: Home, allowedRoles: "all" },
  { href: "/donate", label: "Quyên góp", icon: PackagePlus, allowedRoles: ["donor"] },
  { href: "/recipient", label: "Phiếu nhận quyên góp", icon: UserCheck, allowedRoles: ["recipient"] },
  { href: "/admin", label: "Quản trị & Kho", icon: ShieldCheck, allowedRoles: ["admin"] },
];

const ROLE_BADGE: Record<UserRole, { label: string; cls: string }> = {
  donor: { label: "Người quyên góp", cls: "bg-emerald-100 text-emerald-800" },
  recipient: { label: "Người nhận", cls: "bg-amber-100 text-amber-800" },
  admin: { label: "Admin", cls: "bg-indigo-100 text-indigo-800" },
};

export function Navbar() {
  const pathname = usePathname();
  const router = useRouter();
  const { user, adminEditMode, toggleAdminEditMode, logout } = useAuth();
  const [deniedMsg, setDeniedMsg] = useState<string | null>(null);

  function canAccess(allowedRoles: UserRole[] | "all"): boolean {
    if (allowedRoles === "all") return true;
    if (!user) return false;
    if (user.role === "admin" && adminEditMode) return true;
    return allowedRoles.includes(user.role);
  }

  async function handleLogout() {
    await logout();
    setDeniedMsg(null);
    router.push("/auth");
  }

  return (
    <>
      <header className="sticky top-0 z-40 border-b border-slate-200 bg-white/95 backdrop-blur">
        <div className="mx-auto flex h-16 max-w-7xl items-center justify-between gap-4 px-4 sm:px-6 lg:px-8">
          <Link href="/" className="flex shrink-0 items-center gap-2.5 font-bold text-slate-900">
            <span className="flex h-9 w-9 items-center justify-center rounded-xl bg-emerald-600 text-white shadow-sm">
              <HeartHandshake className="h-5 w-5" />
            </span>
            <div className="leading-tight">
              <span className="block text-base tracking-tight">Tấm Lòng Vàng</span>
              <span className="block text-[11px] font-medium text-emerald-700">
                Quyên góp theo Sự kiện
              </span>
            </div>
          </Link>

          <nav className="flex items-center gap-1 sm:gap-2">
            {NAV_ITEMS.map((item) => {
              const Icon = item.icon;
              const active = pathname === item.href;
              const allowed = canAccess(item.allowedRoles);

              if (!allowed) {
                return (
                  <button
                    key={item.href}
                    type="button"
                    onClick={() =>
                      setDeniedMsg(
                        `Chỉ có quyền tư cách khác mới được truy cập mục "${item.label}".`
                      )
                    }
                    title="Chỉ có quyền tư cách khác mới được truy cập"
                    className="flex cursor-not-allowed items-center gap-1.5 rounded-lg px-3 py-2 text-sm font-medium text-slate-400 opacity-45 transition hover:bg-slate-100"
                  >
                    <Icon className="h-4 w-4 shrink-0" />
                    <span className="hidden md:inline">{item.label}</span>
                  </button>
                );
              }

              return (
                <Link
                  key={item.href}
                  href={item.href}
                  className={`flex items-center gap-1.5 rounded-lg px-3 py-2 text-sm font-medium transition-colors ${
                    active
                      ? "bg-emerald-50 text-emerald-700"
                      : "text-slate-700 hover:bg-slate-100 hover:text-slate-900"
                  }`}
                >
                  <Icon className="h-4 w-4 shrink-0" />
                  <span className="hidden md:inline">{item.label}</span>
                </Link>
              );
            })}
          </nav>

          <div className="flex shrink-0 items-center gap-2">
            {user?.role === "admin" && (
              <button
                type="button"
                onClick={toggleAdminEditMode}
                title="Bật/Tắt Full Access để Admin truy cập quan sát tất cả các mục"
                className={`inline-flex items-center gap-1.5 rounded-xl border px-3 py-1.5 text-xs font-semibold transition ${
                  adminEditMode
                    ? "border-amber-400 bg-amber-50 text-amber-800 shadow-xs"
                    : "border-slate-200 bg-white text-slate-600 hover:bg-slate-100"
                }`}
              >
                <SlidersHorizontal className="h-3.5 w-3.5" />
                <span className="hidden sm:inline">
                  Full Access: {adminEditMode ? "On" : "Off"}
                </span>
              </button>
            )}
            {user ? (
              <div className="flex items-center gap-2">
                <div className="hidden text-right sm:block">
                  <p className="text-xs font-semibold text-slate-900">{user.display_name}</p>
                  <span
                    className={`inline-block rounded-full px-2 py-0.5 text-[10px] font-semibold ${
                      ROLE_BADGE[user.role].cls
                    }`}
                  >
                    {ROLE_BADGE[user.role].label}
                  </span>
                </div>
                <button
                  type="button"
                  onClick={handleLogout}
                  title="Đăng xuất"
                  className="inline-flex items-center gap-1 rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs font-medium text-slate-600 transition hover:bg-slate-100"
                >
                  <LogOut className="h-3.5 w-3.5" />
                  <span className="hidden sm:inline">Đăng xuất</span>
                </button>
              </div>
            ) : (
              <Link
                href="/auth"
                className="inline-flex items-center gap-1.5 rounded-xl bg-emerald-600 px-3.5 py-2 text-xs font-semibold text-white shadow-xs transition hover:bg-emerald-700"
              >
                <LogIn className="h-3.5 w-3.5" />
                Đăng ký / Đăng nhập
              </Link>
            )}
          </div>
        </div>
      </header>

      {deniedMsg && (
        <div className="fixed bottom-5 right-5 z-50 flex max-w-md items-start gap-3 rounded-2xl border border-amber-300 bg-amber-50 p-4 text-sm text-amber-900 shadow-lg">
          <AlertTriangle className="mt-0.5 h-5 w-5 shrink-0 text-amber-600" />
          <div className="flex-1">
            <p className="font-semibold">Không có quyền truy cập</p>
            <p className="mt-0.5 text-xs text-amber-800">{deniedMsg}</p>
          </div>
          <button
            type="button"
            onClick={() => setDeniedMsg(null)}
            className="rounded-lg p-1 text-amber-700 hover:bg-amber-100"
          >
            <X className="h-4 w-4" />
          </button>
        </div>
      )}
    </>
  );
}
