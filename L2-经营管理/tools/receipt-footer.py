#!/usr/bin/env python3
"""receipt-footer.py —— 派单正文的**回执契约脚注**（STEP0 判据③ 的另一半）。

背景（总裁 2026-11-25 14:32 指出）：
  派单确实走了 ag-chat 接口，但**正文里没有一句"怎么回执"**——
  收单方不知道要写 outbox、不知道回给谁、不知道不写会怎样。
  "not_acked" 只能证明它没起来，证明不了它知不知道要交什么。

契约真源：tools/check-receipt.py
  ① data/<ag>/outbox/<task_id>.json（结构化回执）
  ② REQUIRED 7 字段（含 finished_at；**不复制字面量，运行期读真源**）

TSK-DEL-0579（陈正齐 2026-11-26 复判）修的三处盲：
  · **类别盲**：DEC 状态机里没有 done，旧版却对每张卡都喊 `--status done`（必然被拒）；
  · **前提盲**：DEL 的 done 需要 `--evidence-ref` 满足 C2，旧版从不提 ⇒ 照做仍 rc=20；
  · **状态盲**：已 done/closed 的卡仍被指示 `--status done`，那句提示本身就是错的。
  判据（本例）、幂等哨兵与"无 task_id 不编脚注"都在 tools/_test-receipt-footer.py。

用法：
  python3 tools/receipt-footer.py --task TSK-X --origin <发起方sid> [--ag <席位ag_id>]
  python3 tools/receipt-footer.py --selftest
"""
import functools
import importlib.util
import json
import os
import sys

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
SENTINEL = "回执要求（不写 = 未完成）"
DONE_STATES = ("done", "closed", "verified")


@functools.lru_cache(maxsize=1)
def required_fields():
    """必填字段的**唯一出处** = tools/check-receipt.py 的 REQUIRED（运行期读取）。

    旧版在本文件里抄了一份，还抄错成 finished_ts（真源是 finished_at）——
    抄一份就会漂一份。读不到真源时返回 () 由调用方显式降级，绝不回落到内置副本。
    """
    path = os.path.join(HERE, "check-receipt.py")
    try:
        spec = importlib.util.spec_from_file_location("_rf_contract", path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return tuple(str(x) for x in (getattr(mod, "REQUIRED", None) or []))
    except Exception as exc:  # noqa: BLE001 —— 契约源异常必须可见，不许静默
        print(f"[receipt-footer] 警告：读不到回执契约真源 {path}: {exc}", file=sys.stderr)
        return ()


def _registry(base="data"):
    """台账路径。TASK_REGISTRY 优先；相对 data/ 不存在时改锚到本脚本所在仓库。

    ag-chat 常在别的 cwd 里调用。相对路径 data/task-registry.jsonl 会落空，
    脚注就把有 category 的单说成「类别未识别」。
    """
    env = os.environ.get("TASK_REGISTRY")
    if env:
        return env
    rel = os.path.join(base, "task-registry.jsonl")
    if os.path.isfile(rel) or base != "data":
        return rel
    anchored = os.path.normpath(os.path.join(HERE, "..", "data", "task-registry.jsonl"))
    if os.path.isfile(anchored):
        return anchored
    return rel


def _card(task_id, base="data"):
    """台账 append-only：同一 id 只认最后一行（与 task-update 的 last-row-per-id 口径一致）。"""
    row = None
    try:
        with open(_registry(base), encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    r = json.loads(line)
                except ValueError:
                    continue
                if r.get("id") == task_id:
                    row = r
    except OSError:
        return None
    return row


def _advance(task_id, cat, st):
    """按 (类别, 当前状态) 给台账推进步骤。置错状态会被状态机直接拒，所以不写通用句。"""
    cmd = f"python3 tools/task-update.py --id {task_id}"
    lines = []
    if cat == "DEC":
        lines.append("   DEC 状态机 pending→ruled→executed→closed：**没有 done 这一步**，别照抄 DEL 的 --status done。")
    if st in DONE_STATES:
        lines.append(f"   台账已是 {st} ⇒ 无需再置状态（重投直接交验收；重复置同一状态会被状态机拒）。")
        return lines
    if cat in ("DEL", "GRV"):
        if st == "open":
            lines.append(f"   a) {cmd} --status in_progress   # 开卡；open 直跳 done 会被『非法流转』拒")
            tag = "b"
        else:
            tag = "a"
        lines.append(f"   {tag}) {cmd} --status done --evidence-ref commit:<sha>"
                     f"   # 缺 --evidence-ref 时正是这条命令 rc=20（判据②C2 缺系统证据）；补上证据后复跑同一条")
        return lines
    if cat == "DEC":
        if st == "executed":
            lines.append(f"   当前 executed ⇒ {cmd} --status closed"
                         f"   # 复跑方法：同一条命令；DEC 关单不查 outbox 回执（C3 只对 DEL/GRV），rc=0 也不等于验收")
        else:
            lines.append(f"   当前 {st} ⇒ 还没到 executed：ruled 由裁决落、executed 由执行环节置，"
                         f"执行者不要把 DEC 的裁决态自己推上去（核对用 {cmd} --help）")
        return lines
    return [
        f"   类别未识别（台账查不到该单或缺 category）⇒ 不要猜状态名：先 `{cmd} --help` 看该类别合法流转，",
        "   或补登 category 后再定；本脚注不对未知类别下任何状态结论。",
    ]


def _consequence(cat, st):
    """第 4 条：不写回执会怎样。rc 数字与本行的复跑办法同处一行（判据：喉不到=不许说）。"""
    recheck = "复跑办法：python3 tools/check-receipt.py --task <task> --owner <ag>"
    if cat in ("DEL", "GRV"):
        return f"4) 没写回执就别口头报完成：回执缺项时 --status closed 会被判据⑤当面拒绝；{recheck}。"
    if cat == "DEC":
        return ("4) DEC 关单不查 outbox 回执，但「没写回执」仍等于没有交付证据：第二席核验与 VP 关单都会读 "
                f"data/<ag>/outbox/<task>.json；{recheck}。")
    return "4) 类别未识别时不要假定回执要求，先按上一步确认类别；照抄别的单的脚注同样会置错状态。"


def footer(task_id, origin=None, ag=None, base="data", category=None, state=None):
    """返回回执脚注（纯函数；category/state 可显式注入，便于判据跑反例）。"""
    if not task_id:
        return ""
    if category is None or state is None:
        card = _card(task_id, base) or {}
        if category is None:
            category = card.get("category")
        if state is None:
            state = card.get("status")
    cat = (str(category).strip().upper() if category else None) or None
    st = (str(state).strip() if state else None) or None
    who = ag or "<你的 ag_id>"
    path = f"{base}/{who}/outbox/{task_id}.json"
    req = required_fields()
    if req:
        field_line = f"   必填 {len(req)} 字段：{' / '.join(req)}"
    else:
        field_line = "   必填字段：见 tools/check-receipt.py 的 REQUIRED（本次未能读取，未内置第二份副本）"
    lines = [
        "",
        f"──────── {SENTINEL} ────────",
        f"1) 干完写回执文件：{path}",
        field_line,
        "2) 写完后回一句话给发起方（二选一）：",
        f'   python3 tools/ag-chat.py send --delivery defer --to {origin or "<发起方会话id>"} --text "{task_id} 完成，回执已写 {path}"',
        "   或直接把同一句写进本会话最后一条输出（收口侧会扫）。",
        "3) 台账推进（按**类别 + 当前状态**分派，照抄别的单会被状态机拒）：",
    ]
    lines += _advance(task_id, cat, st)
    lines.append(_consequence(cat, st))
    return "\n".join(lines)


def with_footer(body, task_id, origin=None, ag=None, base="data", category=None, state=None):
    """幂等：已有回执段就不重复追加（同一单重投不会越滚越长）。"""
    if not task_id:
        return body
    if SENTINEL in body:
        return body
    return body + footer(task_id, origin=origin, ag=ag, base=base, category=category, state=state)


def _selftest():
    """判据单一出处 = tools/_test-receipt-footer.py，这里只转调。"""
    import subprocess
    p = os.path.join(HERE, "_test-receipt-footer.py")
    r = subprocess.run([sys.executable, p], capture_output=True, text=True)
    print(r.stdout, end="")
    if r.stderr:
        print(r.stderr, end="", file=sys.stderr)
    return r.returncode


def main():
    ap = _UP()
    ap.add_argument("--task")
    ap.add_argument("--origin")
    ap.add_argument("--ag")
    ap.add_argument("--body", default="")
    ap.add_argument("--category", help="显式指定类别（默认按台账最后一行猜）")
    ap.add_argument("--state", help="显式指定当前状态（默认按台账最后一行）")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return _selftest()
    print(with_footer(a.body, a.task, origin=a.origin, ag=a.ag,
                      category=a.category, state=a.state))
    return 0


if __name__ == "__main__":
    sys.exit(main())
