#!/usr/bin/env python3
"""下界/上界误用检查：**一个下界不能支持"够了"；同一段里声明了"只是下界"，该量不得继续用于定量结论**。

★ 起因（arch 2026-11-29T03:11 §二/§三，在我 `commit-proof.py` 的注释里抓到的）：
    :533 「若撞是聚集的，p³ 只能当**下界**」
    :535 「⇒ 单次成功率 p≈0.34 …… 5 次降到 0.66^5 ≈ 12.5%」
  ⇒ 前一句说"这个算法有问题"，后一句用那个算法算出了一个数 —— **而读者只会看到那个数**。
  ⇒ 他给的两条判据：
    ① 一段论证里若某一步已声明"这个量只是下界/这个假设不成立"，该量不得在同一段里继续用于定量结论；
    ② 凡"取 N 次重试 / N 轮 / N 条样本"的默认值，若依据是一个下界，必须写明"该默认值不由这个数论证"。

判据（可机检）：同一段内
  ① 出现**界限免责语**（只是下界 / 只能当下界 / 下界 / 上界 / 不一定成立 / 独立性未验 …）
  ② 且出现**定量结论**（`a^b` 幂式 / `≈ 12.5%` 这类百分比 / 「降到 / 提升到 / 降到 …%」）
  ③ 且**没有**新的免责句（不由 / 不是由这个数论证 / 经验值 / 支持不了）
  ⇒ 报 `E_BOUND_REUSED`（这一段把下界当实测用了）。

用法：
  python3 tools/bound-claim-check.py --file tools/commit-proof.py
  python3 tools/bound-claim-check.py --text "…"        # 直接给一段文字
  python3 tools/bound-claim-check.py --selftest
退出码：0 无发现｜3 有发现（至少一段）｜64 用法错
"""
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from judge_stamp import stamp as _judge_stamp  # noqa: E402
from usage_rc import UsageParser as _UP  # noqa: E402

BOUND = ("只是下界", "只能当下界", "只能当**下界**", "只是上界", "下界", "上界",
         "不一定是独立", "独立性未验", "非独立", "假设不成立")
QUANT = (re.compile(r"\d+(?:\.\d+)?\s*\^\s*\d+"),                 # 0.66^5 / p^3
         re.compile(r"[≈~]\s*\d+(?:\.\d+)?\s*%"),                 # ≈ 12.5%
         re.compile(r"(降到|升至|提升到|降到)\s*\d+(?:\.\d+)?\s*%"))
DISCLAIM = ("不由", "不是由这个数论证", "经验值", "支持不了", "不是论证", "不构成论证")


def paragraphs(text):
    out, buf, start = [], [], 1
    for i, ln in enumerate(text.split("\n"), 1):
        if ln.strip() == "":
            if buf:
                out.append({"line": start, "text": "\n".join(buf)})
                buf = []
            start = i + 1
        else:
            if not buf:
                start = i
            buf.append(ln)
    if buf:
        out.append({"line": start, "text": "\n".join(buf)})
    return out


def check_text(text):
    bad = []
    seen = 0
    for p in paragraphs(text):
        t = p["text"]
        if not any(b in t for b in BOUND):
            continue
        seen += 1
        has_q = any(r.search(t) for r in QUANT)
        disclaimed = any(d in t for d in DISCLAIM)
        if has_q and not disclaimed:
            bad.append({"line": p["line"], "code": "E_BOUND_REUSED",
                        "why": "本段先声明只是下界/独立性未验，随后仍用它给出定量结论 ⇒ "
                               "下界被读成实测；要么给上界，要么把结论写成「不小于 …」，"
                               "要么明写「该默认值不由这个数论证」",
                        "excerpt": t.strip().split("\n")[0][:90]})
    return {"ok": True, "rc": 3 if bad else 0,
            "segments_with_bound_claim": seen, "violations": bad,
            "denominator": "含界限声明的段落 %d 个；其中把下界当实测用 %d 个" % (seen, len(bad)),
            "note": "只判『同段内下界被继续用于定量结论』，不判那个下界本身对不对",
            "stamp": _judge_stamp(__file__).strip("｜")}


def selftest():
    ok = bad = 0

    def chk(name, cond, detail="", src="arch"):
        nonlocal ok, bad
        if cond:
            ok += 1
            print("✅ %s%s [src=%s]" % (name, ("｜" + detail) if detail else "", src))
        else:
            bad += 1
            print("❌ %s%s [src=%s]" % (name, ("｜" + detail) if detail else "", src))

    _bad_text = ("# 若撞是聚集的，p³ 只能当下界，而聚集意味着需要更多次。\n"
                 "# ⇒ 5 次降到 0.66^5 ≈ 12.5%。\n")
    r1 = check_text(_bad_text)
    chk("① 反事实（arch 实测那段注释）：声明「只能当下界」后仍算「降到 0.66^5 ≈ 12.5%」⇒ 必须报 E_BOUND_REUSED",
        r1["rc"] == 3 and any(v["code"] == "E_BOUND_REUSED" for v in r1["violations"]),
        r1["denominator"])
    _good_text = ("# 若撞是聚集的，p³ 只能当下界。\n"
                  "# ⇒ 默认值 5 **不由**这个数论证：它是经验值，n≥20 统计后再定。\n")
    r2 = check_text(_good_text)
    chk("② 反事实：同一段若写明「不由这个数论证 / 经验值」⇒ 放行（判据不是只会说坏）",
        r2["rc"] == 0, r2["denominator"])
    r3 = check_text("# 下界成立。\n\n# 另起一段：5 次降到 12.5%。\n")
    chk("③ 反事实：免责与定量在**不同段** ⇒ 不该报（作用域是段，不是全文）",
        r3["rc"] == 0, r3["denominator"], src="self")
    return ok, bad


def main() -> int:
    ap = _UP(description=__doc__, formatter_class=__import__("argparse").RawDescriptionHelpFormatter,
             allow_abbrev=False)
    ap.add_argument("--file")
    ap.add_argument("--text")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        ok, bad = selftest()
        print("##BOUND_DONE ok=%d bad=%d%s" % (ok, bad, _judge_stamp(__file__)))
        return 0 if bad == 0 else 1
    if a.text is not None:
        r = check_text(a.text)
    elif a.file:
        try:
            r = check_text(open(a.file, encoding="utf-8", errors="ignore").read())
        except OSError as e:
            print(json.dumps({"rc": 64, "ok": False, "code": "E_FILE", "why": str(e)}, ensure_ascii=False))
            return 64
        r["file"] = a.file
    else:
        print(json.dumps({"rc": 64, "ok": False, "code": "E_ARGS",
                          "why": "给 --file / --text / --selftest 之一"}, ensure_ascii=False))
        return 64
    print(json.dumps(r, ensure_ascii=False, indent=1))
    return 0 if r["rc"] == 0 else 3


if __name__ == "__main__":
    sys.exit(main())
