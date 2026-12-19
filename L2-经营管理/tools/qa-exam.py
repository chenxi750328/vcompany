#!/usr/bin/env python3
"""qa-exam.py —— 测试能力考卷（机判，可复算）。

总裁 2026-11-25 15:34：「你觉得测试这方面弱，应该先加强测试AG的能力，给他加技能、加工具、加守则，
提升他的能力，可以考试啊。」

考卷 = 6 份「看着像合格测试」的样本，每份**恰好一处**经典缺陷。
考生提交 answers.json：{"S1":"D3", ...}（样本 → 缺陷码），机判给分。

缺陷码（真源，与 AG 守则一致）：
  D1 死代码：断言写在 sys.exit / return / raise 之后，永远不执行
  D2 吞异常：try/except: pass 或 except 后只 print ⇒ 被测代码崩了测试仍绿
  D3 断言错对象：只判 rc/返回值，没判输出文本或副作用
  D4 恒真断言：assert True / assert x == x / 断言与判据无关的字段
  D5 不确定：依赖当前时间/随机/网络/真实数据，跑两次结论不同
  D6 无反例：只有正例，没有"注入故障必须报红"的自证

用法：
  python3 tools/qa-exam.py --emit                     # 写出样本到 /tmp/qa-exam/
  python3 tools/qa-exam.py --grade answers.json        # 机判给分
  python3 tools/qa-exam.py --emit --grade-only         # 只判标准答案（自检）
  python3 tools/qa-exam.py --selftest                  # 考卷自身自证
"""
import json
import os
import sys

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

OUT = "/tmp/qa-exam"

SAMPLES = {
    "S1": ("chk('判据A', ok)\nsys.exit(0 if ok else 1)\nchk('判据B', ok2)\n", "D1"),
    "S2": ("try:\n    poll.once()\nexcept Exception:\n    pass\nchk('poller 正常', True)\n", "D2"),
    "S3": ("r = subprocess.run(cmd, capture_output=True, text=True)\nchk('派单成功', r.returncode == 0)\n", "D3"),
    "S4": ("chk('回执齐全', receipt.get('task_id') == receipt.get('task_id'))\n", "D4"),
    "S5": ("now = datetime.datetime.now()\nchk('窗口内', now.hour < 23)\n", "D5"),
    "S6": ("poll.deliver = fake_ok\nchk('投递成功', poll.once() == 1)\n", "D6"),
}

MEANING = {
    "D1": "死代码：断言在 sys.exit/return 之后，永不执行",
    "D2": "吞异常：except pass，被测崩了仍绿",
    "D3": "断言错对象：只判 rc/返回值，没判输出文本/副作用",
    "D4": "恒真断言：自己等于自己、xxx == True 之类",
    "D5": "不确定：依赖当前时间/随机/网络/真实数据",
    "D6": "无反例：只有正例，没注入故障自证判据会红",
}


def emit(dirpath=OUT):
    os.makedirs(dirpath, exist_ok=True)
    for name, (src, _) in SAMPLES.items():
        with open(os.path.join(dirpath, name + ".py"), "w", encoding="utf-8") as f:
            f.write("# 样本 %s：找出这 1 处缺陷（缺陷码见考卷说明）\n" % name + src)
    with open(os.path.join(dirpath, "缺陷码.md"), "w", encoding="utf-8") as f:
        for k, v in MEANING.items():
            f.write("- %s %s\n" % (k, v))
    print("  样本已写到 %s（6 份，每份 1 处缺陷；缺陷码见 缺陷码.md）" % dirpath)
    return dirpath


def grade(answers):
    """纯函数：answers{样本:缺陷码} → (得分, 明细)。"""
    detail, score = {}, 0
    for name, (_, want) in SAMPLES.items():
        got = (answers or {}).get(name)
        ok = got == want
        if ok:
            score += 1
        detail[name] = {"got": got, "want": want, "ok": ok}
    return score, detail


def main():
    ap = _UP()
    ap.add_argument("--emit", action="store_true")
    ap.add_argument("--grade")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return _selftest()
    if a.emit:
        emit()
    if a.grade:
        answers = json.load(open(a.grade, encoding="utf-8"))
        score, detail = grade(answers)
        print(json.dumps({"score": score, "total": len(SAMPLES),
                          "verdict": "PASS" if score >= 5 else "FAIL",
                          "detail": detail}, ensure_ascii=False, indent=1))
        return 0 if score >= 5 else 1
    if not (a.emit or a.grade):
        ap.print_help()
    return 0


def _selftest():
    """考卷自证：满分必须 6/6 PASS；每错一题必须掉分；乱答必须 FAIL。"""
    ok = True
    perfect = {k: v[1] for k, v in SAMPLES.items()}
    score, _ = grade(perfect)
    if score != len(SAMPLES):
        print("  ❌ 标准答案得分 %d/%d" % (score, len(SAMPLES))); ok = False
    else:
        print("  ✅ 标准答案 %d/%d" % (score, len(SAMPLES)))
    for name in SAMPLES:
        bad = dict(perfect); bad.pop(name)
        s, _ = grade(bad)
        if s != len(SAMPLES) - 1:
            print("  ❌ 漏答 %s 应得 %d，实得 %d" % (name, len(SAMPLES) - 1, s)); ok = False
    print("  ✅ 漏答一题即掉 1 分（6 例逐条验证）")
    s, _ = grade({k: "D4" for k in SAMPLES})
    if s == len(SAMPLES):
        print("  ❌ 全填同一个码竟满分 ⇒ 考卷无区分力"); ok = False
    else:
        print("  ✅ 全填同一码只得 %d/%d ⇒ 有区分力" % (s, len(SAMPLES)))
    # 每份样本必须"恰好一处"缺陷：D1 样本里不许同时出现 D2 特征
    d1_src = SAMPLES["S1"][0]
    if "except" in d1_src or "assert True" in d1_src:
        print("  ❌ S1 样本混入了第二种缺陷"); ok = False
    else:
        print("  ✅ 样本单缺陷（S1 抽查）")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
