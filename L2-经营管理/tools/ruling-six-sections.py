#!/usr/bin/env python3
"""裁决卡六段判据（单一实现，供 stage-president-item.py / task-update.py 共用）

TSK-GRV-0345（QWFN2 2026-11-18）：入口门没拦住六段，导致只有【背景】1 段、
或问题/背景/措施 3 段的卡上了总裁台面。本模块是唯一判据实现，两个入口都调它，
禁止各自实现（口径漂移 = 又一次漏卡）。

六段定义（与 tools/check-six-elements.py、reviews-site/shared/ruling-card.js V2 对齐）：
  【问题】【背景】【描述】【根因】【措施】【决策建议】

用法：
  import importlib.util, pathlib
  spec = importlib.util.spec_from_file_location("ruling_six", pathlib.Path(__file__).with_name("ruling-six-sections.py"))
  mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
  r = mod.check(note)      # -> {"ok": bool, "missing": [...], "found": [...], "sections": {段: 正文}}
"""
from __future__ import annotations

import re

SECTIONS = ("【问题】", "【背景】", "【描述】", "【根因】", "【措施】", "【决策建议】")

# 错误码（调用方直接用它作为机读 code / problems 前缀）
ERR_CODE = "E_RULING_SIX_SECTIONS_MISSING"

# 段标签正则：允许【xx】后面直接跟正文
_RE_SECTION = re.compile(r"^【([^】]{1,20})】(.*)$")


def parse_sections(text) -> dict:
    """把文本切成 {段名: 正文}（同名段后者覆盖前者，取最后一次）。"""
    parts: dict[str, str] = {}
    cur = None
    buf: list[str] = []
    for line in str(text or "").splitlines():
        t = line.strip()
        m = _RE_SECTION.match(t)
        if m:
            if cur is not None:
                parts[cur] = "\n".join(buf).strip()
            cur, buf = m.group(1), ([m.group(2).strip()] if m.group(2).strip() else [])
        elif cur is not None:
            buf.append(t)
    if cur is not None:
        parts[cur] = "\n".join(buf).strip()
    return parts


def check(text) -> dict:
    """六段判据。返回 {ok, missing, found, empty, sections}。
    - missing：完全没出现的段
    - empty：出现了但正文为空（等同没写）
    ok = 无 missing 且无 empty
    """
    body = str(text or "")
    secs = parse_sections(body)
    found = [s for s in SECTIONS if s in body]
    missing = [s for s in SECTIONS if s not in body]
    empty = [s for s in SECTIONS if s in body and not secs.get(s.strip("【】"), "").strip()]
    return {
        "ok": not missing and not empty,
        "missing": missing,
        "empty": empty,
        "found": found,
        "sections": secs,
    }


def describe(result) -> str:
    """人话描述缺哪几段（回退提交人时直接用这句）。"""
    missing = result.get("missing") or []
    empty = result.get("empty") or []
    bits = []
    if missing:
        bits.append("缺 " + "、".join(missing))
    if empty:
        bits.append("有段但正文为空 " + "、".join(empty))
    return "；".join(bits) if bits else "六段齐全"


def problems(text, *, id_hint="") -> list:
    """返回不合格问题列表（空列表=通过）。带错误码前缀，便于调用方判定。"""
    r = check(text)
    if r["ok"]:
        return []
    out = [f"{ERR_CODE}: {describe(r)}"]
    if id_hint:
        out.append(f"回退提交人：{id_hint} 六段不全（{len(r['found'])}/6），补齐后重提")
    return out


if __name__ == "__main__":
    import argparse
    import json as _json

    ap = argparse.ArgumentParser(description="裁决卡六段判据自检（读 stdin 或 --text）")
    ap.add_argument("--text", default=None)
    ap.add_argument("--json", action="store_true")
    ns = ap.parse_args()
    raw = ns.text if ns.text is not None else __import__("sys").stdin.read()
    res = check(raw)
    if ns.json:
        print(_json.dumps({"ok": res["ok"], "missing": res["missing"], "empty": res["empty"],
                           "found": res["found"]}, ensure_ascii=False))
    else:
        print(("PASS " if res["ok"] else "FAIL ") + describe(res))
    raise SystemExit(0 if res["ok"] else 20)
