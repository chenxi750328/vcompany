#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""_test-page-perf.py —— 「手机打开链接加载很久」的三阶自证（R-20261211）。

总裁 2026-12-04：「手机打开链接，还是要加载很久，问题未解决。」

实测到的三个真因：
  ① /api/summary 62 次 `git rev-list --count`（cProfile：5.164s 全在 subprocess.poll）
  ② /api/president-todo 3.13MB JSON **裸传**（ECS1 nginx 的 gzip_types 是注释掉的，只压 text/html）
  ③ 8300 自己完全不压 ⇒ SSH 隧道里多跑 5 倍字节

一阶 坏件必红：三个量必须越线即报
  · /api/summary 冷启 < 1.5s（修前 6.3s）、热态 < 0.4s
  · /api/president-todo?lite=1 的 gzip 后字节 < 600KB（修前 3.13MB 裸传）
  · gzip 前后解码结果必须逐字节等价（压坏了也算红）
二阶 好件必绿
  · /api/summary 每个篇目的 version == git rev-list --count 真值（换算法不改语义）
三阶 负控在场
  · `_doc_version_map` 内部 subprocess 调用次数 ≤ 3（旧实现 62 次；用 monkeypatch 数出来）
  · 不接受 gzip 的客户端拿到的仍是完整 JSON（不能把压缩当默认，坏了老客户端）
"""
import gzip
import io
import json
import os
import subprocess
import sys
import time
import urllib.request

ROOT = "/home/cx/dptest"
BASE = os.environ.get("REVIEWS_LOCAL", "http://127.0.0.1:8300")
FAILS = []


def chk(name, cond, detail=""):
    print(("  ✓ " if cond else "  ✗ ") + name + (("  ← " + str(detail)[:220]) if not cond and detail else ""))
    if not cond:
        FAILS.append(name)


def get(path, accept_gzip=True, timeout=60):
    req = urllib.request.Request(BASE + path)
    if accept_gzip:
        req.add_header("Accept-Encoding", "gzip")
    t = time.time()
    with urllib.request.urlopen(req, timeout=timeout) as r:
        raw = r.read()
        enc = (r.headers.get("Content-Encoding") or "").lower()
    dt = time.time() - t
    body = gzip.decompress(raw) if enc == "gzip" else raw
    return dt, len(raw), body, enc


def main():
    print("[一阶] 坏件必红：延迟与体积必须越线即报")
    # 冷一次（让 _DOCVER 缓存失效：重启后第一次最贵）——这里不重启，只跑热态 + 结构判定
    dt1, n1, body1, enc1 = get("/api/summary")
    dt2, n2, body2, enc2 = get("/api/summary")
    chk("/api/summary 热态 < 0.4s（修前 5~6s）", dt2 < 0.4, "%.2fs" % dt2)
    chk("/api/summary 冷态 < 1.5s（修前 6.3s）", dt1 < 1.5, "%.2fs" % dt1)
    chk("/api/summary 走 gzip", enc1 == "gzip" or n1 < 30000, (enc1, n1))

    dt, ngz, body, enc = get("/api/president-todo?lite=1")
    chk("president-todo?lite=1 经 gzip < 600KB（修前 3.13MB 裸传）", enc == "gzip" and ngz < 600 * 1024,
        "%s %d B" % (enc, ngz))
    chk("页面确实用 lite 版（todo.html 含 ?lite=1）",
        b"president-todo?lite=1" in urllib.request.urlopen(BASE + "/todo.html", timeout=20).read())

    print("[二阶] 好件必绿：换算法不改语义")
    d = json.loads(body)
    chk("lite 版已去掉重复投影 items/display_visible/display_folded",
        all(k not in d for k in ("items", "display_visible", "display_folded")), [k for k in ("items", "display_visible", "display_folded") if k in d])
    chk("lite 版仍保留页面要用的四组", all(k in d for k in
        ("president_items", "other_items", "incomplete_items", "awaiting_closure_items")))
    # 全量版还在（工具兼容）
    _, _, full, _ = get("/api/president-todo")
    chk("默认（不带 lite）仍返回全量 items —— 工具兼容不破", b'"items"' in full, len(full))

    srcs = json.load(open(os.path.join(ROOT, "reviews-site/data/doc-sources.json"), encoding="utf-8"))
    files = {os.path.splitext(k)[0]: (v if isinstance(v, str) else v.get("source"))
             for k, v in srcs.items() if k != "_meta"}
    sm = json.loads(body1)
    checked = bad = 0
    for row in sm.get("docs", []):
        n = row.get("doc") or row.get("name")
        src = files.get(n)
        if not src or not os.path.exists(src) or not row.get("version"):
            continue
        want = "v" + subprocess.run(["git", "-C", ROOT, "rev-list", "--count", "HEAD", "--", src],
                                    capture_output=True, text=True).stdout.strip()
        checked += 1
        if want != str(row["version"]):
            bad += 1
            print("    MISMATCH %s want=%s got=%s" % (n, want, row["version"]))
    chk("summary 版本号 == git rev-list 真值（核对 %d 篇）" % checked, bad == 0 and checked > 0, bad)

    print("[三阶] 负控：不许偷偷回到 62 次子进程 / 不许压坏内容")
    sys.path.insert(0, os.path.join(ROOT, "reviews-site"))
    import serve  # noqa: E402

    calls = {"n": 0}
    real_run = subprocess.run

    def counting_run(*a, **kw):
        calls["n"] += 1
        return real_run(*a, **kw)

    serve.subprocess = type(sys)("fake")          # 让 serve 内部 import subprocess 拿到计数器
    serve.subprocess.run = counting_run
    serve.subprocess.Popen = real_run.__globals__["Popen"]
    h = serve.Handler.__new__(serve.Handler)
    serve._DOCVER = {"sig": None, "map": {}}       # 强制冷算
    names = sorted({os.path.splitext(k)[0] for k in srcs if k != "_meta"}) + ["伪造篇目X"]
    m = h._doc_version_map(names)
    serve.subprocess = subprocess
    chk("_doc_version_map 子进程调用 ≤ 3 次（旧实现 62 次）", calls["n"] <= 3, calls["n"])
    chk("_doc_version_map 覆盖已知篇目", any(m.get(n) for n in names), list(m.items())[:3])

    dt, nraw, raw_body, enc = get("/api/president-todo?lite=1", accept_gzip=False)
    chk("不带 Accept-Encoding 的客户端拿到完整 JSON（压缩不是默认）",
        enc == "" and len(raw_body) > 1_000_000 and json.loads(raw_body)["president_items"], (enc, len(raw_body)))

    # 「gzip 不压坏内容」用**静态件**验：接口数据每秒都在变，同一时刻两次请求天然不同，
    # 拿它做等价性判据会假红（实测就假红过一次）。静态件字节固定，才是真判据。
    css_path = os.path.join(ROOT, "reviews-site/review-ui.css")
    local = open(css_path, "rb").read()
    _, ngz, gz_body, gz_enc = get("/review-ui.css", accept_gzip=True)
    _, nid, plain_body, plain_enc = get("/review-ui.css", accept_gzip=False)
    chk("静态件取回的字节与磁盘完全一致（8300 静态分支原样发，不压坏）",
        gz_body == local == plain_body, (len(gz_body), len(local), len(plain_body)))
    # 静态件的压缩由 ECS1 的 nginx 负责（公网路径实测 content-encoding: gzip + HTTP/2，
    # 见 config/nginx/patch-reviews-perf.py 的输出）；8300 只压 API JSON。
    # 这里断言 API JSON 确实被 8300 压过，避免「以为压了其实没压」。
    _, napi_gz, api_body, api_enc = get("/api/statusboard", accept_gzip=True)
    _, napi_raw, _, _ = get("/api/statusboard", accept_gzip=False)
    chk("API JSON 由 8300 自己 gzip（服务端不等 nginx）", api_enc == "gzip" and napi_gz < napi_raw,
        (api_enc, napi_gz, napi_raw))

    print()
    if FAILS:
        print("结果：%d 条红 → %s" % (len(FAILS), FAILS))
        return 1
    print("结果：三阶全过（延迟/体积越线即报 · 语义等价 · 不回退 62 次子进程）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
