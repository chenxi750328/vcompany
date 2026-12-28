#!/usr/bin/env python3
"""判据件：核验人解析不得靠"能匹配就等于存在"（陈方瑟 2026-11-29T01:16 实测）。

三条硬要求：
  ① **英文 ag_id 不许裸扫** —— roster 里真有 `main`，于是「the main reason is X」会被判成核验人 main；
  ② **名字集必须由编制表生成** —— 原硬编码 8 个 vs 编制 23 个 ⇒ 18 席永远解析不出；
  ③ **退役名字必须排除** —— 否则会写出一个不在编制的核验人（比解析不出更坏，因为它会落台账）。

三阶：
  一阶 正例：中文全名 / 结构化声明（核验人: / @ / by=）必须解析出来
  二阶 反例：句子里的普通英文词（main/data）必须**解析不出**；退役名必须解析不出
  三阶 变异：把"英文 ag_id 裸扫"加回去 ⇒ 二阶第一条必须翻红
"""
import importlib.util
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OKS, FAILS = [], []


def load(path):
    spec = importlib.util.spec_from_file_location("tg_%d" % abs(hash(path)), path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def check(name, cond, detail=""):
    (OKS if cond else FAILS).append(name)
    print(("  ✅ " if cond else "  ❌ ") + name + (("  ← %r" % (detail,)) if detail != "" else ""))


def main():
    tg = load(os.path.join(ROOT, "tools", "task-gate.py"))
    names = tg._roster_names()
    print("一阶 正例（必须解析出）")
    check("名字集由编制表生成（≥14 个，不是硬编码 8 个）", len(names) >= 14, len(names))
    for t, exp in [("请陈方弦复核", "陈方弦"), ("陈正霞已核", "陈正霞"), ("陈小二复核过", "陈小二"),
                   ("核验人: 陈方思", "陈方思"), ("核验人: chenzhengqi", "chenzhengqi"),
                   ("@chenfangse 已复跑", "chenfangse"), ("by=chenxiaoliu", "chenxiaoliu")]:
        m = tg._match_reviewer(t)
        got = m.group(1) if m else None
        check("『%s』⇒ %s" % (t, exp), got == exp, got)

    print("\n二阶 反例（必须解析不出 —— 这一组才是本次缺陷）")
    for t in ("等 main 复跑完再看", "已核，见 main 分支的提交", "the main reason is X",
              "see the data folder", "请 DP 复核", "陈方筑已核"):
        m = tg._match_reviewer(t)
        check("『%s』⇒ None" % t, m is None, (m.group(1) if m else None))

    print("\n二阶b 陈方瑟 2026-11-29T02:10 两条：多命中按位置 / 合签可表示 / 裸扫无语境不认")
    a = [h["name"] for h in tg._match_reviewers("陈小七提到陈方弦")]
    b = [h["name"] for h in tg._match_reviewers("陈方弦提到陈小七")]
    check("『陈小七提到陈方弦』与『陈方弦提到陈小七』**不再给出同一个答案**（按句内位置排序）",
          a != b and a[0] == "陈小七" and b[0] == "陈方弦", (a, b))
    check("两句都返回**两个候选**（合签在数据层可表示）", len(a) == 2 and len(b) == 2, (a, b))
    check("单值 compat 对多命中返回 None（不猜）",
          tg._match_reviewer("陈小七提到陈方弦") is None, tg._match_reviewer("陈小七提到陈方弦"))
    check("『陈正孤说 main 分支有问题』⇒ 无名（提到 ≠ 核验，中文裸扫同样受就近窗口约束）",
          tg._match_reviewer("陈正孤说 main 分支有问题") is None, None)
    check("『请陈方弦复核』⇒ 陈方弦 且来源标 bare_scan 且 near_cue=True",
          (lambda h: h and h["name"] == "陈方弦" and h["source"] == "bare_scan" and h["near_cue"])(
              (tg._match_reviewers("请陈方弦复核") or [None])[0]), None)
    check("『核验人: 陈方思』⇒ 来源标 structured",
          (lambda h: h and h["source"] == "structured")((tg._match_reviewers("核验人: 陈方思") or [None])[0]),
          (tg._match_reviewers("核验人: 陈方思") or [None])[0])

    print("\n二阶c actor_source 必须进 payload（env|absent），不能只印在人读那一行")
    import tempfile, json as _j
    _td = tempfile.mkdtemp(dir="/tmp")
    _led = os.path.join(_td, "reg.jsonl")
    open(_led, "w").write(_j.dumps({"id": "TSK-DEL-9997", "status": "done", "owner_seat": "chenfangxian",
                                    "dispatcher_ag": "DP", "created_ts": "2026-11-01T00:00:00+08:00"}) + "\n")
    try:
        r = tg.check("TSK-DEL-9997", "verified", rows=tg.load_rows(_led))
        check("payload 有 actor_source 字段且取值在 {env, absent}",
              r.get("actor_source") in ("env", "absent"), r.get("actor_source"))
    except Exception as e:                                     # 缺会话目录等环境因素 ⇒ 记为缺
        check("payload 有 actor_source 字段且取值在 {env, absent}", False, "ERR %s" % e)

    print("\n三阶 变异：把英文 ag_id 裸扫加回去 ⇒ 二阶第一条翻红")
    src = open(os.path.join(ROOT, "tools", "task-gate.py"), encoding="utf-8").read()
    mutant = os.path.join(ROOT, "tools", "_mut-reviewer-%d.py" % os.getpid())
    # ★ 2026-11-29 多命中改造后，变异点改为「把英文 ag_id 裸扫加回 _match_reviewers」
    with open(mutant, "w", encoding="utf-8") as f:
        # ★ 变异注入点必须在**去重循环之前**（先注入、后被 uniq 收集）；
        #   第一版我注在 sort 之前 ⇒ hits 有值但 uniq 早已建好 ⇒ 变异体"看不出来"，断言假绿。
        f.write(src.replace('    seen, uniq = set(), []',
                            '    for _tok in re.findall(r"[a-z][a-z0-9_-]{3,}", t):\n'
                            '        if _tok in ids:\n'
                            '            hits.append({"name": _tok, "start": 0, "source": "bare_scan",'
                            ' "near_cue": True, "cue": "mutant"})\n'
                            '    seen, uniq = set(), []', 1))
    try:
        tm = load(mutant)
        hits = [t for t in ("等 main 复跑完再看", "the main reason is X") if tm._match_reviewer(t) is not None]
        check("变异体把句子里的 main 判成核验人（证明二阶断言有效）", len(hits) >= 1, hits)
    finally:
        os.remove(mutant)

    print("\n判定：✅%d ❌%d" % (len(OKS), len(FAILS)))
    return 0 if not FAILS else 1


if __name__ == "__main__":
    sys.exit(main())
