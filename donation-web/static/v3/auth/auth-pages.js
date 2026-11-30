/**
 * Public Landing + Login thật + Register thật (kết nối /api/v3/auth/* & /api/v3/health).
 * Đúng contract RegisterIn / LoginIn; không cho public register ADMIN; không trim mật khẩu.
 */
import { api, ApiError } from "../shared/api-client.js";
import { announce, clear, createAlert, el } from "../shared/dom.js";
import { consumeNotice, roleHomeHash, setNotice, setSession } from "../shared/auth-state.js";

const USERNAME_RE = /^[a-zA-Z0-9_.-]{3,80}$/;

export function renderLandingPage({ user, signal }) {
  const ctaPrimary = user
    ? el("a", { className: "btn btn-primary", href: roleHomeHash(user.role) }, "Mở bảng điều khiển của bạn")
    : el("a", { className: "btn btn-primary", href: "#/register?role=DONOR" }, "Đăng ký quyên góp");

  const ctaSecondary = user
    ? el("a", { className: "btn btn-outline-brand", href: "#/catalog" }, "Tra cứu danh mục chuẩn")
    : el("a", { className: "btn btn-outline-brand", href: "#/register?role=RECIPIENT" }, "Đăng ký nhận hỗ trợ");

  const healthNote = el("p", { className: "small muted", style: "margin-top: 14px; margin-bottom: 0;", role: "status" }, "Đang kiểm tra trạng thái dịch vụ V3...");
  api
    .health({ signal })
    .then((h) => {
      healthNote.textContent = `Dịch vụ V3 sẵn sàng (schema v${h?.schema_version ?? 3} · giai đoạn ${h?.stage ?? "integration"}).`;
    })
    .catch((err) => {
      if (err instanceof ApiError && err.code === "ABORTED") return;
      healthNote.textContent = "Chưa kết nối được tới máy chủ API (/api/v3/health).";
    });

  return el(
    "div",
    { className: "stack" },
    el(
      "section",
      { className: "hero" },
      el(
        "div",
        {},
        el(
          "h1",
          { className: "hero-title" },
          "Kết nối món đồ còn tốt với ",
          el("span", { className: "hero-accent" }, "người cần hỗ trợ"),
        ),
        el(
          "p",
          { className: "prose-limit muted" },
          "F6U hỗ trợ ghi nhận vật phẩm quyên góp, tiếp nhận nhu cầu cá nhân và đề xuất phương án phân bổ minh bạch theo quy trình xét duyệt.",
        ),
        el("div", { className: "hero-actions" }, ctaPrimary, ctaSecondary),
        healthNote,
      ),
      el(
        "div",
        { className: "hero-panel" },
        el("h2", {}, "Nguyên tắc minh bạch"),
        el(
          "ul",
          { style: "margin:0; padding-left: 20px;" },
          el("li", {}, "Tài khoản cá nhân tách biệt: Người quyên góp, Người nhận hỗ trợ và Quản trị viên."),
          el("li", {}, "Vật phẩm quyên góp có ảnh minh chứng và được Quản trị viên xét duyệt trước khi đưa vào kho phân bổ."),
          el("li", {}, "Hệ thống chỉ hỗ trợ điều phối trực tuyến, không tự xác minh việc giao nhận vật lý ngoài đời."),
        ),
      ),
    ),
    el(
      "section",
      { style: "margin-top: 32px;" },
      el("h2", {}, "Quy trình hoạt động"),
      el(
        "div",
        { className: "steps-grid" },
        [
          ["01", "Gửi thông tin", "Người quyên góp khai từng món kèm ảnh; người cần hỗ trợ gửi yêu cầu theo danh mục 34 loại chuẩn."],
          ["02", "Kiểm tra & xét duyệt", "Hệ thống kiểm tra điều kiện đầu vào, hỗ trợ AI điền nháp và chuyển Quản trị viên xét duyệt."],
          ["03", "Đề xuất phân bổ", "Quản trị viên so sánh và chọn phương án A/B/C; chỉ giữ kho khi phê duyệt đề xuất."],
          ["04", "Theo dõi giao nhận", "Các bên cập nhật sẵn sàng và xác nhận đã nhận trực tuyến theo từng món cụ thể."],
        ].map(([num, title, desc]) =>
          el(
            "article",
            { className: "card" },
            el("div", { className: "step-num", "aria-hidden": "true" }, num),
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
          : err?.message || "Không thể đăng nhập. Vui lòng thử lại.";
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
      el("h2", {}, "Chia sẻ đúng nhu cầu"),
      el(
        "p",
        { className: "muted" },
        "Đăng nhập bằng tài khoản cá nhân để gửi phiếu quyên góp, theo dõi yêu cầu hỗ trợ hoặc xét duyệt điều phối.",
      ),
      el(
        "p",
        { className: "small muted", style: "margin-bottom:0" },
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
      el("legend", { className: "field-label", style: "margin-bottom: 8px;" }, "Vai trò sử dụng (cá nhân)"),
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
            el("div", { className: "small muted" }, "Gửi thông tin vật phẩm còn dùng tốt và ảnh minh chứng."),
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
            el("div", { className: "small muted" }, "Xem danh mục vật phẩm và gửi yêu cầu theo nhu cầu cá nhân."),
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
      let msg = err?.message || "Không thể đăng ký tài khoản.";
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
      el("h2", {}, "Một vai trò rõ ràng"),
      el(
        "p",
        { className: "muted" },
        "Mỗi tài khoản cá nhân gắn cố định với vai trò Người quyên góp hoặc Người nhận hỗ trợ, không tự chuyển đổi vai trò sau khi tạo.",
      ),
      el(
        "p",
        { className: "small muted", style: "margin-bottom:0" },
        "Hệ thống không yêu cầu số điện thoại, CCCD hay địa chỉ nhà khi đăng ký.",
      ),
    ),
    el(
      "section",
      { className: "card" },
      el("h1", {}, "Đăng ký tài khoản"),
      el("p", { className: "muted" }, "Chọn vai trò phù hợp và điền thông tin cơ bản."),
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
