"use client";

import Link from "next/link";
import { ShieldAlert, LogIn, Home, SlidersHorizontal } from "lucide-react";
import { useAuth } from "@/components/AuthProvider";
import { UserRole } from "@/types/donation";

const ROLE_NAMES: Record<UserRole, string> = {
  donor: "Người quyên góp",
  recipient: "Người nhận quyên góp",
  admin: "Admin",
};

export function RoleGuard({
  allowedRole,
  children,
}: {
  allowedRole: UserRole;
  children: React.ReactNode;
}) {
  const { user, loading, adminEditMode } = useAuth();

  if (loading) {
    return (
      <div className="rounded-2xl border border-slate-200 bg-white p-10 text-center text-sm text-slate-500">
        Đang kiểm tra quyền truy cập...
      </div>
    );
  }

  const isAdminObserving = user?.role === "admin" && adminEditMode && allowedRole !== "admin";

  if (!user || (user.role !== allowedRole && !isAdminObserving)) {
    return (
      <div className="mx-auto max-w-lg rounded-3xl border border-amber-200 bg-white p-8 text-center shadow-sm">
        <div className="mx-auto flex h-12 w-12 items-center justify-center rounded-2xl bg-amber-100 text-amber-700">
          <ShieldAlert className="h-6 w-6" />
        </div>
        <h2 className="mt-4 text-xl font-bold text-slate-900">
          Chỉ có quyền tư cách khác mới được truy cập
        </h2>
        <p className="mt-2 text-sm text-slate-600">
          Mục này chỉ dành cho tài khoản có quyền <strong>{ROLE_NAMES[allowedRole]}</strong>.
          {user ? (
            <>
              {" "}
              Tài khoản hiện tại của bạn đang là <strong>{ROLE_NAMES[user.role]}</strong>.
            </>
          ) : (
            " Bạn chưa đăng nhập tài khoản."
          )}
        </p>
        <div className="mt-6 flex flex-wrap justify-center gap-3">
          <Link
            href="/"
            className="inline-flex items-center gap-1.5 rounded-xl border border-slate-200 px-4 py-2.5 text-sm font-medium text-slate-700 hover:bg-slate-50"
          >
            <Home className="h-4 w-4" />
            Về Trang chủ
          </Link>
          <Link
            href="/auth"
            className="inline-flex items-center gap-1.5 rounded-xl bg-emerald-600 px-4 py-2.5 text-sm font-semibold text-white hover:bg-emerald-700"
          >
            <LogIn className="h-4 w-4" />
            Đăng ký / Đổi tài khoản
          </Link>
        </div>
      </div>
    );
  }

  return (
    <>
      {isAdminObserving && (
        <div className="mb-6 flex items-center gap-2 rounded-xl border border-amber-200 bg-amber-50 px-4 py-2.5 text-xs font-medium text-amber-900">
          <SlidersHorizontal className="h-4 w-4 shrink-0 text-amber-700" />
          <span>
            Bạn đang truy cập mục <strong>{ROLE_NAMES[allowedRole]}</strong> bằng chế độ{" "}
            <strong>Full Access (Admin)</strong> để quan sát toàn bộ dữ liệu hệ thống.
          </span>
        </div>
      )}
      {children}
    </>
  );
}
