/**
 * <ruling-card> —— 裁决卡唯一渲染源（TSK-GRV-0343 · 总裁 2026-11-18「搞成一份，到处生效」）
 *
 * 用法（8300 页面 / DSH 面板共用同一份文件，不拷副本）：
 *   <ruling-card></ruling-card>
 *   <script type="module" src="/shared/ruling-card.js"></script>
 *   <script type="module">
 *     import { setRulingCardData } from "/shared/ruling-card.js";
 *     const el = document.querySelector("ruling-card");
 *     el.data = item;              // 或者 el.setAttribute("data", JSON.stringify(item))
 *   </script>
 *
 * 字段（V2 规范 §2）：title/background/stakes/description/root_cause/actions/impact/
 *                    options(label+detail+recommended)/recommendation/evidence_refs
 * 兼容旧字段：kind/id/severity/status/owner/note/action
 *
 * 设计约束：
 *   - 纯自定义元素，零第三方依赖（DSH 面板与 8300 都能直接 import）
 *   - 阴影 DOM 自带样式，不污染宿主页面；两张页面不得再写第二份卡面渲染
 *   - 只渲染「读」，不绑定裁决动作（按钮/写回留在宿主页，避免两处逻辑分叉）
 */

const FIELD_LABELS = {
  background: "背景",
  stakes: "要你裁",
  description: "描述",
  root_cause: "根因",
  actions: "措施",
  impact: "影响",
  recommendation: "建议",
  evidence_refs: "证据",
};

const CSS = `
.ruling-card, ruling-card { display:block; font:14px/1.6 system-ui,-apple-system,"PingFang SC","Microsoft YaHei",sans-serif; color:#222; }
.rc-card{background:#fff; border-radius:10px; padding:14px 16px; box-shadow:0 1px 3px rgba(0,0,0,.08); }
.rc-card h3 { margin:0 0 6px; font-size:15px; }
.rc-meta { color:#666; font-size:12px; margin-bottom:8px; }
.rc-sev-hi { color:#c62828; font-weight:700; }
.rc-sev-mid { color:#ef6c00; font-weight:700; }
.rc-sev-lo { color:#2e7d32; font-weight:700; }
.rc-blk { margin:8px 0; }
.rc-lbl { display:inline-block; min-width:56px; padding:0 6px; margin-right:6px; border-radius:6px;
       background:#efe6d3; color:#5a3e2b; font-size:12px; font-weight:700; }
.rc-body { white-space:pre-wrap; }
.rc-opt { display:flex; gap:8px; align-items:flex-start; padding:6px 8px; margin:6px 0;
       border:1px solid #e3e8ee; border-radius:8px; background:#fafcff; }
.rc-badge { flex:0 0 auto; min-width:20px; text-align:center; background:#4a90d9; color:#fff;
         border-radius:6px; font-size:12px; font-weight:700; padding:0 5px; }
.rc-rec { background:#e8f5e9; color:#2e7d32; border-radius:6px; padding:0 6px; font-size:12px; font-weight:700; }
.rc-opt-detail { white-space:pre-wrap; }
.rc-evidence a { color:#0b57d0; }
.rc-empty { color:#999; font-style:italic; }
`;

const esc = (s) =>
  String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

function optText(o) {
  if (o == null) return "";
  if (typeof o === "string") return o;
  const label = o.label || o.id || "";
  const detail = o.detail || o.desc || o.text || "";
  return detail ? `${label} — ${detail}` : label;
}

// ★ 2026-12-05 13:0x（总裁实拍：带 A/B/C 的卡上只有一个「同意」按钮）：
//   字母判定太窄 —— 只认「A：」「A.」；上台的选项常写成「加字段但只记录不拦」（无前缀）
//   或「甲·先并派发口」（中文序数）。卡面因此连 A/B/C 徽标都不显示，总裁无从对应。
//   修法与 todo.html 同口径：先认前缀（英文字母 / 中文甲乙丙 / 数字），认不出**按位置补 A/B/C**。
//   位置补字母是安全的：后端 choice 取值域就是 A/B/C，第 i 个选项本来就对应第 i 个字母。
const _ZH = { "甲": 0, "乙": 1, "丙": 2, "丁": 3 };
function optLetter(o, i) {
  const t = optText(o);
  let m = /^\s*([A-Z])\s*(?:[：:．.、)）]|$)/.exec(t) || /^\s*([A-Z])\s+\S/.exec(t);
  if (m) return m[1];
  m = /^\s*([甲乙丙丁])\s*[·・:：.．、]/.exec(t);
  if (m) return "ABCD"[_ZH[m[1]]] || "";
  m = /^\s*(\d)\s*[·・:：.．、)）]/.exec(t);
  if (m) return "ABCD"[(+m[1]) - 1] || "";
  return (typeof i === "number") ? ("ABCDEFGHIJ"[i] || "") : "";
}

function isRecommended(o) {
  return Boolean((o && typeof o === "object" && o.recommended) || /（推荐）|\(推荐\)/.test(optText(o)));
}

function cleanText(o) {
  let t = optText(o);
  if (optLetter(o)) t = t.replace(/^\s*[A-Z]\s*[：:．.]\s*/, "");
  return t.replace(/（推荐）|\(推荐\)/g, "").trim();
}

const SECTION_LABELS = {
  "问题": "title",
  "背景": "background",
  "要您裁": "stakes",
  "描述": "description",
  "根因": "root_cause",
  "措施": "actions",
  "不裁会怎样": "impact",
  "决策建议": "recommendation",
};

// 把「【问题】…【背景】…」这种整段 blob 切成 {段名: 正文}
// 【容错规则，必须保留】2026-11-18（QWFN2 16:3x 实锤）：
//   splitSections 原按「换行」切段。若写卡人把六段写在同一行（整段 0 换行，用「。」连接），
//   只有第一段能被识别，其余五段被当成首段正文吞掉 —— 页面表现为「只显示 1 段」，
//   而 API / 台账里数据是六段齐全的。这种故障最难查（数据、接口、amend 全都正常）。
//   因此：单行 blob（无换行且含【）先在每个【前补换行，再按原逻辑切段。
function splitSections(text) {
  const out = {};
  let src = String(text || "");
  if (src.indexOf("\n") === -1) {
    // 单行 blob：除串首外，每个「【」前补一个换行（等价于人工把六段拆行）
    src = src.replace(/(?!^)【/g, "\n【");
  }
  const lines = src.split("\n");
  let cur = null;
  let buf = [];
  const flush = () => {
    if (cur) out[cur] = buf.join("\n").trim();
  };
  for (const line of lines) {
    const t = line.trim();
    const m = /^【([^】]{1,20})】(.*)$/.exec(t);
    if (m) {
      flush();
      cur = m[1];
      buf = m[2].trim() ? [m[2].trim()] : [];
    } else if (cur) {
      buf.push(t);
    }
  }
  flush();
  return out;
}

function parseOptionLines(text) {
  const sec = splitSections(text)["选项"] || "";
  const out = [];
  for (const line of sec.split("\n")) {
    const t = line.trim();
    const m = /^([A-Z])[\s：:.\-—]+(.+)$/.exec(t);
    if (m) out.push({ label: m[1] + "：" + m[2].slice(0, 80), detail: m[2] });
  }
  return out;
}

/**
 * 一卡一份正文（0343 修：background 若是含【…】段的整段 blob，就不能和结构化字段各渲染一遍）。
 * 取值优先级：结构化字段 > 从 blob 解析出的同名字段；每个字段只渲染一次。
 */
function bodyHtml(it) {
  // 0345-B 修（2026-11-18，QWFN2 16:4x 报 0337/0338 只渲染 4 段）：
  // 原来只从 it.background 切段；一旦某张卡的 background 不含【…】标记（数据只落在 note），
  // 背景/描述/根因/措施 会全空，页面只剩 title→问题 / stakes→要您裁 / impact→不裁会怎样 / options→选项。
  // 修法：note 作为同构回退源，background 优先、缺的段由 note 补齐（两处都是「六段整段 blob」时等价）。
  const blobBg = splitSections(it.background);
  const blobNote = splitSections(it.note);
  const blob = Object.assign({}, blobNote, blobBg);
  const pick = (field, sectionName) => {
    const direct = it[field];
    if (direct) return Array.isArray(direct) ? direct.map((x) => `· ${optText(x)}`).join("\n") : String(direct);
    const fromBlob = blob[sectionName];
    return fromBlob ? String(fromBlob) : "";
  };

  const parts = [];
  const qText = it.title || blob["问题"] || "";
  if (qText) parts.push(`<div class="rc-blk"><span class="rc-lbl">【问题】</span><span class="rc-body">${esc(String(qText))}</span></div>`);
  const bgText = blob["背景"] ? String(blob["背景"]) : "";
  if (bgText) {
    parts.push(`<div class="rc-blk"><span class="rc-lbl">【背景】</span><span class="rc-body">${esc(bgText)}</span></div>`);
  }
  for (const [field, label, sectionName] of [
    ["stakes", "【要您裁】", "要您裁"],
    ["description", "【描述】", "描述"],
    ["root_cause", "【根因】", "根因"],
    ["actions", "【措施】", "措施"],
    ["impact", "【不裁会怎样】", "不裁会怎样"],
  ]) {
    const v = pick(field, sectionName);
    if (v) parts.push(`<div class="rc-blk"><span class="rc-lbl">${label}</span><span class="rc-body">${esc(v)}</span></div>`);
  }

  // 选项：优先结构化 options；没有就从 blob 的【选项】段解析
  const opts = Array.isArray(it.options) && it.options.length ? it.options : parseOptionLines(it.background);
  if (opts.length) {
    const rows = opts.map((o, i) => {
      const L = optLetter(o, i);
      const rec = isRecommended(o) ? ' <span class="rc-rec">推荐</span>' : "";
      return `<div class="rc-opt">${L ? `<span class="rc-badge">${L}</span>` : ""}<span class="rc-opt-detail">${esc(cleanText(o))}</span>${rec}</div>`;
    });
    parts.push(`<div class="rc-blk"><span class="rc-lbl">【选项】</span>${rows.join("")}</div>`);
  }

  const rec = it.recommendation || blob["决策建议"];
  if (rec) parts.push(`<div class="rc-blk"><span class="rc-lbl">【决策建议】</span><span class="rc-body">${esc(String(rec))}</span></div>`);

  const ev = Array.isArray(it.evidence_refs) ? it.evidence_refs : it.evidence_refs ? [it.evidence_refs] : [];
  if (ev.length) {
    const links = ev.map((e) => {
      const t = String(e);
      return /^(https?:|\/)/.test(t) ? `<a href="${esc(t)}" target="_blank" rel="noopener">${esc(t)}</a>` : esc(t);
    });
    parts.push(`<div class="rc-blk rc-evidence"><span class="rc-lbl">【证据】</span>${links.join(" · ")}</div>`);
  }

  // 兜底：既没有结构化字段也没有【】段 → 原文照排（不重复，因为 bgText 已为空时才走这里）
  if (!parts.length && it.note) parts.push(`<div class="rc-body">${esc(it.note)}</div>`);
  if (!parts.length) parts.push('<div class="rc-empty">（这条卡片没有可显示的正文）</div>');
  return parts.join("");
}

function render(item, headless) {
  const it = item || {};
  // headless：宿主页已渲染「类型·卡号/标题/状态/责任」时传 true，避免同一张卡出现两遍抬头。
  if (headless) return bodyHtml(it);
  const sevClass = it.severity === "高" ? "rc-sev-hi" : it.severity === "中" ? "rc-sev-mid" : "rc-sev-lo";
  const head = [it.kind, it.id].filter(Boolean).join(" · ");
  const parts = [];
  parts.push(`<h3>${esc(head)}${it.severity ? ` <span class="${sevClass}">[${esc(it.severity)}]</span>` : ""}</h3>`);
  if (it.title) parts.push(`<div class="rc-meta">${esc(it.title)}</div>`);
  const metaBits = [];
  if (it.status) metaBits.push(`状态 ${esc(it.status)}`);
  if (it.owner) metaBits.push(`责任 ${esc(it.owner)}`);
  if (it.doc_link) metaBits.push(`<a href="${esc(it.doc_link)}" target="_blank" rel="noopener">原文 ↗</a>`);
  if (metaBits.length) parts.push(`<div class="rc-meta">${metaBits.join(" · ")}</div>`);
  parts.push(bodyHtml(it));
  return parts.join("");
}

class RulingCard extends HTMLElement {
  static get observedAttributes() {
    return ["data"];
  }

  constructor() {
    super();
    // 规范：自定义元素构造器里不得添加子节点/属性（否则 createElement 直接抛错），
    // DOM 一律在 connectedCallback 里建。
    this._item = null;
    this._card = null;
  }

  static _ensureStyle() {
    if (document.getElementById("ruling-card-style")) return;
    const st = document.createElement("style");
    st.id = "ruling-card-style";
    st.textContent = CSS;
    document.head.appendChild(st);
  }

  _ensureDom() {
    RulingCard._ensureStyle();
    if (!this._card) {
      this.innerHTML = '<div class="rc-card"></div>';
      this._card = this.querySelector(".rc-card");
    }
    return this._card;
  }

  set data(v) {
    this._item = v || null;
    if (this.isConnected) this._paint();
  }

  get data() {
    return this._item;
  }

  attributeChangedCallback(name, _old, value) {
    if (name !== "data") return;
    try {
      this._item = value ? JSON.parse(value) : null;
    } catch {
      this._item = null;
    }
    if (this.isConnected) this._paint();
  }

  connectedCallback() {
    this._ensureDom();
    if (!this._item && this.hasAttribute("data")) {
      try {
        this._item = JSON.parse(this.getAttribute("data"));
      } catch {
        this._item = null;
      }
    }
    this._paint();
  }

  _paint() {
    const card = this._ensureDom();
    if (!card) return;
    card.innerHTML = render(this._item, this.hasAttribute("headless"));
  }
}

if (!customElements.get("ruling-card")) {
  customElements.define("ruling-card", RulingCard);
}

export { RulingCard };
export default RulingCard;
