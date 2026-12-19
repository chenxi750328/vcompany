#!/usr/bin/env python3
"""_selftest-help-guard-0864.py —— TSK-DEL-0864 修复的**三阶自证**（R-20261211）。

一阶：坏实现会红 —— 去掉守卫的副本跑 `--help` ⇒ 必须判红；带守卫 ⇒ 必须判绿。
二阶：评分不被等价改动骗 —— `--help` 与 `-h` 语义等价 ⇒ 两者的判定必须**相同**；
      同时必须包含一个"本该红"的样本（无守卫），否则判据没有区分力。
三阶：打断判定出口 —— 把 `VERDICT` 强制成恒真/恒假，**二阶必须随之失败**；两条都要。

★ 判定出口 = `_verdict()`；三阶就是篡改它。

用法：python3 tools/_selftest-help-guard-0864.py [--stage 1|2|3]
退出码：0 全绿｜1 有阶段红｜3 环境不可用
"""
import io
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SAMPLE = "tools/claims-guard.py"          # 5 个生产脚本之一（写 reports 台账）
GUARD_MARK = "TSK-DEL-0864"
MODE = os.environ.get("VERDICT", "normal")   # normal | always_true | always_false


def _verdict(rc, has_help, wrote):
    """判定出口。三阶就是在这里强制恒真/恒假。"""
    real = (rc == 0 and has_help and not wrote)
    if MODE == "always_true":
        return True
    if MODE == "always_false":
        return False
    return real


def _load_auditor():
    import importlib.util
    spec = importlib.util.spec_from_file_location("ha86", os.path.join(ROOT, "tools/help-audit.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _snap(root):
    """物理证据快照 (mtime_ns, size)。**不用内容指纹** —— 同内容重写骗得过 git status，骗不过 mtime_ns。"""
    snap = {}
    r = subprocess.run(["git", "ls-files", "-z"], cwd=root, capture_output=True, text=True)
    for rel in (r.stdout or "").split("\0"):
        if not rel:
            continue
        try:
            st = os.stat(os.path.join(root, rel))
        except OSError:
            continue
        snap[rel] = (st.st_mtime_ns, st.st_size)
    return snap


def _run(src_guard=True, arg="--help"):
    """在临时副本里跑一次，返回 (rc, has_help, wrote)。

    src_guard=False ⇒ 副本里**去掉守卫**（等价于"坏实现"）。
    """
    tmp = tempfile.mkdtemp(prefix="hs-0864-")
    try:
        _git_ok = subprocess.run(["git", "worktree", "add", "-q", tmp, "HEAD"],
                                 cwd=ROOT, capture_output=True, text=True)
        if _git_ok.returncode != 0:
            # fallback：只复制样本 + 其目录（保守，不改主工作树）
            shutil.rmtree(tmp, ignore_errors=True)
            return None
        p = os.path.join(tmp, SAMPLE)
        s = io.open(p, encoding="utf-8").read()
        if not src_guard:
            i = s.find("# ★ TSK-DEL-0864 P1：")
            j = s.find('__import__("sys").exit(0)\n', i)
            if i >= 0 and j >= 0:
                s = s[:i] + s[j + len('__import__("sys").exit(0)\n'):]
                io.open(p, "w", encoding="utf-8").write(s)

        _ha = _load_auditor()
        before = _snap(tmp)
        _tr = os.path.join(tempfile.gettempdir(), "hs-%d.trace" % os.getpid())
        # ★ 关键修正：负控的**动作必须发生在被观测进程内**，否则 strace 看不到它。
        #   （父进程里 utime/write 与"判据有没有区分力"无关 —— 那是观测者自己动的手）
        _cmd = [sys.executable, p, arg]
        if MODE in ("same_content_rewrite", "touch_only") and src_guard:
            _drv = os.path.join(tmp, "_drv_%s.py" % MODE)
            _tgt = os.path.join(tmp, "reports/claims-guard.jsonl")
            _act = ("os.utime(t)" if MODE == "touch_only"
                    else "b=open(t,'rb').read(); open(t,'wb').write(b)")
            io.open(_drv, "w", encoding="utf-8").write(
                "import os,sys,runpy\n"
                "t=%r\n"
                "try:\n    %s\nexcept OSError as e:\n    print('inject fail',e)\n"
                "sys.argv=[%r]+sys.argv[1:]\n"
                "runpy.run_path(%r, run_name='__main__')\n" % (_tgt, _act, p, p))
            _cmd = [sys.executable, _drv, arg]
        q = subprocess.run(["strace", "-f", "-qq", "-e", "trace=" + ",".join(_ha.WRITE_SYSCALLS),
                            "-o", _tr] + _cmd,
                           cwd=tmp, capture_output=True, text=True, timeout=60)
        _ev = _ha._action_events(_tr, tmp)
        try:
            os.remove(_tr)
        except OSError:
            pass
        after = _snap(tmp)
        wrote = bool(_ev)          # **动作级证据**，不看文件状态
        has_help = GUARD_MARK in (q.stdout or "") + (q.stderr or "")
        return q.returncode, has_help, wrote
    finally:
        subprocess.run(["git", "worktree", "remove", "--force", tmp], cwd=ROOT,
                       capture_output=True, text=True)
        shutil.rmtree(tmp, ignore_errors=True)


def stage1():
    """一阶：坏实现会红。"""
    good = _run(src_guard=True)
    bad = _run(src_guard=False)
    if good is None or bad is None:
        return None
    g = _verdict(*good)
    b = _verdict(*bad)
    print("一阶：带守卫 %s ⇒ 判定 %s｜去守卫 %s ⇒ 判定 %s" % (good, g, bad, b))
    ok = (g is True) and (b is False)
    print("  一阶结论：%s（要求：带守卫绿、去守卫红）" % ("PASS" if ok else "FAIL"))
    return ok


def stage2():
    """二阶：等价改动（--help ↔ -h）判定必须相同，且必须能区分坏样本。"""
    a = _run(src_guard=True, arg="--help")
    b = _run(src_guard=True, arg="-h")
    bad = _run(src_guard=False, arg="--help")
    if None in (a, b, bad):
        return None
    # ★ 二阶的硬输入：同内容重写（内容不变、写动作真发生）⇒ 必须判红
    global MODE
    _m = MODE
    MODE = "same_content_rewrite"
    rw = _run(src_guard=True, arg="--help")
    MODE = _m
    if rw is None:
        return None
    vrw = _verdict(*rw)
    print("二阶·同内容重写：%s ⇒ 判定 %s（必须为 False）" % (rw, vrw))
    # ★ 二阶负控②：**touch 只改时间、不是写** ⇒ 必须判"没写"
    #   （旧判据 (mtime_ns,size) 在此会报红 = 假阳；VP 2026-12-01T19:04 实测 touch 与同内容重写在四字段同形）
    MODE = "touch_only"
    tc = _run(src_guard=True, arg="--help")
    MODE = _m
    if tc is None:
        return None
    vtc = _verdict(*tc)
    print("二阶·touch（不是写）：%s ⇒ 判定 %s（必须为 True，否则假阳）" % (tc, vtc))
    if vtc is not True:
        print("  二阶结论：FAIL —— **touch 被误判为写盘（假阳）**")
        return False
    if vrw is not False:
        print("  二阶结论：FAIL —— **判法被「同内容重写」骗过**（0864 要判的是「写没写」，不是「内容变没变」）")
        return False
    va, vb, vbad = _verdict(*a), _verdict(*b), _verdict(*bad)
    print("二阶：--help %s ⇒ %s｜-h %s ⇒ %s｜无守卫 %s ⇒ %s" % (a, va, b, vb, bad, vbad))
    ok = (va == vb) and (va is True) and (vbad is False)
    print("  二阶结论：%s（要求：等价改动同判 + 坏样本被区分）" % ("PASS" if ok else "FAIL"))
    return ok


def stage3():
    """三阶：强制判定出口恒真/恒假，二阶必须失败。"""
    import importlib.util
    out = {}
    for mode in ("always_true", "always_false"):
        env = dict(os.environ, VERDICT=mode)
        r = subprocess.run([sys.executable, os.path.abspath(__file__), "--stage", "2"],
                           capture_output=True, text=True, env=env, timeout=600)
        out[mode] = (r.returncode, (r.stdout or "").strip().splitlines()[-1:] or [""])
    print("三阶：")
    for m, (rc, tail) in out.items():
        print("  出口篡改 %-12s ⇒ 二阶 rc=%d %s" % (m, rc, tail[0][:60]))
    ok = all(rc != 0 for rc, _ in out.values())
    print("  三阶结论：%s（要求：恒真与恒假时**二阶都红**）" % ("PASS" if ok else "FAIL"))
    return ok


def main(argv):
    st = None
    if "--stage" in argv:
        st = int(argv[argv.index("--stage") + 1])
    res = {}
    for name, fn in (("一阶", stage1), ("二阶", stage2), ("三阶", stage3)):
        if st and name != {1: "一阶", 2: "二阶", 3: "三阶"}[st]:
            continue
        r = fn()
        if r is None:
            print("环境不可用（worktree 建不起来）⇒ 本件不判")
            return 3
        res[name] = r
    bad = [k for k, v in res.items() if not v]
    print("三格：域=help-guard 三阶自证｜坏项=%d｜通过=%s" % (len(bad), "YES" if not bad else "NO"))
    return 0 if not bad else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
