#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判据：飞书批示关联**不许把 list 写进台账、不许整份重写**（陈方弦扫出 L133/L213，VP 2026-11-28 14:45 归开发）。

原写法两处错：
  ① `dup.setdefault("directive_comment_ids", []).append(cid)` ⇒ **list 作字段值**：
     读到它的人永远不知道"一条还是一堆"；而"取第 0 条"在只有 1 条时恒对、多条时恒错（§9.43 那一族）。
  ② 配套 `save_rows()` 是**整份重写**（`"\\n".join(...)` 写回全文件），与"台账只追加"相反：
     并发写者窗口内的行会被静默覆盖，历史版本不留痕。

修法：字段保持**单值**（last_directive_comment_id + directive_count），关联明细落 **append-only** 事件件。

三阶：
  一阶 坏实现必红：**修复前那一版**（按 sha 1dd2df03 钉死，不是 HEAD）里
                   `directive_comment_ids` 仍以 `setdefault(... , [])` 形态出现
  二阶 修后必绿：`stamp_single` 产出单值、退役 list；`link_event` 只追加一行、不改原文件
  三阶 尺子能红：把事件件改成"重写"（覆盖）⇒ 追加判据必须红
"""
import importlib.util
import json
import os
import re
import os

_ROOT = "/home/cx/dptest"
import os
import subprocess
import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _judge_baseline as _jb  # ★ §9.61：基线按 sha 钉死，不许写 HEAD
import sys
import tempfile

BASE = "/home/cx/dptest"
SUT = os.path.join(BASE, "tools", "feishu-bridge", "approval-sign.py")
OK = FAIL = 0


def ck(name, cond, detail=""):
    global OK, FAIL
    if cond:
        OK += 1
        print("  ✅ %s" % name)
    else:
        FAIL += 1
        print("  ❌ %s %s" % (name, str(detail)[:300]))


def load(path=SUT, name="apsign"):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    sys.modules[name] = m
    spec.loader.exec_module(m)
    return m


def main():
    global OK, FAIL
    print("[一阶 坏实现必红：修复前那一版仍把 list 写进台账（基线 sha 钉死，与 HEAD 无关）]")
    # ★ 变量名也叫 pre 不叫 head：名字不会被任何测试检查，而它会被下一个读者当作判据来源
    pre = _jb.baseline_src("tools/feishu-bridge/approval-sign.py", "1dd2df03")[0]
    ck("①-0 baseline 里确实有 list 写法（不是空变异）",
       bool(re.search(r'setdefault\("directive_comment_ids",\s*\[\]\)', pre)), "")
    # ★ 陈方弦 2026-11-28 15:41（§9.74）：**断言必须双向** ——
    #   只断言「baseline 里没有 X」时，唯一的失败模式是"基线变了"，
    #   而它变红的样子像"测试坏了"——**失败的原因被失败的形状盖住了**。
    #   本件是"删掉"型修复，所以成对断言写成：基线**没有**退役行 + 当前**有**退役行。
    _probs = _jb.assert_baseline_is_broken(
        pre, open(os.path.join(_ROOT, "tools/feishu-bridge/approval-sign.py"), encoding="utf-8").read(),
        'row.pop("directive_comment_ids", None)')
    ck("①-0b 双向断言：基线无退役行 / 当前有退役行 / 两版不同（三条一次判）", _probs == [], _probs)
    ck("①-1 baseline 走的是整份重写 save_rows（与只追加相反）",
       "def save_rows" in pre and '"\\n".join' in pre, "")

    tmp = tempfile.mkdtemp(prefix="apsign-")
    try:
        print("\n[二阶 修后必绿：单值 + append-only 事件件]")
        # ★ 只在**真代码**里找，不扫注释/文档字符串 —— 否则"注释里写着原罪"会被判成"还在犯"。
        #   （这就是今晚那条：判据要能区分"提到"与"做了"。）
        import ast as _ast
        _tree = _ast.parse(open(SUT, encoding="utf-8").read())
        _bad = []
        for _n in _ast.walk(_tree):
            if isinstance(_n, _ast.Call) and isinstance(_n.func, _ast.Attribute) \
                    and _n.func.attr == "setdefault" and _n.args \
                    and isinstance(_n.args[0], _ast.Constant) \
                    and _n.args[0].value == "directive_comment_ids":
                _bad.append(getattr(_n, "lineno", "?"))
        ck("②-0 真代码里已无 setdefault(\"directive_comment_ids\") 调用（注释提到不算）",
           not _bad, _bad)
        # 沙箱：把 WO_REG 指到临时目录，再调真函数
        m = load()
        m.WO_REG = __import__("pathlib").Path(os.path.join(tmp, "wo-registry.jsonl"))
        row = {"wo_id": "WO-DIRECTIVE-TEST-1", "status": "open",
               "directive_comment_ids": ["c-old-1", "c-old-2"]}
        m.stamp_single(row, "c-new-3")
        ck("②-1 落盘字段是**单值** last_directive_comment_id", row.get("last_directive_comment_id") == "c-new-3",
           row.get("last_directive_comment_id"))
        ck("②-2 list 字段已退役（不再有 list 写进台账）", "directive_comment_ids" not in row,
           list(row))
        ck("②-3 计数可算（旧 list 2 条 + 本次 1 条 = 3）", row.get("directive_count") == 3,
           row.get("directive_count"))
        fd = m.link_event("WO-DIRECTIVE-TEST-1", "c-new-3", "dup_linked")
        m.link_event("WO-DIRECTIVE-TEST-1", "c-new-4", "dup_linked")
        lines = [l for l in open(fd, encoding="utf-8") if l.strip()]
        ck("②-4 事件件是 append-only：两次调用 ⇒ 2 行（不覆盖）", len(lines) == 2, len(lines))
        rec = json.loads(lines[0])
        ck("②-5 事件行字段齐（wo_id/comment_id/event/ts）",
           all(k in rec for k in ("wo_id", "comment_id", "event", "ts")), rec)
        ck("②-6 事件件与 work-order 登记表不是同一份文件（不重写登记表）",
           str(fd) != str(m.WO_REG), (str(fd), str(m.WO_REG)))

        print("\n[三阶 尺子能红：把事件件改成覆盖写 ⇒ 追加判据必须红]")
        fd2 = os.path.join(tmp, "links-overwrite.jsonl")
        with open(fd2, "w", encoding="utf-8") as f:
            f.write(json.dumps({"wo_id": "X", "comment_id": "c1"}, ensure_ascii=False) + "\n")
        with open(fd2, "w", encoding="utf-8") as f:   # 覆盖写（坏实现）
            f.write(json.dumps({"wo_id": "X", "comment_id": "c2"}, ensure_ascii=False) + "\n")
        n2 = len([l for l in open(fd2, encoding="utf-8") if l.strip()])
        ck("③-1 覆盖写之后只剩 1 行 ⇒ '两次调用 2 行'这条判据确实能红", n2 == 1, n2)

        print("\n判据：✅%d ❌%d" % (OK, FAIL))
        return 0 if FAIL == 0 else 1
    finally:
        import shutil
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
