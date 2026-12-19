/* live-reload.js —— 页面版本变了就自刷新（DSH 侧栏 iframe 专用守卫）
 *
 * 总裁 2026-12-04：「DSH 页面怎么没同步呢」
 * 真因不是服务端（实测 GET 已带 Cache-Control: no-store），而是 **iframe 语义**：
 * DSH 侧栏把 8300 的页面当 iframe 挂着，切页签时 React 复用同一个 iframe 元素，
 * 父页不刷新 ⇒ iframe 里的 DOM 一直是最初加载的那份，改了页面里面也不会变。
 *
 * 做法：每 15s 问一次 /api/page-version?p=<本页文件名>（只回 mtime，几百字节）。
 *   · 版本变了 且 用户没在输入框里 ⇒ 直接 location.reload()（用户看到的就是最新）
 *   · 用户正在输入 ⇒ 右上角冒一条「页面已更新 · 点此刷新」，不打断他打字
 * 不轮询业务数据、不重拉大页，只有 15s 一次的版本探针。
 */
(function () {
  if (window.__liveReloadOn) return;
  window.__liveReloadOn = true;
  var P = location.pathname.split("/").pop() || "index.html";
  if (!/\.html?$/i.test(P)) return;          // 只管 HTML 页
  var V0 = null, timer = null, bar = null;

  function makingInput() {
    var a = document.activeElement;
    if (!a) return false;
    var t = (a.tagName || "").toLowerCase();
    return t === "input" || t === "textarea" || t === "select" || a.isContentEditable;
  }

  function toast() {
    if (bar) return;
    bar = document.createElement("div");
    bar.textContent = "页面已更新 · 点此刷新";
    bar.style.cssText = "position:fixed;right:16px;bottom:16px;z-index:2147483000;background:#2c5f8a;"
      + "color:#fff;font:500 13px/1.6 system-ui,sans-serif;padding:8px 14px;border-radius:20px;"
      + "box-shadow:0 4px 14px rgba(0,0,0,.25);cursor:pointer";
    bar.onclick = function () { location.reload(); };
    document.body.appendChild(bar);
  }

  function probe() {
    fetch("/api/page-version?p=" + encodeURIComponent(P), { cache: "no-store" })
      .then(function (r) { return r.ok ? r.json() : null; })
      .then(function (d) {
        if (!d || !d.v) return;
        if (V0 === null) { V0 = d.v; return; }
        if (d.v === V0) return;
        V0 = d.v;
        if (makingInput()) toast(); else location.reload();
      })
      .catch(function () { /* 服务不可达就先不管，下一轮再说 */ });
  }

  if (document.readyState === "complete") setTimeout(probe, 400);
  else window.addEventListener("load", function () { setTimeout(probe, 400); }, { once: true });
  timer = setInterval(probe, 15000);
  window.__liveReload = { stop: function () { clearInterval(timer); } };
})();
