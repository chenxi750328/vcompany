/* 8300 写型请求令牌注入（总裁 2026-11-19 裁 A）
 * - 非 GET 请求自动加 X-Cog-Token（localStorage['cog_token']）
 * - 首次写操作无 token：弹一次输入框，存 localStorage
 * - 403：明确提示，并清除失效 token
 * 只存 localStorage，不上报、不打日志 */
(function () {
  "use strict";
  var KEY = "cog_token";
  // 版本标记：页面级冒烟门禁用它判「活着的是不是当前版包装器」（浏览器磁盘缓存会让旧脚本继续跑）
  window.__cogAuth = { version: "20261205a", sanitized: true };

  /* 2026-12-04：公网反代路径 /reviews/ → 8300（ECS1 nginx 去前缀）。
     页面在 /reviews/ 下时，页面里的绝对路径（/api/…、/xxx.html、/notify-bell.js）
     会被浏览器解析到域名根，全部 404。这里统一加前缀，一处解决所有页面。
     本机直连（/ 下）BASE 为空，行为完全不变。 */
  var BASE = (function () {
    var m = /^\/([^\/]+)\//.exec(location.pathname);
    return (m && m[1] === "reviews") ? "/reviews" : "";
  })();
  window.__vcBase = BASE;
  function fixUrl(u) {
    if (!BASE || typeof u !== "string") return u;
    if (u.charAt(0) !== "/" || u.indexOf("//") === 0) return u;
    if (u === BASE || u.indexOf(BASE + "/") === 0) return u;
    return BASE + u;
  }
  if (BASE) {
    console.info("[reviews] 子路径模式 BASE=" + BASE);
    // 链接与 iframe：属性层面的绝对路径同样要加前缀（含后续动态插入的节点）
    var ATTRS = ["href", "src"];
    function patchAttrs(root) {
      ATTRS.forEach(function (a) {
        var list = root.querySelectorAll ? root.querySelectorAll("[" + a + '^="/"]') : [];
        Array.prototype.forEach.call(list, function (n) {
          var v = n.getAttribute(a);
          var nv = fixUrl(v);
          if (nv !== v) n.setAttribute(a, nv);
        });
      });
    }
    document.addEventListener("DOMContentLoaded", function () { patchAttrs(document); });
    try {
      new MutationObserver(function (muts) {
        muts.forEach(function (m) {
          Array.prototype.forEach.call(m.addedNodes || [], function (n) {
            if (n.nodeType === 1) {
              if (n.hasAttribute && (n.hasAttribute("href") || n.hasAttribute("src"))) patchAttrs(n.parentNode || document);
              patchAttrs(n);
            }
          });
        });
      }).observe(document.documentElement, { childList: true, subtree: true });
    } catch (e) {}
  }

  var origFetch = window.fetch ? window.fetch.bind(window) : null;
  if (!origFetch) return;
  /* 2026-12-04（总裁 16:33 截图）：点「同意」报
     `Failed to read the 'headers' property from 'RequestInit': String contains non ISO-8859-1 code point`。
     根因：X-Cog-Token 的值来自 localStorage，粘贴时混进了中文/全角/换行 ⇒ **HTTP 头不能带非 Latin-1**，
     fetch 在发出前就抛 TypeError，页面只能显示"请求没发出去"，看起来像按钮坏了。
     修法：取值时清洗成纯 ASCII 令牌（能从「令牌：xxx」里抽出令牌段），自愈写回 localStorage；
     清洗后仍不可编码则抛人话错误，而不是让 TypeError 冒到总裁眼前。 */
  function sanitizeToken(t) {
    var raw = String(t == null ? "" : t);
    var m = raw.match(/[A-Za-z0-9_\-\.\/+=\$]{16,}/);   // 令牌本体：连续 ASCII 且够长
    var cand = m ? m[0] : raw;
    var out = "";
    for (var i = 0; i < cand.length; i++) {
      if (cand.charCodeAt(i) <= 0xff) out += cand.charAt(i);
    }
    return { value: out.trim(), changed: out.trim() !== raw };
  }
  function assertLat1(v) {
    for (var i = 0; i < v.length; i++) if (v.charCodeAt(i) > 0xff) return false;
    return true;
  }
  function ensureToken() {
    var t = sanitizeToken(localStorage.getItem(KEY));
    if (t.changed && t.value) {
      localStorage.setItem(KEY, t.value);                 // 自愈：坏值只清一次，不再每次点击都炸
      console.warn("[cog] 令牌含非 ASCII 字符，已自动清洗并写回（长度 " + t.value.length + "）");
    }
    if (t.value) return t.value;
    // ★ 2026-12-05（总裁 09:4x 截图问「？？」）：此前这里用裸 prompt，且**没说令牌在哪拿**，
    //   而 15 个页面里只有 3 个自带「🔑 设置令牌」按钮 ⇒ 其余 12 个页面上，用户看到的就是一句
    //   「粘贴总裁工作台令牌（首次写操作需要）」——知道要粘贴，但不知道粘什么。
    //   口径：**要求别人出示凭据时，必须同一句话里说清去哪拿**（否则合格用户也会卡住）。
    //   ⇒ 统一走 cogTokenPrompt（文案带 cat 路径），并兜一个悬浮入口（见 installTokenButton）。
    if (!window.cogTokenPrompt()) {
      throw new Error("还没设置总裁令牌：点页面右下角「🔑 令牌」按钮，粘贴 ~/.config/cog/web-token 的内容");
    }
    return sanitizeToken(localStorage.getItem(KEY)).value;
  }
  window.fetch = async function (input, init) {
    init = init || {};
    if (typeof input === "string") input = fixUrl(input);
    else if (input && input.url) { var _u = fixUrl(input.url); if (_u !== input.url) input = new Request(_u, input); }
    var method = String(init.method || "GET").toUpperCase();
    if (method === "GET" || method === "HEAD" || method === "OPTIONS") return origFetch(input, init);
    try {
      var _tok = ensureToken();
      if (!assertLat1(_tok)) {
        throw new Error("令牌含非法字符（HTTP 头只允许 ASCII）：请点「🔑 设置令牌」，只粘贴 ~/.config/cog/web-token 里那一行");
      }
      init.headers = Object.assign({}, init.headers || {}, { "X-Cog-Token": _tok });
    } catch (e) {
      window.alert("未授权：请先设置令牌");
      throw e;
    }
    var res = await origFetch(input, init);
    if (res.status === 403) {
      var code = "";
      try { var j = await res.clone().json(); code = (j && j.error && j.error.code) || ""; } catch (e2) {}
      // 2026-12-04 修正：以前**任何** 403 都清 localStorage ⇒ 一次对不上（哪怕只是别的动作没权限）
      // 就把令牌永久清掉，之后每次点击都只剩「API不可用」。现在只在令牌真的无效时清。
      if (code === "TOKEN_INVALID" && method !== "GET") {
        localStorage.removeItem(KEY);
        window.alert("总裁令牌无效，已清除；请重试并在提示框里粘贴 ~/.config/cog/web-token 的内容");
      } else if (code === "TOKEN_MISSING") {
        window.alert("本页还没设置总裁令牌，请重试并在提示框里粘贴 ~/.config/cog/web-token 的内容");
      } else if (code) {
        window.alert("未授权（" + code + "）：该动作仅授权身份可做");
      }
    }
    return res;
  };
  window.cogTokenClear = function () { localStorage.removeItem(KEY); };
  // 一键设置令牌（供页面上的「设置令牌」按钮调用；设置后原动作需重试一次）
  window.cogTokenSet = function (t) {
    var c = sanitizeToken(t);
    if (c.value) localStorage.setItem(KEY, c.value); else localStorage.removeItem(KEY);
    return Boolean(c.value);
  };
  window.cogTokenPrompt = function () {
    var t = window.prompt("粘贴总裁令牌（本机执行 cat ~/.config/cog/web-token 取那一行）");
    return window.cogTokenSet(t);
  };

  /* ★ 2026-12-05：缺令牌时**任何页面**都自动出现一个「🔑 令牌」悬浮按钮。
     为什么：15 个页面加载本文件，只有 3 个自己做了入口（problem/req/todo），
     其余 12 个页面（agents/decide/index/meeting/pb/reqboard…）缺令牌时**只能靠裸 prompt**，
     取消一次就再无入口。判据：**补救入口不能只存在于弹窗里**（弹窗取消即消失）。
     有令牌则不显示，避免常驻噪音。 */
  function installTokenButton() {
    if (document.getElementById("cog-token-btn")) return;
    if (localStorage.getItem(KEY)) return;               // 已有令牌 ⇒ 不需要入口
    var b = document.createElement("button");
    b.id = "cog-token-btn";
    b.type = "button";
    b.textContent = "🔑 令牌";
    b.title = "缺总裁令牌：点这里粘贴 ~/.config/cog/web-token 的内容（只存本机 localStorage）";
    b.style.cssText = "position:fixed;right:16px;bottom:16px;z-index:2147483000;padding:8px 12px;"
      + "border-radius:8px;border:1px solid #d0d7de;background:#fff;box-shadow:0 2px 8px rgba(0,0,0,.12);"
      + "font:13px/1.2 system-ui,sans-serif;cursor:pointer";
    b.onclick = function () {
      if (window.cogTokenPrompt()) { location.reload(); }
    };
    (document.body || document.documentElement).appendChild(b);
  }
  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", installTokenButton);
  } else {
    installTokenButton();
  }
  window.__cogInstallTokenButton = installTokenButton;
})();
