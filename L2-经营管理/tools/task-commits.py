#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""双向查询：task → commit / commit → task（TSK-DEL-0572 修法三件的第三件）。

设计口径（都是卡上 AC 的原文要求，不是我加的）：
- 方向 B（task→commit）走**台账 `commits[]` 字段**。字段**不存在** ≠ 值为空：
    不存在 ⇒ rc=2 `E_NO_COMMITS_FIELD`（说明机制没落地，要改工具链）
    存在但空 ⇒ rc=3 `E_COMMITS_EMPTY`（说明这张卡确实还没记提交）
  两者在报表上都表现为"查不到"，但**修法完全不同**：一个补机制，一个补提交关联。
- 方向 A（commit→task）走 **`Task: <卡号>` trailer**。没有 trailer ⇒ rc=3 明说不可反查，
  不许返回空当作"没有对应任务" —— 那会让"没写 trailer"和"写了但查不到"同形。
- ★ 取号只看 trailer，**不看分支名**：分支名与单号不符是本卡要修的病根，
  用它反推必失败（一条分支承载多张单时必然错配）。
退出码：0 命中 / 2 机制未落地 / 3 无记录或不可反查 / 4 用法错误。
"""
import argparse
import json
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# ★ 仓库根可覆盖（判据件要在沙箱仓里跑）：没有这个开关，判据只能对生产仓断言 ⇒ 要么污染台账、
#   要么写成"只读生产"的样子，两种都不叫自证。
REPO = os.environ.get("TASK_COMMITS_REPO") or ROOT
REG = os.environ.get("TASK_REGISTRY") or os.path.join(ROOT, "data", "task-registry.jsonl")
TRAILER = re.compile(r"^Task:\s*(TSK-[A-Z]+-[0-9A-Za-z\-]+)\s*$", re.M)


def emit(a, **kw):
    """人读走 stdout（一句话），机读走 stdout 单行 JSON —— 两者同流时只保留 JSON。"""
    if a.json:
        print(json.dumps(kw, ensure_ascii=False))
    else:
        print(kw.get("message") or json.dumps(kw, ensure_ascii=False))
    return kw.get("rc", 0)


def last_row(tid):
    row, hit = None, False
    try:
        with open(REG, encoding="utf-8", errors="ignore") as f:
            for line in f:
                if not line.strip().startswith("{"):
                    continue
                try:
                    d = json.loads(line)
                except Exception:
                    continue
                if d.get("id") == tid:
                    row, hit = d, True
    except OSError:
        return None
    return row if hit else None


def git_trailer_map(tid=None):
    """从 git log 里取 trailer。返回 (map sha→task, 是否至少有一条带 trailer)。"""
    try:
        out = subprocess.run(["git", "-C", REPO, "log", "--format=%H%x00%B%x00END", "-n", "400"],
                             capture_output=True, text=True, timeout=60).stdout
    except Exception:
        return {}, False
    m, any_trailer = {}, False
    for chunk in out.split("\x00END"):
        parts = chunk.strip("\n\x00").split("\x00", 1)
        if not parts or len(parts[0]) < 7:
            continue
        sha, body = parts[0].strip(), (parts[1] if len(parts) > 1 else "")
        for hit in TRAILER.findall(body or ""):
            any_trailer = True
            if tid is None or hit == tid:
                m.setdefault(hit, []).append(sha)
    return m, any_trailer


def main():
    ap = argparse.ArgumentParser()
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--task", help="卡号：查它有哪些提交（方向 B）")
    g.add_argument("--commit", help="提交 sha：反查属于哪张卡（方向 A）")
    g.add_argument("--log", metavar="TASK_ID",
                   help="把一次提交登记到该卡的 commits[]（方向 B 的**写入侧**，append-only 追加整行）")
    ap.add_argument("--sha", default="", help="--log 用：提交 sha（缺省 HEAD）")
    ap.add_argument("--by", default="", help="--log 用：登记人")
    ap.add_argument("--files", nargs="*", default=[], help="--log 用：本次提交涉及的文件")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()

    if a.log:
        # 方向 B 的**写入侧**：台账 append `commits[]`。
        # ★ 必须追加**整行**（不是只写 {id, commits} 的残行）：台账读侧是"同 id 末行取胜"，
        #   追加残行会把这张卡的 status/owner/note 全部覆盖成空 —— 那是比"查不到提交"更坏的破坏。
        tid = a.log
        row = last_row(tid)
        if row is None:
            return emit(a, status="error", code="E_NO_CARD", message="台账里没有这张卡：%s" % tid, rc=4)
        try:
            # ★ `--sha HEAD` 这类**引用**必须先解析成 sha 再落盘：上一版把字面量 "HEAD" 存进台账，
            #   于是台账里写着"提交 HEAD"——一条指向"某个时刻的 HEAD"的记录，明天它指向别的提交。
            #   引用是**会动的坐标**（同 915：「把锚移到下一个会动的位置」）。台账只存不可动的 sha。
            _ref = (a.sha or "HEAD").strip()
            sha = subprocess.run(["git", "-C", REPO, "rev-parse", _ref],
                                 capture_output=True, text=True, timeout=60).stdout.strip()
            subj = subprocess.run(["git", "-C", REPO, "log", "-1", "--format=%s", sha],
                                  capture_output=True, text=True, timeout=60).stdout.strip()
        except Exception as e:
            return emit(a, status="error", code="E_GIT", message="git 调用失败：%s" % e, rc=4)
        if not sha:
            return emit(a, status="error", code="E_NO_SHA",
                        message="取不到 sha（--sha %r 解析失败；台账只存 sha，不存会动的引用）" % (a.sha or "HEAD"),
                        rc=4)
        # ★ 只接受**真存在**的 40 位 sha。来由：生产台账里被我写进过两个坏值 ——
        #     "HEAD"（一个会动的引用，明天指向别的提交）
        #     "a364c989…"（**这个对象在仓里根本不存在**）
        #   两者形状都像 sha，读侧 grep 得到，写侧没人验过 ⇒ 台账里躺着"指向不存在的提交"。
        #   判据：写入前必须 `git cat-file -e <sha>^{commit}` 为真，否则拒写（rc=5）。
        if not re.fullmatch(r"[0-9a-f]{40}", sha or ""):
            return emit(a, status="error", code="E_BAD_SHA",
                        message="不是 40 位 sha：%r（引用必须先解析，不许把 HEAD 之类存进台账）" % sha, rc=5)
        _ex = subprocess.run(["git", "-C", REPO, "cat-file", "-e", sha + "^{commit}"],
                             capture_output=True, text=True)
        if _ex.returncode != 0:
            return emit(a, status="error", code="E_BAD_SHA",
                        message="该提交在 %s 里不存在：%s ⇒ 拒写（台账里躺着指向不存在对象的 sha，"
                                "读者会去翻一个不存在的提交）" % (REPO, sha[:12]), rc=5)
        import datetime
        now = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8))).replace(microsecond=0).isoformat()
        new = dict(row)
        hist = list(row.get("commits") or [])
        if any((c or {}).get("sha") == sha for c in hist):
            return emit(a, status="ok", code="ALREADY_LOGGED", task=tid, sha=sha, rc=0,
                        message="%s 已在 %s 的 commits[] 里，不重复登记" % (sha[:12], tid))
        # ★ TSK-DEL-0954/T6（CCB-20261210 §1.2.2③）：整行复制写路径修复。
        #   旧行为：`new = dict(row)` 只追加 commits[]，updated_ts/by 原样继承 ⇒
        #   「提交登记」在台账时间轴上不可见（CL_STALE_UPDATED_TS=3177/3182；
        #   复现：TSK-DEL-0572 updated_ts=18:41:51 < commits[-1].at=18:42:18、by 继承 task-update）。
        #   契约：--log 是一次真实写入 ⇒ 新行 updated_ts=登记时刻、by=真实 actor（与 commits[-1] 一致）。
        #   判据：tools/_test-task-commits-log.py（三阶自证，修前红/修后绿）。
        _actor = a.by or os.environ.get("TASK_ACTOR") or "unknown"
        hist.append({"sha": sha, "short": sha[:12], "subject": subj, "at": now,
                     "by": _actor,
                     "files": list(a.files or [])})
        new["commits"] = hist
        new["ev"] = "commit-logged"
        new["updated_ts"] = now
        new["by"] = _actor
        try:
            import fcntl
            os.makedirs(os.path.dirname(REG), exist_ok=True)
            with open(REG, "a", encoding="utf-8") as f:
                fcntl.flock(f.fileno(), fcntl.LOCK_EX)
                try:
                    f.write(json.dumps(new, ensure_ascii=False) + "\n")
                    f.flush()
                    os.fsync(f.fileno())
                finally:
                    fcntl.flock(f.fileno(), fcntl.LOCK_UN)
        except OSError as e:
            return emit(a, status="error", code="E_WRITE", message="台账写入失败：%s" % e, rc=5)
        try:                                    # AC⑥：台账高频 ⇒ 失败只告警，不拒写、不改 rc
            sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
            from write_commit import commit_ledger
            commit_ledger(REG, task=a.task, quiet=bool(a.json))  # 卡片上下文=--task（显式参数）
        except Exception:
            pass
        return emit(a, status="ok", code="LOGGED", task=tid, sha=sha, count=len(hist), rc=0,
                    message="已登记 %s → %s（commits[] 现有 %d 条）" % (sha[:12], tid, len(hist)))

    if a.commit:
        sha = a.commit
        try:
            body = subprocess.run(["git", "-C", REPO, "log", "-1", "--format=%B", sha],
                                  capture_output=True, text=True, timeout=60).stdout
        except Exception as e:
            return emit(a, status="error", code="E_GIT", message="git 调用失败：%s" % e, rc=4)
        hits = TRAILER.findall(body or "")
        if not hits:
            return emit(a, status="unresolvable", code="E_NO_TASK_TRAILER",
                        message="该提交无 Task: trailer，不可反查（提交信息里没有卡号行）",
                        sha=sha[:12], rc=3)
        return emit(a, status="ok", task=hits[0], sha=sha[:12],
                    message="%s ⇒ %s" % (sha[:12], hits[0]), rc=0)

    tid = a.task
    row = last_row(tid)
    tm, any_trailer = git_trailer_map(tid)

    if row is None:
        return emit(a, status="error", code="E_NO_CARD", message="台账里没有这张卡：%s" % tid, rc=4)

    _tr = tm.get(tid) or []
    if "commits" not in row:
        # ★ 方向 B **机制未落地**（台账没有 commits[] 字段）⇒ 必须 rc=2，**即使 trailer 能查到提交**。
        #   我上一版在这里走了一条 rc=0 的"trailer_only"快路，理由是"毕竟能回答"——
        #   那正好把卡上 AC 要的那个区别抹掉了：**"机制没落地"与"这张卡还没登记提交"修法完全不同**
        #   （一个要改工具链，一个要补关联）。有数据可查不等于机制在位。
        #   ⇒ trailer 命中仍然写进 payload（信息不丢），但 rc 必须红：
        # ★ 陈方瑟 19:00 §五：rc=2 与 rc=3 是**同一件事的两种程度**（commits[] 字段没落地），
        #   必须共用同一个 fail_kind 空间，否则下游把 rc=2 读成"偶发"、rc=3 读成"有缺陷"。
        #   code 保持可区分（E_NO_COMMITS_FIELD / E_COMMITS_EMPTY），fail_kind 统一。
        return emit(a, status="error", code="E_NO_COMMITS_FIELD",
                    fail_kind="commits_field_absent", trailer_count=len(_tr),
                    message="台账无 commits[] 字段（方向 B 未落地）—— 需先落地『台账 append commits[]』"
                            + ("；另有 %d 个提交可由 Task: trailer 查到（来源=提交自身声明，不是台账登记）"
                               % len(_tr) if _tr else ""),
                    task=tid, trailers=list(_tr), trailers_present=bool(_tr), rc=2)

    ledger = []
    for x in (row.get("commits") or []):
        ledger.append(x.get("sha") if isinstance(x, dict) else str(x))
    trailers = _tr
    merged, seen = [], set()
    for s in ledger + trailers:
        k = s[:12]
        if k not in seen:
            seen.add(k)
            merged.append(s)

    if not merged:
        return emit(a, status="empty", code="E_COMMITS_EMPTY",
                    fail_kind="commits_field_absent", trailer_count=len(trailers),
                    message="台账 commits[] 存在但为空，且无带 Task: trailer 的提交 ⇒ 该卡尚未记录提交",
                    task=tid, commits=[], trailers_present=any_trailer, rc=3)

    return emit(a, status="ok", task=tid, commits=merged,
                commit_details=[x for x in (row.get("commits") or []) if isinstance(x, dict)],
                sources={"ledger": len(ledger), "trailer": len(trailers)},
                message="%s ⇒ %d 个提交（台账 %d / trailer %d）"
                        % (tid, len(merged), len(ledger), len(trailers)), rc=0)


if __name__ == "__main__":
    sys.exit(main())
