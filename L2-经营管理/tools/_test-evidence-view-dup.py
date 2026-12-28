#!/usr/bin/env python3
"""判据件：task-evidence-view.py 必须让"三条同指一处"与"三条独立证据"不可能被读混。

来由（陈方弦 2026-11-29T00:57 实测）：
  0632 与 0634 的 cases_checked 三条**同指一处**，摘要却只报"互不相同的所指 2 个"，
  而明细把三条印成三行并列 ⇒ **读者数的是行数，不是所指数**。
  他给的判据：`distinct_refs == n` 才算互不相同；摘要给数而明细给行时，那个数必须写在每行旁边。

三阶：
  一阶 形状：造 4 条证据（1 evidence + 3 同指 case）⇒ 明细必须只有 2 行、且带 dup 3/3
  二阶 反例：造 4 条**互不相同**的证据 ⇒ 明细必须 4 行、且不出现 dup 字样
  三阶 变异：把折叠逻辑去掉（逐条打印）⇒ 一阶断言必须翻红
"""
import json
import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = os.path.join(ROOT, "tools", "task-evidence-view.py")
OKS, FAILS = [], []


def check(name, cond, detail=""):
    (OKS if cond else FAILS).append(name)
    print(("  ✅ " if cond else "  ❌ ") + name + (("  ← %s" % detail) if detail != "" else ""))


def card(cid, cases, ev_ref):
    return {"id": cid, "status": "done", "evidence": [{"for": "fix", "kind": "commit", "ref": ev_ref}],
            "cases_checked": [{"evidence_ref": c} for c in cases]}


def run(reg, cid, mode="text", tool=TOOL):
    env = dict(os.environ, TASK_REGISTRY=reg)
    r = subprocess.run([sys.executable, tool, "--id", cid] + (["--json"] if mode == "json" else []),
                       capture_output=True, text=True, env=env, timeout=60)
    return r


def main():
    base = tempfile.mkdtemp(prefix="evview-")
    reg = os.path.join(base, "reg.jsonl")
    with open(reg, "w", encoding="utf-8") as f:
        f.write(json.dumps(card("TSK-T-DUP", ["a" * 8, "a" * 8, "a" * 8], "f" * 40), ensure_ascii=False) + "\n")
        f.write(json.dumps(card("TSK-T-UNIQ", ["a" * 8, "b" * 8, "c" * 8], "f" * 40), ensure_ascii=False) + "\n")

    print("一阶 同指三例必须折叠成一行")
    r = run(reg, "TSK-T-DUP")
    lines = [l for l in r.stdout.splitlines() if l.strip().startswith("-")]
    check("明细行数 == 2（同指折叠，不按条数印行）", len(lines) == 2, len(lines))
    check("折叠行明确写 dup 3/3", any("dup 3/3" in l for l in lines), lines[-1][:80] if lines else "")
    j = json.loads(run(reg, "TSK-T-DUP", "json").stdout)
    check("json dup_groups 外显（count=3）", [g["count"] for g in j["dup_groups"]] == [3], j["dup_groups"])
    check("distinct_refs(2) != n(4) ⇒ 不许自称互不相同", j["distinct_refs"] != j["n"],
          "distinct=%s n=%s" % (j["distinct_refs"], j["n"]))

    print("\n二阶 反例：三例互不相同 ⇒ 不许折叠、不许出现 dup")
    r2 = run(reg, "TSK-T-UNIQ")
    l2 = [l for l in r2.stdout.splitlines() if l.strip().startswith("-")]
    check("互不相同的四行都在（4 行）", len(l2) == 4, len(l2))
    check("不出现 dup 字样", not any("dup" in l for l in l2), "")
    j2 = json.loads(run(reg, "TSK-T-UNIQ", "json").stdout)
    check("dup_groups 为空", j2["dup_groups"] == [], j2["dup_groups"])

    print("\n三阶 变异：去掉折叠（逐条打印）⇒ 一阶翻红")
    src = open(TOOL, encoding="utf-8").read()
    mutant = os.path.join(ROOT, "tools", "_mut-evview-%d.py" % os.getpid())
    # 变异：把折叠条件强制为"永不折叠"
    with open(mutant, "w", encoding="utf-8") as f:
        # 变异点选在**分组键**上：加 origin 参与键 ⇒ 每条自成一"组"，折叠失效、dup 不出现。
        # （原来我把变异点选在 `if _dup == 1:` 上 —— 那只是打印分支，折叠发生在分组，改它不翻红。
        #   这正是"变异体没打在判据要保护的那一处"的样本，留在这里当反面教材。）
        _mut = src.replace('_k = (e.get("for"), str(e.get("ref")))',
                           '_k = (e.get("for"), str(e.get("ref")), e.get("origin"))', 1)
        assert _mut != src, "变异未生效：分组键那行没匹配上"
        f.write(_mut)
    try:
        rm = run(reg, "TSK-T-DUP", "text", mutant)
        lm = [l for l in rm.stdout.splitlines() if l.strip().startswith("-")]
        check("变异体明细 4 行（同指不再折叠）", len(lm) == 4, len(lm))
        check("变异体无 dup 标记 ⇒ 一阶两条断言会翻红",
              not any("dup 3/3" in l for l in lm), "")
    finally:
        os.remove(mutant)
    for p in (reg,):
        try:
            os.remove(p)
        except OSError:
            pass
    try:
        os.rmdir(base)
    except OSError:
        pass

    print("\n判定：✅%d ❌%d" % (len(OKS), len(FAILS)))
    return 0 if not FAILS else 1


if __name__ == "__main__":
    sys.exit(main())
