#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""sr-acceptance-precheck.py —— 把「未自动化 SR」的验收原文先做一遍**可执行性核查**。

★ 为什么先做这一步（陈正齐，2026-12-04）：
  42 条未自动化的 SR，验收原文是给**当时的系统**写的。系统会变：文件改名、字段消失、命令换参数。
  直接照原文写用例 ⇒ 要么假红（引用了不存在的字段，查什么都空），要么假绿（grep 一个永不出现的串）。
  两种都是 CTO 明令禁止的「把散文塞进注册表」。

  本件不判红绿，只回答三个问题，并**把证据摆出来**（谁都能复核）：
    ① 原文引用的**文件**还在不在
    ② 原文引用的**字段名**在该文件里还存不存在（jsonl/json 才查；其他类型记"未检"）
    ③ 原文引用的**工具**还在不在
  ⇒ 三条都过 = 「可自动化」；任一不过 = 「原文失效，须先修原文」，**不许硬写用例**。

三态口径：可自动化 / 原文失效 / 未检（查不了就明说，不算通过）

用法：
  python3 tools/sr-acceptance-precheck.py                 # 全量表格
  python3 tools/sr-acceptance-precheck.py --only SR-xxx   # 单条
  python3 tools/sr-acceptance-precheck.py --json          # 机读
  python3 tools/sr-acceptance-precheck.py --selftest      # 自证：故意造失效原文必须被抓
rc：0 全部可自动化 ｜ 1 有原文失效 ｜ 2 注册表缺失
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REG = os.path.join(ROOT, "data/qa/regression-cases.json")

# 原文里会出现的路径形态（保守：只认这些前缀，宁可少认也不要错认）
PATH_RE = re.compile(r"(?:^|[\s`'\"(（])((?:tools|scripts|data|reports|docs|reviews-site|config)/[\w./\-]+\.[a-z0-9]{1,5})")
# `字段名` / 反引号里的标识符（用于 jsonl/json 字段存在性检查）
SHELL_STOP = frozenset((
    "grep", "wc", "head", "tail", "awk", "sed", "cat", "echo", "python3", "python",
    "test", "true", "false", "sort", "uniq", "cut", "tr", "xargs", "find", "ls",
    "curl", "systemctl", "journalctl", "node", "bash", "sh", "git", "diff", "sha256sum",
    "json", "jsonl", "md", "py", "sh", "yml", "yaml", "txt",
))
FILEISH_STOP = frozenset(("tools", "scripts", "data", "reports", "docs", "config"))


def _read_json_lines(p, limit=4000):
    keys = {}
    n = 0
    try:
        with open(p, encoding="utf-8", errors="replace") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                n += 1
                if n > limit:
                    break
                try:
                    d = json.loads(line)
                except Exception:
                    continue
                if isinstance(d, dict):
                    for k in d:
                        keys[k] = keys.get(k, 0) + 1
    except Exception:
        return None, 0
    return keys, n


def _read_json_obj(p):
    try:
        d = json.load(open(p, encoding="utf-8"))
    except Exception:
        return None
    if isinstance(d, dict):
        return list(d)
    if isinstance(d, list):
        out = set()
        for x in d[:200]:
            if isinstance(x, dict):
                out |= set(x)
        return sorted(out)
    return None


def fields_of(p):
    """→ (字段集合, 行数, 形态)；查不了 → (None, 0, 原因)"""
    ext = os.path.splitext(p)[1].lower()
    if ext == ".jsonl":
        keys, n = _read_json_lines(p)
        return (set(keys) if keys is not None else None), n, "jsonl"
    if ext == ".json":
        ks = _read_json_obj(p)
        return (set(ks) if ks else None), 0, "json"
    return None, 0, "非结构化(%s)" % ext



# ★ 2026-12-04 21:5x 修（我自己的判据缺陷）：
#   「未检」原来是单态，它同时装了两种完全不同的情况，责任人相反：
#     a) 原文里**真的没有**可核对对象      ⇒ 责任人 syseng（改原文）
#     b) **本工具认不出**那个对象（命令不是路径 / 带 ~ / 原文断句 / 扩展名不认识）
#                                          ⇒ 责任人是我（改工具，不许派单改原文）
#   不分开的后果（实测）：我把 12 条判「未检」报给 CTO，他准备派 syseng 改 12 条原文；
#   我当场跑通其中 4 条且全绿（pkg-lock / LimitAS+drop-in / plugin-gate / board-entries）。
#   ⇒ 空输出只能证明"没查到"，不能证明"没有"。这条口径对我自己的工具同样成立。
CMD_RE = re.compile(r"`([^`]*?(?:^|\s)((?:journalctl|systemctl|git|grep|sed|curl|python3?|bash|sh|wc|head|lsattr|task-update|dsh-[\w.\-]+))\b[^`]*)`")
TILDE_RE = re.compile(r"`(~/[^`]+)`")
# ★ 2026-12-04 修正（CTO chat-20261204-182322-74f597 §三）：原先只判「末尾是反斜杠」就报断句，
#   结果把 markdown 表格里的**转义竖线** `\|` 误判成续行符：
#     `journalctl … --since -30min \| grep -cE 'core dumped|status=134'`
#   这句是完整的（`\|` 是表格里写竖线的方式，后半句在同一行）。
#   我把「认不出」报成了「原文有缺陷」，差点让 syseng 去改一句本来对的话。
#   口径修正：末尾反斜杠**紧跟竖线**或**位于表格行内**时不算续行。
TRUNC_RE = re.compile(r"(?<![\\|])\\(?![\\|\s]*\|)\s*$")   # 真正的续行反斜杠（排除 \| 转义）


def classify_unverifiable(text):
    """把「本工具认不出」拆成两类，返回 (kind, evidence)。kind ∈ cmd/tilde/trunc/none/unknown"""
    t = text or ""
    if TRUNC_RE.search(t.strip()):
        return "trunc", "原文以 `\\` 续行结束（断在半句）"
    m = CMD_RE.search(t)
    if m:
        return "cmd", "反引号里是命令：%s" % m.group(1)[:48].strip()
    m = TILDE_RE.search(t)
    if m:
        return "tilde", "路径带 ~：%s" % m.group(1)[:48]
    return "unknown", "反引号里既无路径也无命令"



SRC_DOCS = [
    "docs/ipd/TR2/OR-FT-SR分解_基础设施_调度_闭环_V1_陈方端_20261130.md",
]


def _source_vs_stored(sr, stored):
    """源文档 vs 注册表里的 acceptance：区分「原文断句」与「解析后残句」。

    返回 (kind, evidence)，kind ∈ source_trunc / parser_cut / same / unknown
    """
    st = (stored or "").strip()
    if not TRUNC_RE.search(st) and not st.endswith("\\"):
        return "same", ""
    for rel in SRC_DOCS:
        path = os.path.join(ROOT, rel) if not os.path.isabs(rel) else rel
        if not os.path.exists(path):
            continue
        try:
            lines = open(path, encoding="utf-8").read().splitlines()
        except Exception:
            continue
        for ln in lines:
            if sr not in ln:
                continue
            cells = ln.strip("|").split("|")
            if not cells:
                continue
            last = cells[-1].strip()
            # 源行末段若以完整的收尾（不是孤立反斜杠）⇒ 原文完整，是解析切坏的
            if last and not TRUNC_RE.search(last) and not last.endswith("\\"):
                if st[-20:] not in last:
                    return "parser_cut", "存储 %d 字符 / 源行末段 %d 字符" % (len(st), len(last))
                return "same", ""
            return "source_trunc", "源行末段也以反斜杠结束"
    return "unknown", ""


def _verdict(files, files_ok, fields_ok, text, sr=None):
    """三态 → 四态，且**不许把「我认不出」说成「原文不可测」**。

    ★ 2026-12-04 21:5x 二次修正（第一次修正仍然错，这里记下为什么）：
      第一版按「命令 / ~ 路径 / 断句 / 其他」四分类，把非命令型的判成
      「原文无可核对象（须 syseng 改原文）」——**又错了**，实例：
        SR-OPS-BOARD-001-01 的可核对象是**裸文件名** `board-entries.jsonl` + **HTTP 端点** `GET /api/taskboard`，
        我当场跑通并全绿（49 行 0 不合规 + HTTP 200），而分类器仍判「须 syseng 改原文」。
      ⇒ 根因不是分类没分对，是**分类这条路本身走不通**：
        能让人核对的对象形态是开放的（路径/裸文件名/命令/HTTP/grep 正则/字段名/退出码…），
        枚举必然漏。**静态读文本永远无法判定"能不能测"，只有真的去跑一次才能。**
      ⇒ 所以现在的口径只有两条，且都是保守的：
        · 原文**断句**（以 `\\` 续行结束）⇒ 这是文本缺陷，可证明，判「须补全」
        · 其余一切认不出的 ⇒ 判「本工具认不出（**不构成改原文的理由**）」，
          责任在测试席：**先去实跑尝试，跑不动再谈改原文**。
    """
    if files:
        return "引用件在·可进入写用例" if (files_ok and fields_ok) else "原文失效·须先修原文"
    # ★ 2026-12-04 三次修正（CTO chat-20261204-184218-194fa7 §五 逼出来的）：
    #   前两版都把"末尾是孤立反斜杠"一律叫「原文断句」——**错**。
    #   实证：SR-DSH-HEAP-001-01 的源文档 :129 是完整的（215 字符），
    #         坏在解析器 ft-trace-export.py:114 用 line.strip("|").split("|") 不认 `\|` 转义，
    #         把那一行切成 6 段（应 4 段），落进回归集的 acceptance 只剩 57 字符。
    #   ⇒ 两种完全不同的缺陷被我合并成了一类，害得 syseng 被派去改一句本来对的话：
    #       ①「原文断句」= 源文档本身截断（**须 syseng 改**，现在 0 条）
    #       ②「解析后残句」= 源文档完整、但落进注册表时被切坏（**须修解析器**，现在 3 条）
    #   判法：拿 SR id 去源文档里找回原行，比"存储值末尾 20 字符"与"源行末段末尾 20 字符"。
    kind, ev = _source_vs_stored(sr or "", text)
    if kind == "source_trunc":
        return "未检·**原文断句**（源文档本身截断，须 syseng 补全）"
    if kind == "parser_cut":
        return "未检·**解析后残句**（源文档完整，注册表里被切坏 %s ⇒ 须修解析器，不改原文）" % ev
    return "未检·本工具认不出可核形态（**不构成改原文理由**，须实跑尝试后才可定责）"


def analyze(sr, ft, text, seen_files=None):
    files = sorted(set(PATH_RE.findall(text or "")))
    rows = []
    files_ok = True
    fields_ok = True
    checked_fields = []
    for f in files:
        ap = os.path.join(ROOT, f)
        ok = os.path.isfile(ap)
        if not ok:
            files_ok = False
            rows.append(("file", f, "缺", ""))
            continue
        rows.append(("file", f, "OK", ""))
        # 只对结构化 ledger 查字段
        fset, n, form = fields_of(ap)
        if fset is None:
            rows.append(("field", f, "未检", form))
            continue
        # 从原文里挑出"看起来是字段名"的 token，逐个核
        cand = set()
        # 只认**反引号里**的纯标识符 ⇒ 避免把 shell 命令（grep/wc/head）当字段名
        for m in re.finditer(r"`([a-z][a-z0-9_]{2,40})`", text or ""):
            k = m.group(1)
            if k in SHELL_STOP or k in FILEISH_STOP:
                continue
            cand.add(k)
        # 另加「字段=xxx」/「按 xxx 分组」这类中文引导的写法
        for m in re.finditer(r"(?:字段\s*[=＝]\s*|按\s+|读\s+)([a-z][a-z0-9_]{2,40})", text or ""):
            k = m.group(1)
            if k not in SHELL_STOP and k not in FILEISH_STOP:
                cand.add(k)
        for k in sorted(cand):
            if k in fset:
                checked_fields.append((f, k, "在"))
            else:
                fields_ok = False
                rows.append(("field", f, k, "**不在**（当前字段：%s）" % ",".join(sorted(fset)[:8])))
    return {
        "sr": sr, "ft": ft,
        "files": files,
        "files_ok": files_ok,
        "fields_ok": fields_ok,
        "checked_fields": checked_fields,
        "rows": rows,
        "verdict": _verdict(files, files_ok, fields_ok, text, sr),
        "unver": (classify_unverifiable(text) if not files else None),
    }


def load_reg():
    try:
        d = json.load(open(REG, encoding="utf-8"))
    except Exception:
        return None
    return d.get("unautomated") or []


def cmd_report(only=None, as_json=False):
    un = load_reg()
    if un is None:
        print("⏭️  不可判：注册表 %s 不存在，先跑 tools/regression-cases.py" % REG)
        return 2
    items = [u for u in un if (not only or u.get("sr") == only)]
    out = [analyze(u.get("sr"), u.get("ft"), u.get("acceptance") or "") for u in items]
    if as_json:
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return 0 if all(o["verdict"] == "引用件在·可进入写用例" for o in out) else 1

    bad = [o for o in out if o["verdict"] != "引用件在·可进入写用例"]
    n_un = sum(1 for o in out if o["verdict"].startswith("未检"))
    n_fail = sum(1 for o in out if o["verdict"].startswith("原文失效"))
    n_ok = len(out) - n_un - n_fail
    print("未自动化 SR %d 条：**引用件在·可进入写用例** %d ｜ 原文失效 %d ｜ 未检 %d"
          % (len(out), n_ok, n_fail, n_un))
    print("（注：「引用件在」只说明原文引用的文件/字段今天还在，**不等于用例已经能跑**）")
    print()
    for o in out:
        mark = "✅" if o["verdict"] == "引用件在·可进入写用例" else "⚠️"
        print("%s %-30s %-12s %s" % (mark, o["sr"], o["ft"], o["verdict"]))
        for kind, f, st, extra in o["rows"]:
            if st == "OK" or (kind == "field" and st == "在"):
                continue
            print("      %-5s %-42s %s %s" % (kind, f[:42], st, extra))
    # ★ 末行必须是结论行（CTO chat-20261204-180320-0f3190 §2：greenline 规则 B+ 第③态扫到我这里，
    #   原末行是明细表 ⇒ 被判 SKIP。补这一行让 rc 与末行语义一致，人能一眼从日志末行读到结论。）
    n_un = sum(1 for o in out if o["verdict"].startswith("未检"))
    rc = 0 if (not bad and not n_un) else 1
    print()
    print("结论：未自动化 %d 条 ⇒ 可进入写用例 %d ｜ 原文失效 %d ｜ 未检 %d ⇒ %s"
          % (len(out), n_ok, n_fail, n_un,
             "rc=0 全部可进入写用例" if rc == 0 else "rc=1 有 %d 条不可进入写用例（未检不算通过）" % len(bad)))
    # 未检不算通过（NONVACUOUS）：只要有未检就返回 1，别让"查不了"冒充"可自动化"
    return rc


# --------------------------- 自证 ---------------------------
def _st():
    ok = []

    def rep(n, c, d=""):
        ok.append((n, bool(c)))
        print(("  ✅ " if c else "  ❌ ") + n + (("  " + str(d)) if d else ""))

    # 阶1 引用真实文件 + 真实字段 ⇒ 可自动化
    a = analyze("SR-X-1", "FT-X", "`data/dispatch/queue.jsonl` 里 status 字段")
    rep("阶1 引用真实文件+真实字段 ⇒ 引用件在（可进入写用例）",
        a["verdict"] == "引用件在·可进入写用例", a["verdict"])

    # 阶2 引用不存在的文件 ⇒ 必须判"原文失效"
    a = analyze("SR-X-2", "FT-X", "`tools/no-such-tool.py` 输出含 X")
    rep("阶2 引用不存在的文件 ⇒ 原文失效", a["verdict"].startswith("原文失效"), a["rows"][:1])

    # 阶3 ★ 引用真实文件 + **不存在的字段** ⇒ 必须判失效（这就是"假红/假绿"的根源）
    a = analyze("SR-X-3", "FT-X", "`data/dispatch/queue.jsonl` 按 fingerprint 分组")
    rep("阶3 引用真实文件但字段不存在 ⇒ 原文失效（本单实测踩过的坑）",
        a["verdict"].startswith("原文失效"), a["rows"][:1])

    # 阶4 非结构化文件 ⇒ 字段记"未检"，不许当通过也不许当失败
    a = analyze("SR-X-4", "FT-X", "输出含 X，不出现 Y")
    rep("阶4 ★原文里一个路径都认不出 ⇒ 未检，绝不判可自动化（NONVACUOUS）",
        a["verdict"].startswith("未检"), a["verdict"])

    # 阶4b 三阶：把"认不出路径"强行当通过 ⇒ 必须被阶4 抓到（这里验证反向：造一个能认出路径的最小反例）
    a2 = analyze("SR-X-4b", "FT-X", "`tools/regression-run.py` 输出含 X")
    rep("阶4b 三阶反证：能认出真实路径时不得判未检（证明阶4 的红只来自空集）",
        not a2["verdict"].startswith("未检"), a2["verdict"])

    # 阶5 引用真实存在但**非结构化**的文件 ⇒ 字段记"未检"，既不算通过也不算失败
    a = analyze("SR-X-5", "FT-X", "`docs/02-org/总裁裁决上台纪律_V1.md` 里有一段")
    rep("阶5 非结构化文件 ⇒ 字段记未检（明说查不了，不冒充通过）",
        any(r[2] == "未检" for r in a["rows"]) and a["verdict"] == "引用件在·可进入写用例", a["rows"][:1])

    print("\n自证：%d/%d 通过" % (sum(1 for _, c in ok if c), len(ok)))
    return 0 if all(c for _, c in ok) else 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--only")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return _st()
    return cmd_report(a.only, a.json)


if __name__ == "__main__":
    sys.exit(main())
