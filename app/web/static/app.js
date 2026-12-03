/* Referral dashboard — vanilla SPA, no build step. */
(() => {
  "use strict";

  // Some Telegram clients inject initData after the page script starts, so it
  // must be read at request time instead of being cached once at load time.
  const telegramWebApp = () =>
    window.Telegram && window.Telegram.WebApp ? window.Telegram.WebApp : null;
  const TG = telegramWebApp();
  // Telegram delivers the signed payload in the URL hash when a client opens
  // the app in its in-app browser instead of injecting window.Telegram. It is
  // captured before the router rewrites the hash, so login survives navigation.
  const hashInitData = (() => {
    const raw = String(window.location.hash || "").replace(/^#/, "");
    if (!raw.includes("tgWebAppData=")) return "";
    let payload = "";
    try {
      payload = new URLSearchParams(raw).get("tgWebAppData") || "";
    } catch (_) {
      return "";
    }
    if (payload && window.history && window.history.replaceState) {
      try {
        window.history.replaceState(null, "", window.location.pathname + window.location.search);
      } catch (_) {}
    }
    return payload;
  })();
  const initDataNow = () => {
    const webApp = telegramWebApp();
    if (webApp && webApp.initData) return String(webApp.initData);
    return hashInitData;
  };
  // The bot opens the Mini App with ?code=<invite code>; keep it so the web
  // process can attribute the referral just like /start does.
  const inviteCode = new URLSearchParams(window.location.search).get("code") || "";
  const mePath = () => (inviteCode ? `/api/me?code=${encodeURIComponent(inviteCode)}` : "/api/me");
  const appEl = document.getElementById("app");
  const toastStack = document.getElementById("toasts");
  const modalRoot = document.getElementById("modal-root");

  const state = {
    me: null,
    config: { bot_username: "", channel_link: "" },
    route: "dashboard",
    theme: "dark",
    referralsFilter: "all",
    adminTab: "overview",
    usersQuery: "",
    usersPage: 1,
    configsPage: 1,
    configsStatus: "",
    channelsDraft: null,
    reward: null,
    issuedConfig: "",
  };

  /* ---------------------------------------------------------------- utils */
  const esc = (value) =>
    String(value == null ? "" : value).replace(/[&<>"']/g, (c) => ({
      "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
    }[c]));

  const n = (value) => Number(value || 0).toLocaleString("fa-IR");

  const handle = (username) => (username ? `<bdi dir="ltr">@${esc(username)}</bdi>` : "");

  const initials = (name) => {
    const clean = String(name || "؟").trim();
    return esc(clean.slice(0, 1));
  };

  function faDate(iso) {
    if (!iso) return "—";
    const date = new Date(iso);
    if (Number.isNaN(date.getTime())) return "—";
    const diff = (Date.now() - date.getTime()) / 1000;
    if (diff < 60) return "همین حالا";
    if (diff < 3600) return `${n(Math.round(diff / 60))} دقیقه پیش`;
    if (diff < 86400) return `${n(Math.round(diff / 3600))} ساعت پیش`;
    if (diff < 172800) return "دیروز";
    return new Intl.DateTimeFormat("fa-IR", { day: "numeric", month: "long" }).format(date);
  }

  function haptic(type) {
    try { TG && TG.HapticFeedback && TG.HapticFeedback.impactOccurred(type || "light"); } catch (_) {}
  }

  function toast(message, kind) {
    const node = document.createElement("div");
    node.className = "toast " + (kind || "");
    node.textContent = message;
    toastStack.appendChild(node);
    setTimeout(() => {
      node.style.opacity = "0";
      node.style.transition = "opacity .25s";
      setTimeout(() => node.remove(), 260);
    }, 2600);
  }

  async function copyText(text) {
    try {
      if (navigator.clipboard && window.isSecureContext) {
        await navigator.clipboard.writeText(text);
      } else {
        const area = document.createElement("textarea");
        area.value = text;
        area.style.position = "fixed";
        area.style.opacity = "0";
        document.body.appendChild(area);
        area.select();
        document.execCommand("copy");
        area.remove();
      }
      haptic("medium");
      toast("لینک کپی شد ✓", "ok");
    } catch (_) {
      toast("کپی نشد؛ لینک را دستی انتخاب کنید", "err");
    }
  }

  /* ------------------------------------------------------------------ api */
  const authHeaders = () => {
    const headers = {};
    const initData = initDataNow();
    if (initData) headers["X-Telegram-Init-Data"] = initData;
    return headers;
  };

  class ApiError extends Error {
    constructor(message, status) {
      super(message);
      this.name = "ApiError";
      this.status = status;
    }
    // The server rejected the request because the visitor is not signed in.
    get needsSignIn() {
      return this.status === 401;
    }
  }

  async function api(path, options) {
    const opts = Object.assign({ headers: Object.assign({ "Content-Type": "application/json" }, authHeaders()) }, options || {});
    if (opts.body && typeof opts.body !== "string") opts.body = JSON.stringify(opts.body);
    const response = await fetch(path, opts);
    if (!response.ok) {
      let detail = "خطا در ارتباط با سرور";
      try {
        const data = await response.json();
        if (data && data.detail) detail = typeof data.detail === "string" ? data.detail : detail;
      } catch (_) {}
      const error = new ApiError(detail, response.status);
      if (!error.needsSignIn) toast(detail, "err");
      throw error;
    }
    return response.json();
  }

  /* ---------------------------------------------------------------- icons */
  const icon = (name, size) => {
    const paths = {
      home: '<path d="M3 10.5 12 3l9 7.5"/><path d="M5 9.5V21h5v-6h4v6h5V9.5"/>',
      users: '<circle cx="9" cy="8" r="3.2"/><path d="M2.5 20c.6-3.6 3.3-5.6 6.5-5.6s5.9 2 6.5 5.6"/><path d="M17 5.2a3 3 0 0 1 0 5.6"/><path d="M18.4 14.6c2 .6 3.2 2.4 3.6 5.4"/>',
      trophy: '<path d="M7 4h10v5a5 5 0 0 1-10 0z"/><path d="M7 5H4v2a3 3 0 0 0 3 3"/><path d="M17 5h3v2a3 3 0 0 1-3 3"/><path d="M12 14v4"/><path d="M8.5 21h7l-.7-3h-5.6z"/>',
      shield: '<path d="M12 3l7 3v6c0 5-3.2 7.6-7 9-3.8-1.4-7-4-7-9V6z"/><path d="m9 12 2 2 4-4"/>',
      copy: '<rect x="9" y="9" width="11" height="11" rx="2.5"/><path d="M15 5.5A2.5 2.5 0 0 0 12.5 3H6a2.5 2.5 0 0 0-2.5 2.5V13A2.5 2.5 0 0 0 6 15.5"/>',
      share: '<path d="M12 15V4"/><path d="m8 8 4-4 4 4"/><path d="M4 14v4.5A2.5 2.5 0 0 0 6.5 21h11a2.5 2.5 0 0 0 2.5-2.5V14"/>',
      qr: '<rect x="3" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="3" width="7" height="7" rx="1.5"/><rect x="3" y="14" width="7" height="7" rx="1.5"/><path d="M14 14h3v3h-3z"/><path d="M20 17v4h-4"/><path d="M17 21h4"/>',
      check: '<path d="m4.5 12.5 5 5L20 7"/>',
      clock: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5.5l3.5 2"/>',
      gift: '<rect x="3" y="8.5" width="18" height="4" rx="1.2"/><path d="M5 12.5V20h14v-7.5"/><path d="M12 8.5V20"/><path d="M12 8.5S10.5 3 7.8 3.6 8.2 8.5 12 8.5Z"/><path d="M12 8.5s1.5-5.5 4.2-4.9S15.8 8.5 12 8.5Z"/>',
      server: '<rect x="3" y="4" width="18" height="7" rx="2"/><rect x="3" y="13" width="18" height="7" rx="2"/><path d="M7 7.5h.01M7 16.5h.01"/>',
      plus: '<path d="M12 5v14M5 12h14"/>',
      x: '<path d="M6 6l12 12M18 6L6 18"/>',
      chart: '<path d="M4 20h16"/><rect x="6" y="11" width="3.2" height="6" rx="1"/><rect x="11" y="6" width="3.2" height="11" rx="1"/><rect x="16" y="9" width="3.2" height="8" rx="1"/>',
      settings: '<circle cx="12" cy="12" r="3"/><path d="M19.4 14a1.6 1.6 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.6 1.6 0 0 0-1.8-.3 1.6 1.6 0 0 0-1 1.5V20a2 2 0 1 1-4 0v-.1a1.6 1.6 0 0 0-1-1.5 1.6 1.6 0 0 0-1.8.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1a1.6 1.6 0 0 0 .3-1.8 1.6 1.6 0 0 0-1.5-1H4a2 2 0 1 1 0-4h.1a1.6 1.6 0 0 0 1.5-1 1.6 1.6 0 0 0-.3-1.8l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.6 1.6 0 0 0 1.8.3H10a1.6 1.6 0 0 0 1-1.5V4a2 2 0 1 1 4 0v.1a1.6 1.6 0 0 0 1 1.5 1.6 1.6 0 0 0 1.8-.3l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.6 1.6 0 0 0-.3 1.8V10a1.6 1.6 0 0 0 1.5 1H20a2 2 0 1 1 0 4h-.1a1.6 1.6 0 0 0-1.5 1z"/>',
      search: '<circle cx="11" cy="11" r="6.5"/><path d="m16 16 4.5 4.5"/>',
      logout: '<path d="M9 4H6a2 2 0 0 0-2 2v12a2 2 0 0 0 2 2h3"/><path d="M15 8l4 4-4 4"/><path d="M19 12H9"/>',
      sun: '<circle cx="12" cy="12" r="4.2"/><path d="M12 2.5v2M12 19.5v2M2.5 12h2M19.5 12h2M5.2 5.2l1.4 1.4M17.4 17.4l1.4 1.4M18.8 5.2l-1.4 1.4M6.6 17.4l-1.4 1.4"/>',
      moon: '<path d="M20 14.5A8.5 8.5 0 0 1 9.5 4 8.5 8.5 0 1 0 20 14.5Z"/>',
      send: '<path d="M21 3 3 10.5l7 2.5 2.5 7z"/><path d="M21 3 10 13"/>',
      medal: '<circle cx="12" cy="15" r="5.5"/><path d="M8.5 10.5 6 3h4l2 5"/><path d="M15.5 10.5 18 3h-4l-2 5"/>',
      arrow: '<path d="M14 6l-6 6 6 6"/>',
    };
    const svg = `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" ${size ? `width="${size}" height="${size}"` : ""}>${paths[name] || ""}</svg>`;
    return svg;
  };

  /* ---------------------------------------------------------------- theme */
  function applyTheme(theme) {
    state.theme = theme;
    document.documentElement.setAttribute("data-theme", theme);
    const meta = document.querySelector('meta[name="theme-color"]');
    if (meta) meta.setAttribute("content", theme === "dark" ? "#080b12" : "#f4f6fb");
    if (TG && TG.setHeaderColor) {
      try { TG.setHeaderColor(theme === "dark" ? "#080b12" : "#f4f6fb"); } catch (_) {}
      try { TG.setBackgroundColor(theme === "dark" ? "#080b12" : "#f4f6fb"); } catch (_) {}
    }
    try { localStorage.setItem("refapp-theme", theme); } catch (_) {}
  }

  function initTheme() {
    let theme = null;
    try { theme = localStorage.getItem("refapp-theme"); } catch (_) {}
    if (!theme) {
      if (TG && TG.colorScheme) theme = TG.colorScheme;
      else theme = window.matchMedia && window.matchMedia("(prefers-color-scheme: light)").matches ? "light" : "dark";
    }
    applyTheme(theme === "light" ? "light" : "dark");
  }

  function toggleTheme() {
    applyTheme(state.theme === "dark" ? "light" : "dark");
    haptic("light");
    const me = state.me;
    if (me) renderShell(me, true);
  }

  /* ---------------------------------------------------------------- shell */
  const navItems = (isAdmin) => {
    const items = [
      { key: "dashboard", label: "داشبورد", icon: "home" },
      { key: "reward", label: "کانفیگ من", icon: "gift" },
      { key: "referrals", label: "دعوت‌ها", icon: "users" },
      { key: "leaderboard", label: "برترین‌ها", icon: "trophy" },
    ];
    if (isAdmin) items.push({ key: "admin", label: "مدیریت", icon: "shield" });
    return items;
  };

  const themeButton = () =>
    `<button class="theme-toggle" data-action="theme" aria-label="تغییر پوسته">${icon(state.theme === "dark" ? "sun" : "moon")}</button>`;

  function shellHtml(me) {
    const items = navItems(me.is_admin);
    const profile = me.profile;
    const nav = (cls) =>
      items
        .map(
          (item) => `<a class="${cls}${state.route === item.key ? " active" : ""}" href="#/${item.key}" data-route="${item.key}">
        ${icon(item.icon)}<span>${item.label}</span></a>`
        )
        .join("");

    return `
      <div class="shell">
        <aside class="sidebar">
          <div class="brand">
            <div class="brand-mark">🎁</div>
            <div>دعوت<small>داشبورد ربات معرف</small></div>
          </div>
          <nav class="stack" style="gap:4px">${nav("side-link")}</nav>
          <div class="side-foot">
            <div class="side-user">
              <div class="avatar avatar-brand">${initials(profile.first_name)}</div>
              <div style="min-width:0">
                <div class="item-title">${esc(profile.first_name)}</div>
                <div class="item-sub">${profile.username ? handle(profile.username) : "کاربر تلگرام"}</div>
              </div>
            </div>
            <div class="row" style="gap:8px">
              ${themeButton()}
            </div>
          </div>
        </aside>

        <main class="main">
          <header class="topbar">
            <div class="brand">
              <div class="brand-mark">🎁</div>
              <div>دعوت<small>داشبورد ربات معرف</small></div>
            </div>
            <div class="topbar-actions">
              ${themeButton()}
              <div class="avatar avatar-brand">${initials(profile.first_name)}</div>
            </div>
          </header>
          <section id="view"></section>
        </main>

        <nav class="tabbar">${nav("")}</nav>
      </div>`;
  }

  function renderShell(me, keepView) {
    appEl.innerHTML = shellHtml(me);
    if (keepView) {
      const view = document.getElementById("view");
      if (view) view.innerHTML = state.lastViewHtml || "";
    }
  }

  /* ------------------------------------------------------------- fragments */
  const skeletonBlock = (height) => `<div class="skeleton" style="height:${height}px"></div>`;

  function viewSkeleton() {
    return `
      <div class="stack" style="gap:14px; margin-top:16px">
        ${skeletonBlock(168)}
        <div class="stat-grid">
          ${skeletonBlock(96)}${skeletonBlock(96)}${skeletonBlock(96)}${skeletonBlock(96)}
        </div>
        ${skeletonBlock(140)}
      </div>`;
  }

  function statCard(label, iconName, value, hint, tone) {
    return `
      <div class="stat">
        <div class="stat-label">${icon(iconName)} ${label}</div>
        <div class="stat-value ${tone || ""}">${value}</div>
        <div class="stat-hint">${hint || ""}</div>
      </div>`;
  }

  function statusChip(status) {
    return status === "confirmed"
      ? `<span class="chip chip-confirmed">تاییدشده</span>`
      : `<span class="chip chip-pending">در انتظار</span>`;
  }

  function emptyState(title, text, emoji) {
    return `<div class="empty">
      <div class="empty-icon">${emoji || "✨"}</div>
      <h3>${esc(title)}</h3>
      <p>${esc(text)}</p>
    </div>`;
  }

  /* ------------------------------------------------------------- dashboard */
  function dashboardHtml(me) {
    const stats = me.stats;
    const reward = me.reward;
    const percent = Math.min(100, Math.round((reward.progress / reward.threshold) * 100));
    const link = me.invite_link || "";
    const channel = me.channel || {};

    const gate = me.verified
      ? ""
      : `
        <div class="card card-pad" style="margin-top:16px">
          <h2>🔒 عضویت در چنلها</h2>
          <p class="muted">برای استفاده از ربات و وباپ ابتدا در تمام چنلهای زیر عضو شوید.</p>
          <div class="list" style="margin:12px 0">
            ${(me.channels || [])
              .map((c) => {
                const href = c.invite_link || (String(c.chat_id || "").startsWith("@") ? "https://t.me/" + String(c.chat_id).slice(1) : "#");
                return `<a class="item" href="${esc(href)}" target="_blank" rel="noopener">
                  <div class="item-main"><div class="item-title">📢 ${esc(c.name || c.chat_id)}</div></div>
                </a>`;
              })
              .join("")}
          </div>
          <button class="btn btn-primary btn-block" data-action="membership-confirm">✅ تایید عضویت</button>
        </div>`;

    const recent = (me.recent || []).length
      ? (me.recent || [])
          .map(
            (item) => `
        <div class="item">
          <div class="avatar">${initials(item.first_name)}</div>
          <div class="item-main">
            <div class="item-title">${esc(item.first_name || item.username || "کاربر " + item.referred_id)}</div>
            <div class="item-sub">${item.status === "confirmed" ? "تایید شده · " + faDate(item.confirmed_at) : "ورود از لینک تو · " + faDate(item.created_at)}</div>
          </div>
          ${statusChip(item.status)}
        </div>`
          )
          .join("")
      : emptyState("هنوز دعوتی نداری", "لینک اختصاصی‌ات را برای دوستانت بفرست تا اولین دعوت ثبت شود.", "🔗");

    const board = (me.leaderboard_preview || []).length
      ? (me.leaderboard_preview || [])
          .map(
            (row) => `
        <div class="item">
          <div class="rank-badge">${n(row.rank)}</div>
          <div class="avatar ${row.is_me ? "avatar-brand" : ""}">${initials(row.name)}</div>
          <div class="item-main">
            <div class="item-title">${esc(row.name)}${row.is_me ? ' <span class="chip chip-brand chip-plain">من</span>' : ""}</div>
            <div class="item-sub">${row.username ? handle(row.username) : "کاربر تلگرام"}</div>
          </div>
          <div class="item-side"><b class="num">${n(row.count)}</b><span class="tiny muted">دعوت</span></div>
        </div>`
          )
          .join("")
      : emptyState("جدول هنوز خالی است", "با اولین دعوت تاییدشده وارد جدول برترین‌ها می‌شوی.", "🏆");

    return `
      ${gate}
      <div class="hero">
        <div class="hero-greet">
          <div class="avatar avatar-brand" style="width:46px;height:46px;flex-basis:46px">${initials(me.profile.first_name)}</div>
          <div>
            <h1>سلام ${esc(me.profile.first_name)} 👋</h1>
            <p>لینک اختصاصی‌ات را بفرست، دعوت‌های تاییدشده را اینجا ببین.</p>
          </div>
        </div>

        <div class="invite-box">
          <div class="invite-link" id="invite-link" title="${esc(link)}">${esc(link || "نام کاربری ربات هنوز تنظیم نشده")}</div>
          <button class="btn btn-accent btn-sm" data-action="copy">${icon("copy")} کپی</button>
        </div>

        <div class="hero-actions">
          <button class="btn btn-primary" data-action="share">${icon("send")} ارسال لینک</button>
          ${channel.link ? `<a class="btn btn-ghost" href="${esc(channel.link)}" target="_blank" rel="noopener">${icon("users")} عضویت در چنل</a>` : ""}
          <button class="btn btn-ghost btn-icon" data-action="qr" aria-label="نمایش QR">${icon("qr")}</button>
        </div>
      </div>

      <div class="stat-grid">
        ${statCard("دعوت تاییدشده", "check", n(stats.confirmed), "امتیاز فعلی تو", "stat-accent")}
        ${statCard("در انتظار", "clock", n(stats.pending), "منتظر عضویت", "stat-warn")}
        ${statCard("رتبه", "medal", stats.rank ? n(stats.rank) : "—", "در جدول برترین‌ها")}
        ${statCard("تا جایزه", "gift", n(reward.remaining), reward.remaining > 0 ? "دعوت باقی‌مانده" : "جایزه آماده است")}
      </div>

      <div class="dashboard-cols">
        <div class="stack">
          <div class="card reward">
            <div class="reward-top">
              <div>
                <h3>جایزه دعوت‌ها</h3>
                <p class="small muted" style="margin:2px 0 0">
                  ${
                    reward.remaining > 0
                      ? `${n(reward.remaining)} دعوت دیگر تا جایزه بعدی`
                      : "🎉 جایزه این مرحله را گرفتی!"
                  }
                </p>
              </div>
              <div class="reward-badge">🎁</div>
            </div>
            <div class="progress"><div class="progress-fill" style="width:${percent}%"></div></div>
            <div class="progress-meta">
              <span>${n(reward.progress)} از ${n(reward.threshold)} دعوت</span>
              <span>${n(percent)}٪</span>
            </div>
          </div>

          <div class="card card-pad">
            <h3 style="margin:0 0 12px; font-size:15px">چطور کار می‌کند؟</h3>
            <div class="steps">
              <div class="step">
                <div class="step-num">۱</div>
                <div class="step-body"><b>لینک را بفرست</b><span>لینک اختصاصی‌ات را برای دوستان و گروه‌ها بفرست.</span></div>
              </div>
              <div class="step">
                <div class="step-num">۲</div>
                <div class="step-body"><b>دوستت وارد ربات می‌شود</b><span>با زدن لینک، ربات او را به تو نسبت می‌دهد.</span></div>
              </div>
              <div class="step">
                <div class="step-num">۳</div>
                <div class="step-body"><b>عضویت تایید می‌شود</b><span>پس از عضویت در چنل، دعوت تایید و امتیاز ثبت می‌شود.</span></div>
              </div>
            </div>
          </div>
        </div>

        <div class="stack">
          <div class="section-title" style="margin-top:0">
            <h2>آخرین دعوت‌ها</h2>
            <a href="#/referrals">همه</a>
          </div>
          <div class="list">${recent}</div>

          <div class="section-title">
            <h2>صدر جدول</h2>
            <a href="#/leaderboard">همه</a>
          </div>
          <div class="list">${board}</div>
        </div>
      </div>
    `;
  }

  /* ------------------------------------------------------------- referrals */
  function referralsHtml(data) {
    const filters = [
      { key: "all", label: "همه" },
      { key: "confirmed", label: "تاییدشده" },
      { key: "pending", label: "در انتظار" },
    ];
    const rows = data.items.length
      ? data.items
          .map((item) => {
            const date = item.status === "confirmed" ? item.confirmed_at : item.created_at;
            return `
        <div class="item">
          <div class="avatar">${initials(item.name)}</div>
          <div class="item-main">
            <div class="item-title">${esc(item.name)}</div>
            <div class="item-sub">${item.username ? handle(item.username) + " · " : ""}${faDate(date)}</div>
          </div>
          ${statusChip(item.status)}
        </div>`;
          })
          .join("")
      : emptyState(
          state.referralsFilter === "pending" ? "دعوت در انتظاری نداری" : "هنوز دعوتی ثبت نشده",
          "لینک اختصاصی‌ات را با دوستانت به اشتراک بگذار؛ هر عضویت تاییدشده یک امتیاز است.",
          "📨"
        );

    return `
      <div class="page-head">
        <h1>دعوت‌های من</h1>
        <p>${n(data.stats.confirmed)} تاییدشده · ${n(data.stats.pending)} در انتظار</p>
      </div>
      <div class="filters">
        ${filters
          .map(
            (f) =>
              `<button class="filter${state.referralsFilter === f.key ? " active" : ""}" data-action="filter" data-filter="${f.key}">${f.label}</button>`
          )
          .join("")}
      </div>
      <div class="list" style="margin-top:12px">${rows}</div>`;
  }

  /* ----------------------------------------------------------- leaderboard */
  function leaderboardHtml(data) {
    const items = data.items || [];
    const top3 = items.slice(0, 3);
    const rest = items.slice(3);
    const order = [1, 0, 2]; // second, first, third for a podium look
    const podium = top3.length
      ? `<div class="podium">
          ${order
            .filter((i) => top3[i])
            .map((i) => {
              const row = top3[i];
              const cls = i === 0 ? "first" : i === 1 ? "second" : "third";
              return `<div class="podium-col ${cls}">
                <div class="podium-avatar">${initials(row.name)}</div>
                <div class="podium-name">${esc(row.name)}</div>
                <div class="podium-count">${n(row.count)} دعوت</div>
                <div class="podium-base">${n(i + 1)}</div>
              </div>`;
            })
            .join("")}
        </div>`
      : emptyState("جدول هنوز خالی است", "با اولین دعوت تاییدشده، اسم تو اینجا ثبت می‌شود.", "🏆");

    const restHtml = rest.length
      ? rest
          .map(
            (row) => `
        <div class="item ${row.is_me ? "me-row" : ""}">
          <div class="rank-badge">${n(row.rank)}</div>
          <div class="avatar ${row.is_me ? "avatar-brand" : ""}">${initials(row.name)}</div>
          <div class="item-main">
            <div class="item-title">${esc(row.name)}${row.is_me ? ' <span class="chip chip-brand chip-plain">من</span>' : ""}</div>
            <div class="item-sub">${row.username ? handle(row.username) : "کاربر تلگرام"}</div>
          </div>
          <div class="item-side"><b class="num">${n(row.count)}</b><span class="tiny muted">دعوت</span></div>
        </div>`
          )
          .join("")
      : "";

    return `
      <div class="page-head"><h1>جدول برترین‌ها</h1><p>بر اساس تعداد دعوت‌های تاییدشده</p></div>
      <div class="card" style="padding-bottom:12px; overflow:hidden">
        ${top3.length ? podium : ""}
        <div class="card-pad">${restHtml ? `<div class="list">${restHtml}</div>` : top3.length ? "" : podium}</div>
      </div>`;
  }

  /* ----------------------------------------------------------------- admin */
  function adminTabs() {
    const tabs = [
      { key: "overview", label: "نمای کلی" },
      { key: "configs", label: "کانفیگ‌ها" },
      { key: "channels", label: "چنلها" },
      { key: "users", label: "کاربران" },
      { key: "settings", label: "تنظیمات" },
    ];
    return `<div class="filters" style="margin-bottom:14px">
      ${tabs.map((t) => `<button class="filter${state.adminTab === t.key ? " active" : ""}" data-action="admin-tab" data-tab="${t.key}">${t.label}</button>`).join("")}
    </div>`;
  }

  function chartHtml(daily) {
    const max = Math.max(1, ...daily.map((d) => d.count));
    return `<div class="chart">
      ${daily
        .map(
          (d) => `<div class="chart-bar" title="${esc(d.date)}">
            <b>${n(d.count)}</b>
            <span style="height:${Math.max(3, Math.round((d.count / max) * 100))}%"></span>
          </div>`
        )
        .join("")}
    </div>
    <div class="row between small muted" style="margin-top:8px">
      <span>۱۴ روز پیش</span><span>امروز</span>
    </div>`;
  }

  function adminOverviewHtml(data) {
    const pending = (data.pending || []).length
      ? data.pending
          .map(
            (item) => `
        <div class="item">
          <div class="avatar">${initials(item.first_name)}</div>
          <div class="item-main">
            <div class="item-title">${esc(item.first_name || item.username || "کاربر " + item.referred_id)}</div>
            <div class="item-sub">دعوت‌شده توسط ${esc(item.referrer_name || item.referrer_username || "کاربر " + item.referrer_id)} · ${faDate(item.created_at)}</div>
          </div>
          <button class="btn btn-soft btn-sm" data-action="confirm" data-id="${item.referred_id}">${icon("check")} تایید</button>
        </div>`
          )
          .join("")
      : emptyState("صف انتظار خالی است", "همه دعوت‌ها تعیین تکلیف شده‌اند.", "✅");

    return `
      <div class="kpi-grid">
        ${statCard("کل کاربران", "users", n(data.total_users), n(data.new_users_today) + " کاربر جدید امروز")}
        ${statCard("دعوت تاییدشده", "check", n(data.total_confirmed), n(data.today_confirmed) + " تا امروز", "stat-accent")}
        ${statCard("در انتظار", "clock", n(data.total_pending), n(data.week_confirmed) + " تایید در ۷ روز", "stat-warn")}
        ${statCard("نرخ تبدیل", "chart", n(data.conversion) + "٪", "تاییدشده از کل دعوت‌ها")}
      </div>

      <div class="dashboard-cols" style="margin-top:16px">
        <div class="card card-pad">
          <div class="row between">
            <h3 style="margin:0; font-size:15px">روند تایید دعوت‌ها</h3>
            <span class="chip chip-brand chip-plain">۱۴ روز اخیر</span>
          </div>
          ${chartHtml(data.daily || [])}
        </div>

        <div class="card card-pad">
          <div class="row between" style="margin-bottom:10px">
            <h3 style="margin:0; font-size:15px">تنظیمات سریع</h3>
            <button class="link-btn" data-action="admin-tab" data-tab="settings">ویرایش</button>
          </div>
          <div class="stack" style="gap:6px">
            <div class="meta-row"><span class="muted">چنل</span><b dir="ltr">${esc(data.channel.id || "تنظیم نشده")}</b></div>
            <div class="divider" style="margin:6px 0"></div>
            <div class="meta-row"><span class="muted">لینک چنل</span><b dir="ltr" style="font-size:11px">${esc(data.channel.link || "—")}</b></div>
            <div class="divider" style="margin:6px 0"></div>
            <div class="meta-row"><span class="muted">آستانه جایزه</span><b>${n(data.reward_threshold)} دعوت</b></div>
          </div>
        </div>
      </div>

      <div class="section-title"><h2>در انتظار تایید</h2><a href="#/admin">${n(data.total_pending)} مورد</a></div>
      <div class="list">${pending}</div>

      <div class="section-title"><h2>کاربران تازه</h2><a href="#" data-action="admin-tab" data-tab="users">همه کاربران</a></div>
      <div class="card table-wrap">
        <table class="data">
          <thead><tr><th>کاربر</th><th>کد دعوت</th><th>تاییدشده</th><th>عضویت</th></tr></thead>
          <tbody>
            ${(data.recent_users || [])
              .map(
                (u) => `<tr>
                  <td>${esc(u.first_name || "کاربر")}${u.username ? ` <span class="muted">${handle(u.username)}</span>` : ""}</td>
                  <td dir="ltr" class="muted">${esc(u.ref_code)}</td>
                  <td class="num">${n(u.confirmed)}</td>
                  <td class="muted">${faDate(u.created_at)}</td>
                </tr>`
              )
              .join("") || `<tr><td colspan="4" class="muted">کاربری ثبت نشده است.</td></tr>`}
          </tbody>
        </table>
      </div>`;
  }

  function adminUsersHtml(data) {
    const pages = Array.from({ length: Math.min(5, data.pages) }, (_, i) => i + 1).map((p) => p);
    return `
      <div class="row" style="gap:8px; margin-bottom:12px">
        <div style="position:relative; flex:1">
          <input class="input" id="user-search" placeholder="جستجو بر اساس نام، یوزرنیم یا شناسه..." value="${esc(state.usersQuery)}" />
        </div>
      </div>
      <div class="card table-wrap">
        <table class="data">
          <thead><tr><th>#</th><th>کاربر</th><th>کد</th><th>تاییدشده</th><th>در انتظار</th><th>آخرین فعالیت</th></tr></thead>
          <tbody>
            ${
              data.items.length
                ? data.items
                    .map(
                      (u) => `<tr>
                        <td class="muted num" dir="ltr">${esc(u.user_id)}</td>
                        <td>${esc(u.first_name || "کاربر")}${u.username ? ` <span class="muted">${handle(u.username)}</span>` : ""}</td>
                        <td dir="ltr" class="muted">${esc(u.ref_code)}</td>
                        <td class="num">${n(u.confirmed)}</td>
                        <td class="num">${n(u.pending)}</td>
                        <td class="muted">${faDate(u.last_seen_at || u.created_at)}</td>
                      </tr>`
                    )
                    .join("")
                : `<tr><td colspan="6" class="muted">کاربری پیدا نشد.</td></tr>`
            }
          </tbody>
        </table>
      </div>
      <div class="pager">
        <span class="small muted">${n(data.total)} کاربر · صفحه ${n(data.page)} از ${n(data.pages)}</span>
        <div class="row">
          <button class="btn btn-ghost btn-sm" data-action="page" data-page="${data.page - 1}" ${data.page <= 1 ? "disabled" : ""}>قبلی</button>
          <button class="btn btn-ghost btn-sm" data-action="page" data-page="${data.page + 1}" ${data.page >= data.pages ? "disabled" : ""}>بعدی</button>
        </div>
      </div>`;
  }

  function collectChannels() {
    const items = [];
    document.querySelectorAll("[data-channel-field]").forEach((node) => {
      const index = Number(node.dataset.index);
      if (!items[index]) items[index] = { chat_id: "", name: "", invite_link: "" };
      items[index][node.dataset.channelField] = String(node.value || "").trim();
    });
    return items
      .filter(Boolean)
      .map((item, position) => ({
        chat_id: item.chat_id,
        name: item.name || item.chat_id,
        invite_link: item.invite_link || "",
        position,
      }));
  }

  function awaitSafeChannels() {
    return state.channelsDraft || collectChannels();
  }

  async function saveChannels(button) {
    const channels = collectChannels().filter((item) => item.chat_id);
    button.disabled = true;
    try {
      await api("/api/admin/channels", { method: "PUT", body: { channels } });
      toast("چنلها ذخیره شد ✓", "ok");
      state.channelsDraft = null;
      loadView();
    } catch (_) {
      button.disabled = false;
    }
  }

  function adminChannelsHtml(data) {
    const items = state.channelsDraft || (data.items || []);
    const rows = items
      .map(
        (c, i) => `
        <div class="card card-pad" style="margin-bottom:10px">
          <div class="field">
            <label>آیدی چنل (مثلاً @channel یا -100...)
            <input class="input" data-channel-field="chat_id" data-index="${i}" value="${esc(c.chat_id || "")}" /></label>
            <label>نام دکمه شیشهای
            <input class="input" data-channel-field="name" data-index="${i}" value="${esc(c.name || "")}" /></label>
            <label>لینک دعوت
            <input class="input" data-channel-field="invite_link" data-index="${i}" value="${esc(c.invite_link || "")}" /></label>
          </div>
          <button class="btn btn-soft btn-sm" data-action="channel-remove" data-index="${i}">🗑 حذف چنل</button>
        </div>`
      )
      .join("");

    return `
      <div class="card card-pad">
        <h2>چنلهای عضویت</h2>
        <p class="muted">کاربر قبل از استفاده از ربات باید در تمام این چنلها عضو شود. تغییرات در دیتابیس ذخیره و مقدم بر مقادیر ENV است.</p>
        <div style="margin-top:14px">${rows || emptyState("چنلی تنظیم نشده", "یک چنل اضافه کنید.", "📢")}</div>
        <div class="row" style="gap:8px; margin-top:14px">
          <button class="btn btn-ghost" data-action="channel-add">➕ چنل جدید</button>
          <button class="btn btn-primary" data-action="channel-save">💾 ذخیره</button>
        </div>
      </div>`;
  }

  function adminSettingsHtml(data) {
    return `
      <div class="card card-pad">
        <form id="settings-form" class="stack" style="gap:0">
          <div class="field">
            <label for="channel_id">شناسه چنل</label>
            <input class="input" id="channel_id" name="channel_id" dir="ltr" value="${esc(data.channel_id)}" placeholder="@mychannel یا -100123456789" />
            <small>همان چیزی که در دستور <code dir="ltr">/setchannel</code> ربات استفاده می‌شود.</small>
          </div>
          <div class="field">
            <label for="channel_invite_link">لینک دعوت چنل</label>
            <input class="input" id="channel_invite_link" name="channel_invite_link" dir="ltr" value="${esc(data.channel_invite_link)}" placeholder="https://t.me/+xxxx" />
            <small>برای چنل خصوصی لینک دعوت الزامی است.</small>
          </div>
          <div class="field">
            <label for="reward_threshold">آستانه جایزه</label>
            <input class="input" id="reward_threshold" name="reward_threshold" type="number" min="1" max="1000" value="${esc(data.reward_threshold)}" />
            <small>تعداد دعوت لازم برای جایزه که نوار پیشرفت کاربران بر اساس آن پر می‌شود.</small>
          </div>
          <div class="divider"></div>
          <div class="stack" style="gap:6px; margin-bottom:14px">
            <div class="meta-row"><span class="muted">یوزرنیم ربات</span><b dir="ltr">${esc(data.bot_username || "—")}</b></div>
            <div class="meta-row"><span class="muted">آدرس وب‌اپ</span><b dir="ltr" style="font-size:11px">${esc(data.webapp_url || "تنظیم نشده")}</b></div>
          </div>
          <button class="btn btn-primary btn-block" type="submit">${icon("settings")} ذخیره تنظیمات</button>
        </form>
      </div>`;
  }

  /* ----------------------------------------------------------------- reward */
  const REASON_TEXT = {
    blocked: "دسترسی شما به دریافت کانفیگ مسدود شده است. با پشتیبانی تماس بگیرید.",
    daily_limit: "سهمیهٔ امروز را استفاده کرده‌اید؛ فردا دوباره تلاش کنید.",
    out_of_stock: "موجودی استخر تمام شده؛ با ثبت درخواست در اولویت تحویل قرار می‌گیرید.",
  };

  function shortUri(uri) {
    const text = String(uri || "");
    return text.length > 32 ? text.slice(0, 20) + "…" + text.slice(-8) : text;
  }

  function rewardHtml(r) {
    state.reward = r;
    const cost = Math.max(1, Number(r.cost) || 1);
    const ready = Math.min(Math.max(0, r.confirmed - r.spent), cost);
    const pct = Math.min(100, Math.round((ready / cost) * 100));
    let reason = REASON_TEXT[r.reason] || "";
    if (r.reason === "insufficient") {
      reason = `برای دریافت کانفیگ ${n(Math.max(0, r.price - r.balance))} امتیاز دیگر لازم دارید.`;
    }
    const configs = r.configs || [];
    const list = configs.length
      ? configs
          .map(
            (c) => `<div class="item">
            <div class="item-main">
              <div class="item-title">${esc(c.label || c.kind || "کانفیگ")} <span class="chip chip-brand chip-plain">${esc(c.kind)}</span></div>
              <div class="item-sub" dir="ltr" style="font-family:var(--mono, monospace); overflow:hidden; text-overflow:ellipsis">${esc(shortUri(c.uri))}</div>
              <div class="item-sub">${faDate(c.assigned_at)} · ${n(c.spent_points)} امتیاز</div>
            </div>
            <div class="item-side"><button class="btn btn-ghost btn-sm" data-action="copy-config" data-id="${c.id}">${icon("copy")} کپی</button></div>
          </div>`
          )
          .join("")
      : emptyState("هنوز کانفیگی نگرفته‌اید", "با دعوت دوستان امتیاز جمع کنید و اولین کانفیگ را تحویل بگیرید.", "🎁");

    return `
      <div class="page-head"><h1>کانفیگ من</h1><p>هر ${n(cost)} دعوت تاییدشده = یک کانفیگ VPN</p></div>
      <div class="card card-pad" style="margin-bottom:14px">
        <div class="stat-grid" style="margin-bottom:14px">
          ${statCard("امتیاز قابل استفاده", "gift", n(r.balance), r.free ? "اولین کانفیگ رایگان" : "قابل خرج", "stat-accent")}
          ${statCard("دعوت تاییدشده", "check", n(r.confirmed), "مجموع امتیاز")}
          ${statCard("موجودی استخر", "server", n(r.stock), "کانفیگ آماده")}
        </div>
        <div class="progress"><div class="progress-fill" style="width:${pct}%"></div></div>
        <div class="progress-meta"><span>${n(ready)} از ${n(cost)} امتیاز</span><span>${n(r.remaining_today)} از ${n(r.daily_limit)} سهمیه امروز</span></div>
        ${reason ? `<p class="small muted" style="margin:12px 0 0">${esc(reason)}</p>` : ""}
        <div class="stack" style="gap:8px; margin-top:14px">
          <button class="btn btn-primary btn-block" data-action="claim" ${r.can_claim ? "" : "disabled"}>${icon("gift")} دریافت کانفیگ</button>
          ${r.reason === "out_of_stock" && !r.waiting_request ? `<button class="btn btn-ghost btn-block" data-action="restock">ثبت درخواست شارژ</button>` : ""}
          ${r.waiting_request ? `<p class="small muted" style="margin:0; text-align:center">درخواست شما ثبت شده و در اولویت تحویل است.</p>` : ""}
        </div>
      </div>
      <div class="card card-pad">
        <div class="section-title" style="margin-top:0"><h2>کانفیگ‌های من</h2><span class="chip chip-plain">${n(configs.length)}</span></div>
        <div class="list">${list}</div>
      </div>`;
  }

  function showIssuedConfig(result) {
    const item = result.config;
    state.issuedConfig = item.uri;
    modalRoot.innerHTML = `
      <div class="modal-backdrop" data-action="close-modal">
        <div class="modal" role="dialog" aria-modal="true" aria-label="کانفیگ صادر شده">
          <h3>کانفیگ شما آماده است</h3>
          <p class="small muted" style="margin:0">${esc(item.label || item.kind || "کانفیگ")} · ${result.free ? "رایگان" : n(result.price) + " امتیاز"}</p>
          <code class="config-code" dir="ltr">${esc(item.uri)}</code>
          <p class="small muted" style="margin:0">این متن را در برنامه VPN (v2rayNG، Streisand، …) وارد کنید. کانفیگ مخصوص خودتان است؛ انتشارش باعث مسدود شدن حساب می‌شود.</p>
          <div class="row" style="width:100%; gap:8px">
            <button class="btn btn-ghost" style="flex:1" data-action="close-modal">بستن</button>
            <button class="btn btn-primary" style="flex:1" data-action="copy-issued">${icon("copy")} کپی کانفیگ</button>
          </div>
        </div>
      </div>`;
    document.body.style.overflow = "hidden";
  }

  /* --------------------------------------------------------- admin: configs */
  function adminConfigsHtml(data, requests) {
    const stats = data.stats || {};
    const rows = data.items || [];
    const items = rows.length
      ? rows
          .map((c) => {
            const statusChip =
              c.status === "available"
                ? `<span class="chip chip-confirmed">آماده</span>`
                : c.status === "assigned"
                  ? `<span class="chip chip-brand">واگذارشده</span>`
                  : `<span class="chip chip-pending">غیرفعال</span>`;
            const actions =
              c.status === "available"
                ? `<button class="btn btn-ghost btn-sm" data-action="config-status" data-id="${c.id}" data-op="disable">غیرفعال</button>
                   <button class="btn btn-ghost btn-sm" data-action="config-delete" data-id="${c.id}">حذف</button>`
                : c.status === "disabled"
                  ? `<button class="btn btn-ghost btn-sm" data-action="config-status" data-id="${c.id}" data-op="restore">فعال‌سازی</button>
                     <button class="btn btn-ghost btn-sm" data-action="config-delete" data-id="${c.id}">حذف</button>`
                  : "";
            const owner = c.assigned_to
              ? `<div class="item-sub">${esc(c.owner_name || "کاربر")} ${c.owner_username ? handle(c.owner_username) : ""} · ${faDate(c.assigned_at)}</div>`
              : `<div class="item-sub">${faDate(c.created_at)}</div>`;
            return `<div class="item">
              <div class="item-main">
                <div class="item-title">${esc(c.label || c.kind)} <span class="chip chip-plain">${esc(c.kind)}</span> ${statusChip}</div>
                <div class="item-sub" dir="ltr" style="font-family:var(--mono, monospace)">${esc(c.uri_masked)}</div>
                ${owner}
              </div>
              <div class="item-side">${actions}</div>
            </div>`;
          })
          .join("")
      : emptyState("استخر خالی است", "با فرم بالا اولین کانفیگ را اضافه کنید.", "📦");

    const filters = [
      { key: "", label: "همه" },
      { key: "available", label: "آماده" },
      { key: "assigned", label: "واگذارشده" },
      { key: "disabled", label: "غیرفعال" },
    ];
    const requestList = (requests || []).length
      ? requests
          .map(
            (r) => `<div class="item">
              <div class="item-main">
                <div class="item-title">${esc(r.first_name || "کاربر")} ${r.username ? handle(r.username) : ""}</div>
                <div class="item-sub">درخواست از ${faDate(r.created_at)}</div>
              </div>
              <div class="item-side">
                <button class="btn btn-accent btn-sm" data-action="request-fulfill" data-id="${r.id}">تحویل</button>
                <button class="btn btn-ghost btn-sm" data-action="request-cancel" data-id="${r.id}">لغو</button>
              </div>
            </div>`
          )
          .join("")
      : `<p class="small muted" style="margin:0">درخواست در انتظاری نیست.</p>`;

    return `
      <div class="stat-grid" style="margin-bottom:14px">
        ${statCard("آماده تحویل", "server", n(stats.available), "در استخر")}
        ${statCard("واگذارشده", "gift", n(stats.assigned), "تا امروز")}
        ${statCard("غیرفعال", "x", n(stats.disabled), "خارج از چرخه")}
        ${statCard("صف انتظار", "clock", n(stats.waiting), "منتظر شارژ")}
      </div>
      <div class="card card-pad" style="margin-bottom:14px">
        <div class="section-title" style="margin-top:0"><h2>افزودن کانفیگ</h2></div>
        <form id="config-import">
          <div class="field">
            <label for="config-uris">لینک‌ها — هر خط یک کانفیگ</label>
            <textarea class="input" id="config-uris" name="uris" rows="5" dir="ltr" placeholder="vless://uuid@server:443?...#name"></textarea>
            <small>لینک تکراری یا نامعتبر خودکار رد می‌شود.</small>
          </div>
          <div class="row" style="gap:10px">
            <div class="field" style="flex:1">
              <label for="config-label">برچسب (اختیاری)</label>
              <input class="input" id="config-label" name="label" placeholder="مثلاً سرور آلمان" />
            </div>
            <div class="field" style="width:130px">
              <label for="config-cost">هزینه</label>
              <input class="input" id="config-cost" name="points_cost" type="number" min="0" max="1000" value="${n(configCostDefault())}" />
            </div>
          </div>
          <button class="btn btn-primary btn-block" type="submit">${icon("plus")} افزودن به استخر</button>
        </form>
      </div>
      <div class="card card-pad" style="margin-bottom:14px">
        <div class="section-title" style="margin-top:0"><h2>درخواست‌های شارژ</h2><span class="chip chip-plain">${n(stats.waiting)}</span></div>
        <div class="list">${requestList}</div>
      </div>
      <div class="card card-pad">
        <div class="section-title" style="margin-top:0"><h2>استخر کانفیگ</h2><span class="chip chip-plain">${n(data.total)}</span></div>
        <div class="filters" style="margin-bottom:12px">
          ${filters.map((f) => `<button class="filter${state.configsStatus === f.key ? " active" : ""}" data-action="configs-filter" data-status="${f.key}">${f.label}</button>`).join("")}
        </div>
        <div class="list">${items}</div>
        ${pager(data.page, data.pages, "configs-page")}
      </div>`;
  }

  function configCostDefault() {
    return (state.me && state.me.reward && state.me.reward.cost) || 3;
  }

  function pager(page, pages, action) {
    if (!pages || pages <= 1) return "";
    const buttons = [];
    for (let i = 1; i <= pages; i += 1) {
      buttons.push(`<button class="filter${i === page ? " active" : ""}" data-action="${action}" data-page="${i}">${n(i)}</button>`);
    }
    return `<div class="filters" style="margin-top:12px">${buttons.join("")}</div>`;
  }

  /* --------------------------------------------------------------- routers */
  let renderToken = 0;

  async function loadView() {
    const token = ++renderToken;
    const view = document.getElementById("view");
    if (!view) return;
    view.innerHTML = viewSkeleton();
    try {
      let html = "";
      if (state.route === "dashboard") {
        const me = await api(mePath());
        state.me = me;
        html = dashboardHtml(me);
      } else if (state.route === "reward") {
        html = rewardHtml(await api("/api/reward"));
      } else if (state.route === "referrals") {
        const status = state.referralsFilter === "all" ? "" : `?status=${state.referralsFilter}`;
        html = referralsHtml(await api("/api/referrals" + status));
      } else if (state.route === "leaderboard") {
        html = leaderboardHtml(await api("/api/leaderboard?limit=30"));
      } else if (state.route === "admin") {
        let body;
        if (state.adminTab === "users") {
          const params = new URLSearchParams({ page: String(state.usersPage), page_size: "15" });
          if (state.usersQuery) params.set("q", state.usersQuery);
          body = adminUsersHtml(await api("/api/admin/users?" + params.toString()));
        } else if (state.adminTab === "configs") {
          const params = new URLSearchParams({
            page: String(state.configsPage),
            page_size: "15",
          });
          if (state.configsStatus) params.set("status", state.configsStatus);
          const [inventory, requests] = await Promise.all([
            api("/api/admin/configs?" + params.toString()),
            api("/api/admin/reward/requests?limit=50"),
          ]);
          body = adminConfigsHtml(inventory, requests.items);
        } else if (state.adminTab === "channels") {
          body = adminChannelsHtml(await api("/api/admin/channels"));
        } else if (state.adminTab === "settings") {
          body = adminSettingsHtml(await api("/api/admin/settings"));
        } else {
          body = adminOverviewHtml(await api("/api/admin/overview"));
        }
        html = `<div class="page-head"><h1>پنل مدیریت</h1><p>آمار کلی، کاربران و تنظیمات ربات</p></div>` + adminTabs() + body;
      }
      if (token !== renderToken) return;
      view.innerHTML = html;
      state.lastViewHtml = html;
      window.scrollTo({ top: 0, behavior: "instant" in window ? "instant" : "auto" });

      if (state.adminTab === "users" && state.route === "admin") {
        const input = document.getElementById("user-search");
        if (input) {
          let timer;
          input.addEventListener("input", (event) => {
            clearTimeout(timer);
            timer = setTimeout(() => {
              state.usersQuery = event.target.value.trim();
              state.usersPage = 1;
              loadView();
            }, 320);
          });
        }
      }
      if (state.adminTab === "settings" && state.route === "admin") {
        const form = document.getElementById("settings-form");
        form && form.addEventListener("submit", saveSettings);
      }
      if (state.adminTab === "configs" && state.route === "admin") {
        const form = document.getElementById("config-import");
        form && form.addEventListener("submit", importConfigs);
      }
    } catch (error) {
      if (token !== renderToken) return;
      if (error.needsSignIn) {
        return showLogin({ error: loginErrorMessage(error) });
      }
      view.innerHTML = emptyState("خطا در بارگذاری", "اتصال برقرار نشد. کمی بعد دوباره تلاش کنید.", "⚠️");
    }
  }

  async function importConfigs(event) {
    event.preventDefault();
    const form = event.target;
    const uris = form.uris.value.trim();
    if (!uris) return;
    const button = form.querySelector('button[type="submit"]');
    button.disabled = true;
    try {
      const result = await api("/api/admin/configs", {
        method: "POST",
        body: {
          uris,
          label: form.label.value.trim() || null,
          points_cost: Number(form.points_cost.value) || 0,
        },
      });
      haptic("medium");
      toast(`افزوده شد: ${n(result.added)} · تکراری: ${n(result.skipped)}`, "ok");
      form.reset();
      loadView();
    } catch (_) {
      /* toast already shown */
    } finally {
      button.disabled = false;
    }
  }

  async function claimConfig(button) {
    button.disabled = true;
    try {
      const result = await api("/api/reward/claim", { method: "POST" });
      haptic("heavy");
      showIssuedConfig(result);
      loadView();
    } catch (_) {
      if (state.reward) loadView();
    } finally {
      button.disabled = false;
    }
  }

  async function requestRestock() {
    try {
      await api("/api/reward/request", { method: "POST" });
      toast("درخواست شما ثبت شد؛ در اولویت تحویل هستید.", "ok");
      loadView();
    } catch (_) {
      /* toast already shown */
    }
  }

  async function configAction(id, op) {
    try {
      if (op === "delete") {
        await api(`/api/admin/configs/${id}`, { method: "DELETE" });
      } else {
        await api(`/api/admin/configs/${id}/${op}`, { method: "POST" });
      }
      toast("انجام شد ✓", "ok");
      loadView();
    } catch (_) {
      /* toast already shown */
    }
  }

  async function requestAction(id, op) {
    try {
      const result = await api(`/api/admin/reward/requests/${id}/${op}`, { method: "POST" });
      toast(op === "fulfill" && result.ok ? "کانفیگ تحویل داده شد ✓" : "درخواست بسته شد.", "ok");
      loadView();
    } catch (_) {
      /* toast already shown */
    }
  }

  async function saveSettings(event) {
    event.preventDefault();
    const form = event.target;
    const payload = {
      channel_id: form.channel_id.value.trim(),
      channel_invite_link: form.channel_invite_link.value.trim(),
      reward_threshold: Number(form.reward_threshold.value) || 1,
    };
    const button = form.querySelector('button[type="submit"]');
    button.disabled = true;
    try {
      await api("/api/admin/settings", { method: "PUT", body: payload });
      haptic("medium");
      toast("تنظیمات ذخیره شد ✓", "ok");
      state.me = await api("/api/me");
    } catch (_) {
      /* toast already shown */
    } finally {
      button.disabled = false;
    }
  }

  /* ------------------------------------------------------------------ nav */
  function go(route) {
    state.route = route;
    if (location.hash !== "#/" + route) {
      location.hash = "#/" + route;
    } else {
      refreshNav();
      loadView();
    }
  }

  function refreshNav() {
    document.querySelectorAll("[data-route]").forEach((link) => {
      link.classList.toggle("active", link.dataset.route === state.route);
    });
  }

  /* --------------------------------------------------------------- actions */
  function shareInvite() {
    const me = state.me;
    if (!me || !me.invite_link) return toast("لینک دعوت هنوز آماده نیست", "err");
    const text = "🎁 با لینک من به چنل ما بپیوند:";
    const shareUrl = "https://t.me/share/url?url=" + encodeURIComponent(me.invite_link) + "&text=" + encodeURIComponent(text);
    if (TG && TG.openTelegramLink) return TG.openTelegramLink(shareUrl);
    if (navigator.share) {
      navigator.share({ title: "دعوت به چنل", text, url: me.invite_link }).catch(() => {});
      return;
    }
    window.open(shareUrl, "_blank", "noopener");
  }

  function showQr() {
    const me = state.me;
    if (!me) return;
    const color = state.theme === "dark" ? "#111827" : "#111827";
    modalRoot.innerHTML = `
      <div class="modal-backdrop" data-action="close-modal">
        <div class="modal" role="dialog" aria-modal="true" aria-label="کد QR لینک دعوت">
          <h3>اسکن کن و وارد شو</h3>
          <div class="qr-frame"><img src="/api/qr.svg?code=${encodeURIComponent(me.profile.ref_code)}&color=${encodeURIComponent(color)}" alt="QR لینک دعوت" /></div>
          <p class="small muted" style="margin:0; text-align:center; direction:ltr">${esc(me.invite_link)}</p>
          <div class="row" style="width:100%; gap:8px">
            <button class="btn btn-ghost" style="flex:1" data-action="close-modal">بستن</button>
            <button class="btn btn-primary" style="flex:1" data-action="copy">${icon("copy")} کپی لینک</button>
          </div>
        </div>
      </div>`;
    document.body.style.overflow = "hidden";
  }

  function closeModal() {
    modalRoot.innerHTML = "";
    state.issuedConfig = "";
    document.body.style.overflow = "";
  }

  async function confirmReferral(id, button) {
    button.disabled = true;
    try {
      await api(`/api/admin/pending/${id}/confirm`, { method: "POST" });
      haptic("heavy");
      toast("دعوت تایید شد ✓", "ok");
      loadView();
    } catch (_) {
      button.disabled = false;
    }
  }

  async function confirmMembership(button) {
    const original = button.textContent;
    button.disabled = true;
    button.textContent = "در حال بررسی…";
    try {
      const result = await api("/api/membership/confirm", { method: "POST", body: {} });
      if (result.ok) {
        haptic("success");
        toast("عضویت تایید شد ✓", "ok");
        state.me = await api(mePath());
        bootShell(state.me);
        return;
      }
      haptic("error");
      button.textContent = "❌ عضو همه چنلها نشدهاید";
      setTimeout(() => {
        button.textContent = original;
        button.disabled = false;
      }, 3000);
    } catch (_) {
      button.textContent = original;
      button.disabled = false;
    }
  }

  /* ------------------------------------------------------------ realtime */
  let realtimeSource = null;
  let realtimeRetry = null;

  async function connectRealtime() {
    if (!initDataNow()) return;
    if (realtimeSource) realtimeSource.close();
    try {
      const tokenData = await api("/api/realtime/token");
      const source = new EventSource(
        "/api/events?token=" + encodeURIComponent(tokenData.token)
      );
      realtimeSource = source;
      let refreshTimer = null;
      const refreshSoon = () => {
        clearTimeout(refreshTimer);
        refreshTimer = setTimeout(() => {
          if (state.me) loadView();
        }, 400);
      };
      source.onmessage = refreshSoon;
      [
        "membership_verified", "referral_confirmed", "config_claimed",
        "settings_updated", "channels_updated", "bot_promoted", "bot_added",
        "group_new_member",
      ].forEach((name) => source.addEventListener(name, () => {
        toast("وضعیت بهروزرسانی شد", "ok");
        refreshSoon();
      }));
      source.onerror = () => {
        source.close();
        if (realtimeSource === source) realtimeSource = null;
        clearTimeout(realtimeRetry);
        realtimeRetry = setTimeout(connectRealtime, 2000);
      };
    } catch (_) {
      clearTimeout(realtimeRetry);
      realtimeRetry = setTimeout(connectRealtime, 5000);
    }
  }

  /* ---------------------------------------------------------------- login */
  function loginErrorMessage(error) {
    if (!error) return "ورود امکانپذیر نشد. دوباره تلاش کنید.";
    if (error.needsSignIn) {
      return "ورود تلگرام تأیید نشد. ربات را دوباره باز کنید یا کمی بعد تلاش کنید.";
    }
    return error.message && error.message !== "خطا در ارتباط با سرور"
      ? error.message
      : "ارتباط با سرور برقرار نشد. دوباره تلاش کنید.";
  }

  // initData may not be on window.Telegram.WebApp for the first few frames.
  function waitForInitData(attempts) {
    if (initDataNow()) return Promise.resolve(true);
    const total = attempts || 6;
    let done = 0;
    return new Promise((resolve) => {
      const tick = () => {
        if (initDataNow() || ++done >= total) return resolve(Boolean(initDataNow()));
        setTimeout(tick, 120);
      };
      setTimeout(tick, 120);
    });
  }

  function showLogin(options) {
    const opts = options || {};
    const bot = state.config.bot_username;
    const inTelegram = Boolean(initDataNow());

    let actions;
    if (opts.busy || (!opts.error && inTelegram)) {
      actions = `
        <div class="login-pending">
          <div class="boot-spinner"></div>
          <p class="small muted" style="margin:0">در حال ورود با حساب تلگرام...</p>
        </div>`;
    } else if (opts.error) {
      actions = `
        <p class="login-error">${esc(opts.error)}</p>
        <button class="btn btn-primary btn-block" data-action="login-retry">تلاش مجدد</button>
        ${
          bot
            ? `<a class="btn btn-ghost btn-block" href="https://t.me/${esc(bot)}?startapp=web">${icon("send")} باز کردن دوباره از تلگرام</a>`
            : ""
        }
        <p class="login-hint">ربات را ببندید و دوباره از داخل تلگرام باز کنید.</p>`;
    } else if (bot) {
      actions = `
        <a class="btn btn-primary btn-block" href="https://t.me/${esc(bot)}?startapp=web">${icon("send")} ورود با تلگرام</a>
        <p class="login-hint">ورود فقط از داخل تلگرام ممکن است؛ روی دکمه بزنید تا مینی\u200cاپ باز شود.</p>`;
    } else {
      actions = `<p class="small muted" style="margin:0">ورود فقط از داخل تلگرام ممکن است. ربات را در تلگرام باز کنید.</p>`;
    }

    appEl.innerHTML = `
      <div class="login">
        <div class="login-card">
          <div class="login-hero">
            <div class="logo">🎁</div>
            <h1>داشبورد دعوت</h1>
            <p>لینک اختصاصی، آمار دعوت\u200cها و دریافت کانفیگ VPN — همه در یک صفحه.</p>
          </div>
          <div class="card card-pad login-actions">${actions}</div>
        </div>
      </div>`;
  }

  /* --------------------------------------------------------------- startup */
  function bootShell(me) {
    renderShell(me);
    state.route = routeFromHash();
    refreshNav();
    loadView();
  }

  function routeFromHash() {
    const route = (location.hash || "").replace(/^#\/?/, "");
    const allowed = ["dashboard", "reward", "referrals", "leaderboard", "admin"];
    if (!allowed.includes(route)) return "dashboard";
    if (route === "admin" && state.me && !state.me.is_admin) return "dashboard";
    return route;
  }

  function bindGlobalEvents() {
    document.addEventListener("click", (event) => {
      const target = event.target.closest("[data-action]");
      if (!target) return;
      const action = target.dataset.action;
      if (action === "login-retry") {
        event.preventDefault();
        attemptLogin();
      } else if (action === "membership-confirm") {
        event.preventDefault();
        confirmMembership(target);
      } else if (action === "copy") {
        event.preventDefault();
        const me = state.me;
        if (me) copyText(me.invite_link);
      } else if (action === "share") {
        event.preventDefault();
        shareInvite();
      } else if (action === "qr") {
        event.preventDefault();
        showQr();
      } else if (action === "close-modal") {
        if (event.target === target) closeModal();
      } else if (action === "theme") {
        event.preventDefault();
        toggleTheme();
      } else if (action === "filter") {
        state.referralsFilter = target.dataset.filter;
        loadView();
      } else if (action === "admin-tab") {
        event.preventDefault();
        state.adminTab = target.dataset.tab;
        state.channelsDraft = null;
        if (state.route !== "admin") go("admin");
        else loadView();
      } else if (action === "confirm") {
        event.preventDefault();
        confirmReferral(target.dataset.id, target);
      } else if (action === "page") {
        state.usersPage = Math.max(1, Number(target.dataset.page) || 1);
        loadView();
      } else if (action === "claim") {
        event.preventDefault();
        claimConfig(target);
      } else if (action === "restock") {
        event.preventDefault();
        requestRestock();
      } else if (action === "copy-config") {
        event.preventDefault();
        const item = ((state.reward && state.reward.configs) || []).find(
          (c) => String(c.id) === String(target.dataset.id)
        );
        if (item) copyText(item.uri);
      } else if (action === "copy-issued") {
        event.preventDefault();
        if (state.issuedConfig) copyText(state.issuedConfig);
      } else if (action === "configs-filter") {
        event.preventDefault();
        state.configsStatus = target.dataset.status || "";
        state.configsPage = 1;
        loadView();
      } else if (action === "configs-page") {
        event.preventDefault();
        state.configsPage = Math.max(1, Number(target.dataset.page) || 1);
        loadView();
      } else if (action === "channel-add") {
        event.preventDefault();
        const data = awaitSafeChannels();
        data.push({ chat_id: "", name: "", invite_link: "" });
        state.channelsDraft = data;
        loadView();
      } else if (action === "channel-remove") {
        event.preventDefault();
        const data = collectChannels();
        data.splice(Number(target.dataset.index), 1);
        state.channelsDraft = data;
        loadView();
      } else if (action === "channel-save") {
        event.preventDefault();
        saveChannels(target);
      } else if (action === "config-status") {
        event.preventDefault();
        configAction(target.dataset.id, target.dataset.op);
      } else if (action === "config-delete") {
        event.preventDefault();
        configAction(target.dataset.id, "delete");
      } else if (action === "request-fulfill") {
        event.preventDefault();
        requestAction(target.dataset.id, "fulfill");
      } else if (action === "request-cancel") {
        event.preventDefault();
        requestAction(target.dataset.id, "cancel");
      }
    });

    document.addEventListener("keydown", (event) => {
      if (event.key === "Escape") closeModal();
    });

    window.addEventListener("hashchange", () => {
      const route = routeFromHash();
      if (route !== state.route) {
        state.route = route;
        state.adminTab = "overview";
        refreshNav();
        loadView();
      }
    });
  }

  let preflightProblem = null;

  async function attemptLogin() {
    const webApp = telegramWebApp();
    if (webApp) {
      try { webApp.ready(); webApp.expand(); } catch (_) {}
    }
    await waitForInitData(6);
    if (!initDataNow()) return showLogin();

    showLogin({ busy: true });
    try {
      const me = await Promise.race([
        fetchMeWithRetry(),
        new Promise((_, reject) =>
          setTimeout(() => reject(new Error("زمان انتظار به پایان رسید؛ دوباره تلاش کنید.")), 15000)
        ),
      ]);
      state.me = me;
      bootShell(me);
      connectRealtime();
    } catch (error) {
      const hint = preflightProblem
        ? " سرور وب پاسخ نداد؛ آدرس وباپ و TRUSTED_HOSTS را بررسی کنید."
        : "";
      showLogin({ error: loginErrorMessage(error) + hint });
    }
  }

  async function fetchMeWithRetry() {
    let lastError;
    for (let attempt = 0; attempt < 2; attempt += 1) {
      try {
        return await api(mePath());
      } catch (error) {
        lastError = error;
        if (!error.needsSignIn || attempt === 1) break;
        // The first frame can carry empty initData in some Telegram clients.
        await waitForInitData(4);
      }
    }
    throw lastError;
  }

  async function start() {
    initTheme();
    bindGlobalEvents();
    try {
      state.config = await api("/api/config");
    } catch (error) {
      // Config is optional, but a failing /api/config usually means the
      // web host is rejected (TRUSTED_HOSTS) — keep it for the login hint.
      preflightProblem = error;
    }
    await attemptLogin();
  }

  // A crash during boot used to leave the dark splash (or, without CSS, a blank
  // white page). Show what happened instead, with a way to recover.
  function showCrash() {
    if (state.me) return;
    const boot = document.getElementById("boot");
    if (!boot) return;
    boot.innerHTML = `
      <div class="boot-logo">🎁</div>
      <p class="boot-hint">داشبورد بارگذاری نشد. ربات را دوباره از تلگرام باز کنید یا صفحه را نوسازی کنید.</p>
      <a class="btn btn-primary" href="/">نوسازی صفحه</a>
    `;
  }

  window.addEventListener("error", showCrash);
  window.addEventListener("unhandledrejection", showCrash);

  start().catch(() => {
    showCrash();
  });
})();
