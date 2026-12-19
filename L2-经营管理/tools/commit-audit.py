#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""commit-audit.py —— 提交痕迹的事后对账（业界雷达 TSK-DEL-0942 第 2 期 A2）。

## 它挡的是什么

仓里有两条钩子兜着提交：`pre-commit`（作者白名单 + 签名回放）、`commit-msg`（首行必须有任务号）。
但 `git commit --no-verify` 一次就能把两条全跳过，而**跳完没有任何东西检查**。
后果不是"提交失败"，是"提交成功了，只是它从来没被任何门禁看过"——这类提交在台账上和正常提交长得一样。

本工具**不判断谁按了 `--no-verify`**（判不出来，也不该猜）。它只回答一个能机械回答的问题：

    近 N 天这些提交，**结果**合不合规矩？
    ① 作者在不在白名单 ②首行有没有任务号

不合规矩 ⇒ 要么有人绕过了钩子，要么钩子自己坏了。两种都要人去看。

## 天花板（必须随报告一起说）

- 它证明的是「**结果**不合规」，不是「**有人执行了**绕过」。前者是事实，后者是推断。
- 它只看得见 `git log` 里的东西；被 `--amend`/`--force` 抹掉的历史它看不见。

## 用法

    python3 tools/commit-audit.py                    # 默认 /home/cx/dptest 近 7 天
    python3 tools/commit-audit.py --days 30
    python3 tools/commit-audit.py --repo /path/to/repo --days 3
    python3 tools/commit-audit.py --json             # 机读
    python3 tools/commit-audit.py --selftest         # 三阶自证
    python3 tools/commit-audit.py --exempt "sha 说明"  # 总裁批准的合法绕过，必须留痕

退出码：0 全合规 ／ 1 有不合规提交 ／ 2 环境不对（白名单缺失、不是 git 仓等）
"""
import argparse
import json
import os
import re
import subprocess
import sys
import tempfile

BASE = "/home/cx/dptest"
WHITELIST = "/home/cx/vcompany/data/vcompany-git-authors.json"
# 作者名的形态：姓+名-角色（如 陈方思-SYSENG）；不符合形态 = 可疑（可能是手敲的名字）
NAME_SHAPE = re.compile(r"^[\u4e00-\u9fa5]{2,4}-[A-Z][A-Z-]*$")


def load_whitelist(path=WHITELIST):
    """返回 (by_name, by_ident, task_pattern)。结构见 vcompany-git-authors.json：
    {authors: {name: {email, ...}}, require_task_id: bool, task_id_pattern: str}"""
    d = json.load(open(path, encoding="utf-8"))
    authors = d.get("authors") or {}
    by_name, by_ident = set(), set()
    for name, v in authors.items():
        by_name.add(name)
        if isinstance(v, dict) and v.get("email"):
            by_ident.add(f"{v.get('name') or name} <{v['email']}>")
    return by_name, by_ident, d.get("task_id_pattern") or "", bool(d.get("require_task_id"))


def read_commits(repo, days):
    """[(sha, author_name, author_ident, first_line)]，按时间倒序。"""
    sep = "\x1f"
    fmt = f"%H{sep}%an{sep}%ae{sep}%s"
    r = subprocess.run(["git", "-C", repo, "log", f"--since={days} days ago",
                        f"--format={fmt}"], capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"git log 失败（{repo} 不是 git 仓？）：{r.stderr.strip()[:200]}")
    out = []
    for line in r.stdout.splitlines():
        if not line.strip():
            continue
        parts = line.split(sep)
        if len(parts) < 4:
            continue
        sha, name, email, subj = parts[0], parts[1], parts[2], sep.join(parts[3:])
        out.append((sha[:8], name, f"{name} <{email}>", subj))
    return out


def classify(commits, by_name, by_ident, task_pattern, exempt):
    """纯函数：给定提交与判据，返回 (violations, stats)。负控就靠换判据（见 --selftest）。"""
    viol, ok_author, ok_task = [], 0, 0
    tp = re.compile(task_pattern) if task_pattern else None
    for sha, name, ident, subj in commits:
        reasons = []
        if name not in by_name and ident not in by_ident:
            reasons.append(f"作者不在白名单（{name}）")
        else:
            ok_author += 1
        if tp is not None and not tp.search(subj):
            reasons.append("首行缺任务号")
        else:
            ok_task += 1
        # 形态检查**只对白名单外的名字**用：白名单里本来就有不带角色后缀的键（如「陈小九」），
        # 对白名单内的人套形态，会把正常提交报成事故——实测 4401 条里报出 549 条，全是同一个人。
        if name not in by_name and ident not in by_ident and not NAME_SHAPE.match(name):
            reasons.append(f"作者名不符 `姓名-角色` 形态（{name}）")
        if sha in exempt:
            continue
        if reasons:
            viol.append({"sha": sha, "author": name, "subject": subj[:80], "reasons": reasons})
    stats = {"commits": len(commits), "author_ok": ok_author, "task_ok": ok_task,
             "violations": len(viol)}
    return viol, stats


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", default=BASE)
    ap.add_argument("--days", type=int, default=7)
    ap.add_argument("--whitelist", default=WHITELIST)
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--exempt", action="append", default=[], help="总裁批准的合法绕过：\"<sha> <说明>\"")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args(argv)

    if a.selftest:
        return selftest()

    if not os.path.exists(a.whitelist):
        print(f"❌ 白名单不存在：{a.whitelist}", file=sys.stderr)
        return 2
    try:
        commits = read_commits(a.repo, a.days)
    except RuntimeError as e:
        print(f"❌ {e}", file=sys.stderr)
        return 2

    by_name, by_ident, tp, need_task = load_whitelist(a.whitelist)
    exempt = {str(e).split()[0] for e in a.exempt if str(e).strip()}
    viol, stats = classify(commits, by_name, by_ident, tp if need_task else "", exempt)

    if a.json:
        print(json.dumps({"repo": a.repo, "days": a.days, "stats": stats,
                          "violations": viol}, ensure_ascii=False, indent=2))
    else:
        print(f"对账窗口：{a.repo} 近 {a.days} 天｜提交 {stats['commits']} 条")
        print(f"  作者在白名单：{stats['author_ok']}/{stats['commits']}")
        print(f"  首行有任务号：{stats['task_ok']}/{stats['commits']}")
        if viol:
            print(f"\n❌ 不合规 {len(viol)} 条（要么有人绕过钩子，要么钩子坏了）：")
            for v in viol[:20]:
                print(f"  {v['sha']}  {v['author']}  {v['subject']}  ← {'；'.join(v['reasons'])}")
            if len(viol) > 20:
                print(f"  …还有 {len(viol) - 20} 条")
        else:
            print("\n✅ 全部合规。注意：这证明的是**结果**合规，不证明没人试过绕过。")
    return 1 if viol else 0


# ─────────────────────────── 三阶自证 ───────────────────────────
def _mk_repo(path):
    subprocess.run(["git", "init", "-q", path], check=True)
    subprocess.run(["git", "-C", path, "config", "user.email", "x@x"], check=True)
    subprocess.run(["git", "-C", path, "config", "user.name", "x"], check=True)
    return path


def _commit(repo, name, email, subject):
    open(os.path.join(repo, "f.txt"), "a").write(subject + "\n")
    subprocess.run(["git", "-C", repo, "add", "-A"], check=True)
    env = dict(os.environ, GIT_AUTHOR_NAME=name, GIT_AUTHOR_EMAIL=email,
               GIT_COMMITTER_NAME=name, GIT_COMMITTER_EMAIL=email)
    subprocess.run(["git", "-C", repo, "commit", "-q", "--no-verify", "-m", subject],
                   check=True, env=env)


def selftest():
    tmp = tempfile.mkdtemp(prefix="commit-audit-")
    ok_all = True

    def say(tag, ok, detail=""):
        nonlocal ok_all
        print(f"{'✅' if ok else '❌'} {tag}{('：' + detail) if detail else ''}")
        ok_all = ok_all and ok

    # 假白名单：只认一个人
    wl = os.path.join(tmp, "wl.json")
    json.dump({"authors": {"陈方思-SYSENG": {"email": "syseng@vcompany.local"}},
               "require_task_id": True,
               "task_id_pattern": r"^\[[A-Z0-9][A-Z0-9._-]*\]"}, open(wl, "w"))

    bad = _mk_repo(os.path.join(tmp, "bad"))
    _commit(bad, "陈小坏-DEV", "nobody@x.local", "随手改了点东西")           # 形态合法但不在白名单 + 无任务号
    good = _mk_repo(os.path.join(tmp, "good"))
    _commit(good, "陈方思-SYSENG", "syseng@vcompany.local", "[TSK-DEL-0942] 合规提交")

    # 一阶：坏仓必须被抓住，并指名 sha
    by_name, by_ident, tp, need = load_whitelist(wl)
    v1, s1 = classify(read_commits(bad, 30), by_name, by_ident, tp, set())
    rs = v1[0]["reasons"] if v1 else []
    say("一阶 白名单外的作者被抓", any("白名单" in r for r in rs), str(rs))
    say("一阶 首行缺任务号被抓", any("任务号" in r for r in rs), str(rs))
    say("一阶 指名 sha（可追）", bool(v1) and len(v1[0]["sha"]) == 8, v1[0]["sha"] if v1 else "-")

    # 二阶：好仓必须绿（判据不许把正常路径也拦住）
    v2, s2 = classify(read_commits(good, 30), by_name, by_ident, tp, set())
    say("二阶 合规提交全绿", v2 == [] and s2["violations"] == 0, str(s2))

    # 三阶：负控 —— 把"白名单判据"换成包含伪作者的白名单，同一批提交必须转绿。
    #   只有转绿，才证明一阶那条红是「作者不在白名单」这条检查挣来的，不是别的原因顺手红的。
    wl2 = os.path.join(tmp, "wl2.json")
    json.dump({"authors": {"陈小坏-DEV": {"email": "nobody@x.local"}},
               "require_task_id": False, "task_id_pattern": ""}, open(wl2, "w"))
    b2, i2, tp2, need2 = load_whitelist(wl2)
    v3, s3 = classify(read_commits(bad, 30), b2, i2, tp2 if need2 else "", set())
    say("三阶 负控：同一坏仓换松判据后转绿（证明红来自作者/任务号检查）",
        len(v3) == 0, f"{s3}｜{v3[0]['reasons'] if v3 else '无'}")

    # 三阶补：形态检查单独也能拦（名字是手敲的怪样子）
    b3, i3, tp3, need3 = load_whitelist(wl2)
    _commit(bad, "张三", "zs@x.local", "[TSK-X-1] 有任务号但名字形态不对")
    v4, _ = classify(read_commits(bad, 30), b3, i3, tp3 if need3 else "", set())
    say("三阶补 作者名形态不对也报（张三 不符 姓名-角色）",
        any("形态" in r for v in v4 for r in v["reasons"]),
        str([v["reasons"] for v in v4][:2]))

    # 豁免必须衷明
    v_all, _ = classify(read_commits(bad, 30), by_name, by_ident, tp, set())
    v5, _ = classify(read_commits(bad, 30), by_name, by_ident, tp, {v["sha"] for v in v_all})
    say("豁免生效（总裁批准的绕过留痕后不计违规）",
        len(v_all) == 2 and len(v5) == 0, f"全量违规 {len(v_all)} 条，豁免后 {len(v5)} 条")

    print()
    print(f"{'全绿' if ok_all else '有红'}：commit-audit 三阶自证 {'通过' if ok_all else '失败'}")
    return 0 if ok_all else 1


if __name__ == "__main__":
    sys.exit(main())
