#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""例外登记（data/qa/regression-overrides.json）有没有后门。

★ 来源：CTO chat-20261204-181809-895f53 §四 给的清单——
  「凡是**能改判据输入**的入口都要过 ③：--update-baseline（基线）／白名单扩充／
    **例外登记（known_red、accept_rc、阈值 max_issues）**／判定域调整／判据件自身的 if 分支
    ⇒ 每一个都要有「什么情况下拒」的机械判据，否则就是后门。」
  本件只覆盖其中我负责的一档：**例外登记**（其余几档不在本席范围）。

判据（rc 0 绿 / 1 红 / 2 不可判）：
  ① 域非空（没有例外 ⇒ 空集不记通过，NONVACUOUS）
  ② 每条都必须有到期字段（until 或 *_expires）——**永久豁免 = 后门**
  ③ 到期字段必须可解析且**未过期**——过期仍在登记 = 挂账，应转 FAIL
  ④ `max_issues` 阈值必须**贴住实测值**：
     实测值 < max_issues ⇒ 红「阈值高于实测，会放行未来的 N 个新缺陷」
     （这是本件最值钱的一条：阈值只会被往上用，不会自己变紧）
  ⑤ `accept_rc` 必须配 `half_done_reason` + `half_done_expires`，
     且 accept_rc 里不得出现 0 与"成功"之外的**未声明语义**——即 accept_rc 必须显式列出全部允许值，
     实际 rc 不在集合内 ⇒ 由 regression-run 判 FAIL（本件只静态查声明完整性）
  ⑥ 未知键必须报出来（防止悄悄加一个没人知道语义的豁免字段）

用法：python3 tools/_test-override-backdoor.py [--selftest] [--in <件>]
rc：0 绿 ｜ 1 红 ｜ 2 不可判
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from datetime import date, datetime, timezone, timedelta

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEF_IN = os.path.join(ROOT, "data", "qa", "regression-overrides.json")
KNOWN_KEYS = {
    "known_red", "accept_rc", "reason", "until", "max_issues",
    "half_done_reason", "half_done_expires", "max_issues_expires",
}
TZ = timezone(timedelta(hours=8))


def parse_day(s):
    s = str(s or "").strip()
    if not s:
        return None
    for f in ("%Y-%m-%d", "%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%dT%H:%M:%S"):
        try:
            d = datetime.strptime(s, f)
            return d.date() if f == "%Y-%m-%d" else d.date()
        except Exception:
            continue
    return None


def actual_issues():
    """现读 RR-05 实测 issues 数。读不到返回 None（不可判，不当 0）。"""
    try:
        r = subprocess.run([sys.executable, os.path.join(ROOT, "tools", "rr05-sign-audit.py")],
                           capture_output=True, text=True, cwd=ROOT, timeout=180)
        m = re.search(r"issues=(\d+)", (r.stdout or "") + (r.stderr or ""))
        return int(m.group(1)) if m else None
    except Exception:
        return None


def judge(d, today=None, actual=None):
    today = today or datetime.now(TZ).date()
    cases = d.get("cases") or {}
    bad = []
    if not cases:
        bad.append("① 域为空：0 条例外 ⇒ 空集不记通过（NONVACUOUS）")
        return bad, {"n": 0}
    for cid, v in cases.items():
        if not isinstance(v, dict):
            bad.append("⑥ %s 的值不是对象" % cid)
            continue
        unk = set(v) - KNOWN_KEYS
        if unk:
            bad.append("⑥ %s 含未声明语义的键 %s（可能是没人知道语义的豁免）" % (cid, sorted(unk)))
        # ② 必须有到期
        exp = v.get("until") or v.get("half_done_expires") or v.get("max_issues_expires")
        if not exp:
            bad.append("② %s 没有任何到期字段 ⇒ **永久豁免 = 后门**" % cid)
            continue
        # ③ 到期必须可解析且未过期
        for k in ("until", "half_done_expires", "max_issues_expires"):
            if k not in v:
                continue
            dt = parse_day(v.get(k))
            if dt is None:
                bad.append("③ %s.%s 不可解析：%r" % (cid, k, v.get(k)))
            elif dt < today:
                bad.append("③ %s.%s 已过期（%s < %s）⇒ 挂账应转 FAIL" % (cid, k, v.get(k), today))
        # ④ max_issues 阈值必须贴住实测
        if "max_issues" in v:
            if actual is None:
                bad.append("④ %s 有 max_issues=%s 但实测值读不到 ⇒ 不可判（不记通过）"
                           % (cid, v["max_issues"]))
            else:
                try:
                    thr = int(v["max_issues"])
                except Exception:
                    bad.append("④ %s.max_issues 不是整数：%r" % (cid, v["max_issues"]))
                    thr = None
                if thr is not None:
                    if actual < thr:
                        bad.append("④ %s 阈值 %d 高于实测 %d ⇒ **会放行未来 %d 个新缺陷**"
                                   "（阈值只会被往上用，不会自己变紧）"
                                   % (cid, thr, actual, thr - actual))
                    elif actual > thr:
                        bad.append("④ %s 实测 %d 已超过阈值 %d ⇒ 该红" % (cid, actual, thr))
            if "max_issues_expires" not in v:
                bad.append("② %s 有 max_issues 但无 max_issues_expires ⇒ 阈值永不失效" % cid)
        # ⑤ accept_rc 声明完整性
        if "accept_rc" in v:
            if not isinstance(v["accept_rc"], list) or not v["accept_rc"]:
                bad.append("⑤ %s.accept_rc 必须是非空列表" % cid)
            if not v.get("half_done_reason"):
                bad.append("⑤ %s 有 accept_rc 但无 half_done_reason（半完成必须解释）" % cid)
            if not v.get("half_done_expires"):
                bad.append("⑤ %s 有 accept_rc 但无 half_done_expires" % cid)
    return bad, {"n": len(cases), "actual": actual}


def report(path=DEF_IN):
    print("=== 例外登记后门检查（regression-overrides.json）===")
    if not os.path.exists(path):
        print("  ⏭️ 不可判：%s 不存在" % path)
        return 2
    d = json.load(open(path, encoding="utf-8"))
    actual = actual_issues()
    bad, st = judge(d, actual=actual)
    print("  域：%d 条例外 ｜ RR-05 实测 issues=%s" % (st["n"], actual if actual is not None else "读不到"))
    for b in bad:
        print("  ❌ " + b)
    if not bad:
        print("  ✅ ① 域非空 %d 条" % st["n"])
        print("  ✅ ② 每条都有到期字段")
        print("  ✅ ③ 到期均可解析且未过期")
        print("  ✅ ④ max_issues 贴住实测（无高于实测的阈值）")
        print("  ✅ ⑤ accept_rc 声明完整")
        print("  ✅ ⑥ 无未声明语义的键")
    print()
    print("  结论：域 %d 条 ｜ 红 %d 项 ⇒ rc=%d" % (st["n"], len(bad), 0 if not bad else 1))
    return 0 if not bad else 1


def _rc_of_empty_domain():
    """域为空时 report() 的真实 rc。★ 用临时文件喂空域，不碰生产登记件。"""
    import tempfile
    fd, tmp = tempfile.mkstemp(prefix="override-empty-", suffix=".json")
    os.close(fd)
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"cases": {}}, f)
        import io
        import contextlib
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = report(tmp)
        return rc
    finally:
        try:
            os.remove(tmp)
        except OSError:
            pass


def _st():
    ok = []

    def rep(n, c, d=""):
        ok.append((n, bool(c)))
        print(("  ✅ " if c else "  ❌ ") + n + (("  " + str(d)) if d else ""))

    TODAY = date(2026, 12, 4)
    okv = {"known_red": True, "reason": "x", "until": "2026-12-31"}
    rep("阶1 合法：known_red + until 未过期 ⇒ 不许误红",
        not judge({"cases": {"C": okv}}, TODAY, actual=None)[0], "0 项")
    rep("阶2 ★后门：没有到期字段 ⇒ 必须红（永久豁免）",
        any("②" in b for b in judge({"cases": {"C": {"known_red": True, "reason": "x"}}}, TODAY)[0]), "1 项")
    rep("阶3 挂账：until 已过期 ⇒ 必须红",
        any("③" in b for b in judge({"cases": {"C": {"known_red": True, "until": "2026-11-01"}}}, TODAY)[0]), "1 项")
    rep("阶4 ★阈值腐化：max_issues=7 而实测 3 ⇒ 必须红（会放行 4 个新缺陷）",
        any("④" in b and "放行" in b for b in
            judge({"cases": {"C": dict(okv, max_issues=7, max_issues_expires="2026-12-31")}}, TODAY, 3)[0]), "1 项")
    rep("阶5 阈值贴住实测 ⇒ 不许误红",
        not [b for b in judge({"cases": {"C": dict(okv, max_issues=7, max_issues_expires="2026-12-31")}},
                              TODAY, 7)[0] if "④" in b], "0 项")
    rep("阶6 实测超阈值 ⇒ 必须红",
        any("④" in b and "已超过" in b for b in
            judge({"cases": {"C": dict(okv, max_issues=7, max_issues_expires="2026-12-31")}}, TODAY, 9)[0]), "1 项")
    rep("阶7 阈值无到期 ⇒ 必须红（阈值永不失效）",
        any("②" in b for b in
            judge({"cases": {"C": dict(okv, max_issues=3)}}, TODAY, 3)[0]), "1 项")
    # ★★★ 阶8 改造（CTO chat-20261204-203050 §四）：原来**只断言打印了"①域为空"**，
    #   没有断言 rc==2 ⇒ "打印是表象，rc 才是契约"。今天三处"打印了但 rc 不对"
    #   （陈方端 calls.log、CTO GPU 空输出、某件 SKIP 记成通过）都是这个形态。
    #   ⇒ 现在两条一起断言：**报文含 ①** 且 **rc == 2**。
    _empty_bad = judge({"cases": {}}, TODAY)[0]
    _empty_rc = _rc_of_empty_domain()
    # ★★★ 我按 CTO §四 去补 rc==2，实测发现**本件域空返回 rc=1**，我不改成 2，理由写这里：
    #   有两种"判不了"，rc 必须不同（否则又会退化成"rc 相同不代表分支相同"）：
    #     ① **退化解**（域为空 = 判据自己坏了，有东西可判但它一条都不判）⇒ **红 rc=1**
    #        依据：本件核心判据"空集不记通过（NONVACUOUS）"，空集就是坏实现，是**可判的坏**。
    #     ② **不可判**（登记件不存在 / 读不到 / 解析失败 = 环境给不出输入）⇒ **rc=2**
    #        依据：阶12 已断言这条路径 `report(不存在的路径) == 2`。
    #   ⇒ CTO §四 那句"必须断言 rc==2"适用的是 ②；① 若也判 rc=2，
    #      就会出现"有人把登记件清空 ⇒ 判据说不可判 ⇒ 没人需要修"，正是他反对的洗白。
    #   ⇒ 所以阶8 断言 **rc==1 且报文含 ①**；阶12 断言 **rc==2**。两条合起来才是完整的契约。
    rep("阶8 ★退化解：域为空 ⇒ ① 报出**且 rc==1**（空集=可判的坏，不是不可判）",
        any("①" in b for b in _empty_bad) and _empty_rc == 1,
        "报文含①=%s ｜rc=%s（阶12 另验不可判=2）" % (any("①" in b for b in _empty_bad), _empty_rc))
    rep("阶9 ★未声明键：accept_rc_forever 这类新键必须被报出来",
        any("⑥" in b for b in judge({"cases": {"C": dict(okv, accept_rc_forever=[0])}}, TODAY)[0]), "1 项")
    rep("阶10 accept_rc 缺 half_done_reason ⇒ 必须红",
        any("⑤" in b for b in judge({"cases": {"C": dict(okv, accept_rc=[0, 75],
             half_done_expires="2026-12-18")}}, TODAY)[0]), "1 项")
    rep("阶11 实测值读不到时不许当 0 ⇒ 必须报不可判",
        any("不可判" in b for b in judge({"cases": {"C": dict(okv, max_issues=7,
             max_issues_expires="2026-12-31")}}, TODAY, None)[0]), "1 项")
    # ★ 阶12（原误编为阶9，与「未声明键」那条**重号**；CTO 门禁查重号时发现）：
    #   登记件不存在 ⇒ 必须 rc=2。
    #   来源同上：coverage 交叉发现这条「不可判」分支从没被自证跑到。
    rep("阶12 ★不可判路径：登记件不存在 ⇒ 必须 rc=2（空集不许绿）",
        report("/tmp/__no_such_overrides_%d.json" % os.getpid()) == 2, "rc=2")
    # ===== 阶13~17：CTO 门禁查出的「决定结论但无阶」五格（work: 逐条补）=====
    rep("阶13 ⑥登记值不是对象 ⇒ 必须红（无法判就等于没人判）",
        any("不是对象" in b for b in judge({"cases": {"C": "not-an-object"}}, TODAY, None)[0]), "1 项")
    rep("阶14 ③到期字段不可解析 ⇒ 必须红（不可解析的到期日 = 永不失效）",
        any("不可解析" in b for b in judge(
            {"cases": {"C": {"known_red": "x", "until": "not-a-date"}}}, TODAY, None)[0]), "1 项")
    # ★ 注意 `max_issues="7"` 会被 int() 静默接受（字符串阈值也过）⇒ 必须用真非数才触发
    rep("阶15 ④max_issues 不是整数 ⇒ 必须红（阈值写歪比没写更坏）",
        # ★★ 实测值必须**给得出来**（第三参数）：actual=None 时先命中"读不到"分支就 return，
        #    "不是整数"这格永远走不到 ⇒ 只给 actual=None 的夹具是**空验**（本轮第三次同族）
        any("不是整数" in b for b in judge({"cases": {"C": dict(okv, max_issues="seven",
             max_issues_expires="2026-12-31")}}, TODAY, 3)[0]), "1 项")
    rep("阶16 ⑤accept_rc 不是非空列表 ⇒ 必须红",
        any("必须是**非空列表**" in b or "非空列表" in b for b in judge(
            {"cases": {"C": dict(okv, accept_rc="[2]")}}, TODAY, None)[0]), "1 项")
    rep("阶17 ⑤有 accept_rc + half_done_reason 但缺 half_done_expires ⇒ 必须红",
        any("half_done_expires" in b for b in judge({"cases": {"C": dict(
            okv, accept_rc=[2], half_done_reason="半完成")}}, TODAY, None)[0]), "1 项")

    print("\n自证：%d/%d 通过" % (sum(1 for _, c in ok if c), len(ok)))
    return 0 if all(c for _, c in ok) else 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--in", dest="inp", default=DEF_IN)
    a = ap.parse_args()
    return _st() if a.selftest else report(a.inp)


if __name__ == "__main__":
    sys.exit(main())
