#!/usr/bin/env python3
"""_test-step0-acceptance-7.py — step0-acceptance-7.py 的反例自证（A1–A10 + B1–B14）

为什么必须自测：step0-acceptance-7.py 的产出是"别人的判据绿不绿"，
如果它自己会把"工具没落地"读成 PASS、"只打 verdict 的假工具"读成绿、
"端到端腿rc=27 但顶层写 PASS"读成绿，那它只会把红灯刷成绿灯（TSK-GRV-0355 就是这么装绿的）。
所以每条断言都构造一个**假工具目录**（`--tools-dir`），让 runner 去判假工具。

A 组（原有口径，锁住别改坏）
  A1  工具缺失 ⇒ SKIP(not_built)+code=NOT_BUILT，**不得** PASS；整体 rc=2
  A2  全红 ⇒ 整体 rc=1（不是 0，也不是 2）
  A3  全绿 + 反例真报红 ⇒ rc=0（证明"全绿"这条路真的能到，不是恒红）
  A4  对方没实现 --negctl ⇒ ⑦ FAIL 且点名 MISSING_FLAG
  A5  --negctl 跑出来是绿的 ⇒ ⑦ FAIL
  A5b 否定词陷阱：「未报红」不许被数成报红
  A6  --negctl 崩溃且无标记 ⇒ ⑦ FAIL(CRASH)
  A6b 只 rc≠0、本判据名下 0 条负控 ⇒ 不许当通过（NO_NEGCTL_ITEM）
  A6c 有效负控条目 + rc≠0 ⇒ 允许按 rc 判报红（RED_BY_RC，兜底路径仍通）
  A7  --json 单行可解析、字段齐（含 why/codes）、分母 7
  A8  --only 真的筛选
  A9  跑批只读（假工具目录内容一字未变）
  A10 多判据共用工具：按 criterion 分派，不被聚合 rc 带红（③④、⑤⑥ 各一条红一条绿）

B 组（TSK-GRV-0355 新增，每条锁一列行为）
  B1  一阶·6 个只打 {"verdict":"PASS"} 的假工具 ⇒ 每条 FAIL（NO_EVIDENCE），整体 rc=1（不是绿）
  B2  一阶·rc=1 却自报 verdict=PASS ⇒ FAIL 且码为 GREENWASH_RC_VERDICT
  B2b 聚合工具：所有兄弟判据都 PASS 而进程 rc≠0 ⇒ 也是 GREENWASH_RC_VERDICT
  B3  二阶·实体装绿现场：e2e 腿 rc=27 + incidents 非空 + 顶层 PASS ⇒ FAIL(FATAL_LEG_FAILED)
  B4  仅 incidents 非空 ⇒ FAIL(FATAL_LEG_FAILED)
  B4b 反误红：负控条目名带 closed 且 rc=1 ⇒ 不算致命腿，判据仍绿
  B5  三阶·真跑但自报条数少一条 ⇒ FAIL(SELFCOUNT_MISMATCH)，理由含"自报与实列不符"
  B6  三阶·真跑且自报一致 ⇒ PASS（不误红）
  B7  检查项缺 ok / 缺 id ⇒ FAIL(ITEM_SCHEMA)
  B8  自报 PASS 但 checks 里有 ok=False ⇒ FAIL(FAILED_CHECK_UNDER_PASS)
  B9  没有 verdict 只有 rc=0 ⇒ FAIL(NO_VERDICT)（旧实现会记 PASS）
  B10 超时 ⇒ FAIL(code=TIMEOUT)，绝不计绿；缺失 ⇒ SKIP(code=NOT_BUILT) 也不是绿
  B11 负控按判据分开计数：顶层合并 5 条 + 子条 3/2 ⇒ ③取 3 条、④取 2 条（不合并成 10）
  B12 某判据名下 0 条负控 ⇒ ⑦ FAIL 且点名 NO_NEGCTL_ITEM
  B13 负控条目缺 id/name ⇒ ⑦ FAIL(NEGCTL_ITEM_SCHEMA)
  B14 致命腿不会被"有 checks"洗白：checks 全绿 + 顶层 PASS + e2e rc≠0 ⇒ 仍 FAIL

用法：
    python3 tools/_test-step0-acceptance-7.py          # rc=0 全过
    python3 tools/_test-step0-acceptance-7.py -v       # 打印每条明细
"""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
RUNNER = os.path.join(HERE, "step0-acceptance-7.py")
TOOLS = ["criteria-01-resolve-dispatch.py", "criteria-02-schedule-registry.py",
         "criteria-03-04-ack-dedupe.py", "criteria-05-06-closure-zombie.py"]
# 文件名 → 该文件负责的判据号（③④、⑤⑥ 是共用工具）
COVER = {0: [1], 1: [2], 2: [3, 4], 3: [5, 6]}

# ---------------------------------------------------------------- 假工具模板
FAKE = r'''#!/usr/bin/env python3
import json, sys
CIDS = @CIDS@
MAIN_RC = @MAIN_RC@


def payload():
    return @PAYLOAD@


def neg_payload():
@NEGBODY@


argv = sys.argv[1:]
if "--help" in argv:
    print("usage: fake-criteria-tool")
    sys.exit(0)
if "--negctl" in argv:
    neg_payload()
    sys.exit(@NEGRC@)
for _o in payload():
    print(json.dumps(_o))
sys.exit(MAIN_RC)
'''

# 负控默认分支：每个判据名下 2 条会红的条目（ok=true 表示"注入故障后判据确实报红"）
NEG_OK = '''    for c in CIDS:
        print(json.dumps({"criterion": "STEP0-%d" % c,
                          "negctl": [{"id": "NEG-%d-1" % c, "ok": True},
                                     {"id": "NEG-%d-2" % c, "ok": True}]}))'''

# 检查项默认形状：真跑过、每条有 id+ok、自报条数与实列一致
def green_payload(n=2, extra=""):
    return ('[{"criterion": "STEP0-%d" % c, "verdict": "PASS", '
            '"checks": [{"id": "C%d-%d" % (c, i), "ok": True} for i in range(@N@)], '
            '"n_checks": @N@@EXTRA@} for c in CIDS]'
            .replace("@N@", str(n)).replace("@EXTRA@", extra))


def red_payload():
    return ('[{"criterion": "STEP0-%d" % c, "verdict": "RED", '
            '"checks": [{"id": "C%d-1" % c, "ok": False}], "n_checks": 1} for c in CIDS]')


def make_dir(payload=None, cids=None, main_rc=0, negbody=NEG_OK, negrc=1,
             absent=False, multi=True, rc_by_file=None, payload_by_file=None,
             extra_files=None):
    """造一个假工具目录。payload/cids 可按文件单独覆盖。"""
    d = tempfile.mkdtemp(prefix="fake-criteria-")
    if absent:
        return d
    for i, name in enumerate(TOOLS):
        cs = (cids or {}).get(i, COVER[i] if multi else COVER[i][:1])
        pl = (payload_by_file or {}).get(i, payload or green_payload())
        rc = (rc_by_file or {}).get(i, main_rc)
        src = (FAKE.replace("@CIDS@", repr(cs))
                   .replace("@MAIN_RC@", str(rc))
                   .replace("@PAYLOAD@", pl)
                   .replace("@NEGBODY@", negbody)
                   .replace("@NEGRC@", str(negrc)))
        with open(os.path.join(d, name), "w", encoding="utf-8") as f:
            f.write(src)
    for fn, body in (extra_files or {}).items():
        with open(os.path.join(d, fn), "w", encoding="utf-8") as f:
            f.write(body)
    return d


def snapshot(d):
    h = {}
    for root, _, files in os.walk(d):
        for fn in sorted(files):
            p = os.path.join(root, fn)
            with open(p, "rb") as f:
                h[p] = hashlib.sha256(f.read()).hexdigest()
    return h


def run(tools_dir, *extra):
    return subprocess.run([sys.executable, RUNNER, "--tools-dir", tools_dir, *extra],
                          capture_output=True, text=True, timeout=900)


def run_json(tools_dir, *extra):
    p = run(tools_dir, "--json", *extra)
    try:
        j = json.loads(p.stdout.strip())
    except Exception as e:  # noqa: BLE001
        raise AssertionError(f"--json 不是合法 JSON: {e}; stdout={p.stdout[:400]!r} stderr={p.stderr[:400]!r}")
    return p, j


def rows_of(j):
    return {r["criterion"]: r for r in j["criteria"]}


def codes_of(row):
    return set(row.get("codes") or [])


VERBOSE = "-v" in sys.argv
fails = []


def check(cond, msg):
    if not cond:
        fails.append(msg)
    if VERBOSE:
        print(("  ✅ " if cond else "  ❌ ") + msg)


dirs = []


def keep(d):
    dirs.append(d)
    return d


# ================================================================ A 组
# ---------------- A1 负控：工具缺失 ⇒ SKIP，不是 PASS；整体 rc=2 ----------------
p, j = run_json(keep(make_dir(absent=True)))
rows = rows_of(j)
check(all(rows[c]["verdict"] == "SKIP(not_built)" for c in range(1, 7)),
      f"A1 工具缺失必须 SKIP(not_built)，实际 {[rows[c]['verdict'] for c in range(1, 7)]}")
check(all(rows[c]["verdict"] != "PASS" for c in range(1, 8)),
      "A1 工具缺失时任何一条都不得是 PASS（缺失不许当绿）")
check(all("NOT_BUILT" in codes_of(rows[c]) for c in range(1, 7)),
      f"A1 SKIP 必须带 code=NOT_BUILT，实际 {[rows[c]['codes'] for c in range(1, 7)]}")
check(p.returncode == 2 and j["summary"]["rc"] == 2,
      f"A1 有 SKIP ⇒ rc=2，实际进程 rc={p.returncode} / 汇总 rc={j['summary']['rc']}")
check(j["summary"]["green"] == 0 and j["summary"]["skipped"] == 7,
      f"A1 分母应是 绿0/跳7，实际 {j['summary']}")

# ---------------- A2 全红 ⇒ rc=1 ----------------
d_red = keep(make_dir(payload=red_payload()))
p, j = run_json(d_red)
check(p.returncode == 1 and j["summary"]["rc"] == 1,
      f"A2 ①–⑥ 全红 ⇒ rc=1，实际进程 rc={p.returncode} / 汇总 rc={j['summary']['rc']}")
check(j["summary"]["red"] == 6, f"A2 应红 6 条（①–⑥），实际 {j['summary']['red']}")
gate = rows_of(j)[7]
check(gate["verdict"] == "PASS",
      f"A2 反例都真报红时 ⑦ 应 PASS（证明它不是恒红），实际 {gate['verdict']}: {gate['evidence'][:140]}")

# ---------------- A3 正样本：全绿 + 反例真红 ⇒ rc=0 ----------------
# 已知边界（显式锁住，别把它读成"能拦撒谎"）：结构自洽的假工具——
#   每个判据都打 {"criterion":"STEP0-N","verdict":"PASS",
#                 "checks":[{"id":..,"ok":true},...],"n_checks":N}，
#   --negctl 打 negctl:[{"id":..,"ok":true}] 且 rc=1 ——
# 在 runner 这里是 **7/7 绿 / rc=0**，且这是**可接受**的：runner 做的是结构核对，
# 只能核出「只有 verdict 没有证据」（B1）与「rc 与 verdict 打架」（B2）这类破绽，
# 核不出"证据本身是编的"。下面这条断言把这个边界钉死（不许谁为了让它变红去放宽被测行为），
# 也不许有人拿"全绿"当"判据能识别撒谎"。
d_ok = keep(make_dir())
p, j = run_json(d_ok)
check(p.returncode == 0 and j["summary"]["green"] == 7 and j["summary"]["skipped"] == 0,
      f"A3 全绿 ⇒ rc=0 / 绿7 / 跳0，实际 rc={p.returncode} {j['summary']}")
check("总判据 7 / 绿 7 / 红 0 / 跳过 0" in run(d_ok).stdout,
      "A3 人读表必须打印分母（总判据 7 / 绿 7 / 红 0 / 跳过 0）")

# ---------------- A4 没实现 --negctl ⇒ ⑦ FAIL 且点名 ----------------
NEG_MISSING = '''    sys.stderr.write("usage: fake-criteria-tool\\n"
                     "fake-criteria-tool: error: unrecognized arguments: --negctl\\n")
    sys.exit(2)'''
p, j = run_json(keep(make_dir(negbody=NEG_MISSING, negrc=2)))
gate = rows_of(j)[7]
check(gate["verdict"] == "FAIL", f"A4 未实现 --negctl ⇒ ⑦ 必 FAIL，实际 {gate['verdict']}")
check("MISSING_FLAG" in gate["evidence"],
      f"A4 证据里要点名缺 --negctl（MISSING_FLAG），实际 {gate['evidence'][:180]}")
check(p.returncode == 1, f"A4 ⑦ 红 ⇒ 整体 rc=1，实际 {p.returncode}")

# ---------------- A5 --negctl 是绿的 ⇒ ⑦ FAIL（恒真式） ----------------
NEG_GREEN = '''    for c in CIDS:
        print(json.dumps({"criterion": "STEP0-%d" % c,
                          "negctl": [{"name": "inject-fault", "verdict": "green"}]}))'''
p, j = run_json(keep(make_dir(negbody=NEG_GREEN, negrc=0)))
gate = rows_of(j)[7]
check(gate["verdict"] == "FAIL" and ("GREEN" in gate["evidence"] or "NO_RED" in gate["evidence"]),
      f"A5 负控不红必须判 FAIL(GREEN/NO_RED)，实际 {gate['verdict']}: {gate['evidence'][:140]}")
check(p.returncode == 1, f"A5 负控绿 ⇒ 整体 rc=1，实际 {p.returncode}")

# A5b 否定词陷阱："未报红" 不许被数成报红
NEG_TEXT = '''    print("负控：未报红（这条判据没被抓住）")'''
p, j = run_json(keep(make_dir(negbody=NEG_TEXT, negrc=0)))
gate = rows_of(j)[7]
check(gate["verdict"] == "FAIL",
      f"A5b '未报红'不得算报红（否则 parser 会把失败读成通过），实际 {gate['verdict']}: {gate['evidence'][:140]}")

# ---------------- A6 崩溃 + 无标记 ⇒ ⑦ FAIL ----------------
NEG_CRASH = '''    sys.stderr.write("Traceback (most recent call last):\\n  File \\"x.py\\", line 1\\nValueError: boom\\n")'''
p, j = run_json(keep(make_dir(negbody=NEG_CRASH, negrc=1)))
gate = rows_of(j)[7]
check(gate["verdict"] == "FAIL" and "CRASH" in gate["evidence"],
      f"A6 崩溃不证明判对，应 FAIL(CRASH)，实际 {gate['verdict']}: {gate['evidence'][:140]}")

# A6b 只靠 rc≠0 不再算通过（本判据名下 0 条负控 = 没有反例自证）
NEG_RCONLY = '''    print("negctl: injected fault case executed")'''
p, j = run_json(keep(make_dir(negbody=NEG_RCONLY, negrc=3)))
gate = rows_of(j)[7]
check(gate["verdict"] == "FAIL" and "NO_NEGCTL_ITEM" in gate["evidence"],
      f"A6b 只 rc≠0、本判据名下 0 条负控 ⇒ 必须 FAIL(NO_NEGCTL_ITEM)，"
      f"实际 {gate['verdict']}: {gate['evidence'][:140]}")

# A6c 有条目、有 rc≠0 但条目没有 efficacy 字段 ⇒ 允许按 rc 判报红（兜底路径仍通）
NEG_BARE_ID = '''    for c in CIDS:
        print(json.dumps({"criterion": "STEP0-%d" % c,
                          "negctl": [{"id": "NEG-%d" % c, "ok": "unknown"}]}))'''
p, j = run_json(keep(make_dir(negbody=NEG_BARE_ID, negrc=3)))
gate = rows_of(j)[7]
check(gate["verdict"] == "PASS" and "RED_BY_RC" in gate["evidence"],
      f"A6c 条目在 + rc≠0 应算报红（RED_BY_RC），实际 {gate['verdict']}: {gate['evidence'][:140]}")

# ---------------- A7 --json 单行 + 字段齐 ----------------
p, j = run_json(d_ok)
check(p.stdout.count("\n") == 1,
      "A7 --json 必须是单行（多行会让下游按行解析的工具读错）")
need = {"criterion", "tool", "exists", "rc", "verdict", "evidence", "why", "codes"}
check(all(need <= set(r) for r in j["criteria"]),
      f"A7 每条必须含 {sorted(need)}，实际键集 {sorted(set(j['criteria'][0]))}")
check(j["summary"]["total"] == 7, f"A7 分母应为 7，实际 {j['summary']['total']}")
check(all(isinstance(r["why"], str) and r["why"].strip() for r in j["criteria"]),
      "A7 每条判据必须带非空 why（凭什么这么判）")

# ---------------- A8 --only 真的筛选 ----------------
p, j = run_json(d_ok, "--only", "1")
check(j["summary"]["total"] == 1 and [r["criterion"] for r in j["criteria"]] == [1],
      f"A8 --only 1 应只出 1 条，实际 {[r['criterion'] for r in j['criteria']]}")
check(p.returncode == 0, f"A8 --only 1 且全绿 ⇒ rc=0，实际 {p.returncode}")
# 实测口径（2026-12-01）：`--only 1` 时 ⑦ **不参与**（⑦ 的判据对象就是 ①–⑥，
# 选 7 才会被强制把 ①–⑥ 一起跑）。所以 A8 的"全绿"夹具只需 ① 真绿，不是漏喂 negctl；
# 反过来 `--only 1,7` 必须跑满 7 条（不许把 ⑦ 缩成 2 条）。
p, j = run_json(d_ok, "--only", "1,7")
check(j["summary"]["total"] == 7 and p.returncode == 0
      and all(r["verdict"] == "PASS" for r in j["criteria"]),
      f"A8 --only 1,7 ⇒ ⑦ 依赖 ①–⑥，必须跑满 7 条且全绿 rc=0，实际 {j['summary']}")
p, j = run_json(keep(make_dir(absent=True)), "--only", "3")
check(p.returncode == 2, f"A8 --only 3（工具缺失）⇒ rc=2，实际 {p.returncode}")

# ---------------- A9 跑批只读（假工具目录内容不变） ----------------
before = snapshot(d_ok)
run(d_ok)
run(d_ok, "--json")
after = snapshot(d_ok)
check(before == after, "A9 runner 只读：跑批前后假工具目录内容必须一字不变")

# ---------------- A10 多判据共用工具：按 criterion 分派，不被聚合 rc 带红 ----------------
# 共用工具（③④、⑤⑥）的进程 rc 是**整次运行**的，不属于某一条判据；
# 分派必须按输出里的 criterion 字段拆开：同文件里一条红、另一条绿 ⇒ 绿的那条
# 不许被进程 rc / 兄弟的 FAIL 带红。③④ 与 ⑤⑥ 各造一次（实测 2026-12-01：
# 这两种形状 runner 都拆得开，⑤红⑥绿在 rc=0 与 rc=1 下都判 ⑤ FAIL / ⑥ PASS）。
A10_PAYLOAD = ('[{"criterion": "STEP0-%d" % c, '
               '"verdict": "RED" if c == 3 else "PASS", '
               '"checks": [{"id": "C%d-1" % c, "ok": c != 3}], "n_checks": 1} for c in CIDS]')
d_multi = keep(make_dir(payload=A10_PAYLOAD, multi=True, rc_by_file={2: 1}))
p, j = run_json(d_multi)
rows = rows_of(j)
check(rows[3]["verdict"] == "FAIL" and rows[4]["verdict"] == "PASS",
      f"A10 ③④ 共用工具：③红④绿必须分开判（聚合 rc=1），实际 ③={rows[3]['verdict']} ④={rows[4]['verdict']}")
check(rows[5]["verdict"] == "PASS" and rows[6]["verdict"] == "PASS",
      f"A10 ③红不牵连 ⑤⑥，实际 ⑤={rows[5]['verdict']} ⑥={rows[6]['verdict']}")
check(j["summary"]["red"] == 1 and j["summary"]["green"] == 6,
      f"A10 应 红1（③）/绿6（①②④⑤⑥⑦），实际 {j['summary']}")
check(rows[7]["verdict"] == "PASS", f"A10 负控各自有效时 ⑦ 应 PASS，实际 {rows[7]['verdict']}")

# ⑤⑥ 同样要分开判：⑤ 自报 RED（checks 有 ok=False）+ 进程 rc=1，⑥ 仍须 PASS
A10_PAYLOAD_56 = ('[{"criterion": "STEP0-%d" % c, '
                  '"verdict": "RED" if c == 5 else "PASS", '
                  '"checks": [{"id": "C%d-1" % c, "ok": c != 5}], "n_checks": 1} for c in CIDS]')
d_multi56 = keep(make_dir(payload=A10_PAYLOAD_56, multi=True, rc_by_file={3: 1}))
p, j = run_json(d_multi56)
rows = rows_of(j)
check(rows[5]["verdict"] == "FAIL" and rows[6]["verdict"] == "PASS",
      f"A10 ⑤⑥ 共用工具：⑤红⑥绿必须分开判（聚合 rc=1），实际 ⑤={rows[5]['verdict']} ⑥={rows[6]['verdict']}")
check(rows[3]["verdict"] == "PASS" and rows[4]["verdict"] == "PASS",
      f"A10 ⑤红不牵连 ③④，实际 ③={rows[3]['verdict']} ④={rows[4]['verdict']}")
check(j["summary"]["red"] == 1 and j["summary"]["green"] == 6,
      f"A10 应 红1（⑤）/绿6（①②③④⑥⑦），实际 {j['summary']}")
check(rows[7]["verdict"] == "PASS", f"A10 ⑤红时 ⑦ 仍应 PASS（负控各自有效），实际 {rows[7]['verdict']}")
check(p.returncode == 1, f"A10 有一条红 ⇒ 整体 rc=1，实际 {p.returncode}")


# ================================================================ B 组（TSK-GRV-0355）
# ---------------- B1 一阶：只打 {"verdict":"PASS"} 的假工具必须红 ----------------
BARE = '[{"criterion": "STEP0-%d" % c, "verdict": "PASS"} for c in CIDS]'
d_bare = keep(make_dir(payload=BARE, multi=False))
p, j = run_json(d_bare)
rows = rows_of(j)
check(p.returncode == 1,
      f"B1 只打 verdict=PASS 的假工具 ⇒ runner 必须 FAIL（rc=1），实际 rc={p.returncode}")
check(all(rows[c]["verdict"] == "FAIL" for c in range(1, 7)),
      f"B1 ①–⑥ 六条必须全红（不许因为自报 PASS 就记绿），实际 "
      f"{[(c, rows[c]['verdict']) for c in range(1, 7)]}")
check(all("NO_EVIDENCE" in codes_of(rows[c]) for c in range(1, 7)),
      f"B1 每条都要给码 NO_EVIDENCE，实际 {[rows[c]['codes'] for c in range(1, 7)]}")
check(j["summary"]["green"] <= 1,
      f"B1 整体不许出现大面积绿，实际 {j['summary']}")

# ---------------- B2 一阶：rc=1 却自报 verdict=PASS ⇒ GREENWASH_RC_VERDICT ----------------
d_gw = keep(make_dir(payload_by_file={0: green_payload()}, rc_by_file={0: 1}))
p, j = run_json(d_gw)
rows = rows_of(j)
check(rows[1]["verdict"] == "FAIL" and "GREENWASH_RC_VERDICT" in codes_of(rows[1]),
      f"B2 rc=1+verdict=PASS ⇒ FAIL(GREENWASH_RC_VERDICT)，实际 {rows[1]['verdict']} {rows[1]['codes']}")
check(rows[1]["rc"] == 1, f"B2 该条 rc 应如实记 1，实际 {rows[1]['rc']}")
check(all(rows[c]["verdict"] == "PASS" for c in (2, 3, 4, 5, 6)),
      f"B2 其余判据不得被牵连误红，实际 {[(c, rows[c]['verdict']) for c in (2, 3, 4, 5, 6)]}")
check(p.returncode == 1, f"B2 有一条绿洗 ⇒ 整体 rc=1，实际 {p.returncode}")

# B2b 聚合工具：兄弟全 PASS 而进程 rc≠0 ⇒ 同样算绿洗
d_gw2 = keep(make_dir(multi=True, rc_by_file={2: 1}))
p, j = run_json(d_gw2)
rows = rows_of(j)
check(all(rows[c]["verdict"] == "FAIL" and "GREENWASH_RC_VERDICT" in codes_of(rows[c]) for c in (3, 4)),
      f"B2b 聚合 rc=1 但③④都 PASS ⇒ 两条都 FAIL(GREENWASH_RC_VERDICT)，"
      f"实际 {[(c, rows[c]['verdict'], rows[c]['codes']) for c in (3, 4)]}")

# ---------------- B3 二阶：实体装绿现场（e2e rc=27 + incidents 非空 + 顶层 PASS） ----------------
FATAL_PAYLOAD = ('[{"criterion": "STEP0-%d" % c, "verdict": "PASS", '
                 '"checks": [{"id": "C%d-1" % c, "ok": True}], "n_checks": 1, '
                 '"codes": {"a_rc": 3, "c_e2e_rc": 27, "c_e2e_code": "E_ACTION_UNDECLARED"}, '
                 '"incidents": [{"code": "E2E_CLOSED_BLOCKED_BY_AC7", "severity": "high"}]} '
                 'for c in CIDS]')
d_fatal = keep(make_dir(payload_by_file={0: FATAL_PAYLOAD}))
p, j = run_json(d_fatal)
rows = rows_of(j)
check(rows[1]["verdict"] == "FAIL" and "FATAL_LEG_FAILED" in codes_of(rows[1]),
      f"B3 e2e 腿 rc=27 而顶层 PASS ⇒ 必须 FAIL(FATAL_LEG_FAILED)，"
      f"实际 {rows[1]['verdict']} {rows[1]['codes']}")
check("c_e2e_rc=27" in rows[1]["why"] or "e2e" in rows[1]["why"],
      f"B3 why 里要点名是哪条腿，实际 {rows[1]['why'][:200]}")
check(p.returncode == 1, f"B3 整体 rc=1，实际 {p.returncode}")

# ---------------- B4 仅 incidents 非空 ⇒ 同样不得为 PASS ----------------
INC_PAYLOAD = ('[{"criterion": "STEP0-%d" % c, "verdict": "PASS", '
               '"checks": [{"id": "C%d-1" % c, "ok": True}], "n_checks": 1, '
               '"incidents": [{"code": "E2E_CLOSED_BLOCKED_BY_AC7", "severity": "high"}]} '
               'for c in CIDS]')
p, j = run_json(keep(make_dir(payload_by_file={0: INC_PAYLOAD})))
rows = rows_of(j)
check(rows[1]["verdict"] == "FAIL" and "FATAL_LEG_FAILED" in codes_of(rows[1]),
      f"B4 incidents 非空 ⇒ 不得 PASS，实际 {rows[1]['verdict']} {rows[1]['codes']}")

# B4b 反误红：负控条目名带 closed 且 rc=1 ⇒ 不算致命腿（⑤ 的真实形状）
NEG_OK_CLOSED = '''    for c in CIDS:
        print(json.dumps({"criterion": "STEP0-%d" % c,
                          "negctl": [{"name": "open->closed 直跳仍被拒", "ok": True, "rc": 1},
                                     {"name": "缺 deliverables 的 close 仍被拒", "ok": True, "rc": 3}]}))'''
CLOSED_PAYLOAD = ('[{"criterion": "STEP0-%d" % c, "verdict": "PASS", '
                  '"checks": [{"id": "C%d-1" % c, "ok": True}], "n_checks": 1, '
                  '"negctl": [{"name": "open->closed 直跳仍被拒", "ok": True, "rc": 1}], '
                  '"incidents": []} for c in CIDS]')
d_closed = keep(make_dir(payload_by_file={0: CLOSED_PAYLOAD}, negbody=NEG_OK_CLOSED, negrc=1))
p, j = run_json(d_closed)
rows = rows_of(j)
check(rows[1]["verdict"] == "PASS" and "FATAL_LEG_FAILED" not in codes_of(rows[1]),
      f"B4b 负控条目名带 closed+rc=1 不是致命腿（不许误红），实际 {rows[1]['verdict']} {rows[1]['codes']}")
check(p.returncode == 0, f"B4b 全部一致 ⇒ rc=0，实际 {p.returncode}")

# ---------------- B5 三阶：真跑但自报条数少一条 ⇒ SELFCOUNT_MISMATCH ----------------
SHORT = ('[{"criterion": "STEP0-%d" % c, "verdict": "PASS", '
         '"checks": [{"id": "C%d-%d" % (c, i), "ok": True} for i in range(3)], '
         '"n_checks": 2} for c in CIDS]')
d_short = keep(make_dir(payload_by_file={0: SHORT}, multi=False))
p, j = run_json(d_short)
rows = rows_of(j)
check(rows[1]["verdict"] == "FAIL" and "SELFCOUNT_MISMATCH" in codes_of(rows[1]),
      f"B5 自报 2 条却列 3 条 ⇒ FAIL(SELFCOUNT_MISMATCH)，实际 {rows[1]['verdict']} {rows[1]['codes']}")
check("自报与实列不符" in rows[1]["why"],
      f"B5 理由必须写「自报与实列不符」，实际 {rows[1]['why'][:200]}")
check(all(rows[c]["verdict"] == "PASS" for c in (2, 3, 4, 5, 6)),
      f"B5 其余判据不得误红，实际 {[(c, rows[c]['verdict']) for c in (2, 3, 4, 5, 6)]}")

# ---------------- B6 三阶：真跑且自报一致 ⇒ PASS（不误红） ----------------
CONSISTENT = ('[{"criterion": "STEP0-%d" % c, "verdict": "PASS", '
              '"checks": [{"id": "C%d-%d" % (c, i), "ok": True} for i in range(3)], '
              '"n_checks": 3, "summary": {"n": 3}} for c in CIDS]')
p, j = run_json(keep(make_dir(payload=CONSISTENT)))
check(all(rows_of(j)[c]["verdict"] == "PASS" for c in range(1, 7)),
      f"B6 真跑且自报一致 ⇒ 必须全绿，实际 "
      f"{[(c, rows_of(j)[c]['verdict'], rows_of(j)[c]['codes']) for c in range(1, 7)]}")
check(p.returncode == 0, f"B6 全绿 ⇒ rc=0，实际 {p.returncode}")

# ---------------- B7 检查项缺 ok / 缺 id ⇒ ITEM_SCHEMA ----------------
NO_OK = ('[{"criterion": "STEP0-%d" % c, "verdict": "PASS", '
         '"checks": [{"id": "C%d-1" % c}], "n_checks": 1} for c in CIDS]')
NO_ID = ('[{"criterion": "STEP0-%d" % c, "verdict": "PASS", '
         '"checks": [{"ok": True}], "n_checks": 1} for c in CIDS]')
for tag, pl in (("缺 ok", NO_OK), ("缺 id", NO_ID)):
    p, j = run_json(keep(make_dir(payload_by_file={0: pl}, multi=False)))
    rows = rows_of(j)
    check(rows[1]["verdict"] == "FAIL" and "ITEM_SCHEMA" in codes_of(rows[1]),
          f"B7 检查项{tag} ⇒ FAIL(ITEM_SCHEMA)，实际 {rows[1]['verdict']} {rows[1]['codes']}")

# ---------------- B8 自报 PASS 但 checks 有 ok=False ⇒ FAILED_CHECK_UNDER_PASS ----------------
UNDER = ('[{"criterion": "STEP0-%d" % c, "verdict": "PASS", '
         '"checks": [{"id": "C%d-1" % c, "ok": True}, {"id": "C%d-2" % c, "ok": False}], '
         '"n_checks": 2} for c in CIDS]')
p, j = run_json(keep(make_dir(payload_by_file={0: UNDER}, multi=False)))
rows = rows_of(j)
check(rows[1]["verdict"] == "FAIL" and "FAILED_CHECK_UNDER_PASS" in codes_of(rows[1]),
      f"B8 自报 PASS 但列了 ok=False ⇒ FAIL(FAILED_CHECK_UNDER_PASS)，实际 {rows[1]['verdict']} {rows[1]['codes']}")

# ---------------- B9 没有 verdict 只有 rc=0 ⇒ NO_VERDICT（不许按 rc 记绿） ----------------
NOVERDICT = ('[{"criterion": "STEP0-%d" % c, '
             '"checks": [{"id": "C%d-1" % c, "ok": True}], "n_checks": 1} for c in CIDS]')
p, j = run_json(keep(make_dir(payload_by_file={0: NOVERDICT}, multi=False)))
rows = rows_of(j)
check(rows[1]["verdict"] == "FAIL" and "NO_VERDICT" in codes_of(rows[1]),
      f"B9 无 verdict 只有 rc=0 ⇒ FAIL(NO_VERDICT)，实际 {rows[1]['verdict']} {rows[1]['codes']}")
check(rows[1]["rc"] == 0,
      f"B9 该条 rc 仍是 0（rc=0 ≠ 绿），实际 {rows[1]['rc']}")

# ---------------- B10 超时 ⇒ FAIL(TIMEOUT)，绝不计绿；缺失 ⇒ SKIP(NOT_BUILT) ----------------
SLEEPER = "#!/usr/bin/env python3\nimport sys, time\nif '--help' in sys.argv:\n    print('usage: x'); sys.exit(0)\ntime.sleep(30)\n"
d_slow = keep(make_dir(extra_files={"criteria-01-resolve-dispatch.py": SLEEPER}))
p, j = run_json(d_slow, "--timeout", "1")
rows = rows_of(j)
check(rows[1]["verdict"] == "FAIL" and "TIMEOUT" in codes_of(rows[1]),
      f"B10 超时 ⇒ FAIL(code=TIMEOUT)，实际 {rows[1]['verdict']} {rows[1]['codes']}")
check(rows[1]["verdict"] != "PASS", "B10 超时绝不许记绿")
p2, j2 = run_json(keep(make_dir(absent=True)))
check(rows_of(j2)[1]["verdict"] == "SKIP(not_built)" and "NOT_BUILT" in codes_of(rows_of(j2)[1]),
      f"B10 缺失 ⇒ SKIP(not_built)+NOT_BUILT，实际 {rows_of(j2)[1]['verdict']} {rows_of(j2)[1]['codes']}")

# ---------------- B11 负控按判据分开计数（顶层合并 5 条不许算两次） ----------------
NEG_MERGED = '''    merged = [{"id": "NEG-M-%d" % i, "ok": True} for i in range(5)]
    for c in CIDS:
        n = 3 if c == 3 else 2
        print(json.dumps({"criterion": "STEP0-%d" % c,
                          "negctl": [{"id": "NEG-%d-%d" % (c, i), "ok": True} for i in range(n)]}))
    print(json.dumps({"tool": "fake-34", "verdict": "PASS", "negctl": merged}))'''
d_negm = keep(make_dir(negbody=NEG_MERGED, negrc=1, multi=True))
p, j = run_json(d_negm)
gate = rows_of(j)[7]
check(gate["verdict"] == "PASS",
      f"B11 负控各自有效 ⇒ ⑦ PASS，实际 {gate['verdict']}: {gate['evidence'][:200]}")
check("3=RED_OK[3条]" in gate["evidence"],
      f"B11 ③ 应只算自己名下 3 条（不许拿顶层合并的 5 条），实际 {gate['evidence'][:280]}")
check("4=RED_OK[2条]" in gate["evidence"],
      f"B11 ④ 应只算自己名下 2 条，实际 {gate['evidence'][:280]}")
check("[5条]" not in gate["evidence"] and "[10条]" not in gate["evidence"],
      f"B11 不许把负控合并成一个大数（5/10 条），实际 {gate['evidence'][:280]}")

# ---------------- B12 某判据名下 0 条负控 ⇒ NO_NEGCTL_ITEM ----------------
NEG_ZERO = '''    for c in CIDS:
        n = 1 if c == 5 else 0
        print(json.dumps({"criterion": "STEP0-%d" % c,
                          "negctl": [{"id": "NEG-%d-%d" % (c, i), "ok": True} for i in range(n)]}))'''
p, j = run_json(keep(make_dir(negbody=NEG_ZERO, negrc=1, multi=True)))
gate = rows_of(j)[7]
check(gate["verdict"] == "FAIL" and "NO_NEGCTL_ITEM" in gate["evidence"],
      f"B12 ⑥ 名下 0 条负控 ⇒ ⑦ FAIL(NO_NEGCTL_ITEM)，实际 {gate['verdict']}: {gate['evidence'][:200]}")
check("6（NO_NEGCTL_ITEM）" in gate["evidence"] and "6=NO_NEGCTL_ITEM[0条]" in gate["evidence"],
      f"B12 必须点名是哪一条（6）没有反例（0 条），实际 {gate['evidence'][:240]}")

# ---------------- B13 负控条目缺 id/name ⇒ NEGCTL_ITEM_SCHEMA ----------------
NEG_NOSCHEMA = '''    for c in CIDS:
        print(json.dumps({"criterion": "STEP0-%d" % c, "negctl": [{"ok": True}]}))'''
p, j = run_json(keep(make_dir(negbody=NEG_NOSCHEMA, negrc=0)))
gate = rows_of(j)[7]
check(gate["verdict"] == "FAIL" and "NEGCTL_ITEM_SCHEMA" in gate["evidence"],
      f"B13 负控条目缺 id/name ⇒ FAIL(NEGCTL_ITEM_SCHEMA)，实际 {gate['verdict']}: {gate['evidence'][:200]}")

# ---------------- B14 致命腿不会被"有 checks"洗白 ----------------
CHECKED_FATAL = ('[{"criterion": "STEP0-%d" % c, "verdict": "PASS", '
                 '"checks": [{"id": "C%d-%d" % (c, i), "ok": True} for i in range(4)], '
                 '"n_checks": 4, "negctl": [{"id": "N-%d" % c, "ok": True}], '
                 '"summary": {"n": 4}, '
                 '"evidence": {"c_e2e": {"rc": 27, "code": "E_ACTION_UNDECLARED"}}} '
                 'for c in CIDS]')
p, j = run_json(keep(make_dir(payload_by_file={0: CHECKED_FATAL}, multi=False)))
rows = rows_of(j)
check(rows[1]["verdict"] == "FAIL" and "FATAL_LEG_FAILED" in codes_of(rows[1]),
      f"B14 checks 全绿 + 顶层 PASS 也不能洗白 e2e rc=27，实际 {rows[1]['verdict']} {rows[1]['codes']}")

# ---------------- B15 summary.n 是「检查项/席位探针条数」，绝不与 negctl（空列表）比 ----------------
# ① 的真实形状（2026-12-01 实测）：criteria-01 的 JSON **没有 checks 列表**，
# 只有 triplets（3 条）+ summary.n=3；而它同时打出 negctl: []（① 的负控走 --negctl 另一次运行）。
# 旧实现把 summary.n(3) 拿去跟 negctl 条数(0) 比 ⇒ ① 被误判 SELFCOUNT_MISMATCH 假红。
# 锁这条：triplets 3 条 == summary.n 3 ⇒ PASS；negctl 是不是空与 summary.n 无关。
TRIPLETS_01 = ('[{"criterion": "STEP0-1", "verdict": "PASS", '
               '"triplets": [{"id": "seat-%d" % i, "ok": True} for i in range(3)], '
               '"summary": {"n": 3}, "negctl": []}]')
p, j = run_json(keep(make_dir(payload_by_file={0: TRIPLETS_01})))
rows = rows_of(j)
check(rows[1]["verdict"] == "PASS" and "SELFCOUNT_MISMATCH" not in codes_of(rows[1]),
      f"B15 ① 只有 triplets+summary.n=3 且 negctl=[] ⇒ 必须 PASS（不许拿 summary.n 比 negctl），"
      f"实际 {rows[1]['verdict']} {rows[1]['codes']}: {rows[1]['why'][:180]}")
check("自报与实列不符" not in rows[1]["why"],
      f"B15 triplets 3 条 == summary.n 3 ⇒ 不得报「自报与实列不符」，实际 {rows[1]['why'][:220]}")
check(p.returncode == 0,
      f"B15 ① 不被误红 ⇒ 整体 rc=0，实际 rc={p.returncode} {j['summary']}")

for d in dirs:
    shutil.rmtree(d, ignore_errors=True)

print(f"{'FAIL' if fails else 'PASS'}  step0-acceptance-7 自证："
      f"A1 缺失SKIP/rc2  A2 全红rc1  A3 全绿rc0  A4 缺negctl点名  A5 负控绿FAIL  "
      f"A5b 未报红陷阱  A6 崩溃FAIL  A6b 只rc不算过  A6c rc兜底  A7 json单行+why  "
      f"A8 only筛选  A9 只读  A10 多判据分派  |  "
      f"B1 假工具必红  B2 rc/PASS绿洗  B2b 聚合绿洗  B3 e2e装绿  B4 incidents  "
      f"B4b 负控closed不误红  B5 自报与实列不符  B6 自报一致不误红  B7 id+ok  "
      f"B8 列了红还报绿  B9 无verdict  B10 超时FAIL  B11 负控分判据计数  "
      f"B12 零负控  B13 负控缺字段  B14 checks洗不白致命腿  B15 summary.n不与negctl比")
if fails:
    print(f"\n共 {len(fails)} 条断言失败：")
for f in fails:
    print("  -", f)
sys.exit(1 if fails else 0)
