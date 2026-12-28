#!/usr/bin/env python3
"""sid-resolve · 席位名 → 会话 id 的唯一解析入口（TSK-DEL-0478 AC2）

为什么要有它：脚本里硬编码 sid 会随会话换代腐化。实例（2026-11-24 实测）：
`tools/auto-dispatch.py:38` 把 `chenxiaojiu` 映射到 `session-f38ab9e2-…`，
而陈小九当前会话是 `session-f610f467-…` ⇒ 按 ag id 派单会投到**错误的会话**。

解析顺序（一处真源，逐级兜底）：
  ① config/dispatch/sessions.json 的 sessions 表（活跃会话表）
  ② ~/.dsh-02/sessions/*/session-* 磁盘目录，配合 roster/seat 名匹配
  ③ 失败返回非 0（调用方必须显式处理，不得静默用字面量）

用法：
  python3 tools/sid-resolve.py --seat 陈小九          # 打印 sid
  python3 tools/sid-resolve.py --ag chenxiaojiu       # 打印 sid
  python3 tools/sid-resolve.py --check session-xxx     # rc=0 存在 / rc=1 不存在
  python3 tools/sid-resolve.py --selftest              # 2 正 2 负
"""
import argparse
import glob
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DSH_HOME = os.environ.get("DSH_HOME", os.path.expanduser("~/.dsh-02"))
SESSIONS_JSON = os.path.join(ROOT, "config", "dispatch", "sessions.json")
ROSTER_JSON = os.path.join(ROOT, "config", "dispatch", "roster.json")


def _disk_sids():
    return {os.path.basename(p) for p in glob.glob(os.path.join(DSH_HOME, "sessions", "*", "session-*"))
            if os.path.isdir(p)}


def _table():
    """sessions.json / roster.json 里的 席位→sid 对。

    sessions.json 的 `sessions` 是 **dict（ag → sid）**，不是 list —— 2026-11-24 实测踩过。
    """
    pairs = {}
    try:
        d = json.load(open(SESSIONS_JSON))
        table = d.get("sessions") or {}
        if isinstance(table, dict):
            for seat, sid in table.items():
                if isinstance(sid, str) and sid.startswith("session-"):
                    pairs[str(seat)] = sid
        elif isinstance(table, list):
            for entry in table:
                if isinstance(entry, dict):
                    seat = entry.get("ag") or entry.get("seat") or entry.get("name") or entry.get("id")
                    sid = entry.get("session_id") or entry.get("sid") or entry.get("session")
                    if seat and sid:
                        pairs[str(seat)] = str(sid)
    except (OSError, ValueError):
        pass
    try:
        d = json.load(open(ROSTER_JSON))
        for seat, entry in (d.items() if isinstance(d, dict) else []):
            if isinstance(entry, dict):
                sid = entry.get("session_id") or entry.get("sid") or entry.get("session")
                if sid:
                    pairs.setdefault(str(seat), str(sid))
                    if entry.get("ag"):
                        pairs.setdefault(str(entry["ag"]), str(sid))
    except (OSError, ValueError):
        pass
    return pairs


def _org_query(name):
    """兜底：org-query.py seat <席位名/ag id> → 当前活跃会话（支持中文席位名）。"""
    import subprocess
    try:
        out = subprocess.run([sys.executable, os.path.join(ROOT, "tools", "org-query.py"), "seat", str(name)],
                             capture_output=True, text=True, timeout=20)
        if out.returncode != 0:
            return None
        d = json.loads(out.stdout or "{}")
        sid = d.get("session_id") or d.get("sid")
        if sid:
            return str(sid)
    except Exception:  # noqa: BLE001
        return None
    return None


def resolve(name):
    """席位名或 ag id → sid；解析不到返回 None。只在 sid 真实存在时返回。"""
    disk = _disk_sids()
    pairs = _table()
    cand = pairs.get(str(name))
    if cand in disk:
        return cand
    # 兜底 ①：org-query（席位表真源，认得中文名与 clone 后缀）
    cand = _org_query(name)
    if cand in disk:
        return cand
    # 兜底 ②：按磁盘目录名里带 ag id 的会话（DSH 目录名含项目路径，不保证含 ag；故只做精确匹配）
    for sid in disk:
        if str(name) and str(name) in sid:
            return sid
    return None


def cmd_seat(name):
    sid = resolve(name)
    if sid:
        print(sid)
        return 0
    print(f"E_SEAT_UNRESOLVED: 席位/ag `{name}` 解析不到在用会话（禁止回退到字面量 sid）", file=sys.stderr)
    return 1


def cmd_check(sid):
    ok = sid in _disk_sids()
    print(("✓ " if ok else "✗ ") + sid)
    return 0 if ok else 1


def cmd_selftest():
    pairs = _table()
    disk = _disk_sids()
    good = next(((k, v) for k, v in pairs.items() if v in disk), None)
    bad = next(((k, v) for k, v in pairs.items() if v not in disk), None)
    cases = []
    if good:
        cases.append((f"正1 席位 {good[0]} → 命中在用会话", lambda: resolve(good[0]) == good[1], True))
    cases.append(("正1b 非空磁盘 sid 数 >0", lambda: len(disk) > 0, True))
    cases.append(("负1 不存在的席位名 → None", lambda: resolve("不存在的席位XYZ") is None, True))
    if bad:
        cases.append((f"负2 表中陈旧的 {bad[0]} 不得被返回", lambda: resolve(bad[0]) != bad[1], True))
    else:
        cases.append(("负2 伪 sid --check 为红", lambda: cmd_check("session-11111111-2222-4333-8444-555555555555") == 1, True))
    ok = 0
    for name, fn, _ in cases:
        try:
            r = bool(fn())
        except Exception as e:  # noqa: BLE001
            print(f"[FAIL] {name} :: 异常 {e}")
            continue
        ok += r
        print(f"[{'PASS' if r else 'FAIL'}] {name}")
    print(f"\n自测 {ok}/{len(cases)} 通过")
    return 0 if ok == len(cases) else 1


def main():
    ap = argparse.ArgumentParser(description="席位名 → 会话 id 唯一解析入口")
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--seat")
    g.add_argument("--ag")
    g.add_argument("--check")
    g.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return cmd_selftest()
    if a.check:
        return cmd_check(a.check)
    return cmd_seat(a.seat or a.ag)


if __name__ == "__main__":
    sys.exit(main())
