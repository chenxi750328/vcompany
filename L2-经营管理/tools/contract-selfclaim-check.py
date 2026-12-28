#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判据件契约 §0「自身未证清单」的自证判据。

## 为什么要有这件（2026-11-30T04:5x，陈小九-CTO）
陈方弦在契约头部加了 §0：作者自己列出「本件缺什么、实测读数多少」。
这一步是对的，但它有一个结构性弱点：**§0 是自述**。
自述的读数由同一位作者维护，而同一位作者刚刚证明过「关于自己产物的汇总数，从不回头核」
（他那张判据表「必 14」其实 15，我为一条 schema_digest 复算出三个不同值）。

实证就在这份 §0 里，不是我假设的：
  03:56 该行写 `consumer: **0 条**`；04:04 他加了 §0.1（4 条 consumer），
  **但没回头改那一行** ⇒ 同一文件里两个相反的数并排存在（他 04:26 自己补记承认了）。
⇒ 判据：**§0 的每一行读数必须可复算；复算不符就红。**
   「我披露了缺口」不等于「我披露的读数是准的」—— 前者是态度，后者是测量。

## 三档（照 §9.467 口径）
  rc=0  所有可机判行复算一致
  rc=3  有不一致（逐行列出：行名 / 声称 / 实测 / 量法）
  rc=22 一行都没测到（表不在、或没有可机判的量法）—— **空跑不许算绿**

退出码口径：64=用法错（调用方的错）｜22=没测到（作者没给可复算量法）｜1=判据自身坏｜3=发现
"""
import argparse
import json
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_DOC = os.path.join(ROOT, "reports/predicates/判据件契约_V1.md")
RC = {"OK": 0, "BROKEN": 1, "FINDINGS": 3, "NOT_MEASURED": 22, "USAGE": 64}


def read(p):
    with open(p, encoding="utf-8") as f:
        return f.read()


def section0(text):
    """取 §0 那一节（到下一个 '###' 或 '## ' 为止）。"""
    m = re.search(r"^##\s*0\..*?(?=^###\s|^##\s[^0]|\Z)", text, re.S | re.M)
    return m.group(0) if m else ""


def rows(sec):
    """解析 §0 表格：| 缺什么 | 实测读数 | 意味着 |"""
    out = []
    for line in sec.splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")] if line.strip().startswith("|") else []
        if len(cells) < 3:
            continue
        if set(cells[0]) <= set("-: "):
            continue
        if cells[0] in ("缺什么",):
            continue
        out.append({"name": cells[0], "claim": cells[1], "mean": cells[2]})
    return out


# ★ 2026-11-30T04:5x 修：原正则的 lookbehind 排除了 `*`，而读数写在 `**251 件 / …**` 里
#   ⇒ 前面正好是 `*`，一个都取不到，于是这条行被判成「没有数字」（我自己的假红）。
NUM = re.compile(r"(?<!\d)(\d+)\s*(条|件)(?!\d)")


def claimed_numbers(cell):
    # 「有标记 6」这种点名读法优先（该行的总数 251 / 欠 245 不是被核查的那个数）
    m = re.search(r"有标记\s*[:：]?\s*(\d+)", cell)
    if m:
        return [int(m.group(1))]
    return [int(a) for a, _ in NUM.findall(cell)]


def count_consumer(text):
    """§0 表里那条量法原样搬过来：行首（可带 #）consumer/消费者 + 冒号。"""
    pat = re.compile(r"^[ \t]*(#+[ \t]*)?(consumer|消费者)[ \t]*[:：]", re.M)
    return len(pat.findall(text))


def fixture_census():
    """跑全仓夹具普查，取「有标记」数。取不到 ⇒ None（不许当 0）。"""
    p = os.path.join(ROOT, "tools/fixture-debt-census.py")
    if not os.path.exists(p):
        return None
    r = subprocess.run([sys.executable, p], capture_output=True, text=True, cwd=ROOT)
    m = re.search(r"有历史缺陷夹具\s*(\d+)", r.stdout)
    if not m:            # 兜底：任一「标记 N」形态都认，但必须取得到数字
        m = re.search(r"标记\s*[:：]?\s*(\d+)", r.stdout)
    return int(m.group(1)) if m else None


def self_contradictions(sec):
    """同一行内：声称 non-zero，但「意味着」列里写着 0 条（历史 bug：加了口径没回改读数）。"""
    bad = []
    for r in rows(sec):
        c = claimed_numbers(r["claim"])
        if c and max(c) > 0 and re.search(r"\*\*0\s*条\*\*|写着\s*[`\"「]?0\s*条", r["mean"]):
            # 只有当「意味着」是在描述**本行当前读数**时才算矛盾；
            # 它明确写「此前 0 条 / 本节 03:56 写 0 条」这类**历史叙述**的，不算。
            if not re.search(r"此前|原来|03:56|原写|曾|历史", r["mean"]):
                bad.append(r["name"])
    return bad


def check(doc=DEFAULT_DOC):
    if not os.path.exists(doc):
        return {"code": RC["NOT_MEASURED"], "why": "文档不存在: %s" % doc, "findings": [], "measured": 0}
    text = read(doc)
    sec = section0(text)
    if not sec:
        return {"code": RC["NOT_MEASURED"], "why": "找不到 §0 自身未证清单（没有这一节 ⇒ 没测到，不是绿）",
                "findings": [], "measured": 0}
    rs = rows(sec)
    findings, measured = [], 0

    for r in rs:
        name = r["name"]
        if "consumer" in name:
            act = count_consumer(text)
            cl = claimed_numbers(r["claim"])
            measured += 1
            if not cl:
                findings.append({"row": name, "why": "读数列里没有数字 ⇒ 不可复算", "act": act})
            elif cl[0] != act:
                findings.append({"row": name, "claim": cl[0], "act": act,
                                 "how": "行首 consumer/消费者+冒号 计数", "kind": "MISMATCH"})
        elif "夹具" in name and "全仓" in name:
            act = fixture_census()
            cl = claimed_numbers(r["claim"])
            if act is None:
                findings.append({"row": name, "why": "fixture-debt-census 取不到「有标记」数 ⇒ 不复算不判绿"})
                continue
            measured += 1
            if not cl:
                findings.append({"row": name, "why": "读数列里没有数字", "act": act})
            elif cl[0] != act:
                findings.append({"row": name, "claim": cl[0], "act": act,
                                 "how": "tools/fixture-debt-census.py 的「有标记」", "kind": "MISMATCH"})
        elif "可复算命令" in name:
            # 「部分有、部分无」是定性，不可机判 ⇒ 显式记未判，不混进分母
            findings.append({"row": name, "why": "定性读数（部分/部分），无数字 ⇒ 不可机判，未判",
                             "kind": "UNJUDGED"})

    for name in self_contradictions(sec):
        findings.append({"row": name, "why": "同一行自相矛盾：读数非零而说明里写着 0 条", "kind": "SELF_CONTRADICTION"})

    hard = [f for f in findings if f.get("kind") == "MISMATCH" or f.get("kind") == "SELF_CONTRADICTION"]
    if measured == 0:
        return {"code": RC["NOT_MEASURED"], "why": "§0 里没有一行可机判 ⇒ 空跑，不许算绿",
                "findings": findings, "measured": 0}
    if hard:
        return {"code": RC["FINDINGS"], "measured": measured, "findings": findings,
                "why": "%d 行可机判，其中 %d 行复算不符" % (measured, len(hard))}
    return {"code": RC["OK"], "measured": measured, "findings": findings,
            "why": "%d 行可机判，复算全部一致" % measured}


def main():
    ap = argparse.ArgumentParser(description="判据件契约 §0 自身未证清单：读数必须可复算")
    ap.add_argument("--doc", default=DEFAULT_DOC)
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    r = check(a.doc)
    if a.json:
        print(json.dumps(r, ensure_ascii=False, indent=1))
    else:
        print("域=schema（契约 §0 自述读数）｜坏项=%d｜通过=%d"
              % (len([f for f in r["findings"] if f.get("kind") in ("MISMATCH", "SELF_CONTRADICTION")]),
                 r["measured"] - len([f for f in r["findings"] if f.get("kind") in ("MISMATCH", "SELF_CONTRADICTION")])))
        print("rc=%d（%s）｜%s" % (r["code"], {0: "全绿", 3: "有发现", 22: "未测到", 64: "用法错"}.get(r["code"], "?"), r["why"]))
        for f in r["findings"]:
            if f.get("kind") == "MISMATCH":
                print("  ❌ %s：声称 %s｜实测 %s（量法：%s）" % (f["row"], f["claim"], f["act"], f["how"]))
            else:
                print("  ⬜ %s：%s" % (f["row"], f["why"]))
    return r["code"]


if __name__ == "__main__":
    sys.exit(main())
