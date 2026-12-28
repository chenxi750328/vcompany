#!/usr/bin/env python3
"""8300 页面浏览器冒烟：**HTTP 200 ≠ 页面能用**。

2026-12-05 01:2x（总裁截图「资源能力空白」）：`reviews-site/resource.html` 从 11-30 起就是空白，
而 curl 一直 200、服务端日志干净。根因是内联脚本里出现裸 `</script>` + 字符串内真实换行
⇒ 整个 IIFE 解析失败 ⇒ 默认 tab 的 iframe 从未拿到 src。
**只有真开浏览器才看得见。** 本件就是这一类缺陷的回归入口。

判据（每条都要能红，负控见 --selftest）：
  ① pageerror / 未捕获异常      ⇒ FAIL（脚本没跑起来）
  ② 正文过短                    ⇒ FAIL（页面渲染不出内容）
  ③ 正文里漏出 JS 源码特征      ⇒ FAIL（脚本被 HTML 解析器截断的典型形态）
  ④ 正文含装配失败话术          ⇒ FAIL（did not activate / 加载失败 / Failed to load plugins）

用法
  python3 tools/smoke-8300-pages.py                 # 跑全部（含侧栏 7 页）
  python3 tools/smoke-8300-pages.py --only sidebar  # 只跑侧栏那几张
  python3 tools/smoke-8300-pages.py --selftest      # 两向自证（正控必须过、负控必须红）

rc: 0 全过 ｜ 1 有页面坏 ｜ 2 判不了（浏览器不可用/页面 0 条）
"""
import argparse
import fcntl
import json
import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CTL = os.path.join(ROOT, "tools", "browserctl", "ctl.mjs")
BASE = os.environ.get("SMOKE_BASE") or "http://127.0.0.1:8300"
MIN_TEXT = int(os.environ.get("SMOKE_MIN_TEXT") or 80)

# 侧栏 7 项（data/gui/pages.json 的顺序），页面实现只有 8300 这一份
SIDEBAR = ["decide.html", "ops.html", "task.html", "workflow.html", "review.html", "meeting.html", "resource.html"]

# ★ 判据③的形态表：脚本被截断时，页面正文会出现这些**源码碎片**。
#   2026-12-05 实测负控夹具命中第 1、2 条；加后三条是因为同族缺陷会漏出别的片段。
LEAK_MARKS = ["})();", "document.getElementById(", "function(", "</script>", "=> {", "var DONE ="]

# 判据④：装配失败话术（服务端 200、前端没起来时页面会这么写）
FAIL_MARKS = ["did not activate", "Failed to load plugins", "加载失败"]


def ctl(*args, timeout=120):
    r = subprocess.run(["node", CTL, *args], cwd=os.path.join(ROOT, "tools", "browserctl"),
                       capture_output=True, text=True, timeout=timeout)
    out = r.stdout.strip()
    i = out.find("{")
    if i < 0:
        return None
    try:
        return json.loads(out[i:])
    except json.JSONDecodeError:
        return None


LOCK = os.path.join(tempfile.gettempdir(), "dsh-browserctl.smoke.lock")


class _Lock:
    """★ 2026-12-05 01:3x：两个 smoke 同时跑会共用同一个浏览器 daemon，
    后一个的 open 可能落空却仍读到**上一个页面**的正文 ⇒ 负控夹具被判"ok"（假绿）。
    实测：并发跑自证时 负控返回 ok。⇒ 串行化 + **核对真的到了目标 URL**。"""

    def __enter__(self):
        self.f = open(LOCK, "a+")
        fcntl.flock(self.f.fileno(), fcntl.LOCK_EX)
        return self

    def __exit__(self, *a):
        try:
            fcntl.flock(self.f.fileno(), fcntl.LOCK_UN)
            self.f.close()
        except OSError:
            pass


def console_len(sid=None):
    """★ 2026-12-05 06:1x（第 59 笔 · 假红）：原来按**全局** console 长度差判"本次新增的错误"。
      全局长度是跨会话共享的：别的会话一开页/一刷新，或者 daemon 重启把缓冲清了，
      这个差值就会凭空变大或变小 —— 于是同一份判据件有时 3/3、有时 1/3（实测全量跑 16.7s 红、
      单跑 3.6s 绿）。**共享可变计数当判据 = 判据自己会漂**。
      改法：console 按 **session** 读（ctl 的 console 支持 --session，daemon 每会话独立缓冲），
      只看"这一页自己"的日志 —— 没有基线、没有差值、不受别人影响。"""
    d = (ctl("console", "--session", sid, "--full") if sid else ctl("console", "--full")) or {}
    return len(d.get("logs") or [])


# ★ 2026-12-05 01:3x 实测修正（第 46 笔自伤）：第一版只看 ctl open 返回的 text，
#   结果 ops.html「正文 0 字」被判坏 —— 截图里它渲染得好好的：内容是 JS 后注入的，
#   且 resource.html 的内容全在同源 iframe 里，父页本来就只有 54 字。
#   ⇒ 判据必须 ①等渲染稳定 ②把同源 iframe 正文一起算。否则我造的是"假红"。
MEASURE_JS = ("JSON.stringify({own:(document.body.innerText||'').length,"
              "ifs:[...document.querySelectorAll('iframe')].map(f=>{try{"
              "return {src:f.getAttribute('src')||'',chars:((f.contentDocument&&f.contentDocument.body"
              "&&f.contentDocument.body.innerText)||'').length}}catch(e){return {src:f.getAttribute('src')||'',"
              "chars:-1}}})})")


def measure(sid=None):
    d = ctl("eval", *(["--session", sid] if sid else []), "--", MEASURE_JS) or {}
    r = d.get("result")
    if not r:
        return None
    try:
        return json.loads(r)
    except json.JSONDecodeError:
        return None


def text_chars(wait_sec=6.0, sid=None):
    """等渲染稳定：轮询 own+iframe 字数，两次相同或超时就取最后的。sid 给了就只看那个会话的页。"""
    import time as _t
    t0, last = _t.time(), -1
    while _t.time() - t0 < wait_sec:
        m = measure(sid)
        if m is None:
            _t.sleep(0.3)
            continue
        total = m["own"] + sum(max(0, x["chars"]) for x in m["ifs"])
        if total == last and total > 0:
            return total, m
        last = total
        _t.sleep(0.5)
    m = measure() or {"own": 0, "ifs": []}
    return m["own"] + sum(max(0, x["chars"]) for x in m["ifs"]), m


def check(url, since=None):
    """返回 (ok, reason, detail)。

    ★ 2026-12-05 06:2x（第 59 笔 · 假红根治）：**一页一个新会话**。
      病根演进：
        ① 原实现按**全局** console 长度差判"本次新增错误" —— 全局计数是跨会话共享的，
           别人一开页、或 daemon 重启清缓冲，差值就凭空变 ⇒ 同一判据件全量跑 1/3、单跑 3/3。
        ② 改成按 session 读还不行：**会话缓冲是跨导航累积**的 ⇒ 上一页的报错算到这一页头上
           （实测正控页被判 "Invalid or unexpected token"，那其实是负控页留下的）。
        ③ 正解：每页 `start` 一个新会话 ⇒ 缓冲从空开始，这一页的日志 100% 是它自己的；
           判完 `stop`。没有基线、没有差值、不与任何人共享可变状态。
      `since` 形参保留只为兼容老调用点（已不参与判定）。
    """
    from urllib.parse import unquote
    # 比"路径"就够了：WORKFLOW.html 会 302 成 WORKFLOW.html?wf=step0-9node（同页带参数），
    # 把 query 也算进身份会把它误判成"没到目标页"。换页仍会被抓到（路径不同）。
    want = unquote(url.split("#")[0].split("?")[0])
    _sid = (ctl("start") or {}).get("session")
    try:
        d = None
        for attempt in (1, 2):
            d = ctl("open", url, "--session", _sid) if _sid else ctl("open", url)
            if not d:
                return None, "判不了（浏览器没返回 JSON）", {}
            # ★ 2026-12-05 01:4x：`open` 的返回在正文 >4000 字时会**省掉 url 字段**（只返回 truncated+bytes），
            #   于是"要求 X 实际停在 (空)"把 8 张长页面全判成判不了。实际 URL 必须自己问浏览器。
            _ex = (["--session", _sid] if _sid else [])
            got = unquote(str((ctl("eval", *_ex, "--", "location.href") or {}).get("result")
                              or d.get("url") or "").split("#")[0].split("?")[0])
            if got == want:
                break
            # ★ 实测两种"假判不了"：①中文文件名被 URL 编码（用 unquote 比）②open 竞态，返回上一页（重试一次）
            if attempt == 2:
                return None, "判不了（要求 %s，实际停在 %s）" % (want[-40:], got[-40:]), {}
        chars, m = text_chars(sid=_sid)
        _ex = (["--session", _sid] if _sid else [])
        text = (ctl("eval", *_ex, "--", "document.body.innerText||''") or {}).get("result") or ""
        d["chars"] = chars
        _cd = (ctl("console", "--session", _sid, "--full") if _sid else ctl("console", "--full")) or {}
        new = _cd.get("logs") or []
        detail = {"text_chars": chars, "own_chars": m["own"], "iframes": len(m["ifs"]),
                  "new_log_lines": len(new), "session": _sid}
        errs = [x.get("text", "") for x in new if x.get("type") in ("pageerror", "error")]
        hard = [e for e in errs if "404" not in e and "net::ERR" not in e]
        if hard:
            return False, "脚本报错：%s" % hard[0][:80], detail
        leaks = [mk for mk in LEAK_MARKS if mk in text]
        if leaks:
            return False, "正文漏出 JS 源码（脚本被截断）：%s" % leaks[0], detail
        if chars < MIN_TEXT:
            return False, "正文只有 %d 字（<%d；own=%d iframes=%d）" % (
                chars, MIN_TEXT, m["own"], len(m["ifs"])), detail
        fails = [mk for mk in FAIL_MARKS if mk in text]
        if fails:
            return False, "正文含装配失败话术：%s" % fails[0], detail
        return True, "ok", detail
    finally:
        if _sid:
            ctl("stop", "--session", _sid)


EXC = os.path.join(ROOT, "data", "qa", "smoke-excludes.json")


def load_excludes():
    """豁免表：{page: (reason, until)}。Δ 2026-12-05 01:4x：style.html 是历史残留页，
    正文 51 字属正常 ⇒ 判成坏是假红。但**不能靠调低阈值**解决（那是对所有页放宽）。
    改成数据化豁免 + 打数 + 到期自动失效。"""
    try:
        d = json.load(open(EXC, encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    out = {}
    today = __import__("datetime").date.today().isoformat()
    for e in d.get("excludes") or []:
        until = str(e.get("until") or "")
        if until and until >= today:
            out[e["page"]] = e.get("reason") or "（无理由）"
        elif until:
            out[e["page"]] = "__EXPIRED__"
    return out


def pages(only):
    if only == "sidebar":
        cand = SIDEBAR
    else:
        cand = [f for f in sorted(os.listdir(os.path.join(ROOT, "reviews-site")))
                if f.endswith(".html") and not f.startswith("_")]
        for s in SIDEBAR:
            if s not in cand:
                cand.append(s)
    out = []
    for f in cand:
        p = os.path.join(ROOT, "reviews-site", f)
        if os.path.exists(p):
            out.append(("%s/%s" % (BASE, f), f))
    return out


def run(urls, quiet=False):
  with _Lock():
    # ★ since 保留形参兼容（check 不再用它，改按会话读）；这里传 0 只是占位。
    since = 0
    rows = []
    for url, name in urls:
        ok, why, det = check(url, since)
        since += det.get("new_log_lines", 0)
        rows.append((name, ok, why, det))
        if not quiet:
            flag = "✅" if ok else ("⚠️" if ok is None else "❌")
            print("  %s %-42s %-46s 正文 %d 字" % (flag, name, why[:46], det.get("text_chars", 0)))
    return rows


def selftest():
    """两向：正控必须过、负控必须红；再验「域为空」不许算绿。"""
    fails = []

    def rep(name, cond, extra=""):
        print(("  ✅ " if cond else "  ❌ ") + name + (("  " + extra) if extra else ""))
        if not cond:
            fails.append(name)

    since = console_len()
    okp = "file://" + os.path.join(ROOT, "tests", "fixtures", "page-ok.html")
    badp = "file://" + os.path.join(ROOT, "tests", "fixtures", "page-broken-inline-script.html")
    ok1, why1, d1 = check(okp, since)
    since += d1.get("new_log_lines", 0)
    rep("阶1 正控（正常页）⇒ 过", ok1 is True, why1)
    ok2, why2, d2 = check(badp, since)
    rep("阶2 负控（内联脚本被截断）⇒ 红", ok2 is False, why2)
    rep("阶2b 红的理由必须是「正文漏出 JS 源码」或「脚本报错」",
        ("JS 源码" in why2) or ("脚本报错" in why2), why2)
    # 阶3：域为空必须判不了，不许算绿
    empty = run([], quiet=True)
    rep("阶3 域为空 ⇒ 0 条（不许当成功）", len(empty) == 0)
    print("\n自证：%d/3 通过" % (3 - len(fails), ))
    return 1 if fails else 0


def main():
    ap = argparse.ArgumentParser(allow_abbrev=False)
    ap.add_argument("--only", choices=["sidebar", "all"], default="all")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--json")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    exc = load_excludes()
    urls = [u for u in pages(a.only) if os.path.basename(u[1]) not in exc
            or exc.get(os.path.basename(u[1])) == "__EXPIRED__"]
    skipped = [(os.path.basename(f), r) for f, r in exc.items() if r != "__EXPIRED__"]
    if skipped:
        print("EXCLUDED=%d ｜ %s" % (len(skipped), "；".join("%s（%s）" % (f, r[:40]) for f, r in skipped)))
    expired = [f for f, r in exc.items() if r == "__EXPIRED__"]
    if expired:
        print("EXEMPT_EXPIRED=%d ｜ %s ⇒ 已算回域内，请续期或删条目" % (len(expired), ",".join(expired)))
    if not urls:
        print("判不了：页面清单为空（域=0）—— 这不是通过")
        return 2
    print("域：%s ｜ INCLUSION=reviews-site/*.html（不含 _ 开头）∪ 侧栏 7 页 ｜ CONSIDERED=%d"
          % (BASE, len(urls)))
    rows = run(urls)
    bad = [r for r in rows if r[1] is False]
    unk = [r for r in rows if r[1] is None]
    print("\n合计 %d 页 ｜通过 %d ｜坏 %d ｜判不了 %d" % (len(rows), len(rows) - len(bad) - len(unk), len(bad), len(unk)))
    for n, _, why, _ in bad:
        print("  ❌ %-40s %s" % (n, why))
    if a.json:
        json.dump([{"page": n, "ok": o, "why": w} for n, o, w, _ in rows],
                  open(a.json, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    if unk and not bad:
        return 2
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
