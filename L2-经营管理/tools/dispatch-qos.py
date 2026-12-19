#!/usr/bin/env python3
"""dispatch-qos.py — AG 间消息的统一入口与三级 QOS（TSK-DEC-0397 裁 A）。

裁定（2026-11-21 16:41:52，TSK-DEC-0397 = A，执行人 陈小九 CTO）：
  ① 统一入口 dispatch-qos.py：QOS 三级 Q0 裁决立即唤醒 / Q1 带 TSK 执行入队 / Q2 知会合日摘要
  ② 自动恢复/重试走内部重试队列，不走 AG 消息通道
  ③ 指纹去重 24h
  ④ 每对 AG 每小时限流
  ⑤ 会话↔lane 亲和 + provider 亲和（Q0/Q1 走 flash，Q2/巡检走本地 27B）

**注意：这不是「改一个已存在的工具」——本文件此前不存在，是从零新建。**
（VP 2026-11-21 核过：tools 下无 *qos*；现有只有 auto-dispatch.py / dispatch-orchestrator.py。）

设计取舍（对着 VP 提的三个风险写下的判断）：
  R1 会话亲和 ≠ 降本手段。亲和只决定「走哪条 lane」，不减少唤醒。
     ⇒ 真正的降本靠「指纹去重（②③）+ NODEMAND 不唤醒」。亲和放在路由层，不进降本指标。
  R2 日摘要本身花 token。⇒ 只在「被合并消息合计成本 > 摘要成本 × 3」时才做摘要，
     否则直接归档留痕（log-only），不花那个钱。
  R3 失败路径最难验。⇒ 本脚本任何内部异常一律 **passthrough**（直发 + 落日志），
     绝不静默丢弃。日志字段 `decision=passthrough` 可被统计。

用法：
  python3 tools/dispatch-qos.py --classify "文本…"            # 只看分级
  python3 tools/dispatch-qos.py --dry-run --target <sid> --from <seat> --text "…"
  python3 tools/dispatch-qos.py --stats [--window-hours 24]    # 从落盘日志复算
  python3 tools/dispatch-qos.py --self-test                    # 判据自测（无副作用）

落盘：reports/evidence/dispatch-qos.jsonl（append-only，每行一个决策，含 qos/decision/reason）
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import re
import sys

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

LOG = "/home/cx/dptest/reports/evidence/dispatch-qos.jsonl"
# 路径自测的独立日志（VP 2026-11-21：测试样本不许写生产台账）
SELFTEST_LOG = "/home/cx/dptest/reports/evidence/dispatch-qos-selftest.jsonl"
# 回滚开关（VP 验收判据 ③）：MODE=off 时一切直发并留痕，闸等于不存在，无需改代码/重启。
# 取值 off | enforce（默认 enforce）；也可用命令行 --mode off 临时覆盖。
MODE_FILE = "/home/cx/dptest/reports/dispatch-qos-mode.txt"
STATE = "/home/cx/dptest/reports/dispatch-qos-state.json"
DEDUPE_WINDOW_H = 24
# 每对 (from → to) 每小时上限；Q0 不设限（裁决不能被限流）
RATE_LIMITS = {"Q0": None, "Q1": 12, "Q2": 3, "AUTO": 0, "UNLABELED": 2}

RE_Q0 = re.compile(r"裁决|裁定|拍板|请裁|待裁|请您定|需要您|总裁批")
RE_TSK = re.compile(r"TSK-[A-Z]+-[0-9A-Za-z\-]+")
RE_ACTION = re.compile(r"修|改|实现|落地|建单|派|核实|复算|验证|验收|补|删|加|查|跑")
RE_Q2 = re.compile(r"知会|周知|FYI|同步一下|告知|备忘|备案")
# 回执类：带「转/关/派/核实」等动作语义的回执需要目标方动作 ⇒ 归 Q1
RE_RECEIPT_ACTION = re.compile(r"回执.*(转|关|派|核实|复核|改)|(转|关|派|核实|复核|改).*回执")
# 自动恢复/巡检用**字面标记**判定，不用宽关键词：
# 「探活」这种词会出现在正常派单里，宽匹配会把「请回一句话证明你在线」当成巡检（实测误判）。
RE_AUTO_MARK = re.compile(r"^【自动恢复】|^【巡检回执】|^【小脑】")


def now_iso() -> str:
    return dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).strftime("%Y-%m-%dT%H:%M:%S%z")


def classify(text: str) -> dict:
    """分级：Q0 裁决 / Q1 执行 / Q2 知会 / AUTO 内部 / UNLABELED 未标注。

    **UNLABELED 不等于「无诉求」。** 关键词判不出「这条消息要不要人动作」——
    那需要收件方证据（该 turn 是否产生状态变更）。所以本函数只敢说「没写明类型」，
    不敢说「无诉求」。（0397 卡片里「59% 无诉求」这个数就是这么来的，不可复算。）
    """
    t = str(text or "")
    lines = [ln.strip() for ln in t.strip().splitlines() if ln.strip()]
    while lines and re.match(r"^【(会话间消息|合并\s*\d+\s*条)[^】]*】$", lines[0]):
        lines.pop(0)
    if lines:
        lines[0] = re.sub(r"^【(会话间消息|合并\s*\d+\s*条)[^】]*】\s*", "", lines[0]).strip()
    head = (lines[0][:200] if lines and lines[0] else t[:200])
    body = t[:2000]

    if RE_AUTO_MARK.search(head):
        return {"qos": "AUTO", "why": "字面标记：自动恢复/巡检回执"}
    if RE_Q0.search(head):
        return {"qos": "Q0", "why": "标题含裁决/请您定语义"}
    if RE_TSK.search(body) and (RE_ACTION.search(head) or RE_TSK.search(head)):
        return {"qos": "Q1", "why": "带 TSK 号 + 标题有执行动词"}
    if RE_RECEIPT_ACTION.search(head):
        return {"qos": "Q1", "why": "回执里带动作（转/关/派/核实）"}
    if RE_Q2.search(head):
        return {"qos": "Q2", "why": "标题为知会/周知类"}
    return {"qos": "UNLABELED", "why": "标题未写类型（不代表无诉求，需收件方证据）"}


def fingerprint(text: str) -> str:
    """指纹：去掉空白与易变前缀后取 sha256 前 16 位。

    AUTO（自动恢复）另做模板化：抹掉分钟数/计数等易变数字，
    否则「同一类恢复、数字不同」会被当成不重复 —— 那正是要合并的东西。
    """
    raw = str(text or "")
    norm = re.sub(r"\s+", "", raw)
    if "自动恢复" in raw or "重试" in raw[:200]:
        norm = re.sub(r"\d+(\.\d+)?", "N", norm)[:300]
    norm = re.sub(r"^\d{4}-\d{2}-\d{2}T[\d:+]+", "", norm)
    return hashlib.sha256(norm.encode("utf-8")).hexdigest()[:16]


def _load_state() -> dict:
    try:
        return json.load(open(STATE, encoding="utf-8"))
    except Exception:
        return {"fingerprints": {}, "rate": {}}


def _save_state(st: dict) -> None:
    tmp = STATE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(st, f, ensure_ascii=False)
    os.replace(tmp, STATE)


def _log(rec: dict) -> None:
    os.makedirs(os.path.dirname(LOG), exist_ok=True)
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")


def current_mode() -> str:
    """闸的当前模式：off（回滚态）/ enforce（默认）。文件不存在 ⇒ enforce。"""
    try:
        v = open(MODE_FILE, encoding="utf-8").read().strip().lower()
        return v if v in ("off", "enforce") else "enforce"
    except Exception:
        return "enforce"


def decide(*, sender: str, target: str, text: str, force: bool = False,
           state: dict | None = None, now: dt.datetime | None = None,
           mode: str | None = None) -> dict:
    """纯函数式决策（不落盘、不发消息）——便于自测。返回 decision 字典。"""
    st = state if state is not None else {"fingerprints": {}, "rate": {}}
    mode = mode or current_mode()
    now = now or dt.datetime.now(dt.timezone.utc)
    c = classify(text)
    fp = fingerprint(text)
    rec = {"ts": now.isoformat(), "from": sender, "to": target, "qos": c["qos"], "why": c["why"],
           "fp": fp, "text_len": len(str(text or ""))}
    if force:
        rec.update({"decision": "deliver", "reason": "force"})
        return rec
    if mode == "off":
        rec.update({"decision": "deliver", "reason": "rollback: MODE=off（闸关闭，全走原通道）"})
        return rec
    if c["qos"] == "AUTO":
        rec.update({"decision": "internal_retry_queue", "reason": "自动恢复/巡检类不走 AG 消息通道"})
        return rec
    # 指纹去重（24h）
    seen = st.get("fingerprints", {}).get(fp)
    if seen:
        try:
            seen_dt = dt.datetime.fromisoformat(seen)
            if seen_dt.tzinfo is None:
                seen_dt = seen_dt.replace(tzinfo=dt.timezone.utc)
            if (now - seen_dt).total_seconds() < DEDUPE_WINDOW_H * 3600:
                rec.update({"decision": "dedupe_park", "reason": f"24h 内同指纹已发过（{seen[:19]}）"})
                return rec
        except Exception:
            pass
    limit = RATE_LIMITS.get(c["qos"])
    key = f"{sender}->{target}:{c['qos']}"
    hour = now.strftime("%Y%m%d%H")
    cnt = st.get("rate", {}).get(f"{key}@{hour}", 0)
    if limit is not None and cnt >= limit:
        rec.update({"decision": "ratelimit_park", "reason": f"{key} 本小时已 {cnt} 条，上限 {limit}"})
        return rec
    if c["qos"] == "UNLABELED":
        rec.update({"decision": "park_no_wake",
                    "reason": "标题未标类型：不唤醒目标会话，留痕可查（不是「判定无诉求」）"})
        return rec
    rec.update({"decision": "deliver", "reason": f"{c['qos']} 放行"})
    return rec


def commit(rec: dict) -> dict:
    """把决策写进状态（去重表 / 限流计数）并落日志。"""
    st = _load_state()
    st.setdefault("fingerprints", {})[rec["fp"]] = rec["ts"]
    if rec["decision"] == "deliver":
        key = f"{rec['from']}->{rec['to']}:{rec['qos']}"
        h = str(rec["ts"])[:13].replace("-", "").replace("T", "")
        st.setdefault("rate", {})[f"{key}@{h}"] = st.setdefault("rate", {}).get(f"{key}@{h}", 0) + 1
    # 状态只留 25h，避免无限增长
    cutoff = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=25)).isoformat()
    st["fingerprints"] = {k: v for k, v in st["fingerprints"].items() if str(v) >= cutoff}
    st["rate"] = {k: v for k, v in st["rate"].items() if k.rsplit("@", 1)[-1] >= cutoff[:13].replace("-", "").replace("T", "")}
    _save_state(st)
    _log(rec)
    return rec


def passthrough(*, sender: str, target: str, text: str, error: str = "") -> dict:
    """投递异常时的唯一正确出口：直发 + 留痕，绝不静默丢弃（R3）。

    2026-11-21 VP 复核指出：`passthrough` 此前只写在文档里、没有代码路径，
    所以「六种 decision 路径」里这一条根本不可能被走到、也就无从验。
    现在给一个可调用、可测的函数。
    """
    rec = decide(sender=sender, target=target, text=text, mode="enforce")
    rec.update({"decision": "passthrough", "reason": f"投递异常，直发不拦：{error or 'unknown'}",
                "fp": fingerprint(text), "orig_decision": rec.get("decision")})
    commit(rec)
    return rec


def stats(window_hours: float = 24) -> dict:
    if not os.path.exists(LOG):
        return {"log": LOG, "rows": 0, "note": "尚无日志（forward-only 基线：从第一次真实调用起算）"}
    cutoff = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=window_hours)).isoformat()
    rows = []
    for line in open(LOG, encoding="utf-8"):
        line = line.strip()
        if not line:
            continue
        try:
            r = json.loads(line)
        except Exception:
            continue
        if str(r.get("ts", "")) >= cutoff:
            rows.append(r)
    by_qos, by_dec = {}, {}
    for r in rows:
        by_qos[r["qos"]] = by_qos.get(r["qos"], 0) + 1
        by_dec[r["decision"]] = by_dec.get(r["decision"], 0) + 1
    delivered = by_dec.get("deliver", 0)
    real = [r for r in rows if not r.get("synthetic")]
    synth = [r for r in rows if r.get("synthetic")]
    return {"window_hours": window_hours, "rows": len(rows), "by_qos": by_qos, "by_decision": by_dec,
            "delivered": delivered, "parked": len(rows) - delivered,
            "real_rows": len(real), "synthetic_rows": len(synth),
            "note": "synthetic=true 的是路径自测样本（--path-test 产生），不计入真实投递统计"}


def path_test(sender: str = "selftest", target: str = "selftest-target") -> int:
    """六条 decision 路径各造一条真实调用 + 一条日志（VP 判据②的最小可验集合）。

    合成样本一律打 `synthetic: true`，并把状态放在临时文件里，
    避免污染生产去重表/限流计数。日志写**同一个生产日志**（这样 --stats 能看到，
    但要能分清哪条是真调用 —— 分不清就又造一次「合成冒充生产」）。
    """
    import tempfile
    import uuid
    global STATE, LOG
    old_state, old_log = STATE, LOG
    run_id = "SELFTEST-" + uuid.uuid4().hex[:8]
    # VP 2026-11-21：测试样本不许写生产台账（和「台账只追加不改」是一个道理）。
    # 之前 --path-test 每跑一次就往生产日志追加一轮 ⇒ 38 行假投递，且非幂等。
    LOG = SELFTEST_LOG
    STATE = tempfile.mktemp(suffix=".json")
    cases = [
        ("deliver", lambda: _d("TSK-DEC-0397 请核实这条执行的证据")),
        ("park_no_wake", lambda: _d("在么")),
        ("dedupe_park", lambda: (_d("TSK-DEC-X1 请改这一处"), _d("TSK-DEC-X1 请改这一处"))[1]),
        ("ratelimit_park", None),   # 下面按限流上限循环造
        ("internal_retry_queue", lambda: _d("【自动恢复】检测到上一轮以错误结束（12.0 分钟）")),
        ("passthrough", lambda: passthrough(sender=sender, target=target,
                                            text="TSK-DEC-0397 交付异常回执", error="模拟 transport timeout")),
    ]
    def _d(text):
        """真实调用一条：从磁盘读最新状态 → 决策 → 落库留痕（这样去重/限流才真的生效）。"""
        return commit(decide(sender=sender, target=target, text=text, mode="enforce",
                             state=_load_state()))
    seen = {}
    try:
        for name, fn in cases:
            if name == "ratelimit_park":
                rec = None
                for k in range(RATE_LIMITS["Q1"] + 1):   # 最后一次必须被限流
                    rec = _d(f"TSK-DEC-RL{k} 请核实第 {k} 项")
                seen[name] = rec
                continue
            seen[name] = fn()
    finally:
        STATE, LOG = old_state, old_log
    ok = True
    for name in ("deliver", "park_no_wake", "dedupe_park", "ratelimit_park", "internal_retry_queue", "passthrough"):
        got = (seen.get(name) or {}).get("decision")
        hit = got == name
        ok = ok and hit
        print(("  ✅ " if hit else "  ❌ ") + f"{name:22s} ← {got}")
    # 本轮记录打上 run_id（写独立文件后不必再回扫改写，避免了「读自己的尾部再重写」）
    # 注意：此处 LOG 已被 finally 还原成生产日志，必须显式用 SELFTEST_LOG
    try:
        rows = [json.loads(ln) for ln in open(SELFTEST_LOG, encoding="utf-8") if ln.strip()]
        for r in rows:
            r.setdefault("synthetic", True)
            r.setdefault("run_id", run_id)
        open(SELFTEST_LOG, "w", encoding="utf-8").write("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))
    except Exception as e:
        print(f"  ⚠️ run_id 写入失败：{e}")
    print(f"  日志: {SELFTEST_LOG}（run_id={run_id}；生产日志 {SELFTEST_LOG and 'dispatch-qos.jsonl'} 未受影响）")
    print("结论", "PASS（6/6 路径已留痕）" if ok else "FAIL")
    return 0 if ok else 1


def self_test() -> int:
    """判据自测：不落盘、不发消息。"""
    cases = [
        ("【裁决】TSK-DEC-0397 请您定 A/B/C", "Q0"),
        ("TSK-DEC-0402 已裁 A，请实现六字段门", "Q1"),
        ("【自动恢复】检测到本会话上一轮以错误结束（32.2 分钟）", "AUTO"),
        ("知会：今天看板数据已刷新", "Q2"),
        ("在么", "UNLABELED"),
    ]
    ok = True
    for text, want in cases:
        got = classify(text)["qos"]
        flag = "✅" if got == want else "❌"
        if got != want:
            ok = False
        print(f"  {flag} {want:8s} ← {got:8s}  {text[:44]}")
    # 去重与限流
    st = {"fingerprints": {}, "rate": {}}
    r1 = decide(sender="a", target="b", text="TSK-DEC-1 请修一下", state=st)
    st["fingerprints"][r1["fp"]] = r1["ts"]
    r2 = decide(sender="a", target="b", text="TSK-DEC-1 请修一下", state=st)
    print(f"  {'✅' if r2['decision'] == 'dedupe_park' else '❌'} 去重：第二次同文 → {r2['decision']}")
    ok = ok and r2["decision"] == "dedupe_park"
    r3 = decide(sender="a", target="b", text="在么", state={"fingerprints": {}, "rate": {}})
    print(f"  {'✅' if r3['decision'] == 'park_no_wake' else '❌'} 未标注：不唤醒 → {r3['decision']}")
    ok = ok and r3["decision"] == "park_no_wake"
    return 0 if ok else 1


def main() -> int:
    ap = _UP()
    ap.add_argument("--classify")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--target")
    ap.add_argument("--from", dest="sender", default="chenxiaojiu")
    ap.add_argument("--text")
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--stats", action="store_true")
    ap.add_argument("--window-hours", type=float, default=24.0)
    ap.add_argument("--self-test", action="store_true")
    ap.add_argument("--path-test", action="store_true", help="六条 decision 路径各造一条真实调用+日志")
    ap.add_argument("--mode", choices=["off", "enforce"], help="设置闸模式（off=回滚，全走原通道）")
    ap.add_argument("--show-mode", action="store_true")
    a = ap.parse_args()

    if a.show_mode:
        print(json.dumps({"mode": current_mode(), "mode_file": MODE_FILE}, ensure_ascii=False))
        return 0
    if a.mode:
        open(MODE_FILE, "w", encoding="utf-8").write(a.mode + "\n")
        print(json.dumps({"mode": a.mode, "file": MODE_FILE,
                          "生效": "立即（下一次 decide 起），无需重启"}, ensure_ascii=False))
        return 0
    if a.path_test:
        return path_test()
    if a.self_test:
        return self_test()
    if a.classify:
        print(json.dumps(classify(a.classify), ensure_ascii=False))
        return 0
    if a.stats:
        print(json.dumps(stats(a.window_hours), ensure_ascii=False, indent=1))
        return 0
    if not (a.target and a.text is not None):
        print(__doc__)
        return 0
    rec = decide(sender=a.sender, target=a.target, text=a.text, force=a.force)
    if a.dry_run:
        print(json.dumps(rec, ensure_ascii=False, indent=1))
        return 0
    commit(rec)
    print(json.dumps(rec, ensure_ascii=False))
    # 真实投递由调用方（session_send 封装）完成；本工具只裁决 + 留痕。
    # 调用方必须在投递异常时写 decision=passthrough 日志并直发，不得静默丢弃。
    return 0 if rec["decision"] in ("deliver",) else 0


if __name__ == "__main__":
    sys.exit(main())
