#!/usr/bin/env python3
"""实测 Cursor SDK 网关（45202）每个模型的真实可用性，产出"准"的模型名单。

背景（2026-10-14 总裁指出）：
  DSH 界面里 cursor-sdk 通道的模型列表是**手写死在 profile 配置**里的 21 项
  （`/home/cx/.dsh-02/profiles/web/cordis.patch.yml` → plugins.llm-pi-ai.providers.cursor-sdk.models），
  而网关实际能服务 236 个 id。手写列表既**收了用不了的**（实测 claude-opus-5-5 / gpt-5.6-sol 均 500），
  又**漏了能用的**（kimi-k3 / glm-5.2 实测 200）⇒ 列表不准。

本脚本用真实请求逐个探活（max_tokens=4，超时 45s，并发 6），把 200 的挑出来。
用法：probe-cursor-models.py [--all] [--out PATH]
      默认只探【现有 21 项 + 套餐池候选（kimi/glm/composer/grok/gemini-3.7/gpt-5.6/claude-* 等）】；
      --all 则探网关 /v1/models 返回的全部 id。
"""
from __future__ import annotations
import concurrent.futures as cf
import json
import pathlib
import time
import urllib.request
import urllib.error

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

GW = "http://127.0.0.1:45202/v1"
KEY = "cursor-sdk-local"
CURRENT = [  # 手写列表现有 21 项（从 cordis.patch.yml 抄出，用来算"哪些是死的"）
    "auto", "grok-4.7", "grok-4.6", "grok-4.6-xhigh", "composer-2.5", "composer-latest",
    "claude-opus-5", "claude-sonnet-5", "claude-fable-5", "gpt-5.6", "gpt-5.6-sol",
    "gemini-3.7-flash", "grok-4.6-medium", "grok-4.6-low", "grok-4.5", "grok-4.5-medium",
    "claude-opus-5-max", "claude-sonnet-5-max", "gpt-5.6-sol-max", "gpt-5.6-luna",
    "gemini-3.7-flash-medium",
]
FAMILIES = ("kimi", "glm", "composer", "grok", "gemini-3.7", "gpt-5.6", "claude-opus-5",
            "claude-sonnet-5", "claude-fable-5", "muse")


def list_ids() -> list[str]:
    req = urllib.request.Request(f"{GW}/models", headers={"Authorization": f"Bearer {KEY}"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return [m["id"] for m in json.load(r).get("data", [])]


def probe(mid: str, timeout: int = 60, retries: int = 2) -> dict:
    """单模型探活（带重试）。

    ⚠️ 方法论告诫（2026-10-14 实测）：并发 6 探 236 个会压垮网关 ⇒ 大批假阴性
    （连 grok-4.7 都判不可用，但减速探它是 200）。**必须低并发（≤2）+ 重试**，
    否则结论会把"限流"误读成"模型不可用"。"""
    last = None
    for attempt in range(retries + 1):
        r = _probe_once(mid, timeout)
        if r["ok"]:
            r["attempts"] = attempt + 1
            return r
        last = r
        time.sleep(3 + attempt * 5)
    last["attempts"] = retries + 1
    return last


def _probe_once(mid: str, timeout: int) -> dict:
    body = json.dumps({"model": mid, "messages": [{"role": "user", "content": "hi"}],
                       "max_tokens": 4}).encode()
    req = urllib.request.Request(f"{GW}/chat/completions", data=body, headers={
        "Authorization": f"Bearer {KEY}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            d = json.load(r)
            txt = ""
            try:
                txt = (d["choices"][0]["message"].get("content") or "")[:24]
            except Exception:
                pass
            return {"id": mid, "ok": True, "code": r.status, "sample": txt}
    except urllib.error.HTTPError as e:
        try:
            emsg = json.loads(e.read().decode() or "{}")
            msg = str(emsg.get("error") or emsg)[:90]
        except Exception:
            msg = "HTTPError"
        return {"id": mid, "ok": False, "code": e.code, "error": msg}
    except Exception as e:
        return {"id": mid, "ok": False, "code": 0, "error": f"{type(e).__name__}: {str(e)[:70]}"}


def main() -> int:
    ap = _UP()
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--out", default="/home/cx/dptest/reports/cursor-model-probe.json")
    ap.add_argument("--workers", type=int, default=2)   # 低并发：并发 6 会压垮网关产生假阴性（2026-10-14 实测）
    a = ap.parse_args()
    ids = list_ids()
    if a.all:
        targets = ids
    else:
        targets = list(dict.fromkeys(CURRENT + [i for i in ids if any(f in i.lower() for f in FAMILIES)]))
    print(f"  网关共 {len(ids)} 个 id；本轮探活 {len(targets)} 个（并发 {a.workers}）")
    rows = []
    with cf.ThreadPoolExecutor(max_workers=a.workers) as ex:
        for r in ex.map(probe, targets):
            rows.append(r)
            mark = "✅" if r["ok"] else "✗ "
            print(f"  {mark} {r['id']:28} {r['code']:>4}  {(r.get('sample') or r.get('error') or '')[:52]}")
    ok = [r["id"] for r in rows if r["ok"]]
    dead_current = [i for i in CURRENT if any(r["id"] == i and not r["ok"] for r in rows)]
    missing_ok = [i for i in ok if i not in CURRENT]
    print(f"\n  可用 {len(ok)}/{len(rows)}")
    print(f"  ❌ 现有列表里用不了的（{len(dead_current)}）：{ ', '.join(dead_current) or '无' }")
    print(f"  ➕ 能用但列表里没有的（{len(missing_ok)}）：{ ', '.join(missing_ok[:20]) }{' …' if len(missing_ok) > 20 else '' }")
    pathlib.Path(a.out).write_text(json.dumps(
        {"probed": rows, "ok": ok, "dead_in_current_list": dead_current, "working_but_missing": missing_ok},
        ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"  明细 → {a.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
