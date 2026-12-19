#!/usr/bin/env python3
"""stage_client.py — 统一的 stage-president-item.py 调用封装（§10.4 契约）。

三个调用方（review-flow / mem-llm-merge / governance-enforce）共用本模块，
避免各自重写 4 态退出码处理逻辑而漂移。契约真源：
  docs/02-org/事务裁决字段规范_V1.md §10（10.3 退出码 / 10.4 调用方义务）

§10.3 退出码（唯一契约，调用方必须判）：
  0   = queued    已写队列（成功上台）
  10  = duplicate 同键已存在（幂等成功，不重试）
  20  = rejected  格式/字段不合规（记 stage-failures + 重试 1 次，退避 3s）
  2   = invalid   参数错误（同上）

§10.4 调用方义务：
  1. 必须判 r.returncode；0 才算成功上台。
  2. 10 视为幂等成功，不重试。
  3. 20/2 写 reports/stage-failures.jsonl（ts/调用方/入参/返回）+ 重试 1 次（退避 3s）；
     仍失败 → 通知提交人（只通知，不重复落行 —— §6.1 测试期望「新增 1 行」）。
  4. 禁止裸 except:pass；异常也必须落 failures。

测试可注入（P0-c 用桩 stage 验证 §10.4）：
  STAGE_TOOL  覆盖 stage 脚本路径（指向固定返回 20/2 的桩）
  STAGE_FAIL  覆盖失败记录文件
  STAGE_RETRY_BACKOFF_S 覆盖退避秒数（测试可设 0 加速）
"""
from __future__ import annotations
import json
import os
import subprocess
import sys
import time
from datetime import datetime

_ROOT = os.environ.get("STAGE_CLIENT_ROOT", "/home/cx/dptest")
STAGE_TOOL = os.environ.get("STAGE_TOOL", os.path.join(_ROOT, "tools", "stage-president-item.py"))
STAGE_FAIL = os.environ.get("STAGE_FAIL", os.path.join(_ROOT, "reports", "stage-failures.jsonl"))
try:
    _RETRY_BACKOFF_S = max(0, int(os.environ.get("STAGE_RETRY_BACKOFF_S", "3")))
except ValueError:
    _RETRY_BACKOFF_S = 3

_SUCCESS_RC = (0, 10)  # 0=新上台 / 10=已存在（幂等成功）


def _now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _record_failure(caller, args, rc, stdout="", stderr="", exc=None) -> bool:
    """写 1 行到 stage-failures.jsonl（§10.4 点3/点4）。字段：ts/调用方/入参/返回码/返回。"""
    rec = {
        "ts": _now_iso(),
        "caller": caller,
        "args": list(args),
        "args_summary": " ".join(str(a) for a in args)[:500],
        "returncode": rc,
        "stdout": (stdout or "").strip()[:800],
        "stderr": (stderr or "").strip()[:800],
    }
    if exc is not None:
        rec["exception"] = f"{type(exc).__name__}: {exc}"
    try:
        os.makedirs(os.path.dirname(STAGE_FAIL), exist_ok=True)
        with open(STAGE_FAIL, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        return True
    except Exception as e:  # 写失败记录本身失败 → stderr，不裸吞
        print(f"[stage_client] 写 {STAGE_FAIL} 异常: {e}", file=sys.stderr)
        return False


def call_stage(args, caller, timeout=15):
    """调 stage-president-item.py，按 §10.4 判 4 态退出码。

    参数:
      args     : 传给 stage 的 CLI 参数列表（不含解释器/脚本路径），如
                 ["--category","CCB_UNRULED","--doc","...","--note","...","--by","..."]
      caller   : 调用方标识（写进 stage-failures.jsonl 的「调用方」字段）
      timeout  : 单次调用超时（秒）
    返回 (ok: bool, rc: int, out: str):
      ok=True   当最终 rc in (0,10)（0=新上台 / 10=已存在幂等）
      ok=False  当重试 1 次后仍 rc in (2,20)，或发生异常
      out       stage 的 stdout+stderr 文本（人话模式，含「[stage] queued id=...」）

    失败落行规则（匹配 §6.1「新增 1 行」）：
      首次 rc in (2,20) → 落 1 行 + 退避重试 1 次
      重试仍 rc in (2,20) → 只通知提交人（stderr），不再重复落行
      任何异常 → 落 1 行（含 exception 字段）
    """
    cmd = [sys.executable, STAGE_TOOL] + [str(a) for a in args]

    def _once():
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)

    # 第 1 次
    try:
        cp = _once()
    except Exception as e:  # §10.4 点4：异常也必须落 failures
        _record_failure(caller, args, None, exc=e)
        print(f"[stage_client] {caller}: stage 调用异常 {e}（已落 stage-failures.jsonl）", file=sys.stderr)
        return (False, -1, str(e))

    if cp.returncode in _SUCCESS_RC:
        return (True, cp.returncode, (cp.stdout or "") + (cp.stderr or ""))

    # rc in (2,20)：落 1 行 + 退避重试 1 次
    _record_failure(caller, args, cp.returncode, cp.stdout, cp.stderr)
    print(f"[stage_client] {caller}: rc={cp.returncode}（20=rejected 或 2=invalid），"
          f"退避 {_RETRY_BACKOFF_S}s 重试 1 次", file=sys.stderr)
    if _RETRY_BACKOFF_S:
        time.sleep(_RETRY_BACKOFF_S)

    # 第 2 次（唯一一次重试）
    try:
        cp2 = _once()
    except Exception as e:
        print(f"[stage_client] {caller}: 重试异常 {e}；首次失败已落 stage-failures.jsonl，请提交人处理",
              file=sys.stderr)
        return (False, -1, str(e))

    if cp2.returncode in _SUCCESS_RC:
        return (True, cp2.returncode, (cp2.stdout or "") + (cp2.stderr or ""))

    # 重试仍失败：只通知提交人（不再重复落行，匹配 §6.1「新增 1 行」）
    print(f"[stage_client] {caller}: 重试后仍 rc={cp2.returncode}；失败已落 stage-failures.jsonl，"
          f"请提交人处理", file=sys.stderr)
    return (False, cp2.returncode, (cp2.stdout or "") + (cp2.stderr or ""))
