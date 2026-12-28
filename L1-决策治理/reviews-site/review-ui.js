/* reviews-site 评审工作台 UI — 文档内批注 + 裁决（纯原生，无依赖） */
(function () {
  "use strict";
  var DOC = (location.pathname.split("/").pop() || "").replace(/\.html$/i, "") || "index";

  /* 嵌入模式：被别的页面用 iframe 套着，或显式 ?embed=1 时，不注入浮层「评审工作台」。
     原因（2026-12-03）：浮层 .rv-panel 是 position:fixed; right:14px; width:370px，
     只有 window.innerWidth>1100 才给 html 加 .rv-open 让出 400px 安全带；
     窄容器（3081 侧栏 iframe，约 590px）下安全带不加，浮层就压住宿主自己的右栏
     —— WORKFLOW 工作台的「人工介入」正是被它压住的。 */
  var EMBED = /(^|[?&])embed=1(&|#|$)/.test(location.search) || (function () {
    try { return window.self !== window.top; } catch (e) { return true; }
  })();
  /* 显式关掉浮层：页面加 <meta name="rv-float" content="off"> 即可。
     用途：功能库/映射看板这类**纯浏览页**不需要浮层（它会压住右侧树）。 */
  var FLOAT_OFF = !!document.querySelector('meta[name="rv-float"][content="off"]');
  if (EMBED || FLOAT_OFF) return;

  function el(tag, cls, text) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text != null) e.textContent = text;
    return e;
  }
  function ts(s) {
    try { return new Date(s).toLocaleString("zh-CN", { hour12: false }); }
    catch (e) { return s || ""; }
  }
  function ensureToken() {
    var t = localStorage.getItem("cog_token");
    if (t) return t;
    t = window.prompt("粘贴总裁工作台令牌（首次写操作需要）");
    if (!t) throw new Error("no token");
    t = t.trim();
    localStorage.setItem("cog_token", t);
    return t;
  }
  async function api(path, body) {
    var opt = body
      ? { method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify(body) }
      : {};
    if (body) {
      try {
        opt.headers = Object.assign({}, opt.headers || {}, { "X-Cog-Token": ensureToken() });
      } catch (e) {
        alert("未授权：请先设置令牌");
        throw e;
      }
    }
    var r = await fetch(path, opt);
    if (r.status === 403) {
      var code = "";
      try { var j = await r.clone().json(); code = (j && j.error && j.error.code) || ""; } catch (e) {}
      // 2026-12-04 同 auth-fetch 的口径：只在令牌真的无效时清；否则一次手滑永久失效
      if (code === "TOKEN_INVALID" && body) localStorage.removeItem("cog_token");
      if (code === "TOKEN_MISSING") alert("还没设置总裁令牌：请刷新页面后按提示粘贴 ~/.config/cog/web-token");
      else if (code === "TOKEN_INVALID") alert("总裁令牌无效（已清除）：请重试并粘贴 ~/.config/cog/web-token");
      else alert("未授权（" + (code || "FORBIDDEN") + "）：该动作仅授权身份可做");
    }
    var data;
    try { data = await r.json(); } catch (e) { data = { ok: false, error: "no json" }; }
    if (!r.ok && !data.error) data.error = r.status;
    return data;
  }

  function collectAnchors() {
    var out = ["全文/全局"];
    var seen = {};
    var hs = document.querySelectorAll("h1, h2, h3");
    for (var i = 0; i < hs.length && out.length < 80; i++) {
      var t = (hs[i].textContent || "").trim().slice(0, 60);
      if (t && !seen[t]) { seen[t] = 1; out.push(t); }
    }
    return out;
  }

  /* ---------- 问题闭环 tab（提出人/时间/等级/描述/作者答复/闭环状态） ---------- */
  function sevClass(s) { return s === "高" ? "high" : (s === "低" ? "low" : "med"); }
  function stClass(s) { return s === "已闭环" ? "done" : (s.indexOf("已答复") === 0 ? "pending" : "open"); }

  function buildIssueTab(body, msgEl) {
    var wrap = el("div");
    var selRow = el("div", "rv-row");
    var sel = el("select", "rv-sel");
    collectAnchors().forEach(function (a) { sel.appendChild(el("option", null, a)); });
    selRow.appendChild(sel);
    var sevRow = el("div", "rv-row");
    var sev = el("select", "rv-sel");
    ["高（阻断/重大缺陷）", "中（需修正）", "低（建议/润色）"].forEach(function (s) {
      var o = el("option", null, s); o.value = s.charAt(0);
      if (o.value === "中") o.selected = true;
      sev.appendChild(o);
    });
    sevRow.append(el("span", "rv-lbl", "等级"), sev);
    var propRow = el("div", "rv-row");
    var prop = el("input", "rv-sel"); prop.type = "text"; prop.value = "总裁";
    propRow.append(el("span", "rv-lbl", "提出人"), prop);
    var ta = el("textarea", "rv-ta");
    ta.placeholder = "问题描述：对这一节的要求 / 疑问 / 修改意见…";
    var btn = el("button", "rv-btn", "＋ 提出问题（落账本，append-only）");
    var list = el("div");
    wrap.append(selRow, sevRow, propRow, ta, btn, el("div"), list);
    body.appendChild(wrap);

    async function closeIssue(issue, action) {
      if (!confirm((action === "close" ? "确认闭环" : "重新打开") + "问题 #" + issue.seq + "？（闭环事件落账本，留痕）")) return;
      await api("/api/closes", { doc: DOC, target: issue.seq, action: action, by: "总裁" });
      refresh();
    }

    function issueCard(issue) {
      var it = el("div", "rv-issue");
      var head = el("div", "rv-issue-head");
      head.appendChild(el("span", "rv-badge rv-sev-" + sevClass(issue.severity), issue.severity));
      head.appendChild(el("span", "rv-badge rv-st-" + stClass(issue.status), issue.status));
      head.appendChild(el("span", "rv-ts", "#" + issue.seq + " · " + ts(issue.ts)));
      it.appendChild(head);
      it.appendChild(el("div", "rv-meta", "提出人：" + issue.proposer + " · 锚点：" + issue.anchor));
      it.appendChild(el("p", null, issue.text));

      var rr = el("div", "rv-replies");
      rr.appendChild(el("strong", null, "作者答复"));
      if (issue.replies && issue.replies.length) {
        issue.replies.forEach(function (r) {
          rr.appendChild(el("div", "rv-reply", r.author + " · " + ts(r.ts) + "　" + r.text));
        });
      } else {
        rr.appendChild(el("div", "rv-pending", "（待作者答复——AG 巡检写回后在此出现）"));
      }
      it.appendChild(rr);

      var ar = el("input", "rv-sel"); ar.type = "text"; ar.value = "主干·作者";
      var at = el("textarea", "rv-ta"); at.placeholder = "作者答复：说明采纳与否、修改方案（作者 = 成稿模型/AG）…";
      var ab = el("button", "rv-btn", "↩ 作者答复");
      ab.onclick = async function () {
        var t = at.value.trim();
        if (!t) { msgEl.textContent = "答复内容不能为空"; msgEl.className = "rv-msg err"; return; }
        ab.disabled = true;
        try {
          var d = await api("/api/replies",
            { doc: DOC, target: issue.seq, author: ar.value.trim() || "作者", text: t });
          if (d.ok) { at.value = ""; refresh(); }
          else { msgEl.textContent = (d.error || "答复失败") + ""; msgEl.className = "rv-msg err"; }
        } finally { ab.disabled = false; }
      };
      it.append(ar, at, ab);

      var act = el("div", "rv-issue-actions");
      if (issue.status === "已闭环") {
        act.appendChild(el("span", "rv-ts", "闭环于 " + ts(issue.closedAt) + " · " + issue.closedBy));
        var rb = el("button", "rv-btn", "↺ 重新打开");
        rb.onclick = function () { closeIssue(issue, "reopen"); };
        act.appendChild(rb);
      } else {
        var cb = el("button", "rv-btn", "✓ 确认闭环（验收作者答复）");
        cb.onclick = function () { closeIssue(issue, "close"); };
        act.appendChild(cb);
      }
      it.appendChild(act);
      return it;
    }

    async function refresh() {
      msgEl.textContent = "";
      msgEl.className = "rv-msg";
      var rows = (await api("/api/issues?doc=" + encodeURIComponent(DOC))).slice().reverse();
      list.innerHTML = "";
      if (!rows.length) { list.appendChild(el("div", "rv-empty", "（暂无问题——提出一条试试）")); return; }
      rows.forEach(function (r) { list.appendChild(issueCard(r)); });
    }

    btn.onclick = async function () {
      var text = ta.value.trim();
      if (!text) { msgEl.textContent = "问题描述不能为空"; msgEl.className = "rv-msg err"; return; }
      btn.disabled = true;
      try {
        var d = await api("/api/annotations",
          { doc: DOC, anchor: sel.value, severity: sev.value, proposer: prop.value.trim() || "总裁", text: text });
        if (d.ok) { ta.value = ""; refresh(); }
        else { msgEl.textContent = (d.error || "提交失败") + ""; msgEl.className = "rv-msg err"; }
      } finally { btn.disabled = false; }
    };
    refresh();
    return { refresh: refresh };
  }

  /* ---------- 裁决 tab ---------- */
  function buildVerdictTab(body, msgEl) {
    var wrap = el("div", "rv-verdicts");
    var banner = el("div");
    var radios = el("div", "rv-radio");
    var choices = [["GO", "GO"], ["NO-GO", "NO-GO"], ["CONDITIONAL", "有条件 GO"]];
    choices.forEach(function (c, i) {
      var id = "rvd-" + i, lbl = el("label");
      var inp = el("input");
      inp.type = "radio"; inp.name = "rverdict"; inp.id = id; inp.value = c[0];
      if (i === 0) inp.checked = true;
      lbl.append(inp, c[1]);
      radios.appendChild(lbl);
    });
    var cta = el("textarea", "rv-ta");
    cta.placeholder = "条件 / 裁决说明（有条件 GO 时必填；建议写明范围与时限）";
    var btn = el("button", "rv-btn", "⚖ 提交裁决（落流水，不可撤销需人工补录）");
    var hist = el("div");
    wrap.append(banner, radios, cta, btn, el("div"), hist);
    body.appendChild(wrap);

    async function refreshVerdict() {
      msgEl.textContent = "";
      var rows = (await api("/api/verdicts?doc=" + encodeURIComponent(DOC))).slice().reverse();
      banner.innerHTML = "";
      if (rows.length) {
        var latest = rows[0];
        var b = el("div", "rv-banner " + latest.decision,
          latest.decision + " · #" + latest.seq + " · " + ts(latest.ts));
        if (latest.conditions) b.textContent += "\n" + latest.conditions;
        banner.appendChild(b);
      } else {
        banner.appendChild(el("div", "rv-empty", "（本文件尚无裁决）"));
      }
      hist.innerHTML = "";
      rows.slice(1).reverse().forEach(function (r) {
        var it = el("div", "rv-item");
        it.append(r.decision + (r.conditions ? " — " + r.conditions : ""));
        it.appendChild(el("span", "rv-ts", "#" + r.seq + " · " + ts(r.ts)));
        hist.appendChild(it);
      });
    }
    btn.onclick = async function () {
      var decision = (document.querySelector('input[name="rverdict"]:checked') || {}).value;
      var conditions = cta.value.trim();
      if (decision === "CONDITIONAL" && !conditions) {
        msgEl.textContent = "有条件裁决：请填写条件"; msgEl.className = "rv-msg err"; return;
      }
      if (!confirm("向裁决流水提交「" + DOC + "」= " + decision + " ？（总裁裁决留痕，提交即生效）")) return;
      btn.disabled = true;
      try {
        var d = await api("/api/verdicts",
          { doc: DOC, decision: decision, conditions: conditions });
        if (d.ok) { cta.value = ""; refreshVerdict(); }
      } finally { btn.disabled = false; }
    };
    refreshVerdict();
    return { refresh: refreshVerdict };
  }

  /* ---------- 面板装配 ---------- */
  function panel() {
    var fab = el("button", "rv-fab", "✎ 问题 ⚖ 裁决");
    var p = el("div", "rv-panel");
    var head = el("div", "rv-head");
    head.appendChild(el("strong", null, "评审工作台"));
    var x = el("button", "rv-x", "✕");
    x.title = "收起（右上角 ✎ 恢复）";
    x.onclick = function () { p.style.display = "none"; fab.classList.add("show");
      document.documentElement.classList.remove("rv-open"); };
    head.appendChild(x);
    p.appendChild(head);
    p.appendChild(el("div", "rv-doc", DOC));
    var tabs = el("div", "rv-tabs");
    var tAnn = el("button", "rv-tab on", "问题");
    var tVer = el("button", "rv-tab", "裁决");
    tabs.append(tAnn, tVer);
    p.appendChild(tabs);
    var body = el("div");
    var msg = el("div", "rv-msg");
    p.appendChild(body);
    p.appendChild(msg);
    p.appendChild(el("div", "rv-note", "闭环：您提出问题（等级/提出人）→ 作者答复 → 您确认闭环 · AG 巡检写回作者答复 · 全部 append-only 留痕"));
    document.body.append(fab, p);
    var state;
    async function switchTab(verdict) {
      tAnn.classList.toggle("on", !verdict);
      tVer.classList.toggle("on", verdict);
      body.innerHTML = "";
      if (verdict) state.v = buildVerdictTab(body, msg);
      else state.a = buildIssueTab(body, msg);
    }
    state = { a: null, v: null };
    tAnn.onclick = function () { switchTab(false); };
    tVer.onclick = function () { switchTab(true); };
    fab.onclick = function () { p.style.display = ""; fab.classList.remove("show");
      document.documentElement.classList.add("rv-open"); };
    // 手机（窄屏）：浮层不进屏，只留右上角 FAB；点开才展开（总裁 2026-12-04：手机打开链接要看页面，
    // 不能让 370px 浮层糊住整屏 —— 实测 390px 宽的屏上它盖掉 95% 内容）
    if (window.innerWidth > 1100) document.documentElement.classList.add("rv-open");
    else { p.style.display = "none"; fab.classList.add("show"); }
    switchTab(false);
  }
  if (document.readyState === "loading")
    document.addEventListener("DOMContentLoaded", panel);
  else panel();
})();
