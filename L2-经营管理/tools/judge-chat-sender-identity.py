#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""judge-chat-sender-identity.py —— 判据：chat 的发件人须能唯一定位到分身

背景（2026-12-02 11:16 陈小九/VP）：
  我连续两轮向总裁误报「陈克劳在发 STEP0 版本」。查账：
    chat-20261202-090613-a85003  from=chenxiaojiu  to=陈小九  by_seat=None
  而 chenxiaojiu 下有 4 个分身：main(VP) / QWFN / DP(CTO) / QWFN2(AP)。
  from 只到 ag_id 粒度 ⇒ 「哪个陈小九说的」在数据层查不出来
  ⇒ 只能靠对方自述或标题相邻性脑补 ⇒ 误认。

判据主张：
  凡是 from 落在「一个 ag_id 对应多个 clone」的席位上的消息，
  必须另有字段（by_seat / clone / 署名后缀）能把发件人唯一化。

三阶自证：
  一阶：现网（存在多分身席位且 from 无区分）⇒ 红
  二阶：全部消息都能唯一化 ⇒ 绿
  三阶：负控 —— 造一条「只有 from 且该 ag 有多分身」的行 ⇒ 必须判红

用法：
  python3 tools/judge-chat-sender-identity.py            # 判现网
  python3 tools/judge-chat-sender-identity.py --selftest # 三阶自证
  python3 tools/judge-chat-sender-identity.py --json

红线：只读 chats.jsonl 与 clones.json，不写任何文件。
"""
import argparse
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CHATS = os.path.join(ROOT, "data", "dispatch", "chats.jsonl")
CLONES = os.path.join(ROOT, "config", "agnet", "clones.json")

# 能唯一化发件人的字段（有任一个非空即可）
IDENTITY_FIELDS = ("by_seat", "clone", "clone_id", "by_clone")
# 署名后缀：ag_id 后面带 -XXX / 空格 XXX
SUFFIX_RE = re.compile(r"(chenxiaojiu|chenkelao|chenzhengfei)\s*[-_ ]\s*([A-Za-z][\w\-]{1,20})")


def load_multi_clone_seats():
    """返回 {ag_id: [clone_id,...]}，只保留分身数 > 1 的。"""
    if not os.path.exists(CLONES):
        return {}, "clones.json 不存在"
    try:
        d = json.load(open(CLONES, encoding="utf-8"))
    except Exception as e:
        return {}, "clones.json 解析失败: %s" % e
    m = {}
    clones = d.get("clones") if isinstance(d, dict) else None
    if isinstance(clones, list):
        for c in clones:
            if not isinstance(c, dict):
                continue
            ag = c.get("ag_id") or c.get("seat")
            cid = c.get("clone_id") or c.get("id")
            if ag and cid:
                m.setdefault(ag, []).append(cid)
    elif isinstance(clones, dict):
        for k, v in clones.items():
            if isinstance(v, dict):
                ag = v.get("ag_id") or k
                cid = v.get("clone_id") or k
                m.setdefault(ag, []).append(cid)
    return {k: v for k, v in m.items() if len(v) > 1}, ""


def judge_rows(rows, multi):
    """rows: [{from, by_seat, clone, text, chat_id}] → 统计"""
    bad = []
    checked = 0
    for r in rows:
        frm = str(r.get("from") or "").strip()
        if not frm:
            continue
        # 归一：取 ag_id 部分（可能带 -CTO 后缀）
        base = frm
        m = SUFFIX_RE.search(frm)
        if m:
            base = m.group(1)
        if base not in multi:
            continue          # 单分身席位，不需要区分
        checked += 1
        has_field = any(str(r.get(k) or "").strip() for k in IDENTITY_FIELDS)
        has_suffix = bool(m)
        if not (has_field or has_suffix):
            bad.append({"chat_id": r.get("chat_id"), "from": frm,
                        "multi_clones": multi[base],
                        "text_head": str(r.get("text") or "")[:60]})
    return {"checked_multi_clone_rows": checked, "bad": bad,
            "verdict": "PASS" if not bad else "FAIL"}


def run(rows=None, json_out=False):
    multi, err = load_multi_clone_seats()
    if err:
        print(json.dumps({"verdict": "FAIL", "error": err}, ensure_ascii=False))
        return 1
    if rows is None:
        rows = []
        for ln in open(CHATS, encoding="utf-8", errors="ignore"):
            ln = ln.strip()
            if not ln:
                continue
            try:
                rows.append(json.loads(ln))
            except Exception:
                continue
    res = judge_rows(rows, multi)
    res["multi_clone_seats"] = multi
    if json_out:
        print(json.dumps(res, ensure_ascii=False))
    else:
        print("判据：chat 发件人须能唯一定位到分身")
        print("  多分身席位：%s" % (multi or "（无）"))
        print("  落在多分身席位上的消息 = %d 条" % res["checked_multi_clone_rows"])
        print()
        if res["bad"]:
            print("  ❌ 无法区分的 %d 条（前 5）：" % len(res["bad"]))
            for b in res["bad"][:5]:
                print("     %s  from=%s  clones=%s  %s"
                      % (b["chat_id"], b["from"], "/".join(b["multi_clones"]), b["text_head"]))
            print()
            print("  ⇒ from 只到 ag_id ⇒ 「哪个分身说的」不可判 ⇒ 只能靠相邻性脑补")
        else:
            print("  ✅ 全部可区分")
        print()
        print("RESULT: %s" % res["verdict"])
    return 0 if res["verdict"] == "PASS" else 1


def selftest():
    ok = True
    multi = {"chenxiaojiu": ["main", "QWFN", "DP", "QWFN2"]}

    # 一阶：现网形态 —— from 只有 ag_id，无 by_seat ⇒ 必须红
    r1 = judge_rows([{"chat_id": "c1", "from": "chenxiaojiu", "by_seat": None, "text": "x"}], multi)
    print("[一阶] from 只有 ag_id ⇒ %s（期望 FAIL）%s" % (r1["verdict"], "✅" if r1["verdict"] == "FAIL" else "❌"))
    ok &= r1["verdict"] == "FAIL"

    # 二阶：带 by_seat ⇒ 必须绿
    r2 = judge_rows([{"chat_id": "c1", "from": "chenxiaojiu", "by_seat": "DP", "text": "x"}], multi)
    print("[二阶] 带 by_seat=DP ⇒ %s（期望 PASS）%s" % (r2["verdict"], "✅" if r2["verdict"] == "PASS" else "❌"))
    ok &= r2["verdict"] == "PASS"

    # 二阶b：署名后缀 ⇒ 必须绿
    r3 = judge_rows([{"chat_id": "c1", "from": "chenxiaojiu-CTO", "text": "x"}], multi)
    print("[二阶b] from 带 -CTO 后缀 ⇒ %s（期望 PASS）%s" % (r3["verdict"], "✅" if r3["verdict"] == "PASS" else "❌"))
    ok &= r3["verdict"] == "PASS"

    # 三阶负控：单分身席位不该被判红（不许扩大打击）
    r4 = judge_rows([{"chat_id": "c1", "from": "chenzhengqi", "text": "x"}],
                    {"chenxiaojiu": ["main", "DP"]})
    print("[三阶] 单分身席位 from=chenzhengqi ⇒ %s（期望 PASS，不许扩大打击）%s"
          % (r4["verdict"], "✅" if r4["verdict"] == "PASS" else "❌"))
    ok &= r4["verdict"] == "PASS"

    print()
    print("SELFTEST: %s" % ("PASS（能红能绿且不扩大打击）" if ok else "FAIL"))
    return 0 if ok else 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    return run(json_out=a.json)


if __name__ == "__main__":
    sys.exit(main())
