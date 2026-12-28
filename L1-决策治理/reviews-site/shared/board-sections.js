/* 总裁工作台 · 公共渲染段（唯一实现，8300 与 DSH 两侧共用同一份）
 *
 * 由来（总裁 2026-11-21）：
 *   「DSH 和 8300 同一套渲染代码，这个到底落实了没有？说过多少遍了。」
 *   前面几轮我做的是「文案同源 + 两边各写一遍渲染」——那不是同一套代码，是两次抄写。
 *   本文件是真正的收敛点：**渲染函数只有这里一份**，两侧只能调用，不能复制。
 *
 * 规则（改这里之前先读）：
 *   1. 本文件不许依赖任何框架（React / 自定义元素 / 任何全局库），只输出 HTML 字符串。
 *   2. 加字段必须在服务端（reviews-site/serve.py）先有值；本文件只负责排版，不造数据。
 *   3. 缺字段写「未标注 / 未指定」，不许静默留空（不知道 ≠ 没有）。
 *   4. 改完必须两侧都验：8300 /todo.html 与 DSH 总裁工作台各截一次。
 */
(function () {
  "use strict";

  function esc(s) {
    return String(s === undefined || s === null ? "" : s)
      .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;").replace(/'/g, "&#39;");
  }

  function acctText(it) {
    if (!it) return "";
    if (it.accountability_text) return String(it.accountability_text);
    // 服务端没给（老接口 / 缓存响应）时的兜底：字段拼装，仍只在这一处拼
    var by = it.submitted_by || "未标注";
    var ex = it.executor || "未指定";
    var ts = String(it.submitted_at || "").slice(0, 16).replace("T", " ");
    return "提交 " + by + "（问细节找他） · 执行 " + ex + (ts ? " · 提交时间 " + ts : "");
  }

  /** 卡面「谁提交的 / 裁完谁执行」一行 */
  function accountabilityHtml(it) {
    var t = acctText(it);
    if (!t) return "";
    return '<div class="bs-acct" style="font-size:11px;color:#5a6b7a;margin-top:3px">' + esc(t) + "</div>";
  }

  /** 已裁未闭环区：按执行人分组。items: [{id,status,executor,title,by,since,line}] */
  function awaitingClosureHtml(items, opts) {
    opts = opts || {};
    if (!items || !items.length) return "";
    var limit = opts.perGroup || 12;
    var groups = {}, order = [];
    items.forEach(function (r) {
      var who = (r && r.executor) || "未指定";
      if (!groups[who]) { groups[who] = []; order.push(who); }
      groups[who].push(r);
    });
    // 分组计数在此聚合（数据来自服务端 blocked_on，不另判）
    var boCount = {}, boOrder = [], maxAge = null, unknownAge = 0;
    items.forEach(function (r) {
      var bo = (r && r.blocked_on) || "未分类";
      if (!boCount[bo]) { boCount[bo] = 0; boOrder.push(bo); }
      boCount[bo]++;
      if (r && typeof r.age_days === "number") { if (maxAge === null || r.age_days > maxAge) maxAge = r.age_days; }
      else if (r && r.age_days === "unknown") unknownAge++;
    });
    var boLine = boOrder.map(function (k) { return k + " " + boCount[k]; }).join(" / ");
    var ageLine = (maxAge === null ? "" : "；最老 " + maxAge + " 天") + (unknownAge ? "（" + unknownAge + " 张时长未知）" : "");
    var out = '<div class="bs-aw" style="margin-top:14px;padding-top:12px;border-top:2px solid #d8e2ec">'
      + '<h3 style="margin:0 0 2px;font-size:13px;color:#2c5f8a">🕓 已裁未闭环 · ' + items.length
      + " 项（裁决已下、执行未完 ⇒ 按执行人跟踪）</h3>"
      + '<div class="bs-aw-sum" style="font-size:11px;color:#7a8a99;margin-bottom:8px">' + esc(boLine + ageLine) + "</div>";
    order.forEach(function (who) {
      var rows = groups[who];
      out += '<div style="margin-bottom:10px">'
        + '<div style="font-size:12px;font-weight:600;margin-bottom:4px;color:#445">执行人 ' + esc(who)
        + " · " + rows.length + " 项</div>";
      rows.slice(0, limit).forEach(function (r) {
        var line = r.line || ((r.id || "") + " [" + (r.status || "") + "] " + String(r.title || "").slice(0, 70));
        out += '<div style="font-size:12px;padding:3px 0;border-bottom:1px solid #e8edf2;color:#667">'
          + esc(line) + "</div>";
      });
      if (rows.length > limit) {
        out += '<div style="font-size:11px;color:#889;margin-top:2px">… 还有 ' + (rows.length - limit) + " 项</div>";
      }
      out += "</div>";
    });
    return out + "</div>";
  }

  /** 8300 的折叠区形态：同一份标题与分组，只是外面套 details（标题仍只写一次） */
  function awaitingClosureDetailsHtml(items, opts) {
    var inner = awaitingClosureHtml(items, opts);
    if (!inner) return "";
    var n = (items || []).length;
    var head = '<summary style="cursor:pointer;font-size:13px;font-weight:600;color:#2c5f8a">'
      + "🕓 已裁未闭环 · " + n + " 项（裁决已下、执行未完 ⇒ 按执行人跟踪）</summary>";
    // 去掉内部重复的 h3，避免折叠区里出现两遍标题
    inner = inner.replace(/<h3[^>]*>[\s\S]*?<\/h3>/, "");
    return '<details class="sec" style="margin-top:14px">' + head + inner + "</details>";
  }

  var BS = { esc: esc, acctText: acctText, accountabilityHtml: accountabilityHtml, awaitingClosureHtml: awaitingClosureHtml, awaitingClosureDetailsHtml: awaitingClosureDetailsHtml };
  if (typeof window !== "undefined") window.BoardSections = BS;
  if (typeof module !== "undefined" && module.exports) module.exports = BS;
})();
