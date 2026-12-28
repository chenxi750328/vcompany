#!/usr/bin/env python3
"""
review-flow.py — 评审意见流程引擎（总裁 2026-10-29 指示：评审台处理需要自动化）

功能：
  submit      提交评审意见 → 自动分发 → 起 24h 倒计时
  deadlines   检查超时 → 升级（只升一次，幂等）
  respond     作者提交答复
  status      返回所有意见的流程状态
  board       生成总裁看板数据（只展示需要总裁看的）

数据：
  reviews-site/data/annotations.jsonl  （意见，已有）
  reviews-site/data/review-flow-state.json （流程状态：分发/倒计时/升级/答复）
"""
import json, os, sys, fcntl
from datetime import datetime, timedelta, timezone

BASE = "/home/cx/dptest"
ANN_FILE = f"{BASE}/reviews-site/data/annotations.jsonl"
STATE_FILE = f"{BASE}/reviews-site/data/review-flow-state.json"
ESCALATION_LOG = f"{BASE}/reports/review-escalation-log.jsonl"

TZ = timezone(timedelta(hours=8))
DEADLINE_HOURS = 24  # 作者答复时限
ESCALATION_VP_HOURS = 48  # VP 处理时限
ESCALATION_PRESIDENT_HOURS = 72  # 总裁最终时限

# 文档作者映射（从文档元数据或 annotations 的 proposer 推断）
# 真源：每份文档的 authored_by 字段，或 IPD 角色表
AUTHOR_MAP = {
    "01-OR-list-merged": "陈方源（需求席）",
    "01-OR-list": "陈方源（需求席）",
    "02-需求分析": "陈方源（需求席）",
    "03-领域架构": "陈方弦（架构席）",
    "04-方案与成本": "陈小九（ENG席）",
    "05-TR2-分解表": "陈方源（需求席）",
    "TR2-IPD-review-package": "陈方源（需求席）",
    "subagent-backends": "陈小九（ENG席）",
    "PLAN-目录与分支策略": "陈小九（ENG席）",
    "IPD角色与AG分工": "陈小九（ENG席）",
    "smartag-TR1": "陈方源（需求席）",
    "verdict-T02": "陈方瑟（QA席）",
    "01-concept": "陈方弦（架构席）",
}

def now():
    return datetime.now(TZ).isoformat(timespec="seconds")

def load_annotations():
    out = []
    if not os.path.exists(ANN_FILE):
        return out
    with open(ANN_FILE) as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                out.append(json.loads(line))
            except Exception as e:
                print(f"[review-flow] annotations 第 {len(out)+1} 行 JSON 解析失败，跳过：{e}", file=sys.stderr)
    return out

def load_state():
    if not os.path.exists(STATE_FILE):
        return {}
    with open(STATE_FILE) as f:
        return json.load(f)

def save_state(state):
    lock = STATE_FILE + ".lock"
    with open(lock, 'w') as lf:
        fcntl.flock(lf, fcntl.LOCK_EX)
        with open(STATE_FILE, 'w') as f:
            json.dump(state, f, ensure_ascii=False, indent=2)
        fcntl.flock(lf, fcntl.LOCK_UN)

def get_author(doc):
    return AUTHOR_MAP.get(doc, "未识别（需 VP 指派）")

def submit_annotation(doc, anchor, text, severity, proposer):
    """提交评审意见 → 自动分发"""
    # 1. 先取号，再写入 annotations.jsonl
    #    TSK-DEL-0337 修复：原实现「先 append 后补 seq」⇒ 落盘行无 seq；
    #    下游 close/巡检/open-items 均按 seq 匹配 ⇒ 该批注等于没进台账（事件→annotations 断链）。
    seq = _get_last_seq() + 1
    ann = {
        "seq": seq, "ts": now(), "doc": doc, "anchor": anchor,
        "severity": severity, "proposer": proposer, "text": text
    }
    with open(ANN_FILE, 'a') as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        f.write(json.dumps(ann, ensure_ascii=False) + "\n")
        fcntl.flock(f, fcntl.LOCK_UN)
    
    # 2. 识别作者 + 起倒计时
    state = load_state()
    author = get_author(doc)
    state[str(seq)] = {
        "seq": seq,
        "doc": doc,
        "author": author,
        "proposer": proposer,
        "severity": severity,
        "text": text,
        "status": "awaiting_response",  # awaiting_response / responded / confirmed / closed
        "submitted_at": now(),
        "deadline": (datetime.now(TZ) + timedelta(hours=DEADLINE_HOURS)).isoformat(timespec="seconds"),
        "response": None,
        "response_at": None,
        "escalated_vp": False,
        "escalated_president": False,
        "escalated_at": None,
    }
    save_state(state)
    
    # 3. 写作者 inbox
    author_dir = f"{BASE}/data/{author.split('（')[0].replace(' ','')}/inbox"
    os.makedirs(author_dir, exist_ok=True)
    inbox_file = f"{author_dir}/REVIEW-RESPONSE-req-{seq}.md"
    with open(inbox_file, 'w') as f:
        f.write(f"# 评审意见待答复\n\n")
        f.write(f"**seq**: {seq}\n")
        f.write(f"**文档**: {doc}\n")
        f.write(f"**位置**: {anchor}\n")
        f.write(f"**严重度**: {severity}\n")
        f.write(f"**提出人**: {proposer}\n")
        f.write(f"**你的意见**: {text}\n")
        f.write(f"\n**期限**: {state[str(seq)]['deadline']}\n")
        f.write(f"\n## 你的答复\n（写在这里，或调 `python3 tools/review-flow.py respond --seq {seq} --text \"...\"`）\n")
    
    return {"seq": seq, "author": author, "deadline": state[str(seq)]['deadline']}

def check_deadlines():
    """检查超时 → 升级（只升一次，幂等）"""
    state = load_state()
    now_dt = datetime.now(TZ)
    escalated = []
    
    for key, s in state.items():
        if s.get("status") not in ("awaiting_response", "responded"):
            continue
        deadline = datetime.fromisoformat(s["deadline"])
        elapsed_h = (now_dt - datetime.fromisoformat(s["submitted_at"])).total_seconds() / 3600
        
        if elapsed_h > ESCALATION_VP_HOURS and not s.get("escalated_vp"):
            s["escalated_vp"] = True
            s["escalated_at"] = now()
            escalated.append({"seq": s["seq"], "level": "VP", "at": now()})
        
        if elapsed_h > ESCALATION_PRESIDENT_HOURS and not s.get("escalated_president"):
            s["escalated_president"] = True
            if not s.get("escalated_at"):
                s["escalated_at"] = now()
            escalated.append({"seq": s["seq"], "level": "总裁", "at": now()})
    
    if escalated:
        save_state(state)
        # 写升级日志（append-only）
        with open(ESCALATION_LOG, 'a') as f:
            for e in escalated:
                f.write(json.dumps(e, ensure_ascii=False) + "\n")
        # 升级上台（只升一次，stage-president-item 幂等）
        for e in escalated:
            _escalate_to_board(e["seq"], e["level"], state)
    
    return escalated

def respond(seq, response_text, author):
    """作者提交答复。

    2026-11-27 修 BUG：评委从评审台 UI 直接落盘的批注（POST /api/annotations）
    **不经 submit**，所以 state 里没有 ⇒ 作者答复恒报 `ValueError: seq N not found`，
    IPD 第②步在机制上跑不通。现改为「按需认领」：state 缺失时从 annotations.jsonl
    认领该批注并建 state 条目（标记 adopted=true），再写答复。
    """
    state = load_state()
    key = str(seq)
    if key not in state:
        try:
            seq_int = int(seq)
        except (TypeError, ValueError):
            raise ValueError(f"seq {seq} 不是合法批注号")
        ann = next((a for a in load_annotations() if a.get("seq") == seq_int), None)
        if ann is None:
            raise ValueError(f"seq {seq} 既不在 review-flow-state，也不在 annotations.jsonl")
        state[key] = {
            "seq": seq_int,
            "doc": ann.get("doc"),
            "proposer": ann.get("proposer"),
            "author": author or "",
            "status": "awaiting_response",
            "submitted_at": ann.get("ts"),
            "adopted": True,          # 标记：非 submit 登记，是评审台落盘后认领的
        }
    state[key]["response"] = response_text
    state[key]["response_at"] = now()
    state[key]["status"] = "responded"
    save_state(state)
    return {"seq": seq, "status": "responded"}

def get_status():
    """返回所有意见的流程状态"""
    state = load_state()
    anns = load_annotations()
    ann_by_seq = {a.get('seq'): a for a in anns if a.get('seq')}
    
    results = []
    for key, s in sorted(state.items(), key=lambda x: int(x[0])):
        results.append(s)
    return results

def get_board():
    """生成总裁看板数据（只展示需要总裁看的）"""
    state = load_state()
    
    awaiting = [s for s in state.values() if s.get("status") == "awaiting_response"]
    responded = [s for s in state.values() if s.get("status") == "responded"]
    closed = [s for s in state.values() if s.get("status") == "closed"]
    
    board = {
        "ts": now(),
        "summary": {
            "total": len(state),
            "awaiting_response": len(awaiting),
            "responded_pending_confirm": len(responded),
            "closed": len(closed),
        },
        "awaiting": [
            {
                "seq": s["seq"],
                "text": s["text"][:80],
                "author": s["author"],
                "hours_left": max(0, int((datetime.fromisoformat(s["deadline"]) - datetime.now(TZ)).total_seconds() / 3600)),
                "escalated": s.get("escalated_vp", False),
            }
            for s in sorted(awaiting, key=lambda x: x["seq"])
        ],
        "responded": [
            {
                "seq": s["seq"],
                "text": s["text"][:80],
                "response": (s.get("response") or "")[:200],
                "responded_at": s.get("response_at"),
            }
            for s in sorted(responded, key=lambda x: x["seq"])
        ],
    }
    return board

def _get_last_seq():
    anns = load_annotations()
    if not anns:
        return 0
    return max(a.get("seq", 0) for a in anns)

def _escalate_to_board(seq, level, state):
    """升级上台（幂等）。§10.4：判 returncode；10=幂等不重试；20/2 落 stage-failures+重试1次。"""
    s = state.get(str(seq), {})
    if not s:
        return
    # 统一走 stage_client.call_stage（§10.4 契约，禁静默吞异常；异常/20/2 都落 reports/stage-failures.jsonl）
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import stage_client
    note = f"评审意见 seq {seq}（{s.get('text','')[:40]}）超时未{('答复' if level=='VP' else '处理')}。作者={s.get('author')}。"
    args = [
        "--category", "HIGH_SEV_ANNOTATION_OPEN",
        "--doc", s.get("doc", ""),
        "--target", f"seq{seq}",
        "--note", note,
        "--by", "review-flow（自动）",
    ]
    ok, rc, out = stage_client.call_stage(args, caller="review-flow._escalate_to_board", timeout=15)
    if not ok:
        print(f"[review-flow] stage 上台失败 rc={rc}（已落 reports/stage-failures.jsonl）：{out[:200]}",
              file=sys.stderr)

# === CLI ===
if __name__ == "__main__":
    import argparse
    p = argparse.ArgumentParser(description="评审意见流程引擎")
    sub = p.add_subparsers(dest="cmd")
    
    s = sub.add_parser("submit", help="提交评审意见")
    s.add_argument("--doc", required=True)
    s.add_argument("--anchor", default="")
    s.add_argument("--text", required=True)
    s.add_argument("--severity", default="中", choices=["高","中","低"])
    s.add_argument("--proposer", required=True)
    
    sub.add_parser("deadlines", help="检查超时并升级")
    
    s = sub.add_parser("respond", help="作者提交答复")
    s.add_argument("--seq", type=int, required=True)
    s.add_argument("--text", required=True)
    s.add_argument("--author", default="")
    
    sub.add_parser("status", help="查看所有状态")
    sub.add_parser("board", help="生成总裁看板数据")
    
    args = p.parse_args()
    
    if args.cmd == "submit":
        r = submit_annotation(args.doc, args.anchor, args.text, args.severity, args.proposer)
        print(json.dumps(r, ensure_ascii=False, indent=2))
    elif args.cmd == "deadlines":
        r = check_deadlines()
        print(json.dumps(r, ensure_ascii=False, indent=2) if r else "无超时项")
    elif args.cmd == "respond":
        r = respond(args.seq, args.text, args.author)
        print(json.dumps(r, ensure_ascii=False, indent=2))
    elif args.cmd == "status":
        r = get_status()
        print(json.dumps(r, ensure_ascii=False, indent=2))
    elif args.cmd == "board":
        r = get_board()
        print(json.dumps(r, ensure_ascii=False, indent=2))
    else:
        p.print_help()
