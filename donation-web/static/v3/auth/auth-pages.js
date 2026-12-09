/**
 * Trang chủ Xiu Nhiều "Tráo" + Đăng nhập thật + Đăng ký thật (/api/v3/auth/* & /api/v3/health).
 * Giữ nguyên contract RegisterIn / LoginIn; chỉ tài khoản cá nhân; không cho đăng ký ADMIN; không trim mật khẩu.
 */
import { api, ApiError } from "../shared/api-client.js";
import { announce, clear, createAlert, el } from "../shared/dom.js";
import { consumeNotice, roleHomeHash, setNotice, setSession } from "../shared/auth-state.js";
import { BRAND_NAME, BRAND_SUBLINE, BRAND_TAGLINE, formatApiErrorVi } from "../shared/i18n-vi.js";
import { ROLE_LABELS } from "../shared/status.js";

const USERNAME_RE = /^[a-zA-Z0-9_.-]{3,80}$/;

export function renderLandingPage({ user, signal }) {
  const roleLabel = user ? ROLE_LABELS[user.role] || user.role : "";
  const ctaPrimary = user
    ? el("a", { className: "btn btn-hero-light", href: roleHomeHash(user.role) }, `Quay lại Bảng điều khiển · ${roleLabel}`)
    : el("a", { className: "btn btn-hero-light", href: "#/register?role=DONOR" }, "Đăng ký quyên góp");

  const ctaSecondary = user
    ? el("a", { className: "btn btn-hero-ghost", href: "#/catalog" }, "Xem danh mục vật phẩm")
    : el("a", { className: "btn btn-hero-ghost", href: "#/register?role=RECIPIENT" }, "Đăng ký nhận hỗ trợ");

  const healthNote = el("p", { className: "hero-health", role: "status" }, "Đang kiểm tra kết nối hệ thống...");
  api
    .health({ signal })
    .then(() => {
      healthNote.textContent = "Hệ thống trực tuyến đang sẵn sàng.";
    })
    .catch((err) => {
      if (err instanceof ApiError && err.code === "ABORTED") return;
      healthNote.textContent = "Tạm thời chưa kết nối được tới máy chủ.";
    });

  // ---- 4-Slide Interactive Hero Carousel ----
  const slidesData = [
    {
      id: "brand",
      cls: "hero-slide hero-slide-brand",
      eyebrow: BRAND_SUBLINE,
      titleNode: el(
        "h1",
        { className: "hero-title hero-slogan-art", "aria-label": BRAND_TAGLINE },
        el(
          "span",
          { className: "hero-slogan-row" },
          "Vẻ ngoài hơi ngầu, ",
          el("span", { className: "hero-slogan-sun" }, "lòng giàu tia nắng"),
        ),
        el(
          "span",
          { className: "hero-slogan-row hero-slogan-row-playful" },
          el("span", { className: "hero-slogan-dash" }, "— "),
          "Xiu nhiều ",
          el("span", { className: "hero-slogan-trao" }, "'tráo'"),
          " nhẹ, ",
          el("span", { className: "hero-slogan-joy" }, "chia sẻ thêm vui!"),
        ),
      ),
      desc: "Chuyền tay món lành đến đúng người cần — xét duyệt rõ ràng, ghép nối công bằng và miễn phí.",
      actions: [ctaPrimary, ctaSecondary],
      extra: healthNote,
    },
    {
      id: "proverb",
      cls: "hero-slide hero-slide-proverb",
      eyebrow: "Truyền thống nhân ái Việt Nam",
      titleNode: el(
        "h2",
        { className: "hero-title hero-quote-title" },
        "“Lá lành đùm lá rách — Một miếng khi đói bằng một gói khi no”",
      ),
      desc: "Mỗi món đồ còn dùng tốt được trao đi đúng lúc sẽ thắp thêm một niềm vui bền lâu.",
      actions: [
        user
          ? el("a", { className: "btn btn-hero-light", href: roleHomeHash(user.role) }, "Mở không gian của bạn")
          : el("a", { className: "btn btn-hero-light", href: "#/register?role=DONOR" }, "Gửi tặng món lành"),
        el("a", { className: "btn btn-hero-ghost", href: "#/catalog" }, "Khám phá 34 vật phẩm"),
      ],
      extra: null,
    },
    {
      id: "community",
      cls: "hero-slide hero-slide-community",
      eyebrow: "Lan tỏa sẻ chia minh bạch",
      titleNode: el("h2", { className: "hero-title" }, "Sẻ chia ẩn danh, gửi trọn niềm tin"),
      desc: "Người tặng và người nhận kết nối trực tuyến an toàn, có kiểm đếm rõ ràng và không lộ thông tin cá nhân.",
      actions: [
        el("a", { className: "btn btn-hero-light", href: "#/catalog" }, "Xem danh mục chuẩn"),
        user
          ? el("a", { className: "btn btn-hero-ghost", href: roleHomeHash(user.role) }, "Theo dõi phiếu của bạn")
          : el("a", { className: "btn btn-hero-ghost", href: "#/login" }, "Đăng nhập ngay"),
      ],
      extra: null,
    },
    {
      id: "metrics",
      cls: "hero-slide hero-slide-metrics",
      eyebrow: "Cấu trúc nền tảng rõ ràng",
      titleNode: el("h2", { className: "hero-title" }, "Minh bạch từ danh mục đến phân bổ"),
      desc: "Mọi bước đều có quy tắc rõ ràng và đối soát dữ liệu độc lập.",
      actions: [
        el("a", { className: "btn btn-hero-light", href: "#/catalog" }, "Xem đủ 34 loại vật phẩm"),
      ],
      extra: el(
        "div",
        { className: "hero-fact-pills", "aria-label": "Điểm nhấn cấu trúc hệ thống" },
        el("span", { className: "hero-fact-pill" }, el("strong", {}, "34"), " loại vật phẩm chuẩn"),
        el("span", { className: "hero-fact-pill" }, el("strong", {}, "3"), " vai trò tách biệt"),
        el("span", { className: "hero-fact-pill" }, el("strong", {}, "3"), " thuật toán phân bổ công bằng"),
      ),
    },
  ];

  let activeIndex = 0;

  const slideNodes = slidesData.map((s, idx) =>
    el(
      "article",
      {
        className: idx === 0 ? `${s.cls} is-active` : s.cls,
        role: "tabpanel",
        "aria-roledescription": "slide",
        "aria-label": `Slide ${idx + 1} trên ${slidesData.length}`,
        "aria-hidden": String(idx !== 0),
        hidden: idx !== 0,
      },
      el(
        "div",
        { className: "hero-content" },
        el("span", { className: "hero-eyebrow" }, s.eyebrow),
        s.titleNode,
        el("p", { className: "hero-desc" }, s.desc),
        s.extra,
        el("div", { className: "hero-actions" }, s.actions),
      ),
    ),
  );

  const dotButtons = slidesData.map((s, idx) =>
    el("button", {
      type: "button",
      className: idx === 0 ? "hero-dot is-active" : "hero-dot",
      role: "tab",
      "aria-selected": String(idx === 0),
      "aria-label": `Chuyển tới slide ${idx + 1}`,
      onClick: () => goToSlide(idx),
    }),
  );

  const prevBtn = el(
    "button",
    {
      type: "button",
      className: "hero-arrow hero-arrow-prev",
      "aria-label": "Slide trước",
      onClick: () => goToSlide(activeIndex - 1),
    },
    "‹",
  );
  const nextBtn = el(
    "button",
    {
      type: "button",
      className: "hero-arrow hero-arrow-next",
      "aria-label": "Slide tiếp theo",
      onClick: () => goToSlide(activeIndex + 1),
    },
    "›",
  );
  function goToSlide(nextIdx) {
    const total = slidesData.length;
    activeIndex = ((nextIdx % total) + total) % total;
    slideNodes.forEach((node, i) => {
      const active = i === activeIndex;
      node.hidden = !active;
      node.setAttribute("aria-hidden", String(!active));
      node.classList.toggle("is-active", active);
    });
    dotButtons.forEach((dot, i) => {
      const active = i === activeIndex;
      dot.classList.toggle("is-active", active);
      dot.setAttribute("aria-selected", String(active));
    });
  }

  let pointerStartX = null;
  let lastWheelTs = 0;

  const heroCarousel = el(
    "section",
    {
      className: "hero-carousel",
      role: "region",
      "aria-roledescription": "carousel",
      "aria-label": `Giới thiệu ${BRAND_NAME}`,
      tabindex: "0",
    },
    el("div", { className: "hero-slides-stage" }, slideNodes),
    prevBtn,
    nextBtn,
    el(
      "div",
      { className: "hero-controls-bar" },
      el("div", { className: "hero-dots", role: "tablist", "aria-label": "Chọn slide" }, dotButtons),
    ),
  );

  heroCarousel.addEventListener("keydown", (e) => {
    if (e.key === "ArrowRight") {
      e.preventDefault();
      goToSlide(activeIndex + 1);
    } else if (e.key === "ArrowLeft") {
      e.preventDefault();
      goToSlide(activeIndex - 1);
    } else if (e.key === "Home") {
      e.preventDefault();
      goToSlide(0);
    } else if (e.key === "End") {
      e.preventDefault();
      goToSlide(slidesData.length - 1);
    }
  });

  heroCarousel.addEventListener("pointerdown", (e) => {
    if (e.target && e.target.closest && e.target.closest("a, button")) return;
    pointerStartX = e.clientX;
  });
  heroCarousel.addEventListener("pointerup", (e) => {
    if (pointerStartX === null) return;
    const dx = e.clientX - pointerStartX;
    pointerStartX = null;
    if (Math.abs(dx) >= 40) {
      goToSlide(dx < 0 ? activeIndex + 1 : activeIndex - 1);
    }
  });
  heroCarousel.addEventListener("pointercancel", () => {
    pointerStartX = null;
  });

  heroCarousel.addEventListener(
    "wheel",
    (e) => {
      if (Math.abs(e.deltaX) > Math.abs(e.deltaY) && Math.abs(e.deltaX) >= 32) {
        const now = Date.now();
        if (now - lastWheelTs > 500) {
          lastWheelTs = now;
          goToSlide(e.deltaX > 0 ? activeIndex + 1 : activeIndex - 1);
        }
      }
    },
    { passive: true },
  );



  // ---- Concise 4 Steps ----
  const steps = [
    ["Bước 1", "/static/v3/assets/step-1.svg", "Gửi đồ hoặc đăng ký nhu cầu", "Chọn đúng món trong 34 loại chuẩn, đính kèm ảnh thật."],
    ["Bước 2", "/static/v3/assets/step-2.svg", "Kiểm đếm & xét duyệt", "AI hỗ trợ nhập nháp; Quản trị viên kiểm đếm trước khi nhập kho."],
    ["Bước 3", "/static/v3/assets/step-3.svg", "Ghép nối công bằng", "Đối chiếu kích cỡ, tình trạng và hạn mức điểm minh bạch."],
    ["Bước 4", "/static/v3/assets/step-4.svg", "Trao tay & xác nhận", "Báo sẵn sàng và xác nhận đã nhận, bảo mật thông tin hai bên."],
  ];

  // ---- 5 Illustrated Category Cards with Direct Filtering ----
  const categories = [
    ["SCHOOL_SUPPLIES", "Đồ dùng học tập", "Balo, cặp, vở, sách, bút", "/static/v3/assets/cat-school-supplies.svg"],
    ["CLOTHING", "Quần áo & giày dép", "Áo, quần, váy, giày, dép, tất", "/static/v3/assets/cat-clothing.svg"],
    ["PACKAGED_FOOD", "Thực phẩm đóng gói", "Mì gói, gạo, bánh, đồ hộp", "/static/v3/assets/cat-packaged-food.svg"],
    ["BEVERAGE", "Đồ uống đóng chai", "Nước suối, sữa, nước ép", "/static/v3/assets/cat-beverage.svg"],
    ["OTHER", "Đồ sinh hoạt thiết yếu", "Chăn, gối, chiếu, khăn, vệ sinh", "/static/v3/assets/cat-other.svg"],
  ];

  // ---- Elevated Trust Commitments ----
  const trustItems = [
    [
      "/static/v3/assets/trust-individual.svg",
      "Mô hình cá nhân, không trung gian",
      "Tách biệt Người quyên góp, Người nhận và Quản trị viên; không mua bán hay thu phí.",
    ],
    [
      "/static/v3/assets/trust-verified.svg",
      "Kiểm duyệt thật trước khi phân bổ",
      "Vật phẩm có ảnh minh chứng và được kiểm đếm, xét duyệt rõ ràng trước khi vào kho.",
    ],
    [
      "/static/v3/assets/trust-privacy.svg",
      "Tôn trọng quyền riêng tư hai phía",
      "Không thu giấy tờ tùy thân khi đăng ký, ẩn danh thông tin liên hệ giữa hai bên.",
    ],
  ];

  return el(
    "div",
    { className: "stack" },
    heroCarousel,
    el(
      "section",
      { className: "section-block", "aria-labelledby": "landing-steps-heading" },
      el(
        "div",
        { className: "section-head" },
        el(
          "div",
          {},
          el("h2", { id: "landing-steps-heading", style: "margin-bottom: 4px;" }, "Hoạt động như thế nào?"),
          el("p", { className: "section-subtitle" }, "Bốn bước gọn nhẹ, minh bạch từ lúc gửi món lành đến khi trao tay."),
        ),
      ),
      el(
        "div",
        { className: "steps-grid" },
        steps.map(([badge, imgSrc, title, desc]) =>
          el(
            "article",
            { className: "step-card" },
            el("img", { src: imgSrc, alt: title, className: "step-illus", width: "180", height: "124" }),
            el("span", { className: "step-badge" }, badge),
            el("h3", { style: "margin:0" }, title),
            el("p", { className: "muted small", style: "margin:0" }, desc),
          ),
        ),
      ),
    ),
    el(
      "section",
      { className: "section-block", "aria-labelledby": "landing-categories-heading" },
      el(
        "div",
        { className: "section-head" },
        el(
          "div",
          {},
          el("h2", { id: "landing-categories-heading", style: "margin-bottom: 4px;" }, "34 loại vật phẩm thiết thực"),
          el("p", { className: "section-subtitle" }, "Chọn nhanh theo nhóm để xem sơ đồ minh họa và thuộc tính từng món."),
        ),
        el("a", { className: "btn btn-outline-brand", href: "#/catalog" }, "Xem tất cả 34 loại"),
      ),
      el(
        "div",
        { className: "category-strip" },
        categories.map(([code, name, detail, imgSrc]) =>
          el(
            "a",
            {
              className: "category-pill-card",
              href: `#/catalog?category=${encodeURIComponent(code)}`,
              dataset: { categoryCode: code },
            },
            el("img", { src: imgSrc, alt: name, className: "category-card-illus", width: "160", height: "112", loading: "lazy" }),
            el("strong", { className: "category-card-name" }, name),
            el("span", { className: "small muted" }, detail),
          ),
        ),
      ),
    ),
    el(
      "section",
      { className: "section-block trust-showcase", "aria-labelledby": "landing-values-heading" },
      el(
        "div",
        { className: "trust-showcase-head" },
        el("span", { className: "trust-eyebrow" }, "Nguyên tắc vận hành"),
        el("h2", { id: "landing-values-heading", className: "trust-heading" }, "Cam kết minh bạch của chúng mình"),
        el("p", { className: "trust-subtitle" }, "Ba chuẩn mực cốt lõi giữ cho mỗi lượt sẻ chia công bằng, rõ ràng và an tâm."),
      ),
      el(
        "div",
        { className: "values-grid" },
        trustItems.map(([iconSrc, title, desc]) =>
          el(
            "article",
            { className: "value-card trust-card" },
            el("img", { src: iconSrc, alt: "", "aria-hidden": "true", className: "trust-icon", width: "56", height: "56" }),
            el("h3", {}, title),
            el("p", { className: "muted", style: "margin:0" }, desc),
          ),
        ),
      ),
    ),
  );
}

function createPasswordField({ id, label, autocomplete, hint }) {
  const input = el("input", {
    id,
    name: id,
    type: "password",
    className: "input",
    autocomplete,
    required: true,
    "aria-describedby": hint ? `${id}-hint ${id}-err` : `${id}-err`,
  });

  const toggleBtn = el(
    "button",
    {
      type: "button",
      className: "btn btn-secondary",
      "aria-pressed": "false",
      "aria-label": `Hiện ${label.toLowerCase()}`,
    },
    "Hiện",
  );

  toggleBtn.addEventListener("click", () => {
    const showing = input.type === "text";
    input.type = showing ? "password" : "text";
    toggleBtn.textContent = showing ? "Hiện" : "Ẩn";
    toggleBtn.setAttribute("aria-pressed", String(!showing));
    toggleBtn.setAttribute("aria-label", `${showing ? "Hiện" : "Ẩn"} ${label.toLowerCase()}`);
  });

  const errorEl = el("div", { id: `${id}-err`, className: "field-error", role: "alert" });
  const field = el(
    "div",
    { className: "field" },
    el("label", { className: "field-label", for: id }, label),
    hint ? el("div", { id: `${id}-hint`, className: "field-hint" }, hint) : null,
    el("div", { className: "password-row" }, input, toggleBtn),
    errorEl,
  );

  return { field, input, errorEl };
}

export function renderLoginPage({ navigate }) {
  const notice = consumeNotice();
  const summarySlot = el("div", { className: "stack" });
  if (notice) {
    summarySlot.appendChild(createAlert(notice.type, null, notice.text));
  }

  const usernameInput = el("input", {
    id: "login-username",
    name: "username",
    type: "text",
    className: "input",
    autocomplete: "username",
    required: true,
    "aria-describedby": "login-username-err",
  });
  const usernameErr = el("div", { id: "login-username-err", className: "field-error" });

  const pw = createPasswordField({
    id: "login-password",
    label: "Mật khẩu",
    autocomplete: "current-password",
  });

  const submitBtn = el("button", { type: "submit", className: "btn btn-primary" }, "Đăng nhập");

  const form = el(
    "form",
    { className: "form-stack", novalidate: true },
    el(
      "div",
      { className: "field" },
      el("label", { className: "field-label", for: "login-username" }, "Tên đăng nhập"),
      usernameInput,
      usernameErr,
    ),
    pw.field,
    submitBtn,
  );

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    clear(summarySlot);
    usernameErr.textContent = "";
    pw.errorEl.textContent = "";
    usernameInput.removeAttribute("aria-invalid");
    pw.input.removeAttribute("aria-invalid");

    const username = usernameInput.value.trim();
    const password = pw.input.value; // Không trim mật khẩu

    let firstInvalid = null;
    if (!username || username.length > 80) {
      usernameErr.textContent = "Vui lòng nhập tên đăng nhập (1–80 ký tự).";
      usernameInput.setAttribute("aria-invalid", "true");
      firstInvalid = usernameInput;
    }
    if (!password || password.length > 128) {
      pw.errorEl.textContent = "Vui lòng nhập mật khẩu.";
      pw.input.setAttribute("aria-invalid", "true");
      if (!firstInvalid) firstInvalid = pw.input;
    }
    if (firstInvalid) {
      firstInvalid.focus();
      return;
    }

    submitBtn.disabled = true;
    submitBtn.textContent = "Đang đăng nhập...";
    try {
      const data = await api.login({ username, password });
      if (!data || !data.access_token || !data.user || !data.user.role) {
        throw new ApiError({ status: 500, message: "Phản hồi đăng nhập không đầy đủ." });
      }
      setSession(data.access_token, data.user);
      announce("Đăng nhập thành công.");
      navigate(roleHomeHash(data.user.role));
    } catch (err) {
      const msg =
        err instanceof ApiError && err.status === 401
          ? "Tên đăng nhập hoặc mật khẩu không đúng."
          : formatApiErrorVi(err, "Không thể đăng nhập. Vui lòng thử lại.");
      summarySlot.appendChild(createAlert("danger", "Đăng nhập chưa thành công", msg));
      announce(msg);
    } finally {
      submitBtn.disabled = false;
      submitBtn.textContent = "Đăng nhập";
    }
  });

  return el(
    "div",
    { className: "auth-grid" },
    el(
      "aside",
      { className: "auth-aside" },
      el("img", { src: "/static/v3/assets/logo-xiu-nhieu-trao.svg", alt: BRAND_NAME, className: "auth-aside-logo" }),
      el("h2", { style: "margin:0" }, "Chào mừng bạn quay lại!"),
      el(
        "p",
        { className: "muted", style: "margin:0" },
        "Đăng nhập bằng tài khoản cá nhân để gửi đồ quyên góp, theo dõi yêu cầu hỗ trợ hoặc điều phối phân bổ.",
      ),
      el(
        "p",
        { className: "small muted", style: "margin:0" },
        "Tài khoản Quản trị viên được cấp riêng trên hệ thống, không đăng ký công khai.",
      ),
    ),
    el(
      "section",
      { className: "card" },
      el("h1", {}, "Đăng nhập"),
      el("p", { className: "muted" }, "Nhập tên đăng nhập và mật khẩu của bạn."),
      summarySlot,
      form,
      el(
        "p",
        { className: "inline-row", style: "margin-top: 20px; margin-bottom: 0;" },
        el("span", { className: "muted" }, "Chưa có tài khoản? "),
        el("a", { className: "btn btn-outline-brand btn-sm", href: "#/register" }, "Đăng ký tài khoản mới"),
      ),
    ),
  );
}

export function renderRegisterPage({ queryRole, navigate }) {
  const initialRole = queryRole === "RECIPIENT" ? "RECIPIENT" : "DONOR";
  const summarySlot = el("div", { className: "stack" });

  const donorRadio = el("input", {
    type: "radio",
    name: "role",
    value: "DONOR",
    checked: initialRole === "DONOR",
  });
  const recipientRadio = el("input", {
    type: "radio",
    name: "role",
    value: "RECIPIENT",
    checked: initialRole === "RECIPIENT",
  });

  const usernameInput = el("input", {
    id: "reg-username",
    name: "username",
    type: "text",
    className: "input",
    autocomplete: "username",
    required: true,
    placeholder: "vi_du_01",
    "aria-describedby": "reg-username-hint reg-username-err",
  });
  const usernameErr = el("div", { id: "reg-username-err", className: "field-error" });

  const displayNameInput = el("input", {
    id: "reg-display-name",
    name: "display_name",
    type: "text",
    className: "input",
    autocomplete: "name",
    required: true,
    placeholder: "Nguyễn Văn A",
    "aria-describedby": "reg-display-name-err",
  });
  const displayNameErr = el("div", { id: "reg-display-name-err", className: "field-error" });

  const pw = createPasswordField({
    id: "reg-password",
    label: "Mật khẩu",
    autocomplete: "new-password",
    hint: "Từ 10 đến 128 ký tự.",
  });

  const pwConfirm = createPasswordField({
    id: "reg-password-confirm",
    label: "Nhập lại mật khẩu",
    autocomplete: "new-password",
  });

  const submitBtn = el("button", { type: "submit", className: "btn btn-primary" }, "Tạo tài khoản");

  const form = el(
    "form",
    { className: "form-stack", novalidate: true },
    el(
      "fieldset",
      { style: "border:0; padding:0; margin:0;" },
      el("legend", { className: "field-label", style: "margin-bottom: 8px;" }, "Chọn vai trò tài khoản cá nhân"),
      el(
        "div",
        { className: "radio-grid" },
        el(
          "label",
          { className: "radio-card" },
          donorRadio,
          el(
            "span",
            {},
            el("strong", {}, "Người quyên góp"),
            el("div", { className: "small muted" }, "Gửi tặng những món đồ còn dùng tốt kèm ảnh minh chứng."),
          ),
        ),
        el(
          "label",
          { className: "radio-card" },
          recipientRadio,
          el(
            "span",
            {},
            el("strong", {}, "Người nhận hỗ trợ"),
            el("div", { className: "small muted" }, "Chọn các vật phẩm cần thiết theo nhu cầu cá nhân."),
          ),
        ),
      ),
    ),
    el(
      "div",
      { className: "field" },
      el("label", { className: "field-label", for: "reg-username" }, "Tên đăng nhập"),
      el("div", { id: "reg-username-hint", className: "field-hint" }, "Từ 3 đến 80 ký tự, dùng chữ không dấu, số hoặc dấu gạch dưới, chấm, gạch nối."),
      usernameInput,
      usernameErr,
    ),
    el(
      "div",
      { className: "field" },
      el("label", { className: "field-label", for: "reg-display-name" }, "Tên hiển thị"),
      displayNameInput,
      displayNameErr,
    ),
    pw.field,
    pwConfirm.field,
    submitBtn,
  );

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    clear(summarySlot);
    [usernameErr, displayNameErr, pw.errorEl, pwConfirm.errorEl].forEach((n) => {
      n.textContent = "";
    });
    [usernameInput, displayNameInput, pw.input, pwConfirm.input].forEach((n) => {
      n.removeAttribute("aria-invalid");
    });

    const role = recipientRadio.checked ? "RECIPIENT" : "DONOR";
    const username = usernameInput.value.trim();
    const displayName = displayNameInput.value.trim();
    const password = pw.input.value; // Không trim mật khẩu
    const confirm = pwConfirm.input.value;

    let firstInvalid = null;
    if (!USERNAME_RE.test(username)) {
      usernameErr.textContent = "Tên đăng nhập cần 3–80 ký tự (chỉ chữ không dấu, số, _, ., -).";
      usernameInput.setAttribute("aria-invalid", "true");
      firstInvalid = usernameInput;
    }
    if (!displayName || displayName.length > 100) {
      displayNameErr.textContent = "Tên hiển thị cần 1–100 ký tự và không chỉ có khoảng trắng.";
      displayNameInput.setAttribute("aria-invalid", "true");
      if (!firstInvalid) firstInvalid = displayNameInput;
    }
    if (password.length < 10 || password.length > 128) {
      pw.errorEl.textContent = "Mật khẩu cần từ 10 đến 128 ký tự.";
      pw.input.setAttribute("aria-invalid", "true");
      if (!firstInvalid) firstInvalid = pw.input;
    }
    if (confirm !== password) {
      pwConfirm.errorEl.textContent = "Mật khẩu nhập lại không khớp.";
      pwConfirm.input.setAttribute("aria-invalid", "true");
      if (!firstInvalid) firstInvalid = pwConfirm.input;
    }
    if (firstInvalid) {
      firstInvalid.focus();
      return;
    }

    submitBtn.disabled = true;
    submitBtn.textContent = "Đang tạo tài khoản...";
    try {
      await api.register({
        username,
        display_name: displayName,
        password,
        role,
      });
      setNotice("success", "Tạo tài khoản thành công. Vui lòng đăng nhập để bắt đầu.");
      announce("Tạo tài khoản thành công.");
      navigate("#/login");
    } catch (err) {
      let msg = formatApiErrorVi(err, "Không thể đăng ký tài khoản.");
      if (err instanceof ApiError && err.status === 409) {
        msg = "Tên đăng nhập này đã được sử dụng. Vui lòng chọn tên khác.";
        usernameErr.textContent = msg;
        usernameInput.setAttribute("aria-invalid", "true");
      }
      summarySlot.appendChild(createAlert("danger", "Đăng ký chưa thành công", msg));
      announce(msg);
    } finally {
      submitBtn.disabled = false;
      submitBtn.textContent = "Tạo tài khoản";
    }
  });

  return el(
    "div",
    { className: "auth-grid" },
    el(
      "aside",
      { className: "auth-aside" },
      el("img", { src: "/static/v3/assets/logo-xiu-nhieu-trao.svg", alt: BRAND_NAME, className: "auth-aside-logo" }),
      el("h2", { style: "margin:0" }, "Một vai trò rõ ràng, chia sẻ nhẹ nhàng"),
      el(
        "p",
        { className: "muted", style: "margin:0" },
        "Mỗi tài khoản cá nhân gắn cố định với vai trò Người quyên góp hoặc Người nhận hỗ trợ để bảo đảm công bằng và minh bạch.",
      ),
      el(
        "p",
        { className: "small muted", style: "margin:0" },
        "Không yêu cầu số điện thoại, CCCD hay địa chỉ nhà khi đăng ký.",
      ),
    ),
    el(
      "section",
      { className: "card" },
      el("h1", {}, "Đăng ký tài khoản"),
      el("p", { className: "muted" }, "Chọn vai trò phù hợp và điền vài thông tin cơ bản."),
      summarySlot,
      form,
      el(
        "p",
        { className: "inline-row", style: "margin-top: 20px; margin-bottom: 0;" },
        el("span", { className: "muted" }, "Đã có tài khoản? "),
        el("a", { className: "btn btn-outline-brand btn-sm", href: "#/login" }, "Đăng nhập"),
      ),
    ),
  );
}
