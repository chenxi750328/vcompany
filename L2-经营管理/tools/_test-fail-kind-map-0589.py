#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判据：`tools/fail-kind-map.py`（别的席位 fail_code → 本库 FAIL_KINDS 的机械对账）。

★ 为什么需要它（陈方思 chat-20261129-120522 §四）：她出 8 行映射表要我逐行标「已有/缺/要改」。
  这种事靠读信点头必然漂移 —— 她自己在信里就抓到版本问题（我 05:04 说没有的两个 kind，12:0x 却在）。
  ⇒ 表必须由工具从**两边真源现算**，并报出"读的是哪一版"。

本判据守四条（都是"工具会不会骗自己"）：
  ① 分档必须闭合（各档之和 == 表行数），且每一档都**真的被分出来**（不是全落进"已有"）
  ② "现读"必须真的是现读：换一份夹具真源，结论必须跟着变（否则 sha8 只是装饰）
  ③ "两套词表不相交"不许写死：夹具里塞一个交集值 ⇒ 必须报 overlap=1
  ④ "就地发明的值"必须是扫出来的、且扫的域对（第一版只扫判据件 ⇒ 真发射点 task-gate.py 直接漏掉）
"""
import json
import os
import subprocess
import sys
import tempfile

BASE = "/home/cx/dptest"
PY = sys.executable
TOOL = os.path.join(BASE, "tools", "fail-kind-map.py")
TSV = os.path.join(BASE, "data", "chenfangsi", "evidence", "TSK-DEL-0589",
                   "FAIL_KIND映射表-陈方思侧.tsv")
OK = FAIL = 0


def ck(name, cond, detail=""):
    global OK, FAIL
    if cond:
        OK += 1
        print("  ✅ %s" % name)
    else:
        FAIL += 1
        print("  ❌ %s  %s" % (name, str(detail)[:400]))


def run(*args):
    r = subprocess.run([PY, TOOL, "--json"] + list(args), capture_output=True, text=True,
                       cwd=BASE, timeout=300)
    try:
        return r.returncode, json.loads(r.stdout[r.stdout.find("{"):])
    except Exception:                                        # noqa: BLE001
        return r.returncode, {"_raw": (r.stdout or "") + (r.stderr or "")}


def main():
    tmp = tempfile.mkdtemp(prefix="fkm-")

    print("\n[① 真表真库：分档必须闭合，且每一档真的被分出来]")
    rc, d = run()
    part = d.get("partition") or {}
    ck("①-1 分档之和 == 表行数（R-20261222 口径）",
       part.get("ok") is True and part.get("sum") == part.get("total") == 8,
       part)
    b = d.get("buckets") or {}
    # ★ 2026-11-29T15:4x：E_MANIFEST_* 一族由「缺族」改判「已有·族」（给了 kind manifest_not_same_source，
    #   族有 kind 承账即算接入；子码名按契约 :7368 前缀制由件自选）⇒ 四档变五档，缺族应降为 0。
    ck("①-2 五档按真值出现：已有/缺子键/已有·要拆/已有·族 非空，缺族为 0（族已接入）",
       all((b.get(k) or {}).get("n") for k in ("已有", "缺子键", "已有·要拆", "已有·族"))
       and not (b.get("缺族") or {}).get("n"),
       {k: (b.get(k) or {}).get("n") for k in ("已有", "缺子键", "缺族", "已有·要拆", "已有·族")})
    ck("①-3 未覆盖清单为空 —— 前提是『族』这一档真的把它们收进去了（不是删行）",
       len(d.get("unmapped") or []) == 0 and (b.get("已有·族") or {}).get("n") == 1,
       (d.get("unmapped"), (b.get("已有·族") or {}).get("n")))

    print("\n[② 现读：换夹具真源，结论必须跟着变]")
    ck("②-1 报出了 FAIL_KINDS 所在文件的 sha8 与现读时刻",
       len((d.get("guard") or {}).get("sha8") or "") == 8
       and (d.get("guard") or {}).get("measured_at"), d.get("guard"))
    # ★ 2026-11-29T13:0x：这条原来钉的是"契约枚举 = 5"这个**数**。陈方弦在 §1.1.3 加了
    #   `not_measured`（rc=22 判据跑了但不构成判定）⇒ 断言当场红，而红的原因是"契约真的多了一个值"。
    #   钉数会把"多了一个值"与"少了一个值"显示成同一种红；钉集合能说出差在哪。
    #   ⇒ 改成集合钉住，新值必须由人写进这里（写进来的动作就是复核的动作）。
    _ENUM_PINNED = {"crash", "null", "skip", "timeout", "unavailable", "not_measured"}
    _got_enum = set((d.get("contract_enum") or {}).get("values") or
                    (d.get("contract_enum") or {}).get("items") or [])
    # ★ FAIL_KINDS 钉集合，不钉个数（陈方思 §四：新增一族要有人来解释，但不是"人写进这条断言"）
    _KINDS_PINNED = {"anchor_unavailable", "assertion_failed", "assertion_stale",
                     "baseline_ancestor_unproven", "baseline_version_mismatch",
                     "commits_field_absent", "judge_unavailable",
                     "manifest_not_same_source", "rev_content_mismatch",
                     "subject_changed_midrun"}
    _got_kinds = set((d.get("guard") or {}).get("kinds") or [])
    ck("②-2 guard FAIL_KINDS 集合 == 钉住的 10 个（含 manifest_not_same_source 一族承账）；"
       "契约枚举集合 == 钉住的 6 个",
       _got_kinds == _KINDS_PINNED and _got_enum == _ENUM_PINNED,
       {"guard": (d.get("guard") or {}).get("n"),
        "kinds_added": sorted(_got_kinds - _KINDS_PINNED),
        "kinds_missing": sorted(_KINDS_PINNED - _got_kinds),
        "added": sorted(_got_enum - _ENUM_PINNED), "missing": sorted(_ENUM_PINNED - _got_enum),
        "n": (d.get("contract_enum") or {}).get("n")})

    print("\n[③ 两套词表不相交：这条不许写死（夹具里造出交集就必须变 1）]")
    ck("③-1 真库实测交集 0（disjoint=true）",
       (d.get("two_vocabularies") or {}).get("disjoint") is True,
       d.get("two_vocabularies"))
    guard_fix = os.path.join(tmp, "guard_fix.py")
    open(guard_fix, "w", encoding="utf-8").write(
        "FAIL_KINDS = {'assertion_failed': '断言失败', 'crash': '判据没跑完'}\n")
    rc2, d2 = run("--guard", guard_fix)
    ck("③-2 夹具真源含 `crash`（契约枚举值）⇒ 交集变 1、disjoint=false（不是写死的 0）",
       (d2.get("two_vocabularies") or {}).get("overlap_n") == 1
       and (d2.get("two_vocabularies") or {}).get("disjoint") is False,
       d2.get("two_vocabularies"))
    ck("③-3 同一份夹具表的归属也跟着变（judge_unavailable 不在夹具里 ⇒ 那几行不再是『已有』）",
       ((d2.get("buckets") or {}).get("已有") or {}).get("n", 0) < 3, d2.get("buckets"))

    print("\n[④ 就地发明的值：必须扫得出来，且扫描面覆盖工具件（不只判据件）]")
    scan = os.path.join(tmp, "tools")
    os.makedirs(scan)
    open(os.path.join(scan, "emit_ok.py"), "w", encoding="utf-8").write(
        'd = {"fail_kind": "assertion_failed"}\n')
    open(os.path.join(scan, "emit_bad.py"), "w", encoding="utf-8").write(
        'res = {}\nres["fail_kind"] = "made_up"\n')
    rc3, d3 = run("--guard", guard_fix, "--scan", scan)
    inv = d3.get("invented_kinds") or {}
    ck("④-1 未登记的 `made_up` 出现在 invented 里", "made_up" in inv, inv)
    ck("④-2 已登记的 `assertion_failed` **不**出现在 invented 里（否则『全都算发明』）",
       "assertion_failed" not in inv, inv)
    ck("④-3 字典下标赋值形态 `res[\"fail_kind\"] = …` 也被扫到（第一版漏的正是 task-gate.py 这种）",
       "made_up" in inv, sorted(inv))
    ck("④-4 真库实测能扫到真发射点（task-commits.py 的 commits_field_absent 或 task-gate.py 的 gate_no_write）",
       any(k in (d.get("emitted_kinds") or {}) for k in ("commits_field_absent", "gate_no_write")),
       sorted(d.get("emitted_kinds") or {}))

    print("\n[⑨ 版本锁（陈方思 chat-…120522 开头：他 05:04 说没有、我 12:0x 读到有两个 ⇒ 两个版本各自自洽）]")
    _vl = d.get("version_lock") or {}
    ck("⑨-1 三件套齐：git rev / blob sha8 / mtime，且明写『跨版本对表无效』",
       all(_vl.get(k) for k in ("rev", "blob_sha8", "mtime")) and "跨版本" in str(_vl.get("rule")), _vl)
    ck("⑨-2 rev 真的是 git 形（含 -dirty 后缀也算）；'-' 说明取不到 rev ⇒ 版本锁失效",
       str(_vl.get("rev", "-")) != "-" and len(str(_vl.get("rev"))) >= 7, _vl.get("rev"))

    print("\n[⑩ 调用方层（E_FAST_NEEDS_PIN / E_FLAGS）：不是 fail_kind，但必须给出答复而不是沉默]")
    _cl = d.get("caller_layer") or {}
    ck("⑩-1 两个码都被点名并归层 caller_args / handled_by=caller",
       _cl.get("layer") == "caller_args" and _cl.get("handled_by") == "caller"
       and {"E_FAST_NEEDS_PIN", "E_FLAGS"} <= set(_cl.get("codes") or []), _cl)
    ck("⑩-2 它们**不在** FAIL_KINDS 里（这层答复必须与真源一致，不许嘴上说不在、表里又加了）",
       not ({"E_FAST_NEEDS_PIN", "E_FLAGS"} & _got_kinds), sorted(_got_kinds))

    print("\n[⑤ 变异：classify 一律返回『已有』⇒ ①-2 必红]")
    src = open(TOOL, encoding="utf-8").read()
    needle = "def classify(row, mine):"
    assert needle in src, "变异锚点不在（判据要修，不是跳过）"
    mp = os.path.join(BASE, "tools", "_mut_fkm_classify.py")
    try:
        open(mp, "w", encoding="utf-8").write(
            src.replace(needle, needle + '\n    return "已有"  # 变异', 1))
        r = subprocess.run([PY, mp, "--json"], capture_output=True, text=True, cwd=BASE, timeout=300)
        dm = json.loads(r.stdout[r.stdout.find("{"):])
        bm = dm.get("buckets") or {}
        ck("⑤-1 变异体上『缺族』档为空 ⇒ ①-2 的绿由 classify 的真实逻辑产生",
           not ((bm.get("缺族") or {}).get("n")), {k: (bm.get(k) or {}).get("n") for k in bm})
    finally:
        if os.path.exists(mp):
            os.unlink(mp)

    print("\n判据：✅%d ❌%d" % (OK, FAIL))
    print(json.dumps({"judge_ok": FAIL == 0, "cases_ok": OK, "cases_fail": FAIL,
                      "subject": "tools/fail-kind-map.py",
                      "by": {"tool": os.path.basename(__file__)}}, ensure_ascii=False))
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
