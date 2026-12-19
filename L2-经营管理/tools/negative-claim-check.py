#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""negative-claim-check.py —— 「说没有」类声明的机检（VP 2026-11-30 裁定）

裁定原文（要点）：
  > `未实现` 是关于**世界的断言**，`未锚定` 是关于**你证据的断言**。说"没有"比说"有"更需要封闭清单。
  禁 `未实现`；`未锚定` 必须四字段：status / measured_domain / measured_at / method，
  且 method 必须含**盲区自贬句**（否则下一个人会默认"已按行为核过、只是没找到锚点"）。

三条判据（本件实现）：
  判据 A：status ∈ {未实现, 未使用, 没人用, none, 无} ⇒ 必须给出 closed_list（清单路径或 id 列表），否则红
  判据 B：status == 未锚定 ⇒ 四字段齐全，且 method 含 盲区/不足以否证/无法否证 类声明，否则红
  判据 C：status 形如 `已锚定:<path>:<line>` ⇒ 该 path:line 必须存在，**且原四字段必须保留**
          （保留是为了让"当时量不出来"这段历史可追溯，不是把旧结论抹掉）

用法：
  python3 tools/negative-claim-check.py --file <json>       # 单件
  python3 tools/negative-claim-check.py --selftest          # 自证（正控/负控/负控的负控）
退出码：0 全绿｜1 有红｜3 selftest 红｜64 用法错

被检件形状（任选其一）：
  {"claims": [ {status, measured_domain, measured_at, method, closed_list?, anchor?}, … ]}
  或顶层直接是 list of 上述 dict。
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys

BANNED = {"未实现", "未使用", "没人用", "none", "na", "无"}
UNLOCATED = "未锚定"
ANCHORED = re.compile(r"^已锚定:([^:]+):(\d+)(?:-(\d+))?$")
BLIND = re.compile(r"盲区|不足以否证|无法否证|不能否证|量法不足")
REQUIRED = ["measured_domain", "measured_at", "method"]


def load(path):
    d = json.load(open(path, encoding="utf-8"))
    if isinstance(d, list):
        return d
    return d.get("claims") or d.get("items") or []


def check_one(c, root="."):
    errs = []
    st = (c.get("status") or "").strip()
    if not st:
        errs.append("E_STATUS_MISSING")
        return errs, []
    warns = []
    low = st.lower()
    if low in BANNED:
        cl = c.get("closed_list")
        if not cl:
            errs.append("E_BANNED_NO_CLOSED_LIST")
        else:
            names = cl if isinstance(cl, list) else [cl]
            for n in names:
                p = os.path.join(root, n) if isinstance(n, str) and not os.path.isabs(n) else n
                if isinstance(n, str) and ("/" in n or n.endswith(".json") or n.endswith(".md")) and not os.path.exists(p):
                    errs.append("E_CLOSED_LIST_PATH_DEAD:%s" % n)
    elif st == UNLOCATED:
        for f in REQUIRED:
            v = c.get(f)
            if not v or (isinstance(v, str) and "<待填>" in v):
                errs.append("E_UNLOCATED_FIELD_MISSING:%s" % f)
        md = c.get("measured_domain")
        if isinstance(md, (list, tuple)) and not md:
            errs.append("E_UNLOCATED_DOMAIN_EMPTY")
        meth = c.get("method") or ""
        if meth and not BLIND.search(meth):
            errs.append("E_METHOD_NO_BLINDSPOT")
        mt = c.get("measured_at") or ""
        if mt and not re.match(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}", mt):
            errs.append("E_MEASURED_AT_NOT_ISO")
    else:
        m = ANCHORED.match(st)
        if not m:
            errs.append("E_STATUS_INVALID:%s" % st)
        else:
            p, ln = m.group(1), int(m.group(2))
            fp = os.path.join(root, p) if not os.path.isabs(p) else p
            if not os.path.exists(fp):
                errs.append("E_ANCHOR_PATH_DEAD:%s" % p)
            else:
                n = len(open(fp, encoding="utf-8", errors="replace").read().splitlines())
                if ln > n:
                    errs.append("E_ANCHOR_LINE_OOR:%s:%d>" % (p, n))
            for f in REQUIRED:
                if not c.get(f):
                    errs.append("E_ANCHORED_LOST_HISTORY:%s" % f)
    return errs, warns


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--file", action="append")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    if not a.file:
        print("用法：--file <json>"); return 64
    ts = subprocess.run(["date", "+%Y-%m-%dT%H:%M:%S%z"], capture_output=True, text=True).stdout.strip()
    total = bad = 0
    for f in a.file:
        rows = load(f)
        print("件=%s｜条数=%d｜时刻=%s" % (f, len(rows), ts))
        for i, c in enumerate(rows):
            total += 1
            errs, _ = check_one(c)
            if errs:
                bad += 1
                name = c.get("id") or c.get("ft") or "#%d" % i
                print("  ✗ %-28s status=%r ⇒ %s" % (name, c.get("status"), ",".join(errs)))
    print("三格：域=%s｜坏项=%d/%d｜通过=%s"
          % (",".join(a.file), bad, total, "YES" if not bad else "NO"))
    return 0 if not bad else 1


def selftest():
    fails = []
    good_un = {"status": "未锚定", "measured_domain": ["tools/", "scripts/"],
               "measured_at": "2026-11-30T11:30:00+0800",
               "method": "按 id 正则扫 tools/ scripts/；**该量法不足以否证实现**（盲区：不看运行期注册）"}
    print("[① 正控] 四字段齐全 + 盲区句 ⇒ 绿")
    e, _ = check_one(good_un)
    print("  ⇒ %s" % ("✓ 无错" if not e else "✗ %s" % e))
    if e:
        fails.append("正控")
    print("[② 负控] method 去掉盲区句 ⇒ 必须红 E_METHOD_NO_BLINDSPOT")
    b = dict(good_un, method="按 id 正则扫 tools/ scripts/")
    e2, _ = check_one(b)
    print("  ⇒ %s" % e2)
    if "E_METHOD_NO_BLINDSPOT" not in e2:
        fails.append("负控-无盲区句")
    print("[③ 负控] status=未实现 且无 closed_list ⇒ 必须红 E_BANNED_NO_CLOSED_LIST")
    e3, _ = check_one({"status": "未实现"})
    print("  ⇒ %s" % e3)
    if "E_BANNED_NO_CLOSED_LIST" not in e3:
        fails.append("负控-禁词无清单")
    print("[④ 负控] 已锚定但丢了四字段 ⇒ 必须红 E_ANCHORED_LOST_HISTORY")
    e4, _ = check_one({"status": "已锚定:tools/task-update.py:1"})
    print("  ⇒ %s" % e4)
    if not any(x.startswith("E_ANCHORED_LOST_HISTORY") for x in e4):
        fails.append("负控-锚定丢历史")
    print("[⑤ 负控的负控] 把 BLIND 放宽成空正则 ⇒ ② 那格不再报（证明该条件是承重的）")
    globals()["BLIND"] = re.compile(r"")
    e5, _ = check_one(b)
    globals()["BLIND"] = re.compile(r"盲区|不足以否证|无法否证|不能否证|量法不足")
    e5b, _ = check_one(b)
    print("  放宽后 ⇒ %s｜恢复后 ⇒ %s" % (e5, e5b))
    if e5 or "E_METHOD_NO_BLINDSPOT" not in e5b:
        fails.append("负控的负控-盲区句")
    print("\n三格：域=negative-claim-check 自证｜坏项=%d｜通过=%s" % (len(fails), "YES" if not fails else "NO"))
    for f in fails:
        print("  ✗", f)
    return 0 if not fails else 3


if __name__ == "__main__":
    sys.exit(main())
