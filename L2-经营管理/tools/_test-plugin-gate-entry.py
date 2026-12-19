#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""自证：dsh-plugin-gate 的「什么算前端件」判定（第 51 笔，回归门禁假红）。

病根：原来**只按文件名**认前端入口（glob client.js/client.cjs/client.mjs）⇒
`undici@7.30` 的 `lib/dispatcher/client.js`（普通 CommonJS 库模块，668 行，既无
`__ModuleLoader__` 也没声明 `dsh.client`）被当成 DSH 前端 bundle，判「C3 没有 inject」
⇒ 回归门禁 `REG-SR-DSH-PLUGIN-001-01` 常红。这类假红最贵：它训练所有人"红了是正常的"。

口径：文件名只是**候选**，认定为前端件要两个证据之一 ——
① package.json 声明 `dsh.client`；② 文件里真有 DSH 模块加载器形态（__ModuleLoader__ / exports.inject / exports.apply）。
两个都没有 ⇒ 跳过并**点名**（不计入通过，也不判红）。强判据一条都没放松：
声明了却没落地 ⇒ 仍 C3b 红；是前端件却没 inject ⇒ 仍 C3 红。

三阶（缺一即不可判）
------------------
阶1 库模块同名（undici 同形）⇒ 跳过，不算通过
阶2 真前端件缺 inject ⇒ 仍阻断（判据不许被这次改动放松）
阶3 声明 dsh.client 却没落地 ⇒ 仍阻断（C3b）
"""
import json
import pathlib
import shutil
import subprocess
import sys
import tempfile

ROOT = "/home/cx/dptest"
GATE = ROOT + "/tools/dsh-plugin-gate.py"
OK = FAIL = 0


def chk(name, ok, detail=""):
    global OK, FAIL
    print(("  ✅ " if ok else "  ❌ ") + name + (("  " + str(detail)) if detail else ""))
    if ok:
        OK += 1
    else:
        FAIL += 1


d = tempfile.mkdtemp(prefix="pgate-entry-")


def mk(name, files):
    b = pathlib.Path(d) / name
    b.mkdir(parents=True, exist_ok=True)
    for rel, txt in files.items():
        p = b / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(txt, encoding="utf-8")
    return b


# 阶1：库模块同名（undici/lib/dispatcher/client.js 同形）
a = mk("libbundle", {"package.json": json.dumps({"name": "libbundle", "version": "1.0.0"}),
                     "lib/dispatcher/client.js": "'use strict'\nmodule.exports = {Client: 1}\n"})
# 阶2：真前端件（有 __ModuleLoader__）但没 inject
b = mk("badbundle", {"package.json": json.dumps({"name": "badbundle", "version": "1.0.0"}),
                     "lib/client.js": "window.__ModuleLoader__.load({id:'x',factory:()=>{"
                                      "const exports={};exports.apply=()=>{};return exports}})\n"})
# 阶3：声明了 dsh.client 却没落地
c = mk("declbundle", {"package.json": json.dumps({"name": "declbundle", "version": "1.0.0",
                                                 "dsh": {"client": "./client.js"}})})

r1 = subprocess.run([sys.executable, GATE, str(a)], capture_output=True, text=True, timeout=120)
t1 = r1.stdout + r1.stderr
chk("阶1 库模块同名（无 __ModuleLoader__、未声明 dsh.client）⇒ 跳过、不判红",
    r1.returncode == 0 and "跳过" in t1 and "同名" in t1, "rc=%d" % r1.returncode)
chk("阶1b 跳过必须**点名**该文件与理由（不许静默混进『无前端入口』）",
    "lib/dispatcher/client.js" in t1 and "dsh.client" in t1, "含文件名=%s" % ("lib/dispatcher/client.js" in t1))

r2 = subprocess.run([sys.executable, GATE, str(b)], capture_output=True, text=True, timeout=120)
chk("阶2 真前端件缺 inject ⇒ 仍阻断（判据没被放松）",
    r2.returncode == 1 and "inject" in (r2.stdout + r2.stderr), "rc=%d" % r2.returncode)

r3 = subprocess.run([sys.executable, GATE, str(c)], capture_output=True, text=True, timeout=120)
chk("阶3 声明 dsh.client 却没落地 ⇒ 仍阻断（C3b）",
    r3.returncode == 1 and "C3b" in (r3.stdout + r3.stderr), "rc=%d" % r3.returncode)

shutil.rmtree(d, ignore_errors=True)
print("\n自证：%d/%d 通过" % (OK, OK + FAIL))
sys.exit(0 if FAIL == 0 else 1)
