#!/usr/bin/env python3
"""TSK-DEL-0445 门禁级回归（真跑 CLI，不是只测判据件）。

教训来源：P1 —— 只测 cal02_rcog02 的函数，接线层回填版本号的洞照样逃掉。
本文件一律 `subprocess` 调 `gates.py CAL-02`，用 CAL02_RESULT 指向 /tmp 夹具，
断言**进程内的 exit 值**与摘要点名，三态 0/1/2 不许合并。

A14–A17 是陈方瑟第二轮核验（C1–C4）指出的四个 fail-open 潜伏洞：
P95 小数被截断、未来 ts 不拦、根非对象被兜成「异常」、基线版本件读不出时版本判据静默失效。
四条在真实路径上都不触发，方向全是「该红却绿/该 rc=2 却 rc=1」，故一律按反例夹具钉死。

另外 A12/A13 是陈方瑟用 worktree 里旧真跑件做夹具时暴露的真洞：
旧件 R-COG-02 自述 result=FAIL（无 B-clean 组合），但 evidence 里数字面是
A=5/5 B误=0 P95=55 —— 只读数字的门禁会判绿。真跑件自述 FAIL 必须判红。

跑法：python3 scripts/checklist/_test-cal02-gate-0445.py
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
GATE = HERE / "gates.py"
fails: list[str] = []


def chk(name: str, cond: bool, detail="") -> None:
    print(("  PASS  " if cond else "  FAIL  ") + name + (f" | {detail}" if detail else ""))
    if not cond:
        fails.append(name)


def material(*, result="PASS", a="5/5", b="0", p95="55", topk="4", thr="0.65",
             ver="V100R001C13", ts="2026-11-25T03:12:05.592376", with_result=True) -> dict:
    case = {
        "case": "R-COG-02 跨会话 golden",
        "evidence": (f"topK={topk} thr={thr} | A={a} B误={b} | P95tok={p95} 超时=0 并发负载=58 次 embed"),
    }
    if with_result:
        case["result"] = result
    return {"ts": ts, "version": ver, "cases": [case]}


def run(baseline: object = None, raw: object = None, **kw) -> tuple[int, str]:
    """raw: 直接给定真跑件 JSON（用于 A16「根不是对象」这种非法材料）。"""
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as f:
        json.dump(raw if raw is not None else material(**kw), f, ensure_ascii=False)
        p = f.name
    bp = None
    if baseline is not None:
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as f2:
            f2.write(baseline if isinstance(baseline, str) else json.dumps(baseline, ensure_ascii=False))
            bp = f2.name
    try:
        env = dict(os.environ, CAL02_RESULT=p)
        if bp:
            env["CAL02_BASELINE"] = bp
        r = subprocess.run([sys.executable, str(GATE), "CAL-02"], capture_output=True, text=True, env=env)
        out = (r.stdout + r.stderr).strip()
        row = out.splitlines()[-1] if out else ""
        return r.returncode, row
    finally:
        Path(p).unlink(missing_ok=True)
        if bp:
            Path(bp).unlink(missing_ok=True)


print("== A1 干净真跑件 ⇒ 必须 rc=0 PASS")
rc, row = run()
chk("A1 clean ⇒ 0 PASS", rc == 0 and "PASS" in row, row)

print("== A2–A5 三个注入退化 + 版本错配 ⇒ rc=1（不达标，非材料问题）")
rc, row = run(a="4/5")
chk("A2 aHits 5→4 ⇒ 1 且点名 aHits", rc == 1 and "aHits" in row, row)
rc, row = run(b="1")
chk("A3 bFalse 0→1 ⇒ 1 且点名 bFalse", rc == 1 and "bFalse" in row, row)
rc, row = run(p95="5000")
chk("A4 p95 4096→5000 ⇒ 1 且点名 p95Tok", rc == 1 and "p95Tok" in row, row)
rc, row = run(ver="V100R001C12")
chk("A5 版本错配 ⇒ 1", rc == 1 and "版本" in row, row)

print("== A6–A8 材料类问题 ⇒ rc=2（不可用，绝不能算成不达标）")
rc, row = run(ver="")
chk("A6 无版本号 ⇒ 2 且点名 baseline_version", rc == 2 and "baseline_version" in row, row)
rc, row = run(topk="4", ts="2026-11-01T03:12:05")
chk("A7 ts 24 天前 ⇒ 2 材料过期", rc == 2 and "过期" in row, row)
rc, row = run(ts="not-a-time")
chk("A8 ts 不可解析 ⇒ 2", rc == 2 and "ts" in row, row)

print("== A12/A13 真跑件自述 result（陈方瑟夹具暴露的洞）")
rc, row = run(result="FAIL")
chk("A12 自述 FAIL 但数字面达标 ⇒ 1（不许绿）", rc == 1 and "result=FAIL" in row, row)
rc, row = run(with_result=False)
chk("A13 缺 result 字段 ⇒ 2 且点名 result", rc == 2 and "result" in row, row)

print("== A14–A17 陈方瑟第二轮 C1–C4（四个 fail-open 潜伏洞）")
rc, row = run(p95="4096.9")
chk("A14 P95tok=4096.9（超 4096）⇒ 1，不许截成 4096 判绿", rc == 1 and "p95Tok" in row, row)
rc, row = run(ts="2026-12-02T03:12:05")
chk("A15 ts 在未来 ⇒ 2（age<0 不能当新鲜）", rc == 2 and "未来" in row, row)
rc, row = run(raw=[1, 2, 3])
chk("A16 根是数组 ⇒ 2（不是 rc=1「exception」）", rc == 2 and "根不是 JSON 对象" in row, row)
rc, row = run(ver="V100R001C12", baseline="{ not json")
chk("A17 基线版本件读不出 + 版本错配 ⇒ 2（不许静默跳过版本判据）",
    rc == 2 and "baseline_version" in row, row)

print()
if fails:
    print(f"❌ {len(fails)} 条红: {fails}")
    sys.exit(1)
print("✅ 全绿（14 条：0/1/2 三态各自成立，FAIL 与材料不可用不合并）")
