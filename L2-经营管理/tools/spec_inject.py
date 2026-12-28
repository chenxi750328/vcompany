#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""spec-inject.py —— 规范生效事务的第②步：把规范的**硬判据**渲染进注入摘要。

口径（总裁 2026-12-04 16:22 裁 A）：
  规范要生效，走三条通道：①注入（AG 上下文里能看到判据）②机判（gate 命令，rc 有红绿）
  ③台账绑定（单/关单模板引用 spec_id，缺件判红）。签发 = 登记 + 这三条指针都挂上。
  本件只负责 ①：**只注入判据短句 + 规范 id + 违反处置 + 自证命令，不注入正文**
  （正文长文塞不进 65536 字节的注入预算；塞进去也只是"AG 知道"，不是"AG 做到"）。

生效等级（由 enforcement 指针机械算出，不许人写）：
  L1 仅登记      —— enforcement 为空：只是书目，管不住任何事
  L2 已注入      —— 有 inject 指针，无 gate/checklist/task：靠自觉 + 抽查
  L3 有机判      —— 有 gate/checklist/task 指针：能红能绿，能追责（只有这档算真生效）

用法：
  python3 tools/spec-inject.py --print     # 只打印摘要，不写盘（默认）
  python3 tools/spec-inject.py --write     # 渲染到 config/rules/spec-digest.md
  python3 tools/spec-inject.py --check     # rc=0 摘要与真源一致；rc=1 漂移（需重渲染）
退出码：0 一致/成功 ｜ 1 漂移或不一致 ｜ 2 用法或真源坏 ｜ 4 无可签发的规范
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SPECS = os.environ.get("SPECS_FILE") or os.path.join(ROOT, "data/governance/specs.json")
DIGEST = os.environ.get("SPEC_DIGEST") or os.path.join(ROOT, "config/rules/spec-digest.md")
BUDGET = 6000          # 注入摘要字节上限（占 65536 注入预算的 <10%，留余量给规则）
HARD_KINDS = ("gate", "checklist", "task")


def load():
    try:
        return json.load(open(SPECS, encoding="utf-8"))
    except Exception as e:
        print("[spec-inject] 真源读不了: %s" % e, file=sys.stderr)
        raise SystemExit(2)


def level_of(sp):
    """生效等级只看 enforcement 指针，不看 status 字段（status 可以手改，指针不能凭嘴长出来）。"""
    enf = sp.get("enforcement") or []
    kinds = {str(x.get("kind") or "") for x in enf if isinstance(x, dict)}
    if any(k in kinds for k in HARD_KINDS):
        return "L3"
    if "inject" in kinds:
        return "L2"
    return "L1"


LEVEL_TEXT = {"L1": "仅登记（管不住）", "L2": "已注入（靠自觉）", "L3": "有机判（能红能绿）"}


def is_effective(sp):
    return str(sp.get("status") or "") == "生效"


def digest_lines(doc):
    """只挑「已生效 + 有 inject 指针」的条目；一行一条，可被 AG 直接执行。"""
    out = []
    for sp in doc.get("specs") or []:
        if not is_effective(sp):
            continue
        enf = [x for x in (sp.get("enforcement") or []) if isinstance(x, dict)]
        inj = [x for x in enf if x.get("kind") == "inject"]
        if not inj:
            continue
        lv = level_of(sp)
        who = ", ".join(sorted({str(x.get("ref")) for x in enf if x.get("kind") in HARD_KINDS and x.get("ref")})) or "无"
        for x in inj:
            text = str(x.get("ref") or "").strip()
            if not text:
                continue
            out.append("- 【%s·%s·%s】%s｜机判：%s" % (sp.get("id"), sp.get("title"), lv, text, who))
    return out


def render(doc):
    lines = digest_lines(doc)
    head = [
        "# 现行规范 · 硬判据（自动生成，勿手改）",
        "",
        "> 由 `tools/spec-inject.py` 从 `data/governance/specs.json` 渲染；改动请改真源再重渲染。",
        "> 口径（总裁 2026-12-04 16:22 裁 A）：签发 = 登记 + 注入 + 机判 + 台账绑定；",
        "> 本文件只放**判据短句**，正文见各规范 source 字段指向的文档。",
        "> 生效等级：L1 仅登记（管不住）｜L2 已注入（靠自觉）｜L3 有机判（能红能绿，能追责）。",
        "",
    ]
    body = lines or ["- （暂无已签发的规范判据）"]
    return "\n".join(head + body) + "\n"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--print", dest="do_print", action="store_true")
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args()
    doc = load()
    text = render(doc)
    n = len(digest_lines(doc))
    size = len(text.encode("utf-8"))
    if size > BUDGET:
        print("[spec-inject] ✗ 摘要 %d B 超预算 %d B：注入会挤掉规则，先精简判据" % (size, BUDGET),
              file=sys.stderr)
        return 1
    eff = [sp for sp in (doc.get("specs") or []) if is_effective(sp)]
    by_lv = {}
    for sp in eff:
        by_lv[level_of(sp)] = by_lv.get(level_of(sp), 0) + 1
    print("[spec-inject] 已生效 %d 条（L1 %d / L2 %d / L3 %d）｜摘要判据 %d 条 %d B / 预算 %d B"
          % (len(eff), by_lv.get("L1", 0), by_lv.get("L2", 0), by_lv.get("L3", 0), n, size, BUDGET),
          file=sys.stderr)
    if a.check:
        try:
            cur = open(DIGEST, encoding="utf-8").read()
        except FileNotFoundError:
            print("[spec-inject] ✗ %s 不存在（未渲染过）" % DIGEST, file=sys.stderr)
            return 1
        if cur != text:
            print("[spec-inject] ✗ 摘要漂移：真源改了但没重渲染（sha %s ≠ %s）"
                  % (hashlib.sha256(cur.encode()).hexdigest()[:12],
                     hashlib.sha256(text.encode()).hexdigest()[:12]), file=sys.stderr)
            return 1
        print("[spec-inject] ✓ 摘要与真源一致 sha=%s"
              % hashlib.sha256(text.encode()).hexdigest()[:12], file=sys.stderr)
        return 0
    if a.write:
        os.makedirs(os.path.dirname(DIGEST), exist_ok=True)
        tmp = DIGEST + ".tmp"
        open(tmp, "w", encoding="utf-8").write(text)
        os.replace(tmp, DIGEST)
        print("[spec-inject] ✓ 已写 %s（%d B, %d 条判据）" % (DIGEST, size, n), file=sys.stderr)
        return 0
    sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
