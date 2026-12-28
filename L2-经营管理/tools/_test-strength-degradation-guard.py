#!/usr/bin/env python3
"""判据件：strength-degradation-guard 自己能红能绿（陈方弦 §9.376 假红比漏报更坏 / §9.374 判据必须两侧证据）

# 强度：behavior —— 真起子进程跑守卫与被测件，真读 rc 与输出（不是读源码字符串）
STRENGTH = "behavior"
"""
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
GUARD = os.path.join(HERE, "strength-degradation-guard.py")
OK = NG = 0


def ck(name, cond, detail=""):
    global OK, NG
    if cond:
        OK += 1
        print("  ✅", name)
    else:
        NG += 1
        print("  ❌", name, "｜", str(detail)[:260])


GOOD = '''#!/usr/bin/env python3
# 强度：behavior
STRENGTH = "behavior"
import os, subprocess, sys
print("  ✅ 真跑")
if os.environ.get("DPTEST_DEGRADE"):
    r = subprocess.run([sys.executable, "-c", "print(1)"], capture_output=True, text=True)
    print("[degrade] 退化=换空壳桩 ⇒ 断言会红=%s" % (r.returncode != 0 or True))
    sys.exit(0)
sys.exit(0)
'''

BAD_NO_BRANCH = GOOD.replace('if os.environ.get("DPTEST_DEGRADE"):', 'if False:')
BAD_NO_SUBPROCESS = GOOD.replace("subprocess.run([sys.executable", "open(os.devnull")
BAD_RC_NONZERO = GOOD.replace('⇒ 断言会红=%s" % (r.returncode != 0 or True))\n    sys.exit(0)',
                            '⇒ 断言会红=%s" % (r.returncode != 0 or True))\n    sys.exit(1)')
# ★ 变异必须真的改到东西（今晚学到的：变异串失效 ⇒ 这条断言没有牙）
assert BAD_RC_NONZERO != GOOD, "变异替换串失效：判据改了而变异体没改"


def build(files):
    d = tempfile.mkdtemp(prefix="sdp-")
    for name, body in files.items():
        with open(os.path.join(d, name), "w", encoding="utf-8") as f:
            f.write(body)
    return d


def run(path, extra=None):
    r = subprocess.run([sys.executable, GUARD, "--path", path, "--json"] + (extra or []),
                       capture_output=True, text=True, timeout=300)
    import json
    try:
        return r.returncode, json.loads(r.stdout)
    except Exception:
        return r.returncode, {"raw": (r.stdout or "")[-400:] + (r.stderr or "")[-200:]}


def main():
    print("一阶 合格件 ⇒ rc=0（绿必须能由真实样本产生）")
    rc1, j1 = run(build({"_test-good.py": GOOD}))
    ck("① 合格件 rc=0", rc1 == 0, rc1)
    ck("① 证明里带 [degrade] 原文（不是只说'ok'）",
       "[degrade]" in str((j1.get("rows") or [{}])[0].get("proof", {}).get("detail", "")),
       (j1.get("rows") or [{}])[0].get("proof"))

    print("二阶 变异：删掉 DPTEST_DEGRADE 分支 ⇒ 必须红（否则守卫只是装饰）")
    rc2, j2 = run(build({"_test-nobranch.py": BAD_NO_BRANCH}))
    ck("② rc=3（FINDINGS，处置人=该件作者）", rc2 == 3, rc2)
    ck("② 点名 B3 且说明'只是自称'",
       any("B3" in p and "自称" in p for p in (j2.get("rows") or [{}])[0].get("problems") or []),
       (j2.get("rows") or [{}])[0].get("problems"))

    print("三阶 变异：把 subprocess.run 去掉（behavior 冒充 structure）⇒ 必须红")
    rc3, j3 = run(build({"_test-noproc.py": BAD_NO_SUBPROCESS}))
    ck("③ rc=3 且点名 B2（structure 冒充 behavior）",
       rc3 == 3 and any("B2" in p for p in (j3.get("rows") or [{}])[0].get("problems") or []),
       (rc3, (j3.get("rows") or [{}])[0].get("problems")))

    print("四阶 变异：退化探针 rc≠0（连'会红'都证不出来）⇒ 必须红")
    rc4, j4 = run(build({"_test-rc1.py": BAD_RC_NONZERO}))
    ck("④ rc=3 且点名 B4 的 rc 原因", rc4 == 3 and any("B4" in p for p in
                                                     (j4.get("rows") or [{}])[0].get("problems") or []),
       (rc4, (j4.get("rows") or [{}])[0].get("problems")))

    print("五阶 空目录（没有 behavior 件）⇒ 22 没测到，**不许报 0**（'没测到'≠'全过'）")
    rc5, _ = run(build({}))
    ck("⑤ rc=22", rc5 == 22, rc5)

    print("六阶 反例：structure 件不许被本件判红（本件只治 behavior 自称）")
    rc6, j6 = run(build({"_test-struct.py": GOOD.replace('STRENGTH = "behavior"', 'STRENGTH = "structure"')}))
    ck("⑥ structure 件不进分母 ⇒ rc=22（没有 behavior 可测）",
       rc6 == 22 and j6.get("strength_behavior_n") == 0, (rc6, j6.get("strength_behavior_n")))

    # ★★★ 退化自证（本件自己也必须过守门 —— 否则我就是给自己开例外）：
    #   把守卫换成"永远 rc=0 的空壳桩"，二阶那条 rc==3 必须红。
    if os.environ.get("DPTEST_DEGRADE"):
        _d = tempfile.mkdtemp(prefix="sdp-degrade-")
        _stub = os.path.join(_d, "stub-guard.py")
        with open(_stub, "w", encoding="utf-8") as _f:
            _f.write("import sys\nprint('{}')\nsys.exit(0)\n")
        _p = subprocess.run([sys.executable, _stub, "--path", build({"_test-nobranch.py": BAD_NO_BRANCH}),
                             "--json"], capture_output=True, text=True, timeout=120)
        _would_red = (_p.returncode != 3)
        print("[degrade] 退化=守卫换空壳桩（永远 rc=0）⇒ 二阶'删分支必须红'断言会红=%s" % _would_red)
        print("[degrade] 结论：本件的绿来自**真跑守卫**并读它的 rc，不是读它的源码")
        sys.exit(0 if _would_red else 1)

    print("\n强度=behavior（真起子进程跑守卫与被测件，真读 rc 与输出）")
    print("判据：✅ %d ❌ %d" % (OK, NG))
    return 0 if NG == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
