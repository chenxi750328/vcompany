#!/usr/bin/env python3
"""subagent-launch.py — SUBAG 启动流程（按记忆层级设计）。

复算缺陷：原 subagent 派单只读派单 prompt，不读 AG 记忆真源/claim 层，
导致 subagent 不带 AG 身份记忆（见「代陈方柱」审查会话无陈方柱记忆）。

设计启动流程(对齐 SmartAG记忆层级含分身_V1 + AG记忆接口封装_V1):
  1. 解析目标 AG(memberId) + clone(scope)
  2. 注入 L1 身份(AG 真源 recent.md) + L2 角色 + L3 项目 + L4 任务
  3. 注入本 clone scope 派生视图(memory-views/<clone>.md)
  4. 注入 COG claim 层检索结果(按任务相关性)
  5. 上下文预算: 超 ceiling_tokens 拆子任务 fan-out

用法:
  python3 tools/subagent-launch.py --ag chenxiaojiu --clone CS-CLI --task "复算记忆一致性"
  python3 tools/subagent-launch.py --ag chenfangzhu --clone main --task "架构审查" --emit-prompt
"""
import argparse
import json
import os
import sys

BASE = "/home/cx/dptest"
AG_MEMORY = lambda ag: f"{BASE}/data/{ag}/memory/recent.md"
CLAIMS = f"{BASE}/reports/claims.jsonl"
CLONE_VIEW = lambda clone: f"{BASE}/reports/memory-views/{clone}.md"


def load_identity(ag):
    """L1 身份记忆真源。"""
    p = AG_MEMORY(ag)
    if os.path.exists(p):
        return open(p, encoding="utf-8").read()
    return ""


def load_clone_view(clone):
    """L2 分身 scope 派生视图。"""
    p = CLONE_VIEW(clone)
    if os.path.exists(p):
        return open(p, encoding="utf-8").read()
    return ""


def recall_claims(task, scope=None, max_items=20):
    """COG claim 层检索(按任务关键词，匹配 subject+object+source_text；rule 类优先加权，R2-4)。"""
    if not os.path.exists(CLAIMS):
        return []
    kw = [w for w in task.lower().split() if len(w) > 2]
    scored = []
    for line in open(CLAIMS, encoding="utf-8"):
        c = json.loads(line)
        hay = (str(c.get("subject", "")) + " " + str(c.get("object", "")) + " " + str(c.get("source_text", ""))).lower()
        hits = sum(1 for w in kw if w in hay)
        if hits:
            weight = 3 if c.get("predicate") in ("rule", "requires", "forbids", "mandates") else 1
            scored.append((hits * weight, c))
    scored.sort(key=lambda x: -x[0])
    return [c for _, c in scored[:max_items]]


def build_prompt(ag, clone, task):
    """组装 SUBAG 启动 prompt(注入记忆层级，不暴露路径给上层语义)。"""
    identity = load_identity(ag)
    view = load_clone_view(clone)
    claims = recall_claims(task)
    parts = [
        f"# SUBAG 启动上下文 · AG={ag} clone={clone}",
        "## L1 身份记忆(真源)",
        identity[:1500],
        "## L2 分身 scope 视图",
        view[:1500],
        "## COG 共享认知(claim 检索)",
        ("\n".join(f"- {c.get('subject','')} | {c.get('object','') or c.get('claim','')} | 原文: {c.get('source_text','')[:160]}" for c in claims)
         if claims else "⚠️ 未命中任何 claim（无相关记忆知识，本任务需自行核实，不得静默假设）"),
        "## L4 本任务",
        task,
    ]
    return "\n".join(parts)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ag", required=True)
    ap.add_argument("--clone", required=True)
    ap.add_argument("--task", required=True)
    ap.add_argument("--emit-prompt", action="store_true", help="输出组装 prompt(供派单)")
    args = ap.parse_args()
    prompt = build_prompt(args.ag, args.clone, args.task)
    if args.emit_prompt:
        print(prompt)
    else:
        print(json.dumps({"ag": args.ag, "clone": args.clone, "task": args.task,
                         "identity_chars": len(prompt), "claims_injected": len(recall_claims(args.task))},
                         ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
