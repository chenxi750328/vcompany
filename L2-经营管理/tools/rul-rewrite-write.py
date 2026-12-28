#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""tools/rul-rewrite-write.py —— 改写层（reports/president-rulings-rewrite.json）带 gate 写入工具

TSK-GRV-0383 F7（总裁裁决项规范 V2 §3③「rewrite 写入前调用，不合格拒绝」）。

背景（2026-12-03 巡查实证）：该文件此前**无任何写入工具**——全库 .py 引用只有三个读方：
  reviews-site/serve.py:3969 json.load（8300 渲染，只读）
  tools/rul_item_gate.py   （gate 校验，只读）
  tools/perm-audit.py      （审计清单，只读）
⇒ 实际写入方 = 人工手改，gate 从未被写入动作调用（缺口）。本工具补上这一环。

判据唯一真源 = tools/rul_item_gate.py（与 stage 入口 / task-update / 审计 CLI 同一套函数）：
  - 每个被写入的条目：check(card, require_six=False) —— 与 check_rewrite_file 的逐卡循环
    **同一个 check 调用、同一组字段映射**，不是另写一套（V2 §0）。
  - --strict-file：另要求**整个候选文件**过 check_rewrite_file（docstring 严格读法：
    「items 里每张卡必须过 V2 判据」）。当前文件存量 123/149 不合格 ⇒ 严格模式下
    全文件冻结，必须批量修复后整文件全绿才放行（内容侧责任，本工具如实报两种口径）。

用法：
  python3 tools/rul-rewrite-write.py --target reports/president-rulings-rewrite.json \
      --entries /tmp/entries.json [--dry-run] [--strict-file] [--json]

entries 文件形态：{ "<卡id>": {title, background, impact, recommendation, options:[{label,detail,recommended?}]}, ... }
  语义 = 按卡 id upsert（覆盖同名 id，其余条目不动）；一次写入要么全过判据要么全拒（all-or-nothing）。

退出码：0=写入成功（或 dry-run 全过）｜64=gate 拒绝（未写盘）｜2=用法/IO 错误
"""
import argparse
import importlib.util
import json
import os
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# 判据唯一真源（与 stage 入口同一导入姿势：module_from_spec → exec_module(模块)）
_SPEC = importlib.util.spec_from_file_location(
    "rul_item_gate", os.path.join(ROOT, "tools", "rul_item_gate.py"))
_gate = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(_gate)


def _card_of(entry: dict) -> dict:
    """与 check_rewrite_file 逐卡循环完全相同的字段映射。"""
    return {
        "title": entry.get("title") or entry.get("question") or "",
        "background": entry.get("background") or "",
        "impact": entry.get("impact") or "",
        "recommendation": entry.get("recommendation") or entry.get("recommend") or "",
        "options": entry.get("options") or [],
    }


def _atomic_write(path: str, text: str):
    d = os.path.dirname(os.path.abspath(path))
    fd, tmp = tempfile.mkstemp(prefix=".rrw-", suffix=".json", dir=d)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
            f.write("\n")
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def main() -> int:
    ap = argparse.ArgumentParser(description="改写层带 gate 写入工具（TSK-GRV-0383 F7）")
    ap.add_argument("--target", required=True, help="president-rulings-rewrite.json 路径")
    ap.add_argument("--entries", required=True, help="entries JSON 文件：{卡id: 条目}")
    ap.add_argument("--dry-run", action="store_true", help="只过判据不落盘")
    ap.add_argument("--strict-file", action="store_true",
                    help="严格模式：整个候选文件必须过 check_rewrite_file（含存量条目）")
    ap.add_argument("--json", action="store_true", help="机读输出")
    a = ap.parse_args()

    def out(msg: str, level: str = "info"):
        if a.json:
            print(json.dumps({"level": level, "msg": msg}, ensure_ascii=False))
        else:
            print(f"[rrw] {msg}")

    # ---- 读目标 ----
    try:
        target = json.load(open(a.target, encoding="utf-8"))
        if not isinstance(target, dict):
            raise ValueError("target 不是对象")
    except (OSError, ValueError, json.JSONDecodeError) as e:
        out(f"target 读取失败：{e}", "error")
        return 2
    items = target.get("items")
    if items is None:
        items = {}
    elif not isinstance(items, dict):
        out("target.items 不是对象", "error")
        return 2

    # ---- 读 entries ----
    try:
        entries = json.load(open(a.entries, encoding="utf-8"))
        if not isinstance(entries, dict) or not entries:
            raise ValueError("entries 须为非空 {卡id: 条目} 对象")
        for tid, it in entries.items():
            if not isinstance(it, dict):
                raise ValueError(f"{tid} 条目不是对象")
    except (OSError, ValueError, json.JSONDecodeError) as e:
        out(f"entries 读取失败：{e}", "error")
        return 2

    # ---- ① 逐条 gate（统一判据，同一 check 函数）----
    new_bad = {}
    for tid, it in entries.items():
        res = _gate.check(_card_of(it), require_six=False)
        if not res["ok"]:
            new_bad[tid] = res["problems"]
    if new_bad:
        out("GATE 拒绝（%d/%d 条不合格，未写盘）：" % (len(new_bad), len(entries)), "error")
        for tid, probs in new_bad.items():
            out(f"  {tid}: {'；'.join(probs)}", "error")
        out("判据真源 tools/rul_item_gate.py::check（require_six=False，同 check_rewrite_file 逐卡口径）", "error")
        return 64

    # ---- ② 严格模式：整文件 gate（docstring 读法）----
    if a.strict_file:
        cand = dict(target)
        cand["items"] = {**items, **entries}
        cand["updated_at"] = time.strftime("%Y-%m-%dT%H:%M:%S%z")
        fd, cpath = tempfile.mkstemp(prefix=".rrw-cand-", suffix=".json")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(cand, f, ensure_ascii=False)
                f.write("\n")
            full = _gate.check_rewrite_file(cpath)
        finally:
            try:
                os.unlink(cpath)
            except OSError:
                pass
        if not full["ok"]:
            pre_bad = {k: v for k, v in full["problems"].items() if k not in entries}
            out("STRICT-FILE 拒绝（未写盘）：候选文件共 %d 张、不合格 %d 张（本次写入 %d 张全部合格，"
                "不合格均为**存量** %d 张）" % (full["checked"], len(full["problems"]),
                                              len(entries), len(pre_bad)), "error")
            for tid, probs in list(full["problems"].items())[:5]:
                out(f"  存量 {tid}: {'；'.join(probs[:2])}", "error")
            out("存量修复属内容侧（TSK-GRV-0383 F7 仅上报）；整文件全绿后 --strict-file 才放行", "error")
            return 64

    # ---- ③ 落盘（备份 + 原子替换）----
    if a.dry_run:
        out(f"DRY-RUN 通过：将 upsert {len(entries)} 张（{', '.join(sorted(entries))}）；"
            "判据全过，未写盘", "ok")
        return 0

    ts = time.strftime("%Y%m%d-%H%M%S")
    bak = f"{a.target}.bak-{ts}"
    with open(bak, "w", encoding="utf-8") as f:
        json.dump(target, f, ensure_ascii=False)
        f.write("\n")
    newd = dict(target)
    newd["items"] = {**items, **entries}
    newd["updated_at"] = time.strftime("%Y-%m-%dT%H:%M:%S%z")
    _atomic_write(a.target, json.dumps(newd, ensure_ascii=False))
    out(f"已写盘：upsert {len(entries)} 张；items 现共 {len(newd['items'])} 张；备份 {bak}", "ok")

    # ---- ④ 写后审计（信息性，不拦）----
    post = _gate.check_rewrite_file(a.target)
    out(f"写后审计：{post['checked']} 张，不合格 {len(post['problems'])} 张"
        + ("" if post["ok"] else "（存量问题，内容侧责任；本批写入的条目已全部合格）"),
        "info")
    return 0


if __name__ == "__main__":
    sys.exit(main())
