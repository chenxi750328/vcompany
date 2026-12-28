#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""_test-live-reload.py —— 「页面改了 DSH 侧栏要跟着变」三阶自证（R-20261211）。

总裁 2026-12-04：「DSH 页面怎么没同步呢」

一阶 坏件必红（这几件一坏，页面就永远停在打开那一刻）：
  · /api/page-version 取不到版本（探针失效 ⇒ 永远不刷新）
  · 页面没引 shared/live-reload.js（脚本不在 ⇒ 探针不跑）
  · 静态资源没有 no-cache（浏览器按启发式缓存，改完看到旧的）
二阶 好件必绿：
  · 每个仪表盘页都引了脚本，且脚本本身 200 可取
  · HTML GET 带 Cache-Control（no-store），JS/CSS 带 no-cache
三阶 负控（判据自己会不会放空）：
  · 目录穿越 p=../../etc/passwd ⇒ 必须 404（不许把任意文件 mtime 当版本号回）
  · 不存在的页 ⇒ 404（不许对任何输入都回 200）
  · touch 页面后版本号必须变（否则"变了"根本检测不出来）
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import urllib.request

ROOT = "/home/cx/dptest/reviews-site"
BASE = os.environ.get("REVIEWS_LOCAL", "http://127.0.0.1:8300")
PAGES = ["todo.html", "ops.html", "decide.html", "reqboard.html", "features.html",
         "featuremap.html", "taskboard.html", "statusboard.html", "resource.html"]
FAILS = []


def chk(name, cond, detail=""):
    print(("  ✓ " if cond else "  ✗ ") + name + (("  ← " + str(detail)[:220]) if not cond else ""))
    if not cond:
        FAILS.append(name)


def get(path, timeout=30):
    try:
        with urllib.request.urlopen(BASE + path, timeout=timeout) as r:
            return r.status, r.read(), dict(r.headers)
    except urllib.error.HTTPError as e:
        return e.code, b"", dict(e.headers or {})


def ver(p):
    st, body, _ = get("/api/page-version?p=" + p)
    if st != 200:
        return None
    try:
        return json.loads(body).get("v")
    except Exception:
        return None


def main():
    print("[一阶] 坏件必红：探针 / 脚本 / 缓存头")
    v = ver("todo.html")
    chk("/api/page-version 对真实页返回版本号", v not in (None, "", "0"), v)

    print("[二阶] 好件必绿：每页都引脚本 · 资源可取 · 缓存头正确")
    for p in PAGES:
        f = os.path.join(ROOT, p)
        if not os.path.exists(f):
            chk("%s 存在（清单里登记了就该在）" % p, False, "文件不存在")
            continue
        s = open(f, encoding="utf-8").read()
        chk("%s 引了 live-reload.js" % p, "shared/live-reload.js" in s)
        chk("%s 版本号可读" % p, ver(p) not in (None, "", "0"))
    st, body, _ = get("/shared/live-reload.js?v=1")
    chk("live-reload.js 可取且非空", st == 200 and len(body) > 500, (st, len(body)))
    st, body, hdr = get("/todo.html")
    cc = (hdr.get("Cache-Control") or "").lower()
    chk("HTML 响应带 Cache-Control（不许裸奔到启发式缓存）", "no-store" in cc or "no-cache" in cc, cc)
    st, body, hdr = get("/shared/live-reload.js")
    cc = (hdr.get("Cache-Control") or "").lower()
    chk("静态资源带 no-cache（改完要能取到新版）", "no-cache" in cc or "no-store" in cc, cc)

    print("[三阶] 负控：判据不会放空")
    st, _, _ = get("/api/page-version?p=../../etc/passwd")
    chk("目录穿越 ⇒ 404（只认文件名）", st == 404, st)
    st, _, _ = get("/api/page-version?p=__nope__.html")
    chk("不存在的页 ⇒ 404", st == 404, st)
    v1 = ver("features.html")
    time.sleep(0.05)
    os.utime(os.path.join(ROOT, "features.html"))
    v2 = ver("features.html")
    chk("touch 后版本号必须变（否则'变了'检测不出来）", v1 != v2, (v1, v2))

    print()
    if FAILS:
        print("结果：%d 条红 → %s" % (len(FAILS), FAILS))
        return 1
    print("结果：三阶全过（探针可用 / 每页挂脚本 / 缓存头正确 / 穿越与幻页必 404 / 版本号跟随 mtime）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
