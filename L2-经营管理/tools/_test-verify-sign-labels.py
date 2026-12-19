#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判据：`--verify-sign` 的**每一签属性必须带标签**，且**各分支同形状**
（陈方弦 2026-11-29T04:32 §二）。

他的现场（TSK-DEL-0680，19 行）：`signed_hash` 是无标签数组，并与 `agreements` 行序在 4 段里**恰好同序**
（行 16–19 = [executor, dispatcher]）⇒
「一个数组恰好与被它描述的另一样东西同序，是最坏的巧合 —— 因为它会让下一个读者以为那个顺序是规格。」
★ 比"无标签数组"更狠一层：**无标签数组至少让人警惕；恰好同序的无标签数组让人不警惕 —— 它给出一个正确的读数，
  然后教人用错的方法读下一次。**

一阶 四个分支（无签 / 缺 hash / 失效 / 全齐）都要有 `signed_by_role`（dict：role/hash/present/is_current）
二阶 `signed_hash`（无标签数组）必须**已删除**，不许两套并存
三阶 变异：把构造器改回无标签数组 ⇒ 一阶的形状断言必须红（证明它不是恒真）
"""
import json
import os
import re
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = os.path.join(ROOT, "tools", "task-amend.py")
OK, NG = [], []
KEYS = {"role", "hash", "present", "is_current"}


def ck(n, c, d=""):
    (OK if c else NG).append(n)
    print(("  ✅ " if c else "  ❌ ") + n + (("  ← " + repr(d)) if d != "" else ""))


def run(tool, tid, reg):
    env = dict(os.environ, TASK_REGISTRY=reg)
    r = subprocess.run([sys.executable, tool, "--id", tid, "--verify-sign"],
                       capture_output=True, text=True, timeout=180, env=env)
    dec = json.JSONDecoder()
    txt = (r.stdout or "") + (r.stderr or "")
    for m in [x.start() for x in re.finditer(r"\n?\{\n?", txt)]:
        try:
            o, _ = dec.raw_decode(txt[m:])
            if isinstance(o, dict) and ("code" in o or "signed" in o):
                return r.returncode, o, txt
        except Exception:
            continue
    return r.returncode, {}, txt


def rows(h):
    base = {"status": "open", "ac": "x", "updated_ts": "2026-11-29T10:00:00+08:00"}
    return [
        dict(base, id="T-NONE", agreements=[]),
        dict(base, id="T-MISS", agreements=[{"role": "dispatcher", "by_session": "s1", "intent_hash": ""},
                                            {"role": "executor", "by_session": "s2", "intent_hash": h}]),
        dict(base, id="T-STALE", agreements=[{"role": "dispatcher", "by_session": "s1", "intent_hash": "deadbeef" * 8},
                                             {"role": "executor", "by_session": "s2", "intent_hash": h}]),
        dict(base, id="T-OK", agreements=[{"role": "dispatcher", "by_session": "s1", "intent_hash": h},
                                          {"role": "executor", "by_session": "s2", "intent_hash": h}]),
    ]


def main():
    print("准备夹具：先取 T-OK 的真 hash（用工具自己算，别手写）")
    h = "0" * 64
    tmpd = tempfile.mkdtemp(prefix="vs-lbl-")
    reg = os.path.join(tmpd, "reg.jsonl")
    with open(reg, "w", encoding="utf-8") as f:
        for r in rows(h):
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    try:
        rc, d, _ = run(TOOL, "T-OK", reg)
        h = str(d.get("intent_hash") or "")
        ck("工具自己算出了 intent_hash（64 hex）", bool(re.fullmatch(r"[0-9a-f]{64}", h)), h[:16])
        with open(reg, "w", encoding="utf-8") as f:
            for r in rows(h):
                f.write(json.dumps(r, ensure_ascii=False) + "\n")

        print("\n一阶 四分支都带标签（形状一致）")
        for tid, want in (("T-NONE", "UNJUDGEABLE:NO_SIGNATURE"), ("T-MISS", "UNJUDGEABLE:HASH_MISSING"),
                          ("T-STALE", "E_SIGN_STALE"), ("T-OK", "UNJUDGEABLE:NO_SIGNED_AT_SHA")):
            rc, d, txt = run(TOOL, tid, reg)
            bl = d.get("signed_by_role")
            ok_shape = isinstance(bl, list) and all(isinstance(x, dict) and set(x.keys()) == KEYS for x in bl)
            ck("%s：code=%s 且 signed_by_role 形状正确（n=%s）" % (tid, want, len(bl) if isinstance(bl, list) else "?"),
               d.get("code") == want and ok_shape, (d.get("code"), bl))

        print("\n二阶 无标签数组 `signed_hash` 已删除（不许两套并存）")
        rc, d, txt = run(TOOL, "T-STALE", reg)
        ck("payload 里没有 signed_hash 键", "signed_hash" not in d, sorted(d.keys()))
        ck("payload 里说明了删除理由（读者不会去找旧字段）",
           "无标签数组" in str(d.get("signed_hash_removed") or ""), d.get("signed_hash_removed"))

        print("\n三阶 变异：构造器改回无标签数组 ⇒ 一阶形状断言必须红")
        src = open(TOOL, encoding="utf-8").read()
        m = re.search(r"(        def _signed_by_role\(hh\):\n)((?:.*\n)*?)(\n        _SHAPE_NOTE)", src)
        ck("能定位到构造器", m is not None, "定位失败 ⇒ 本题无效")
        if m:
            mutant = src[:m.start(2)] + '            return [x.get("intent_hash") for x in ags]\n' + src[m.end(2):]
            mp = os.path.join(ROOT, "tools", "_mutant-signlabels-tmp.py")
            try:
                with open(mp, "w", encoding="utf-8") as f:
                    f.write(mutant)
                rc2, d2, _ = run(mp, "T-STALE", reg)
                bl2 = d2.get("signed_by_role")
                ck("变异体给的是字符串数组（形状断言必红）",
                   isinstance(bl2, list) and bl2 and all(isinstance(x, str) for x in bl2), bl2)
            finally:
                if os.path.exists(mp):
                    os.unlink(mp)
        print("\n判定：PASS=%d FAIL=%d" % (len(OK), len(NG)))
        return 0 if not NG else 1
    finally:
        for f in os.listdir(tmpd):
            os.unlink(os.path.join(tmpd, f))
        os.rmdir(tmpd)


if __name__ == "__main__":
    sys.exit(main())
