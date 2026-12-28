#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""关单机制（不靠手工）：每小时把"卡在哪一步"变成"派给谁做什么"。

总裁 2026-12-01T10:3x：「为何 28 号能关，后来不行了，要机制保证，不是手工走后面」

事实（我查的）：
  11-28 一天关 272 张，靠的是陈正飞**手工**批量盖 `dual_sign_na=dec_ruling`（335 张 DEC 卡）。
  之后 11-30 关 0 张、12-01 关 0 张 —— 因为盖完章之后还有三道门（C3 回执 / C4 第二席核验 / C5 证据），
  而唯一能判这三门的 `tools/closure-ready-sweep.py` 是**只读、且没有任何 timer 调度**（grep 无引用）。
  ⇒ 手工一次能推进一层；下一层没人记得，就停在那儿。

本工具做的（机制，不靠人记）：
  ① 逐卡跑 closure_check（**import task-update，不重写谓词**）
  ② 按卡点分桶：C3 回执 / C4 核验 / C5 证据
  ③ C4：机械指派核验席 = 不在 {owner, dispatcher, 已参与} 的独立席（轮转），落核验队列（append-only）
  ④ C3/C5：按 owner 汇总成"请你补 X"清单
  ⑤ --apply 时按**席位**批量发一封（合并投递，不用一卡一封），且只发不代答

红线：
  - 本工具**不写 status=closed**（关单归 VP/派单方，且不得由派单方自核）
  - 核验席指派**排除 owner 与 dispatcher**（RR-05）；排除不了就报"无可指派"，不硬派
"""
import argparse, json, os, subprocess, sys, datetime, collections

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
REG = os.environ.get("TASK_REGISTRY") or os.path.join(ROOT, "data", "task-registry.jsonl")
QUEUE = os.path.join(ROOT, "reports", "close-verify-queue.jsonl")
AGCHAT = os.path.join(ROOT, "tools", "ag-chat.py")
# 可做第二席核验的独立席（按编制：测试/QA/审计/架构；不含执行与派单）
CANDIDATES = ["chenzhengqi", "chenfangse", "chenzhengluo", "chenfangxian", "chenfangjin"]


def load_last(path):
    last = {}
    for line in open(path, encoding="utf-8", errors="replace"):
        line = line.strip()
        if not line:
            continue
        try:
            r = json.loads(line)
        except ValueError:
            continue
        tid = r.get("id") or r.get("task_id")
        if tid:
            last[tid] = r
    return last


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true", help="真发通知（默认只打印计划）")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--batch", type=int, default=20,
                    help="每席本轮最多派几张核验（默认 20）：**一次派 200 张给人 = 等于没派**，"
                         "先把每轮的活压到能做尺寸，多做几轮比一次灌爆有效")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()

    import importlib.util
    spec = importlib.util.spec_from_file_location("tu", os.path.join(ROOT, "tools", "task-update.py"))
    tu = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tu)
    check = getattr(tu, "closure_check", None)
    if check is None:
        print("[close-mech] 缺 task-update.closure_check ⇒ 不自己重写谓词，退出", file=sys.stderr)
        return 2

    last = load_last(REG)
    open_cards = [r for r in last.values()
                  if str(r.get("status") or "").lower() not in ("closed", "done", "cancelled", "canceled", "withdrawn", "rejected")]
    buckets = collections.defaultdict(list)
    ready = []
    unjudgeable = 0
    for r in open_cards:
        tid = r.get("id") or r.get("task_id")
        # ★★ 2026-12-01T10:4x：全量跑 closure_check 太慢（每张要跑门禁/git，1100 张 >20 分钟，挂小时级 timer 不现实）。
        #   先用**必要条件**筛（这两条是 C5/C4 的定义，预筛不会误判成"就绪"）：
        #     无 deliverables 且无 evidence ⇒ 必然卡 C5；verified_by_ag 为空或等于 owner ⇒ 必然卡 C4。
        #   只有两条都过的卡才跑全判据（它们才可能"只差 C1/C2"）。
        _ev = bool(str(r.get("deliverables") or r.get("evidence") or "").strip())
        _v = str(r.get("verified_by_ag") or "").strip()
        _owner = str(r.get("owner_seat") or "").strip()
        if not _ev:
            buckets["C5"].append((tid, r))
            if not (_v and _v != _owner):
                buckets["C4"].append((tid, r))
            continue
        if not (_v and _v != _owner):
            buckets["C4"].append((tid, r))
            continue
        # ★ closure_check 真签名：closure_check(task_id, row, args) → [(pred, ok, detail)]
        #   （我第一版按 check(row) 调，1100 张全进"不可判" —— 判据用错形参＝没判定，不能当成"全都不就绪"）
        try:
            # 判据要的三个引用参数是**命令时输入**（C1/C2 关单引用），台账里没有 ⇒ 传 None 表示"未提供"，
            # closure_check 会把它们判成 C1/C2 不满足，而不是崩掉（崩掉＝不可判，不能当成就绪/不就绪）
            res = check(tid, r, argparse.Namespace(verify="", verified_by="", status="closed",
                                                   reason_msg=None, reviewer_msg=None, confirm_msg=None,
                                                   by="close-mech", note=""))
        except Exception:
            unjudgeable += 1
            continue
        bad = [x for x in (res or []) if not (x[1] if len(x) > 1 else False)]
        if not bad:
            ready.append(tid)
            continue
        for x in bad:
            pred = str(x[0])
            buckets[pred].append((tid, r))

    # ② C4 机械指派
    assign = collections.defaultdict(list)
    _c4 = [x for k in buckets if k.startswith("C4") for x in buckets[k]]
    for i, (tid, r) in enumerate(_c4):
        owner = str(r.get("owner_seat") or "")
        disp = str(r.get("dispatcher") or "")
        pool = [s for s in CANDIDATES if s not in (owner, disp)]
        if not pool:
            assign["__none__"].append(tid)
            continue
        assign[pool[i % len(pool)]].append(tid)

    out = {"ts": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
           "open": len(open_cards), "ready": len(ready), "unjudgeable": unjudgeable,
           "buckets": {k: len(v) for k, v in buckets.items()},
           "assign": {k: len(v) for k, v in assign.items()}}
    _ = out
    if a.json:
        print(json.dumps(out, ensure_ascii=False, indent=1))
    else:
        print("[close-mech] 未关 %d 张｜闭环就绪 %d｜不可判 %d" % (len(open_cards), len(ready), unjudgeable))
        for k in sorted(buckets):
            print("  卡在 %s：%d 张" % (k, len(buckets[k])))
        print("  C4 指派核验席：" + "｜".join("%s %d 张" % (k, len(v)) for k, v in assign.items() if k != "__none__"))
        if assign.get("__none__"):
            print("  ⚠️ 无可指派（owner/dispatcher 占了全部候选）：%d 张" % len(assign["__none__"]))

    if not a.apply:
        print("[close-mech] DRY-RUN：未写队列、未发通知")
        return 0

    os.makedirs(os.path.dirname(QUEUE), exist_ok=True)
    ts = out["ts"]
    with open(QUEUE, "a", encoding="utf-8") as f:
        for seat, tids in assign.items():
            if seat == "__none__":
                continue
            _b = tids[:a.batch] if a.batch else tids
            f.write(json.dumps({"ts": ts, "verifier": seat, "tasks": _b,
                                "pending_total": len(tids), "source": "close-mech"}, ensure_ascii=False) + "\n")
            assign[seat] = _b
    sent = 0
    for seat, tids in assign.items():
        if seat == "__none__" or not tids:
            continue
        body = ("【核验请求】%d 张卡只差 C4（第二席核验）—— 判据：verified_by_ag ≠ owner 且证据可点开。\n"
                "你是机械指派到的独立核验席（不参与执行、不是派单方）。请逐张给结论：\n"
                "  `python3 tools/task-update.py --id <卡号> --status closed --verify \"<你实际核对到什么>\" --verified-by %s`\n"
                "不通过就回 `--status open --reason \"...\"`，别静默跳过。\n清单（前 20 张）：%s" % (
                    len(tids), seat, "、".join(tids[:20])))
        try:
            subprocess.run([sys.executable, AGCHAT, "send", "--to", seat, "--delivery", "defer",
                            "--kind", "ask", "--prio", "p2", "--wait", "0", "--text", body],
                           capture_output=True, text=True, timeout=90)
            sent += 1
        except Exception as e:
            print("  ⚠️ 通知 %s 失败：%s" % (seat, e))
    print("[close-mech] 已写核验队列 %s｜已通知 %d 席" % (QUEUE, sent))
    return 0


if __name__ == "__main__":
    sys.exit(main())
