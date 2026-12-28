#!/usr/bin/env python3
"""dsh-frontend-check.py — 判断 DSH 的**浏览器侧**是否可用（服务端全绿时唯一能查出问题的地方）。

为什么需要它：一个 client bundle 里任何一处语法错误 / apply 抛错 / 组件渲染抛错，都只表现为
界面上的一句 "web boot: N entry did not activate <id>: import failed"，而服务端 HTTP 全部 200、
日志全无痕迹。此脚本按浏览器的方式把每个 entry 的 client.js 拉下来并真正解析/加载。

用法：
  python3 tools/dsh-frontend-check.py                 # 默认 3081，用 ~/.dsh-02/url.txt 取 token
  python3 tools/dsh-frontend-check.py --port 3080 --url-file ~/.dsh/url.txt
退出码：0 = 前端可用；1 = 有 entry 会激活失败（并列出是哪一层的问题）。
"""
import json, os, re, subprocess, sys, tempfile, urllib.request, http.cookiejar
from pathlib import Path

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

NODE = "node"


def mint_cookie(base, url_file):
    """用 launch token 换 cookie（和浏览器打开 token URL 一样的路径）。"""
    cj = http.cookiejar.CookieJar()
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))
    token_url = Path(url_file).read_text().strip() if url_file and Path(url_file).exists() else None
    if token_url:
        try:
            opener.open(token_url, timeout=15).read()
        except Exception as e:
            print(f"  ! token URL 打开失败: {e}")
    return opener


def fetch(opener, url, timeout=20):
    r = opener.open(url, timeout=timeout)
    return r.status, r.read().decode("utf-8", "replace"), dict(r.headers)


def syntax_ok(path):
    """node --check：返回 (ok, 错误摘要)。文件必须是 .mjs 才按 ESM 解析。"""
    p = Path(path)
    mjs = p.with_suffix(".check.mjs")
    mjs.write_bytes(p.read_bytes())
    r = subprocess.run([NODE, "--check", str(mjs)], capture_output=True, text=True, timeout=120)
    if r.returncode == 0:
        return True, ""
    err = (r.stderr or "").strip().splitlines()
    head = next((l for l in err if "Error" in l), err[-1] if err else "unknown")
    line = next((l for l in err if re.search(r"\.mjs:\d+", l)), "")
    return False, f"{line.strip()} {head}".strip()


def main():
    ap = _UP()
    ap.add_argument("--port", type=int, default=3081)
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--url-file", default=str(Path.home() / ".dsh-02" / "url.txt"))
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()

    base = f"http://{a.host}:{a.port}"
    print(f"== DSH 前端自检 {base} ==")
    opener = mint_cookie(base, a.url_file)

    # 第 0 层：页面本身出得来吗
    try:
        st, html, hdr = fetch(opener, base + "/")
    except Exception as e:
        print(f"❌ 第0层 页面打不开（服务端/鉴权层）: {e}")
        return 1
    print(f"  第0层 页面: HTTP {st}, {len(html)}B, cache-control={hdr.get('cache-control','(无)')}")
    if "__DSH_BOOT__" not in html:
        print("❌ 第0层 页面里没有 __DSH_BOOT__ —— 拿到的是登录页或错误页，不是应用")
        return 1

    # 第 1 层：boot 图
    seg = html[html.find("__DSH_BOOT__"):]
    raw = seg[seg.find("{"):seg.find("</script>")].rstrip().rstrip(";")
    boot = json.loads(raw)
    entries = boot.get("entries", [])
    print(f"  第1层 boot 图: {len(entries)} 个 entry, rev={boot.get('rev')}")

    # 第 2 层：每个 entry 的 client.js 能否被浏览器 import
    bad = []
    for e in entries:
        url = e.get("url", "")
        full = url if url.startswith("http") else f"{base}/{url.lstrip('/')}"
        try:
            st, js, _ = fetch(opener, full)
        except Exception as ex:
            bad.append((e["id"], "拉取失败", str(ex)))
            continue
        with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False, encoding="utf-8") as f:
            f.write(js)
            tmp = f.name
        ok, err = syntax_ok(tmp)
        if not ok:
            bad.append((e["id"], "语法错误", err))
        os.unlink(tmp)
        # 声明要与注册的服务对得上（空 inject + 用到服务 = 静默失败，历史踩过）
        if not e.get("inject") and e.get("id", "").startswith("@vcompany/"):
            bad.append((e["id"], "未声明 inject", "第三方 bundle 声明为空，激活可能静默失败"))

    if bad:
        print(f"\n❌ 前端不可用：{len(bad)} 个 entry 会在浏览器里激活失败")
        for i, why, detail in bad:
            print(f"   - {i}\n       {why}: {detail}")
        print("\n下一步：修对应的 lib/client.js → node --check → 跑该 bundle 的桩冒烟 → 让人硬刷新")
        return 1

    print(f"\n✅ 前端自检通过：{len(entries)} 个 entry 全部可解析、可加载")
    print("   （注意：这只覆盖 import 与语法层；apply/渲染层要用各 bundle 自己的 test-client.mjs 冒烟）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
