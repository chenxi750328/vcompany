#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""tools/owner-resolve.py — 台账「负责人」字段的**单点判据**（TSK-DEL-0410）。

背景（审计席 2026-11-21 读 TSK-DEL-0407 判「没有 owner 字段」）：
  - 台账 3717 行里 3643 行写 owner_seat、28 行写 owner，其中 **13 行只有 owner 没有 owner_seat**
  - 工具各读各的字段名 ⇒ 同一张单一边「有主」一边「无主」
  - 这不是数据错，是**判据没单点化**（第 13 类的又一次实例）

口径（VP 2026-11-21 批）：
  唯一权威字段 = owner_seat；历史字段 owner / assignee / executor 只作**回落**，
  且回落必须能被看见（返回 source，调用方要打印 `[legacy-owner]`），不许静默取其一。

用法：
    from owner_resolve import resolve_owner
    owner, source = resolve_owner(row)      # source ∈ {"owner_seat","owner","assignee","executor",None}
    if source and source != "owner_seat":
        print(f"[legacy-owner] 该行只有 {source}={owner}，无 owner_seat")

命令行自检：
    python3 tools/owner-resolve.py --task TSK-DEL-0407
"""
import json
import os

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REGISTRY = os.environ.get("TASK_REGISTRY") or os.path.join(ROOT, "data", "task-registry.jsonl")

# 顺序即判据：权威字段在前，历史字段在后。改顺序 = 改判据，别乱动。
OWNER_FIELDS = ("owner_seat", "owner", "assignee", "executor")


def resolve_owner(row):
    """返回 (负责人, 字段名)。找不到返回 (None, None)。"""
    if not isinstance(row, dict):
        return None, None
    for k in OWNER_FIELDS:
        v = row.get(k)
        if v not in (None, "", "?", []):
            return v, k
    return None, None


def is_legacy(source):
    """是否来自历史字段（调用方据此打印 [legacy-owner]）。"""
    return bool(source) and source != "owner_seat"


def latest_row(path, task_id):
    last = None
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    r = json.loads(line)
                except Exception:
                    continue
                if r.get("id") == task_id:
                    last = r          # 后出现的覆盖前面的 ⇒ 最新行生效
    except OSError:
        return None
    return last


def main():
    ap = _UP(description="台账负责人字段单点判据（TSK-DEL-0410）")
    ap.add_argument("--task", help="查询单个任务 id")
    ap.add_argument("--census", action="store_true", help="统计全库字段分布")
    a = ap.parse_args()
    if a.census:
        # 两个口径都报，别混：
        #   rows         = 物理行数（历史行全部计入，只追加不会变少）
        #   ids_latest   = 按 id 取最新行后统计（**判据口径**：台账以最新行生效）
        n = seat = own = 0
        latest = {}
        with open(REGISTRY, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    r = json.loads(line)
                except Exception:
                    continue
                n += 1
                if r.get("owner_seat"):
                    seat += 1
                if r.get("owner"):
                    own += 1
                if r.get("id"):
                    latest[r["id"]] = r
        lid = legacy_only = none_owner = 0
        for r in latest.values():
            lid += 1
            o, src = resolve_owner(r)
            if not o:
                none_owner += 1
            elif is_legacy(src):
                legacy_only += 1
        print(json.dumps({"rows": n, "rows_owner_seat": seat, "rows_owner": own,
                          "ids_latest": lid, "ids_latest_legacy_only_owner": legacy_only,
                          "ids_latest_no_owner": none_owner},
                         ensure_ascii=False, indent=1))
        return 0
    if a.task:
        row = latest_row(REGISTRY, a.task)
        if not row:
            print("台账里没有 %s" % a.task)
            return 1
        owner, src = resolve_owner(row)
        print(json.dumps({"id": a.task, "owner": owner, "source": src}, ensure_ascii=False))
        if is_legacy(src):
            print("[legacy-owner] 该行只有 %s=%s，无 owner_seat" % (src, owner))
        return 0
    ap.print_help()
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
