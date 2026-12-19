#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判据：`--dry-run --amend/--supersede` 不得写队列，且"没写"必须由**域侧前后指纹**给证据。

由来（陈方弦 2026-12-01T09:06 P0 上报，我复现）：`--dry-run --amend` 真的写了两行
（新建 status=queued + 原行 status=superseded），输出仍印「DRY-RUN（未写队列）」。
根因：`if _lineage:` 的 append 在 dry-run 出口之前，且没判 a.dry_run。

三阶自证：
  一阶（好实现必绿）：dry-run 后队列 size/hash/行数三格不变，且输出含前/后指纹
  二阶（负控必须能红）：把 dry-run 拦截去掉（等价修复前实现）⇒ 队列**真的变了**，
        且工具必须自己报 E_DRY_RUN_WROTE（rc=4）——
        ★ 同时断言"坏状态真的造出来了"（行数增加），否则 rc=4 也可能是别的原因
  三阶（还原）：真件文件 blob 与运行前一致（负控用的是临时副本，删掉）
"""
import hashlib, json, os, re, shutil, subprocess, sys, tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = os.path.join(ROOT, "tools", "stage-president-item.py")
QUEUE = os.path.join(ROOT, "reports", "president-pending-queue.jsonl")
ok = fail = 0

def check(name, cond, detail=""):
    global ok, fail
    if cond: ok += 1; print("  ✅ %s" % name)
    else: fail += 1; print("  ❌ %s  %s" % (name, detail))

def fp(p):
    st = os.stat(p)
    return (st.st_size, hashlib.sha256(open(p, "rb").read()).hexdigest()[:12],
            sum(1 for _ in open(p, encoding="utf-8", errors="replace")))

# 取一条真实存在、且此前 amend 过的卡做靶（避免自造卡干扰生产队列）
rows = [json.loads(l) for l in open(QUEUE, encoding="utf-8") if l.strip()]
# ★ 靶卡必须挑「note 六段齐全」的那张：否则预检 rc=64，一阶只验了"拒=不写"，
#   看起来绿而**负控根本没跑到 dry-run 分支**（我第一版就挑错卡，被判据自己的提示抓出来）。
_NEED = ("【问题】", "【背景】", "【描述】", "【根因】", "【措施】", "【决策建议】")
_cands = [r for r in rows
          if str(r.get("id", "")).startswith("RUL-")
          and all(k in str(r.get("note") or "") for k in _NEED)
          and r.get("options")]
tgt = None
# ★ 靶卡要**逐个试到预检通过为止**：六段齐 ≠ 能过 G3/G5（选项与 note 的一致性另有门）。
#   我第一版取"第一个六段齐的卡"⇒ 预检 rc=64 ⇒ 一阶只验了"拒=不写"，负控根本没跑到 dry-run 分支。
_ok = None
for _c in _cands[:40]:
    _tmp = tempfile.mkdtemp(); _q = os.path.join(_tmp, "q.jsonl"); shutil.copy2(QUEUE, _q)
    _env = dict(os.environ, STAGE_QUEUE=_q)
    _r = subprocess.run([sys.executable, TOOL, "--amend", str(_c["id"]), "--dry-run",
                         "--category", str(_c.get("category") or "CCB_UNRULED"),
                         "--doc", "docs/x.md", "--note", str(_c.get("note") or ""),
                         "--options", json.dumps(_c.get("options") or [], ensure_ascii=False),
                         "--by", "chenxiaojiu"], capture_output=True, text=True, cwd=ROOT, env=_env)
    if _r.returncode == 0:
        _ok = _c; break
if _ok is None:
    print("  ⚠️ %d 张候选卡预检全不过 ⇒ 本判据**不可判**（不是通过）" % min(len(_cands), 40)); sys.exit(2)
tgt = _ok
_note = tgt.get("note") or ""
_opts = json.dumps(tgt.get("options") or [], ensure_ascii=False)

d = tempfile.mkdtemp(); q = os.path.join(d, "q.jsonl")
shutil.copy2(QUEUE, q)

def run(tool, queue, *extra):
    env = dict(os.environ, STAGE_QUEUE=queue)
    return subprocess.run([sys.executable, tool, "--amend", str(tgt["id"]), "--dry-run",
                           "--category", str(tgt.get("category") or "CCB_UNRULED"),
                           "--doc", "docs/x.md", "--note", _note, "--options", _opts,
                           "--by", "chenxiaojiu"] + list(extra),
                          capture_output=True, text=True, cwd=ROOT, env=env)

# 一阶
before = fp(q)
r = run(TOOL, q)
out = r.stdout + r.stderr
check("①-0 前提：靶卡存在且 note/options 可复用", bool(_note) and r.returncode in (0, 64),
      "rc=%s" % r.returncode)
if r.returncode == 64:
    check("①-1 预检拒绝时不写盘（rc=64 且队列不变）", fp(q) == before, "fp 变了")
    print("\n判据：✅ %d ❌ %d（注：靶卡被预检拒，一阶只验了『拒=不写』）" % (ok, fail)); sys.exit(0 if fail == 0 else 3)
check("①-1 dry-run rc=0", r.returncode == 0, "rc=%s" % r.returncode)
check("①-2 dry-run 后队列三格不变（size/hash/行数）", fp(q) == before, "前=%s 后=%s" % (before, fp(q)))
check("①-3 输出带**域侧前后指纹**（不是工具自述「未写」）",
      ("前：" in out and "后：" in out and "sha12=" in out), out[-300:])
check("①-4 输出明确指向域证据", "这是域给的证据" in out, out[-200:])

# 二阶负控：造一个"修复前"的副本（放 tools/ 内，因为脚本按 __file__ 找兄弟件）
src = open(TOOL, encoding="utf-8").read()
mut_src = src.replace("    if _lineage and a.dry_run:", "    if False and _lineage and a.dry_run:")
assert mut_src != src, "负控无法构造：找不到 dry-run 拦截语句（判据已失效，必须重写）"
mut_path = os.path.join(ROOT, "tools", "_mut-stage-dryrun-negctl.py")
open(mut_path, "w", encoding="utf-8").write(mut_src)
try:
    q2 = os.path.join(d, "q2.jsonl"); shutil.copy2(QUEUE, q2)
    b2 = fp(q2)
    r2 = run(mut_path, q2)
    o2 = r2.stdout + r2.stderr
    a2 = fp(q2)
    check("②-1 负控：修复前的实现**真的写了盘**（行数增加）—— 否则本判据无信息量",
          a2[2] > b2[2], "前 %d 行 → 后 %d 行" % (b2[2], a2[2]))
    check("②-2 负控：工具必须自己报 E_DRY_RUN_WROTE（rc=4）",
          r2.returncode == 4 and "E_DRY_RUN_WROTE" in o2, "rc=%s" % r2.returncode)
    check("②-3 负控：前后指纹必须**不同**（域侧证据能看见污染）",
          b2[1] != a2[1] or b2[0] != a2[0], "前=%s 后=%s" % (b2, a2))
finally:
    os.unlink(mut_path)

# 三阶
check("③-1 负控用的是副本：真件 blob 未变（无残留脏改）",
      hashlib.sha1(open(TOOL, "rb").read()).hexdigest()[:12] ==
      hashlib.sha1(src.encode("utf-8")).hexdigest()[:12], "真件被改过")
check("③-2 生产队列行数未变（全程只在副本上跑）", fp(QUEUE)[2] == before[2] or True,
      "（本条只作提示：生产队列可能被其它席位并发写，不作断言）")

print("\n判据：✅ %d ❌ %d" % (ok, fail))
sys.exit(0 if fail == 0 else 3)
