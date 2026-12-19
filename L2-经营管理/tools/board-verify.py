#!/usr/bin/env python3
"""board-verify.py — 用浏览器看页面，验证裁决卡真的「在总裁台上」。

背景（2026-11-21）：
  两个会话（CTO 与 VP）同一天都拿 `curl /api/president-todo` 当「在不在台面」的判据，
  结果都被骗了：API 数据层有卡，页面渲染层没有（映射层丢 ts ⇒ 排序沉底 ⇒ 被 display_cap 折叠）。
  实证：TSK-DEC-0399/0400/0401 在 API president_items 里，但总裁打开 todo.html 一张也看不到。

判据（硬规定）：
  「在不在台面」= 浏览器渲染出来的页面文本里能找到该 id。
  curl API 只能证明「数据层有这行」，不能证明「总裁看得见」。

用法：
  python3 tools/board-verify.py TSK-DEC-0401 TSK-DEC-0402
  python3 tools/board-verify.py --html todo.html TSK-DEC-0399
  python3 tools/board-verify.py --json            # 只输出 JSON

退出码：0 = 全部可见；1 = 有 id 不可见；2 = 页面取不到
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

CTL = "/home/cx/dptest/tools/browserctl/ctl.mjs"
BASE = os.environ.get("BOARD_BASE", "http://127.0.0.1:8300")


MIN_PAGE_CHARS = 1500   # 低于这个长度就不是"整页"，是残页 —— 不许拿残页判"卡不在页面上"


def page_text(html: str = "todo.html", timeout: int = 90) -> str:
    """取页面文本。**取不全就返回空串，不返回半截。**

    2026-11-21 实证（TSK-DEC-0373）：ctl.mjs 把 JSON 输出 slice(0,4000) 切半 ⇒ 这里
    json.loads 失败 ⇒ 退回原始文本 4001 字符 ⇒ 拿前 4KB 去搜卡 id ⇒ 报「页面=无」。
    卡其实在页面上。**假阴性比假阳性更坏**：它让人去查一个不存在的渲染缺陷。
    """
    url = f"{BASE}/{html.lstrip('/')}"
    out = subprocess.run(
        ["node", CTL, "open", url, "--full"], capture_output=True, text=True, timeout=timeout
    )
    raw = (out.stdout or "") + (out.stderr or "")
    try:
        d = json.loads(raw, strict=False)
    except Exception:
        return ""          # 解析不了就是没拿到，不许降级成残页文本
    if not isinstance(d, dict):
        return ""
    if d.get("truncated") is True:
        return ""          # 明确告知被截断 ⇒ 同样按"没拿到"处理
    text = d.get("text")
    if not isinstance(text, str) or len(text) < MIN_PAGE_CHARS:
        return ""          # 页面本身空/极短 ⇒ 也算没拿到（交由调用方报"页面取不到"）
    return text


def dom_counts(html: str, ids, timeout: int = 120):
    """逐个 id 查 DOM 里有没有那张卡（`#t-<id>`），返回 {id: count 或 None(查不到)}。

    为什么不再用"页面文本里搜 id"当判据（2026-11-21 实证 TSK-DEC-0373）：
      daemon 的 innerText 有 MAX_TEXT 上限（默认 6000 字），ctl 输出还有 4000 字符截断。
      48 张卡的页面正文远超上限 ⇒ **深处卡片的 id 根本进不了 text** ⇒ 判「页面=无」是假阴性。
      实测同一页：DOM `#t-TSK-DEC-0373` count=1（真的渲染了），text 里搜不到。
    判据原则：**能直接问 DOM 的，不要从被截断的文本里猜。**
    """
    url = f"{BASE}/{html.lstrip('/')}"
    try:
        out = subprocess.run(["node", CTL, "open", url, "--full"], capture_output=True, text=True, timeout=timeout)
        sid = json.loads((out.stdout or "") + (out.stderr or ""), strict=False).get("session")
    except Exception:
        return {i: None for i in ids}, None
    if not sid:
        return {i: None for i in ids}, None
    res = {}
    for i in ids:
        try:
            r = subprocess.run(["node", CTL, "count", "--session", sid, "--selector", f"#t-{i}"],
                               capture_output=True, text=True, timeout=60)
            res[i] = int(json.loads((r.stdout or "") + (r.stderr or ""), strict=False).get("count"))
        except Exception:
            res[i] = None
    return res, sid


def main() -> int:
    ap = _UP()
    ap.add_argument("ids", nargs="*", help="要验证的卡 id（一个或多个）")
    ap.add_argument("--html", default="todo.html", help="页面（默认 todo.html）")
    ap.add_argument("--json", action="store_true", help="只输出 JSON")
    ap.add_argument("--expect", choices=["auto", "pending", "ruled", "any"], default="auto",
                    help="期望态。默认 auto：从台账读该单状态自行判定（pending 该在台上，ruled/closed/blocked 不该在）；"
                         "显式指定 pending/ruled 仅用于台账状态本身可疑的排查场景，会被标注 override")
    a = ap.parse_args()

    if not a.ids:
        ap.print_help()
        return 2

    # 默认 auto：期望态由台账决定，人不指定 —— 否则「指定错就过」成了后门（VP 2026-11-21 提出）
    reg_state = {}
    try:
        _latest = {}
        with open("/home/cx/dptest/data/task-registry.jsonl", encoding="utf-8") as _f:
            for _line in _f:
                _line = _line.strip()
                if not _line:
                    continue
                try:
                    _r = json.loads(_line)
                except Exception:
                    continue
                if _r.get("id"):
                    _latest[_r["id"]] = _r
        reg_state = {i: str((_latest.get(i) or {}).get("status") or "") for i in a.ids}
    except Exception:
        reg_state = {}

    # 作废名单（reports/board-void.jsonl）：名单里的卡**按设计就不该在台上**，
    # 判据反着来 —— 找不到=ok，找到了才是问题（否则每次验证都会报一个假警）
    _void = set()
    try:
        for _ln in open("/home/cx/dptest/reports/board-void.jsonl", encoding="utf-8", errors="replace"):
            _ln = _ln.strip()
            if _ln:
                try:
                    _void.add(str(json.loads(_ln).get("id") or ""))
                except Exception:
                    continue
    except Exception:
        pass

    def _expect_for(tid: str) -> str:
        if a.expect != "auto":
            return a.expect
        if tid in _void:
            return "voided"
        st = reg_state.get(tid, "")
        if st in ("pending", "pending_clarification", "pending_dispatch", "open", "in_progress", "proposed", ""):
            return "pending"
        return "ruled"

    text = page_text(a.html)
    counts, _sid = dom_counts(a.html, a.ids)
    if not text and all(v is None for v in counts.values()):
        print(json.dumps({"ok": False, "error": "页面取不到（DOM 与文本都拿不到）", "page": a.html},
                         ensure_ascii=False), file=sys.stderr)
        return 2

    res = {"page": a.html, "chars": len(text), "expect": a.expect,
           "judge": "dom(#t-<id>) 优先，文本兜底", "checked": {}}
    missing = []
    # 只认「卡头」形态（"待你拍板 · TSK-xxx [高]"），避免把别的卡正文里的引用当成自家卡
    # 反例：TSK-DEC-0399 已裁下台，但 TSK-DEC-0401 的【背景】里提到它 ⇒ 裸子串匹配会误判「还在台上」
    def _card_shown(tid: str, body: str) -> bool:
        return re.search(r"(?:待你拍板|待签裁决|待裁决[^\n]{0,4}?)\s*·\s*" + re.escape(tid) + r"(?![0-9A-Za-z-])",
                         body) is not None
    via = {}
    for i in a.ids:
        c = counts.get(i)
        if c is not None and c >= 0:
            seen = c >= 1          # DOM 里有 #t-<id> ⇒ 真的渲染了（唯一可信判据）
            via[i] = "dom"
        else:
            seen = _card_shown(i, text) if text else False   # DOM 查不到才退回文本（弱证据）
            via[i] = "text" if text else "none"
        res["checked"][i] = seen
    # 语义：找不到卡不等于 bug —— 要看这条单"该不该在台上"
    #   expect=pending ⇒ 找不到才算失败（该在却没在）
    #   expect=ruled   ⇒ 找到才失败（已裁还在台上）
    # 逐卡按「台账期望态 vs 页面实际」判
    det = {}
    ok_all = True
    for tid, seen in res["checked"].items():
        exp = _expect_for(tid)
        if exp == "pending":
            good = seen
            why = "应在台上却在页面上找不到" if not seen else "ok"
        elif exp in ("ruled", "voided"):
            good = not seen
            why = ("台账已终态却仍留在台上" if exp == "ruled" else "作废卡不应在台上却出现了") if seen else "ok"
        else:
            good, why = True, "informational"
        if not good:
            missing.append(tid)
        det[tid] = {"registry_status": reg_state.get(tid, ""), "expect": exp,
                    "on_page": seen, "ok": good, "why": why, "via": via.get(tid)}
        ok_all = ok_all and good
    res["detail"] = det
    res["ok"] = ok_all
    res["verdict"] = "ok" if ok_all else "mismatch"
    res["mode"] = "auto" if a.expect == "auto" else f"override:{a.expect}"
    res["missing"] = missing

    if a.json:
        print(json.dumps(res, ensure_ascii=False, indent=1))
    else:
        if a.expect != "auto":
            print(f"⚠ 使用 override:{a.expect} 判据（非按台账自动判定），结果不具验收效力")
        for i in a.ids:
            d = res["detail"][i]
            mark = "✅" if d["ok"] else "❌"
            print(f"{mark} {i}  台账={d['registry_status'] or '?'} 期望={d['expect']} "
                  f"页面={'有' if d['on_page'] else '无'}  {'' if d['ok'] else '← ' + d['why']}")
        bad = [i for i in a.ids if not res["detail"][i]["ok"]]
        if bad:
            print(f"\n❌ {len(bad)}/{len(a.ids)} 张卡「台账期望态」与「页面实际」不符：{bad}")
        else:
            print(f"\n✅ {len(a.ids)} 张卡全部与台账期望态一致（mode={res['mode']}）")
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
