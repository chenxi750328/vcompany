#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""自证：001-02 取不到生产方白名单时必须 **rc=2 且结论行写清真原因**（第 56 笔）。

病根（陈方思第二席复跑实测，不是推断）
------------------------------------
她按我上一轮的承诺（"拿不到白名单 ⇒ rc=2 不猜"）把 002 生产件移走后复跑：
  Traceback … line 323, in report: `len(None)` ⇒ TypeError ⇒ rc=1、**没有结论行**
  而 `if _fprc == 2: return 2` 在这句 print **之后** ⇒ 那条 rc=2 的路径**永远走不到**。
⇒ 判据写着有、实际走不到 = **声明不是机制**。我上一轮报"已修"是错报。

修法（按她的乙案，不采用早返回）
------------------------------
`FINGERPRINTS=` 这行本身是可复核件；早返回会让它不打印 ⇒ 事后分不清
"当时没有白名单" 与 "当时压根没走指纹分支"。所以只做**容错**，让 rc=2 真能走到，
并让结论行按**这一次**的真原因打印（原固定写"指纹件缺失/读不出/条数≠域" —— 理由错会教人往错方向查）。

三阶（缺一即不可判）
------------------
阶1 生产件在 ⇒ 正常路径 rc=0，且印 WHITELIST_SHA=（她提的：签字要能写 sha16）
阶2 生产件不在（隔离根，软链其余文件，**不动真件**）⇒ rc=2，结论行必须写「白名单取不到」
阶3 阶2 的输出里**不许有 traceback**（这是病根形状：崩溃退出 ≠ 判不了）
"""
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = "/home/cx/dptest"
TOOL = os.path.join(ROOT, "tools/_sr-OPS-BOARD-001-02-filtered-at.py")
PRODUCER = "_sr-OPS-BOARD-002-CARD-FINGERPRINTS-001.py"
FP = "reports/evidence/TSK-SR-OPS-BOARD-002/ops-board-002-fingerprints.json"
OK = FAIL = 0


def chk(name, ok, detail=""):
    global OK, FAIL
    print(("  ✅ " if ok else "  ❌ ") + name + (("  " + str(detail)) if detail != "" else ""))
    if ok:
        OK += 1
    else:
        FAIL += 1


# ── 阶1：真件在 ⇒ 正常路径 ──────────────────────────────────────────────
r1 = subprocess.run([sys.executable, TOOL, "--fingerprints", FP],
                    capture_output=True, text=True, cwd=ROOT, timeout=300)
t1 = r1.stdout + r1.stderr
chk("阶1 生产件在 ⇒ rc=0，且印 WHITELIST_SHA=（可签可复核）",
    r1.returncode == 0 and "WHITELIST_SHA=" in t1 and "取不到" not in t1.split("WHITELIST_SHA=")[0][-40:],
    "rc=%d 含SHA=%s" % (r1.returncode, "WHITELIST_SHA=" in t1))

# ── 阶2/3：隔离根里没有生产件（不动真件）──────────────────────────────
d = tempfile.mkdtemp(prefix="wl-none-")
try:
    os.makedirs(os.path.join(d, "tools"))
    for f in sorted(os.listdir(os.path.join(ROOT, "tools"))):
        if f.endswith(".py") and f != PRODUCER:      # 生产件刻意不放
            os.symlink(os.path.join(ROOT, "tools", f), os.path.join(d, "tools", f))
    for sub in ("data", "reviews-site", "reports", "config"):
        os.symlink(os.path.join(ROOT, sub), os.path.join(d, sub))
    r2 = subprocess.run([sys.executable, os.path.join(d, "tools",
                         os.path.basename(TOOL)), "--fingerprints", FP],
                        capture_output=True, text=True, cwd=d, timeout=300)
    t2 = r2.stdout + r2.stderr
    chk("阶2 生产件不在 ⇒ rc=2（**不是 rc=1**），且结论行写清「白名单取不到」",
        r2.returncode == 2 and "白名单取不到" in t2,
        "rc=%d 含原因=%s" % (r2.returncode, "白名单取不到" in t2))
    chk("阶3 该路径**不许有 traceback**（崩溃退出 ≠ 判不了，这是病根形状）",
        "Traceback" not in t2 and "TypeError" not in t2,
        "含Traceback=%s" % ("Traceback" in t2))
    chk("阶3b FINGERPRINTS= 这行仍要打印（可复核件不许因为不可判而消失）",
        "FINGERPRINTS=" in t2, "含FINGERPRINTS=%s" % ("FINGERPRINTS=" in t2))
finally:
    shutil.rmtree(d, ignore_errors=True)

print("\n自证：%d/%d 通过" % (OK, OK + FAIL))
sys.exit(0 if FAIL == 0 else 1)
