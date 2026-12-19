#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判据自证：`tools/stage-queue-board-consistency.py`（TSK-GRV-0382 AC① 负控 + R-20261211 三阶自证）

背景：
  0378 落地了 board\\queue 一致性判据，但没有负控测试——「判据红」与「判据坏了恒红/恒绿」
  在输出上不可区分。AC①：故意造一张 board/queue 断裂卡，判据必须抓红。
  R-20261211（总裁 2026-11-25 批）：判据必须自带三阶自证，缺一即视为未自证：
    一阶：每条断言配一个能使其变红的变异（坏实现会红）；
    二阶：喂一条文本变、语义不变的等价改动，判据结论必须不变（被等价改动骗 = 无判别力）；
    三阶：把判定的 ✓/✗ 出口强制恒真/恒假，自证必须随之失败。

★ 本测试只在 /tmp 沙箱造卡，**不碰生产**；开跑前后对生产 queue/board 件取 sha256 断言一致。
运行：python3 tools/_test-stage-queue-board-consistency.py     （全绿 rc=0，任一红 rc=1）
"""
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = os.path.join(BASE, "tools", "stage-queue-board-consistency.py")
PROD_QUEUE = os.path.join(BASE, "reports", "president-pending-queue.jsonl")
PROD_BOARD = os.path.join(BASE, "reviews-site", "data", "pending-rulings.json")

OK = FAIL = 0


def ck(name, cond, detail=""):
    global OK, FAIL
    if cond:
        OK += 1
        print("  ✅ %s" % name)
    else:
        FAIL += 1
        print("  ❌ %s  %s" % (name, str(detail)[:300]))


def run_tool(queue, board, tool=TOOL):
    """跑判据（--json 便于断言）。返回 (rc, 解析出的 json 结果 dict 或 None, stdout)。"""
    p = subprocess.run([sys.executable, tool, "--queue", queue, "--board", board, "--json"],
                       capture_output=True, text=True, timeout=120)
    j = None
    for ln in reversed(p.stdout.strip().splitlines()):
        ln = ln.strip()
        if ln.startswith("{"):
            try:
                j = json.loads(ln)
            except ValueError:
                j = None
            break
    return p.returncode, j, p.stdout


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def make_mutant(src, const_rc, label):
    """把判据的 ✓/✗ 出口（rc 计算那一行）强制成恒定值。返回 (mutant路径或None, 原因)。"""
    anchor = "rc = 1 if (only_board or only_queue) else 0"
    if anchor not in src:
        return None, "锚点不在源码里（判据变了？）"
    if src.count(anchor) != 1:
        return None, "锚点不唯一（%d 处），不许猜是哪一行" % src.count(anchor)
    mdir = tempfile.mkdtemp(prefix="sqb-mutant-%s-" % label)
    mpath = os.path.join(mdir, "mutant.py")
    with open(mpath, "w", encoding="utf-8") as f:
        f.write(src.replace(anchor, "rc = %d  # MUTANT-%s" % (const_rc, label)))
    if anchor in open(mpath, encoding="utf-8").read():
        os.remove(mpath)
        return None, "替换未生效（同形变异 = 没打中）"
    return mpath, ""


def main():
    sandbox = tempfile.mkdtemp(prefix="sqb-negtest-")
    print("[沙箱] %s（生产件只读）" % sandbox)

    # ---- 生产纯度：开跑前快照 ----
    before = {p: sha256(p) for p in (PROD_QUEUE, PROD_BOARD) if os.path.exists(p)}

    # ---- 基线夹具：一致对（2 张卡，board.id ↔ queue.task_id 全连上）----
    def write_fixture(dirpath):
        q = os.path.join(dirpath, "queue.jsonl")
        b = os.path.join(dirpath, "board.json")
        with open(q, "w", encoding="utf-8") as f:
            f.write(json.dumps({"id": "RUL-NEG-A", "task_id": "TSK-DEC-9001",
                                "status": "queued", "category": "BUDGET_COST_CHANGE"},
                               ensure_ascii=False) + "\n")
            f.write(json.dumps({"id": "RUL-NEG-B", "task_id": "TSK-DEC-9002",
                                "status": "queued"}, ensure_ascii=False) + "\n")
        with open(b, "w", encoding="utf-8") as f:
            json.dump({"president_items": [
                {"id": "TSK-DEC-9001", "title": "卡 A"},
                {"id": "TSK-DEC-9002", "title": "卡 B"},
            ]}, f, ensure_ascii=False)
        return q, b

    q0, b0 = write_fixture(sandbox)

    print("\n[一阶·正控] 一致对必须绿（判据不是恒红）")
    rc, j, out = run_tool(q0, b0)
    ck("一阶-1 一致对 rc=0", rc == 0, "rc=%s" % rc)
    ck("一阶-1 两差集皆空", j is not None and j["only_board"] == [] and j["only_queue"] == [], j)

    print("\n[一阶·负控 AC①] 故意造一张 board/queue 断裂卡（台面有、队列无），判据必须抓红")
    d1 = os.path.join(sandbox, "severed-board")
    os.makedirs(d1)
    shutil.copy(q0, d1 + "/queue.jsonl")
    b1 = d1 + "/board.json"
    bb = json.load(open(b0, encoding="utf-8"))
    bb["president_items"].append({"id": "TSK-DEC-9999-NEG", "title": "断裂卡（负控注入）"})
    json.dump(bb, open(b1, "w", encoding="utf-8"), ensure_ascii=False)
    rc, j, out = run_tool(d1 + "/queue.jsonl", b1)
    ck("一阶-2 断裂卡 rc=1（红）", rc == 1, "rc=%s" % rc)
    ck("一阶-2 点名断裂卡进 board\\queue",
       j is not None and "TSK-DEC-9999-NEG" in j["only_board"], j)

    print("\n[一阶·负控反向] 队列有、台面无（台面滞后方向），判据必须抓红")
    d2 = os.path.join(sandbox, "severed-queue")
    os.makedirs(d2)
    q2 = d2 + "/queue.jsonl"
    with open(q2, "w", encoding="utf-8") as f:
        f.write(open(q0, encoding="utf-8").read())
        f.write(json.dumps({"id": "RUL-NEG-Q", "task_id": "TSK-DEC-8888", "status": "queued"},
                           ensure_ascii=False) + "\n")
    rc, j, out = run_tool(q2, b0)
    ck("一阶-3 反向断裂 rc=1（红）", rc == 1, "rc=%s" % rc)
    ck("一阶-3 点名反向断裂卡进 queue\\board",
       j is not None and "TSK-DEC-8888" in j["only_queue"], j)

    print("\n[一阶·缺域] 域文件缺失必须 rc=2（缺域 ≠ 差集为空，不许出绿）")
    rc, j, out = run_tool(os.path.join(sandbox, "nope-queue.jsonl"),
                          os.path.join(sandbox, "nope-board.json"))
    ck("一阶-4 缺域 rc=2", rc == 2, "rc=%s out=%s" % (rc, out[-200:]))

    print("\n[一阶·真态] 生产数据是坏态（171/185 在案），判据跑生产必须红（恒绿判据在此现形）")
    rc, j, out = run_tool(PROD_QUEUE, PROD_BOARD)
    ck("一阶-5 生产坏态 rc=1", rc == 1, "rc=%s" % rc)
    ck("一阶-5 生产 board\\queue 非空且点名",
       j is not None and len(j["only_board"]) > 0 and len(j["only_queue"]) > 0, j)

    print("\n[二阶·等价不变] 文本变、语义不变 ⇒ 结论必须不变（被等价改动骗 = 无判别力）")
    # eq-1：board 件重写（键序/缩进全变，items 集合不变）
    d3 = os.path.join(sandbox, "eq-board-shape")
    os.makedirs(d3)
    eqb = d3 + "/board.json"
    raw = json.load(open(b0, encoding="utf-8"))
    json.dump({"president_items": [dict(reversed(list(x.items()))) for x in raw["president_items"]],
               "incomplete_items": 0}, open(eqb, "w", encoding="utf-8"),
              ensure_ascii=False, indent=4)
    rc, j, out = run_tool(q0, eqb)
    ck("二阶-1 board 换形后 rc 仍 0 且差集仍空",
       rc == 0 and j["only_board"] == [] and j["only_queue"] == [], "rc=%s j=%s" % (rc, j))
    # eq-2：queue 行序倒转（同 id 各一行 ⇒ 去重结果不变）
    d4 = os.path.join(sandbox, "eq-queue-order")
    os.makedirs(d4)
    lines = [l for l in open(q0, encoding="utf-8") if l.strip()]
    open(d4 + "/queue.jsonl", "w", encoding="utf-8").write("".join(reversed(lines)))
    rc, j, out = run_tool(d4 + "/queue.jsonl", b0)
    ck("二阶-2 queue 行序倒转后结论不变",
       rc == 0 and j["only_board"] == [] and j["only_queue"] == [], "rc=%s j=%s" % (rc, j))
    # eq-3：queue 重复一行（append-only 末行为准 ⇒ 内容同 ⇒ 语义同）
    d5 = os.path.join(sandbox, "eq-queue-dup")
    os.makedirs(d5)
    open(d5 + "/queue.jsonl", "w", encoding="utf-8").write(open(q0, encoding="utf-8").read() * 2)
    rc, j, out = run_tool(d5 + "/queue.jsonl", b0)
    ck("二阶-3 queue 重复行后结论不变",
       rc == 0 and j["only_board"] == [] and j["only_queue"] == [], "rc=%s j=%s" % (rc, j))

    print("\n[三阶·打断判定出口] 把 ✓/✗ 出口强制恒真/恒假，自证必须随之失败")
    src = open(TOOL, encoding="utf-8").read()

    def selfproof_under(toolpath, label):
        """在一阶/二阶的断言集上跑一遍，返回 (红的条数, 明细)。"""
        fails = []
        rc, j, _ = run_tool(q0, b0, tool=toolpath)
        if not (rc == 0 and j and j["only_board"] == [] and j["only_queue"] == []):
            fails.append("正控(一致对)在 %s 下不绿" % label)
        rc, j, _ = run_tool(d1 + "/queue.jsonl", b1, tool=toolpath)
        if not (rc == 1 and j and "TSK-DEC-9999-NEG" in j["only_board"]):
            fails.append("负控(断裂卡抓红+点名)在 %s 下失败" % label)
        rc, j, _ = run_tool(q2, b0, tool=toolpath)
        if not (rc == 1 and j and "TSK-DEC-8888" in j["only_queue"]):
            fails.append("负控(反向断裂抓红+点名)在 %s 下失败" % label)
        rc, _, _ = run_tool(os.path.join(sandbox, "nope.jsonl"),
                            os.path.join(sandbox, "nope.json"), tool=toolpath)
        if rc != 2:
            fails.append("缺域 rc=2 在 %s 下失败" % label)
        return fails

    mg, why_g = make_mutant(src, 0, "GREEN")
    ck("三阶-1 恒绿变异体构造成功", mg is not None, why_g)
    if mg:
        f_g = selfproof_under(mg, "恒绿变异体")
        ck("三阶-1 恒绿判定的自证必红（至少断到负控/点名）", len(f_g) >= 1, f_g)
        print("     恒绿变异体被打断的断言：%s" % "；".join(f_g))
    mr, why_r = make_mutant(src, 1, "RED")
    ck("三阶-2 恒红变异体构造成功", mr is not None, why_r)
    if mr:
        f_r = selfproof_under(mr, "恒红变异体")
        ck("三阶-2 恒红判定的自证必红（至少断到正控）", len(f_r) >= 1, f_r)
        print("     恒红变异体被打断的断言：%s" % "；".join(f_r))

    print("\n[纯度] 生产件开跑前后 sha256 必须一致（负控只动沙箱，不污染生产）")
    after = {p: sha256(p) for p in before}
    ck("纯度-1 生产 queue/board 未被本测试改动", after == before,
       {k: [before.get(k), after.get(k)] for k in before if before.get(k) != after.get(k)})

    print("\n三格：域=stage-queue-board 判据自证｜坏项=%d｜通过=%s" % (FAIL, "YES" if FAIL == 0 else "NO"))
    print("  断言 %d 绿 / %d 红。" % (OK, FAIL))
    if FAIL == 0:
        print("  ✅ 三阶自证齐：一阶负控抓红（AC① 断裂卡红且点名）、二阶等价不变、三阶打断判定出口自证必红。")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
