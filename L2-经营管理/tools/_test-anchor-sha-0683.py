#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""TSK-DEC-0683 AC⑥ 三阶自证：①坏实现会红 ②好实现不误伤 ③豁免漏填 reason_why 会红。

★ 本件不能回答什么：不判 anchor_sha 是否对应该卡的改动（要 git 复算）、
  不判豁免理由是否充分、不判历史卡。
"""
import json
import os
import subprocess
import sys
import tempfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GATE = os.path.join(BASE, "tools", "anchor-sha-gate.py")
IMPACT = os.path.join(BASE, "tools", "anchor-sha-impact.py")
OK = FAIL = 0


def ck(name, cond, detail=""):
    global OK, FAIL
    if cond:
        OK += 1
        print("  ✅ %s" % name)
    else:
        FAIL += 1
        print("  ❌ %s  %s" % (name, str(detail)[:240]))


def run(tool, args, reg):
    env = {k: v for k, v in os.environ.items() if k != "TASK_REGISTRY"}
    env["TASK_REGISTRY"] = reg
    r = subprocess.run([sys.executable, tool] + args, capture_output=True, text=True, timeout=180, env=env)
    try:
        return r.returncode, json.loads(r.stdout or "{}"), r.stdout + r.stderr
    except Exception:
        return r.returncode, {}, r.stdout + r.stderr


def main():
    tmp = tempfile.mkdtemp(prefix="as0683-")
    reg = os.path.join(tmp, "reg.jsonl")
    cards = [
        # 声称改代码（卡面有 tools/*.py）且两样都没有 ⇒ 必须拒（R1）
        {"id": "TSK-DEL-9001", "status": "open", "owner_seat": "chenzhengfei",
         "title": "修 tools/waiting-on.py 的分桶", "note": ""},
        # 有 anchor_sha ⇒ 放行
        {"id": "TSK-DEL-9002", "status": "open", "owner_seat": "chenzhengfei",
         "title": "修 tools/waiting-on.py", "anchor_sha": "abc12345"},
        # 合规豁免（派单侧写、有理由）⇒ 放行
        {"id": "TSK-DEL-9003", "status": "open", "owner_seat": "chenzhengfei",
         "title": "研究：docs 口径", "no_code_change": True,
         "reason_why": "纯研究与文档对齐，不改代码", "reason_by": "chenxiaojiu"},
        # 有豁免但没理由 ⇒ 拒（R2）
        {"id": "TSK-DEL-9004", "status": "open", "owner_seat": "chenzhengfei",
         "title": "研究：docs 口径", "no_code_change": True, "reason_by": "chenxiaojiu"},
        # 有理由但写入者就是执行席 ⇒ 拒（R3）
        {"id": "TSK-DEL-9005", "status": "open", "owner_seat": "chenzhengfei",
         "title": "研究：docs 口径", "no_code_change": True,
         "reason_why": "我觉得不用改代码", "reason_by": "chenzhengfei"},
        # 卡面看不出代码改动 ⇒ 规则不管它（不是豁免，是适用范围之外）
        {"id": "TSK-DEL-9006", "status": "open", "owner_seat": "chenzhengfei",
         "title": "整理口径清单", "note": "只讨论，无代码"},
    ]
    with open(reg, "w", encoding="utf-8") as f:
        for c in cards:
            f.write(json.dumps(c, ensure_ascii=False) + "\n")

    def one(cid):
        rc, d, raw = run(GATE, ["--id", cid, "--json"], reg)
        return rc, d.get("code")

    print("\n[一阶：坏实现会红 —— 声称改代码而两样都没有 ⇒ 拒]")
    rc, code = one("TSK-DEL-9001")
    ck("①-1 rc=3", rc == 3, rc)
    ck("①-2 code=E_NO_ANCHOR_AND_NO_EXEMPT", code == "E_NO_ANCHOR_AND_NO_EXEMPT", code)

    print("\n[二阶：好实现不误伤 —— 有锚/合规豁免/适用范围之外，三条都必须放行]")
    ck("②-1 有 anchor_sha ⇒ 放行", one("TSK-DEL-9002")[0] == 0, one("TSK-DEL-9002"))
    ck("②-2 合规豁免（派单侧写+有理由）⇒ 放行", one("TSK-DEL-9003")[0] == 0, one("TSK-DEL-9003"))
    ck("②-3 卡面看不出代码改动 ⇒ 放行（不是豁免，是适用范围之外）",
       one("TSK-DEL-9006")[0] == 0, one("TSK-DEL-9006"))

    print("\n[三阶：豁免漏填 reason_why 会红 —— 两种漏法必须报不同的码]")
    rc4, code4 = one("TSK-DEL-9004")
    ck("③-1 有 no_code_change 无 reason_why ⇒ rc=3 E_EXEMPT_NO_REASON",
       rc4 == 3 and code4 == "E_EXEMPT_NO_REASON", (rc4, code4))
    rc5, code5 = one("TSK-DEL-9005")
    ck("③-2 reason_why 由执行席自己写 ⇒ rc=3 E_EXEMPT_BY_EXECUTOR",
       rc5 == 3 and code5 == "E_EXEMPT_BY_EXECUTOR", (rc5, code5))
    ck("③-3 两种漏法必须不同码（否则改法分不清：补理由 vs 换人写）", code4 != code5, (code4, code5))

    print("\n[④ mutation：把 R2 判定去掉 ⇒ ③-1 必须变绿（证明它不是恒红）]")
    src = open(GATE, encoding="utf-8").read()
    mut = src.replace('    if ncc and not why:\n        return 3, R2,', '    if False:  # 变异\n        return 3, R2,', 1)
    ck("④-1 mutation 打到 R2 判别处", mut != src, "找不到 R2 分支")
    mp = os.path.join(tmp, "mut-gate.py")
    open(mp, "w", encoding="utf-8").write(mut)
    rc6, d6, _ = run(mp, ["--id", "TSK-DEL-9004", "--json"], reg)
    ck("④-2 变异后 9004 不再拒（证明 ③-1 是算出来的，不是常量）", rc6 == 0, (rc6, d6.get("code")))

    print("\n[⑤ 两把尺子必须同数（902：两个总数是最坏形态）]")
    rc7, di, _ = run(IMPACT, ["--json"], reg)
    rc8, dg, _ = run(GATE, ["--all", "--json"], reg)
    # ★ 比较的必须是**同一个概念**：影响面的 claim_red 只数 R1（声称改代码却两样都没有），
    #   而门禁 --all 的 would_reject 含 R2/R3（豁免漏理由、豁免由执行席写）。
    #   直接比两个总数 = 890 那一类错（同一个名字之下是两个问题）。
    r1 = (dg.get("by_code") or {}).get("E_NO_ANCHOR_AND_NO_EXEMPT")
    ck("⑤-1 影响面 claim_red == 门禁里 R1 那一格的数（同概念才可比）",
       di.get("claim_red") == r1, (di.get("claim_red"), r1, dg.get("by_code")))
    ck("⑤-2 门禁总数 == R1+R2+R3 之和（分档能加）",
       dg.get("would_reject") == sum((dg.get("by_code") or {}).values()),
       (dg.get("would_reject"), dg.get("by_code")))

    print("\n[⑥ 分账：分项之和必须机械等于各自总数]")
    ck("⑥-1 strict/claim/rest/inflight 四个 partition 全 OK", di.get("partition_ok") is True,
       {k: di.get(k) for k in ("strict_partition_ok", "claim_partition_ok",
                               "rest_partition_ok", "inflight_partition_ok")})
    ck("⑥-2 claim 总数 + rest == inflight（两个口径铺满全集）",
       sum((di.get("claim_total_by_category") or {}).values()) + (di.get("rest_total") or 0)
       == di.get("inflight_total"),
       (di.get("claim_total_by_category"), di.get("rest_total"), di.get("inflight_total")))
    ck("⑥-3 claim_red_by_category 之和 == claim_red",
       sum((di.get("claim_red_by_category") or {}).values()) == di.get("claim_red"),
       di.get("claim_red_by_category"))

    print("\n判据 0683：✅%d ❌%d" % (OK, FAIL))
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
