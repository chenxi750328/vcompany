#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判据：TSK-DEL-0680-R1 —— `--set-ac` 必须看**入口的输入**（旧值）而不只看出口（新值）。

背景（VP 2026-11-29 §二，原话「判据必须看入口的输入，不只看出口的输出」）：
  0680/0679/0685 三连同因：`task-update --acceptance-criteria` 与新加的 `task-amend --set-ac`
  都只拦「交回来的新值里有重复行」（E_AC_DUP_LINES）。于是「**读到的旧值本来就有两版并存**、
  改的人没读完全文就改两字交回」这条路一直是通的 —— 而它正是 0680 当时变成 16 行 AC①×2 的路径。
  治本：旧值含重复行 ⇒ 默认拒写（E_OLD_AC_DUP_LINES）；去重重写必须显式 --allow-dup-rewrite
  并在 --ac-reason 写清「旧 N 行 → 新 M 行」。

本判据三阶（R-20261211）：
  一阶 坏实现必红：旧值含重复 + 干净新值 + 不给逃生口 ⇒ 必须 rc=3(FINDINGS) 且台账**一个字节都没动**
     ★ 2026-11-29T18:0x criterion_changed：rc 20→3（旧 AC 两版并存 = 台账数据坏，处置人=写台账的人）
  二阶 修后必绿：同输入 + --allow-dup-rewrite ⇒ 必须 rc=0 且 AC 被替换、ac_versions 记下旧值原样
  三阶 尺子能红（两向各自变异，证明两条断言不是恒真/恒假）：
      变异 A 拿掉旧值守卫 ⇒ ① 变绿（说明 ① 测的是守卫，不是「随便什么都会拒」）
      变异 B 让守卫无视逃生口 ⇒ ② 变红（说明 ② 测的是逃生口真的通电，不是「总是放行」）
另测：③ 负对照「旧值干净 + 新值重复」仍由 E_AC_DUP_LINES 拦住（两把尺分工，不互相顶替）
      ④ 逃生口**不绕过**其他守卫：--allow-dup-rewrite 但缺 --ac-reason ⇒ 仍拒（现 rc=64）
      ⑤ 拒写路径不留半截：文件字节数与 sha256 前后一致（不是「回滚了但改过 mtime/inode」）
"""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _judge_guard import verdict_tail

BASE = "/home/cx/dptest"
SUT = os.path.join(BASE, "tools", "task-amend.py")
MY_SESSION = "session-fe5eeb94-2e19-4362-9f22-94dd1fba1268"
OK = FAIL = 0
FAILED_NAMES = []

DUP_OLD = "① 甲做甲事\n② 乙做乙事\n① 甲做甲事\n② 乙做乙事"      # 旧值 = 两版并存（0680 当时的形态）
CLEAN_NEW = "① 甲做甲事\n② 乙做乙事"                              # 干净新值（去重后的最终版）
CLEAN_OLD = "① 丙做丙事\n② 丁做丁事"                              # 干净旧值（负对照用）
DUP_NEW = "① 戊做戊事\n① 戊做戊事"                                # 重复新值（负对照用）


def ck(name, cond, detail=""):
    global OK, FAIL
    if cond:
        OK += 1
        print("  ✅ %s" % name)
    else:
        FAIL += 1
        FAILED_NAMES.append(name)
        print("  ❌ %s %s" % (name, str(detail)[:300]))


def _write_registry(path, ac):
    row = {"id": "TSK-TEST-OLDDUP", "title": "AC 旧值重复夹具",
           "acceptance_criteria": ac, "status": "open",
           "test_cases": [], "agreements": []}
    with open(path, "w", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")


def _sig(path):
    b = open(path, "rb").read()
    return len(b), hashlib.sha256(b).hexdigest()[:16]


def _last_row(path):
    row = None
    with open(path, encoding="utf-8") as f:
        for ln in f:
            ln = ln.strip()
            if ln:
                try:
                    row = json.loads(ln)
                except Exception:
                    pass
    return row


def _run(script, reg, *args):
    env = dict(os.environ, TASK_REGISTRY=reg)
    return subprocess.run([sys.executable, script, "--id", "TSK-TEST-OLDDUP"] + list(args),
                          capture_output=True, text=True, timeout=180, env=env,
                          cwd=BASE)


def _json_out(p):
    for ln in reversed((p.stdout or "").splitlines()):
        ln = ln.strip()
        if ln.startswith("{"):
            try:
                return json.loads(ln)
            except Exception:
                pass
    return {}


def _kind_of():
    if any(n.startswith("①") for n in FAILED_NAMES):
        return "old_dup_guard_missing"
    if any(n.startswith("②") for n in FAILED_NAMES):
        return "escape_hatch_dead"
    return "assertion_failed" if FAIL else None


def _finish(label=""):
    print("\n判据%s：✅%d ❌%d" % (label, OK, FAIL))
    return verdict_tail(FAIL == 0, _kind_of(), cases_ok=OK, cases_fail=FAIL,
                        failed=FAILED_NAMES[:6])


def main():
    d = tempfile.mkdtemp(prefix="setac-olddup-")
    mutants = []
    try:
        print("[① 一阶：旧值含重复行 + 干净新值 + 不给逃生口 ⇒ 必须拒写]")
        reg = os.path.join(d, "r1.jsonl")
        _write_registry(reg, DUP_OLD)
        before = _sig(reg)
        p = _run(SUT, reg, "--set-ac", CLEAN_NEW,
                 "--ac-reason", "去重：旧 4 行 → 新 2 行", "--by-session", MY_SESSION)
        o = _json_out(p)
        ck("①-1 rc=3（findings：旧值两版并存）", p.returncode == 3,
           "rc=%d out=%s err=%s" % (p.returncode, (p.stdout or "")[-200:], (p.stderr or "")[-200:]))
        ck("①-2 报出 E_OLD_AC_DUP_LINES（不是别的码顶替）",
           any("E_OLD_AC_DUP_LINES" in str(x) for x in (o.get("problems") or [])),
           json.dumps(o, ensure_ascii=False)[:300])
        ck("①-3 点名重复的那两行（old_dup_lines 非空且含 AC①）",
           bool(o.get("old_dup_lines")) and any("① 甲做甲事" in x for x in (o.get("old_dup_lines") or [])),
           json.dumps(o.get("old_dup_lines"), ensure_ascii=False)[:200])
        ck("①-4 台账一个字节都没动（大小+sha256 前后一致）", _sig(reg) == before,
           "before=%s after=%s" % (before, _sig(reg)))

        print("\n[② 二阶：同输入 + --allow-dup-rewrite ⇒ 必须放行且留痕]")
        reg2 = os.path.join(d, "r2.jsonl")
        _write_registry(reg2, DUP_OLD)
        p2 = _run(SUT, reg2, "--set-ac", CLEAN_NEW,
                  "--ac-reason", "去重：旧 4 行 → 新 2 行（读完全文后重写）",
                  "--by-session", MY_SESSION, "--allow-dup-rewrite")
        o2 = _json_out(p2)
        row2 = _last_row(reg2)
        ck("②-1 rc=0（逃生口通电）", p2.returncode == 0,
           "rc=%d out=%s err=%s" % (p2.returncode, (p2.stdout or "")[-200:], (p2.stderr or "")[-200:]))
        ck("②-2 AC 已被替换成新值", (row2 or {}).get("acceptance_criteria") == CLEAN_NEW,
           repr((row2 or {}).get("acceptance_criteria"))[:200])
        _v = ((row2 or {}).get("ac_versions") or [])
        ck("②-3 ac_versions 追加一条且 old 是旧值原样（可回滚）",
           len(_v) == 1 and _v[0].get("old") == DUP_OLD
           and _v[0].get("new") == CLEAN_NEW and _v[0].get("by_session") == MY_SESSION,
           json.dumps(_v, ensure_ascii=False)[:300])
        ck("②-4 其余字段未被顺带改动（status/test_cases/agreements 原样）",
           (row2 or {}).get("status") == "open" and (row2 or {}).get("test_cases") == []
           and (row2 or {}).get("agreements") == [],
           json.dumps({k: (row2 or {}).get(k) for k in ("status", "test_cases", "agreements")},
                      ensure_ascii=False)[:200])

        print("\n[③ 负对照：旧值干净 + 新值重复 ⇒ 仍由 E_AC_DUP_LINES 拦住（两把尺不互相顶替）]")
        reg3 = os.path.join(d, "r3.jsonl")
        _write_registry(reg3, CLEAN_OLD)
        before3 = _sig(reg3)
        p3 = _run(SUT, reg3, "--set-ac", DUP_NEW, "--ac-reason", "负对照", "--by-session", MY_SESSION)
        o3 = _json_out(p3)
        ck("③-1 rc=64 且报 E_AC_DUP_LINES（caller 输入里就有重复行）", p3.returncode == 64
           and any("E_AC_DUP_LINES" in str(x) for x in (o3.get("problems") or [])),
           "rc=%d %s" % (p3.returncode, json.dumps(o3, ensure_ascii=False)[:240]))
        ck("③-2 这条**不是**旧值守卫报的（旧值干净 ⇒ old_dup_lines 不出现）",
           "old_dup_lines" not in o3 and not any("E_OLD_AC_DUP_LINES" in str(x)
                                                 for x in (o3.get("problems") or [])),
           json.dumps(o3, ensure_ascii=False)[:240])
        ck("③-3 台账未动", _sig(reg3) == before3, "before=%s after=%s" % (before3, _sig(reg3)))

        print("\n[④ 逃生口不绕过其他守卫：--allow-dup-rewrite 但缺 --ac-reason ⇒ 仍拒]")
        reg4 = os.path.join(d, "r4.jsonl")
        _write_registry(reg4, DUP_OLD)
        before4 = _sig(reg4)
        p4 = _run(SUT, reg4, "--set-ac", CLEAN_NEW, "--by-session", MY_SESSION, "--allow-dup-rewrite")
        ck("④-1 rc=64（reason 仍是硬约束 ⇒ caller 错）", p4.returncode == 64,
           "rc=%d out=%s" % (p4.returncode, (p4.stdout or "")[-200:]))
        ck("④-2 台账未动", _sig(reg4) == before4, "before=%s after=%s" % (before4, _sig(reg4)))

        print("\n[⑤ 三阶变异 A：拿掉旧值守卫 ⇒ ① 必须变绿（证 ① 测的是守卫，不是『什么都会拒』）]")
        src = open(SUT, encoding="utf-8").read()
        disc = "        if _old_dups and not a.allow_dup_rewrite:"
        ck("⑤-1 变异点定位成功（守卫行唯一）", src.count(disc) == 1, "count=%d" % src.count(disc))
        mp = os.path.join(BASE, "tools", "_mutant-amend-noolddup.py")
        mutants.append(mp)
        with open(mp, "w", encoding="utf-8") as f:
            f.write(src.replace(disc, "        if False and _old_dups and not a.allow_dup_rewrite:", 1))
        reg5 = os.path.join(d, "r5.jsonl")
        _write_registry(reg5, DUP_OLD)
        p5 = _run(mp, reg5, "--set-ac", CLEAN_NEW, "--ac-reason", "变异 A", "--by-session", MY_SESSION)
        ck("⑤-2 变异体在旧值重复时**放行**（rc=0）⇒ ①-1 的断言有牙", p5.returncode == 0,
           "rc=%d out=%s" % (p5.returncode, (p5.stdout or "")[-200:]))

        print("\n[⑥ 三阶变异 B：守卫无视逃生口（无脑拒）⇒ ② 必须变红（证 ② 测的是逃生口真的通电）]")
        mp2 = os.path.join(BASE, "tools", "_mutant-amend-noflag.py")
        mutants.append(mp2)
        with open(mp2, "w", encoding="utf-8") as f:
            f.write(src.replace(disc, "        if _old_dups:", 1))
        reg6 = os.path.join(d, "r6.jsonl")
        _write_registry(reg6, DUP_OLD)
        p6 = _run(mp2, reg6, "--set-ac", CLEAN_NEW, "--ac-reason", "变异 B",
                  "--by-session", MY_SESSION, "--allow-dup-rewrite")
        ck("⑥-1 变异体即使给了 --allow-dup-rewrite 也拒写（rc=3）⇒ ②-1 的断言有牙",
           p6.returncode == 3, "rc=%d out=%s" % (p6.returncode, (p6.stdout or "")[-200:]))

        print("\n[⑦ 三阶变异 C：拿掉**新值**重复守卫 ⇒ ③ 必须变红（证 ③-1 测的是 E_AC_DUP_LINES 本身）]")
        disc3 = "        if _dups:"
        ck("⑦-1 变异点定位成功（新值守卫行唯一）", src.count(disc3) == 1, "count=%d" % src.count(disc3))
        mp3 = os.path.join(BASE, "tools", "_mutant-amend-nonewdup.py")
        mutants.append(mp3)
        with open(mp3, "w", encoding="utf-8") as f:
            f.write(src.replace(disc3, "        if False and _dups:", 1))
        reg7 = os.path.join(d, "r7.jsonl")
        _write_registry(reg7, CLEAN_OLD)
        p7 = _run(mp3, reg7, "--set-ac", DUP_NEW, "--ac-reason", "变异 C", "--by-session", MY_SESSION)
        ck("⑦-2 变异体把重复新值**照写进去**（rc=0）⇒ ③-1 的断言有牙", p7.returncode == 0,
           "rc=%d out=%s" % (p7.returncode, (p7.stdout or "")[-200:]))

        # ---------- ⑧ 结构行不算重复（2026-11-29T11:59 改 0572 基线时撞出来的）----------
        print("\n[⑧ 代码围栏/分隔行是结构，不是内容 ⇒ 不许判成重复行]")
        FENCED_OLD = "① 甲\n```\ncmd1\n```\n② 乙\n```\ncmd2\n```"
        FENCED_NEW = "① 丙\n```\ncmd3\n```\n② 丁\n```\ncmd4\n```"
        # ★ 我第一版这里写的是 cmd1/cmd2（本来就不同）⇒ 根本没有内容重复，⑧-2 自己红。
        #   夹具要的是「带围栏 + 真有一行内容重复」：两段围栏里出现同一行 cmd1。
        DUP_FENCED_OLD = "① 甲\n```\ncmd1\n```\n② 乙\n```\ncmd1\n```"
        reg8 = os.path.join(d, "r8.jsonl")
        _write_registry(reg8, FENCED_OLD)
        p8 = _run(SUT, reg8, "--set-ac", FENCED_NEW, "--ac-reason", "两段代码块", "--by-session", MY_SESSION)
        ck("⑧-1 新值含两对代码围栏（无内容重复）⇒ rc=0，不再 E_AC_DUP_LINES",
           p8.returncode == 0, "rc=%d out=%s" % (p8.returncode, (p8.stdout or "")[-200:]))

        reg8b = os.path.join(d, "r8b.jsonl")
        _write_registry(reg8b, FENCED_OLD)
        p8b = _run(SUT, reg8b, "--set-ac", DUP_FENCED_OLD, "--ac-reason", "含围栏但内容重复",
                   "--by-session", MY_SESSION)
        ck("⑧-2 负对照：带围栏但**真有一行内容重复** ⇒ 仍 E_AC_DUP_LINES（守卫没被整体关掉）",
           p8b.returncode != 0 and "E_AC_DUP_LINES" in (p8b.stdout or ""),
           "rc=%d out=%s" % (p8b.returncode, (p8b.stdout or "")[-200:]))

        reg8c = os.path.join(d, "r8c.jsonl")
        _write_registry(reg8c, "① 甲\n```\ncmd1\n```\n② 乙\n```\ncmd2\n```")
        p8c = _run(SUT, reg8c, "--set-ac", "① 丙\n② 丁", "--ac-reason", "旧值含围栏", "--by-session", MY_SESSION)
        ck("⑧-3 旧值只有围栏重复 ⇒ 不再 E_OLD_AC_DUP_LINES（否则这类卡永远改不了 AC）",
           p8c.returncode == 0 and "E_OLD_AC_DUP_LINES" not in (p8c.stdout or ""),
           "rc=%d out=%s" % (p8c.returncode, (p8c.stdout or "")[-200:]))

        reg8d = os.path.join(d, "r8d.jsonl")
        _write_registry(reg8d, "① 戊\n① 戊")
        p8d = _run(SUT, reg8d, "--set-ac", "① 己\n② 庚", "--ac-reason", "旧值真重复", "--by-session", MY_SESSION)
        ck("⑧-4 负对照：旧值真有内容重复 ⇒ 仍 E_OLD_AC_DUP_LINES（不因 ⑧-3 而放宽）",
           p8d.returncode != 0 and "E_OLD_AC_DUP_LINES" in (p8d.stdout or ""),
           "rc=%d out=%s" % (p8d.returncode, (p8d.stdout or "")[-200:]))

        src8 = open(SUT, encoding="utf-8").read()
        mp8 = os.path.join(BASE, "tools", "_mut-setac-struct-%d.py" % os.getpid())
        mutants.append(mp8)
        with open(mp8, "w", encoding="utf-8") as f:
            f.write(src8.replace("and not _STRUCT_RE.match(l)", "", 1))
        reg8e = os.path.join(d, "r8e.jsonl")
        _write_registry(reg8e, FENCED_OLD)
        p8e = _run(mp8, reg8e, "--set-ac", FENCED_NEW, "--ac-reason", "变异：结构行照数",
                   "--by-session", MY_SESSION)
        ck("⑧-5 变异体（结构行照参与重复判定）⇒ ⑧-1 必红（证明排除逻辑真的在起作用）",
           p8e.returncode != 0 and "E_AC_DUP_LINES" in (p8e.stdout or ""),
           "rc=%d out=%s" % (p8e.returncode, (p8e.stdout or "")[-200:]))

        return _finish()
    finally:
        for m in mutants:
            try:
                os.unlink(m)
            except OSError:
                pass
        shutil.rmtree(d, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
