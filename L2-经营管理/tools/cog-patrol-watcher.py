#!/usr/bin/env python3
"""cog-patrol-watcher.py —— 零 token 机械增量探针（小脑）。

职责：每 10 分钟读四个账本行数，与 .last-pickup 比较；有增量则写触发文件。
不做任何 LLM 调用，不做闭环处置。

水位推进策略（TSK-DEL-0371）：
  - 默认**自动 ack**：本次增量里的批注若全部已有回复（replies.target 命中）且未处于
    open 状态，则视为已闭环，直接把当前行数写回 .last-pickup（无需人工 --ack）。
    自动 ack **必须留痕**：patrol-delta.jsonl 记录
    {ts, auto_acked:true, pickup_before, pickup_after, consumed_seqs, consumed_count}，
    可回溯「推进了多少、吞了哪几条」。
  - 仍有未回复批注 → 不自动推进，trigger=true，且 open_annotations 只列未回复者
    （已闭环的批注不再算进告警）。
  - `--no-auto-ack`：关闭自动推进（只报不推，调试/排查用）。
  - `--ack`：人工强制推进水位（即使有未回复项也推进，需显式）；记录同款留痕（auto_acked=false）。
  - `--ack` 与 `--no-auto-ack` **互斥**：同时传 → argparse rc=2（不猜意图）。

口径局限（重要）：本工具用 "seq ∈ replies.target" 近似「已回复」，不判断回复内容是否
真正解决问题。若回复是「我再看看」之类，仍会被当作已回复而随水位吞掉；
缓解 = auto_acked 的 consumed_seqs 留痕，出问题可回捞复查。

参数严格化（TSK-DEL-0371）：未知参数 → argparse 直接 rc=2，且在任何写盘之前退出。

复算：
  python3 tools/cog-patrol-watcher.py                  # 输出一行 JSON（自动 ack 时 trigger=false）
  python3 tools/cog-patrol-watcher.py --ack            # 显式推进水位（写 .last-pickup）
  python3 tools/cog-patrol-watcher.py --no-auto-ack    # 关闭自动推进（旧行为）
  cat reports/patrol-trigger.json                      # 每次运行都写；trigger 字段为准

设计判据：增量 = 当前行数 - .last-pickup 行数。无增量则不触发；
未回复批注 = seq ∉ replies.target 且 seq ∉ closes(status=closed)。
"""
import datetime
import json
import os
import pathlib
import sys
import time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from closes_test_flag import is_test_row

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

BASE = pathlib.Path(os.environ.get("PATROL_BASE", "/home/cx/dptest/reviews-site/data"))
OUT = pathlib.Path(os.environ.get("PATROL_OUT", "/home/cx/dptest/reports/patrol-trigger.json"))
LEDGER = pathlib.Path(os.environ.get("PATROL_LEDGER", "/home/cx/dptest/reports/patrol-delta.jsonl"))

FIELDS = {"ann": "annotations.jsonl", "rep": "replies.jsonl",
          "cl": "closes.jsonl", "verd": "verdicts.log.jsonl"}


def counts():
    out = {}
    for k, v in FIELDS.items():
        p = BASE / v
        out[k] = sum(1 for _ in p.open(encoding="utf-8")) if p.exists() else 0
    return out


def last():
    p = BASE / ".last-pickup"
    if not p.exists():
        return {}
    try:
        return {k: int(v) for k, v in (x.split("=") for x in p.read_text(encoding="utf-8").strip().split(":"))}
    except Exception:
        return {}


def _iter_jsonl(name):
    p = BASE / name
    if not p.exists():
        return
    for line in p.open(encoding="utf-8"):
        line = line.strip()
        if not line:
            continue
        try:
            yield json.loads(line)
        except Exception:
            continue


def replied_targets():
    """replies.target 命中集合（批注 seq 已有回复）。"""
    return {r.get("target") for r in _iter_jsonl("replies.jsonl") if r.get("target") is not None}


def closed_seqs():
    """closes 中「仍闭环」的批注 seq 集合。

    2026-11-27 修 BUG（TSK-DEL-0606 同源）：closes.jsonl 的 `seq` 是**行序号**，
    批注键是 `target`（真源口径见 tools/decision-sheet.py:119「按 target 聚合取最后一行」）。
    原实现拿 `seq` 当批注号 ⇒ 2026-10-26 的旧行（seq=80 target=41 / seq=83 target=43）
    把**今天新落的批注 80/83 误判为已闭环**。改为按 target 聚合、末行为真值。
    """
    last = {}
    for c in _iter_jsonl("closes.jsonl"):
        if is_test_row(c):
            continue
        key = c.get("target") if c.get("target") is not None else c.get("seq")
        if key is None:
            continue
        last[key] = c          # 同 target 末行为真值
    return {k for k, c in last.items() if str(c.get("status") or "") == "closed"}


def unreplied_annotations():
    """未回复且未关闭的批注（按 seq 去重，保持出现顺序）。"""
    targets = replied_targets()
    closed = closed_seqs()
    seen = set()
    out = []
    for a in _iter_jsonl("annotations.jsonl"):
        seq = a.get("seq")
        if seq is None or seq in targets or seq in closed:
            continue
        if seq in seen:
            continue
        seen.add(seq)
        out.append(a)
    return out


def write_pickup(cur):
    """把当前行数写回 .last-pickup（水位推进）。原子替换，避免并发读读到半截文件。"""
    p = BASE / ".last-pickup"
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(":".join("%s=%d" % (k, cur[k]) for k in FIELDS), encoding="utf-8")
    os.replace(tmp, p)
    os.chmod(p, 0o664)


def consumed_seqs_from(start_index):
    """本次水位推进「吞掉」的批注 seq（append-only：取第 start_index 行起的新批注）。
    用于 auto ack 留痕，出问题可回捞。"""
    seqs = []
    for i, a in enumerate(_iter_jsonl("annotations.jsonl")):
        if i < start_index:
            continue
        if a.get("seq") is not None:
            seqs.append(a.get("seq"))
    return seqs


def append_ledger(rec):
    LEDGER.parent.mkdir(parents=True, exist_ok=True)
    with LEDGER.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(rec, ensure_ascii=False) + "\n")


def build_parser():
    ap = _UP(
        prog="cog-patrol-watcher.py",
        description="零 token 机械增量探针（自动 ack 已闭环增量）",
    )
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--ack", action="store_true",
                   help="人工强制推进水位（即使有未回复项也推进，需显式）")
    g.add_argument("--no-auto-ack", action="store_true",
                   help="关闭自动推进（只报不推，调试/排查用）")
    return ap


SNAP = pathlib.Path(os.environ.get("PATROL_SNAPSHOT", "/home/cx/dptest/data/health/snapshot.json"))
STALE_S = 300  # 与 serve.py 一致：stale 阈值 ≥ 2×采集周期（现 2min）


def read_infra_snapshot():
    """TSK-DEL-0384 巡检同读：只读单一真源快照，不再自行探测。
    返回 {ts, age_s, stale, down, degraded}；快照缺失时 available=False（不冒充正常）。"""
    try:
        st = SNAP.stat()
        data = json.loads(SNAP.read_text(encoding="utf-8"))
    except Exception as e:
        return {"available": False, "reason": type(e).__name__, "file": str(SNAP)}
    age = round(time.time() - st.st_mtime, 1)
    summ = data.get("summary") or {}
    return {"available": True, "file": str(SNAP), "ts": data.get("ts"),
            "age_s": age, "stale": age > STALE_S,
            "down": summ.get("down") or [], "degraded": summ.get("degraded") or []}


def main(argv=None):
    # 严格参数：未知参数 / --ack 与 --no-auto-ack 同传 → argparse rc=2，写盘前退出。
    args = build_parser().parse_args(argv)

    now = datetime.datetime.now().isoformat()
    cur = counts()

    if args.ack:
        before = last()
        write_pickup(cur)
        rec = {"ts": now, "ack": True, "auto_acked": False,
               "pickup_before": before, "pickup_after": dict(cur),
               "consumed_seqs": consumed_seqs_from(before.get("ann", 0))}
        append_ledger(rec)
        print(json.dumps(rec, ensure_ascii=False))
        return 0

    prev = last()
    delta = {k: cur[k] - prev.get(k, 0) for k in cur}
    changed = {k: v for k, v in delta.items() if v}

    infra = read_infra_snapshot()
    rec = {"ts": now, "counts": cur, "delta": changed, "trigger": bool(changed),
           "auto_acked": False, "infra": infra}
    if infra.get("available") and (infra.get("stale") or infra.get("down")):
        rec["infra_alert"] = {"stale": infra.get("stale"), "age_s": infra.get("age_s"),
                              "down": infra.get("down")}
    open_list = []
    if changed:
        unreplied = unreplied_annotations()
        if not unreplied and not args.no_auto_ack:
            # 增量全部已回复 → 自动推进水位，不再告警；必须留痕（吞了哪几条可回溯）
            write_pickup(cur)
            consumed = consumed_seqs_from(prev.get("ann", 0))
            rec["trigger"] = False
            rec["auto_acked"] = True
            rec["pickup_before"] = prev
            rec["pickup_after"] = dict(cur)
            rec["consumed_seqs"] = consumed
            rec["consumed_count"] = len(consumed)
        else:
            rec["trigger"] = True
            open_list = [
                {"seq": a.get("seq"), "doc": a.get("doc"), "severity": a.get("severity"),
                 "text": str(a.get("text", ""))[:120]} for a in unreplied
            ]
            rec["open_annotations"] = open_list

    # 每次都写：否则拾取后旧的 trigger:true 残留，巡检会误判「有增量」。
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(rec, ensure_ascii=False, indent=2), encoding="utf-8")
    LEDGER.parent.mkdir(parents=True, exist_ok=True)
    with LEDGER.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
    print(json.dumps(rec, ensure_ascii=False))
    return 0 if not rec["trigger"] else 2


if __name__ == "__main__":
    sys.exit(main())
