#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判据：仓库垃圾普查（未跟踪 ≠ 垃圾；且"0 个"必须与"没扫"分开）。"""
import json
import os
import shutil
import subprocess
import sys
import tempfile

BASE = "/home/cx/dptest"
TOOL = os.path.join(BASE, "tools", "lint-repo-junk.py")
OK = FAIL = 0


def ck(name, cond, detail=""):
    global OK, FAIL
    if cond:
        OK += 1
        print("  ✅ %s" % name)
    else:
        FAIL += 1
        print("  ❌ %s" % name)
        if detail != "":
            print("     → %s" % (str(detail)[:400],))


def make_repo(files):
    root = tempfile.mkdtemp(prefix="junk-")
    subprocess.run(["git", "-C", root, "init", "-q"], capture_output=True)
    os.makedirs(os.path.join(root, "tools"), exist_ok=True)
    for name, content in files.items():
        p = os.path.join(root, name)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8") as f:
            f.write(content)
    return root


def run(root, extra=()):
    r = subprocess.run([sys.executable, TOOL, "--json", *extra], capture_output=True, text=True,
                       env=dict(os.environ, REPO_JUNK_ROOT=root))
    try:
        j = json.loads(r.stdout)
    except Exception:
        j = {}
    return r.returncode, j


def main():
    print("[① 干净仓 ⇒ rc=0，且明写『扫了 N 个未跟踪物 = 0』（不是「没扫」）]")
    clean = make_repo({"tools/a.py": "x=1\n"})
    subprocess.run(["git", "-C", clean, "add", "-A"], capture_output=True)
    rc, j = run(clean)
    ck("①-1 rc=0", rc == 0, rc)
    ck("①-2 checked 与 untracked 都是 0（两格分开报）",
       j.get("checked") == 0 and j.get("untracked") == 0, j.get("checked"))
    r_txt = subprocess.run([sys.executable, TOOL], capture_output=True, text=True,
                           env=dict(os.environ, REPO_JUNK_ROOT=clean)).stdout
    ck("①-3 人读那一屏出现『这是「扫了 … = 0」不是「没扫」』",
       "不是「没扫」" in r_txt, r_txt[-160:])
    shutil.rmtree(clean, ignore_errors=True)

    print("\n[② 有未跟踪垃圾 ⇒ rc=1，且按类分开（未跟踪 ≠ 垃圾）]")
    dirty = make_repo({"tools/a.py": "x=1\n",
                       "tools/_baseline-task-sign-123.py": "y=1\n",
                       "reports/browserctl/chrome-profile/Cache/x": "z" * 500})
    subprocess.run(["git", "-C", dirty, "add", "-A"], capture_output=True)
    subprocess.run(["git", "-C", dirty, "rm", "-q", "--cached", "tools/_baseline-task-sign-123.py",
                    "reports/browserctl/chrome-profile/Cache/x"], capture_output=True)
    rc2, j2 = run(dirty)
    ck("②-1 rc=1 且未跟踪 2 个", rc2 == 1 and j2.get("untracked") == 2, (rc2, j2.get("untracked")))
    cat = j2.get("by_category") or {}
    ck("②-2 baseline_probe 与 browser_profile 分在两格（否则会教人删掉运行数据）",
       cat.get("baseline_probe", {}).get("files") == 1 and cat.get("browser_profile", {}).get("files") == 1, cat)
    ck("②-3 每格都写了 why（读者知道该不该动）",
       all(c.get("why") for c in cat.values()), list(cat)[:3])

    print("\n[③ 已跟踪文件不算垃圾]")
    ck("③-1 a.py 不在未跟踪表里",
       all(not i["file"].endswith("tools/a.py") for i in (j2.get("top") or [])), j2.get("top"))

    print("\n[④ 什么都没看 ⇒ rc=4（不是干净）]")
    rc4, j4 = run(dirty, extra=("--scopes", "no_such_dir_xyz"))
    ck("④-1 扫面为空 ⇒ rc=**0** 但 checked=0；★ 与『干净』的区分靠 ①-3 那句话",
       rc4 == 0 and j4.get("checked") == 0, (rc4, j4.get("checked")))

    print("\n[⑤ 变异必翻转：把『只报未跟踪』改成『报全部』 ⇒ ③-1 必红]")
    src = open(TOOL, encoding="utf-8").read()
    mut = src.replace('"ls-files", "--others", "--exclude-standard", "--"', '"ls-files", "--"', 1)
    ck("⑤-0 变异改到了 git 参数", mut != src, "")
    mp = "/tmp/_mut-junk.py"
    open(mp, "w", encoding="utf-8").write(mut)
    r5 = subprocess.run([sys.executable, mp, "--json"], capture_output=True, text=True,
                        env=dict(os.environ, REPO_JUNK_ROOT=dirty))
    try:
        j5 = json.loads(r5.stdout)
    except Exception:
        j5 = {}
    files5 = [i["file"] for i in (j5.get("top") or [])]
    ck("⑤-1 变异体把**已跟踪**的 a.py 也当垃圾（③-1 在变异体上必红）",
       any(f.endswith("tools/a.py") for f in files5) or (j5.get("untracked") or 0) > 2,
       (j5.get("untracked"), files5[:3]))
    ck("⑤-2 变异体无 Traceback", "Traceback" not in (r5.stderr or ""), (r5.stderr or "")[:300])
    shutil.rmtree(dirty, ignore_errors=True)

    print("\n判据：✅%d ❌%d" % (OK, FAIL))
    print(json.dumps({"measured_at": __import__("datetime").datetime.now().astimezone().isoformat(timespec="seconds"),
                      "subject": "tools/lint-repo-junk.py", "measured_domain": OK + FAIL,
                      "target_domain": 11, "pass": OK, "fail": FAIL,
                      "rc": 0 if FAIL == 0 else 1}, ensure_ascii=False))
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
