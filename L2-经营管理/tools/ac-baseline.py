#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ac-baseline.py — 补机械判据时，把「这一刻的实测值」记下来（陈方思 2026-11-28 建议）。

问题（他补 0558 时撞到的形状）：
  我给 0558 补的 AC 里写着 `grep -c '不计为绿' … ⇒ 必须 ≥ 4`，而**补 AC 那一刻实测是 0**。
  ⇒ 这张单在补 AC 的瞬间就"执行者不可能满足"（除非执行者去改自己的交付件）。
  更糟的是：**补 AC 的人不知道它是红的**，执行者也不知道这是"待做项"还是"已满足项"，
  于是「签了字就完事」被当成合规。
  同源判据说：一条 AC 在补的时候是红的/绿的，本身就是有效信息，不该丢。

★ 为什么不把现值写进 AC 本身：AC 进 intent_hash，写进去 = 让双方签名立刻作废（今晚踩过两次）。
  所以现值写两处，都不动 AC：
    ① data/task-ac-baseline.jsonl（append-only，机读，可查历史漂移）
    ② 台账 note（人读，带「现值 X / 目标 Y / 红绿」）
  想看「这条 AC 从没满足过还是后来退化了」，读 baseline 历史即可。

支持的判据形状（够用即可，不追求通用解释器）：
  grep -c '<pat>' <path> ⇒ 必须 ≥ N            （也支持 >= / > / = / == / <=）
  grep -c '<pat>' <path> ⇒ rc=N                （仅判定命令退出码）
  python3 -c "..." ⇒ rc=0                      （超时保护 60s）
  test -f <path> ⇒ rc=0
其他形状一律标 UNPARSED —— **不猜**，也不假装绿。

用法：
  python3 tools/ac-baseline.py --task TSK-DEL-0558            # 只算不写
  python3 tools/ac-baseline.py --task TSK-DEL-0558 --record   # 落 baseline + 台账 note
退出码：0 全部满足 / 1 有未满足 / 2 参数或台账问题
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from datetime import datetime

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REGISTRY = os.environ.get("TASK_REGISTRY") or os.path.join(ROOT, "data", "task-registry.jsonl")
BASELINE = os.environ.get("AC_BASELINE") or os.path.join(ROOT, "data", "task-ac-baseline.jsonl")
CMD_TIMEOUT = 60

CMP = {"≥": ">=", ">=": ">=", ">": ">", "=": "==", "==": "==", "≤": "<=", "<=": "<=", "<": "<"}


def load_row(task_id):
    row = None
    with open(REGISTRY, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                d = json.loads(line)
            except Exception:
                continue
            if d.get("id") == task_id:
                row = d
    return row


def ac_items(row):
    ac = row.get("acceptance_criteria")
    if isinstance(ac, str):
        parts = [p.strip() for p in re.split(r"\n|;", ac) if p.strip()]
    elif isinstance(ac, list):
        parts = [str(x) for x in ac]
    else:
        parts = []
    return parts


def parse_line(line):
    """把一条 AC 拆成 (cmd, expect_kind, expect_value)。

    实测形状（0558 的 AC 原文）是**两个 ⇒**：
        `11 条判据逐条给「命令 + rc」⇒ grep -c 'rc=' … ⇒ 必须 ≥ 10`
    第一个 ⇒ 是"标题与判据"的分隔，**最后一个才是期望值**。按第一个切会把中文标题当命令
    ⇒ 全部 UNPARSED（第一版就这么错的，绿 0 红 0 无法机判 4，看着像"没问题"，其实是没判）。
    所以：从**最后一个** ⇒ 取期望，从它左边那些段里**从右往左找第一条白名单命令**。
    """
    parts = [p.strip() for p in re.split(r"⇒|=>", line) if p.strip()]
    if len(parts) < 2:
        return None, None, None
    expect = parts[-1]
    cmd = None
    for cand in reversed(parts[:-1]):
        # ★ 2026-11-29 00:3x 实测（拆 5/6 之后 rc=5 一律指向"我读不出"，于是去看了那 3 段）：
        #   AC 原文把命令用**反引号包起来**：`` `grep -c '命令+内容锚' …` ⇒ 必须 ≥ 1 ``
        #   本函数原来按 `^(grep…)` 锚定 ⇒ 开头一个反引号就判"不在白名单" ⇒ **把写侧的排版当成我的缺口**。
        #   （这正是我今晚反复栽的那族：把格式差异记成能力差异。）
        _c = re.sub(r"^[\s>*\-•\d.、)]+", "", cand).strip()
        _c = _c.strip("`").strip()
        if re.match(r"^(grep\s+-c|grep\s+-cE|python3\s+-c|test\s+-[fe]|ls\b)", _c):
            cmd = _c
            break
    if not cmd:
        return None, None, None
    rc_m = re.search(r"rc\s*=\s*(\d+)", expect)
    if rc_m:
        return cmd, "rc", int(rc_m.group(1))
    num_m = re.search(r"(≥|>=|≤|<=|==|=|>|<)\s*(\d+)", expect)
    if num_m:
        return cmd, CMP.get(num_m.group(1), ">="), int(num_m.group(2))
    return None, None, None


# ★ 陈方思 2026-11-28 13:18 第三节：rc=5 从"罕见"变成"常态"（30/30），
#   而它同时表示两件相反的事 —— (a) 这张卡的 AC 本来就写不成命令（设计如此）
#   (b) 本该能机判、但我的解析器读不出来（我没做）。**两个事实压成一个信号 ⇒ 两者都不可信。**
#   ⇒ 逐段给出 unparsed_kind，让"没写命令"与"写了但我读不出"分开。
def unparsed_kind(line):
    """UNPARSED 的三种原因（互斥，按严格度递增）。

    no_cmd_shape        —— 全段没有任何白名单命令形状（散文型 AC，设计如此）
    cmd_not_whitelisted —— 有像命令的东西，但不是白名单里的五种（可能是我的白名单太窄）
    no_expect           —— 命中白名单命令，但期望值不可比较（缺 ⇒ 右侧的 rc=/≥N）
    """
    parts = [p.strip() for p in re.split(r"⇒|=>", line) if p.strip()]
    cmd = None
    for cand in reversed(parts[:-1]):
        if re.match(r"^(grep\s+-c|grep\s+-cE|python3\s+-c|test\s+-[fe]|ls\b)", cand):
            cmd = cand
            break
    if cmd is None:
        # 有没有"像命令"的东西？有 ⇒ 说明白名单可能太窄
        if re.search(r"(^|[`\s])(python3|grep|curl|bash|sh|find|awk|sed|node|git|jq)\s", line):
            return "cmd_not_whitelisted"
        return "no_cmd_shape"
    if len(parts) < 2:
        return "no_expect"
    expect = parts[-1]
    if re.search(r"rc\s*=\s*\d+", expect) or re.search(r"(≥|>=|≤|<=|==|=|>|<)\s*\d+", expect):
        return "cmd_not_whitelisted"   # 形状齐全却仍被判 UNPARSED ⇒ 只能是我的判据问题
    return "no_expect"


def run_cmd(cmd):
    try:
        r = subprocess.run(cmd, shell=True, capture_output=True, text=True,
                           timeout=CMD_TIMEOUT, cwd=ROOT)
    except subprocess.TimeoutExpired:
        return None, "TIMEOUT"
    return r


def measure(cmd, kind, value):
    r = run_cmd(cmd)
    if r is None:
        return {"verdict": "UNPARSED", "why": "命令超时", "measured": None}
    out = (r.stdout or "").strip()
    if kind == "rc":
        ok = r.returncode == value
        return {"verdict": "GREEN" if ok else "RED", "measured": f"rc={r.returncode}",
                "expect": f"rc={value}"}
    try:
        got = int(out.splitlines()[-1].strip())
    except Exception:
        return {"verdict": "UNPARSED", "why": f"输出不是整数：{out[:60]!r}", "measured": out[:60]}
    ok = {"<=": got <= value, "<": got < value, "==": got == value,
          ">": got > value, ">=": got >= value}.get(kind, False)
    return {"verdict": "GREEN" if ok else "RED", "measured": got, "expect": f"{kind} {value}"}


def rc_for(green, red, un, unreadable=0, prose=0):
    """判据的 rc 规则（纯函数，便于用变异体机判）。

    陈方思 2026-11-28 12:24：**rc=0 只允许「全部段都解析 且 全部绿」**。
    旧实现是 `0 if red == 0 else 1` —— un>0 时给 0，于是"沉默"与"通过"同形。
    她实测：0558/0589/0632/0649 四张卡 绿 2｜红 0｜无法机判 11，rc 全 0。
    """
    # ★ 陈方思 2026-11-28 14:01 §四③ 实测：rc=5 现在从罕见变常态（30/30）⇒ 它同时表示
    #   两件相反的事：**(a) AC 本来就写成散文**（写侧问题，工具无过）**(b) 我的解析器读不出**（工具侧问题）。
    #   "两个事实一个信号 ⇒ 两者都不可信。" ⇒ 拆成两个码：
    #   rc=5 = **我读不出**（存在 cmd_not_whitelisted/形状齐全却判 UNPARSED ⇒ 改工具，不是改卡）
    #   rc=6 = **全部是散文或缺期望值**（改卡，不是改工具）
    # ★★ 陈方弦 2026-11-29T14:1x 裁定（0589：散文 12 条 + 白名单外 2 条并存）：
    #   **多个缺口并存时，rc 由"最先该修的处置人"定**，且末行必须给 `rc_priority_reason`。
    #   处置人顺序：AC 作者（散文/缺期望值）→ 白名单 owner（我读不出）。
    #   旧实现在 unreadable 处先返回 5 ⇒ 0589 报 5，而它最该修的是 12 条散文（作者的事）
    #   ⇒ 读者拿着 5 去找工具作者，工具作者说"我只占 2 条"。
    if red:
        return 3
    if prose:
        return 6
    if unreadable:
        return 5
    if un:
        return 6
    return 0


def main():
    ap = _UP(description="补 AC 时记录实测现值（不改 AC，避免作废签名）")
    ap.add_argument("--task", required=True)
    ap.add_argument("--record", action="store_true", help="落 baseline 台账 + 写卡 note")
    a = ap.parse_args()

    row = load_row(a.task)
    if not row:
        print(f"[ac-baseline] 台账里没有 {a.task}", file=sys.stderr)
        # ★ 2026-11-29T18:0x：`2` 在码表是 CRASH/env（handled_by=env），"台账没这张卡"是**对象不存在**
        #   ⇒ 22 NOT_MEASURED（author）。旧值会让读者把"卡号写错"派给环境席。
        return 22
    items = ac_items(row)
    print(f"[ac-baseline] {a.task}（{len(items)} 条 AC 段）")
    results = []
    for i, line in enumerate(items):
        cmd, kind, val = parse_line(line)
        if not cmd:
            _uk = unparsed_kind(line)
            _why = {"no_cmd_shape": "散文型 AC：整段没有白名单命令形状（设计如此，不是解析器故障）",
                    "cmd_not_whitelisted": "有像命令的东西但不在白名单 ⇒ **可能是我的白名单太窄**",
                    "no_expect": "命中白名单命令，但期望值不可比较（缺 ⇒ 右侧 rc=/≥N）"}[_uk]
            results.append({"i": i, "ac": line[:120], "verdict": "UNPARSED",
                            "why": _why, "unparsed_kind": _uk})
            # ★ 陈正飞 2026-11-28 12:32 第三节：UNPARSED 段原来**只进汇总、逐条不打行**
            #   ⇒ 屏幕上是「绿 0｜红 0｜无法机判 2」+ 一行明细都没有，
            #     操作者既看不到是哪两段、也看不到为什么判不了 —— 「判据看不出内容」的同族。
            print(f"  ⚪ [{i}] {'UNPARSED':<8} 原因={_why}  {line[:80]}")
            continue
        r = measure(cmd, kind, val)
        r.update({"i": i, "ac": line[:160], "cmd": cmd})
        results.append(r)
        icon = {"GREEN": "🟢", "RED": "🔴"}.get(r["verdict"], "⚪")
        print(f"  {icon} [{i}] {r['verdict']:<8} 实测={r.get('measured')} 期望={r.get('expect')}"
              f"  {line[:80]}")

    green = sum(1 for x in results if x["verdict"] == "GREEN")
    red = sum(1 for x in results if x["verdict"] == "RED")
    un = sum(1 for x in results if x["verdict"] == "UNPARSED")
    # ★ 陈方思 2026-11-28 12:24 独立实测：四张卡（0558/0589/0632/0649）合计
    #   绿 2｜红 0｜无法机判 11，而 **rc 全是 0** ⇒「沉默与通过同形」在已发布版本里仍然成立。
    #   她的判据（与 §1.1.3 自洽闸同构）：
    #     rc=0 只允许「全部段都解析 **且** 全部绿」；UNPARSED>0 ⇒ rc=5；有红 ⇒ rc=3；两者都有 ⇒ 3 并单列两者。
    #   以及抬头必须带分母：`4 段 = 解析 2 + 无法机判 2`，不是只报"绿 2 红 0"。
    total = len(results)
    parsed = green + red
    print(f"\n[ac-baseline] {total} 段 = 解析 {parsed}（绿 {green} / 红 {red}）+ 无法机判 {un}")
    if red:
        print("[ac-baseline] 🔴 有未满足的判据 —— 这就是陈方思说的形状：补 AC 那一刻就是红的，"
              "执行者不该以为签了字就完事")
    if un:
        print(f"[ac-baseline] ⚪ {un} 段取不到判据或输出形状不可判 —— **这不是绿**，"
              f"旧版本在这种情形下 rc=0，与『全绿』同形（陈方思 12:24 实证）")
    # 末行机读：给下一个人一个不用读中文句子的入口（她第三节：否则只能读自然语言＝人读通道）
    _kinds = {"no_cmd_shape": 0, "cmd_not_whitelisted": 0, "no_expect": 0}
    for x in results:
        if x["verdict"] == "UNPARSED":
            _kinds[x.get("unparsed_kind") or "no_cmd_shape"] += 1
    _rc = rc_for(green, red, un, _kinds["cmd_not_whitelisted"], _kinds["no_cmd_shape"])
    # ★ 陈方弦 §六：多缺口并存时 rc 由"最先该修的处置人"定 ⇒ 末行必须自报理由，否则读者不知道
    #   自己拿到的 6 是"全部散文"还是"散文 + 我的白名单太窄"。
    _pri = ("无缺口" if _rc == 0 else
            ("有红 ⇒ 先修未满足的判据（处置人=执行者）" if _rc == 3 else
             ("散文/缺期望值 %d 段 ⇒ 处置人=AC 作者（先修）；另有白名单外 %d 段待工具 owner 处理"
              % (_kinds["no_cmd_shape"], _kinds["cmd_not_whitelisted"]) if _kinds["no_cmd_shape"] else
              ("白名单外 %d 段 ⇒ 处置人=白名单 owner（我的解析器太窄）" % _kinds["cmd_not_whitelisted"]
               if _rc == 5 else "全部散文/缺期望值 ⇒ 处置人=AC 作者"))))
    if un:
        print(f"[ac-baseline] 无法机判 {un} 段按原因拆开：散文型 {_kinds['no_cmd_shape']}"
              f"｜**我读不出 {_kinds['cmd_not_whitelisted']}**｜缺可比较期望值 {_kinds['no_expect']}")
        if _kinds["cmd_not_whitelisted"]:
            print("[ac-baseline] ★ 中间那个数不为 0 ⇒ 是我的解析器缺口，不是 AC 的问题（要改工具，不是改卡）"
                  " ⇒ rc=5")
        else:
            print("[ac-baseline] ★ 全部是散文/缺期望值 ⇒ 这是**写侧**问题（改卡或标不可机判），不是工具缺口 ⇒ rc=6")
    print(json.dumps({"task": a.task, "segments": total, "parsed": parsed, "green": green,
                      "red": red, "unparsed": un, "unparsed_kind": _kinds,
                      "parse_rate": round(100.0 * parsed / total, 1) if total else 0.0,
                      "rc": _rc, "rc_priority_reason": _pri}, ensure_ascii=False))

    if a.record:
        rec = {"at": datetime.now().astimezone().isoformat(), "task": a.task,
               "intent_hash": row.get("intent_hash"), "green": green, "red": red, "unparsed": un,
               "items": results,
               "by": os.environ.get("DSH_SESSION_ID", "").strip() or "(cli)"}
        os.makedirs(os.path.dirname(BASELINE), exist_ok=True)
        with open(BASELINE, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        print(f"[ac-baseline] 已记 {BASELINE}")
    # rc 语义（陈方思判据）：0=全解析且全绿｜3=有红｜5=有取不到的段（→ 沉默不再等于通过）
    return _rc


if __name__ == "__main__":
    sys.exit(main())
