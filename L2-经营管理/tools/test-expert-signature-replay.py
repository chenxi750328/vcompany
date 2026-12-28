#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""expert-signature-replay.py 回归用例（陈克劳 2026-11-20）

钉住两处真实缺陷，防止回退：
  T1 取"最新"必须是 max(timestamp)，不是文件序末行（台账回填/乱序会现形）
  T2 同 ts 取文件序后者（稳定）
  T3 superseded 计数
  T4 源码守卫：--seat/--session 过滤必须发生在 latest_per_artifact 之后
     （否则本席自回放会拿自己旧行比已被他席更新的文件 ⇒ 假 FAIL，2026-11-20 实发）

跑法：python3 tools/test-expert-signature-replay.py   # 0=PASS
"""
import importlib.util
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
TARGET = os.path.join(HERE, "expert-signature-replay.py")


def load():
    spec = importlib.util.spec_from_file_location("sigreplay", TARGET)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def main():
    m = load()
    fails = []

    # T1 乱序台账：max(timestamp) 胜
    rows = [
        {"artifact": "a.md", "timestamp": "2026-10-24T10:41:47+08:00", "file_sha256_prefix": "NEW"},
        {"artifact": "a.md", "timestamp": "2026-10-21T22:35:00+08:00", "file_sha256_prefix": "OLD"},
    ]
    cur, sup = m.latest_per_artifact(rows)
    got = {r["artifact"]: r["file_sha256_prefix"] for r in cur}
    if got.get("a.md") != "NEW":
        fails.append("T1 乱序取最新失败：got=%s（期望 NEW）" % got.get("a.md"))

    # T2 同 ts：文件序后者胜
    rows = [
        {"artifact": "b.md", "timestamp": "2026-11-01T00:00:00+08:00", "file_sha256_prefix": "FIRST"},
        {"artifact": "b.md", "timestamp": "2026-11-01T00:00:00+08:00", "file_sha256_prefix": "SECOND"},
    ]
    cur, _ = m.latest_per_artifact(rows)
    got = {r["artifact"]: r["file_sha256_prefix"] for r in cur}
    if got.get("b.md") != "SECOND":
        fails.append("T2 同 ts tie-break 失败：got=%s（期望 SECOND）" % got.get("b.md"))

    # T3 superseded 计数 = 被取代的行数
    rows = [
        {"artifact": "c.md", "timestamp": "2026-11-01T00:00:00+08:00", "file_sha256_prefix": "1"},
        {"artifact": "c.md", "timestamp": "2026-11-02T00:00:00+08:00", "file_sha256_prefix": "2"},
        {"artifact": "c.md", "timestamp": "2026-11-03T00:00:00+08:00", "file_sha256_prefix": "3"},
        {"artifact": "d.md", "timestamp": "2026-11-01T00:00:00+08:00", "file_sha256_prefix": "X"},
    ]
    cur, sup = m.latest_per_artifact(rows)
    got = {r["artifact"]: r["file_sha256_prefix"] for r in cur}
    if got.get("c.md") != "3" or got.get("d.md") != "X":
        fails.append("T3 取最新错误：%s" % got)
    if sup != 2:
        fails.append("T3 superseded 期望 2，got=%s" % sup)

    # T4 源码守卫：过滤必须晚于取最新（防 2026-11-20 假 FAIL 回退）
    src = open(TARGET, encoding="utf-8").read()
    body = src[src.index("def main("):]
    i_latest = body.find("latest_per_artifact(arts)")
    i_seat = body.find("if a.seat:")
    i_sess = body.find("if a.session:")
    if i_latest < 0:
        fails.append("T4 未找到 latest_per_artifact(arts) 调用")
    else:
        if 0 <= i_seat < i_latest:
            fails.append("T4 --seat 过滤早于取最新（会导致假 FAIL）")
        if 0 <= i_sess < i_latest:
            fails.append("T4 --session 过滤早于取最新（会导致假 FAIL）")

    for f in fails:
        print("FAIL", f)
    print("checks=4 fail=%d %s" % (len(fails), "PASS" if not fails else "FAIL"))
    return 0 if not fails else 1


if __name__ == "__main__":
    sys.exit(main())
