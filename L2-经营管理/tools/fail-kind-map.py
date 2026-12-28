#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""fail-kind-map.py — 把别的席位的 fail_code 映射到本库 `FAIL_KINDS`，并**机械对账**。

★ 起因（陈方思 chat-20261129-120522 §四）：她出一张 8 行映射表（她的码 → 我的 FAIL_KINDS），
  要逐行标「已有 / 缺 / 名字要改」。这类事**不能靠读信点头**：
  · 她那侧一改码名、我这侧一加 kind，表就漂移，而两边都在"对着表说对得上"；
  · 她自己在信里就踩到了版本问题（05:04 我信里说没有的两个 kind，12:0x 读 e842ce7f 却都在）。
  ⇒ 表必须由工具从**两边真源**现算，并且报告"哪一版"（我这侧 FAIL_KINDS 的所在文件指纹 + 她那张表本身）。

★★ 而且它查出比我以为更大的东西：**同名键两套词表**。
  契约 §1.1.3 说 `fail_kind` 是**封闭枚举**（crash/unavailable/skip/timeout/null），
  而 `_judge_guard.verdict_tail()` 实际发的是另一套（judge_unavailable/assertion_failed/…），
  两套**完全不相交**。契约那张表在我收窄 ABI 后已并入 ABI（bea5d4f7），但**词表冲突本身**要人来裁。

判据（本件自己的）：
  ① 每行必须有归属（已有 / 缺子键 / 缺族 / 无对应），且 分档之和 == 表行数（R-20261222 口径）
  ② 我侧 FAIL_KINDS 必须**现读**（不是抄），并给出所在文件的 sha8 与时刻
  ③ 判据件实际发出的 `fail_kind` 字面量必须在**某个**词表里登记过（否则是"就地发明"）
  ④ 两套词表的交集必须被报出来（0 交集本身就是一条发现，不是"没问题"）

退出码：0 全部有归属且词表自洽 ｜ 1 有行无归属 ｜ 3 有发现（两套词表不相交 / 有就地发明的值）
"""
import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
from datetime import datetime

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "tools"))
import _judge_guard as G  # noqa: E402

GUARD = os.path.join(BASE, "tools", "_judge_guard.py")
CONTRACT = os.path.join(BASE, "reports", "predicates", "判据件契约_V1.md")
DEFAULT_TSV = os.path.join(BASE, "data", "chenfangsi", "evidence",
                           "TSK-DEL-0589", "FAIL_KIND映射表-陈方思侧.tsv")


def _git_rev(path):
    """该件最后一次被提交时的 rev（工作区脏 ⇒ 带 -dirty 后缀，提醒读者"这个 rev 不是它的内容"）。"""
    try:
        r = subprocess.run(["git", "log", "-1", "--format=%h", "--", path], cwd=BASE,
                           capture_output=True, text=True, timeout=60)
        rev = (r.stdout or "").strip() or "-"
        d = subprocess.run(["git", "status", "--porcelain", "--", path], cwd=BASE,
                           capture_output=True, text=True, timeout=60)
        return rev + ("-dirty" if (d.stdout or "").strip() else "")
    except Exception:                                              # noqa: BLE001
        return "-"


def _mtime(path):
    try:
        return datetime.fromtimestamp(os.path.getmtime(path)).astimezone().isoformat(timespec="seconds")
    except OSError:
        return "-"


def sha8(path):
    return hashlib.sha256(open(path, "rb").read()).hexdigest()[:8]


def contract_enum():
    """契约 §1.1.3 的封闭枚举（从 ABI 抽取件读，不抄文本）。"""
    try:
        import judge_contract as jc
        _m, st = jc._abi_material(CONTRACT)
        return list(st.get("enum_values") or [])
    except Exception as e:                                   # noqa: BLE001
        return ["(读不到: %s)" % e]


def parse_tsv(path):
    rows = []
    for ln in open(path, encoding="utf-8"):
        ln = ln.rstrip("\n")
        if not ln.strip() or ln.lstrip().startswith("#"):
            continue
        f = ln.split("\t")
        if len(f) < 5:
            continue
        if f[0].strip() in ("序号", ""):
            continue
        rows.append({"seq": f[0].strip(), "code": f[1].strip(), "rc": f[2].strip(),
                     "target": f[3].strip(), "her_verdict": f[4].strip(),
                     "fix": (f[5].strip() if len(f) > 5 else ""),
                     "evidence": (f[6].strip() if len(f) > 6 else "")})
    return rows


# ★ 2026-11-29T15:4x（陈方思 chat-…120522 §四 第 8 行）：她报「E_MANIFEST_*（5 码一族）→ 本件缺一整族」。
#   族不是"一个没登记的名字"，所以不能用"名字在不在 mine 里"来判 —— 判的是**这个族有没有 kind 承账**。
#   契约 :7368 写的是前缀制（具体名由件在同一前缀下自选）⇒ 我这边只需一个 kind 接这一族。
FAMILY_MAP = {
    "E_MANIFEST_": {"kind": "manifest_not_same_source",
                    "why": "清单与这一版件不同源 ⇒ 作者的账（契约 :18687 rc=1 author）",
                    "sub_codes": {"E_MANIFEST_GENERATOR_MISSING": "契约 :6927 已在用",
                                  "E_MANIFEST_GENERATOR_MISMATCH": "降级=historical_not_wrong（陈方思 §四）",
                                  "E_MANIFEST_NOT_COMMITTED": "契约 :7893 已在用",
                                  "E_MANIFEST_CHECK_CONST": "前缀制，件内自选（契约 :7368）",
                                  "E_MANIFEST_WRITE_CONST": "前缀制，件内自选（契约 :7368）"}},
}


def _family_of(code):
    for pre, spec in FAMILY_MAP.items():
        if code.startswith(pre):
            return pre, spec
    return None, None


def classify(row, mine):
    t = row["target"]
    _pre, _spec = _family_of(row["code"])
    if _pre and _spec["kind"] in mine:
        return "已有·族"
    if t.startswith("(") or t in ("-", "", "无"):
        return "缺族" if "无此项" in t or "-" in t else "无对应"
    if t in mine:
        hv = row["her_verdict"]
        if "要拆" in hv or "拆" in hv:
            return "已有·要拆"
        if "子键" in hv:
            return "缺子键"
        return "已有"
    return "缺族"


LIT_PATS = [
    re.compile(r'"fail_kind"\s*:\s*"([a-z_]+)"'),      # JSON 键值字面量
    re.compile(r'fail_kind\s*=\s*"([a-z_]+)"'),        # 关键字实参
    re.compile(r'\["fail_kind"\]\s*=\s*"([a-z_]+)"'), # 字典下标赋值（task-gate.py 这种）
]
DYN_PAT = re.compile(r'"fail_kind"\s*:\s*[a-z_]')      # 值来自变量（算不出来，但要说有多少处）


def emitted_kinds(scan_dir):
    """**所有** tools/*.py 里实际发出的 `fail_kind` 字面量。

    ★ 第一版只扫 `_test-*`/`_audit-*` ⇒ 结果是"没有字面量"，而真相是：
      真正的发射点在**工具件**里（`tools/task-gate.py:1218 res["fail_kind"] = "gate_no_write"`）。
      这正是今晚那个病：**扫描面 ≠ 定义域**。判据件的域是「所有会写 fail_kind 的件」，不是"判据件"。
    """
    got, dyn = {}, {}
    for fn in sorted(os.listdir(scan_dir)):
        if not fn.endswith(".py") or fn == os.path.basename(__file__):
            continue
        try:
            s = open(os.path.join(scan_dir, fn), encoding="utf-8", errors="ignore").read()
        except OSError:
            continue
        if "fail_kind" not in s:
            continue
        for pat in LIT_PATS:
            for k in pat.findall(s):
                got.setdefault(k, []).append(fn)
        if DYN_PAT.search(s):
            dyn.setdefault(fn, 0)
            dyn[fn] += 1
    return got, dyn


def main():
    ap = argparse.ArgumentParser(description="别的席位的 fail_code → 本库 FAIL_KINDS 机械对账")
    ap.add_argument("--tsv", default=DEFAULT_TSV)
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--guard", default=GUARD, help="被测的 FAIL_KINDS 真源（判据用夹具时指过去）")
    ap.add_argument("--scan", default=os.path.join(BASE, "tools"), help="扫 fail_kind 发射点的目录")
    a = ap.parse_args()
    if not os.path.exists(a.tsv):
        print(json.dumps({"error": "E_INPUT_MISSING", "tsv": a.tsv}, ensure_ascii=False))
        return 1

    if os.path.abspath(a.guard) != os.path.abspath(GUARD):
        import importlib.util
        _sp = importlib.util.spec_from_file_location("_gk_fixture", a.guard)
        _m = importlib.util.module_from_spec(_sp)
        _sp.loader.exec_module(_m)
        mine = dict(_m.FAIL_KINDS)
    else:
        mine = dict(G.FAIL_KINDS)
    rows = parse_tsv(a.tsv)
    for r in rows:
        r["mapped"] = classify(r, mine)

    buckets = {}
    for r in rows:
        buckets.setdefault(r["mapped"], []).append(r["code"])
    # 「已有·族」不算缺：族有 kind 承账即算接入（子码名字按前缀制由件自选）
    unmapped = [r for r in rows if r["mapped"] in ("缺族", "无对应")]

    enum_c = contract_enum()
    overlap = sorted(set(enum_c) & set(mine))
    emitted, dynamic = emitted_kinds(a.scan)
    registered = set(mine) | set(enum_c)
    invented = {k: v for k, v in emitted.items() if k not in registered and k != "None"}

    out = {
        "tsv": {"path": os.path.relpath(a.tsv, BASE), "sha8": sha8(a.tsv), "rows": len(rows)},
        "guard": {"path": os.path.relpath(a.guard, BASE), "sha8": sha8(a.guard),
                  "kinds": sorted(mine), "n": len(mine),
                  "measured_at": datetime.now().astimezone().isoformat(timespec="seconds")},
        # ★ 陈方思 chat-…120522 开头那条版本事实：她 12:0x 读 e842ce7f 时两个 baseline kind 都在，
        #   而我 05:04 说"没有" —— 我们各自对着**不同版本的表**说对得上。
        #   ⇒ 对表必须锁版本：把 git rev + blob sha8 + mtime 三个一起报，且明写"跨版本对表无效"。
        "version_lock": {"rev": _git_rev(a.guard), "blob_sha8": sha8(a.guard),
                         "mtime": _mtime(a.guard),
                         "rule": "跨版本对表无效：任何『表对得上』的结论只对该 rev 有效；"
                                 "引用本表时必须连 rev 一起引，否则两个版本各自自洽而互相矛盾"},
        # ★ 她 §四 那 2 个码（E_FAST_NEEDS_PIN / E_FLAGS）标"本件缺"：我给的答复是**它们不该在 fail_kinds 里**。
        #   fail_kind 回答"判据对被测件的结论是什么"；这两个是**调用方参数错**（钉没给/开关用错）——
        #   它们发生时判据根本不该开始判 ⇒ 属 rc=2 的 caller 层，契约里归 E_FLAGS 一族。
        #   所以不是"我漏了"，是"它们不属于这一层"。这条答复写在这里，供她回信时直接引。
        "caller_layer": {
            "codes": ["E_FAST_NEEDS_PIN", "E_FLAGS"],
            "layer": "caller_args",
            "handled_by": "caller",
            "why": "调用方参数错（缺钉 / 开关用错）⇒ 判据不该开始判；"
                   "fail_kind 描述的是『判据对被测件的结论』，不含调用方用法错"},
        "contract_enum": {"n": len(enum_c), "values": sorted(enum_c)},
        "two_vocabularies": {"overlap": overlap, "overlap_n": len(overlap),
                             "disjoint": len(overlap) == 0,
                             "why": "同名键 `fail_kind` 在契约里是封闭枚举、在 judge_guard 里是另一套词；"
                                    "两套不相交 ⇒ 下游只按其中一套写解析就会把另一套读成『未知值』"},
        "mapping": [{"seq": r["seq"], "code": r["code"], "target": r["target"],
                     "her_verdict": r["her_verdict"], "mapped": r["mapped"],
                     "target_in_mine": r["target"] in mine} for r in rows],
        "buckets": {k: {"n": len(v), "codes": v} for k, v in sorted(buckets.items())},
        "partition": {"sum": sum(len(v) for v in buckets.values()), "total": len(rows),
                      "ok": sum(len(v) for v in buckets.values()) == len(rows)},
        "unmapped": [{"code": r["code"], "target": r["target"]} for r in unmapped],
        "emitted_kinds": {k: sorted(set(v)) for k, v in sorted(emitted.items())},
        "invented_kinds": invented,
        "dynamic_emitters": dynamic,
    }
    rc = 0
    if not out["partition"]["ok"] or unmapped:
        rc = 1
    if out["two_vocabularies"]["disjoint"] or invented:
        rc = max(rc, 3)

    if a.json:
        out["rc"] = rc
        print(json.dumps(out, ensure_ascii=False, indent=1))
        return rc

    print("fail_kind 映射对账（现读两边真源，不抄信）")
    print("  版本锁：%s @%s（mtime %s）—— 跨版本对表无效，引本表必须连 rev 一起引"
          % (out["guard"]["path"], out["version_lock"]["rev"], out["version_lock"]["mtime"]))
    print("  她那张表 %s @%s ｜ %d 行" % (out["tsv"]["path"], out["tsv"]["sha8"], len(rows)))
    print("  我侧真源 %s @%s ｜ FAIL_KINDS %d 个 ｜ 现读于 %s"
          % (out["guard"]["path"], out["guard"]["sha8"], len(mine), out["guard"]["measured_at"]))
    print("\n[逐行归属]")
    for m in out["mapping"]:
        mark = {"已有": "✅", "缺子键": "▣", "已有·要拆": "◐", "已有·族": "◆",
            "缺族": "✗", "无对应": "✗"}[m["mapped"]]
        print("  %s %-2s %-28s → %-24s %s" % (mark, m["seq"], m["code"], m["target"], m["mapped"]))
    # bucket_sum_line 要的是 [(档名, 计数)]，不是 {档名: {...}}（第一版就这么传错，直接 ValueError）
    print("\n" + G.bucket_sum_line([(k, len(v)) for k, v in sorted(buckets.items())],
                                   len(rows), label="归属分档"))
    print("\n[★★★★ 同名键两套词表（这条比映射表本身重要）]")
    print("  契约 §1.1.3 封闭枚举（%d 个）：%s" % (len(enum_c), " / ".join(sorted(enum_c))))
    print("  judge_guard FAIL_KINDS（%d 个）：%s" % (len(mine), " / ".join(sorted(mine))))
    print("  交集 = %d 个 %s ⇒ %s"
          % (len(overlap), overlap or "（空）",
             "**完全不相交**：同一个键名，两套词" if not overlap else "有重叠"))
    print("\n[判据件里实际发出的 fail_kind 字面量]")
    for k, files in sorted(emitted.items()):
        tag = "登记过" if k in registered else "**未登记（就地发明）**"
        print("  %-26s %s  %s" % (k, tag, ",".join(sorted(set(files))[:4])))
    if not emitted:
        print("  （扫 %s 没有任何字面量 —— 若这里为空而实际有发射点，说明扫描面选错了）"
              % os.path.relpath(a.scan, BASE))
    if dynamic:
        print("  另有 %d 件用**变量**赋值（算不出具体值，但说明这些发射点无人登记）：%s"
              % (len(dynamic), ", ".join(sorted(dynamic))))
    print("\n未覆盖清单：%d 行 %s" % (len(unmapped), [u["code"] for u in unmapped] or "（空）"))
    print("rc=%d（0 全有归属 ｜ 1 有无归属行 ｜ 3 有发现：两套词表不相交 / 有就地发明的值）" % rc)
    return rc


if __name__ == "__main__":
    sys.exit(main())
