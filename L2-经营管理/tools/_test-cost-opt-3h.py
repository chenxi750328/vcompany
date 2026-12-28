#!/usr/bin/env python3
"""_test-cost-opt-3h.py —— 3h 优化器的判据自证（目标同源 / 巨轮点名 / 帽 / 负控）

判据：正控证明"该做的做了"，负控证明"不该做的确实没做"。
"""
import os; os.environ.setdefault("AG_CHAT_DELIVERY", "direct")
import importlib.util
import io
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
spec = importlib.util.spec_from_file_location("c3", os.path.join(ROOT, "tools", "cost-opt-3h.py"))
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)

n = bad = 0


def ck(name, cond, info=""):
    global n, bad
    n += 1
    if not cond:
        bad += 1
    print("  %s %s%s" % ("✅" if cond else "❌", name, ("  ｜ " + str(info)) if info else ""))


def main():
    print("一阶 目标与方案文档同源")
    missing, why = m.targets_check()
    ck("①-1 六个目标锚串都能在方案 V1 里找到", missing == [], "缺=%s" % missing)
    ck("①-2 负控：文档换成空文件 ⇒ 必须报漂移（不是静默通过）",
       m.targets_check("/tmp/nonexistent-plan.md")[0] != [], "空文档也要能红")
    _tmp = "/tmp/plan-drift.md"
    io.open(_tmp, "w", encoding="utf-8").write("目标：¥/周 ≤¥999\n")
    _miss2, _ = m.targets_check(_tmp)
    ck("①-3 负控：文档里目标被改小 ⇒ 必须报漂移", len(_miss2) >= 5, "缺 %d 项" % len(_miss2))

    print("二阶 目标表：现值/目标/差距同屏，且用与 judge 同口径")
    h = {"absolute": {"cny_per_week": 1145.41, "msgs_per_day": 10024.0},
         "relative": {"cny_per_open_task_day": 0.1468, "closed_per_day": 2.0, "req_per_turn": 12.01}}
    rows = m.targets_table(h, [])
    ck("②-1 六行都在", len(rows) == 6, len(rows))
    ck("②-2 未达标行有差距数值（不是破折号）", all(r[3] != "—" for r in rows if r[1] != "未测到"), rows[:2])
    ck("②-3 负控：缺指标 ⇒ 明写「未测到」，**不许填 0**",
       any(r[4] == "未测到" for r in m.targets_table({"absolute": {}, "relative": {}}, [])),
       "缺值必须显形")

    print("二阶半 不可判必须传播（不许把 None 折成 0.0 达标）")
    _r = m.targets_table({"absolute": {"cny_per_week": None, "msgs_per_day": None},
                          "relative": {}}, [])
    ck("②b-1 ¥/天 缺分母 ⇒ 未测到，**不许 0.0 达标**",
       _r[1][4] == "未测到", _r[1])
    ck("②b-2 ¥/周 同样未测到", _r[0][4] == "未测到", _r[0])

    print("三阶 巨轮点名：只点名、不拦；同席位 24h 只点一次")
    bn = [{"kind": "巨轮(chenxiaojiu/DP)", "count": 1918, "saving_cny": 31.315},
          {"kind": "巨轮(chenzhengfei/chenzhengfei)", "count": 1785, "saving_cny": 29.143},
          {"kind": "空转(chenzhengqi/x)", "count": 10, "saving_cny": 99.0}]
    c = m.rollcall_candidates(bn, set())
    ck("③-1 只取「巨轮」类，按可省 ¥ 降序", [x["seat"] for x in c] == ["chenxiaojiu", "chenzhengfei"],
       [x["seat"] for x in c])
    ck("③-2 负控：24h 内已点名的席位不再点", m.rollcall_candidates(bn, {"chenxiaojiu"})[0]["seat"] == "chenzhengfei")
    ck("③-3 负控：帽生效（同批最多 1 条只取 top1）", len(m.rollcall_candidates(bn, set(), max_n=1)) == 1)

    print("四阶 动作梯子顺序：滞留 > 抑制 > 巨轮 > none")
    d1 = m.decide({"digest": {"stale_over_45min": 3}}, {}, {}, 0.01443, giant=bn)
    ck("④-1 有滞留 ⇒ 先 flush", d1["action"] == "flush-stale-digest", d1["action"])
    d2 = m.decide({"digest": {}}, {}, {}, 0.01443, giant=bn)
    ck("④-2 无滞留无抑制 ⇒ 巨轮点名", d2["action"] == "rollcall-giant-turn", d2["action"])
    d3 = m.decide({"digest": {}}, {}, {}, 0.01443, giant=[])
    ck("④-3 负控：什么都没 ⇒ 明说「无动作」，不许假装优化", d3["action"] == "none" and d3["saving_cny"] == 0.0)

    print("\n判据：%s %d ❌ %d" % ("✅" if bad == 0 else "❌", n - bad, bad))
    return 0 if bad == 0 else 3


if __name__ == "__main__":
    sys.exit(main())
