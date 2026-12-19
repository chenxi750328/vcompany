#!/usr/bin/env python3
"""判据件：自测绿 ≠ 码表对（陈方弦 2026-11-29T18:23 §三）

## 为什么要这件
```
ARCH 的判据：「自测绿」与「他测绿」必须分开报，不许合成一句"码表 OK"。
  · `rc-codebook.py --selftest` = **自测**（码表 vs 自己）⇒ 只能发现内部矛盾
  · `rc-codebook-check.py`      = **他测**（码表 vs 源码实际出口）
★ 但更狠的一层是我实测出来的：**他测原来也只量一个方向** ——
  它量「源码里的码 → 码表」（unregistered），不量「码表里的码 → 源码」。
  于是"码表里塞一条从不存在的码"这种错，**两把尺子都抓不到**（两侧证据缺一侧，§9.374）。
本件用**同一个变异体**同时验这两件事：
  ①变异体在 selftest 下仍绿（证明自测抓不到）②同一变异体在 check 下必须报假声明（证明他测抓得到）
```
"""

# 强度：behavior —— 真起子进程跑两个工具、真读 rc 与 payload（不是读源码字符串）
STRENGTH = "behavior"
import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
CB = os.path.join(HERE, "rc-codebook.py")
CHECK = os.path.join(HERE, "rc-codebook-check.py")
OK = NG = 0


def ck(name, cond, detail=""):
    global OK, NG
    if cond:
        OK += 1
        print("  ✅", name)
    else:
        NG += 1
        print("  ❌", name, "｜", str(detail)[:260])

def farm(mutate_codebook=None):
    """造一个与 tools/ 同构的目录：全符号链接，只有 rc-codebook.py 可换成变异体。

    为什么不能只拷两个文件：check 件按 `TOOLS = dirname(__file__)` 去找同名源码件，
    少了它们会得到「ast 读不出」，而**读不出与合规同形** —— 那就成了假绿。
    """
    d = tempfile.mkdtemp(prefix="cbmut-")
    for name in os.listdir(HERE):
        src = os.path.join(HERE, name)
        if os.path.isfile(src) and name.endswith(".py"):
            os.symlink(src, os.path.join(d, name))
    if mutate_codebook:
        os.unlink(os.path.join(d, "rc-codebook.py"))
        with open(os.path.join(d, "rc-codebook.py"), "w", encoding="utf-8") as f:
            f.write(mutate_codebook)
    return d


def run(path, args=()):
    r = subprocess.run([sys.executable, path] + list(args), capture_output=True, text=True, timeout=300)
    return r.returncode, (r.stdout or "") + (r.stderr or "")


def main():
    print("一阶 真件：自测绿且**自报是自测**（不许把自己当成'码表对'）")
    rc1, out1 = run(CB, ["--selftest"])
    ck("①-a 真件 selftest rc=0", rc1 == 0, rc1)
    ck("①-b 输出自报 judge_by=自测，并明说'不证明码表内容正确'",
       "judge_by=**自测**" in out1 and "不证明码表内容正确" in out1, out1[-200:])

    print("二阶 真件：他测的反向判据不误伤（假声明必须为空，有理由的缺席要带理由）")
    rc2, out2 = run(CHECK)
    d2 = json.loads(out2[out2.index("{"):])
    ck("②-a 真件 假声明 = 0 条", d2["declared_not_emitted"]["n"] == 0, d2["declared_not_emitted"])
    ck("②-b 有理由的缺席带 why（5/6 方言·待收编、128 external(git)）",
       {i["code"] for i in d2["declared_not_emitted"]["excused"]} >= {128}
       and all(i["why"] for i in d2["declared_not_emitted"]["excused"]),
       d2["declared_not_emitted"]["excused"])

    print("三阶 变异体：码表里塞一条内部完全自洽的假码 99（从未在任何源码出现）")
    src = open(CB, encoding="utf-8").read()
    mut = src.replace("CODES = {",
                      'CODES = {\n    99: {"name": "E_FAKE_CODE_FOR_TEST", "handled_by": "env",\n'
                      '         "owner": "运维", "scope": "env", "meaning": "变异体：没有源码发这个码"},\n', 1)
    assert mut != src, "变异替换串失效：判据改了而变异体没改 ⇒ 这条断言没有牙"
    d = farm(mut)
    try:
        rc3, out3 = run(os.path.join(d, "rc-codebook.py"), ["--selftest"])
        ck("③-a ★自测对变异体**仍然绿**（这就是'自测抓不到内容错'的实证，不是推断）",
           rc3 == 0 and "bad=0" in out3, rc3)
        rc4, out4 = run(os.path.join(d, "rc-codebook-check.py"))
        d4 = json.loads(out4[out4.index("{"):])
        ck("③-b ★他测（补了反向后）抓到假码 99",
           99 in d4["declared_not_emitted"]["codes"], d4["declared_not_emitted"])
        ck("③-c 且它真的影响 rc（不是只写在载荷里给人读）",
           d4["declared_not_emitted"]["affects_rc"] is True, d4["declared_not_emitted"])
    finally:
        shutil.rmtree(d, ignore_errors=True)

    print("四阶 反例：假码若声明了'不由我们发'的理由 ⇒ 只列不判（缺席必须带理由，不是一律红）")
    mut2 = src.replace("CODES = {",
                       'CODES = {\n    98: {"name": "E_EXTERNAL_FOR_TEST", "emitted_by": "external(test)",\n'
                       '         "handled_by": "env", "owner": "运维", "scope": "env", "meaning": "外部码"},\n', 1)
    assert mut2 != src, "变异替换串失效（四阶）"
    d2b = farm(mut2)
    try:
        _, out5 = run(os.path.join(d2b, "rc-codebook-check.py"))
        d5 = json.loads(out5[out5.index("{"):])
        ck("④ 有理由的假码 98 进 excused，不进假声明",
           98 not in d5["declared_not_emitted"]["codes"]
           and 98 in {i["code"] for i in d5["declared_not_emitted"]["excused"]},
           d5["declared_not_emitted"])
    finally:
        shutil.rmtree(d2b, ignore_errors=True)

    # ★ 退化自证：把"他测"换成空壳桩（永远不报假声明）⇒ ③-b 必须红
    print("七阶 owner_scope：借用者必须数出名单，族名 owner 不许造出假借用者")
    import json as _j2
    import subprocess as _sp3
    _r2 = _sp3.run([sys.executable, os.path.join(HERE, "rc-codebook-check.py"), "--json"],
                   capture_output=True, text=True, timeout=300)
    _d2 = _j2.loads(_r2.stdout[_r2.stdout.index("{"):])
    _os = ((_d2.get("meaning_pairs") or {}).get("owner_scope") or {})
    _e20 = _os.get("20") or {}
    ck("⑨ 20 是文件型 owner 且借用者 ≥2（实测 35）",
       _e20.get("owner_kind") == "file" and (_e20.get("borrowers_n") or 0) >= 2, _e20.get("borrowers_n"))
    ck("⑩ 20 判为不可判（judgeable=False）—— 与码表声明一致",
       _e20.get("judgeable") is False, _e20.get("judgeable"))
    _fam = [k for k, v in _os.items() if v.get("owner_kind") == "family"]
    ck("⑪ 族名 owner 的码 borrowers 记 None（不造假借用者）",
       all(_os[k].get("borrowers_n") is None for k in _fam), [(k, _os[k].get("borrowers_n")) for k in _fam])

    if os.environ.get("DPTEST_DEGRADE"):
        stub = os.path.join(tempfile.mkdtemp(prefix="cbdeg-"), "stub-check.py")
        with open(stub, "w", encoding="utf-8") as f:
            f.write("import json,sys\nprint(json.dumps({'rc':0,'declared_not_emitted':"
                    "{'codes':[],'n':0,'excused':[],'affects_rc':False}}))\nsys.exit(0)\n")
        _r = subprocess.run([sys.executable, stub], capture_output=True, text=True, timeout=60)
        _d = json.loads(_r.stdout)
        _would_red = (99 not in _d["declared_not_emitted"]["codes"])
        print("[degrade] 退化=他测换空壳桩（永远报无假声明）⇒ ③-b'抓到假码 99'断言会红=%s" % _would_red)
        print("[degrade] 结论：本件的绿来自**真跑他测**并读它的 payload，不是读它的源码")
        return 0 if _would_red else 1

    print("\n强度=behavior（真起子进程跑两个工具、真读 rc 与 payload）")
    print("判据：✅ %d ❌ %d" % (OK, NG))
    return 0 if NG == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
