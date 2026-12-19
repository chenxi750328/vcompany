#!/usr/bin/env python3
"""
sesscompact — 会话换代压缩 + 冷档索引 + 合并读取（TSK-DEL-0366 落地版）

子命令：
  compact  <会话目录> [--dry-run]
  verify   <会话目录>
  history  <会话目录> --from X --limit N [--json]
  info     <会话目录>

关键约束（演练中踩出来的，漏一个就加载失败）：
  1. 热区事件重编号 0..N-1
  2. 三类 seq 引用必须**重映射**（不是过滤）：
       sourceEventSeqs[]    减 cutOldSeq；映射后为空则删除整个字段
       data.throughSeq      减 cutOldSeq，负数钳 0
       data.shadowedSeqs[]  减 cutOldSeq，丢弃指向冷档的
  3. surfaceOp.replace 的 startSeq < cutOldSeq ⇒ 改成 "append"
  4. 热文件必须叫 session.v4.jsonl.zstd（DSH 只认这个）
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
import time
import uuid

HOT_NAME = "session.v4.jsonl.zstd"
COLD_NAME = "session.cold.v1.jsonl.zstd"
MANIFEST_NAME = "session.compact.manifest.json"
INDEX_NAME = "session.cold.index.json"
COLD_BATCH_ROWS = 1000
MIN_TAIL = 40  # 兜底切点时热区至少保留的事件数

# 「最新值即状态」的会话级事件：压缩时必须把最后一条保留进热区，
# 否则对应投影会回落到默认值（实测丢标题 → 空白、丢 agent-preset → 显示「标准模式」）。
# 「最新值即状态」：只保留最后一条
CARRY_FORWARD_TYPES = (
    "session/title",
    "agent-preset/selected",
    "permission/preset",
    "sandbox/mode",
    "approval/policy",
    "plan/mode",
    "todo/write",          # data.todos 是完整快照，最后一条即可
)

# 「累积状态机」：必须按原顺序**全部**保留，少一条状态就不同。
# 实测（2026-11-28）：goal/change 有 create/clear/resume/complete/edit/pause/block 七类操作，
# 只留最后一条 resume 会把 goal 折叠成完全不同的状态。
CARRY_ALL_TYPES = (
    "goal/change",
    # subagent/catalog 是「分块追加的列表」，投影 appendChunkedList 逐块累加；
    # 只留最后一块会丢前面的子代理记录，全丢则目录为空（实测 81aa8cef / f601be3a）。
    "subagent/catalog",
    # team/member 是团队成员登记；搬不到就丢成员（实测 cf600dc4 丢了 loop-verifier）。
    "team/member",
)


# ── zstd ────────────────────────────────────────────────────────────────────
def zstd_dec(path: str) -> bytes:
    r = subprocess.run(["zstd", "-dc", path], capture_output=True)
    if r.returncode != 0:
        raise RuntimeError("zstd -dc 失败: " + r.stderr.decode("utf-8", "replace")[:200])
    return r.stdout


def zstd_enc(data: bytes) -> bytes:
    r = subprocess.run(["zstd", "-q", "-c"], input=data, capture_output=True)
    if r.returncode != 0:
        raise RuntimeError("zstd 压缩失败")
    return r.stdout


def iter_rows(path: str):
    for line in zstd_dec(path).decode("utf-8", "replace").split("\n"):
        if line.strip():
            yield line


def dumps_row(e: dict) -> str:
    r"""安全序列化一行事件。

    坑（生产实测）：数据里存在孤立的 UTF-16 代理字符（半个 emoji，
    如 \ud83c），json.dumps(ensure_ascii=False) 之后无法 encode 成 UTF-8，
    会抛 UnicodeEncodeError。这类字符在原文里本来就是以 \uXXXX 转义存的，
    所以对这类行退回 ensure_ascii=True，保持可解析且不改内容语义。
    """
    s = json.dumps(e, ensure_ascii=False)
    try:
        s.encode("utf-8")
        return s
    except UnicodeEncodeError:
        return json.dumps(e, ensure_ascii=True)


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


# ── 路径 ────────────────────────────────────────────────────────────────────
def paths(d: str) -> dict:
    return {
        "hot": os.path.join(d, HOT_NAME),
        "cold": os.path.join(d, COLD_NAME),
        "manifest": os.path.join(d, MANIFEST_NAME),
        "index": os.path.join(d, INDEX_NAME),
        "backup": os.path.join(d, HOT_NAME + ".orig-0366"),
    }


def load_manifest(d: str) -> dict:
    p = paths(d)["manifest"]
    if not os.path.exists(p):
        raise SystemExit("  未压缩：找不到 %s" % MANIFEST_NAME)
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def load_index(d: str) -> list[dict]:
    with open(paths(d)["index"], encoding="utf-8") as f:
        return json.load(f)


# ── 压缩 ────────────────────────────────────────────────────────────────────
def find_cut(events: list[dict]) -> tuple[int, int]:
    """切点必须落在 turn 边界之后（DSH 格式校验要求事件匹配打开的 turn）。

    规则：找到最后一个 compaction/start，再往前找最近的 turn/end，
    切在它之后一行。这样既保住摘要，又不把 turn 切开。
    找不到 turn/end 时退回 compaction/start（会触发格式校验，由 verify 拦）。
    """
    last_comp = -1
    for i, e in enumerate(events):
        if e.get("type") == "compaction/start":
            last_comp = i

    # 兜底：没有 compaction 事务的会话（从未压缩过的长会话、或已被本工具压过一轮）
    # 也要能压。此时以「最后一个 turn/end」为切点，并保证保留至少 MIN_TAIL 条热区事件，
    # 否则热区太短会丢掉当前轮的上下文。
    if last_comp <= 0:
        turn_ends = [i for i, e in enumerate(events)
                     if e.get("type") in ("turn/end", "turn_end")]
        if not turn_ends:
            return -1, -1
        # 从后往前找第一个「切了之后热区仍有 >= MIN_TAIL 条」的边界
        for te in reversed(turn_ends):
            cut = te + 1
            tail = events[cut:]
            if len(tail) < MIN_TAIL:
                continue
            # 兜底切点必须让热区自足：
            #  · 至少一条 request/header（否则 requestHeader() 为 undefined，verify 会判失败）
            #  · 至少一条带 surfaceOp 的消息（否则 deriveMessages 只剩 system，历史空白）
            has_header = any(e.get("type") == "request/header" for e in tail)
            has_surface = any(
                e.get("surfaceOp") is not None
                and e.get("type") in ("user/message", "assistant/message", "tool/result",
                                      "developer/message", "system/message")
                for e in tail)
            # 压缩必须有收益：至少把一半事件搬到冷档，否则拒绝
            # （实测：已压缩过的文件再压一轮，只搬 6% 事件，毫无意义且记账会漂）
            if has_header and has_surface and cut >= len(events) // 2:
                return cut, events[cut].get("seq", -1)
        return -1, -1

    last_turn_end = -1
    for i in range(last_comp - 1, -1, -1):
        if events[i].get("type") in ("turn/end", "turn_end"):
            last_turn_end = i
            break

    cut_idx = last_turn_end + 1 if last_turn_end >= 0 else last_comp
    if cut_idx <= 0 or cut_idx >= len(events):
        return -1, -1
    return cut_idx, events[cut_idx].get("seq", -1)


def remap_refs(ev: dict, mapping: dict, cur_seq: int) -> dict:
    """按「旧编号 → 新编号」映射表改写事件里的 seq 引用。

    注意：不能在丢弃/插入事件后仍用「旧编号 - 切点」的固定偏移，
    那样会算出指向自身或越界的编号（隔离测试实测：sourceEventSeqs=[12] 而 seq=12）。
    """
    st = {"refs": 0, "dropped": 0, "through": 0, "shadow": 0, "op": 0}

    src = ev.get("sourceEventSeqs")
    if isinstance(src, list):
        # 映射后的值必须严格小于自身序号：丢弃/插入会让「旧事件」落到更靠后的位置，
        # 不过滤就会出现 sourceEventSeqs 指向自身（实测 781207bb 第 53 条 tool/result
        # 的 sourceEventSeqs=[53]），DSH 判 "must reference earlier events"。
        new = sorted({mapping[v] for v in src
                      if isinstance(v, (int, float)) and v in mapping and mapping[v] < cur_seq})
        if not new:
            del ev["sourceEventSeqs"]
            st["dropped"] += 1
        else:
            ev["sourceEventSeqs"] = new
            st["refs"] += 1

    op = ev.get("surfaceOp")
    if isinstance(op, dict) and op.get("op") == "replace":
        s0 = op.get("startSeq")
        e0 = op.get("endSeq")
        if isinstance(s0, (int, float)) and isinstance(e0, (int, float)) and s0 in mapping and e0 in mapping:
            if mapping[s0] < cur_seq and mapping[e0] < cur_seq:
                op["startSeq"] = mapping[s0]
                op["endSeq"] = mapping[e0]
                st["op"] += 1
                st["kept_op"] = st.get("kept_op", 0) + 1
            else:
                if ev.get("type") == "system/message":
                    st["drop_event"] = 1
                    return st
                ev["surfaceOp"] = "append"
                st["op"] += 1
        else:
            if ev.get("type") == "system/message":
                # system/message 的 replace 目标被搬到冷档时不能降级成 append：
                # 那会造出第二个 system head（DSH 只允许 node 0 是 system/message）。
                # 最新内容已由 ensure_system_head 搬到头部，直接丢弃。
                st["drop_event"] = 1
                return st
            ev["surfaceOp"] = "append"
            st["op"] += 1

    d = ev.get("data")
    if isinstance(d, dict):
        # developer/message 的 headerSeq 必须指向更早的 request/header 事件；
        # 那个 header 被搬到冷档后引用就悬空（实测报
        # "developer/message headerSeq must reference an earlier request/header"）。
        hs = d.get("headerSeq")
        if isinstance(hs, (int, float)):
            if hs in mapping and mapping[hs] < cur_seq:
                d["headerSeq"] = mapping[hs]
                st["header"] = st.get("header", 0) + 1
            else:
                st["drop_event"] = 1
                return st
        ts = d.get("throughSeq")
        if isinstance(ts, (int, float)):
            # throughSeq 语义是「已确认到哪个序号」，必须严格小于自身序号。
            # 直接映射会出现前向引用（实测 cf600dc4：映射后 62 > 自身 43），
            # session-log-deepseek 的投影因此抛异常 → "Session projection read failed"。
            nv = mapping.get(ts)
            if nv is None or nv >= cur_seq:
                nv = max(0, cur_seq - 1)
            d["throughSeq"] = nv
            st["through"] += 1
        sh = d.get("shadowedSeqs")
        if isinstance(sh, list):
            d["shadowedSeqs"] = [mapping[v] for v in sh if isinstance(v, (int, float)) and v in mapping]
            st["shadow"] += 1
    return st


def ensure_system_head(hot: list[dict], events: list[dict]) -> tuple[list[dict], dict]:
    """保证热区「第一个表面事件」是 system/message，且它在某个 turn/step 之内。

    DSH 硬约束（实测报错原文）：
      system/message requires a protected first surface head
    ⇒ surface 的 node 0 必须是 system/message。若首个表面事件是 user/message，
      整份日志判 corrupt，投影直接 "Session projection read failed"。

    做法：
      1. 找到第一个 step/start（没有就找第一个 turn/start）
      2. **丢弃它之前的所有表面事件**（它们不在任何 turn/step 里，本来就无法成立）
      3. 把原文件最后一条 system/message 复制一份，插到该 step/start 之后
    """
    sys_events = [e for e in events if e.get("type") == "system/message"]

    # 定位插入点：第一个 step/start，其次第一个 turn/start
    anchor = None
    for i, e in enumerate(hot):
        if e.get("type") == "step/start":
            anchor = i
            break
    if anchor is None:
        for i, e in enumerate(hot):
            if e.get("type") == "turn/start":
                anchor = i
                break
    if anchor is None:
        return hot, {"carriedSystem": 0, "sysMarker": -1, "droppedEarlySurface": 0}

    # 丢弃 anchor 之前的表面事件
    dropped_early = 0
    kept = []
    for i, e in enumerate(hot):
        if i < anchor and e.get("surfaceOp") is not None:
            dropped_early += 1
            continue
        kept.append(e)
    anchor -= dropped_early
    hot = kept

    first_surface = next((e for e in hot if e.get("surfaceOp") is not None), None)
    if first_surface is not None and first_surface.get("type") == "system/message" and dropped_early == 0:
        return hot, {"carriedSystem": 0, "sysMarker": -1, "droppedEarlySurface": 0}

    if not sys_events:
        return hot, {"carriedSystem": 0, "sysMarker": -1, "droppedEarlySurface": dropped_early}

    c = json.loads(json.dumps(sys_events[-1]))
    c.pop("seq", None)
    c.pop("sourceEventSeqs", None)
    c["surfaceOp"] = "append"
    d = c.setdefault("data", {})
    d["turn"] = d.get("turn", 1)
    d["step"] = 1
    pos = anchor + 1
    hot.insert(pos, c)
    return hot, {"carriedSystem": 1, "sysMarker": pos, "droppedEarlySurface": dropped_early}


def drop_extra_system_heads(hot: list[dict]) -> tuple[list[dict], int]:
    """只允许一个 system head。

    DSH 要求 system/message 必须落在「受保护的首表面节点」（node 0）；
    后续 system/message 只能是 replace node 0。压缩后 replace 的目标被搬到冷档，
    remap 会把它降级成 append，于是出现第二个 system 头 →
    实测 270078a4 报 "Session projection read failed"。
    这里把「第一个 system head 之后的所有 system/message append」全部丢弃，
    最新内容已由 ensure_system_head 搬到头部。
    """
    head_seen = False
    kept = []
    dropped = 0
    for e in hot:
        if e.get("type") == "system/message":
            op = e.get("surfaceOp")
            is_append = (op == "append" or op is None)
            if is_append:
                if head_seen:
                    dropped += 1
                    continue
                head_seen = True
        kept.append(e)
    return kept, dropped


def convert_compaction(hot: list[dict]) -> tuple[list[dict], dict]:
    """把热区里的 compaction/* 事件转成一条普通 user/message。

    原因（隔离测试实测）：compaction/summary 必须配对 compaction/start
    （compactionOwner 校验），而 start/summary/prune 的 shadowedRange 必须指向
    **仍然存在的 surface 区间**。压缩把那些区间搬走后，原样保留必然报
    「compaction range start must name an earlier event」。

    做法：取最后一个 compaction/summary 的正文，合成一条 user/message 放在热区最前，
    其余 compaction/* 全部丢弃（原件都在冷存档里）。
    """
    last_summary = None
    for e in hot:
        if e.get("type") == "compaction/summary":
            last_summary = e
    def is_compaction_artifact(e: dict) -> bool:
        """compaction/* 事件，以及 DSH 压缩时写的替换消息（source.kind=compact-checkpoint）。

        后者也会触发 compactionOwner 校验（要求配对 compaction/start），
        而 start 已随区间搬走，所以一并丢弃；历史内容由合成摘要承载。
        """
        if str(e.get("type", "")).startswith("compaction/"):
            return True
        if e.get("type") == "user/message":
            src = (e.get("data") or {}).get("source") or {}
            if isinstance(src, dict) and src.get("kind") == "compact-checkpoint":
                return True
        return False

    kept = [e for e in hot if not is_compaction_artifact(e)]
    dropped = len(hot) - len(kept)

    made = 0
    if last_summary is not None:
        d = last_summary.get("data") or {}
        blocks = d.get("summary")
        if not isinstance(blocks, list):
            blocks = d.get("rawOutput") if isinstance(d.get("rawOutput"), list) else []
        text = "".join(b.get("text", "") for b in blocks if isinstance(b, dict) and b.get("type") == "text")
        if text:
            # surface 的第 0 个节点必须是 system/message（受保护的 system head），
            # 所以合成摘要要插在首个 system/message 之后，不能插在最前。
            pos = 0
            for i, e in enumerate(kept):
                if e.get("type") == "system/message":
                    pos = i + 1
                    break
            kept.insert(pos, {
                "type": "user/message",
                "seq": 0,
                "time": last_summary.get("time") or 0,
                "data": {
                    "content": [{"type": "text", "text": text}],
                    "source": {"kind": "user", "rpcId": "compact-checkpoint-" + str(uuid.uuid4())[:8]},
                    "role": "user",
                    "id": str(uuid.uuid4()),
                },
                "surfaceOp": "append",
            })
            made = 1
    return kept, {"droppedCompaction": dropped, "synthetic": made}


def inbox_state_before(events: list[dict], cut_seq: int) -> dict:
    """按原顺序重放切点之前的 splice，算出「切点那一刻」的待投递队列。

    坑（生产实测）：inbox 投影是累积状态机。压缩把切点前的 splice 搬走后，
    如果热区从空队列开始重放，那些「操作切点前入队消息」的 splice 都会越界，
    只能丢弃 —— 代价是排队中的消息整体消失（实测一次丢了 15 条待投递）。
    正确做法是把切点处的队列内容用一条 splice 重新写进热区开头。
    """
    state = {"next-turn": [], "next-step": []}
    for e in events:
        seq = e.get("seq")
        if isinstance(seq, (int, float)) and seq >= cut_seq:
            break
        if e.get("type") != "agent/inbox/spliced":
            continue
        d = e.get("data") or {}
        t = d.get("target")
        if t not in state:
            continue
        st = d.get("start", 0)
        rm = d.get("removedCount") or 0
        ins = d.get("inserted") or []
        q = state[t]
        if not isinstance(st, int) or st < 0 or st > len(q) or st + rm > len(q):
            continue
        state[t] = q[:st] + list(ins) + q[st + rm:]
    return state


def filter_inbox_splices(hot: list[dict]) -> tuple[list[dict], dict]:
    """丢弃「按新起点重放时不成立」的 agent/inbox/spliced 事件。

    inbox 投影是累积状态机：每条 splice 对「待投递队列」做 splice(start, removedCount, inserted)。
    压缩把队列的历史注入切掉后，后面那些「移除第 N 条」就会越界
    （实测报 invalid persisted inbox splice at session seq 1）。

    做法：从空队列起重放，越界的 splice 直接丢弃（它们操作的消息已不在队列里，
    对渲染无影响；真正的对话内容在 user/message 与 assistant/message 里）。
    """
    state = {"next-turn": [], "next-step": []}
    kept = []
    dropped = 0
    for e in hot:
        if e.get("type") != "agent/inbox/spliced":
            kept.append(e)
            continue
        d = e.get("data") or {}
        target = d.get("target")
        if target not in state:
            dropped += 1
            continue
        start = d.get("start")
        removed = d.get("removedCount") or 0
        inserted = d.get("inserted") or []
        q = state[target]
        if not isinstance(start, int) or start < 0 or start > len(q) or start + removed > len(q):
            dropped += 1
            continue
        state[target] = q[:start] + list(inserted) + q[start + removed:]
        kept.append(e)
    return kept, {"droppedSplices": dropped, "keptSplices": len(kept) - (len(hot) - len([1 for e in hot if e.get("type") == "agent/inbox/spliced"]))}


# 纯诊断类事件：不含对话内容，且压缩后容易失去配对（前缀事件被搬到冷档），
# 留在热区只会让投影抛异常。实测 81aa8cef 的 llm/retry 就因此失败。
DIAGNOSTIC_TYPES = ("llm/retry", "llm/retry-started")


def drop_diagnostics(hot: list[dict]) -> tuple[list[dict], int]:
    if not DIAGNOSTIC_TYPES:
        return hot, 0
    kept = [e for e in hot if e.get("type") not in DIAGNOSTIC_TYPES]
    return kept, len(hot) - len(kept)


def drop_orphan_turns(hot: list[dict]) -> tuple[list[dict], int]:
    """丢弃「所属 turn 不在热区」的事件。

    turn 是绝对计数，切点之前已结束的 turn（比如 turn 120）在热区里没有
    turn/start，重编号时映射不到，原样保留就会被校验器/投影判为非法。
    实测：781207bb 的第 35 条 tool/result 带 data.turn=120，热区只有 turn 1..5，
    导致 session/projections 直接 "Session projection read failed"。

    必须在 seq 重编号**之前**做，否则后续引用映射会错位。
    """
    known = set()
    for e in hot:
        if e.get("type") == "turn/start":
            d = e.get("data") or {}
            t = d.get("turn")
            if isinstance(t, (int, float)):
                known.add(t)
    kept = []
    dropped = 0
    for e in hot:
        d = e.get("data")
        if isinstance(d, dict):
            t = d.get("turn")
            if isinstance(t, (int, float)) and t not in known:
                dropped += 1
                continue
        kept.append(e)
    return kept, dropped


def remap_turns(hot: list[dict]) -> dict:
    """turn 是绝对计数（校验器要求从 1 开始），必须按 turn/start 出现顺序重编号。

    step 不需要动：DSH 的 step 本来就是每个 turn 内从 1 开始。
    """
    mapping: dict[int, int] = {}
    nxt = 1
    for e in hot:
        if e.get("type") == "turn/start":
            old = (e.get("data") or {}).get("turn")
            if isinstance(old, (int, float)) and old not in mapping:
                mapping[old] = nxt
                nxt += 1
    if not mapping:
        return {"turns": 0}
    changed = 0
    for e in hot:
        d = e.get("data")
        if isinstance(d, dict) and isinstance(d.get("turn"), (int, float)):
            if d["turn"] in mapping:
                d["turn"] = mapping[d["turn"]]
                changed += 1
    return {"turns": len(mapping), "changed": changed}


def validate_hot(hot: list[dict]) -> list[str]:
    """产物自检：任意一条不满足就拒绝写盘。

    这些都是隔离测试里真实踩到的（每条都对应一次 "Session projection read failed"）：
      ① 必须恰好一个 system head，且是「第一个带表面操作的事件」
      ② 至少一个表面节点（否则 deriveMessages 为空，投影直接失败）
      ③ 每条事件的 data.turn 必须能在热区 turn 映射里找到
      ④ surfaceOp.replace 的区间必须指向更早的事件
      ⑤ seq 必须 0..N-1 连续
    """
    errs = []
    surfaces = [(i, e) for i, e in enumerate(hot) if e.get("surfaceOp") is not None]
    if not surfaces:
        errs.append("热区没有任何表面事件")
    else:
        i0, e0 = surfaces[0]
        if e0.get("type") != "system/message":
            errs.append("首个表面事件是 %s，不是 system/message" % e0.get("type"))
    # request/header 是 requestHeader() 投影的来源；缺失会让依赖它的投影抛异常
    # （实测 270078a4：热区全是 command 事件，requestHeader()=undefined → 投影失败）
    if not any(e.get("type") == "request/header" for e in hot):
        errs.append("热区没有 request/header（requestHeader 投影会失败）")

    sysheads = [e for e in hot if e.get("type") == "system/message"
                and (e.get("surfaceOp") in (None, "append"))]
    if len(sysheads) > 1:
        errs.append("存在 %d 个 system head（只允许 1 个）" % len(sysheads))
    known = {(e.get("data") or {}).get("turn") for e in hot if e.get("type") == "turn/start"}
    for i, e in enumerate(hot):
        d = e.get("data")
        if isinstance(d, dict):
            t = d.get("turn")
            if isinstance(t, (int, float)) and t not in known:
                errs.append("第 %d 条 %s 的 turn=%s 不在热区轮次里" % (i, e.get("type"), t))
                break
        op = e.get("surfaceOp")
        if isinstance(op, dict) and op.get("op") == "replace":
            for k in ("startSeq", "endSeq"):
                v = op.get(k)
                if not isinstance(v, (int, float)) or v >= e.get("seq", 0):
                    errs.append("第 %d 条 surfaceOp.%s=%s 未指向更早事件" % (i, k, v))
                    break
        if e.get("seq") != i:
            errs.append("第 %d 条 seq=%s 不连续" % (i, e.get("seq")))
            break
    return errs


def replay_queue_all(events: list[dict]) -> dict:
    """从头重放所有 splice，返回最终队列（越界的按丢弃处理，与 DSH 一致）。"""
    state = {"next-turn": [], "next-step": []}
    for e in events:
        if e.get("type") != "agent/inbox/spliced":
            continue
        d = e.get("data") or {}
        t = d.get("target")
        if t not in state:
            continue
        q = state[t]
        s0 = d.get("start", 0)
        rm = d.get("removedCount") or 0
        if not isinstance(s0, int) or s0 < 0 or s0 + rm > len(q):
            continue
        state[t] = q[:s0] + (d.get("inserted") or []) + q[s0 + rm:]
    return state


def converge_queue(hot: list[dict], target: dict, now_ms: int) -> int:
    """在热区末尾追加 splice，把队列强行收敛到 target（原文件的最终状态）。

    实测 10bc88c7：热区重放后队列 10 条，原始 14 条，丢了 4 条待投递消息。
    中间过程怎么错的无所谓——只要最终态一致，用户看到的就是对的。
    """
    cur = replay_queue_all(hot)
    added = 0
    for t in ("next-turn", "next-step"):
        want = target.get(t) or []
        have = cur.get(t) or []
        if want == have:
            continue
        # 不能一步 replace：want 里包含 have 已有的消息，DSH 会判「消息已在队列」而拒绝整条。
        # 分两步——先清空，再整体填入。
        if have:
            hot.append({
                "type": "agent/inbox/spliced",
                "time": now_ms,
                "data": {"target": t, "start": 0, "removedCount": len(have), "inserted": []},
            })
            added += 1
        if want:
            hot.append({
                "type": "agent/inbox/spliced",
                "time": now_ms,
                "data": {"target": t, "start": 0, "removedCount": 0, "inserted": want},
            })
            added += 1
    return added


def cmd_compact(args) -> int:
    d = args.dir
    p = paths(d)
    if not os.path.exists(p["hot"]):
        print("  ✗ 找不到 %s" % p["hot"])
        return 2
    if os.path.exists(p["manifest"]):
        print("  ✗ 已压缩过（存在 manifest）。先恢复 %s 再压。" % os.path.basename(p["backup"]))
        return 3

    t0 = time.time()
    lines = list(iter_rows(p["hot"]))
    header = lines[0]
    events = [json.loads(l) for l in lines[1:]]
    print("  读取：%d 事件（%.1fs）" % (len(events), time.time() - t0))

    cut_idx, cut_seq = find_cut(events)
    if cut_idx <= 0:
        print("  ✗ 找不到 compaction/start 切点，放弃")
        return 4
    evicted, hot = events[:cut_idx], events[cut_idx:]
    print("  切点：下标 %d / 旧 seq %d → 冷档 %d，热区 %d" % (cut_idx, cut_seq, len(evicted), len(hot)))
    if args.dry_run:
        print("  [dry-run] 不写盘")
        return 0

    # 会话级状态事件（标题/预设/权限/沙箱/审批/计划/goal）是「最新值即状态」，
    # 随冷档搬走后投影会回落默认值。把每一类在原文件里的**最后一条**补进热区。
    carried = []
    for t in CARRY_FORWARD_TYPES:
        if any(e.get("type") == t for e in hot):
            continue
        last = None
        for e in events:
            if e.get("type") == t:
                last = e
        if last is None:
            continue
        c = dict(last)
        c.pop("seq", None)
        c.pop("sourceEventSeqs", None)
        carried.append(c)
    # 会话头的 agentPreset 是投影初值（dsh-agent-preset-registry:
    # "initialized from its header and advanced by selection events"），
    # 原头常写创建时的默认 "standard"，实际预设由 agent-preset/selected 事件决定。
    # 这里把头改成最终生效值，避免投影初值错。
    eff_preset = None
    for e in events:
        if e.get("type") == "agent-preset/selected":
            v = (e.get("data") or {}).get("agentPreset")
            if isinstance(v, str) and v:
                eff_preset = v
    if eff_preset is not None:
        hdr_obj = json.loads(header)
        if hdr_obj.get("agentPreset") != eff_preset:
            hdr_obj["agentPreset"] = eff_preset
            header = json.dumps(hdr_obj, ensure_ascii=False)
            print("  会话头 agentPreset: %r → %r" % (json.loads(header).get("agentPreset"), eff_preset))

    # 累积型 goal/change：**只保留一个事件**。
    #
    # dsh-goal 的 fold 约束（实测）：
    #   · create 要求「当前无 goal 且 revision=1、roundsStarted=0」⇒ 不能连续两个 create
    #   · resume/pause/complete/edit/block 要求 payload 的 roundsStarted/createdAt/updatedAt
    #     与当前折叠状态一致，而计数器靠中间的 turn 事件推进 ⇒ 只搬 goal/change 必失败
    # 所以在压缩后的日志里，唯一能独立重放的是「一个 create」（goal 为 active），
    # 或者「一个 clear」（goal 为 null，且它之前不能有 create）。
    carried_all = []
    # 非 goal 的全量类型：原样按顺序搬
    for t in CARRY_ALL_TYPES:
        if t == "goal/change":
            continue
        for e in evicted:
            if e.get("type") != t:
                continue
            c = dict(e)
            c.pop("seq", None)
            c.pop("sourceEventSeqs", None)
            c.pop("surfaceOp", None)
            carried_all.append(c)

    if "goal/change" in CARRY_ALL_TYPES:
        last_create = last_clear = None
        for e in evicted:
            if e.get("type") != "goal/change":
                continue
            op = ((e.get("data") or {}).get("operation"))
            if op == "create":
                last_create = e
            elif op == "clear":
                last_clear = e
        pick = None
        if last_clear is not None and (last_create is None or evicted.index(last_clear) > evicted.index(last_create)):
            pick = last_clear
        elif last_create is not None:
            pick = last_create
        if pick is not None:
            c = dict(pick)
            c.pop("seq", None)
            c.pop("sourceEventSeqs", None)
            carried_all.append(c)

    if carried_all:
        print("  全量保留累积型事件 %d 条（%s）" % (
            len(carried_all), ", ".join(sorted({c.get("type") for c in carried_all}))))
        carried = carried_all + carried

    if carried:
        # 放在第一个 turn/start 之前（这些是会话级设置，不属于某个 turn）
        pos = 0
        for i, e in enumerate(hot):
            if e.get("type") == "turn/start":
                pos = i
                break
        for k, c in enumerate(carried):
            hot.insert(pos + k, c)
        print("  保留会话级状态事件 %d 条：%s" % (
            len(carried), ", ".join(c.get("type") for c in carried)))

    # 把切点处的队列内容重新写成 splice，插在热区开头（第一个 turn/start 之前），
    # 否则排队中的消息会在投影里消失。
    inbox_at_cut = inbox_state_before(events, cut_seq)
    n_inbox = 0
    base_time = None
    for e in hot:
        if isinstance(e.get("time"), (int, float)):
            base_time = e["time"]
            break
    restore = []
    for t, q in inbox_at_cut.items():
        if not q:
            continue
        restore.append({
            "type": "agent/inbox/spliced",
            "time": base_time or 0,
            "data": {"target": t, "start": 0, "removedCount": 0, "inserted": list(q)},
        })
        n_inbox += len(q)
    if restore:
        pos = 0
        for i, e in enumerate(hot):
            if e.get("type") == "turn/start":
                pos = i
                break
        for k, ev in enumerate(restore):
            hot.insert(pos + k, ev)
        print("  重建切点队列：%d 条 splice / %d 条待投递消息" % (len(restore), n_inbox))

    hot, istat = filter_inbox_splices(hot)

    hot, dropped_diag = drop_diagnostics(hot)
    if dropped_diag:
        print("  剔除诊断类事件（llm/retry*）%d 条" % dropped_diag)

    hot, dropped_orphan = drop_orphan_turns(hot)
    if dropped_orphan:
        print("  丢弃所属 turn 不在热区的事件 %d 条" % dropped_orphan)

    hot, sysstat = ensure_system_head(hot, events)
    if sysstat.get("droppedEarlySurface"):
        print("  丢弃首个 step 之前的表面事件 %d 条" % sysstat["droppedEarlySurface"])
    if sysstat["carriedSystem"]:
        print("  补 system/message 作为 surface 首节点（位置 %d）" % sysstat["sysMarker"])

    hot, dropped_sys = drop_extra_system_heads(hot)
    if dropped_sys:
        print("  丢弃多余的 system/message %d 条（只保留一个 system head）" % dropped_sys)
    print("  inbox splice 过滤：丢弃越界 %d 条" % istat["droppedSplices"])

    # 转换前先记下每个事件的原编号（合成事件没有）
    for e in hot:
        e["__oldSeq"] = e.get("seq")

    # 热区里残留的非 create goal/change 同样无法独立重放，一并去掉
    _before = len(hot)
    hot = [e for e in hot if not (
        e.get("type") == "goal/change"
        and ((e.get("data") or {}).get("operation")) != "create")]
    if len(hot) != _before:
        print("  丢弃无法独立重放的 goal/change %d 条（非 create）" % (_before - len(hot)))

    hot, cstat = convert_compaction(hot)
    print("  压缩事务转换：丢弃 compaction/* %d 条，合成 user/message %d 条" % (
        cstat["droppedCompaction"], cstat["synthetic"]))

    # 显式映射：旧编号 → 新下标
    mapping = {}
    for i, e in enumerate(hot):
        old = e.pop("__oldSeq", None)
        if isinstance(old, (int, float)):
            mapping[old] = i

    tot = {"refs": 0, "dropped": 0, "through": 0, "shadow": 0, "op": 0}
    kept2 = []
    dropped_header = 0
    for e in hot:
        i = len(kept2)
        e["seq"] = i
        st = remap_refs(e, mapping, i)
        if st.get("drop_event"):
            dropped_header += 1
            continue
        for k, v in st.items():
            if k in tot:
                tot[k] += v
        kept2.append(e)
    if dropped_header:
        print("  丢弃 headerSeq 悬空的 developer/message：%d 条" % dropped_header)
        # 丢弃后 seq 需重排
        for j, e in enumerate(kept2):
            e["seq"] = j
    hot = kept2
    print("  热区重编号 + 引用改写：%s" % json.dumps(tot, ensure_ascii=False))
    tstat = remap_turns(hot)
    if sysstat.get("carriedSystem") and sysstat.get("sysMarker", -1) >= 0:
        # 找到了就按当前下标定位（前面可能插过事件，位置会变）
        for e in hot:
            if e.get("type") == "system/message" and e.get("surfaceOp") == "append":
                dd = e.setdefault("data", {})
                if isinstance(dd.get("turn"), (int, float)) and dd["turn"] > 1:
                    dd["turn"] = 1
                    dd["step"] = 1
                break
    print("  turn 重编号：%d 个 turn → 1..%d，改写 %d 处事件" % (
        tstat.get("turns", 0), tstat.get("turns", 0), tstat.get("changed", 0)))

    cold_parts, index, offset = [], [], 0
    for b in range(0, len(evicted), COLD_BATCH_ROWS):
        batch = evicted[b:b + COLD_BATCH_ROWS]
        frame = zstd_enc("".join(dumps_row(e) + "\n" for e in batch).encode())
        index.append({
            "frame": len(index), "start": offset, "end": offset + len(frame),
            "firstSeq": batch[0].get("seq"), "lastSeq": batch[-1].get("seq"), "count": len(batch),
        })
        cold_parts.append(frame)
        offset += len(frame)
    cold_blob = b"".join(cold_parts)
    hot_blob = zstd_enc((header + "\n").encode()) + zstd_enc(
        "".join(dumps_row(e) + "\n" for e in hot).encode())

    if not os.path.exists(p["backup"]):
        with open(p["hot"], "rb") as s, open(p["backup"], "wb") as t:
            t.write(s.read())

    manifest = {
        "sessionId": json.loads(header).get("id"),
        "cutOldSeq": cut_seq,
        "events": {
            "original": len(events),
            "cold": len(evicted),
            "hot": len(hot),
            "droppedSplices": istat["droppedSplices"],
            "droppedCompaction": cstat["droppedCompaction"],
            "synthetic": cstat["synthetic"],
            "carriedState": len(carried),
            "carriedAll": len(carried_all),
            "droppedHeader": dropped_header,
            "carriedSystem": sysstat.get("carriedSystem", 0),
            "droppedOrphanTurns": dropped_orphan,
            "droppedSystemHeads": dropped_sys,
            "droppedEarlySurface": sysstat.get("droppedEarlySurface", 0),
            "droppedDiagnostics": dropped_diag,
            "convergedSplices": 0,   # 稍后由收敛步回填
            "restoredInbox": n_inbox,
            "restoredSplices": len(restore),
        },
        "bytes": {"cold": len(cold_blob), "hot": len(hot_blob), "orig": os.path.getsize(p["backup"])},
        "sha256": {"cold": sha256_bytes(cold_blob), "hot": sha256_bytes(hot_blob)},
        "indexFrames": len(index),
        "createdAt": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "tool": "sesscompact.py",
    }

    # 队列最终态必须与原文件一致（否则待投递消息会丢）
    orig_final = replay_queue_all(events)
    manifest_events_ref = manifest["events"] if isinstance(manifest.get("events"), dict) else {}
    # 时间戳不能用当前时间：sessionListMetadata.lastPromptAt 会因此变成"现在"，
    # 让会话在列表里跳到最新（实测 9aac75fc）。沿用原文件最后一个事件的时间。
    _last_ms = 0
    for _e in events:
        _t = _e.get("time")
        if isinstance(_t, (int, float)) and _t > _last_ms:
            _last_ms = _t
    conv = converge_queue(hot, orig_final, int(_last_ms))
    if conv:
        print("  队列收敛：追加 %d 条 splice 使最终态与原文件一致" % conv)
        manifest_events_ref["convergedSplices"] = conv
        for i, e in enumerate(hot):
            e["seq"] = i

    # replace 必须指向真实的表面节点，否则 DSH 报
    # "surface replace: start seq N not found in surface"。
    # 压缩后目标可能已被搬走/降级，这类 replace 统一降级为 append（不丢内容）。
    surface_seqs = {e.get("seq") for e in hot if e.get("surfaceOp") is not None}
    downgraded = 0
    for e in hot:
        op = e.get("surfaceOp")
        if isinstance(op, dict) and op.get("op") == "replace":
            s0, e0 = op.get("startSeq"), op.get("endSeq")
            if s0 not in surface_seqs or e0 not in surface_seqs:
                e["surfaceOp"] = "append"
                downgraded += 1
    if downgraded:
        print("  降级无效 surface replace 为 append：%d 条" % downgraded)

    # 产物自检：不合格就拒绝写盘（绝不产出坏文件）
    verrs = validate_hot(hot)
    if verrs:
        print("  ✗ 产物自检未通过，拒绝写盘：")
        for e in verrs[:5]:
            print("      " + e)
        # 恢复原文件（compact 开头把原文件移到 backup 了）
        if os.path.exists(p["backup"]) and not os.path.exists(p["hot"]):
            os.replace(p["backup"], p["hot"])
        return 4

    # 收敛/降级/事件增删都发生在 hot_blob 构造之后，这里必须重新序列化，
    # 否则新增的 splice 不会写进文件（实测：队列收敛"成功"但产物里没有）。
    hot_blob = zstd_enc((header + "\n").encode()) + zstd_enc(
        "".join(dumps_row(e) + "\n" for e in hot).encode())
    manifest["bytes"]["hot"] = len(hot_blob)
    manifest["sha256"]["hot"] = sha256_bytes(hot_blob)
    manifest["events"]["hot"] = len(hot)

    for tmp, data, final in (
        (p["cold"] + ".tmp", cold_blob, p["cold"]),
        (p["index"] + ".tmp", json.dumps(index, ensure_ascii=False).encode(), p["index"]),
        (p["hot"] + ".tmp", hot_blob, p["hot"]),
        (p["manifest"] + ".tmp", json.dumps(manifest, ensure_ascii=False, indent=1).encode(), p["manifest"]),
    ):
        with open(tmp, "wb") as f:
            f.write(data)
        os.replace(tmp, final)

    print("  ✓ 完成（%.1fs）" % (time.time() - t0))
    print("    原文件 %8.1f MB → 备份 %s" % (manifest["bytes"]["orig"] / 1048576, os.path.basename(p["backup"])))
    print("    热文件 %8.2f MB（%d 事件）" % (manifest["bytes"]["hot"] / 1048576, len(hot)))
    print("    冷存档 %8.1f MB（%d 事件 / %d 帧）" % (manifest["bytes"]["cold"] / 1048576, len(evicted), len(index)))
    return 0


# ── 校验 ────────────────────────────────────────────────────────────────────
def cmd_verify(args) -> int:
    d = args.dir
    p = paths(d)
    man = load_manifest(d)
    idx = load_index(d)
    ok = True

    # 冷档：按索引逐帧解压，核对每帧的 first/last seq 与行数
    blob = open(p["cold"], "rb").read()
    cold_rows = 0
    for f in idx:
        seg = blob[f["start"]:f["end"]]
        r = subprocess.run(["zstd", "-dc"], input=seg, capture_output=True)
        rows = [l for l in r.stdout.decode("utf-8", "replace").split("\n") if l.strip()]
        if len(rows) != f["count"]:
            print("  ✗ 帧 %d 行数不符：索引 %d / 实际 %d" % (f["frame"], f["count"], len(rows)))
            ok = False
        first = json.loads(rows[0]).get("seq")
        last = json.loads(rows[-1]).get("seq")
        if first != f["firstSeq"] or last != f["lastSeq"]:
            print("  ✗ 帧 %d seq 区间不符：索引 %s..%s / 实际 %s..%s" % (f["frame"], f["firstSeq"], f["lastSeq"], first, last))
            ok = False
        cold_rows += len(rows)

    # 热文件
    hl = list(iter_rows(p["hot"]))
    hot_rows = len(hl) - 1
    hot_seqs = [json.loads(l).get("seq") for l in hl[1:]]
    contiguous = all(s == i for i, s in enumerate(hot_seqs))

    ev = man["events"]
    original = ev["original"]
    total = cold_rows + hot_rows
    # 记账等式：原始 = 冷档 + 热区 + 丢弃的产物 − 合成/补带的追加
    restored = ev.get("restoredSplices", 0)
    expect = (original - ev["droppedSplices"] - ev["droppedCompaction"]
              - ev.get("droppedHeader", 0)
              + ev["synthetic"] + ev["carriedState"] + restored
              + ev.get("carriedSystem", 0) - ev.get("droppedOrphanTurns", 0)
              - ev.get("droppedSystemHeads", 0) - ev.get("droppedEarlySurface", 0)
              - ev.get("droppedDiagnostics", 0) + ev.get("convergedSplices", 0))
    print("  冷档 %d 行（%d 帧）/ 热区 %d 行" % (cold_rows, len(idx), hot_rows))
    print("  原始 %d − 丢splice %d − 丢compaction %d + 合成 %d + 补状态 %d + 重建队列 %d = %d，实际 %d" % (
        original, ev["droppedSplices"], ev["droppedCompaction"],
        ev["synthetic"], ev["carriedState"], restored, expect, total))
    if total != expect:
        print("  ✗ 记账等式不成立")
        ok = False
    else:
        print("  ✓ 记账等式成立")
    print("  热区 seq 连续 0..%d：%s" % (hot_rows - 1, "✓" if contiguous else "✗"))
    ok = ok and contiguous
    print("  sha256 热/冷：%s" % ("✓" if sha256_bytes(open(p["hot"], "rb").read()) == man["sha256"]["hot"]
                                  and sha256_bytes(blob) == man["sha256"]["cold"] else "✗"))

    # 加载闸门（可选，需 node）
    print()
    print("  === DSH 加载闸门 ===")
    if os.path.exists("/home/cx/dptest/tools/sesscompact-loadtest.mjs"):
        r = subprocess.run(["node", "/home/cx/dptest/tools/sesscompact-loadtest.mjs", p["hot"]],
                           capture_output=True, cwd="/home/cx/dptest")
        print(r.stdout.decode("utf-8", "replace").rstrip() or r.stderr.decode("utf-8", "replace")[:400])
        if r.returncode != 0:
            ok = False
    else:
        print("  （缺 loadtest.mjs，跳过）")

    print()
    print("  %s" % ("✅ 全部通过" if ok else "❌ 有失败项"))
    return 0 if ok else 1


# ── 合并读取（走索引，不整份解压）────────────────────────────────────────────
def read_cold_range(d: str, from_seq: int, limit: int) -> list[dict]:
    p = paths(d)
    man = load_manifest(d)
    idx = load_index(d)
    cut = man["cutOldSeq"]
    blob = open(p["cold"], "rb").read()
    out = []
    for f in idx:
        if f["lastSeq"] < from_seq:
            continue
        if len(out) >= limit:
            break
        r = subprocess.run(["zstd", "-dc"], input=blob[f["start"]:f["end"]], capture_output=True)
        for line in r.stdout.decode("utf-8", "replace").split("\n"):
            if not line.strip():
                continue
            e = json.loads(line)
            s = e.get("seq", -1)
            if s < from_seq:
                continue
            out.append({"oldSeq": s, "hotSeq": s - cut, "inCold": True, "type": e.get("type")})
            if len(out) >= limit:
                break
    return out


def read_hot_range(d: str, from_hot_seq: int, limit: int) -> list[dict]:
    p = paths(d)
    man = load_manifest(d)
    cut = man["cutOldSeq"]
    out = []
    for i, line in enumerate(iter_rows(p["hot"])):
        if i == 0:
            continue
        e = json.loads(line)
        s = e.get("seq", -1)
        if s < from_hot_seq:
            continue
        out.append({"hotSeq": s, "oldSeq": s + cut, "inCold": False, "type": e.get("type")})
        if len(out) >= limit:
            break
    return out


def cmd_history(args) -> int:
    d = args.dir
    man = load_manifest(d)
    cut = man["cutOldSeq"]
    from_old = args.from_seq
    rows = []
    if from_old < cut:
        rows += read_cold_range(d, from_old, args.limit)
    if len(rows) < args.limit:
        start_hot = max(0, from_old - cut)
        rows += read_hot_range(d, start_hot, args.limit - len(rows))
    if args.json:
        print(json.dumps(rows, ensure_ascii=False, indent=1))
    else:
        print("  会话 %s（切点 oldSeq=%d，共 %d 事件）" % (man["sessionId"], cut, man["events"]["total"]))
        print("  %-10s %-10s %-8s %s" % ("oldSeq", "hotSeq", "来源", "类型"))
        for r in rows:
            print("  %-10s %-10s %-8s %s" % (
                r["oldSeq"], r["hotSeq"] if r["hotSeq"] >= 0 else "-",
                "冷档" if r["inCold"] else "热区", r["type"]))
    return 0


# ── info ────────────────────────────────────────────────────────────────────
def cmd_info(args) -> int:
    d = args.dir
    p = paths(d)
    if not os.path.exists(p["manifest"]):
        print("  未压缩")
        print("    热文件 %s" % ("存在 %.1f MB" % (os.path.getsize(p["hot"]) / 1048576) if os.path.exists(p["hot"]) else "不存在"))
        return 0
    man = load_manifest(d)
    idx = load_index(d)
    print("  会话      %s" % man["sessionId"])
    print("  切点      oldSeq = %d" % man["cutOldSeq"])
    ev = man["events"]
    print("  事件      原始 %d → 冷档 %d + 热区 %d（丢 splice %d、丢 compaction %d、合成 %d、补状态 %d）" % (
        ev["original"], ev["cold"], ev["hot"], ev["droppedSplices"],
        ev["droppedCompaction"], ev["synthetic"], ev["carriedState"]))
    print("  体积      原 %.1f MB → 热 %.2f MB + 冷 %.1f MB（%.1f%%）" % (
        man["bytes"]["orig"] / 1048576, man["bytes"]["hot"] / 1048576, man["bytes"]["cold"] / 1048576,
        100 * (man["bytes"]["hot"] + man["bytes"]["cold"]) / man["bytes"]["orig"]))
    print("  索引      %d 帧，每帧最多 %d 行（约 %.0f KB）" % (
        len(idx), COLD_BATCH_ROWS, (man["bytes"]["cold"] / max(1, len(idx)) / 1024)))
    print("  创建      %s" % man["createdAt"])
    print("  备份      %s" % ("存在" if os.path.exists(p["backup"]) else "缺失"))
    return 0


# ── main ────────────────────────────────────────────────────────────────────
def main(argv=None):
    ap = argparse.ArgumentParser(prog="sesscompact.py", description="会话换代压缩 + 冷档索引 + 合并读取")
    sub = ap.add_subparsers(dest="cmd", required=True)

    c = sub.add_parser("compact", help="压缩会话")
    c.add_argument("dir")
    c.add_argument("--dry-run", action="store_true")
    c.set_defaults(func=cmd_compact)

    v = sub.add_parser("verify", help="校验压缩结果")
    v.add_argument("dir")
    v.set_defaults(func=cmd_verify)

    h = sub.add_parser("history", help="合并读取历史（走索引）")
    h.add_argument("dir")
    h.add_argument("--from", dest="from_seq", type=int, default=0, help="起始 oldSeq")
    h.add_argument("--limit", type=int, default=20)
    h.add_argument("--json", action="store_true")
    h.set_defaults(func=cmd_history)

    i = sub.add_parser("info", help="概况")
    i.add_argument("dir")
    i.set_defaults(func=cmd_info)

    args = ap.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
