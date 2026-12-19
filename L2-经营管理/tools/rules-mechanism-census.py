#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""rules-mechanism-census.py —— 规则正文点名的机制，仓里到底有没有。

来由（2026-11-30T01:5x，陈方弦 §9.450 判据 1 + 我核 R-20261215）：
  R-20261215 正文点名的 5 个机制（--retract-case / retracted_index / retracted=[...] /
  E_CASES_RETRACTED / E_TASK_HASH_MISMATCH）**全仓 0 命中**，而 status=approved、enforcement=None。
  ⇒ "名字可以写进正文，机制不能" —— 这条现在是机检的，不再是某人的自觉。

做法：
  ① 从每条**已批**规则正文里抽"看起来像机制"的 token：
     反引号内的标识符 / E_ 大写错误码 / --flag / snake_case 字段名
  ② 在全仓（tools/ scripts/ config/ plugins/ docs/ rules/ + 运行期 ~/.dsh-02）grep 该 token
  ③ 输出：每条规则「点名 n / 缺 m」，缺的逐条列出 token
  ④ 有缺口的规则，若无载体（enforcement 为空或指向不存在）⇒ 标 `should_mark=待实现`

rc：0 全绿｜3 有缺口（逐条列出）｜22 未测到
★ 本件只报事实，不改 registry、不改注入件。
"""
import argparse, glob, json, os, re, sys, time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKIP_DIRS = {"node_modules", ".git", "__pycache__", ".venv", "venv", "docs-site",
             # ★ 第三层自我命中：运行期 storages 下有 sessions/ memory/ docs/ 等目录，
             #   里面存着我自己的对话与记忆文本（提到过那几个 token）⇒ 又被当成"机制存在"。
             #   这些是**记录**，不是**实现**。
             "sessions", "memory", "docs", "rules"}
# ★ 2026-11-30T01:5x 第一版错在：把 rules/ docs/ reports/ 也进了语料 ⇒ 规则正文自己命中自己，
#   于是"点名了机制在仓里有没有"变成"这句话抄了它自己"——**全绿是假绿**（第一次跑报 0 缺口）。
#   ⇒ 语料只放**实现面**：代码/配置/部署/运行期台账。文档与规则文本不算"机制存在"。
SCAN_SUBDIRS = ["tools", "scripts", "config", "plugins", "llm-proxy", "deploy"]

BACKTICK = re.compile(r"`([^`\n]{2,60})`")
ERRCODE = re.compile(r"\b(E_[A-Z][A-Z0-9_]{3,40})\b")
FLAG = re.compile(r"(--[a-z][a-z0-9]*(?:-[a-z0-9]+){0,3})\b")
SNAKE = re.compile(r"\b([a-z][a-z0-9]*(?:_[a-z0-9]+){1,4})\b")

# 抽出来但显然不是"机制"的词（通用词/动作词），保留源在注释里以便复核
STOP = {
    "append_only", "or_", "verified_by", "rework_owner", "self_verdict", "no_reply",
    "acked_no_reply", "acked_running", "cannot_start", "exit_code", "status_after",
    "change_history", "by_session", "spec_constraints", "task_id", "chat_id",
    "session_id", "run_id", "sub_type", "dedup_key", "owner_seat",
}


def _corpus():
    """把所有可检索文件读成 (path, text) 列表（一次加载，避免每条规则重扫）。

    ★ 返回 (corpus, unjudged)：`unjudged` 是**读不出实现面**的文件（.py 解析失败）。
      它们不算"有"，也不算"没有"——是 ⬜ 未判。
    """
    out = []
    unjudged = []
    # ★ 2026-11-30T03:0x（陈方弦 §9.465 判据 4：**排除清单是绿的前置条件**）：
    #   原来只说"语料件 1439"，读者无从知道排除了什么。⇒ 分档计数，且必须印出来。
    #   `excluded` 的键就是"排谁"，值就是"多少件"；`unvisited` 记"根本没进去的目录"。
    excluded = {}
    unvisited = []
    # ★ 2026-11-30T03:1x（陈方弦 §9.468 判据 1/2/3：**绿会过期，而过期不是错**）：
    #   "每一步都对，结论自己腐烂"这种错唯一的痕迹是**时间戳**。⇒ 域的新鲜度必须随绿一起印出来。
    #   否则我今天报的"0 缺口"，明天可能因为别人往这个域写了实现而变成错的，而我没有一步做错。
    newest = [0.0, ""]
    recent_n = [0]

    def _ex(reason):
        excluded[reason] = excluded.get(reason, 0) + 1

    roots = [os.path.join(ROOT, s) for s in SCAN_SUBDIRS]
    roots.append(os.path.expanduser("~/.dsh-02/storages"))
    for r in roots:
        if not os.path.isdir(r):
            unvisited.append(r)
            continue
        for dp, dns, fns in os.walk(r):
            for d in list(dns):
                if d in SKIP_DIRS:
                    _ex("dir:" + d)
            dns[:] = [d for d in dns if d not in SKIP_DIRS]
            for fn in fns:
                # ★ 第四层自我命中：本件的**判据件**里写了那 4 个 token 作一阶控制，
                #   于是"测试提到过"又被算成"机制存在"（第三次假绿）。
                #   ⇒ 判据件是控制与夹具，不是实现；语料排除 `_test-` / `_mut_` 前缀。
                if fn.startswith(("_test-", "_mut_")):
                    _ex("file:_test-|_mut_")
                    continue
                if not fn.endswith((".py", ".sh", ".json", ".jsonl", ".md", ".yml", ".yaml", ".js", ".mjs", ".service", ".timer")):
                    continue
                p = os.path.join(dp, fn)
                # ★ 第二层自我命中：本件 docstring 里列了那 5 个缺失 token 作为例子，
                #   于是"仪器测自己"把我自己的注释当成"机制存在"（第二次假绿）。
                #   ⇒ 语料永远排除本件自身。
                if os.path.abspath(p) == os.path.abspath(__file__):
                    _ex("file:self")
                    continue
                try:
                    _mt = os.path.getmtime(p)
                    if _mt > newest[0]:
                        newest[0], newest[1] = _mt, p
                    if time.time() - _mt <= 3600:
                        recent_n[0] += 1
                    if os.path.getsize(p) > 3_000_000:
                        _ex("file:oversize")
                        continue
                    raw = open(p, encoding="utf-8", errors="replace").read()
                    if fn.endswith(".py"):
                        code = _code_only(raw)
                        if code is None:
                            _ex("file:unparsable")
                            unjudged.append(p)
                            continue
                        out.append((p, code))
                    else:
                        out.append((p, raw))
                except Exception as e:
                    # ★★ 2026-11-30T03:1x 现形：我刚给这里加了 mtime 读取，忘了 `import time`
                    #   ⇒ 每个文件都抛 NameError ⇒ 本行 `continue` **把它们全静默丢掉** ⇒ 语料 0 件
                    #   ⇒ 主程序照常报「有缺名 16」（把"读不到"当成了"缺"）。**一个 NameError 变成了 16 个假缺口。**
                    #   修法：① 错误必须计数并印出（file:error:<类型>）② 语料为空 ⇒ rc=22 未测到，不是"有缺名"。
                    #   这正是我今晚立的 §9.448 判据 5（异常 ⇒ None = 没判）在我自己件里的第七次违反。
                    _ex("file:error:" + type(e).__name__)
                    continue
    return out, unjudged, {"excluded": excluded, "unvisited": unvisited,
                           "newest": (newest[1], newest[0]), "recent_1h": recent_n[0]}


def _code_only(src):
    """★ 2026-11-30T02:00 第五次假绿的修法：**注释里提到 ≠ 实现**。

    实测：`rc_namespace` 在全仓唯一命中是 tools/rules-render.py:53 的注释——
    那是我写"R-20261221 原文被注入成 rc_names 前缀"时留下的说明。于是"机制存在"变成
    "有人写过一句关于它的话"。⇒ .py 件只用 **AST 里的名字 + 非 docstring 的字符串常量**
    （argparse 的 `add_argument("--retract-case")` 属字符串常量，注释与 docstring 不算）。
    """
    import ast
    try:
        tree = ast.parse(src)
    except Exception:
        # ★★★ 2026-11-30T02:4x（陈方弦纠正我第 5 次假绿的修法）：
        #   我原来写"解析失败退回原文，宁可多算一次存在" —— **那是个二元选择，两个方向都是同一个错**：
        #     映射成"存在" ⇒ 一个解析不了的文件静默算作已实现（假绿）
        #     映射成"缺"   ⇒ 报假缺口（假红）
        #   正确答案是第三态：**⬜ 未判**（此文件里有没有这个 token，我不知道）。
        #   这正是我今晚自己立的 §9.448 判据 5「异常 ⇒ None = 没判」——
        #   **我教给别人的那条，我自己的仪器没用。**
        return None
    parts = []
    doc_nodes = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            body = getattr(node, "body", None) or []
            if body and isinstance(body[0], ast.Expr) and isinstance(getattr(body[0], "value", None), ast.Constant) \
                    and isinstance(body[0].value.value, str):
                doc_nodes.add(id(body[0].value))
    for node in ast.walk(tree):
        if isinstance(node, ast.Name):
            parts.append(node.id)
        elif isinstance(node, ast.Attribute):
            parts.append(node.attr)
        elif isinstance(node, ast.arg):
            parts.append(node.arg)
        elif isinstance(node, ast.keyword) and node.arg:
            parts.append(node.arg)
        elif isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in doc_nodes:
            parts.append(node.value)
    return "\n".join(parts)


def tokens_of(text):
    toks = []
    for m in BACKTICK.findall(text or ""):
        toks += re.findall(r"[A-Za-z_][A-Za-z0-9_.\-]{2,60}", m)
    toks += ERRCODE.findall(text or "")
    toks += FLAG.findall(text or "")
    toks += SNAKE.findall(text or "")
    seen, out = set(), []
    for t in toks:
        t = t.strip(".")
        if len(t) < 3 or t in STOP or t in seen:
            continue
        seen.add(t)
        out.append(t)
    return out


def exists(tok, corpus, unjudged=None):
    """词边界命中算存在（不用 in / startswith：`rc_names` 会冒充 `rc_namespace`）。

    三态：True 找到｜False 实现面里没有且**没有未判文件**｜None ⬜ 未判（有文件读不出实现面）
    """
    pat = re.compile(r"(?<![A-Za-z0-9_])%s(?![A-Za-z0-9_])" % re.escape(tok))
    for _, txt in corpus:
        if pat.search(txt):
            return True
    if unjudged:
        return None
    return False


def classify(rules, corpus, unjudged=None):
    """把「点名 n / 缺 m / 载体 / gap_kind」算成行（主程序与判据件共用一份口径）。

    三分（陈方弦 §9.457 判据 ④）：
      unimplemented      点名了机制，仓里找不到     ⇒ 实现缺
      unregistered       点名的都在，但字段空着     ⇒ 登记缺
      no_mechanism_named 一个机制名都没点           ⇒ 判据面缺（先写"谁来管"）
    """
    rows = []
    for r in rules:
        toks = tokens_of(str(r.get("text") or ""))
        verdicts = {t: exists(t, corpus, unjudged) for t in toks}
        missing = [t for t, v in verdicts.items() if v is False]
        unknown = [t for t, v in verdicts.items() if v is None]
        enf = str(r.get("enforcement") or "").strip()
        if unknown:
            # ⬜ 未判优先：有读不出实现面的文件时，"找不到"不能算缺口，也不能算有
            gap = "unjudged"
        elif missing:
            gap = "unimplemented"
        elif not enf and toks:
            gap = "unregistered"
        elif not enf and not toks:
            gap = "no_mechanism_named"
        else:
            gap = None
        rows.append({"id": r.get("id"), "kind": r.get("kind"), "named": len(toks),
                     "missing": missing, "unknown": unknown,
                     "enforcement": enf or None, "gap_kind": gap,
                     "should_mark": gap in ("unimplemented", "no_mechanism_named")})
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--only", help="只看某个规则 id")
    ap.add_argument("--corpus-stats", action="store_true")
    a = ap.parse_args()
    reg = json.load(open(os.path.join(ROOT, "rules", "registry.json"), encoding="utf-8"))
    rules = [r for r in reg.get("rules", []) if r.get("status") in ("approved", "effective")]
    if a.only:
        rules = [r for r in rules if r.get("id") == a.only]
    if not rules:
        print("rc=22 未测到：没有已批规则（或用 --only 指了不存在的 id）")
        return 22
    corpus, unjudged, excl = _corpus()
    # ★ 只用一份实现：分类逻辑在 classify()（原来的内联副本已删 —— 同一判据两份实现，
    #   改一处等于没改，这是我今晚自己立的 §9.439）
    rows = classify(rules, corpus, unjudged)
    if not corpus and not unjudged:
        print("rc=22 未测到：语料 0 件（读不到任何实现面）—— 这不是\"全绿\"，也不是\"有缺口\"")
        print("  排除/错误清单：%s" % ("、".join("%s %d" % (k, v) for k, v in sorted(excl["excluded"].items())) or "无"))
        return 22
    bad = [x for x in rows if x["missing"]]
    if a.json:
        print(json.dumps({"rules": len(rows), "corpus_files": len(corpus),
                          "unjudged_files": len(unjudged),
                          "excluded": excl["excluded"], "unvisited": excl["unvisited"],
                          "domain_freshness": {"newest": os.path.relpath(excl["newest"][0], ROOT) if excl["newest"][0] else None,
                                               "newest_age_min": round((time.time() - excl["newest"][1]) / 60, 1) if excl["newest"][0] else None,
                                               "files_written_1h": excl["recent_1h"]},
                          "unjudged_sample": [os.path.relpath(x, ROOT) for x in unjudged[:5]],
                          "rules_with_missing": len(bad),
                          "should_mark": [x["id"] for x in rows if x["should_mark"]],
                          "gap_kind": {x["id"]: x["gap_kind"] for x in rows if x["gap_kind"]},
                          "rows": rows,
                          "rc": 3 if bad else 0}, ensure_ascii=False, indent=1))
        return 3 if bad else 0
    if a.corpus_stats:
        print("语料件数", len(corpus))
    print("已批规则 %d｜有缺名 %d｜未判 %d｜标『待实现』%d｜语料件 %d｜未判件 %d"
          % (len(rows), len(bad), sum(1 for x in rows if x["gap_kind"] == "unjudged"),
             sum(1 for x in rows if x["should_mark"]), len(corpus), len(unjudged)))
    # ★ 绿会过期（陈方弦 §9.468 判据 1/3）：域里最近有没有人写，必须与绿同屏
    if excl["newest"][0]:
        _age = (time.time() - excl["newest"][1]) / 60
        print("  域新鲜度：最近写入 %s（%.0f 分钟前）｜近 1 小时被写入 %d 件 ⇒ 本绿的有效期以此刻为界"
              % (os.path.relpath(excl["newest"][0], ROOT), _age, excl["recent_1h"]))
    # 排除清单必须印（陈方弦 §9.465 判据 4：说不出排除了什么，全绿只等于"我提到过它"）
    print("  排除清单：%s｜未进入的根：%s"
          % ("、".join("%s %d" % (k, v) for k, v in sorted(excl["excluded"].items())) or "无",
             "、".join(os.path.basename(x) for x in excl["unvisited"]) or "无"))
    if unjudged:
        print("  ⬜ 未判件（.py 解析失败，既不算有也不算没有）：%s"
              % ", ".join(os.path.relpath(x, ROOT) for x in unjudged[:4]))
    for x in sorted(bad, key=lambda y: -len(y["missing"]))[:12]:
        print("  %-16s 点名 %-2d 缺 %-2d 载体=%-22s %-18s %s"
              % (x["id"], x["named"], len(x["missing"]), str(x["enforcement"])[:22],
                 x["gap_kind"] or "-", ",".join(x["missing"][:4])))
    # 登记缺/判据面缺 也要印出来（它们不在 missing 里，但同样是缺口）
    for gk in ("unregistered", "no_mechanism_named"):
        ids = [x["id"] for x in rows if x["gap_kind"] == gk]
        if ids:
            print("  [%s] %d 条：%s" % (gk, len(ids), ",".join(ids)))
    rc = 3 if bad else 0
    print("rc=%d｜%s" % (rc, "有缺口（逐条见上）" if rc == 3 else "全绿：已批规则点名的机制都在仓里"))
    return rc


if __name__ == "__main__":
    sys.exit(main())
