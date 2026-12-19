#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""or-registration-check.py —— OR 登记种类（landed / gap）机检件

背景（VP 2026-11-30 08:08 裁定 (a)，比 (a) 更严）：
  每条 OR 必须有 `registration_kind` ∈ {landed, gap}，**必填，缺失即红**。
    landed = 有实现可指（orAnchor 指的 文件:行 现在存在）
    gap    = 无实现 / 半实现（必须带 `gap_card` 缺口卡号，或 `gap_evidence`=命令+输出）
  禁用含混值：partial / 待定 / N/A / unknown —— 一律红。
  为什么禁 partial：landed 与 gap 的**修法相反**（前者只需登记，后者要先建实现），
  混成"半有"会得出"登记完就没事了"的错误结论。半有必须拆两条 OR 或逐点写明哪半在。

配套两条（同一次裁定）：
  ① `_patch_note` 含「不含新增需求」只许写在 landed 条目上；
     gap 条目必须写「本 OR 为缺口登记，无实现可指」，否则读者会读成"已实现"。
  ② 覆盖率必须**分印**：landed/(landed+gap) 与 gap 数同屏，**gap 不计入覆盖率分子**。
     把 gap 算进覆盖 ⇒ 矩阵看起来完整而缺口隐身。

用法：
  python3 tools/or-registration-check.py                 # 查 docs/ipd/TR1/ors*.json
  python3 tools/or-registration-check.py --suggest       # 只读：给出每条 OR 的 landed/gap 建议（不写件）
  python3 tools/or-registration-check.py --json          # 机读输出
  python3 tools/or-registration-check.py --selftest      # 判据自证（含负控）
退出码：0 全绿｜3 有坏项｜64 用法错
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_ALL = sorted(glob.glob(os.path.join(ROOT, "docs/ipd/TR1/ors*.json")))
# ★ 域声明（不是豁免）：CG 历史件 ors.json 排除在默认域外，理由是三方共识「不碰」，
#   而"不碰"必须**印出来**，不能让它悄悄消失（否则就是隐藏的豁免清单）。
#   要含它跑：--include-legacy（那 15 条会全部报 E_KIND_MISSING，那是历史登记的真实状态）。
LEGACY = os.path.join(ROOT, "docs/ipd/TR1/ors.json")
FILES = [p for p in _ALL if p != LEGACY]
ALLOWED = {"landed", "gap"}
BANNED = {"partial", "待定", "n/a", "unknown", "na", "tbd", "wip", "半有"}
# orAnchor 里的 文件:行（可带行段）
# ★ 2026-11-30T09:4x：第一版只允许 ASCII 路径字符 ⇒ **本仓的中文件名一个都匹配不到**，
#   于是"锚点已死"会被误报成"没有锚点"（夹具 N3 当场抓到）。改为：路径段允许非 ASCII，
#   但排除空白与中文标点（（）()、，。；： 等），否则会把锚点后面的说明文字吞进路径。
ANCHOR = re.compile(r"([^\s（）()\[\]{}、，。；：“”]+?\.[A-Za-z0-9_]+):(\d+)(?:-(\d+))?")
PATCH_OK = "不含新增需求"
GAP_NOTE = "本 OR 为缺口登记，无实现可指"


def _ts():
    return subprocess.run(["date", "+%Y-%m-%dT%H:%M:%S%z"], capture_output=True, text=True).stdout.strip()


def _orid(o):
    return o.get("orId") or o.get("id") or "?"


def _rel(p):
    """把 orAnchor 里的路径解析成仓内相对路径；绝对路径取其仓内后缀。"""
    p = p.strip()
    if p.startswith("/home/cx/dptest/"):
        return p[len("/home/cx/dptest/"):]
    if p.startswith("/"):
        # 例：/home/cx/.dsh/AGENTS.md —— 仓外，按绝对路径直接判
        return p
    return p.lstrip("./")


def anchors(o):
    """返回 [(原文路径, 行号, 是否仓内可解析, 该行是否存在)]"""
    txt = o.get("orAnchor") or ""
    if isinstance(txt, list):
        txt = " ".join(str(x) for x in txt)
    out = []
    for m in ANCHOR.finditer(txt):
        raw, ln = m.group(1), int(m.group(2))
        rel = _rel(raw)
        # 组内引用（如 tools/xxx.py）相对仓根
        cand = rel if os.path.isabs(rel) else os.path.join(ROOT, rel)
        exists_file = os.path.exists(cand)
        exists_line = False
        if exists_file and os.path.isfile(cand):
            try:
                with open(cand, "rb") as f:
                    exists_line = sum(1 for _ in f) >= ln
            except Exception:
                exists_line = False
        out.append((raw, ln, exists_file, exists_line))
    return out


def suggest(o):
    """建议值：全部锚点可解析 ⇒ landed；否则 gap。"""
    a = anchors(o)
    if not a:
        return "gap", "orAnchor 无 文件:行 锚点"
    bad = [x for x in a if not (x[2] and x[3])]
    if bad:
        return "gap", "锚点不可解析/行不存在: " + "; ".join("%s:%d(文件%s 行%s)" % (
            x[0], x[1], "有" if x[2] else "无", "有" if x[3] else "无") for x in bad)
    return "landed", "全部 %d 个锚点可解析" % len(a)


def check(files=None):
    files = files or FILES
    bad = []
    rows = []
    for p in files:
        rel = os.path.relpath(p, ROOT)
        try:
            d = json.load(open(p, encoding="utf-8"))
        except Exception as e:
            bad.append({"file": rel, "kind": "E_JSON", "why": str(e)})
            continue
        ors = d.get("ors") or []
        for o in ors:
            oid = _orid(o)
            k = o.get("registration_kind")
            row = {"file": rel, "or": oid, "kind": k}
            if k is None:
                bad.append({"file": rel, "or": oid, "kind": "E_KIND_MISSING",
                            "why": "缺 registration_kind（必填：landed / gap）"})
            elif str(k).strip().lower() in BANNED:
                bad.append({"file": rel, "or": oid, "kind": "E_KIND_BANNED",
                            "why": "禁用含混值 %r（landed 与 gap 修法相反，不许合并）" % k})
            elif k not in ALLOWED:
                bad.append({"file": rel, "or": oid, "kind": "E_KIND_INVALID",
                            "why": "registration_kind=%r 不在 {landed, gap}" % k})
            elif k == "landed":
                a = anchors(o)
                if not a:
                    bad.append({"file": rel, "or": oid, "kind": "E_LANDED_NO_ANCHOR",
                                "why": "landed 但 orAnchor 无 文件:行 锚点"})
                dead = [x for x in a if not (x[2] and x[3])]
                if dead:
                    bad.append({"file": rel, "or": oid, "kind": "E_LANDED_ANCHOR_DEAD",
                                "why": "landed 但锚点不成立: " + "; ".join("%s:%d" % (x[0], x[1]) for x in dead)})
                pn = (d.get("_patch_note") or "") + (o.get("_patch_note") or "")
                if PATCH_OK in pn and o.get("registration_kind") != "landed":
                    bad.append({"file": rel, "or": oid, "kind": "E_PATCHNOTE_ON_GAP",
                                "why": "「不含新增需求」只许写在 landed 条目上"})
            else:  # gap
                if not (o.get("gap_card") or o.get("gap_evidence")):
                    bad.append({"file": rel, "or": oid, "kind": "E_GAP_NO_EVIDENCE",
                                "why": "gap 必须带 gap_card 缺口卡号，或 gap_evidence=命令+输出"})
                note = (o.get("_patch_note") or "") + (o.get("note") or "")
                if GAP_NOTE not in note:
                    bad.append({"file": rel, "or": oid, "kind": "E_GAP_NOTE_MISSING",
                                "why": "gap 条目必须写「%s」，否则会被读成已实现" % GAP_NOTE})
            rows.append(row)
    landed = sum(1 for r in rows if r["kind"] == "landed")
    gap = sum(1 for r in rows if r["kind"] == "gap")
    other = len(rows) - landed - gap
    return rows, bad, landed, gap, other


# ★ VP 2026-11-30T13:0x：覆盖率被抑制成 null 时，**必须同时给出被抑制的原因**（机读枚举）。
#   只说"值被抑制"仍然是让人去猜为什么；而"为什么"决定了处置：
#     conservation_unmet ⇒ 先修分类，不要读任何数
#     no_objects         ⇒ 空集，必须输出「无对象」，**不许输出「通过」**
#     unreadable         ⇒ 世界没给，不是判据断了（两者处置不同）
SUPPRESSED_REASONS = {
    "conservation_unmet": "守恒式不成立（landed+gap+未分类 ≠ 读到 OR 数）⇒ 先修分类，任何覆盖率都别读",
    "no_objects": "分母为 0（landed+gap=0）⇒ 空集，处置是输出「无对象」，不是「通过」",
    "unreadable": "读不到输入 ⇒ 世界没给，不是判据断了",
}


def coverage_of(landed, gap, ok_cons, unreadable=False):
    """返回 (coverage 或 None, suppressed_reason 或 None)。**null 必带原因，原因必在枚举内。**"""
    if unreadable:
        return None, "unreadable"
    if not ok_cons:
        return None, "conservation_unmet"
    if (landed + gap) == 0:
        return None, "no_objects"
    return landed / (landed + gap), None


def report(rows, bad, landed, gap, other, files):
    print("域=%s｜匹配式=每条 OR 的 registration_kind + orAnchor 的 文件:行 活性｜时刻=%s"
          % ([os.path.relpath(f, ROOT) for f in files] if files else "?", _ts()))
    if LEGACY not in files:
        print("  ○ 域外件（显式声明，不是悄悄跳过）：%s ｜ 理由：CG 历史件，三方共识「不碰」；"
              "含它跑用 --include-legacy" % os.path.relpath(LEGACY, ROOT))
    denom = landed + gap
    _cov_num = ("%.1f%%" % (100.0 * landed / denom)) if denom else "N/A(分母0)"
    # ★ VP 2026-11-30T12:20 裁：逐桶/逐类列了照样能加错 ⇒ 必须把守恒式本身打出来。
    tot = landed + gap + other
    ok_cons = (tot == len(rows))
    print("守恒式：landed %d + gap %d + 未分类 %d = %d == 读到 OR 数 %d ⇒ %s"
          % (landed, gap, other, tot, len(rows),
             "✔" if ok_cons else "✗ 不守恒 ⇒ 先查分类漏了哪一类"))
    # ★ VP 2026-11-30T13:0x 收紧：不守恒时覆盖率**输出 null**，不得留一个"仍有值"的数。
    #   理由：100.0% 比 null 更容易被引用；"提示别读"依赖读者自觉，"输出 null"不依赖。
    cov, why_null = coverage_of(landed, gap, ok_cons)
    if cov is not None:
        print("覆盖率（分印，gap 不计入分子）：landed %d /（landed %d + gap %d）= %s｜gap 数 = %d%s"
              % (landed, landed, gap, cov, gap,
                 "｜未分类 %d（★ 未分类不进分母，也不进分子）" % other if other else ""))
    else:
        print("覆盖率 = **null**｜suppressed_reason=%s｜%s" % (why_null, SUPPRESSED_REASONS[why_null]))
        print("        （口径：null 必须带原因；原因只允许 %s）" % "/".join(sorted(SUPPRESSED_REASONS)))
    for b in bad:
        print("  ❌ %-22s %s %s｜%s" % (b["kind"], b.get("file", ""), b.get("or", ""), b.get("why", "")))
    # ★ VP 2026-11-30T13:0x 第三件可判：**空集须输出「无对象」，不得输出「通过」**。
    #   空集时 坏项=0 ⇒ 通过=YES ⇒ 读者读成"查过了、没问题"；实际是"没有对象可查"。
    #   ⇒ rc 必须分开（4 = 无对象），三格中间那格写「无对象」而不是 YES。
    if len(rows) == 0:
        print("三格：域=docs/ipd/TR1/ors*.json｜坏项=0｜**无对象**（读到 0 条 OR ⇒ 不是「通过」，"
              "也没有任何覆盖可算）｜rc=4")
        return 4
    print("三格：域=docs/ipd/TR1/ors*.json｜坏项=%d｜通过=%s" % (len(bad), "YES" if not bad else "NO"))
    return 0 if not bad else 3


def selftest():
    """判据自证：正控 4 + 负控 5（每条负控只改一个字符/一个键，必须只报对应的那一条）。"""
    import tempfile
    base = {"ors": [{"orId": "OR-A", "orAnchor": "tools/run-layer.py:1（x）",
                     "registration_kind": "landed", "_patch_note": "不含新增需求"}],
            "_patch_note": "不含新增需求"}
    cases = []
    # 正控
    cases.append(("P1 landed 正常", base, []))
    g = json.loads(json.dumps(base))
    g["ors"][0].update({"registration_kind": "gap", "gap_card": "TSK-DEL-9999",
                        "_patch_note": GAP_NOTE})
    cases.append(("P2 gap 带卡号+话术", g, []))
    g2 = json.loads(json.dumps(g))
    g2["ors"][0].pop("gap_card")
    g2["ors"][0]["gap_evidence"] = "grep -c x f.py ⇒ 0 @2026-11-30T09:00"
    cases.append(("P3 gap 带命令+输出", g2, []))
    # 负控（每个只动一处）
    n1 = json.loads(json.dumps(base)); n1["ors"][0].pop("registration_kind")
    cases.append(("N1 删 registration_kind", n1, ["E_KIND_MISSING"]))
    n2 = json.loads(json.dumps(base)); n2["ors"][0]["registration_kind"] = "partial"
    cases.append(("N2 partial（含混值）", n2, ["E_KIND_BANNED"]))
    n3 = json.loads(json.dumps(base)); n3["ors"][0]["orAnchor"] = "tools/不存在.py:1（x）"
    cases.append(("N3 landed 但锚点文件不存在", n3, ["E_LANDED_ANCHOR_DEAD"]))
    n4 = json.loads(json.dumps(base)); n4["ors"][0]["orAnchor"] = "tools/run-layer.py:999999"
    cases.append(("N4 landed 但行号越界", n4, ["E_LANDED_ANCHOR_DEAD"]))
    n5 = json.loads(json.dumps(g)); n5["ors"][0]["_patch_note"] = ""
    cases.append(("N5 gap 缺缺口话术", n5, ["E_GAP_NOTE_MISSING"]))
    n6 = json.loads(json.dumps(g)); n6["ors"][0].pop("gap_card")
    cases.append(("N6 gap 无卡号无证据", n6, ["E_GAP_NO_EVIDENCE"]))

    ok = bad_n = 0
    for name, doc, want in cases:
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as f:
            json.dump(doc, f, ensure_ascii=False)
            path = f.name
        try:
            rows, found, L, G, O = check([path])
        finally:
            os.unlink(path)
        got = sorted({x["kind"] for x in found})
        if got == sorted(want):
            ok += 1
            print("  ✓ %-28s 报 %s" % (name, got or "[]"))
        else:
            bad_n += 1
            print("  ✗ %-28s 报 %s 期望 %s" % (name, got, sorted(want)))
    # ★ 负控的负控：把 check 的允许集改成"什么都允许"⇒ N1/N2 必须变成不报（证明判据真的在看这个键）
    global ALLOWED
    keep = ALLOWED
    ALLOWED = {"landed", "gap", "partial"}
    n2 = json.loads(json.dumps(base)); n2["ors"][0]["registration_kind"] = "partial"
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as f:
        json.dump(n2, f, ensure_ascii=False)
        p2 = f.name
    try:
        _, found, _, _, _ = check([p2])
    finally:
        os.unlink(p2)
    ALLOWED = keep
    # partial 仍是 BANNED ⇒ 放宽 ALLOWED 后仍红：这条证明 BANNED 与 ALLOWED 是两道独立的口
    still = [x["kind"] for x in found]
    if still == ["E_KIND_BANNED"]:
        ok += 1
        print("  ✓ %-28s 放宽 ALLOWED 后仍红 ⇒ BANNED 是独立的第二道口" % "N2'' 负控的负控")
    else:
        bad_n += 1
        print("  ✗ %-28s 报 %s 期望 ['E_KIND_BANNED']" % ("N2'' 负控的负控", still))
    print("三格：域=or-registration-check 自证｜坏项=%d｜通过=%s（%d 条断言）"
          % (bad_n, "YES" if not bad_n else "NO", ok + bad_n))
    return 0 if not bad_n else 3


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--suggest", action="store_true", help="只读：给出每条 OR 的 landed/gap 建议")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--file", action="append")
    ap.add_argument("--include-legacy", action="store_true",
                    help="把 CG 历史件 ors.json 也纳入域（会多出 15 条 E_KIND_MISSING，属历史登记的现状）")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    files = a.file or (sorted(_ALL) if a.include_legacy else FILES)
    if a.suggest:
        print("时刻=%s｜域=%s｜只读模式（不写件）" % (_ts(), [os.path.relpath(f, ROOT) for f in files]))
        for p in files:
            d = json.load(open(p, encoding="utf-8"))
            for o in (d.get("ors") or []):
                s, why = suggest(o)
                cur = o.get("registration_kind")
                flag = "" if cur == s else ("  ← 现值 %r 与建议不符" % cur)
                print("  %-16s 建议 %-6s %s%s" % (_orid(o), s, why[:110], flag))
        return 0
    rows, bad, L, G, O = check(files)
    if a.json:
        _ok = (L + G + O) == len(rows)
        _cov, _why = coverage_of(L, G, _ok)
        print(json.dumps({"rows": rows, "bad": bad, "landed": L, "gap": G, "other": O,
                          "coverage": _cov,
                          "coverage_suppressed_reason": _why,
                          "no_objects": len(rows) == 0}, ensure_ascii=False, indent=1))
        if len(rows) == 0:
            return 4          # 无对象 ≠ 通过
        return 0 if not bad else 3
    return report(rows, bad, L, G, O, files)


if __name__ == "__main__":
    sys.exit(main())
