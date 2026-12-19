#!/usr/bin/env python3
"""判据：站点层处置人普查（粗档声明 vs 实测分布）

## 钉住四件事
```
① 只认真发射：`return 22` / `sys.exit(22)` / `"rc": 22` / `x["rc"] = 22`
   反例（必须**不**算）：`_SKIP_ALLOWED_RC = (22,)`、`"not_measured": 22`、`{"seq": 22}`、docstring 里的示例
   ★ 我第一版用行正则 ⇒ 把自己的注释算成站点、把 `seq: 22` 算成发射 ⇒ 88 处里 68 处噪声，
     而噪声的害处不是多，是**把 missing 撑大**，让"缺 disposition"这种真信号看不见。
② 就近取处置人：同层函数体里找 `"disposition": "<x>"`；找不到 ⇒ 记 missing，**不猜**
③ 声明 vs 实测：码表声明 `handled_by_tier=coarse` 而实测只有 1 种处置人 ⇒ rc=1（声明比实测粗，无证据）
④ `--strict` 时缺 disposition ⇒ rc=3（输出不完整：码装了态，处置人却无处可寻）
★ 不证明：每种处置对不对 —— 本件只量"有几种"（§9.374 另一方向无人抓，不冒充）
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile

STRENGTH = "structure"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CENSUS = os.path.join(ROOT, "tools", "rc-site-census.py")
OK = NG = 0


def ck(name, cond, detail=""):
    global OK, NG
    if cond:
        OK += 1
        print("  ✅", name)
    else:
        NG += 1
        print("  ❌", name, "｜", str(detail)[:300])


FIXTURE = '''import sys

def a():
    print({"rc": 22, "disposition": "author"})
    return 22

def b():
    return 22

def c():
    sys.exit(22)

def d():
    x = {}
    x["rc"] = 22
    return x

SKIP_TUPLE = (22,)
EVENT = {"seq": 22, "type": "turn/end"}
MODE = {"not_measured": 22}
"""docstring 里写着 return 22 也不算站点"""
'''


def run(args, **kw):
    r = subprocess.run([sys.executable, CENSUS] + args, capture_output=True, text=True, timeout=120, **kw)
    return r.returncode, (r.stdout or "") + (r.stderr or "")


def main():
    d = tempfile.mkdtemp(prefix="census-")
    open(os.path.join(d, "fixture.py"), "w", encoding="utf-8").write(FIXTURE)

    print("一阶 只认真发射（反例必须不算）")
    rc, out = run(["--code", "22", "--dir", d, "--json"])
    try:
        j = json.loads(out[out.index("{"):])
    except Exception:
        j = {}
    # ★ 我第一版把期望写成 4，实测 5 —— 红在**我忘了 a() 里 dict 与 return 是两个站点**，
    #   不是件错了。期望值也是一种读数（同族错误今晚第 2 次）。
    ck("①-1 站点数 = 5（a 的 dict + a 的 return + b 的 return + c 的 exit + d 的下标赋值）",
       j.get("sites") == 5, j.get("sites"))
    ck("①-2 元组 (22,)/seq:22/not_measured:22/docstring 示例都没被算成站点",
       j.get("sites") == 5,
       (j.get("sites"), [s.get("text") for s in (j.get("missing_disposition") or [])][:4]))

    print("二阶 就近取处置人；取不到记 missing（不猜）")
    by = j.get("by_disposition") or {}
    ck("②-1 a() 里两处都取到 author（就近且同层）", by.get("author") == 2, by)
    ck("②-2 其余 3 处记 missing（不是被猜成 author）", by.get("missing") == 3, by)

    print("三阶 声明 vs 实测（粗档声明不许无证据）")
    rc_real, out_real = run(["--code", "22", "--json"])
    try:
        jr = json.loads(out_real[out_real.index("{"):])
    except Exception:
        jr = {}
    ck("③-1 真实扫描：码表 22 声明 tier=coarse", jr.get("declared_tier") == "coarse", jr.get("declared_tier"))
    ck("③-2 真实扫描：实测处置人 ≥2 种（粗档声明有证据）",
       len([k for k in (jr.get("by_disposition") or {}) if k != "missing"]) >= 2,
       jr.get("by_disposition"))
    ck("③-3 有证据时 rc=0", rc_real == 0, (rc_real, jr.get("why")))

    print("四阶 --strict：缺 disposition ⇒ 3（输出不完整，不是没问题）")
    rc_s, out_s = run(["--code", "22", "--dir", d, "--strict"])
    # ★ 夹具同时命中两条判据（tier 粗档只有 1 种处置人 ⇒ 1；3 处缺 disposition ⇒ 3）。
    #   优先级已显式：**tier 违规优先**，strict 的缺项写进 `also`，不静默吞掉。
    ck("④-1 两条判据同时命中 ⇒ rc=1（tier 优先），且 `also` 里报出缺 disposition 的处数",
       rc_s == 1 and "also" in out_s and "缺 disposition" in out_s, (rc_s, out_s[-160:]))
    ck("④-2 理由里点明是 disposition 缺失，不是数值不符", "disposition" in out_s, out_s[-160:])

    print("五阶 无站点 ⇒ 22（NOT_MEASURED，不是 0）")
    empty = tempfile.mkdtemp(prefix="census-empty-")
    open(os.path.join(empty, "x.py"), "w", encoding="utf-8").write("print('nothing here')\n")
    rc_e, out_e = run(["--code", "22", "--dir", empty])
    ck("⑤ 空目录 rc=22 且说清『没测到』", rc_e == 22 and "没测到" in out_e, (rc_e, out_e[-100:]))

    if os.environ.get("DPTEST_DEGRADE"):
        print("[degrade] 若把扫描换回行正则（收所有 ==22 常量）⇒ ①-1 会红（夹具会数出 7+ 处）")
        print("[degrade] 若把 missing 猜成 author ⇒ ②-2 会红、④-1 会红")
        return 0

    print("\n强度=structure（纯 AST 判定，不起判据进程；不证明每种处置对不对）")
    print("判据：✅ %d ❌ %d" % (OK, NG))
    return 0 if NG == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
