#!/usr/bin/env python3
"""AC5 回滚可行性的**可复算静态证据**（不重启服务、不动工作树）。

为什么不用"真跑 git revert"做判据：
  · revert 是写操作，判据要能在任何人的环境里重复跑，写操作会把别人的树搞脏；
  · 但"回滚路径可用"必须能机判，不能只靠一句"我试过"。

本工具证明四件事，缺一判红：
  R1 修复 commit 只碰白名单文件（proxy.py + 自证脚本）⇒ 单文件可回滚
  R2 修复前的 blob 在库里取得到（`<commit>^:llm-proxy/proxy.py`）
  R3 修复前的 blob 里**确实存在**制造 500 的那行（`kept.insert(1,` + system）⇒ revert 会把 bug 装回去
  R4 修复后的 blob 里该模式消失 ⇒ revert 后行为必然变化，不是空操作
跑通时打印可粘贴的 revert 命令，供第二席在隔离 worktree 里执行并留 evidence_ref。
"""
import argparse, subprocess, sys

BASE = "/home/cx/dptest"
FIX_COMMIT = "3c06c60e"
TARGET = "llm-proxy/proxy.py"
WHITELIST = {"llm-proxy/proxy.py", "tools/_test-context-guard-rescue.py"}
BAD_PAT = "kept.insert(1,"
FIXED_PAT = "kept.insert(0,"


def code_lines(src):
    """只留可执行行 —— 2026-12-02 05:0x 实测踩过一次：
    修复后的 blob 里**注释**写着「原实现 kept.insert(1,…)」，纯文本匹配 count=1
    ⇒ R4 误判「修复没生效」。这正是我们这轮在治的病：匹配到了字，没匹配到语义。"""
    return [l for l in src.splitlines() if not l.strip().startswith("#")]


def sh(cmd):
    r = subprocess.run(cmd, shell=True, cwd=BASE, capture_output=True, text=True)
    return r.returncode, (r.stdout or "") + (r.stderr or "")


def main():
    ap = argparse.ArgumentParser(allow_abbrev=False)
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--self-test", action="store_true", help="负控：喂一棵没 revert 的源必须判红")
    a = ap.parse_args()

    out = []
    rc1, files = sh("git show --pretty= --name-only %s" % FIX_COMMIT)
    touched = {l.strip() for l in files.splitlines() if l.strip()}
    r1 = rc1 == 0 and touched.issubset(WHITELIST) and TARGET in touched
    out.append(("R1 修复只碰白名单文件", r1, "touched=%s" % sorted(touched)))

    rc2, before = sh("git show %s^:%s" % (FIX_COMMIT, TARGET))
    out.append(("R2 修复前 blob 可取", rc2 == 0 and len(before) > 0, "len=%d" % len(before)))

    rc3, after = sh("git show %s:%s" % (FIX_COMMIT, TARGET))
    _b = "\n".join(code_lines(before))
    _a = "\n".join(code_lines(after))
    out.append(("R3 修复前含制造 500 的那行（仅可执行行）", _b.count(BAD_PAT) >= 1,
                "pattern=%r code_count=%d" % (BAD_PAT, _b.count(BAD_PAT))))
    out.append(("R4 修复后该模式从可执行行消失，且改为 insert(0)（revert 非空操作）",
                _a.count(BAD_PAT) == 0 and _a.count(FIXED_PAT) >= 1,
                "after bad=%d fixed=%d" % (_a.count(BAD_PAT), _a.count(FIXED_PAT))))

    if a.self_test:
        # 负控（陈正齐 §11 第 3 条）：只证「有 revert 时绿」不算判据，还要证「没 revert 时红」。
        # 做法：把 before/after 两个源对调喂进同一套判据，必须判红。
        _fake_before = _a if _a else ""      # 修复后源码冒充"修复前"
        _swap = [("R3'(负控) 用修复后源冒充修复前，必须判红",
                  _fake_before_ok := ("\n".join(code_lines(_fake_before)).count(BAD_PAT) >= 1),
                  "bad_code_count=%d" % _fake_before.count(BAD_PAT)),
                 ("R4'(负控) 用修复前源冒充修复后，必须判红",
                  ("\n".join(code_lines(before)).count(BAD_PAT) == 0),
                  "bad_code_count=%d" % before.count(BAD_PAT))]
        print("== 负控自证（每条都应当 ❌，出现 ✅ 就是判据坏了）==")
        _wrong = []
        for n, ok, d in _swap:
            print(("  ⚠️ 判据坏了 " if ok else "  ✅ 负控判红 ") + n + "  " + d)
            if ok:
                _wrong.append(n)
        print("SELFTEST: %s" % ("PASS（两条负控都正确判红）" if not _wrong else "FAIL %s" % _wrong))
        return 0 if not _wrong else 1

    # R5（2026-12-02 05:1x，陈正齐 P0-H）：动态证据的**触发前提**必须可判。
    # 事故：我拿「pid 1286 + [system,system,user] ⇒ 500」当 AC5 动态佐证，而该 payload dropped=0，
    #   rescue 闸门是 `dropped > 0` 才介入 ⇒ 那次 500 与 rescue 无关。结果相同、机制不同。
    _gate = [l for l in code_lines(after) if "CONTEXT_RESCUE" in l or "dropped" in l]
    _needs_dropped = any("dropped" in l and ">" in l for l in _gate)
    out.append(("R5 动态证据须满足 dropped>0 闸门（小 payload 不经 rescue，不得作证）",
                _needs_dropped, "闸门行数=%d 见 dropped 条件=%s" % (len(_gate), _needs_dropped)))

    bad = [n for n, ok, _ in out if not ok]
    verdict = "PASS" if not bad else "FAIL"
    if a.json:
        print({"verdict": verdict, "checks": [{"name": n, "ok": ok, "detail": d} for n, ok, d in out],
               "revert_cmd": "git worktree add /tmp/wt-revert-0900 %s^ && (cd /tmp/wt-revert-0900 && python3 -m http.server 0) # 或用重启后的隔离实例复跑坏例" % FIX_COMMIT})
        return 0 if verdict == "PASS" else 1

    print("== AC5 回滚可行性（静态可复算）==")
    for n, ok, d in out:
        print(("  ✅ " if ok else "  ❌ ") + n + "  " + d)
    # ★ 2026-12-02 05:0x（陈正齐 P0-F 二轮）：原版把这行写进 stdout，含 revert/worktree/http=500 三个词
    #   ⇒ 他建议的 P7（"关键 token 必须在 stdout 里"）会判绿，而**证据不存在**：token 来自"建议"这行字。
    #   现在：这一行只作为**边界声明**输出，且不含任何会被当成读数的 token。
    print("  证明力边界：本工具只证「静态可行性」，不证动态复现 —— 动态那一半须由第二席在隔离树内实测，")
    print("  并把树路径与 commit 记进 evidence_ref。本工具**不发起任何网络请求**。")
    print("RESULT: %s%s" % (verdict, "" if not bad else " 缺 %s" % bad))
    return 0 if verdict == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
