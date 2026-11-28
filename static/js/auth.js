let currentRole = "donor";

function switchAuthMode(mode) {
  const regForm = document.getElementById("register-form");
  const loginWrap = document.getElementById("login-form-wrap");
  const btnReg = document.getElementById("btn-mode-reg");
  const btnLogin = document.getElementById("btn-mode-login");
  document.getElementById("auth-alert").classList.add("hidden");

  if (mode === "register") {
    regForm.classList.remove("hidden");
    loginWrap.classList.add("hidden");
    btnReg.classList.add("active-emerald");
    btnLogin.classList.remove("active-emerald");
  } else {
    regForm.classList.add("hidden");
    loginWrap.classList.remove("hidden");
    btnLogin.classList.add("active-emerald");
    btnReg.classList.remove("active-emerald");
  }
}

function selectRole(role) {
  currentRole = role;
  document.querySelectorAll(".role-card").forEach((el) => {
    const active = el.dataset.role === role;
    el.style.borderColor = active ? "#059669" : "#e2e8f0";
    el.style.background = active ? "#ecfdf5" : "#fff";
  });
  const repBox = document.getElementById("rep-fields");
  if (role === "recipient") repBox.classList.remove("hidden");
  else repBox.classList.add("hidden");
}

function showAuthError(msg) {
  const el = document.getElementById("auth-alert");
  el.className = "alert alert-error";
  el.textContent = msg;
  el.classList.remove("hidden");
}

function redirectByRole(role) {
  if (role === "donor") window.location.href = "/donate";
  else if (role === "recipient") window.location.href = "/recipient";
  else window.location.href = "/admin";
}

document.getElementById("register-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const payload = {
    display_name: document.getElementById("reg-display").value,
    username: document.getElementById("reg-username").value,
    email: document.getElementById("reg-email").value,
    password: document.getElementById("reg-password").value,
    role: currentRole,
  };
  if (currentRole === "recipient") {
    payload.full_name = document.getElementById("reg-fullname").value;
    payload.id_card_number = document.getElementById("reg-cccd").value;
    payload.date_of_birth = document.getElementById("reg-dob").value;
    payload.gender = document.getElementById("reg-gender").value;
  }
  const res = await fetch("/api/auth/register", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  const data = await res.json();
  if (!res.ok) return showAuthError(data.error || "Đăng ký thất bại");
  redirectByRole(data.user.role);
});

document.getElementById("login-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const res = await fetch("/api/auth/login", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      identifier: document.getElementById("login-id").value,
      password: document.getElementById("login-pw").value,
    }),
  });
  const data = await res.json();
  if (!res.ok) return showAuthError(data.error || "Đăng nhập thất bại");
  redirectByRole(data.user.role);
});

async function quickLogin(id) {
  const res = await fetch("/api/auth/login", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ identifier: id, password: "password123" }),
  });
  const data = await res.json();
  if (res.ok) redirectByRole(data.user.role);
}
