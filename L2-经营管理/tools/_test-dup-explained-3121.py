#!/usr/bin/env python3
"""_test-dup-explained-3121.py —— 去重"命中必须能指认"的判据（陈方弦 §9.321）

被验件：tools/stage-president-item.py（去重五键 / 两库 / 解释查询）
判据来源：陈方弦 2026-11-29T11:34 §9.321 ——
  「命中要输出 dup_by= / existing_id= / existing_store=；任一键判真却在同一库找不到那行
    ⇒ 报 E_DUP_UNEXPLAINED，不是 10「幂等成功」——那张"已存在"的卡是不是同一个东西，你不知道。」

★ 判据件纪律（§9.336）：本件的每一条断言都在**沙箱目录**里实跑被测件、解析它自己的输出，
  不读生产队列（STAGE_QUEUE/STAGE_PENDING/STAGE_FORMAT_FIX/STAGE_SUBMISSIONS 全指向 /tmp）。

断言：
 ①-1 首次 stage ⇒ status=queued（沙箱内）
 ①-2 同键再 stage ⇒ status=duplicate 且 rc=10
 ①-3 duplicate 必须带 dup_by 且非空
 ①-4 duplicate 必须带 existing_id 且能在沙箱队列里找到该行（**不是"有字符串"而是"真有这行"**）
 ①-5 duplicate 必须带 existing_store 且 ∈ {queue, pending, queue(computed), pending(computed)}
 ②-1 老行无 quality.hash（质量校验前落库的形状）⇒ 仍能指认出是哪一行（store=queue(computed)）
 ②-2 该场景 rc 仍为 10（能解释 ⇒ 幂等成功），不是 20
 ③-1 结构性断言：E_DUP_UNEXPLAINED 分支存在且以 rc=64 发（20=DUPLICATE/handled_by=none ⇒ 不许承载"必须有人改的拒绝"）（判真却指不出时的兜底）
 ③-2 结构性断言：解释查询里出现"现算键"注释/实现（判定现算 ⇒ 解释也现算）
"""
import json
import os
import uuid
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = os.path.join(ROOT, "tools/stage-president-item.py")
NOTE = os.path.join(tempfile.gettempdir(), "note0735.txt")
OPTS = os.path.join(tempfile.gettempdir(), "opts0735.json")
DOC = "docs/05-design/STEP0_项目计划_V1.md"
ok = fail = 0


def ck(name, cond, detail=""):
    global ok, fail
    if cond:
        ok += 1
        print("✅ " + name + ("  ｜ " + str(detail)[:150] if detail else ""))
    else:
        fail += 1
        print("❌ " + name + ("  ｜ " + str(detail)[:200] if detail else ""))


def sandbox():
    d = tempfile.mkdtemp(prefix="_dup3121-")
    env = dict(os.environ,
               STAGE_QUEUE=os.path.join(d, "q.jsonl"),
               STAGE_PENDING=os.path.join(d, "p.json"),
               STAGE_FORMAT_FIX=os.path.join(d, "f.jsonl"),
               STAGE_SUBMISSIONS=os.path.join(d, "s.jsonl"))
    open(env["STAGE_PENDING"], "w", encoding="utf-8").write("{}")
    return d, env


def stage(env, target, title):
    note = open(NOTE, encoding="utf-8").read() if os.path.exists(NOTE) else ""
    opts = open(OPTS, encoding="utf-8").read() if os.path.exists(OPTS) else "[]"
    if not note or opts == "[]":
        print("⚠ 缺少 /tmp/note0735.txt 或 /tmp/opts0735.json（六段+选项样例）⇒ 跳过实跑断言")
        return None, None
    p = subprocess.run([sys.executable, TOOL, "--category", "GATE_SIGNOFF_GAP", "--doc", DOC,
                        "--target", target, "--title", title, "--note", note,
                        "--options", opts, "--by", "chenxiaojiu", "--json"],
                       capture_output=True, text=True, env=env, timeout=180)
    try:
        return p.returncode, json.loads(p.stdout)
    except Exception:
        return p.returncode, {"_raw": (p.stdout or p.stderr)[-400:]}


def main():
    d, env = sandbox()
    try:
        # ★ target 必须唯一：被测件会给每张裁决卡**在台账里开一张 TSK-DEC 卡**（STAGE_QUEUE 管不到台账）。
        #   首版没加后缀 ⇒ 两次跑下来把 TSK-DEC-0736/0737 两张样例卡落进了生产台账（已 withdrawn 作废）。
        #   判据：**判据件的"沙箱"必须覆盖被测件的每一条写路径**，否则它只是部分沙箱。
        uniq = "SBX-%s" % uuid.uuid4().hex[:8]
        rc1, j1 = stage(env, uniq + "-A", "沙箱：去重可解释性自证 " + uniq)
        ck("①-1 首次 stage ⇒ queued", rc1 == 0 and (j1 or {}).get("status") in ("queued", "ok"), j1)
        rc2, j2 = stage(env, uniq + "-A", "沙箱：去重可解释性自证 " + uniq)
        j2 = j2 or {}
        ck("①-2 同键再 stage ⇒ already_exists 且 rc=10（码表 10=ALREADY_EXISTS_IDEMPOTENT；duplicate 这名字属于 20）",
   rc2 == 10 and j2.get("status") == "already_exists", (rc2, j2.get("status")))
        ck("①-3 dup_by 非空", bool(j2.get("dup_by")), j2.get("dup_by"))
        eid = j2.get("existing_id") or ""
        q = os.path.join(d, "q.jsonl")
        ids = []
        if os.path.exists(q):
            for line in open(q, encoding="utf-8"):
                line = line.strip()
                if line:
                    try:
                        ids.append(str(json.loads(line).get("id")))
                    except json.JSONDecodeError:
                        pass
        ck("①-4 existing_id 非空且沙箱队列里真有这行（不是『有字符串』而是『有这行』）",
           bool(eid) and eid in ids, "%s in %s" % (eid, ids[:3]))
        ck("①-5 existing_store 非空且取值合法",
           j2.get("existing_store") in ("queue", "pending", "queue(computed)", "pending(computed)"),
           j2.get("existing_store"))

        # ② 老行无 quality.hash：判真靠现算键 ⇒ 解释也必须现算，否则指不出
        d2 = tempfile.mkdtemp(prefix="_dup3121-legacy-")
        env2 = dict(env, STAGE_QUEUE=os.path.join(d2, "q.jsonl"),
                    STAGE_PENDING=os.path.join(d2, "p.json"),
                    STAGE_FORMAT_FIX=os.path.join(d2, "f.jsonl"),
                    STAGE_SUBMISSIONS=os.path.join(d2, "s.jsonl"))
        open(env2["STAGE_PENDING"], "w", encoding="utf-8").write("{}")
        uniq2 = "SBX-%s" % uuid.uuid4().hex[:8]
        with open(env2["STAGE_QUEUE"], "w", encoding="utf-8") as f:
            f.write(json.dumps({"id": "RUL-LEGACY-NOHASH-1", "category": "GATE_SIGNOFF_GAP",
                                "doc": DOC, "target": uniq2, "note": "", "title": "",
                                "status": "queued"}, ensure_ascii=False) + "\n")
        rc3, j3 = stage(env2, uniq2, "沙箱：老行无 quality.hash " + uniq2)
        # ★ 自清：被测件会给每个新 stage 在**生产台账**开一张 TSK-DEC 卡（append-only，删不掉）。
        #   判据件自己生的副产物，由判据件自己作废，否则"跑一次测试多两张卡"会污染看板。
        for _j in (j1 or {}, j3 or {}):
            _tid = str(_j.get("task_id") or "")
            if _tid.startswith("TSK-DEC-"):
                subprocess.run([sys.executable, os.path.join(ROOT, "tools/task-update.py"),
                                "--id", _tid, "--status", "withdrawn",
                                "--reason", "样例卡作废：tools/_test-dup-explained-3121.py 沙箱自证的副产物，非待裁事项。"],
                               capture_output=True, text=True, timeout=120)
        j3 = j3 or {}
        ck("②-1 无 quality.hash 的老行仍能指认（store=queue(computed)）",
           j3.get("existing_id") == "RUL-LEGACY-NOHASH-1" and "computed" in str(j3.get("existing_store")),
           "%s/%s" % (j3.get("existing_id"), j3.get("existing_store")))
        ck("②-2 该场景 rc=10（能解释 ⇒ 幂等），不是 20", rc3 == 10, rc3)
        shutil.rmtree(d2, ignore_errors=True)
    finally:
        shutil.rmtree(d, ignore_errors=True)

    src = open(TOOL, encoding="utf-8").read()
    ck("③-1 E_DUP_UNEXPLAINED 分支存在且以 rc=64 发（20=DUPLICATE/handled_by=none，不许承载『必须有人改的拒绝』）",
       'E_DUP_UNEXPLAINED", 64' in src, "源码里 '%s'" % 'E_DUP_UNEXPLAINED", 64')
    ck("③-2 解释查询里有『现算键』实现（判定现算 ⇒ 解释也现算）",
       "_computed_root" in src and "queue(computed)" in src)
    print("\n判据：%s %d ❌ %d" % ("✅", ok, fail))
    return 0 if fail == 0 else 3


if __name__ == "__main__":
    sys.exit(main())
