#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判据 906：`verified_by_ag` 那格的测量必须把「谁设的」与「谁核的」分开。

★ 本件不能回答什么：不判有没有人真核过、不判自核是否故意、不判政策该不该要求核验人。
"""
import json
import os
import subprocess
import sys
import tempfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = os.path.join(BASE, "tools", "verify-trace.py")
OK = FAIL = 0


def ck(name, cond, detail=""):
    global OK, FAIL
    if cond:
        OK += 1
        print("  ✅ %s" % name)
    else:
        FAIL += 1
        print("  ❌ %s  %s" % (name, str(detail)[:220]))


def run(reg, tool=None):
    env = {k: v for k, v in os.environ.items() if k != "TASK_REGISTRY"}
    env["TASK_REGISTRY"] = reg
    r = subprocess.run([sys.executable, tool or TOOL, "--json"], capture_output=True, text=True,
                       timeout=120, env=env)
    try:
        return r.returncode, json.loads(r.stdout or "{}"), r.stdout + r.stderr
    except Exception:
        return r.returncode, {}, r.stdout + r.stderr


def main():
    tmp = tempfile.mkdtemp(prefix="vt0906-")
    reg = os.path.join(tmp, "reg.jsonl")
    rows = [
        # 有值 + 无留痕 + owner 不同席 ⇒ 只算"没留痕"，不算自核
        {"id": "TSK-DEL-9001", "status": "done", "owner_seat": "chenzhengfei",
         "verified_by_ag": "chenzhengqi"},
        # 有值 + 有留痕（change_history 里有 verify 动作）
        {"id": "TSK-DEL-9002", "status": "done", "owner_seat": "chenzhengfei",
         "verified_by_ag": "chenfangse",
         "change_history": [{"action": "verified", "by": "chenfangse"}]},
        # 机制名当人名
        {"id": "TSK-DEL-9003", "status": "closed", "owner_seat": "chenxiaojiu",
         "verified_by_ag": "wake"},
        # 自核：核验席位 == owner 席位
        {"id": "TSK-DEL-9004", "status": "done", "owner_seat": "chenzhengqi",
         "verified_by_ag": "chenzhengqi"},
        # 人名写法（中文）能解析到席位
        {"id": "TSK-DEL-9005", "status": "done", "owner_seat": "chenzhengfei",
         "verified_by_ag": "陈方弦"},
        # 总裁（人类）合法，不算解析不出
        {"id": "TSK-DEL-9006", "status": "closed", "owner_seat": "chenxiaojiu",
         "verified_by_ag": "总裁"},
        # 没有任何值 ⇒ 不计入分母的"有值"
        {"id": "TSK-DEL-9007", "status": "open", "owner_seat": "chenzhengfei"},
        # note 只有"核验"两字：有说法、无落点 ⇒ 不可复算（869）
        {"id": "TSK-DEL-9008", "status": "done", "owner_seat": "chenzhengfei",
         "verified_by_ag": "chenfangse", "note": "已核验通过"},
        # note 里有核验件路径 ⇒ 可复算（这一档才算真痕迹）
        {"id": "TSK-DEL-9009", "status": "done", "owner_seat": "chenzhengfei",
         "verified_by_ag": "chenfangse",
         "note": "核验件 reports/evidence/TSK-DEL-9009/verify.md（abc12345）"},
    ]
    with open(reg, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")

    print("\n[① 分母与留痕（906 的核心：有值 ≠ 有人设过）]")
    rc, d, raw = run(reg)
    ck("①-1 rc=0", rc == 0, raw[-200:])
    ck("①-2 有值 8 张（9007 无值不计）", d.get("verified_set") == 8, d.get("verified_set"))
    ck("①-3 有留痕 1（只有 9002）", d.get("write_trace_found") == 1, d.get("write_trace_found"))
    ck("①-4 无留痕 7（其余），且 有+无 == 有值", d.get("write_trace_missing") == 7 and d.get("partition_ok"),
       (d.get("write_trace_missing"), d.get("partition_ok")))

    print("\n[② 取值体检：机制名 / 解析不出 / 自核 必须三档分开]")
    ck("②-1 机制名当人名 1（wake）", d.get("mech_name_as_person") == 1, d.get("mech_name_as_person"))
    ck("②-2 解析不出席位 0（陈方弦应能解析、总裁例外）", d.get("value_unresolvable") == 0,
       d.get("value_unresolvable"))
    ck("②-3 与 owner 同席（疑似自核）1（9004）", d.get("self_verify_by_owner") == 1,
       d.get("self_verify_by_owner"))
    ck("②-4 中文人名不作 ②-1/②-2（不许把人名当机制名）",
       9005 not in [x[0] for x in (d.get("samples", {}).get("mech_name_as_person") or [])], "")

    print("\n[②b 903：结论字段（verified_by_ag）之外必须再看过程字段（note）]")
    ck("②b-1 note 分档总和 == 有值张数", sum((d.get("note_states") or {}).values()) == d.get("verified_set"),
       d.get("note_states"))
    ck("②b-2 可复算痕迹只认「evidence 路径 / 8 位 sha」，不认「写了核验二字」",
       d.get("note_with_recomputable_trace") == 1, d.get("note_with_recomputable_trace"))
    ck("②b-3 note 空的自成一档（不许与『有说法』合并）",
       (d.get("note_states") or {}).get("note_empty", 0) >= 3, d.get("note_states"))

    print("\n[③ 反例自证：把「有无留痕」判成恒有 ⇒ ①-3/①-4 必须变红]")
    src = open(TOOL, encoding="utf-8").read()
    mut = src.replace('if any("verif" in a.lower() or "核验" in a for a in acts):',
                      'if True:  # 变异：恒真', 1)
    ck("③-1 mutation 打到判别处", mut != src, "找不到留痕判定行")
    mp = os.path.join(tmp, "mut.py")
    open(mp, "w", encoding="utf-8").write(mut)
    rc2, d2, _ = run(reg, tool=mp)
    ck("③-2 变异后 无留痕不再等于 5（证明这个数是算出来的）",
       d2.get("write_trace_missing") != 7, d2.get("write_trace_missing"))

    print("\n[④ 反例自证：把「解析不出」判成恒空 ⇒ 必须能造出解析不出的卡]")
    reg2 = os.path.join(tmp, "reg2.jsonl")
    with open(reg2, "w", encoding="utf-8") as f:
        f.write(json.dumps({"id": "TSK-DEL-9101", "status": "done", "owner_seat": "chenzhengfei",
                            "verified_by_ag": "chenxiaojiu-cto"}, ensure_ascii=False) + "\n")
    rc3, d3, _ = run(reg2)
    ck("④-1 编造席位（chenxiaojiu-cto）必须落进『解析不出』",
       d3.get("value_unresolvable") == 1, d3.get("value_unresolvable"))

    print("\n[⑤ 严进：台账不存在 ⇒ rc=2]")
    rc4, d4, raw4 = run(os.path.join(tmp, "nope.jsonl"))
    ck("⑤-1 缺台账 ⇒ rc=2 且 E_NO_REGISTRY", rc4 == 2 and "E_NO_REGISTRY" in raw4, (rc4, raw4[:100]))

    print("\n判据 906：✅%d ❌%d" % (OK, FAIL))
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
