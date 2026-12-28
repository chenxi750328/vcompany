#!/usr/bin/env python3
"""渲染单源码门禁：防止「DSH 与 8300 同一套渲染代码」再次分叉。

背景（总裁 2026-11-21，第三次质问）：
  0343 建了 ruling-card 单源码机制，但只管裁决卡正文。之后新增的「提交/执行」行、
  「已裁未闭环」区又在两侧各写一遍 —— 不是没人做，是**没有门禁拦**。
  本脚本就是把「新增渲染必须落在共享模块里」变成机械判据。

判据（任一命中 = 阻断）：
  R1 渲染器里出现 accountability_text（文案字段只能在服务端生成 + 共享模块渲染）
  R2 渲染器里出现「已裁未闭环」等共享区标题（标题只能写一次）
  R3 渲染器里用手写字符串拼「提交 …执行 …」这类文案
  R4 DSH bundle 存在但从不引用 board-sections.js（共享模块被绕过）

允许出现的位置（唯一实现）：
  · reviews-site/serve.py            —— 数据/文案生成点
  · reviews-site/shared/*.js         —— 渲染实现
  · tools/、docs/、reports/、data/    —— 文档与工具，不是渲染面

用法：
  python3 tools/render-single-source-gate.py            # 查默认面
  python3 tools/render-single-source-gate.py --root X   # 查指定目录（自测用）
  python3 tools/render-single-source-gate.py --selftest # 正向+反向用例自证
"""
import argparse
import glob
import os
import re
import sys

ROOT = "/home/cx/dptest"
# 渲染面：这两个地方一改就得两侧都验
RENDERERS = [
    "reviews-site/todo.html",
    "gui-review-bundle/lib/*.js",
    "plugins/**/lib/client.js",
]
SHARED_MARK = "board-sections.js"

# (规则号, 说明, 正则)
RULES = [
    ("R1", "渲染器里不得使用 accountability_text（文案只能由 serve.py 生成、共享模块渲染）",
     re.compile(r"accountability_text")),
    ("R2", "渲染器里不得出现「已裁未闭环」标题（只能写在共享模块里）",
     re.compile(r"已裁未闭环")),
    ("R3", "渲染器里不得手拼「提交 … 执行 …」文案（应调用共享模块）",
     re.compile(r"[\"'`]\s*提交\s*[\"']\s*\+")),
]


def _files(patterns, root):
    out = []
    for p in patterns:
        out.extend(glob.glob(os.path.join(root, p), recursive=True))
    return sorted(set(f for f in out if os.path.isfile(f)))


def check(root=ROOT, verbose=True):
    fails, checked = [], []
    for f in _files(RENDERERS, root):
        rel = os.path.relpath(f, root)
        # 共享模块自身不算渲染器
        if os.path.basename(f) == SHARED_MARK:
            continue
        try:
            text = open(f, encoding="utf-8", errors="ignore").read()
        except OSError:
            continue
        checked.append(rel)
        # 判据只看代码，不看注释（注释里提到这些词是说明，不是渲染）
        text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
        text = re.sub(r"(?m)^\s*//.*$", "", text)
        for rid, desc, rx in RULES:
            for m in rx.finditer(text):
                line = text[: m.start()].count("\n") + 1
                fails.append((rid, rel, line, desc, text.splitlines()[line - 1].strip()[:120]))
    # R4：DSH bundle 存在但从不加载共享模块
    bundle = os.path.join(root, "gui-review-bundle/lib/client.js")
    if os.path.isfile(bundle):
        btext = open(bundle, encoding="utf-8", errors="ignore").read()
        if SHARED_MARK not in btext:
            fails.append(("R4", "gui-review-bundle/lib/client.js", 1,
                          "DSH 面板从未加载共享渲染模块（改成自己拼了）", ""))
    if verbose:
        print(f"渲染单源码门禁：检查 {len(checked)} 个渲染面文件，共享模块={SHARED_MARK}")
        for rel in checked:
            print(f"  · {rel}")
        if not fails:
            print("✅ 通过：新增渲染都落在共享模块里，两侧同一份实现")
        for rid, rel, line, desc, snip in fails:
            print(f"🚫 [{rid}] {rel}:{line} — {desc}")
            if snip:
                print(f"        {snip}")
        print(f"结果：{'FAIL' if fails else 'PASS'}（{len(fails)} 处违规）")
    return fails


def selftest():
    import tempfile
    ok = True
    # 正向：真树应通过
    fails = check(ROOT, verbose=False)
    print(f"[正向] 真树 → {'PASS' if not fails else 'FAIL ' + str(fails[:3])}")
    ok &= not fails
    # 反向：造一个违规渲染器，必须被拦
    with tempfile.TemporaryDirectory() as td:
        os.makedirs(os.path.join(td, "gui-review-bundle/lib"), exist_ok=True)
        open(os.path.join(td, "gui-review-bundle/lib/client.js"), "w", encoding="utf-8").write(
            'var x = it.accountability_text;\n'
            'var t = "提交 " + by;\n'
            'var h = "<summary>已裁未闭环</summary>";\n'
        )
        bad = check(td, verbose=False)
        caught = {f[0] for f in bad}
        print(f"[反向] 桩违规文件 → 命中规则 {sorted(caught)}（应含 R1/R2/R3/R4）")
        ok &= {"R1", "R2", "R3", "R4"} <= caught
    print("SELFTEST", "PASS" if ok else "FAIL")
    return 0 if ok else 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=ROOT)
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    return 1 if check(a.root) else 0


if __name__ == "__main__":
    sys.exit(main())
