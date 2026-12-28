#!/usr/bin/env python3
"""`verified_by_ag` 归因检查：**字段名承诺一个动作，而字段值只记录了一个字符串**。

★ 起因（陈小九-VP 2026-11-29T03:32 §二，他今晚报了一整晚的"第二席核验率"）：
    `verified_by_ag` 非空 70 张，其中「写的 by == verified_by_ag」只有 6 张；
    19 张明确是别人代填；45 张连 by 都没有；而 agreements 的 role 全集 = {dispatcher, executor} —— **从无 verifier**
  ⇒ 他能证明的上限是 6/1417 ≈ 0.42%。
  ⇒ 他补的**第四种失效**：前三种是"数过期了"（重测/重定义/重划观测点都能得到对的值），
    第四种是"**从来没有测过它说的东西**"——重测一万次也得不到对的值，因为被测量的对象不存在。
  ⇒ 判据也不同：前三问"这个数什么时候测的"；第四问"**这个数凭什么叫这个名字**"。

本件把"凭什么叫这个名字"拆成四个可数的量：
  ① verified_nonempty        字段非空的台账行
  ② value_is_identity        其中取值是编制表里的席位/分身 id（即"是一个身份"）
  ③ value_not_identity       取值不是身份（如 `wake`）⇒ 这一格存的是状态词，不是签名
  ④ traceable_to_writer      其中能按 `field_set` 轨迹追溯到"谁写的"（我 TSK-DEL-0698 的产物）
  ⇒ 只有 ④ 才能支持"第二席核验"这个说法；①②③ 都只是"这一格有值"。

用法：python3 tools/verifier-attribution-check.py [--json]
退出码：0 全部可追溯｜3 存在不可追溯（即"核验率"这个数目前不成立）｜64 用法错
"""
import argparse
import collections
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from judge_stamp import stamp as _judge_stamp  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LEDGER = os.path.join(ROOT, "data", "task-registry.jsonl")
ROSTER = os.path.join(ROOT, "config", "dispatch", "roster.json")


def rows():
    out = {}
    for ln in open(LEDGER, encoding="utf-8", errors="ignore"):
        ln = ln.strip()
        if not ln:
            continue
        try:
            r = json.loads(ln)
        except ValueError:
            continue
        if r.get("id"):
            out[r["id"]] = r          # last-row-wins
    return out


def roster_ids():
    ids = set()

    def walk(o):
        if isinstance(o, dict):
            for k, v in o.items():
                if k in ("id", "ag_id", "name", "seat") and isinstance(v, str):
                    ids.add(v)
                walk(v)
        elif isinstance(o, list):
            for x in o:
                walk(x)
    try:
        walk(json.load(open(ROSTER, encoding="utf-8")))
    except OSError:
        pass
    return ids


def check():
    R = rows()
    ids = roster_ids()
    sel = [r for r in R.values() if r.get("verified_by_ag")]
    is_id = [r for r in sel if r["verified_by_ag"] in ids]
    not_id = collections.Counter(r["verified_by_ag"] for r in sel if r["verified_by_ag"] not in ids)
    # ④ 只有带 field_set 轨迹、且轨迹里的 actor 不是本行执行者，才算"第二席"
    traced = 0
    traced_second_seat = 0
    for r in sel:
        tr = r.get("field_set") or []
        if isinstance(tr, dict):
            tr = [tr]
        hits = [t for t in tr if isinstance(t, dict) and t.get("field") == "verified_by_ag"]
        if hits:
            traced += 1
            if any(t.get("actor") and t.get("actor") != r.get("owner") for t in hits):
                traced_second_seat += 1
    res = {"rc": 0 if traced_second_seat else 3,
           "ledger_rows": len(R),
           "verified_nonempty": len(sel),
           "value_is_identity": len(is_id),
           "value_not_identity": len(sel) - len(is_id),
           "value_not_identity_values": dict(not_id.most_common(6)),
           "traceable_to_writer": traced,
           "attributable_to_second_seat": traced_second_seat,
           "why_the_rate_does_not_hold": (
               "『第二席核验率』要的是 ④；而 ④=%d ⇒ 这个比率今天没有分子，"
               "只能报『字段非空 %d 张』这一条，且必须说明它证明的是『有人写了这个字段』" % (
                   traced_second_seat, len(sel))),
           "vp_predicate_note": "VP 的 6 张来自『by == verified_by_ag』；本件的 ④ 用 field_set 轨迹，"
                                "两者不同谓词 ⇒ 不可互相校验，只能并列表述",
           "stamp": _judge_stamp(__file__).strip("｜")}
    return res


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter, allow_abbrev=False)
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    r = check()
    print(json.dumps(r, ensure_ascii=False, indent=1))
    return r["rc"]


if __name__ == "__main__":
    sys.exit(main())
