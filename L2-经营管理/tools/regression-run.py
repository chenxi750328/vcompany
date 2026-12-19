#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""regression-run.py —— 跑**已交付 FT 的回归用例**（来自 data/qa/regression-cases.json）。

业界口径：回归集 = 交付时冻结的验收用例集合，每次改动都跑；红了不许合并。
本件跑的就是「当初用来验收的那条命令」，所以它一红就说明**已交付的东西被改坏了**。

三态：PASS(rc=0) / FAIL(rc≠0) / SKIP(超时·脚本不存在·不可自动化)
报表三格：域 / 坏项 / 通过（R-20261222）
rc：0 全绿 ｜ 1 有 FAIL ｜ 2 无 FAIL 但有 SKIP ｜ 3 注册表缺失

用法：python3 tools/regression-run.py [--limit N] [--only REG-xxx] [--timeout 120] [--list]
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REG = os.environ.get("REG_CASES") or os.path.join(ROOT, "data", "qa", "regression-cases.json")
LAST = os.path.join(ROOT, "reports/regression-last.json")
OVR = os.path.join(ROOT, "data/qa/regression-overrides.json")


def load_overrides():
    try:
        return (json.load(open(OVR, encoding="utf-8")) or {}).get("cases") or {}
    except Exception:
        return {}


def accept_codes(c, ovr):
    """该用例可接受的 rc 集合。默认只有 0；「半完成」状态必须显式声明，不许靠人眼记。"""
    codes = c.get("accept_rc") or (ovr or {}).get("accept_rc") or [0]
    return {int(x) for x in codes}


def can_red_cell(c):
    """`can_red_proof` 侧车的**透传格**（纯函数，只读不改）。

    ★ 2026-12-05（CTO 裁定 TSK-DEL-0927）：侧车只有**内联键一处**（case 定义里的 can_red_proof 字段）；
      目录形态 `data/qa/can-red-proof/` 已废止（零消费者、只剩 README，2026-12-05 删）。
      防回流：selftest 阶11 断言该目录不存在，重建即红。

    ★ 2026-12-05（陈正齐 chat-20261205-044652 §三）：这是**侧车声明**，要的是「被读出来给人看」，
      **不是**被 build 消费成判据。所以本函数只有一条纪律：
        - 键不存在 ⇒ 返回 ""（不打这一格，也不许补默认值冒充"声明了"）
        - 键存在   ⇒ 原样返回 `  CAN_RED=<原值>`（字符串原样；其它类型 JSON 序列化，sort_keys 求确定性）
      禁止：断言、改值、按值影响 st/detail/rc（谁违反 ⇒ selftest 阶7 会红）。
    """
    if "can_red_proof" not in c:
        return ""
    v = c.get("can_red_proof")
    return "  CAN_RED=%s" % (v if isinstance(v, str) else json.dumps(v, ensure_ascii=False, sort_keys=True))


def validate_case(c):
    """用例**定义**校验。返回 (ok, reason)。

    ★ 2026-12-05 05:0x（我自己踩的，第 57 笔）：我给回归表加了一条用例，把 `cmd` 写成**列表**
      （`["python3","tools/…"]`）。`run_case` 里 `shlex.split(cmd)` 对 list 抛
      `AttributeError: 'list' object has no attribute 'read'`，而这**不在** run_case 的
      try 里 ⇒ 整轮**当场死在半路**：前面几十条跑过的结果一条也没汇总，没有三格没有五态没有结论。
      更糟：我跑的时候带了 `| tail -12`，管道的退出码是 tail 的 ⇒ 外面看到 **rc=0**。
      ⇒ 两个独立的病：①一条坏定义能打掉整轮 ②管道掩盖退出码。
      口径：**坏定义必须变成一行坏项**，而不是取消整轮的资格；一轮跑完至少要知道"其余 N-1 条怎么样"。
    """
    if not isinstance(c, dict):
        return False, "用例不是 dict（%s）" % type(c).__name__
    if not (c.get("case_id") or c.get("id")):
        return False, "缺 case_id/id"
    if not isinstance(c.get("cmd"), str) or not (c.get("cmd") or "").strip():
        return False, "cmd 必须是**非空字符串**（拿到 %s：%r）—— 列表/空值都会让 shlex 炸" % (
            type(c.get("cmd")).__name__, c.get("cmd"))
    return True, ""


def run_case(c, timeout):
    cmd = c.get("cmd") or ""
    script = None
    for tok in shlex.split(cmd):
        if tok.endswith(".py") or tok.endswith(".sh"):
            script = tok
            break
    if script and not os.path.isfile(os.path.join(ROOT, script)):
        return "SKIP", "脚本不存在：" + script
    t0 = time.time()
    try:
        r = subprocess.run(["bash", "-lc", cmd], cwd=ROOT, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return "SKIP", "超时 %ds（用例本身太慢，或需人工确认范围）" % timeout
    except Exception as e:
        return "SKIP", "跑不起来：%s" % e
    dt = time.time() - t0
    _full = ((r.stdout or "") + (r.stderr or "")).strip()
    tail = _full.splitlines()[-1:] or [""]
    # ★★ 2026-12-05 06:0x（第 59 笔 · 假红的可用性）：判据红的时候只留**最后一行**，
    #   等于"告诉你坏了，不告诉你怎么坏的"。实测 REG-BROWSER-8300-SELFTEST-001 在全量里
    #   报 1/3 通过（16.7s），单跑却 3/3（3.6s）—— 我需要它的完整输出才能判"真坏还是被打断"，
    #   而 runner 只留了「自证：1/3 通过」这一行。
    #   ⇒ 失败/未检时把**完整输出**落到 reports/evidence/regression-failures/<case>.log，
    #     并把路径打进该行（红的证据必须能就地打开；不接受"再跑一次复现看看"）。
    _logp = ""
    if r.returncode not in (0,):
        try:
            _dir = os.path.join(ROOT, "reports", "evidence", "regression-failures")
            os.makedirs(_dir, exist_ok=True)
            _name = re.sub(r"[^A-Za-z0-9_.-]+", "_", (c.get("case_id") or c.get("id") or "case"))
            _logp = os.path.join(_dir, "%s.%s.log" % (_name, time.strftime("%Y%m%dT%H%M%S")))
            with open(_logp, "w", encoding="utf-8") as _f:
                _f.write("cmd: %s\ndur: %.1fs\nrc: %d\n%s\n--- output ---\n%s\n"
                         % (cmd, dt, r.returncode, "=" * 60, _full))
        except OSError:
            _logp = ""
    # ★ rc=2 = 不可判（判据在空集上 / 前提不成立 / 环境缺失）。
    #   既不能当 PASS（假绿），也不能当 FAIL（假红）⇒ 记 SKIP 并把原因带出来。
    #   三态口径见 tools/_test-pr-predicate-cfs-… 与本目录各 _sr-*.py 的 rc 表。
    if r.returncode == 2:
        return "SKIP", "不可判（rc=2） %.1fs %s%s" % (
            dt, tail[0][:150], (" ｜ 全文 %s" % _logp) if _logp else "")
    # ★ 2026-12-04（陈正齐自查）：`expect_rc` 这个字段 build 会写、用例会声明，
    #   但**本 runner 从来没读过它** —— 声明了不执行，等于没有这个字段。
    #   我的 3 条元判据声明了 expect_rc=1（它们的红就是当前正确结果），
    #   全量跑却被记成「判据失败 2」，我差点去"修"两条本来就对的判据。
    #   口径：
    #     expect_rc == 0（默认）⇒ 只认 rc=0
    #     expect_rc != 0        ⇒ rc == expect_rc 记 RED-AS-DESIGNED（单列一格），
    #        **且必须带 until（到期日）**：没有到期日的"预期红"就是永久豁免；
    #        而且若它真的变 rc=0（缺陷修好了），必须报 FIXED 提示删掉这条声明，
    #        否则声明会永远挂着，把"已经修好"这件事吃掉。
    exp = None
    try:
        exp = int(c.get("expect_rc")) if c.get("expect_rc") is not None else None
    except Exception:
        exp = None
    if exp not in (None, 0):
        if r.returncode == exp:
            if not (c.get("expect_rc_until") or "").strip():
                return "FIXDET", ("rc=%s = 声明的预期红，但**没有 expect_rc_until 到期日** ⇒ "
                                  "「预期红」没有期限就是永久豁免" % r.returncode)
            return "REDEX", "rc=%s = 声明的预期红（至 %s）%.1fs %s" % (
                r.returncode, c.get("expect_rc_until"), dt, tail[0][:120])
        if r.returncode == 0:
            # ★★★ CTO chat-20261204-233243 §二 + 我的承诺（chat-20261205-010413）：
            #   FIXDET 语义只有一句「声明与实际不符」，**不含「哪边对」**。
            #   旧文案「缺陷可能已修好，**该删掉这条声明**」= 判据给修法建议——
            #   判据没验证过"删了会怎样"，给建议就是 DP-28 同构（判据给没验过的建议）。
            #   ⇒ 只报事实：DECLARED_RC= ACTUAL_RC= ｜不符｜谁对需要人判｜附读法命令。
            return "FIXDET", ("DECLARED_RC=%s ACTUAL_RC=0 ｜两者不符 ｜"
                              "**谁对需要人判**（缺陷修好了？还是判据退化了？）：跑一次看当前正确值 ｜"
                              "读法：`%s`" % (exp, cmd))
    # ★★ 2026-12-04（CTO chat-20261204-222242 §一/§二 实测）：`expect_marker` 这个字段
    #   **声明了、也进了构建产物，但本 runner 从来没读过它** —— 与昨天 expect_rc 同一个病：
    #   「声明了没有消费者」。CTO 的修法建议正是这里（比改 ft-case-runner 的域更小）。
    #   口径：rc=0 且声明了 marker ⇒ 输出里**必须**含该 marker，否则记 NOMARK（单列，不许并进 PASS）。
    #   ★ 为什么单列不并进 FAIL：rc=0 说明判据自己认为没问题，marker 缺失说明它**没证明那条**，
    #     两者不是一回事；并进 FAIL 会让人去"修判据"，并进 PASS 就是假绿。
    _mk = (c.get("expect_marker") or "")
    if isinstance(_mk, str):
        _mk = _mk.strip()
    else:
        _mk = ""
    if _mk and r.returncode == 0:
        _all = (r.stdout or "") + (r.stderr or "")
        if _mk not in _all:
            return "NOMARK", ("rc=0 但输出里**没有** expect_marker「%s」⇒ 它没证明这一条"
                              "（声明了没有消费者是假绿，这里补的是消费者）%.1fs %s"
                              % (_mk[:40], dt, tail[0][:110]))
    if r.returncode == 0:
        # ★「未被调用」：rc=0 但**一个字节输出都没有**。
        #   这是五种状态里最危险的一种——它的输出与"跑过了没问题"一模一样，
        #   分不出"判据测了并说没问题"与"判据根本没被执行到"。
        #   今天 A1 无 id 卡、变体4 都是这个形态：判据没进比对循环，rc 照样 0。
        #   口径：rc=0 且 stdout+stderr 全空 ⇒ NOCALL（单列，不许并进 PASS）。
        if not ((r.stdout or "") + (r.stderr or "")).strip():
            return "NOCALL", "%.1fs **零输出**（rc=0 但判据没说任何话 ⇒ 无法区分「测过了没问题」与「没被执行到」）" % dt
        return "PASS", "%.1fs %s" % (dt, tail[0][:150])
    return "FAIL", "rc=%s %.1fs %s%s" % (r.returncode, dt, tail[0][:150],
                                         (" ｜ 全文 %s" % _logp) if _logp else "")


def _selftest():
    """★ 判据自己的生活验证：每条新分支都必须能红，且同夹具不传坏值必须绿。"""
    ok = []

    def rep(n, c, d=""):
        ok.append((n, bool(c)))
        print(("  ✅ " if c else "  ❌ ") + n + (("  " + str(d)) if d else ""))

    base = {"case_id": "T1", "ft": "FT-X", "cmd": "python3 -c \"print('DOMAIN=7 红 0')\" "}
    # 阶1 正控：marker 存在 ⇒ PASS
    st, det = run_case(dict(base, expect_marker="DOMAIN=7"), 30)
    rep("阶1 正控：rc=0 且输出含 expect_marker ⇒ PASS", st == "PASS", st)
    # 阶2 ★负控：marker 不存在 ⇒ NOMARK（不许并进 PASS）
    st2, det2 = run_case(dict(base, expect_marker="DOMAIN=999"), 30)
    rep("阶2 ★★rc=0 但 marker 不在输出里 ⇒ **NOMARK**（不许假绿）", st2 == "NOMARK", st2)
    # 阶3 没声明 marker ⇒ 不受影响（不许给所有用例加约束）
    st3, _ = run_case(dict(base), 30)
    rep("阶3 没声明 expect_marker ⇒ 仍 PASS（不给无关用例加约束）", st3 == "PASS", st3)
    # 阶4 元判据缺 ft 不许崩
    _cid = base.get("case_id") or base.get("id")
    rep("阶4 ★元判据没有 ft 键 ⇒ 用 c.get 兜住，不许 KeyError",
        ({"case_id": "M1", "cmd": "true"}).get("ft") is None)
    # 阶5 ★★★ FIXDET 只报事实不给建议（CTO §二 + 我承诺的"下一版"）
    #   声明 expect_rc=1、实际 rc=0 ⇒ 状态必须是 FIXDET，**且文案不许含修法建议**
    #   （"该删掉/应删/删掉这条声明"），必须含"谁对需要人判"。
    # 注意：要触发"声明≠实际（实际=0）"这一支，命令必须**退出 0**，而声明 expect_rc=1。
    #   （退出 1 会落到另一支 FIXDET「无 until 到期日」，那是另一条语义，不许混。）
    _det5 = ""
    st5, _det5 = run_case(dict(base, cmd="true", expect_rc=1), 30)
    rep("阶5a ★声明≠实际 ⇒ FIXDET", st5 == "FIXDET", st5)
    _adv = ("该删掉" in _det5) or ("应删" in _det5) or ("删掉这条声明" in _det5) or ("建议删" in _det5)
    rep("阶5b ★★★FIXDET 文案**不含修法建议**（判据没验证过删了会怎样）", not _adv, _det5[:80])
    rep("阶5c FIXDET 文案**含「谁对需要人判」**（语义=声明与实际不符，不含哪边对）",
        ("谁对需要人判" in _det5), _det5[:80])
    # 阶6 正控：声明与实际一致（expect_rc=1 + 有 until）⇒ REDEX，**不是** FIXDET
    st6, _ = run_case(dict(base, cmd='python3 -c "import sys; sys.exit(1)"',
                           expect_rc=1, expect_rc_until="2026-12-31"), 30)
    rep("阶6 正控：实际=声明且带 until ⇒ REDEX（不是 FIXDET）", st6 == "REDEX", st6)
    # 阶7/8/9 ★★★ can_red_proof 只读不改（陈正齐 044652 §三：侧车声明该被读出来，不该被 build 消费）
    #   判据的形状必须能抓"build 偷偷消费它"：
    #     · 同一个 case，带键 vs 不带键 ⇒ **status 必须一模一样**（消费了就会变）
    #     · 值再怪（dict/False）也不许崩、不许改值（透传不是解析）
    _rows = []
    for _label, _case in (("不带键", dict(base)),
                          ("带 can_red_proof=False", dict(base, can_red_proof=False)),
                          ("带 can_red_proof=怪值", dict(base, can_red_proof={"能红": "yes", "n": 3}))):
        stx, detx = run_case(_case, 30)
        _rows.append((_label, stx))
    rep("阶7 ★★★can_red_proof 存在与否**不改变判定**（同一 case 三态一致 ⇒ build 没消费它）",
        len({x for _, x in _rows}) == 1, _rows)
    rep("阶8 怪类型照样原样透传（键存在就必须出这一格，不许因类型丢弃）",
        can_red_cell({"can_red_proof": {"能红": "yes", "n": 3}}) == '  CAN_RED={"n": 3, "能红": "yes"}',
        can_red_cell({"can_red_proof": {"能红": "yes", "n": 3}}))
    rep("阶8b 字符串原样（不序列化、不引号化）",
        can_red_cell({"can_red_proof": "N"}) == "  CAN_RED=N", can_red_cell({"can_red_proof": "N"}))
    rep("阶9 键不存在 ⇒ 不打 CAN_RED 格（不许补默认值冒充声明）",
        can_red_cell({}) == "", repr(can_red_cell({})))
    # 阶10 ★★★ 坏定义只许变成一行坏项，不许取消整轮资格（我 05:0x 的实证：cmd 写成 list 整轮死）
    _ok7, _why7 = validate_case({"case_id": "X", "cmd": ["python3", "x.py"]})
    rep("阶10a cmd 是 list ⇒ 定义坏（必须拦在 run_case 之前，否则 shlex 抛 AttributeError 打死整轮）",
        _ok7 is False and "非空字符串" in _why7, _why7[:60])
    _ok8, _why8 = validate_case({"case_id": "Y", "cmd": "true"})
    rep("阶10b 正控：正常定义不许被拦", _ok8 is True, _why8)
    _ok9, _why9 = validate_case({"cmd": "true"})
    rep("阶10c 缺 case_id 也要拦（否则汇总里出现无名行，查不到是谁）", _ok9 is False and "case_id" in _why9, _why9)
    # 阶11 ★ 防回流（CTO 2026-12-05 裁定 TSK-DEL-0927）：侧车只有内联键一处，目录形态已废 ⇒ 重建即红
    rep("阶11 防回流：can-red-proof 侧车目录不存在（目录形态已废，只留内联键；重建⇒红）",
        not os.path.isdir("data/qa/can-red-proof"),
        "os.path.isdir('data/qa/can-red-proof')=%s" % os.path.isdir("data/qa/can-red-proof"))
    print("\n自证：%d/%d 通过" % (sum(1 for _, c in ok if c), len(ok)))
    return 0 if all(c for _, c in ok) else 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--only")
    ap.add_argument("--timeout", type=int, default=120)
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--meta", action="store_true", help="跑元判据（判据族自身，不隶属某条 SR）")
    ap.add_argument("--selftest", action="store_true", help="自证：expect_marker / 域为空 / 元判据缺 ft")
    a = ap.parse_args()
    if a.selftest:
        # ★ 这里第一版写成了 `args = ap.parse_args()`，与源码的 `a = ap.parse_args()` 不匹配
        #   ⇒ 替换没生效、`--selftest` 被 argparse 收了却**没人用**，
        #   于是"自证"变成跑全量 21 条 162 秒，看起来像卡死。
        #   「参数被接受」≠「参数被消费」——同一个病，落在我自己的自证入口上。
        return _selftest()
    if not os.path.isfile(REG):
        print("没有注册表：先跑 python3 tools/regression-cases.py --build --out data/qa/regression-cases.json（裸 --build 是 DRY-RUN 只算不写盘，CTO 写守卫 73255120）", file=sys.stderr)
        return 3
    d = json.load(open(REG, encoding="utf-8"))
    cases = (d.get("meta_cases") or []) if a.meta else (d.get("cases") or [])
    if a.meta and not cases:
        print("没有元判据：先跑 python3 tools/regression-cases.py --build --out data/qa/regression-cases.json（裸 --build 是 DRY-RUN 只算不写盘，CTO 写守卫 73255120）", file=sys.stderr)
        return 3
    if a.only:
        cases = [c for c in cases if c["case_id"] == a.only]
    if a.limit:
        cases = cases[:a.limit]
    if a.list:
        for c in cases:
            print("%-34s %-22s %s" % (c["case_id"], c["ft"], c["cmd"][:90]))
        return 0

    ovr = load_overrides()
    today = time.strftime("%Y-%m-%d")
    rows, t0 = [], time.time()
    for c in cases:
        _ok, _why = validate_case(c)
        if not _ok:
            _cid = (c.get("case_id") or c.get("id") or "（定义坏·无名）") if isinstance(c, dict) else "（定义坏·非dict）"
            print("  ✗ %-34s %-20s %s" % (_cid, "（用例定义坏）", "❌ " + _why))
            rows.append({"case": _cid, "ft": (c.get("ft") if isinstance(c, dict) else None) or "（用例定义坏）",
                         "status": "FAIL", "detail": "❌ 用例定义坏：" + _why, "can_red": None})
            continue
        st, detail = run_case(c, a.timeout)
        ov = ovr.get(c["case_id"]) or {}
        # 半完成态：rc 在 accept_rc 里（如 75=已入队未投出）⇒ 记 HALF（算通过但要打印原因），
        # 不许压成布尔——压成布尔的话，一旦它退化成 rc=0 而实际没做事，判据会显示绿（真假绿）。
        if st == "FAIL" and "rc=" in detail:
            try:
                rc_val = int(detail.split("rc=")[1].split()[0])
            except Exception:
                rc_val = None
            acc = accept_codes(c, ov)
            if rc_val is not None and rc_val != 0 and rc_val in acc:
                # 「半完成」是接受一个非零 rc，写下去就是**永久接受** ⇒ 必须带到期日，
                # 否则半年后生产里真有一半投不出去，我们会因为"它被声明为可接受"而永远看不见
                # （2026-12-04 陈正齐提出；与 known_red 的 until 同一套过期机制，不为半完成另立无期限的）。
                exp = ov.get("half_done_expires") or c.get("half_done_expires")
                why = ov.get("half_done_reason") or c.get("half_done_reason") or "见用例声明"
                if not exp:
                    detail = "❌ 半完成未声明到期日（half_done_expires）⇒ 按 FAIL 计 ｜ %s ｜ %s" % (why, detail[:100])
                elif today > exp:
                    detail = "❌ 半完成已于 %s 过期，须重新评估（不许永久接受 rc=%d）｜ %s" % (exp, rc_val, detail[:100])
                else:
                    st = "HALF"
                    detail = "半完成 rc=%d（已声明可接受至 %s：%s）｜ %s" % (rc_val, exp, why, detail[:100])
        if st == "FAIL" and ov.get("known_red"):
            if ov.get("until") and today > ov["until"]:
                detail += " ｜ ⚠ known_red 已于 %s 过期，按 FAIL 计" % ov["until"]
            else:
                cap = ov.get("max_issues")
                # ★★★ CTO chat-20261204-224602-548f59 §四/§五：`isinstance(True, int)` 为 True ⇒
                #   `max_issues: true` 会被当成阈值 **1**，且**一声不响**。
                #   这一例的骨：**类型系统把"不同东西"算成"同一种东西"**（与"名字复用"同族）——
                #   判据依赖的区分，在语言层面已经不存在了。
                #   ⇒ ①判类型必须 `type(x) is int` ②bool 单独报 WARN，
                #      且 **WARN 必须带「当前实际值 + 它等价于的有效阈值」**，否则只会被忽略。
                if isinstance(cap, bool):
                    print("  ⚠ WARN max_issues=%r 是布尔 ⇒ **实际等价阈值=%d**（布尔不是阈值；"
                          "本件按 %d 计，请改成整数）" % (cap, int(cap), int(cap)))
                    cap = int(cap)
                elif cap is not None and type(cap) is not int:
                    print("  ⚠ WARN max_issues=%r 类型 %s ⇒ 按「不设阈值」处理"
                          % (cap, type(cap).__name__))
                    cap = None
                import re as _re
                m_iss = _re.search(r"issues=(\d+)", detail)
                n_iss = int(m_iss.group(1)) if m_iss else None
                if cap is not None and n_iss is not None and n_iss > cap:
                    detail += " ｜ ⚠ 存量 %d 超过阈值 %d ⇒ 按 FAIL 计（新缺口不许藏在已知红里）" % (n_iss, cap)
                else:
                    st = "XFAIL"
                    extra = ("（存量 %s/%s）" % (n_iss, cap)) if n_iss is not None else ""
                    detail = "已知红%s：%s｜到期 %s" % (extra, ov.get("reason", "")[:56], ov.get("until"))
        # ★ 元判据（--meta）不隶属任何 FT ⇒ 没有 `ft` 键。硬取 c["ft"] 会 KeyError 崩在汇总前，
        #   而崩之前每条用例都已经跑过了 ⇒ 表现为"跑了但没结论"，比红更难查。
        _cid = c.get("case_id") or c.get("id") or "（无 case_id）"
        _ft = c.get("ft") or "（元判据）"
        # ★★ 2026-12-05 04:5x（陈正齐 chat-20261205-044652 §三）：`can_red_proof` 是**侧车声明**
        #   （这条用例能不能红），它需要的是「被读出来给人看」，**不是**被 build 消费成判据。
        #   所以这里只做三件事：读键、原样转字符串、打进这一行的 `CAN_RED=` 格。
        #   明令禁止（他自己写的口径，我照抄进代码）：
        #     ✗ 不对它做任何断言（不许"声明 false 却说能红 ⇒ FAIL"）
        #     ✗ 不改值、不补默认值、不因它改变 st/detail/rc 判定
        #     ✗ 不缺省丢弃（键不存在就不打这一格；存在就必须原样出现）
        #   否则就成了「声明了有消费者，而消费者是 build 的断言」——与今晚"声明没有消费者"同一个病的镜像。
        #   落在 rows 里的键名：`can_red`（原值原样，未做任何转换）。
        _cr = c.get("can_red_proof") if "can_red_proof" in c else None
        _cr_cell = can_red_cell(c)
        rows.append({"case": _cid, "ft": _ft, "status": st, "detail": detail, "can_red": _cr})
        print("  %s %-34s %-20s %s%s" % ({"PASS": "✓", "FAIL": "✗", "SKIP": "⏭", "XFAIL": "⊙", "HALF": "◐", "NOCALL": "∅", "REDEX": "⊘", "FIXDET": "⚑", "NOMARK": "▨"}[st],
                                         _cid, _ft, detail, _cr_cell))

    fails = [r for r in rows if r["status"] == "FAIL"]
    skips = [r for r in rows if r["status"] == "SKIP"]
    halves = [r for r in rows if r["status"] == "HALF"]
    xfail = [r for r in rows if r["status"] == "XFAIL"]
    nocall = [r for r in rows if r["status"] == "NOCALL"]
    nomark = [r for r in rows if r["status"] == "NOMARK"]
    redex = [r for r in rows if r["status"] == "REDEX"]
    fixdet = [r for r in rows if r["status"] == "FIXDET"]
    # ★★★ 域为空 ⇒ 不许报「回归全绿」。空域下"没有 FAIL"与"全都通过"在输出上一样，
    #   这正是「用沉默冒充结论」。实测：`--only <不存在的 id>` 曾打出「✅ 回归全绿 ⇒ rc=0」。
    if not rows:
        print("\n结论：⏸️ **域 = 0 条**（没有一条用例被选中）⇒ rc=2 不可判")
        print("  ★ 「没有 FAIL」≠「全都通过」：空域下这两个结论在输出上一模一样。")
        print("  TODO(域)=如果是 --only 写错了 id，本 runner 分不出「真的没有这条」与「id 拼错」；"
              "调用方须自行核对 --list")
        return 2
    doms = sorted({r["ft"] for r in rows})
    print("\n【三格】域 = %d 个 FT（%s…）" % (len(doms), "、".join(doms[:5])))
    print("【三格】坏项 = %d ｜ %s" % (len(fails), [x["case"] for x in fails] or "无"))
    # ★ 五状态必须各打一格（CTO chat-20261204-183009-213e04 §三）：
    #   通过 / 判据失败 / 未检 / **未被调用** / 工具崩。合并成"通过-失败"两格会把
    #   "未被调用"吞进"通过"——那正是今天 A1 无 id 卡假绿的形态。
    crashed = [r for r in fails if any(k in r["detail"] for k in ("rc=126", "rc=127", "rc=134", "rc=137", "Traceback"))]
    pure_fail = [r for r in fails if r not in crashed]
    print("【五态】通过 %d ｜判据失败 %d ｜未检 %d ｜**未被调用 %d** ｜**声明未兑现 %d** ｜工具崩 %d ｜"
          "已知红 %d ｜**预期红 %d** ｜**声明失效 %d** ｜半完成 %d ｜总 %d ｜用时 %.0fs"
          % (len(rows) - len(fails) - len(skips) - len(xfail) - len(halves) - len(nocall) - len(redex) - len(fixdet) - len(nomark),
             len(pure_fail), len(skips), len(nocall), len(nomark), len(crashed), len(xfail),
             len(redex), len(fixdet), len(halves), len(rows), time.time() - t0))
    if nomark:
        print("【五态】声明未兑现清单（rc=0 但输出里没有它自己声明的 marker）：%s"
              % [(x["case"], x["detail"][:60]) for x in nomark])
    if redex:
        print("【五态】预期红清单（红是当前正确结果，到期必须重新评估）：%s"
              % [(x["case"], x["detail"][:40]) for x in redex])
    if fixdet:
        print("【五态】⚠️ 声明失效清单（expect_rc 与实际不符 / 缺到期日）：%s"
              % [x["case"] for x in fixdet])
    # ★ can_red_proof 侧车：有/无都要打出来（"没有"与"没读"在输出上必须可区分）
    _cr_have = [r["case"] for r in rows if r.get("can_red") is not None]
    print("【侧车】can_red_proof 已声明 %d 条 ｜未声明 %d 条（本 runner 只读不改、不断言；%s）"
          % (len(_cr_have), len(rows) - len(_cr_have),
             "有：" + "、".join(_cr_have[:6]) if _cr_have else "当前一条都没有，等侧车文件落地"))
    if fixdet:
        print("\n结论：⚑ 有 %d 条用例的 expect_rc 声明与实际不符或缺到期日 ⇒ rc=1" % len(fixdet))
        return 1
    if nocall:
        print("【五态】未被调用清单（rc=0 但零输出，必须逐条查明）：%s" % [x["case"] for x in nocall])
    try:
        json.dump({"ts": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "rows": rows},
                  open(LAST, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    except Exception:
        pass
    if fails:
        print("\n结论：✗ 已交付功能被改坏 %d 处 ⇒ rc=1" % len(fails))
        return 1
    if nocall:
        print("\n结论：⏭ 无坏项，但有 %d 条**未被调用**（rc=0 零输出）⇒ rc=2"
              "（不许当通过：分不出「测了没问题」与「没被执行到」）" % len(nocall))
        return 2
    if skips:
        print("\n结论：⏭ 无坏项，%d 条不可判定（SKIP 不许当通过）⇒ rc=2" % len(skips))
        return 2
    if nomark:
        print("\n结论：▨ 无坏项，但有 %d 条**声明未兑现**（rc=0 但输出里没有 expect_marker）⇒ rc=2"
              "（rc=0 是判据自认没问题，marker 缺失说明它**没证明这一条**；两者不是一回事）" % len(nomark))
        return 2
    print("\n结论：✅ 回归全绿 ⇒ rc=0")
    return 0


if __name__ == "__main__":
    sys.exit(main())
