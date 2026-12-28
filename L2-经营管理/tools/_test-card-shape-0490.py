#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""TSK-DEL-0490 判据：卡面形状检查器（三阶自证：坏实现红 / 好实现绿 / 变异必翻转）。"""
import json
import os
import subprocess
import sys
import tempfile

BASE = "/home/cx/dptest"
TOOL = os.path.join(BASE, "tools", "card-shape.py")
OK = FAIL = 0


def ck(name, cond, detail=""):
    global OK, FAIL
    if cond:
        OK += 1
        print("  ✅ %s" % name)
    else:
        FAIL += 1
        print("  ❌ %s" % name)
        if detail != "":
            print("     → %s" % (str(detail)[:500],))


def write_ledger(rows):
    fd, p = tempfile.mkstemp(suffix=".jsonl")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    return p


def run(led, extra=()):
    r = subprocess.run([sys.executable, TOOL, "--json", *extra], capture_output=True, text=True,
                       env=dict(os.environ, CARD_SHAPE_ROOT=BASE, CARD_SHAPE_LEDGER=led))
    return r


def run_with(led, extra=()):
    """用临时台账跑（工具按 CARD_SHAPE_ROOT 定位台账 ⇒ 这里改成指向临时根下的 data/）。"""
    root = tempfile.mkdtemp(prefix="cardshape-")
    os.makedirs(os.path.join(root, "data"), exist_ok=True)
    dst = os.path.join(root, "data", "task-registry.jsonl")
    with open(led, encoding="utf-8") as s, open(dst, "w", encoding="utf-8") as d:
        d.write(s.read())
    r = subprocess.run([sys.executable, TOOL, "--json", *extra], capture_output=True, text=True,
                       env=dict(os.environ, CARD_SHAPE_ROOT=root))
    try:
        j = json.loads(r.stdout)
    except Exception:
        j = {}
    return r.returncode, j


def main():
    print("[① 坏实现必红：AC 存成 str ⇒ E_AC_NOT_LIST]")
    bad = [{"id": "T-1", "acceptance_criteria": "AC1 …\nAC2 …", "owner_seat": "chenzhengfei"}]
    led = write_ledger(bad)
    rc, j = run_with(led)
    ck("①-1 rc=1（有发现）", rc == 1, rc)
    ck("①-2 码是 E_AC_NOT_LIST", any(p["code"] == "E_AC_NOT_LIST"
                                     for r in j.get("results", []) for p in r["problems"]), j)
    ck("①-3 报出形状 str（不是只说『有问题』）",
       (j.get("results") or [{}])[0].get("ac_shape") == "str", j.get("results"))

    print("\n[② 好实现必绿：AC 是 list ⇒ 无发现]")
    good = [{"id": "T-2", "acceptance_criteria": ["AC1 …", "AC2 …"], "owner_seat": "chenzhengfei"}]
    led2 = write_ledger(good)
    rc2, j2 = run_with(led2)
    ck("②-1 rc=0", rc2 == 0, rc2)
    ck("②-2 bad=0 且 ac_str=0", j2.get("bad") == 0 and j2.get("ac_str") == 0, j2)

    print("\n[③ 孤证必红：owner_seat 占位符]")
    ph = [{"id": "T-3", "acceptance_criteria": ["a"], "owner_seat": "owner_unresolved"}]
    rc3, j3 = run_with(write_ledger(ph))
    ck("③-1 命中 E_OWNER_PLACEHOLDER（即便 AC 合规）",
       rc3 == 1 and any(p["code"] == "E_OWNER_PLACEHOLDER"
                        for r in j3.get("results", []) for p in r["problems"]), j3)

    print("\n[④ 空判必须与全绿分开：分母 0 ⇒ rc=4，不是 rc=0]")
    empty = write_ledger([])
    rc4, j4 = run_with(empty)
    ck("④-1 台账为空 ⇒ rc=**4**（什么都没看）", rc4 == 4, (rc4, j4.get("checked")))
    ck("④-2 输出里 checked=0（不许把它读成『全绿』）", j4.get("checked") == 0, j4.get("checked"))

    print("\n[⑤ 版本 vs 卡：同 id 多行只取末行（把版本数当行数＝今晚第 N 次踩的坑）]")
    dup = [{"id": "T-5", "acceptance_criteria": "old\nac", "owner_seat": "x"},
           {"id": "T-5", "acceptance_criteria": ["new ac"], "owner_seat": "chenzhengfei"}]
    rc5, j5 = run_with(write_ledger(dup))
    ck("⑤-1 同 id 两行 ⇒ 只算 **1 张卡**（且按末行判为 list ⇒ 绿）",
       j5.get("checked") == 1 and rc5 == 0, (j5.get("checked"), rc5))

    print("\n[⑥ 变异必翻转：把 AC 判定反转 ⇒ 好实现变红]")
    src = open(TOOL, encoding="utf-8").read()
    mut = src.replace('    if shape != "list":', '    if shape == "list":', 1)
    ck("⑥-0 变异确实改到了 AC 判定", mut != src, "")
    mp = "/tmp/_mut-card-shape.py"
    open(mp, "w", encoding="utf-8").write(mut)
    root = tempfile.mkdtemp(prefix="cardshape-mut-")
    os.makedirs(os.path.join(root, "data"), exist_ok=True)
    with open(os.path.join(root, "data", "task-registry.jsonl"), "w", encoding="utf-8") as f:
        for r in good:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    r6 = subprocess.run([sys.executable, mp, "--json"], capture_output=True, text=True,
                        env=dict(os.environ, CARD_SHAPE_ROOT=root))
    ck("⑥-1 变异后『好卡』被判红（证明 ②-1 不是恒真）", r6.returncode == 1, r6.returncode)

    print("\n[⑦ --help 必须列出信里给出的参数（信里给的入口必须存在）]")
    r7 = subprocess.run([sys.executable, TOOL, "--help"], capture_output=True, text=True)
    ck("⑦-1 --help 里有 --ids（我第一版手搓 argv ⇒ 信里写了 --ids 而 --help 里没有，"
       "check-quoted-cmds 判 E_QUOTED_CMD_UNRUNNABLE）",
       "--ids" in (r7.stdout or ""), (r7.stdout or "")[:200])
    ck("⑦-2 --help 里有 --json", "--json" in (r7.stdout or ""), "")

    print("\n判据：✅%d ❌%d" % (OK, FAIL))
    print(json.dumps({"measured_at": __import__("datetime").datetime.now().astimezone().isoformat(timespec="seconds"),
                      "subject": "tools/card-shape.py", "measured_domain": OK + FAIL,
                      "target_domain": 13, "pass": OK, "fail": FAIL,
                      "rc": 0 if FAIL == 0 else 1}, ensure_ascii=False))
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
