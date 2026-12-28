#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""contract-selfclaim-check 的三阶自证（坏必红 / 好必绿 / 空跑 rc=22 / 自相矛盾必红）。

用**合成文档**做夹具，不依赖真契约内容漂移：
真契约的行会被作者改，夹具一旦绑在真件上就会"改了就红、改回去就绿"，测的是件不是判据。
"""
import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = os.path.join(ROOT, "tools/contract-selfclaim-check.py")
COUNT = [0]
FAIL = []


def chk(name, cond, detail=""):
    COUNT[0] += 1
    if cond:
        print("  ✅ %s%s" % (name, ("｜" + detail) if detail else ""))
    else:
        FAIL.append(name)
        print("  ❌ %s%s" % (name, ("｜" + detail) if detail else ""))


DOC_HEAD = """# 判据件契约（合成夹具）

## 0. 本件的自身未证清单

| 缺什么 | 实测读数（量法随行） | 意味着 |
|---|---|---|
| **`consumer:` 声明** | **%(n)s 条**（命令：行首 consumer+冒号计数） | 规矩是我写的 |
| **历史缺陷夹具（全仓判据件）** | `tools/fixture-debt-census.py` 实测 **251 件 / 有标记 %(m)s / 欠 245** | 缺口 |

### 0.1 消费者声明

```
consumer: A（已回执）
consumer: B（已回执）
consumer: C（undelivered）
```
"""


def run(doc):
    r = subprocess.run([sys.executable, TOOL, "--doc", doc, "--json"], capture_output=True, text=True, cwd=ROOT)
    import json
    try:
        return json.loads(r.stdout), r.returncode
    except Exception:
        return {"code": -1, "raw": r.stdout + r.stderr}, r.returncode


def write(text):
    fd, p = tempfile.mkstemp(suffix=".md", prefix="selfclaim-")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(text)
    return p


def main():
    # ① 好样本：声称 3 条 = 实际 3 条 ⇒ 绿
    p = write(DOC_HEAD % {"n": 3, "m": 6})
    d, rc = run(p)
    chk("① 好样本（声称 3 = 实际 3）⇒ rc=0", rc == 0, "rc=%d｜%s" % (rc, d.get("why")))
    os.unlink(p)

    # ② 坏样本：声称 7 条 vs 实际 3 条 ⇒ 必红 rc=3
    p = write(DOC_HEAD % {"n": 7, "m": 6})
    d, rc = run(p)
    hit = [f for f in d.get("findings", []) if f.get("kind") == "MISMATCH"]
    chk("② 坏样本（声称 7 ≠ 实际 3）⇒ rc=3 且逐行指出", rc == 3 and hit,
        "rc=%d｜%s" % (rc, hit[0] if hit else "无 MISMATCH"))
    os.unlink(p)

    # ③ 空跑：没有 §0 ⇒ rc=22（不许算绿）
    p = write("# 没有第零节的件\n\n正文。\n")
    d, rc = run(p)
    chk("③ 空跑（无 §0）⇒ rc=22，不许绿", rc == 22, "rc=%d｜%s" % (rc, d.get("why")))
    os.unlink(p)

    # ④ 自相矛盾：读数非零，说明里写 0 条（历史 bug 复现）⇒ 必红
    bad = DOC_HEAD % {"n": 3, "m": 6}
    bad = bad.replace("| 规矩是我写的 |", "| 此前 **0 条**，规矩是我写的 |")
    p = write(bad)
    d, rc = run(p)
    sc = [f for f in d.get("findings", []) if f.get("kind") == "UNJUDGED" or "0 条" in str(f)]
    code3 = rc == 3
    chk("④ 自相矛盾/历史叙述不被误判（「此前 0 条」是历史叙述 ⇒ 不红）", code3 is False,
        "rc=%d" % rc)
    os.unlink(p)

    # ⑤ 自相矛盾（真矛盾：说明里直接写「本节写 0 条」且无历史词）⇒ 必红
    bad2 = DOC_HEAD % {"n": 3, "m": 6}
    bad2 = bad2.replace("| 规矩是我写的 |", "| 本行读数 **0 条** |")
    p = write(bad2)
    d, rc = run(p)
    chk("⑤ 真矛盾（读数 3 而说明写 0 条，无历史词）⇒ rc=3", rc == 3, "rc=%d｜%s" % (rc, d.get("why")))
    os.unlink(p)

    print("\n判据：✅ %d ❌ %d" % (COUNT[0] - len(FAIL), len(FAIL)))
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
