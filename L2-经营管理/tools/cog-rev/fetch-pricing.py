#!/usr/bin/env python3
"""
fetch-pricing.py — 远程单价探测草案（WO-REV #16）

纪律：
- 只读探测 +  stdout 报告；默认不写 pricing.json（--write 仍须总裁确认后才落盘）。
- 任何无法从真源解析到的单价保持 null；UI/usage 显示 —，禁止编造。
- 真源：平台公示页 / 账单 API usage；Cursor 无稳定 unit-price API → 仅输出缺口说明。

用法：
  export NO_PROXY=127.0.0.1,localhost
  python3 tools/cog-rev/fetch-pricing.py
  python3 tools/cog-rev/fetch-pricing.py --providers deepseek-official
  python3 tools/cog-rev/fetch-pricing.py --write   # 仅当探测到且 DEEPSEEK_PRICING_AUTO=1 时合并（默认关闭）
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.request
from datetime import date
from typing import Any

PRICING_PATH = os.environ.get(
    "REVIEWS_PRICING_JSON",
    "/home/cx/dptest/reviews-site/data/pricing.json",
)
USAGE_PATH = os.environ.get("REVIEWS_USAGE_URL", "http://127.0.0.1:8300/api/usage")

DEEPSEEK_PRICING_URL = os.environ.get(
    "DEEPSEEK_PRICING_URL",
    "https://api-docs.deepseek.com/quick_start/pricing",
)


def _fetch(url: str, timeout: float = 15.0) -> tuple[int | None, str]:
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "dptest-cog-rev-fetch-pricing/0.1"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", errors="replace")
    except Exception as e:
        return None, str(e)


def probe_deepseek_official() -> dict[str, Any]:
    """公示页/HTML 解析（ brittle；失败则 null + sources 留 URL）。"""
    out: dict[str, Any] = {
        "provider": "deepseek-official",
        "input_per_m": None,
        "output_per_m": None,
        "currency": "CNY",
        "source": DEEPSEEK_PRICING_URL,
        "method": "scrape_public_docs",
        "errors": [],
    }
    status, body = _fetch(DEEPSEEK_PRICING_URL)
    if status != 200:
        out["errors"].append(f"HTTP {status} fetching pricing docs")
        return out

    # 示例：匹配 "0.XX 元 / 百万 tokens" 或 "¥X / 1M"（仅作草案；总裁落格前须人工核对）
    patterns = [
        r"输入[^\d]{0,20}([\d.]+)\s*元[^\d]{0,30}百万",
        r"输出[^\d]{0,20}([\d.]+)\s*元[^\d]{0,30}百万",
        r"input[^\d]{0,20}([\d.]+)\s*(?:CNY|元)[^\d]{0,30}million",
        r"output[^\d]{0,20}([\d.]+)\s*(?:CNY|元)[^\d]{0,30}million",
    ]
    nums: list[float] = []
    for pat in patterns:
        for m in re.finditer(pat, body, re.I):
            try:
                nums.append(float(m.group(1)))
            except ValueError:
                pass
    if len(nums) >= 2:
        out["input_per_m"] = nums[0]
        out["output_per_m"] = nums[1]
        out["note"] = "自动解析，须与官网人工核对后由总裁落格"
    else:
        out["errors"].append("未能从公示页解析 input/output 单价（需人工或 API 账单）")
    return out


def probe_deepseek_usage_api() -> dict[str, Any]:
    """若配置 DEEPSEEK_API_KEY，可调 balance/usage 类端点做累计校验（非单价）。"""
    key = os.environ.get("DEEPSEEK_API_KEY") or os.environ.get("DEEPSEEK_OFFICIAL_API_KEY")
    out: dict[str, Any] = {
        "provider": "deepseek-official",
        "usage_check": None,
        "errors": [],
    }
    if not key:
        out["errors"].append("无 DEEPSEEK_API_KEY，跳过 usage 校验")
        return out
    url = "https://api.deepseek.com/user/balance"
    req = urllib.request.Request(
        url,
        headers={"Authorization": f"Bearer {key}", "Accept": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            out["usage_check"] = json.loads(resp.read().decode())
    except Exception as e:
        out["errors"].append(f"balance API: {e}")
    return out


def probe_cursor() -> dict[str, Any]:
    return {
        "provider": "cursor",
        "input_per_m": None,
        "output_per_m": None,
        "method": "none",
        "errors": [
            "无稳定公开 unit-price API；真源=Cursor Usage/账单导出 + subagent-routes.json token 计数"
        ],
    }


def load_pricing() -> dict[str, Any]:
    with open(PRICING_PATH, encoding="utf-8") as f:
        return json.load(f)


def merge_report(current: dict[str, Any], probes: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "pricing_path": PRICING_PATH,
        "current": current,
        "probes": probes,
        "suggested_remote": {
            "input_per_m": next(
                (p.get("input_per_m") for p in probes if p.get("provider") == "deepseek-official"),
                None,
            ),
            "output_per_m": next(
                (p.get("output_per_m") for p in probes if p.get("provider") == "deepseek-official"),
                None,
            ),
            "note": "suggested_* 非落盘值；null 时 reviews-site 显示 —",
        },
        "usage_snapshot": _fetch_usage(),
    }


def _fetch_usage() -> dict[str, Any] | None:
    status, body = _fetch(USAGE_PATH, timeout=8.0)
    if status != 200:
        return {"error": f"HTTP {status}", "url": USAGE_PATH}
    try:
        return json.loads(body)
    except json.JSONDecodeError:
        return {"error": "invalid json", "url": USAGE_PATH}


def maybe_write(current: dict[str, Any], suggested_in: Any, suggested_out: Any) -> None:
    if os.environ.get("DEEPSEEK_PRICING_AUTO") != "1":
        print("skip write: set DEEPSEEK_PRICING_AUTO=1 and --write after 总裁确认", file=sys.stderr)
        return
    if suggested_in is None or suggested_out is None:
        print("skip write: suggested prices still null", file=sys.stderr)
        return
    current.setdefault("models", {}).setdefault("remote", {})
    r = current["models"]["remote"]
    r["input_per_m"] = suggested_in
    r["output_per_m"] = suggested_out
    r["note"] = f"自动探测 {date.today().isoformat()}；总裁确认后生效"
    current["updated"] = date.today().isoformat()
    with open(PRICING_PATH, "w", encoding="utf-8") as f:
        json.dump(current, f, ensure_ascii=False, indent=2)
        f.write("\n")
    print(f"wrote {PRICING_PATH}", file=sys.stderr)


def main() -> int:
    parser = argparse.ArgumentParser(description="Probe remote unit prices for reviews-site pricing.json")
    parser.add_argument(
        "--providers",
        nargs="*",
        default=["deepseek-official", "cursor"],
        help="providers to probe",
    )
    parser.add_argument("--write", action="store_true", help="merge into pricing.json if allowed")
    args = parser.parse_args()

    current = load_pricing()
    probes: list[dict[str, Any]] = []
    if "deepseek-official" in args.providers:
        probes.append(probe_deepseek_official())
        probes.append(probe_deepseek_usage_api())
    if "cursor" in args.providers:
        probes.append(probe_cursor())

    report = merge_report(current, probes)
    print(json.dumps(report, ensure_ascii=False, indent=2))

    if args.write:
        s = report["suggested_remote"]
        maybe_write(current, s.get("input_per_m"), s.get("output_per_m"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
