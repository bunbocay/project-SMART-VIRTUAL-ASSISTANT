import Link from "next/link";
import {
  CalendarClock,
  PackageCheck,
  RotateCcw,
  ClipboardList,
  Sparkles,
  ArrowRight,
  Warehouse,
  Users,
} from "lucide-react";
import { getMemoryStore, SEED_CATEGORIES, SEED_EVENT } from "@/lib/store";

const PHASES = [
  {
    step: "Giai đoạn 1",
    title: "Tiếp nhận quyên góp",
    time: "01/10 – 05/12/2026",
    desc: "Khai báo trực tuyến, tải ảnh thực tế và gửi hàng qua bưu điện (mã QR) hoặc trực tiếp.",
    active: true,
    icon: PackageCheck,
  },
  {
    step: "Giai đoạn 2",
    title: "Khóa quyên góp & Mở trả hàng",
    time: "06/12 – 12/12/2026",
    desc: "Mở cổng tạo phiếu trả lại đồ nếu người gửi lỡ bỏ quên kỷ vật hoặc vật dụng quan trọng.",
    active: false,
    icon: RotateCcw,
  },
  {
    step: "Giai đoạn 3",
    title: "Chốt kho tập trung",
    time: "13/12 – 14/12/2026",
    desc: "Đóng cổng trả hàng, kiểm kê và chốt danh sách hiện vật sẵn sàng phân phát.",
    active: false,
    icon: Warehouse,
  },
  {
    step: "Giai đoạn 4",
    title: "Mở phiếu yêu cầu nhận đồ",
    time: "15/12 – 27/12/2026",
    desc: "Người cần hỗ trợ đã duyệt hồ sơ đăng ký nhận đồ theo giới hạn sự kiện (ẩn tồn kho).",
    active: false,
    icon: ClipboardList,
  },
  {
    step: "Giai đoạn 5",
    title: "Ghép nối & Trao tặng",
    time: "31/12/2026",
    desc: "Chạy thuật toán ghép nối công bằng theo size/loại đồ và trao tận tay người nhận.",
    active: false,
    icon: Sparkles,
  },
];

export default function HomePage() {
  const store = getMemoryStore();
  const totalWarehoused = store.warehouse
    .filter((w) => w.status === "available")
    .reduce((sum, w) => sum + w.quantity, 0);

  return (
    <div className="space-y-10">
      {/* Hero Section */}
      <section className="relative overflow-hidden rounded-3xl bg-gradient-to-br from-emerald-700 via-emerald-800 to-teal-900 p-8 text-white shadow-lg sm:p-12">
        <div className="max-w-3xl space-y-5">
          <div className="inline-flex items-center gap-2 rounded-full bg-white/15 px-3.5 py-1 text-xs font-semibold tracking-wide text-emerald-50 backdrop-blur">
            <CalendarClock className="h-3.5 w-3.5" />
            ĐANG MỞ CỔNG TIẾP NHẬN QUYÊN GÓP &bull; SỰ KIỆN 31/12/2026
          </div>
          <h1 className="text-3xl font-bold tracking-tight sm:text-4xl lg:text-5xl">
            {SEED_EVENT.name}
          </h1>
          <p className="text-base leading-relaxed text-emerald-100 sm:text-lg">
            {SEED_EVENT.description}
          </p>
          <div className="flex flex-wrap gap-3 pt-2">
            <Link
              href="/donate"
              className="inline-flex items-center gap-2 rounded-xl bg-white px-5 py-3 text-sm font-semibold text-emerald-800 shadow-sm transition hover:bg-emerald-50"
            >
              Tạo Phiếu Quyên Góp
              <ArrowRight className="h-4 w-4" />
            </Link>
            <Link
              href="/recipient"
              className="inline-flex items-center gap-2 rounded-xl border border-white/30 bg-white/10 px-5 py-3 text-sm font-semibold text-white backdrop-blur transition hover:bg-white/20"
            >
              Đăng ký Người nhận (Recipient)
            </Link>
          </div>
        </div>
      </section>

      {/* Quick Stats */}
      <section className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-xs">
          <p className="text-sm font-medium text-slate-500">Phiếu quyên góp đã tạo</p>
          <p className="mt-2 text-3xl font-bold text-slate-900">{store.tickets.length}</p>
          <p className="mt-1 text-xs text-emerald-700">Hỗ trợ QR bưu điện & gửi trực tiếp</p>
        </div>
        <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-xs">
          <p className="text-sm font-medium text-slate-500">Hiện vật sẵn sàng trong kho</p>
          <p className="mt-2 text-3xl font-bold text-emerald-700">{totalWarehoused}</p>
          <p className="mt-1 text-xs text-slate-500">Đã kiểm đếm & xác minh chất lượng</p>
        </div>
        <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-xs">
          <p className="text-sm font-medium text-slate-500">Hồ sơ Người nhận</p>
          <p className="mt-2 text-3xl font-bold text-slate-900">{store.recipients.length}</p>
          <p className="mt-1 text-xs text-amber-600">
            {store.recipients.filter((r) => r.status === "pending").length} hồ sơ đang chờ Admin duyệt
          </p>
        </div>
        <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-xs">
          <p className="text-sm font-medium text-slate-500">Giới hạn nhận / tài khoản</p>
          <p className="mt-2 text-3xl font-bold text-slate-900">
            {SEED_EVENT.max_request_tickets_per_user} phiếu
          </p>
          <p className="mt-1 text-xs text-slate-500">
            Tối đa {SEED_EVENT.max_items_per_ticket} món đồ mỗi phiếu yêu cầu
          </p>
        </div>
      </section>

      {/* Event Lifecycle Timeline */}
      <section className="space-y-4">
        <div className="flex items-center justify-between">
          <div>
            <h2 className="text-xl font-bold text-slate-900">Vòng đời Sự kiện 5 Giai đoạn</h2>
            <p className="text-sm text-slate-500">
              Gom hàng tập trung — Chốt kho minh bạch — Ghép nối công bằng
            </p>
          </div>
        </div>
        <div className="grid gap-4 md:grid-cols-5">
          {PHASES.map((phase) => {
            const Icon = phase.icon;
            return (
              <div
                key={phase.step}
                className={`flex flex-col justify-between rounded-2xl border p-5 transition ${
                  phase.active
                    ? "border-emerald-500 bg-emerald-50/60 shadow-sm"
                    : "border-slate-200 bg-white"
                }`}
              >
                <div>
                  <div className="flex items-center justify-between">
                    <span
                      className={`text-xs font-bold uppercase tracking-wider ${
                        phase.active ? "text-emerald-700" : "text-slate-400"
                      }`}
                    >
                      {phase.step}
                    </span>
                    <Icon
                      className={`h-5 w-5 ${phase.active ? "text-emerald-600" : "text-slate-400"}`}
                    />
                  </div>
                  <h3 className="mt-2 font-semibold text-slate-900">{phase.title}</h3>
                  <p className="mt-1 text-xs font-medium text-emerald-700">{phase.time}</p>
                  <p className="mt-2 text-xs leading-relaxed text-slate-600">{phase.desc}</p>
                </div>
                {phase.active && (
                  <span className="mt-4 inline-block w-fit rounded-full bg-emerald-600 px-2.5 py-0.5 text-[11px] font-semibold text-white">
                    Đang diễn ra
                  </span>
                )}
              </div>
            );
          })}
        </div>
      </section>

      {/* Categories & Role Portals */}
      <section className="grid gap-6 lg:grid-cols-3">
        <div className="rounded-2xl border border-slate-200 bg-white p-6 shadow-xs lg:col-span-2">
          <h2 className="text-lg font-bold text-slate-900">Danh mục hiện vật tiếp nhận</h2>
          <p className="mt-1 text-sm text-slate-500">
            Người quyên góp có thể chọn danh mục tương ứng khi khai báo phiếu trực tuyến.
          </p>
          <div className="mt-4 grid gap-3 sm:grid-cols-2">
            {SEED_CATEGORIES.map((cat) => (
              <div key={cat.id} className="rounded-xl border border-slate-100 bg-slate-50 p-3.5">
                <p className="font-semibold text-slate-800">{cat.name}</p>
                <p className="mt-0.5 text-xs text-slate-500">{cat.description}</p>
              </div>
            ))}
          </div>
        </div>

        <div className="flex flex-col justify-between rounded-2xl border border-slate-200 bg-white p-6 shadow-xs">
          <div>
            <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-amber-100 text-amber-700">
              <Users className="h-5 w-5" />
            </div>
            <h2 className="mt-4 text-lg font-bold text-slate-900">Truy cập nhanh theo vai trò</h2>
            <p className="mt-1 text-sm text-slate-500">
              Chuyển nhanh đến phân hệ bạn muốn thao tác hoặc kiểm thử quy trình.
            </p>
          </div>
          <div className="mt-6 space-y-2.5">
            <Link
              href="/donate"
              className="flex items-center justify-between rounded-xl border border-slate-200 px-4 py-3 text-sm font-medium text-slate-700 transition hover:border-emerald-300 hover:bg-emerald-50"
            >
              <span>Cổng Người quyên góp (Donor)</span>
              <ArrowRight className="h-4 w-4 text-slate-400" />
            </Link>
            <Link
              href="/recipient"
              className="flex items-center justify-between rounded-xl border border-slate-200 px-4 py-3 text-sm font-medium text-slate-700 transition hover:border-emerald-300 hover:bg-emerald-50"
            >
              <span>Đăng ký Hồ sơ Người nhận</span>
              <ArrowRight className="h-4 w-4 text-slate-400" />
            </Link>
            <Link
              href="/admin"
              className="flex items-center justify-between rounded-xl border border-slate-200 px-4 py-3 text-sm font-medium text-slate-700 transition hover:border-emerald-300 hover:bg-emerald-50"
            >
              <span>Bảng điều khiển Admin & Kho</span>
              <ArrowRight className="h-4 w-4 text-slate-400" />
            </Link>
          </div>
        </div>
      </section>
    </div>
  );
}
