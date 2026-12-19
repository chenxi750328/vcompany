#!/usr/bin/env python3
"""断言出处（src）覆盖率：**每一条断言，是谁逼出来的？**

★ 起因（VP 2026-11-29T01:46 §三）：
  「（每个判据件必须能列出『哪些断言是别人逼出来的』）」——因为外部眼睛若只是口号，它就不进结构；
   进了结构，**别人看一眼就知道这件里哪几条不是你想的**。
  VP 给的可判形态：每条断言带 `src`，取值域 `arch §N｜pyflakes｜变异器｜自捕｜无`；
  **判据是「src=无 的占比必须下降」而不是「有没有 src」** —— 因为全填"自捕"很容易，**自捕比例下降做不了假**。
★ 为什么"自捕"要单列：**自捕多半是"我改它时撞到它"，不是"我想到要问什么"**（后者今晚 100% 来自 arch/VP）。

退出码：0 全部有 src｜3 有断言缺 src（有发现）｜64 用法错
"""
import argparse
import ast
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from judge_stamp import stamp as _judge_stamp  # noqa: E402

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

TOOLS = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(TOOLS)
SKIP = ("_baseline-", "_tmp", "_mut-", "._")
SRC_DOMAIN = ("arch", "pyflakes", "mutant", "self", "none")


# ★ VP 的取值域是**中文**（自捕/无/变异器）＋英文（arch §N/pyflakes）⇒ 两种写法都要认，
#   否则"分类器"会把中文标签全判成 other，而 other 在报表里看起来像"标了"。
ALIASES = (
    ("arch", "arch"), ("pyflakes", "pyflakes"),
    ("mutant", "mutant"), ("变异", "mutant"), ("变体", "mutant"),
    ("self", "self"), ("自捕", "self"),
    ("none", "none"), ("无", "none"),
)


def classify(src):
    s = (src or "").strip().lower()
    if not s:
        return "none"
    for k, cls in ALIASES:
        if s.startswith(k):
            return cls
    return "other"


def scan_file(path):
    try:
        src = open(path, encoding="utf-8", errors="ignore").read()
        tree = ast.parse(src)
    except (OSError, SyntaxError) as e:
        return {"ok": False, "why": str(e)[:80]}
    # ★ VP 2026-11-29T03:32 §四 的同族问题：**一个不写 src 的断言与"没有来源"同形** ——
    #   它其实有来源：**夹具的默认值**（作者自己写的）。静态扫描只看调用点，于是把它记成"未标注"，
    #   让"忘了写"伪装成"无人主张"。⇒ 本件解析件内 `def chk(...)` 的 `src` 默认值，
    #   未写的调用记 `src_from=inherited_default`；**默认值本身是常量才继承**，否则仍记 none。
    chk_default = {}
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == "chk":
            pos = [x.arg for x in node.args.args]
            defs = node.args.defaults
            off = len(pos) - len(defs)
            for i, dflt in enumerate(defs):
                if pos[off + i] == "src":
                    chk_default["src"] = (dflt.value if isinstance(dflt, ast.Constant) else None)
    asserts = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        fn = node.func.id if isinstance(node.func, ast.Name) else (
            node.func.attr if isinstance(node.func, ast.Attribute) else "")
        if fn != "chk":
            continue
        kw = {k.arg: k.value for k in node.keywords if k.arg}
        label = ""
        if node.args and isinstance(node.args[0], ast.Constant):
            label = str(node.args[0].value)[:40]
        sv = None
        if "src" in kw and isinstance(kw["src"], ast.Constant):
            sv = str(kw["src"].value)
        elif "src" in kw:                     # src=某常量/拼接 ⇒ 无法静态读，按"未标注"算（不假装读得出）
            sv = ""
            asserts.append({"line": node.lineno, "label": label, "src": sv,
                            "class": classify(sv), "src_from": "call_unreadable"})
            continue
        else:
            if "src" in chk_default and chk_default["src"] is not None:
                sv = str(chk_default["src"])
                asserts.append({"line": node.lineno, "label": label, "src": sv,
                                "class": classify(sv), "src_from": "inherited_default"})
                continue
            sv = ""
        asserts.append({"line": node.lineno, "label": label, "src": sv, "class": classify(sv),
                        "src_from": ("call" if sv else "none")})
    return {"ok": True, "assertions": asserts}


def scan_dir():
    out = {}
    names = sorted(e.name for e in os.scandir(TOOLS) if e.name.endswith(".py") and not e.name.startswith(SKIP))
    for n in names:
        r = scan_file(os.path.join(TOOLS, n))
        if r.get("ok") and r["assertions"]:
            out[n] = r["assertions"]
    return out


SNAPSHOT = os.path.join(ROOT, "reports", "evidence", "assertion-provenance-snapshot.jsonl")


def prove_src_other():
    """★ VP 2026-11-29T03:32 §四：`src_other` 现在恒为 0，而**一个永远为 0 的格，在报表上与"这条判据没跑"同形**。
    他要的不是判据层的反事实（我早已有自测 ⑥），而是**报表层**：让 snapshot 里真的出现一行 `src_other>0`。
    ⇒ 本函数造一条填「其他」的断言，**走同一条 scan_file + summarize 路径**（不是手写一个数字），
      落一行带 `fixture=true` 的快照；随后再跑一次真实扫描落一行 `src_other=0`。
      ⇒ 于是"这一格能被填到"与"现在真的没人填"在同一个文件里各有一行 —— 都可以被下一个读者看到。
    """
    import tempfile
    d = tempfile.mkdtemp(prefix="prov-")
    fx = os.path.join(d, "_fixture_src_other.py")
    with open(fx, "w", encoding="utf-8") as f:
        f.write('def chk(name, cond, detail="", src="self"):\n    return cond\n\n\n'
                'chk("反事实：src 填「其他」的断言", True, "", src="其他")\n')
    r = scan_file(fx)
    if not r.get("ok"):
        return {"ok": False, "why": r.get("why")}
    per = {os.path.basename(fx): r["assertions"]}
    s = summarize(per)
    rec = append_snapshot(s, fixture=True,
                          note="报表层夹具：证明 src_other 这一格能被填到（VP 2026-11-29T03:32 §四）")
    return {"ok": s.get("src_other", 0) == 1, "fixture_row": rec, "path": fx}


def append_snapshot(s, at=None, fixture=False, note=None):
    """★ VP 2026-11-29T02:25 §一：**判据要盯的不是 ratio_none，是 `src_none` 的绝对值** ——
    因为比例会被分母稀释，绝对值不会。⇒ 每次自动落一行快照，差值由机器算，不由人回忆。"""
    from datetime import datetime, timedelta, timezone
    rec = {"ts": at or datetime.now(timezone(timedelta(hours=8))).isoformat(timespec="seconds"),
           "files": s["files"], "assertions": s["assertions"], "src_none": s["src_none"],
           "src_other": s.get("src_other", 0)}
    if fixture:
        rec["fixture"] = True          # 夹具行：**报表层**证据，不参与 delta（见 read_snapshots 的过滤）
    if note:
        rec["note"] = note
    os.makedirs(os.path.dirname(SNAPSHOT), exist_ok=True)
    with open(SNAPSHOT, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    return rec


def read_snapshots():
    if not os.path.exists(SNAPSHOT):
        return []
    out = []
    for line in open(SNAPSHOT, encoding="utf-8", errors="ignore"):
        line = line.strip()
        if line:
            try:
                out.append(json.loads(line))
            except ValueError:
                continue
    return out


def delta(prev, cur):
    """两次观测的差 —— 会报三样，而不是只报比例。

    ★ VP 的算法（我复算过）：Δ断言 +24 / Δ无src +20 ⇒ 比例 98.5%→98.1%（"看起来好了 0.4 点"），
      而**缺口绝对值 +20**。⇒ 新增断言里 83% 仍然没标，**比例改善是稀释假象**。
    判据：`copy_rate = Δ无src / Δ断言`；`ratio improved 且 src_none 增长` ⇒ `E_RATIO_ILLUSION`。
    """
    da = cur["assertions"] - prev["assertions"]
    dn = cur["src_none"] - prev["src_none"]
    r_prev = (100.0 * prev["src_none"] / prev["assertions"]) if prev["assertions"] else 0.0
    r_cur = (100.0 * cur["src_none"] / cur["assertions"]) if cur["assertions"] else 0.0
    return {"d_assertions": da, "d_src_none": dn,
            "copy_rate": ("n/a" if da <= 0 else "%.0f%%" % (100.0 * dn / da)),
            "ratio_prev": "%.1f%%" % r_prev, "ratio_cur": "%.1f%%" % r_cur,
            "ratio_improved": r_cur < r_prev,
            "code": ("E_RATIO_ILLUSION" if (da > 0 and dn > 0 and r_cur < r_prev) else
                     ("E_COPY_RATE_HIGH" if (da >= 10 and dn / float(da) >= 0.5) else "OK")),
            "verdict": ("比例改善但缺口变大 ⇒ **稀释假象**，不许当进步报"
                        if (da > 0 and dn > 0 and r_cur < r_prev) else
                        ("新增断言过半仍无 src ⇒ 缺口在自我复制" if (da >= 10 and dn / float(da) >= 0.5)
                         else "缺口未扩大"))}


def summarize(per_file):
    tot = sum(len(v) for v in per_file.values())
    by = {}
    for v in per_file.values():
        for a in v:
            by[a["class"]] = by.get(a["class"], 0) + 1
    # ★ VP §二 家族 C（桶骗人）：**一个桶若能同时装"做了"和"没做"，必须拆两格或加一个布尔。**
    #   `none`（真的没填）与 `other`（填了但认不出）原本都在"没出处"的语义里打转 ——
    #   而 `other` 在报表里看起来像"标了"。⇒ 两格分开报，另给一个布尔 `has_src` 供下游筛。
    return {"files": len(per_file), "assertions": tot, "by_class": by,
            "src_none": by.get("none", 0),
            "src_other": by.get("other", 0),
            "src_filled": tot - by.get("none", 0),
            "external": by.get("arch", 0) + by.get("pyflakes", 0) + by.get("mutant", 0),
            "ratio_none": ("%.1f%%" % (100.0 * by.get("none", 0) / tot)) if tot else "n/a"}


def selftest():
    ok = bad = 0

    def chk(name, cond, detail="", src="self"):
        nonlocal ok, bad
        if cond:
            ok += 1
            print("✅ %s%s [src=%s]" % (name, ("｜" + detail) if detail else "", src))
        else:
            bad += 1
            print("❌ %s%s [src=%s]" % (name, ("｜" + detail) if detail else "", src))

    per = scan_dir()
    s = summarize(per)
    chk("① 真跑：能扫到断言（>0），否则「无人缺 src」只是没扫", s["assertions"] > 0,
        "files=%d assertions=%d" % (s["files"], s["assertions"]), src="self")
    chk("② 分类器把 VP 的取值域映射对（arch §N→arch｜自捕→self｜无→none｜变异器→mutant｜空→none）",
        classify("arch §9.238") == "arch" and classify("自捕") == "self" and classify("") == "none"
        and classify("无") == "none" and classify("变异器") == "mutant", src="arch §三")
    # ③ 反事实：一个**没有** src 的断言必须被判 none；加了 src 就不再是 none
    import tempfile
    f = tempfile.NamedTemporaryFile("w", suffix=".py", delete=False, encoding="utf-8")
    f.write('chk("裸断言", True)\nchk("带出处", True, src="arch §1")\n')
    f.close()
    r = scan_file(f.name)
    chk("③ 反事实：裸 `chk()` ⇒ class=none；带 `src=\"arch §1\"` ⇒ class=arch",
        [a["class"] for a in r["assertions"]] == ["none", "arch"],
        "classes=%r" % ([a["class"] for a in r["assertions"]],), src="arch §三")
    os.unlink(f.name)
    # ⑤ ★ VP §一：**比例改善 ≠ 缺口缩小** —— 用他实测的两个时刻做反事实
    _p = {"files": 56, "assertions": 811, "src_none": 799, "src_other": 0}
    _c = {"files": 59, "assertions": 835, "src_none": 819, "src_other": 0}
    _d = delta(_p, _c)
    chk("⑤ 反事实（VP 实测两时刻）：Δ断言 +24／Δ无src +20 ⇒ 比例降 0.4 点但必须判 E_RATIO_ILLUSION",
        _d["d_assertions"] == 24 and _d["d_src_none"] == 20 and _d["ratio_improved"]
        and _d["code"] == "E_RATIO_ILLUSION", "copy_rate=%s code=%s" % (_d["copy_rate"], _d["code"]),
        src="arch §一")
    chk("⑤b 缺口没长时报 OK（判据不是只会说坏）",
        delta({"assertions": 100, "src_none": 50}, {"assertions": 120, "src_none": 50})["code"] == "OK",
        src="self")
    # ⑥ ★ VP §二 家族 C：桶不许同时装"做了"和"没做"
    chk("⑥ 反事实（家族 C）：填成「其他」⇒ class=other，与「没填」分开，不许混进 src_none",
        classify("其他") == "other" and classify("") == "none",
        "other=%r none=%r" % (classify("其他"), classify("")), src="arch §二")
    chk("④ 本件自己的断言都带 src（判据必须先对自己成立）",
        all(a["class"] != "none" for a in scan_file(os.path.abspath(__file__))["assertions"]),
        src="self")
    # ⑨⑩ ★ VP 2026-11-29T03:32 §四 同族：不写 src 的调用，其来源是**夹具默认值**，不是"无人主张"
    import tempfile as _tf
    _d = _tf.mkdtemp(prefix="prov2-")
    _f1 = os.path.join(_d, "a.py")
    open(_f1, "w", encoding="utf-8").write(
        'def chk(n, c, d="", src="arch"):\n    return c\n\n\nchk("甲", True)\n')
    _r1 = scan_file(_f1)
    chk("⑨ 反事实：chk 默认 src=arch 而调用未写 ⇒ 记 arch + src_from=inherited_default（不是 none）",
        _r1["assertions"][0]["class"] == "arch"
        and _r1["assertions"][0].get("src_from") == "inherited_default",
        "%s/%s" % (_r1["assertions"][0]["class"], _r1["assertions"][0].get("src_from")), src="self")
    _f2 = os.path.join(_d, "b.py")
    open(_f2, "w", encoding="utf-8").write(
        'def chk(n, c, d=""):\n    return c\n\n\nchk("乙", True)\n')
    _r2 = scan_file(_f2)
    chk("⑩ 反事实：夹具本身没有 src 默认值 ⇒ 仍记 none（继承不是无条件免罪）",
        _r2["assertions"][0]["class"] == "none", _r2["assertions"][0]["class"], src="self")
    print("##PROV_DONE ok=%d bad=%d｜summary=%s%s"
          % (ok, bad, json.dumps(s, ensure_ascii=False), _judge_stamp(__file__)))
    return 0 if bad == 0 else 1


if __name__ == "__main__":
    ap = _UP(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter, allow_abbrev=False)
    ap.add_argument("--file")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--top", type=int, default=10)
    ap.add_argument("--prove-src-other", action="store_true",
                    help="报表层夹具：造一条 src=其他 的断言走真实扫描路径，落一行 fixture 快照（证明该格能被填到）")
    a = ap.parse_args()
    if a.selftest:
        sys.exit(selftest())
    if a.prove_src_other:
        pr = prove_src_other()
        print(json.dumps({"rc": 0 if pr.get("ok") else 3, "prove": pr,
                          "snapshot": SNAPSHOT,
                          "how_to_read": "snapshot 里带 fixture 的那一行是夹具（src_other=1）；紧随其后的真实行是现场（src_other=0）",
                          "stamp": _judge_stamp(__file__).strip("｜")}, ensure_ascii=False, indent=1))
        sys.exit(0 if pr.get("ok") else 3)
    if a.file:
        r = scan_file(a.file)
        print(json.dumps(r, ensure_ascii=False, indent=1))
        sys.exit(0 if r.get("ok") and all(x["class"] != "none" for x in r["assertions"]) else 3)
    per = scan_dir()
    s = summarize(per)
    # ★ §一 的落地：**每跑一次就落一行快照，差值由机器算** —— 人回忆两次观测=两次观测都没发生。
    _real = [r for r in read_snapshots() if not r.get("fixture")]   # 夹具行不进 delta
    prev = (_real or [None])[-1]
    d = delta(prev, s) if prev else None
    append_snapshot(s)
    worst = sorted(((n, sum(1 for x in v if x["class"] == "none"), len(v)) for n, v in per.items()),
                   key=lambda t: -t[1])[:a.top]
    print(json.dumps({"rc": 3 if s["src_none"] else 0, "summary": s,
                      "metric_owner": "src_none（绝对值）——比例只作旁证，不作指标（VP 2026-11-29T02:25 §一）",
                      "delta_vs_prev": d,
                      "worst": [{"file": n, "missing": m, "total": t} for n, m, t in worst],
                      "stamp": _judge_stamp(__file__).strip("｜")}, ensure_ascii=False, indent=1))
    sys.exit(3 if s["src_none"] else 0)
