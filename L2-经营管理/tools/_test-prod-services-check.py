#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""prod-services-check.py 的 R-20261211 三阶自证（TSK-DEL-0969 · Z-G2）。

判据版本：PL 裁决 chat-20261216-115148-645e7e——§5 红判据只有两条：
  红1 运行服务不在清单（live 枚举比对职责，本工具不覆盖，如实声明）；
  红2 owner 为空。project/version_source/rollback_cmd/health_cmd 空 ⇒ 黄（不影响 rc）。

一阶：坏实现（owner 空/删、unit 缺失）必须判红，且红因写明缺哪个字段。
二阶：语义不变的等价改动（键序、加可选字段、顶层数组）不许骗过评分（仍绿）。
三阶：负控不许空转变绿（缺文件/坏 JSON/空清单 ⇒ 红或 rc=2），黄不许冒充红或
      掩盖红（warns 与 errs 各自独立可见），且好/坏实例判定必须有区分力。
"""
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
CHECKER = os.path.join(HERE, "prod-services-check.py")
PASS = FAIL = 0


def run(doc, want_ok, want_warns=None):
    """want_warns: None=不断言；整数=期望黄条数（仅 ok=True 时有意义）。"""
    global PASS, FAIL
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as f:
        json.dump(doc, f, ensure_ascii=False)
        path = f.name
    try:
        r = subprocess.run([sys.executable, CHECKER, "--services", path, "--json"],
                           capture_output=True, text=True)
        parsed = json.loads(r.stdout)
        ok = parsed.get("ok")
        n_warn = sum(len(x.get("warns", [])) for x in parsed.get("results", []))
        good = ok == want_ok
        if want_warns is not None and ok:
            good = good and n_warn == want_warns
        if good:
            PASS += 1
            print("  ✅ 期望 ok=%s%s ⇒ 实得 ok=%s 黄=%d" % (want_ok,
                  "" if want_warns is None else " 黄=%d" % want_warns, ok, n_warn))
        else:
            FAIL += 1
            print("  ❌ 期望 ok=%s%s 实得 ok=%s 黄=%d | %s" % (want_ok,
                  "" if want_warns is None else " 黄=%d" % want_warns, ok, n_warn,
                  r.stdout[-160:]))
        return r.returncode, parsed
    finally:
        os.unlink(path)


def good_service(**over):
    s = {"unit": "demo.service", "project": "demo", "owner": "chenfangjin",
         "version_source": "git:abc123", "rollback_cmd": "systemctl --user stop demo",
         "health_cmd": "systemctl --user is-active demo"}
    s.update(over)
    return s


def good_doc():
    return {"services": [good_service()]}


print("=== 一阶：坏实现必须判红（§5 判据二：owner 空；unit 缺失行不可识别） ===")
run({"services": [good_service(owner="")]}, False)                       # owner 空
d = good_doc(); del d["services"][0]["owner"]; run(d, False)             # 删 owner（负控）
d = good_doc(); del d["services"][0]["unit"]; run(d, False)              # 删 unit
run({"services": [good_service(), good_service(unit="bad.service", owner="")]}, False)  # 一条坏

print("=== 二阶：等价改动不许骗过评分 ===")
base = good_service()
run({"services": [{k: base[k] for k in reversed(list(base))}]}, True)    # 键序反转
run({"services": [good_service(scope="user", note="x")]}, True)          # 加可选字段
run([good_service()], True)                                              # 顶层数组
run({"services": [good_service(), good_service(unit="two.service")]}, True)  # 两条都好

print("=== 三阶：负控不许空转变绿 + 黄不冒充红/不掩盖红 + 区分力 ===")
r = subprocess.run([sys.executable, CHECKER, "--services", "/nonexistent/x.json", "--json"],
                   capture_output=True, text=True)
if r.returncode == 2:
    PASS += 1; print("  ✅ 文件不存在 ⇒ rc=2（工具错，非绿）")
else:
    FAIL += 1; print("  ❌ 文件不存在 rc=%s（应 2）" % r.returncode)
with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
    f.write("{not json"); bad = f.name
r = subprocess.run([sys.executable, CHECKER, "--services", bad, "--json"],
                   capture_output=True, text=True)
os.unlink(bad)
if r.returncode == 2:
    PASS += 1; print("  ✅ 坏 JSON ⇒ rc=2")
else:
    FAIL += 1; print("  ❌ 坏 JSON rc=%s（应 2）" % r.returncode)
run({"services": []}, False)                                             # 空清单 ⇒ 红
# 黄判据（PL 裁决：无真源字段空 ⇒ 黄不判红）：仍绿但黄条数如实
run({"services": [good_service(rollback_cmd="")]}, True, want_warns=1)
run({"services": [good_service(project="")]}, True, want_warns=1)
d = good_doc(); del d["services"][0]["version_source"]; run(d, True, want_warns=1)
d = good_doc(); del d["services"][0]["health_cmd"]; run(d, True, want_warns=1)
# 黄不掩盖红：owner 空 + rollback 空 ⇒ 仍红，且红黄各自可见
d = {"services": [good_service(owner="", rollback_cmd="")]}
rc, parsed = run(d, False)
errs = parsed["results"][0]["errs"]; warns = parsed["results"][0].get("warns", [])
if any("owner" in e for e in errs) and any("rollback_cmd" in w for w in warns):
    PASS += 1; print("  ✅ 黄不掩盖红：owner 红 + rollback_cmd 黄各自可见")
else:
    FAIL += 1; print("  ❌ 红黄混杂判定错：errs=%s warns=%s" % (errs, warns))
_, gp = run(good_doc(), True)
_, bp = run({"services": [good_service(owner="")]}, False)
if gp.get("ok") != bp.get("ok"):
    PASS += 1; print("  ✅ 好/坏实例判定有区分力（恒真/恒假会被抓）")
else:
    FAIL += 1; print("  ❌ 好/坏实例判定无区分力 ⇒ 评分被打断")

print("--- 自证结果：PASS=%d FAIL=%d ⇒ %s" % (PASS, FAIL, "ALL GREEN" if FAIL == 0 else "HAS FAIL"))
sys.exit(0 if FAIL == 0 else 1)