#!/usr/bin/env python3
"""会话割接 · 绑定一致性检查（0 token，只读）
规范：docs/04-ops/会话割接与交接规范_V1.md §4
用法：
  python3 tools/session-cutover-check.py --phase pre --new <新sid> [--clone chenzhengqi]
      # 切换前（隔离期）：新 sid 不得出现在任何投递地址（clones.json sid_current + 派单视图）
  python3 tools/session-cutover-check.py --phase post --new <新sid> [--old <老sid>] [--clone chenzhengqi]
      # 切换后：老 sid 残留=0，且 clones.json sid_current 必须已指向新 sid（切换完成）
退出码：0=绿（隔离完好 / 残留0）；1=红（隔离已破 / 残留存在 / 切换未完成）；2=参数/读取错误
TSK-DEL-0599（2026-11-26 修）：
  - 误绿（主）：isolation_check 只查派单视图、不查 clones.json sid_current ⇒ 提前登记
    （sid_current→新）+ 派单视图仍老 ⇒ 报绿，但 ag-chat 已投递到新会话 ⇒ 隔离期已破。
    修：pre 相增查 clones.json 全部 clone 的 sid_current。
  - 误红（次）：pre 相缺 --new 时 new 取自 sid_current（隔离期=老 sid）⇒ 误报「隔离已破」。
    修：pre 相强制显式 --new（缺则 rc=2 NEW_SID_REQUIRED）。
  - post 同类误绿：派单视图全新但 sid_current 仍老 ⇒ 「残留0」误绿。
    修：post 相在显式 --new 时校验 sid_current==新。
  - 报告自报 scope（判什么 / 不判什么：不判会话内容完整性、不判日程随迁）。
退出码捕获纪律（2026-11-26 管道假象教训）：紧邻赋值 `cmd; rc=$?`；
  禁止 `cmd | head` 取 $?（$? 会是管道最后一个命令的，不是被测命令的）。
夹具自证：python3 tools/_test-cutover-check-0599.py（6 夹具，红→绿；修前 --expect broken）
"""
import argparse, json, os, sys

ROOT = os.environ.get("CUTOVER_ROOT", "/home/cx/dptest")
BIND_FILES = [
    "config/dispatch/roster.json",
    "config/dispatch/sessions.json",
    "config/fault-watchdog.json",
    "tools/feishu-bridge/decide-server.py",
    "tools/msg-budget.py",
    "reports/smartag-roster.json",   # task-sign 的 dispatcher 会话来源（2026-11-19 补：曾因漏检导致签名全断）
]
OPTIONAL = ["tools/cerebellum.py"]   # 允许保留 1 处兜底

SCOPE = {
    "checks": [
        "clones.json sid_current（投递地址真源，ag-chat 按此路由）：pre=任何 clone 不得指向新 sid（提前登记=隔离已破）；post=被切 clone 必须指向新 sid（切换完成）",
        "BIND_FILES 派单视图（roster/sessions/fault-watchdog/decide-server/msg-budget/smartag-roster）：pre=新 sid 不得出现；post=老 sid 不得出现（sid_history 为合法记录，不算残留）",
    ],
    "not_checks": [
        "会话内容完整性（新会话是否真的带上下文）→ 第4步 6 题失忆验证",
        "日程随迁（会话级 schedule 不自动跟到新会话）→ 盘点重建",
        "记忆 / outbox / 台账 / 信箱（业务态，不是投递地址）",
    ],
}


def _clones(root):
    try:
        data = json.load(open(os.path.join(root, "config/agnet/clones.json"), encoding="utf-8"))
    except Exception:
        return []
    items = data if isinstance(data, list) else (data.get("clones") or data.get("items") or [])
    return [it for it in items if isinstance(it, dict)]


def sid_of(clone_id, root=ROOT):
    for it in _clones(root):
        if it.get("clone_id") == clone_id:
            return str(it.get("sid_current") or "").strip() or None
    return None


def _current_sids(root=ROOT):
    """所有 clone 的当前 sid 集合 —— 这些 id 不是残留，是被别人正在用（会话号复用，2026-11-19 DP 判据）"""
    return {str(it.get("sid_current")).strip() for it in _clones(root) if it.get("sid_current")}


def history_of(clone_id, root=ROOT):
    for it in _clones(root):
        if it.get("clone_id") == clone_id:
            return [h.get("sid") for h in (it.get("sid_history") or []) if isinstance(h, dict)]
    return []


def count_refs(sid, root=ROOT):
    rows = []
    for f in BIND_FILES + OPTIONAL:
        p = os.path.join(root, f)
        if not os.path.exists(p):
            continue
        n = open(p, encoding="utf-8", errors="ignore").read().count(sid)
        if n:
            rows.append((f, n))
    return rows


def isolation_check(new_sid, root=ROOT):
    """隔离期检查（规范 §2.5，总裁 2026-11-19 定；TSK-DEL-0599 2026-11-26 修）：
    切换前，新会话不得出现在任何投递地址里 —— 其他 AG 必须仍然只看到老会话。
    投递地址有两处（0599 前只查 B，漏了 A ⇒ 误绿）：
      A. clones.json 任一 clone 的 sid_current == new_sid ⇒ 提前登记，隔离期已破（ag-chat 已投递到新会话）
      B. BIND_FILES 任一派单视图文件出现 new_sid ⇒ 泄漏
    返回 (ok, hits)
    """
    hits = []
    for it in _clones(root):
        if str(it.get("sid_current") or "").strip() == new_sid:
            hits.append({"where": "clones.json(sid_current)", "clone": it.get("clone_id"), "count": 1})
    for f in BIND_FILES:
        p = os.path.join(root, f)
        if not os.path.exists(p):
            continue
        try:
            n = open(p, encoding="utf-8").read().count(new_sid)
        except Exception:
            continue
        if n:
            hits.append({"where": f, "count": n})
    return (len(hits) == 0), hits


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--old"); ap.add_argument("--new"); ap.add_argument("--clone", default="main")
    ap.add_argument("--phase", choices=["pre", "post"], default=None,
                    help="pre=切换前（校验隔离期：新 sid 不得出现在任何投递地址）; post=切换后（校验老 sid 残留 0 + sid_current 已切）")
    a = ap.parse_args()
    if a.phase == "pre":
        # 0599 误红修：隔离期 sid_current 仍是老 sid，sid_of() 取到的是老 sid ⇒ 误报「隔离已破」；
        # pre 相必须显式 --new
        if not a.new:
            print(json.dumps({"phase": "pre", "ok": False, "code": "NEW_SID_REQUIRED",
                              "reason": "pre 相必须显式 --new <新sid>：隔离期 clones.json sid_current 仍是老 sid，不能当新 sid 用",
                              "scope": SCOPE}, ensure_ascii=False, indent=1))
            return 2
        new = a.new
        ok, hits = isolation_check(new, ROOT)
        print(json.dumps({"phase": "pre", "new": new, "isolation_ok": ok, "leaked_in": hits,
                          "meaning": "新会话出现在任何投递地址（clones.json sid_current 或派单视图）= 隔离期被破坏（其他 AG 已能看到它）",
                          "scope": SCOPE}, ensure_ascii=False, indent=1))
        return 0 if ok else 1
    new = a.new or sid_of(a.clone, ROOT)
    if not new:
        print(json.dumps({"ok": False, "code": "NO_NEW_SID"}, ensure_ascii=False)); return 2
    live = _current_sids(ROOT)
    hist = [s for s in history_of(a.clone, ROOT) if s and s != new]
    skipped_live = [s for s in hist if s in live]
    olds = [a.old] if a.old else [s for s in hist if s not in live]
    report = {"phase": a.phase or "post", "new": new, "old_checked": olds,
              "skipped_live": skipped_live, "residual": {}, "optional": {}}
    bad = 0
    # 0599：post 相也校验 clones.json 一致性 —— sid_current 必须已指向新 sid（切换完成），
    # 否则「残留0」可能是误绿（视图切了、投递地址没切）
    if a.new:
        cur = sid_of(a.clone, ROOT)
        if cur and cur != new:
            report["clones_json"] = {"clone": a.clone, "sid_current": cur, "expected": new,
                                     "finding": "sid_current 仍指向老会话，切换未完成（投递地址仍指向老会话）"}
            bad += 1
    for old in olds:
        refs = count_refs(old, ROOT)
        hard = [(f, n) for f, n in refs if f not in OPTIONAL]
        soft = [(f, n) for f, n in refs if f in OPTIONAL]
        if hard:
            report["residual"][old] = hard; bad += len(hard)
        if soft:
            report["optional"][old] = soft
    report["ok"] = bad == 0
    report["scope"] = SCOPE
    print(json.dumps(report, ensure_ascii=False, indent=1))
    return 0 if bad == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
