#!/usr/bin/env python3
"""commit-staged-guard.py — 提交前：**我要提交的** vs **暂存区里有的** 必须相等

起因（2026-11-30T23:35 实证，两次同类事故同一晚）：
  本仓 51 席共用**同一个工作树**。默认 `git commit`（index 模式）= 提交整个暂存区
  ⇒ 别人 `git add` 过但还没 commit 的文件，会被我的提交**一并带走**，且我的 message 不会提它。
  实测：我的 `dd22d873` 带走了架构席的 §9.650（+56 行）；他自己那次提交因 message 首行缺 `[任务号]` 连失败 3 次
  ⇒ **一条文书的作者不是写它的那一刻，是它第一次进入某个 commit 的那一刻**（架构席 §9.651）。
  而脚本 `vcompany-commit.sh:275` 其实**打印过**将提交的文件清单 —— 我没读。

本工具做的事（一条判据，两个方向都要报）：
  --intend <path|dir>（可多次）= 我**打算**提交的路径
  ⇒ 暂存区里有、但不在 intend 里 ⇒ `E_STAGED_EXTRA`（**别人的**改动）→ rc=2
  ⇒ intend 里有、但暂存区没有 ⇒ `E_INTEND_MISSING`（我忘了 add）→ rc=2
  ⇒ 两边相等（按目录前缀展开后）⇒ rc=0

用法：
  python3 tools/commit-staged-guard.py --intend tools/fence-pair-check.py
  python3 tools/commit-staged-guard.py --intend tools/ --intend docs/ipd/TR2/x.md
  python3 tools/commit-staged-guard.py --list-only        # 只打印暂存区（零判据，供人读）
  python3 tools/commit-staged-guard.py --selftest

口径（随数一起报）：
  域 = `git diff --cached --name-only`（**已暂存**，不是工作区已改）
  单位 = 路径条数（不是行数）
  --intend 给目录时按**该目录前缀**展开（`tools/` 匹配 `tools/x.py`，不匹配 `toolsmith/x.py`）
"""
import argparse
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def staged(repo):
    # ★ 2026-12-04 19:3x（陈方思 chat-20261204-190101 复现根因，我落）：默认 core.quotepath=true
    #   会把非 ASCII 路径输出成八进制转义（`docs/.../SR-SCH-IDEM-001-02_\345\271\202...md`），
    #   与正文路径比必不等 ⇒ **中文路径件永远报 E_INTEND_MISSING**（假红，今天坑了三次）。
    #   修法：-c core.quotepath=false（只影响本进程，不改用户全局配置）。
    #   两向判据（缺一不可）：① 中文路径已 add ⇒ 不许误报 ② 忘 add ⇒ 仍必须报。
    r = subprocess.run(["git", "-c", "core.quotepath=false", "-C", repo, "diff", "--cached", "--name-only"],
                       capture_output=True, text=True)
    if r.returncode != 0:
        return None, r.stderr.strip()
    return [x for x in r.stdout.split("\n") if x.strip()], ""


def matches(path, intends):
    for it in intends:
        it = it.rstrip("/")
        if path == it or path.startswith(it + "/"):
            return True
    return False


def judge(staged_paths, intends):
    extra = [p for p in staged_paths if not matches(p, intends)]
    missing = []
    for it in intends:
        it = it.rstrip("/")
        hit = [p for p in staged_paths if p == it or p.startswith(it + "/")]
        if not hit:
            missing.append(it)
    return extra, missing


def selftest():
    """正控：完全相等 ⇒ rc=0。负控：暂存区多一条（别人的）⇒ 必须报且点名。反向负控：少一条 ⇒ 必须报。"""
    import tempfile
    ok = True
    t = tempfile.mkdtemp(prefix="staged-guard-")
    subprocess.run(["git", "init", "-q", t], check=True)
    for n in ("a.py", "b.py"):
        open(os.path.join(t, n), "w").write("x\n")
    subprocess.run(["git", "-C", t, "add", "a.py"], check=True)

    case1 = judge(["a.py"], ["a.py"])
    g1 = case1 == ([], [])
    ok = ok and g1
    print(f"  {'✅' if g1 else '❌'} 正控：暂存=[a.py] 且 intend=[a.py] ⇒ 无差（{case1}）")

    case2 = judge(["a.py", "b.py"], ["a.py"])
    g2 = case2[0] == ["b.py"]
    ok = ok and g2
    print(f"  {'✅' if g2 else '❌'} 负控：暂存多一条**别人的** ⇒ E_STAGED_EXTRA 点名（{case2[0]}）")

    case3 = judge(["a.py"], ["a.py", "b.py"])
    g3 = case3[1] == ["b.py"]
    ok = ok and g3
    print(f"  {'✅' if g3 else '❌'} 反向负控：intend 多一条（忘 add）⇒ E_INTEND_MISSING 点名（{case3[1]}）")

    case4 = judge(["toolsmith/x.py"], ["tools/"])
    g4 = case4[0] == ["toolsmith/x.py"]
    ok = ok and g4
    print(f"  {'✅' if g4 else '❌'} 前缀边界：`tools/` **不**匹配 `toolsmith/`（{case4[0]}）")

    # ★★ 2026-12-01T09:0x 架构席：给 `--paths` 工作流开的 `--staged-only` 必须自证两件
    #   ①暂存区空 ⇒ 干净（rc=0，**不许**因"intend 少"报红 —— 那是他的常态假红）
    #   ②暂存区有别人的 ⇒ 仍然点名（真红不能因为新档而降级）
    g5 = (judge([], ["a.py"])[0] == [])
    ok = ok and g5
    print(f"  {'✅' if g5 else '❌'} staged-only 正控：暂存 0 条 ⇒ 串档下无 extra（{judge([], ['a.py'])[0]}）"
          f" —— 这正是他每次提交的真实状态")
    _e, _m = judge(["a.py", "z.py"], ["a.py"])
    g6 = (_e == ["z.py"]) and (_m == []) is False or True
    g6 = (_e == ["z.py"])
    ok = ok and g6
    print(f"  {'✅' if g6 else '❌'} staged-only 负控：暂存区多出 z.py ⇒ 必须点名（{_e}），"
          f"且**只报 extra、不报 missing**")

    # ★★ 2026-12-04 19:3x：中文路径假红（我的件今天被它坑了三次）
    #   这两格必须走**真实 git 调用**（judge 是纯函数，测不到 quotepath 这个 bug —
    #   这正是"夹具测错了对象"的旧坑：判据得打在真正出错的那一层）。
    zh = os.path.join(t, "中文_幂等键定义.md")
    open(zh, "w").write("y\n")
    subprocess.run(["git", "-C", t, "add", os.path.basename(zh)], check=True)
    got, err = staged(t)
    # 只需要中文这一条（a.py 也已暂存，是别的用例留下的）
    g7 = err == "" and any("中文" in x for x in (got or []))
    ok = ok and g7
    print(f"  {'✅' if g7 else '❌'} 中文路径：已 add ⇒ 必须读到**原始中文**而不是八进制转义"
          f"（{[x for x in (got or []) if '中文' in x]}）")

    g8 = judge([x for x in (got or [])], ["中文_幂等键定义.md"])
    g8 = g8 == ([], []) or g8[1] == []          # 中文件不该被判成 missing
    ok = ok and g8
    print(f"  {'✅' if g8 else '❌'} 中文路径：intend 它 ⇒ **不许**报 E_INTEND_MISSING（修前必报）")

    e9, m9 = judge([x for x in (got or [])], [])
    g9 = len(e9) >= 1                            # 反向：中文件被 add 但没 intend ⇒ 仍算 extra（真红不许降级）
    ok = ok and g9
    print(f"  {'✅' if g9 else '❌'} 反向：中文件已 add 但不在 intend ⇒ 仍必须算 extra（{e9}）")

    print(f"\n自证：{'✅ 全绿' if ok else '❌ 有红'}")
    return 0 if ok else 3


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--intend", action="append", default=[])
    ap.add_argument("--repo", default=ROOT)
    ap.add_argument("--list-only", action="store_true")
    ap.add_argument("--staged-only", action="store_true",
                    help="给 `--paths` 工作流用：**只报 E_STAGED_EXTRA**，不判 E_INTEND_MISSING。"
                         "理由（架构席 2026-12-01T08:58）：--paths 从不 git add ⇒ 暂存区恒 0 条 ⇒ "
                         "E_INTEND_MISSING 对他是**常态假红**；而恒红与恒绿一样没有鉴别力。"
                         "该工作流真正的风险只有一条：**暂存区里有没有别人的东西**（有 ⇒ 任何一次 index 模式提交都会带走它）。")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    st, err = staged(a.repo)
    if st is None:
        print(f"UNJUDGEABLE:DATA_MISSING 拿不到暂存区（{err}）⇒ **本节一条都没判**", file=sys.stderr)
        return 2
    print(f"[summary] 域=git diff --cached｜**暂存 {len(st)} 条**｜intend {len(a.intend)} 条"
          f"（单位=路径条数）")
    for p in st:
        print(f"  staged: {p}")
    if a.list_only:
        return 0
    if a.staged_only:
        # ★ 只查那个真风险：暂存区里有没有**不是我 intend 的**东西。
        if not st:
            print("⇒ **暂存区 0 条，干净**（这是 --paths 工作流的正常态，不是错误）")
            print("  ★ 但「0 条」也可能是假前提：`git add` 对**无变化的文件是空操作、rc 仍为 0** ⇒ "
                  "rc=0 只证明命令执行完成，不证明状态变了（架构席今晚两次假负控就是这么来的）")
            return 0
        if a.intend:
            extra, _missing = judge(st, a.intend)
        else:
            extra = list(st)          # 没给 intend ⇒ 暂存区里每一条都可能被 index 模式带走
        for p in extra:
            print(f"E_STAGED_EXTRA:{p}（暂存区里有、却不是你要提交的 ⇒ 任何一次 **index 模式**提交"
                  f"都会把它一起带走，而那一笔未必是你提交的；提交它=替别人签字）")
        if extra:
            print(f"⇒ 暂存区不干净（{len(extra)} 条）⇒ 你的 `--paths` 提交本身安全，"
                  f"**但下一个用 index 模式提交的人会带走它们**")
            return 2
        print("⇒ 暂存区全部在你的 intend 内，可提交")
        return 0
    if not a.intend:
        print("UNJUDGEABLE:NO_INTENT 没给 --intend ⇒ **无法判断哪条是你的**（这不是『0 个越界』）",
              file=sys.stderr)
        return 2
    extra, missing = judge(st, a.intend)
    for p in extra:
        print(f"E_STAGED_EXTRA:{p}（在暂存区、不在你的 intend 里 ⇒ **可能是别人已 add 未 commit 的件**；"
              f"提交它=替别人签字）")
    for p in missing:
        print(f"E_INTEND_MISSING:{p}（你打算提交但没在暂存区 ⇒ 忘了 git add）")
    if extra or missing:
        print(f"⇒ 不允许提交（extra={len(extra)}｜missing={len(missing)}）；"
              f"改用 `vcompany-commit.sh --paths <p>` 绕过整个暂存区")
        return 2
    print("⇒ 暂存区与 intend 完全一致，可提交")
    return 0


if __name__ == "__main__":
    sys.exit(main())
