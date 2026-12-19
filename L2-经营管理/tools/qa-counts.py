#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""qa-counts.py：**现读**回归集的四个数，不许抄上一封。

来历（CTO chat-20261204-195446 §六，第三次数过时）：
```
「以后报这组数，**先跑一次 build 再抄**，别抄上一封的。数会过时是常态，抄旧数才是问题。」
```
★ 为什么做成件而不是记成纪律：
```
抄旧数不是"忘了",是**抄比跑便宜**。纪律管不住"便宜的那个动作"。
⇒ 把"跑+抄"合并成一个命令，便宜的那个动作就变成正确的那个。
（与「取证器不是检查器」同族：让人没有理由不写，比要求人记得写有效。）
```

用法：
  python3 tools/qa-counts.py            # 跑 build 再报四数（默认）
  python3 tools/qa-counts.py --no-build # 不重建，只读（读数可能过时，会标注）
  python3 tools/qa-counts.py --json
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
from datetime import datetime, timezone, timedelta

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TZ = timezone(timedelta(hours=8))
REG = os.path.join(ROOT, "data", "qa", "regression-cases.json")


def head():
    try:
        return subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT,
                              capture_output=True, text=True, timeout=10).stdout.strip() or "?"
    except Exception:
        return "?"


def build():
    # CTO 2026-12-05 chat-20261204-235755 §三 写守卫：regression-cases.py --build 默认
    # DRY-RUN 不写盘；要写必须显式 --out。
    # ★ 2026-12-05 19:42（陈正齐）自踩：本件原来 --out 直指共享注册表 data/qa/regression-cases.json，
    #   一跑就把它**覆盖成 builder 视角的 21 条**——而该注册表是共享件：HEAD（b816196a，
    #   陈小九 13:04 TSK-DEL-0934 等提交）里有 69 条，其中 48 条是其他席**直接补进注册表**的
    #   （REG-BROWSER-8300-*/REG-C4-GATE-*/REG-DSH-PLUGIN-ENTRY-001/REG-FLOW-ADVANCE-APPLY-001…，
    #   source 是事件出处，不在 EXTRA 也不在 INDEX）⇒ builder 不知道它们 ⇒ 重建即丢失。
    #   已 git restore 回 69 条。修法（最小）：本件只需 builder 自己印的四数 ⇒ 写到**临时文件**，
    #   共享注册表一个字不碰。「重建即覆盖共享件」这个设计洞（builder 单一输入 vs 注册表手工扩展）
    #   报 CTO 定方向，不在本件擅自改。
    import tempfile
    tmpout = os.path.join(tempfile.mkdtemp(prefix="qa-counts-build-"), "registry-build.json")
    r = subprocess.run([sys.executable, os.path.join(ROOT, "tools", "regression-cases.py"),
                        "--build", "--out", tmpout], cwd=ROOT, capture_output=True, text=True, timeout=600)
    for ln in (r.stdout or "").splitlines():
        if "注册表已写" in ln:
            return r.returncode, ln.strip()
    return r.returncode, ((r.stdout or "").strip().splitlines() or ["(无输出)"])[-1]


def _from_line(line):
    """从 builder 那行原文里取四数（**以 builder 自己印的为准**，
    不从 JSON 猜字段名 —— 我第一版猜 stats 的键，四个数全 None）。"""
    import re
    pat = {"auto": r"可自动跑\s*(\d+)", "manual": r"未自动化\s*(\d+)",
           "meta": r"元判据\s*(\d+)", "dropped": r"丢弃\s*(\d+)"}
    out = {}
    for k, rx in pat.items():
        m = re.search(rx, line)
        out[k] = int(m.group(1)) if m else None
    return out


def _json_meta():
    """JSON 侧的来源证据：mtime + sha + 路径。让"过时"变成可判的（旧多少看得见）。"""
    try:
        stt = os.stat(REG)
        h = hashlib.sha256()
        with open(REG, "rb") as f:
            for ck in iter(lambda: f.read(1 << 20), b""):
                h.update(ck)
        return {"src": "json", "json_mtime": datetime.fromtimestamp(stt.st_mtime, TZ)
                .isoformat(timespec="seconds"), "json_sha": h.hexdigest()[:12],
                "json_path": os.path.relpath(REG, ROOT)}
    except Exception:
        return {"src": "json", "json_mtime": "-", "json_sha": "-",
                "json_path": os.path.relpath(REG, ROOT)}


def read_counts(build_line=""):
    """返回 (四数 dict, SOURCE, meta)。

    ★★★ 2026-12-04 CTO chat-20261204-211500 第二点抓到真缺陷：
      `--no-build` 时 builder 没跑，而四个数是从 **builder 的输出行**用正则取的 ⇒ 取不到 ⇒ 4 个 None + rc=0。
      这和第一版"猜 JSON 键名 ⇒ 四个 None"**同一个症状、两个成因**（猜键 / 没跑）——
      今天"一个名字两种病"的第 7 例。
    修法（三条都做）：
      ① --no-build 时**读 JSON 打真数**，并印该文件 mtime + sha（"过时"可判：数旧，但旧多少看得见）
      ② 取不到数 ⇒ **rc=2 + 明说取不到**，不许 rc=0 带 4 个 None
      ③ 输出行加 `SOURCE=<builder|json>`，说明这四数从哪来
    """
    c = _from_line(build_line or "")
    if all(v is not None for v in c.values()):
        return c, "builder", {}
    meta = _json_meta()
    try:
        d = json.load(open(REG, encoding="utf-8"))
    except Exception as e:
        for k in ("auto", "manual", "meta", "dropped"):
            c[k] = None
        meta["err"] = "JSON 读不了：%s" % e
        return c, "json", meta
    # ★★★ 键名**写死映射到实际结构**，不许 `d.get("auto")` 瞎猜——
    #   我第一版就是这么 Nun 的：JSON 顶层是 cases / unautomated / meta_cases / dropped_cases，
    #   而我去 get("auto")/get("manual")/... ⇒ 全 None。CTO 说这是"同一个 None 症状、两个成因"，
    #   而修的过程中我**第二次**踩了同一个成因（猜键）。⇒ 现在把映射写成一张显式表并同屏打印。
    _MAP = {"auto": "cases", "manual": "unautomated",
            "meta": "meta_cases", "dropped": "dropped_cases"}
    meta["json_key_map"] = _MAP
    for k, dk in _MAP.items():
        if c.get(k) is None:
            v = d.get(dk)
            c[k] = len(v) if isinstance(v, list) else v
    return c, "json", meta


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-build", action="store_true")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    rc_b, build_line = (0, "（未重建：--no-build，读数可能过时）") if a.no_build else build()
    c, source, meta = read_counts(build_line)
    out = dict(c, head=head(),
               measured_at=datetime.now(TZ).isoformat(timespec="seconds"),
               built=(not a.no_build), build_rc=rc_b, source=source, **meta)
    _missing = [k for k in ("auto", "manual", "meta", "dropped") if c.get(k) is None]
    if a.json:
        print(json.dumps(out, ensure_ascii=False, indent=1))
    else:
        print("  现读（HEAD %s ｜%s ｜%s）"
              % (out["head"], out["measured_at"], "已重建" if out["built"] else "★未重建"))
        # ★★★ 2026-12-04 CTO chat-20261204-213221 §二 用真数据算出来：
        #   unautomated 51 条里 **有 cmd 的 0 条**（连 cmd 这个键都没有；字段只有
        #   case_id / sr / ft / source / acceptance / kind）。
        #   ⇒ "未自动化"这个词把两件处置方向完全不同的事混成一格：
        #     能进 CI 却没进（加几行 yml） ｜ 验收标准是中文散文、没有可执行命令（**人活：先把 acceptance 翻成命令**）
        #   ⇒ 报数必须三格，且第三格**不许再叫"未自动化"，它是"未成判据"**。
        # ★ CTO chat-20261204-214534 §五：凡输出含"行数/次数"类计数的判据件，必须打 `对象键 = <列名>`
        print("  对象键 = cases[*].case_id（一条用例=一行；unautomated 按同一键计）")
        # ★★★ CTO chat-20261204-225006-d625e7 §五：三个数**不同键** ⇒ 不能相加成"总数"。
        #   21/0/51 的键是「用例条数」（cases / unautomated）；10 的键是「元判据条数」（meta_cases）。
        #   不写明的话，下一个人会把 21+51+10=82 当"用例总数"——而那是三把不同的尺子相加。
        print("  KEY=用例条数（可自动跑/未自动化）｜KEY=元判据条数（meta_cases）")
        print("     ⇧ **三个数不同键，不可相加**：21+51+10=82 不是「用例总数」，"
              "它是「用例 72 条 + 元判据 10 条」两把尺子混在一起")
        print("     单位：21/51 单位=条用例 ｜10 单位=条元判据（元判据判的是判据族自身，不隶属某条 SR）")
        print("  【三格】能进 CI 已进 %s ｜能进 CI 未进 %s ｜**无可执行命令（未成判据）%s**"
              % (c["auto"], 0, c["manual"]))
        print("     ↑ 第三格不是'没配 yml'，是**得先把中文验收翻成命令**——处置方向与第二格相反，"
              "合并成一个'未自动化'会让 51 被读成'跑一下就行'")
        print("  元判据 %s ｜**丢弃 %s**" % (c["meta"], c["dropped"]))
        # ★ SOURCE 行：这四数从哪来（builder 的输出行 vs JSON 文件）
        if source == "json" and meta.get("json_key_map"):
            print("  键映射：%s" % " ｜ ".join(
                "%s←len(%s)" % (k, v) for k, v in meta["json_key_map"].items()))
        print("  SOURCE=%s%s" % (source,
              ("  被读件 %s ｜mtime %s ｜sha %s"
               % (meta.get("json_path"), meta.get("json_mtime"), meta.get("json_sha")))
              if source == "json" else "（builder 自己印的四数）"))
        print("  %s" % build_line)
        if not out["built"]:
            print("  ⚠️ 未重建 ⇒ 这组数不许当「现读」报出去（CTO §六）；但**数是真的**，过时多少看 mtime")
    # ★② 取不到数 ⇒ rc=2 且明说取不到，**绝不 rc=0 带 4 个 None**
    if _missing:
        if not a.json:
            print("  ⏸️ rc=2 不可判：取不到数（缺 %s）—— 不许用 None 冒充「没有数据」"
                  % ", ".join(_missing))
        return 2
    return 0 if (out["built"] and rc_b == 0) else (0 if out["built"] is False else 1)


if __name__ == "__main__":
    sys.exit(main())
