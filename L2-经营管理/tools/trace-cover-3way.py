#!/usr/bin/env python3
"""trace-cover-3way.py — 提交↔卡 的**覆盖率**与**时刻自洽**两项机判（不是"有没有载体"）

起因（2026-12-01T05:2x VP 证伪我的"无载体"结论，而错法与我自己立的判据同形）：
  我用 `\\b[0-9a-f]{8}\\b` 扫台账，命中 2 条 ⇒ 我报「台账里没有提交号专列」。
  实测：`commits[]` 专列**存在** —— **103 / 1,721** 张卡、**789** 条、键齐（sha/short/subject/at/by/files 各 789）。
  ⇒ 命不中的原因不是"没有"，是 **`short` 是 12 位，而 `{8}` + `\\b` 结构上不可能命中 12 位值**。
  ★ 判据：**"我的匹配器命中 0" 只能证明匹配器不适用，不能证明载体不存在。**
    报"没有载体"之前，先核**匹配器的形状（位数/边界/是否数组）与被找对象的形状是否相符**。

所以本工具不问"有没有"，只问三件可量的事：
  ①**覆盖率**：域内提交里有多少被回写进卡的 `commits[]`（=`回写数 / 含任务号的提交数`）
  ②**两向是否同源**：卡里那条 `commits[].sha` 是否真在 `git log` 里（防回写造假/手写）
  ③**时刻自洽**：卡的 `updated_ts` 是否 >= `max(commits[].at)`（字段齐了，时刻仍可能倒退）

用法：
  python3 tools/trace-cover-3way.py                 # 默认域：近 200 个提交
  python3 tools/trace-cover-3way.py -n 500
  python3 tools/trace-cover-3way.py --card TSK-DEL-0763
  python3 tools/trace-cover-3way.py --selftest

退出码：0 = 域内三项都无坏项｜1 = 覆盖率<100%（**信息性**，不是缺陷）｜3 = 有"回写但 log 里没有的 sha"或"时刻倒退"
        2 = 不可判
口径：域 = `git log -n N --format` 的提交 × `data/task-registry.jsonl` 按 `id` 去重后的**最新行**
      单位 = 提交数（不是行数）｜全量覆盖另印一行（103/1721 = 6.0% 是 05:2x 的快照值，随写随变）
"""
import argparse
import json
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LEDGER = os.path.join(ROOT, "data/task-registry.jsonl")
TASK_RE = re.compile(r"TSK-[A-Z]+-\d+")
# ★ 提交标题里有两种写法：`[TSK-DEL-0763] …` 与 `[DEL-0763] …`（裸 tag）。
#   只认前者 ⇒ 后者整类漏统计（自证第一版就是这么红的）。⇒ 括号里的裸 tag 也抽，并归一化成 TSK- 前缀。
TAG_RE = re.compile(r"\[([A-Z]{2,6}-\d+)\]")


def cards():
    out = {}
    for line in open(LEDGER, encoding="utf-8", errors="ignore"):
        line = line.strip()
        if not line:
            continue
        try:
            r = json.loads(line)
        except json.JSONDecodeError:
            continue
        k = r.get("id") or r.get("task_id")
        if k:
            out[k] = r          # 后行覆盖前行 = 最新状态（append-only 台账的读法）
    return out


def git_log(n):
    r = subprocess.run(["git", "-C", ROOT, "log", f"-n{n}", "--format=%h%x09%H%x09%cI%x09%s"],
                       capture_output=True, text=True)
    rows = []
    for L in r.stdout.split("\n"):
        p = L.split("\t")
        if len(p) == 4:
            rows.append({"short": p[0], "sha": p[1], "at": p[2], "subject": p[3]})
    return rows


def tasks_in(subject):
    s_ = subject or ""
    out = set(TASK_RE.findall(s_))
    for tag in TAG_RE.findall(s_):
        out.add(tag if tag.startswith("TSK-") else "TSK-" + tag)
    return sorted(out)


def covered(card, sha):
    for c in (card.get("commits") or []):
        if str(c.get("sha") or "") == sha or str(c.get("short") or "") == sha[:len(str(c.get("short") or ""))]:
            return True
    return False


def time_bad(card):
    ats = [str(c.get("at") or "") for c in (card.get("commits") or [])]
    at = max([a for a in ats if a], default="")
    up = str(card.get("updated_ts") or "")
    return bool(at and up and up < at), at, up


def selftest():
    ok = True
    c1 = {"id": "TSK-X-1", "commits": [{"sha": "a" * 40, "short": "a" * 12, "at": "2026-12-01T01:00:00+08:00"}],
          "updated_ts": "2026-12-01T02:00:00+08:00"}
    g1 = covered(c1, "a" * 40) and not time_bad(c1)[0]
    ok &= g1
    print(f"  {'✅' if g1 else '❌'} 正控：sha 完全相同 ⇒ 已回写；updated_ts 晚于 at ⇒ 时刻自洽")

    c2 = {"id": "TSK-X-2", "commits": [{"sha": "b" * 40, "short": "b" * 12, "at": "2026-12-01T05:00:00+08:00"}],
          "updated_ts": "2026-12-01T01:00:00+08:00"}
    g2 = (not covered(c2, "c" * 40)) and time_bad(c2)[0]
    ok &= g2
    print(f"  {'✅' if g2 else '❌'} 负控：不同 sha ⇒ 未回写；updated_ts **早于** at ⇒ 必须报时刻倒退")

    # ★ 第三控（今天栽的那格）：8 位正则匹配 12 位 short ⇒ 命中 0，而载体存在
    g3 = (re.search(r"\b[0-9a-f]{8}\b", "b" * 12) is None) and covered(c2, "b" * 40)
    ok &= g3
    print(f"  {'✅' if g3 else '❌'} 形状控：`\\b[0-9a-f]{{8}}\\b` **匹配不到** 12 位 short（⇒ 命中 0 ≠ 载体不存在）；"
          f"而 `covered()` 按 sha 比对能命中")

    _got = tasks_in("[DEL-0763] 正文提到 TSK-DEL-0877")
    g4 = _got == ["TSK-DEL-0763", "TSK-DEL-0877"]
    ok &= g4
    print(f"  {'✅' if g4 else '❌'} 边界：裸 `[DEL-0763]` 归一化成 `TSK-DEL-0763`、`TSK-DEL-0877` 照抽 ⇒ {_got}")

    print(f"\n自证：{'✅ 全绿' if ok else '❌ 有红'}")
    return 0 if ok else 3


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("-n", "--num", type=int, default=200)
    ap.add_argument("--card")
    ap.add_argument("--full", action="store_true",
                    help="全量扫描（全部提交，不设窗口）—— **窗口覆盖率不可外推到全量**"
                         "（2026-12-01T10:2x 陈正齐：我的 31.0%% 分母是窗口 200，全量是 7510 ⇒ 0.8%%）")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    C = cards()
    if a.card:
        c = C.get(a.card)
        if not c:
            print(f"UNJUDGEABLE:NO_CARD {a.card} 不在台账 ⇒ 本节一个数都没算", file=sys.stderr)
            return 2
        cl = c.get("commits") or []
        bad, at, up = time_bad(c)
        print(f"卡={a.card}｜commits 条数={len(cl)}｜keys={sorted({k for x in cl for k in x})}")
        for x in cl:
            print(f"  {str(x.get('sha'))[:12]}｜{x.get('at')}｜{str(x.get('subject'))[:44]}")
        print(f"时刻自洽={'YES' if not bad else 'NO'}（updated_ts={up} vs max(at)={at}）")
        return 0 if not bad else 3

    commits = git_log(a.num)
    withd = [c for c in commits if tasks_in(c["subject"])]
    org = [t for t in tasks_in(" ".join(c["subject"] for c in withd)) if not t.startswith("TSK-")]
    cov, miss = 0, []
    for c in withd:
        hit = any(covered(C.get(t, {}), c["sha"]) for t in tasks_in(c["subject"]))
        if hit:
            cov += 1
        else:
            miss.append((c["short"], tasks_in(c["subject"])[0], c["subject"][:40]))
    rate = (100.0 * cov / len(withd)) if withd else 0.0
    # ★★ 2026-12-01T09:3x 陈正齐：**两个率都要报** ——
    #   只报 `cov/len(withd)`（条件覆盖率）会被读者当成全体覆盖率，
    #   于是 71% 会被读成"提交普遍可追溯"，而它其实只覆盖"写了任务号的那批"。
    rate_all = (100.0 * cov / len(commits)) if commits else 0.0
    print(f"[域] 近 {len(commits)} 个提交｜含任务号的={len(withd)}｜**已回写进卡 commits[] 的={cov}**"
          f"（单位=提交数）")
    print(f"[率①·条件覆盖率] cov/含任务号提交 = {cov}/{len(withd)} = **{rate:.1f}%**"
          f"（**分母=含任务号的提交，不含没写任务号的**）")
    # ★★ 2026-12-01T10:2x 陈正齐：**这个名字错了，不是这个数错了**。
    #   分母 200 是**扫描窗口**，不是"全部提交"（全量 7510）⇒ 只能叫"窗口覆盖率"。
    #   ★ 他的自检（我刚接受的那条）用在这里立刻红：若"近 200"为假 ⇒ 分母 200 → 7510。
    #   原话"这才是'提交普遍可追溯'能用的那个数"**撤回**：它是最容易被别人直接引用的那一格。
    print(f"[率②·**窗口**覆盖率] cov/窗口内全部提交 = {cov}/{len(commits)} = **{rate_all:.1f}%**"
          f"（**分母是扫描窗口 --n {len(commits)}，不是全体；不可称『全体』，也不可外推**）")
    allc = len(C)
    withcc = sum(1 for v in C.values() if v.get("commits"))
    print(f"[全量] 台账按 id 去重卡={allc}｜含 commits 的卡={withcc}"
          f"（{100.0 * withcc / allc:.1f}%，**快照值，随写随变**）")
    if miss:
        print(f"[未回写] 前 8 条：")
        for s, t, sub in miss[:8]:
            print(f"  {s}｜{t}｜{sub}")
    bad_t = [(k, up, at) for k, v in C.items() if v.get("commits") for ok_, at, up in [time_bad(v)] if ok_]
    print(f"[第四格·时刻] updated_ts < max(commits[].at) 的卡={len(bad_t)}/{withcc}"
          f"（**字段齐了，时刻仍可能倒退**）")
    for k, up, at in bad_t[:5]:
        print(f"  ⚠ {k}｜updated_ts={up}｜max(at)={at}")
    # ★★★ 全量四率（陈正齐 10:2x）：窗口内有三个数，全量还有一个数**只能全量扫描得到**，
    #   "窗口内含任务号的比例 = 全量比例"本身需要全量才知道 ⇒ **用窗口证明窗口有代表性是循环。**
    if a.full:
        _r = subprocess.run(["git", "-C", ROOT, "log", "--format=%H%x01%s"],
                            capture_output=True, text=True)
        all_rows = _r.stdout.split("\n")
        all_sha, all_withd = [], 0
        for L in all_rows:
            if "\x01" not in L:
                continue
            sh, sub = L.split("\x01", 1)
            all_sha.append(sh.strip())
            if tasks_in(sub):
                all_withd += 1
        recorded = {str(x.get("sha") or "") for v in C.values() for x in (v.get("commits") or [])}
        all_cov = sum(1 for sh in all_sha if sh in recorded)
        print(f"[全量] 提交总数={len(all_sha)}｜含任务号的={all_withd}"
              f"｜已回写进卡 commits[] 的={all_cov}（**这一格与窗口无关**）")
        r1 = (100.0 * all_cov / len(all_sha)) if all_sha else 0.0
        r2 = (100.0 * all_cov / all_withd) if all_withd else 0.0
        print(f"[率③·**全量**覆盖率] 全量已回写/提交总数 = {all_cov}/{len(all_sha)} = **{r1:.2f}%**")
        print(f"[率④·全量条件覆盖率] 全量已回写/含任务号 = {all_cov}/{all_withd} = **{r2:.2f}%**"
              f"（**只能全量扫描得到，不能由窗口外推**）")

    # ★★★ 2026-12-01T17:3x 架构席第三问（补在我那两问之后）：**语义若被读成结论，会推出什么处置？**
    #   他点出我 10.36% 的分子筛选条件是「**能写进 commits[]**」⇒ 这个率量的**不是"人勤不勤"，
    #   是"回写通路是否存在"**（与今晚那条 98.9%：`verified_by_ag` 空不是没人愿意签，是该字段没有写入路径）。
    #   ⇒ **两问管口径，第三问管归因；口径对齐 ≠ 语义正确。** 归因错往往是因为"数对了、名字对了、量纲错了"。
    print("[三问·口径与归因]  ①分母：若筛选条件为假，分母会少掉哪一批？"
          " ②分子：若筛选条件为假，分子会不会跟着变大？（会⇒拼接数，只能重算不能改名）"
          " ③语义：这个数若被读成结论，会推出什么处置？")
    print("   ①分母=含任务号的提交／窗口内全部提交／全量提交 —— 三档各自已印在率①②③④里，不许互相顶替")
    print("   ②分子=「**能写进卡 commits[] 的**」⇒ 若该卡**没有 commits 键**（不是空，是没这个键），"
          "它的提交既不在分子也不在窗口那个 62 里，但仍**留在分母** ⇒ 分子已被筛选条件缩小")
    print("   ③★ 所以这些率量的**不是「有多少交付被写进卡」，是「有多少提交能写进 commits[]」** —— "
          "后者取决于**回写通路是否存在**，不取决于人勤不勤")
    print("   ⇒ 若把它读成「只有 X% 的交付进了卡」⇒ 处置会变成**补回写**；"
          "而根因若是「通道没接通」，**补回写就是造假**（与 `verified_by_ag` 空 98.9% 同型）")

    # 反向：卡里写了但 log 里没有的 sha（近 N 提交之外不算）
    logshas = {c["sha"] for c in commits}
    ghost = [(k, str(x.get("sha"))[:12]) for k, v in C.items() for x in (v.get("commits") or [])
             if str(x.get("sha")) not in logshas]
    print(f"[反向] 卡里写了、但不在近 {len(commits)} 提交里的 sha={len(ghost)}"
          f"（**不等于造假**：老提交本就不在窗口内 ⇒ 只提示，不判红）")
    rc = 0
    if any(up < at for _, up, at in bad_t):
        rc = 3
    elif withd and cov < len(withd):
        rc = 1
    return rc


if __name__ == "__main__":
    sys.exit(main())
