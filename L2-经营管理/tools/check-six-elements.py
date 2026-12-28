#!/usr/bin/env python3
"""六要素回归检查（只读）：抓 8300 台面，逐张过「六要素 + 每选项三件套 + 不裁会怎样」。

用法:
  python3 tools/check-six-elements.py                 # 跑批并打印 + 写 reports/evidence/six-elements-regression-20261118.md
  python3 tools/check-six-elements.py --json          # 只打印 JSON

口径（TSK-GRV-0339）：
  - 对象：台面裁决卡（id 以 TSK-DEC 开头），分母 = 跑批时刻实测总数；
  - 六段：【问题】【背景】【描述】【根因】【措施】【决策建议】齐全；
  - 每选项三件套：具体动作 + 选完会发生什么 + 执行人；
  - 整体：「不裁会怎样」段。
只读：不写台账、不写台面数据。
"""
import datetime
import json
import re
import urllib.request

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

API = "http://127.0.0.1:8300/api/president-todo"
OUT = "/home/cx/dptest/reports/evidence/six-elements-regression-20261118.md"
SECTIONS = ("【问题】", "【背景】", "【描述】", "【根因】", "【措施】", "【决策建议】")
EXEC_RE = r"执行人|由[^，。]{0,12}席|我|陈[\u4e00-\u9fa5]{1,3}|VP|QA|测试席|开发席"


def sections(text):
    parts, cur, buf = {}, None, []
    for line in str(text or "").splitlines():
        t = line.strip()
        m = re.match(r"^【([^】]{1,20})】(.*)$", t)
        if m:
            if cur is not None:
                parts[cur] = "\n".join(buf).strip()
            cur = m.group(1)
            buf = [m.group(2).strip()] if m.group(2).strip() else []
        elif cur is not None:
            buf.append(t)
    if cur is not None:
        parts[cur] = "\n".join(buf).strip()
    return parts


def check(card):
    problems = []
    raw = str(card.get("note") or "")
    body = str(card.get("background") or "") + "\n" + raw
    for s in SECTIONS:
        if s not in body:
            problems.append("缺六要素段 %s" % s)
    if "不裁会怎样" not in (str(card.get("impact") or "") + raw):
        problems.append("缺「不裁会怎样」")
    for i, o in enumerate(card.get("options") or []):
        det = str(o.get("detail") or o.get("desc") or "") if isinstance(o, dict) else str(o)
        lab = str(o.get("label") or "") if isinstance(o, dict) else ""
        if not re.search(r"选完会发生什么|会发生什么|后果", det):
            problems.append("选项%d 缺「选完会发生什么」" % (i + 1))
        if not re.search(EXEC_RE, det + lab):
            problems.append("选项%d 缺执行人" % (i + 1))
    if raw and len(raw.strip()) == 500:
        problems.append("note 被上台入口截断到 500 字（旧缺陷，需按六要素重写）")
    return problems


def main():
    ap = _UP()
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    with urllib.request.urlopen(API, timeout=20) as r:
        d = json.loads(r.read().decode("utf-8"))
    cards = [i for i in (d.get("items") or []) if str(i.get("id", "")).startswith("TSK-DEC")]
    rows = [(c.get("id"), check(c)) for c in cards]
    ok = [r for r in rows if not r[1]]
    res = {
        "ts": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
        "total": len(rows),
        "ok": len(ok),
        "failed": len(rows) - len(ok),
        "details": [{"id": i, "problems": p} for i, p in rows],
    }
    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0
    lines = [
        "# 六要素回归（台面裁决卡）· %s" % res["ts"],
        "",
        "口径：TSK-GRV-0339；对象=台面 TSK-DEC 卡；分母=跑批时刻实测总数。",
        "",
        "**合格 %d/%d**" % (res["ok"], res["total"]),
        "",
    ]
    for i, p in rows:
        lines.append("- `%s` %s" % (i, "✅ 合格" if not p else "❌ " + "；".join(p)))
    lines.append("")
    open(OUT, "w", encoding="utf-8").write("\n".join(lines))
    print("合格 %d/%d → %s" % (res["ok"], res["total"], OUT))
    for i, p in rows:
        if p:
            print("  - %s: %s" % (i, "；".join(p)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
