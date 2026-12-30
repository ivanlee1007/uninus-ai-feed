// UNiNUS AI Feed — Markdown 模組 Node 測試（node:test，無 DOM 依賴：注入 stub document）
// 執行：node --test tests/
// 安全斷言：渲染器只用 createElement/createTextNode/textContent；任何 innerHTML
// 寫入都被 Proxy stub 捕捉並使測試失敗（sanitize 保證，DESIGN.md §6.5）。
"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");

const md = require(path.join(
  __dirname, "..", "custom_components", "uninus_ai_feed", "www", "uninus_ai_feed_md.js"
));

// ---------- stub document（innerHTML 寫入即失敗） ----------
function makeStubDoc() {
  const violations = [];
  function makeNode(tag) {
    const node = {
      tagName: (tag || "").toUpperCase(),
      className: "",
      attrs: {},
      children: [],
      _text: "",
      setAttribute(k, v) { this.attrs[k] = String(v); },
      appendChild(c) { this.children.push(c); return c; },
      get textContent() {
        if (this.children.length) return this.children.map((c) => c.textContent).join("");
        return this._text;
      },
      set textContent(v) { this._text = String(v); this.children = []; },
    };
    return new Proxy(node, {
      set(t, prop, value) {
        if (prop === "innerHTML" || prop === "outerHTML" || prop === "outerHTML ") {
          violations.push(String(prop));
          throw new Error("innerHTML usage detected: " + String(prop));
        }
        t[prop] = value;
        return true;
      },
    });
  }
  return {
    violations,
    createElement: (tag) => makeNode(tag),
    createTextNode: (t) => {
      const node = { textContent: String(t), children: [] };
      return node;
    },
  };
}

function textOf(node) {
  return node.textContent;
}

function findAll(node, tagName) {
  const out = [];
  const walk = (n) => {
    if (!n || !n.children) return;
    for (const c of n.children) {
      if (c.tagName === tagName) out.push(c);
      walk(c);
    }
  };
  walk(node);
  return out;
}

// ---------- parseMarkdown ----------

test("headings parse with levels", () => {
  const blocks = md.parseMarkdown("# 標題一\n### 標題三");
  assert.equal(blocks.length, 2);
  assert.equal(blocks[0].t, "heading");
  assert.equal(blocks[0].level, 1);
  assert.equal(blocks[1].level, 3);
});

test("inline bold/italic/strike/code parse", () => {
  const blocks = md.parseMarkdown("**粗體**與*斜體*與~~刪除~~與`碼`");
  const p = blocks[0];
  assert.equal(p.t, "p");
  const kinds = p.lines[0].map((tk) => tk.t);
  assert.ok(kinds.includes("strong"), "strong missing: " + kinds);
  assert.ok(kinds.includes("em"), "em missing: " + kinds);
  assert.ok(kinds.includes("del"), "del missing: " + kinds);
  assert.ok(kinds.includes("code"), "code missing: " + kinds);
});

test("links only accept http/https; other protocols stay literal", () => {
  const ok = md.parseMarkdown("[ good](https://example.com/a)");
  const linkTok = ok[0].lines[0].find((tk) => tk.t === "link");
  assert.ok(linkTok, "http link must parse");
  assert.equal(linkTok.href, "https://example.com/a");

  for (const bad of [
    "[x](javascript:alert(1))",
    "[x](data:text/html,<script>)",
    "[x](vbscript:msgbox)",
    "[x](ftp://example.com)",
  ]) {
    const blocks = md.parseMarkdown(bad);
    const anyLink = JSON.stringify(blocks).includes('"t":"link"');
    assert.equal(anyLink, false, "must NOT parse as link: " + bad);
  }
});

test("fenced code blocks keep content verbatim (no inline parsing)", () => {
  const blocks = md.parseMarkdown("```python\n**not bold** `x`\n```");
  assert.equal(blocks.length, 1);
  assert.equal(blocks[0].t, "code");
  assert.equal(blocks[0].lang, "python");
  assert.equal(blocks[0].text, "**not bold** `x`");
});

test("lists, quotes, hr, paragraphs", () => {
  const blocks = md.parseMarkdown(
    "- 甲\n- 乙\n\n1. 一\n2. 二\n\n> 引用\n\n---\n\n段落一\n段落二"
  );
  const types = blocks.map((b) => b.t);
  assert.deepEqual(types, ["ul", "ol", "quote", "hr", "p"]);
  assert.equal(blocks[0].items.length, 2);
  assert.equal(blocks[1].items.length, 2);
  assert.equal(blocks[1].start, 1);
  assert.equal(blocks[4].lines.length, 2, "soft breaks keep lines");
});

test("escapes: backslash before marker stays literal", () => {
  const blocks = md.parseMarkdown("\\*不是斜體\\*");
  const kinds = blocks[0].lines[0].map((tk) => tk.t);
  assert.ok(!kinds.includes("em"), "escaped asterisk must not italicize");
});

// ---------- renderMarkdown（stub document） ----------

test("renderMarkdown builds elements without innerHTML", () => {
  const doc = makeStubDoc();
  const container = doc.createElement("div");
  const n = md.renderMarkdown(
    container,
    "# 標題\n**粗**內文\n\n- 項目一\n- 項目二\n\n```js\ncode()\n```\n\n[連結](https://example.com)",
    doc
  );
  assert.ok(n >= 5, "block count: " + n);
  assert.equal(doc.violations.length, 0, "innerHTML must never be used");
  assert.equal(findAll(container, "H1").length, 1);
  assert.equal(findAll(container, "STRONG").length, 1);
  assert.equal(findAll(container, "UL").length, 1);
  assert.equal(findAll(container, "LI").length, 2);
  assert.equal(findAll(container, "PRE").length, 1);
  const a = findAll(container, "A");
  assert.equal(a.length, 1);
  assert.equal(a[0].attrs.href, "https://example.com");
  assert.equal(a[0].attrs.rel, "noopener noreferrer");
  assert.equal(a[0].attrs.target, "_blank");
});

test("XSS: raw HTML in body renders as inert text, never elements", () => {
  const doc = makeStubDoc();
  const container = doc.createElement("div");
  md.renderMarkdown(
    container,
    "<script>alert(1)</script>\n<img src=x onerror=alert(2)>",
    doc
  );
  assert.equal(doc.violations.length, 0);
  assert.equal(findAll(container, "SCRIPT").length, 0, "no script element");
  assert.equal(findAll(container, "IMG").length, 0, "no img element");
  const txt = textOf(container);
  assert.ok(txt.includes("<script>"), "script tag must appear as literal text");
  assert.ok(txt.includes("<img"), "img tag must appear as literal text");
});

test("XSS: javascript: href never becomes an anchor", () => {
  const doc = makeStubDoc();
  const container = doc.createElement("div");
  md.renderMarkdown(container, "[click](javascript:alert(1))", doc);
  assert.equal(findAll(container, "A").length, 0);
  assert.equal(doc.violations.length, 0);
});

test("isSafeHref boundary", () => {
  assert.equal(md.isSafeHref("https://x.com"), true);
  assert.equal(md.isSafeHref("http://x.com"), true);
  assert.equal(md.isSafeHref("HTTPS://X.COM"), true);
  assert.equal(md.isSafeHref("javascript:alert(1)"), false);
  assert.equal(md.isSafeHref("data:text/html,x"), false);
  assert.equal(md.isSafeHref(""), false);
  assert.equal(md.isSafeHref(null), false);
});

// ---------- markdownToPlain ----------

test("markdownToPlain strips markers, keeps text", () => {
  const src = [
    "# 標題",
    "**粗**與*斜*與`碼`與~~剔~~",
    "- 項目",
    "1. 有序",
    "> 引用",
    "[文字](https://example.com)",
    "```",
    "代碼",
    "```",
  ].join("\n");
  const plain = md.markdownToPlain(src);
  for (const needle of ["標題", "粗", "斜", "碼", "剔", "項目", "有序", "引用", "文字", "https://example.com", "代碼"]) {
    assert.ok(plain.includes(needle), "missing: " + needle);
  }
  for (const bad of ["**", "~~", "`", "> ", "# ", "- 項目"]) {
    assert.equal(plain.includes(bad), false, "marker left: " + JSON.stringify(bad));
  }
});

test("css export is a non-empty string", () => {
  assert.equal(typeof md.css, "string");
  assert.ok(md.css.includes(".uaf-md-"));
});