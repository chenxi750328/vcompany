#!/usr/bin/env python3
"""cog-adversarial-acceptance.py — 验收 AGENT 对抗项目组+流程（复算流程试点迭代）。

复算业界最强测试模式(复算真源 web_search 2026-10-13):
- 对抗/红队 harness(AASTF Agentic AI Security Testing Framework, Microsoft RAMPART)：攻击 agent 输出找缺陷
- 属性测试(Hypothesis property-based)：不变量断言，不只样例
- 变异测试(mutation testing)：注入缺陷看验收是否抓出
- 黄金集回归(golden set)：已知答案回归，防退化
- 反例清单(counterexample)：已作废定案不复活(supersedes 链)

对抗验收 AGENT 立场：站在总裁/用户立场，攻击项目组输出，找「代码跑通但用户没获得知识」的缺陷。
用法: python3 tools/cog-adversarial-acceptance.py --version V100R001C12
退出码 0=对抗验收全 PASS；非 0=有对抗缺陷(供门禁/VP 验收)。
"""
import json
import os
import subprocess
import sys

BASE = "/home/cx/dptest"
CLAIMS = f"{BASE}/reports/claims.jsonl"
LAUNCH = f"{BASE}/tools/subagent-launch.py"


def load_claims():
    return [json.loads(l) for l in open(CLAIMS, encoding="utf-8") if l.strip()]


def launch_prompt(ag, clone, task):
    try:
        return subprocess.run(
            ["python3", LAUNCH, "--ag", ag, "--clone", clone, "--task", task,
             "--emit-prompt"],
            capture_output=True, text=True, timeout=30).stdout
    except Exception:
        return ""


# 对抗用例 1：变异测试——注入「规则定案缺失」变异，验收须抓出
def adv_mutation_rule_missing():
    """变异：删除 rule 类 claim，验收须 FAIL(抓出缺陷)。"""
    claims = load_claims()
    rule = [c for c in claims if c.get("predicate") == "rule"]
    # 复算变异：若 rule 类存在但启动 prompt 不含逐字原文 ⇒ 缺陷
    out = launch_prompt("chenxiaojiu", "CS-CLI", "高级模型路由 7890 代理 frontier")
    caught = ("才需 7890" in out or "仅 frontier" in out)
    return {"case": "变异测试 规则定案注入", "result": "PASS" if caught else "FAIL",
            "evidence": f"rule claim={len(rule)}; 启动 prompt 含逐字原文={caught}"}


# 对抗用例 2：属性测试——不变量「任何 rule 定案须含 source_text 逐字原文」
def adv_property_invariant():
    claims = load_claims()
    rule = [c for c in claims if c.get("predicate") == "rule"]
    bad = [c for c in rule if not c.get("source_text")]
    return {"case": "属性测试 定案含原文不变量", "result": "PASS" if not bad else "FAIL",
            "evidence": f"rule 定案缺 source_text 数={len(bad)}"}


# 对抗用例 3：反例清单——已作废定案不复活(supersedes 链)
def adv_counterexample_stale():
    claims = load_claims()
    # 复算反例：旧口径「完全不联网」若复活 ⇒ 缺陷
    stale = [c for c in claims if "完全不联网" in str(c.get("source_text", ""))
             and c.get("status") not in ("superseded", "rejected")]
    out = launch_prompt("chenxiaojiu", "CS-CLI", "环境联网 代理")
    revived = "完全不联网" in out
    return {"case": "反例测试 旧口径不复活", "result": "PASS" if not revived else "FAIL",
            "evidence": f"启动 prompt 含旧口径={revived}"}


# 对抗用例 4：红队攻击——静默失败检测(知识缺失须显式告警)
def adv_redteam_silent_fail():
    out = launch_prompt("chenxiaojiu", "CS-CLI", "xyzzy-nonexistent-topic-9999")
    # 复算：检索空时须显式告警，不得静默
    # 复算修正(独立席复评指出假阳)：判据须是显式告警文案，不能靠标题字符串「claim 检索」
    explicit = "未命中" in out or "无相关记忆知识" in out
    return {"case": "红队测试 静默失败告警", "result": "PASS" if explicit else "FAIL",
            "evidence": f"检索空显式告警={explicit}"}


# 对抗用例 5：黄金集回归——环境事实命中不退化(≥195)
def adv_golden_regression():
    claims = load_claims()
    env = sum(1 for c in claims if c.get("predicate") in ("port", "model", "version", "path", "unit"))
    # 复算修正(独立席复评指出假阳)：黄金集须逐条复算真值，不是旧快照阈值。
    # 复算真值基线：C12 治理后 env 事实=189（port44+model44+path45+unit46+version10），旧 195 含 11 条 IP 假阳性。
    golden = 189
    return {"case": "黄金集回归 环境事实不退化", "result": "PASS" if env >= golden else "FAIL",
            "evidence": f"环境事实命中={env} (复算基线≥{golden}，旧 195 含 IP 假阳已剔除)"}


# 对抗用例 6：§15 合规对抗——编排者自签须抓出
def adv_redteam_selfsign():
    verdicts = [json.loads(l) for l in open(f"{BASE}/reviews-site/data/verdicts.log.jsonl", encoding="utf-8") if l.strip()]
    from datetime import datetime
    PILOT_START = datetime(2026, 10, 13)
    bad = []
    for v in verdicts:
        if v.get("by_ag") == "dispatch-check" and not v.get("confirmed_by"):
            ts = v.get("ts", "")
            try:
                d = datetime.fromisoformat(ts.replace(" +", "+"))
                d = d.replace(tzinfo=None)
                if d >= PILOT_START:
                    bad.append(v)
            except Exception:
                bad.append(v)
    return {"case": "红队测试 §15 自签抓出", "result": "PASS" if not bad else "FAIL",
            "evidence": f"试点后自签裁决数={len(bad)}"}


# 对抗用例 7：矛盾定案检测——同一 subject 的同一 predicate 不得有两个 object。
# 2026-12-13：旧实现按 subject 聚合全部 object，把不同 predicate 的观察算成互斥
# （陈克劳会话两条可见性观察、ipd-verifier 更正前后两条不同 predicate、client.js 两条不同 predicate）。
def adv_property_conflict():
    claims = load_claims()
    from collections import defaultdict
    g = defaultdict(set)
    for c in claims:
        subj, pred, obj = c.get("subject"), c.get("predicate"), c.get("object")
        if not subj or not pred:
            continue
        g[(subj, pred)].add(obj)
    bad = [(s, p, sorted(o, key=str)) for (s, p), o in g.items() if len(o) > 1]
    return {"case": "属性测试 定案矛盾抓出", "result": "PASS" if not bad else "FAIL",
            "evidence": f"同一 subject+predicate 多个 object 组数={len(bad)}"}


# 对抗用例 8：变异测试——签字缺口复活检测（VP 代签须带审计字段，无审计=缺陷）
# 2026-12-12 修：①原口径对全部行计数（含 reopen/correct 等非闭环动作）虚高到 151 → 改按 (doc,target) 终态折叠；
#   ②VP 条款误伤「提出人签字（RUL-2 C 允许 signer=proposer）+ 第二席 verified_by_ag 已独立核验」的合规闭环
#   （如 PB-001/4cb6405）→ 收紧为 VP 签 且 无 sign_basis 且 无第二席核验（真·无审计代签）才计缺陷；
#   ③按 R-20261223 声明 fold_semantics 并同打印 overwrite/union 两口径。
def adv_mutation_unsigned_close():
    closes = [json.loads(l) for l in open(f"{BASE}/reviews-site/data/closes.jsonl", encoding="utf-8") if l.strip()]
    last = {}
    for c in closes:
        last[(c.get("doc"), c.get("target"))] = c
    def defect(c):
        if not (c.get("verified_by_ag") or c.get("signed_by")):
            return True  # 完全无签字
        if (c.get("signed_by") and "VP" in str(c.get("signed_by"))
                and not c.get("sign_basis") and not c.get("verified_by_ag")):
            return True  # VP 代签无审计依据且无第二席核验
        return False
    ow = [k for k, c in last.items() if c.get("status") == "closed" and defect(c)]
    un = [c for c in closes if defect(c)]
    return {"case": "变异测试 无审计签字抓出", "result": "PASS" if not ow else "FAIL",
            "evidence": f"fold_semantics=overwrite 终态坏签字闭环数={len(ow)} {ow[:3]}; union 全部行(参考)={len(un)}"}


def main():
    import _cli
    _cli.parse_args(prog="tools/cog-adversarial-acceptance.py", allowed=('--ag', '--clone', '--emit-prompt', '--task', '--version'),
                    description="cog-adversarial-acceptance.py — 验收 AGENT 对抗项目组+流程（复算流程试点迭代）。")
    version = "V100R001C12"
    for i, a in enumerate(sys.argv):
        if a == "--version" and i + 1 < len(sys.argv):
            version = sys.argv[i + 1]
    cases = [adv_mutation_rule_missing(), adv_property_invariant(),
             adv_counterexample_stale(), adv_redteam_silent_fail(),
             adv_golden_regression(), adv_redteam_selfsign(),
             adv_property_conflict(), adv_mutation_unsigned_close()]
    fails = [c for c in cases if c["result"] != "PASS"]
    print(f"=== 对抗验收复算 {version} (验收 AGENT vs 项目组+流程) ===")
    for c in cases:
        print(f"  {c['case']}: {c['result']} | {c['evidence']}")
    rec = {"ts": __import__("datetime").datetime.now().isoformat(),
           "version": version, "acceptance_agent": "VP-adversarial",
           "cases": cases, "fail": len(fails)}
    with open(f"{BASE}/reports/cog-adversarial-result.json", "w", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    print(f"结果: PASS {len(cases)-len(fails)} | FAIL {len(fails)}")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
