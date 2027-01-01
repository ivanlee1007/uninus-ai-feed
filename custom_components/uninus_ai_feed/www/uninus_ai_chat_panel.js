// UNiNUS AI Chat Panel — Lovelace 卡片（方案 2：HA 內建「AI 對話」面板）
// 設計依據：docs/mockups/ai-chat-panel-v0.1.html 與 docs/DESIGN.md §8 方案 2。
// v1：非串流（回應經 chat_done 事件一次回來）；session 清單側邊欄＋聊天視圖＋輸入框。
// 管線：chat_list／chat_create／chat_send WS 指令＋uninus_ai_feed_chat_done 事件。
const CARD_TAG = "uninus-ai-chat-panel";
const CARD_VERSION = "0.5.1";
const EV_CHAT_DONE = "uninus_ai_feed_chat_done";

class UninusAiChatPanel extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._gen = 0;          // render generation guard
    this._subGen = 0;       // subscription generation guard
    this._sessions = [];
    this._activeId = null;
    this._pending = new Set();   // 等待 agent 回應的 session id
    this._draft = "";            // 目前 session 的輸入框文字
    this._isAdmin = false;       // 管理員才可確認執行提議
    this._poll = null;
  }

  setConfig(config) {
    this._config = Object.assign({ title: "AI 對話" }, config);
    if (!this._config.type) this._config.type = "custom:" + CARD_TAG;
    this._render();
  }

  getCardSize() { return 8; }

  static getConfigElement() {
    const d = document.createElement("div");
    // Static literal markup only — no untrusted/dynamic content (XSS-safe).
    d.innerHTML = `<p>UNiNUS AI 對話面板設定：</p>
      <p>title（標題）。完整文件見 GitHub README。</p>`;
    return d;
  }

  static getStubConfig() { return { type: "custom:" + CARD_TAG, title: "AI 對話" }; }

  set hass(hass) {
    const first = !this._hass;
    this._hass = hass;
    if (first) {
      this._subGen += 1;
      const myGen = this._subGen;
      hass.connection.subscribeEvents((ev) => {
        if (myGen !== this._subGen || !this.isConnected) return;
        this._onChatDone(ev);
      }, EV_CHAT_DONE);
      this._poll = setInterval(() => {
        if (this.isConnected && myGen === this._subGen) this._refresh();
      }, 60000);
    }
    this._refresh();
  }

  disconnectedCallback() {
    this._subGen += 1;
    if (this._poll) clearInterval(this._poll);
    this._poll = null;
  }

  // ---------- data ----------
  async _refresh() {
    if (!this._hass) return;
    const gen = ++this._gen;
    try {
      const res = await this._hass.callWS({ type: "uninus_ai_feed/chat_list" });
      if (gen !== this._gen) return; // stale
      this._sessions = res.chats || [];
      this._isAdmin = !!res.is_admin;
      // 最後一封是 assistant 回應 → 清除該 session 的 pending
      for (const id of Array.from(this._pending)) {
        const s = this._sessions.find((x) => x.id === id);
        const msgs = (s && s.messages) || [];
        if (msgs.length && msgs[msgs.length - 1].role === "assistant") {
          this._pending.delete(id);
        }
      }
      if (!this._activeId && this._sessions.length) {
        this._activeId = this._sessions[0].id;
      }
      this._render();
    } catch (e) {
      console.warn("[uaf-chat] refresh failed", e);
    }
  }

  _onChatDone(_ev) {
    // 任何 session 收到回應都重載清單（帶回新的 assistant 訊息）
    this._refresh();
  }

  _activeSession() {
    return this._sessions.find((s) => s.id === this._activeId) || null;
  }

  async _newChat() {
    if (!this._hass) return;
    try {
      const res = await this._hass.callWS({
        type: "uninus_ai_feed/chat_create", title: "",
      });
      if (res && res.chat) {
        this._activeId = res.chat.id;
        this._draft = "";
      }
      await this._refresh();
    } catch (e) {
      console.warn("[uaf-chat] create failed", e);
    }
  }

  async _send() {
    const s = this._activeSession();
    const text = (this._draft || "").trim();
    if (!s || !text || !this._hass) return;
    this._draft = "";
    this._pending.add(s.id);
    try {
      await this._hass.callWS({
        type: "uninus_ai_feed/chat_send", session_id: s.id, message: text,
      });
    } catch (e) {
      this._pending.delete(s.id);
      console.warn("[uaf-chat] send failed", e);
    }
    await this._refresh(); // 重載（含剛送的使用者訊息）；_refresh 內部會 render
  }

  _selectSession(id) {
    this._activeId = id;
    this._draft = "";
    this._render();
  }

  async _resolveProposal(sessionId, proposalId, decision) {
    if (!this._hass) return;
    try {
      await this._hass.callWS({
        type: "uninus_ai_feed/chat_resolve_proposal",
        session_id: sessionId, proposal_id: proposalId, decision,
      });
    } catch (e) {
      console.warn("[uaf-chat] resolve failed", e);
    }
    await this._refresh();
  }

  _proposalCard(s, p) {
    const card = document.createElement("div");
    card.className = "aichat-prop st-" + (p.status || "pending");
    const head = document.createElement("div");
    head.className = "aichat-prop-head";
    head.textContent = "⚡ 設備操作提議";
    const label = document.createElement("div");
    label.className = "aichat-prop-label";
    label.textContent = p.label || "";
    const detail = document.createElement("div");
    detail.className = "aichat-prop-detail";
    detail.textContent = p.service + " → " + p.target + (p.reason ? "（" + p.reason + "）" : "");
    card.appendChild(head);
    card.appendChild(label);
    card.appendChild(detail);
    if (p.status === "pending") {
      if (this._isAdmin) {
        const btns = document.createElement("div");
        btns.className = "aichat-prop-btns";
        const ok = document.createElement("button");
        ok.className = "aichat-prop-ok";
        ok.textContent = "確認執行";
        ok.addEventListener("click", () => this._resolveProposal(s.id, p.id, "confirm"));
        const no = document.createElement("button");
        no.className = "aichat-prop-no";
        no.textContent = "拒絕";
        no.addEventListener("click", () => this._resolveProposal(s.id, p.id, "reject"));
        btns.appendChild(ok);
        btns.appendChild(no);
        card.appendChild(btns);
      } else {
        const note = document.createElement("div");
        note.className = "aichat-prop-note";
        note.textContent = "管理員限定：只有管理員可確認執行";
        card.appendChild(note);
      }
    } else {
      const st = document.createElement("div");
      st.className = "aichat-prop-status";
      const map = { executed: "✓ 已執行", rejected: "✗ 已拒絕", failed: "✗ 執行失敗" };
      st.textContent = map[p.status] || p.status;
      card.appendChild(st);
    }
    return card;
  }

  // ---------- render ----------
  _render() {
    const root = this.shadowRoot;
    if (!root) return;
    root.textContent = "";
    this._injectStyle();

    const wrap = document.createElement("div");
    wrap.className = "aichat";

    // 頂部列
    const head = document.createElement("div");
    head.className = "aichat-head";
    const title = document.createElement("div");
    title.className = "aichat-title";
    title.textContent = (this._config && this._config.title) || "AI 對話";
    const newBtn = document.createElement("button");
    newBtn.className = "aichat-new";
    newBtn.textContent = "＋ 新對話";
    newBtn.addEventListener("click", () => this._newChat());
    head.appendChild(title);
    head.appendChild(newBtn);
    wrap.appendChild(head);

    // 身體：側邊欄＋聊天視圖
    const body = document.createElement("div");
    body.className = "aichat-body";

    // 側邊欄：session 清單
    const sidebar = document.createElement("div");
    sidebar.className = "aichat-sessions";
    if (!this._sessions.length) {
      const empty = document.createElement("div");
      empty.className = "aichat-empty";
      empty.textContent = "還沒有對話——點「＋ 新對話」開始";
      sidebar.appendChild(empty);
    }
    for (const s of this._sessions) {
      const item = document.createElement("div");
      item.className = "aichat-session" + (s.id === this._activeId ? " active" : "");
      const t = document.createElement("div");
      t.className = "aichat-session-title";
      t.textContent = s.title || "新對話";
      const p = document.createElement("div");
      p.className = "aichat-session-preview";
      p.textContent = s.preview || ((s.messages && s.messages.length) ? "（有訊息）" : "");
      const time = document.createElement("div");
      time.className = "aichat-session-time";
      time.textContent = String(s.updated_at || "").slice(5, 16).replace("T", " ");
      item.appendChild(t);
      item.appendChild(p);
      item.appendChild(time);
      item.addEventListener("click", () => this._selectSession(s.id));
      sidebar.appendChild(item);
    }
    body.appendChild(sidebar);

    // 聊天視圖
    const chat = document.createElement("div");
    chat.className = "aichat-chat";
    const s = this._activeSession();
    if (s) {
      const ch = document.createElement("div");
      ch.className = "aichat-chat-head";
      ch.textContent = s.title || "新對話";
      chat.appendChild(ch);

      const msgs = document.createElement("div");
      msgs.className = "aichat-messages";
      const list = s.messages || [];
      if (!list.length) {
        const em = document.createElement("div");
        em.className = "aichat-empty";
        em.textContent = "開始跟農場助理對話吧";
        msgs.appendChild(em);
      }
      for (const m of list) {
        const row = document.createElement("div");
        row.className = "aichat-msg " + (m.role === "user" ? "user" : "ai");
        const bubble = document.createElement("div");
        bubble.className = "aichat-bubble";
        bubble.textContent = m.content || "";  // textContent — XSS-safe
        row.appendChild(bubble);
        msgs.appendChild(row);
      }
      if (this._pending.has(s.id)) {
        const row = document.createElement("div");
        row.className = "aichat-msg ai";
        const bubble = document.createElement("div");
        bubble.className = "aichat-bubble thinking";
        bubble.textContent = "農場助理正在思考…";
        row.appendChild(bubble);
        msgs.appendChild(row);
      }
      // 確認模式：agent 提議的設備操作 → 提議卡＋確認／拒絕（管理員限定）
      for (const p of (s.proposals || [])) {
        msgs.appendChild(this._proposalCard(s, p));
      }
      chat.appendChild(msgs);

      // 輸入框
      const comp = document.createElement("div");
      comp.className = "aichat-composer";
      const ta = document.createElement("textarea");
      ta.className = "aichat-ta";
      ta.placeholder = "輸入訊息…（Enter 送出、Shift+Enter 換行）";
      ta.value = this._draft;
      ta.addEventListener("input", () => { this._draft = ta.value; });
      ta.addEventListener("keydown", (ev) => {
        if (ev.key === "Enter" && !ev.shiftKey) { ev.preventDefault(); this._send(); }
      });
      const send = document.createElement("button");
      send.className = "aichat-send";
      send.textContent = "送出";
      send.addEventListener("click", () => this._send());
      comp.appendChild(ta);
      comp.appendChild(send);
      chat.appendChild(comp);
    } else {
      const em = document.createElement("div");
      em.className = "aichat-empty";
      em.textContent = "點「＋ 新對話」或從左側選一個對話";
      chat.appendChild(em);
    }
    body.appendChild(chat);
    wrap.appendChild(body);
    root.appendChild(wrap);

    // 捲到最底（最新訊息）
    const msgsEl = root.querySelector(".aichat-messages");
    if (msgsEl) msgsEl.scrollTop = msgsEl.scrollHeight;
  }

  _injectStyle() {
    if (this.shadowRoot.querySelector("style")) return;
    const st = document.createElement("style");
    st.textContent = `
:host{display:block;height:100%}
.aichat{--br:rgba(120,140,170,.35);--soft:rgba(120,140,170,.1);
  display:flex;flex-direction:column;height:100%;min-height:600px;
  background:var(--card-background-color,#fff);color:var(--primary-text-color,#1c2430);
  border-radius:var(--card-border-radius,12px);box-shadow:var(--card-box-shadow,0 2px 8px rgba(0,0,0,.12));
  overflow:hidden;font:13px/1.55 system-ui,-apple-system,"Segoe UI","Noto Sans TC",sans-serif}
.aichat-head{display:flex;align-items:center;justify-content:space-between;gap:10px;
  padding:12px 16px;border-bottom:1px solid var(--br);flex:none}
.aichat-title{font-size:15px;font-weight:700}
.aichat-new{padding:6px 14px;border-radius:999px;border:1px solid var(--primary-color,#058946);
  background:var(--primary-color,#058946);color:#fff;font-size:12.5px;font-weight:600;cursor:pointer}
.aichat-new:hover{opacity:.9}
.aichat-body{display:flex;flex:1;min-height:0}
.aichat-sessions{width:260px;flex:0 0 260px;border-right:1px solid var(--br);overflow-y:auto;background:var(--soft)}
.aichat-session{padding:11px 14px;border-bottom:1px solid var(--br);cursor:pointer}
.aichat-session:hover{background:var(--card-background-color,#fff)}
.aichat-session.active{background:var(--card-background-color,#fff);box-shadow:inset 3px 0 0 var(--primary-color,#058946)}
.aichat-session-title{font-size:13px;font-weight:600;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.aichat-session-preview{font-size:11.5px;opacity:.7;margin-top:3px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.aichat-session-time{font-size:10.5px;opacity:.5;margin-top:3px}
.aichat-chat{flex:1;display:flex;flex-direction:column;min-width:0}
.aichat-chat-head{padding:11px 16px;border-bottom:1px solid var(--br);font-size:14px;font-weight:700;flex:none}
.aichat-messages{flex:1;overflow-y:auto;padding:16px;display:flex;flex-direction:column;gap:12px}
.aichat-msg{display:flex;max-width:85%}
.aichat-msg.user{align-self:flex-end}
.aichat-msg.ai{align-self:flex-start}
.aichat-bubble{border-radius:13px;padding:9px 13px;font-size:12.5px;line-height:1.6;
  white-space:pre-wrap;word-break:break-word}
.aichat-msg.user .aichat-bubble{background:var(--primary-color,#058946);color:#fff;border-bottom-right-radius:4px}
.aichat-msg.ai .aichat-bubble{background:var(--soft);border-bottom-left-radius:4px}
.aichat-bubble.thinking{opacity:.7;font-style:italic}
.aichat-composer{display:flex;gap:9px;align-items:flex-end;border-top:1px solid var(--br);padding:12px 16px;flex:none}
.aichat-ta{flex:1;resize:none;border:1px solid var(--br);background:var(--soft);color:inherit;
  border-radius:11px;padding:9px 12px;font:inherit;font-size:12.5px;min-height:40px;max-height:120px}
.aichat-ta:focus{outline:none;border-color:var(--primary-color,#058946)}
.aichat-send{border:1px solid var(--primary-color,#058946);background:var(--primary-color,#058946);color:#fff;
  border-radius:10px;padding:9px 16px;font-size:12.5px;font-weight:600;cursor:pointer;flex:0 0 auto}
.aichat-send:hover{opacity:.9}
.aichat-empty{padding:24px 12px;text-align:center;opacity:.6}
.aichat-prop{align-self:stretch;border:1px solid var(--br);border-left:3px solid var(--primary-color,#058946);
  border-radius:11px;padding:10px 13px;background:var(--soft);max-width:100%}
.aichat-prop.st-executed{border-left-color:#2e7d32}
.aichat-prop.st-rejected,.aichat-prop.st-failed{border-left-color:#9e9e9e;opacity:.75}
.aichat-prop-head{font-size:11px;font-weight:700;letter-spacing:.3px;opacity:.75}
.aichat-prop-label{font-size:13px;font-weight:600;margin-top:3px}
.aichat-prop-detail{font-size:11.5px;opacity:.75;margin-top:2px;word-break:break-word}
.aichat-prop-btns{display:flex;gap:8px;margin-top:9px}
.aichat-prop-ok{border:1px solid var(--primary-color,#058946);background:var(--primary-color,#058946);color:#fff;
  border-radius:9px;padding:6px 14px;font-size:12px;font-weight:600;cursor:pointer}
.aichat-prop-ok:hover{opacity:.9}
.aichat-prop-no{border:1px solid var(--br);background:transparent;color:inherit;
  border-radius:9px;padding:6px 14px;font-size:12px;cursor:pointer}
.aichat-prop-no:hover{background:var(--soft)}
.aichat-prop-note{font-size:11px;opacity:.6;margin-top:7px}
.aichat-prop-status{font-size:11.5px;font-weight:600;margin-top:7px;opacity:.8}
@media (max-width:640px){
  .aichat-sessions{width:120px;flex:0 0 120px}
  .aichat-session-preview,.aichat-session-time{display:none}
}`;
    this.shadowRoot.appendChild(st);
  }
}

if (!customElements.get(CARD_TAG)) customElements.define(CARD_TAG, UninusAiChatPanel);
window.customCards = window.customCards || [];
if (!window.customCards.some((c) => c.type === CARD_TAG)) {
  window.customCards.push({
    type: CARD_TAG,
    name: "UNiNUS AI Chat Panel",
    description: "HA 內建 AI 對話面板：session 清單＋聊天視圖",
    preview: false,
  });
}