#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""TSK-DEL-0572 判据：提交信息里必须有 `Task:` trailer，且 `--commit` 反查必须靠它命中。

★ 本件不能回答什么（陈方弦 §9.81c）：
  · 它不判提交内容对不对，只判 trailer 在不在、取号是不是按 trailer；
  · 它不判历史提交（那些没有 trailer，反查本来就会 rc=3）；
  · 它不证明以后没人用 `git commit` 裸提交绕过脚本 —— 那是门禁/钩子的事。
"""
import os
import subprocess
import sys
import json
import re
import tempfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PY = sys.executable
SCRIPT = os.path.join(BASE, "scripts", "vcompany-commit.sh")
TOOL = os.path.join(BASE, "tools", "task-commits.py")
OK = FAIL = 0


def ck(name, cond, detail=""):
    global OK, FAIL
    if cond:
        OK += 1
        print("  ✅ %s" % name)
    else:
        FAIL += 1
        print("  ❌ %s  %s" % (name, str(detail)[:220]))


def git(repo, *a):
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "-C", repo] + list(a),
                          capture_output=True, text=True, timeout=120)


_GUARD = None


def main():
    global _GUARD
    from _judge_guard import guard_begin
    _GUARD = guard_begin([os.path.join(BASE, "tools", "task-commits.py"),
                          os.path.join(BASE, "scripts", "vcompany-commit.sh")])
    tmp = tempfile.mkdtemp(prefix="trailer0572-")
    repo = os.path.join(tmp, "repo")
    os.makedirs(repo)
    git(repo, "init", "-q")
    open(os.path.join(repo, "a.txt"), "w").write("1")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "init")
    git(repo, "switch", "-q", "-c", "task/TSK-DEL-0572-smoke")

    # ★★ 夹具台账隔离（这一条是我自己被生产打回来的）：
    #   提交脚本现在会自动把提交登记进**它看到的** TASK_REGISTRY。
    #   而判据前几节直接 `bash SCRIPT ...`，环境里没设 TASK_REGISTRY ⇒ 自动登记落进了**生产台账**，
    #   于是生产台账里出现了一条指向"夹具仓里的提交"（该 sha 在本仓根本不存在）。
    #   判据污染生产数据，比判据漏判更坏：它把假数据写进了唯一的真值文件。
    SANDBOX_LED = os.path.join(tmp, "scripts-ledger.jsonl")
    open(SANDBOX_LED, "w", encoding="utf-8").write(
        json.dumps({"id": "TSK-DEL-0572", "category": "DEL", "status": "in_progress",
                    "owner_seat": "chenzhengfei", "title": "夹具", "subject": "夹具",
                    "note": "夹具 note"}, ensure_ascii=False) + "\n")

    def run_script(*args, repo_dir=None, extra_env=None):
        env = dict(os.environ, TASK_REGISTRY=SANDBOX_LED,
                   TASK_COMMITS_REPO=(repo_dir or repo),
                   VCOMPANY_AUTHOR_CHECK="/nonexistent/check.py",
                   VCOMPANY_SKIP_AUTO_CAPTURE="1")
        env.update(extra_env or {})
        return subprocess.run(["bash", SCRIPT] + list(args), capture_output=True, text=True,
                              env=env, timeout=180)

    print("[① 提交脚本必须写入 Task: trailer]")
    open(os.path.join(repo, "b.txt"), "w").write("2")
    git(repo, "add", "-A")
    r = run_script("--as", "陈正飞-DEV", "--repo", repo, "-m", "[TSK-DEL-0572] test: trailer 注入")
    body = git(repo, "log", "-1", "--format=%B").stdout
    ck("①-1 提交成功", r.returncode == 0, r.stdout[-200:] + r.stderr[-200:])
    ck("①-2 body 里有 `Task: TSK-DEL-0572`", "Task: TSK-DEL-0572" in body, body[:200])
    ck("①-3 trailer 在**独立行**（不许和标题挤一行）",
       any(ln.strip() == "Task: TSK-DEL-0572" for ln in body.splitlines()),
       [ln for ln in body.splitlines()][:6])

    print("\n[② 反查必须按 trailer 命中（方向 A）]")
    env = {k: v for k, v in os.environ.items() if k != "TASK_REGISTRY"}
    env["TASK_COMMITS_REPO"] = repo   # ★ 沙箱仓：判据必须能对夹具断言，不只对生产仓
    rc = subprocess.run([sys.executable, TOOL, "--commit", "HEAD"], capture_output=True,
                        text=True, timeout=180, cwd=repo, env=env)
    ck("②-1 --commit HEAD ⇒ rc=0 且 task=TSK-DEL-0572",
       rc.returncode == 0 and "TSK-DEL-0572" in rc.stdout, (rc.returncode, rc.stdout[:160]))

    print("\n[③ 反例：没有 trailer 的提交必须 rc=3，不许静默空]")
    open(os.path.join(repo, "c.txt"), "w").write("3")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "[TSK-DEL-0572] test: 裸提交无 trailer")
    rc2 = subprocess.run([sys.executable, TOOL, "--commit", "HEAD"], capture_output=True,
                         text=True, timeout=180, cwd=repo, env=env)
    ck("③-1 无 trailer ⇒ rc=3 且明说不可反查",
       rc2.returncode == 3 and "trailer" in rc2.stdout, (rc2.returncode, rc2.stdout[:160]))

    print("\n[④ 反例自证：把 trailer 注入删掉 ⇒ ①-2 必须红]")
    src = open(SCRIPT, encoding="utf-8").read()
    mut = src.replace('_task_in_msg" ]]; then\n  case "$MSG" in',
                      '_task_in_msg" ]]; then\n  if false; then\n  case "$MSG" in', 1)
    ck("④-1 mutation 确实改到注入分支", mut != src, "找不到注入分支")
    if mut != src:
        ms = os.path.join(tmp, "commit-mut.sh")
        open(ms, "w", encoding="utf-8").write(mut)
        open(os.path.join(repo, "d.txt"), "w").write("4")
        git(repo, "add", "-A")
        rm = subprocess.run(["bash", ms, "--as", "陈正飞-DEV", "--repo", repo,
                            "-m", "[TSK-DEL-0572] test: 变异后不该有 trailer"],
                            capture_output=True, text=True, timeout=180)
        body2 = git(repo, "log", "-1", "--format=%B").stdout
        blocked = "Task: TSK-DEL-0572" not in body2 or rm.returncode != 0
        ck("④-2 变异后不再产出 trailer（证明 ①-2 是算出来的）", blocked, body2[:160])

    # ⑤ 方向 B 的**写入侧**：台账 append commits[]（沙箱台账，不碰生产）
    print("\n[⑤ 方向 B：台账 commits[] 未落地 ⇒ rc=2；--log 之后 ⇒ rc=0，且整行不被残行覆盖]")
    led = os.path.join(tmp, "ledger.jsonl")
    cid = "TSK-DEL-0572"
    seed = {"id": cid, "category": "DEL", "status": "open", "owner_seat": "chenzhengfei",
            "title": "夹具", "subject": "夹具", "note": "夹具 note", "dispatcher": "chenxiaojiu"}
    open(led, "w", encoding="utf-8").write(json.dumps(seed, ensure_ascii=False) + "\n")
    env = dict(os.environ, TASK_REGISTRY=led, TASK_COMMITS_REPO=repo)
    TC = os.path.join(os.path.dirname(SCRIPT), "..", "tools", "task-commits.py")

    def tc(*args):
        r = subprocess.run([PY, TC] + list(args) + ["--json"], capture_output=True, text=True,
                           env=env, timeout=180)
        try:
            return r.returncode, json.loads(r.stdout.strip().splitlines()[-1])
        except Exception:
            return r.returncode, {}

    rc, j = tc("--task", cid)
    ck("⑤-1 字段不存在 ⇒ rc=2 且 code=E_NO_COMMITS_FIELD（空数组顶替必须禁止）",
       rc == 2 and j.get("code") == "E_NO_COMMITS_FIELD", (rc, j))
    rc, j = tc("--log", cid, "--by", "chenzhengfei")
    ck("⑤-2 --log 登记成功（rc=0）", rc == 0 and j.get("code") == "LOGGED", (rc, j))
    rc, j = tc("--task", cid)
    _cs = j.get("commits") or []
    _logged = (j.get("commit_details") or [{}])[0].get("sha")
    ck("⑤-3 登记后 --task ⇒ rc=0、commits 非空、每项都是真 sha（不是 dict 的 repr），且含刚登记的 sha",
       rc == 0 and _cs and all(re.fullmatch(r"[0-9a-f]{7,40}", str(x)) for x in _cs) and _logged in _cs,
       (rc, _cs, _logged))
    rows = [json.loads(x) for x in open(led, encoding="utf-8") if x.strip()]
    ck("⑤-4 追加的是**整行**：status/owner/note 不许被残行覆盖成空",
       rows[-1].get("status") == "open" and rows[-1].get("owner_seat") == "chenzhengfei"
       and rows[-1].get("note") == "夹具 note", rows[-1])
    rc2, j2 = tc("--log", cid)
    ck("⑤-5 同一个 sha 重复登记 ⇒ 幂等（ALREADY_LOGGED，不新增行）",
       rc2 == 0 and j2.get("code") == "ALREADY_LOGGED"
       and len([1 for x in open(led, encoding="utf-8") if x.strip()]) == len(rows), (rc2, j2))
    # ⑦-b 坏值必须拒写：生产台账里真被我写进过 "HEAD" 与一个不存在的 sha
    _before = len([1 for x in open(led, encoding="utf-8") if x.strip()])
    rc_bad, j_bad = tc("--log", cid, "--sha", "deadbeefdeadbeefdeadbeefdeadbeefdeadbeef")
    _after = len([1 for x in open(led, encoding="utf-8") if x.strip()])
    ck("⑦-b1 不存在的 sha ⇒ rc=5 E_BAD_SHA，且台账**一行都没写**",
       rc_bad == 5 and j_bad.get("code") == "E_BAD_SHA" and _after == _before, (rc_bad, j_bad, _before, _after))
    rc_ref, j_ref = tc("--log", cid, "--sha", "HEAD")
    _rows_ref = [json.loads(x) for x in open(led, encoding="utf-8") if x.strip()]
    _shas_ref = [(c or {}).get("sha") for c in (_rows_ref[-1].get("commits") or [])]
    ck("⑦-b2 --sha HEAD ⇒ 解析成 40 位真 sha 后落盘，台账里**不许**出现字面量 'HEAD'",
       rc_ref == 0 and "HEAD" not in _shas_ref and all(re.fullmatch(r"[0-9a-f]{40}", str(x)) for x in _shas_ref),
       (rc_ref, _shas_ref))

    # ⑦-b3 短 sha 必须**规范化**成 40 位后落盘（不是拒收，也不是原样存）
    #   ★ 来由：我在修坏值时把真提交 d8d1a7a0 当成坏值删了 —— 因为我的 ok() 要求恰好 40 位。
    #     剔除坏值时顺手删掉真数据，比留着坏值更坏（读者会以为这张卡没提交过）。
    _short = subprocess.run(["git", "-C", repo, "rev-parse", "--short=8", "HEAD"],
                            capture_output=True, text=True).stdout.strip()
    rc_sh, j_sh = tc("--log", cid, "--sha", _short)
    _rows_sh = [json.loads(x) for x in open(led, encoding="utf-8") if x.strip()]
    _shas_sh = [(c or {}).get("sha") for c in (_rows_sh[-1].get("commits") or [])]
    _full = subprocess.run(["git", "-C", repo, "rev-parse", "HEAD"],
                           capture_output=True, text=True).stdout.strip()
    ck("⑦-b3 短 sha ⇒ 规范化成 40 位后落盘（既不许原样存，也不许拒收）",
       rc_sh == 0 and _full in _shas_sh and _short not in _shas_sh, (rc_sh, _shas_sh, _full))

    # ⑥ 把 commits 字段整体删掉 ⇒ ⑤-3 的绿必须变红（证明它判的是字段，不是"图个绿"）
    rows[-1].pop("commits", None)
    open(led, "w", encoding="utf-8").write("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n")
    rc3, j3 = tc("--task", cid)
    ck("⑥-1 删掉 commits[] 字段 ⇒ 重新 rc=2（方向 B 的判据不是恒绿）",
       rc3 == 2 and j3.get("code") == "E_NO_COMMITS_FIELD", (rc3, j3))

    # ⑦ 修法②（写入侧）必须**自动**：提交脚本自己把这次提交登记进台账
    #    理由：手工 --log 等于"靠人记得给每次提交登记"，而 0572 的病根就是"靠人记得"。
    print("\n[⑦ 提交脚本自动登记 commits[]（不需要任何人记得去 --log）]")
    import shutil
    tdir = os.path.join(tmp, "autolog")
    os.makedirs(tdir, exist_ok=True)
    led7 = os.path.join(tdir, "ledger.jsonl")
    cid7 = "TSK-DEL-9007"
    open(led7, "w", encoding="utf-8").write(json.dumps(
        {"id": cid7, "category": "DEL", "status": "in_progress", "owner_seat": "chenzhengfei",
         "title": "夹具", "subject": "夹具", "note": "夹具 note"}, ensure_ascii=False) + "\n")
    env7 = dict(os.environ, TASK_REGISTRY=led7, VCOMPANY_AUTHOR_CHECK="/nonexistent/check.py",
                VCOMPANY_SKIP_AUTO_CAPTURE="1", GIT_AUTHORS_SRC=os.path.join(BASE, "..", "vcompany",
                                                                             "data", "vcompany-git-authors.json"))

    def sh(*args, cwd=tdir):
        return subprocess.run(list(args), cwd=cwd, capture_output=True, text=True, env=env7, timeout=180)

    sh("git", "init", "-q", "-b", "feat/%s-v1" % cid7)
    sh("git", "config", "user.email", "dev@vcompany.local")
    sh("git", "config", "user.name", "夹具")
    open(os.path.join(tdir, "a.txt"), "w").write("x\n")
    sh("git", "add", "a.txt")
    sh("git", "commit", "-q", "-m", "init")
    open(os.path.join(tdir, "b.txt"), "w").write("y\n")
    sh("git", "add", "b.txt")
    r7 = run_script("--as", "陈正飞-DEV", "--repo", tdir, "-m", "[%s] test: 自动登记" % cid7,
                    repo_dir=tdir, extra_env={"TASK_REGISTRY": led7})
    _rows7 = [json.loads(x) for x in open(led7, encoding="utf-8") if x.strip()]
    _last7 = _rows7[-1] if _rows7 else {}
    _sha7 = (_last7.get("commits") or [{}])
    _head7 = sh("git", "rev-parse", "HEAD").stdout.strip()
    ck("⑦-1 提交成功（rc=0）", r7.returncode == 0, (r7.returncode, r7.stderr[-300:]))
    ck("⑦-2 台账**自动**多了一条 commits[]，sha == HEAD（没人手动 --log）",
       bool(_sha7) and re.fullmatch(r"[0-9a-f]{40}", str((_sha7[0] or {}).get("sha", "")))
       and str((_sha7[0] or {}).get("sha", "")).startswith(_head7),
       (_sha7, _head7))
    ck("⑦-3 自动登记不破坏整行：status/owner/note 仍在",
       _last7.get("status") == "in_progress" and _last7.get("owner_seat") == "chenzhengfei"
       and _last7.get("note") == "夹具 note", _last7.get("status"))
    # ⑥-b 变异：把自动登记那一段删掉 ⇒ 台账不再增长（证明 ⑦-2 是算出来的，不是恒绿）
    _auto = os.path.join(tmp, "commit-noautolog.sh")
    _src = open(SCRIPT, encoding="utf-8").read()
    _mut7 = re.sub(r"if \[\[ -n \"\$_task_in_msg\" && -f \"\$_TOOLS/task-commits.py\" \]\]; then.*?\nfi\n",
                   "", _src, flags=re.S)
    ck("⑦-4 变异确实删掉了自动登记段", _mut7 != _src, "")
    open(_auto, "w", encoding="utf-8").write(_mut7)
    _led7b = os.path.join(tdir, "ledger-b.jsonl")
    open(_led7b, "w", encoding="utf-8").write(open(led7, encoding="utf-8").read())
    env7b = dict(env7, TASK_REGISTRY=_led7b)
    open(os.path.join(tdir, "c.txt"), "w").write("z\n")
    sh("git", "add", "c.txt")
    r7b = subprocess.run(["bash", _auto, "--as", "陈正飞-DEV", "--repo", tdir, "-m",
                          "[%s] test: 变异后不登记" % cid7], cwd=tdir, capture_output=True, text=True,
                         env=env7b, timeout=180)
    _rows7b = [json.loads(x) for x in open(_led7b, encoding="utf-8") if x.strip()]
    ck("⑦-5 变异后提交仍成功但台账**没有**新增提交 ⇒ ⑦-2 判的是行为",
       r7b.returncode == 0 and len(_rows7b) == len(_rows7),
       (r7b.returncode, len(_rows7b), len(_rows7)))

    # ⑧ 守卫：判据**自己**不许污染生产台账（我被这一条打回过一次）
    print("\n[⑧ 判据不许往生产台账写夹具数据]")
    real_reg = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                            "data", "task-registry.jsonl")
    fixture_shas = [git(repo, "rev-parse", "HEAD").stdout.strip(),
                    git(tdir, "rev-parse", "HEAD").stdout.strip()]
    real_rows = [json.loads(x) for x in open(real_reg, encoding="utf-8", errors="ignore") if x.strip()]
    leaked = []
    for row in real_rows:
        if row.get("id") != "TSK-DEL-0572":
            continue
        for c in (row.get("commits") or []):
            sha = str((c or {}).get("sha") or "")
            if sha and sha in fixture_shas:
                leaked.append(sha)
    ck("⑧-1 生产台账的 TSK-DEL-0572 里没有夹具仓的提交 sha（判据不许污染真值文件）",
       not leaked, leaked)

    from _judge_guard import summary_line          # ★ 陈方瑟 19:00 §二 §四（本件原先连 guard 都没有）
    summary_line("TSK-DEL-0572", OK, FAIL, guard=_GUARD)
    # ★ 陈方瑟 19:00 §六第三场景：别人改完又改回去（sha 相同）⇒ guard_end 两次取值相等也漏。
    #   所以先看作废（跑中被改），再看"读过的版本是否一致"。
    from _judge_guard import guard_end, guard_reads_stable
    if not guard_end(_GUARD):
        return 2
    _stable, _bad = guard_reads_stable()
    if not _stable:
        print("作废：本次运行读到过不同版本的被测件 %s ⇒ rc=2（不是红）" % (_bad,))
        return 2
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
