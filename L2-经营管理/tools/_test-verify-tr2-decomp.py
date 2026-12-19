#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""_test-verify-tr2-decomp.py —— TR2 分解判据必须能红、且不误报。

来由：第一版把 §2 的「FT 一句话描述」当验收句 ⇒ 连报 10 条"全是形容词"，**全部是我的误报**。
判据（三档夹具 + 真实数据一档）：
  A 一阶：SR 行没命令且无复用 ⇒ 必须红（且"同上"必须被点名）
  B 反例不红：SR 行带 `命令` ⇒ 不红；写「复用 SR-x」⇒ 不红
  C 描述行不算验收行：只有"一句话描述"的 FT 不得被判红
  D 真实数据：现交付件必须报出 7 条（我逐行数过），且 OR 映射 16/16
"""
# FIXTURE-HISTORICAL: 陈方端 TR2 分解件 39 条 SR 里 7 条无取数命令 @2026-11-30T02:3x — D 判据打印「SR 39｜发现 7」并红

import importlib.util, io, json, os, sys, tempfile

BASE = "/home/cx/dptest"
spec = importlib.util.spec_from_file_location("v", BASE + "/tools/verify-tr2-decomp.py")
v = importlib.util.module_from_spec(spec); spec.loader.exec_module(v)
ok = bad = 0


def chk(name, cond, detail):
    global ok, bad
    print(("  ✅ " if cond else "  ❌ ") + name + "｜" + detail)
    ok, bad = (ok + 1, bad) if cond else (ok, bad + 1)


def run(md, or_ids):
    fd, p = tempfile.mkstemp(suffix=".md"); os.close(fd)
    open(p, "w", encoding="utf-8").write(md)
    try:
        return v.check_doc(p, or_ids)
    finally:
        os.unlink(p)


HDR = "| OR | FT | 说明 |\n|---|---|---|\n"
TBL = "| SR | 所属 FT | 需求 | 验收 |\n|---|---|---|---|\n"

# A 一阶：无命令 + 同上
md_a = HDR + "| OR-A-001 x | **FT-A-001** | 一句话 |\n" + TBL + "| SR-A-001-01 | FT-A-001 | 要能跑 | 同上用例：结果一致 |\n"
ra = run(md_a, {"OR-A-001"})
chk("A 一阶：SR 无命令用「同上」必须红",
    any("SR-A-001-01" in i for i in ra["issues"]) and any("同上" in i for i in ra["issues"]),
    "发现 %d 条：%s" % (len(ra["issues"]), ra["issues"][:2]))

# B 反例不红
md_b = (HDR + "| OR-A-001 x | **FT-A-001** | 一句话 |\n" + TBL
        + "| SR-A-001-01 | FT-A-001 | 要能跑 | `grep -c x f` ≥1 |\n"
        + "| SR-A-001-02 | FT-A-001 | 要能跑 | 复用 SR-A-001-01 |\n")
rb = run(md_b, {"OR-A-001"})
chk("B 反例不红：带命令/指名复用都不判红", not rb["issues"], "发现 %d 条：%s" % (len(rb["issues"]), rb["issues"][:2]))

# C 描述行不算验收行（§2 只有一句话描述时不判 FT 红）
md_c = HDR + "| OR-A-001 x | **FT-A-001** | 只有一句话描述没有命令 |\n" + TBL
rc_ = run(md_c, {"OR-A-001"})
chk("C 描述行不算验收行：不得因「一句话描述」判 FT 红",
    not any("FT-A-001" in i for i in rc_["issues"]),
    "发现 %d 条：%s" % (len(rc_["issues"]), rc_["issues"][:2]))

# D 历史夹具必须**冻结在出缺陷那一版**（陈方弦 §9.471 判据 1）
#   ★ 2026-11-30T03:2x 现形：D 原来读工作区件 ⇒ 陈方端把 7 条补完后 D 变成「发现 0」，夹具自动消失，
#     "修前是红的"就再也证不出来了。历史夹具必须读 git blob，不读工作区。
import subprocess
_FROZEN_REV = "13566fea"
_FROZEN_PATH = "docs/ipd/TR2/OR-FT-SR分解_基础设施_调度_闭环_V1_陈方端_20261130.md"
fd, _fz = tempfile.mkstemp(suffix=".md"); os.close(fd)
_blob = subprocess.run(["git", "-C", BASE, "show", "%s:%s" % (_FROZEN_REV, _FROZEN_PATH)],
                       capture_output=True, text=True)
if _blob.returncode == 0:
    open(_fz, "w", encoding="utf-8").write(_blob.stdout)
    or_ids, _ = v.load_or_ids()
    r0 = v.check_doc(_fz, or_ids)
    chk("D 历史夹具（冻结 %s）：必须报 7 条且 OR 映射 16/16" % _FROZEN_REV,
        len(r0["issues"]) == 7 and r0["or_mapped"] == 16,
        "SR %d｜FT %d｜OR %d/%d｜发现 %d" % (r0["sr_n"], r0["ft_n"], r0["or_mapped"], r0["or_input"], len(r0["issues"])))
else:
    chk("D 历史夹具（冻结 %s）" % _FROZEN_REV, False, "取不到 blob：%s" % _blob.stderr.strip()[:60])
os.unlink(_fz)

# E 修后：工作区件必须全绿（这一条与 D 成对 —— 修前红、修后绿，才是"修好了"）
or_ids, _ = v.load_or_ids()
r = v.check_doc(v.DEFAULT_DOC, or_ids)
chk("E 修后：工作区件必须 rc=0（发现 0 条）",
    len(r["issues"]) == 0,
    "SR %d｜FT %d｜OR %d/%d｜发现 %d" % (r["sr_n"], r["ft_n"], r["or_mapped"], r["or_input"], len(r["issues"])))

# F/G/H 三档：外部判据（ft 归属）**调用**桥的 rc 映射 —— 只有 0 能绿
_orig = v.call_ft_table
_orig_or = v.load_or_ids
try:
    for fake, want, label in (({"rc": 0, "summary": "OR=1｜FT=1｜重复认领=0"}, 0, "0 ⇒ 绿"),
                              ({"rc": 3, "summary": "OR=2｜FT=1｜重复认领=1", "bad": "E_FT_MULTI_CLAIM:X"}, 3, "3 ⇒ 红"),
                              ({"rc": None, "why": "调用失败"}, 22, "None ⇒ 22（不许当绿）"),
                              ({"rc": 2, "why": "数据缺失"}, 22, "2 ⇒ 22（不许当绿）")):
        v.call_ft_table = lambda f=None, _fk=fake: _fk
        v.load_or_ids = lambda: ({"OR-1"}, [])   # 输入 OR 只留夹具那一条，避免真清单告"漏分解"
        fd, _p = tempfile.mkstemp(suffix=".md"); os.close(fd)
        open(_p, "w", encoding="utf-8").write(
            "# t\n" + HDR + "| OR-1 | FT-1 | 说明 |\n" + TBL +
            "| SR-1 | FT-1 | 需求 | `cmd --x` ⇒ rc=0 |\n")
        import contextlib
        _save = sys.argv
        sys.argv = ["verify-tr2-decomp.py", "--doc", _p]
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                got = v.main()
        finally:
            sys.argv = _save
        os.unlink(_p)
        chk("外部判据 rc=%s ⇒ 本件 rc=%d" % (fake.get("rc"), want), got == want,
            "实测 rc=%s｜%s" % (got, label))
finally:
    v.call_ft_table = _orig
    v.load_or_ids = _orig_or


# ⑨ 外部件**改名** ⇒ 必须 22（改名是最常见的静默失败形态：路径还在猜，件已不在）
_save_tbl = v.FT_TABLE
try:
    v.FT_TABLE = "tools/ft-bidirectional-table-RENAMED.py"
    v.load_or_ids = lambda: ({"OR-1"}, [])
    fd, _p = tempfile.mkstemp(suffix=".md"); os.close(fd)
    open(_p, "w", encoding="utf-8").write(
        "# t\n" + HDR + "| OR-1 | FT-1 | 说明 |\n" + TBL +
        "| SR-1 | FT-1 | 需求 | `cmd --x` ⇒ rc=0 |\n")
    import contextlib
    _s = sys.argv; sys.argv = ["x", "--doc", _p]
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            got = v.main()
    finally:
        sys.argv = _s
    os.unlink(_p)
    chk("⑨ 外部判据件改名 ⇒ 本件 rc=22（不许静默变绿）", got == 22, "实测 rc=%s" % got)
finally:
    v.FT_TABLE = _save_tbl

print("\n判据：✅ %d ❌ %d" % (ok, bad))
sys.exit(1 if bad else 0)
