#!/usr/bin/env python3
"""TSK-DEL-0589 判据：`chenxiaojiu` 硬编码兜底不得冒充派单方/负责人/审计者。

卡：TSK-DEL-0589（AC①③ 的判据 + AC⑤-b 语义）
作者：陈正飞（dev）｜2026-11-29
判据不是 grep 壳子：每条都拿「坏 fixture 必红 / 好 fixture 必绿 / 注入后必翻」三阶证明，
静态条（AC①③）另有一条 mutation 证明「这条判据真的会咬」。

★ AC① 的判据在 2026-11-30T03:37:35 被改写：原写法「grep ⇒ 必须 rc=1 且 0 行」已判为**判据错误**
  （它逼人删掉注释里的原文，而注释不是缺陷），现判据是 AST —— 只查活代码里 `x or "chenxiaojiu"`
  这种「Or 表达式里挂常量默认值」的写法，必须输出 `0 []`。本判据随之改口径：
  grep 降级为**粗筛**（S1b），只作证据，不再充当判据本身。

覆盖：
  S1a AC① 判据（AST，卡面原脚本逐字）：6 文件 ⇒ 必须输出 `0 []`
  S1b AC① 粗筛（grep，信息项 + 机械校验）：每条命中行必须落在注释或字符串 token 内，不得有可执行命中
  S2  AC③ 静态：fix-registry-quality.py 里 `chenxiaojiu` 全清 ⇒ rc=1 且 0 行（该条未改 AST，仍是全文 grep）
  S3  mutation 自证（AST 口径）：干净副本 `0 []` → 注入可执行 1 处 ⇒ 恰 1 命中 → 还原 `0 []`
      → 只注入注释 ⇒ 仍 `0 []` → 只注入 docstring ⇒ 仍 `0 []`（后两条正是 AC① 改口径的理由）
  B1 行为 probe-signature-gap：缺 dispatcher_ag 的卡不得被归给 chenxiaojiu（有 dispatcher 则按其实值）
  B2 行为 escalation_gate.create_bug_task：owner_seat 缺失/非法字符集 ⇒ 不猜人、且 deck 仍建单
  B3 行为 run-layer.resolve_seat：非陈小九分身的 clone_of 不得报 chenxiaojiu
  B4 行为 session-index-incremental：CALLER 未注入 ⇒ rc=2 + E_CALLER_UNKNOWN（不得默认 chenxiaojiu）
  B5 行为 fix-registry-quality：corrected_by / owner_seat 不得写人名兜底

退出码：0 全绿 / 3 有红 / 2 环境不可用（判不了，别当成通过）
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = "/home/cx/dptest"
FIVE = [
    "tools/probe-signature-gap.py",
    "tools/escalation_gate.py",
    "tools/run-layer.py",
    "tools/session-index-incremental.py",
    "tools/fix-registry-quality.py",
]
PAT = 'or "chenxiaojiu"'
SIX = FIVE + ["tools/task-sign.py"]
# AC① 判据：卡面原脚本，逐字（files 用本判据的 SIX；卡面就是这 6 个）
AST_SRC = (
    "import ast\n"
    "files=" + repr(SIX) + "\n"
    "bad=[]\n"
    "for p in files:\n"
    "    for n in ast.walk(ast.parse(open(p,encoding='utf-8').read())):\n"
    "        if isinstance(n,ast.BoolOp) and isinstance(n.op,ast.Or):\n"
    "            for v in n.values:\n"
    "                if isinstance(v,ast.Constant) and v.value=='chenxiaojiu': bad.append((p,n.lineno))\n"
    "print(len(bad),bad)\n"
)
RED = []
GREEN = []


def ok(name, cond, detail=""):
    (GREEN if cond else RED).append(name)
    print("%s %s%s" % ("PASS" if cond else "FAIL", name, ("  ← " + detail) if detail and not cond else ""))


def run(argv, env=None, cwd=ROOT):
    e = dict(os.environ)
    e.pop("SESSION_INDEX_CALLER", None)
    if env:
        e.update(env)
    p = subprocess.run(argv, cwd=cwd, capture_output=True, text=True, env=e, timeout=180)
    return p.returncode, (p.stdout or ""), (p.stderr or "")


def lines(out):
    return [l for l in out.splitlines() if l.strip()]


# ---------------------------------------------------------------- S1/S2 静态
def ast_judge(cwd=ROOT):
    """跑 AC① 的 AST 判据（卡面脚本逐字，files 用 SIX）。"""
    return run([sys.executable, "-c", AST_SRC], cwd=cwd)


def nonexec(path):
    """返回 (注释行号集合, 字符串 token 跨行区间)，用来机械证明某行不是活代码。"""
    import io
    import tokenize
    src = open(path, encoding="utf-8").read()
    cs, spans = set(), []
    for tok in tokenize.generate_tokens(io.StringIO(src).readline):
        if tok.type == tokenize.COMMENT:
            cs.add(tok.start[0])
        elif tok.type == tokenize.STRING:
            spans.append((tok.start[0], tok.end[0]))
    return cs, spans


def s1():
    rc, out, err = ast_judge()
    ok("S1a AC① 判据（AST·卡面原脚本·6 文件）⇒ 输出 0 []", rc == 0 and out.strip() == "0 []",
       "rc=%s out=%r %s" % (rc, out.strip()[:300], err.strip()[:200]))

    rc2, out2, err2 = run(["grep", "-n", PAT] + SIX)
    hits, bad = [], []
    for l in lines(out2):
        parts = l.split(":", 2)
        if len(parts) == 3 and parts[1].isdigit():
            hits.append((parts[0], int(parts[1])))
    for rel, ln in hits:
        cs, spans = nonexec(os.path.join(ROOT, rel))
        if ln in cs:
            continue
        if any(a <= ln <= b for a, b in spans):
            continue
        bad.append((rel, ln))
    ok("S1b AC① 粗筛 grep 命中逐行核对：无一条是可执行命中（注释/docstring 不算缺陷）",
       rc2 in (0, 1) and not bad,
       "rc=%s 命中=%d 可执行命中=%r" % (rc2, len(hits), bad))
    print("     └ 粗筛实测：rc=%s，命中 %d 行 —— %s%s"
          % (rc2, len(hits), " ; ".join("%s:%s" % h for h in hits) or "（0 行：修复说明已被删，信息项）",
             "" if hits else "  ← 注意：AC① 明确要求这些说明行不得删"))
    return len(hits)


def s2():
    rc, out, err = run(["grep", "-n", "chenxiaojiu", "tools/fix-registry-quality.py"])
    n = len(lines(out))
    ok("S2 AC③ grep chenxiaojiu tools/fix-registry-quality.py ⇒ rc=1 且 0 行", rc == 1 and n == 0,
       "rc=%s 行数=%s | %s" % (rc, n, out.strip().replace("\n", " ; ")))


# ---------------------------------------------------------------- S3 mutation
def s3():
    """AST 口径的三阶自证：判据会不会咬 + 注释/docstring 是否真的被豁免。

    起点是 /tmp 干净副本（每个文件一行不含默认值的活代码），不是仓库实件 ——
    拿实件当起点的话，红的是「仓库现状」而不是「判据本身」，三阶证明就断了。

    S3d / S3e 是本判据与旧 grep 判据的分界：同一条历史字面量，写进注释/docstring 时
    AST 必须仍然 `0 []`。旧 grep 判据在这两步会误红，这正是 AC① 把它判为判据错误的原因。
    """
    d = tempfile.mkdtemp(prefix="mut0589-")
    try:
        os.makedirs(os.path.join(d, "tools"))
        for rel in SIX:
            with open(os.path.join(d, rel), "w", encoding="utf-8") as f:
                f.write("OWNER_FALLBACK = None  # 干净起点\n")
        rc1, o1, _ = ast_judge(cwd=d)
        ok("S3a mutation·干净副本 ⇒ 0 []（绿：无活代码默认值时不误报）", rc1 == 0 and o1.strip() == "0 []",
           "rc=%s out=%r" % (rc1, o1.strip()[:200]))

        probe_rel = "tools/run-layer.py"
        probe = os.path.join(d, probe_rel)
        with open(probe, "a", encoding="utf-8") as f:
            f.write('\n_INJECT_0589 = None or "chenxiaojiu"\n')
        rc2, o2, _ = ast_judge(cwd=d)
        ok("S3b mutation·注入 1 处可执行默认值 ⇒ 恰 1 命中且点出 run-layer.py（翻红）",
           rc2 == 0 and o2.strip().startswith("1 [") and probe_rel in o2,
           "rc=%s out=%r" % (rc2, o2.strip()[:300]))

        with open(probe, "w", encoding="utf-8") as f:
            f.write("OWNER_FALLBACK = None  # 干净起点\n")
        rc3, o3, _ = ast_judge(cwd=d)
        ok("S3c mutation·还原 ⇒ 0 []（翻绿）", rc3 == 0 and o3.strip() == "0 []",
           "rc=%s out=%r" % (rc3, o3.strip()[:200]))

        with open(probe, "w", encoding="utf-8") as f:
            f.write('OWNER_FALLBACK = None  # 原写 owner = cl.get("parent_ag") or "chenxiaojiu"\n')
        rc4, o4, _ = ast_judge(cwd=d)
        ok("S3d mutation·只注入注释 ⇒ 仍 0 []（注释不是缺陷；旧 grep 判据在此必误红）",
           rc4 == 0 and o4.strip() == "0 []", "rc=%s out=%r" % (rc4, o4.strip()[:200]))

        with open(probe, "w", encoding="utf-8") as f:
            f.write('def _doc():\n    """原写法 cl.get("parent_ag") or "chenxiaojiu" 已改。"""\n    return None\n')
        rc5, o5, _ = ast_judge(cwd=d)
        ok("S3e mutation·只注入 docstring ⇒ 仍 0 []（docstring 不算缺陷，判据不看字符串字面量）",
           rc5 == 0 and o5.strip() == "0 []", "rc=%s out=%r" % (rc5, o5.strip()[:200]))
    finally:
        shutil.rmtree(d, ignore_errors=True)


# ---------------------------------------------------------------- B1 probe
def b1():
    fix = os.path.join(tempfile.mkdtemp(prefix="probe0589-"), "reg.jsonl")
    rows = [
        {"id": "TSK-DEL-T901", "status": "proposed", "created_ts": "2026-11-29T23:00:00+08:00",
         "owner_seat": "chenzhengfei", "dispatcher": "chenzhengfei", "acceptance_criteria": "x"},
        {"id": "TSK-DEL-T902", "status": "proposed", "created_ts": "2026-11-29T23:00:00+08:00",
         "owner_seat": "chenzhengfei", "acceptance_criteria": "x"},
    ]
    with open(fix, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")

    def probe(tid):
        rc, out, err = run([sys.executable, "tools/probe-signature-gap.py", "--task", tid, "--json"],
                           env={"TASK_REGISTRY": fix})
        if rc != 0:
            return rc, None, (err or out).strip()[:300]
        try:
            return rc, json.loads(out), ""
        except Exception as e:
            return rc, None, "JSON 解析失败: %s" % e

    rc, js, why = probe("TSK-DEL-T902")
    who = (js or {}).get("who") or {}
    ok("B1a 缺 dispatcher_ag 且无 dispatcher ⇒ dispatcher_ag 为空（不归给任何人）",
       rc == 0 and who.get("dispatcher_ag") == "",
       "rc=%s dispatcher_ag=%r %s" % (rc, who.get("dispatcher_ag"), why))
    ok("B1b 同卡 dispatcher_ag_source == 'none'", who.get("dispatcher_ag_source") == "none",
       "source=%r" % (who.get("dispatcher_ag_source"),))
    ok("B1c 同卡不得再带出 4 个陈小九分身会话当派单方",
       not who.get("dispatcher_clone_sessions"),
       "clone_sessions=%r" % (who.get("dispatcher_clone_sessions"),))

    rc, js, why = probe("TSK-DEL-T901")
    who = (js or {}).get("who") or {}
    ok("B1d 有 dispatcher=chenzhengfei（真值）⇒ 按真值取，标源 dispatcher",
       rc == 0 and who.get("dispatcher_ag") == "chenzhengfei" and who.get("dispatcher_ag_source") == "dispatcher",
       "rc=%s dispatcher_ag=%r source=%r %s" % (rc, who.get("dispatcher_ag"), who.get("dispatcher_ag_source"), why))

    fixture_dir = os.path.dirname(fix)
    shutil.rmtree(fixture_dir, ignore_errors=True)


# ---------------------------------------------------------------- B2 escalation_gate
_B2 = r'''
import importlib.util, json, sys, os
spec = importlib.util.spec_from_file_location("eg", os.path.join("/home/cx/dptest", "tools", "escalation_gate.py"))
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)

cap = {}
class R:
    returncode = 0
    stdout = '{"success": true, "id": "TSK-DEL-9999"}\n'
    stderr = ""
def fake_run(cmd, **kw):
    cap["cmd"] = cmd
    return R()
m.subprocess.run = fake_run

def payload(latest, src=None):
    cap.clear()
    res = m.create_bug_task("TSK-DEL-T903", latest, src)
    cmd = cap.get("cmd") or []
    j = json.loads(cmd[3]) if len(cmd) > 3 else {}
    return res, j, cmd

out = {}
res, j, _ = payload({"owner_seat": ""})
out["empty"] = {"ok": res.get("ok"), "owner_seat": j.get("owner_seat"), "state": j.get("owner_seat_state"),
                "is_default": j.get("owner_is_default")}
res, j, _ = payload({"owner_seat": "陈小九（VP，代表派单方）"})
out["free"] = {"ok": res.get("ok"), "owner_seat": j.get("owner_seat"), "state": j.get("owner_seat_state"),
               "raw": j.get("owner_seat_raw")}
res, j, _ = payload({}, {"owner_seat": "chenzhengfei"})
out["src"] = {"ok": res.get("ok"), "owner_seat": j.get("owner_seat"), "state": j.get("owner_seat_state")}
print(json.dumps(out, ensure_ascii=False))
'''


def b2():
    rc, out, err = run([sys.executable, "-c", _B2])
    if rc != 0:
        ok("B2 escalation_gate 可加载并返回 payload", False, "rc=%s %s" % (rc, (err or out).strip()[:300]))
        return
    try:
        d = json.loads(out.strip().splitlines()[-1])
    except Exception as e:
        ok("B2 escalation_gate 输出可解析", False, "%s | %s" % (e, out.strip()[:200]))
        return
    e_ = d["empty"]
    ok("B2a owner_seat 缺失 ⇒ 不写 chenxiaojiu，写保留字 owner_unresolved + 标 unresolved",
       e_.get("owner_seat") == "owner_unresolved" and e_.get("state") == "unresolved"
       and e_.get("is_default") is True,
       "%r" % (e_,))
    ok("B2b 但 deck 仍然建单（不因为归属未知就吞掉 bug）", e_.get("ok") is True, "%r" % (e_,))
    f_ = d["free"]
    ok("B2c owner_seat 是自由文本（中文/括号）⇒ 不清零成 chenxiaojiu，原文留证、标 free_text",
       f_.get("owner_seat") == "owner_unresolved" and f_.get("state") == "free_text"
       and f_.get("raw") == "陈小九（VP，代表派单方）", "%r" % (f_,))
    s_ = d["src"]
    ok("B2d source_row 里有合法 owner_seat ⇒ 照用（不得误清空）",
       s_.get("owner_seat") == "chenzhengfei" and s_.get("state") == "resolved", "%r" % (s_,))


# ---------------------------------------------------------------- B3 run-layer
# 为什么必须造 fixture 树：resolve_seat 有三段解析，前两段（org-query / 编制表）返回的
# dict 里根本没有 clone_of 键；只有第三段（clones.json，条件是 org-query 报「找不到席位」）
# 才会走到 `parent_ag or "chenxiaojiu"`。仓库里真正走第三段的只有 main/QWFN/QWFN2/DP
# 四个陈小九分身，它们的 instance_of 恰好也等于 parent_ag ⇒ 在实仓上永远观察不到差异。
# 所以：造一棵 /tmp 树（run-layer.py 副本 + org-query 桩「找不到席位」+ 空编制表 +
# 写死的 clones.json，其中一个分身的 instance_of 不是 chenxiaojiu），才谈得上三阶证明。
_B3 = r'''
import importlib.util, json, os, shutil, tempfile

d = tempfile.mkdtemp(prefix="mut0589-rl-")
try:
    os.makedirs(os.path.join(d, "tools"))
    os.makedirs(os.path.join(d, "config", "agnet"))
    os.makedirs(os.path.join(d, "reports"))
    shutil.copyfile(os.path.join("/home/cx/dptest", "tools", "run-layer.py"),
                    os.path.join(d, "tools", "run-layer.py"))
    with open(os.path.join(d, "tools", "org-query.py"), "w", encoding="utf-8") as f:
        f.write("import sys\nprint('找不到席位: ' + ' '.join(sys.argv[1:]))\n")
    with open(os.path.join(d, "reports", "smartag-roster.json"), "w", encoding="utf-8") as f:
        f.write('{"agents": []}\n')
    clones = {"parent_ag": "chenxiaojiu", "clones": [
        {"clone_id": "QWFN", "instance_of": "chenzhengfei", "seat": "chenzhengfei",
         "sid_current": "session-11111111-1111-1111-1111-111111111111", "role": "fixture-dev"},
        {"clone_id": "main", "instance_of": "chenxiaojiu", "seat": "chenxiaojiu",
         "sid_current": "session-22222222-2222-2222-2222-222222222222", "role": "fixture-vp"},
    ]}
    with open(os.path.join(d, "config", "agnet", "clones.json"), "w", encoding="utf-8") as f:
        json.dump(clones, f, ensure_ascii=False)

    spec = importlib.util.spec_from_file_location("rl", os.path.join(d, "tools", "run-layer.py"))
    m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
    out = {}
    for key in ("QWFN", "main"):
        try:
            r = m.resolve_seat(key)
        except Exception as e:
            out[key] = {"err": "%s: %s" % (type(e).__name__, e)}
            continue
        out[key] = ({k: r.get(k) for k in ("clone_id", "clone_of", "clone_of_source", "session")}
                    if isinstance(r, dict) else {"raw": str(r)[:120]})
    print(json.dumps(out, ensure_ascii=False))
finally:
    shutil.rmtree(d, ignore_errors=True)
'''


def b3():
    rc, out, err = run([sys.executable, "-c", _B3])
    if rc != 0:
        ok("B3 run-layer 可加载（fixture 树）", False, "rc=%s %s" % (rc, (err or out).strip()[:300]))
        return
    try:
        d = json.loads(out.strip().splitlines()[-1])
    except Exception as e:
        ok("B3 输出可解析", False, "%s | %s" % (e, out.strip()[:200]))
        return
    dev = d.get("QWFN") or {}
    ok("B3a 分身 QWFN（instance_of=chenzhengfei）clone_of == chenzhengfei（不是全局 parent_ag 陈小九）",
       dev.get("clone_of") == "chenzhengfei", "%r" % (dev,))
    ok("B3b clone_of 须标来源 clone_of_source == 'instance_of'（可追溯，不是猜）",
       dev.get("clone_of_source") == "instance_of", "%r" % (dev,))
    vp = d.get("main") or {}
    ok("B3c 分身 main（instance_of=chenxiaojiu）仍为 chenxiaojiu（不得一刀切改成别人）",
       vp.get("clone_of") == "chenxiaojiu", "%r" % (vp,))


# ---------------------------------------------------------------- B4 session-index
def b4():
    rc, out, err = run([sys.executable, "tools/session-index-incremental.py",
                        "--seat", "__nobody__", "--dry-run"])
    blob = (out or "") + (err or "")
    ok("B4 CALLER 未注入 ⇒ rc=2 且 E_CALLER_UNKNOWN（不得默认 chenxiaojiu）",
       rc == 2 and "E_CALLER_UNKNOWN" in blob, "rc=%s | %s" % (rc, blob.strip()[:300]))
    ok("B4b 提示语不得把人名当归宿", "chenxiaojiu" not in blob, blob.strip()[:200])


# ---------------------------------------------------------------- B5 fix-registry-quality
_B5 = r'''
import importlib.util, json, os
spec = importlib.util.spec_from_file_location("frq", os.path.join("/home/cx/dptest", "tools", "fix-registry-quality.py"))
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
out = {}
c = m.make_correction({"id": "TSK-DEL-T904"}, {"severity": "P1"}, "test")
out["corr_by"] = (c.get("correction") or {}).get("corrected_by")
fx, why = m.owner_seat_fix("note 里没有 owner 字段")
out["owner_fix_keys"] = sorted(fx)
out["owner_fix_has_owner_seat"] = "owner_seat" in fx
fx2, _ = m.owner_seat_fix('{"owner": "chenzhengfei"}')
out["owner_fix_ok"] = fx2
print(json.dumps(out, ensure_ascii=False))
'''


def b5():
    rc, out, err = run([sys.executable, "-c", _B5])
    if rc != 0:
        ok("B5 fix-registry-quality 可加载（需暴露 owner_seat_fix）", False,
           "rc=%s %s" % (rc, (err or out).strip()[:300]))
        return
    try:
        d = json.loads(out.strip().splitlines()[-1])
    except Exception as e:
        ok("B5 输出可解析", False, "%s | %s" % (e, out.strip()[:200]))
        return
    by = d.get("corr_by")
    ok("B5a corrected_by 不得落成人名兜底（未注入执行者 ⇒ unknown）",
       by == "unknown", "corrected_by=%r" % (by,))
    ok("B5b note 里没有 owner ⇒ 不写 owner_seat（改标待认领）",
       d.get("owner_fix_has_owner_seat") is False, "keys=%r" % (d.get("owner_fix_keys"),))
    ok("B5c note 里真有 owner ⇒ 照用（不得一律弃置）",
       (d.get("owner_fix_ok") or {}).get("owner_seat") == "chenzhengfei", "%r" % (d.get("owner_fix_ok"),))


def b6():
    """B6 真账本端到端：owner_seat 的两种编码在 task-register 那里是不是真能过。

    为什么必要：B2b 用桩把 create_bug_task 的 subprocess 换掉，只能证明「归属未知时没有
    短路掉建单调用」，证不了「那份 payload 真能被账本收下」。而 0589 的落点就在这里：
    空串会被 task-register §3.6 直接拒单 ⇒ 用 "" 表达「不知道」等于吞掉 bug 单。
    做法：同一个「其它字段齐全」的 payload，只改 owner_seat 一个变量，各跑一次真 CLI。
    """
    tdir = tempfile.mkdtemp(prefix="reg0589-")
    led = os.path.join(tdir, "reg.jsonl")
    open(led, "w").close()

    def reg(owner_field, dedup):
        payload = {
            "category": "DEL", "sub_type": "DEL-FIX", "severity": "P1",
            "title": "0589 判据：owner_seat 编码可否入账（%s）" % dedup,
            "dedup_key": "SELFTEST-0589-%s" % dedup,
            "origin": "cerebellum", "channel": "watchdog",
            "dispatcher": "chenxiaojiu", "process_template": "WO-FIX",
            "stage": "开发", "acceptance_criteria": "owner_seat 三态落盘可判（0589 判据自测行）",
        }
        payload.update(owner_field)
        env = dict(os.environ)
        env["TASK_REGISTRY"] = led
        return run([sys.executable, "tools/task-register.py", "--json",
                    json.dumps(payload, ensure_ascii=False)], env=env)

    try:
        rc1, o1, _ = reg({"owner_seat": "owner_unresolved", "owner_is_default": True,
                          "owner_seat_state": "unresolved"}, "UNRES")
        rows = []
        for ln in open(led, encoding="utf-8"):
            ln = ln.strip()
            if ln:
                rows.append(json.loads(ln))
        got = [r for r in rows if r.get("owner_seat") == "owner_unresolved"]
        ok("B6a 归属未知用保留字 owner_unresolved + owner_is_default ⇒ 真账本收下（rc=0），"
           "落盘 owner_seat 不指向任何人",
           rc1 == 0 and len(got) == 1
           and got[0].get("owner_seat_state") == "unresolved"
           and got[0].get("owner_is_default") is True,
           "rc=%s rows=%r out=%s" % (rc1, [r.get("owner_seat") for r in rows], o1.strip()[:200]))

        rc2, o2, _ = reg({"owner_seat": "", "owner_is_default": True}, "EMPTY")
        ok("B6b 反例：owner_seat 写空串 ⇒ 真账本拒单（rc≠0，报 owner_seat 缺失）"
           "〔所以「不知道」不能写成空串，会把 bug 单吞掉〕",
           rc2 != 0 and "owner_seat" in o2, "rc=%s out=%s" % (rc2, o2.strip()[:300]))
    finally:
        shutil.rmtree(tdir, ignore_errors=True)


def main():
    print("== TSK-DEL-0589 判据 ==")
    if not all(os.path.exists(os.path.join(ROOT, f)) for f in FIVE):
        print("E_ENV: 五个被判文件不全，判不了", file=sys.stderr)
        return 2
    s1()
    s2()
    s3()
    b1()
    b2()
    b3()
    b4()
    b5()
    b6()
    print("\n== 汇总：%d 绿 / %d 红 ==" % (len(GREEN), len(RED)))
    for r in RED:
        print("  RED  " + r)
    return 0 if not RED else 3


if __name__ == "__main__":
    sys.exit(main())
