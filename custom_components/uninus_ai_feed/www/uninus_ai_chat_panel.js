// UNiNUS AI Chat Panel — Lovelace 卡片（方案 2：HA 內建「AI 對話」面板）
// 設計依據：docs/mockups/ai-chat-panel-v0.1.html 與 docs/DESIGN.md §8 方案 2。
// v1：非串流（回應經 chat_done 事件一次回來）；session 清單側邊欄＋聊天視圖＋輸入框。
// 管線：chat_list／chat_create／chat_send WS 指令＋uninus_ai_feed_chat_done 事件。
// v0.6.0：host 改固定高度（sections 檢視父層 auto 會使 height:100% 失效
// → 卡片無限長高）；重渲染保留捲動位置／輸入焦點（僅黏底時跟底）；hass 更新去抖；
// 側欄寬度可拖曳（180–520px、localStorage 持久、雙擊重設、方向鍵微調）。
// v0.6.1：非黏底重渲染恢復原捲動像素位置。
// v0.7.0：視覺升級（使用者核准 docs/mockups/ai-chat-panel-v0.2.html）——頁首品牌
// 圖示＋狀態副標、訊息頭像＋時間戳、動態思考指示、提議卡狀態膠囊＋等寬碼框＋
// ≥44px 觸控按鈕（決策 F）＋結案處理人／時間、session 相對時間、卡片化選取態。
// v0.7.1：首刷瞬態失敗（視圖切換期間 WS 短暫中斷）→3s 一次性重試，不再卡舊狀態
// 到輪詢週期；hass 到達前副標顯示「載入中…」而非「離線」。
// v0.8.0：session 刪除（管理員限定）——兩段式內聯確認（✕→確認刪除／取消），
// 走 chat_delete WS 指令；刪除當前 session 後回到空狀態由 _refresh 重選。
// v0.9.0：SSE 串流——chat_chunk 事件（累計值、節流）增量渲染氣泡；chat_done
// 仍為權威結案（整棵刷新＋持久化）；串流氣泡跟底僅在已黏底時（不拉走歷史閱讀）。
// v0.9.1：空累積不發事件／不動 DOM——思考期不再提前換成空氣泡（實機實測
// agent 思考期可達 5s＋，空氣泡會被誤判凍結）。
// v0.10.0：確認模式細化——提議過期膠囊（已過期、無按鈕）、只提議模式副標。
const CARD_TAG = "uninus-ai-chat-panel";
const CARD_VERSION = "0.12.5";
const EV_CHAT_DONE = "uninus_ai_feed_chat_done";
const EV_CHAT_CHUNK = "uninus_ai_feed_chat_chunk";
const EV_CHAT_CREATED = "uninus_ai_feed_chat_created";  // v0.12.1
// 提議狀態膠囊（文字、樣式類名）
const PROP_CHIP = {
  pending: ["待確認", "pending"],
  executed: ["✓ 已執行", "executed"],
  rejected: ["✗ 已拒絕", "rejected"],
  failed: ["✗ 執行失敗", "failed"],
  expired: ["已過期", "expired"],
};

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
    this._farms = [];            // 農場清單（v0.11.0 多農場綁定）
    this._farmNames = {};        // farm_id → 名稱 lookup
    this._newChatFarm = "";      // v0.11.1 新對話綁定的農場（""＝未綁定／全域上下文）
    this._sessionFarm = null;    // v0.11.2 session 清單農場過濾（null＝全部）
    this._proposeOnly = false;   // 只提議模式（chat_list 回應；副標顯示）
    this._poll = null;
    this._hassT = null;          // hass 更新去抖計時器
    this._scrollBottom = false;  // 下一次 render 強制捲底（使用者動作觸發）
    this._dragging = false;      // 側欄拖曳中（阻止整棵重建）
    this._renderPending = false;
    this._sidebarW = 260;        // 側欄寬度（px，持久化）
    this._retryT = null;         // 首刷失敗一次性重試計時器
    // v0.12.4：選取保護——sections 檢視外層為 user-select:none，:host 以 text
    // 覆寫；mousedown→click 位移 >6px 視為選取拖曳，攔截 click 避免誤觸
    // 切換 session 重建清掉進行中的選取。
    this._lastRaw = null;        // 前次 _refresh 回應指紋（相同則跳過重建）
    this._downXY = null;
    this._onDownCap = (ev) => { this._downXY = [ev.clientX, ev.clientY]; };
    this._onClickCap = (ev) => {
      const d = this._downXY;
      this._downXY = null;
      if (!d) return;
      const dx = ev.clientX - d[0];
      const dy = ev.clientY - d[1];
      if (dx * dx + dy * dy > 36) {   // >6px＝選取拖曳，非 click
        ev.stopPropagation();
        ev.preventDefault();
      }
    };
    this.addEventListener("mousedown", this._onDownCap, true);
    this.addEventListener("click", this._onClickCap, true);
    try {
      const w = parseInt(localStorage.getItem("uaf_chat_sidebar_w"), 10);
      if (w >= 180 && w <= 520) this._sidebarW = w;
    } catch (e) { /* 私密模式等：用預設寬 */ }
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
      hass.connection.subscribeEvents((ev) => {
        if (myGen !== this._subGen || !this.isConnected) return;
        this._onChatChunk(ev);
      }, EV_CHAT_CHUNK);
      hass.connection.subscribeEvents((ev) => {
        if (myGen !== this._subGen || !this.isConnected) return;
        this._onChatCreated(ev);
      }, EV_CHAT_CREATED);
      this._poll = setInterval(() => {
        if (this.isConnected && myGen === this._subGen) this._refresh();
      }, 60000);
      this._refresh();
      return;
    }
    // 後續 hass 更新：去抖。本面板不讀實體狀態，每次狀態變化都立即整棵
    // 重渲染只會打斷打字與捲動；400ms 內多次更新合併成一次刷新。
    if (this._hassT) clearTimeout(this._hassT);
    this._hassT = setTimeout(() => {
      this._hassT = null;
      if (this.isConnected) this._refresh();
    }, 400);
  }

  disconnectedCallback() {
    this._subGen += 1;
    if (this._poll) clearInterval(this._poll);
    this._poll = null;
    if (this._hassT) clearTimeout(this._hassT);
    this._hassT = null;
    if (this._retryT) clearTimeout(this._retryT);
    this._retryT = null;
    this.removeEventListener("mousedown", this._onDownCap, true);
    this.removeEventListener("click", this._onClickCap, true);
  }

  // ---------- 時間格式 ----------
  // ISO（含時區偏移）→ HH:MM；不合格式回空字串（不顯示勝過顯示垃圾）
  _fmtHM(iso) {
    const m = String(iso || "").slice(11, 16);
    return /^\d{2}:\d{2}$/.test(m) ? m : "";
  }

  // ISO → 相對時間（剛剛／N 分鐘前／N 小時前／N 天前／MM-DD）
  _fmtRel(iso) {
    if (!iso) return "";
    const t = new Date(iso);
    if (isNaN(t.getTime())) return String(iso).slice(5, 16).replace("T", " ");
    const d = (Date.now() - t.getTime()) / 1000;
    if (d < 60) return "剛剛";
    if (d < 3600) return Math.floor(d / 60) + " 分鐘前";
    if (d < 86400) return Math.floor(d / 3600) + " 小時前";
    if (d < 604800) return Math.floor(d / 86400) + " 天前";
    return String(iso).slice(5, 10);
  }

  // ---------- data ----------
  async _refresh() {
    if (!this._hass) return;
    const gen = ++this._gen;
    try {
      const res = await this._hass.callWS({ type: "uninus_ai_feed/chat_list" });
      if (gen !== this._gen) return; // stale
      // v0.12.4：變更檢測——chat_list 回應相同即跳過重建。hass 狀態變化
      // （400ms 去抖刷新）與輪詢否則會不斷清掉進行中的選取。
      // server_time 每次呼叫都變——排除在指紋外，否則變更檢測永不命中
      const raw = JSON.stringify(res, (k, v) => (k === "server_time" ? undefined : v));
      if (raw === this._lastRaw) return;
      this._lastRaw = raw;
      this._sessions = res.chats || [];
      this._isAdmin = !!res.is_admin;
      this._proposeOnly = !!res.propose_only;
      this._farms = res.farms || [];  // v0.11.0 多農場綁定
      this._farmNames = {};
      this._farms.forEach((f) => { this._farmNames[f.farm_id] = f.name; });
      if (this._sessionFarm && !this._farmNames[this._sessionFarm]) this._sessionFarm = null;  // v0.11.2 農場被刪→回全部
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
      // 瞬態失敗（視圖切換期間 WS 短暫中斷等）：一次性延遲重試——實測首刷失敗
      // 會讓面板停在離線／空狀態直到下個輪詢週期（最長 60s）。
      if (!this._retryT && this.isConnected) {
        this._retryT = setTimeout(() => {
          this._retryT = null;
          if (this.isConnected) this._refresh();
        }, 3000);
      }
    }
  }

  _onChatDone(_ev) {
    // 任何 session 收到回應都重載清單（帶回新的 assistant 訊息）
    this._refresh();
  }

  _onChatCreated(ev) {
    // v0.12.1：feed 卡「帶入 AI 對話」建立了面板對話→立即選取＋重載（不等 60s 輪詢）
    const id = ev && ev.data && ev.data.chat_id;
    if (id) {
      this._activeId = id;
      this._draft = "";
      this._scrollBottom = true;
    }
    this._refresh();
  }

  // v0.9.0：串流累計文字——增量渲染（只處理目前 session；chat_done 仍為權威
  // 結案：整棵刷新＋持久化，串流 bubble 為過渡態）
  _onChatChunk(_ev) {
    const d = _ev && _ev.data;
    if (!d || d.session_id !== this._activeId) return;
    if (!d.text) return;  // v0.9.1：空累積不動 DOM（思考氣泡留到有字再換）
    const root = this.shadowRoot;
    const msgs = root && root.querySelector(".aichat-messages");
    if (!msgs) return;
    let row = msgs.querySelector(".aichat-msg.ai.streaming");
    if (!row) {
      // 首塊到達：移除思考 bubble、建串流 bubble
      const think = msgs.querySelector(".aichat-bubble.typing");
      if (think && think.parentElement) think.parentElement.remove();
      row = document.createElement("div");
      row.className = "aichat-msg ai streaming";
      const ava = document.createElement("div");
      ava.className = "aichat-ava";
      ava.textContent = "🌿";
      const bubble = document.createElement("div");
      bubble.className = "aichat-bubble";
      row.appendChild(ava);
      row.appendChild(bubble);
      msgs.appendChild(row);
    }
    const bubble = row.querySelector(".aichat-bubble");
    if (bubble) bubble.textContent = d.text;  // textContent — XSS-safe
    // 跟底：僅在已黏底或使用者動作時（不拉走歷史閱讀）
    const stick = msgs.scrollHeight - msgs.scrollTop - msgs.clientHeight < 60;
    if (stick || this._scrollBottom) msgs.scrollTop = msgs.scrollHeight;
  }

  _activeSession() {
    return this._sessions.find((s) => s.id === this._activeId) || null;
  }

  async _newChat() {
    if (!this._hass) return;
    try {
      const msg = { type: "uninus_ai_feed/chat_create", title: "" };
      if (this._newChatFarm) msg.farm_id = this._newChatFarm;  // v0.11.1 綁定農場
      const res = await this._hass.callWS(msg);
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
    this._scrollBottom = true; // 送出後：讓自己的訊息與後續回應留在視野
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
    this._scrollBottom = true; // 換對話→直接看最新訊息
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

  // v0.8.0：刪除 session（管理員限定；兩段確認由 UI 端把關，後端再驗一次 admin）
  async _deleteSession(id) {
    if (!this._hass) return;
    try {
      await this._hass.callWS({
        type: "uninus_ai_feed/chat_delete", session_id: id,
      });
      if (this._activeId === id) this._activeId = null;
    } catch (e) {
      console.warn("[uaf-chat] delete failed", e);
    }
    await this._refresh(); // _activeId 為空時 _refresh 會重選第一個 session
  }

  _proposalCard(s, p) {
    const status = p.status || "pending";
    const card = document.createElement("div");
    card.className = "aichat-prop st-" + status;
    // 頂列：圖示＋標題＋狀態膠囊
    const top = document.createElement("div");
    top.className = "aichat-prop-top";
    const ico = document.createElement("span");
    ico.className = "aichat-prop-ico";
    ico.textContent = "⚡";
    const head = document.createElement("b");
    head.className = "aichat-prop-head";
    head.textContent = "設備操作提議";
    const chip = document.createElement("span");
    const chipDef = PROP_CHIP[status] || [status, "rejected"];
    chip.className = "aichat-chip " + chipDef[1];
    chip.textContent = chipDef[0];
    top.appendChild(ico);
    top.appendChild(head);
    top.appendChild(chip);
    card.appendChild(top);
    // 標稱＋明細（服務／實體用等寬碼框）
    const label = document.createElement("div");
    label.className = "aichat-prop-label";
    label.textContent = p.label || "";
    card.appendChild(label);
    const detail = document.createElement("div");
    detail.className = "aichat-prop-detail";
    const code1 = document.createElement("code");
    code1.textContent = p.service || "";
    const arrow = document.createTextNode(" → ");
    const code2 = document.createElement("code");
    code2.textContent = p.target || "";
    detail.appendChild(code1);
    detail.appendChild(arrow);
    detail.appendChild(code2);
    if (p.reason) {
      detail.appendChild(document.createTextNode("（" + p.reason + "）"));
    }
    card.appendChild(detail);
    if (status === "pending") {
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
      // 結案：處理人＋時間（actor／resolved_at 由後端 storage 記錄）
      // v0.10.2：動詞依狀態精確（expired 顯示「自動過期」而非誤導的「拒絕」）
      const VERBS = { executed: "確認", rejected: "拒絕",
                      failed: "失敗", expired: "自動過期" };
      const verb = VERBS[status] || "處理";
      const st = document.createElement("div");
      st.className = "aichat-prop-status";
      const who = p.actor || "—";
      const when = this._fmtHM(p.resolved_at);
      st.textContent = "由 " + who + (when ? " 於 " + when : "") + " " + verb;
      card.appendChild(st);
      if (p.result) {
        const rs = document.createElement("div");
        rs.className = "aichat-prop-result";
        rs.textContent = p.result;  // textContent — XSS-safe
        card.appendChild(rs);
      }
    }
    return card;
  }

  // 訊息列：頭像＋氣泡＋時間戳（v0.7.0）
  _msgRow(role, content, iso) {
    const row = document.createElement("div");
    row.className = "aichat-msg " + (role === "user" ? "user" : "ai");
    const ava = document.createElement("div");
    ava.className = "aichat-ava";
    ava.textContent = role === "user" ? "我" : "🌿";
    const col = document.createElement("div");
    col.className = "aichat-col";
    const bubble = document.createElement("div");
    bubble.className = "aichat-bubble";
    bubble.textContent = content || "";  // textContent — XSS-safe
    col.appendChild(bubble);
    const hm = this._fmtHM(iso);
    if (hm) {
      const stamp = document.createElement("div");
      stamp.className = "aichat-stamp";
      stamp.textContent = hm;
      col.appendChild(stamp);
    }
    row.appendChild(ava);
    row.appendChild(col);
    return row;
  }

  // ---------- render ----------
  _render() {
    const root = this.shadowRoot;
    if (!root) return;
    // 側欄拖曳中：不整棵重建（pointer capture 會遺失），延到拖曳結束再補渲染
    if (this._dragging) { this._renderPending = true; return; }
    // 重建前記錄：捲動黏底狀態與像素位置、側欄捲動位置、輸入框焦點與 caret——
    // 全取代式重渲染不得偷走使用者的捲動位置或打斷打字。
    const oldMsgs = root.querySelector(".aichat-messages");
    const oldSess = root.querySelector(".aichat-sessions");
    const stick = !oldMsgs ||
      oldMsgs.scrollHeight - oldMsgs.scrollTop - oldMsgs.clientHeight < 60;
    const msgsTop = oldMsgs ? oldMsgs.scrollTop : 0;
    const sessTop = oldSess ? oldSess.scrollTop : 0;
    const act = root.activeElement;
    const hadFocus = !!(act && act.classList && act.classList.contains("aichat-ta"));
    const caretS = hadFocus ? act.selectionStart : 0;
    const caretE = hadFocus ? act.selectionEnd : 0;
    root.textContent = "";
    this._injectStyle();

    const wrap = document.createElement("div");
    wrap.className = "aichat";

    // 頁首：品牌圖示＋標題＋狀態副標（連線、對話數）
    const head = document.createElement("div");
    head.className = "aichat-head";
    const logo = document.createElement("div");
    logo.className = "aichat-logo";
    logo.textContent = "🌿";
    const ht = document.createElement("div");
    ht.className = "aichat-ht";
    const title = document.createElement("b");
    title.className = "aichat-title";
    title.textContent = (this._config && this._config.title) || "AI 對話";
    const sub = document.createElement("span");
    sub.className = "aichat-sub";
    const dot = document.createElement("i");
    const hasHass = !!this._hass;
    const online = hasHass && !!(this._hass.connection && this._hass.connection.connected);
    dot.className = "aichat-dot " + (online ? "on" : "off");
    const stateTxt = !hasHass ? "載入中…" : (online ? "已連線" : "離線");
    sub.appendChild(dot);
    sub.appendChild(document.createTextNode(
      stateTxt +
      (this._proposeOnly ? "・只提議" : "") +
      (this._sessions.length ? "・" + this._sessions.length + " 個對話" : "")));
    ht.appendChild(title);
    ht.appendChild(sub);
    const spacer = document.createElement("div");
    spacer.className = "aichat-spacer";
    const newBtn = document.createElement("button");
    newBtn.className = "aichat-new";
    newBtn.textContent = "＋ 新對話";
    newBtn.addEventListener("click", () => this._newChat());
    head.appendChild(logo);
    head.appendChild(ht);
    head.appendChild(spacer);
    if (this._farms.length) {  // v0.11.1 新對話農場選擇器
      const farmSel = document.createElement("select");
      farmSel.className = "aichat-farm-sel";
      const optNone = document.createElement("option");
      optNone.value = "";
      optNone.textContent = "🌾 未綁定（全域上下文）";
      farmSel.appendChild(optNone);
      this._farms.forEach((f) => {
        const o = document.createElement("option");
        o.value = f.farm_id;
        o.textContent = "🌾" + f.name;
        farmSel.appendChild(o);
       });
      farmSel.value = this._newChatFarm || "";
      farmSel.addEventListener("change", () => { this._newChatFarm = farmSel.value; });
      head.appendChild(farmSel);
    }
    head.appendChild(newBtn);
    wrap.appendChild(head);

    // 身體：側邊欄＋聊天視圖
    const body = document.createElement("div");
    body.className = "aichat-body";

    // 側欄：session 清單（卡片化項目＋相對時間）
    const sidebar = document.createElement("div");
    sidebar.className = "aichat-sessions";
    // 寬度：拖曳結果以 inline 優先；窄屏（≤640px）交由 CSS 固定 120px
    const narrow = !!(window.matchMedia &&
      window.matchMedia("(max-width:640px)").matches);
    if (!narrow) {
      sidebar.style.width = this._sidebarW + "px";
      sidebar.style.flexBasis = this._sidebarW + "px";
    }
    // v0.11.2：session 農場過濾 chip（全部＋各農場，點擊收窄清單；與 feed 卡對齊）
    const shownSessions = this._sessionFarm
      ? this._sessions.filter((s) => s.farm_id === this._sessionFarm)
      : this._sessions;
    if (this._farms.length) {
      const chipRow = document.createElement("div");
      chipRow.className = "aichat-farm-chips";
      const mkChip = (label, active, fn) => {
        const ch = document.createElement("button");
        ch.className = "aichat-farm-chip" + (active ? " on" : "");
        ch.textContent = label;
        ch.addEventListener("click", fn);
        return ch;
      };
      chipRow.appendChild(mkChip("全部", !this._sessionFarm,
        () => { this._sessionFarm = null; this._render(); }));
      this._farms.forEach((f) => {
        chipRow.appendChild(mkChip("🌾" + f.name, this._sessionFarm === f.farm_id,
          () => { this._sessionFarm = this._sessionFarm === f.farm_id ? null : f.farm_id; this._render(); }));
      });
      sidebar.appendChild(chipRow);
    }
    if (!shownSessions.length) {
      const empty = document.createElement("div");
      empty.className = "aichat-empty";
      empty.textContent = this._sessionFarm
        ? "這個農場還沒有對話"
        : "還沒有對話——點「＋ 新對話」開始";
      sidebar.appendChild(empty);
    }
    for (const s of shownSessions) {
      const item = document.createElement("div");
      item.className = "aichat-session" + (s.id === this._activeId ? " active" : "");
      const t = document.createElement("div");
      t.className = "aichat-session-title";
      const fname = this._farmNames[s.farm_id];  // v0.11.0 農場標籤
      t.textContent = (fname ? "🌾" + fname + "・" : "") + (s.title || "新對話");
      const p = document.createElement("div");
      p.className = "aichat-session-preview";
      p.textContent = s.preview || ((s.messages && s.messages.length) ? "（有訊息）" : "");
      const time = document.createElement("div");
      time.className = "aichat-session-time";
      time.textContent = this._fmtRel(s.updated_at);
      item.appendChild(t);
      item.appendChild(p);
      item.appendChild(time);
      item.addEventListener("click", () => this._selectSession(s.id));
      // v0.8.0：管理員可見刪除鍵——兩段式內聯確認（破壞性操作留在情境內）
      if (this._isAdmin) {
        const del = document.createElement("button");
        del.className = "aichat-del";
        del.textContent = "✕";
        del.title = "刪除對話";
        del.addEventListener("click", (ev) => {
          ev.stopPropagation(); // 不觸發選取 session
          const box = document.createElement("div");
          box.className = "aichat-del-confirm";
          const q = document.createElement("span");
          q.className = "aichat-del-q";
          q.textContent = "刪除這個對話？";
          const yes = document.createElement("button");
          yes.className = "aichat-del-yes";
          yes.textContent = "確認刪除";
          yes.addEventListener("click", (ev2) => {
            ev2.stopPropagation();
            this._deleteSession(s.id);
          });
          const no = document.createElement("button");
          no.className = "aichat-del-no";
          no.textContent = "取消";
          no.addEventListener("click", (ev2) => {
            ev2.stopPropagation();
            this._render(); // 重繪還原 ✕ 鍵
          });
          box.appendChild(q);
          box.appendChild(yes);
          box.appendChild(no);
          item.replaceChildren(box);
        });
        item.appendChild(del);
      }
      sidebar.appendChild(item);
    }
    body.appendChild(sidebar);

    // 拖曳分隔：調整側欄寬度（雙擊重設、方向鍵微調、寬度持久化）
    const resizer = document.createElement("div");
    resizer.className = "aichat-resizer";
    resizer.setAttribute("role", "separator");
    resizer.setAttribute("aria-orientation", "vertical");
    resizer.setAttribute("aria-label", "拖曳調整側欄寬度");
    resizer.tabIndex = 0;
    this._attachResize(resizer, sidebar, body, wrap);
    body.appendChild(resizer);

    // 聊天視圖
    const chat = document.createElement("div");
    chat.className = "aichat-chat";
    const s = this._activeSession();
    if (s) {
      const ch = document.createElement("div");
      ch.className = "aichat-chat-head";
      const chTitle = document.createElement("b");
      chTitle.textContent = s.title || "新對話";
      ch.appendChild(chTitle);
      const nMsgs = (s.messages || []).length;
      if (nMsgs) {
        const chCount = document.createElement("span");
        chCount.className = "aichat-chat-count";
        chCount.textContent = nMsgs + " 則訊息";
        ch.appendChild(chCount);
      }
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
        msgs.appendChild(this._msgRow(m.role, m.content, m.ts));
      }
      if (this._pending.has(s.id)) {
        // 思考中：動態三段點指示
        const row = document.createElement("div");
        row.className = "aichat-msg ai";
        const ava = document.createElement("div");
        ava.className = "aichat-ava";
        ava.textContent = "🌿";
        const bubble = document.createElement("div");
        bubble.className = "aichat-bubble typing";
        for (let i = 0; i < 3; i++) bubble.appendChild(document.createElement("i"));
        const tl = document.createElement("span");
        tl.className = "aichat-typing-label";
        tl.textContent = "農場助理正在思考…";
        bubble.appendChild(tl);
        row.appendChild(ava);
        row.appendChild(bubble);
        msgs.appendChild(row);
      }
      // 確認模式：agent 提議的設備操作 → 提議卡＋確認／拒絕（管理員限定）
      for (const p of (s.proposals || [])) {
        msgs.appendChild(this._proposalCard(s, p));
      }
      chat.appendChild(msgs);

      // 輸入框（送出圖示、≥44px 觸控目標）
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
      send.textContent = "➤ 送出";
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

    // 捲動／焦點還原：黏底或使用者動作（送出／換對話）→跟底；
    // 否則恢復原像素位置——歷史閱讀不被新訊息或背景刷新拉走。
    const msgsEl = root.querySelector(".aichat-messages");
    if (msgsEl) {
      msgsEl.scrollTop = (this._scrollBottom || stick) ? msgsEl.scrollHeight : msgsTop;
    }
    this._scrollBottom = false;
    const newSess = root.querySelector(".aichat-sessions");
    if (newSess) newSess.scrollTop = sessTop;
    if (hadFocus) {
      const ta = root.querySelector(".aichat-ta");
      if (ta) {
        ta.focus();
        try { ta.setSelectionRange(caretS, caretE); } catch (e) { /* ignore */ }
      }
    }
  }

  // ---------- 側欄拖曳 ----------
  _attachResize(handle, sidebar, body, wrap) {
    const MIN = 180, MAX = 520, DEF = 260;
    const clampW = (w) => {
      // 聊天區至少留 ~320px；視窗過窄時以下限收斂
      const room = (body.clientWidth || 900) - 320;
      return Math.max(MIN, Math.min(MAX, w, Math.max(MIN, room)));
    };
    const persist = () => {
      try { localStorage.setItem("uaf_chat_sidebar_w", String(this._sidebarW)); }
      catch (e) { /* ignore */ }
    };
    const apply = (w) => {
      this._sidebarW = w;
      sidebar.style.width = w + "px";
      sidebar.style.flexBasis = w + "px";
    };
    let startX = 0, startW = 0;
    handle.addEventListener("pointerdown", (ev) => {
      if (ev.pointerType === "mouse" && ev.button !== 0) return;
      ev.preventDefault();
      this._dragging = true;
      startX = ev.clientX;
      startW = sidebar.getBoundingClientRect().width;
      try { handle.setPointerCapture(ev.pointerId); } catch (e) { /* ignore */ }
      handle.classList.add("dragging");
      wrap.classList.add("resizing");
    });
    handle.addEventListener("pointermove", (ev) => {
      if (!this._dragging) return;
      apply(clampW(startW + (ev.clientX - startX)));
    });
    const finish = () => {
      if (!this._dragging) return;
      this._dragging = false;
      handle.classList.remove("dragging");
      wrap.classList.remove("resizing");
      persist();
      if (this._renderPending) { this._renderPending = false; this._render(); }
    };
    handle.addEventListener("pointerup", finish);
    handle.addEventListener("pointercancel", finish);
    handle.addEventListener("lostpointercapture", finish);
    handle.addEventListener("dblclick", () => {
      apply(DEF);
      try { localStorage.removeItem("uaf_chat_sidebar_w"); } catch (e) { /* ignore */ }
    });
    handle.addEventListener("keydown", (ev) => {
      if (ev.key === "ArrowLeft") { ev.preventDefault(); apply(clampW(this._sidebarW - 16)); persist(); }
      else if (ev.key === "ArrowRight") { ev.preventDefault(); apply(clampW(this._sidebarW + 16)); persist(); }
    });
  }

  _injectStyle() {
    if (this.shadowRoot.querySelector("style")) return;
    const st = document.createElement("style");
    st.textContent = `
:host{display:block;height:clamp(480px,72vh,860px);user-select:text;-webkit-user-select:text}
.aichat{--br:rgba(120,140,170,.35);--soft:rgba(120,140,170,.1);
  display:flex;flex-direction:column;height:100%;
  background:var(--card-background-color,#fff);color:var(--primary-text-color,#1c2430);
  border-radius:var(--card-border-radius,12px);box-shadow:var(--card-box-shadow,0 2px 8px rgba(0,0,0,.12));
  overflow:hidden;font:13px/1.55 system-ui,-apple-system,"Segoe UI","Noto Sans TC",sans-serif}
.aichat.resizing{user-select:none;cursor:col-resize}
/* 頁首：圖示＋標題＋狀態副標 */
.aichat-head{display:flex;align-items:center;gap:10px;
  padding:10px 16px;border-bottom:1px solid var(--br);flex:none}
.aichat-logo{width:32px;height:32px;border-radius:10px;background:var(--primary-color,#058946);
  color:#fff;display:flex;align-items:center;justify-content:center;font-size:16px;flex:none}
.aichat-ht{display:flex;flex-direction:column;gap:1px;min-width:0}
.aichat-title{font-size:14.5px}
.aichat-sub{font-size:11px;opacity:.65;display:flex;align-items:center;gap:5px}
.aichat-dot{width:7px;height:7px;border-radius:50%;display:inline-block;flex:none}
.aichat-dot.on{background:var(--success-color,#2e7d32)}
.aichat-dot.off{background:#9e9e9e}
.aichat-spacer{flex:1}
.aichat-new{padding:7px 15px;border-radius:999px;border:1px solid var(--primary-color,#058946);
  background:var(--primary-color,#058946);color:#fff;font-size:12.5px;font-weight:600;cursor:pointer}
.aichat-new:hover{opacity:.9}
.aichat-farm-sel{padding:6px 10px;border-radius:999px;border:1px solid var(--divider-color,#ccc);
  background:var(--card-background-color,#fff);color:var(--primary-text-color,#000);
  font-size:12.5px;max-width:170px;margin-right:8px;cursor:pointer}
.aichat-farm-chips{display:flex;flex-wrap:wrap;gap:5px;padding:8px 10px;
  border-bottom:1px solid var(--divider-color,#e0e0e0)}
.aichat-farm-chip{padding:3px 9px;border-radius:999px;border:1px solid var(--divider-color,#ccc);
  background:var(--card-background-color,#fff);color:var(--secondary-text-color,#666);
  font-size:11.5px;cursor:pointer;white-space:nowrap}
.aichat-farm-chip.on{background:var(--primary-color,#058946);color:#fff;
  border-color:var(--primary-color,#058946)}
.aichat-body{display:flex;flex:1;min-height:0}
/* 側欄：卡片化 session 項目 */
.aichat-sessions{width:260px;flex:0 0 260px;border-right:1px solid var(--br);
  overflow-y:auto;background:var(--soft);padding:6px}
.aichat-session{padding:9px 11px;border-radius:10px;cursor:pointer;margin-bottom:2px;position:relative}
.aichat-session:hover{background:var(--card-background-color,#fff)}
.aichat-session.active{background:var(--card-background-color,#fff);
  box-shadow:inset 3px 0 0 var(--primary-color,#058946),0 1px 3px rgba(15,23,42,.08)}
.aichat-session-title{font-size:12.5px;font-weight:600;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;padding-right:18px}
/* v0.8.0：session 刪除鍵＋兩段確認 */
.aichat-del{position:absolute;top:5px;right:5px;width:20px;height:20px;border:none;
  border-radius:50%;background:transparent;color:inherit;opacity:.35;cursor:pointer;
  font-size:11px;line-height:1;display:flex;align-items:center;justify-content:center;padding:0}
.aichat-del:hover{opacity:1;background:rgba(197,48,48,.12);color:#c53030}
.aichat-del-confirm{display:flex;gap:6px;align-items:center;flex-wrap:wrap;padding:2px 0}
.aichat-del-q{font-size:11px;opacity:.8;flex:1 0 100%}
.aichat-del-yes{border:1px solid #c53030;background:#c53030;color:#fff;border-radius:8px;
  padding:4px 10px;font-size:11px;font-weight:600;cursor:pointer}
.aichat-del-yes:hover{opacity:.9}
.aichat-del-no{border:1px solid var(--br);background:transparent;color:inherit;
  border-radius:8px;padding:4px 10px;font-size:11px;cursor:pointer}
.aichat-del-no:hover{background:var(--soft)}
.aichat-session-preview{font-size:11px;opacity:.7;margin-top:2px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.aichat-session-time{font-size:10.5px;opacity:.5;margin-top:3px}
.aichat-chat{flex:1;display:flex;flex-direction:column;min-width:0}
.aichat-chat-head{padding:9px 16px;border-bottom:1px solid var(--br);flex:none;
  display:flex;align-items:baseline;gap:8px}
.aichat-chat-head b{font-size:13.5px}
.aichat-chat-count{font-size:11px;opacity:.55}
.aichat-messages{flex:1;min-height:0;overflow-y:auto;overscroll-behavior:contain;
  padding:16px;display:flex;flex-direction:column;gap:14px}
.aichat-messages::-webkit-scrollbar,.aichat-sessions::-webkit-scrollbar{width:8px}
.aichat-messages::-webkit-scrollbar-thumb,.aichat-sessions::-webkit-scrollbar-thumb{
  background:var(--br);border-radius:4px}
.aichat-resizer{flex:0 0 6px;cursor:col-resize;touch-action:none;
  background:transparent;align-self:stretch;position:relative;z-index:2}
.aichat-resizer::after{content:"";position:absolute;top:0;bottom:0;left:2px;width:2px;
  background:transparent;border-radius:1px;transition:background .15s}
.aichat-resizer:hover::after,.aichat-resizer.dragging::after{
  background:var(--primary-color,#058946);opacity:.55}
.aichat-resizer:focus-visible{outline:2px solid var(--primary-color,#058946);outline-offset:-2px}
/* 訊息：頭像＋氣泡＋時間戳 */
.aichat-msg{display:flex;gap:9px;max-width:85%}
.aichat-msg.user{align-self:flex-end;flex-direction:row-reverse}
.aichat-msg.ai{align-self:flex-start}
.aichat-ava{width:28px;height:28px;border-radius:50%;flex:none;display:flex;align-items:center;
  justify-content:center;font-size:13px;margin-top:2px}
.aichat-msg.user .aichat-ava{background:var(--primary-color,#058946);color:#fff;font-size:11.5px;font-weight:700}
.aichat-msg.ai .aichat-ava{background:var(--soft);border:1px solid var(--br)}
.aichat-col{display:flex;flex-direction:column;gap:3px;min-width:0}
.aichat-msg.user .aichat-col{align-items:flex-end}
.aichat-bubble{border-radius:14px;padding:9px 13px;font-size:12.5px;line-height:1.6;
  white-space:pre-wrap;word-break:break-word}
.aichat-msg.user .aichat-bubble{background:var(--primary-color,#058946);color:#fff;border-bottom-right-radius:5px}
.aichat-msg.ai .aichat-bubble{background:var(--soft);border:1px solid var(--br);border-bottom-left-radius:5px}
.aichat-stamp{font-size:10px;opacity:.5}
/* 思考中：動態三段點 */
.aichat-bubble.typing{display:inline-flex;gap:4px;align-items:center;padding:11px 14px}
.aichat-bubble.typing i{width:6px;height:6px;border-radius:50%;background:currentColor;
  opacity:.3;animation:uafBlink 1.2s infinite}
.aichat-bubble.typing i:nth-child(2){animation-delay:.2s}
.aichat-bubble.typing i:nth-child(3){animation-delay:.4s}
@keyframes uafBlink{0%,60%,100%{opacity:.25}30%{opacity:1}}
.aichat-typing-label{font-size:11px;opacity:.7;margin-left:6px}
/* 輸入區 */
.aichat-composer{display:flex;gap:9px;align-items:flex-end;border-top:1px solid var(--br);
  padding:11px 16px;flex:none}
.aichat-ta{flex:1;resize:none;border:1px solid var(--br);background:var(--soft);color:inherit;
  border-radius:12px;padding:10px 13px;font:inherit;font-size:12.5px;min-height:44px;max-height:120px}
.aichat-ta:focus{outline:none;border-color:var(--primary-color,#058946);background:var(--card-background-color,#fff)}
.aichat-send{border:1px solid var(--primary-color,#058946);background:var(--primary-color,#058946);color:#fff;
  border-radius:11px;padding:10px 18px;font-size:12.5px;font-weight:700;cursor:pointer;flex:0 0 auto;
  min-height:44px;display:flex;align-items:center;gap:6px}
.aichat-send:hover{opacity:.9}
.aichat-empty{padding:24px 12px;text-align:center;opacity:.6}
/* 提議卡：狀態膠囊＋碼框＋≥44px 按鈕（決策 F） */
.aichat-prop{align-self:stretch;border:1px solid var(--br);border-left:3px solid var(--warning-color,#e65100);
  border-radius:12px;padding:11px 13px;background:var(--card-background-color,#fff);
  box-shadow:0 1px 2px rgba(15,23,42,.06);max-width:100%}
.aichat-prop.st-executed{border-left-color:var(--success-color,#2e7d32)}
.aichat-prop.st-rejected,.aichat-prop.st-failed{border-left-color:#9e9e9e;opacity:.8}
.aichat-prop-top{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
.aichat-prop-ico{font-size:13px}
.aichat-prop-head{font-size:11px;font-weight:700;letter-spacing:.3px;opacity:.75}
.aichat-chip{margin-left:auto;font-size:10.5px;font-weight:700;border-radius:999px;
  padding:2px 9px;white-space:nowrap}
.aichat-chip.pending{color:var(--warning-color,#e65100);background:rgba(230,81,0,.10);
  border:1px solid rgba(230,81,0,.35)}
.aichat-chip.executed{color:var(--success-color,#2e7d32);background:rgba(46,125,50,.10);
  border:1px solid rgba(46,125,50,.35)}
.aichat-chip.rejected,.aichat-chip.failed,.aichat-chip.expired{opacity:.75;background:var(--soft);
  border:1px solid var(--br)}
.aichat-prop-label{font-size:13px;font-weight:600;margin-top:6px}
.aichat-prop-detail{font-size:11.5px;opacity:.8;margin-top:3px;word-break:break-word}
.aichat-prop-detail code{font-family:ui-monospace,Consolas,monospace;font-size:11px;
  background:var(--soft);border-radius:5px;padding:1px 5px}
.aichat-prop-btns{display:flex;gap:9px;margin-top:11px}
.aichat-prop-ok{border:1px solid var(--primary-color,#058946);background:var(--primary-color,#058946);
  color:#fff;border-radius:10px;padding:10px 20px;font-size:12.5px;font-weight:700;cursor:pointer;
  min-height:44px}
.aichat-prop-ok:hover{opacity:.9}
.aichat-prop-no{border:1px solid var(--br);background:transparent;color:inherit;
  border-radius:10px;padding:10px 20px;font-size:12.5px;cursor:pointer;min-height:44px}
.aichat-prop-no:hover{background:var(--soft)}
.aichat-prop-note{font-size:11px;opacity:.6;margin-top:7px}
.aichat-prop-status{font-size:11.5px;font-weight:600;margin-top:10px;opacity:.8}
.aichat-prop-result{font-size:11px;opacity:.65;margin-top:4px;word-break:break-word}
@media (max-width:640px){
  .aichat-sessions{width:120px!important;flex:0 0 120px!important}
  .aichat-resizer{display:none}
  .aichat-session-preview,.aichat-session-time{display:none}
  .aichat-msg{max-width:94%}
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