#!/usr/bin/env python3
"""test-legacy-id.py — TSK-DEL-0450 回归（5 例）

T1 三张非规范 id 都能被 task-update / task-gate / task-render 解析
T2 标记脚本给三张卡追加 legacy_nonstandard_id=true，且幂等
T3 标记是 append-only：原文件字节完全保留
T4 一条命令复算：非规范且未标记数 0（--strict rc=0）
T5 反例：新 id 含 '/' 写入被 task-register 拒绝（不许静默接受）
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = "/home/cx/dptest"
PROD_REG = os.path.join(ROOT, "data", "task-registry.jsonl")
TARGETS = [
    "TSK-DEC-RUL-data/che",
    "TSK-DEC-RUL-config/d",
    "TSK-DEC-RUL-EQWO③-WO",
]
PASS, FAIL = [], []


def run(args, env=None, timeout=30):
    e = dict(os.environ)
    if env:
        e.update(env)
    return subprocess.run([sys.executable] + args, cwd=HERE, env=e,
                          text=True, capture_output=True, timeout=timeout)


def check(name, ok, detail=""):
    (PASS if ok else FAIL).append(name)
    print(("PASS " if ok else "FAIL ") + name + ((" :: " + detail) if detail and not ok else ""))


def latest(path):
    out = {}
    for line in open(path, encoding="utf-8"):
        line = line.strip()
        if line:
            r = json.loads(line)
            out[r.get("id")] = r
    return out


def fixture(tmp):
    """从生产台账复制，并只对 3 张目标行去掉标记，造出「未标记」起点。"""
    dst = os.path.join(tmp, "task-registry.jsonl")
    rows = [json.loads(x) for x in open(PROD_REG, encoding="utf-8") if x.strip()]
    with open(dst, "w", encoding="utf-8") as f:
        for r in rows:
            if r.get("id") in TARGETS:
                r = dict(r)
                r.pop("legacy_nonstandard_id", None)
                r.pop("legacy_id", None)
                r.pop("legacy_nonstandard_reason", None)
                r.pop("legacy_marked_at", None)
                r.pop("legacy_marked_by", None)
                r.pop("id_legacy_malformed", None)
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    return dst


def main():
    tmp = tempfile.mkdtemp(prefix="tsk0450-")
    reg = fixture(tmp)
    before = open(reg, "rb").read()

    # T4a 起点：3 张未标记
    a = run([os.path.join(HERE, "legacy-id-audit.py"), "--registry", reg, "--json", "--strict"])
    data = json.loads(a.stdout)
    check("T4a 起点非规范未标记=3", a.returncode == 1 and data["unmarked_total"] == 3,
          a.stdout + a.stderr)

    # T1 解析（标记前也必须是稳定的字符串 id，不因 / 或 ③ 跳过）
    gate = run([os.path.join(HERE, "task-gate.py"), "--task", TARGETS[2], "--to", "ruled", "--json"])
    try:
        gj = json.loads(gate.stdout)
    except Exception:
        gj = {}
    check("T1a task-gate 解析含 ③ 的 id", gj.get("task_id") == TARGETS[2] and gj.get("from") == "ruled",
          gate.stdout + gate.stderr)
    upd = run([os.path.join(HERE, "task-update.py"), "--id", TARGETS[0], "--owner", "chenxiaojiu", "--owner-only",
               "--reason-msg", "session-b4aab3f8-7cbd-4acb-b7d1-d81accda6395:1"],
              env={"TASK_REGISTRY": reg})
    check("T1b task-update 解析含 / 的 id", upd.returncode == 0 and '"success": true' in upd.stdout,
          upd.stdout + upd.stderr)
    out_board = os.path.join(tmp, "board.json")
    ren = run([os.path.join(HERE, "task-render.py"), "--output", out_board],
              env={"TASK_REGISTRY": reg})
    try:
        b = json.load(open(out_board, encoding="utf-8"))
        ids = [x["id"] for x in b["tabs"]["DEC"]["items"]]
    except Exception:
        ids = []
    check("T1c task-render 不跳过 3 张非规范 id", all(t in ids for t in TARGETS),
          ren.stdout + ren.stderr)

    # T2 落标 + 幂等
    m = run([os.path.join(HERE, "legacy-id-mark.py"), "--registry", reg, "--apply", "--json"])
    try:
        mj = json.loads(m.stdout)
    except Exception:
        mj = {}
    check("T2a mark --apply 标记 3 张", m.returncode == 0 and sorted(mj.get("marked", [])) == sorted(TARGETS),
          m.stdout + m.stderr)
    lr = latest(reg)
    check("T2b 最新行 legacy_nonstandard_id=true", all(lr.get(t, {}).get("legacy_nonstandard_id") is True for t in TARGETS))
    m2 = run([os.path.join(HERE, "legacy-id-mark.py"), "--registry", reg, "--apply", "--json"])
    try:
        m2j = json.loads(m2.stdout)
    except Exception:
        m2j = {}
    check("T2c 再跑幂等（would_mark=0）", m2.returncode == 0 and not m2j.get("would_mark"), m2.stdout + m2.stderr)

    # T3 append-only：标记只追加，原字节是前缀
    after = open(reg, "rb").read()
    check("T3 标记 append-only（原字节前缀不变）", after.startswith(before) and len(after) > len(before))

    # T4b 终点：0 未标记
    a2 = run([os.path.join(HERE, "legacy-id-audit.py"), "--registry", reg, "--json", "--strict"])
    try:
        a2j = json.loads(a2.stdout)
    except Exception:
        a2j = {}
    check("T4b 终点非规范未标记=0（--strict rc=0）", a2.returncode == 0 and a2j.get("unmarked_total") == 0,
          a2.stdout + a2.stderr)

    # T5 反例：新 id 含 /，task-register 必须拒
    bad = json.dumps({
        "id": "TSK-BAD/0450", "category": "DEL", "title": "非规范 id 反例必须被拒",
        "dedup_key": "AC4-BAD-SLASH-0450", "origin": "vp", "channel": "vp-dispatch",
        "dispatcher": "陈小九-VP", "owner_seat": "chenfangsi", "stage": "开发",
        "acceptance_criteria": "构造含 / 的新 id 写入必须被拒；检查返回 success=false 且错误信息含 id 含非法字符",
    }, ensure_ascii=False)
    r = run([os.path.join(HERE, "task-register.py"), "--dry-run", "--json", bad],
            env={"TASK_REGISTRY": reg})
    check("T5 含 / 的新 id 被拒（不静默接受）",
          r.returncode != 0 or "id 含非法字符" in (r.stdout + r.stderr),
          r.stdout + r.stderr)

    print("\nRESULT: PASS %d/%d" % (len(PASS), len(PASS) + len(FAIL)))
    shutil.rmtree(tmp, ignore_errors=True)
    return 0 if not FAIL else 1


if __name__ == "__main__":
    sys.exit(main())
