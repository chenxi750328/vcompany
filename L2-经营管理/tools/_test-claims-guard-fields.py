#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""_test-claims-guard-fields.py —— claims-guard 字段校验的三阶自证

被测：`tools/claims-guard.py`（A author 必填 / B author 在映射内 / C 同一 clone 不许两种写法）
真源：`config/agnet/clones.json` + `config/dispatch/roster.json` + `roster-overrides.json`（经 claims-who.py）

三阶（缺任一条都等于没判）：
  一阶 坏实现会红：新增一行**无 author** ⇒ rc=3 + E_CLAIM_NO_AUTHOR
  二阶 不被等价改动骗：新增一行 author='陈小九'，而该 clone 历史只有 'chenxiaojiu'
        ⇒ rc=3 + E_CLAIM_AUTHOR_INCONSISTENT（C 判据）
  三阶 打断后必须回绿：把新增的那几行删掉 ⇒ rc=0
        （这一步证明"红只来自新行"，历史 435 行无 author **不背锅**）

另加两条边界：
  · 真实台账（无新行）⇒ rc=0，且历史统计里如实报出「无 author 435 / 双写法 N」
  · 基线之前的行**不许**被判红（把它们判红 = 判据永远红 = 等于没有）

退出码：0 全过 ｜ 3 有红 ｜ 2 无法判定（真源缺失）
"""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GUARD = os.path.join(BASE, "tools/claims-guard.py")
REAL = os.path.join(BASE, "reports/claims.jsonl")


def run(claims, tmp, extra=()):
    env = dict(os.environ)
    env.update({"CLAIMS_FILE": claims,
                "CLAIMS_SNAP": os.path.join(tmp, "snap.jsonl"),
                "CLAIMS_BASELINE": os.path.join(tmp, "baseline.json")})
    r = subprocess.run([sys.executable, GUARD, *extra], env=env,
                       capture_output=True, text=True, timeout=300)
    return r.returncode, r.stdout + r.stderr


def append_row(path, row):
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")


def main():
    if not os.path.isfile(REAL):
        print(f"UNJUDGEABLE: 真实台账不存在 {REAL}", file=sys.stderr)
        return 2
    ok = True

    def cell(name, cond, extra=""):
        nonlocal ok
        ok = ok and bool(cond)
        print(f"  {'✅' if cond else '❌'} {name}{('｜' + extra) if extra else ''}")

    # ── 夹具 A：合成台账，历史只有一个写法 chenxiaojiu（这样 C 判据才有可判对象）──
    tA = tempfile.mkdtemp(prefix="cg-a-")
    cl = os.path.join(tA, "claims.jsonl")
    with open(cl, "w", encoding="utf-8") as f:
        for i in range(3):
            f.write(json.dumps({"id": f"H{i}", "subject": f"s{i}", "predicate": "fact",
                                "object": "o", "author": "chenxiaojiu"}, ensure_ascii=False) + "\n")
    rc, out = run(cl, tA)                      # 现场记基线
    base_ok = rc == 0
    cell("阶0：首次运行自动记基线且判绿（历史行只统计）", base_ok, f"rc={rc}")

    # ── 一阶：新增一行无 author ⇒ 必须红 ──
    append_row(cl, {"id": "N1", "subject": "s-new", "predicate": "fact", "object": "o"})
    rc, out = run(cl, tA)
    c1 = rc == 3 and "E_CLAIM_NO_AUTHOR" in out
    cell("阶1（一阶·坏实现会红）：新增一行无 author ⇒ rc=3 E_CLAIM_NO_AUTHOR", c1,
         f"rc={rc}｜{out.strip().splitlines()[-2] if len(out.strip().splitlines()) > 1 else out.strip()[:80]}")

    # ── 二阶：新增一行 author='陈小九'（历史只有 chenxiaojiu）⇒ C 判据必须红 ──
    append_row(cl, {"id": "N2", "subject": "s-new2", "predicate": "fact", "object": "o",
                    "author": "陈小九"})
    rc, out = run(cl, tA)
    c2 = rc == 3 and "E_CLAIM_AUTHOR_INCONSISTENT" in out
    cell("阶2（二阶·两种写法混用）：新行 author='陈小九' vs 历史 'chenxiaojiu' ⇒ rc=3 INCONSISTENT",
         c2, f"rc={rc}")

    # ── 二阶 b：author 不在映射内 ⇒ B 判据红 ──
    append_row(cl, {"id": "N3", "subject": "s-new3", "predicate": "fact", "object": "o",
                    "author": "查无此人XYZ"})
    rc, out = run(cl, tA)
    c2b = rc == 3 and "E_CLAIM_AUTHOR_UNKNOWN" in out
    cell("阶2b：新行 author 不在身份映射内 ⇒ rc=3 AUTHOR_UNKNOWN", c2b, f"rc={rc}")

    # ── 三阶：把新增行全删掉 ⇒ 必须回绿（红只来自新行）──
    with open(cl, encoding="utf-8") as f:
        kept = [ln for ln in f if ln.strip() and json.loads(ln).get("id", "").startswith("H")]
    with open(cl, "w", encoding="utf-8") as f:
        f.writelines(kept)
    rc, out = run(cl, tA)
    c3 = rc == 0
    cell("阶3（三阶·打断后必回绿）：删掉新增行 ⇒ rc=0，历史行不背锅", c3, f"rc={rc}")

    # ── 边界：真实台账（无新行）必须绿，且历史统计如实报数 ──
    tB = tempfile.mkdtemp(prefix="cg-b-")
    real = os.path.join(tB, "claims.jsonl")
    shutil.copy(REAL, real)
    rc, out = run(real, tB)
    c4 = rc == 0 and "无 author" in out
    cell("边界：真实台账无新行 ⇒ rc=0，且报出历史「无 author」统计（不判红）", c4, f"rc={rc}")

    # ── 边界：历史里已有的双写法行**不许**被判红 ──
    append_row(real, {"id": "N9", "subject": "s", "predicate": "fact", "object": "o",
                      "author": "chenxiaojiu"})
    rc, out = run(real, tB)
    c5 = rc == 0
    cell("边界：新行沿用既有写法 ⇒ 不许红（证明 C 判据不是恒红）", c5, f"rc={rc}")

    # ── 口径负控（陈方思 chat-20261204-170549-c9b8b7 建议的那条）──
    #    带斜杠形态 `chenxiaojiu/DP` 是 clone 级写法：seat 口径下必须**归得上**（不许漏判成未知），
    #    但它同时说明"按 clone 切还是按 seat 切"两种口径会给不同答案 ⇒ 至少要有地方暴露它。
    tC = tempfile.mkdtemp(prefix="cg-c-")
    cl2 = os.path.join(tC, "claims.jsonl")
    with open(cl2, "w", encoding="utf-8") as f:
        f.write(json.dumps({"id": "H0", "author": "chenxiaojiu", "predicate": "fact"},
                           ensure_ascii=False) + "\n")
    run(cl2, tC)
    append_row(cl2, {"id": "N4", "author": "chenxiaojiu/DP", "predicate": "fact"})
    rc, out = run(cl2, tC)
    # 同一 seat 出现第二种写法 ⇒ C 判据必须红（不论写法是否带斜杠）
    c6 = rc == 3 and "E_CLAIM_AUTHOR_INCONSISTENT" in out
    cell("阶2c：新行用 clone 级斜杠写法（chenxiaojiu/DP）⇒ 归得上但同 seat 两种写法 ⇒ 必须红", c6, f"rc={rc}")

    # ── 基线三元组（lines + head_sha16）四向判据（CTO chat-20261204-173843-482e95 裁定）──
    #    旧实现只比行数、把全档 sha 打出来却不判 ⇒ **整段历史被替换仍判 ok**（实测 rc=0，sha 变了没比过）。
    tD = tempfile.mkdtemp(prefix="cg-d-")
    cd = os.path.join(tD, "claims.jsonl")
    good = [{"id": f"B{i}", "author": "chenxiaojiu", "predicate": "fact"} for i in range(20)]
    with open(cd, "w", encoding="utf-8") as f:
        for r in good:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    rc, _ = run(cd, tD)
    base_ok2 = rc == 0
    bl = json.load(open(os.path.join(tD, "baseline.json"), encoding="utf-8"))
    c_base = base_ok2 and bool(bl.get("head_sha16"))
    cell("基线三元组：首次记录同时写下 lines 与 head_sha16", c_base,
         f"lines={bl.get('lines')} head_sha16={bl.get('head_sha16')}")

    # ① 正常追加 1 行 ⇒ 新行必须被 A/B/C 判到（不能漏判）
    with open(cd, "a", encoding="utf-8") as f:
        f.write(json.dumps({"id": "APPEND1", "predicate": "fact"}, ensure_ascii=False) + "\n")
    rc, out = run(cd, tD)
    cell("① 正常追加 1 行（无 author）⇒ 新行被判到、rc=3 E_CLAIM_NO_AUTHOR",
         rc == 3 and "E_CLAIM_NO_AUTHOR" in out and "L21" in out, f"rc={rc}")

    # ② 截断重写：把 20 行截成 5 行，再补 15 行假账（总数仍 20）⇒ 必须红「基线被改写」
    tD2 = tempfile.mkdtemp(prefix="cg-d2-")
    cd2 = os.path.join(tD2, "claims.jsonl")
    with open(cd2, "w", encoding="utf-8") as f:
        for r in good:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    run(cd2, tD2)                      # 记基线
    forged = good[:5] + [{"id": f"F{i}", "author": "chenxiaojiu", "predicate": "fact"} for i in range(15)]
    with open(cd2, "w", encoding="utf-8") as f:
        for r in forged:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    rc, out = run(cd2, tD2)
    cell("② 截断重写（总数不变、前 N 行内容换掉）⇒ rc=3 且必须打「基线被改写」",
         rc == 3 and "BASELINE-REWRITTEN" in out, f"rc={rc}｜{'含 BASELINE-REWRITTEN' if 'BASELINE-REWRITTEN' in out else out.strip()[:80]}")

    # ③a 合法推进：**在没被改写的文件上**追加一行后再推进 ⇒ head 随 N 更新、下一轮绿（不能恒红）
    #   ★ 2026-12-04 18:2x（CTO ③a/③b P0）：本格原来拿 ② 里**已被改写**的夹具直接推进，
    #     于是「改写 + 推进 + 变绿」被写成期望值 —— 那正是洗白的形状，我把洞当成了合规步骤。
    #     现在重铺一份干净夹具（20 行 + 追加 1 行）再推进。
    tD2b = tempfile.mkdtemp(prefix="cg-d2b-")
    cd2b = os.path.join(tD2b, "claims.jsonl")
    with open(cd2b, "w", encoding="utf-8") as f:
        for r in good:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    run(cd2b, tD2b)                                   # 立基线（20 行）
    with open(cd2b, "a", encoding="utf-8") as f:      # 追加 1 行（第 21 行，前缀 20 行未变）
        f.write(json.dumps({"id": "NEW-1", "author": "chenfangduan", "predicate": "fact"},
                           ensure_ascii=False) + "\n")
    old_head = json.load(open(os.path.join(tD2b, "baseline.json"), encoding="utf-8"))["head_sha16"]
    rc, out1 = run(cd2b, tD2b, extra=("--update-baseline",))
    nb = json.load(open(os.path.join(tD2b, "baseline.json"), encoding="utf-8"))
    rc2, out2 = run(cd2b, tD2b)
    #   注：推进后 head_sha16 必然变（它覆盖的 N 从 20 变 21）——"前缀未变"是**前置条件**，
    #   不是推进后 head 相等的断言；能证明它的只有两件事：推进被放行(rc=0) + 下一轮绿。
    cell("③a 合法推进：追加 1 行后 --update-baseline ⇒ lines 20→21 且下一轮绿（不能恒红）",
         rc == 0 and nb["lines"] == 21 and rc2 == 0,
         f"lines {nb['lines']}｜head {old_head} → {nb['head_sha16']}｜推进后 rc={rc2}")

    # ③a2 no-op：行数与前缀都没变 ⇒ 不写盘、rc=0（推进口不许在无事可推时改写基线）
    _bt = os.path.join(tD2b, "baseline.json")
    _h_before = hashlib.sha256(open(_bt, "rb").read()).hexdigest()
    rc, out = run(cd2b, tD2b, extra=("--update-baseline",))
    _h_after = hashlib.sha256(open(_bt, "rb").read()).hexdigest()
    cell("③a2 no-op：行数与前缀都没变 ⇒ 不写盘（基线件逐字未变）且 rc=0",
         rc == 0 and _h_before == _h_after, f"rc={rc}｜基线件未变={_h_before == _h_after}")

    # ③b 洗白推进必须被拒：向 ② 那份**已被改写**的夹具推进 ⇒ rc=3 BASELINE-REWRITE-ATTEMPT，
    #    且**基线文件一个字节都不许写**（洞的本体就是它写了）
    _bf = os.path.join(tD2, "baseline.json")
    _h_b = hashlib.sha256(open(_bf, "rb").read()).hexdigest()
    rc, out = run(cd2, tD2, extra=("--update-baseline",))
    _h_a = hashlib.sha256(open(_bf, "rb").read()).hexdigest()
    cell("③b 洗白推进被拒：改写历史后 --update-baseline ⇒ rc=3 BASELINE-REWRITE-ATTEMPT 且基线件未变",
         rc == 3 and "BASELINE-REWRITE-ATTEMPT" in out and _h_b == _h_a,
         f"rc={rc}｜基线件未变={_h_b == _h_a}")

    # ③b2 行数变少时推进 ⇒ 同样拒（截断 + 推进 = 另一种洗白）
    tD2c = tempfile.mkdtemp(prefix="cg-d2c-")
    cd2c = os.path.join(tD2c, "claims.jsonl")
    with open(cd2c, "w", encoding="utf-8") as f:
        for r in good:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    run(cd2c, tD2c)
    with open(cd2c, "w", encoding="utf-8") as f:
        for r in good[:10]:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    rc, out = run(cd2c, tD2c, extra=("--update-baseline",))
    cell("③b2 截断后推进 ⇒ rc=3 BASELINE-REWRITE-ATTEMPT（行数变少不许当合法推进）",
         rc == 3 and "BASELINE-REWRITE-ATTEMPT" in out, f"rc={rc}｜{out.strip().splitlines()[0][:70] if out.strip() else ''}")

    # ④ 负控的负控：把 ② 的 sha 断言拿掉 ⇒ ② 必须变绿（证明红来自 sha 断言，不是别的巧合）
    mg = os.path.join(BASE, "tools", "_mutant-claims-guard.py")
    srcg = open(GUARD, encoding="utf-8").read()
    a = srcg.index("    cur_head = prefix_sha16(lines_b, base_lines)")
    b = srcg.index("    n0 = min(base_lines, len(rows))", a)
    open(mg, "w", encoding="utf-8").write(srcg[:a] + "    cur_head = prefix_sha16(lines_b, base_lines)\n" + srcg[b:])
    try:
        tD3 = tempfile.mkdtemp(prefix="cg-d3-")
        cd3 = os.path.join(tD3, "claims.jsonl")
        with open(cd3, "w", encoding="utf-8") as f:
            for r in good:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
        run(cd3, tD3)
        with open(cd3, "w", encoding="utf-8") as f:
            for r in forged:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
        env = dict(os.environ)
        env.update({"CLAIMS_FILE": cd3, "CLAIMS_SNAP": os.path.join(tD3, "snap.jsonl"),
                    "CLAIMS_BASELINE": os.path.join(tD3, "baseline.json")})
        r = subprocess.run([sys.executable, mg], env=env, capture_output=True, text=True, timeout=300)
        mut_green = r.returncode == 0
    finally:
        os.unlink(mg)
    cell("④ 负控的负控：摘掉 sha 断言 ⇒ ② 必须变绿（红来自判据本身）", mut_green,
         "变异体 rc=0（绿）" if mut_green else f"变异体 rc={r.returncode}")

    print(f"\n结果：{'全过' if ok else '有红'}（夹具 {tA} / {tB}）")
    return 0 if ok else 3


if __name__ == "__main__":
    sys.exit(main())
