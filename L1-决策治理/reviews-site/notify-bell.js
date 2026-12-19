/* notify-bell.js —— 站内通知（2026-12-04 总裁定口径）
 *
 * 三档打扰：
 *   即时（红）：待你裁（卡住别人）/ 有人 @你
 *   红点（蓝）：评论、状态变化 —— 只计数，不弹
 *   日报：昨日汇总（一次）
 *
 * 设计约束：
 *  - 不弹系统通知、不响铃（浏览器没有该能力，且总裁要的是「不被打扰」）
 *  - 只读 GET /api/notify；「全部已读」才 POST /api/notify/ack（需令牌，走 auth-fetch.js）
 *  - 每页零配置挂载：<script src="/notify-bell.js" defer></script>
 */
(function () {
  "use strict";
  if (window.__vcNotifyBell) return;
  window.__vcNotifyBell = 1;

  var POLL = 60000;
  var state = { data: null, open: false };

  function el(tag, style, text) {
    var e = document.createElement(tag);
    if (style) e.style.cssText = style;
    if (text != null) e.textContent = text;
    return e;
  }
  function fmtTs(s) {
    if (!s) return "";
    return String(s).replace("T", " ").slice(0, 16);
  }
  function esc(s) { return String(s == null ? "" : s); }

  var wrap = el("div", "position:fixed;right:16px;bottom:16px;z-index:9999;font:13px/1.5 system-ui,'Noto Sans CJK SC',sans-serif");
  var btn = el("button", "display:flex;align-items:center;gap:6px;padding:8px 12px;border-radius:22px;border:1px solid #d0d7de;" +
    "background:#fff;color:#24292f;cursor:pointer;box-shadow:0 2px 10px rgba(16,24,40,.12)");
  var badge = el("span", "min-width:18px;height:18px;line-height:18px;border-radius:9px;background:#8b949e;color:#fff;" +
    "font-size:11px;text-align:center;padding:0 5px;display:none");
  var label = el("span", null, "通知");
  btn.appendChild(label); btn.appendChild(badge);
  wrap.appendChild(btn);

  var panel = el("div", "display:none;position:absolute;right:0;bottom:48px;width:min(420px,92vw);max-height:70vh;overflow-y:auto;" +
    "background:#fff;border:1px solid #d0d7de;border-radius:12px;box-shadow:0 8px 30px rgba(16,24,40,.18)");
  wrap.appendChild(panel);
  document.addEventListener("DOMContentLoaded", function () { document.body.appendChild(wrap); });

  function render() {
    var d = state.data || {};
    var urgent = d.urgent || [], recent = d.recent || [], digest = d.digest || {};
    var un = (typeof d.urgent_n === "number" ? d.urgent_n : urgent.length), rn = recent.length;
    badge.style.display = (un + rn) ? "inline-block" : "none";
    badge.textContent = String(un + rn);
    badge.style.background = un ? "#cf222e" : "#0969da";

    var h = [];
    h.push("<div style='padding:10px 12px;border-bottom:1px solid #eaeef2;display:flex;justify-content:space-between;align-items:center'>");
    h.push("<b>通知</b><span style='color:#57606a;font-size:12px'>" + esc(fmtTs(d.generated)) + "</span></div>");

    if (un) {
      h.push("<div style='padding:8px 12px;background:#fff5f5;color:#cf222e;font-size:12px'><b>待你裁 / @你（" + un + "）</b>——卡住别人的事，只有你能拍。"
        + (un > urgent.length ? "　下面只列最新 " + urgent.length + " 条" : "") + "</div>");
      urgent.slice(0, 12).forEach(function (x) {
        h.push("<a href='" + esc(x.url || "#") + "' style='display:block;padding:8px 12px;border-bottom:1px solid #f0f3f6;text-decoration:none;color:#24292f'>" +
          "<div style='font-size:12px;color:" + (x.kind === "mention" ? "#8250df" : "#cf222e") + "'>" +
          (x.kind === "mention" ? "@你 · " : "待裁 · ") + esc(x.id) + " " + esc(fmtTs(x.ts)) + "</div>" +
          "<div>" + esc(x.title) + "</div>" +
          (x.text ? "<div style='color:#57606a;font-size:12px'>" + esc(x.text) + "</div>" : "") + "</a>");
      });
    }

    h.push("<div style='padding:8px 12px;background:#f6f8fa;font-size:12px;color:#57606a'><b>红点（" + rn + "）</b>——评论与状态变化，不打扰你</div>");
    if (!rn) h.push("<div style='padding:10px 12px;color:#8b949e'>没有新变化</div>");
    recent.slice(0, 20).forEach(function (x) {
      h.push("<a href='" + esc(x.url || "#") + "' style='display:block;padding:8px 12px;border-bottom:1px solid #f0f3f6;text-decoration:none;color:#24292f'>" +
        "<div style='font-size:12px;color:#57606a'>" + (x.kind === "comment" ? "评论" : "状态") + " · " + esc(x.id) + " · " + esc(x.who) + " " + esc(fmtTs(x.ts)) + "</div>" +
        "<div>" + esc(x.title) + "</div>" +
        (x.text ? "<div style='color:#57606a;font-size:12px'>" + esc(x.text) + "</div>" : "") + "</a>");
    });

    h.push("<div style='padding:8px 12px;background:#f6f8fa;font-size:12px;color:#57606a'><b>昨日汇总（" + esc(digest.date || "") + "）</b></div>");
    h.push("<div style='padding:10px 12px;color:#57606a;font-size:12px'>共 " + esc(digest.n || 0) + " 条：评论 " +
      esc((digest.by_kind || {}).comment || 0) + " · 状态 " + esc((digest.by_kind || {}).status || 0) +
      " · @你 " + esc((digest.by_kind || {}).mention || 0) + " · 待裁 " + esc((digest.by_kind || {}).ruling || 0) + "</div>");

    h.push("<div style='padding:10px 12px;display:flex;gap:8px;justify-content:flex-end'>" +
      "<button id='vcNtfAck' style='padding:5px 12px;border-radius:8px;border:1px solid #d0d7de;background:#fff;cursor:pointer'>全部标为已读</button></div>");
    panel.innerHTML = h.join("");

    var ack = panel.querySelector("#vcNtfAck");
    if (ack) ack.addEventListener("click", function () {
      fetch("/api/notify/ack", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ ts: new Date().toISOString().replace("Z", "+00:00") }) })
        .then(function () { return load(true); })
        .catch(function () {});
    });
  }

  function load(keepOpen) {
    fetch("/api/notify", { cache: "no-store" })
      .then(function (r) { return r.json(); })
      .then(function (d) { state.data = d; if (!keepOpen) state.open = state.open; render(); })
      .catch(function () {});
  }

  btn.addEventListener("click", function () {
    state.open = !state.open;
    panel.style.display = state.open ? "block" : "none";
    if (state.open) load(true);
  });

  load(false);
  setInterval(function () { load(false); }, POLL);
})();
