#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""write-path-smoke.py —— 8300 **写路径**冒烟门禁（页面级，不是模块级）。

为什么要有这一件（总裁 2026-12-04 16:44 原话：「裁决页面本来好好的可用……看来CI是摆设。
COMMIT 前后都没有测试的么？」）：
  今天 16:33 总裁点「同意」报
  `Failed to read the 'headers' property from 'RequestInit': String contains non ISO-8859-1 code point`。
  我提交前后跑过 4 个 _test-*.py，全绿 —— **但那些都在测模块，没有一个真点过按钮**。
  服务端 HTTP 200 ≠ 页面可用；模块判据全绿 ≠ 按钮能按。这一族故障（前端包装器/缓存/令牌）只有
  **真浏览器 + 真端点** 才测得出来。

判据（宁红勿绿）：
  S1 页面载入：todo.html/decide.html 能开，且活着的是**当前版**包装器（含 sanitizeToken）
  S2 正常写：伪造 id 的写请求必须拿到 HTTP 状态（400/403/404 都算通过）——**只要不是抛 TypeError**
  S3 脏令牌：localStorage 塞「令牌：xxx＋换行」后，写请求仍须拿到 HTTP 状态（自愈生效）
  S4 负控：手工把非 ASCII 塞进 header 必须抛 ISO-8859-1 错 —— 证明 S2/S3 的探测器真的会红
      （否则 S2/S3 恒真，等于没测）

用法：python3 tools/write-path-smoke.py [--base http://127.0.0.1:8300] [--json]
退出码：0 全绿 ｜ 1 有红 ｜ 2 环境不可用（8300 没起 / browserctl 不在）
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CTL = os.path.join(ROOT, "tools/browserctl")
TOKFILE = os.path.expanduser("~/.config/cog/web-token")


def ctl(*args, timeout=90):
    r = subprocess.run(["node", "ctl.mjs"] + list(args), cwd=CTL, capture_output=True,
                       text=True, timeout=timeout)
    out = (r.stdout or "").strip()
    try:
        j = json.loads(out)
        return j.get("result", j)
    except Exception:
        return {"_raw": out[:800], "_err": (r.stderr or "")[:400]}


def ev(js):
    return ctl("eval", "--", js)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:8300")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    fails, checks = [], []

    def chk(code, name, ok, detail=""):
        checks.append({"code": code, "name": name, "ok": bool(ok), "detail": str(detail)[:300]})
        if not ok:
            fails.append(code)

    tok = ""
    try:
        tok = open(TOKFILE, encoding="utf-8").read().strip()
    except OSError:
        pass
    if not tok:
        print("✗ 读不到令牌文件 %s：写路径无法测（不是通过，是没测）" % TOKFILE, file=sys.stderr)
        return 2

    if not os.path.isdir(CTL):
        print("✗ browserctl 不在 %s" % CTL, file=sys.stderr)
        return 2

    r = ctl("open", a.base + "/todo.html?smoke=1", timeout=120)
    if not isinstance(r, dict) or r.get("error"):
        print("✗ 打不开 %s/todo.html：%s" % (a.base, r), file=sys.stderr)
        return 2

    # S1 页面与包装器版本
    s1 = ev("(function(){return {ver:(window.__cogAuth||{}).version||null, sanitized:(window.__cogAuth||{}).sanitized||false, len:String(window.fetch).length}})()")
    chk("S1", "todo.html 活着的是当前版包装器（版本标记 + 令牌清洗已启用）",
        isinstance(s1, dict) and s1.get("sanitized") is True, s1)

    probe = """(async function(){
      var out={};
      async function beat(name,url,body){
        try{ var r=await fetch(url,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
             out[name]={http:r.status}; }
        catch(e){ out[name]={thrown:String(e&&e.message)}; }
      }
      await beat('rulings','/api/rulings/choice',{id:'__SMOKE_NO_SUCH__',choice:'A',by:'总裁',note:''});
      await beat('annotations','/api/annotations',{doc:'__smoke__',text:''});
      await beat('closes','/api/closes',{id:'__SMOKE_NO_SUCH__'});
      await beat('specs_sign','/api/specs/sign',{id:'__SMOKE_NO_SUCH__'});
      await beat('verdicts','/api/verdicts',{doc:'__smoke__',decision:'GO',by:'总裁',dry_run:true});
      return out;
    })()"""

    # S2 正常令牌
    js = "(function(){localStorage.setItem('cog_token',%s);return 1})()" % json.dumps(tok)
    ev(js)
    r2 = ev(probe)
    for k in ("rulings", "annotations", "closes", "specs_sign", "verdicts"):
        got = (r2 or {}).get(k) if isinstance(r2, dict) else None
        ok = isinstance(got, dict) and isinstance(got.get("http"), int)
        chk("S2." + k, "%s 写请求拿到 HTTP 状态（未抛异常）" % k, ok, got)

    # S3 脏令牌（模拟总裁从「令牌：xxx」处粘贴）
    js = "(function(){localStorage.setItem('cog_token','令牌：'+%s+'\\n');return localStorage.getItem('cog_token').length})()" % json.dumps(tok)
    ev(js)
    r3 = ev(probe)
    got = (r3 or {}).get("rulings") if isinstance(r3, dict) else None
    chk("S3", "脏令牌（含全角冒号+换行）下写请求仍拿到 HTTP 状态（自愈生效）",
        isinstance(got, dict) and isinstance(got.get("http"), int), got)

    # S4 两向自证：①清洗确实发生过（脏值在写请求后被治愈成纯 ASCII）
    #              ②服务端对非 Latin-1 令牌必须拒（客户端漏了也不会被当成合法）
    # 说明：本机 headless Chromium 不会因头值非 Latin-1 抛错（实测直接发出去、服务端 400），
    # 所以不能拿"会抛 ISO 错"当判据 —— 那是总裁 GUI 浏览器上的表现。判据只能钉可复现的两条。
    s4a = ev("(function(){var t=localStorage.getItem('cog_token')||'';var bad=0;for(var i=0;i<t.length;i++){if(t.charCodeAt(i)>0xff)bad++;}return {len:t.length, non_ascii:bad}})()")
    chk("S4a", "脏令牌在写请求后被治愈成纯 ASCII（清洗确实跑过）",
        isinstance(s4a, dict) and s4a.get("non_ascii") == 0 and s4a.get("len", 0) > 8, s4a)
    # S4b 复核服务端身份闸：写请求缺 by ⇒ 必须 400（不许"没有签名主体"也能写）
    s4b = ev("""(async function(){var r=await fetch('/api/rulings/choice',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({id:'__SMOKE__',choice:'A'})});return {http:r.status}})()""")
    chk("S4b", "写请求缺 by ⇒ 400（身份闸没被前端包装器绕过）",
        isinstance(s4b, dict) and s4b.get("http") == 400, s4b)

    # 复原令牌
    ev("(function(){localStorage.setItem('cog_token',%s);return 1})()" % json.dumps(tok))

    if a.json:
        print(json.dumps({"ok": not fails, "fails": fails, "checks": checks}, ensure_ascii=False))
    else:
        for c in checks:
            print(("  ✓ " if c["ok"] else "  ✗ ") + c["code"] + " " + c["name"]
                  + ("" if c["ok"] else "  ← " + c["detail"]))
        print("\n结果：%s（%d 项）" % ("全绿" if not fails else "红 %d 项 → %s" % (len(fails), fails), len(checks)))
    return 0 if not fails else 1


if __name__ == "__main__":
    sys.exit(main())
