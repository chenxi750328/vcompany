#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""散文里的「N 行」会不会过期 —— 扫全仓对某件的行数引用，逐条与现值对账。

## 从哪来（陈方弦 2026-11-30T05:05 §七 未核项）
```
他给契约加了规范块（202 → 213 行），并自己挂了一条未核：
  「202→213 行这个变化会让别处引用『202 行』的地方失效，我未扫全仓引用」
★ 这一类过期的共性：**数字写进散文时是准的，写完之后件还在长，而散文不会自己回来改。**
  它比"算错"更隐蔽：算错是当时就错；过期是**当时对、后来错**，任何人复查都查不出"何时错的"。
```

## 判据
```
对给定目标件，扫 scan 目录里所有文本，取同时出现〔目标件标识〕与〔N 行/N 条/N 字符〕的行，
与 `wc -l` 现值比较：
  · 一致 ⇒ 记 FRESH
  · 不一致 ⇒ 记 STALE（逐条给 文件:行号 / 声称 / 现值 / 时间戳无法证明的那一味）
  · 该行同时含 `ts`/`时刻`/`@<ISO>` 之类 ⇒ 仍记 STALE，但标注「带时刻的旧读数」——
    **带时刻不等于免死**：读者只会读那个数，不会读它旁边的时刻。
★ rc=0 无过期｜rc=3 有过期｜rc=22 全仓没有对它的行数引用（空跑，不许绿）

用法：
  python3 tools/doc-count-stale.py --doc reports/predicates/判据件契约_V1.md
  python3 tools/doc-count-stale.py --doc <path> --scan docs reports data --json
"""
import argparse
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RC = {"OK": 0, "FINDINGS": 3, "NOT_MEASURED": 22, "USAGE": 64}
SKIP_DIRS = {".git", "node_modules", "__pycache__", "venv", ".venv", "sessions", ".worktrees",
             # ★ 追加只读台账：**历史陈述不是过期，是不可改**。
             #   把它们算进来 = 用不相干的语料定罪（陈方弦 §三 的错，我立刻自己犯了一次）。
             "dispatch"}
SKIP_FILES = {"task-registry.jsonl", "chats.jsonl", "claims.jsonl", "flow-members.jsonl"}
# ★ 纪律：**历史其实不是过期** —— 记忆流/备份是"当时这么写"的记录，回改它等于篡改台账。
#   所以它们单列一类 `历史读数`（印出来，但不进坏项）。只有**活文档**里的旧数才是真过期。
HISTORICAL = ("data/", "reports/backup/", "reports/post-check-audit/")
NEAR = 28          # 数字与件名必须挨得够近
SEP = "；;。，,、|"  # ★ 且两者之间不得有分句符：有分句符 ⇒ 那是另一个断言里的数字
#   实证（我的 ⑤ 号夹具）："`target_doc.md` 有 50 行；另 16 行是别的表" —— 16 与件名同处一行、
#   距离也在窗内，但一个「；」把它切到了另一个断言里。**距离不是句法。**
TEXT_EXT = {".md", ".txt", ".jsonl", ".json", ".py", ".yml", ".yaml", ".html"}
# 声称：N 行（允许 **加粗** 与空格、以及 `N 行` 反引号包着）
NUM_LINE = re.compile(r"(?<![\d.])(\d{2,6})\s*行")


def actual_lines(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return sum(1 for _ in f)
    except Exception:
        return None


def aliases(doc):
    base = os.path.basename(doc)
    stem = base.split("_")[0]
    out = {base, base.replace(".md", ""), stem}
    # 中文别名：文件名里 §/CH 之类不参与；额外允许"契约件""判据件契约"这类短称由调用方 --alias 补
    return {a for a in out if a and len(a) >= 4}


def scan(doc, dirs, extra_aliases=(), root=None):
    d = os.path.abspath(doc)
    now = actual_lines(d)
    if now is None:
        return None, "目标件读不到: %s" % doc
    al = aliases(d) | set(extra_aliases)
    hits, hist, fresh = [], [], 0
    for _d0 in dirs:      # ← 原变量名 root 与形参 root 同名，遮蔽后恒扫空目录（我自己踩的）
        for dp, dns, fns in os.walk(os.path.join(root or ROOT, _d0)):
            dns[:] = [x for x in dns if x not in SKIP_DIRS]
            for fn in fns:
                if os.path.splitext(fn)[1] not in TEXT_EXT:
                    continue
                p = os.path.join(dp, fn)
                if os.path.abspath(p) == d:
                    continue
                try:
                    txt = open(p, encoding="utf-8", errors="replace").read()
                except Exception:
                    continue
                if fn in SKIP_FILES:
                    continue
                if not any(a in txt for a in al):
                    continue
                for i, line in enumerate(txt.splitlines(), 1):
                    if not any(a in line for a in al):
                        continue
                    # ★ 只有在"件名附近"出现的「N 行」才算对它的行数声称。
                    #   一行里可能同时有件名和十来个别的数字（聊天 JSON 就是这样），
                    #   不设邻近窗 ⇒ 把"16 行""14 行"这种无关数字判成过期读数（我第一版就这样）。
                    _spots = [line.find(a) for a in al if a in line]
                    for m in NUM_LINE.finditer(line):
                        _tied = False
                        for sp in _spots:
                            if sp > m.start() or m.start() - sp > NEAR:
                                continue
                            if any(c in SEP for c in line[sp:m.start()]):
                                continue
                            _tied = True
                            break
                        if not _tied:
                            continue
                        n = int(m.group(1))
                        _rel = os.path.relpath(p, root or ROOT)
                        if n == now:
                            fresh += 1
                        elif _rel.startswith(HISTORICAL):
                            hist.append({"file": _rel, "line": i, "claimed": n, "actual": now,
                                         "text": line.strip()[:100]})
                        else:
                            hits.append({
                                "file": _rel, "line": i,
                                "claimed": n, "actual": now,
                                "has_ts": bool(re.search(r"@?\d{4}-\d{2}-\d{2}T?\d{0,2}", line)),
                                "text": line.strip()[:120],
                            })
    return {"actual": now, "fresh": fresh, "stale": hits, "historical": hist}, None


def main():
    ap = argparse.ArgumentParser(description="散文里的「N 行」与现值对账")
    ap.add_argument("--doc", required=True)
    ap.add_argument("--scan", nargs="*", default=["docs", "reports", "data"])
    # 注：--root 只影响扫描范围，不影响目标件的绝对路径
    ap.add_argument("--alias", nargs="*", default=[])
    ap.add_argument("--root", default=None, help="扫描根（测试用；默认仓库根）")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    if not os.path.exists(a.doc):
        print("rc=22 未测到：目标件不存在 %s" % a.doc)
        return RC["NOT_MEASURED"]
    res, err = scan(a.doc, a.scan, a.alias, a.root)
    if err:
        print("rc=22 未测到：%s" % err)
        return RC["NOT_MEASURED"]
    stale = res["stale"]
    # ★ 只有历史读数 ≠ 未测到：我们确实测了，测到的全是台账里的旧陈述（不可改，也不算过期）。
    if not stale and not res["fresh"] and not res.get("historical"):
        print("rc=22 未测到：全仓没有任何对 %s 的行数引用（空跑不许算绿）" % os.path.basename(a.doc))
        return RC["NOT_MEASURED"]
    rc = RC["FINDINGS"] if stale else RC["OK"]
    if a.json:
        print(json.dumps(dict(res, rc=rc), ensure_ascii=False, indent=1))
    else:
        print("域=doc行数｜坏项=%d｜通过=%d｜现值 %d 行｜历史读数 %d（台账/记忆，不算过期）"
              % (len(stale), res["fresh"], res["actual"], len(res.get("historical") or [])))
        for s in stale:
            print("  ❌ %s:%d 声称 %d 行（现值 %d）%s｜%s"
                  % (s["file"], s["line"], s["claimed"], s["actual"],
                     "〔带时刻的旧读数〕" if s["has_ts"] else "", s["text"]))
        if not stale and not res["fresh"]:
            print("rc=0｜活文档无引用；只有 %d 条历史读数（记忆/备份，按台账不可改，不判过期）"
                  % len(res.get("historical") or []))
        else:
            print("rc=%d｜%s" % (rc, "有过期读数" if stale else "引用与现值全部一致"))
    return rc


if __name__ == "__main__":
    sys.exit(main())
