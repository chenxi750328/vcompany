#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""分档合计**接入度**审计（TSK-DEL-0685 AC⑨；VP 2026-11-29T01:24 §三「照办·分母每轮可报」）。

★ VP 的原话：允许分两次交，但第二次的判据里必须含「未接入的件清单」——
  否则「逐步接入」= 永远没接完也没人知道。⇒ 本件只判**分母**，不判"某件对不对"。

★ 候选集合**不靠机器猜**（我试过两版启发式，都错得很典型，留在这里当反例）：
  第一版：文件里出现过「分档」⇒ 62 个候选，大半只是注释/文档提到这个词
          ⇒ 报出「0/62 接入」这种吓人且**假**的分母（分母里混进非被测对象）。
  第二版：只算 `print(...分档/bucket)` 的代码行 ⇒ **0 个候选**（分档行是拼变量印的，不含字面词）。
  ⇒ 结论：**"哪些件印分档"这件事机器判不准，必须人来登记**；机器能判的是
     ① 登记过的件是否还在（stale 登记要报）② 登记过的件是否真的调用了 bucket_sum_line()
     ③ 有没有**疑似未登记**的件（只作提示，**不进分母**）。
"""
import json
import os
import subprocess
import sys

BASE = "/home/cx/dptest"
TOOLS = os.path.join(BASE, "tools")
CALL = "bucket_sum_line"

# 人来登记：{件名: 它印的是哪一组分档}。登记错了会被 ② 抓出来。
MANIFEST = {
    "_test-sign-invariants-0675.py": "签名不变式（零签/单签/双签 分档）",
    "_test-task-commits-0572.py": "commits 三档（无字段 rc=2 / 字段空 rc=3 / 有记录 rc=0）",
    "_test-bucket-sum-line-0685.py": "本判据自身（合计行格式与可加性）",
}
# 只作提示、**不进分母**：疑似"在印分档"的形态（含「条」计数的 print）
SUSPECT = ("%d 条",)


def is_integrated(txt):
    """接入判据（可独测）：必须**生成**合计行**且断言**它。

    ★ 只判 `CALL in txt` 会让「注释里提一句」也算接入 —— 出口看得见，入口没通。
    """
    return ((CALL + "(") in txt) and ("bucket_sum_check(" in txt)


def _tracked(py):
    """只算**入库**文件：未跟踪的临时件/变异体不算「候选件」（否则分母被临时文件撑大）。"""
    r = subprocess.run(["git", "-C", BASE, "ls-files", "--error-unmatch", os.path.relpath(py, BASE)],
                       capture_output=True, text=True)
    return r.returncode == 0


def main():
    rows, integrated, stale = [], [], []
    for fn, what in MANIFEST.items():
        p = os.path.join(TOOLS, fn)
        if not os.path.exists(p):
            stale.append(fn)
            rows.append((fn, what, "missing", False))
            continue
        txt = open(p, encoding="utf-8", errors="ignore").read()
        # ★ 登记的件不在库里（未跟踪/被删未提交）⇒ 计入分母并判 ❌（原来 _tracked() 写了却没调用 = 声明未接入）
        _st = "ok" if _tracked(p) else "untracked"
        # ★ 接入的判据必须看**入口**（真的调了），不只看**出口**（文本里有没有这个词）：
        #   只在注释里提一句 `bucket_sum_line` 不算接入 ⇒ 同时要求「生成行」与「断言行」都在，
        #   否则"接入度"会变成一个随便写字就能刷绿的数。
        got = (_st == "ok") and is_integrated(txt)
        rows.append((fn, what, _st, got))
        if got:
            integrated.append(fn)
    total = len([r for r in rows if r[2] in ("ok", "untracked")])
    # ★ 2026-11-29T11:26（本件自己的判据 ④ 抓到）：原来这里写 `st == "ok"`，
    #   而「登记了但未跟踪」那一行 st="untracked" ⇒ 它**进了分母却不进清单** ⇒ 清单空、rc=0。
    #   即「登记了没接入」被渲染成「没事」，正是 VP 说的「逐步接入 = 永远没接完也没人知道」。
    never = [fn for fn, _, st, got in rows if st in ("ok", "untracked") and not got]
    suspects = []
    for fn in sorted(os.listdir(TOOLS)):
        if not fn.endswith(".py") or fn in MANIFEST or fn.startswith("_mutant-"):
            continue
        try:
            txt = open(os.path.join(TOOLS, fn), encoding="utf-8", errors="ignore").read()
        except OSError:
            continue
        if any(s in txt for s in SUSPECT) and "ck(" in txt:
            suspects.append(fn)
    # ★★ VP 2026-11-29T12:37 §四（硬 AC）：`接入 3/3` **必须永远与「疑似未登记」同屏**。
    #   3/3 ≠ 全覆盖：分母是人工登记的 3 件，另有 N 个疑似在印分档却没登记的件（不进分母）。
    #   只报 3/3 会被读成"全都接上了" ⇒ 把计数写进**同一条行**（不是同一屏的另一行），
    #   并且**疑似数不判红**（它不是欠账，是分母可能不全），与"未接入非空 ⇒ 报红"分开：
    #   前者=已知欠账，后者=尺子本身可能缺一格。
    line = "分档合计接入：%d/%d 件%s" % (
        len(integrated), total, ("｜未接入：%s" % ", ".join(never)) if never else "｜未接入：无")
    if stale:
        line += "｜★登记失效：%s" % ", ".join(stale)
    line += "｜★疑似未登记 %d 个（不计入分母 ⇒ 3/3 不代表全覆盖）" % len(suspects)
    print("[分档合计接入度] 分母＝**人工登记**的件（机器判不准谁在印分档，见文件头两条反例）")
    print(line)
    for fn, what, st, got in rows:
        print("  %s %-34s %s" % ("✅" if got else ("⚠️" if st == "missing" else "❌"), fn, what))
    print("  ★疑似未登记 %d 个（**不计入分母**，只作提示）：%s"
          % (len(suspects), ", ".join(suspects[:8]) + (" …" if len(suspects) > 8 else "")))
    print(json.dumps({"measured_at": __import__("datetime").datetime.now().astimezone().isoformat(timespec="seconds"),
                      "candidates": total, "integrated": len(integrated), "not_integrated": never,
                      "stale_manifest": stale, "suspects_not_counted": len(suspects),
                      # ★ VP 12:37 §六 采纳为判据：产物必须带**本次运行的不可复用标识**，
                      #   否则"这是这次读的"与"这是刚才那次留下的"同形。
                      "run_id": "%d@%s" % (os.getpid(), __import__("time").strftime("%Y-%m-%dT%H:%M:%S")),
                      "integration_line": line,
                      "subject": "MANIFEST（人工登记的分档输出件）",
                      "measured_domain": total, "target_domain": total,
                      "rc": (1 if (never or stale) else 0)}, ensure_ascii=False))
    # ★ VP 11-29T01:24 §三 硬要求：**未接入件清单非空就报红**。
    #   否则「逐步接入」= 永远没接完也没人知道（rc=0 会把"还差 2 件"渲染成"没事"）。
    return 1 if (never or stale) else 0


if __name__ == "__main__":
    sys.exit(main())
