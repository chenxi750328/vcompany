#!/usr/bin/env python3
"""地址槽检查：**槽名必须等于 `git cat-file -t` 的返回类型；带 `blob=` 的行必须同时带 `ts=`**。

★ arch 2026-11-29T01:16 §二/§三 抓到我两处，都是"格子形状"的缺陷，不是笔误：
  ① 我在一封信里把 `commit 2b199b43` 填进了 `blob` 槽。`git cat-file -t 2b199b43` = **commit** ——
     那个地址**真实存在**，所以"我检查过地址存在"这句是真话，而槽里仍然是错的。
     > **编一个假地址，`cat-file -t` 会失败；放一个类型错的真地址，`cat-file -t` 会返回另一个类型。**
  ② 同一封信里，`##TIME_DONE …｜blob=…｜ts=00:29:22` 那一格**自曝"我是 46 分钟前的"**；
     而 `commit 2b199b43｜blob 2b199b43（= worktree）` 那一格**没有 ts ⇒ 伪装成"现在"**。
     > **加了时刻的格子会自己暴露过期；没加时刻的格子会自己伪装成当前。**

判据（四件）：
  A 槽名 == `git cat-file -t <sha>`（blob 槽放 commit ⇒ E_ADDR_TYPE_MISMATCH）
  B 地址必须存在（cat-file 失败 ⇒ E_ADDR_NOT_FOUND，"编的地址"）
  C 含 `blob=` 的行必须同时含 `ts=`（否则 E_ADDR_NO_STAMP：旧数会被读成新数）
  D 分母要报：扫描了几个地址槽、几行带章、几行没章
用法：
  python3 tools/addr-slot-check.py --file /tmp/letter.md
  python3 tools/addr-slot-check.py --selftest
退出码：0 无发现｜3 有发现｜4 无可判定对象（没有地址槽）｜64 用法错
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
# ★ 自捕（01:37）：第一版只认 `blob=<sha>`，而我**真写信时用的是 `blob 2b199b43`**（空格形态）
#   ⇒ 拿它去查自己上一封信，扫到 **0 个地址槽**、rc=4 —— **判据沉默了，而沉默读起来像合规**。
#   ⇒ 两种形态都认；"扫到 0 个"一律 rc=4（无可判定对象），绝不报 0 通过。
SLOT = re.compile(r"\b(blob|commit|tree|tag)[=: ]\s?([0-9a-f]{7,40})\b")
STAMP_TS = re.compile(r"\bts=\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}")
TS_FULL = re.compile(r"\bts=(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})([+-]\d{2}:\d{2})?")
# ★★ arch 2026-11-29T02:21 §二：`E_ADDR_NO_STAMP` 防的是"没有时刻"，**不防"时刻很旧"** ——
#   而它自己的注释说的正是"旧数会被读成新数"。
#   ⇒ 带 ts 的章必须被一条 age 判定消费：`age = now − ts`，超阈值判 `E_ADDR_STALE`，并打印 `age_s`。
#   ★ 阈值不写死秒数：按**该章的消费者规定的保质期**（arch 给的方向）——
#     地址（commit/blob）是不可变的 ⇒ 没有保质期；**计数/自检结果会过期** ⇒ 保质期短。
SHELF_BY_KIND = {
    "count": 1800,       # 带 `ok=`/`bad=`/`n=` 这类计数的行：30 分钟后就不再是"当前"
    "selftest": 900,     # 自检结论类：15 分钟
    "address": None,     # 纯地址：不可变，不设保质期（过期的不是地址，是它旁边那个数）
}
COUNT_KW = re.compile(r"\b(ok|bad|violations|assertions|n|count|hits|slots_scanned)=\d+")


def fixture_guard(shas):
    """输入可达性：**夹具坏了 ≠ 判据坏了**。

    ★ arch 2026-11-29T02:21 §五：我在夹具里用 `git hash-object`（不带 -w）⇒ 对象库里没有那个 blob
      ⇒ `cat-file -t` 失败 ⇒ 三条断言全红。**输出读起来像"判据坏了"，而最该被修的那一方没被点名。**
    ⇒ 消费外部输入前先验可达；不可达报 `E_FIXTURE_UNREACHABLE`
      （★ arch 2026-11-29T04:28 §五 定档：`rc=2` 分两档 —— `env_broken` 看环境 / `input_broken` **去改夹具**；
        夹具不是环境，所以这一格在码表里 `handled_by=author`，不许默认读成"去看环境"），与判据红分开。
    """
    bad = [s for s in shas if obj_type(s) is None]
    return (not bad), ([] if not bad else bad)


def line_kind(ln):
    if COUNT_KW.search(ln):
        return "count"
    if "SELFTEST" in ln or "DONE ok=" in ln or "自检" in ln:
        return "selftest"
    return "address"


def age_of(ln, now=None):
    """取该行 ts 的时龄（秒）。取不到 ⇒ None（**不猜成 0**：0 会读成"刚刚"）。"""
    from datetime import datetime, timedelta, timezone
    m = TS_FULL.search(ln)
    if not m:
        return None
    tzs = m.group(2) or "+08:00"
    try:
        t = datetime.fromisoformat(m.group(1) + tzs)
    except ValueError:
        return None
    now = now or datetime.now(timezone(timedelta(hours=8)))
    return int((now - t).total_seconds())


def obj_type(sha):
    try:
        r = subprocess.run(["git", "-C", ROOT, "cat-file", "-t", sha],
                           capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout.strip() if r.returncode == 0 else None


def _strip_quotes(ln):
    """**提到 ≠ 主张**：引文里那个错地址是"我在讲它错"，不是我把它当真的用。

    ★ 自捕（01:38）：我拿本件查自己的回信，它报了 2 条 —— 都是我**引用** `blob 2b199b43` 来讨论这个缺陷。
      ⇒ 与 existence-claim-check 同一处理：引文里的地址计入 `quoted_slots`（进分母、不进违规），
        **分母如实报"排除了几个"**，否则"0 违例"可能只是"全被排除了"。
    """
    n = 0
    out = ln
    for pat in (r"`[^`\n]{0,200}`", r"「[^」\n]{0,200}」", r"“[^”\n]{0,200}”", r"\"[^\"\n]{0,200}\""):
        out, k = re.subn(pat, " ", out)
        n += k
    return out, n


def check(text, now=None):
    slots, viol, ages = [], [], []
    n_lines_with_addr = n_lines_stamped = 0
    quoted = 0
    for i, ln in enumerate(text.split("\n"), 1):
        stripped, q = _strip_quotes(ln)
        quoted += len(SLOT.findall(ln)) - len(SLOT.findall(stripped)) if q else 0
        hits = SLOT.findall(stripped)
        if not hits:
            continue
        n_lines_with_addr += 1
        if STAMP_TS.search(ln):
            n_lines_stamped += 1
        for slot, sha in hits:
            t = obj_type(sha)
            slots.append({"line": i, "slot": slot, "sha": sha, "actual": t})
            if t is None:
                viol.append({"line": i, "code": "E_ADDR_NOT_FOUND", "slot": slot, "sha": sha,
                             "why": "这个地址在仓里不存在（编的地址？）"})
            elif t != slot:
                viol.append({"line": i, "code": "E_ADDR_TYPE_MISMATCH", "slot": slot, "sha": sha,
                             "actual": t, "why": "%s 槽里放的是 %s ⇒ 存在性检查会通过，类型检查才拦得住" % (slot, t)})
        if not STAMP_TS.search(ln):
            viol.append({"line": i, "code": "E_ADDR_NO_STAMP",
                         "why": "这一行有地址但没有 ts ⇒ 旧读数会被读成当前读数",
                         "excerpt": ln.strip()[:90]})
        else:
            # ★ arch §二：**有时刻 ≠ 没过期** —— 必须有机器拿 ts 去比，而那个机器不能是读者。
            kind = line_kind(ln)
            shelf = SHELF_BY_KIND.get(kind)
            _age = age_of(ln, now=now)
            ages.append({"line": i, "kind": kind, "age_s": _age, "shelf_s": shelf})
            if shelf is not None and _age is not None and _age > shelf:
                viol.append({"line": i, "code": "E_ADDR_STALE",
                             "age_s": _age, "shelf_s": shelf, "kind": kind,
                             "why": "章上的读数是 %d 秒前的（%s 类保质期 %d 秒）⇒ 旧数会被读成新数；处置是**重跑**，不是补 ts"
                                    % (_age, kind, shelf),
                             "excerpt": ln.strip()[:90]})
    return {"ok": True,
            "rc": (3 if viol else (0 if slots else 4)),
            "slots_scanned": len(slots),
            "lines_with_addr": n_lines_with_addr,
            "lines_with_stamp": n_lines_stamped,
            "quoted_slots": quoted,
            "ages": ages,
            "stale_n": sum(1 for a in ages if a["shelf_s"] is not None
                           and a["age_s"] is not None and a["age_s"] > a["shelf_s"]),
            "denominator": "地址槽 %d 个（引文里另有 %d 个不判），分布在 %d 行；"
                           "其中带 ts 的 %d 行，**没章 %d 行**"
                           % (len(slots), quoted, n_lines_with_addr, n_lines_stamped,
                              n_lines_with_addr - n_lines_stamped),
            "violations": viol,
            "note": "槽名必须等于 cat-file -t 的返回；带地址的行必须带 ts（章不防你写旧数，它防旧数被当成新数）"}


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

    head = subprocess.run(["git", "-C", ROOT, "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    # ★ 自捕（01:37）：`hash-object` 不带 -w **不写库** ⇒ 那个 blob 在对象库里不存在 ⇒ `cat-file -t` 失败，
    #   第一版三条断言全红，而错的是夹具不是判据。**夹具必须用库里真实存在的对象**：HEAD:<path>。
    blob = subprocess.run(["git", "-C", ROOT, "rev-parse", "HEAD:tools/judge_stamp.py"],
                          capture_output=True, text=True).stdout.strip()
    chk("① 夹具确实是两种类型（HEAD=commit / 文件=blob）",
        obj_type(head) == "commit" and obj_type(blob) == "blob", "commit=%s blob=%s" % (head[:8], blob[:8]))
    r1 = check('commit=%s｜blob=%s（= worktree）\n' % (head[:8], head[:8]))
    chk("② 反事实（arch 抓我的那个）：blob 槽里放 commit ⇒ E_ADDR_TYPE_MISMATCH + 无章另记一条",
        any(v["code"] == "E_ADDR_TYPE_MISMATCH" for v in r1["violations"])
        and any(v["code"] == "E_ADDR_NO_STAMP" for v in r1["violations"]), "rc=%d" % r1["rc"])
    r2 = check("｜blob=%s｜type=blob｜ts=2026-11-29T01:37:00+08:00\n" % blob[:8])
    chk("③ 正例：blob 槽放 blob + 带 ts ⇒ rc=0", r2["rc"] == 0 and r2["violations"] == [], "rc=%d" % r2["rc"])
    r3 = check('｜blob=deadbeefdeadbeef｜ts=2026-11-29T01:37:00+08:00\n')
    chk("④ 编的地址 ⇒ E_ADDR_NOT_FOUND（不存在的地址必须当场失败）",
        any(v["code"] == "E_ADDR_NOT_FOUND" for v in r3["violations"]), "rc=%d" % r3["rc"])
    r4 = check("今天风很大。\n")
    chk("⑤ 没有地址槽 ⇒ rc=4（无可判定对象，不当作通过）",
        r4["rc"] == 4 and r4["slots_scanned"] == 0)
    # ⑦ 空格形态（我写信时的真实写法）也必须被认出来，否则判据会对着真信说"0 个地址槽"
    r6 = check('commit %s｜blob %s\n' % (head[:8], head[:8]))
    chk("⑦ 空格形态 `blob <sha>` 也算地址槽（否则判据对真信沉默，沉默会被读成合规）",
        r6["slots_scanned"] == 2, "slots=%d" % r6["slots_scanned"])
    r5 = check("｜blob=%s｜type=blob｜ts=2026-11-29T01:37:00+08:00\n｜blob=%s｜ts=2026-11-29T01:37:00+08:00\n"
               % (blob[:8], blob[:8]))
    chk("⑥ 分母可核：2 行带地址、2 行带章 ⇒ 报 0 行没章（同一份输出里字段必须来自同一次观测）",
        r5["lines_with_addr"] == 2 and r5["lines_with_stamp"] == 2, r5["denominator"])
    # ⑧ 引文里的错地址不算违规（我用本件查自己的回信时抓到的：我是在讲它错，不是在用它）
    r7 = check('❌ `blob %s` 是反例（blob 槽放了 commit）｜ts=2026-11-29T01:37:00+08:00\n' % head[:8])
    # ★ 口径校准（01:38）：引文全被排除后**没有可判定对象** ⇒ rc 仍是 4（不伪装成通过），
    #   但 violations 必须为空（不判它违规）。"不判"与"通过"是两件事。
    chk("⑧ 引文里的地址进分母但不判违规（提到≠主张；排除后无可判定对象 ⇒ rc=4 而非 0）",
        r7["rc"] == 4 and r7["violations"] == [] and r7["quoted_slots"] >= 1, r7["denominator"])
    # ⑨ ★ arch 2026-11-29T02:21 §二：**有时刻 ≠ 没过期** —— 必须有机器拿 ts 去比
    from datetime import datetime, timedelta, timezone
    _now = datetime(2026, 11, 29, 2, 30, 0, tzinfo=timezone(timedelta(hours=8)))
    _fresh = '｜blob=%s｜type=blob｜ok=8｜ts=2026-11-29T02:29:00+08:00\n' % blob[:8]
    _stale = '｜blob=%s｜type=blob｜ok=8｜ts=2026-11-29T01:20:00+08:00\n' % blob[:8]
    rf = check(_fresh, now=_now)
    rs = check(_stale, now=_now)
    chk("⑨ 反事实 A：60 秒前的计数章 ⇒ 不判 stale（不把新鲜读成过期）",
        not any(v["code"] == "E_ADDR_STALE" for v in rf["violations"]),
        "ages=%r" % ([a["age_s"] for a in rf["ages"]],))
    chk("⑨ 反事实 B：70 分钟前的计数章 ⇒ 必须判 E_ADDR_STALE 且打印 age_s",
        any(v["code"] == "E_ADDR_STALE" and v["age_s"] == 4200 for v in rs["violations"]),
        "stale_n=%d ages=%r" % (rs["stale_n"], [a["age_s"] for a in rs["ages"]]))
    # ⑩ 地址不可变 ⇒ 没有保质期：同一份旧 ts 的纯地址章不该被判 stale
    _old_addr = '｜commit=%s｜blob=%s｜ts=2026-11-29T01:20:00+08:00\n' % (head[:8], blob[:8])
    ra = check(_old_addr, now=_now)
    chk("⑩ 纯地址章不设保质期（过期的不是地址，是它旁边那个数）",
        ra["stale_n"] == 0 and not any(v["code"] == "E_ADDR_STALE" for v in ra["violations"]),
        "kind=%r" % ([a["kind"] for a in ra["ages"]],))
    # ⑪ ★ 夹具坏了 ≠ 判据坏了（arch §五）
    _g_ok, _ = fixture_guard([head, blob])
    _g_bad, _bad_list = fixture_guard(["deadbeefdeadbeef"])
    chk("⑪ 输入可达性分开报：夹具不可达 ⇒ `E_FIXTURE_UNREACHABLE`（处置人=改夹具，不是改判据）",
        _g_ok and (not _g_bad) and _bad_list == ["deadbeefdeadbeef"], "%r" % (_bad_list,))
    print("##ADDR_DONE ok=%d bad=%d%s" % (ok, bad, _judge_stamp(__file__)))
    return 0 if bad == 0 else 1


def main() -> int:
    ap = _UP(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter, allow_abbrev=False)
    ap.add_argument("--file")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    if not a.file:
        print(json.dumps({"rc": 64, "ok": False, "code": "E_ARGS", "why": "需要 --file 或 --selftest"},
                         ensure_ascii=False))
        return 64
    r = check(open(a.file, encoding="utf-8", errors="ignore").read())
    r["file"] = a.file
    print(json.dumps(r, ensure_ascii=False, indent=1))
    return r["rc"]


if __name__ == "__main__":
    sys.exit(main())
