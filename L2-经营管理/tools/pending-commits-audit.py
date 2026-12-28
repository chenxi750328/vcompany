#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""TSK-DEL-0736：**第二本账有没有人读** —— 待提交清单的分诊表（读侧）。

病（VP 2026-11-29T12:58 实测）：`reports/pending-commits.jsonl` 84 条，
  E_ADD_FAILED 53 / E_COMMIT_FAILED 22 / E_INDEX_LOCKED 3 / None 6；读取方只有 write_commit.py + 2 个判据件；
  `config/ scripts/` **0 处排班** ⇒ 这是一本**只写不读**的账。
  根因若不分诊，56 条可自动重试的锁竞争与 4 条真正要人改的 pathspec 在账上**同形**。

本件回答四件事（每件都带分子分母，不报孤零零一个数）：
  ① **分诊**：code × 根因（index_lock / tag_label / pathspec / no_detail / other）
  ② **可自动 vs 要人**：锁竞争能退避重试；标签/路径/无 detail 要人或要改代码
  ③ **核销**：`kind=resolve`（按条数）与 `kind=resolve_paths`（按路径）都算，且**分开报**
  ④ **到底落地了没**：`landed_by_content` —— 拿记录里的 `sha8`（sha256 前 8）与**当前 HEAD 的内容**比，
     相等 ⇒ 那次 commit 失败但改动后来进了仓（"账上的失败"不等于"没落地"）。

用法：python3 tools/pending-commits-audit.py [--json] [--ledger PATH]
退出码：0 清单为空 ｜3 存在未核销且要人处置的记录 ｜4 只存在可自动重试的（不可判"已处理"）
"""
import argparse
import collections
import hashlib
import json
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT = os.environ.get("PENDING_COMMITS", os.path.join(ROOT, "reports", "pending-commits.jsonl"))
RESOLVE_KINDS = ("resolve", "resolve_paths")


def _rows(path):
    out = []
    if not os.path.exists(path):
        return out
    for ln in open(path, encoding="utf-8", errors="ignore"):
        ln = ln.strip()
        if not ln:
            continue
        try:
            out.append(json.loads(ln))
        except Exception:                                          # noqa: BLE001
            out.append({"kind": "unparsable", "detail": ln[:80]})
    return out


def root_cause(row):
    """按 detail 分根因。**口径写在这里，不靠调用方猜**（diagnosis 必须能复算）。"""
    d = str(row.get("detail") or "")
    if "index.lock" in d:
        return "index_lock"
    if ("标签" in d) or ("label" in d) or ("commit-msg" in d) or ("TAG" in d):
        return "tag_label"
    if "did not match any file" in d or "pathspec" in d:
        return "pathspec"
    if not d.strip() or d.strip() == "None":
        return "no_detail"
    return "other"


def auto_fixable(cause):
    """锁竞争是**瞬时并发**：可退避重试（现在 add/commit 两处都已重试）。
    其余两种都不是"再试一次就好"：标签要改提交信息、pathspec 要改路径。"""
    return cause == "index_lock"


# 根因的**代码侧状态**（不是"这条记录的状态"）：原因已被修掉的存量记录，不需要任何人再处理。
# ★ 为什么要分开：18 条 `tag_label` 是 `[落盘即提交]` 那个中文标签造成的，MECH_TAG 修完之后**不可能再产生**；
#   把它与"仍在发生"的锁竞争混在一张待办里 ⇒ 人会去修一个已经修好的东西（与 skip⇒2 那条同罪：
#   "我选择不测"被写成"环境坏了"⇒ 环境席去查一个从没坏过的东西）。
CAUSE_CODE_STATE = {
    "tag_label": ("fixed_in_code", "MECH_TAG（ASCII [MECH-LANDING]）落地后不可能再产生；存量仅作历史"),
    "index_lock": ("still_possible", "并发仍在：add/commit 两处已有限重试，用尽仍会落这条码"),
    "pathspec": ("still_possible", "路径写错由调用方产生，工具无法自愈"),
    "no_detail": ("still_possible", "没有 detail ⇒ 连根因都判不了（要么补 detail，要么这条记录无效）"),
    "other": ("unknown", "未分类 ⇒ 必须先看清楚，不许留在 other 里"),
}


def cause_state(cause):
    return CAUSE_CODE_STATE.get(cause, ("unknown", "未分类"))


def head_content_sha8(rel):
    """该路径在 **HEAD** 的内容 sha256 前 8（与本清单记的 sha8 同算法）。
    取不到（不在 HEAD / 不在仓里）⇒ None（**不判 ≠ 没落地**）。"""
    r = subprocess.run(["git", "-C", ROOT, "show", "HEAD:%s" % rel], capture_output=True)
    if r.returncode != 0:
        return None
    return hashlib.sha256(r.stdout).hexdigest()[:8]


def audit(path=DEFAULT):
    rows = _rows(path)
    directives = [r for r in rows if r.get("kind") in RESOLVE_KINDS]
    unparsable = [r for r in rows if r.get("kind") == "unparsable"]
    real = [r for r in rows if r.get("kind") not in RESOLVE_KINDS and r.get("kind") != "unparsable"]
    tab = collections.Counter((str(r.get("code")), root_cause(r)) for r in real)
    by_cause = collections.Counter(root_cause(r) for r in real)
    auto = [r for r in real if auto_fixable(root_cause(r))]
    human = [r for r in real if not auto_fixable(root_cause(r))]
    resolved_n_by_count = sum(int(r.get("count") or 0) for r in directives if r.get("kind") == "resolve")
    resolved_paths = set()
    for r in directives:
        if r.get("kind") == "resolve_paths":
            resolved_paths.update(str(x) for x in (r.get("paths") or []))
    by_path_n = len([r for r in real if str((r.get("paths") or [""])[0]) in resolved_paths])
    landed, absent, unknown = [], [], []
    for r in real:
        sh = r.get("sha8") or {}
        verdicts = []
        for rel, want in sh.items():
            got = head_content_sha8(rel)
            if got is None:
                verdicts.append("unknown")
            elif want and str(got) == str(want):
                verdicts.append("landed")
            else:
                verdicts.append("absent")
        if not verdicts:
            unknown.append(r)
        elif all(v == "landed" for v in verdicts):
            landed.append(r)
        elif all(v == "absent" for v in verdicts):
            absent.append(r)
        else:
            unknown.append(r)
    unresolved_n = max(0, len(real) - resolved_n_by_count - by_path_n)
    out = {"ledger": path, "measured_at": __import__("datetime").datetime.now().astimezone().isoformat(timespec="seconds"),
           "rows_total": len(rows), "real_n": len(real),
           "resolved_n_count": resolved_n_by_count, "resolved_n_by_path": by_path_n,
           "unresolved_n": unresolved_n,
           "by_cause": dict(by_cause), "code_x_cause": {"%s×%s" % k: v for k, v in sorted(tab.items())},
           "auto_fixable_n": len(auto), "needs_human_n": len(human),
           "live_n": len([r for r in real if cause_state(root_cause(r))[0] == "still_possible"]),
           "obsolete_n": len([r for r in real if cause_state(root_cause(r))[0] == "fixed_in_code"]),
           "cause_code_state": {k: {"state": v[0], "why": v[1]} for k, v in CAUSE_CODE_STATE.items()},
           "landed_by_content": {"landed_n": len(landed), "absent_n": len(absent), "unknown_n": len(unknown),
                                 "note": "landed = 记录里的 sha8 等于**当前 HEAD 的内容** "
                                         "⇒ 那次 commit 失败但改动后来进仓了（账上的失败 ≠ 没落地）"},
           "unparsable_n": len(unparsable),
           "readers": _readers(),
           "rc": (0 if not real else (3 if human else 4))}
    return out


def _readers():
    """谁在读这本账（机械扫，不靠记忆）。**0 处消费方 = 这本账目前无人读。**"""
    hits = []
    for base in ("tools", "config", "scripts", "docs"):
        d = os.path.join(ROOT, base)
        for dp, _dn, fn in os.walk(d):
            if "/.git" in dp:
                continue
            for f in fn:
                if not f.endswith((".py", ".sh", ".json", ".yml", ".yaml", ".md")):
                    continue
                p = os.path.join(dp, f)
                if os.path.abspath(p) == os.path.abspath(__file__):
                    continue
                try:
                    txt = open(p, encoding="utf-8", errors="ignore").read()
                except OSError:
                    continue
                if "pending-commits" in txt or "_pending_file" in txt:
                    hits.append(os.path.relpath(p, ROOT))
    return sorted(hits)


def main():
    ap = argparse.ArgumentParser(description="待提交清单分诊（读侧）：根因 / 可自动 vs 要人 / 核销 / 是否落地")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--ledger", default=DEFAULT)
    a = ap.parse_args()
    d = audit(a.ledger)
    if a.json:
        print(json.dumps(d, ensure_ascii=False, indent=1))
        return d["rc"]
    print("待提交清单 %s ｜行 %d（真实记录 %d）｜未核销 **%d**"
          % (os.path.basename(d["ledger"]), d["rows_total"], d["real_n"], d["unresolved_n"]))
    print("  按根因：%s" % json.dumps(d["by_cause"], ensure_ascii=False))
    print("  码×根因：%s" % json.dumps(d["code_x_cause"], ensure_ascii=False))
    print("  ★可自动重试 **%d**（锁竞争）｜**要人/要改代码 %d**（标签/路径/无 detail）"
          % (d["auto_fixable_n"], d["needs_human_n"]))
    print("  核销：按条数 %d ｜按路径 %d ⇒ 未核销 %d"
          % (d["resolved_n_count"], d["resolved_n_by_path"], d["unresolved_n"]))
    lc = d["landed_by_content"]
    print("  内容落地（与当前 HEAD 比）：landed **%d** ／absent **%d** ／unknown %d"
          % (lc["landed_n"], lc["absent_n"], lc["unknown_n"]))
    print("  ★仍会发生 **%d** ｜原因已在代码侧修掉 **%d**（这些不需要任何人处理，但要留证据）"
          % (d["live_n"], d["obsolete_n"]))
    print("  读这本账的地方：%s" % (", ".join(d["readers"]) or "**0 处**（只写不读）"))
    return d["rc"]


if __name__ == "__main__":
    sys.exit(main())
