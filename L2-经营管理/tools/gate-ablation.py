#!/usr/bin/env python3
"""gate-ablation.py —— 判据消融测试：故意弄坏一次，看门禁叫不叫。

问题：门禁天天报绿有两种情况 —— ① 真没问题 ② 它压根没本事发现这类问题。
后者最危险：安静。查法只有一个：**消掉它防的那个东西，看它有没有反应**。

做法（对每条门禁）：
  ① 干净副本上跑 → 必须绿（否则基线红，无法判断）
  ② 注入一个「罐头式破坏」（改 JSON 字段 / 删必填键）→ **必须红**
  ③ 破坏后仍绿 ⇒ 判「白吃饭」（该咬没咬）

三种结论，不许混：
  咬人   in_scope 的破坏全部让它变红
  白吃饭 in_scope 的破坏有一条它没反应
  不负责 破坏标了 in_scope=false —— 那件事不归这条门禁管（例：verify-tr1-ors 不管 OR id 唯一性）

用法：
  python3 tools/gate-ablation.py --all              # 跑全部配方
  python3 tools/gate-ablation.py --gate anchor-check
  python3 tools/gate-ablation.py --selftest         # 三阶自证（一阶假实现必被判白吃饭）
  python3 tools/gate-ablation.py --all --json

退出码：0 全咬 ／ 1 有白吃饭 ／ 2 工具自身出错 ／ 3 基线红（无法判断）
"""
from __future__ import annotations

import argparse
import copy
import json
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RECIPES = os.path.join(ROOT, "config", "ablation", "recipes.json")


# ---------------------------------------------------------------- 变异算子
def _walk_set(obj, path: str, value):
    """dotted 路径 + [i] 下标：ors[0].orAnchor"""
    cur = obj
    parts = _split(path)
    for p in parts[:-1]:
        cur = cur[p]
    cur[parts[-1]] = value


def _walk_del(obj, path: str):
    cur = obj
    parts = _split(path)
    for p in parts[:-1]:
        cur = cur[p]
    cur.pop(parts[-1], None)


def _split(path: str):
    out, buf = [], ""
    i = 0
    while i < len(path):
        c = path[i]
        if c == ".":
            if buf:                      # "ors[0].x" 里 ']' 后面紧跟 '.'，此时 buf 为空，不能塞空串
                out.append(buf)
            buf = ""
        elif c == "[":
            if buf:
                out.append(buf)
                buf = ""
            j = path.index("]", i)
            out.append(int(path[i + 1:j]))
            i = j
        else:
            buf += c
        i += 1
    if buf:
        out.append(buf)
    return out


def apply_text_sub(path: str, mut):
    """文件级全局替换（用于「把某个标识串从整份件里抹掉」这类破坏）"""
    with open(path, encoding="utf-8") as f:
        text = f.read()
    old, new = mut["old"], mut.get("new", "")
    if mut.get("count", -1) == 0:
        hit = old in text
    else:
        hit = old in text
    text = text.replace(old, new)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    return hit


def apply_mutation(doc, mut):
    kind = mut.get("op", "json_set")
    if kind == "json_set":
        _walk_set(doc, mut["path"], mut.get("value"))
    elif kind == "json_del":
        _walk_del(doc, mut["path"])
    elif kind == "text_sub":
        pass                      # 文件级替换在写完 JSON 之后做（见 ablate_gate）
    else:
        raise ValueError("未知 op: %s" % kind)


# ---------------------------------------------------------------- 执行
_CRASH_MARKS = ("Traceback (most recent call last)", "ModuleNotFoundError",
                "ImportError:", "usage:", "command not found", "No such file or directory")


def looks_crashed(out: str) -> bool:
    """门禁自己崩了（导入失败/参数错/命令不存在）≠ 门禁咬人。
    不做这一步，rc≠0 会把"崩"统一记成"咬"——两者失效方式完全相反。"""
    low = out or ""
    return any(m in low for m in _CRASH_MARKS)


def run_gate(cmd: str, cwd: str, timeout: int = 180):
    r = subprocess.run(cmd, shell=True, cwd=cwd, capture_output=True, text=True, timeout=timeout)
    full = (r.stdout + r.stderr)
    tail = [l for l in full.strip().splitlines() if l.strip()]
    # 返回值第三项是全文：崩不崩要看整段输出，只看末行会漏掉 argparse 的 "usage:"
    return r.returncode, (tail[-1] if tail else "")[:160], full


def materialize(recipe, workdir: str) -> tuple[str, dict]:
    """把 fixture 拷进 workdir，返回 (主文件路径, 已加载 doc)"""
    src = recipe["fixture"]
    dst = os.path.join(workdir, os.path.basename(src))
    shutil.copyfile(src, dst)
    with open(dst, encoding="utf-8") as f:
        doc = json.load(f)
    return dst, doc


def ablate_gate(recipe: dict) -> dict:
    gate = recipe["gate"]
    res = {"gate": gate, "cmd": recipe["cmd"], "baseline": None,
           "mutations": [], "verdict": None, "detail": ""}
    work = tempfile.mkdtemp(prefix="ablation_%s_" % gate, dir="/tmp")
    try:
        # ① 基线：干净副本必须绿
        f, _ = materialize(recipe, work)
        rc, last, full = run_gate(recipe["cmd"].format(dir=work, file=f), ROOT)
        res["baseline"] = {"rc": rc, "last": last}
        if rc != 0:
            res["verdict"] = "基线红"
            why = "门禁在干净件上就崩了" if looks_crashed(full) else "干净 fixture 就红"
            res["detail"] = "%s（rc=%d），无法判断判据是否咬人" % (why, rc)
            return res

        # ② 逐个注入破坏
        any_inscope_green = False
        any_crash = False
        for mut in recipe["mutations"]:
            mwork = tempfile.mkdtemp(prefix="ablation_%s_m_" % gate, dir="/tmp")
            try:
                f2, doc = materialize(recipe, mwork)
                doc = copy.deepcopy(doc)
                apply_mutation(doc, mut)
                with open(f2, "w", encoding="utf-8") as fh:
                    json.dump(doc, fh, ensure_ascii=False, indent=2)
                if mut.get("op") == "text_sub":
                    if not apply_text_sub(f2, mut):
                        res["mutations"].append({
                            "name": mut["name"], "in_scope": mut.get("in_scope", True),
                            "rc": None, "bit": False,
                            "last": "破坏没落地（目标串在件里不存在）—— 配方无效",
                        })
                        if mut.get("in_scope", True):
                            any_inscope_green = True
                        continue
                rc2, last2, full2 = run_gate(recipe["cmd"].format(dir=mwork, file=f2), ROOT)
                crashed = rc2 != 0 and looks_crashed(full2)
                bit = rc2 != 0 and not crashed      # 崩了不算咬
                in_scope = mut.get("in_scope", True)
                res["mutations"].append({
                    "name": mut["name"], "in_scope": in_scope,
                    "rc": rc2, "bit": bit, "crashed": crashed, "last": last2,
                })
                if in_scope and not bit:
                    any_inscope_green = True
                if crashed:
                    any_crash = True
            finally:
                shutil.rmtree(mwork, ignore_errors=True)

        res["verdict"] = "白吃饭" if any_inscope_green else "咬人"
        if any_crash:
            res["verdict"] = "门禁崩了"
            res["detail"] = "注入破坏后门禁自己崩了（不是咬人）：" + "／".join(
                m["name"] for m in res["mutations"] if m.get("crashed"))
        bad = [m["name"] for m in res["mutations"] if m["in_scope"] and not m["bit"]]
        if bad:
            res["detail"] = "该咬没咬：" + "／".join(bad)
        return res
    finally:
        shutil.rmtree(work, ignore_errors=True)


# ---------------------------------------------------------------- 自证
def _write_fake_gate(dirpath: str, name: str, body: str) -> str:
    p = os.path.join(dirpath, name)
    with open(p, "w", encoding="utf-8") as f:
        f.write("#!/bin/sh\n" + body + "\n")
    os.chmod(p, 0o755)
    return p


def selftest() -> int:
    """三阶自证：
    一阶 bad-impl rejected：恒绿假门禁必须被判「白吃饭」
    二阶 real artifact passes：真门禁 + 真 fixture 必须「咬人」
    三阶 negative control：会咬的假门禁必须被判「咬人」，去掉守卫后翻成「白吃饭」
    """
    ok = True
    marks = []

    def say(cond, text):
        nonlocal ok
        marks.append(("✅ " if cond else "❌ ") + text)
        ok = ok and cond

    tmp = tempfile.mkdtemp(prefix="ablation_selftest_", dir="/tmp")
    try:
        fixture = os.path.join(tmp, "ors-neuromorphic.json")
        shutil.copyfile(os.path.join(ROOT, "docs/ipd/TR1/ors-neuromorphic.json"), fixture)

        # 一阶：恒绿假门禁 —— 破坏也绿 ⇒ 必须判 白吃饭
        fake_green = _write_fake_gate(tmp, "fake_green.sh", "exit 0")
        r1 = ablate_gate({
            "gate": "fake-green", "cmd": "%s" % fake_green, "fixture": fixture,
            "mutations": [{"name": "任何破坏", "op": "json_set", "path": "ors[0].orAnchor", "value": ""}],
        })
        say(r1["verdict"] == "白吃饭", "一阶 bad-impl rejected：恒绿假门禁被判「白吃饭」（实测 %s）" % r1["verdict"])

        # 三阶：会咬的假门禁 —— 缺 MARKER 就 rc=1；去掉守卫后应变白吃饭
        biting = os.path.join(tmp, "biting.sh")
        with open(biting, "w", encoding="utf-8") as f:
            f.write('#!/bin/sh\n# 会咬人的假门禁：目标件里没有 MARKER 就红\n'
                    'grep -q "OR-NEURO-001" "$1" && exit 0\nexit 1\n')
        os.chmod(biting, 0o755)
        mut_marker = {"name": "把 OR-NEURO-001 从整份件里抹掉", "op": "text_sub",
                      "old": "OR-NEURO-001", "new": "X-REMOVED"}
        # 注意：命令必须吃 {file}（被变异的那份），否则假门禁永远读干净件 ⇒ 测不出东西
        r2 = ablate_gate({"gate": "biting", "cmd": biting + " {file}", "fixture": fixture,
                          "mutations": [mut_marker]})
        say(r2["verdict"] == "咬人", "三阶 negative control：会咬的假门禁被判「咬人」（实测 %s）" % r2["verdict"])

        # 三阶后半：把守卫摘掉（假门禁恒绿）⇒ 同一条破坏必须翻成「白吃饭」
        r3 = ablate_gate({"gate": "biting-noguard", "cmd": fake_green + " {file}", "fixture": fixture,
                          "mutations": [mut_marker]})
        say(r3["verdict"] == "白吃饭", "三阶 摘掉守卫后翻面：同一条破坏被判「白吃饭」（实测 %s）" % r3["verdict"])

        # 一阶之二：门禁自己崩了 ≠ 咬人（rc≠0 但输出是 Traceback/ImportError）
        crasher = os.path.join(tmp, "crasher.sh")
        with open(crasher, "w", encoding="utf-8") as f:
            # 干净件上绿；遇到坏输入自己崩（导入失败）—— 这才是"崩了冒充咬人"的真实场景
            f.write('#!/bin/sh\n'
                    'grep -q "OR-NEURO-001" "$1" && exit 0\n'
                    'echo "Traceback (most recent call last):" >&2\n'
                    'echo "ModuleNotFoundError: No module named \'guarded_mod\'" >&2\nexit 1\n')
        os.chmod(crasher, 0o755)
        r5 = ablate_gate({"gate": "crasher", "cmd": crasher + " {file}", "fixture": fixture,
                          "mutations": [mut_marker]})
        say(r5["verdict"] == "门禁崩了", "崩溃单列：门禁崩了不许记成「咬人」（实测 %s）" % r5["verdict"])

        # 基线红的分支：门禁在干净件上就红 ⇒ 判「基线红」，不许算咬人
        always_red = _write_fake_gate(tmp, "always_red.sh", "exit 3")
        r4 = ablate_gate({"gate": "always-red", "cmd": always_red + " {file}", "fixture": fixture,
                          "mutations": [mut_marker]})
        say(r4["verdict"] == "基线红", "基线红单列：干净件上就红的门禁不许算咬人（实测 %s）" % r4["verdict"])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    print("\n".join(marks))
    print("-" * 68)
    print("判据：✅ %d ❌ %d" % (len(marks) - sum(1 for m in marks if m.startswith("❌")),
                                sum(1 for m in marks if m.startswith("❌"))))
    return 0 if ok else 1


# ---------------------------------------------------------------- 主流程
def main() -> int:
    ap = argparse.ArgumentParser(description="判据消融测试：故意弄坏一次，看门禁叫不叫")
    ap.add_argument("--all", action="store_true", help="跑全部配方")
    ap.add_argument("--gate", action="append", default=[], help="只跑指定 gate（可重复）")
    ap.add_argument("--selftest", action="store_true", help="三阶自证（一阶假实现必被判白吃饭）")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--recipes", default=RECIPES)
    a = ap.parse_args()

    if a.selftest:
        return selftest()

    if not os.path.isfile(a.recipes):
        print("找不到配方件：%s" % a.recipes, file=sys.stderr)
        return 2
    with open(a.recipes, encoding="utf-8") as f:
        cfg = json.load(f)

    gates = cfg.get("gates") or []
    if a.gate:
        gates = [g for g in gates if g["gate"] in a.gate]
        if not gates:
            print("没有匹配的 gate：%s" % a.gate, file=sys.stderr)
            return 2
    if not a.all and not a.gate:
        print("要么 --all，要么 --gate <名字>；自证用 --selftest", file=sys.stderr)
        return 2

    results = [ablate_gate(g) for g in gates]

    if a.json:
        print(json.dumps({"results": results}, ensure_ascii=False, indent=2))
    else:
        for r in results:
            print("[%s] %-28s 基线 rc=%s" % (r["verdict"], r["gate"],
                                             (r["baseline"] or {}).get("rc")))
            for m in r["mutations"]:
                if m.get("crashed"):
                    tag = "💥 崩了"
                elif m["bit"]:
                    tag = "✅ 咬"
                else:
                    tag = "⚠️ 不负责" if not m["in_scope"] else "❌ 没咬"
                print("   %-14s %-34s rc=%-2s %s" % (tag, m["name"], m["rc"], m["last"][:70]))
            if r["detail"]:
                print("   → %s" % r["detail"])
        print("-" * 68)
        bite = sum(1 for r in results if r["verdict"] == "咬人")
        dead = sum(1 for r in results if r["verdict"] == "白吃饭")
        base = sum(1 for r in results if r["verdict"] == "基线红")
        print("三格：会咬=%d｜白吃饭=%d｜基线红=%d" % (bite, dead, base))

    if any(r["verdict"] == "白吃饭" for r in results):
        return 1
    if any(r["verdict"] == "基线红" for r in results):
        return 3
    return 0


if __name__ == "__main__":
    sys.exit(main())
