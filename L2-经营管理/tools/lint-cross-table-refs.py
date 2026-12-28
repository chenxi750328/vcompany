#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""跨表引用静态检查：任何跨表引用必须回答「哪张表」与「那张表的哪个键」。

来由（陈方弦 2026-11-28 15:45，§9.76b）：
  我今晚第三次因"同一个对象在不同表里叫不同名字"踩雷：
  台面卡 id = `RUL-*`（**台账里根本没有这个 id**），要引用的对象在台账里叫 `TSK-DEC-0674`。
  第一版拿卡 id 查台账 ⇒ 空串 ⇒ "两稿不同"被误判成"台账没有 note"。
他的三条，逐条落地：
  R1 `E_REF_NO_TABLE`     引用值不在它被引用的那张表里 ⇒ 红，并**指出它到底在哪张表**
  R2 `E_REF_UNRESOLVED`   引用字段存在但解析不出来 ⇒ **rc=2 明说**，不许降级成"该字段为空"
                          ——「查不到」与「没有」在数据上同形，而责任相反：
                            前者是引用写错了，后者是对象真没有。
  R3 `E_REF_BARE_PREFIX`  代码里出现 `RUL-` 这类**别的表的主键前缀**，却没在同一处写明表名 ⇒ 红
                          （他要求的形态：**做成静态检查，而不是"下次记得"**）

用法：python3 tools/lint-cross-table-refs.py [--json]
退出码：0 全绿 / 1 有违例 / 2 引用解析不出来（R2）
"""
import datetime
import json
import os
import re
import sys

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

ROOT = "/home/cx/dptest"
LEDGER = os.path.join(ROOT, "data", "task-registry.jsonl")
QUEUE = os.path.join(ROOT, "reports", "president-pending-queue.jsonl")
DESK = os.path.join(ROOT, "reviews-site", "data", "pending-rulings.json")

# 表清单：名字 → (文件, 主键字段, 主键前缀)
TABLES = {
    "台账": (LEDGER, "id", re.compile(r"^TSK-[A-Z]+-\d+$")),
    "总裁待办台": (DESK, "id", re.compile(r"^RUL-[A-Z0-9-]+$")),
}


def _ids(path, key="id"):
    out = set()
    if not os.path.isfile(path):
        return out
    if path.endswith(".jsonl"):
        for line in open(path, encoding="utf-8", errors="ignore"):
            line = line.strip()
            if not line:
                continue
            try:
                d = json.loads(line)
            except Exception:
                continue
            v = d.get(key) or d.get("id")
            if v:
                out.add(str(v))
    else:
        try:
            d = json.load(open(path, encoding="utf-8"))
        except Exception:
            return out
        def walk(x):
            if isinstance(x, dict):
                v = x.get(key) or x.get("id")
                if isinstance(v, str):
                    out.add(v)
                for y in x.values():
                    walk(y)
            elif isinstance(x, list):
                for y in x:
                    walk(y)
        walk(d)
    return out


def queue_rows(path):
    rows = []
    if not os.path.isfile(path):
        return rows
    for line in open(path, encoding="utf-8", errors="ignore"):
        line = line.strip()
        if not line:
            continue
        try:
            rows.append(json.loads(line))
        except Exception:
            continue
    return rows


def where_does_it_live(val, tables):
    """这个值到底在哪张表里 —— 回答"它在哪儿"，而不是只说"查不到"。"""
    hit = []
    for name, ids in tables.items():
        if val in ids:
            hit.append(name)
    return hit


def check(ledger=LEDGER, queue=QUEUE, desk=DESK):
    tables = {"台账": _ids(ledger), "总裁待办台": _ids(desk)}
    viol, unresolved, unlinked_declared = [], [], []
    for i, r in enumerate(queue_rows(queue), 1):
        if not isinstance(r, dict):
            continue
        rid = str(r.get("id") or "")
        ref = r.get("task_id")
        # R2：字段存在但解析不出来
        if "task_id" not in r:
            continue
        if ref in (None, ""):
            # ★ 空值分两种，必须分开记（陈方弦 §9.76b 的"查不到 ≠ 没有"再往下一层）：
            #   ① 有 doc 引用 ⇒ 这一条**本来就没建单**，它引用的是文档不是卡：**已声明**，合法；
            #   ② 既无 task_id 又无 doc ⇒ 引用**根本不存在**：升为 rc=2，不许当绿。
            #   混成一句"该字段为空"就等于把"没建单"和"没写引用"判成同一件事。
            if str(r.get("doc") or "").strip():
                unlinked_declared.append({"row": i, "id": rid, "doc": str(r.get("doc"))[:80]})
            else:
                unresolved.append({"row": i, "id": rid, "code": "E_REF_UNRESOLVED",
                                   "msg": "队列行 task_id 为空**且没有 doc 引用** ⇒ 引用根本不存在"
                                          "（不许读成『该对象没有』：那是另一件事）"})
            continue
        ref = str(ref)
        if ref not in tables["台账"]:
            live = where_does_it_live(ref, tables)
            viol.append({"row": i, "id": rid, "code": "E_REF_NO_TABLE", "ref": ref,
                         "msg": "task_id=%s 不在**台账**里；它%s" % (
                             ref,
                             ("存在于 %s（这是另一张表的键，不能拿来查台账）" % "、".join(live))
                             if live else "在任何已知表里都不存在（引用写错或对象已被删）")})
    return viol, unresolved, unlinked_declared


BARE_PREFIX = re.compile(r'["\']RUL-[A-Z0-9]')
TABLE_WORDS = ("pending-rulings", "president-pending-queue", "台面", "队列", "desk", "queue", "ruling")


def check_code(tools_dir):
    """R3：代码里用到别表主键前缀 `RUL-`，却没在同文件写明表名 ⇒ 红。"""
    out = []
    if not os.path.isdir(tools_dir):
        return out
    for f in sorted(os.listdir(tools_dir)):
        if (not f.endswith(".py") or f.startswith("_test-") or f.startswith("_mut-")
                or f.startswith("test-")):   # test-*.py 是夹具脚本，里面的 RUL-X 是假 id
            continue
        p = os.path.join(tools_dir, f)
        try:
            src = open(p, encoding="utf-8").read()
        except OSError:
            continue
        if not BARE_PREFIX.search(src):
            continue
        if any(w in src for w in TABLE_WORDS):
            continue
        out.append({"file": "tools/" + f, "code": "E_REF_BARE_PREFIX",
                    "msg": "代码里出现 `RUL-`（总裁待办台的键）却没写明表名 ⇒ 读者会去台账里找它"})
    return out


def main():
    ap = _UP()
    ap.add_argument("--json", action="store_true", help="只打单行 JSON（机器读）")
    ap.add_argument("--ledger", default=LEDGER)
    ap.add_argument("--queue", default=QUEUE)
    ap.add_argument("--desk", default=DESK)
    ap.add_argument("--tools", default=os.path.join(ROOT, "tools"))
    a = ap.parse_args()
    viol, unresolved, unlinked = check(a.ledger, a.queue, a.desk)
    code_viol = check_code(a.tools)
    now = datetime.datetime.now().astimezone().isoformat(timespec="seconds")
    rows = queue_rows(a.queue)
    n_rows = len(rows)
    n_viol = len(viol) + len(code_viol)
    n_unres = len(unresolved)
    n_unlinked = len(unlinked)
    n_ok = n_rows - len(viol) - n_unres - n_unlinked
    # ★ rc 是"只能装一个值"的结论字段（陈方弦 19:07 §三）：
    #   「我知道它错」(violations) 不许被「我不知道」(unresolved) 遮住 ⇒ 确定缺陷优先 = 1；
    #   只有"解析不出"才是 2（不知道）；两者都不许只靠 rc 表达 ⇒ 末行 JSON 必须分列。
    rc = 1 if n_viol else (2 if n_unres else 0)
    payload = {
        "measured_at": now,
        # 分母：读者必须能自己把分项加成分母（"和 == 388"不许只活在信里）
        "denominator": {"queue_rows": n_rows, "ledger_ids": len(_ids(a.ledger)),
                        "desk_ids": len(_ids(a.desk))},
        "breakdown": {"resolved_ok": n_ok, "declared_not_created": n_unlinked,
                      "violations": n_viol, "unresolved": n_unres},
        "partition_sum": n_ok + n_unlinked + n_viol + n_unres,
        "partition_ok": (n_ok + n_unlinked + n_viol + n_unres) == n_rows,
        "has_confirmed_violation": bool(n_viol),
        "has_unknown": bool(n_unres),
        "rc_means": ("有确定缺陷（containment 之外的跨表错）" if n_viol
                     else ("只知道有解析不出的行" if n_unres else "无发现")),
        "violations": viol, "unresolved": unresolved,
        "declared_not_created": [{"row": x["row"], "id": x["id"], "doc": x["doc"]} for x in unlinked],
        "code_violations": code_viol, "rc": rc,
    }
    line = json.dumps(payload, ensure_ascii=False)
    if a.json:
        print(line)                      # 机器读：单行，末行即全量
        return rc
    print("跨表引用机检（只读）｜台账 %s｜队列 %s｜measured_at=%s" % (a.ledger, a.queue, now))
    print("  分母：队列 %d 行｜台账 %d 个 id｜待办台 %d 个 id" % (n_rows, len(_ids(a.ledger)), len(_ids(a.desk))))
    print("  分项：解析正常 %d ｜**已声明未建单 %d**（空 task_id + 有 doc，合法）｜"
          "**引用不在台账 %d**（确定缺陷）｜**解析不出 %d**（不知道）"
          % (n_ok, n_unlinked, n_viol, n_unres))
    print("  分项和 = %d + %d + %d + %d = %d %s 分母 %d"
          % (n_ok, n_unlinked, n_viol, n_unres, n_ok + n_unlinked + n_viol + n_unres,
             "==" if n_ok + n_unlinked + n_viol + n_unres == n_rows else "!= (见末行 JSON)", n_rows))
    for v in viol:
        print("  ❌ [%s] 队列第 %d 行 %s：%s" % (v["code"], v["row"], v["id"], v["msg"]))
    for u in unresolved:
        print("  ⛔ [%s] 队列第 %d 行 %s：%s" % (u["code"], u["row"], u["id"], u["msg"]))
    for c in code_viol:
        print("  ❌ [%s] %s：%s" % (c["code"], c["file"], c["msg"]))
    if not n_viol and not n_unres:
        print("  ✅ 全绿：队列里每个 task_id 都在台账里真实存在（另有 %d 行以 doc 引用、本来就没建单）"
              % n_unlinked)
    print("  rc=%d ⇒ %s" % (rc, payload["rc_means"]))
    print(line)                          # ★ 末行永远是单行 JSON：grep '^{' 必须命中，读者可 jq
    return rc


if __name__ == "__main__":
    sys.exit(main())
