#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""落盘即提交：把「写完就结束」改成「写完即提交」，并给出失败时的两类不同处置。

来由（TSK-DEC-0684，陈方弦 912 提、VP 建单并补 AC⑥）：
  今晚的缺口**不在记性里，在命令里** —— 写盘工具写完就返回，提交靠人记得；
  而「文件已改、commit 失败、只打一行警告」正是这个缺口的形状（registry / proposals 都中过招）。

★ 两类必须分开（VP 的 AC⑥，否则这个改造会制造更大的事故）：
  · CONFIG（rules/registry.json、rules/proposals.jsonl、rules/approvals.jsonl 等：低频、可回滚）
      ⇒ add + commit **同一条命令内**；commit 失败 ⇒ **回滚该文件到 HEAD 内容** 并 rc=4 显式报错。
        理由：规则文件是"声明"的载体，落在盘上没进史 = 别人 pull 不到 = 声明不存在。
  · LEDGER（data/task-registry.jsonl 等 append-only、高频）
      ⇒ 追加优先：**commit 失败不许拒写**（拒写会丢数据），改为
        ① 照常落盘 ② 落一条待提交清单 reports/pending-commits.jsonl（含内容 sha8）③ 打一行 ⚠
        ④ **清单必须有读取方** —— 本文件 `--status` 就是读取方（AC⑥ 原文要求「清单本身要有读取方」）。

用法：
  python3 tools/write_commit.py --paths data/task-registry.jsonl --kind ledger --message "..." [--verify 键]
  python3 tools/write_commit.py --status            # 读待提交清单（有未提交 ⇒ rc=1）
  python3 tools/write_commit.py --verify <path> <pattern>   # 两棵树计数：HEAD / main（904）
退出码：0 成功或"台账已落盘且已记待提交" ｜ 4 CONFIG 提交失败（已回滚）｜ 5 参数错 ｜ --status: 1 有待提交
"""
import argparse
import hashlib
import re
import json
import os
import subprocess
import time
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# TSK-DEL-0975 两根拆分：BASE=软件根（本检出）；LEDGER_ROOT=台账根（env 可覆）。
# 本机两根同为仓根 ⇒ 行为不变；克隆时 env 指模拟台账，台账写出/待提交清单都落台账根。
LEDGER_ROOT = os.environ.get("VCOMPANY_LEDGER_ROOT") or BASE
PENDING = os.path.join(LEDGER_ROOT, "reports", "pending-commits.jsonl")  # TSK-DEL-0975：待提交清单 → 台账根
GIT_ID = ["-c", "user.name=陈正飞-DEV", "-c", "user.email=dev@vcompany.local"]


def _repo():
    # TSK-DEL-0975：缺省仓 = 台账根（台账写入/提交发生在台账仓；原缺省 BASE=软件根 ⇒
    # 克隆场景台账路径被 relpath 判 OUTSIDE_REPO 静默跳过）。WRITE_COMMIT_REPO 可覆写。
    return os.environ.get("WRITE_COMMIT_REPO") or LEDGER_ROOT


def _pending_file():
    return os.environ.get("WRITE_COMMIT_PENDING") or PENDING


def sha8_of(path):
    p = path if os.path.isabs(path) else os.path.join(_repo(), path)
    try:
        return hashlib.sha256(open(p, "rb").read()).hexdigest()[:8]
    except OSError:
        return ""


def _git(*args, cwd=None):
    return subprocess.run(["git"] + GIT_ID + list(args), cwd=cwd or _repo(),
                          capture_output=True, text=True)


def head_content(rel, repo=None):
    """取该路径在 HEAD 的内容。**必须跟随 repo** —— 否则回滚会从别的仓取"正确内容"。

    ★ 2026-11-29 02:22 负控实测（TSK-DEL-0694 AC③）：在沙箱仓里让 commit 失败，
      回滚却把**生产仓** HEAD 的 rules/registry.json 内容写了进去 —— 文件被"成功回滚"成了另一个仓的版本。
      这比"不回滚"更坏：输出写着「已回滚到 HEAD 内容」，而内容根本不是那个仓的 HEAD。
      ⇒ 一个报告成功、但回滚了错误内容的路径，和一个报告失败、但什么都没改的路径，在读者眼里同形。
    """
    r = _git("show", "HEAD:%s" % rel, cwd=repo or _repo())
    return r.stdout if r.returncode == 0 else None


# ★ 机制自己的标签：**必须是 ASCII 且满足钩子真源的 tag 正则** `^\[[A-Z0-9][A-Z0-9._-]*\]`
#   （实测：中文标签 `[落盘即提交]` 被 .githooks/commit-msg 拒 ⇒ 我又自己造了"提交失败"）。
#   语义上它不冒充任何一张卡：这是"落盘即提交"这个机制的名字，卡号由调用方的 message 带。
MECH_TAG = "MECH-LANDING"


def commit_paths(paths, kind="config", message="", rollback=True, repo=None, tag=None):
    """add + commit（一条命令内完成）。返回 dict：ok / code / pending / detail。"""
    repo = repo or _repo()
    rels = [p if not os.path.isabs(p) else os.path.relpath(p, repo) for p in paths]
    # ★ 仓外路径（判据件的临时台账、别的 worktree）不归本仓管：直接跳过。
    #   否则每跑一次 _test-*.py 就往真仓的待提交清单里写一条假记录 —— 清单会被自己污染。
    outside = [p for p in rels if p.startswith("..")]
    rels = [p for p in rels if not p.startswith("..")]
    if not rels:
        return {"ok": True, "code": "OUTSIDE_REPO", "paths": outside, "detail": "不在本仓，跳过提交"}
    # ★★ 2026-12-07 总裁裁「台账方案 B」：data/*.jsonl 等运行产物移出 git（改文件系统快照轮转）。
    #   若这里照旧 `git add`，被 .gitignore 命中的路径会让 add 直接报错
    #   （`The following paths are ignored`）⇒ 每条台账写入都落一条假"待提交"记录 = 又造一个恒红。
    #   ⇒ 策略性未跟踪的路径，norm 成 UNTRACKED_BY_POLICY：跳过提交，但**不记待办、不告警**。
    #     判据是 `git check-ignore`（谁在 .gitignore 里是策略说了算，不是我在代码里猜）。
    ignored, keep = [], []
    for p in rels:
        chk = _git("check-ignore", "-q", "--", p, cwd=repo)
        (ignored if chk.returncode == 0 else keep).append(p)
    if ignored and not keep:
        return {"ok": True, "code": "UNTRACKED_BY_POLICY", "paths": ignored,
                "detail": "按 GIT 策略未跟踪（.gitignore 命中），跳过提交：%s" % ", ".join(ignored)[:160]}
    rels = keep or rels
    msg = message or "落盘即提交: %s" % ", ".join(rels)
    # ★ 本仓有 commit-msg 钩子：首行必须 `[TAG]`（实测 `ledger: 落盘即提交` 被拒，
    #   而失败被台账侧当成"未提交"记进清单 —— 于是我自己制造了 5 条假待提交记录）。
    #   钩子是别人的契约，这里无条件归一，不假设调用方记得。
    if not msg.startswith("["):
        # ★★ 2026-11-29 01:52（VP 1227）：原来这里**硬编码** `[TSK-DEC-0684]` ——
        #   于是"归一"把每一卡的写入都冒充成 0684 的提交。VP 问：0685、0686 的函数怎么办？
        #   ⇒ 答案不是"每卡一个 TAG"（那是 25 个子类化），也不是"继续用 0684"（那是冒充），
        #     而是**机制自己的名字**：这行提交的性质是"落盘即提交"，不是"某张卡的产物"。
        #   ⇒ 卡的归属走 message 正文/以 `[` 开头的显式消息，不靠机制替它署名。
        msg = "[%s] %s" % (tag or MECH_TAG, msg)
    # ★★ 2026-11-29T03:26 实测：`git add` 会因**并发**失败 —— 六个会话同时落台账时有人的 add 撞上
    #   `.git/index.lock`：`fatal: Unable to create '/home/cx/dptest/.git/index.lock': File exists.`
    #   此前这类失败被记成 `E_ADD_FAILED`（与"真的加不进去"同码同形），于是**并发问题伪装成内容问题**。
    #   处置（两件事，缺一不可）：
    #     ① 抢锁失败 ⇒ 有限重试（并发是瞬时的，不是内容坏了）；
    #     ② 重试用尽仍失败 ⇒ 码改 `E_INDEX_LOCKED`（rc=2 作废），与 `E_ADD_FAILED` 分开 ——
    #        **"别人正在提交" 与 "我的路径不对" 不该共用一条待办记录。**
    r = None
    _tries = 0
    for _tries in range(1, 9):
        r = _git("add", "--", *rels, cwd=repo)
        if r.returncode == 0:
            break
        _tail = (r.stderr or r.stdout)
        if "index.lock" not in _tail:
            break                       # 不是抢锁 ⇒ 立刻放弃，别把真错误重试成超时
        time.sleep(0.25 * _tries)       # 0.25 / 0.5 / 0.75 … 共约 9s 上限
    if r is not None and r.returncode != 0:
        _tail = (r.stderr or r.stdout)
        _code = "E_INDEX_LOCKED" if "index.lock" in _tail else "E_ADD_FAILED"
        return _fail(rels, kind, _code, ("%s（重试 %d 次）" % (_tail[:360], _tries)), rollback, repo, msg,
                     op="add", retries=_tries)
    # ★ pathspec：只提交本次改动的文件（877）—— 不许 `git commit -a` 把别人的活带走
    # ★★ TSK-DEL-0736（VP 12:58 根因：index.lock 竞争 56 条 = 主因，且**同一条件两个 code**）：
    #   实测 4 条锁竞争记成了 `E_COMMIT_FAILED` —— 只因为**撞在 commit 这一步**、而重试只装在 add 上。
    #   ⇒ 两处一起改：① commit 也做同样的有限重试；② 判定"是不是锁竞争"只看**报错内容**，
    #     不看"哪一步失败" —— 同一条物理条件必须同一个码，否则分诊表永远少一格。
    r = None
    _tries = 0
    for _tries in range(1, 9):
        r = _git("commit", "-m", msg, "--", *rels, cwd=repo)
        if r.returncode == 0:
            break
        _tail = (r.stdout or "") + (r.stderr or "")
        if "nothing to commit" in _tail or "no changes added" in _tail:
            break                       # 幂等成功，不是失败
        if "index.lock" not in _tail:
            break                       # 不是抢锁 ⇒ 立刻放弃，别把真错误重试成超时
        time.sleep(0.25 * _tries)
    if r is not None and r.returncode == 0:
        return {"ok": True, "code": "OK", "paths": rels, "detail": (r.stdout or "").strip()[:200]}
    # 没有改动可提交也是一种成功（幂等）
    tail = ((r.stdout or "") + (r.stderr or "")) if r is not None else ""
    if "nothing to commit" in tail or "no changes added" in tail:
        return {"ok": True, "code": "NO_CHANGE", "paths": rels, "detail": tail.strip()[:200]}
    _code3 = "E_INDEX_LOCKED" if "index.lock" in tail else "E_COMMIT_FAILED"
    _detail3 = tail.strip()[:400] + ("（重试 %d 次）" % _tries if "index.lock" in tail else "")
    return _fail(rels, kind, _code3, _detail3, rollback, repo, msg, op="commit", retries=_tries)


LEDGER_JSONL = os.path.join(LEDGER_ROOT, "data", "task-registry.jsonl")  # TSK-DEL-0975：registry → 台账根（task_exists 仍尊重 TASK_REGISTRY env 覆写）


def task_exists(tid):
    """该卡号在台账里存不存在。**形状与存在是两道门**（陈方弦 2026-11-29T19:14 §二）。

    ★ 唯一实现在这里：commit-proof.py 与 vcompany-commit.sh 都问同一个问题，
      三处各写一份"存在性"就是三套口径（今晚我已经因为两处口径不同翻过一次车）。
    返回 (存在?, 行数)；台账读不到 ⇒ (None, 0)，调用方必须 fail-closed 处理 None。
    """
    if not tid:
        return False, 0
    n = 0
    # ★ 必须尊重 TASK_REGISTRY 间接（全仓 task 工具都走它）：
    #   否则夹具/临时台账里的卡一律被判"不存在"⇒ 判据把被测物判死（实测：0572 判据 ⑦ 三条当场红）。
    path = os.environ.get("TASK_REGISTRY") or LEDGER_JSONL
    try:
        with open(path, encoding="utf-8", errors="ignore") as f:
            for line in f:
                if tid in line and ('"id": "%s"' % tid in line or '"id":"%s"' % tid in line):
                    n += 1
    except OSError:
        return None, 0
    return n > 0, n


def with_task_trailer(message, task):
    """把 `Task: <卡号>` 写进消息（方向 B：**显式参数**，不读环境变量、不反读 trailer）。

    ★ VP 2026-11-29T19:23 裁：①env 会泄漏到所有无 task 上下文的子进程（今晚已见一次"归一污染"）
                       ②反读 trailer 是鸡生蛋（要先有 trailer 才能读到）
                       ③参数 显式、可测、不泄漏 ✅
    已在消息里出现过 trailer ⇒ 不重复加（重复加会让同一条信息有两个存放处）。
    """
    if not task:
        return message, False
    if re.search(r"(?m)^Task:\s*\S+", message or ""):
        return message, False
    m = (message or "").rstrip()
    return (m + "\n\nTask: " + str(task)) if m else ("Task: " + str(task)), True


def commit_ledger(path, message="", quiet=False, task=None):
    """append-only 台账的"落盘即提交"（AC⑥：**绝不许**做成阻塞式）。

    口径：写盘已经成功 = 数据已在盘上；提交失败只落待提交清单 + ⚠，**不抛、不拒写、不改 rc**。
    否则高频台账一遇 commit 失败就拒写 ⇒ 丢数据，那比"史里没有这一行"更坏。

    ★ task 参数（VP 2026-11-29T19:23 裁）：
      task=None ⇒ **静默不做**（不 rc=2、不抛、不告警）—— 「这张提交不属于任何卡」不是错误，
                  只有「属于某卡但登记失败」才是错误。否则每条 infra 提交都留一条待提交记录 = 又一个恒红。
      task=<卡号> ⇒ 消息里补 `Task:` trailer（提交→卡的机械入口），并且：
                    · 卡存在 ⇒ 正常（提交本身照旧）
                    · 卡不存在 ⇒ **告警但不拒写**（属于某卡却登记失败是错误，但数据已在盘上，
                      拒写会丢数据；错误落在告警与返回值上，不落在"不许写"上）
    """
    _trailer = False
    if task:
        _ok, _n = task_exists(task)
        if _ok is None:
            print("  ⚠ 台账读不到，无法确认 %s 是否存在（不放行 trailer，仍不拒写）" % task, flush=True)
            task = None
        elif not _ok:
            print("  ⚠ 卡 %s 在台账里 0 行：这条提交'属于某卡'却登记不上（数据已落盘，不拒写）"
                  % task, flush=True)
    if task:
        message, _trailer = with_task_trailer(message, task)
    try:
        r = commit_paths([path], kind="ledger", message=message)
    except Exception as e:                                    # 提交原语自己坏了也不许拖倒写盘方
        r = {"ok": False, "code": "E_HELPER_CRASH", "detail": str(e)[:200], "paths": [str(path)]}
    if r.get("code") == "OK" and not quiet:
        print("  ✓ 台账已提交 %s%s" % (r.get("detail", "")[:60],
              ("（含 Task: %s）" % task) if _trailer else ""), flush=True)
    elif r.get("code") not in ("OK", "NO_CHANGE", "OUTSIDE_REPO") and not quiet:
        print("  ⚠ 台账已落盘但提交失败（%s）—— 已记入 reports/pending-commits.jsonl，"
              "用 python3 tools/write_commit.py --status 查" % r.get("code"), flush=True)
    return r


def _fail(rels, kind, code, detail, rollback, repo, msg, op=None, retries=None):
    """记一条待提交记录。

    ★★ TSK-DEL-0736（VP 2026-11-29T12:58）：这第二本账**没人读** —— 84 条里
      index.lock 56 / 标签 18 / pathspec 4 / 无 detail 6，而读取方只有本件与两个判据件。
      ⇒ 加两格让"读的人"能分诊：`op`（哪一步失败：add / commit）与 `retries`（重试几次）。
        没有这两格时，**"别人正在提交"（可自动重试）与"我的路径不对"（要人改）在账上同形**。
    """
    if kind == "ledger":
        rec = {"at": _now(), "kind": kind, "code": code, "paths": rels,
               **({"op": op} if op else {}),
               **({"retries": int(retries)} if retries is not None else {}),
               "sha8": {p: sha8_of(p) for p in rels}, "message": msg, "detail": detail}
        pf = _pending_file()
        os.makedirs(os.path.dirname(pf) or ".", exist_ok=True)
        with open(pf, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        print("⚠ %s：台账已落盘但**未提交**，已记待提交清单 %s（不拒写：拒写会丢数据）" % (code, pf))
        return {"ok": False, "code": code, "pending": True, "paths": rels, "detail": detail}
    restored = []
    if rollback:
        for p in rels:
            old = head_content(p, repo)
            if old is None:
                continue
            ap = p if os.path.isabs(p) else os.path.join(repo, p)
            try:
                with open(ap, "w", encoding="utf-8") as f:
                    f.write(old)
                restored.append(p)
            except OSError:
                pass
    print("❌ %s：配置/规则文件提交失败，%s（不留『文件已改、commit 失败、只打一行警告』）"
          % (code, "已回滚到 HEAD 内容: %s" % ", ".join(restored) if restored else "回滚失败，需人工处置"))
    return {"ok": False, "code": code, "pending": False, "paths": rels,
            "restored": restored, "detail": detail}


def _now():
    import datetime as dt
    return dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).replace(microsecond=0).isoformat()


def unresolved(pf=None):
    """未提交条数 = 总记录 − 已核销（核销也 append-only 地记，不删不改）。

    核销有两种形态，**都必须算数**：
      · `resolve: count=N`      —— 老形态（按条数，最早 N 条）
      · `resolve_paths: paths=[]` —— 新形态（按精确路径；判据夹具假记录必须走这条，
        否则按条数核销会误伤别人的真记录 —— 2026-11-29T02:5x 我误标过 62 行）
    """
    rows = pending_list(pf)
    done = sum(int(r.get("count") or 0) for r in rows if r.get("kind") == "resolve")
    _done_paths = set()
    for r in rows:
        if r.get("kind") == "resolve_paths":
            for x in (r.get("paths") or []):
                _done_paths.add(str(x))
    real = [r for r in rows if r.get("kind") not in ("resolve", "resolve_paths")]
    _by_path = len([r for r in real if str((r.get("paths") or [""])[0]) in _done_paths])
    return max(0, len(real) - done - _by_path), real, done + _by_path


def resolve(count, note=""):
    pf = _pending_file()
    os.makedirs(os.path.dirname(pf) or ".", exist_ok=True)
    with open(pf, "a", encoding="utf-8") as f:
        f.write(json.dumps({"at": _now(), "kind": "resolve", "count": int(count),
                            "note": note, "by": "陈正飞-DEV"}, ensure_ascii=False) + "\n")


def resolve_paths(paths, note=""):
    """按**精确路径**核销待提交记录（不是按条数）。

    ★ 为什么不能只按条数（2026-11-29T03:28 我在 02:5x 已经踩过一次同类事故）：
      `resolve(N)` 核销的是**最早 N 条**未处理记录。判据夹具产生的假记录在**末尾**，
      按条数核销会去核销别人的真记录 —— 那一次我误标了 62 行，只能用 count=-62 反向补。
      ⇒ 「核销」这一步必须问「核销的是哪几条」，不能只问「核销几条」。
    """
    pf = _pending_file()
    os.makedirs(os.path.dirname(pf) or ".", exist_ok=True)
    with open(pf, "a", encoding="utf-8") as f:
        f.write(json.dumps({"at": _now(), "kind": "resolve_paths",
                            "paths": sorted(set(paths)), "note": note,
                            "by": "陈正飞-DEV"}, ensure_ascii=False) + "\n")


def pending_list(pf=None):
    pf = pf or _pending_file()
    out = []
    if not os.path.exists(pf):
        return out
    for line in open(pf, encoding="utf-8", errors="ignore"):
        line = line.strip()
        if line:
            try:
                out.append(json.loads(line))
            except Exception:
                pass
    return out


def verify_two_trees(path, pattern, repo=None):
    """AC④：同一个键在两棵树里各剩几处 —— 0 即未落地。HEAD 是分支相对的（904）。"""
    repo = repo or _repo()
    res = {}
    for ref in ("HEAD", "main"):
        r = _git("show", "%s:%s" % (ref, path), cwd=repo)
        if r.returncode != 0:
            res[ref] = None
            continue
        res[ref] = sum(1 for ln in r.stdout.splitlines() if pattern in ln)
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--paths", default="")
    ap.add_argument("--kind", default="config", choices=["config", "ledger"])
    ap.add_argument("--message", default="")
    ap.add_argument("--no-rollback", action="store_true")
    ap.add_argument("--status", action="store_true")
    ap.add_argument("--resolve", type=int, default=0, help="把最近 N 条标记为已处理（append-only）")
    ap.add_argument("--verify", nargs=2, metavar=("PATH", "PATTERN"))
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    if a.resolve:
        resolve(a.resolve, a.message)
        print("已记 resolve %d 条（append-only，不删不改历史）" % a.resolve)
        return 0
    if a.status:
        n, real, done = unresolved()
        print("待提交清单 %s：未提交 %d 条（总 %d − 已处理 %d）" % (_pending_file(), n, len(real), done))
        for r in real[:len(real) - done][-20:]:
            print("  · %s %s %s %s" % (r.get("at"), r.get("code"), ",".join(r.get("paths") or []), r.get("sha8")))
        return 1 if n else 0
    if a.verify:
        res = verify_two_trees(*a.verify)
        print(json.dumps(res, ensure_ascii=False))
        return 0
    if not a.paths:
        ap.error("需要 --paths 或 --status 或 --verify")
        return 5
    res = commit_paths([p.strip() for p in a.paths.split(",") if p.strip()], a.kind, a.message,
                       rollback=not a.no_rollback)
    print(json.dumps(res, ensure_ascii=False) if a.json else res.get("code"))
    return 0 if res.get("ok") or res.get("pending") else 4


if __name__ == "__main__":
    sys.exit(main())
