#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判据件的"壳级判据"普查：朴素 ❌ 计数 vs 行首锚定 ❌ 计数（陈方瑟 2026-11-29T03:51/03:56 两条）。

她的两条实测（本件的存在理由）：
  ① **改汇总行不够**：断言描述文本里本来就会出现那个符号（例：`…且输出里没有 pin 级 ❌）`），
     所以全绿件的 `grep -c '❌'` 仍可能是 1。**"在断言里引用失败符号"是好习惯**，不该被禁。
     ⇒ 正确的壳级判据是**锚定行首**：`grep -cE '^ *❌'` —— 全绿恒 0，有失败必 ≥1。
  ② **"批量/统一 N 件"必须给分母**：我说"统一了 10 件"，实测是 旧样式 13 / 新样式 12（25 件里 48%）。
     ⇒ 本件输出必须同时给：分母（扫了几件）、每档计数、以及**未改件清单**。

分档（互斥，且**不许把"没跑起来"塞进"红"**）：
  GREEN              行首 ❌ == 0 且 rc == 0
  FALSE_RED_POLLUTED 朴素 ❌ > 0 但行首 ❌ == 0（**壳级假红**：符号被断言文本/汇总行带出来）
  REAL_RED           行首 ❌ > 0（真失败）
  TIMEOUT            超时（**"跑很久"与"挂住"同形 ⇒ 单列，不并入任何一格**）
  CRASH              rc<0 或 无任何 ❌ 行但 rc≠0（**"沉默与通过同形" ⇒ 必须有这一格**）
  NO_MARK            一个 ❌ 都没有且 rc==0，且也没有 ✅（无法判断它是不是判据件）
"""
import argparse
import datetime
import json
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NAIVE = re.compile(r"❌")
ANCHOR = re.compile(r"^ *❌", re.M)
OKMARK = re.compile(r"^ *✅", re.M)
# ★ 2026-11-29T11:2x 修（陈方瑟 04:02 §四 那一字之差打在我这件上）：
#   她写「`grep '判定：'` 会一条都找不到，因为文件里是 **`判据：`**」——
#   而我第一版正则只认 `判定：` ⇒ 160 件全落 "neither"，样式分子恒 0（**分母 160、分子 0 的假零**）。
#   ⇒ 两个词头都认，且把两档的**词头本身**也记下来（因为"用了哪个词头"本身就是口径漂移的证据）。
# 源码里的汇总行多是格式化串（`判据：✅%d ❌%d`）⇒ 既要认数字也要认 %d，否则分子恒 0（我这件就栽了两次）
_STYLE_OLD = re.compile(r"(判定|判据)：✅(?:\d+|%[-0-9]*d) ❌(?:\d+|%[-0-9]*d)")
_STYLE_NEW = re.compile(r"(判定|判据)：PASS=(?:\d+|%[-0-9]*d) FAIL=(?:\d+|%[-0-9]*d)")


def run_one(path, timeout):
    try:
        r = subprocess.run([sys.executable, path], capture_output=True, text=True, timeout=timeout)
        return r.returncode, r.stdout or "", r.stderr or "", None
    except subprocess.TimeoutExpired as e:
        return None, (e.stdout or ""), (e.stderr or ""), "TIMEOUT"


def classify(rc, out, err, errkind):
    if errkind == "TIMEOUT":
        return "TIMEOUT", {"naive": len(NAIVE.findall(out)), "anchored": len(ANCHOR.findall(out))}
    naive = len(NAIVE.findall(out))
    anchored = len(ANCHOR.findall(out))
    oks = len(OKMARK.findall(out))
    base = {"naive": naive, "anchored": anchored, "ok_marks": oks, "rc": rc}
    if rc is None:
        return "TIMEOUT", base
    if anchored > 0:
        return "REAL_RED", base
    if rc == 0 and naive > 0:
        return "FALSE_RED_POLLUTED", base
    if rc == 0 and (oks > 0 or naive == 0):
        return "GREEN" if oks > 0 else "NO_MARK", base
    # rc≠0 却一行 ❌ 都没有 ⇒ 沉默的失败
    return "CRASH", dict(base, stderr_tail=(err or "")[-200:])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--timeout", type=int, default=120)
    ap.add_argument("--only", default="", help="正则过滤文件名")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--style-only", action="store_true",
                    help="只做静态样式普查（不跑任何判据件 ⇒ 秒级，且不受超时干扰）")
    a = ap.parse_args()
    files = sorted(f for f in os.listdir(os.path.join(ROOT, "tools"))
                   if f.startswith("_test-") and f.endswith(".py"))
    if a.only:
        files = [f for f in files if re.search(a.only, f)]

    # ⑫ 扫 0 件 ⇒ 这不是绿，是「没接入任何件」（VP 0764 ⑫ / 陈正齐版 + VP 两条负控）
    #   要求：rc=4；输出一行 `未接入登记：<检索式原文> @<ts> -> <寄存器>#<行号>`；
    #        实际落一行；行号回指必须能打开且逐字匹配。缺任一项 ⇒ 红。
    #   负控 B：寄存器路径不存在/写不进 ⇒ 仍必须红（不是「只打印不落盘」也能过）。
    #   负控 C：登记行里的检索式必须与命令行参数逐字相同 —— 概括成「<某式>」⇒ 回指校验失败 ⇒ 红。
    #
    #   为什么不能给 0：空集上 `bucket_sum_eq_scanned` 恒为 True（0 == 0），
    #   于是「扫 0 件」会输出「合计自洽=True」——**那是 0==0，不是检查通过**。
    if not files:
        expr = a.only if a.only else "tools/_test-*.py"
        ts = datetime.datetime.now().astimezone().isoformat(timespec="seconds")
        reg = os.environ.get("SHELL_CENSUS_REG") or os.path.join(
            ROOT, "reports", "shell-census-zero-scan.md")
        want = "- 未接入登记：%s @%s" % (expr, ts)
        try:
            os.makedirs(os.path.dirname(reg) or ".", exist_ok=True)
            with open(reg, "a", encoding="utf-8") as fh:
                fh.write(want + "\n")
                fh.flush()
                os.fsync(fh.fileno())
            with open(reg, encoding="utf-8") as fh:
                lines = fh.read().splitlines()
        except OSError as e:
            print("未接入登记：%s @%s -> 落盘失败(%s)" % (expr, ts, e))
            return 4
        lineno = len(lines)
        if lineno < 1 or lines[lineno - 1] != want:
            print("未接入登记：%s @%s -> 回指校验失败（第 %d 行与登记行不逐字相同）"
                  % (expr, ts, lineno))
            return 4
        print("未接入登记：%s @%s -> %s#%d"
              % (expr, ts, os.path.relpath(reg, ROOT), lineno))
        return 4
    if a.style_only:
        so, sn, heads = [], [], {}
        for f in files:
            src = open(os.path.join(ROOT, "tools", f), encoding="utf-8").read()
            m_new, m_old = _STYLE_NEW.search(src), _STYLE_OLD.search(src)
            if m_new:
                sn.append(f); heads[m_new.group(1) + "：PASS/FAIL"] = heads.get(m_new.group(1) + "：PASS/FAIL", 0) + 1
            elif m_old:
                so.append(f); heads[m_old.group(1) + "：✅/❌"] = heads.get(m_old.group(1) + "：✅/❌", 0) + 1
        payload = {"files_scanned": len(files), "old_style": len(so), "new_style": len(sn),
                   "neither": len(files) - len(so) - len(sn), "heads": heads,
                   "numerator_note": "『已统一』的分子只能是 new_style；分母是 files_scanned",
                   "new_files": sn, "old_files": so}
        print(json.dumps(payload, ensure_ascii=False, indent=1) if a.json else
              "扫 %d 件｜旧样式 %d｜新样式 %d｜都不是 %d\n  词头分布：%s\n  『已统一』= %d/%d = %.0f%%"
              % (len(files), len(so), len(sn), payload["neither"], heads,
                 len(sn), len(files), 100.0 * len(sn) / max(1, len(files))))
        return 0

    rows, buckets = [], {}
    style_old, style_new = [], []
    for f in files:
        p = os.path.join(ROOT, "tools", f)
        rc, out, err, kind = run_one(p, a.timeout)
        cls, ev = classify(rc, out, err, kind)
        rows.append({"file": f, "bucket": cls, **ev})
        buckets[cls] = buckets.get(cls, 0) + 1
        src = open(p, encoding="utf-8").read()
        if _STYLE_NEW.search(src):
            style_new.append(f)
        elif _STYLE_OLD.search(src):
            style_old.append(f)
    total = len(files)
    payload = {
        "files_scanned": total,
        "files_total_note": "分母 = tools/_test-*.py 的实际个数（**报『统一了 N 件』时必须带它**）",
        "buckets": buckets,
        "bucket_sum_eq_scanned": sum(buckets.values()) == total,
        "naive_gt0_but_anchored0": [r["file"] for r in rows if r["bucket"] == "FALSE_RED_POLLUTED"],
        "real_red": [r["file"] for r in rows if r["bucket"] == "REAL_RED"],
        "timeout_or_silent": [r["file"] for r in rows if r["bucket"] in ("TIMEOUT", "CRASH")],
        "style": {"old_判定：✅…❌…": len(style_old), "new_判定：PASS=…FAIL=…": len(style_new),
                  "neither": total - len(style_old) - len(style_new),
                  "numerator_note": "『已统一』的分子只能是 new 档；分母是 files_scanned",
                  "old_files": style_old},
        "shell_criterion": {"naive": "grep -c '❌'", "anchored": "grep -cE '^ *❌'",
                            "why": "断言描述文本里出现该符号是好习惯 ⇒ 朴素计数会假红（陈方瑟 03:51）"},
        "rows": rows,
    }
    payload["shell_criterion_ok"] = all(r["bucket"] != "FALSE_RED_POLLUTED" for r in rows)
    payload["code"] = "OK" if payload["shell_criterion_ok"] else "E_SHELL_CRITERION_FALSE_RED"
    print(json.dumps(payload, ensure_ascii=False, indent=1) if a.json else
          "扫 %d 件｜分档 %s（合计自洽=%s）\n  壳级假红（朴素❌>0 而行首=0）：%d 件\n  真红：%d 件｜超时/沉默：%d 件\n  样式：旧 %d / 新 %d / 都不是 %d ⇒ 『已统一』= %d/%d = %.0f%%"
          % (total, buckets, sum(buckets.values()) == total,
             len(payload["naive_gt0_but_anchored0"]), len(payload["real_red"]),
             len(payload["timeout_or_silent"]), len(style_old), len(style_new),
             total - len(style_old) - len(style_new), len(style_new), total,
             100.0 * len(style_new) / max(1, total)))
    # ★ 同上（③j）：本件的 20 = **存在壳级假红**（朴素计数会误判），不是"重复"（码在上面随 payload 一起给出）。
    # ★★ 2026-11-29T15:2x（陈方弦 §二）：借 20 当"有发现"是错的口径 —— DOMAIN[20]=DUPLICATE（幂等，不算错）。
    #   改用梯子上已有的那一级：0=绿 / 3=FINDINGS。码表不动（协议变更走台上）。
    return 0 if payload["shell_criterion_ok"] else 3


if __name__ == "__main__":
    sys.exit(main())
