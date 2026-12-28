#!/usr/bin/env python3
"""tools/check-receipt.py — 校验任务完成回执（VP 验收前置门禁）

背景（总裁 2026-11-02）：
  「任务完成输出里强制要求」——AG 干完必须留下**结构化回执**，否则 VP 只能去翻会话日志，
  等于没有回执。回执三件套：
    ① data/<ag>/outbox/<task_id>.json   结构化回执（交付件/自查/待裁项/证据）
    ② 台账 task-update --status done    状态流转
    ③ 待裁项已上台（stage-president-item.py 的 id 能对上队列）

用法：
  python3 tools/check-receipt.py --task TSK-DEL-0330
  python3 tools/check-receipt.py --task TSK-DEL-0330 --json
退出码：0 = 齐；1 = 缺项（列出缺什么）
"""
import glob
import json
import os
import re
import sys

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

BASE = os.environ.get("CHECK_RECEIPT_ROOT") or "/home/cx/dptest"   # 夹具可指向 /tmp（与 TASK_REGISTER_ROOT 同口径）
QUEUE = os.path.join(BASE, "reports/president-pending-queue.jsonl")
REGISTRY = os.path.join(BASE, "data/task-registry.jsonl")

REQUIRED = ["task_id", "ag", "status", "deliverables", "acceptance_selfcheck", "staged_rulings", "finished_at"]

# TSK-DEC-0423=A（总裁 2026-11-22 18:51 裁）：回执加 created_ts / assigned_ts。
# 「旧回执不回改」⇒ 分界时刻之前的回执只提示、不判红；之后缺字段即判红。
NEW_FIELDS = ["created_ts", "assigned_ts"]
CUTOFF_ISO = "2026-11-22T19:00:00+08:00"


def _resolve_owner(owner):
    """owner_seat 自由文本 → 唯一席位目录（只做名字解析，不跨席顶包）。

    2026-11-25（TSK-DEL-0484 AC4 第四处）：owner 常写成中文名/别名
    （『陈正飞』『test(陈正齐)』『chenxiaojiu (VP)』），直接拼 data/<owner> 找不到目录。
    只读 config/dispatch/roster.json 做名字→id 解析（不内置名单，避免第二真源）：
      · data/<owner>/outbox 存在 ⇒ 直接用 owner；
      · roster 解析到**唯一**席位 ⇒ 用那个席位目录（仍不许别的席位顶包）；
      · 解析到 0 个或多个 ⇒ (None, info)，调用方判红、不猜。
    """
    raw = str(owner or "").strip()
    out = {"raw": raw, "by": None, "hits": []}
    if not raw:
        return None, out
    if os.path.isdir(os.path.join(BASE, "data", raw, "outbox")):
        out["by"] = "dir"
        return raw, out
    try:
        d = json.load(open(os.path.join(BASE, "config", "dispatch", "roster.json"), encoding="utf-8"))
        seats = [s for s in (d.get("ags") or []) if isinstance(s, dict) and s.get("id")]
    except Exception:
        seats = []
    tokens = set(re.split(r"[^A-Za-z0-9_-]+", raw))
    hits = set()
    for s in seats:
        nm = str(s.get("name") or "")
        sid = str(s.get("id") or "")
        if (nm and nm in raw) or (sid and sid in tokens):
            hits.add(sid)
    out["hits"] = sorted(hits)
    if len(hits) == 1:
        out["by"] = "roster"
        return hits.pop(), out
    return None, out


def find_receipt(task_id, owner=None):
    """按 owner 收口取回执（2026-11-24 修，见 TSK-DEL-0513 族）。

    原实现的三个缺陷：
      1) 不看 owner —— 第二席核验回执（`<task>-2ndseat-verify-*.json`）会顶替执行席自己的回执；
      2) glob 首个命中即返回 —— 目录遍历顺序由文件系统决定，**同一张单可能时红时绿**；
      3) 静默选择 —— 调用方不知道存在多份候选。

    新规则（不放松任何判据，只让"取哪份"变得确定且可见）：
      · 给定 owner：只认 `data/<owner>/outbox/<task>.json`；没有就返回缺失，**不许兄弟文件顶包**；
      · 未给 owner：优先同名 `<task>.json`（排除 -2ndseat-verify / .progress 等兄弟件）；
        再没有则取排序后第一份，但 `info["chosen_by"]="ambiguous-first"`，调用方必须提示。
    返回 (path, rec, info)。
    """
    cands = []
    for p in sorted(glob.glob(os.path.join(BASE, "data/*/outbox/*.json"))):
        try:
            d = json.load(open(p, encoding="utf-8"))
        except Exception:
            continue
        if d.get("task_id") == task_id:
            cands.append((p, d))
    info = {"candidates": [p for p, _ in cands], "chosen_by": None}
    if not cands:
        return None, None, info

    exact_name = f"{task_id}.json"
    if owner:
        seat, oinfo = _resolve_owner(owner)
        if seat is None:
            info["chosen_by"] = "owner-unresolved"
            info["owner_raw"] = str(owner)
            info["owner_hits"] = oinfo.get("hits") or []
            return None, None, info
        info["owner_seat"] = seat
        want = os.path.abspath(os.path.join(BASE, "data", seat, "outbox", exact_name))
        for p, d in cands:
            if os.path.abspath(p) == want:
                info["chosen_by"] = "owner"
                return p, d, info
        # 2026-11-24（TSK-DEL-0484 AC4 复核③）：owner 指定时**不再回退**。旧实现回退到
        # "精确同名"只比对 basename、不校验文件在哪一席目录 ⇒ 改派场景下旧执行席 outbox 里
        # 的 <task>.json 会被当成新 owner 的回执（"人换了、账没换"也判绿）。owner 路径缺 =
        # 无执行者回执（红），被忽略的兄弟件列进 warnings 供排查、不顶包。
        info["chosen_by"] = "owner-missing"
        return None, None, info

    for p, d in cands:
        if os.path.basename(p) == exact_name:
            info["chosen_by"] = "exact-name"
            return p, d, info
    info["chosen_by"] = "ambiguous-first"
    return cands[0][0], cands[0][1], info


def task_status(task_id):
    last = None
    try:
        for ln in open(REGISTRY, encoding="utf-8"):
            ln = ln.strip()
            if not ln:
                continue
            try:
                r = json.loads(ln)
            except Exception:
                continue
            if r.get("id") == task_id:
                last = r.get("status")
    except Exception:
        pass
    return last


def queued_ids():
    """上台 id 集合（TSK-DEC-20261159 统一真源）：
    旧口径只认 queue（V5 前 stage 写 queue）；V5 起 stage 经 task-register 写 registry，
    queue 仅兜底。回执里的 staged_rulings 必须能在「queue ∪ registry」里找到。"""
    ids = set()
    for path in (QUEUE, REGISTRY):
        try:
            for ln in open(path, encoding="utf-8"):
                ln = ln.strip()
                if not ln:
                    continue
                try:
                    ids.add(json.loads(ln).get("id"))
                except Exception:
                    continue
        except Exception:
            pass
    return ids


# 未来时「证据」= 没做就说做了（TSK-DEL-0366 的教训：设计交付冒充实现交付）
FUTURE_TENSE = ("实现后", "落地后", "待实现", "将来", "计划中", "后续补", "TODO", "待补", "拟")


def future_tense_evidence(sc):
    """自查证据里出现未来时表述 ⇒ 那不是证据，是计划。返回可疑项。"""
    bad = []
    for x in sc or []:
        ev = str((x or {}).get("evidence") or "")
        for w in FUTURE_TENSE:
            if w in ev:
                bad.append({"item": (x or {}).get("item"), "evidence": ev, "word": w})
                break
    return bad


def check(task_id, owner=None):
    problems = []
    warns = []
    path, rec, info = find_receipt(task_id, owner)
    if not path:
        _cb = info.get("chosen_by")
        if _cb == "owner-unresolved":
            problems.append(
                f"owner 无法解析到唯一席位：{info.get('owner_raw') or owner}"
                f"（roster 命中 {info.get('owner_hits') or '无'}）⇒ 按 AC4 判红，不猜")
        elif _cb == "owner-missing":
            _seat = info.get("owner_seat") or str(owner)
            sibs = [p.replace(BASE + "/", "") for p in info.get("candidates") or []]
            problems.append(
                f"无执行者回执：data/{_seat}/outbox/{task_id}.json 不存在"
                f"（已忽略 {len(sibs)} 份兄弟回执，不顶包：{sibs}）")
            if sibs:
                warns.append(f"兄弟回执 {len(sibs)} 份均不顶包：{sibs}（owner 路径缺失，按 AC4 判红）")
        else:
            problems.append(f"缺回执：data/*/outbox/<{task_id}>.json 不存在")
    else:
        sibs = [p.replace(BASE + "/", "") for p in (info.get("candidates") or [])
                if os.path.abspath(p) != os.path.abspath(path)]
        if sibs:
            warns.append(f"存在兄弟回执 {len(sibs)} 份，本次采用 {path.replace(BASE + '/', '')}"
                         f"（依据 {info.get('chosen_by')}）：{sibs}")
        if info.get("chosen_by") == "ambiguous-first":
            warns.append("未指定 --owner 且无同名回执，按排序取首份；建议显式给 --owner 以免判据漂移")

        for k in REQUIRED:
            if k not in rec:
                problems.append(f"回执缺字段：{k}")
        if rec.get("status") not in ("done", "closed"):
            problems.append(f"回执 status={rec.get('status')}（应为 done/closed）")
        sc = rec.get("acceptance_selfcheck") or []
        # 2026-11-25 陈正齐实测（TSK-DEL-0537）：acceptance_selfcheck 若写成 dict
        # （而不是 list[{ok,item,evidence}]），原实现 `for x in sc` 遍历的是 dict 的 key
        # （字符串），随后 `x.get("ok")` 抛 AttributeError ⇒ **整个门禁以 traceback 退出**。
        # 门禁工具不该这样死：形状错必须记成 problems 判红，并说清期望 schema，
        # 否则调用方看到 traceback 只会以为"环境坏了"，不会意识到是自己回执写错形状。
        if isinstance(sc, dict):
            problems.append("回执 acceptance_selfcheck 形状错：应为 list[{ok,item,evidence}]，"
                            "实际是 dict（键: %s）" % ", ".join(list(sc)[:6]))
            sc = []
        elif sc and not isinstance(sc, list):
            problems.append("回执 acceptance_selfcheck 形状错：应为 list，实际是 %s" % type(sc).__name__)
            sc = []
        else:
            # 列表里混进非 dict 元素（如字符串）也要判红而不是崩
            _bad = [i for i, x in enumerate(sc) if not isinstance(x, dict)]
            if _bad:
                problems.append("回执 acceptance_selfcheck 第 %s 项不是对象（应为 {ok,item,evidence}）"
                                % ", ".join(str(i + 1) for i in _bad[:5]))
                sc = [x for x in sc if isinstance(x, dict)]
        if sc and any(not x.get("ok") for x in sc):
            problems.append("自查有未通过项，不能报完成")
        ft = future_tense_evidence(sc)
        for x in ft:
            problems.append(f"自查证据是未来时（『{x['word']}』）：{str(x['evidence'])[:60]} ⇒ 改为实际跑过的命令/文件/数字")
        staged = rec.get("staged_rulings") or []
        qids = queued_ids()
        for raw in staged:
            # 2026-11-24 修：staged_rulings 实际存在两套写法——字符串、以及 dict
            # （{'stage_id': ...} 见 TSK-DEC-20261148；{'id': ...} 见 20261164/20261166/DEL-20261198）。
            # 原实现直接 `if sid not in qids`，遇 dict 抛 TypeError: unhashable type: 'dict'，
            # 使 check-receipt 整体崩掉；而 task-update C3 只认 returncode==0 ⇒ 这 4 张单关单通路被硬堵，
            # 屏上还只显示 traceback、不显示缺哪项。现改为先规范化，取不到 id 记为不合格项，不再崩。
            sid = raw
            if isinstance(raw, dict):
                sid = raw.get("id") or raw.get("stage_id") or raw.get("rul_id")
                if not sid:
                    problems.append(f"staged_rulings 条目无法解析出 id：{str(raw)[:80]}")
                    continue
            sid = str(sid).strip()
            if not sid:
                problems.append(f"staged_rulings 含空 id 条目：{str(raw)[:80]}")
                continue
            if sid not in qids:
                problems.append(f"待裁项未上台或 id 不存在：{sid}")


        # TSK-DEC-0423=A：新字段校验（旧回执只提示，不回改）
        legacy = str(rec.get("finished_at") or "") < CUTOFF_ISO
        for k in NEW_FIELDS:
            if k not in rec or rec.get(k) in (None, ""):
                msg = "缺 " + k + "（TSK-DEC-0423 起必填）"
                # assigned_ts 允许"查不到就空"：台账无派发时刻时写 null + source=unavailable，
                # 不许编时间。这条只提示不判红（判据：字段存在且来源可解释）。
                if k == "assigned_ts" and str(rec.get("assigned_ts_source") or "").strip().startswith("unavailable"):
                    warns.append(msg + "｜台账无派发时刻，已标 source=unavailable（不编时间）")
                elif legacy:
                    warns.append("旧回执不回改：" + msg)
                else:
                    problems.append(msg)

    st = task_status(task_id)
    if st is None:
        problems.append("台账查不到该 task_id")
    elif st not in ("done", "closed", "verified"):
        problems.append(f"台账状态仍为 {st}（应 done/closed/verified）")

    return {"task_id": task_id, "receipt": path, "status": st,
            "problems": problems, "warnings": warns, "ok": not problems}


def main():
    ap = _UP()
    ap.add_argument("--task", required=True)
    ap.add_argument("--owner", default=None, help="owner 席位 id：只认 data/<owner>/outbox/<task>.json，不许兄弟回执顶包")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    r = check(args.task, owner=args.owner)
    if args.json:
        print(json.dumps(r, ensure_ascii=False, indent=1))
    else:
        print(("✅ 回执齐备" if r["ok"] else "❌ 回执不全") + f"  task={args.task}  台账状态={r['status']}")
        for w in r.get("warnings") or []:
            print("   ⚠️ ", w)
        for p in r["problems"]:
            print("   -", p)
    return 0 if r["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
