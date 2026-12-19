#!/usr/bin/env python3
"""commit-scope-audit.py — 提交的**文件列表**是否都在**提交信息**里被声明过

起因（2026-12-01T08:35 架构席 §9.694 第②条 + 两起对称事故）：
  · 我 dd22d873：提交信息讲围栏判据，文件列表里却带着他的 `判据件契约_V1.md` §9.650（56 行）
  · 他 c4fbc972：提交信息讲「§9.685 契约份数」，文件列表里却带着陈方锦的 TSK-DEL-0836 修复（+12 −3）
    —— 那 12 行修的是"一张总裁请求被误杀 ⇒ 总裁永远看不到"，而提交信息里 "auto-president" 出现 0 次
  ⇒ **方向相反、机制相同**：`vcompany-commit.sh` 默认 index 模式（脚本 :275 自己印了警告）。
  ★ 而两类当事人**都在盲区**：被扫的人以为"我还没提交"⇒ 不看别人的提交；扫的人看到 rc=0 无告警 ⇒ 不看多出来的文件。
    ⇒ 只有第三方按**文件史**反查才看得见 ⇒ **必须机械化**（这就是本件）。

判据（他 §9.694②）：**一次提交里出现「提交信息没提到的文件」= 必须视为可疑，不是正常。**
本工具的实现口径（**故意取"分区级"而不是"文件级"，否则全是噪声**）：
  分区 = 路径首段（`tools/ reports/ docs/ config/ data/ scripts/ src/ plugins/ llm-proxy/` …）
  ①提交信息里**逐字出现**该文件路径或 basename ⇒ `named`（最强，文件级已声明）
  ②消息里出现 `<分区>/` 或该分区名 ⇒ `partition_only`（分区级声明，**弱一档，照印不省**）
  ③都没有 ⇒ **`undeclared`（这就是要报的那一格）**
★ 覆盖边界（必须自己说出来）：本判据抓「**分区未声明**」这一类；
  **抓不到**「同分区内、别人未提交的改动被扫进来」（我 dd22d873 的漏点正是这一类）。
  ⇒ 抓那一类要靠 pre-commit 的 `commit-staged-guard.py --intend`（拦截），不是靠 post-commit 审计（只能事后看）。

用法：
  python3 tools/commit-scope-audit.py --sha dd22d873 c4fbc972
  python3 tools/commit-scope-audit.py -n 40
  python3 tools/commit-scope-audit.py -n 40 --author 陈方弦
  python3 tools/commit-scope-audit.py --selftest

退出码：0 = 域内无 undeclared｜1 = 有 undeclared（**报告档**，信息性）｜2 = 不可判
单位 = 提交数（分母印出来）｜零也必须印（§9.683）
"""
import argparse
import re
import subprocess
import sys

PARTS = ("tools", "reports", "docs", "config", "data", "scripts", "src", "plugins",
         "llm-proxy", "rules", "reviews-site", "tests", "web")
TASK_RE = re.compile(r"(?:TSK-)?[A-Z]{2,6}-\d+")


def _git(*args):
    # ★★ 必须 `-c core.quotepath=false`：默认 git 会把非 ASCII 路径**转义加引号**
    #   （`"reports/predicates/\345\210\244..."`）⇒ 拿这个串去找文件史 ⇒ 恒找不到
    #   ⇒ "foreign" 恒 False ⇒ **真事故被静默漏掉**。第一版就是这么漏掉 dd22d873 的。
    #   这是今晚第三次"匹配器形状 ≠ 对象形状"（前两次：8 位正则 vs 12 位 short、单值样本试不出口径次序）。
    r = subprocess.run(["git", "-c", "core.quotepath=false", "-C", ".", *args],
                       capture_output=True, text=True)
    return r.stdout if r.returncode == 0 else ""


def commit_info(sha):
    sep = "%x01"          # ★ 分隔符必须是 **git 的 %x 转义**：直接塞 \x00 会 ValueError: embedded null byte
    out = _git("show", "-s", f"--format=%H{sep}%h{sep}%an{sep}%cI{sep}%s{sep}%b", sha)
    if not out:
        return None
    p = out.split("\x01")
    files = [f for f in _git("show", "--name-only", "--format=", sha).split("\n") if f.strip()]
    return {"sha": p[0].strip(), "short": p[1].strip(), "author": p[2].strip(),
            "at": p[3].strip(), "subject": p[4].strip(),
            "body": (p[5] if len(p) > 5 else "").strip(), "files": files}


def prev_author(sha, path):
    """该文件在上一个提交里的作者 —— 判『是否扫了别人的件』的**唯一低噪信号**。

    ★ 为什么不用"消息没提到"当主判据：实测 dd22d873/c4fbc972 两起都报中，
      但**每条提交的消息都很少逐字点文件名** ⇒ 那个谓词几乎全报（假阳率高）。
      架构席 §9.694② 的原话是"出现提交信息没提到的文件 = 可疑"，
      用它当**门禁**会立刻被关掉（"假阳会让人关掉判据"）⇒ 这里把它降为**次级**：
      只在"上一个碰这文件的作者 ≠ 本次提交作者"时才算可疑，消息提到则再降级。
    """
    out = _git("log", "-1", "--format=%an", f"{sha}^", "--", path).strip()
    return out


def classify(commit, foreign_of=None):
    """→ (named, partition_only, undeclared, part_ok) 四个清单。

    `foreign_of`：可注入的 {path: bool}（= 上一个碰该文件的人是否不是本次作者）。
    ★ 抽成参数是为了**让自证能离线跑**：夹具的 sha 是假的，`prev_author()` 返回空 ⇒
      "foreign" 恒 False ⇒ 正控永远红。判据若只能连真库才测得了，它就没法自证。
    """
    msg = (commit["subject"] + "\n" + commit["body"])
    named, part_only, undecl, part_ok = [], [], [], []
    for f in commit["files"]:
        base = f.split("/")[-1]
        if foreign_of is not None:
            foreign = bool(foreign_of.get(f))
            pa = "夹具" if foreign else ""
        else:
            pa = prev_author(commit["sha"], f)
            foreign = bool(pa) and pa != commit["author"]
        top = f.split("/")[0] if "/" in f else ""
        if f in msg or base in msg:
            named.append(f)
        elif (top and (top + "/" in msg or re.search(r"(?<![A-Za-z0-9_])" + re.escape(top) + r"(?![A-Za-z0-9_])", msg))):
            part_only.append(f)
        elif foreign:
            undecl.append(f)          # 别人的件 + 消息没提 ⇒ 可疑
        else:
            part_ok.append((f, pa))   # 消息没提，但上一个碰它的人就是本人 ⇒ 只记录不报
    return named, part_only, undecl, part_ok


def audit_one(commit):
    named, part_only, undecl, part_ok = classify(commit)
    verdict = "OK" if not undecl else ("⚠ UNDECLARED=%d" % len(undecl))
    print(f"── {commit['short']}｜{commit['author']}｜{commit['at'][:19]}｜{commit['subject'][:46]}")
    print(f"   文件={len(commit['files'])}｜消息点名={len(named)}｜仅分区级={len(part_only)}｜"
          f"本人旧件(不报)={len(part_ok)}｜**可疑(别人的件且未声明)={len(undecl)}**｜{verdict}")
    for f in undecl:
        print(f"     ⚠ 可疑：{f}（上一个碰它的人={prev_author(commit['sha'], f)}，本次作者={commit['author']}）")
    for f in part_only:
        print(f"     · 仅分区级：{f}")
    return len(undecl)


def selftest():
    ok = True
    c1 = {"sha": "x", "short": "aaa", "author": "A", "at": "t",
          "subject": "[DEL-0763] 改 tools/fence-pair-check.py 的围栏判据",
          "body": "", "files": ["tools/fence-pair-check.py", "reports/predicates/x.md"]}
    # 正控：消息只提 tools/ 这件 ⇒ reports/ 那件必须报未声明
    n, p, u, _ = classify(c1, {"reports/predicates/x.md": True})
    g1 = u == ["reports/predicates/x.md"]
    ok &= g1
    print(f"  {'✅' if g1 else '❌'} 正控：消息只点名 tools/ 一件 + reports 那件是**别人的件** ⇒ 必须算可疑（实测 {u}）")

    # 负控①：消息补一句分区名 ⇒ 降级为"仅分区级"，不再算未声明
    c2 = dict(c1, body="另含 reports/predicates 下的契约份数更新")
    n, p, u, _ = classify(c2, {"reports/predicates/x.md": True})
    g2 = (not u) and (p == ["reports/predicates/x.md"])
    ok &= g2
    print(f"  {'✅' if g2 else '❌'} 负控①：消息提到分区名 ⇒ 降为『仅分区级』，**不许**再报未声明（实测 u={u} p={p}）")

    # 负控②：只 bsname 出现也该算"文件级声明"（不许因为没写全路径就报）
    c3 = dict(c1, body="详见 x.md")
    n, p, u, _ = classify(c3, {"reports/predicates/x.md": True})
    g3 = (not u) and ("reports/predicates/x.md" in n)
    ok &= g3
    print(f"  {'✅' if g3 else '❌'} 负控②：消息里只写 basename 也算文件级声明（实测 named={n}）")

    # 边界：分区名前缀不得误匹配（toolsmith/ 不是 tools/）
    c4 = dict(c1, body="另见 tools/ 下的说明", files=["toolsmith/x.md"])
    n, p, u, _ = classify(c4, {"toolsmith/x.md": True})
    g4 = u == ["toolsmith/x.md"]
    ok &= g4
    print(f"  {'✅' if g4 else '❌'} 边界：`toolsmith/` 不得被当成 `tools/`（实测 u={u}）")

    # ★ 降噪自证：**本人旧件**（上一个碰它的人就是我自己）不许报，否则判据会被假阳关掉
    #   注意：本人旧件要落在**消息没提到的分区**才进得了 part_ok —— 落进被提到的分区会先被
    #   "仅分区级"收走（第一版我把夹具写成 tools/mine.py，而消息里正好有 `tools/` ⇒ 夹具自己错了）
    c5 = dict(c1, files=["docs/mine.py", "reports/predicates/x.md"])
    n, p, u, pok = classify(c5, {"reports/predicates/x.md": True})
    g5 = u == ["reports/predicates/x.md"] and [f for f, _ in pok] == ["docs/mine.py"]
    ok &= g5
    print(f"  {'✅' if g5 else '❌'} 降噪：本人的旧件不报（实测 可疑={u}｜本人旧件={[f for f, _ in pok]}）")

    print(f"\n自证：{'✅ 全绿' if ok else '❌ 有红'}")
    print("★ 覆盖边界：本判据抓『分区未声明』；**抓不到**『同分区内、别人未提交的改动被扫进来』"
          "（DD 那类要靠 pre-commit 的 --intend 拦截）")
    return 0 if ok else 3


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sha", nargs="*")
    ap.add_argument("-n", "--num", type=int, default=0)
    ap.add_argument("--author")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    shas = a.sha or []
    if not shas:
        n = a.num or 40
        args = ["log", f"-n{n}", "--format=%h"]
        if a.author:
            args.append(f"--author={a.author}")
        shas = [x for x in _git(*args).split("\n") if x.strip()]
    if not shas:
        print("UNJUDGEABLE:NO_COMMITS ⇒ 一个提交都没审", file=sys.stderr)
        return 2
    totals = {"commits": 0, "files": 0, "undecl": 0, "bad": 0}
    print(f"[域] 审计提交数={len(shas)}（单位=提交）｜分区谓词={len(PARTS)} 个首段")
    for s in shas:
        c = commit_info(s)
        if not c:
            continue
        totals["commits"] += 1
        totals["files"] += len(c["files"])
        u = audit_one(c)
        totals["undecl"] += u
        totals["bad"] += 1 if u else 0
    print(f"\n[汇总] 提交={totals['commits']}｜文件(次)={totals['files']}｜"
          f"**未声明文件={totals['undecl']}**｜含未声明的提交=**{totals['bad']} / {totals['commits']}**")
    print("[零] 未声明=0 也照印（省了等于这维不存在）｜口径=分区级，文件级声明优先")
    return 0 if totals["undecl"] == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
