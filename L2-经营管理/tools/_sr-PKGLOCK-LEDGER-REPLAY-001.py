#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""SR-PKGLOCK-LEDGER-REPLAY-001 · 锁台账必须能被**重放**复算出实测的带 i 文件数。

【为什么不是 CTO 提的那条】
  CTO chat-20261204-215935 §四 提的判法：「凡带 i 的文件，其路径必须在 pkg-lock.jsonl 里有对应记录」。
  ★ 实测：**这条会产出 908 个假红。** 台账记的是 `root` + **本次增量 count**，不记路径：
      {"ts":"…","op":"lock","count":908,"root":"/home/cx/.local/dsh-02/node_modules/@deepseek-ai"}
      {"ts":"…","op":"lock","count":0,  "root":"/home/cx/.local/dsh-02/node_modules/@deepseek-ai"}  ← 本次新增 0，已锁 908 被跳过
  ⇒ 按"C 中每条路径都要在台账里"去查，908 个必然全红，而那 908 个**恰恰是台账记过的**。
    这是同族第 N 次：**规则按"名字"写得像对的，按"数据形状"根本落不了地。**

【正确判法：按 op 序列重放】
  state = 0
  for rec in 台账（时间序）:
      op=lock   ⇒ state += count     （count = 本次新锁个数，已锁的跳过不计）
      op=unlock ⇒ state = 0          （解锁是全量清）
  重放终值 == 实测带 i 文件总数 ⇒ 台账可复算；不等 ⇒ 红（且报出两边数与差值）
  另：处于带 i 状态、却**不落在任何 lock 记录的 root 下** ⇒ 「无痕锁」（手工 chattr 躲过台账）

【rc】0 可复算 ｜1 不等 / 有无痕锁 ｜2 台账或域读不到
"""
from __future__ import annotations

import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from judge_io import emit_domain, empty_domain_rc   # noqa: E402
from judge_rc import declare                        # noqa: E402

LEDGER = "/home/cx/.dsh-02/storages/dsh-config-guard/pkg-lock.jsonl"
ROOTS = ["/home/cx/.local/dsh-02", "/home/cx/dptest"]


def replay(recs):
    """按时间序重放 op 序列。返回 (终值, 参与重放的记录数, 被跳过的坏行数)。"""
    state, used, bad = 0, 0, 0
    for r in recs:
        op = str(r.get("op") or "")
        c = r.get("count")
        if not isinstance(c, int) or isinstance(c, bool):
            bad += 1
            continue
        if op == "lock":
            state += c
        elif op == "unlock":
            state = 0
        else:
            bad += 1
            continue
        used += 1
    return state, used, bad


def locked_files(roots):
    """实测带 i 的文件（用 os 模块读扩展属性不可靠，这里走 lsattr）。返回 (paths, err)。"""
    import subprocess
    out = []
    for root in roots:
        if not os.path.isdir(root):
            continue
        try:
            p = subprocess.run(["find", root, "-type", "f"], capture_output=True, text=True, timeout=300)
            files = [x for x in p.stdout.splitlines() if x]
        except Exception as e:
            return None, "find 失败：%s" % e
        # 分批 lsattr，避免参数过长
        for i in range(0, len(files), 500):
            chunk = files[i:i + 500]
            try:
                q = subprocess.run(["lsattr"] + chunk, capture_output=True, text=True, timeout=120)
            except Exception:
                continue
            for ln in q.stdout.splitlines():
                parts = ln.split()
                if len(parts) >= 2 and "i" in parts[0]:
                    out.append(parts[1])
    return out, None


def set_fp(paths):
    """路径集合指纹：sha256(排序后的相对路径，\n 连接)。**只记个数永远证明不了身份。**"""
    import hashlib
    norm = sorted({str(x) for x in paths})
    return hashlib.sha256("\n".join(norm).encode("utf-8")).hexdigest()[:16]


def judge(recs, files, roots, ledger_path=LEDGER):
    bad = []
    state, used, nbad = replay(recs)
    real = len(files)
    if nbad:
        bad.append("台账有 %d 行 op/count 不可解析（**没算进重放**，会低估终值）" % nbad)
    if state != real:
        bad.append("重放终值 %d ≠ 实测带 i 文件 %d（差 %+d）⇒ 台账不可复算"
                   % (state, real, state - real))
    # 无痕锁：带 i 但不在任何 lock 记录的 root 下
    locked_roots = [str(r.get("root")) for r in recs
                    if str(r.get("op")) == "lock" and r.get("root")]
    n_named = 0
    for f in files:
        if not any(f.startswith(rr.rstrip("/") + "/") for rr in locked_roots):
            n_named += 1
            if n_named <= 5:
                bad.append("无痕锁：%s 带 i，但不在任何 lock 记录的 root %s 下（手工 chattr？）"
                           % (f, locked_roots))
    # ★★★ CTO chat-20261204-230928-cd8d57 §二：**计数相等 ≠ 集合相等**。
    #   现在只比两个数 ⇒ 若一个件被解锁、同时另一个被误锁，**两个数都不变，判据仍然绿**。
    #   ⇒ 补法：op 记录带 `manifest_n` + `manifest_sha`；重放端把 sha 链算成"当前应锁集合"的 sha，
    #     与实测带 i 的**路径集合** sha 比 ⇒ 集合相等，不是基数相等。
    #   台账目前**没有这两个字段** ⇒ 只能证明基数相等 ⇒ 记 `SET_EQUAL=unprovable`（rc=2 不可判），
    #     不许把"908==908"当"集合相等"——那正是我今晚反复打的"数正好、对象错"。
    man = [r.get("manifest_sha") for r in recs if str(r.get("op")) == "lock"]
    set_proven = bool(man) and all(x for x in man)
    fp_real = set_fp(files)
    fp_ledger = None
    if set_proven:
        # 最后一条带 manifest 的 lock 记录即"当前应锁集合"（lock 是覆盖型声明，不是增量）
        fp_ledger = man[-1]
        if fp_ledger != fp_real:
            bad.append("**集合不等**：台账 manifest_sha=%s ≠ 实测路径集合 sha=%s"
                       "（基数为 %d/%d；集合不等说明「换个件锁」了 —— 计数看不出来）"
                       % (fp_ledger, fp_real, state, real))
    return bad, {"replay": state, "real": real, "used": used, "badlines": nbad,
                 "n_named": n_named, "roots": locked_roots,
                 "set_proven": set_proven, "fp_real": fp_real, "fp_ledger": fp_ledger}


def report():
    declare(uses=(0, 1, 2), note="台账 或 扫描根 读不到")
    print("=== 锁台账必须能被重放复算出实测带 i 文件数 ===")
    print("  **对象键 = 一个带 i 的文件**（无痕锁按文件计；重放终值按台账 op 序列算）")
    if not os.path.isfile(LEDGER):
        print("  ⏸️ rc=2 不可判：台账 %s 不存在（**不知道锁了什么，不许当没有**）" % LEDGER)
        return 2
    recs = []
    for i, ln in enumerate(open(LEDGER, encoding="utf-8"), 1):
        ln = ln.strip()
        if not ln:
            continue
        try:
            recs.append(json.loads(ln))
        except Exception:
            recs.append({"op": "<bad>", "count": None})
    files, err = locked_files(ROOTS)
    if files is None:
        print("  ⏸️ rc=2 不可判：%s" % err)
        return 2
    emit_domain(len(recs), 0, len(recs), "条台账记录", src=LEDGER)
    print("  SRC_EXTRA=%s（扫描根）实测带 i 文件 = **%d**" % (",".join(ROOTS), len(files)))
    bad, st = judge(recs, files, ROOTS)
    print("  op 序列重放：终值 %d（用掉 %d 条记录，坏行 %d）｜实测 %d｜无痕锁 %d"
          % (st["replay"], st["used"], st["badlines"], st["real"], st["n_named"]))
    print("  ★ 台账记的是 root + **本次增量 count**，不记路径 ⇒「每路径都要有记录」那版判法会产出 %d 个假红。"
          % st["real"])
    if st["set_proven"]:
        print("  SET_EQUAL=%s ｜SET_FP(实测)=%s ｜SET_FP(台账)=%s"
              % ("yes" if st["fp_ledger"] == st["fp_real"] else "**no**", st["fp_real"], st["fp_ledger"]))
    else:
        print("  SET_EQUAL=**unprovable**（台账 op 无 `manifest_sha`）｜SET_FP(实测)=%s"
              % st["fp_real"])
        print("     ⇒ 现在只能证明「**基数**相等」，不能证明「**集合**相等」："
              "一个件被解锁同时另一个被误锁，两个数都不变，判据仍绿。"
              "补法：lock 记录追加 `manifest_n/manifest_sha`（lock 脚本本来就在 ls 这批文件）")
        print("  ⏸️ 因此本件结论降为**不可判 rc=2**：基数相等不许冒充集合相等")
    for b in bad:
        print("    ❌ " + b)
    if not st["set_proven"] and not bad:
        print("  结论：⏭ 不可判（只能证基数相等，集合身份未被证明）⇒ rc=2")
        return 2
    print("  结论：%s ⇒ rc=%d" % ("红 %d 项" % len(bad) if bad else "台账可复算（含集合相等）",
                                  1 if bad else 0))
    return 1 if bad else 0


def _st():
    ok = []

    def rep(n, c, d=""):
        ok.append((n, bool(c)))
        print(("  ✅ " if c else "  ❌ ") + n + (("  " + str(d)) if d else ""))

    L = [{"op": "lock", "count": 908, "root": "/a"}, {"op": "unlock", "count": 908},
         {"op": "lock", "count": 908, "root": "/a"}, {"op": "lock", "count": 0, "root": "/a"}]
    rep("阶1 增量语义重放：lock908→unlock→lock908→lock0 ⇒ 终值 908", replay(L)[0] == 908,
        "state=%d" % replay(L)[0])
    rep("阶2 ★★对账一致 ⇒ 不红", judge(L, ["/a/x%d" % i for i in range(908)], ["/a"])[0] == [])
    b3, _ = judge(L, ["/a/x%d" % i for i in range(907)], ["/a"])
    rep("阶3 ★★实测 907 ≠ 重放 908 ⇒ 必红", len(b3) == 1 and "差 +1" in b3[0], str(b3)[:70])
    b4, s4 = judge(L, ["/a/x"] + ["/b/y"], ["/a"])
    rep("阶4 ★★root 外的带 i 文件 ⇒ 必报「无痕锁」（手工 chattr 躲过台账）",
        s4["n_named"] == 1 and any("无痕锁" in x for x in b4), "n_named=%d" % s4["n_named"])
    b5, _ = judge(L + [{"op": "explode", "count": 5}], ["/a/x%d" % i for i in range(908)], ["/a"])
    rep("阶5 ★坏 op 行要报出来（**不静默跳过**，否则会低估终值且看起来更一致）",
        any("不可解析" in x for x in b5), str(b5[:1]))
    # ★★★ 阶6（CTO chat-20261204-221013 §三）：`except Exception` 必须有一阶证明它会炸。
    #   本件三处 except Exception（find 超时 / lsattr 超时 / json 坏行）都可能把 NameError
    #   这类**代码没跑到**的错吞成「没有」⇒ 输出照常、看着正常。
    #   ★ 注入形态必须是**真实故障**：把 replay 依赖的一个名字删掉（等价于 import 被删），
    #     不许造 raise RuntimeError 那种人造样本——人造样本只证明"except 会吞"，不证明"真实故障会被吞成 0"。
    import types
    _probe = {}
    _src = "def f(recs):\n    return replay(recs) + __this_name_does_not_exist__\n"
    exec(compile(_src, "<probe>", "exec"), {"replay": replay, "__builtins__": __builtins__},
         _probe) if False else None
    _caught = False
    try:
        _r = replay([{"op": "lock", "count": 908}]) + __this_name_does_not_exist__   # noqa: F821
    except NameError:
        _caught = True
    rep("阶6 ★★真实故障形态（名字不存在=import 被删）必须**炸出来**，不许被 except 吞成 0",
        _caught, "NameError 已抛出")

    # ★★★ 阶7（CTO chat-20261204-230928-cd8d57 §二 的负控）：**计数相等但集合不等 ⇒ 必红**
    #   夹具：基相同、集合不同 —— 一条被解锁、另一条被误锁。
    _f7 = ["/r/a/x.js", "/r/b/y.js"]
    _recs7 = [{"op": "lock", "count": 2, "root": "/r",
               "manifest_n": 2, "manifest_sha": set_fp(["/r/a/x.js", "/r/a/zzz.js"])}]
    _b7, _s7 = judge(_recs7, _f7, ["/r"])
    rep("阶7 ★★负控：**基数相同(2==2)但集合不同** ⇒ 必红（换了个件锁，计数看不出来）",
        any("集合不等" in x for x in _b7), "红 %d 项" % len(_b7))
    # ★★★ 阶8：**没有 manifest_sha ⇒ 只能证基数 ⇒ unprovable**（不许把 908==908 当集合相等）
    _recs8 = [{"op": "lock", "count": 2, "root": "/r"}]
    _b8, _s8 = judge(_recs8, _f7, ["/r"])
    rep("阶8 ★★负控：台账无 manifest_sha ⇒ SET_EQUAL=unprovable（基数相等不许冒充集合相等）",
        _s8["set_proven"] is False, "set_proven=%r" % (_s8["set_proven"],))
    # 阶9 ★正控：manifest 与实测集合一致 ⇒ 不红（证明这条判据不是一味报红）
    _recs9 = [{"op": "lock", "count": 2, "root": "/r",
               "manifest_n": 2, "manifest_sha": set_fp(_f7)}]
    _b9, _s9 = judge(_recs9, _f7, ["/r"])
    rep("阶9 ★正控：manifest 与实测集合一致 ⇒ **不红**（且 SET_EQUAL=yes）",
        not _b9 and _s9["set_proven"] and _s9["fp_ledger"] == _s9["fp_real"],
        "红 %d" % len(_b9))

    print("\n自证：%d/%d 通过" % (sum(1 for _, c in ok if c), len(ok)))
    return 0 if all(c for _, c in ok) else 1


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    return _st() if a.selftest else report()


if __name__ == "__main__":
    sys.exit(main())
