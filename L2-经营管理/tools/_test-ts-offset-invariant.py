#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判据：**判据依赖的写入端不变量必须被断言** —— `t < boundary` 是字符串比较，
只有在 offset ⊆ {naive, +08:00} 时才等价于时序（陈方瑟 2026-11-29T04:46 §二）。

她的反例形状：`2026-11-26T20:00:00-05:00` 实为 11-27T09:00+08（**界后**），
字符串比较 `"2026-11-26T20:00:00-05:00" < "2026-11-27T00:29:37+08:00"` ⇒ True ⇒ 判成 **legacy**
⇒ 一行**界后缺 sid** 被数进"界前遗留"，**不报错、不警告**。

一阶 夹具里放一行 `-05:00` ⇒ `ts_offset_unsupported.code == E_TS_OFFSET_UNSUPPORTED` 且 n>=1
二阶 同一夹具在变异体（去掉断言）里 ⇒ code=None 且该行被静默归入 legacy（证明一阶不是恒真）
三阶 `+0800`（无冒号）**不许**被判成不支持（它与 `+08:00` 是同一个偏移；混排时字典序仍等价）
"""
import json
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = os.path.join(ROOT, "tools", "ledger-merge-check.py")
FIX = os.path.join(ROOT, "tools", "_fixture-ts-offset-tmp.jsonl")
OK, NG = [], []


def ck(n, c, d=""):
    (OK if c else NG).append(n)
    print(("  ✅ " if c else "  ❌ ") + n + (("  ← " + repr(d)) if d != "" else ""))


def payload(out):
    """⚠ 不能用 `json.loads(out[i:])`：stdout 的 payload 后面还接着 **stderr 的文本**，
    于是每个候选都因为"尾部有垃圾"而失败 ⇒ 返回 {} ⇒ 三条断言全红，**红因与 offset 断言无关**。
    用 raw_decode 只解第一个对象（我今晚第二次犯"断言指错路"）。"""
    dec = json.JSONDecoder()
    for m in reversed([x.start() for x in re.finditer(r"\n?\{\n", out)]):
        try:
            obj, _ = dec.raw_decode(out[m:])
            if isinstance(obj, dict) and "exempt" in obj:
                return obj
        except Exception:
            continue
    return {}


def run(tool):
    r = subprocess.run([sys.executable, tool, "--registry", FIX, "--all"],
                       capture_output=True, text=True, timeout=300)
    return r.returncode, payload((r.stdout or "") + (r.stderr or ""))


def main():
    rows = [
        {"id": "TSK-FIX-OFF-BAD", "status": "open", "updated_ts": "2026-11-26T20:00:00-05:00",
         "change_history": [{"action": "note", "ts": "2026-11-26T20:00:00-05:00"}]},
        {"id": "TSK-FIX-OFF-NOCOLON", "status": "open", "updated_ts": "2026-11-29T10:00:00+0800",
         "change_history": [{"action": "note", "ts": "2026-11-29T10:00:00+0800"}]},
        {"id": "TSK-FIX-OFF-NAIVE", "status": "open", "updated_ts": "2026-11-29T10:00:00",
         "change_history": [{"action": "note", "ts": "2026-11-29T10:00:00"}]},
    ]
    with open(FIX, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    try:
        print("一阶 夹具含 -05:00 ⇒ 必须报 E_TS_OFFSET_UNSUPPORTED")
        rc, d = run(TOOL)
        ex = (d.get("exempt") or {})
        uns = ex.get("ts_offset_unsupported") or {}
        ck("code == E_TS_OFFSET_UNSUPPORTED", uns.get("code") == "E_TS_OFFSET_UNSUPPORTED", uns.get("code"))
        ck("n >= 1 且样本点名 -05:00 那一行", (uns.get("n") or 0) >= 1 and "TSK-FIX-OFF-BAD" in (uns.get("sample") or []),
           (uns.get("n"), uns.get("sample")))
        ck("counts_untrusted=True（拒绝出结论，而不是给一个错的数）", uns.get("counts_untrusted") is True,
           uns.get("counts_untrusted"))
        ck("global_warnings 里也有一条（不能只埋在 payload 深处）",
           any(w.get("kind") == "ts_offset_unsupported" for w in (d.get("global_warnings") or [])),
           [w.get("kind") for w in (d.get("global_warnings") or [])][:4])

        print("\n三阶 +0800（无冒号）不许被判成不支持")
        ck("+0800 不在 sample 里", "TSK-FIX-OFF-NOCOLON" not in (uns.get("sample") or []), uns.get("sample"))
        kinds = ex.get("ts_offset_kinds") or {}
        ck("kinds 里能看见 +0800 与 (naive) 两档", "+0800" in kinds and "(naive)" in kinds, kinds)

        print("\n二阶 变异：去掉断言 ⇒ 该行静默归入 legacy（证明一阶不是恒真）")
        src = open(TOOL, encoding="utf-8").read()
        mutant = src.replace("                if _offset_min(_t) not in _OFF_OK_MIN:\n"
                             "                    _off_bad.append({\"id\": _tid, \"ts\": _t, \"offset\": _off})",
                             "                if False:  # MUTANT：不判 offset\n"
                             "                    _off_bad.append({\"id\": _tid, \"ts\": _t, \"offset\": _off})")
        ck("变异落在被断言的那条路上", mutant != src, "替换未生效 ⇒ 本题无效")
        mp = os.path.join(ROOT, "tools", "_mutant-tsoffset-tmp.py")
        try:
            open(mp, "w", encoding="utf-8").write(mutant)
            rc2, d2 = run(mp)
            uns2 = (d2.get("exempt") or {}).get("ts_offset_unsupported") or {}
            ck("变异体不再报不支持（code=None）", uns2.get("code") is None, uns2.get("code"))
            ck("变异体把界后行静默数进 legacy（n=0 且没人喊）",
               (uns2.get("n") or 0) == 0, uns2.get("n"))
        finally:
            if os.path.exists(mp):
                os.unlink(mp)
        print("\n判定：PASS=%d FAIL=%d" % (len(OK), len(NG)))
        return 0 if not NG else 1
    finally:
        if os.path.exists(FIX):
            os.unlink(FIX)


if __name__ == "__main__":
    sys.exit(main())
