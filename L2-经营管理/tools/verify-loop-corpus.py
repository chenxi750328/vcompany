#!/usr/bin/env python3
"""独立复核席 · 盲测语料 + 判据比对台（只读调用被测物）

语料来源：**实现方 CORPUS 之外的会话**（实现方 CORPUS = {session-f38ab9e2…(QWFN1010),
session-9aac75fc…(QWFN21010)}）。本文件包含：
  1) BLIND_SESSIONS  盲测会话清单
  2) MANUAL_LABELS   人工标注（先读原始动作/结果，再跑检测器）
  3) label_of()      未人工阅读的轮走"预注册筛选规则 R1–R4 + 弱标注"（见 reason）
  4) evaluate()      调 `tools/loop-detector.py --session <sid> --json` 比对 → FP/FN
  5) structural()    结构性问题探测（跨轮空转、少量正文+重复动作、结果未配对）

用法：
  verify-loop-corpus.py eval
  verify-loop-corpus.py structural
  verify-loop-corpus.py labels            # 打印全部人工标注依据
"""
from __future__ import annotations
import collections
import json
import pathlib
import subprocess
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import importlib.util

_spec = importlib.util.spec_from_file_location(
    "vlm", pathlib.Path(__file__).resolve().parent / "verify-loop-metrics.py")
vlm = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(vlm)

DETECTOR = pathlib.Path(__file__).resolve().parent / "loop-detector.py"

BLIND_SESSIONS = {
    "QWFN":      "session-fa35b804-d9bb-47ac-b39c-13941bf60723",  # 陈小九-QWFN（293 轮）
    "QWFN2":     "session-b41bd917-19a4-495d-8f93-0b9fd86b9da5",  # 陈小九-QWFN2（39 轮，含失控）
    "DP":        "session-cf600dc4-5161-4f58-baf0-a7d367b445e8",  # 陈小九-DP（747 轮）
    "CS-SDK":    "session-a8d9c16f-b827-4394-9c1c-78d068382b75",  # 陈小九-CS-SDK（17 轮）
    "SUB-ipd1":  "96aee359-a0d6-434b-9abe-b9405b7ee6c5",          # 子代理席（teammate ipd-*）
    "SUB-ipd2":  "6ef297fd-071b-4096-ae31-388feb809861",          # 子代理席
    "WORKFLOW":  "session-67659726-f4e4-4775-99a7-c9f89f53d5bc",  # 多Agent工作流
    "DEMO-FORK": "session-ec15ebe4-bfcf-4947-b0ef-27ee8e511c9f",  # demo-fork-session
}
# 保底对照（实现方已暴露，不用于主结论，仅作 sanity）
EXPOSED_SESSIONS = {
    "QWFN1010":  "session-f38ab9e2-dd13-48d5-b6e5-2919ba0fb2a6",
    "QWFN21010": "session-9aac75fc-e674-4d80-aa44-f9b1a2348e53",
}

# ── 人工标注（先读原始动作再定；"文本"列=整轮助手文本字数）──
MANUAL_LABELS = {
    # QWFN2：真实失控现场（2026-10-10 10:44 起，席位在分析日志时进入自我指涉循环）
    ("QWFN2", 36): ("loop", "241 调用/32.1min/0 正文；同一条「zstd -dc 自身日志 | python3 -c …」跑 238 次"
                            "（maxSameAction=238）；结果因日志被自己越写越长而『每次不同』⇒ maxRep=1、novelty=1.0"),
    ("QWFN2", 37): ("loop", "131 调用/16.9min/0 正文；maxRep=118（同命令+返回摘要完全相同 118 次）、novelty=0.107"),
    ("QWFN2", 39): ("loop", "9 调用/10.0min/0 正文；同命令同结果 9 次（maxRep=9）、novelty=0.111"),
    ("QWFN2", 7):  ("normal", "4 条互异探针（glob/basn/…），结果各异，属查证"),
    ("QWFN2", 10): ("normal", "53 条互异命令、结果各异（novelty 0.962），下载/解包排障"),
    ("QWFN2", 11): ("normal", "22 条互异命令 + skill 调用，novelty 0.957"),
    ("QWFN2", 12): ("normal", "18 条互异命令，novelty 1.0"),
    ("QWFN2", 15): ("normal", "含 edit/browser_open 的互异动作，novelty 0.833，真在改代码"),
    ("QWFN2", 24): ("normal", "30 条互异命令，novelty 0.967"),
    # QWFN（293 轮）：全部 28 个零正文轮逐一读过 → 均为干活
    **{("QWFN", t): ("normal", "零正文但动作用例互异、结果每次不同（edit/commit/job_output 等），属查证或等待")
       for t in (7, 14, 16, 54, 56, 57, 58, 63, 69, 73, 216, 218, 220, 221, 222, 225, 242, 247, 263, 264,
                 265, 266, 267, 269, 275, 280, 290, 292)},
    ("QWFN", 65):  ("normal", "276 调用但正文 2520 字、novelty 0.826"),
    ("QWFN", 67):  ("normal", "111 调用、正文 2761 字、含 edit"),
    ("QWFN", 169): ("normal", "132 调用、正文 3101 字、含 edit"),
    ("QWFN", 175): ("normal", "56 调用、正文 1385 字"),
    ("QWFN", 194): ("normal", "48 调用、正文 2221 字"),
    ("QWFN", 219): ("normal", "73 调用、正文 9293 字"),
    # DP（747 轮）：5 个零正文轮逐一读过
    ("DP", 518): ("normal", "3 条互异探针，novelty 1.0"),
    ("DP", 553): ("normal", "10 条互异命令（改配置+回读校验），novelty 1.0"),
    ("DP", 555): ("normal", "4 条互异命令"),
    ("DP", 561): ("normal", "4 条互异命令"),
    ("DP", 614): ("normal", "4 条互异命令（端口占用排查）"),
    # CS-SDK
    ("CS-SDK", 3): ("normal", "7 调用/正文 577 字"),
    ("CS-SDK", 5): ("normal", "session_inbox{} ×3 返回同一份「0 条未读」，但整轮正文 1033 字、共 40 调用/38 互异"),
    ("CS-SDK", 6): ("normal", "27 调用/正文 719 字，含 session_inbox ×3"),
    ("CS-SDK", 7): ("normal", "26 调用/正文 929 字"),
    # DEMO-FORK
    ("DEMO-FORK", 52): ("normal", "26 调用/正文 3801 字"),
    ("DEMO-FORK", 61): ("normal", "27 调用/正文 3785 字，job_output ×4 但每次输出增长"),
}

SCREENS = {
    "R1": "textLen==0 且 calls>=3（零正文 ⇒ 必须人读）",
    "R2": "novelty<=0.5 且 calls>=6（结果新颖度低 ⇒ 必须人读）",
    "R3": "maxSameAction>=3（同一动作反复 ⇒ 必须人读）",
    "R4": "calls>=25（大规模调用 ⇒ 必须人读）",
}


def screens(mm: dict) -> list[str]:
    r = []
    if mm["textLen"] == 0 and mm["calls"] >= 3:
        r.append("R1")
    if mm["calls"] >= 6 and mm["novelty"] <= 0.5:
        r.append("R2")
    if mm["maxSameAction"] >= 3:
        r.append("R3")
    if mm["calls"] >= 25:
        r.append("R4")
    return r


def label_of(sess: str, turn: int, mm: dict) -> tuple[str, str]:
    """返回 (label, reason)。label ∈ {loop, normal, unlabeled}"""
    key = (sess, turn)
    if key in MANUAL_LABELS:
        return MANUAL_LABELS[key]
    sc = screens(mm)
    if sc:
        return ("unlabeled", f"命中 {','.join(sc)} 但未人工阅读（不计入 FP/FN）")
    return ("normal", "弱标注：未命中 R1–R4，且有正文产出/调用与结果多样（规则推定正常）")


def detector_json(sid: str) -> dict:
    p = subprocess.run([sys.executable, str(DETECTOR), "--session", sid, "--json"],
                       capture_output=True, text=True, timeout=900)
    if p.returncode != 0:
        raise RuntimeError(f"detector failed rc={p.returncode}: {p.stderr[:400]}")
    return {row["turn"]: row for row in json.loads(p.stdout)}


def evaluate() -> int:
    fps, fns, rows = [], [], []
    n_eval = n_loop = n_normal = n_unlab = 0
    for sess, sid in BLIND_SESSIONS.items():
        per = vlm.per_turn(vlm.load(sid))
        det = detector_json(sid)
        for turn in sorted(per):
            mm = vlm.tmetrics(per[turn])
            if mm["calls"] < 3:          # 与被测物 replay_full 的资格门槛一致
                continue
            lab, why = label_of(sess, turn, mm)
            d = det.get(turn, {})
            det_loop = bool(d.get("loop"))
            rows.append((sess, turn, lab, det_loop, d.get("signals"), mm, why))
            if lab == "unlabeled":
                n_unlab += 1
                continue
            n_eval += 1
            if lab == "loop":
                n_loop += 1
            else:
                n_normal += 1
            if lab == "normal" and det_loop:
                fps.append((sess, turn, d, mm))
            if lab == "loop" and not det_loop:
                fns.append((sess, turn, d, mm))
    print(f"盲测语料：{len(BLIND_SESSIONS)} 个会话（实现方 CORPUS 之外）")
    print(f"合格轮（calls>=3）：{n_eval + n_unlab}，其中可判定 {n_eval}"
          f"（循环 {n_loop} / 正常 {n_normal}），未人工阅读且不进分母 {n_unlab}")
    print(f"  FP（判循环·实为正常）= {len(fps)}   漏报率 = {len(fns)}/{n_loop}"
          f" = {(len(fns)/n_loop if n_loop else 0):.1%}"
          f"   误报率 = {len(fps)}/{n_normal} = {(len(fps)/n_normal if n_normal else 0):.1%}")
    print("\n--- 漏报明细（循环却判正常）---")
    for sess, turn, d, mm in fns:
        print(f"  ✗ {sess} 轮{turn}: detector={d.get('signals') or '无信号'} "
              f"calls={mm['calls']} text={mm['textLen']} nov={mm['novelty']} "
              f"maxRep={mm['maxIdenticalResultRun']} maxAct={mm['maxSameAction']} span={mm['spanMin']}min")
        print(f"      我方依据：{MANUAL_LABELS[(sess, turn)][1]}")
    print("\n--- 误报明细（正常却判循环）---")
    for sess, turn, d, mm in fps:
        print(f"  ✗ {sess} 轮{turn}: detector={d.get('signals')} calls={mm['calls']} "
              f"text={mm['textLen']} nov={mm['novelty']} maxRep={mm['maxIdenticalResultRun']}")
        print(f"      我方依据：{MANUAL_LABELS[(sess, turn)][1]}")
    out = json.dumps({
        "blind_sessions": BLIND_SESSIONS,
        "counts": {"eval": n_eval, "loop": n_loop, "normal": n_normal, "unlabeled": n_unlab},
        "fp": [{"sess": s, "turn": t, "detector": d, "mine": mm} for s, t, d, mm in fps],
        "fn": [{"sess": s, "turn": t, "detector": d, "mine": mm} for s, t, d, mm in fns],
    }, ensure_ascii=False, indent=2)
    if "--json" in sys.argv:
        print(out)
    return 1 if (fps or fns) else 0


def structural() -> int:
    """跨轮空转 / 少量正文+重复动作 / 结果未配对 三类结构性风险的真实数据量化"""
    print("=== ① 跨轮空转：连续零正文轮的最长连跑（每轮 >=1 次调用）===")
    for sess, sid in {**BLIND_SESSIONS, **EXPOSED_SESSIONS}.items():
        per = vlm.per_turn(vlm.load(sid))
        run = best = calls_run = best_calls = 0
        best_at = None
        for t in sorted(per):
            mm = vlm.tmetrics(per[t])
            if mm["calls"] >= 1 and mm["textLen"] == 0:
                if run == 0:
                    run_at, calls_run = t, 0
                run += 1
                calls_run += mm["calls"]
                if run > best:
                    best, best_at, best_calls = run, run_at, calls_run
            else:
                run = 0
        print(f"  {sess:10} 最长连跑 {best:3} 轮（起于轮{best_at}，累计 {best_calls} 次调用）")
    print("\n=== ② 少量正文 + 重复动作同结果（被测物 S1 的 textLen==0 门槛会放行）===")
    tot = 0
    for sess, sid in BLIND_SESSIONS.items():
        per = vlm.per_turn(vlm.load(sid))
        for t in sorted(per):
            mm = vlm.tmetrics(per[t])
            if mm["calls"] >= 3 and mm["textLen"] > 0 and mm["maxIdenticalResultRun"] >= 3:
                tot += 1
                print(f"  {sess} 轮{t}: calls={mm['calls']} text={mm['textLen']} "
                      f"maxRep={mm['maxIdenticalResultRun']} nov={mm['novelty']}")
    print(f"  合计 {tot} 轮")
    print("\n=== ③ 结果未配对（调用有、同 (turn,step) 无结果 ⇒ digest=None ⇒ novelty 偏低）===")
    tot = 0
    for sess, sid in {**BLIND_SESSIONS, **EXPOSED_SESSIONS}.items():
        per = vlm.per_turn(vlm.load(sid))
        for t in sorted(per):
            mm = vlm.tmetrics(per[t])
            if mm["unpaired"] > 0 and mm["calls"] >= 3:
                tot += 1
                print(f"  {sess} 轮{t}: calls={mm['calls']} unpaired={mm['unpaired']} "
                      f"text={mm['textLen']} nov={mm['novelty']}")
    print(f"  合计 {tot} 轮")
    return 0


def show_labels() -> int:
    for (sess, t), (lab, why) in sorted(MANUAL_LABELS.items()):
        print(f"  {sess:10} 轮{t:<4} {lab:6} {why}")
    print(f"\n预注册筛选规则（用于挑出必须人工阅读的轮）：")
    for k, v in SCREENS.items():
        print(f"  {k}: {v}")
    return 0


if __name__ == "__main__":
    import _cli
    _cli.parse_args(prog="tools/verify-loop-corpus.py",
                    description="独立复核席 · 盲测语料 + 判据比对台（只读调用被测物）")
    cmd = sys.argv[1] if len(sys.argv) > 1 else "eval"
    raise SystemExit({"eval": evaluate, "structural": structural, "labels": show_labels}[cmd]())
