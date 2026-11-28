/**
 * ArenaX P4 - 独立专属身份认证中心逻辑控制器 (Standalone Login Controller)
 * 具备 REST API 校验、PBKDF2 加盐认证对接、Cloudflare Turnstile 安全接入与一键测试填入
 */

class ArenaLoginApp {
  constructor() {
    this.authMode = "login"; // "login" | "register"
    this.selectedAvatar = "🦊";
    this.cfToken = null;
    this.turnstileWidgetId = null;
    this.turnstileSitekey = "1x00000000000000000000AA";
    this.turnstileEnabled = true;

    // URL Query parameters parsing
    this.urlParams = new URLSearchParams(window.location.search);
    let redir = this.urlParams.get("redirect") || "/arena";
    if (!redir || redir === "/" || redir === "/index.html" || redir === "/login.html" || redir.startsWith("/?")) {
      redir = "/arena";
    }
    this.redirectUrl = redir;

    this.initElements();
    this.bindEvents();
    this.initTurnstile();

    // 第一步先注册：默认开启注册新账号模式 (Auth-First Registration)
    const initialMode = this.urlParams.get("mode");
    if (initialMode === "login") {
      this.switchAuthMode("login");
    } else {
      this.switchAuthMode("register");
    }

    // Check user from URL (e.g. ?user=test1)
    const prefillUser = this.urlParams.get("user");
    if (prefillUser && this.inputUsername) {
      this.inputUsername.value = prefillUser;
      if (this.inputPassword) this.inputPassword.focus();
    }
  }

  initElements() {
    // Mode Switchers
    this.tabBtnLogin = document.getElementById("tabBtnLogin");
    this.tabBtnRegister = document.getElementById("tabBtnRegister");
    this.btnSwitchMode = document.getElementById("btnSwitchMode");
    this.lblSwitchModePrompt = document.getElementById("lblSwitchModePrompt");

    // Dynamic Form Sections
    this.groupRegisterAvatar = document.getElementById("groupRegisterAvatar");
    this.groupConfirmPassword = document.getElementById("groupConfirmPassword");
    this.groupRegisterRole = document.getElementById("groupRegisterRole");
    this.selectedAvatarPreview = document.getElementById("selectedAvatarPreview");

    // Inputs & Buttons
    this.authForm = document.getElementById("authForm");
    this.inputUsername = document.getElementById("inputUsername");
    this.inputPassword = document.getElementById("inputPassword");
    this.inputConfirmPassword = document.getElementById("inputConfirmPassword");
    this.btnTogglePassword = document.getElementById("btnTogglePassword");
    this.btnToggleConfirmPassword = document.getElementById("btnToggleConfirmPassword");
    this.btnSubmitAuth = document.getElementById("btnSubmitAuth");
    this.btnSubmitIcon = document.getElementById("btnSubmitIcon");
    this.btnSubmitLabel = document.getElementById("btnSubmitLabel");

    // Email Verification Code Elements (Register Mode)
    this.groupRegisterEmail = document.getElementById("groupRegisterEmail");
    this.inputRegisterEmail = document.getElementById("inputRegisterEmail");
    this.groupRegisterEmailCode = document.getElementById("groupRegisterEmailCode");
    this.inputRegisterEmailCode = document.getElementById("inputRegisterEmailCode");
    this.btnSendEmailCode = document.getElementById("btnSendEmailCode");
    this.btnSendCodeText = document.getElementById("btnSendCodeText");
    this.lblEmailCodeTimer = document.getElementById("lblEmailCodeTimer");
    this.devCodeHintBox = document.getElementById("devCodeHintBox");
    this.devCodeVal = document.getElementById("devCodeVal");
    this.btnDevAutofill = document.getElementById("btnDevAutofill");
    this.emailCooldownTimer = null;

    // Alert Banner & Turnstile
    this.loginAlertBanner = document.getElementById("loginAlertBanner");
    this.turnstileBox = document.getElementById("turnstileBox");
    this.turnstileStatusText = document.getElementById("turnstileStatusText");
    this.cfTurnstileWidget = document.getElementById("cfTurnstileWidget");

    // Demo Fillers
    this.btnFillTest1 = document.getElementById("btnFillTest1");
    this.btnFillTestB = document.getElementById("btnFillTestB");
    this.btnFillAdmin = document.getElementById("btnFillAdmin");

    // Avatar items
    this.avatarOptions = document.querySelectorAll(".avatar-grid-opt");
  }

  bindEvents() {
    // Mode Switch Tabs
    if (this.tabBtnLogin) {
      this.tabBtnLogin.addEventListener("click", () => this.switchAuthMode("login"));
    }
    if (this.tabBtnRegister) {
      this.tabBtnRegister.addEventListener("click", () => this.switchAuthMode("register"));
    }
    if (this.btnSwitchMode) {
      this.btnSwitchMode.addEventListener("click", () => {
        this.switchAuthMode(this.authMode === "login" ? "register" : "login");
      });
    }

    // Password Visibility Toggles
    if (this.btnTogglePassword) {
      this.btnTogglePassword.addEventListener("click", () => {
        const isPwd = this.inputPassword.type === "password";
        this.inputPassword.type = isPwd ? "text" : "password";
        this.btnTogglePassword.textContent = isPwd ? "🙈" : "👁️";
      });
    }
    if (this.btnToggleConfirmPassword) {
      this.btnToggleConfirmPassword.addEventListener("click", () => {
        const isPwd = this.inputConfirmPassword.type === "password";
        this.inputConfirmPassword.type = isPwd ? "text" : "password";
        this.btnToggleConfirmPassword.textContent = isPwd ? "🙈" : "👁️";
      });
    }

    // Avatar Selection
    this.avatarOptions.forEach(opt => {
      opt.addEventListener("click", () => {
        this.avatarOptions.forEach(o => o.classList.remove("selected"));
        opt.classList.add("selected");
        this.selectedAvatar = opt.dataset.avatar || "🦊";
        if (this.selectedAvatarPreview) {
          this.selectedAvatarPreview.textContent = `已选形象: ${this.selectedAvatar}`;
        }
      });
    });

    // Quick Fill Demo Accounts
    if (this.btnFillTest1) {
      this.btnFillTest1.addEventListener("click", () => this.quickFill("test1", "123456", "🐯"));
    }
    if (this.btnFillTestB) {
      this.btnFillTestB.addEventListener("click", () => this.quickFill("testB2026", "123456", "🦊"));
    }
    if (this.btnFillAdmin) {
      this.btnFillAdmin.addEventListener("click", () => this.quickFill("admin", "admin888", "👑"));
    }

    // Email verification events
    if (this.btnSendEmailCode) {
      this.btnSendEmailCode.addEventListener("click", () => this.handleSendEmailCode());
    }
    if (this.btnDevAutofill) {
      this.btnDevAutofill.addEventListener("click", () => {
        if (this.devCodeVal && this.inputRegisterEmailCode) {
          const code = this.devCodeVal.textContent.trim();
          if (code && code !== "--") {
            this.inputRegisterEmailCode.value = code;
            this.showToast(`已快捷填入调试验证码 [${code}]`, "success");
          }
        }
      });
    }

    // Submit handler
    if (this.authForm) {
      this.authForm.addEventListener("submit", (e) => {
        e.preventDefault();
        this.handleAuthSubmit();
      });
    }
  }

  quickFill(username, password, avatar = "🦊") {
    this.switchAuthMode("login");
    if (this.inputUsername) this.inputUsername.value = username;
    if (this.inputPassword) this.inputPassword.value = password;
    this.selectedAvatar = avatar;
    this.selectAvatarOpt(avatar);
    this.hideAlert();
    this.showToast(`已快捷填入账号 [${username}]，点击登录即可进入`, "info");
    if (this.btnSubmitAuth) this.btnSubmitAuth.focus();
  }

  selectAvatarOpt(avatar) {
    this.avatarOptions.forEach(opt => {
      const match = opt.dataset.avatar === avatar;
      opt.classList.toggle("selected", match);
    });
    if (this.selectedAvatarPreview) {
      this.selectedAvatarPreview.textContent = `已选形象: ${avatar}`;
    }
  }

  switchAuthMode(mode) {
    this.authMode = mode;
    const isRegister = mode === "register";

    if (this.tabBtnLogin) this.tabBtnLogin.classList.toggle("active", !isRegister);
    if (this.tabBtnRegister) this.tabBtnRegister.classList.toggle("active", isRegister);

    if (this.groupRegisterAvatar) this.groupRegisterAvatar.style.display = isRegister ? "block" : "none";
    if (this.groupRegisterEmail) this.groupRegisterEmail.style.display = isRegister ? "block" : "none";
    if (this.groupRegisterEmailCode) this.groupRegisterEmailCode.style.display = isRegister ? "block" : "none";
    if (this.groupConfirmPassword) this.groupConfirmPassword.style.display = isRegister ? "block" : "none";
    if (this.groupRegisterRole) this.groupRegisterRole.style.display = isRegister ? "block" : "none";

    if (!isRegister && this.devCodeHintBox) {
      this.devCodeHintBox.style.display = "none";
    }

    if (this.btnSubmitIcon) this.btnSubmitIcon.textContent = isRegister ? "✨" : "🚀";
    if (this.btnSubmitLabel) this.btnSubmitLabel.textContent = isRegister ? "立即注册并开启征程" : "立即登录并进入竞技场";

    if (this.lblSwitchModePrompt) this.lblSwitchModePrompt.textContent = isRegister ? "已有账号？" : "还没有账号？";
    if (this.btnSwitchMode) this.btnSwitchMode.textContent = isRegister ? "直接登录现有账号" : "立即注册新账号";

    this.hideAlert();
  }

  async initTurnstile() {
    try {
      const resp = await fetch("/api/auth/config");
      if (resp.ok) {
        const cfg = await resp.json();
        if (cfg.turnstile_sitekey) this.turnstileSitekey = cfg.turnstile_sitekey;
        if (typeof cfg.turnstile_enabled === "boolean") this.turnstileEnabled = cfg.turnstile_enabled;
      }
    } catch (e) {
      console.warn("[Turnstile] Failed to fetch auth config:", e);
    }

    if (!this.turnstileEnabled) {
      if (this.turnstileBox) {
        this.turnstileBox.classList.add("verified");
        if (this.turnstileStatusText) {
          this.turnstileStatusText.className = "cf-status success";
          this.turnstileStatusText.textContent = "已免密核验";
        }
      }
      this.cfToken = "turnstile_disabled";
      return;
    }

    this.cfToken = null;
    let attempts = 0;
    const checkAndRender = () => {
      attempts++;
      if (window.turnstile && this.cfTurnstileWidget) {
        try {
          if (this.turnstileWidgetId !== null) {
            window.turnstile.reset(this.turnstileWidgetId);
          } else {
            this.turnstileWidgetId = window.turnstile.render("#cfTurnstileWidget", {
              sitekey: this.turnstileSitekey,
              theme: "dark",
              callback: (token) => this.onTurnstileSuccess(token),
              "error-callback": () => this.onTurnstileError(),
              "expired-callback": () => this.onTurnstileExpired()
            });
          }
        } catch (err) {
          console.warn("[Turnstile] Render error:", err);
        }
      } else if (attempts < 25) {
        setTimeout(checkAndRender, 200);
      } else {
        // Fallback for offline / test environments
        this.onTurnstileFallback();
      }
    };

    setTimeout(checkAndRender, 150);
  }

  onTurnstileSuccess(token) {
    this.cfToken = token;
    if (this.turnstileStatusText) {
      this.turnstileStatusText.className = "cf-status success";
      this.turnstileStatusText.textContent = "已通过人机核验";
    }
    if (this.turnstileBox) this.turnstileBox.classList.add("verified");
  }

  onTurnstileError() {
    this.cfToken = null;
    if (this.turnstileStatusText) {
      this.turnstileStatusText.className = "cf-status danger";
      this.turnstileStatusText.textContent = "核验失败，请重试";
    }
    if (this.turnstileBox) this.turnstileBox.classList.remove("verified");
  }

  onTurnstileExpired() {
    this.cfToken = null;
    if (this.turnstileStatusText) {
      this.turnstileStatusText.className = "cf-status pending";
      this.turnstileStatusText.textContent = "核验已过期，请刷新";
    }
    if (this.turnstileBox) this.turnstileBox.classList.remove("verified");
  }

  onTurnstileFallback() {
    console.warn("[Turnstile] Cloudflare Turnstile script unavailable, enabled auto-fallback");
    this.cfToken = "turnstile_offline_fallback";
    if (this.turnstileStatusText) {
      this.turnstileStatusText.className = "cf-status success";
      this.turnstileStatusText.textContent = "智能环境放行";
    }
    if (this.turnstileBox) this.turnstileBox.classList.add("verified");
  }

  startEmailCooldown(seconds = 60) {
    if (this.emailCooldownTimer) clearInterval(this.emailCooldownTimer);
    let remaining = seconds;
    if (this.btnSendEmailCode) this.btnSendEmailCode.disabled = true;
    if (this.lblEmailCodeTimer) {
      this.lblEmailCodeTimer.style.display = "inline";
      this.lblEmailCodeTimer.textContent = `已发送，请查收 (${remaining}s)`;
    }
    if (this.btnSendCodeText) this.btnSendCodeText.textContent = `${remaining}s 后重新发送`;

    this.emailCooldownTimer = setInterval(() => {
      remaining -= 1;
      if (remaining <= 0) {
        clearInterval(this.emailCooldownTimer);
        this.emailCooldownTimer = null;
        if (this.btnSendEmailCode) this.btnSendEmailCode.disabled = false;
        if (this.btnSendCodeText) this.btnSendCodeText.textContent = "重新获取验证码";
        if (this.lblEmailCodeTimer) this.lblEmailCodeTimer.style.display = "none";
      } else {
        if (this.btnSendCodeText) this.btnSendCodeText.textContent = `${remaining}s 后重新发送`;
        if (this.lblEmailCodeTimer) this.lblEmailCodeTimer.textContent = `已发送，请查收 (${remaining}s)`;
      }
    }, 1000);
  }

  async handleSendEmailCode() {
    const email = (this.inputRegisterEmail ? this.inputRegisterEmail.value : "").trim();
    if (!email) {
      this.showAlert("⚠️ 请先输入接收验证码的电子邮箱！", "error");
      if (this.inputRegisterEmail) this.inputRegisterEmail.focus();
      return;
    }
    const emailRegex = /^[a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+(?:\.[a-zA-Z0-9-]+)+$/;
    if (!emailRegex.test(email)) {
      this.showAlert("⚠️ 邮箱格式不正确，请输入有效的电子邮箱地址 (如 user@example.com)！", "error");
      if (this.inputRegisterEmail) this.inputRegisterEmail.focus();
      return;
    }

    if (this.turnstileEnabled && !this.cfToken) {
      this.showAlert("⚠️ 请先完成下方 Cloudflare 人机安全审查后再获取验证码！", "error");
      return;
    }

    if (this.btnSendEmailCode) this.btnSendEmailCode.disabled = true;
    if (this.btnSendCodeText) this.btnSendCodeText.textContent = "正在发送...";

    try {
      const resp = await fetch("/api/auth/send-email-code", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          email: email,
          purpose: "register",
          cf_token: this.cfToken || ""
        })
      });
      const data = await resp.json().catch(() => ({}));

      if (!resp.ok) {
        const errorDetail = data.detail || data.message || `发送失败 (HTTP ${resp.status})`;
        this.showAlert(`❌ ${errorDetail}`, "error");
        this.showToast(errorDetail, "error");
        if (this.btnSendEmailCode) this.btnSendEmailCode.disabled = false;
        if (this.btnSendCodeText) this.btnSendCodeText.textContent = "获取验证码";
        return;
      }

      this.showToast(data.message || "验证码已成功发送至邮箱！", "success");
      this.startEmailCooldown(data.cooldown || 60);

      // 如果包含调试验证码，显示一键填入胶囊
      if (data.dev_code && this.devCodeHintBox && this.devCodeVal) {
        this.devCodeVal.textContent = data.dev_code;
        this.devCodeHintBox.style.display = "flex";
      }
      if (this.inputRegisterEmailCode) this.inputRegisterEmailCode.focus();
    } catch (err) {
      console.error("Failed to send email code:", err);
      this.showAlert("❌ 网络通信异常，无法连接发信网关，请重试", "error");
      if (this.btnSendEmailCode) this.btnSendEmailCode.disabled = false;
      if (this.btnSendCodeText) this.btnSendCodeText.textContent = "获取验证码";
    }
  }

  async handleAuthSubmit() {
    const username = (this.inputUsername ? this.inputUsername.value : "").trim();
    const password = this.inputPassword ? this.inputPassword.value : "";
    const confirmPassword = this.inputConfirmPassword ? this.inputConfirmPassword.value : "";

    // 1. Validation
    if (!username) {
      this.showAlert("⚠️ 请先输入您的账号名称！", "error");
      if (this.inputUsername) this.inputUsername.focus();
      return;
    }
    if (username.length < 2 || username.length > 20) {
      this.showAlert("⚠️ 账号名称长度必须在 2 ~ 20 个字符之间！", "error");
      if (this.inputUsername) this.inputUsername.focus();
      return;
    }
    if (!password || password.length < 4) {
      this.showAlert("⚠️ 请输入账号密码 (长度至少 4 位字符)！", "error");
      if (this.inputPassword) this.inputPassword.focus();
      return;
    }

    let email = "";
    let emailCode = "";
    if (this.authMode === "register") {
      email = (this.inputRegisterEmail ? this.inputRegisterEmail.value : "").trim();
      emailCode = (this.inputRegisterEmailCode ? this.inputRegisterEmailCode.value : "").trim();
      const emailRegex = /^[a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+(?:\.[a-zA-Z0-9-]+)+$/;

      if (!email) {
        this.showAlert("⚠️ 注册新账号必须提供电子邮箱！", "error");
        if (this.inputRegisterEmail) this.inputRegisterEmail.focus();
        return;
      }
      if (!emailRegex.test(email)) {
        this.showAlert("⚠️ 邮箱格式不正确，请输入有效的电子邮箱地址 (如 user@example.com)！", "error");
        if (this.inputRegisterEmail) this.inputRegisterEmail.focus();
        return;
      }
      if (!emailCode || emailCode.length !== 6) {
        this.showAlert("⚠️ 请输入 6 位有效的邮箱安全验证码！", "error");
        if (this.inputRegisterEmailCode) this.inputRegisterEmailCode.focus();
        return;
      }
      if (password !== confirmPassword) {
        this.showAlert("⚠️ 两次输入的密码不一致，请仔细核对后重新输入！", "error");
        if (this.inputConfirmPassword) this.inputConfirmPassword.focus();
        return;
      }
    }

    if (this.turnstileEnabled && !this.cfToken) {
      this.showAlert("⚠️ 请先完成 Cloudflare 人机安全审查！", "error");
      return;
    }

    // 2. Disable button & show loading state
    this.setSubmitting(true);
    this.hideAlert();

    const isRegister = this.authMode === "register";
    const endpoint = isRegister ? "/api/auth/register" : "/api/auth/login";
    const roleRadio = document.querySelector('input[name="loginRole"]:checked');
    const role = roleRadio ? roleRadio.value : "player";

    const payload = {
      username: username,
      password: password,
      cf_token: this.cfToken || ""
    };
    if (isRegister) {
      payload.avatar = this.selectedAvatar || "🦊";
      payload.role = role;
      payload.email = email;
      payload.email_code = emailCode;
    }

    try {
      const resp = await fetch(endpoint, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload)
      });
      const data = await resp.json().catch(() => ({}));

      if (!resp.ok) {
        const errorDetail = data.detail || data.message || `请求失败 (HTTP ${resp.status})`;
        this.showAlert(`❌ ${errorDetail}`, "error");
        this.showToast(errorDetail, "error");
        this.setSubmitting(false);
        return;
      }

      // Success!
      const user = data.user || {};
      const finalAvatar = user.avatar || this.selectedAvatar || "🦊";
      const finalRole = user.role || role || "player";

      // Save credentials & state for seamless ArenaX connection
      const token = data.session_id || data.token || `sess-${Math.random().toString(16).substring(2, 14)}`;
      localStorage.setItem("arenax_token", token);
      localStorage.setItem("arenax_username", username);
      localStorage.setItem("arenax_avatar", finalAvatar);
      localStorage.setItem("arenax_role", finalRole);
      localStorage.setItem("arenax_has_logged_in", "true");
      localStorage.setItem("arenax_password", password);
      sessionStorage.setItem("arenax_password", password);

      const actionText = isRegister ? "注册成功" : "登录成功";
      this.showAlert(`🎉 ${actionText}！正在跳转至对决竞技场...`, "success");
      this.showToast(`${actionText}，欢迎玩家 ${finalAvatar} [${username}]！`, "success");

      // Redirect after brief delay
      setTimeout(() => {
        let dest = this.redirectUrl || "/arena";
        if (!dest || dest === "/" || dest === "/index.html" || dest === "/login.html" || dest.startsWith("/?")) {
          dest = "/arena";
        }
        window.location.replace(dest);
      }, 500);

    } catch (err) {
      console.error("Auth request error:", err);
      this.showAlert(`网络通信异常，请检查网关状态: ${err.message}`, "error");
      this.showToast("网络通信异常，请稍后重试", "error");
      this.setSubmitting(false);
    }
  }

  setSubmitting(submitting) {
    if (!this.btnSubmitAuth) return;
    this.btnSubmitAuth.disabled = submitting;
    if (submitting) {
      if (this.btnSubmitIcon) this.btnSubmitIcon.textContent = "⏳";
      if (this.btnSubmitLabel) this.btnSubmitLabel.textContent = this.authMode === "register" ? "正在注册账号..." : "正在验证身份...";
    } else {
      if (this.btnSubmitIcon) this.btnSubmitIcon.textContent = this.authMode === "register" ? "✨" : "🚀";
      if (this.btnSubmitLabel) this.btnSubmitLabel.textContent = this.authMode === "register" ? "立即注册并开启征程" : "立即登录并进入竞技场";
    }
  }

  showAlert(msg, type = "error") {
    if (!this.loginAlertBanner) return;
    this.loginAlertBanner.className = `login-alert-banner ${type}`;
    this.loginAlertBanner.textContent = msg;
    this.loginAlertBanner.style.display = "flex";
  }

  hideAlert() {
    if (!this.loginAlertBanner) return;
    this.loginAlertBanner.style.display = "none";
  }

  showToast(text, type = "info") {
    const container = document.getElementById("toastContainer");
    if (!container) return;

    const toast = document.createElement("div");
    toast.className = `toast ${type}`;
    const icon = type === "success" ? "✓" : (type === "error" ? "✗" : (type === "warning" ? "⚠️" : "ℹ"));
    toast.innerHTML = `<span>${icon}</span><span>${this.escapeHtml(text)}</span>`;

    container.appendChild(toast);
    setTimeout(() => {
      toast.style.opacity = "0";
      toast.style.transform = "translateY(12px)";
      toast.style.transition = "all 0.25s ease";
      setTimeout(() => toast.remove(), 250);
    }, 3800);
  }

  escapeHtml(str) {
    if (!str) return "";
    return String(str)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#039;");
  }
}

// Instantiate on DOM load
window.addEventListener("DOMContentLoaded", () => {
  window.arenaLoginApp = new ArenaLoginApp();
});
