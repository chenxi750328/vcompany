#!/usr/bin/env python3
"""_test-task-commits-log.py — TSK-DEL-0954/T6：task-commits.py --log 整行复制写路径修复的判据。

缺陷（CCB-20261210 §1.2.2③，复现脚本判据 CL_STALE_UPDATED_TS）：
  --log 走 `new = dict(row)` 整行复制，只追加 commits[] 条目，
  **不刷新 updated_ts、不改 by** ⇒ 新行的 updated_ts 仍是上一任写入者的旧时刻，
  by 仍是继承来的工具名 ⇒ 「提交登记」在台账时间轴上不可见（CL_STALE_UPDATED_TS=3177/3182）。

三阶自证（R-20261211）：
  ① 反例：手工构造「旧行为」形状的行（dict 复制、不刷 updated_ts/by）⇒ 判据必须判其不合格
     —— 证明判据对坏数据真的红，不是永远绿的空判据（R11）。
  ② 好数据：真跑 CLI（临时 registry + 临时 git 仓）⇒ --log 后新行 updated_ts == commits[-1].at
     且 by == 真实 actor ⇒ 判据绿。
  ③ 负控：断言助手对故意错误的期望必须抛错 —— 证明①的红不是断言框架坏了。

用法：python3 tools/_test-task-commits-log.py   （rc=0 全过；非 0 = 缺陷仍活或判据坏）
"""
import json
import os
import subprocess
import sys
import tempfile

TOOL = "/home/cx/dptest/tools/task-commits.py"
FAILS = []


def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + ((" — " + detail) if detail else ""))
    if not cond:
        FAILS.append(name)


def make_tmp_repo_and_card(tmp):
    repo = os.path.join(tmp, "repo")
    os.makedirs(repo, exist_ok=True)
    subprocess.run(["git", "init", "-q", repo], check=True)
    subprocess.run(["git", "-C", repo, "config", "user.email", "t@t"], check=True)
    subprocess.run(["git", "-C", repo, "config", "user.name", "t"], check=True)
    with open(os.path.join(repo, "f.txt"), "w") as f:
        f.write("x")
    subprocess.run(["git", "-C", repo, "add", "f.txt"], check=True)
    subprocess.run(["git", "-C", repo, "commit", "-qm", "test commit for T6"], check=True)
    sha = subprocess.run(["git", "-C", repo, "rev-parse", "HEAD"],
                         capture_output=True, text=True, check=True).stdout.strip()
    # 一张「旧 updated_ts + 旧 by」的卡（缺陷复现形状）
    old_ts = "2026-11-29T18:41:51+08:00"
    card = {"id": "TSK-DEL-0572", "status": "open", "by": "task-update",
            "updated_ts": old_ts, "created_ts": "2026-11-01T00:00:00+08:00",
            "title": "T6 夹具卡"}
    reg = os.path.join(tmp, "registry.jsonl")
    with open(reg, "w", encoding="utf-8") as f:
        f.write(json.dumps(card, ensure_ascii=False) + "\n")
    return repo, reg, sha, old_ts


def last_row(reg, tid):
    last = None
    with open(reg, encoding="utf-8") as f:
        for ln in f:
            ln = ln.strip()
            if ln:
                d = json.loads(ln)
                if d.get("id") == tid:
                    last = d
    return last


def stage0_harness_selftest():
    """③ 负控：判据框架自身必须能红 —— 假期望必须被计入失败（防恒绿空判据，R11）。"""
    before = len(FAILS)
    check("neg-control-intentional-fail", False)
    check("stage3-负控:框架对假期望确实计红", len(FAILS) == before + 1)
    FAILS.pop()  # 收回这次故意失败，不算真失败


def stage1_counterexample():
    """① 反例：旧行为形状（dict 复制不刷 updated_ts/by）⇒ 判据必须判不合格。"""
    old_ts = "2026-11-29T18:41:51+08:00"
    row = {"id": "X", "status": "open", "by": "task-update", "updated_ts": old_ts}
    buggy_new = dict(row)                      # 复现旧写路径：整行复制
    buggy_new["commits"] = [{"sha": "a" * 40, "at": "2026-12-10T01:20:00+08:00"}]
    # 判据：updated_ts 必须 == commits[-1].at（提交登记时刻必须在时间轴上可见）
    criterion_ok = buggy_new["updated_ts"] == buggy_new["commits"][-1]["at"]
    check("stage1-反例:旧行为形状被判不合格(判据不空转)", not criterion_ok,
          "旧行为 updated_ts=%s ≠ commit.at ⇒ 判据对坏数据红" % buggy_new["updated_ts"])
    # by 同理：旧行为 by 仍是继承的旧工具名 ⇒ 判据必须判不合格
    check("stage1-反例:旧行为 by 继承被判不合格", buggy_new.get("by") != "chenfangjin")


def stage2_cli_fixed_behavior(tmp):
    """② 好数据：真跑 CLI ⇒ 修复后 updated_ts/by 必须刷新。"""
    repo, reg, sha, old_ts = make_tmp_repo_and_card(tmp)
    env = dict(os.environ, TASK_REGISTRY=reg, TASK_COMMITS_REPO=repo,
               TASK_ACTOR="")
    r = subprocess.run([sys.executable, TOOL, "--log", "TSK-DEL-0572",
                        "--sha", sha, "--by", "chenfangjin", "--json"],
                       capture_output=True, text=True, env=env, timeout=120)
    check("stage2-CLI:--log 退出码 0", r.returncode == 0,
          "rc=%s stderr=%s" % (r.returncode, r.stderr[-200:]))
    new = last_row(reg, "TSK-DEL-0572")
    if not new:
        check("stage2-CLI:新行存在", False)
        return
    commits = new.get("commits") or []
    check("stage2-CLI:commits 追加成功", len(commits) == 1 and commits[0]["sha"] == sha)
    check("stage2-CLI:updated_ts 刷新为提交登记时刻(非旧值)",
          new.get("updated_ts") == commits[-1].get("at") and new.get("updated_ts") != old_ts,
          "updated_ts=%s commits.at=%s old=%s" % (new.get("updated_ts"), commits[-1].get("at"), old_ts))
    check("stage2-CLI:by 为真实 actor(非继承的旧工具名)",
          new.get("by") == "chenfangjin", "by=%r" % new.get("by"))
    # 真负控：若 CLI 输出行 updated_ts 仍是旧值 ⇒ 上面断言必须红（此处用假期望验证判据可红）
    bad_expect = (new.get("updated_ts") == old_ts)
    check("stage3-负控:旧值形状会触发红(判据非恒绿)", bad_expect is False,
          "若修复失效，updated_ts 回到旧值 ⇒ 本判据红")


def main():
    stage0_harness_selftest()
    stage1_counterexample()
    with tempfile.TemporaryDirectory() as tmp:
        stage2_cli_fixed_behavior(tmp)
    print("---")
    if FAILS:
        print("RESULT: RED (%d failed): %s" % (len(FAILS), FAILS))
        return 1
    print("RESULT: GREEN (all pass)")
    return 0


if __name__ == "__main__":
    sys.exit(main())