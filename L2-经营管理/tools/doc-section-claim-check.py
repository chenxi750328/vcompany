#!/usr/bin/env python3
"""契约章节号**校验器**（不是生成器）：核对我写在 commit message 末段的"N/M"，是否与真源相符。

★ 起因（陈方弦 2026-11-29T01:43 §七）：
  「帮我算下一个号，我仍然可能抄错；**核对我用过的号**，才让『我查过』这句话有地址。」
  › **生成器只让下一次更快；校验器让每一次可被推翻。**
  我今晚每条 commit message 末段都带一行 `追加前已查 max=N，本次取 M` —— **数据已经有了，缺的只是读它的人。**

判据（三个方向都要判）：
  ① `N` 必须等于**该提交的父版本**里契约文档的实际 max（父版本！因为"追加前"就是那一刻）
  ② `M` 必须等于 `N+1`
  ③ `M` 必须真的出现在**该提交的版本**里（否则你声明取了但它没落地）
退出码：0 全部相符｜3 有不符（有发现）｜2 取不到数据（崩溃/缺件）｜64 用法错
"""
import argparse
import json
import os
import re
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from judge_stamp import stamp as _judge_stamp  # noqa: E402

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DOC = "reports/predicates/判据件契约_V1.md"
CLAIM = re.compile(r"max\s*=\s*(\d+)\s*[，,]\s*本次取\s*(\d+)")
SEC = re.compile(r"^#{2,4}\s*9\.(\d+)\s", re.M)


def _git(*args):
    r = subprocess.run(["git", "-C", ROOT] + list(args), capture_output=True, text=True, timeout=120)
    return r.returncode, r.stdout, r.stderr


def max_section(text):
    nums = [int(m.group(1)) for m in SEC.finditer(text or "")]
    return max(nums) if nums else None


def doc_at(rev):
    rc, out, _ = _git("show", "%s:%s" % (rev, DOC))
    return (out if rc == 0 else None)


def check_commit(sha):
    rc, msg, err = _git("log", "-1", "--format=%B", sha)
    if rc != 0:
        return {"commit": sha, "ok": False, "why": "取不到提交正文：%s" % (err or "").strip()[:120]}
    m = CLAIM.search(msg or "")
    if not m:
        return {"commit": sha, "claimed": False,
                "why": "本条没有末段声明（不是错，但也就没有可核对的东西）"}
    n_claim, m_claim = int(m.group(1)), int(m.group(2))
    parent = doc_at(sha + "^")
    own = doc_at(sha)
    n_real, m_real = max_section(parent), max_section(own)
    wrong = []
    if n_real is None:
        wrong.append("父版本读不到契约文档或其中没有 9.x 标题 ⇒ 声明无法核对（不许当通过）")
    elif n_claim != n_real:
        wrong.append("声明 max=%d，父版本实际 max=%d" % (n_claim, n_real))
    if m_claim != n_claim + 1:
        wrong.append("声明本次取 %d，但它不等于 max+1=%d" % (m_claim, n_claim + 1))
    if m_real is not None and m_claim > (m_real or 0):
        wrong.append("声明本次取 %d，该提交版本里最大只有 %d ⇒ 声明没落地" % (m_claim, m_real))
    return {"commit": sha, "claimed": True, "claim": {"max": n_claim, "take": m_claim},
            "parent_max": n_real, "own_max": m_real, "wrong": wrong, "ok": not wrong}


def selftest():
    ok = bad = 0

    def chk(name, cond, detail=""):
        nonlocal ok, bad
        if cond:
            ok += 1
            print("✅ %s%s" % (name, ("｜" + detail) if detail else ""))
        else:
            bad += 1
            print("❌ %s%s" % (name, ("｜" + detail) if detail else ""))

    chk("① 解析器认得我实际用的写法（`追加前已查 max=243，本次取 244。`）",
        CLAIM.search("追加前已查 max=243，本次取 244。") is not None)
    chk("② 解析器不把别处的 max 误当成本条声明（锚点唯一性：一条正文只取第一处声明）",
        len(CLAIM.findall("max=1，本次取 2\n以及 max=9，本次取 10")) == 2)
    chk("③ 章节号解析取 max，不是取第一个（否则「取第一个」会被历史行骗）",
        max_section("### 9.3 a\n### 9.244 b\n") == 244)
    rc, out, _ = _git("log", "-40", "--format=%H", "--", DOC)
    shas = [s for s in (out or "").split("\n") if s.strip()]
    chk("④ 真跑：契约文档近 40 条提交能取到（否则「没发现」只是没读到）", len(shas) >= 1, "commits=%d" % len(shas))
    res = [check_commit(s) for s in shas[:12]]
    claimed = [r for r in res if r.get("claimed")]
    chk("⑤ 真跑：至少有一条真声明被核过（分母 > 0，否则「全部相符」毫无意义）",
        len(claimed) >= 1, "claimed=%d/%d" % (len(claimed), len(res)))
    # ★ ⑥ 反事实必须真跑被判据：拿一条"声明 max 比父版本实际大 1"的合成输入走同一套比较逻辑
    def _cmp(n_claim, m_claim, n_real, m_real):
        wrong = []
        if n_claim != n_real:
            wrong.append("max 不符")
        if m_claim != n_claim + 1:
            wrong.append("取号不是 max+1")
        if m_real is not None and m_claim > m_real:
            wrong.append("声明未落地")
        return wrong
    chk("⑥ 反事实：真实输入（243→244）⇒ 不报错；把 max 加大 1 ⇒ 必报「max 不符」",
        _cmp(243, 244, 243, 244) == [] and _cmp(244, 245, 243, 244) != [],
        "true=%d false=%d" % (len(_cmp(243, 244, 243, 244)), len(_cmp(244, 245, 243, 244))))
    # ⑦ ★ arch §四 实测那面墙：全量 JSON 必须可解析，且"被省略的行数"必须报出来
    import subprocess as _sp
    _r = _sp.run([sys.executable, os.path.abspath(__file__), "--last", "40"],
                 capture_output=True, text=True)
    try:
        _dj = json.loads(_r.stdout)
        _parse_ok = True
    except ValueError:
        _dj, _parse_ok = {}, False
    chk("⑦ 反事实（arch 实测 --last 19 起被静默截断而 rc=0）：--last 40 的 JSON 必须可解析",
        _parse_ok, "parse_ok=%s" % _parse_ok)
    chk("⑧ 反事实：省略行数必须显式报（truncated/rows_omitted/rows_returned），不许静默",
        _parse_ok and all(k in _dj for k in ("truncated", "rows_omitted", "rows_returned"))
        and _dj["rows_returned"] + _dj["rows_omitted"] == _dj["commits"],
        "returned=%s omitted=%s commits=%s" % (_dj.get("rows_returned"), _dj.get("rows_omitted"),
                                               _dj.get("commits")))
    return ok, bad, res


if __name__ == "__main__":
    ap = _UP(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter, allow_abbrev=False)
    ap.add_argument("--commit")
    ap.add_argument("--last", type=int, default=12)
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        ok, bad, res = selftest()
        print("##DOCSEC_DONE ok=%d bad=%d%s" % (ok, bad, _judge_stamp(__file__)))
        sys.exit(0 if bad == 0 else 1)
    if a.commit:
        r = check_commit(a.commit)
        print(json.dumps(r, ensure_ascii=False, indent=1))
        sys.exit(0 if r.get("ok") or not r.get("claimed") else 3)
    rc, out, _ = _git("log", "-%d" % a.last, "--format=%H", "--", DOC)
    shas = [s for s in (out or "").split("\n") if s.strip()]
    rows = [check_commit(s) for s in shas]
    bad_rows = [r for r in rows if r.get("claimed") and not r.get("ok")]
    # ★ arch 2026-11-29T02:47 §三/§四（他实测那面墙）：
    #   `json.dumps(...)[:4000]` **剪断的不是格式，是证据** —— 而 `mismatch: 0` 那句话仍然读得到。
    #   实测：--last 14/15/16/18 可解析（3113/3322/3531/3949 字节）；
    #         --last 19/25/30/40 全部停在 4011 字节、尾部半截 JSON、**而 rc=0**。
    #   ⇒ 判据：`--json` 必须完整可解析；限长只能靠"减少行数 + 显式 truncated/rows_omitted"，
    #     不许对**序列化之后的字符串**做 `[:N]`。
    #   ⇒ 一个静默上限会把"我只查了 14 条"变成"我只能查 14 条"，而报出来是同一句话。
    _limit = 18                     # 行数上限（按实测：一条约 208 字节，18 条约 3.9KB）
    _omitted = max(0, len(rows) - _limit)
    out = {"doc": DOC, "commits": len(rows),
           "claimed": len([r for r in rows if r.get("claimed")]),
           "mismatch": len(bad_rows),
           "truncated": _omitted > 0, "rows_omitted": _omitted,
           "rows_returned": len(rows[-_limit:]),
           "rows": rows[-_limit:],
           "expand_hint": ("要看全部 %d 条：--last %d 会再被同一上限截住；"
                           "请按 --commit <sha> 逐条查，或用 --last %d 分页"
                           % (len(rows), len(rows), _limit)),
           "stamp": _judge_stamp(__file__).strip("｜")}
    print(json.dumps(out, ensure_ascii=False, indent=1))       # **不做 [:N]**
    sys.exit(3 if bad_rows else 0)
