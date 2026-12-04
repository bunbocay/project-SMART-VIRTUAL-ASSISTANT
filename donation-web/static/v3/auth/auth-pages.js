/**
 * Trang chủ Xiu Nhiều "Tráo" + Đăng nhập thật + Đăng ký thật (/api/v3/auth/* & /api/v3/health).
 * Giữ nguyên contract RegisterIn / LoginIn; chỉ tài khoản cá nhân; không cho đăng ký ADMIN; không trim mật khẩu.
 */
import { api, ApiError } from "../shared/api-client.js";
import { announce, clear, createAlert, el } from "../shared/dom.js";
import { consumeNotice, roleHomeHash, setNotice, setSession } from "../shared/auth-state.js";
import { BRAND_NAME, BRAND_SUBLINE, BRAND_TAGLINE, formatApiErrorVi } from "../shared/i18n-vi.js";

const USERNAME_RE = /^[a-zA-Z0-9_.-]{3,80}$/;

export function renderLandingPage({ user, signal }) {
  const ctaPrimary = user
    ? el("a", { className: "btn btn-hero-light", href: roleHomeHash(user.role) }, "Mở bảng điều khiển của bạn")
    : el("a", { className: "btn btn-hero-light", href: "#/register?role=DONOR" }, "Đăng ký quyên góp");

  const ctaSecondary = user
    ? el("a", { className: "btn btn-hero-ghost", href: "#/catalog" }, "Xem danh mục vật phẩm")
    : el("a", { className: "btn btn-hero-ghost", href: "#/register?role=RECIPIENT" }, "Đăng ký nhận hỗ trợ");

  const healthNote = el("p", { className: "hero-health", role: "status" }, "Đang kiểm tra kết nối hệ thống...");
  api
    .health({ signal })
    .then(() => {
      healthNote.textContent = "Hệ thống trực tuyến đang sẵn sàng tiếp nhận quyên góp và nhu cầu hỗ trợ.";
    })
    .catch((err) => {
      if (err instanceof ApiError && err.code === "ABORTED") return;
      healthNote.textContent = "Tạm thời chưa kết nối được tới máy chủ. Vui lòng thử tải lại sau ít giây.";
    });

  const steps = [
    [
      "Bước 1",
      "/static/v3/assets/step-1.svg",
      "Gửi món lành hoặc đăng ký nhu cầu",
      "Người quyên góp khai báo từng món kèm ảnh thật; người cần hỗ trợ chọn món đúng nhu cầu trong 34 loại vật phẩm chuẩn.",
    ],
    [
      "Bước 2",
      "/static/v3/assets/step-2.svg",
      "Kiểm đếm & xét duyệt minh bạch",
      "Trợ lý AI hỗ trợ nhập nháp nhanh, còn Quản trị viên kiểm tra và xét duyệt trước khi đưa vật phẩm vào kho phân bổ.",
    ],
    [
      "Bước 3",
      "/static/v3/assets/step-3.svg",
      "Ghép nối công bằng theo ràng buộc",
      "Hệ thống đối chiếu kích cỡ, tình trạng và hạn mức điểm yêu cầu để đề xuất phương án chia sẻ hợp lý, rõ ràng.",
    ],
    [
      "Bước 4",
      "/static/v3/assets/step-4.svg",
      "Trao tay & xác nhận trực tuyến",
      "Người cho báo sẵn sàng, người nhận xác nhận đã nhận từng phần hoặc đủ lượng — bảo mật thông tin cá nhân hai bên.",
    ],
  ];

  const categories = [
    ["Đồ dùng học tập", "Balo, cặp xách, vở, sách, bút, hộp bút"],
    ["Quần áo & giày dép", "Áo thun, áo sơ mi, áo khoác, quần, giày dép"],
    ["Thực phẩm đóng gói", "Mì gói, gạo, bánh, đồ hộp còn hạn rõ ràng"],
    ["Đồ uống đóng chai", "Nước suối, sữa tiệt trùng, nước trái cây"],
    ["Đồ sinh hoạt thiết yếu", "Chăn, gối, chiếu, khăn, bàn chải, xà phòng"],
  ];

  return el(
    "div",
    { className: "stack" },
    el(
      "section",
      { className: "hero-banner", "aria-label": `Giới thiệu ${BRAND_NAME}` },
      el(
        "div",
        { className: "hero-content" },
        el("span", { className: "hero-eyebrow" }, BRAND_SUBLINE),
        el(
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
        el(
          "p",
          { className: "hero-desc" },
          "Chuyền tay những món lành bạn không dùng nữa đến đúng người đang cần — xét duyệt rõ ràng, ghép nối công bằng và hoàn toàn miễn phí.",
        ),
        el("div", { className: "hero-actions" }, ctaPrimary, ctaSecondary),
        healthNote,
      ),
    ),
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
          el("p", { className: "section-subtitle" }, "Bốn bước gọn nhẹ giúp mỗi món đồ đến đúng tay người cần mà vẫn giữ trọn sự minh bạch."),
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
          el("p", { className: "section-subtitle" }, "Từ đồ dùng học tập đến nhu yếu phẩm hằng ngày — tra cứu nhanh để chuẩn bị phiếu thật dễ."),
        ),
        el("a", { className: "btn btn-outline-brand", href: "#/catalog" }, "Xem toàn bộ danh mục"),
      ),
      el(
        "div",
        { className: "category-strip" },
        categories.map(([name, detail]) =>
          el(
            "a",
            { className: "category-pill-card", href: "#/catalog" },
            el("strong", {}, name),
            el("span", { className: "small muted" }, detail),
          ),
        ),
      ),
    ),
    el(
      "section",
      { className: "section-block", "aria-labelledby": "landing-values-heading" },
      el("h2", { id: "landing-values-heading" }, "Cam kết minh bạch của chúng mình"),
      el(
        "div",
        { className: "values-grid" },
        [
          [
            "Mô hình cá nhân, không trung gian thương mại",
            "Tách biệt rõ tài khoản Người quyên góp, Người nhận hỗ trợ và Quản trị viên; không thu phí, không mua bán hay giao dịch tiền mặt.",
          ],
          [
            "Kiểm duyệt thật trước khi phân bổ",
            "Vật phẩm quyên góp có ảnh minh chứng rõ ràng và được Quản trị viên xét duyệt trước khi xuất hiện trong nguồn cung phân bổ.",
          ],
          [
            "Tôn trọng quyền riêng tư hai phía",
            "Không yêu cầu giấy tờ tùy thân khi đăng ký, không tiết lộ thông tin liên hệ cá nhân giữa người cho và người nhận.",
          ],
        ].map(([title, desc]) =>
          el(
            "article",
            { className: "value-card" },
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
        { style: "margin-top: 20px; margin-bottom: 0;" },
        "Chưa có tài khoản? ",
        el("a", { href: "#/register" }, "Đăng ký tài khoản mới"),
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
    hint: "Tối thiểu 10 ký tự (tối đa 128 ký tự).",
  });

  const pwConfirm = createPasswordField({
    id: "reg-password-confirm",
    label: "Nhập lại mật khẩu",
    autocomplete: "new-password",
    hint: "Chỉ dùng để kiểm tra khớp trên trình duyệt.",
  });

  const submitBtn = el("button", { type: "submit", className: "btn btn-primary" }, "Tạo tài khoản");

  const form = el(
    "form",
    { className: "form-stack", novalidate: true },
    el(
      "fieldset",
      { style: "border:0; padding:0; margin:0;" },
      el("legend", { className: "field-label", style: "margin-bottom: 8px;" }, "Vai trò sử dụng (tài khoản cá nhân)"),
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
      el("div", { id: "reg-username-hint", className: "field-hint" }, "3–80 ký tự gồm chữ không dấu, số hoặc _ . -"),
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
        { style: "margin-top: 20px; margin-bottom: 0;" },
        "Đã có tài khoản? ",
        el("a", { href: "#/login" }, "Đăng nhập"),
      ),
    ),
  );
}
