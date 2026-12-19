#!/usr/bin/env python3
"""strata-mutex-gate —— 互斥守卫（判据必须可执行、可复算，不能只写在文档里）

背景：Strata(8080) 与 Ollama 27B 共用 24GB 卡，只能二选一。
      「互斥」是运行时安全约束，任何"起 Strata"的路径都必须先过这道门。

失败分类（歧义一律拒绝，fail-closed）：
  HTTP 200 + 有 models 列表 + 空        → ALLOW  (0)   无冲突
  HTTP 200 + models 里有模型            → REFUSE (7)   冲突：27B 常驻
  不可达（连接失败/超时）                → ALLOW  (0)   ollama 未运行 ⇒ 不可能有常驻
  可达但 4xx/5xx                        → REFUSE (7)   无法确认安全性
  可达但非 JSON / 缺 models 键          → REFUSE (7)   无法确认安全性
  守卫自身出错（无法判定）               → ERROR  (3)   未知状态绝不放行

用法:
  strata-mutex-gate.py [--url URL] [--quiet]
  rc: 0=ALLOW 7=REFUSE 3=ERROR
"""
from __future__ import annotations

import argparse
import json
import urllib.error
import urllib.request


def evaluate(url: str) -> tuple[int, str]:
    try:
        with urllib.request.urlopen(url, timeout=5) as r:
            code = r.status
            body = r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return 7, f"REFUSE|http_status={e.code}（可达但异常状态，无法确认安全性）"
    except Exception as e:  # URLError/timeout/connection refused
        return 0, f"ALLOW|unreachable={type(e).__name__}（ollama 未运行 ⇒ 无常驻，无冲突）"

    if code != 200:
        return 7, f"REFUSE|http_status={code}（可达但非 200）"
    try:
        d = json.loads(body)
    except Exception:
        return 7, "REFUSE|not_json（可达但非 JSON，无法确认安全性）"
    if not isinstance(d, dict) or not isinstance(d.get("models"), list):
        keys = list(d)[:5] if isinstance(d, dict) else type(d).__name__
        return 7, f"REFUSE|no_models_key（keys={keys}，无法确认安全性）"
    ms = [m for m in d["models"] if isinstance(m, dict) and m.get("name")]
    if ms:
        det = ", ".join(f"{m.get('name')}(expires={str(m.get('expires_at'))[:19]})" for m in ms)
        return 7, f"REFUSE|resident={det}（27B 常驻，与 Strata 争卡）"
    return 0, "ALLOW|empty（ollama 在跑但无模型常驻）"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://127.0.0.1:11434/api/ps")
    ap.add_argument("--quiet", action="store_true")
    args = ap.parse_args()
    try:
        rc, msg = evaluate(args.url)
    except Exception as e:  # 守卫自身出错：未知状态，绝不放行
        print(f"ERROR|gate_failure={type(e).__name__}: {e}")
        # ★ TSK-DEL-0680（陈方弦 §9.67）：本行原为 `return 3`，与声明 `tool=[0,1,7]` 不一致 ——
        #   声明领先于实现时，聚合层无法区分「违规的件」与「还没改的件」。
        #   语义：tool.3（守卫自身出错）与 judge.3（东西坏了/有发现）方向相反，
        #   而它恰恰出现在「守卫自己坏了」这个最需要读者信任的场景 ⇒ 改为 1（不放行、但不是"有发现"）。
        return 1
    if not args.quiet:
        print(msg)
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
