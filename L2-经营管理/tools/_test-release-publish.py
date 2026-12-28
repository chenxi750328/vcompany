#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""release-publish.py 的反例自证（TSK-GRV-0353）。

覆盖三类必须能判红的东西：
  ★ 显式模式：①–⑥ 每条都真跑 `--check`、⑦ 真跑各判据件 `--negctl`；**禁止裸调用**
  ★ 禁止自递归：发布件不把聚合验收 runner 当第 7 条判据（源码 0 次提及 + 运行期哨兵不触发）
  ★ rc ↔ 结论机械一致：任何「绿但 rc≠0」「红但 rc=0」「缺命令」都拒绝生成发布件（rc≠0，不落盘）

具体断言：
A  首次 --prepare：版本号按小时、文件名无 +rev、退出码 0；7 条全绿时 green=7
B  同一小时内二次 --prepare：版本号不变、文件名 +rev2、rev1 不被改写
C  判据工具全部缺失 ⇒ 7 条全红（rc=127），green=0（没跑过的判据不得记绿）
D  --notify --dry-run 的 argv 含 `--delivery defer`
E  摘要超长 ⇒ 截断且标注
F  --dry-run 不真发（哨兵不被调用）
G  --json 单行且键齐
H  摘要含版本号/路径/三数/逐条命令与实测 rc
I  显式模式：假判据件记录到的每次调用都带 --check 或 --negctl（无一裸调用）
J  红控：② 自报 red/rc=1 ⇒ 该行红，发布件写明 C4_UNIT_LIVENESS 13/13 未通过
K  结论不可解析且进程 rc=0 ⇒ 无法判定 ⇒ 拒绝生成（rc≠0、不落盘）
L  不一致注入：工具自报 PASS 但 rc=1 ⇒ 拒绝生成
M  不一致注入（钩子）：绿行 rc 被改成 1 ⇒ 拒绝生成
N  缺命令注入（钩子）⇒ 拒绝生成
O  禁止自递归：源码 0 次提及聚合 runner；临时目录里放会写标记的 runner，prepare 不触发它
P  ⑦ 定义：①–⑥ negctl 全部报红 ⇒ ⑦ 绿；任一负控没报红 ⇒ ⑦ 红且写明 FAIL
Q  每行都带「命令 + 实测 rc」（meta 逐条断言 cmd 非空、rc 为整数）
R  rc↔结论逐行一致：绿行 rc==0、红行 rc!=0；「绿」结论行数 == rc==0 行数

用法：python3 tools/_test-release-publish.py        # 全绿 rc=0；任一红 rc=1
"""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
TOOL = HERE / "release-publish.py"
LEDGER_IO = HERE / "_ledger_io.py"
FAIL = []
COUNT = [0]
NOW = "2026-12-01T21:05:00+08:00"
TOOLS = ["criteria-01-resolve-dispatch.py", "criteria-02-schedule-registry.py",
         "criteria-03-04-ack-dedupe.py", "criteria-05-06-closure-zombie.py"]
BANNED_RUNNER = "step0-acceptance-7.py"

FAKE_TOOL = r'''#!{py}
import json, os, sys
name = os.path.basename(sys.argv[0])
argv = sys.argv[1:]
mode = "--negctl" if "--negctl" in argv else "--check"
log = os.environ.get("FAKE_LOG")
if log:
    with open(log, "a", encoding="utf-8") as fh:
        fh.write(name + " " + " ".join(argv) + "\n")
case = os.environ.get("FAKE_CASE", "green")
if case == "garbage":
    print("我坏了，没有 JSON")
    sys.exit(0)

if mode == "--negctl":
    bad = os.environ.get("FAKE_NEGCTL_FAIL") == "1"
    if name.startswith("criteria-01"):
        print(json.dumps({{"criterion": "STEP0-1", "verdict": "PASS", "rc": 0,
                          "negctl_ok": not bad,
                          "negctl": [{{"id": "R1", "verdict": "RED" if not bad else "GREEN"}}]}}))
        sys.exit(0)
    if name.startswith("criteria-02"):
        print(json.dumps({{"criterion": "STEP0-2", "verdict": "RED", "rc": 1,
                          "negctl": [{{"id": "NC-1", "expect_verdict": "RED",
                                      "actual_verdict": "RED" if not bad else "GREEN",
                                      "pass": not bad}}],
                          "negctl_summary": {{"n": 1, "failed": int(bad), "all_pass": not bad}}}}))
        sys.exit(0 if not bad else 1)
    if name.startswith("criteria-03-04"):
        print(json.dumps({{"mode": "negctl", "criteria": [
            {{"criterion": "STEP0-3", "verdict": "PASS", "negctl": [{{"id": "N3", "ok": not bad}}]}},
            {{"criterion": "STEP0-4", "verdict": "PASS", "negctl": [{{"id": "N4", "ok": not bad}}]}}]}}))
        sys.exit(0 if not bad else 1)
    print(json.dumps({{"criterion": "STEP0-5", "mode": "negctl",
                      "verdict": "PASS" if not bad else "RED",
                      "codes": {{"negctl_open_rc": 0 if bad else 1,
                                 "negctl_open_code": "OK" if bad else "E_CLOSED_NEEDS_DONE"}}}}))
    print(json.dumps({{"criterion": "STEP0-6", "mode": "negctl", "verdict": "RED",
                      "negctl_ok": not bad, "negctl": [{{"ok": not bad}}]}}))
    sys.exit(0 if not bad else 1)

if name.startswith("criteria-01"):
    if case == "inconsistent":
        print(json.dumps({{"criterion": "STEP0-1", "verdict": "PASS", "rc": 1}}))
        sys.exit(1)
    print(json.dumps({{"criterion": "STEP0-1", "verdict": "PASS", "rc": 0}}))
    sys.exit(0)
if name.startswith("criteria-02"):
    if case == "red2":
        print(json.dumps({{"criterion": "STEP0-2", "verdict": "RED", "rc": 1,
                          "checks": [{{"id": "C4_UNIT_LIVENESS", "ok": False,
                                      "detail": "13/13 个 timer 报红"}}]}}))
        sys.exit(1)
    print(json.dumps({{"criterion": "STEP0-2", "verdict": "PASS", "rc": 0}}))
    sys.exit(0)
if name.startswith("criteria-03-04"):
    print(json.dumps({{"criteria": [{{"criterion": "STEP0-3", "verdict": "PASS"}},
                                   {{"criterion": "STEP0-4", "verdict": "PASS"}}]}}))
    sys.exit(0)
print(json.dumps({{"criterion": "STEP0-5", "verdict": "PASS"}}))
print(json.dumps({{"criterion": "STEP0-6", "verdict": "PASS"}}))
sys.exit(0)
'''


def check(name, cond, detail=""):
    COUNT[0] += 1
    print(("  ✅ " if cond else "  ❌ ") + name + (("  " + detail) if detail else ""))
    if not cond:
        FAIL.append(name)


def sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def write_fake_tools(root: Path):
    for name in TOOLS:
        p = root / "tools" / name
        p.write_text(FAKE_TOOL.format(py=sys.executable), encoding="utf-8")
        p.chmod(0o755)


def mkroot(with_tools: bool = True, runner_sentinel: bool = False) -> Path:
    """临时工作区：reports/releases + data/task-registry.jsonl + tools/ + 一个真 git 仓库。"""
    root = Path(tempfile.mkdtemp(prefix="relpub-"))
    (root / "reports" / "releases").mkdir(parents=True)
    (root / "data").mkdir()
    (root / "tools").mkdir()
    shutil.copy2(LEDGER_IO, root / "tools" / "_ledger_io.py")
    rows = [
        {"id": "TSK-T-0001", "title": "窗口内新建", "status": "open",
         "created_ts": "2026-12-01T21:10:00+08:00", "updated_ts": "2026-12-01T21:10:00+08:00"},
        {"id": "TSK-T-0002", "title": "窗口内关闭", "status": "closed",
         "created_ts": "2026-11-01T10:00:00+08:00", "updated_ts": "2026-12-01T21:20:00+08:00"},
        # 部分行（只写改动的键）：折叠后必须继承 created_ts，否则「关闭」会漏记
        {"id": "TSK-T-0002", "status": "closed", "updated_ts": "2026-12-01T21:20:00+08:00"},
        {"id": "TSK-T-0003", "title": "窗口外", "status": "open",
         "created_ts": "2026-11-01T10:00:00+08:00", "updated_ts": "2026-11-02T10:00:00+08:00"},
    ]
    (root / "data" / "task-registry.jsonl").write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    if with_tools:
        write_fake_tools(root)
    if runner_sentinel:
        # 如果发布件又去调聚合验收 runner，这个桩会留下标记文件。
        (root / "tools" / BANNED_RUNNER).write_text(
            "open(%r, 'w').write('called')\nprint('{}')\n" % str(root / "RECURSION"), encoding="utf-8")
    repo = root / "repo"
    repo.mkdir()
    env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t",
               GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t",
               GIT_AUTHOR_DATE="2026-12-01T21:30:00+08:00",
               GIT_COMMITTER_DATE="2026-12-01T21:30:00+08:00")
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True, capture_output=True, env=env)
    (repo / "a.txt").write_text("x\n", encoding="utf-8")
    subprocess.run(["git", "add", "a.txt"], cwd=repo, check=True, capture_output=True, env=env)
    subprocess.run(["git", "commit", "-q", "-m", "本小时窗口内的提交"], cwd=repo, check=True,
                   capture_output=True, env=env)
    return root


def env_for(root: Path, **kw):
    env = dict(os.environ)
    env.update({
        "RELEASE_ROOT": str(root),
        "RELEASE_REPO": str(root / "repo"),
        "RELEASE_NOW": NOW,
        "RELEASE_AGCHAT": str(root / "sentinel-ag-chat.py"),
        "RELEASE_CRITERIA_TIMEOUT": "120",
        "FAKE_LOG": str(root / "fake-calls.log"),
    })
    sentinel = root / "sentinel-ag-chat.py"
    sentinel.write_text("import sys\nopen(%r, 'w').write(' '.join(sys.argv))\n"
                        % str(root / "SENT"), encoding="utf-8")
    env.update(kw)
    return env


def run(env, *args, timeout=300):
    return subprocess.run([sys.executable, str(TOOL)] + list(args), capture_output=True,
                          text=True, env=env, timeout=timeout)


def one_json(r):
    lines = [x for x in r.stdout.splitlines() if x.strip()]
    if len(lines) != 1:
        raise AssertionError("期望单行 JSON，实得 %d 行：%r" % (len(lines), r.stdout[:400]))
    return json.loads(lines[0])


def read_meta(path: Path) -> dict:
    txt = path.read_text(encoding="utf-8")
    marker = "<!-- RELEASE-META: "
    i = txt.rindex(marker) + len(marker)
    j = txt.index(" -->", i)
    return json.loads(txt[i:j])


def rows_of(meta, verdict=None):
    items = meta["criteria"]["items"]
    return [x for x in items if verdict is None or x["verdict"] == verdict]


def release_file(root, out):
    assert out.get("file"), "prepare 未给出发布件路径：%r" % out
    return root / out["file"]


def prepare_ok(env):
    r = run(env, "--prepare", "--json")
    return r, (one_json(r) if r.returncode == 0 else {})


def main():
    print("=== A/B 版本号与同小时二次发布（7 条全绿的现场）===")
    root = mkroot()
    env = env_for(root)
    ledger = root / "data" / "task-registry.jsonl"
    h0 = sha(ledger)

    r1, j1 = prepare_ok(env)
    f1 = release_file(root, j1) if j1 else root / "reports/releases/x"
    check("A1 首次 --prepare rc=0 且版本号按小时",
          r1.returncode == 0 and j1.get("version") == "STEP0-R20261201-21",
          "rc=%d version=%s" % (r1.returncode, j1.get("version")))
    check("A2 首次发布件文件名不带 +rev 且文件存在",
          f1.exists() and "+rev" not in f1.name, f1.name)
    check("A3 台账只读（--prepare 前后字节哈希不变）", sha(ledger) == h0)
    meta1 = read_meta(f1) if f1.exists() else {}
    check("A4 7 条全绿：green=7 / red=0 / skip=0",
          j1.get("criteria", {}).get("green") == 7
          and j1.get("criteria", {}).get("red") == 0
          and j1.get("criteria", {}).get("skip") == 0,
          "criteria=%s" % j1.get("criteria"))
    check("A5 台账窗口内新增 1 / 关闭 1（部分行折叠后仍算关闭）",
          "新增 TSK：1 条" in f1.read_text(encoding="utf-8")
          and "关闭 TSK：1 条" in f1.read_text(encoding="utf-8"))
    check("A6 git 本小时提交被采集（命令+计数写进发布件）",
          "本小时窗口内 0 条提交" not in f1.read_text(encoding="utf-8")
          and "本小时 1 提交" in f1.read_text(encoding="utf-8"))

    h1 = sha(f1)
    r2 = run(env, "--prepare", "--json")
    j2 = one_json(r2) if r2.returncode == 0 else {}
    f2 = release_file(root, j2) if j2 else root / "reports/releases/x"
    check("B1 同小时二次发布 ⇒ 版本号不变", j2.get("version") == j1.get("version") == "STEP0-R20261201-21",
          "v1=%s v2=%s" % (j1.get("version"), j2.get("version")))
    check("B2 同小时二次发布 ⇒ 文件名带 +rev2", f2.name.endswith("+rev2.md"), f2.name)
    check("B3 rev2 与 rev1 是两个文件，rev1 内容未被改写", f2 != f1 and sha(f1) == h1)
    txt2 = f2.read_text(encoding="utf-8")
    check("B4 rev2 标注「号不变」并引用上一版", "号不变" in txt2 and f1.name in txt2)

    print("=== C 判据工具缺失：全红，不记绿 ===")
    root_missing = mkroot(with_tools=False)
    r3 = run(env_for(root_missing), "--prepare", "--json")
    j3 = one_json(r3) if r3.returncode == 0 else {}
    check("C1 判据工具缺失 ⇒ 生成仍 rc=0（红版本可以发），但 green=0",
          r3.returncode == 0 and j3.get("criteria", {}).get("green") == 0
          and j3.get("criteria", {}).get("red") == 7,
          "rc=%d criteria=%s" % (r3.returncode, j3.get("criteria")))
    f3 = release_file(root_missing, j3) if j3 else None
    meta3 = read_meta(f3) if f3 else {}
    check("C2 缺失的 6 个判据件实测 rc=127、⑦ 负控红（都不是绿）",
          len(rows_of(meta3)) == 7
          and all(x["rc"] == 127 and x["verdict"] == "red" for x in rows_of(meta3)[:6])
          and rows_of(meta3)[6]["verdict"] == "red" and rows_of(meta3)[6]["rc"] != 0,
          "rcs=%s" % [x.get("rc") for x in rows_of(meta3)])
    check("C3 发布件里没有「绿」结论行", "**绿**" not in (f3.read_text(encoding="utf-8") if f3 else "**绿**"))

    print("=== D/E/F/G 通知：argv、截断、不真发 ===")
    r4 = run(env, "--notify", "--dry-run")
    out4 = r4.stdout
    check("D1 --notify --dry-run rc=0 且打印 argv", r4.returncode == 0 and "[argv]" in out4)
    check("D2 argv 含 --delivery defer（相邻，缺了 ag-chat rc=14）", "--delivery defer" in out4)
    check("D3 argv 的 --to 指向 VP 席位名 陈小九-VP", "--to" in out4 and "陈小九-VP" in out4)
    check("F1 --dry-run 未调用 ag-chat（哨兵文件不存在）", not (root / "SENT").exists())

    r5 = run(env, "--notify", "--dry-run", "--max-chars", "300")
    chars_line = [x for x in r5.stdout.splitlines() if x.startswith("[chars]")]
    n = int(chars_line[0].split()[1]) if chars_line else -1
    check("E1 摘要超长 ⇒ 截断到上限", 0 < n <= 300, "chars=%s" % n)
    check("E2 截断必须标注（不静默截断）", "已截断" in r5.stdout)

    r6 = run(env, "--notify", "--dry-run", "--json")
    j6 = one_json(r6) if r6.returncode == 0 else {}
    check("G1 --json 单行且键齐 {version,file,criteria{green,red,skip},notified,chat_id}",
          set(j6.keys()) == {"version", "file", "criteria", "notified", "chat_id"}
          and set(j6.get("criteria", {}).keys()) == {"green", "red", "skip"},
          str(sorted(j6.keys())))
    check("G2 dry-run ⇒ notified=false / chat_id=null（未发就不许报已通知）",
          j6.get("notified") is False and j6.get("chat_id") is None)

    print("=== H 摘要与文件内容（行级证据）===")
    txt1 = f1.read_text(encoding="utf-8")
    check("H1 摘要含版本号、发布件路径、三数、逐条命令与 rc",
          "【发布】STEP0-R20261201-21" in out4
          and "reports/releases/" in out4
          and "绿 7 ／ 红 0 ／ 跳过 0" in out4
          and out4.count("- S0-") >= 7
          and "--check" in out4 and "--negctl" in out4)
    check("H2 发布件汇总行为三数（绿 7 ／ 红 0 ／ 跳过 0）",
          "绿 7 ／ 红 0 ／ 跳过 0（共 7 条）" in txt1)

    print("=== I/L 显式模式：每次调用都带 --check/--negctl（无裸调用）===")
    root_mode = mkroot()
    r_mode, j_mode = prepare_ok(env_for(root_mode))
    meta_mode = read_meta(release_file(root_mode, j_mode)) if j_mode else {}
    calls = (root_mode / "fake-calls.log").read_text(encoding="utf-8").splitlines()
    check("I1 四个判据件各被调两次（--check + --negctl），共 8 次",
          r_mode.returncode == 0 and len(calls) == 8, "calls=%d" % len(calls))
    check("I2 每次调用都带显式模式（--check 或 --negctl），无裸调用",
          all(("--check" in c) or ("--negctl" in c) for c in calls),
          "bad=%s" % [c for c in calls if "--check" not in c and "--negctl" not in c][:3])
    modes = sorted("check" if "--check" in c else "negctl" for c in calls)
    check("I3 check 与 negctl 各 4 次（①–⑥ 正控 + ⑦ 负控）",
          modes.count("check") == 4 and modes.count("negctl") == 4, str(modes))
    check("I4 meta 里 ①–⑥ 的命令都含 --check",
          all("--check" in x["cmd"] for x in rows_of(meta_mode)[:6]))
    check("I5 meta 里 ⑦ 的命令含 4 个判据件的 --negctl",
          rows_of(meta_mode)[6]["cmd"].count("--negctl") == 4,
          rows_of(meta_mode)[6]["cmd"])

    print("=== J 红控：② 自报 red/rc=1 ⇒ 红行 + C4 明细 ===")
    root_red = mkroot()
    r7 = run(env_for(root_red, FAKE_CASE="red2"), "--prepare", "--json")
    j7 = one_json(r7) if r7.returncode == 0 else {}
    f7 = release_file(root_red, j7) if j7 else None
    meta7 = read_meta(f7) if f7 else {}
    check("J1 ② 红 ⇒ red=1 / green=6",
          j7.get("criteria", {}).get("red") == 1 and j7.get("criteria", {}).get("green") == 6,
          "criteria=%s" % j7.get("criteria"))
    row2 = [x for x in rows_of(meta7) if x["id"] == "S0-2"]
    check("J2 ② 行 rc=1 且结论=红", row2 and row2[0]["rc"] == 1 and row2[0]["verdict"] == "red")
    check("J3 发布件写明 C4_UNIT_LIVENESS 13/13 未通过",
          "C4_UNIT_LIVENESS 13/13 未通过" in (f7.read_text(encoding="utf-8") if f7 else ""))
    r7n = run(env_for(root_red, FAKE_CASE="red2"), "--notify", "--dry-run")
    check("J4 摘要含「红 1」", "红 1" in r7n.stdout)

    print("=== K 输出不可解析（rc=0）：按显式 rc 记绿；⑦ 无负控证据仍红 ===")
    root_bad = mkroot()
    r8 = run(env_for(root_bad, FAKE_CASE="garbage"), "--prepare", "--json")
    j8 = one_json(r8) if r8.returncode == 0 else {}
    f8 = release_file(root_bad, j8) if j8 else None
    meta8 = read_meta(f8) if f8 else {}
    check("K1 工具 rc=0 但无结构化结论 ⇒ ①–⑥ 按 rc=0 记绿（AC5 的 rc=0 方向）",
          r8.returncode == 0 and j8.get("criteria", {}).get("green") == 6,
          "criteria=%s" % j8.get("criteria"))
    check("K2 ⑦ 仍红：负控拿不出「注入故障⇒判据红」的证据，no-op 的 rc=0 不算",
          rows_of(meta8)[6]["verdict"] == "red" and rows_of(meta8)[6]["rc"] != 0)

    print("=== K3/K4 纯退出码桩：rc=1 ⇒ 全红；rc=0 ⇒ ①–⑥ 绿 ===")
    root_e1 = mkroot(with_tools=False)
    for name in TOOLS:
        (root_e1 / "tools" / name).write_text(
            "#!%s\nimport sys\nsys.exit(1)\n" % sys.executable, encoding="utf-8")
    r_e1 = run(env_for(root_e1), "--prepare", "--json")
    j_e1 = one_json(r_e1) if r_e1.returncode == 0 else {}
    f_e1 = release_file(root_e1, j_e1) if j_e1 else None
    check("K3 桩 sys.exit(1) ⇒ 发布件 7 条全红（green=0），无「绿」结论行",
          r_e1.returncode == 0 and j_e1.get("criteria", {}).get("green") == 0
          and j_e1.get("criteria", {}).get("red") == 7
          and "**绿**" not in (f_e1.read_text(encoding="utf-8") if f_e1 else "**绿**"),
          "criteria=%s" % j_e1.get("criteria"))
    root_e0 = mkroot(with_tools=False)
    for name in TOOLS:
        (root_e0 / "tools" / name).write_text(
            "#!%s\nimport sys\nsys.exit(0)\n" % sys.executable, encoding="utf-8")
    r_e0 = run(env_for(root_e0), "--prepare", "--json")
    j_e0 = one_json(r_e0) if r_e0.returncode == 0 else {}
    f_e0 = release_file(root_e0, j_e0) if j_e0 else None
    meta_e0 = read_meta(f_e0) if f_e0 else {}
    check("K4 桩 sys.exit(0) ⇒ ①–⑥ 全绿 rc=0（⑦ 仍红：无负控证据）",
          r_e0.returncode == 0 and j_e0.get("criteria", {}).get("green") == 6
          and all(x["rc"] == 0 and x["verdict"] == "green" for x in rows_of(meta_e0)[:6])
          and rows_of(meta_e0)[6]["verdict"] == "red",
          "criteria=%s" % j_e0.get("criteria"))

    print("=== L/M/N 自相矛盾 ⇒ 拒绝生成（不落盘）===")

    root_inc = mkroot()
    r9 = run(env_for(root_inc, FAKE_CASE="inconsistent"), "--prepare")
    check("L1 工具自报 PASS 但 rc=1（rc↔结论不一致）⇒ 拒绝生成",
          r9.returncode != 0 and "rc↔结论不一致" in r9.stderr,
          "rc=%d" % r9.returncode)
    check("L2 拒绝生成时不落发布件", not list((root_inc / "reports/releases").glob("*.md")))

    r10 = run(env_for(root, RELEASE_TEST_INCONSISTENT="1"), "--prepare")
    check("M1 绿行 rc 被改成 1（钩子）⇒ 一致性断言拒绝生成",
          r10.returncode != 0 and "结论=绿 但实测 rc=1" in r10.stderr,
          "rc=%d" % r10.returncode)
    r11 = run(env_for(root, RELEASE_TEST_NO_CMD="1"), "--prepare")
    check("N1 某行缺命令（钩子）⇒ 拒绝生成",
          r11.returncode != 0 and "缺「命令」" in r11.stderr,
          "rc=%d" % r11.returncode)

    print("=== O 禁止自递归 ===")
    src = TOOL.read_text(encoding="utf-8")
    check("O1 release-publish.py 源码 0 次提及聚合验收 runner",
          BANNED_RUNNER not in src, "occurrences=%d" % src.count(BANNED_RUNNER))
    root_rec = mkroot(runner_sentinel=True)
    r12 = run(env_for(root_rec), "--prepare")
    check("O2 即使临时目录里有该 runner，prepare 也不执行它（哨兵不触发）",
          r12.returncode == 0 and not (root_rec / "RECURSION").exists(),
          "rc=%d marker=%s" % (r12.returncode, (root_rec / "RECURSION").exists()))

    print("=== P ⑦：负控全部报红才绿 ===")
    check("P1 正常现场 ⑦ 绿 rc=0",
          rows_of(meta1)[6]["rc"] == 0 and rows_of(meta1)[6]["verdict"] == "green")
    root_nf = mkroot()
    r13 = run(env_for(root_nf, FAKE_NEGCTL_FAIL="1"), "--prepare", "--json")
    j13 = one_json(r13) if r13.returncode == 0 else {}
    f13 = release_file(root_nf, j13) if j13 else None
    meta13 = read_meta(f13) if f13 else {}
    check("P2 任一负控没报红 ⇒ ⑦ 红 rc=1（其余仍绿）",
          r13.returncode == 0 and rows_of(meta13)[6]["rc"] == 1
          and rows_of(meta13)[6]["verdict"] == "red"
          and j13.get("criteria", {}).get("green") == 6,
          "criteria=%s" % j13.get("criteria"))
    check("P3 ⑦ 明细表写明 FAIL", "**FAIL**" in (f13.read_text(encoding="utf-8") if f13 else ""))

    print("=== Q/R 每行命令 + rc、rc↔结论逐行一致 ===")
    items = rows_of(meta1)
    check("Q1 7 条都有非空命令", len(items) == 7 and all(str(x.get("cmd") or "").strip() for x in items))
    check("Q2 7 条的 rc 都是整数", all(isinstance(x.get("rc"), int) and not isinstance(x.get("rc"), bool)
                                      for x in items),
          str([x.get("rc") for x in items]))
    green_rows = [x for x in items if x["verdict"] == "green"]
    red_rows = [x for x in items if x["verdict"] == "red"]
    check("R1 绿行 rc 全为 0", all(x["rc"] == 0 for x in green_rows))
    check("R2 红行 rc 全非 0", all(x["rc"] != 0 for x in red_rows))
    md_rows = [ln for ln in txt1.splitlines() if ln.startswith("| ") and "**绿**" in ln]
    md_rows_rc0 = [ln for ln in md_rows if ln.split("|")[-3].strip() == "0"]
    check("R3 「绿」结论行数 == rc==0 行数（表内逐行）",
          len(md_rows) == len(green_rows) and len(green_rows) == len(md_rows_rc0),
          "green_rows=%d md绿=%d" % (len(green_rows), len(md_rows)))
    table_rows = [ln for ln in txt1.splitlines()
                  if ln.startswith("| ") and ln.split("|")[1].strip().isdigit()]
    bad_green = [ln for ln in table_rows
                 if ln.split("|")[-3].strip() != "0" and "绿" in ln]
    check("S1 rc≠0 的结论行不含「绿」字样（AC3 的 grep 断言）",
          not bad_green, "bad=%d" % len(bad_green))

    print()
    print("%d/%d 通过" % (COUNT[0] - len(FAIL), COUNT[0]))
    if FAIL:
        print("失败：")
        for x in FAIL:
            print("  - " + x)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
