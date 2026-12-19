#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判据：note-segment-diff.py 能不能真的抓住「一次重写把段丢了」，而不会骗人。

要防的三类错（我今天各栽一次）：
  A 限长把长段名判成"不存在"：我用 `【[^】]{1,24}】` 跑，51 字的补充段名直接被漏掉，
    结论错报成"段名 9=9、无新增"。⇒ 判据必须钉住"长段名也算段"，并给出限长版的负控。
  B 把"改名/并段"当成"丢内容"：台账里【建议】→【决策建议】、【VP 建议】→并入正文 很常见。
  C 把"裁定后的合法压缩"当成丢段：实测 TSK-DEC-20261205 v0 五段 258 字 → 末版
    「【已裁 A·落地中】…本卡不再作为待裁项」132 字，这是合法的。

三阶：① 反例必红（真丢段）② 合法改写必绿（改名/压缩）③ 负控能红（限长正则漏段）
"""
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

BASE = "/home/cx/dptest"
SUT = os.path.join(BASE, "tools", "note-segment-diff.py")
PY = sys.executable
OK = FAIL = 0


def ck(name, cond, detail=""):
    global OK, FAIL
    if cond:
        OK += 1
        print("  ✅ %s" % name)
    else:
        FAIL += 1
        print("  ❌ %s %s" % (name, str(detail)[:300]))


def load_sut():
    spec = importlib.util.spec_from_file_location("nsd", SUT)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def run(reg, extra):
    env = dict(os.environ, TASK_REGISTRY=reg)
    r = subprocess.run([PY, SUT] + extra, capture_output=True, text=True, env=env, timeout=180)
    return r.returncode, r.stdout + r.stderr


def wreg(path, versions):
    with open(path, "w", encoding="utf-8") as f:
        for i, note in enumerate(versions):
            f.write(json.dumps({"id": "TSK-DEC-9001", "status": "pending", "note": note,
                                "seq": i}, ensure_ascii=False) + "\n")


V0 = ("【问题】沙箱问题一句。\n"
      "【背景】沙箱背景：这一段的正文必须足够长，用来验证切片重合率能认出内容还在。\n"
      "【选项】A 批准 / B 驳回 / C 缓议\n"
      "【要您裁】请裁 A/B/C\n"
      "【建议】建议选 A。")


def main():
    global OK, FAIL
    tmp = tempfile.mkdtemp(prefix="segdiff-")
    print("判据 · 沙箱 %s" % tmp)
    m = load_sut()
    try:
        # ---------- ① 真丢段：必红 ----------
        reg = os.path.join(tmp, "a.jsonl")
        wreg(reg, [V0, "【问题】沙箱问题一句。\n【背景】沙箱背景：这一段的正文必须足够长，用来验证切片重合率能认出内容还在。"])
        rc, out = run(reg, ["--task", "TSK-DEC-9001"])
        ck("①-1 丢了【选项】【要您裁】【建议】⇒ rc=1", rc == 1, "rc=%d %s" % (rc, out[-200:]))
        ck("①-2 报告里点名丢了【选项】", "【选项】" in out and "内容也没了" in out, out[-300:])

        # ---------- ② 合法改写：必绿 ----------
        reg2 = os.path.join(tmp, "b.jsonl")
        # 同名段 + 改名（建议→决策建议，正文保留）+ 长段名追加
        long_name = "【补充·2026-11-28 14:10（陈方弦 13:54 两条要求，我认，并升成可机检而非措辞）】"
        V2 = (V0.replace("【建议】", "【决策建议】") + "\n" + long_name + "① rc 必须分开 ② 段名机检要跑。")
        wreg(reg2, [V0, V2])
        rc2, out2 = run(reg2, ["--task", "TSK-DEC-9001"])
        ck("②-1 只是改名+追加 ⇒ rc=0（不许把改名当丢段）", rc2 == 0, "rc=%d %s" % (rc2, out2[-300:]))
        ck("②-2 输出显示「段名消失但内容还在」归到改名档", "内容还在" in out2, out2[-300:])

        # ---------- ③ 负控：限长正则真的会漏段 ----------
        print("\n[③ 负控：限长 24 的正则会把长段名判成不存在]")
        capped = re.findall(r"【[^】]{1,24}】", V2)
        full = re.findall(r"【[^】]*】", V2)
        ck("③-1 无上界正则认得长段名（6 段）", len(full) == 6, full)
        ck("③-2 限长 24 的正则漏掉它（5 段）—— 这就是我今天的错", len(capped) == 5, capped)
        ck("③-2b 被漏掉的正是那个 51 字段名", not any(len(x) > 24 for x in capped), capped)
        ck("③-3 SUT 自己报出的最长段名 ≥40", max(len(x) for x in m.segs(V2)) >= 40,
           max((len(x) for x in m.segs(V2)), default=0))

        # ---------- ④ 裁定后压缩：不算"需要人看" ----------
        reg3 = os.path.join(tmp, "c.jsonl")
        wreg(reg3, [V0, "【已裁 A·落地中】总裁 11-17T23:19 裁 A（同意）。本卡不再作为待裁项。"])
        rc3, out3 = run(reg3, ["--all"])
        ck("④-1 末版带「已裁」⇒ 计入合法压缩", "合法压缩" in out3, out3[-300:])
        ck("④-2 且不计入「需要人看」清单（0 张需要人看）", "0 张需要人看" in out3, out3[-300:])

        # ---------- ⑤ 严进 ----------
        rc5, out5 = run(os.path.join(tmp, "nope.jsonl"), ["--task", "TSK-DEC-9001"])
        ck("⑤-1 台账不可读 ⇒ rc=2 + NOTE_SEGMENTS_FAIL", rc5 == 2 and "NOTE_SEGMENTS_FAIL" in out5,
           "rc=%d" % rc5)
        rc6, out6 = run(reg, [])
        ck("⑤-2 不给 --task/--all ⇒ rc=2（不许默认跑一遍看起来像跑过了）", rc6 == 2, "rc=%d" % rc6)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    print("\n判据：✅%d ❌%d" % (OK, FAIL))
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
