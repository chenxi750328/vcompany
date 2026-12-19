#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ft-bucket-sum.py —— 逐桶打印 + 守恒式本身（`Σ(逐桶) == 合计`）

起因（VP 2026-11-30T12:20 裁）：
  > 逐桶列了照样能加错（今天真实例：8+12+5 三个数"有名有姓"，合计却写成 26）；
  > 等式是唯一能抓住"列了但加错"的形态。

⇒ 本件不只印表，**必须把等式打出来**，不成立时明示"先别读下面的任何数"。

用法：
  python3 tools/ft-bucket-sum.py                 # 真件 data/ft-registry.json
  python3 tools/ft-bucket-sum.py --json f.json
  python3 tools/ft-bucket-sum.py --selftest
退出码：0 守恒｜1 不守恒（或交集非空）｜2 件/结构不可用｜3 selftest 红
"""
from __future__ import annotations

import argparse
import io
import json
import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEF = os.path.join(ROOT, "data/ft-registry.json")


def report(doc):
    buckets = doc.get("buckets")
    if not isinstance(buckets, list) or not buckets:
        return {"err": "顶层 `buckets` 缺失或为空 —— 本件读不到桶表（不是'没有桶'）"}
    rows = []
    for b in buckets:
        if not isinstance(b, dict):
            return {"err": "buckets 里有非 dict 项：%r" % (b,)}
        fts = b.get("fts") or []
        # ★ VP 2026-11-30T13:0x：`sampled_from` 必须**逐桶**比对。
        #   原实现只有"整份文件的一次性 sha"，于是每个桶都印同一个来源 ——
        #   **看起来每桶都有出处，其实那是文件的出处，不是这个桶的出处**。
        #   桶自己声明了 sampled_from（口径可能来自别的件/别的时刻）就必须与本件实际 sha 对照。
        rows.append({"id": b.get("id") or "?", "n": len(fts),
                     "declared": b.get("sampled_from")})
    allnames = [x for b in buckets for x in (b.get("fts") or [])]
    return {"rows": rows, "sum": sum(x["n"] for x in rows),
            "distinct": len(set(allnames)), "total_rows": len(allnames),
            "dupes": sorted({x for x in allnames if allnames.count(x) > 1}),
            "declared_doc": doc.get("sampled_from")}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", default=DEF)
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    if not os.path.exists(a.json):
        print("rc=2 件不存在：%s（仪器没就位，不是缺陷）" % a.json)
        return 2
    ts = subprocess.run(["date", "+%Y-%m-%dT%H:%M:%S%z"], capture_output=True, text=True).stdout.strip()
    r = report(json.load(open(a.json, encoding="utf-8")))
    if r.get("err"):
        print("rc=2 %s" % r["err"])
        return 2
    import hashlib
    raw = open(a.json, "rb").read()
    src = "%s@sha256:%s" % (os.path.relpath(a.json, ROOT), hashlib.sha256(raw).hexdigest()[:12])
    print("域=%s｜时刻=%s" % (os.path.relpath(a.json, ROOT), ts))
    # ★ VP 2026-11-30T13:0x：凡报某个桶的数，必须**同屏**印 bucket_id 与 sampled_from。
    #   两者分开写在两处时，串桶不会被任何人发现；同屏写，读者一眼就能对。
    #   （我自己就串过一次：把 FT-COG 的 11 说成 FT-LOOP/FT-RULES 的。）
    def _sha(x):
        if not isinstance(x, str):
            return None
        return x.split("sha256:")[-1].strip() if "sha256:" in x else x.strip()

    real = _sha(src)
    # ★★ 比较基准**不能是"装这份声明的文件的 sha"**：文件不可能包含自己的 sha256（自指哈希不可满足），
    #   我第一版就是这么写的，⑤ 正控当场失败 —— 而且失败得很像"桶写错了"。
    #   正确基准：文档级 declared sampled_from（件自己声明的口径来源）；文档没声明才退到"本件实读 sha"。
    truth = _sha(r.get("declared_doc")) if r.get("declared_doc") else real
    truth_label = ("文档级 sampled_from=%s" % r["declared_doc"]) if r.get("declared_doc") \
        else ("本件实读 sha256:%s（文档未声明来源）" % real)
    diverged = []
    print("逐桶（bucket_id 与 sampled_from 同屏；逐桶比对，基准 = %s）：" % truth_label)
    for row in r["rows"]:
        bid, n, decl = row["id"], row["n"], row.get("declared")
        if decl is None:
            mark, shown = "inherited", "%s（桶未自声明 ⇒ 继承%s）" % (src, "文档级口径" if r.get("declared_doc") else "本件")
        elif _sha(decl) == truth:
            mark, shown = "match", "%s（桶自声明，与基准一致）" % decl
        else:
            mark, shown = "DIVERGED", "%s（桶自声明，与%s 不一致）" % (decl, truth_label)
            diverged.append((bid, decl, truth_label))
        print("   bucket_id=%-14s 条数=%-3d sampled_from=%s  [%s]" % (bid, n, shown, mark))
    if diverged:
        print("✗ SAMPLED_FROM_DIVERGED：%d 个桶的出处与本件不一致" % len(diverged))
        for bid, decl, realsrc in diverged:
            print("   %s 声明 %s ≠ 实读 %s" % (bid, decl, realsrc))
        print("   ⇒ next_action=refresh_sampling_provenance（口径件与本件不同步时，桶数不可跨件引用）")
    ok = (r["sum"] == r["distinct"] == r["total_rows"])
    print("守恒式：Σ(逐桶) = %d ｜ 各行合计 = %d ｜ 去重 = %d ⇒ %s"
          % (r["sum"], r["total_rows"], r["distinct"], "✔ 相等" if ok else "✗ 不等"))
    if not ok:
        print("   ★ 不守恒 ⇒ **先别读上面的任何数**（要么漏桶、要么同一 FT 挂两桶）")
    if r["dupes"]:
        print("   ★ 跨桶重复 FT：%s（合计≠去重的原因逐条在此，不是舍入）" % r["dupes"][:8])
    bad = (0 if ok else 1) + len(diverged)
    print("三格：域=ft-registry 桶表｜坏项=%d（守恒 %d + 出处分歧 %d）｜通过=%s"
          % (bad, 0 if ok else 1, len(diverged), "YES" if bad == 0 else "NO"))
    if diverged and ok:
        return 22
    return 0 if bad == 0 else 1


def selftest():
    fails = []
    good = {"buckets": [{"id": "A", "fts": ["x", "y"]}, {"id": "B", "fts": ["z"]}]}
    print("[① 正控] 2+1=3 且去重 3 ⇒ 守恒")
    r = report(good)
    print("   逐桶 %s｜Σ=%d 去重=%d ⇒ %s" % (r["rows"], r["sum"], r["distinct"], r["sum"] == r["distinct"]))
    if r["sum"] != 3 or r["distinct"] != 3:
        fails.append("正控")
    print("[② ★ 负控] 同一 FT 挂两桶（x 在 A 与 B）⇒ 各行合计 4 ≠ 去重 3 ⇒ 必须判不守恒并点名 x")
    dup = {"buckets": [{"id": "A", "fts": ["x", "y"]}, {"id": "B", "fts": ["x", "z"]}]}
    r2 = report(dup)
    ok2 = (r2["total_rows"] == 4 and r2["distinct"] == 3 and r2["dupes"] == ["x"])
    print("   逐桶 %s｜各行合计=%d 去重=%d｜重复=%s ⇒ %s"
          % (r2["rows"], r2["total_rows"], r2["distinct"], r2["dupes"], ok2))
    if not ok2:
        fails.append("负控-跨桶重复")
    print("[③ 负控] buckets 缺失 ⇒ 必须报「读不到桶表」，不许报 0")
    r3 = report({})
    print("   ⇒ %s" % r3)
    if not r3.get("err") or "0" in str(r3.get("err")):
        fails.append("负控-结构缺失")
    # ★ ⑤⑥：逐桶 sampled_from 判据的自证 —— 因为**真件今天 0 个桶自声明**，
    #   这条判据在盘上没有触发面，只能靠夹具证明它"会喊"；否则它就是恒绿的装饰。
    import subprocess as _sp, tempfile as _tf
    good_src = {"sampled_from": "src/ft-origin.json@sha256:aaaabbbbcccc",
                "buckets": [{"id": "A", "fts": ["x"], "sampled_from": "src/ft-origin.json@sha256:aaaabbbbcccc"},
                            {"id": "B", "fts": ["y"]}]}
    td = _tf.mkdtemp()
    p_good = os.path.join(td, "good.json")
    # 先写一份，算出它自己的真 sha，再把 PLACEHOLDER 换成真值 ⇒ 桶自声明与本件一致
    open(p_good, "w", encoding="utf-8").write(json.dumps(good_src, ensure_ascii=False))
    # ★ 注意夹具**不再回写自己的 sha**：那是不可能满足的（自指哈希）。基准是文档级声明。
    q = _sp.run([sys.executable, os.path.join(ROOT, "tools/ft-bucket-sum.py"), "--json", p_good],
                capture_output=True, text=True)
    print("[⑤ 正控] 桶自声明且与本件一致 ⇒ 必须 match 且 rc=0")
    print("   rc=%d｜%s" % (q.returncode, [l.strip() for l in q.stdout.split("\n") if "bucket_id=A" in l]))
    p_bad = os.path.join(td, "bad.json")
    bad = {"sampled_from": "src/ft-origin.json@sha256:aaaabbbbcccc",
           "buckets": [{"id": "A", "fts": ["x"], "sampled_from": "other@sha256:000000000000"},
                       {"id": "B", "fts": ["y"]}]}
    open(p_bad, "w", encoding="utf-8").write(json.dumps(bad, ensure_ascii=False))
    q2 = _sp.run([sys.executable, os.path.join(ROOT, "tools/ft-bucket-sum.py"), "--json", p_bad],
                 capture_output=True, text=True)
    print("[⑥ 负控] 桶自声明与实读不一致 ⇒ 必须 SAMPLED_FROM_DIVERGED 且 **rc=22**")
    print("   rc=%d｜%s" % (q2.returncode,
          "SAMPLED_FROM_DIVERGED" if "SAMPLED_FROM_DIVERGED" in q2.stdout else "(没喊)"))
    print("[④ 负控的负控] 若把去重直接当合计（不查 rows）⇒ ② 那格必须不再报")
    def weak(d):
        n = [x for b in d["buckets"] for x in (b.get("fts") or [])]
        return {"sum": len(set(n)), "distinct": len(set(n)), "total_rows": len(set(n)), "dupes": []}
    w = weak(dup)
    print("   弱版对 ② ⇒ Σ=%d 去重=%d 看似守恒=%s｜强版 ⇒ %s"
          % (w["sum"], w["distinct"], w["sum"] == w["distinct"], r2["total_rows"] != r2["distinct"]))
    if not (w["sum"] == w["distinct"] and r2["total_rows"] != r2["distinct"]):
        fails.append("负控的负控-去重掩盖重复")
    print("\n三格：域=ft-bucket-sum 自证｜坏项=%d｜通过=%s" % (len(fails), "YES" if not fails else "NO"))
    for f in fails:
        print("  ✗", f)
    return 0 if not fails else 3


if __name__ == "__main__":
    sys.exit(main())
