#!/usr/bin/env python3
"""perm-gate.py — R0–R3 权限闸门（TSK-DEL-0370 骨架）

分级（VP 2026-11-19）：
  R0 只读：任何人
  R1 只追加：任何人 + 落痕（mem-write / task-register 类）
  R2 覆盖共享数据：仅 VP 主会话 + 强制备份 + 骤降保护 + 默认 dry-run
  R3 系统配置：仅 CTO + 配置闸门 + 总裁批准

身份口径（与 task-sign.py 同源）：DSH_SESSION_ID → config/agnet/clones.json 的 sid_current。
用法：
  python3 tools/perm-gate.py --require R0|R1|R2|R3 [--action "说明"] [--apply] [--json]
  退出码：0 放行 / 13 E_NOT_PERMITTED / 2 参数错
落痕：reports/evidence/perm-gate.jsonl（只追加）

TODO（待 0369 清单后补）：
  - R2 骤降保护（<80% 拒绝 + 告警）在此统一实现
  - R3 总裁批准校验（ruling-signs/task-registry 的裁决 id）
"""
import json
import os
import sys
import time

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CLONES = os.path.join(BASE, "config", "agnet", "clones.json")
LOG = os.path.join(BASE, "reports", "evidence", "perm-gate.jsonl")
LEVELS = ("R0", "R1", "R2", "R3")
# R2 允许的席位（VP 主会话）；R3 允许的席位（CTO）
R2_SEATS = {"chenxiaojiu"}
R3_SEATS = {"chenxiaojiu"}   # 骨架：CTO 与 VP 同 clone；待 0369 清单明确后细化


def load_clones():
    try:
        d = json.load(open(CLONES, encoding="utf-8"))
        return d.get("clones") or []
    except Exception:
        return []


def whoami():
    sid = os.environ.get("DSH_SESSION_ID", "").strip()
    if not sid:
        return {"sid": "", "clone": None, "seat": None, "ok": False, "why": "no DSH_SESSION_ID"}
    # ★★ 2026-11-29 00:41（TSK-DEL-0686，VP 掘出）：原写法
    #     `c.get("sid_current") == sid or sid in (c.get("sid_history") or [])`
    #   里第二分支**永不命中** —— `sid_history` 是 `[{"sid":…, "since":…, "note":…}]` 一组 dict，
    #   而 `'s1' in [{'sid': 's1'}]` 为 False。**它看起来像在支持历史会话，实际是死代码。**
    #   修法两条，缺一不可：
    #   ① 遍历取 h.get("sid")（对照 tools/session-preset-bind.py:58 的正确写法）；
    #   ② **优先级显式**：所有 clone 的 sid_current 全部先比，再比 history ——
    #      否则"同一 sid 既是 A 的 history、又是 B 的 current"时，答案取决于 clones.json 里的顺序（靠运气）。
    clones = [c for c in load_clones() if isinstance(c, dict)]
    for c in clones:
        if c.get("sid_current") == sid:
            return {"sid": sid, "clone": c.get("clone_id"), "seat": c.get("seat"),
                    "ok": True, "why": "", "matched_by": "sid_current"}
    for c in clones:
        for h in (c.get("sid_history") or []):
            hsid = h.get("sid") if isinstance(h, dict) else h  # 兼容旧式纯字符串写法
            if hsid == sid:
                return {"sid": sid, "clone": c.get("clone_id"), "seat": c.get("seat"),
                        "ok": True, "why": "", "matched_by": "sid_history"}
    return {"sid": sid, "clone": None, "seat": None, "ok": False, "why": "session not registered"}


def check(level, clone, seat, apply_mode, action):
    if level in ("R0", "R1"):
        return True, ""
    if level == "R2":
        if not clone:
            return False, "E_NOT_PERMITTED: R2 需要已登记会话"
        if seat not in R2_SEATS and clone not in R2_SEATS:
            return False, "E_NOT_PERMITTED: R2 覆盖共享数据仅 VP 主会话"
        return True, ("dry-run（未带 --apply）" if not apply_mode else "apply")
    if level == "R3":
        if not clone:
            return False, "E_NOT_PERMITTED: R3 需要已登记会话"
        if seat not in R3_SEATS and clone not in R3_SEATS:
            return False, "E_NOT_PERMITTED: R3 系统配置仅 CTO"
        # TODO(0369)：校验总裁批准（ruling 非空）与配置闸门会话
        return True, "TODO: R3 总裁批准/闸门校验待补"
    return False, "E_BAD_LEVEL"


def main():
    ap = _UP()
    ap.add_argument("--require", required=True, choices=LEVELS)
    ap.add_argument("--action", default="")
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()

    me = whoami()
    ok, note = check(a.require, me.get("clone"), me.get("seat"), a.apply, a.action)
    rec = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "require": a.require,
           "action": a.action, "sid": me.get("sid"), "clone": me.get("clone"),
           "seat": me.get("seat"), "apply": a.apply, "ok": ok, "note": note}
    os.makedirs(os.path.dirname(LOG), exist_ok=True)
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    if a.json:
        print(json.dumps(rec, ensure_ascii=False, indent=1))
    else:
        print(("ALLOW" if ok else "DENY") + " %s clone=%s seat=%s %s"
              % (a.require, me.get("clone"), me.get("seat"), note))
    return 0 if ok else 13


if __name__ == "__main__":
    sys.exit(main())
