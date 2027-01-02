// UNiNUS AI Feed — Lovelace 卡片（layer 1：農場場內的管理面）
// 設計依據：docs/mockups/card-v0.2.html 與 docs/DESIGN.md 決策 A–F、H、K、L。
// P1：事件驅動 + 60 秒輪詢（generation guard 防 stale render）。
// v0.2.0：POPUP 完整視圖（對齊 mockup）、body_md Markdown 安全渲染
// （uninus_ai_feed_md.js，dynamic import + 純文字 fallback）、重渲染期間
// 的焦點/彈窗滾動保存（family 慣例，源自 device-monitor-center v0.8.3/0.8.13）。
const CARD_TAG = "uninus-ai-feed-card";
const CARD_VERSION = "0.12.5";
const EV = "uninus_ai_feed_event";
const SEV_LABEL = { critical: "緊急", warning: "警告", info: "資訊" };
const CAT_LABEL = { irrigation: "灌溉", climate: "環境", device: "設備", pest: "病蟲害", insight: "AI 洞察", system: "系統" };
const QUICK_CHIPS = ["查明原因並回報結果", "調整這一區的灌溉計畫", "持續觀察兩小時"];

class UninusAiFeedCard extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._gen = 0;          // render generation guard
    this._subGen = 0;       // subscription generation guard
    this._items = [];
    this._counts = {};
    this._isAdmin = false;
    this._sev = null;       // severity filter
    this._cat = null;       // category filter
    this._farm = null;      // 農場過濾（v0.11.0 多農場綁定）
    this._farms = [];       // 農場清單（ws_list 回傳）
    this._farmNames = {};   // farm_id → 名稱 lookup
    this._open = new Set();       // expanded item ids
    this._showAck = false;
    this._confirmClear = false;
    this._confirmAct = null;      // {id, actionId}
    this._executed = new Map();   // `${id}:${actionId}` -> true
    this._chats = new Map();      // id -> session label
    this._chatPending = new Set(); // start_chat in flight (item id)
    this._chatTarget = "panel";    // 帶入 AI 對話目標（panel 或 webapp，v0.12.0）
    this._replyStatus = new Map();// itemId -> {text, cls}
    this._poll = null;
    this._debounce = null;
    // v0.2.0: shared Markdown module (dynamic import; plain-text fallback)
    this._md = null;
    this._mdUrl = "";
    this._mdLoading = false;
    // v0.2.0: POPUP full-view state (mockup card-v0.2.html §POPUP)
    this._popup = null;          // item id or null
    this._escBound = false;
    // v0.12.4：選取保護——sections 檢視外層為 user-select:none，:host 以 text
    // 覆寫；mousedown→click 位移 >6px 視為選取拖曳，攔截 click 避免誤觸
    // 展開/POPUP 與 _render 清掉進行中的選取。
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
  }

  setConfig(config) {
    this._config = Object.assign({ title: "AI 農場診斷", max_items: 20 }, config);
    if (!this._config.type) this._config.type = "custom:" + CARD_TAG;
    this._render();
  }

  getCardSize() { return 4; }

  static getConfigElement() {
    const d = document.createElement("div");
    // Static literal markup only — no untrusted/dynamic content (XSS-safe).
    d.innerHTML = `<p>UNiNUS AI Feed 卡片設定：</p>
      <p>title（標題）、max_items（顯示上限）。完整文件見 GitHub README。</p>`;
    return d;
  }

  static getStubConfig() { return { type: "custom:" + CARD_TAG, title: "AI 農場診斷" }; }

  set hass(hass) {
    const first = !this._hass;
    this._hass = hass;
    if (first) {
      this._subGen += 1;
      const myGen = this._subGen;
      hass.connection.subscribeEvents((ev) => {
        if (myGen !== this._subGen || !this.isConnected) return;
        this._onEvent(ev);
      }, EV);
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
    this._unbindEsc();
    this.removeEventListener("mousedown", this._onDownCap, true);
    this.removeEventListener("click", this._onClickCap, true);
  }

  // ---------- data ----------
  async _refresh() {
    if (!this._hass) return;
    const gen = ++this._gen;
    try {
      const res = await this._hass.callWS({
        type: "uninus_ai_feed/list",
        limit: this._config.max_items || 20,
      });
      if (gen !== this._gen) return; // stale
      // v0.12.4：變更檢測——server 回應相同即跳過整棵重建。hass 更新（每次
      // 狀態變化）、60 秒輪詢、事件去抖都走這裡；無檢測時使用者進行中的
      // 文字選取隨時會被清掉。
      // server_time 每次呼叫都變——排除在指紋外，否則變更檢測永不命中
      const raw = JSON.stringify(res, (k, v) => (k === "server_time" ? undefined : v));
      if (raw === this._lastRaw) return;
      this._lastRaw = raw;
      this._items = (res.items || []).filter((i) => i.type !== "request");
      this._requests = res.items || [];
      this._counts = res.counts || {};
      this._farms = res.farms || [];  // v0.11.0 多農場綁定
      this._farmNames = {};
      this._farms.forEach((f) => { this._farmNames[f.farm_id] = f.name; });
      if (this._farm && !this._farmNames[this._farm]) this._farm = null;  // 農場被刪→回全部
      this._isAdmin = !!res.is_admin;
      this._policy = res.policy || {};
      this._chatTarget = res.ai_chat_target || "panel";  // v0.12.0 帶入目標
      // v0.2.0: shared Markdown module (versioned URL from the backend)
      if (res.md_url && res.md_url !== this._mdUrl) {
        this._mdUrl = res.md_url;
        this._loadMd();
      }
      this._render();
    } catch (e) {
      console.warn("[uaf-card] refresh failed", e);
    }
  }

  _onEvent(ev) {
    const d = ev && ev.data;
    if (!d || !d.item) return;
    const it = d.item;
    if (d.op === "request_queued" || d.op === "request_status") {
      const linked = it.linked_item_id;
      if (linked) {
        const map = {
          queued: ["已排隊 — 等待 agent 處理…", ""],
          processing: ["處理中 — agent 正在執行…", "doing"],
          done: ["✓ 結果已回報進 feed（連結本訊息）", "done"],
          failed: ["✗ 送達失敗，可重試", ""],
        };
        const m = map[it.status] || [it.status, ""];
        this._replyStatus.set(linked, { text: m[0], cls: m[1] });
      }
      this._debouncedRender();
      return;
    }
    this._debouncedRender();
  }

  _debouncedRender() {
    if (this._debounce) clearTimeout(this._debounce);
    this._debounce = setTimeout(() => this._refresh(), 300);
  }

  async _call(name, data) {
    return this._hass.callService("uninus_ai_feed", name, data);
  }

  // ---------- v0.2.0: Markdown 模組（UMD；import 後從 self 取用） ----------
  async _loadMd() {
    if (this._mdLoading) return;
    this._mdLoading = true;
    try {
      await import(this._mdUrl);
      this._md = self.UninusAiFeedMarkdown || null;
    } catch (e) {
      //  graceful degradation：維持純文字渲染（P1 行為）
      console.warn("[uaf-card] markdown module failed to load; plain text", e);
      this._md = null;
    }
    if (this.isConnected) this._render();
  }

  _renderBody(el, text) {
    const t = text || "";
    if (this._md && t) {
      try {
        this._md.renderMarkdown(el, t);
        return;
      } catch (e) {
        /* fall through to plain text */
      }
    }
    el.textContent = t;
  }

  _mdPlain(text) {
    const t = text || "";
    if (this._md) {
      try {
        return this._md.markdownToPlain(t);
      } catch (e) {
        /* fall through */
      }
    }
    return t;
  }

  // ---------- v0.2.0: POPUP 完整視圖（close ≠ 已知悉） ----------
  _openPopup(id) {
    this._popup = id;
    this._bindEsc();
    this._render();
  }

  _closePopup() {
    this._popup = null;
    this._unbindEsc();
    this._render();
  }

  _bindEsc() {
    if (this._escBound) return;
    this._escBound = true;
    this._escHandler = (ev) => {
      if (ev.key === "Escape" && this._popup) this._closePopup();
    };
    document.addEventListener("keydown", this._escHandler);
  }

  _unbindEsc() {
    if (!this._escBound) return;
    this._escBound = false;
    document.removeEventListener("keydown", this._escHandler);
    this._escHandler = null;
  }

  _buildPopup(it) {
    const mask = document.createElement("div");
    mask.className = "afc-pop-mask";
    mask.addEventListener("click", (ev) => {
      if (ev.target === mask) this._closePopup(); // 關閉≠已知悉
    });
    const dlg = document.createElement("div");
    dlg.className = "afc-pop";
    dlg.setAttribute("role", "dialog");
    dlg.setAttribute("aria-modal", "true");
    dlg.setAttribute("aria-label", it.title || "訊息");

    const head = document.createElement("div");
    head.className = "afc-pop-head";
    const dot = document.createElement("span");
    dot.className = "afc-dot " + it.severity;
    head.appendChild(dot);
    const title = document.createElement("div");
    title.className = "afc-pop-title";
    title.textContent = it.title || "";
    head.appendChild(title);
    const x = document.createElement("button");
    x.className = "afc-pop-x";
    x.textContent = "✕";
    x.title = "關閉";
    x.setAttribute("aria-label", "關閉");
    x.addEventListener("click", () => this._closePopup());
    head.appendChild(x);
    dlg.appendChild(head);

    const meta = document.createElement("div");
    meta.className = "afc-pop-meta";
    const badges = [
      it.time || "",
      it.source || "AI",
      CAT_LABEL[it.category] || it.category || "",
      SEV_LABEL[it.severity] || it.severity || "",
    ];
    if (it.status === "snoozed" && it.snoozed_until) {
      badges.push("延後至 " + String(it.snoozed_until).slice(5, 16).replace("T", " "));
    }
    badges.filter(Boolean).forEach((b) => {
      const s = document.createElement("span");
      s.className = "afc-badge";
      s.textContent = b;
      meta.appendChild(s);
    });
    dlg.appendChild(meta);

    const bits = [];
    if (it.dedupe_key) bits.push("dedupe_key：" + it.dedupe_key);
    if (it.expires_at) {
      bits.push("過期：" + String(it.expires_at).slice(0, 16).replace("T", " "));
    }
    if ((it.update_count || 1) > 1) bits.push("已更新 " + it.update_count + " 次");
    if (bits.length) {
      const dd = document.createElement("div");
      dd.className = "afc-pop-dedupe";
      dd.textContent = bits.join(" ・ ");
      dlg.appendChild(dd);
    }

    dlg.appendChild(this._itemContent(it, { full: true, scope: "pop" }));
    mask.appendChild(dlg);
    return mask;
  }

  _moreInfo(entityId) {
    const host = document.querySelector("home-assistant");
    if (host) host.dispatchEvent(new CustomEvent("hass-more-info", {
      bubbles: true, composed: true, detail: { entityId },
    }));
  }

  _toast(msg) {
    const t = document.createElement("div");
    t.className = "afc-toast";
    t.textContent = msg;
    this.shadowRoot.appendChild(t);
    setTimeout(() => { t.classList.add("out"); setTimeout(() => t.remove(), 400); }, 3200);
  }

  // http (non-secure context) fallback: navigator.clipboard is undefined there.
  _legacyCopy(text) {
    try {
      const ta = document.createElement("textarea");
      ta.value = text;
      ta.setAttribute("readonly", "");
      ta.style.position = "fixed";
      ta.style.top = "0";
      ta.style.left = "0";
      ta.style.opacity = "0";
      document.body.appendChild(ta);
      ta.select();
      const ok = document.execCommand("copy");
      document.body.removeChild(ta);
      return ok;
    } catch (e) { return false; }
  }

  // ---------- render ----------
  _render() {
    if (!this._config || !this._hass) return;
    const root = this.shadowRoot;
    // v0.2.0: 重渲染期間保存焦點（textarea data-fkey＋caret），重建後還原
    const active = root.activeElement;
    let savedFkey = null;
    let savedStart = null;
    let savedEnd = null;
    if (active && active.dataset && active.dataset.fkey) {
      savedFkey = active.dataset.fkey;
      try {
        savedStart = active.selectionStart;
        savedEnd = active.selectionEnd;
      } catch (e) {
        /* non-text control */
      }
    }
    const items = this._items.filter((i) => ["active", "snoozed"].includes(i.status));
    const acked = this._items.filter((i) => i.status === "acknowledged");
    const crit = items.filter((i) => i.severity === "critical");
    const shown = items.filter((i) => (!this._sev || i.severity === this._sev) && (!this._cat || i.category === this._cat) && (!this._farm || i.farm_id === this._farm));

    root.textContent = "";
    const body = document.createElement("div");
    body.className = "afc";
    root.appendChild(body);
    this._injectStyle();

    // header
    const head = document.createElement("div");
    head.className = "afc-head";
    const titleWrap = document.createElement("div");
    const h2 = document.createElement("div");
    h2.className = "afc-title";
    h2.textContent = this._config.title || "AI 農場診斷";
    const sub = document.createElement("div");
    sub.className = "afc-sub";
    const c = this._counts || {};
    sub.textContent = `未結 ${c.active || 0} 則` + (c.last_posted_at ? ` ・ 最後更新 ${String(c.last_posted_at).slice(5, 16).replace("T", " ")}` : "");
    titleWrap.appendChild(h2); titleWrap.appendChild(sub);
    head.appendChild(titleWrap);
    if (this._isAdmin) {
      const dBtn = document.createElement("button");
      dBtn.className = "afc-diag";
      dBtn.textContent = "⚡ 請 AI 立即診斷";
      dBtn.title = "管理員限定：向 AI agent 請求一次全場健檢";
      dBtn.addEventListener("click", async () => {
        dBtn.disabled = true;
        try {
          await this._call("request_ai", {
            title: "請 AI 立即診斷",
            prompt: "請立即執行全場診斷檢查：掃描各分區土壤濕度、設備狀態與近期趨勢，" +
                    "將發現與建議以 post_message 回報進 feed（可用 dedupe_key 就地更新既有問題）。",
          });
          this._toast("已送出即時診斷請求（request_ai）");
        } catch (e) { this._toast("送出失敗：" + (e && e.message ? e.message : e)); }
        finally { dBtn.disabled = false; }
      });
      head.appendChild(dBtn);
    }
    body.appendChild(head);

    // banner（緊急收合 +N）
    if (crit.length) {
      const b = document.createElement("div");
      b.className = "afc-banner";
      const line = document.createElement("div");
      line.className = "afc-banner-line";
      const dot = document.createElement("span");
      dot.className = "afc-dot critical";
      line.appendChild(dot);
      const bt = document.createElement("span");
      bt.className = "afc-banner-title";
      bt.textContent = crit[0].title;
      line.appendChild(bt);
      if (crit.length > 1) {
        const more = document.createElement("span");
        more.className = "afc-more";
        more.textContent = `+${crit.length - 1}`;
        line.appendChild(more);
      }
      const expand = document.createElement("span");
      expand.className = "afc-expand";
      expand.textContent = this._open.has("banner") ? "▾" : "▸";
      line.appendChild(expand);
      line.addEventListener("click", () => {
        if (this._open.has("banner")) this._open.delete("banner"); else this._open.add("banner");
        this._render();
      });
      b.appendChild(line);
      if (this._open.has("banner")) {
        const det = document.createElement("div");
        det.className = "afc-banner-body";
        crit.forEach((it) => det.appendChild(this._itemDetail(it)));
        b.appendChild(det);
      }
      body.appendChild(b);
    }

    // filter chips
    const chips = document.createElement("div");
    chips.className = "afc-chips";
    const mkChip = (label, active, fn) => {
      const ch = document.createElement("button");
      ch.className = "afc-chip" + (active ? " on" : "");
      ch.textContent = label;
      ch.addEventListener("click", fn);
      return ch;
    };
    chips.appendChild(mkChip(`全部 ${c.active || 0}`, !this._sev && !this._cat && !this._farm, () => { this._sev = null; this._cat = null; this._farm = null; this._render(); }));
    ["critical", "warning", "info"].forEach((s) => {
      const n = (c.by_severity || {})[s] || 0;
      chips.appendChild(mkChip(`${SEV_LABEL[s]} ${n}`, this._sev === s, () => { this._sev = this._sev === s ? null : s; this._render(); }));
    });
    chips.appendChild(document.createElement("span")).className = "afc-chip-sep";
    Object.keys(CAT_LABEL).forEach((cat) => {
      const n = (c.by_category || {})[cat] || 0;
      if (!n) return;
      chips.appendChild(mkChip(`${CAT_LABEL[cat]} ${n}`, this._cat === cat, () => { this._cat = this._cat === cat ? null : cat; this._render(); }));
    });
    if (this._farms.length) {  // v0.11.0 多農場過濾
      chips.appendChild(document.createElement("span")).className = "afc-chip-sep";
      this._farms.forEach((f) => {
        chips.appendChild(mkChip(`🌾${f.name}`, this._farm === f.farm_id, () => { this._farm = this._farm === f.farm_id ? null : f.farm_id; this._render(); }));
      });
    }
    body.appendChild(chips);

    // list
    if (!shown.length) {
      const empty = document.createElement("div");
      empty.className = "afc-empty";
      empty.textContent = "目前沒有未結訊息 🌱";
      body.appendChild(empty);
    }
    shown.forEach((it) => {
      const row = document.createElement("div");
      row.className = "afc-item sev-" + it.severity;
      const main = document.createElement("div");
      main.className = "afc-item-main";
      const bar = document.createElement("span");
      bar.className = "afc-bar " + it.severity;
      main.appendChild(bar);
      const txt = document.createElement("div");
      txt.className = "afc-item-txt";
      const t1 = document.createElement("div");
      t1.className = "afc-item-title";
      t1.textContent = it.title;
      const t2 = document.createElement("div");
      t2.className = "afc-item-meta";
      t2.textContent = `${it.time || ""} ・ ${it.source || "AI"} ・ ${CAT_LABEL[it.category] || it.category}` +
        (it.status === "snoozed" ? " ・ 延後中" : "") +
        (this._farmNames[it.farm_id] ? " ・ 🌾" + this._farmNames[it.farm_id] : "");
      const t3 = document.createElement("div");
      t3.className = "afc-item-excerpt";
      // v0.2.0: 摘要去 Markdown 標記（純文字），完整渲染在展開區／POPUP
      t3.textContent = this._mdPlain(it.body_md || "").slice(0, 90);
      txt.appendChild(t1); txt.appendChild(t2); txt.appendChild(t3);
      main.appendChild(txt);
      main.addEventListener("click", () => {
        if (this._open.has(it.id)) this._open.delete(it.id); else this._open.add(it.id);
        this._render();
      });
      row.appendChild(main);
      if (this._open.has(it.id)) row.appendChild(this._itemDetail(it));
      body.appendChild(row);
    });

    // acknowledged section
    if (acked.length || this._showAck) {
      const sec = document.createElement("div");
      sec.className = "afc-ack";
      const hdr = document.createElement("div");
      hdr.className = "afc-ack-hdr";
      hdr.textContent = `已收悉（${acked.length}）${this._showAck ? "▾" : "▸"}`;
      hdr.addEventListener("click", () => { this._showAck = !this._showAck; this._render(); });
      sec.appendChild(hdr);
      if (this._showAck) {
        acked.slice(0, 10).forEach((it) => {
          const r = document.createElement("div");
          r.className = "afc-ack-row";
          const s = document.createElement("span");
          s.textContent = `[${SEV_LABEL[it.severity]}] ${it.title}`;
          const rb = document.createElement("button");
          rb.className = "afc-mini";
          rb.textContent = "還原";
          rb.addEventListener("click", async () => {
            try { await this._call("restore", { item_id: it.id }); this._toast("已還原為未結"); }
            catch (e) { this._toast("還原失敗：" + (e && e.message ? e.message : e)); }
          });
          r.appendChild(s); r.appendChild(rb);
          sec.appendChild(r);
        });
        if (acked.length) {
          const clr = document.createElement("button");
          clr.className = "afc-mini danger";
          if (this._confirmClear) {
            clr.textContent = `確認清除全部 ${acked.length} 則已收悉（無法復原）`;
            clr.addEventListener("click", async () => {
              this._confirmClear = false;
              try {
                await this._call("clear", { all_acknowledged: true });
                this._toast(`已清除 ${acked.length} 則`);
              } catch (e) { this._toast("清除失敗：" + (e && e.message ? e.message : e)); }
              this._render();
            });
          } else {
            clr.textContent = "全部清除…";
            clr.addEventListener("click", () => { this._confirmClear = true; this._render(); });
          }
          sec.appendChild(clr);
        }
      }
      body.appendChild(sec);
    }

    // footer
    const foot = document.createElement("div");
    foot.className = "afc-foot";
    foot.textContent =
      `${items.length} 則未結 ・ 資料來自 uninus_ai_feed ・ v${CARD_VERSION}`;
    body.appendChild(foot);

    // v0.2.0: POPUP 完整視圖（掛在 shadow root 最上層；項目消失自動關閉）
    if (this._popup) {
      const pit = this._items.find((i) => i.id === this._popup && i.type !== "request");
      if (pit) {
        root.appendChild(this._buildPopup(pit));
      } else {
        this._popup = null;
        this._unbindEsc();
      }
    }

    // v0.2.0: 還原焦點與 caret（背景輪詢／事件重渲染不打斷輸入）
    if (savedFkey) {
      const el = root.querySelector(`[data-fkey="${savedFkey}"]`);
      if (el) {
        try {
          el.focus();
          if (savedStart != null) el.setSelectionRange(savedStart, savedEnd);
        } catch (e) {
          /* element no longer focusable */
        }
      }
    }
  }

  _itemDetail(it) {
    return this._itemContent(it, { scope: "inline" });
  }

  // v0.2.0: 統一內容 builder——inline 展開與 POPUP 完整視圖共用同一份
  // 內文／動作／回覆邏輯（mockup card-v0.2.html §POPUP：全文＋相關設備
  // ＋全部按鈕＋動作歷史）。full=true 時歷史採完整清單而非緊湊摘要。
  _itemContent(it, opts) {
    const o = opts || {};
    const full = !!o.full;
    const scope = o.scope || "inline";
    const wrap = document.createElement("div");
    wrap.className = "afc-detail";

    const bodyEl = document.createElement("div");
    bodyEl.className = "afc-body";
    this._renderBody(bodyEl, it.body_md);
    wrap.appendChild(bodyEl);

    if ((it.entity_refs || []).length) {
      const chips = document.createElement("div");
      chips.className = "afc-ent";
      it.entity_refs.forEach((r) => {
        const st = this._hass.states[r];
        const ch = document.createElement("button");
        ch.className = "afc-ent-chip";
        ch.textContent = `${r}${st ? "＝" + st.state : ""}`;
        ch.addEventListener("click", () => this._moreInfo(r));
        chips.appendChild(ch);
      });
      wrap.appendChild(chips);
    }

    // actions
    const row = document.createElement("div");
    row.className = "afc-actions";
    (it.actions || []).forEach((a) => {
      if (a.kind === "actuate" && this._isAdmin) {
        const b = document.createElement("button");
        const done = this._executed.get(it.id + ":" + a.id);
        b.className = "afc-btn danger" + (done ? " done" : "");
        b.textContent = done ? "✓ 已執行" : a.label;
        b.disabled = !!done;
        b.addEventListener("click", () => {
          this._confirmAct = { id: it.id, actionId: a.id };
          this._render();
        });
        row.appendChild(b);
      } else if (a.kind === "ack") {
        const b = document.createElement("button");
        b.className = "afc-btn";
        b.textContent = a.label || "已知悉";
        b.addEventListener("click", async () => {
          try { await this._call("acknowledge", { item_id: it.id }); }
          catch (e) { this._toast("操作失敗：" + (e && e.message ? e.message : e)); }
        });
        row.appendChild(b);
      } else if (a.kind === "link" && a.url) {
        const b = document.createElement("button");
        b.className = "afc-btn";
        b.textContent = a.label || "開啟連結";
        b.addEventListener("click", () => window.open(a.url, "_blank", "noopener"));
        row.appendChild(b);
      }
    });
    // ⤢ 完整視圖（僅 inline；POPUP 本身即完整視圖）
    if (scope !== "pop") {
      const fb = document.createElement("button");
      fb.className = "afc-mini";
      fb.textContent = "⤢ 完整視圖";
      fb.title = "開啟完整視圖（全文、相關設備、全部動作、完整歷史）";
      fb.addEventListener("click", () => this._openPopup(it.id));
      row.appendChild(fb);
    }
    const sn = document.createElement("button");
    sn.className = "afc-btn";
    sn.textContent = "延後";
    sn.addEventListener("click", () => {
      const menu = document.createElement("div");
      menu.className = "afc-snooze";
      [1, 2, 8].forEach((h) => {
        const hb = document.createElement("button");
        hb.className = "afc-mini";
        hb.textContent = `${h} 小時`;
        hb.addEventListener("click", async () => {
          try { await this._call("snooze", { item_id: it.id, hours: h }); this._toast(`已延後 ${h} 小時`); }
          catch (e) { this._toast("延後失敗：" + (e && e.message ? e.message : e)); }
        });
        menu.appendChild(hb);
      });
      wrap.appendChild(menu);
    });
    row.appendChild(sn);
    wrap.appendChild(row);

    // actuate confirm（顯示精確 service+target）
    if (this._confirmAct && this._confirmAct.id === it.id) {
      const a = (it.actions || []).find((x) => x.id === this._confirmAct.actionId);
      if (a) {
        const box = document.createElement("div");
        box.className = "afc-confirm";
        const l1 = document.createElement("div");
        l1.textContent = "即將執行：";
        const code = document.createElement("code");
        code.textContent = `${a.service} → ${a.target}`;
        const l2 = document.createElement("div");
        l2.textContent = a.confirm_text || "";
        const r2 = document.createElement("div");
        r2.className = "afc-actions";
        const ok = document.createElement("button");
        ok.className = "afc-btn danger";
        ok.textContent = "確認執行";
        ok.addEventListener("click", async () => {
          ok.disabled = true;
          try {
            const res = await this._hass.callWS({
              type: "uninus_ai_feed/execute_action", item_id: it.id, action_id: a.id,
            });
            this._executed.set(it.id + ":" + a.id, true);
            this._confirmAct = null;
            this._toast(`已執行 ${res.service}(${res.target})，記入動作歷史`);
          } catch (e) {
            this._confirmAct = null;
            this._toast("執行被拒絕：" + (e && e.message ? e.message : e));
          }
          this._render();
        });
        const cancel = document.createElement("button");
        cancel.className = "afc-btn";
        cancel.textContent = "取消";
        cancel.addEventListener("click", () => { this._confirmAct = null; this._render(); });
        r2.appendChild(ok); r2.appendChild(cancel);
        box.appendChild(l1); box.appendChild(code); box.appendChild(l2); box.appendChild(r2);
        wrap.appendChild(box);
      }
    }

    // 回覆 AI（客制指示）
    wrap.appendChild(this._replyBlock(it, scope));

    // 帶入 AI 對話
    const chatRow = document.createElement("div");
    chatRow.className = "afc-actions";
    const chat = document.createElement("button");
    chat.className = "afc-btn";
    if (this._chatPending.has(it.id)) {
      chat.disabled = true;
      chat.textContent = "⏳ 帶入中…";
    } else {
      chat.textContent = this._chats.has(it.id) ? `💬 繼續對話（${this._chats.get(it.id)}）` : "💬 帶入 AI 對話";
    }
    chat.addEventListener("click", async () => {
      if (this._chatPending.has(it.id)) return;
      // v0.12.0 面板目標：已帶入→只指引、不重複建
      if (this._chatTarget === "panel" && this._chats.has(it.id)) {
        this._toast("已帶入 AI 對話面板，請至面板繼續");
        return;
      }
      this._chatPending.add(it.id);
      chat.disabled = true;
      chat.textContent = "⏳ 帶入中…";
      this._toast(this._chatTarget === "panel"
        ? "正在帶入 AI 對話面板…（前置寫入需十餘秒）"
        : "正在帶入 AI 對話…（前置寫入需十餘秒）");
      try {
        if (this._chatTarget === "panel") {
          // v0.12.0 面板：chat_create(item_id) 建面板對話＋前置寫入
          const res = await this._hass.callWS({ type: "uninus_ai_feed/chat_create", item_id: it.id });
          this._chatPending.delete(it.id);
          const c = res.chat || {};
          this._chats.set(it.id, "面板");
          this._toast(`已帶入 AI 對話面板「${c.title || ""}」${res.seeded ? "" : (res.detail || "")}——請至 AI 對話面板查看`);
          this._render();
          return;
        }
        // v0.12.0 Webapp：start_chat（原有行為）
        const res = await this._hass.callWS({ type: "uninus_ai_feed/start_chat", item_id: it.id, draft: "" });
        this._chatPending.delete(it.id);
        this._chats.set(it.id, res.session_id);
        let ok = false;
        try { await navigator.clipboard.writeText(res.context_md || ""); ok = true; } catch (e) { ok = this._legacyCopy(res.context_md || ""); }
        if (res.webapp_url) window.open(res.webapp_url, "_blank", "noopener");
        this._toast(`session ${res.session_id}：上下文${ok ? "已複製" : "已備妥"}${res.webapp_url ? "，已開啟 Webapp" : "，請貼入 Hermes 對話"}`);
        this._render();
      } catch (e) {
        this._chatPending.delete(it.id);
        this._toast("帶入對話失敗：" + (e && e.message ? e.message : e));
        this._render();
      }
    });
    chatRow.appendChild(chat);
    wrap.appendChild(chatRow);

    // history：POPUP 完整清單；inline 緊湊摘要（最近 6 筆）
    const hist = it.history || [];
    if (full) {
      if (hist.length) {
        const sec = document.createElement("div");
        sec.className = "afc-hist-full";
        const hd = document.createElement("div");
        hd.className = "afc-hist-h";
        hd.textContent = `動作歷史（${hist.length}）`;
        sec.appendChild(hd);
        const ul = document.createElement("ul");
        ul.className = "afc-hist-list";
        hist.forEach((x) => {
          const li = document.createElement("li");
          li.textContent =
            `${x.time || ""}${x.actor ? " ・ " + x.actor : ""} ・ ${x.text || ""}`;
          ul.appendChild(li);
        });
        sec.appendChild(ul);
        wrap.appendChild(sec);
      }
    } else if (hist.length) {
      const h = document.createElement("div");
      h.className = "afc-hist";
      h.textContent = "動作歷史：" + hist.slice(-6).map((x) => `${x.time} ${x.text}`).join("；");
      wrap.appendChild(h);
    }
    return wrap;
  }

  _replyBlock(it, scope) {
    const wrap = document.createElement("div");
    wrap.className = "afc-reply";
    const lbl = document.createElement("div");
    lbl.className = "afc-reply-lbl";
    lbl.textContent = "回覆 AI（客制指示）";
    wrap.appendChild(lbl);
    const ta = document.createElement("textarea");
    ta.className = "afc-ta";
    ta.placeholder = "輸入你的指示，例如：幫我把 Z2 灌溉 20 分鐘，兩小時後覆測";
    // v0.2.0: 重渲染期間的焦點保存鍵（inline 與 popup 各自獨立）
    ta.dataset.fkey = `reply-${scope || "inline"}-${it.id}`;
    ta.value = this._drafts && this._drafts.get(it.id) ? this._drafts.get(it.id) : "";
    ta.addEventListener("input", () => {
      this._drafts = this._drafts || new Map();
      this._drafts.set(it.id, ta.value);
    });
    wrap.appendChild(ta);
    const quick = document.createElement("div");
    quick.className = "afc-quick";
    QUICK_CHIPS.forEach((t) => {
      const b = document.createElement("button");
      b.className = "afc-qc";
      b.textContent = t;
      b.addEventListener("click", () => {
        ta.value = t;
        this._drafts = this._drafts || new Map();
        this._drafts.set(it.id, t);
      });
      quick.appendChild(b);
    });
    wrap.appendChild(quick);
    const row = document.createElement("div");
    row.className = "afc-actions";
    const send = document.createElement("button");
    send.className = "afc-btn primary";
    send.textContent = "交給 AI 處理";
    const st = document.createElement("span");
    const rs = this._replyStatus.get(it.id);
    st.className = "afc-reply-status " + (rs ? rs.cls : "");
    st.textContent = rs ? rs.text : "";
    send.addEventListener("click", async () => {
      const text = (this._drafts && this._drafts.get(it.id) ? this._drafts.get(it.id) : "").trim();
      if (!text) { this._toast("請先輸入指示內容"); return; }
      send.disabled = true;
      st.textContent = "已排隊 — 等待 agent 處理…";
      try {
        await this._call("request_ai", { prompt: text, item_id: it.id, title: "回覆 AI：" + (it.title || "").slice(0, 30) });
        this._replyStatus.set(it.id, { text: "已送出（request_ai）— 結果將回報進 feed", cls: "doing" });
      } catch (e) {
        this._replyStatus.set(it.id, { text: "送出失敗：" + (e && e.message ? e.message : e), cls: "" });
      } finally {
        send.disabled = false;
        this._render();
      }
    });
    row.appendChild(send); row.appendChild(st);
    wrap.appendChild(row);
    return wrap;
  }

  _injectStyle() {
    if (this.shadowRoot.querySelector("style")) return;
    const st = document.createElement("style");
    st.textContent = `
:host{display:block;position:relative;user-select:text;-webkit-user-select:text}
.afc{--card-br:rgba(120,140,170,.35);--soft:rgba(120,140,170,.1);position:relative;
  background:var(--card-background-color,#fff);color:var(--primary-text-color,#1c2430);
  border-radius:var(--card-border-radius,12px);box-shadow:var(--card-box-shadow,0 2px 8px rgba(0,0,0,.12));
  padding:14px 16px;font:13px/1.55 system-ui,-apple-system,"Segoe UI","Noto Sans TC",sans-serif}
.afc-head{display:flex;align-items:flex-start;justify-content:space-between;gap:10px;margin-bottom:10px}
.afc-title{font-size:15px;font-weight:700}
.afc-sub{font-size:11px;opacity:.65;margin-top:2px}
.afc-diag{padding:6px 12px;border-radius:9px;border:1px solid var(--card-br);background:transparent;
  color:inherit;font-size:12px;cursor:pointer;white-space:nowrap;min-height:34px}
.afc-diag:hover{border-color:#e0a800}
.afc-diag:disabled{opacity:.5}
.afc-banner{border:1px solid #c62828;border-left-width:4px;border-radius:10px;padding:8px 12px;margin-bottom:10px;background:rgba(198,40,40,.07)}
.afc-banner-line{display:flex;align-items:center;gap:8px;cursor:pointer}
.afc-dot{width:8px;height:8px;border-radius:50%;flex:none}
.afc-dot.critical{background:#c62828}
.afc-banner-title{font-weight:700;font-size:13px;flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.afc-more{font-size:11px;background:#c62828;color:#fff;border-radius:999px;padding:1px 8px}
.afc-expand{opacity:.6;font-size:11px}
.afc-banner-body{margin-top:8px;border-top:1px dashed rgba(198,40,40,.4);padding-top:8px}
.afc-chips{display:flex;flex-wrap:wrap;gap:6px;margin-bottom:10px}
.afc-chip{padding:3px 10px;border-radius:999px;border:1px solid var(--card-br);background:transparent;
  color:inherit;font-size:11px;cursor:pointer}
.afc-chip.on{background:var(--primary-color,#058946);background:#2e7d32;border-color:#2e7d32;color:#fff}
.afc-chip-sep{width:1px;background:var(--card-br);margin:2px 4px}
.afc-empty{padding:18px 0;text-align:center;opacity:.6}
.afc-item{border:1px solid var(--card-br);border-radius:10px;margin-bottom:8px;overflow:hidden}
.afc-item-main{display:flex;gap:10px;padding:9px 12px;cursor:pointer}
.afc-item-main:hover{background:var(--soft)}
.afc-bar{width:4px;border-radius:2px;flex:none}
.afc-bar.critical{background:#c62828}.afc-bar.warning{background:#e08a00}.afc-bar.info{background:#2e7d32}
.afc-item-txt{flex:1;min-width:0}
.afc-item-title{font-weight:600;font-size:13px}
.afc-item-meta{font-size:10.5px;opacity:.6;margin:2px 0}
.afc-item-excerpt{font-size:11.5px;opacity:.8;overflow:hidden;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical}
.afc-detail{padding:0 12px 12px;border-top:1px dashed var(--card-br)}
.afc-body{white-space:pre-wrap;font-size:12.5px;margin:8px 0;padding:10px 12px;border-radius:8px;background:var(--soft)}
.afc-ent{display:flex;flex-wrap:wrap;gap:6px;margin:6px 0}
.afc-ent-chip{padding:3px 9px;border-radius:999px;border:1px solid var(--card-br);background:transparent;
  color:inherit;font:11px ui-monospace,Consolas,monospace;cursor:pointer}
.afc-ent-chip:hover{border-color:#2e7d32}
.afc-actions{display:flex;flex-wrap:wrap;gap:8px;margin:8px 0;align-items:center}
.afc-btn{padding:7px 14px;border-radius:9px;border:1px solid var(--card-br);background:transparent;
  color:inherit;font-size:12px;cursor:pointer;min-height:36px}
.afc-btn:hover{border-color:currentColor}
.afc-btn.primary{background:#2e7d32;border-color:#2e7d32;color:#fff}
.afc-btn.danger{background:#c62828;border-color:#c62828;color:#fff}
.afc-btn.done{opacity:.45;filter:saturate(.35)}
.afc-btn:disabled{opacity:.45;cursor:default}
.afc-mini{padding:4px 10px;border-radius:8px;border:1px solid var(--card-br);background:transparent;
  color:inherit;font-size:11px;cursor:pointer;min-height:30px}
.afc-mini.danger{border-color:#c62828;color:#c62828}
.afc-snooze{display:flex;gap:6px;margin:4px 0}
.afc-confirm{margin:8px 0;padding:10px 12px;border:1px solid #e0a800;border-radius:9px;background:rgba(224,168,0,.1);font-size:12px}
.afc-confirm code{display:block;font:11.5px ui-monospace,Consolas,monospace;margin:4px 0}
.afc-reply{margin-top:10px;padding-top:8px;border-top:1px dashed var(--card-br)}
.afc-reply-lbl{font-size:11px;font-weight:700;opacity:.75;margin-bottom:4px}
.afc-ta{width:100%;box-sizing:border-box;min-height:52px;border-radius:9px;padding:8px 10px;
  border:1px solid var(--card-br);background:var(--soft);color:inherit;font:12.5px/1.5 system-ui,"Noto Sans TC",sans-serif;resize:vertical}
.afc-quick{display:flex;flex-wrap:wrap;gap:6px;margin:6px 0}
.afc-qc{padding:4px 10px;border-radius:999px;border:1px dashed var(--card-br);background:transparent;
  color:inherit;font-size:11px;cursor:pointer}
.afc-qc:hover{border-style:solid}
.afc-reply-status{font-size:11px;opacity:.75}
.afc-reply-status.doing{opacity:1;color:#e08a00}
.afc-reply-status.done{opacity:1;color:#2e7d32}
.afc-hist{margin-top:8px;font-size:11px;opacity:.65;border-top:1px dashed var(--card-br);padding-top:6px}
.afc-ack{margin-top:10px;border-top:1px solid var(--card-br);padding-top:8px}
.afc-ack-hdr{font-size:12px;cursor:pointer;opacity:.8;font-weight:600}
.afc-ack-row{display:flex;align-items:center;justify-content:space-between;gap:8px;padding:5px 0;font-size:12px;opacity:.75}
.afc-foot{margin-top:10px;font-size:10.5px;opacity:.5;text-align:right}
.afc-toast{position:absolute;left:50%;transform:translateX(-50%);bottom:12px;background:#1c2430;color:#fff;
  padding:8px 14px;border-radius:9px;font-size:12px;box-shadow:0 6px 18px rgba(0,0,0,.3);max-width:90%;
  transition:opacity .35s;z-index:10}
.afc-toast.out{opacity:0}
/* v0.2.0: POPUP 完整視圖（mockup card-v0.2.html §POPUP） */
.afc-pop-mask{position:fixed;inset:0;background:rgba(10,12,16,.55);z-index:9999;
  display:flex;align-items:center;justify-content:center;padding:16px}
.afc-pop{width:min(640px,100%);max-height:86vh;overflow-y:auto;background:var(--card-background-color,#fff);
  color:var(--primary-text-color,#1c2430);border-radius:14px;box-shadow:0 18px 50px rgba(0,0,0,.35);
  padding:16px 18px;position:relative;font:13px/1.55 system-ui,-apple-system,"Segoe UI","Noto Sans TC",sans-serif}
.afc-pop-head{display:flex;align-items:flex-start;gap:9px;padding-right:28px}
.afc-pop-head .afc-dot{width:9px;height:9px;border-radius:50%;margin-top:5px;flex:none}
.afc-pop-title{flex:1 1 auto;min-width:0;font-size:15px;font-weight:700;line-height:1.35}
.afc-pop-x{position:absolute;top:10px;right:12px;cursor:pointer;font-size:15px;opacity:.6;
  background:none;border:none;color:inherit;padding:4px}
.afc-pop-x:hover{opacity:1}
.afc-pop-meta{display:flex;flex-wrap:wrap;gap:5px;margin-top:8px}
.afc-badge{font-size:10.5px;padding:2px 8px;border-radius:999px;border:1px solid var(--card-br);opacity:.85}
.afc-pop-dedupe{font-size:11px;opacity:.7;margin-top:8px;font-family:ui-monospace,Consolas,monospace;word-break:break-all}
.afc-pop .afc-detail{border-top:none;padding:0;margin-top:6px}
.afc-hist-full{margin-top:10px;border-top:1px dashed var(--card-br);padding-top:8px}
.afc-hist-h{font-size:11px;font-weight:700;opacity:.75;margin-bottom:4px}
.afc-hist-list{margin:0;padding-left:1.4em;font-size:11.5px;opacity:.85}
.afc-hist-list li{margin:3px 0}`;
    if (this._md && this._md.css) st.textContent += "\n" + this._md.css;
    this.shadowRoot.appendChild(st);
  }
}

if (!customElements.get(CARD_TAG)) customElements.define(CARD_TAG, UninusAiFeedCard);
window.customCards = window.customCards || [];
if (!window.customCards.some((c) => c.type === CARD_TAG)) {
  window.customCards.push({
    type: CARD_TAG,
    name: "UNiNUS AI Feed",
    description: "AI 農場診斷 feed：訊息、動作、回覆 AI、帶入對話",
    preview: false,
  });
}