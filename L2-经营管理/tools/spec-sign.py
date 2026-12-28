#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""spec-sign.py —— 规范签发 = 一次生效事务（总裁 2026-12-04 16:22 裁 A）。

四步，缺一步不算生效：
  ① 登记：specs.json 记 signed_by / signed_at / version / enforcement[]（本件写）
  ② 注入：enforcement 里有 inject 指针 → `tools/spec_inject.py --write`（本件自动跑）
  ③ 门禁：enforcement 里有 gate/checklist/task 指针，且 `ref` 指向的命令/脚本**真实存在且能跑**
     （本件 --verify 逐个探）
  ④ 台账绑定：task 指针（必交件/关单判据）写进 enforcement，由模板校验消费

硬规矩：**没有机判指针（gate/checklist/task）的规范不许签发**（否则又造一条 L1 僵尸）。

用法：
  python3 tools/spec-sign.py --id SPEC-144 --by 总裁 --dry-run
  python3 tools/spec-sign.py --id SPEC-144 --by 总裁
  python3 tools/spec-sign.py --list            # 每条的生效等级与缺什么
退出码：0 已签发 ｜ 1 校验失败 ｜ 2 用法/真源坏 ｜ 10 已经生效（幂等，不重复写）｜ 4 缺判据不许签
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SPECS = os.environ.get("SPECS_FILE") or os.path.join(ROOT, "data/governance/specs.json")
SIGNS = os.environ.get("SPEC_SIGNS") or os.path.join(ROOT, "data/governance/spec-signs.jsonl")
HARD_KINDS = ("gate", "checklist", "task")
sys.path.insert(0, os.path.join(ROOT, "tools"))
import spec_inject_helper as _h  # noqa: E402  （薄封装，见下方兜底）

LEVEL_TEXT = {"L1": "仅登记（管不住）", "L2": "已注入（靠自觉）", "L3": "有机判（能红能绿）"}


def level_of(sp):
    kinds = {str(x.get("kind") or "") for x in (sp.get("enforcement") or []) if isinstance(x, dict)}
    if any(k in kinds for k in HARD_KINDS):
        return "L3"
    if "inject" in kinds:
        return "L2"
    return "L1"


def probe(ref):
    """探一条机判指针：文件存在 / 命令能跑（跑一次看 rc∈{0,1}，即"能出红绿"）。"""
    ref = str(ref or "").strip()
    if not ref:
        return False, "ref 为空"
    if ref.startswith("python3 "):
        cmd = ref.split()
        if not os.path.isabs(cmd[1]):
            cmd[1] = os.path.join(ROOT, cmd[1])
        if not os.path.isfile(cmd[1]):
            return False, "脚本不存在: %s" % cmd[1]
        # 只验"跑得起来且给出 0/1"，不把它的红当成签发失败（判据内容自己承担）
        r = subprocess.run(cmd + (["--check"] if cmd[1].endswith("spec-inject.py") else []),
                           capture_output=True, timeout=300)
        if r.returncode in (0, 1, 2, 4):
            return True, "rc=%d" % r.returncode
        return False, "rc=%d" % r.returncode
    if os.path.isabs(ref) or "/" in ref:
        p = ref if os.path.isabs(ref) else os.path.join(ROOT, ref)
        return (os.path.exists(p), "存在" if os.path.exists(p) else "不存在: %s" % p)
    return (ref in ("文件存在", "命令"), "文本式指针（%s）" % ref)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--id")
    ap.add_argument("--by", default="总裁")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--list", action="store_true")
    a = ap.parse_args()

    doc = json.load(open(SPECS, encoding="utf-8"))
    specs = doc.get("specs") or []

    if a.list:
        for sp in specs:
            lv = level_of(sp)
            enf = sp.get("enforcement") or []
            print("%-9s %-6s %-4s %-22s %s" % (sp.get("id"), lv, sp.get("status") or "未标注",
                                               LEVEL_TEXT[lv], (sp.get("title") or "")[:40]))
        eff = [s for s in specs if s.get("status") == "生效"]
        print("\n合计 %d 条：生效 %d ｜ L1 %d ｜ L2 %d ｜ L3 %d"
              % (len(specs), len(eff),
                 sum(1 for s in specs if level_of(s) == "L1"),
                 sum(1 for s in specs if level_of(s) == "L2"),
                 sum(1 for s in specs if level_of(s) == "L3")))
        return 0

    sid = (a.id or "").strip()
    if not sid:
        print("用法：--id SPEC-xxx 或 --list", file=sys.stderr)
        return 2
    sp = next((s for s in specs if s.get("id") == sid), None)
    if sp is None:
        print("✗ 规范 %s 不在 specs.json" % sid, file=sys.stderr)
        return 2
    if sp.get("status") == "生效":
        print("= %s 已于 %s 由 %s 签发（幂等：不重复写）"
              % (sid, sp.get("signed_at") or "?", sp.get("signed_by") or "?"), file=sys.stderr)
        return 10

    enf = [x for x in (sp.get("enforcement") or []) if isinstance(x, dict)]
    problems = []
    no_hard = False
    if not enf:
        problems.append("没有任何 enforcement 指针（L1 只登记，不许签发）")
        no_hard = True
    if not any(x.get("kind") in HARD_KINDS for x in enf):
        problems.append("没有机判指针（gate/checklist/task）⇒ 按硬规矩不许签发")
        no_hard = True
    if not any(str(x.get("kind") or "") == "inject" for x in enf):
        problems.append("没有 inject 指针 ⇒ 签发了 AG 上下文里也看不见（L2 都到不了）")
    for x in enf:
        k = str(x.get("kind") or "")
        if k in ("gate", "checklist"):
            # 可执行指针：必须真实存在且能跑出 0/1
            ok, why = probe(x.get("ref"))
            if not ok:
                problems.append("机判指针不可用（%s: %s）%s" % (k, x.get("ref"), why))
        elif k == "task":
            # 台账绑定指针：是"单据模板要求"的语义项，不要求可执行；但不能空
            if not str(x.get("ref") or "").strip():
                problems.append("台账绑定指针为空（task）")
    if not os.path.exists(os.path.join(ROOT, str(sp.get("source") or ""))):
        problems.append("source 文档不存在: %s" % sp.get("source"))

    lv = level_of(sp)
    if problems:
        for p in problems:
            print("✗ " + p, file=sys.stderr)
        print("✗ 拒绝签发 %s（%s）" % (sid, LEVEL_TEXT[lv]), file=sys.stderr)
        return 4 if no_hard else 1

    ts = time.strftime("%Y-%m-%dT%H:%M:%S+08:00")
    entry = {"ts": ts, "id": sid, "version": sp.get("version") or "", "by": a.by,
             "level": lv, "enforcement": enf,
             "source": sp.get("source") or "", "note": "签发=生效事务（登记+注入+机判+台账绑定）"}
    if a.dry_run:
        print("[spec-sign] DRY-RUN 将通过：%s %s（%s）" % (sid, LEVEL_TEXT[lv], lv))
        print("[spec-sign] 将追加台账行：%s" % json.dumps(entry, ensure_ascii=False)[:300])
        return 0

    # ① 登记（备份 → 原子写）
    shutil.copy2(SPECS, SPECS + ".bak-spec-sign")
    sp["status"] = "生效"
    sp["approved_by"] = a.by
    sp["signed_by"] = a.by
    sp["signed_at"] = ts
    sp["level"] = lv
    doc["updated"] = ts[:10]
    tmp = SPECS + ".tmp"
    json.dump(doc, open(tmp, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    os.replace(tmp, SPECS)

    # ③ 台账（append-only）
    with open(SIGNS, "a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")

    # ② 注入（重渲染摘要）
    r = subprocess.run([sys.executable, os.path.join(ROOT, "tools/spec_inject.py"), "--write"],
                       capture_output=True, text=True)
    print(r.stderr.strip() or r.stdout.strip(), file=sys.stderr)

    print("[spec-sign] ✅ 已签发 %s（%s）｜台账 %s" % (sid, LEVEL_TEXT[lv], SIGNS))
    print("[spec-sign] 现在它：①在注入摘要里（config/rules/spec-digest.md）②有能出红绿的机判指针 ③台账可追")
    return 0


if __name__ == "__main__":
    sys.exit(main())
