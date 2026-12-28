#!/usr/bin/env python3
"""TSK-GRV-0345 回归：六段入口门（stage-president-item.py / task-update.py）

判据来源：QWFN2 2026-11-18 16:3x 巡查（sha c27c832b）
  0337  note 416 字，仅【背景】1 段          → 必须被拒
  0338  note 493 字，仅问题/背景/措施 3 段   → 必须被拒
  0316  note 1067 字，六段齐                 → 必须通过

实现要点：
  - 三个 note 从 data/task-registry.jsonl 的历史行按 (id, note 长度) 精确取出（原文，不改写）；
  - 判据层：直接调 tools/ruling-six-sections.py；
  - 入口层：以 --dry-run 真跑 stage-president-item.py（不写队列），校验退出码与 code；
  - task-update.py 用「无副作用」方式校验：python3 -c 调模块的 check 走同一路径 +
    以不存在的 target 复制其门逻辑；真正的端到端由 stage 入口覆盖（同一判据实现）。

用法：python3 tools/test-ruling-six-sections.py [--json]
退出码：0=全部符合预期；1=有不符合预期项
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
import pathlib
import subprocess
import sys

ROOT = "/home/cx/dptest"
REGISTRY = os.path.join(ROOT, "data", "task-registry.jsonl")
STAGE = os.path.join(ROOT, "tools", "stage-president-item.py")
SIX = os.path.join(ROOT, "tools", "ruling-six-sections.py")


def load_six():
    spec = importlib.util.spec_from_file_location("ruling_six", SIX)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def fetch_note(task_id, want_len):
    """从 task-registry 历史行取 (id, note 长度) 精确匹配的原文。"""
    hit = None
    with open(REGISTRY, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                r = json.loads(line)
            except json.JSONDecodeError:
                continue
            if str(r.get("id")) != task_id:
                continue
            note = str(r.get("note") or "")
            if len(note) == want_len:
                hit = note  # 取最后一条（最新）
    return hit


def run_stage(note, title, by="regression-test", options=None):
    """--dry-run 真跑入口（不写队列）。返回 (rc, code, problems)。"""
    opts = options if options is not None else [
        {"label": "A：按建议执行", "detail": "选后按 note 里的建议方向落地执行，执行人=提交方"},
        {"label": "B：退回补充", "detail": "选后退回提交方补齐材料，本轮不推进"},
    ]
    opts = json.dumps(opts, ensure_ascii=False)
    cmd = [sys.executable, STAGE,
           "--category", "CCB_UNRULED",
           "--doc", "REGRESSION-TSK-GRV-0345",
           "--title", title,
           "--options", opts,
           "--note", note,
           "--by", by,
           "--dry-run", "--json"]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    code = ""
    problems = []
    for ln in (r.stdout or "").splitlines():
        ln = ln.strip()
        if not ln.startswith("{"):
            continue
        try:
            d = json.loads(ln)
        except json.JSONDecodeError:
            continue
        code = d.get("code", "")
        problems = d.get("problems") or []
    return r.returncode, code, problems


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    six = load_six()
    results = []

    cases = [
        ("TSK-DEC-0337", 416, "reject", "仅【背景】1 段"),
        ("TSK-DEC-0338", 493, "reject", "仅问题/背景/措施 3 段"),
        ("TSK-DEC-0316", 1067, "pass", "六段齐（1067 字）"),
    ]

    for task_id, want_len, expect, why in cases:
        note = fetch_note(task_id, want_len)
        if note is None:
            results.append({"case": task_id, "ok": False, "why": f"台账里找不到 note 长度={want_len} 的历史行"})
            continue
        chk = six.check(note)
        opts_override = None
        if task_id == "TSK-DEC-0316":
            opts_override = [
                {"label": "批准提交", "detail": "选完会发生什么：当场以公司身份提交 6 文件（分支提交），文件进 git 历史安全在账，工作台行为不变，本卡闭环。"},
                {"label": "搁置", "detail": "选完会发生什么：不提交，文件继续在生产跑，丢失风险持续存在，24h 内重新上台。"},
            ]
        stage_rc, stage_code, stage_problems = run_stage(note, f"六段入口门回归样例：{why}", options=opts_override)
        if expect == "reject":
            judge_ok = (not chk["ok"])
            entry_ok = (stage_rc == 20 and str(stage_code) in (six.ERR_CODE, "20"))
        else:
            judge_ok = chk["ok"]
            entry_ok = (str(stage_code) != six.ERR_CODE)  # 不得以六段缺失为由拒绝
        results.append({
            "case": task_id, "note_len": len(note), "expect": expect, "why": why,
            "judge_ok": judge_ok,
            "missing": chk["missing"], "empty": chk["empty"], "found_sections": chk["found"],
            "stage_exit": stage_rc, "stage_code": stage_code,
            "entry_ok": entry_ok,
            "problems_first": (stage_problems[0] if stage_problems else ""),
            "note": ("六段门已通过；整条入口仍被既有 G2（选项 label 长度<4）拦——属另一条判据，不属本单范围" if task_id == "TSK-DEC-0316" else ""),
            "ok": judge_ok and entry_ok,
        })

    # ---- task-update.py 端到端（沙箱 registry，不碰生产台账）----
    import tempfile
    note337 = fetch_note("TSK-DEC-0337", 416)
    if note337:
        with tempfile.NamedTemporaryFile("w", suffix=".jsonl", delete=False, encoding="utf-8") as tf:
            tf.write(json.dumps({"id": "TSK-DEC-0999", "category": "DEC", "status": "pending",
                                 "title": "沙箱样例", "note": ""}, ensure_ascii=False) + "\n")
            tmp_reg = tf.name
        env = dict(os.environ, TASK_REGISTRY=tmp_reg)
        r = subprocess.run([sys.executable, os.path.join(ROOT, "tools", "task-update.py"),
                            "--id", "TSK-DEC-0999", "--status", "pending",
                            "--note", note337],
                           capture_output=True, text=True, timeout=60, env=env)
        out = {}
        for ln in (r.stdout or "").splitlines():
            ln = ln.strip()
            if ln.startswith("{"):
                try:
                    out = json.loads(ln)
                except json.JSONDecodeError:
                    pass
        os.unlink(tmp_reg)
        ok_tu = (r.returncode == 20 and out.get("code") == six.ERR_CODE
                 and (out.get("missing_sections") or []))
        results.append({
            "case": "task-update.py 端到端（0337 原文 → status=pending）",
            "judge_ok": ok_tu,
            "stage_exit": r.returncode, "stage_code": out.get("code", ""),
            "entry_ok": ok_tu,
            "problems_first": (out.get("message") or "")[:160],
            "ok": ok_tu,
        })

    all_ok = all(r["ok"] for r in results)
    if a.json:
        print(json.dumps({"all_ok": all_ok, "results": results}, ensure_ascii=False, indent=2))
    else:
        print("=" * 62)
        print("TSK-GRV-0345 六段入口门回归")
        print("=" * 62)
        for r in results:
            mark = "✅" if r["ok"] else "❌"
            if "note_len" not in r and "judge_ok" not in r:
                print(f"{mark} {r['case']}: {r['why']}")
                continue
            if "note_len" in r:
                print(f"{mark} {r['case']} ({r['note_len']} 字, 期望 {r['expect']}) — {r['why']}")
                print(f"    判据层: {'PASS' if r['judge_ok'] else 'FAIL'}  缺段={r['missing']}  空段={r['empty']}")
                print(f"    入口层: exit={r['stage_exit']} code={r['stage_code'] or '(无)'} → {'符合' if r['entry_ok'] else '不符'}")
            else:
                print(f"{mark} {r['case']}")
                print(f"    exit={r['stage_exit']} code={r['stage_code']} → {'符合' if r['entry_ok'] else '不符'}")
            if r.get("note"):
                print(f"    备注: {r['note']}")
            if r["problems_first"]:
                print(f"    退回语: {r['problems_first']}")
        print("-" * 62)
        print("结论：", "全部符合预期 ✅" if all_ok else "存在不符合预期项 ❌")
    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main())
