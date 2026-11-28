import type { Metadata } from "next";
import "./globals.css";
import { Navbar } from "@/components/Navbar";
import { AuthProvider } from "@/components/AuthProvider";

export const metadata: Metadata = {
  title: "Thiện Nguyện Sự Kiện | Hệ thống Quyên góp & Điều phối Minh bạch",
  description:
    "Nền tảng quyên góp hiện vật theo sự kiện, quản lý phiếu quyên góp QR, đăng ký hồ sơ người nhận và đối soát kho minh bạch.",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="vi">
      <body className="min-h-screen bg-slate-50 text-slate-900 antialiased">
        <AuthProvider>
          <Navbar />
          <main className="mx-auto max-w-7xl px-4 py-8 sm:px-6 lg:px-8">{children}</main>
          <footer className="mt-16 border-t border-slate-200 bg-white py-8 text-center text-sm text-slate-500">
            <div className="mx-auto max-w-7xl px-4">
              Hệ thống Quyên góp Từ thiện Theo Sự kiện &bull; Minh bạch kho hàng &bull; Ghép nối công bằng
            </div>
          </footer>
        </AuthProvider>
      </body>
    </html>
  );
}
