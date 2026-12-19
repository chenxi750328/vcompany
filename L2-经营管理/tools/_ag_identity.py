#!/usr/bin/env python3
"""AG 身份解析：一个输入，多种写法 —— 但**出口只有一个 ag_id**。

来由（VP 2026-11-28 20:01 §二④）：
  他上台被拒 5 次，其中一次是 `--by chenxiaojiu (VP)` ⇒ register 报「不是有效 ag_id」。
  而他把顺条指出来：
    **`--by`（台账工具）要裸 ag_id；`--as`（commit 脚本）要中文名 ——
      两个工具对「我是谁」期望的格式是相反的，而它们的报错都只说「不是有效 ag_id」，不说明该用哪个形态。**

★ 处置原则：**不让两个角色分开记，而是让入口自己消歧**（同 VP 这条：「立一条归属纪律的成本，高于直接消除那个歧义」）。
  所以本件做两件事：
    ① 任何写法 → 唯一 ag_id（裸 id / `id (ROLE)` / 中文 dsh_title / 带后缀的中文名）
    ② 解析不出来时，**列出接受形态和近似候选**，而不是只说「不是有效 ag_id」
  ★ 但**绝不静默改语义**：解析成功必须由调用方打印"你给的是 X，用的是 Y"。
"""
import json
import os
import re

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CLONES = os.path.join(BASE, "config", "agnet", "clones.json")


def _entries():
    d = json.load(open(CLONES, encoding="utf-8"))
    out = []
    for c in d.get("clones") or []:
        out.append({"ag_id": c.get("ledger_actor") or c.get("clone_id"),
                    "clone_id": c.get("clone_id"),
                    "titles": [t for t in (c.get("dsh_title"), c.get("clone_id")) if t],
                    "role": (c.get("role") or "")[:20]})
    return [e for e in out if e["ag_id"]]


def _norm(s):
    """去掉括号后缀与空白：`chenxiaojiu (VP)` → `chenxiaojiu`；`陈小九-VP (main)` → `陈小九-VP`。"""
    s = str(s or "").strip()
    s = re.sub(r"[（(][^）)]*[）)]\s*$", "", s).strip()
    return s


def resolve(raw):
    """返回 (ag_id, how)；解析不出返回 (None, reason_dict)。"""
    if raw is None or not str(raw).strip():
        return None, {"reason": "空值", "accepted_forms": _forms(), "candidates": []}
    s = str(raw).strip()
    entries = _entries()
    ids = {e["ag_id"] for e in entries} | {e["clone_id"] for e in entries}
    if s in ids:
        return s, "裸 ag_id"
    t = _norm(s)
    if t in ids:
        return t, "去掉括号后缀"
    # 中文名 / dsh_title：允许「陈小九-VP」「陈小九」「VP(陈小九)」这类
    for e in entries:
        for title in e["titles"]:
            if t == title or t == _norm(title):
                return e["ag_id"], "dsh_title 匹配（%s）" % title
    for e in entries:
        for title in e["titles"]:
            core = _norm(title).split("-")[0]
            if core and core == t:
                return e["ag_id"], "dsh_title 主名匹配（%s）" % title
    cand = sorted({e["ag_id"] for e in entries
                   if t and (t[:3] in (e["ag_id"] or "") or any(t[:2] in x for x in e["titles"]))})
    return None, {"reason": "无法解析为任何 ag_id：%r" % s,
                  "accepted_forms": _forms(),
                  "candidates": cand[:8],
                  "hint": "台账类工具（--by/--dispatcher）要**裸 ag_id**；commit 脚本（--as）要**中文名**。"
                          "两个工具期望相反，本件负责把它消歧。"}


def _forms():
    return ["裸 ag_id（chenxiaojiu）", "ag_id + 角色说明（chenxiaojiu (VP)）",
            "中文 dsh_title（陈小九-VP）", "dsh_title 主名（陈小九）"]


def resolve_or_none(raw):
    ag, how = resolve(raw)
    return ag
