#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""claims.jsonl 的空 object 拒写判据（陈小九-VP 2026-11-29T03:42 §四 ①/②）。

★ 现象（VP 实测，我按 author/timestamp/payload.object 复算过）：
  payload 形态 597 行里 object 为空 **189 行（32%）**，subject 全 `version:`、predicate 全 `version`。
  它们与真 claim 同形（同 action / 同 namespace / 同 payload 结构）⇒ 下游（含小脑告警）无法区分。
★ VP 的判据：「抽出来的 object 为空时，判据必须红」——空 object 不是"没抽到"，
  是"抽到了位置但那里没有值"；这两件事处置不同。
★ 本件钉住：① 空 object ⇒ rc=64 且**一行都不写**；② 带 `incomplete: true` 的索引项可以写；
  ③ 非三元组（无 predicate，如纯文本 claim）不受影响 —— 否则这条判据会顺手禁掉半个别的东西。
"""
import json
import os
import subprocess
import sys
import tempfile

BASE = "/home/cx/dptest"
TOOL = os.path.join(BASE, "tools", "mem-claim.py")
PY_ = sys.executable
OK = FAIL = 0


def ck(name, cond, detail=""):
    global OK, FAIL
    if cond:
        OK += 1
        print("✅ %s%s" % (name, ("｜" + str(detail)) if detail else ""))
    else:
        FAIL += 1
        print("❌ %s｜%s" % (name, detail))


def run(store, payload):
    env = dict(os.environ, MEM_CLAIMS_PATH=store)
    r = subprocess.run([PY_, TOOL, "--clone", "t", "--author", "t", "--namespace", "ws",
                        "--action", "write", "--payload", json.dumps(payload, ensure_ascii=False),
                        "--signature", "s"], capture_output=True, text=True, env=env)
    return r.returncode, (r.stdout + r.stderr)


def nlines(p):
    try:
        return sum(1 for _ in open(p, encoding="utf-8"))
    except OSError:
        return 0


def main():
    d = tempfile.mkdtemp(prefix="emptyobj-")
    store = os.path.join(d, "claims.jsonl")
    rc, out = run(store, {"subject": "version:", "predicate": "version", "object": "", "source_line": 13})
    ck("① 空 object ⇒ rc=64（改入参，不是环境失败）", rc == 64, "rc=%d" % rc)
    ck("①-1 且**一行都没写**（『拒』必须等于『库里没有』）", nlines(store) == 0, "lines=%d" % nlines(store))
    ck("①-2 错误信息指名道姓（subject/predicate），不是只说『不合规』",
       ("version" in out and "object" in out), out.strip()[:80])

    rc2, out2 = run(store, {"predicate": "version", "object": "   "})
    ck("② 全空白 object 与空串同罪（不许用空格绕过）", rc2 == 64, "rc=%d" % rc2)

    rc3, _ = run(store, {"subject": "version:", "predicate": "version", "object": "", "incomplete": True})
    ck("③ 带 incomplete:true 的索引项可以写（VP ① 的另一半）", rc3 == 0 and nlines(store) == 1,
       "rc=%d lines=%d" % (rc3, nlines(store)))

    rc4, _ = run(store, {"subject": "version:0.33.2", "predicate": "version", "object": "0.33.2"})
    ck("④ 正常三元组照写", rc4 == 0 and nlines(store) == 2, "rc=%d lines=%d" % (rc4, nlines(store)))

    rc5, _ = run(store, {"text": "纯文本 claim，没有 predicate 也应当能写"})
    ck("⑤ 非三元组不受牵连（否则这条判据会禁掉半个别的东西）", rc5 == 0 and nlines(store) == 3,
       "rc=%d lines=%d" % (rc5, nlines(store)))
    print("##EMPTYOBJECT_DONE ok=%d bad=%d" % (OK, FAIL))
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
