// UNiNUS AI Feed — Markdown 安全渲染子集（card 與全域通知模組共用）
// 設計依據：docs/DESIGN.md §6.5／§15（P2：Markdown 渲染必須 sanitize）。
//
// 安全保證（結構性，非黑名單）：
// - 解析器只產生 token，絕不解析或透傳 HTML；輸入中的 <script> 等標籤
//   一律以純文字 token 呈現。
// - 渲染器只用 createElement／createTextNode／textContent 組 DOM；
//   任何對 innerHTML／outerHTML 的寫入都是未定義行為（測試以 Proxy 封鎖）。
// - 連結 href 只允許 http:// 與 https://；其他協定（javascript:、data: 等）
//   保留為純文字，不成為連結。
// - 不支援自動偵測裸網址（避免誤判邊界）；底線 emphasis 不實作，
//   避免破壞 entity id／snake_case 文字（sensor.soil_z2 等）。
//
// 支援子集（文件化，超出者為純文字）：
// - 區塊：``` 圍欄代碼塊（可附語言）、#~###### 標題、> 引用、
//   -／*／+ 無敘述列表、1. 有序列表、--- 分隔線、段落（行內單換行＝<br>）
// - 行內：**粗體**、*斜體*、~~刪除線~~、`行內碼`、[文字](http/https 連結)、
//   反斜線跳脫（\* 等）
//
// 載入方式：本檔為 UMD——瀏覽器以 dynamic import() 載入時掛到
// self.UninusAiFeedMarkdown；Node（CJS require）時掛到 module.exports。
(function (root, factory) {
  "use strict";
  var api = factory();
  if (typeof module !== "undefined" && module && module.exports) {
    module.exports = api;
  }
  if (root) {
    root.UninusAiFeedMarkdown = api;
  }
})(typeof self !== "undefined" ? self : typeof globalThis !== "undefined" ? globalThis : null, function () {
  "use strict";

  // ---------- 行內解析 ----------
  // token: {t:'text',v} {t:'strong',ch} {t:'em',ch} {t:'del',ch}
  //        {t:'code',v} {t:'link',href,ch}
  // 注意：regex 來源字串固定；parseInline 每次呼叫建立自己的 global 實例
  // （recursion——strong/em/link 內容——不得與外層迴圈共享 lastIndex）。
  var INLINE_SRC = [
    "(\\\\[\\\\*_~`\\[\\]])",                    // 1: 跳脫字元（擷取完整 \X 序列）
    "`([^`\\n]+)`",                             // 2: 行內碼
    "\\*\\*([^*\\n]+)\\*\\*",                   // 3: 粗體
    "~~([^~\\n]+)~~",                           // 4: 刪除線
    "\\*([^*\\n]+)\\*",                         // 5: 斜體
    "\\[([^\\]\\n]*)\\]\\((https?:\\/\\/[^\\s)]+)\\)", // 6,7: 連結（http/https only）
  ].join("|");

  function parseInline(src) {
    var out = [];
    var s = String(src == null ? "" : src);
    var last = 0;
    var m;
    var re = new RegExp(INLINE_SRC, "gi");
    while ((m = re.exec(s)) !== null) {
      if (m[0].length === 0) { re.lastIndex += 1; continue; } // 零長匹配防呆
      if (m.index > last) out.push({ t: "text", v: s.slice(last, m.index) });
      if (m[1] !== undefined) {
        out.push({ t: "text", v: m[1].slice(1) });
      } else if (m[2] !== undefined) {
        out.push({ t: "code", v: m[2] });
      } else if (m[3] !== undefined) {
        out.push({ t: "strong", ch: parseInline(m[3]) });
      } else if (m[4] !== undefined) {
        out.push({ t: "del", ch: parseInline(m[4]) });
      } else if (m[5] !== undefined) {
        out.push({ t: "em", ch: parseInline(m[5]) });
      } else if (m[6] !== undefined) {
        out.push({ t: "link", href: m[7], ch: parseInline(m[6] || m[7]) });
      }
      last = m.index + m[0].length;
    }
    if (last < s.length) out.push({ t: "text", v: s.slice(last) });
    return out;
  }

  // ---------- 區塊解析 ----------
  // block: {t:'code',lang,text} {t:'heading',level,ch} {t:'hr'}
  //        {t:'quote',ch} {t:'ul',items} {t:'ol',start,items}
  //        {t:'p',lines}   （lines = 行內 token 陣列的多行，以 <br> 相連）
  var FENCE_RE = /^\s*(```|~~~)([A-Za-z0-9_-]*)\s*$/;
  var HEADING_RE = /^\s*(#{1,6})\s+(.*)$/;
  var HR_RE = /^\s*(?:-\s*-\s*-|_\s*_\s*_|\*\s*\*\s*\*)[\s\-*_]*$/;
  var QUOTE_RE = /^\s*>\s?(.*)$/;
  var UL_RE = /^\s*[-*+]\s+(.*)$/;
  var OL_RE = /^\s*(\d{1,9})[.)]\s+(.*)$/;

  function parseBlocks(text) {
    var lines = String(text == null ? "" : text).split(/\r?\n/);
    var blocks = [];
    var i = 0;
    while (i < lines.length) {
      var line = lines[i];
      var fence = line.match(FENCE_RE);
      if (fence) {
        var marker = fence[1];
        var buf = [];
        i += 1;
        while (i < lines.length && lines[i].trim().indexOf(marker) !== 0) {
          buf.push(lines[i]);
          i += 1;
        }
        i += 1; // 吃掉的閉合圍欄（若存在）
        blocks.push({ t: "code", lang: fence[2] || "", text: buf.join("\n") });
        continue;
      }
      if (/^\s*$/.test(line)) { i += 1; continue; }
      var h = line.match(HEADING_RE);
      if (h) {
        blocks.push({ t: "heading", level: h[1].length, ch: parseInline(h[2]) });
        i += 1;
        continue;
      }
      if (HR_RE.test(line)) {
        blocks.push({ t: "hr" });
        i += 1;
        continue;
      }
      if (QUOTE_RE.test(line)) {
        var qbuf = [];
        while (i < lines.length) {
          var qm = lines[i].match(QUOTE_RE);
          if (!qm) break;
          qbuf.push(qm[1]);
          i += 1;
        }
        blocks.push({ t: "quote", ch: parseInline(qbuf.join("\n")) });
        continue;
      }
      if (UL_RE.test(line)) {
        var ulItems = [];
        while (i < lines.length) {
          var um = lines[i].match(UL_RE);
          if (!um) break;
          ulItems.push(parseInline(um[1]));
          i += 1;
        }
        blocks.push({ t: "ul", items: ulItems });
        continue;
      }
      if (OL_RE.test(line)) {
        var olMatch = line.match(OL_RE);
        var olStart = parseInt(olMatch[1], 10);
        var olItems = [];
        while (i < lines.length) {
          var om = lines[i].match(OL_RE);
          if (!om) break;
          olItems.push(parseInline(om[2]));
          i += 1;
        }
        blocks.push({ t: "ol", start: olStart, items: olItems });
        continue;
      }
      // 段落：收攏連續的非空、非特殊行；行內單換行保留為 <br>
      var plines = [];
      while (i < lines.length) {
        var cur = lines[i];
        if (/^\s*$/.test(cur)) break;
        if (FENCE_RE.test(cur) || HEADING_RE.test(cur) || HR_RE.test(cur) ||
            QUOTE_RE.test(cur) || UL_RE.test(cur) || OL_RE.test(cur)) break;
        plines.push(parseInline(cur));
        i += 1;
      }
      blocks.push({ t: "p", lines: plines });
    }
    return blocks;
  }

  function parseMarkdown(text) {
    return parseBlocks(text);
  }

  // ---------- DOM 渲染（只用 createElement/textContent） ----------
  function isSafeHref(href) {
    return /^https?:\/\//i.test(String(href || ""));
  }

  function buildInline(tokens, doc, parent) {
    (tokens || []).forEach(function (tk) {
      var el;
      switch (tk.t) {
        case "text":
          parent.appendChild(doc.createTextNode(tk.v));
          break;
        case "strong":
          el = doc.createElement("strong");
          buildInline(tk.ch, doc, el);
          parent.appendChild(el);
          break;
        case "em":
          el = doc.createElement("em");
          buildInline(tk.ch, doc, el);
          parent.appendChild(el);
          break;
        case "del":
          el = doc.createElement("del");
          buildInline(tk.ch, doc, el);
          parent.appendChild(el);
          break;
        case "code":
          el = doc.createElement("code");
          el.className = "uaf-md-code";
          el.textContent = tk.v;
          parent.appendChild(el);
          break;
        case "link":
          if (!isSafeHref(tk.href)) {
            // 防禦層：解析器只產出 http/https 連結；若未來改動放行其他
            // 協定，這裡保留原始字面文字，絕不建立錨點。
            parent.appendChild(
              doc.createTextNode("[" + plainTokens(tk.ch) + "](" + tk.href + ")")
            );
            break;
          }
          el = doc.createElement("a");
          el.className = "uaf-md-link";
          el.setAttribute("href", tk.href);
          el.setAttribute("target", "_blank");
          el.setAttribute("rel", "noopener noreferrer");
          buildInline(tk.ch, doc, el);
          parent.appendChild(el);
          break;
        default:
          break;
      }
    });
  }

  function plainTokens(tokens) {
    return (tokens || []).map(function (tk) {
      if (tk.t === "text" || tk.t === "code") return tk.v;
      if (tk.ch) return plainTokens(tk.ch);
      return "";
    }).join("");
  }

  function buildBlocks(container, blocks, doc) {
    blocks.forEach(function (b) {
      var el;
      var kids;
      switch (b.t) {
        case "heading":
          el = doc.createElement("h" + Math.min(Math.max(b.level, 1), 6));
          el.className = "uaf-md-h uaf-md-h" + b.level;
          buildInline(b.ch, doc, el);
          container.appendChild(el);
          break;
        case "p":
          el = doc.createElement("div");
          el.className = "uaf-md-p";
          (b.lines || []).forEach(function (lineTokens, idx) {
            if (idx > 0) el.appendChild(doc.createElement("br"));
            buildInline(lineTokens, doc, el);
          });
          container.appendChild(el);
          break;
        case "code":
          el = doc.createElement("pre");
          el.className = "uaf-md-pre";
          kids = doc.createElement("code");
          if (b.lang) kids.setAttribute("data-lang", b.lang);
          kids.textContent = b.text;
          el.appendChild(kids);
          container.appendChild(el);
          break;
        case "quote":
          el = doc.createElement("blockquote");
          el.className = "uaf-md-quote";
          buildInline(b.ch, doc, el);
          container.appendChild(el);
          break;
        case "ul":
        case "ol":
          el = doc.createElement(b.t);
          el.className = "uaf-md-list";
          if (b.t === "ol" && b.start && b.start !== 1) {
            el.setAttribute("start", String(b.start));
          }
          (b.items || []).forEach(function (itemTokens) {
            var li = doc.createElement("li");
            buildInline(itemTokens, doc, li);
            el.appendChild(li);
          });
          container.appendChild(el);
          break;
        case "hr":
          el = doc.createElement("hr");
          el.className = "uaf-md-hr";
          container.appendChild(el);
          break;
        default:
          break;
      }
    });
  }

  // renderMarkdown(container, text, doc)：清空 container 後渲染。
  // doc 預設為全域 document（測試可注入stub）。回傳渲染的 block 數。
  function renderMarkdown(container, text, doc) {
    var d = doc || (typeof document !== "undefined" ? document : null);
    if (!container || !d) return 0;
    container.textContent = "";
    var blocks = parseBlocks(text);
    buildBlocks(container, blocks, d);
    return blocks.length;
  }

  // ---------- 純文字（摘要／toast／鈴鐺用） ----------
  function markdownToPlain(text) {
    var s = String(text == null ? "" : text);
    // 圍欄代碼塊：去掉圍欄行，保留內容
    s = s.replace(/^\s*(?:```|~~~)[A-Za-z0-9_-]*\s*$/gm, "");
    // 標題／引用／列表標記
    s = s.replace(/^\s{0,3}#{1,6}\s+/gm, "");
    s = s.replace(/^\s*>\s?/gm, "");
    s = s.replace(/^\s*[-*+]\s+/gm, "");
    s = s.replace(/^\s*\d{1,9}[.)]\s+/gm, "");
    // 連結 → 文字（http(s)://url 保留為可讀形式）
    s = s.replace(/\[([^\]\n]*)\]\((https?:\/\/[^\s)]+)\)/gi, "$1 ($2)");
    // 行內標記
    s = s.replace(/\*\*([^*\n]+)\*\*/g, "$1");
    s = s.replace(/~~([^~\n]+)~~/g, "$1");
    s = s.replace(/`([^`\n]+)`/g, "$1");
    s = s.replace(/\*([^*\n]+)\*/g, "$1");
    // 跳脫字元還原
    s = s.replace(/\\([\\*_~`\[\]])/g, "$1");
    return s;
  }

  // ---------- 共用樣式（card shadow 與 notify head 各注入一次） ----------
  var css = [
    ".uaf-md-h{margin:.55em 0 .3em;font-weight:700;line-height:1.35}",
    ".uaf-md-h1{font-size:1.25em}.uaf-md-h2{font-size:1.15em}",
    ".uaf-md-h3,.uaf-md-h4,.uaf-md-h5,.uaf-md-h6{font-size:1.05em}",
    ".uaf-md-p{margin:.35em 0}",
    ".uaf-md-code{padding:.1em .35em;border-radius:.4em;font-family:ui-monospace,SFMono-Regular,Consolas,monospace;font-size:.92em;background:rgba(127,127,127,.18)}",
    ".uaf-md-pre{margin:.5em 0;padding:.6em .75em;border-radius:.6em;overflow-x:auto;background:rgba(127,127,127,.14)}",
    ".uaf-md-pre code{background:none;padding:0;font-size:.92em}",
    ".uaf-md-quote{margin:.5em 0;padding:.15em .7em;border-left:3px solid rgba(127,127,127,.45);opacity:.92}",
    ".uaf-md-list{margin:.35em 0;padding-left:1.5em}",
    ".uaf-md-list li{margin:.15em 0}",
    ".uaf-md-hr{margin:.7em 0;border:none;border-top:1px solid rgba(127,127,127,.4)}",
    ".uaf-md-link{text-decoration:underline;text-underline-offset:2px}",
  ].join("\n");

  return {
    parseMarkdown: parseMarkdown,
    renderMarkdown: renderMarkdown,
    markdownToPlain: markdownToPlain,
    isSafeHref: isSafeHref,
    css: css,
  };
});