#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判据：台账里的"谁"必须折得**有真源、双向、且不静默**。

三条立法约束（陈方瑟 05:06 两条 + 我一条）：
 ① 双向可查 ② canonical 只来自 L0 ③ **未登记必须落 unmapped 并计数**（不许静默归并）
一阶 归一规则各自可判（括号职务 / `ag/clone` / 连字符 / 后缀说明）且**说出折了哪一步**
二阶 三个桶互斥且拆格恒等（可归 + 非人名 + 未登记 == 总数，用第二遍独立数）
三阶 真仓实测：`by` 79 种全部归位或显式非人名；`verified_by_ag` 的 `总裁` **不许**被静默折成某个席位
变异 把 unmapped 分支改成"并进最近的可归桶" ⇒ 二阶/三阶必红
"""
import importlib.util as ilu
import io
import json
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = os.path.join(ROOT, "tools", "actor-alias.py")
OK, NG = [], []


def ck(n, c, d=""):
    (OK if c else NG).append(n)
    print(("  ✅ " if c else "  ❌ ") + n + (("  ← " + repr(d)) if d != "" else ""))


def load():
    sp = ilu.spec_from_file_location("aa_mod", TOOL)
    m = ilu.module_from_spec(sp)
    sp.loader.exec_module(m)
    canon, alias = m.l0()
    m._KNOWN.clear(); m._KNOWN.update({x.lower() for x in canon} | {x.lower() for x in alias})
    m._LOWER2NAME.clear()
    m._LOWER2NAME.update({x.lower(): x for x in canon})
    m._LOWER2NAME.update({x.lower(): v for x, v in alias.items()})
    try:
        m._CLONES.clear()
        m._CLONES.update({str(c.get("clone_id") or "").lower()
                          for c in (json.load(io.open(os.path.join(ROOT, "config/agnet/clones.json"),
                                                      encoding="utf-8")).get("clones") or [])})
    except Exception:
        pass
    return m, canon, alias


def main():
    m, canon, alias = load()

    print("一阶 归一规则各自可判，且说出折了哪一步")
    cases = [
        ("chenzhengluo (pl)", "chenzhengluo", "alias"),          # 括号里是职务
        ("陈小九（VP）", None, "alias"),                          # 全角括号 + 中文名
        ("chenxiaojiu/DP(CTO)", "DP", "alias"),                  # 复合写法 ⇒ 分身
        ("chenxiaojiu-QWFN2", "QWFN2", "alias"),                 # 连字符复合
        ("chenxiaojiu/QWFN2（AP·兼VP）", "QWFN2", "alias"),       # 括号不在末尾 + 复合
        ("陈小九-DP", "DP", "alias"),                             # 两段都是名字 ⇒ 取分身
        ("task-update", "task-update", "non_actor"),             # 自动化写入者
        ("某个谁都没见过的写法", "", "unmapped"),                  # 未登记 ⇒ 必须显式
    ]
    for raw, want_c, want_kind in cases:
        kind, c, steps = m.classify(raw, canon, alias)
        ok = (kind == want_kind) and (want_c is None or c == want_c)
        ck("%-30s ⇒ %-9s %s" % (raw, want_kind, want_c or ""), ok, (kind, c, steps))
        if kind != "unmapped" and raw not in canon:
            ck("  ↑ 必须说出折解步骤（静默替换比报错更难发现）", bool(steps), steps)

    print("\n二阶 三桶互斥 + 拆格恒等（第二遍独立数）")
    out = json.loads(subprocess.run([sys.executable, TOOL, "--field", "by", "--json"],
                                    capture_output=True, text=True, cwd=ROOT).stdout)
    cnt = out["counts"]
    total = out["spellings"]["occurrences"]
    ck("可归 + 非人名 + 未登记 == 总数（拆格恒等）",
       cnt["mapped_occ"] + cnt["non_actor_occ"] + cnt["unmapped_occ"] == total,
       (cnt, total))
    ck("identity_ok 字段为 True（工具自报的同一个恒等式）", out["identity_ok"] is True, out["identity_ok"])
    ck("三个桶的写法集合两两不相交",
       not (set(out["alias_to_canonical"]) & set(out["unmapped"]))
       and not (set(out["unmapped"]) & set(out["non_actor"])),
       "交集非空")
    ck("canonical 全在 L0 里（折表时不许新建真源）",
       all(c in canon for c in out["canonical_to_aliases"]), [c for c in out["canonical_to_aliases"] if c not in canon][:3])
    _multi = {k: v for k, v in out["canonical_to_aliases"].items() if len(v) > 1}
    ck("同一人多写法的反向表非空（『某人有几个写法』这个方向必须可查）", bool(_multi), list(_multi)[:3])
    ck("反向表里每个 alias 在前向表里指回同一个人（双向一致）",
       all(out["alias_to_canonical"].get(a) == c for c, al in out["canonical_to_aliases"].items() for a in al),
       "双向不一致")

    print("\n三阶 真仓：`by` 必须 0 未登记；`verified_by_ag` 的『总裁』**不许**被静默折成席位")
    rc_b = subprocess.run([sys.executable, TOOL, "--field", "by"], capture_output=True, text=True, cwd=ROOT)
    ck("by ⇒ rc=0（79 种全部归位或显式非人名）", rc_b.returncode == 0, rc_b.returncode)
    vb = json.loads(subprocess.run([sys.executable, TOOL, "--field", "verified_by_ag", "--json"],
                                   capture_output=True, text=True, cwd=ROOT).stdout)
    ck("verified_by_ag 的『总裁』落在 unmapped（8 次）而不是被折进某个席位",
       "总裁" in vb["unmapped"] and vb["unmapped"]["总裁"]["n"] == 8, vb["unmapped"])
    ck("rc=3（有未登记就要红，不许静默全绿）",
       subprocess.run([sys.executable, TOOL, "--field", "verified_by_ag"],
                      capture_output=True, text=True, cwd=ROOT).returncode == 3)
    ck("`wake` 属非人名桶（触发器不是签发人）", "wake" in vb["non_actor"], list(vb["non_actor"]))

    print("\n变异 把 unmapped 并进可归桶 ⇒ 二阶三阶必红")
    src = io.open(TOOL, encoding="utf-8").read()
    mut = src.replace('''        else:
            unmapped[raw] = {"n": k, "steps": steps}
            n_un += k''','''        else:
            fwd[raw] = "chenxiaojiu"   # MUTANT：把不认识的东西静默并进一个人
            rev["chenxiaojiu"].append(raw)
            n_ok += k''', 1)
    ck("变异落在被断言的那条路上", mut != src, "替换未生效 ⇒ 本题无效")
    mp = os.path.join(ROOT, "tools", "_mut-actor-alias-tmp.py")
    try:
        io.open(mp, "w", encoding="utf-8").write(mut)
        r = subprocess.run([sys.executable, mp, "--field", "verified_by_ag", "--json"],
                           capture_output=True, text=True, cwd=ROOT)
        d = json.loads(r.stdout) if r.stdout.strip() else {}
        ck("变异体 rc=0（『总裁』被静默折成 chenxiaojiu ⇒ 三阶 rc=3 的断言必红）", r.returncode == 0, r.returncode)
        ck("变异体 unmapped 为空（⇒ 二阶『未登记必须计数』的断言必红）", d.get("unmapped") == {}, d.get("unmapped"))
        ck("变异体把『总裁』挂到了 chenxiaojiu（这就是\"干净\"的来源）",
           d.get("alias_to_canonical", {}).get("总裁") == "chenxiaojiu",
           d.get("alias_to_canonical", {}).get("总裁"))
    finally:
        if os.path.exists(mp):
            os.unlink(mp)

    print("\n判定：PASS=%d FAIL=%d" % (len(OK), len(NG)))
    return 0 if not NG else 1


if __name__ == "__main__":
    sys.exit(main())
