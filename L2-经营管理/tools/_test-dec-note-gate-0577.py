#!/usr/bin/env python3
"""TSK-DEL-0577 A3（VP 2026-11-26 04:51 更正版机判四条）· 机判测试。

AC 机判（逐条对应本脚本断言组）：
  ① 同义词臂：21 张（AC 时点口径；活值随台账增长）里任意一张，note 原文一字不动，
     只让 check_note 认【影响】 ⇒ 必须 FAIL→PASS。
  ② 豁免臂：463 张（活值）全部带可查豁免标记；反缺席绿：故意漏 1 张 ⇒ 统计必须计「不合格」。
  ③ 不得批量重写 note 达成合规：registry 文件 sha 前后不变 + 每张标记卡的 note_sha256 == 现值。
  ④ 渲染面三数：合格 / 已豁免 / 不合格，三数之和 = 总数；只报两个数即红。

另附两条防回归：
  T9  旧判据合格的卡在新判据下仍合格（不许「修 29 张坏 56 张」）。
  T8  反「统一放宽」：真正缺六要素的合成卡在新判据下必须仍红。

旧判据 oracle（pre-fix 行为，内联还原，不依赖 git 历史）：
  · check_note 的 impact 只从【不裁会怎样】段映射（无【影响】同义词）；
  · check() 的「不裁会怎样」行要求字面出现在 impact+note 中（无 impact 非空放行）。

用法：python3 tools/_test-dec-note-gate-0577.py     # 退出码 0=全绿 1=有红
"""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOLS = os.path.join(ROOT, "tools")
REGISTRY = os.path.join(ROOT, "data", "task-registry.jsonl")
EXEMPTIONS = os.path.join(ROOT, "data", "dec-note-legacy-exemptions.jsonl")
STATS = os.path.join(TOOLS, "_dec-note-compliance-0577.py")

if TOOLS not in sys.path:
    sys.path.insert(0, TOOLS)

from rul_item_gate import check_note, split_sections, check, parse_options  # noqa: E402


def old_check_note(note: str) -> dict:
    """pre-fix 判据 oracle：旧 impact 映射 + 旧「不裁会怎样」字面行。"""
    secs = split_sections(note)
    item = {
        "title": secs.get("问题", ""),
        "background": secs.get("背景", ""),
        "stakes": secs.get("要您裁", ""),
        "description": secs.get("描述", ""),
        "root_cause": secs.get("根因", ""),
        "actions": secs.get("措施", ""),
        "impact": secs.get("不裁会怎样", ""),          # 旧：无【影响】同义词
        "recommendation": secs.get("决策建议", ""),
        "options": parse_options(note),
        "note": note,
    }
    res = check(item)                                  # 新 check()
    imp = item["impact"]
    if imp and "不裁会怎样" not in (imp + note):
        # 旧 L100-101：字面缺失即红，无论 impact 是否非空 ⇒ 还原旧红点
        res = {"ok": False, "problems": list(res.get("problems") or []) + ["缺「不裁会怎样」(pre-fix)"]}
    return res


def load_dec_cards(registry: str):
    cards = {}
    with open(registry, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                r = json.loads(line)
            except json.JSONDecodeError:
                continue
            i = r.get("id") or r.get("task_id")
            if i and str(i).startswith("TSK-DEC-"):
                cards[i] = r
    return cards


def load_exemptions(path: str):
    marks = {}
    if not os.path.exists(path):
        return marks
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                r = json.loads(line)
            except json.JSONDecodeError:
                continue
            if r.get("id") and int(r.get("legacy_note_exempt") or 0) == 1:
                marks[r["id"]] = r
    return marks


def run_stats_json(exemptions: str) -> tuple[int, dict]:
    p = subprocess.run(
        [sys.executable, STATS, "--json", "--exemptions", exemptions],
        capture_output=True, text=True, cwd=ROOT)
    d = json.loads(p.stdout)
    return p.returncode, d


RESULTS: list[tuple[str, bool, str]] = []


def report(tag: str, ok: bool, detail: str) -> None:
    RESULTS.append((tag, ok, detail))
    print("%s %s — %s" % ("PASS" if ok else "FAIL", tag, detail))


def main() -> int:
    cards = load_dec_cards(REGISTRY)
    noted = {i: c for i, c in cards.items() if str(c.get("note") or "").strip()}
    reg_sha_before = hashlib.sha256(open(REGISTRY, "rb").read()).hexdigest()

    old_pass = {i for i in noted if old_check_note(str(noted[i]["note"]))["ok"]}
    new_pass = {i for i in noted if check_note(str(noted[i]["note"]))["ok"]}
    new_fail = [i for i in sorted(noted) if i not in new_pass]
    syn = sorted((set(noted) - old_pass) & new_pass)     # 同义词臂集合
    marks = load_exemptions(EXEMPTIONS)

    # T1 同义词臂（真实卡）：集合非空；每张 旧FAIL→新PASS，note 原文一字未动
    t1_ok = len(syn) >= 1
    bad = [i for i in syn if not (old_check_note(str(noted[i]["note"]))["ok"] is False
                                  and check_note(str(noted[i]["note"]))["ok"])]
    report("T1 同义词臂(真卡)：旧FAIL→新PASS", t1_ok and not bad,
           "活值 %d 张（AC 时点口径 21；台账增长后应为 ≥21）%s" % (len(syn), ("异常: " + str(bad[:3])) if bad else ""))

    # T2 同义词臂（合成卡）：六要素 + 【影响】（无【不裁会怎样】）⇒ 新 PASS、旧 FAIL
    synth = (
        "【问题】门禁 CAL-02 的判据脚本未纳入回归集，缺陷可反复漏出\n"
        "【背景】2026-11 回归跑批未覆盖 CAL-02，两次同类缺陷均漏检\n"
        "【描述】回归脚本 tools/gate-run.py 的 GATES 列表缺 CAL-02 一行\n"
        "【根因】CAL-02 后加，回归清单未同步（人肉维护漂移）\n"
        "【措施】把 CAL-02 加入 tools/gate-run.py 的 GATES 列表\n"
        "【影响】不裁则该门禁缺口持续，同类缺陷仍会漏出\n"
        "【决策建议】A\n"
        "【选项】\nA：批准加入回归集，开发席（陈正飞）执行，选完后回归全量含 CAL-02，会发生什么：缺口闭合\n"
    )
    t2_ok = check_note(synth)["ok"] and (not old_check_note(synth)["ok"])
    report("T2 同义词臂(合成卡)：新PASS且旧FAIL", t2_ok,
           "新=%s 旧=%s" % (check_note(synth), old_check_note(synth)))

    # T3 豁免臂（覆盖）：现不合格集全部带可查标记
    unmarked = [i for i in new_fail if i not in marks]
    report("T3 豁免臂：不合格集全带标记", not unmarked,
           "不合格 %d 张，未标记 %d 张%s" % (len(new_fail), len(unmarked), ("：" + " ".join(unmarked[:5])) if unmarked else ""))

    # T4 豁免臂（反缺席绿）：故意漏 1 张 ⇒ 统计必须计「不合格」
    if new_fail:
        f0 = new_fail[0]
        kept = [json.dumps(m, ensure_ascii=False) for i, m in marks.items() if i != f0]
        with tempfile.NamedTemporaryFile("w", suffix=".jsonl", delete=False, encoding="utf-8") as tf:
            tf.write("\n".join(kept) + "\n")
            tmp = tf.name
        rc, d = run_stats_json(tmp)
        os.unlink(tmp)
        t4_ok = (rc != 0) and (f0 in d["ids"]["fail"]) and (d["fail"] >= 1)
        report("T4 反缺席绿：漏 1 张⇒计不合格", t4_ok,
               "漏 %s ⇒ rc=%s fail=%s（含 %s）" % (f0, rc, d["fail"], f0 in d["ids"]["fail"]))
    else:
        report("T4 反缺席绿：漏 1 张⇒计不合格", True, "不合格集为空，跳过（无卡可漏）")

    # T5 禁批量重写（registry 不变）
    reg_sha_after = hashlib.sha256(open(REGISTRY, "rb").read()).hexdigest()
    report("T5 禁批量重写：registry sha 前后一致", reg_sha_before == reg_sha_after,
           "sha256=%s…" % reg_sha_before[:12])

    # T6 禁批量重写（note 未改）：每张标记卡 note_sha256 == 现值
    drift = []
    for i, m in sorted(marks.items()):
        if i not in noted:
            drift.append(i + "(卡已无note)")
            continue
        cur = hashlib.sha256(str(noted[i]["note"]).encode("utf-8")).hexdigest()
        if m.get("note_sha256") and m["note_sha256"] != cur:
            drift.append(i)
    report("T6 禁批量重写：标记卡 note 原文未动", not drift,
           "校验 %d 张标记，drift %d 张%s" % (len(marks), len(drift), ("：" + " ".join(drift[:5])) if drift else ""))

    # T7 渲染面三数：合格/已豁免/不合格 三数都在，且和 = 总数
    #   TSK-DEL-0923 弱判据矫正（2026-12-05，陈正齐）：原式 `pass+exempt+fail == total`
    #   四个操作数全取自被测件自报的同一个 dict ⇒ 实现把三桶与总数一起写成 0/0/0/0 也绿
    #   （"同源自证"形态①）。现改为两条独立重算：
    #     · total 必须等于**本判据自己**从 registry 数出来的「有 note 的 TSK-DEC-*」张数；
    #     · ids 三桶必须是该集合的一个划分（并集相等 + 两两不交）⇒ 三数不是自报凑出来的，是被逐卡结论撑住的。
    rc, d = run_stats_json(EXEMPTIONS)
    keys_ok = all(k in d for k in ("pass", "exempt", "fail", "total"))
    _cards = {}
    with open(REGISTRY, encoding="utf-8") as _f:
        for _line in _f:
            _line = _line.strip()
            if not _line:
                continue
            try:
                _r = json.loads(_line)
            except json.JSONDecodeError:
                continue
            _i = _r.get("id") or _r.get("task_id")
            if _i and str(_i).startswith("TSK-DEC-"):
                _cards[_i] = _r
    noted_indep = {i for i, c in _cards.items() if str(c.get("note") or "").strip()}
    total_indep = len(noted_indep)
    _ids = d.get("ids") or {}
    b_p = set(_ids.get("pass") or [])
    b_e = set(_ids.get("exempt") or [])
    b_f = set(_ids.get("fail") or [])
    sum_ok = (
        d.get("total") == total_indep                                  # 总数=独立重算
        and d.get("pass", -1) == len(b_p) and d.get("exempt", -1) == len(b_e)
        and d.get("fail", -1) == len(b_f)                              # 三数=各自清单长度
        and (b_p | b_e | b_f) == noted_indep                           # 并集=独立域（无落空、无凭空多出）
        and not (b_p & b_e) and not (b_p & b_f) and not (b_e & b_f)     # 两两不交（无重复计票）
    )
    report("T7 渲染面三数：和=总数（总数与三桶均对 registry 独立重算，非自报凑数）", keys_ok and sum_ok,
           "pass=%s exempt=%s fail=%s total=%s 独立总数=%d 并集差=%s rc=%s"
           % (d.get("pass"), d.get("exempt"), d.get("fail"), d.get("total"), total_indep,
              sorted((b_p | b_e | b_f) ^ noted_indep)[:5], rc))

    # T8 反「统一放宽」：真正缺六要素的卡必须仍红
    lazy = "同意，尽快执行。"
    report("T8 反统一放宽：真缺六要素仍红", (not check_note(lazy)["ok"]),
           "check_note(%r)=%s" % (lazy, check_note(lazy)))

    # T9 防回归：旧判据合格的卡在新判据下仍合格
    regressed = sorted(old_pass - new_pass)
    report("T9 防回归：旧绿卡仍绿", not regressed,
           "旧绿 %d 张，回归 %d 张%s" % (len(old_pass), len(regressed), ("：" + " ".join(regressed[:5])) if regressed else ""))

    nfail = sum(1 for _, ok, _ in RESULTS if not ok)
    print()
    print("判据：A3 机判四条 + 两条防回归 ⇒ %s（%d 红）" % ("全绿" if nfail == 0 else "红", nfail))
    return 1 if nfail else 0


if __name__ == "__main__":
    sys.exit(main())
