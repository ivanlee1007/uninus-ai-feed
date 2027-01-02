// UNiNUS AI Feed — 全域通知模組（layer 2：瀏覽器級彈窗/提示條）
// 由整合經 frontend.add_extra_js_url 註冊，任何 HA 頁面載入。
// 設計依據：docs/mockups/global-notify-v0.4.html 與 docs/DESIGN.md 決策 G/I/J/L。
(async function uafNotifyModule() {
  "use strict";
  const EV = "uninus_ai_feed_event";
  const Z = 2147483000;

  // ---------- wait for the frontend hass object ----------
  function waitForHass(timeoutMs = 60000) {
    return new Promise((resolve, reject) => {
      const t0 = Date.now();
      const tick = () => {
        const host = document.querySelector("home-assistant");
        if (host && host.hass && host.hass.connection) return resolve(host);
        if (Date.now() - t0 > timeoutMs) return reject(new Error("hass not found"));
        setTimeout(tick, 250);
      };
      tick();
    });
  }

  let host;
  try { host = await waitForHass(); } catch (e) { console.warn("[uaf] " + e.message); return; }
  const hass = host.hass;

  // ---------- state ----------
  const S = {
    policy: { popup_critical: "dialog", popup_warning: "toast", popup_info: "toast" },
    isAdmin: false,
    webappUrl: "",
    chatTarget: "panel",   // v0.12.0 帶入目標（panel 或 webapp）
    shown: new Set(),        // `${id}:${updated_at}` — 同一版不重複打擾
    dialog: null,            // {id, detail}
    toasts: [],              // [{id, detail, el, timer}]
    styleInjected: false,
    md: null,                // v0.2.0: shared Markdown module (null = plain text)
  };

  // ---------- v0.2.0: Markdown 安全渲染模組（dynamic import；失敗則純文字） ----------
  async function loadMarkdown(mdUrl) {
    if (!mdUrl || S.md) return;
    try {
      await import(mdUrl);
      S.md = self.UninusAiFeedMarkdown || null;
    } catch (e) {
      console.warn("[uaf] markdown module failed to load; plain text", e);
      S.md = null;
    }
  }
  function renderBody(el, text) {
    const t = text || "";
    if (S.md && t) {
      try {
        S.md.renderMarkdown(el, t);
        return;
      } catch (e) {
        /* fall through to plain text */
      }
    }
    el.textContent = t;
  }
  function mdPlain(text) {
    const t = text || "";
    if (S.md) {
      try {
        return S.md.markdownToPlain(t);
      } catch (e) {
        /* fall through */
      }
    }
    return t;
  }

  // ---------- tiny DOM helpers (textContent everywhere = XSS-safe) ----------
  function el(tag, cls, text) {
    const n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text != null) n.textContent = text;
    return n;
  }
  function sevLabel(s) { return s === "critical" ? "緊急" : s === "warning" ? "警告" : "資訊"; }

  function openMoreInfo(entityId) {
    host.dispatchEvent(new CustomEvent("hass-more-info", {
      bubbles: true, composed: true, detail: { entityId },
    }));
  }

  async function copyText(text) {
    try {
      await navigator.clipboard.writeText(text);
      return true;
    } catch (e) {
      try {
        const ta = el("textarea");
        ta.value = text;
        ta.style.cssText = "position:fixed;opacity:0";
        document.body.appendChild(ta);
        ta.select();
        const ok = document.execCommand("copy");
        ta.remove();
        return ok;
      } catch (e2) { return false; }
    }
  }

  function toast(msg) {
    const t = el("div", "uaf-mini-toast", msg);
    document.body.appendChild(t);
    setTimeout(() => { t.classList.add("uaf-out"); setTimeout(() => t.remove(), 400); }, 3200);
  }

  // ---------- styles (self-contained palette, light/dark) ----------
  function injectStyle() {
    if (S.styleInjected) return;
    S.styleInjected = true;
    const css = `
.uaf-mask{position:fixed;inset:0;background:rgba(15,20,30,.55);backdrop-filter:blur(2px);
  display:flex;align-items:center;justify-content:center;z-index:${Z}}
.uaf-dlg{width:min(560px,92vw);max-height:86vh;overflow:auto;background:var(--uaf-card,#fff);
  color:var(--uaf-text,#1c2430);border-radius:14px;box-shadow:0 18px 50px rgba(0,0,0,.35);
  padding:18px 20px;font:13px/1.6 system-ui,-apple-system,"Segoe UI","Noto Sans TC",sans-serif}
.uaf-dlg .uaf-sev{display:inline-block;padding:2px 10px;border-radius:999px;font-size:11px;font-weight:700;color:#fff}
.uaf-sev.critical{background:#c62828}.uaf-sev.warning{background:#e08a00}.uaf-sev.info{background:#2e7d32}
.uaf-dlg h3{margin:10px 0 2px;font-size:16px}
.uaf-dlg .uaf-meta{font-size:11px;opacity:.65;margin-bottom:8px}
.uaf-dlg .uaf-body{white-space:pre-wrap;margin:8px 0;padding:10px 12px;border-radius:8px;
  background:var(--uaf-soft,rgba(120,140,170,.12));font-size:12.5px}
.uaf-chips{display:flex;flex-wrap:wrap;gap:6px;margin:8px 0}
.uaf-chip{padding:3px 9px;border-radius:999px;border:1px solid var(--uaf-br,rgba(120,140,170,.4));
  font-size:11px;cursor:pointer;background:transparent;color:inherit}
.uaf-chip:hover{border-color:#2e7d32}
.uaf-row{display:flex;flex-wrap:wrap;gap:8px;margin:10px 0;align-items:center}
.uaf-btn{padding:7px 14px;border-radius:9px;border:1px solid var(--uaf-br,rgba(120,140,170,.4));
  background:transparent;color:inherit;font-size:12px;cursor:pointer;min-height:34px}
.uaf-btn:hover{border-color:currentColor}
.uaf-btn.primary{background:#2e7d32;border-color:#2e7d32;color:#fff}
.uaf-btn.danger{background:#c62828;border-color:#c62828;color:#fff}
.uaf-btn:disabled{opacity:.45;filter:saturate(.35);cursor:default}
.uaf-confirm{margin:8px 0;padding:10px 12px;border:1px solid #e0a800;border-radius:9px;
  background:rgba(224,168,0,.1);font-size:12px}
.uaf-confirm code{font:11px ui-monospace,Consolas,monospace}
.uaf-ta{width:100%;box-sizing:border-box;min-height:56px;border-radius:9px;padding:8px 10px;
  border:1px solid var(--uaf-br,rgba(120,140,170,.4));background:var(--uaf-soft,rgba(120,140,170,.08));
  color:inherit;font:12.5px/1.5 system-ui,"Noto Sans TC",sans-serif;resize:vertical}
.uaf-quick{display:flex;flex-wrap:wrap;gap:6px;margin:6px 0}
.uaf-qc{padding:4px 10px;border-radius:999px;border:1px dashed var(--uaf-br,rgba(120,140,170,.5));
  background:transparent;color:inherit;font-size:11px;cursor:pointer}
.uaf-qc:hover{border-style:solid}
.uaf-status{font-size:11px;opacity:.75}
.uaf-status.doing{opacity:1;color:#e08a00}
.uaf-status.done{opacity:1;color:#2e7d32}
.uaf-hist{margin-top:8px;font-size:11px;opacity:.7;border-top:1px dashed var(--uaf-br,rgba(120,140,170,.4));padding-top:6px}
.uaf-close{position:absolute;top:10px;right:12px;cursor:pointer;font-size:16px;opacity:.6;background:none;border:none;color:inherit}
.uaf-close:hover{opacity:1}
.uaf-dlg{position:relative}
.uaf-stack{position:fixed;top:64px;right:16px;z-index:${Z - 10};display:flex;flex-direction:column;gap:8px;
  width:min(340px,86vw);font:12px/1.5 system-ui,"Noto Sans TC",sans-serif}
.uaf-toast{background:var(--uaf-card,#fff);color:var(--uaf-text,#1c2430);border-radius:11px;
  box-shadow:0 8px 24px rgba(0,0,0,.25);padding:10px 12px;position:relative;overflow:hidden;cursor:pointer;
  border-left:4px solid #999}
.uaf-toast.critical{border-left-color:#c62828}.uaf-toast.warning{border-left-color:#e08a00}.uaf-toast.info{border-left-color:#2e7d32}
.uaf-toast .uaf-t{font-weight:700;font-size:12.5px;margin:2px 0}
.uaf-toast .uaf-x{position:absolute;top:6px;right:8px;cursor:pointer;opacity:.5;background:none;border:none;color:inherit}
.uaf-dlg,.uaf-toast,.uaf-mini-toast{user-select:text;-webkit-user-select:text}
.uaf-toast .uaf-x:hover{opacity:1}
.uaf-toast .uaf-bar{position:absolute;left:0;bottom:0;height:2px;background:currentColor;opacity:.35;width:100%}
.uaf-more{align-self:flex-end;font-size:11px;opacity:.7;padding:2px 8px}
.uaf-mini-toast{position:fixed;left:20px;bottom:20px;z-index:${Z + 10};background:#1c2430;color:#fff;
  padding:9px 14px;border-radius:10px;font:12px system-ui,"Noto Sans TC",sans-serif;box-shadow:0 8px 20px rgba(0,0,0,.3);
  max-width:min(420px,70vw);transition:opacity .35s}
.uaf-mini-toast.uaf-out{opacity:0}
@media (prefers-color-scheme: dark){
  .uaf-dlg,.uaf-toast{--uaf-card:#20262f;--uaf-text:#e8edf4;--uaf-soft:rgba(140,160,190,.14);--uaf-br:rgba(150,170,200,.35)}
}`;
    const st = el("style");
    st.id = "uaf-style";
    st.textContent = css + (S.md && S.md.css ? "\n" + S.md.css : "");
    document.head.appendChild(st);
  }

  // ---------- dialog ----------
  function closeDialog() {
    if (!S.dialog) return;
    S.dialog.mask.remove();
    S.dialog = null;
    document.removeEventListener("keydown", onEsc);
  }
  function onEsc(ev) { if (ev.key === "Escape") closeDialog(); }

  function openDialog(item, detail) {
    injectStyle();
    closeDialog();
    const mask = el("div", "uaf-mask");
    const dlg = el("div", "uaf-dlg");
    mask.appendChild(dlg);
    document.body.appendChild(mask);
    S.dialog = { id: item.id, mask };
    document.addEventListener("keydown", onEsc);
    mask.addEventListener("click", (ev) => { if (ev.target === mask) closeDialog(); }); // 關閉≠已知悉
    renderDialog(dlg, item, detail || {});
  }

  function renderDialog(dlg, item, detail) {
    dlg.textContent = "";
    const x = el("button", "uaf-close", "✕");
    x.addEventListener("click", closeDialog);
    dlg.appendChild(x);
    dlg.appendChild(el("span", "uaf-sev " + item.severity, sevLabel(item.severity)));
    dlg.appendChild(el("h3", null, item.title || ""));
    const srcName = item.source || "AI";
    dlg.appendChild(el("div", "uaf-meta",
      `${item.time || ""} ・ 來源 ${srcName} ・ 分類 ${item.category || ""}` +
      (item.dedupe_key ? ` ・ ${item.dedupe_key}` : "")));
    const body = document.createElement("div");
    body.className = "uaf-body";
    renderBody(body, detail.body_md);
    dlg.appendChild(body);

    if ((item.entity_refs || []).length) {
      const chips = el("div", "uaf-chips");
      item.entity_refs.forEach((r) => {
        const st = hass.states[r];
        const c = el("button", "uaf-chip", `${r}${st ? "＝" + st.state : ""}`);
        c.addEventListener("click", () => openMoreInfo(r));
        chips.appendChild(c);
      });
      dlg.appendChild(chips);
    }

    const row = el("div", "uaf-row");
    // actuate（管理員限定；press 時後端會重驗證）
    (item.actions || []).forEach((a) => {
      if (a.kind === "actuate" && S.isAdmin) {
        const b = el("button", "uaf-btn danger", a.label || "執行");
        b.addEventListener("click", () => showActuateConfirm(dlg, item, a, b));
        row.appendChild(b);
      } else if (a.kind === "ack") {
        const b = el("button", "uaf-btn", a.label || "已知悉");
        b.addEventListener("click", async () => {
          await callSvc("acknowledge", { item_id: item.id });
          closeDialog();
        });
        row.appendChild(b);
      } else if (a.kind === "link" && a.url) {
        const b = el("button", "uaf-btn", a.label || "開啟連結");
        b.addEventListener("click", () => window.open(a.url, "_blank", "noopener"));
        row.appendChild(b);
      }
    });
    const snoozeBtn = el("button", "uaf-btn", "延後 1 小時");
    snoozeBtn.addEventListener("click", async () => {
      await callSvc("snooze", { item_id: item.id });
      closeDialog();
    });
    row.appendChild(snoozeBtn);
    dlg.appendChild(row);

    // 回覆 AI（客制指示）
    dlg.appendChild(buildReplyBlock(item));
    // 帶入 AI 對話
    const chatRow = el("div", "uaf-row");
    const chatBtn = el("button", "uaf-btn primary", "💬 帶入 AI 對話");
    chatBtn.addEventListener("click", () => startChat(item));
    chatRow.appendChild(chatBtn);
    dlg.appendChild(chatRow);

    const hist = (detail.history || []).slice(-5);
    if (hist.length) {
      const h = el("div", "uaf-hist", "動作歷史：" + hist.map((h2) => `${h2.time} ${h2.text}`).join("；"));
      dlg.appendChild(h);
    }
  }

  function showActuateConfirm(dlg, item, action, btn) {
    dlg.querySelectorAll(".uaf-confirm").forEach((n) => n.remove());
    const box = el("div", "uaf-confirm");
    box.appendChild(el("div", null, `即將執行：`));
    const code = el("code", null, `${action.service} → ${action.target}`);
    box.appendChild(code);
    box.appendChild(el("div", null, action.confirm_text || ""));
    const row = el("div", "uaf-row");
    const ok = el("button", "uaf-btn danger", "確認執行");
    ok.addEventListener("click", async () => {
      ok.disabled = true;
      try {
        const res = await hass.callWS({ type: "uninus_ai_feed/execute_action", item_id: item.id, action_id: action.id });
        btn.textContent = "✓ 已執行";
        btn.disabled = true;
        toast(`已執行 ${res.service}(${res.target})，記入動作歷史`);
        box.remove();
      } catch (e) {
        toast("執行被拒絕：" + (e && e.message ? e.message : e));
        box.remove();
      }
    });
    const cancel = el("button", "uaf-btn", "取消");
    cancel.addEventListener("click", () => box.remove());
    row.appendChild(ok); row.appendChild(cancel);
    box.appendChild(row);
    btn.parentElement.appendChild(box);
  }

  function buildReplyBlock(item) {
    const wrap = el("div");
    wrap.appendChild(el("div", "uaf-status", "回覆 AI（客制指示）"));
    const ta = el("textarea", "uaf-ta");
    ta.placeholder = "輸入你的指示，例如：幫我把 Z2 灌溉 20 分鐘，兩小時後覆測土壤濕度";
    wrap.appendChild(ta);
    const quick = el("div", "uaf-quick");
    ["查明原因並回報結果", "調整這一區的灌溉計畫", "持續觀察兩小時"].forEach((t) => {
      const b = el("button", "uaf-qc", t);
      b.addEventListener("click", () => { ta.value = t; ta.focus(); });
      quick.appendChild(b);
    });
    wrap.appendChild(quick);
    const row = el("div", "uaf-row");
    const send = el("button", "uaf-btn primary", "交給 AI 處理");
    const status = el("span", "uaf-status", "");
    send.addEventListener("click", async () => {
      const text = ta.value.trim();
      if (!text) { toast("請先輸入指示內容"); return; }
      send.disabled = true;
      status.textContent = "已排隊 — 等待 agent 處理…";
      try {
        await callSvc("request_ai", { prompt: text, item_id: item.id, title: "回覆 AI：" + (item.title || "").slice(0, 30) });
        status.textContent = "已送出（request_ai），結果將以新訊息回報並連結本訊息";
      } catch (e) {
        status.textContent = "送出失敗：" + (e && e.message ? e.message : e);
      } finally { send.disabled = false; }
    });
    row.appendChild(send); row.appendChild(status);
    wrap.appendChild(row);
    return wrap;
  }

  async function startChat(item) {
    try {
      // v0.12.0 面板目標：chat_create 建面板對話（永遠可用、不需 webapp）
      if (S.chatTarget === "panel") {
        const res = await hass.callWS({ type: "uninus_ai_feed/chat_create", item_id: item.id });
        const c = res.chat || {};
        toast(`已帶入 AI 對話面板「${c.title || ""}」${res.seeded ? "" : (res.detail || "")}——請至 AI 對話面板查看`);
        return;
      }
      // v0.12.0 Webapp 目標：start_chat（原有行為）
      const res = await hass.callWS({ type: "uninus_ai_feed/start_chat", item_id: item.id, draft: "" });
      const copied = await copyText(res.context_md || "");
      let msg = `對話 session ${res.session_id}：上下文已${copied ? "複製到剪貼簿" : "準備完成"}`;
      if (res.webapp_url) {
        window.open(res.webapp_url, "_blank", "noopener");
        msg += "，已開啟 Hermes Webapp";
      } else {
        msg += "。請至 Hermes Webapp／對話視窗貼上上下文（或告知 agent session 編號）";
      }
      if (res.detail) msg += " " + res.detail;
      toast(msg);
    } catch (e) {
      toast("帶入對話失敗：" + (e && e.message ? e.message : e));
    }
  }

  // ---------- toasts（warning/info 堆疊） ----------
  function pushToast(item, detail) {
    injectStyle();
    let stack = document.querySelector(".uaf-stack");
    if (!stack) { stack = el("div", "uaf-stack"); document.body.appendChild(stack); }
    while (S.toasts.length >= 3) dismissToast(S.toasts[0], true);
    const t = el("div", "uaf-toast " + item.severity);
    t.appendChild(el("span", "uaf-sev " + item.severity, sevLabel(item.severity)));
    t.appendChild(el("div", "uaf-t", item.title || ""));
    t.appendChild(el("div", "uaf-meta", `${item.time || ""} ・ ${detail && detail.body_md ? mdPlain(detail.body_md).slice(0, 60) : ""}`));
    const x = el("button", "uaf-x", "✕");
    x.addEventListener("click", (ev) => { ev.stopPropagation(); dismissToast(entry); });
    t.appendChild(x);
    const bar = el("div", "uaf-bar");
    t.appendChild(bar);
    const view = el("span", "uaf-more", "檢視");
    view.style.cssText = "cursor:pointer;text-decoration:underline";
    view.addEventListener("click", (ev) => { ev.stopPropagation(); dismissToast(entry, true); openDialog(item, detail); });
    t.appendChild(view);
    const entry = { id: item.id, el: t, timer: null, remain: 12000, item, detail };
    t.addEventListener("click", () => { dismissToast(entry, true); openDialog(item, detail); });
    t.addEventListener("mouseenter", () => pauseToast(entry));
    t.addEventListener("mouseleave", () => resumeToast(entry));
    stack.appendChild(t);
    S.toasts.push(entry);
    startToastTimer(entry);
    updateMoreCount();
  }

  function startToastTimer(entry) {
    const t0 = Date.now();
    entry.startAt = t0;
    entry.timer = setInterval(() => {
      const left = entry.remain - (Date.now() - entry.startAt);
      const bar = entry.el.querySelector(".uaf-bar");
      if (bar) bar.style.width = Math.max(0, (left / 12000) * 100) + "%";
      if (left <= 0) dismissToast(entry, true);
    }, 200);
  }
  function pauseToast(entry) {
    if (!entry.timer) return;
    clearInterval(entry.timer); entry.timer = null;
    entry.remain -= Date.now() - entry.startAt;
  }
  function resumeToast(entry) {
    if (entry.timer || !document.body.contains(entry.el)) return;
    entry.startAt = Date.now();
    entry.timer = setInterval(() => {
      const left = entry.remain - (Date.now() - entry.startAt);
      const bar = entry.el.querySelector(".uaf-bar");
      if (bar) bar.style.width = Math.max(0, (left / 12000) * 100) + "%";
      if (left <= 0) dismissToast(entry, true);
    }, 200);
  }
  function dismissToast(entry, removeEl) {
    const i = S.toasts.indexOf(entry);
    if (i >= 0) S.toasts.splice(i, 1);
    if (entry.timer) clearInterval(entry.timer);
    if (removeEl && entry.el.parentNode) entry.el.remove();
    updateMoreCount();
  }
  function updateMoreCount() {
    const stack = document.querySelector(".uaf-stack");
    if (!stack) return;
    let more = stack.querySelector(".uaf-morecount");
    const hidden = 0; // P1：最多 3 則，超出直接捨棄最舊（與 mockup 的 +N 語意一致）
    if (hidden > 0) {
      if (!more) { more = el("div", "uaf-morecount uaf-more"); stack.appendChild(more); }
      more.textContent = `還有 ${hidden} 則`;
    } else if (more) more.remove();
  }

  // ---------- services / events ----------
  async function callSvc(name, data) {
    return hass.callService("uninus_ai_feed", name, data);
  }

  function routeByPolicy(item, detail) {
    const pol = S.policy["popup_" + item.severity] || S.policy[item.severity] || "off";
    if (pol === "dialog") {
      if (userIsTyping()) { setTimeout(() => { if (!userIsTyping()) openDialog(item, detail); }, 10000); return; }
      openDialog(item, detail);
    } else if (pol === "toast") {
      pushToast(item, detail);
    }
    // off → 只有卡片與鈴鐺
  }

  function userIsTyping() {
    const a = document.activeElement;
    return !!(a && (a.tagName === "INPUT" || a.tagName === "TEXTAREA" || a.isContentEditable));
  }

  async function onEvent(ev) {
    const data = ev && ev.data;
    if (!data || !data.item) return;
    const { op, item, detail } = data;
    try {
      if (op === "posted" || op === "updated") {
        if (S.dialog && S.dialog.id === item.id) {           // 就地更新：重整開中的對話框
          const dlg = S.dialog.mask.querySelector(".uaf-dlg");
          if (dlg) renderDialog(dlg, item, detail || {});
          S.shown.add(item.id + ":" + item.updated_at);
          return;
        }
        const key = item.id + ":" + item.updated_at;
        if (S.shown.has(key)) return;
        S.shown.add(key);
        routeByPolicy(item, detail || {});
      } else if (op === "request_queued" || op === "request_status") {
        const linked = item.linked_item_id;
        if (S.dialog && linked && S.dialog.id === linked) {
          const st = S.dialog.mask.querySelector(".uaf-status");
          if (st) {
            const map = { queued: "已排隊 — 等待 agent 處理…", processing: "處理中 — agent 正在執行…",
                          done: "✓ 已完成，結果已回報進 feed", failed: "✗ 送達失敗，稍後可重試" };
            st.textContent = map[item.status] || item.status;
            st.className = "uaf-status " + (item.status === "done" ? "done" : item.status === "failed" ? "" : "doing");
          }
        }
      }
    } catch (e) { console.warn("[uaf] event error", e); }
  }

  // ---------- boot ----------
  try {
    const snap = await hass.callWS({ type: "uninus_ai_feed/snapshot" });
    if (snap && snap.policy) S.policy = snap.policy;
    S.isAdmin = !!(snap && snap.is_admin);
    S.webappUrl = (snap && snap.hermes_webapp_url) || "";
    S.chatTarget = (snap && snap.ai_chat_target) || "panel";  // v0.12.0
    await loadMarkdown(snap && snap.md_url);
  } catch (e) { console.warn("[uaf] snapshot failed (using defaults)", e); }

  hass.connection.subscribeEvents(onEvent, EV);
  console.info("[uaf] UNiNUS AI Feed 全域通知模組已載入");
})();