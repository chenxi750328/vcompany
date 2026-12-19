#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判据件自污染扫描：喂进去的自由文本，不许包含你随后要 grep 的 token

## 事故原型（陈正齐 2026-11-29T15:38，他自己记的）
他验证「6 个类别是否都挂上模板」时，用全文匹配 `E_NO_TEMPLATE` 判"被拒"，
而那八个字**出现在他自己写给工具的 `--note` 里**（"若某类别未进映射表，则必被 E_NO_TEMPLATE 拒"）。
于是输出里冒出「拒:E_NO_TEMPLATE」，看起来像 5 个类别都没修好 —— **错的是判据，不是被测件**。
他自己说这条当天犯了三次。

## 判据
对每个 `tools/_test-*.py`：
  A 面：**注入面** —— 作为 `--note/--doc/--title/--reason/--text` 等自由文本传入的字面量，
        或赋给 `note = "…" / doc = "…"` 的字面量里出现了形如 `E_[A-Z_]{3,}` / 明确错误码 token 的字面量
  B 面：**判据面** —— 同一文件里对同一个 token 做 `"X" in out` / `"X" not in out` / `grep X`
  A ∩ B ≠ ∅ ⇒ 该 token 的判据**可能被自己的输入污染** ⇒ FINDINGS（rc=3），逐条给出 token + 行号

★ 为什么不做成"禁止出现"：字面量出现在夹具里是**正当的**（就是要造一条含错误码的行）。
  污染只在"同一个 token 既注入又被断言"时成立 —— 所以本件只报交集，不报单面。
★ 也不报"断言锚行"那种良性格（锚 = `^\\[stage\\] 拒因`）：它们匹配的是机器生成的前缀。

## rc
  0 无交集（绿）｜3 有交集（FINDINGS）｜4 没有可扫文件（不可判）｜20 用法拒
"""
import argparse
import json
import os
import re
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOK = re.compile(r"E_[A-Z][A-Z_]{2,}")
FREE_ARGS = ("--note", "--doc", "--title", "--reason", "--text", "--why", "--body")
ANCHOR = re.compile(r"\^|\\\[|startswith\(")


TRIPLE_D = '"' * 3
TRIPLE_S = "'" * 3
TRIPLES = (TRIPLE_D, TRIPLE_S)


def _code_lines(src):
    """剥掉注释与 docstring，但保留行号。

    ★ 我第一版没剥，于是 `_test-empty-text-guard.py` 被误报：
      命中的是它 docstring 里那句「且**没有任何一次带 --text 的投递**」——
      **说明文字被当成了注入**。这正是本件要防的那种错，出现在本件自己身上。
    """
    out, in_tri = [], False
    for ln in src.splitlines():
        # ★ 任何三引号区（docstring **或** 夹具字符串常量）都整段剥掉。
        #   理由（本件自己踩的）：判据件常把"坏夹具"写成三引号常量再落盘，
        #   扫描器若把那段的字面量当成本文件的代码，就会**把自己写的夹具当成自己的污染** ——
        #   实测 `_test-lint-token-contamination.py` 就这样被自己报了（注入行 56 / 断言行 59 都在夹具里）。
        #   代价（明说）：若有人真的用三引号常量给工具注入 note，本件看不见 —— 这是已知的漏，不装作没有。
        n_tri = sum(ln.count(t) for t in TRIPLES)
        if n_tri:
            if n_tri % 2 == 1:
                in_tri = not in_tri
            out.append("")
            continue
        if in_tri:
            out.append("")
            continue
        out.append(re.sub(r"#.*$", "", ln))
    return out


def scan(path):
    src = open(path, encoding="utf-8").read()
    lines = _code_lines(src)
    injected, asserted = {}, {}
    for i, ln in enumerate(lines, 1):
        toks = set(TOK.findall(ln))
        if not toks:
            continue
        # A 面：自由文本注入（参数形式，或 note=/doc= 赋值）
        if any(a in ln for a in FREE_ARGS) or re.search(r"\b(note|doc|title|reason|body)\s*=\s*[\"']", ln):
            for t in toks:
                injected.setdefault(t, []).append(i)
        # B 面：判据（in out / not in out / grep）
        if re.search(r"\bin\s+(out|raw|stdout|_o|res)\b|\bnot\s+in\s+(out|raw|stdout)", ln) or "grep" in ln:
            if ANCHOR.search(ln):
                continue          # 锚行（^… / startswith）属于良性格，不算污染面
            for t in toks:
                asserted.setdefault(t, []).append(i)
    both = sorted(set(injected) & set(asserted))
    return {"file": os.path.relpath(path, BASE), "injected": injected, "asserted": asserted,
            "contaminated": [{"token": t, "injected_lines": injected[t], "asserted_lines": asserted[t]}
                             for t in both]}


def main():
    ap = argparse.ArgumentParser(description="判据件自污染扫描")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--glob-dir", default=os.path.join(BASE, "tools"))
    a = ap.parse_args()
    if not os.path.isdir(a.glob_dir):
        print(json.dumps({"rc": 4, "why": "扫描目录不存在"}, ensure_ascii=False))
        return 4
    files = sorted(os.path.join(a.glob_dir, f) for f in os.listdir(a.glob_dir)
                   if f.startswith("_test-") and f.endswith(".py"))
    if not files:
        print(json.dumps({"rc": 4, "why": "没有可扫的判据件"}, ensure_ascii=False))
        return 4
    rows = [r for r in (scan(f) for f in files) if r["contaminated"]]
    out = {"measured_at": __import__("datetime").datetime.now().astimezone().isoformat(timespec="seconds"),
           "scanned_n": len(files), "contaminated_files_n": len(rows), "rows": rows,
           "criterion": "同一 token 既作为自由文本注入、又被同文件断言 ⇒ 可能被自己的输入污染",
           "rc": 3 if rows else 0}
    if a.json:
        print(json.dumps(out, ensure_ascii=False, indent=1))
        return out["rc"]
    print("判据件自污染扫描 ｜扫 %d 件 ｜命中 **%d** 件" % (len(files), len(rows)))
    for r in rows:
        print("  ⚠️  %s" % r["file"])
        for c in r["contaminated"]:
            print("      %-28s 注入行 %s ｜ 断言行 %s"
                  % (c["token"], c["injected_lines"], c["asserted_lines"]))
    if not rows:
        print("  ✅ 无『既注入又断言』的 token")
    print("  时刻 %s" % out["measured_at"])
    return out["rc"]


if __name__ == "__main__":
    sys.exit(main())
