#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判据：派单方字段必须报**种类**（ag_id / free_text / none），自由文本不得当 ag id 用。

陈方弦 2026-11-29T04:39 §二 的现场：`dispatcher_ag=None` ⇒ 旧代码 `or "chenxiaojiu"`（默认常量）
⇒ 报错说"你不是派单方 chenxiaojiu 的会话"，而台账那一行写着 `dispatcher="chenfangxian"`：
**默认值不会说自己是个默认值。**
默认常量已删（05:03 fail-closed），但判据还有一半没落：`dispatcher` 是**自由文本**
（实测 4126 行有它，其中 **1553 行含中文**：「陈小九（VP，代表派单方）」），
当 ag id 去查会话 ⇒ 报 `E_NO_DISPATCHER_SESSION: '陈小九（VP，代表派单方）' 查不到会话` ——
**这句话在暗示"这个人没会话"，其实这个字段里根本不是一个人名。**

一阶 `dispatcher_kind`：ag id / 中文散文 / 空 ⇒ 三档分明
二阶 `--status` 的 `dispatcher_resolution` 同时给 原值 + 来源 + 种类 + `used_default`
三阶 `--role dispatcher` 遇自由文本 ⇒ **E_DISPATCHER_FREE_TEXT**（不是"查不到会话"）；
    变异（去掉该判定）⇒ 退回 E_NO_DISPATCHER_SESSION（证明三阶不是恒真）
"""
import json
import os
import re
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = os.path.join(ROOT, "tools", "task-sign.py")
REG = os.path.join(ROOT, "data", "task-registry.jsonl")
OK, NG = [], []


def ck(n, c, d=""):
    (OK if c else NG).append(n)
    print(("  ✅ " if c else "  ❌ ") + n + (("  ← " + repr(d)) if d != "" else ""))


def call(tool, tid, reg, extra=()):
    env = dict(os.environ, TASK_REGISTRY=reg, DSH_SESSION_ID="session-test-kind-0001")
    r = subprocess.run([sys.executable, tool, "--task", tid, *extra],
                       capture_output=True, text=True, timeout=180, env=env)
    dec = json.JSONDecoder()
    txt = (r.stdout or "") + (r.stderr or "")
    for m in [x.start() for x in re.finditer(r"\n?\{\n?", txt)]:
        try:
            o, _ = dec.raw_decode(txt[m:])
            if isinstance(o, dict):
                return r.returncode, o
        except Exception:
            continue
    return r.returncode, {}


def main():
    sys.path.insert(0, os.path.join(ROOT, "tools"))
    import importlib.util as ilu
    sp = ilu.spec_from_file_location("ts_kind", TOOL)
    m = ilu.module_from_spec(sp)
    sp.loader.exec_module(m)
    ids = {"chenfangxian", "chenxiaojiu"}

    print("一阶 dispatcher_kind 三档分明")
    ck("ag id ⇒ ag_id", m.dispatcher_kind("chenfangxian", ids) == "ag_id", m.dispatcher_kind("chenfangxian", ids))
    ck("中文散文 ⇒ free_text",
       m.dispatcher_kind("陈小九（VP，代表派单方）", ids) == "free_text",
       m.dispatcher_kind("陈小九（VP，代表派单方）", ids))
    ck("空/None ⇒ none", m.dispatcher_kind("", ids) == "none" and m.dispatcher_kind(None, ids) == "none",
       (m.dispatcher_kind("", ids), m.dispatcher_kind(None, ids)))

    # 拿一张**过得了前置**的真卡当底（0688 曾走到 E_NOT_DISPATCHER ⇒ 前置必过）
    base = None
    for ln in open(REG, encoding="utf-8"):
        try:
            r = json.loads(ln)
        except Exception:
            continue
        if r.get("id") == "TSK-DEL-0688":
            base = r          # append-only：最后一行即最新
    ck("取到 0688 最新行作为夹具底", isinstance(base, dict) and bool(base), (base or {}).get("updated_ts"))

    tmpd = tempfile.mkdtemp(prefix="dk-")
    reg = os.path.join(tmpd, "reg.jsonl")
    try:
        prose = dict(base, id="TSK-T-KIND", dispatcher_ag=None, dispatcher="陈小九（VP，代表派单方）")
        with open(reg, "w", encoding="utf-8") as f:
            f.write(json.dumps(prose, ensure_ascii=False) + "\n")

        print("\n二阶 --status 给 原值 + 来源 + 种类 + used_default")
        rc, d = call(TOOL, "TSK-T-KIND", reg, ("--status",))
        dr = d.get("dispatcher_resolution") or {}
        ck("resolved_from=dispatcher（退化到自由文本字段，且说明了）", dr.get("resolved_from") == "dispatcher",
           dr.get("resolved_from"))
        ck("resolved_kind=free_text（种类，不只是来源）", dr.get("resolved_kind") == "free_text", dr.get("resolved_kind"))
        ck("原值与 used_default 同屏", dr.get("used_default") is False and dr.get("dispatcher") == prose["dispatcher"],
           (dr.get("used_default"), dr.get("dispatcher")))
        ck("dispatcher_ag 原值 None 也印出来（不隐藏缺失）", "dispatcher_ag" in dr and dr.get("dispatcher_ag") is None,
           dr.get("dispatcher_ag"))

        print("\n三阶 自由文本不得当 ag id 用 ⇒ E_DISPATCHER_FREE_TEXT")
        rc2, d2 = call(TOOL, "TSK-T-KIND", reg, ("--role", "dispatcher"))
        ck("code == E_DISPATCHER_FREE_TEXT（不是『查不到会话』）",
           d2.get("code") == "E_DISPATCHER_FREE_TEXT", d2.get("code"))
        ck("错误里带原值与种类", (d2.get("resolved") == prose["dispatcher"] and d2.get("resolved_kind") == "free_text"),
           (d2.get("resolved"), d2.get("resolved_kind")))

        print("\n变异：去掉自由文本判定 ⇒ 退回 E_NO_DISPATCHER_SESSION（证明三阶不是恒真）")
        src = open(TOOL, encoding="utf-8").read()
        mut = src.replace('    if a.role == "dispatcher" and _d_ag_kind == "free_text":',
                          '    if False:  # MUTANT')
        ck("变异落在被断言的那条路上", mut != src, "替换未生效 ⇒ 本题无效")
        mp = os.path.join(ROOT, "tools", "_mutant-dispatcher-kind-tmp.py")
        try:
            with open(mp, "w", encoding="utf-8") as f:
                f.write(mut)
            rc3, d3 = call(mp, "TSK-T-KIND", reg, ("--role", "dispatcher"))
            ck("变异体报 E_NO_DISPATCHER_SESSION（把散文当成人名去查会话）",
               d3.get("code") == "E_NO_DISPATCHER_SESSION", d3.get("code"))
        finally:
            if os.path.exists(mp):
                os.unlink(mp)
        print("\n判定：PASS=%d FAIL=%d" % (len(OK), len(NG)))
        return 0 if not NG else 1
    finally:
        for f in os.listdir(tmpd):
            os.unlink(os.path.join(tmpd, f))
        os.rmdir(tmpd)


if __name__ == "__main__":
    sys.exit(main())
