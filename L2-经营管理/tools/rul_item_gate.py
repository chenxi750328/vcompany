#!/usr/bin/env python3
"""裁决项 V2 判据（TSK-GRV-0341 ①｜规范 docs/02-org/总裁裁决项规范_V2.md）

单一判据源：三处写入口（stage-president-item.py / task-update.py --note /
reports/president-rulings-rewrite.json 写入路径）与 8300 渲染面都 import 这里，
避免各自一套口径漂移。

用法：
    from rul_item_gate import check, check_note
    res = check({"title": "...", "background": "...", "options": [...], "impact": "..."})
    res["ok"], res["problems"]
    res = check_note("【问题】…【背景】…")       # 台账 note 六要素版

退出码约定（CLI）：0=合格；1=不合格
"""
from __future__ import annotations

import json
import re
import sys
from typing import Any, Dict, Iterable, List, Optional

# V2 §2 六要素（顺序即页面顺序）
SECTIONS = ("【问题】", "【背景】", "【描述】", "【根因】", "【措施】", "【决策建议】")
# 必备补充段
REQUIRED_EXTRA = ("【不裁会怎样】",)

HEAD_RE = re.compile(r"^【([^】]{1,20})】(.*)$")
EXEC_RE = re.compile(r"执行人|由[^，。]{0,12}席|我|陈[\u4e00-\u9fa5]{1,3}|VP|QA|测试席|开发席|架构席|总裁")
CONSEQ_RE = re.compile(r"选完(后)?会发生什么|会发生什么|后果")


def split_sections(note: str) -> Dict[str, str]:
    """把「【段名】正文」格式的 note 切成 {段名: 正文}（续行归上一段）。"""
    parts: Dict[str, str] = {}
    cur: Optional[str] = None
    buf: List[str] = []
    for line in str(note or "").splitlines():
        t = line.strip()
        m = HEAD_RE.match(t)
        if m:
            if cur is not None:
                parts[cur] = "\n".join(buf).strip()
            cur, buf = m.group(1), ([m.group(2).strip()] if m.group(2).strip() else [])
        elif cur is not None:
            buf.append(t)
    if cur is not None:
        parts[cur] = "\n".join(buf).strip()
    return parts


def parse_options(note: str) -> List[Dict[str, str]]:
    """从【选项】段解析 A/B/C… → [{label, detail}]。"""
    sec = split_sections(note).get("选项", "")
    out: List[Dict[str, str]] = []
    for line in sec.splitlines():
        t = line.strip()
        m = re.match(r"^([A-Z])[\s：:.\-—]+(.+)$", t)
        if not m:
            continue
        lab, body = m.group(1), m.group(2).strip()
        out.append({"label": "%s：%s" % (lab, body[:80]), "detail": body})
    return out


def is_six_element(note: str) -> bool:
    n = str(note or "")
    # TSK-DEL-0577 A3（VP 2026-11-26 04:51）：【影响】与【不裁会怎样】互为同义词
    # （对齐 stage-president-item.py G5 _imp_key 既有口径；负控见 _test-dec-note-gate-0577.py）
    return all(s in n for s in SECTIONS) and (("【不裁会怎样】" in n) or ("【影响】" in n))


def _text_of(item: Dict[str, Any], key: str) -> str:
    v = item.get(key)
    if v is None:
        return ""
    if isinstance(v, (list, tuple)):
        return "\n".join(str(x) for x in v)
    return str(v)


def check(item: Dict[str, Any], require_six: bool = True) -> Dict[str, Any]:
    """判据主体。item 支持两种形态：

    1) 台面 item（title/background/options/impact/recommendation）
    2) 台账行（note 六要素版；先 check_note 转成 item 再复用）
    """
    problems: List[str] = []

    title = str(item.get("title") or item.get("question") or "").strip()
    if require_six and len(title) < 8:
        problems.append("问题描述过短（<8 字）")
    if re.search(r"^(\\s*[ABC][:：])", title):
        problems.append("问题描述是选项串（A:/B: 开头），不是问题")

    note = str(item.get("note") or "")
    body = "\n".join([_text_of(item, k) for k in ("background", "stakes", "description", "root_cause", "actions")] + [note])
    if require_six:
        for s in SECTIONS:
            if s not in body and s != "【问题】":
                problems.append("缺六要素段 %s" % s)
        # TSK-DEL-0577 A3（VP 2026-11-26 04:51）：「不裁会怎样」的满足条件放宽为
        # 「字面出现」或「impact 字段非空」两者之一。
        # 这是同义词臂（【影响】段内容经 check_note 注入 impact），不是统一放宽：
        # 既无字面又无 impact 的卡仍然红（负控 _test-dec-note-gate-0577.py 机判④）。
        if "不裁会怎样" not in (_text_of(item, "impact") + note) and not str(item.get("impact") or "").strip():
            problems.append("缺「不裁会怎样」（或 impact/【影响】非空）")

    opts = item.get("options") or []
    if not opts:
        problems.append("没有选项")
    labels: List[str] = []
    for i, o in enumerate(opts):
        if isinstance(o, dict):
            lab = str(o.get("label") or "").strip()
            det = str(o.get("detail") or o.get("desc") or "")
        else:
            lab, det = str(o).strip(), ""
        if not lab:
            problems.append("选项%d 缺 label" % (i + 1))
        labels.append(lab)
        if not CONSEQ_RE.search(det):
            problems.append("选项%d 缺「选完(后)会发生什么」" % (i + 1))
        if not EXEC_RE.search(det + lab):
            problems.append("选项%d 缺执行人" % (i + 1))
    if len(labels) != len(set(labels)):
        problems.append("选项 label 重复")

    if not str(item.get("recommendation") or "").strip():
        rec = any(isinstance(o, dict) and o.get("recommended") for o in opts)
        if not rec:
            problems.append("既没标推荐项，也没写建议")

    return {"ok": not problems, "problems": problems}


def check_note(note: str) -> Dict[str, Any]:
    """台账 note（六要素版）专用：先切成 item 再走 check。"""
    secs = split_sections(note)
    item = {
        "title": secs.get("问题", ""),
        "background": secs.get("背景", ""),
        "stakes": secs.get("要您裁", ""),
        "description": secs.get("描述", ""),
        "root_cause": secs.get("根因", ""),
        "actions": secs.get("措施", ""),
        # TSK-DEL-0577 A3（VP 2026-11-26 04:51）：【影响】与【不裁会怎样】互为同义词，
        # 对齐 stage-president-item.py G5 _imp_key（L470）既有口径：有【影响】优先取【影响】。
        # 21 张「只改段名即 PASS」的卡（AC 04:51 实测 4%）由此转为合格，note 原文一字不动。
        "impact": (secs.get("影响", "") if "影响" in secs
                   else secs.get("不裁会怎样", "")),
        "recommendation": secs.get("决策建议", ""),
        "options": parse_options(note),
        "note": note,
    }
    return check(item)


def check_rewrite_file(path: str) -> Dict[str, Any]:
    """0341②：改写层（reports/president-rulings-rewrite.json）写入前/后统一校验。

    items 里每张卡必须过 V2 判据；返回 {ok, checked, problems:{id: [...]}}。
    写入工具（或人工脚本）落盘前应调用本函数，不合格不写。
    """
    d = json.loads(open(path, encoding="utf-8").read())
    items = d.get("items") or {}
    bad: Dict[str, List[str]] = {}
    for tid, it in items.items():
        if not isinstance(it, dict):
            bad[tid] = ["item 不是对象"]
            continue
        # 改写层字段名：title/background/options/impact/recommendation（+evidence_refs）
        card = {
            "title": it.get("title") or it.get("question") or "",
            "background": it.get("background") or "",
            "impact": it.get("impact") or "",
            "recommendation": it.get("recommendation") or it.get("recommend") or "",
            "options": it.get("options") or [],
        }
        # 改写层是结构化字段（不是六段 note）→ 只校验「每选项三件套 + 影响 + 建议」，不要求【】段标记
        res = check(card, require_six=False)
        if not res["ok"]:
            bad[tid] = res["problems"]
    return {"ok": not bad, "checked": len(items), "problems": bad}


def cli(argv: Iterable[str]) -> int:
    args = list(argv)
    if args and args[0] == "--rewrite":
        res = check_rewrite_file(args[1])
        if "--json" in args:
            print(json.dumps(res, ensure_ascii=False, indent=2))
        else:
            print("改写层校验：%d 张，不合格 %d 张" % (res["checked"], len(res["problems"])))
            for tid, probs in list(res["problems"].items())[:10]:
                print("  - %s: %s" % (tid, "；".join(probs[:3])))
        return 0 if res["ok"] else 1
    if not args:
        print("用法: rul_item_gate.py <note文件|-->  (--json)", file=sys.stderr)
        return 2
    raw = sys.stdin.read() if args[0] == "-" else open(args[0], encoding="utf-8").read()
    res = check_note(raw)
    if "--json" in args:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        print("合格" if res["ok"] else "不合格：" + "；".join(res["problems"]))
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    import _cli
    _cli.parse_args(prog="tools/rul_item_gate.py", allowed=('--json', '--rewrite'),
                    description="裁决项 V2 判据（TSK-GRV-0341 ①｜规范 docs/02-org/总裁裁决项规范_V2.md）")
    sys.exit(cli(sys.argv[1:]))
