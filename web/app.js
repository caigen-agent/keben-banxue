/* 课本伴学 · 前端（无构建） */
(() => {
  "use strict";

  const $ = (s) => document.querySelector(s);
  const view = $("#view");
  const sheet = $("#sheet");
  const sheetBody = $("#sheetBody");
  const sheetBackdrop = $("#sheetBackdrop");

  const S = {
    boot: null, user: null, authMode: "login",
    meta: null, stats: null, profile: null, llm: null,
    currentBook: null,
    stage: "", subject: "", publisher: "",
    catalogItems: [], catalogKey: "",
    book: null, chapter: null, page: 1,
    quiz: null, answers: {}, qi: 0, result: null,
    setup: { count: 5, types: ["choice", "fill", "judge"], difficulty: 2 },
    chat: { id: null, msgs: [], book: null, chapter: null, busy: false },
    pick: { stage: "", subject: "", grade: "", publisher: "", gradeTouched: false, items: [], key: "" },
    settings: null,
    explainKey: "",
  };

  /* ---------- 工具 ---------- */
  const SUBJ_COLORS = {
    数学: "#1f6f5c", 语文: "#a8452f", 英语: "#2d5a8e", 物理: "#50607a",
    化学: "#3e7a6a", 生物学: "#4f7b3e", 历史: "#8a5a2b", 地理: "#2f6f7a",
    道德与法治: "#7a4a6a", 科学: "#4e6f8a", 信息技术: "#3f5f8a",
    体育与健康: "#6a6a3a", 音乐: "#7a4a5a", 美术: "#7a5a3a",
    思想政治: "#7a3a3a", 通用技术: "#5a5a5a", 俄语: "#4a5a7a", 日语: "#7a4a4a",
    人文地理: "#2f6f7a", 地理图册: "#2f6f7a", 艺术: "#6a4a6a",
    概率论: "#4a5a7a", 高等数学: "#3a5a6a", 线性代数: "#5a4a7a", 离散数学: "#4a6a5a",
  };

  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  }[c]));

  const md = (s) => {
    let h = esc(s || "");
    h = h.replace(/```([\s\S]*?)```/g, (_, c) => `<code>${c.trim()}</code>`);
    h = h.replace(/`([^`]+)`/g, "<code>$1</code>");
    h = h.replace(/\*\*([^*]+)\*\*/g, "<b>$1</b>");
    const lines = h.split("\n");
    let out = [], list = false;
    for (const line of lines) {
      if (/^\s*[-•*]\s+/.test(line)) {
        if (!list) { out.push("<ul>"); list = true; }
        out.push(`<li>${line.replace(/^\s*[-•*]\s+/, "")}</li>`);
      } else {
        if (list) { out.push("</ul>"); list = false; }
        if (line.trim()) out.push(`<p>${line}</p>`);
      }
    }
    if (list) out.push("</ul>");
    return out.join("") || "<p></p>";
  };

  async function api(path, opts = {}) {
    const res = await fetch(path, {
      headers: { "Content-Type": "application/json" },
      ...opts,
    });
    let data = {};
    try { data = await res.json(); } catch { data = { error: "服务器返回异常" }; }
    if (!res.ok) {
      const err = new Error(data.error || `请求失败（${res.status}）`);
      err.status = res.status;
      err.data = data;
      if (data.needs_login) {
        S.user = null;
        renderAuth();
      }
      throw err;
    }
    return data;
  }

  let toastTimer;
  function toast(msg) {
    const el = $("#toast");
    el.textContent = msg;
    el.classList.add("show");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => el.classList.remove("show"), 2600);
  }

  function showLoading(title, text = "") {
    $("#loadingTitle").textContent = title;
    $("#loadingText").textContent = text;
    $("#loadingMask").classList.add("show");
  }
  function setLoadingText(text) { $("#loadingText").textContent = text; }
  function hideLoading() { $("#loadingMask").classList.remove("show"); }

  const fmtSize = (n) => !n ? "" : n > 1048576 ? `${(n / 1048576).toFixed(n > 10485760 ? 0 : 1)} MB` : `${Math.max(1, Math.round(n / 1024))} KB`;
  const subjColor = (s) => SUBJ_COLORS[s] || "#1f6f5c";
  const bookMetaLine = (b) => [b.stage, b.grade, b.volume, b.publisher].filter(Boolean).join(" · ");

  const ls = {
    get(k, d) { try { return JSON.parse(localStorage.getItem(k)) ?? d; } catch { return d; } },
    set(k, v) { try { localStorage.setItem(k, JSON.stringify(v)); } catch { /* ignore */ } },
  };

  const aiReady = () => !!(S.boot?.ready);

  function rememberBook(book) {
    if (!book?.id) return;
    const changed = S.currentBook?.id !== book.id;
    S.currentBook = book;
    if (!changed) return;
    api("/api/profile", { method: "POST", body: JSON.stringify({ current_book: book.id }) })
      .then((p) => { S.profile = p; })
      .catch(() => {});
  }

  function groupResults(detail) {
    const right = detail.filter((d) => d.correct).length;
    return { right, total: detail.length };
  }

  /* ---------- 启动 ---------- */
  async function boot() {
    try {
      const data = await api("/api/bootstrap");
      S.boot = data; S.meta = data.meta; S.stats = data.stats;
      S.profile = data.profile; S.llm = data.llm; S.currentBook = data.current_book;
      S.user = data.user;
      document.body.classList.remove("auth");
      if (S.currentBook) {
        S.stage = S.currentBook.stage || S.stage;
        S.subject = S.currentBook.subject || S.subject;
      }
    } catch (e) {
      if (e.data?.needs_login) {
        S.user = null;
        try { S.boot = { ...(S.boot || {}), ...(await api("/api/auth/status")) }; } catch { /* 忽略 */ }
        renderAuth();
        return;
      }
      document.body.classList.remove("auth");
      view.innerHTML = `<div class="empty"><div class="em">!</div><p>后端没有启动。请先运行 <b>./run.sh</b>，再刷新页面。</p><p class="tiny">${esc(e.message)}</p></div>`;
      return;
    }
    if (!S.stage) S.stage = S.meta.stages[0]?.name || "小学";
    if (!S.subject) S.subject = S.meta.stages.find((x) => x.name === S.stage)?.subjects[0]?.name || "数学";
    route();
  }

  window.addEventListener("hashchange", route);
  window.addEventListener("DOMContentLoaded", boot);

  async function route() {
    if (!S.user) return renderAuth();
    const hash = location.hash || "#/home";
    const parts = hash.replace(/^#\/?/, "").split("/").filter(Boolean);
    const page = parts[0] || "home";
    document.body.classList.toggle("immersive", page === "learn");
    document.querySelectorAll(".tabbar a").forEach((a) => {
      const t = a.dataset.tab;
      a.classList.toggle("active", t === page || (page === "book" && t === "catalog") || (page === "learn" && t === "catalog") || (page === "result" && t === "practice") || (page === "wrong" && t === "me") || (page === "users" && t === "me"));
    });
    view.innerHTML = `<div class="empty"><div class="spinner"></div></div>`;
    try {
      if (page === "home") return renderHome();
      if (page === "catalog") return renderCatalog();
      if (page === "book") return renderBook(parts[1]);
      if (page === "learn") return renderReader(parts[1], parts[2]);
      if (page === "practice") {
        if (parts[3] === "quiz") {
          const saved = lsSession("kb_quiz");
          if (saved?.quiz) {
            S.quiz = saved.quiz;
            S.answers = saved.answers || {};
            S.qi = saved.qi || 0;
            if (saved.quiz.book) S.book = saved.quiz.book;
            if (saved.quiz.chapter) S.chapter = saved.quiz.chapter;
            return renderQuiz();
          }
          location.hash = `#/practice/${parts[1] || ""}/${parts[2] || ""}`;
          return;
        }
        return renderPractice(parts[1], parts[2]);
      }
      if (page === "result") return renderResult();
      if (page === "me") return renderMe();
      if (page === "users") return renderUsers();
      if (page === "wrong") return renderWrong();
      if (page === "settings") return renderSettings();
      location.hash = "#/home";
    } catch (e) {
      if (e.data?.needs_login) return;
      view.innerHTML = `<div class="empty"><div class="em">…</div><p>${esc(e.message)}</p><button class="btn" onclick="location.hash='#/home'">回首页</button></div>`;
    }
  }

  /* ---------- 登录 / 注册 ---------- */
  function renderAuth(mode) {
    S.authMode = mode || S.authMode || "login";
    const m = S.authMode;
    const register = m === "register";
    const invite = !!S.boot?.invite_required;
    document.body.classList.add("auth");
    view.innerHTML = `
      <section class="auth-wrap">
        <div class="auth-hero">
          <div class="brand-mark xl">课</div>
          <h1>课本伴学</h1>
          <p>登录后，练习、错题和学习进度只属于你的账号。</p>
        </div>
        <div class="card auth-card">
          <div class="auth-tabs">
            <button data-auth="login" class="${register ? "" : "active"}">登录</button>
            <button data-auth="register" class="${register ? "active" : ""}">注册</button>
          </div>
          <div class="field"><label>用户名</label><input id="auUser" autocomplete="username" maxlength="20" placeholder="${register ? "2–20 位，中文、字母、数字" : "你的用户名"}"></div>
          ${register ? `<div class="field"><label>昵称（可留空）</label><input id="auNick" maxlength="12" placeholder="例如：小明"></div>` : ""}
          <div class="field"><label>密码</label><input id="auPass" type="password" autocomplete="${register ? "new-password" : "current-password"}" maxlength="64" placeholder="${register ? "至少 6 位" : "输入密码"}"></div>
          ${register ? `<div class="field"><label>确认密码</label><input id="auPass2" type="password" autocomplete="new-password" maxlength="64"></div>` : ""}
          ${register && invite ? `<div class="field"><label>邀请码</label><input id="auInvite" maxlength="40" placeholder="向管理员索取"></div>` : ""}
          <button class="btn primary block lg" id="auGo" style="margin-top:18px">${register ? "注册并开始" : "登录"}</button>
          <p class="tiny muted center" style="margin:14px 0 0">${register && !S.boot?.registered ? "第一个注册的账号是管理员，负责填写 AI 设置。" : ""}</p>
        </div>
        <p class="tiny muted center" style="margin-top:20px">教材索引来自开源项目 TapXWorld/ChinaTextbook · 仅供个人学习</p>
      </section>`;
    view.querySelectorAll("[data-auth]").forEach((b) => b.onclick = () => renderAuth(b.dataset.auth));
    const submit = async () => {
      const btn = $("#auGo");
      const username = $("#auUser").value.trim();
      const password = $("#auPass").value;
      if (!username || !password) return toast("请填写用户名和密码");
      if (register && password !== $("#auPass2").value) return toast("两次输入的密码不一致");
      const body = { username, password };
      if (register) {
        body.nickname = $("#auNick").value.trim();
        if (invite) body.invite_code = $("#auInvite").value.trim();
      }
      btn.disabled = true;
      btn.textContent = register ? "注册中…" : "登录中…";
      try {
        const d = await api(register ? "/api/auth/register" : "/api/auth/login", {
          method: "POST", body: JSON.stringify(body),
        });
        S.user = d.user;
        toast(register ? "注册成功" : "欢迎回来");
        await boot();
      } catch (e) {
        toast(e.message);
        btn.disabled = false;
        btn.textContent = register ? "注册并开始" : "登录";
      }
    };
    $("#auGo").onclick = submit;
    view.querySelectorAll("input").forEach((el) => el.addEventListener("keydown", (ev) => {
      if (ev.key === "Enter") submit();
    }));
    setTimeout(() => $("#auUser")?.focus(), 50);
  }

  async function logout() {
    try { await api("/api/auth/logout", { method: "POST" }); } catch { /* 忽略 */ }
    S.user = null; S.boot = null; S.profile = null; S.stats = null;
    S.currentBook = null; S.meta = null; S.chat = { id: null, msgs: [], book: null, chapter: null, busy: false };
    try { sessionStorage.clear(); } catch { /* 忽略 */ }
    S.authMode = "login";
    renderAuth();
  }

  /* ---------- 首页 ---------- */
  function timeHM(s) {
    const d = new Date(s);
    if (Number.isNaN(d.getTime())) return "";
    const p = (n) => String(n).padStart(2, "0");
    return `${p(d.getHours())}:${p(d.getMinutes())}`;
  }

  function stageFromGrade(grade) {
    const g = String(grade || "");
    const stages = S.meta?.stages?.map((s) => s.name) || [];
    const pick = (prefix) => stages.find((n) => n.startsWith(prefix)) || "";
    if (!g) return "";
    if (g.includes("高")) return pick("高中");
    if (g.includes("大学")) return pick("大学");
    if (/[七八九]|初/.test(g)) return pick("初中");
    if (/[一二三四五六]|小/.test(g)) return pick("小学");
    return "";
  }

  const PICK_SUBJECT_ORDER = ["语文", "数学", "英语"];

  function orderedSubjects(stageObj) {
    return [...stageObj.subjects].sort((a, b) => {
      const ia = PICK_SUBJECT_ORDER.indexOf(a.name);
      const ib = PICK_SUBJECT_ORDER.indexOf(b.name);
      if (ia !== ib) return (ia < 0 ? 99 : ia) - (ib < 0 ? 99 : ib);
      return b.count - a.count;
    });
  }

  function pickDefaults() {
    const stages = S.meta?.stages || [];
    if (!stages.length) return null;
    if (!stages.some((s) => s.name === S.pick.stage)) {
      S.pick.stage = stageFromGrade(S.profile?.grade) || S.stage || stages[0].name;
      S.pick.subject = ""; S.pick.grade = ""; S.pick.publisher = ""; S.pick.key = "";
    }
    const stageObj = stages.find((s) => s.name === S.pick.stage) || stages[0];
    const names = stageObj.subjects.map((s) => s.name);
    if (!names.includes(S.pick.subject)) {
      S.pick.subject = names.includes("数学") ? "数学" : names.includes("语文") ? "语文" : (names[0] || "");
      S.pick.grade = ""; S.pick.publisher = ""; S.pick.key = "";
    }
    return stageObj;
  }

  function pickerChipsHTML(stageObj) {
    return `
      <div class="stage-scroll" style="margin-top:12px">
        ${(S.meta?.stages || []).map((s) => `<button class="chip ${s.name === S.pick.stage ? "active" : ""}" data-pick-stage="${esc(s.name)}">${esc(s.name)}</button>`).join("")}
      </div>
      <div class="wrap">
        ${orderedSubjects(stageObj).map((s) => `<button class="chip soft ${s.name === S.pick.subject ? "active" : ""}" data-pick-subject="${esc(s.name)}">${esc(s.name)}</button>`).join("")}
      </div>`;
  }

  function bindPickChips() {
    const card = $("#pickerCard");
    if (!card) return;
    card.querySelectorAll("[data-pick-stage]").forEach((b) => b.onclick = () => {
      S.pick.stage = b.dataset.pickStage;
      S.pick.subject = ""; S.pick.grade = ""; S.pick.publisher = "";
      S.pick.gradeTouched = false; S.pick.key = "";
      renderPicker();
    });
    card.querySelectorAll("[data-pick-subject]").forEach((b) => b.onclick = () => {
      S.pick.subject = b.dataset.pickSubject;
      S.pick.grade = ""; S.pick.publisher = "";
      S.pick.gradeTouched = false; S.pick.key = "";
      renderPicker();
    });
  }

  async function renderPicker() {
    const card = $("#pickerCard");
    if (!card) return;
    const stageObj = pickDefaults();
    if (!stageObj) return;
    const key = `${S.pick.stage}|${S.pick.subject}`;
    card.innerHTML = `
      <div class="tag">第 一 步</div>
      <h3>按你的情况选一本教材</h3>
      <p class="small muted" style="margin:0">先选学段和学科，再按年级、版本挑。选好后，这本书会留在首页。</p>
      ${pickerChipsHTML(stageObj)}
      <p class="tiny muted" id="pickStatus" style="margin:12px 0 0">正在翻教材目录…</p>`;
    bindPickChips();
    if (S.pick.key !== key) {
      try {
        const data = await api(`/api/catalog?stage=${encodeURIComponent(S.pick.stage)}&subject=${encodeURIComponent(S.pick.subject)}&type=textbook&limit=500`);
        if (`${S.pick.stage}|${S.pick.subject}` !== key) return;
        S.pick.items = data.items || [];
        S.pick.key = key;
      } catch (e) {
        if (document.body.contains(card) && $("#pickStatus")) $("#pickStatus").textContent = e.message;
        return;
      }
    }
    if (!document.body.contains(card)) return;
    paintPicker(stageObj);
  }

  function paintPicker(stageObj) {
    const card = $("#pickerCard");
    if (!card) return;
    const items = S.pick.items || [];
    const grades = [...new Set(items.map((b) => b.grade).filter(Boolean))];
    const publishers = [...new Set(items.map((b) => b.publisher).filter(Boolean))].sort((a, b) => a.localeCompare(b, "zh"));
    if (!S.pick.gradeTouched && !S.pick.grade && S.profile?.grade && grades.includes(S.profile.grade)) {
      S.pick.grade = S.profile.grade;
    }
    if (S.pick.grade && !grades.includes(S.pick.grade)) S.pick.grade = "";
    if (S.pick.publisher && !publishers.includes(S.pick.publisher)) S.pick.publisher = "";
    const matched = items.filter((b) =>
      (!S.pick.grade || b.grade === S.pick.grade) &&
      (!S.pick.publisher || b.publisher === S.pick.publisher));
    const shown = matched.slice(0, 8);
    card.innerHTML = `
      <div class="tag">第 一 步</div>
      <h3>按你的情况选一本教材</h3>
      <p class="small muted" style="margin:0">先选学段和学科，再按年级、版本挑。选好后，这本书会留在首页。</p>
      ${pickerChipsHTML(stageObj)}
      <div class="filter-bar" style="margin:10px 0 8px">
        <select id="pickGrade">
          <option value="">全部年级</option>
          ${grades.map((g) => `<option value="${esc(g)}" ${g === S.pick.grade ? "selected" : ""}>${esc(g)}</option>`).join("")}
        </select>
        <select id="pickPublisher">
          <option value="">全部版本</option>
          ${publishers.map((p) => `<option value="${esc(p)}" ${p === S.pick.publisher ? "selected" : ""}>${esc(p)}</option>`).join("")}
        </select>
      </div>
      <div class="book-list">
        ${shown.map((b) => `
          <a class="book-item" href="#/book/${b.id}">
            <span class="book-thumb" style="--subj:${subjColor(b.subject)}">${esc((b.subject || "书")[0])}</span>
            <span class="info">
              <b>${esc(b.title)}</b>
              <span class="meta">${esc([b.grade, b.volume, b.publisher].filter(Boolean).join(" · "))}</span>
            </span>
            <span class="arrow">›</span>
          </a>`).join("") || `<div class="empty" style="padding:22px 0"><p>这个条件下没有教材，换个年级或版本。</p></div>`}
      </div>
      ${matched.length ? `<p class="tiny muted center" style="margin:10px 0 0">共 ${matched.length} 册${matched.length > shown.length ? `，先显示前 ${shown.length} 册` : ""} · <a href="#/catalog" id="pickAll" style="color:var(--brand)">去教材库看全部</a></p>` : ""}
    `;
    bindPickChips();
    $("#pickGrade").onchange = (e) => {
      S.pick.grade = e.target.value; S.pick.gradeTouched = true; paintPicker(stageObj);
    };
    $("#pickPublisher").onchange = (e) => {
      S.pick.publisher = e.target.value; paintPicker(stageObj);
    };
    const all = $("#pickAll");
    if (all) all.onclick = () => {
      S.stage = S.pick.stage; S.subject = S.pick.subject;
      S.publisher = S.pick.publisher || ""; S.catalogKey = "";
    };
  }

  async function renderHome() {
    try {
      const fresh = await api("/api/stats");
      if (fresh) S.stats = fresh;
    } catch { /* 用启动时的数据 */ }
    const h = new Date().getHours();
    const hello = h < 6 ? "夜深了" : h < 11 ? "早上好" : h < 14 ? "中午好" : h < 18 ? "下午好" : "晚上好";
    const profile = S.profile || { nickname: "同学", daily_goal: 10 };
    const stats = S.stats || { today_practice: 0, streak: 0, wrong_count: 0, accuracy: 0, weak_points: [] };
    const goal = Math.max(1, profile.daily_goal || 10);
    const pct = Math.min(1, (stats.today_practice || 0) / goal);
    const circ = 2 * Math.PI * 38;
    const cb = S.currentBook;
    const last = cb ? ls.get(`kb_last_${cb.id}`, null) : null;
    const chapter = cb?.chapters?.find((c) => c.id === last) || cb?.chapters?.[0];
    const learnLink = cb && chapter ? `#/learn/${cb.id}/${chapter.id}` : cb ? `#/book/${cb.id}` : "#/catalog";
    const records = (stats.today_records || []).slice(0, 5);

    const weak = (stats.weak_points || []).slice(0, 4);
    const maxWeak = Math.max(1, ...weak.map((w) => w.n));

    view.innerHTML = `
      <section class="hero">
        <p class="sub">${esc(profile.nickname || "同学")}，${hello}</p>
        <h1 class="hi">今天想学点<span class="doodle">什么？</span></h1>
        <p class="sub">从课本出发，读完一节，练几道题，把知识真正变成自己的。</p>
      </section>

      ${cb ? `
      <a class="card continue-card" href="${learnLink}">
        <div class="tag">继 续 学 习</div>
        <h3>${esc(cb.title)}</h3>
        <p>${chapter ? esc(chapter.title) : "还没有章节"} · ${esc(bookMetaLine(cb))}</p>
        <span class="go">${chapter ? "接着读这一节" : "打开教材"} →</span>
      </a>` : `
      <div class="card picker-card" id="pickerCard"></div>`}

      <div class="card goal-card">
        <div class="goal-top">
          <div class="ring">
            <svg viewBox="0 0 86 86">
              <circle class="rbg" cx="43" cy="43" r="38" fill="none" stroke-width="8"/>
              <circle class="rfg" cx="43" cy="43" r="38" fill="none" stroke-width="8" stroke-linecap="round"
                stroke-dasharray="${circ}" stroke-dashoffset="${circ * (1 - pct)}"/>
            </svg>
            <div class="ring-label">${stats.today_practice || 0}<span class="tiny muted">/${goal}</span></div>
          </div>
          <div class="grow">
            <h3>今日练习</h3>
            <p>${pct >= 1 ? "今天的目标完成了，可以再做几道挑战题。" : `再做 ${Math.max(0, goal - (stats.today_practice || 0))} 道题就达标。`}</p>
            <div class="row" style="margin-top:10px">
              <a class="btn primary" style="padding:8px 14px;font-size:13px" href="${cb ? `#/practice/${cb.id}` : "#/catalog"}">去练习</a>
              <a class="btn ghost" style="padding:8px 14px;font-size:13px" href="#/wrong">看错题</a>
            </div>
          </div>
        </div>
        <div class="today-log">
          <div class="today-log-head">
            <b>今天的练习记录</b>
            <span class="tiny muted">${stats.today_sets ? `今天 ${stats.today_sets} 次` : ""}</span>
          </div>
          ${records.length ? records.map((r) => `
            <a class="today-item" href="#/practice/${r.book_id}/${r.chapter_id}">
              <span class="time">${timeHM(r.created_at)}</span>
              <span class="grow">
                <b>${esc(r.chapter_title || "练习")}</b>
                <small>${r.score} 对 / ${r.total} 题</small>
              </span>
              <span class="arrow">›</span>
            </a>`).join("") : `<p class="tiny muted" style="margin:8px 0 0">今天还没练。读完一节，做几道题，记录会出现在这里。</p>`}
        </div>
      </div>

      <div class="quick-grid">
        <a class="quick" href="#/catalog"><b>${S.meta?.stats?.textbook ?? 2000}</b>册教材</a>
        <a class="quick" href="#/wrong"><b>${stats.wrong_count || 0}</b>道错题</a>
        <a class="quick" href="#/me"><b>${stats.streak || 0}</b>天连续</a>
      </div>

      ${weak.length ? `
      <div class="section-title"><h2>需要回看的知识点</h2><a href="#/wrong">全部</a></div>
      <div class="card weak-list">
        ${weak.map((w) => `
          <div class="weak-item">
            <span>${esc(w.knowledge_point || "未标注")}</span>
            <div class="bar"><i style="width:${Math.max(18, Math.round(w.n / maxWeak * 100))}%"></i></div>
            <span class="tiny muted">${w.n} 题</span>
          </div>`).join("")}
        <p class="tiny muted" style="margin:12px 0 0">错题不是敌人，是课本在告诉你哪里还没读透。</p>
      </div>` : `
      <div class="section-title"><h2>今日小建议</h2></div>
      <div class="card">
        <p style="margin:0;font-size:13.5px">先花 10 分钟读一节教材，再让 AI 出 5 道题。读、练、改，一轮就能感觉到差别。</p>
      </div>`}

      <p class="tiny muted center" style="margin-top:26px">教材索引来自开源项目 TapXWorld/ChinaTextbook · 仅供个人学习</p>
    `;
    if (!cb) renderPicker();
  }

  /* ---------- 教材库 ---------- */
  async function renderCatalog(keepScroll = false) {
    const meta = S.meta;
    const stageObj = meta.stages.find((s) => s.name === S.stage) || meta.stages[0];
    if (!stageObj) return;
    const subjects = stageObj.subjects;
    if (!subjects.some((s) => s.name === S.subject)) S.subject = subjects[0]?.name || "";
    const publishers = subjects.find((s) => s.name === S.subject)?.publishers || [];
    if (!publishers.includes(S.publisher)) S.publisher = publishers[0] || "";

    const key = `${S.stage}|${S.subject}|${S.publisher}`;
    if (S.catalogKey !== key) {
      const data = await api(`/api/catalog?stage=${encodeURIComponent(S.stage)}&subject=${encodeURIComponent(S.subject)}&publisher=${encodeURIComponent(S.publisher)}&type=textbook&limit=200`);
      S.catalogItems = data.items;
      S.catalogKey = key;
    }

    view.innerHTML = `
      <div class="page-head">
        <h1>教材库</h1>
        <p>${meta.stats?.textbook ?? 0} 册 · 共 ${meta.stats?.size_gb ?? 0} GB，按需下载，不占本地空间</p>
      </div>
      <div class="stage-scroll">
        ${meta.stages.map((s) => `<button class="chip ${s.name === S.stage ? "active" : ""}" data-stage="${esc(s.name)}">${esc(s.name)}</button>`).join("")}
      </div>
      <div class="subject-grid">
        ${subjects.map((s) => `<button class="subject ${s.name === S.subject ? "active" : ""}" data-subject="${esc(s.name)}"><b>${esc(s.name)}</b>${s.count}</button>`).join("")}
      </div>
      <div class="filter-bar">
        <select id="publisherSel">
          ${publishers.map((p) => `<option value="${esc(p)}" ${p === S.publisher ? "selected" : ""}>${esc(p)}</option>`).join("")}
        </select>
        <span class="pill">${S.catalogItems.length} 册</span>
      </div>
      <div class="book-list">
        ${S.catalogItems.map((b) => `
          <a class="book-item" href="#/book/${b.id}">
            <span class="book-thumb" style="--subj:${subjColor(b.subject)}">${esc((b.subject || "书")[0])}</span>
            <span class="info">
              <b>${esc(b.title)}</b>
              <span class="meta">${esc([b.grade, b.volume].filter(Boolean).join(" · ") || b.subject)} · ${fmtSize(b.size)}${b.split ? " · 分卷" : ""}</span>
            </span>
            <span class="arrow">›</span>
          </a>`).join("") || `<div class="empty"><div class="em">空</div><p>这个筛选下没有教材，换个版本看看。</p></div>`}
      </div>

      <div class="section-title"><h2>试卷与答案</h2><span class="tiny muted">中考真题 · 大学习题解答</span></div>
      <div class="card" id="examBox"><p class="tiny muted" style="margin:0">加载中…</p></div>
    `;

    view.querySelectorAll("[data-stage]").forEach((b) => b.onclick = () => {
      S.stage = b.dataset.stage; S.subject = ""; S.publisher = ""; S.catalogKey = ""; renderCatalog();
    });
    view.querySelectorAll("[data-subject]").forEach((b) => b.onclick = () => {
      S.subject = b.dataset.subject; S.publisher = ""; S.catalogKey = ""; renderCatalog();
    });
    $("#publisherSel").onchange = (e) => { S.publisher = e.target.value; S.catalogKey = ""; renderCatalog(); };

    try {
      const exams = await api("/api/catalog/exams");
      const box = $("#examBox");
      if (!box) return;
      const groupName = (n) => ({
        "初中练习题_带答案": "中考数学真题与答案",
        "同济大学高等数学第七版": "同济高数第七版 · 习题解答",
        "同济大学高等数学第六版": "同济高数第六版 · 习题解答",
      }[n] || n || "其他");
      box.innerHTML = exams.groups.map((g) => `
        <div style="margin-bottom:10px">
          <div class="small" style="font-weight:600;margin-bottom:6px">${esc(groupName(g.name))}</div>
          <div class="wrap">
            ${g.books.filter((b) => b.type === "exam").map((b) => `<a class="chip" href="#/book/${b.id}">${esc(b.title)}</a>`).join("")}
          </div>
        </div>`).join("") || `<p class="tiny muted" style="margin:0">暂无</p>`;
    } catch { /* ignore */ }
  }

  /* ---------- 书详情 ---------- */
  async function renderBook(bookId) {
    const book = await api(`/api/books/${bookId}`);
    S.book = book;
    rememberBook(book);
    const color = subjColor(book.subject);
    const last = ls.get(`kb_last_${book.id}`, null);
    const chapters = book.chapters || [];
    const lastCh = chapters.find((c) => c.id === last) || chapters[0];

    view.innerHTML = `
      <a class="tiny muted" href="#/catalog" style="display:inline-block;margin:6px 0 12px">‹ 返回教材库</a>
      <div class="book-hero" style="--subj:${color}">
        <div class="big-cover">${esc((book.subject || "书")[0])}</div>
        <div class="grow">
          <h1>${esc(book.title)}</h1>
          <div class="meta">${esc(bookMetaLine(book))}</div>
          <div class="tags">
            ${book.ready ? `<span class="pill green">已就绪 · ${book.page_count} 页</span>` : `<span class="pill gold">需下载 ${fmtSize(book.size)}</span>`}
            ${book.split ? `<span class="pill">分卷 ${book.part_paths.length} 份</span>` : ""}
          </div>
        </div>
      </div>

      ${book.ready ? `
        <div class="row" style="margin-top:14px">
          ${lastCh ? `<a class="btn primary grow" href="#/learn/${book.id}/${lastCh.id}">${last ? "继续阅读" : "开始阅读"}</a>` : ""}
          ${lastCh ? `<a class="btn grow" href="#/practice/${book.id}/${lastCh.id}">练这一节</a>` : ""}
        </div>
        <div class="section-title"><h2>目录</h2><span class="tiny muted">${chapters.length} 节 · ${book.toc_source === "toc" ? "取自课本目录" : book.toc_source === "headings" ? "按单元标题识别" : "按页划分"}</span></div>
        <div class="card" style="padding:4px 10px">
          <div class="chapter-list">
            ${chapters.map((c, i) => `
              <button class="chapter-item" data-ch="${c.id}">
                <span class="chapter-no">${String(i + 1).padStart(2, "0")}</span>
                <span class="grow"><b>${esc(c.title)}</b><small>第 ${c.start}–${c.end} 页</small></span>
                <span class="arrow">›</span>
              </button>`).join("")}
          </div>
        </div>
        <div class="row" style="margin-top:12px">
          <a class="btn ghost grow" href="/api/books/${book.id}/pdf" target="_blank" rel="noopener">打开原版 PDF</a>
        </div>
      ` : `
        <div class="card" style="margin-top:14px">
          <h3 style="margin:0 0 6px;font-size:16px">第一次打开这本教材</h3>
          <p class="small muted" style="margin:0">要从 GitHub 下载 ${fmtSize(book.size)}，抽取出目录和文字后保存在本机。只需一次，之后秒开。</p>
          <div class="progress-line" id="prepBar" style="display:none"><i></i></div>
          <p class="tiny muted" id="prepMsg" style="display:none;margin:8px 0 0"></p>
          <button class="btn primary block lg" id="prepBtn" style="margin-top:14px">准备教材</button>
          <p class="tiny muted center" style="margin:12px 0 0">教材版权归原出版单位，仅限个人学习使用</p>
        </div>
      `}
    `;

    view.querySelectorAll("[data-ch]").forEach((b) => b.onclick = () => {
      location.hash = `#/learn/${book.id}/${b.dataset.ch}`;
    });

    const prepBtn = $("#prepBtn");
    if (prepBtn) prepBtn.onclick = () => prepareBook(book.id);
  }

  async function prepareBook(bookId) {
    const btn = $("#prepBtn");
    btn.disabled = true; btn.textContent = "正在准备…";
    $("#prepBar").style.display = "block";
    $("#prepMsg").style.display = "block";
    try {
      const job = await api(`/api/books/${bookId}/prepare`, { method: "POST" });
      pollJob(job.id, bookId);
    } catch (e) {
      toast(e.message);
      btn.disabled = false; btn.textContent = "重试";
    }
  }

  function pollJob(jobId, bookId) {
    if (jobId.startsWith("ready-")) { renderBook(bookId); return; }
    const tick = async () => {
      try {
        const job = await api(`/api/jobs/${jobId}`);
        const bar = $("#prepBar");
        if (bar) bar.querySelector("i").style.width = `${job.progress || 0}%`;
        const msg = $("#prepMsg");
        if (msg) msg.textContent = job.message || "";
        if (job.status === "done") { toast("教材准备好了"); renderBook(bookId); return; }
        if (job.status === "error") {
          toast(job.error || "准备失败");
          const btn = $("#prepBtn");
          if (btn) { btn.disabled = false; btn.textContent = "重试"; }
          if (msg) msg.textContent = job.error || "";
          return;
        }
      } catch { /* 网络抖动继续轮询 */ }
      setTimeout(tick, 900);
    };
    tick();
  }

  /* ---------- 阅读器 ---------- */
  async function renderReader(bookId, chapterId) {
    const [book, chData] = await Promise.all([
      api(`/api/books/${bookId}`),
      api(`/api/books/${bookId}/chapters/${chapterId}`),
    ]);
    if (!book.ready) { location.hash = `#/book/${bookId}`; return; }
    S.book = book; S.chapter = chData.chapter;
    rememberBook(book);
    S.page = Math.min(Math.max(S.page || 1, chData.chapter.start), chData.chapter.end);
    if (ls.get(`kb_last_${bookId}`, "") !== chapterId) {
      S.page = chData.chapter.start;
      ls.set(`kb_last_${bookId}`, chapterId);
    }
    const ch = chData.chapter;
    const pageCount = chData.page_count;

    view.innerHTML = `
      <div class="reader-top">
        <div class="reader-head">
          <div class="crumb">${esc(book.title)}</div>
          <h2>${esc(ch.title)}</h2>
        </div>
        <div class="reader-nav">
          <button class="btn" id="prevPage">‹ 上一页</button>
          <div class="row grow" style="justify-content:center">
            <input class="page-input" id="pageInput" value="${S.page}" inputmode="numeric">
            <span class="tiny muted">/ ${pageCount}</span>
          </div>
          <button class="btn" id="nextPage">下一页 ›</button>
        </div>
      </div>
      <div class="page-stage" id="pageStage">
        <div class="page-loading">正在加载第 ${S.page} 页…</div>
        <img id="pageImg" alt="教材第 ${S.page} 页" />
      </div>
      <div class="reader-actions">
        <button class="btn" id="btnExplain">知识卡片</button>
        <button class="btn primary" id="btnAsk">问老师</button>
        <button class="btn" id="btnQuiz">练这一节</button>
        <button class="btn ghost" id="btnPdf">原版 PDF</button>
      </div>
      <p class="tiny muted center" style="margin-top:16px">第 ${ch.start}–${ch.end} 页 · 左右方向键也能翻页</p>
    `;

    const img = $("#pageImg");
    const stage = $("#pageStage");
    const loadPage = () => {
      S.page = Math.min(Math.max(1, S.page), pageCount);
      $("#pageInput").value = S.page;
      img.style.opacity = "0.4";
      const src = `/api/books/${bookId}/page/${S.page}?v=${Date.now()}`;
      img.onload = () => {
        img.style.opacity = "1";
        const loading = stage.querySelector(".page-loading");
        if (loading) loading.remove();
      };
      img.onerror = () => {
        const loading = stage.querySelector(".page-loading");
        if (loading) loading.textContent = "这一页加载失败，翻到下一页试试";
      };
      img.src = src;
    };
    loadPage();

    const go = (d) => {
      const next = S.page + d;
      if (next < 1 || next > pageCount) return;
      S.page = next; loadPage();
    };
    $("#prevPage").onclick = () => go(-1);
    $("#nextPage").onclick = () => go(1);
    $("#pageInput").onchange = (e) => { S.page = parseInt(e.target.value || "1", 10) || 1; loadPage(); };
    $("#btnAsk").onclick = () => openChat(book, ch);
    $("#btnQuiz").onclick = () => { location.hash = `#/practice/${bookId}/${chapterId}`; };
    $("#btnExplain").onclick = () => explainChapter(book, ch);
    $("#btnPdf").onclick = () => window.open(`/api/books/${bookId}/pdf#page=${S.page}`, "_blank");
  }

  let keyHandler = null;
  document.addEventListener("keydown", (e) => {
    if (!location.hash.includes("/learn/")) return;
    if (e.key === "ArrowLeft") $("#prevPage")?.click();
    if (e.key === "ArrowRight") $("#nextPage")?.click();
  });

  async function explainChapter(book, ch) {
    const key = `${book.id}_${ch.id}`;
    showLoading("正在读这一节…", "把课本原文整理成知识卡片");
    try {
      const data = await api("/api/explain", { method: "POST", body: JSON.stringify({ book_id: book.id, chapter_id: ch.id }) });
      hideLoading();
      openSheet("知识卡片", `
        <p class="small" style="margin:0 0 6px;color:var(--brand);font-weight:600">${esc(ch.title)}</p>
        <p style="font-size:13.5px;margin:0 0 4px">${esc(data.summary || "")}</p>
        ${(data.key_points || []).map((k) => `
          <div class="kp-card">
            <h4>${esc(k.point || "")}</h4>
            <p>${esc(k.detail || "")}</p>
            ${k.example ? `<p class="eg">例：${esc(k.example)}</p>` : ""}
          </div>`).join("")}
        ${(data.common_mistakes || []).length ? `
          <div class="card" style="margin-top:14px;background:var(--accent-soft);border-color:transparent">
            <b class="small">容易错的地方</b>
            <ul class="small" style="margin:6px 0 0;padding-left:18px">${data.common_mistakes.map((m) => `<li>${esc(m)}</li>`).join("")}</ul>
          </div>` : ""}
        ${data.check_question ? `<div class="card" style="margin-top:12px"><b class="small">自测一下</b><p class="small" style="margin:6px 0 0">${esc(data.check_question)}</p></div>` : ""}
        <button class="btn primary block lg" style="margin-top:16px" onclick="location.hash='#/practice/${book.id}/${ch.id}';document.getElementById('sheetClose').click()">做一组练习</button>
      `);
    } catch (e) {
      hideLoading();
      if (e.status === 409) { toast("先配置 AI 才能生成知识卡片"); location.hash = "#/settings"; }
      else toast(e.message);
    }
  }

  /* ---------- 练习 ---------- */
  async function renderPractice(bookId, chapterId) {
    const profile = S.profile || {};
    const book = bookId ? await api(`/api/books/${bookId}`) : S.currentBook;
    if (!book) {
      view.innerHTML = `
        <div class="page-head"><h1>练习</h1><p>选一本教材，才能按章节出题</p></div>
        <div class="empty"><div class="em">书</div><p>还没有选课本。去教材库挑一本，准备后就能练习。</p><a class="btn primary" href="#/catalog">去教材库</a></div>`;
      return;
    }
    if (!book.ready) {
      view.innerHTML = `<div class="page-head"><h1>练习</h1><p>${esc(book.title)}</p></div>
        <div class="card center"><p class="small muted">这本教材还没准备，先下载并抽取目录。</p><a class="btn primary" href="#/book/${book.id}">去准备</a></div>`;
      return;
    }
    const chapters = book.chapters || [];
    if (!chapterId) {
      view.innerHTML = `
        <div class="page-head"><h1>练习</h1><p>${esc(book.title)}</p></div>
        <div class="section-title"><h2>选一节开始</h2><span class="tiny muted">AI 按课本原文出题</span></div>
        <div class="card" style="padding:4px 10px">
          <div class="chapter-list">
            ${chapters.map((c, i) => `
              <button class="chapter-item" data-ch="${c.id}">
                <span class="chapter-no">${String(i + 1).padStart(2, "0")}</span>
                <span class="grow"><b>${esc(c.title)}</b><small>第 ${c.start}–${c.end} 页</small></span>
                <span class="arrow">›</span>
              </button>`).join("")}
          </div>
        </div>
        ${!aiReady() ? `<div class="card" style="margin-top:14px;background:var(--brand-soft);border-color:transparent">
          <b class="small">提示：还没有配置 AI</b>
          <p class="tiny muted" style="margin:4px 0 8px">练习题的生成和批改需要模型接口。可以先填一个 DeepSeek Key。</p>
          <a class="btn" href="#/settings" style="padding:8px 14px;font-size:13px">去设置</a>
        </div>` : ""}
      `;
      view.querySelectorAll("[data-ch]").forEach((b) => b.onclick = () => {
        location.hash = `#/practice/${book.id}/${b.dataset.ch}`;
      });
      return;
    }

    const ch = chapters.find((c) => c.id === chapterId);
    if (!ch) { location.hash = `#/practice/${book.id}`; return; }
    S.book = book; S.chapter = ch;
    const st = S.setup;
    view.innerHTML = `
      <a class="tiny muted" href="#/practice/${book.id}" style="display:inline-block;margin:6px 0 12px">‹ 换一节</a>
      <div class="card setup-card">
        <p class="tiny muted" style="margin:0">${esc(book.title)}</p>
        <h3>${esc(ch.title)}</h3>
        <p class="small muted" style="margin:4px 0 0">第 ${ch.start}–${ch.end} 页 · 按课本原文出题</p>

        <div class="setup-block">
          <label>练几道</label>
          <div class="seg" id="countSeg">
            ${[5, 8, 10].map((n) => `<button class="chip ${st.count === n ? "active" : ""}" data-count="${n}">${n} 道</button>`).join("")}
          </div>
        </div>
        <div class="setup-block">
          <label>题型</label>
          <div class="type-row" id="typeRow">
            ${[["choice", "选择题"], ["fill", "填空题"], ["judge", "判断题"], ["short", "简答题"]].map(([k, label]) => `
              <button class="type-opt ${st.types.includes(k) ? "active" : ""}" data-type="${k}">${label}</button>`).join("")}
          </div>
        </div>
        <div class="setup-block">
          <label>难度</label>
          <div class="seg" id="diffSeg">
            ${[[1, "基础"], [2, "中等"], [3, "提高"]].map(([n, label]) => `<button class="chip ${st.difficulty === n ? "active" : ""}" data-diff="${n}">${label}</button>`).join("")}
          </div>
        </div>
        ${!aiReady() ? `<div class="notice">还没有配置 AI，出题和批改前先填一个模型 Key。<a href="#/settings">去设置 →</a></div>` : ""}
        <button class="btn primary block lg" id="startQuiz" style="margin-top:${aiReady() ? 22 : 12}px">开始出题</button>
        <p class="tiny muted center" style="margin:10px 0 0">AI 会先出题，再独立做一遍校验答案</p>
      </div>
    `;

    view.querySelectorAll("[data-count]").forEach((b) => b.onclick = () => { S.setup.count = +b.dataset.count; renderPractice(book.id, ch.id); });
    view.querySelectorAll("[data-diff]").forEach((b) => b.onclick = () => { S.setup.difficulty = +b.dataset.diff; renderPractice(book.id, ch.id); });
    view.querySelectorAll("[data-type]").forEach((b) => b.onclick = () => {
      const t = b.dataset.type;
      if (S.setup.types.includes(t)) {
        if (S.setup.types.length === 1) return toast("至少留一种题型");
        S.setup.types = S.setup.types.filter((x) => x !== t);
      } else S.setup.types.push(t);
      renderPractice(book.id, ch.id);
    });
    $("#startQuiz").onclick = () => startQuiz(book, ch);
  }

  async function startQuiz(book, ch) {
    const texts = [
      "正在翻开课本…", "找出这一节的核心概念…", "按你的水平出题…", "自己先做一遍，核对答案…", "快好了…",
    ];
    let i = 0;
    showLoading("AI 正在出题", texts[0]);
    const timer = setInterval(() => { i = (i + 1) % texts.length; setLoadingText(texts[i]); }, 2600);
    try {
      const quiz = await api("/api/quiz", {
        method: "POST",
        body: JSON.stringify({
          book_id: book.id, chapter_id: ch.id, count: S.setup.count,
          types: S.setup.types, difficulty: S.setup.difficulty,
        }),
      });
      clearInterval(timer); hideLoading();
      S.quiz = quiz; S.quiz.book = book; S.quiz.chapter = ch;
      S.answers = {}; S.qi = 0; S.result = null;
      sessionStorage.setItem("kb_quiz", JSON.stringify({ quiz: S.quiz, answers: {}, qi: 0 }));
      location.hash = "#/practice/" + book.id + "/" + ch.id + "/quiz";
    } catch (e) {
      clearInterval(timer); hideLoading();
      if (e.status === 409) { toast("先配置 AI 模型才能出题"); location.hash = "#/settings"; }
      else toast(e.message);
    }
  }

  function renderQuiz() {
    const quiz = S.quiz;
    if (!quiz) { location.hash = "#/practice"; return; }
    const q = quiz.questions[S.qi];
    if (!q) return finishQuiz();
    const total = quiz.questions.length;
    const pct = ((S.qi) / total) * 100;
    const ans = S.answers[q.id] ?? "";
    const typeName = { choice: "单选题", fill: "填空题", judge: "判断题", short: "简答题" }[q.type] || "题目";

    view.innerHTML = `
      <div class="quiz-top">
        <span class="quiz-count">${esc(quiz.chapter_title)}</span>
        <div class="progress-track"><i style="width:${pct}%"></i></div>
        <span class="quiz-count">${S.qi + 1}/${total}</span>
      </div>
      <div class="card question-card">
        <div class="q-type">${typeName} · ${esc(q.knowledge_point || "")}</div>
        <div class="q-stem">${esc(q.stem).replace(/_{2,}|（\s*）/g, '<span class="blank">____</span>')}</div>
        ${q.type === "choice" ? `
          <div id="opts">
            ${q.options.map((o, i) => {
              const letter = "ABCD"[i];
              const text = o.replace(/^[A-Da-d][.、．]\s*/, "");
              return `<button class="option ${ans === letter ? "sel" : ""}" data-ans="${letter}">
                <span class="key">${letter}</span><span>${esc(text)}</span></button>`;
            }).join("")}
          </div>` : q.type === "judge" ? `
          <div class="judge-row">
            <button class="judge-btn ${ans === "对" ? "sel" : ""}" data-ans="对">对</button>
            <button class="judge-btn ${ans === "错" ? "sel" : ""}" data-ans="错">错</button>
          </div>` : q.type === "short" ? `
          <textarea class="answer-area" id="ansInput" placeholder="写下你的思路或答案…">${esc(ans)}</textarea>` : `
          <input class="answer-input" id="ansInput" placeholder="在这里填答案" value="${esc(ans)}">`}
        <div class="quiz-foot">
          ${S.qi > 0 ? `<button class="btn" id="prevQ">上一题</button>` : ""}
          <button class="btn primary grow" id="nextQ">${S.qi === total - 1 ? "交卷" : "下一题"}</button>
        </div>
      </div>
      <p class="tiny muted center" style="margin-top:14px">先自己想一想，答错也没关系</p>
    `;

    view.querySelectorAll("[data-ans]").forEach((b) => b.onclick = () => {
      S.answers[q.id] = b.dataset.ans; saveQuizState(); renderQuiz();
    });
    const input = $("#ansInput");
    if (input) {
      input.oninput = (e) => { S.answers[q.id] = e.target.value; saveQuizState(); };
      input.onkeydown = (e) => { if (e.key === "Enter" && q.type !== "short") $("#nextQ").click(); };
      setTimeout(() => input.focus(), 60);
    }
    $("#prevQ")?.addEventListener("click", () => { S.qi--; saveQuizState(); renderQuiz(); });
    $("#nextQ").onclick = () => {
      if (S.qi === total - 1) finishQuiz();
      else { S.qi++; saveQuizState(); renderQuiz(); }
    };
  }

  function saveQuizState() {
    try { sessionStorage.setItem("kb_quiz", JSON.stringify({ quiz: S.quiz, answers: S.answers, qi: S.qi })); } catch { /* ignore */ }
  }

  async function finishQuiz() {
    const unanswered = S.quiz.questions.filter((q) => !String(S.answers[q.id] ?? "").trim()).length;
    if (unanswered > 0 && !confirm(`还有 ${unanswered} 题没答，确定交卷吗？`)) return;
    showLoading("正在批改…", "AI 会看你的思路，不只看答案");
    try {
      const result = await api(`/api/quiz/${S.quiz.id}/grade`, {
        method: "POST", body: JSON.stringify({ answers: S.answers }),
      });
      S.result = result;
      sessionStorage.setItem("kb_result", JSON.stringify({ result, quiz: S.quiz }));
      hideLoading();
      location.hash = "#/result";
    } catch (e) {
      hideLoading();
      toast(e.message);
    }
  }

  function renderResult() {
    const saved = S.result ? { result: S.result, quiz: S.quiz } : lsSession("kb_result");
    if (!saved) { location.hash = "#/practice"; return; }
    const { result, quiz } = saved;
    if (!S.quiz) S.quiz = quiz;
    const qBook = S.book || quiz.book;
    const qChapter = S.chapter || quiz.chapter;
    if (qBook) S.book = qBook;
    if (qChapter) S.chapter = qChapter;
    const pct = result.accuracy;
    const circ = 2 * Math.PI * 54;
    const title = pct >= 90 ? "漂亮，掌握得很稳" : pct >= 70 ? "不错，再补两个点" : pct >= 40 ? "有进步空间" : "这节需要回炉";
    const color = pct >= 70 ? "var(--brand)" : "var(--accent)";

    view.innerHTML = `
      <div class="card score-card">
        <div class="score-ring">
          <svg viewBox="0 0 132 132">
            <circle class="rbg" cx="66" cy="66" r="54" fill="none" stroke-width="10"/>
            <circle class="rfg" cx="66" cy="66" r="54" fill="none" stroke-width="10" stroke-linecap="round"
              style="stroke:${color}" stroke-dasharray="${circ}" stroke-dashoffset="${circ * (1 - pct / 100)}"/>
          </svg>
          <div class="num">${result.score}<small>/${result.total}</small></div>
        </div>
        <h2>${title}</h2>
        <p>${esc(result.advice || "")}</p>
        ${(result.weak_points || []).length ? `<div class="wrap" style="justify-content:center;margin-top:12px">${result.weak_points.map((k) => `<span class="pill red">${esc(k)}</span>`).join("")}</div>` : ""}
      </div>
      <div class="result-actions">
        <button class="btn" id="retrySame">同节再练</button>
        <button class="btn primary" id="backChapter">回到课本</button>
      </div>
      <div class="section-title"><h2>逐题回顾</h2><span class="tiny muted">${result.score} 对 · ${result.total - result.score} 错</span></div>
      ${result.detail.map((d, i) => {
        const right = d.correct;
        return `<div class="card review-card">
          <div class="review-head">
            <b>${i + 1}. ${esc(d.stem)}</b>
            <span class="pill ${right ? "green" : "red"}">${right ? "答对" : "答错"}</span>
          </div>
          ${d.type === "choice" ? `<div class="wrap" style="margin-top:8px">${d.options.map((o) => {
            const letter = o.slice(0, 1);
            const cls = letter === d.correct_answer ? "green" : letter === d.your_answer ? "red" : "";
            return `<span class="pill ${cls}">${esc(o)}</span>`;
          }).join("")}</div>` : ""}
          <div class="ans-line">
            你的答案：<span class="${right ? "right" : "mine"}">${esc(d.your_answer || "未作答")}</span>
            ${right ? "" : ` · 正确答案：<span class="right">${esc(d.correct_answer)}</span>`}
          </div>
          ${d.ai_feedback ? `<p class="tiny muted" style="margin:6px 0 0">${esc(d.ai_feedback)}</p>` : ""}
          <div class="explain"><b>解析 </b>${esc(d.explanation || "暂无解析")}</div>
        </div>`;
      }).join("")}
      <p class="tiny muted center" style="margin-top:18px">错题已自动收进错题本</p>
    `;

    $("#retrySame")?.addEventListener("click", () => {
      if (qChapter && qBook) location.hash = `#/practice/${qBook.id}/${qChapter.id}`;
      else location.hash = "#/practice";
    });
    $("#backChapter")?.addEventListener("click", () => {
      if (qChapter && qBook) location.hash = `#/learn/${qBook.id}/${qChapter.id}`;
      else location.hash = "#/practice";
    });
  }

  function lsSession(key) {
    try { return JSON.parse(sessionStorage.getItem(key)); } catch { return null; }
  }

  /* ---------- 错题本 ---------- */
  async function renderWrong() {
    const data = await api("/api/wrongbook");
    const items = data.items || [];
    view.innerHTML = `
      <div class="page-head"><h1>错题本</h1><p>${items.length} 道待复习 · 弄懂一道，就划掉一道</p></div>
      ${items.length ? items.map((w) => `
        <div class="card wrong-card">
          <div class="kp"><span class="pill red">${esc(w.knowledge_point || "未标注")}</span> <span class="tiny muted">${esc(w.chapter_title || "")}</span></div>
          <div class="stem">${esc(w.question.stem || "")}</div>
          <div class="ans-line" style="margin-top:8px">你的答案：<span class="mine">${esc(w.my_answer || "未作答")}</span> · 正确答案：<span class="right">${esc(w.correct_answer)}</span></div>
          <div class="explain">${esc(w.explanation || "")}</div>
          <button class="btn small" style="margin-top:10px;padding:8px 12px;font-size:12px" data-mastered="${w.id}">我已弄懂</button>
        </div>`).join("") : `
        <div class="empty"><div class="em">净</div><p>没有待复习的错题。去做一组练习吧。</p><a class="btn primary" href="#/practice">去练习</a></div>`}
    `;
    view.querySelectorAll("[data-mastered]").forEach((b) => b.onclick = async () => {
      await api(`/api/wrongbook/${b.dataset.mastered}/mastered`, { method: "POST" });
      toast("已标记掌握");
      renderWrong();
    });
  }

  /* ---------- 用户列表（管理员） ---------- */
  function fmtWhen(s) {
    if (!s) return "—";
    const d = new Date(s);
    if (Number.isNaN(d.getTime())) return s;
    const p = (n) => String(n).padStart(2, "0");
    return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`;
  }

  async function renderUsers() {
    if (S.user?.role !== "admin") {
      toast("只有管理员能查看用户列表");
      location.hash = "#/me";
      return;
    }
    const data = await api("/api/admin/users");
    const items = data.items || [];
    const admins = items.filter((u) => u.role === "admin").length;
    const active = items.filter((u) => (u.attempts || 0) > 0).length;
    view.innerHTML = `
      <div class="page-head"><h1>用户列表</h1><p>共 ${items.length} 位注册用户 · 仅管理员可见</p></div>
      <div class="stat-grid">
        <div class="stat"><b>${items.length}</b><span>注册用户</span></div>
        <div class="stat"><b>${admins}</b><span>管理员</span></div>
        <div class="stat"><b>${active}</b><span>做过题</span></div>
      </div>
      <div class="section-title"><h2>全部账号</h2><a href="#/me">返回</a></div>
      ${items.length ? items.map((u) => `
        <div class="card" style="margin-bottom:10px">
          <div class="row" style="align-items:center;gap:8px">
            <b>${esc(u.username)}</b>
            ${u.role === "admin" ? '<span class="pill red">管理员</span>' : '<span class="pill">用户</span>'}
            <span class="tiny muted" style="margin-left:auto">#${u.id}</span>
          </div>
          <p class="small" style="margin:6px 0 2px">${esc(u.nickname || "同学")}${u.grade ? " · " + esc(u.grade) : ""}</p>
          <p class="tiny muted" style="margin:0">注册 ${fmtWhen(u.created_at)} · 最近登录 ${u.last_login ? fmtWhen(u.last_login) : "还没有"} · 做题 ${u.attempts || 0} · 待复习 ${u.wrong_open || 0}</p>
        </div>`).join("") : `<div class="empty"><p>还没有注册用户。</p></div>`}
    `;
  }

  /* ---------- 我的 ---------- */
  function renderMe() {
    const st = S.stats || {};
    const profile = S.profile || {};
    const user = S.user || {};
    const isAdmin = user.role === "admin";
    const goal = profile.daily_goal || 10;
    view.innerHTML = `
      <div class="page-head"><h1>我的</h1><p>学习记录保存在你的账号里，只有你能看到</p></div>
      <div class="card profile-card">
        <div class="avatar">${esc((profile.nickname || "同")[0])}</div>
        <div class="grow">
          <h2>${esc(profile.nickname || "同学")}</h2>
          <p>${profile.grade ? esc(profile.grade) + " · " : ""}每天 ${goal} 道题</p>
          <p class="tiny muted" style="margin:2px 0 0">账号 ${esc(user.username || "")}${isAdmin ? " · 管理员" : ""}</p>
        </div>
        <button class="btn ghost" id="editProfile" style="padding:8px 12px;font-size:12px">编辑</button>
      </div>
      <div class="stat-grid">
        <div class="stat"><b>${st.streak || 0}</b><span>连续天数</span></div>
        <div class="stat"><b>${st.total_practice || 0}</b><span>累计做题</span></div>
        <div class="stat"><b>${st.accuracy || 0}%</b><span>总正确率</span></div>
      </div>
      <div class="section-title"><h2>工具</h2></div>
      <div class="menu-list">
        <button class="menu-item" onclick="location.hash='#/wrong'">
          <span class="mi">✎</span><span><b>错题本</b><small>${st.wrong_count || 0} 道待复习</small></span><span class="arrow">›</span>
        </button>
        ${isAdmin ? `
        <button class="menu-item" onclick="location.hash='#/settings'">
          <span class="mi">⚙</span><span><b>AI 设置</b><small>${aiReady() ? "已配置 · " + esc(S.llm.model || "") : "未配置，出题和批改不可用"}</small></span><span class="arrow">›</span>
        </button>` : `
        <div class="menu-item static">
          <span class="mi">⚙</span><span><b>AI 模型</b><small>${aiReady() ? "由管理员配置，已可用" : "等待管理员配置"}</small></span>
        </div>`}
        ${isAdmin ? `
        <button class="menu-item" onclick="location.hash='#/users'">
          <span class="mi">👥</span><span><b>用户列表</b><small>查看已注册账号与使用情况</small></span><span class="arrow">›</span>
        </button>` : ""}
        <button class="menu-item" id="reloadCatalog">
          <span class="mi">↻</span><span><b>更新教材目录</b><small>从 GitHub 重新拉取最新书单</small></span><span class="arrow">›</span>
        </button>
      </div>
      <div class="section-title"><h2>账号</h2></div>
      <div class="menu-list">
        <button class="menu-item" id="changePassword">
          <span class="mi">🔒</span><span><b>修改密码</b><small>改完其他设备会自动退出</small></span><span class="arrow">›</span>
        </button>
        <button class="menu-item" id="logoutBtn">
          <span class="mi">↩</span><span><b>退出登录</b><small>换人使用这台设备时点这里</small></span><span class="arrow">›</span>
        </button>
      </div>
      <div class="section-title"><h2>关于</h2></div>
      <div class="card">
        <p class="small" style="margin:0 0 8px">课本伴学：教材文字从 PDF 抽取，出题和批改由管理员配置的 AI 模型完成。你的练习、错题和对话只记在自己账号下，看不到别人的数据。</p>
        <p class="tiny muted" style="margin:0">教材索引来自开源项目 <b>TapXWorld/ChinaTextbook</b>（GitHub）。教材版权归原出版单位所有，本工具仅供个人学习，请勿商用或再分发。</p>
      </div>
      <p class="tiny muted center" style="margin-top:24px">课本伴学 v1.1 · 人机协作完成</p>
    `;
    $("#editProfile").onclick = editProfile;
    $("#changePassword").onclick = changePassword;
    $("#logoutBtn").onclick = () => {
      openSheet("退出登录", `<p class="small">退出后需要重新输入账号密码。本机不会保留你的登录状态。</p>
        <div class="row" style="margin-top:18px"><button class="btn ghost grow" id="logoutCancel">再想想</button><button class="btn accent grow" id="logoutOk">退出登录</button></div>`);
      $("#logoutCancel").onclick = closeSheet;
      $("#logoutOk").onclick = () => { closeSheet(); logout(); };
    };
    $("#reloadCatalog").onclick = async () => {
      showLoading("正在更新目录…", "从 GitHub 读取最新文件列表");
      try {
        const r = await fetch("/api/catalog/refresh", { method: "POST" });
        if (!r.ok) throw new Error("更新失败");
        const d = await r.json();
        toast(`目录已更新：${d.stats?.total || 0} 册`);
        const boot = await api("/api/bootstrap");
        S.boot = boot; S.meta = boot.meta; S.stats = boot.stats;
      } catch (e) { toast(e.message); }
      hideLoading();
      renderMe();
    };
  }

  function editProfile() {
    const p = S.profile || {};
    openSheet("编辑资料", `
      <div class="field"><label>称呼</label><input id="pName" value="${esc(p.nickname || "同学")}" maxlength="12"></div>
      <div class="field"><label>年级（可留空）</label><input id="pGrade" value="${esc(p.grade || "")}" placeholder="例如：七年级" maxlength="12"></div>
      <div class="field"><label>每日目标（题）</label><input id="pGoal" type="number" min="1" max="100" value="${p.daily_goal || 10}"></div>
      <button class="btn primary block lg" id="saveProfile" style="margin-top:18px">保存</button>
    `);
    $("#saveProfile").onclick = async () => {
      try {
        const profile = await api("/api/profile", { method: "POST", body: JSON.stringify({
          nickname: $("#pName").value.trim() || "同学",
          grade: $("#pGrade").value.trim(),
          daily_goal: Math.max(1, parseInt($("#pGoal").value || "10", 10)),
        }) });
        S.profile = profile;
        closeSheet();
        toast("已保存");
        renderMe();
      } catch (e) { toast(e.message); }
    };
  }

  function changePassword() {
    openSheet("修改密码", `
      <div class="field"><label>原密码</label><input id="pwOld" type="password" autocomplete="current-password"></div>
      <div class="field"><label>新密码</label><input id="pwNew" type="password" autocomplete="new-password" placeholder="至少 6 位"></div>
      <div class="field"><label>再输一次新密码</label><input id="pwNew2" type="password" autocomplete="new-password"></div>
      <button class="btn primary block lg" id="pwSave" style="margin-top:18px">保存新密码</button>
    `);
    $("#pwSave").onclick = async () => {
      const oldPw = $("#pwOld").value, newPw = $("#pwNew").value;
      if (newPw.length < 6) return toast("新密码至少 6 位");
      if (newPw !== $("#pwNew2").value) return toast("两次输入的新密码不一致");
      try {
        await api("/api/auth/password", { method: "POST", body: JSON.stringify({ old_password: oldPw, new_password: newPw }) });
        closeSheet();
        toast("密码已修改");
      } catch (e) { toast(e.message); }
    };
  }

  /* ---------- AI 设置 ---------- */
  async function renderSettings() {
    const data = await api("/api/settings/llm");
    S.settings = data;
    if (!data.can_edit) {
      const st = data.settings || {};
      view.innerHTML = `
        <a class="tiny muted" href="#/me" style="display:inline-block;margin:6px 0 12px">‹ 返回</a>
        <div class="page-head"><h1>AI 模型</h1><p>由管理员统一配置，所有账号共用</p></div>
        <div class="card" style="background:${data.ready ? "var(--brand-soft)" : "#f6ecd6"};border-color:transparent">
          <b class="small">${data.ready ? "已连接" : "还没配置"}</b>
          <p class="tiny muted" style="margin:4px 0 0">${data.ready ? esc(st.model || "") + " · " + esc(st.base_url || "") : "出题、批改和问答要等管理员填好 AI 接口后才能用。教材阅读不受影响。"}</p>
        </div>`;
      return;
    }
    const s = data.settings || {};
    const presets = data.presets || {};
    const current = presets[s.provider] || { label: s.provider, hint: "" };
    view.innerHTML = `
      <a class="tiny muted" href="#/me" style="display:inline-block;margin:6px 0 12px">‹ 返回</a>
      <div class="page-head"><h1>AI 设置</h1><p>出题、批改、问答都走这个模型。Key 只存在本机文件里。</p></div>
      ${data.ready ? `<div class="card" style="background:var(--brand-soft);border-color:transparent;margin-bottom:14px"><b class="small">已连接</b> <span class="tiny muted">${esc(s.model || "")} · ${esc(s.base_url || "")}${s.has_key ? " · Key 尾号 " + esc(s.key_tail) : ""}</span></div>` : `
      <div class="card" style="background:#f6ecd6;border-color:transparent;margin-bottom:14px"><b class="small">还没配置</b><p class="tiny muted" style="margin:4px 0 0">推荐 DeepSeek：注册后在控制台创建 API Key，填到下面即可。</p></div>`}
      <div class="section-title"><h2>选择服务商</h2></div>
      <div class="preset-grid">
        ${Object.entries(presets).map(([k, p]) => `
          <button class="preset ${s.provider === k ? "active" : ""}" data-provider="${k}">
            <b>${esc(p.label)}</b><small>${esc(p.hint || "")}</small>
          </button>`).join("")}
      </div>
      <div class="card" style="margin-top:14px">
        <div class="field"><label>接口地址</label><input id="llmBase" value="${esc(s.base_url || "")}" placeholder="https://api.deepseek.com"></div>
        <div class="field"><label>模型名称</label><input id="llmModel" value="${esc(s.model || "")}" placeholder="deepseek-chat"></div>
        <div class="field"><label>API Key</label><input id="llmKey" type="password" placeholder="${s.has_key ? "已保存（尾号 " + esc(s.key_tail) + "），留空不修改" : "粘贴你的 API Key"}" autocomplete="off"></div>
        <p class="note" style="margin-top:10px">${esc(current.hint || "")}</p>
        <div class="row" style="margin-top:16px">
          <button class="btn primary grow" id="saveLlm">保存</button>
          <button class="btn" id="testLlm">测试连接</button>
        </div>
        <p class="tiny muted" style="margin:12px 0 0">设置保存在 data/config.json（仅本人可读）。不配置也能读教材，但出题、批改和问答不可用。</p>
      </div>
    `;
    view.querySelectorAll("[data-provider]").forEach((b) => b.onclick = () => {
      const p = presets[b.dataset.provider];
      $("#llmBase").value = p.base_url;
      $("#llmModel").value = p.model;
      S._provider = b.dataset.provider;
      view.querySelectorAll(".preset").forEach((x) => x.classList.toggle("active", x === b));
    });
    $("#saveLlm").onclick = async () => {
      const body = {
        provider: S._provider || s.provider,
        base_url: $("#llmBase").value.trim(),
        model: $("#llmModel").value.trim(),
        api_key: $("#llmKey").value.trim() || null,
      };
      try {
        const d = await api("/api/settings/llm", { method: "POST", body: JSON.stringify(body) });
        S.llm = { ...d.settings };
        S.boot && (S.boot.ready = d.ready);
        toast("已保存");
        renderSettings();
      } catch (e) { toast(e.message); }
    };
    $("#testLlm").onclick = async () => {
      $("#testLlm").disabled = true;
      $("#testLlm").textContent = "测试中…";
      try {
        const d = await api("/api/settings/llm/test", { method: "POST" });
        toast(`连接正常（${d.ms}ms）：${d.reply}`);
      } catch (e) { toast(e.message); }
      $("#testLlm").disabled = false;
      $("#testLlm").textContent = "测试连接";
    };
  }

  /* ---------- 问答 ---------- */
  function openChat(book, ch) {
    S.chat = { id: null, msgs: [], book, chapter: ch, busy: false };
    openSheet("问老师", `
      <div class="chat-msgs" id="chatMsgs">
        <div class="msg ai">${md(`这一节是「${esc(ch.title)}」。哪里没看懂？直接问我，我按课本给你讲。`)}</div>
      </div>
      <div class="chat-input-bar" style="position:sticky;bottom:-14px;background:var(--paper);margin:0 -16px -14px;padding-bottom:calc(12px + env(safe-area-inset-bottom,0px))">
        <input id="chatInput" placeholder="比如：这个例题第二步为什么这样算？" maxlength="500">
        <button class="chat-send" id="chatSend" aria-label="发送"><svg viewBox="0 0 24 24"><path d="M4 12 20 4l-6 16-3-6-7-2Z"/></svg></button>
      </div>
    `);
    const input = $("#chatInput");
    input.focus();
    input.onkeydown = (e) => { if (e.key === "Enter") sendChat(); };
    $("#chatSend").onclick = sendChat;
  }

  async function sendChat() {
    const input = $("#chatInput");
    const text = input.value.trim();
    if (!text || S.chat.busy) return;
    const { book, chapter } = S.chat;
    input.value = "";
    S.chat.msgs.push({ role: "user", text });
    renderChatMsgs();
    S.chat.busy = true;
    const box = $("#chatMsgs");
    const typing = document.createElement("div");
    typing.className = "msg ai";
    typing.id = "typingMsg";
    typing.innerHTML = `<span class="typing"><i></i><i></i><i></i></span>`;
    box.appendChild(typing);
    box.scrollTop = box.scrollHeight;
    try {
      const data = await api("/api/chat", { method: "POST", body: JSON.stringify({
        book_id: book.id, chapter_id: chapter.id, message: text, chat_id: S.chat.id,
      }) });
      S.chat.id = data.chat_id || S.chat.id;
      S.chat.msgs.push({ role: "assistant", text: data.answer });
      if (data.needs_setup) {
        S.chat.msgs.push({ role: "assistant", text: "点这里去设置：我的 → AI 设置。" });
      }
    } catch (e) {
      S.chat.msgs.push({ role: "assistant", text: "抱歉，这次没答上来：" + e.message });
    } finally {
      S.chat.busy = false;
      renderChatMsgs();
    }
  }

  function renderChatMsgs() {
    const box = $("#chatMsgs");
    if (!box) return;
    const intro = S.chat.msgs.length ? "" : `<div class="msg ai">${md(`这一节是「${esc(S.chat.chapter.title)}」。哪里没看懂？直接问我，我按课本给你讲。`)}</div>`;
    box.innerHTML = intro + S.chat.msgs.map((m) =>
      m.role === "user"
        ? `<div class="msg user">${esc(m.text)}</div>`
        : `<div class="msg ai">${md(m.text)}</div>`
    ).join("");
    box.scrollTop = box.scrollHeight;
  }

  /* ---------- sheet ---------- */
  function openSheet(title, html) {
    $("#sheetTitle").textContent = title;
    sheetBody.innerHTML = html;
    sheetBackdrop.classList.add("show");
    sheet.classList.add("show");
  }
  function closeSheet() {
    sheetBackdrop.classList.remove("show");
    sheet.classList.remove("show");
  }
  $("#sheetClose").onclick = closeSheet;
  sheetBackdrop.onclick = closeSheet;

  $("#btnMeTop").onclick = () => { location.hash = "#/me"; };
  $("#btnChatTop").onclick = () => {
    const book = S.book || S.currentBook;
    const ch = book?.chapters?.find((c) => c.id === ls.get(`kb_last_${book.id}`, null)) || book?.chapters?.[0];
    if (book?.ready && ch) openChat(book, ch);
    else { toast("先选一本教材并准备"); location.hash = "#/catalog"; }
  };

  /* 恢复未完成的练习（刷新后） */
  window.addEventListener("load", () => {
    const saved = lsSession("kb_quiz");
    if (saved && location.hash.includes("/quiz")) {
      S.quiz = saved.quiz; S.answers = saved.answers || {}; S.qi = saved.qi || 0;
      renderQuiz();
    }
  });
})();
