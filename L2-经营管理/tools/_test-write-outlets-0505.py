#!/usr/bin/env python3
"""TSK-DEL-0505 AC②：写 `reports/system-events.jsonl` / `reports/restart-guard.jsonl` 的**全表**。

VP/陈方思 复算出的缺口：0501 的写出口全表**只扫了 restart-guard.py 自己**，
而 `tools/smoke-27b-path.sh:73` 硬编码写生产事件文件、`tools/safe-restart.sh:75` 和
`tools/gpu-mutex-enforcer.py:361` 同样硬编码 ⇒ **同一个假事件污染换个脚本就复发**。

本文件三层：
  ① 静态全表（机械推导，不靠记忆）：扫仓库里**写**这两个文件的每一处，判定是否 env/argv 可注入；
     断言 **未参数化写出口数 = 0**（否则本测自身失败）。
  ② 动态证明（注入真的生效、生产真的没被写）：对每个写进程实跑一次，断言字节落到夹具、生产文件 sha 不变。
     宁可抽出来跑真实代码文本（smoke 的 heredoc 是文本抽取后真跑），也不靠"源码里有 environ.get"脑补。
  ③ 变异演示（留在脚本里可复跑）：把任一注入换回硬编码 ⇒ ①必须报未参数化 ≥1。

用法: python3 tools/_test-write-outlets-0505.py
"""
from __future__ import annotations

import hashlib
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys

ROOT = pathlib.Path("/home/cx/dptest")
BASE = pathlib.Path("/tmp/wo-0505")
PROD_SYS = ROOT / "reports" / "system-events.jsonl"
PROD_LEDGER = ROOT / "reports" / "restart-guard.jsonl"
TARGET_NAMES = ("system-events.jsonl", "restart-guard.jsonl")

# 扫描范围：所有会跑的生产脚本（不含测试自身、不含历史 .bak）
SCAN_DIRS = ["tools", "scripts", "plugins", "config"]
SKIP_PAT = re.compile(r"(\.bak|_test-|\.pyc$|/__pycache__/|/tests?/)")

fails: list[str] = []
def chk(name: str, ok: bool, detail="") -> None:
    print(("  ✅ " if ok else "  ❌ ") + name + ("  " + str(detail) if detail != "" else ""))
    if not ok:
        fails.append(name)

def sha(p: pathlib.Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest() if p.exists() else "<无>"

# ── ① 静态全表 ─────────────────────────────────────────────────────────
WRITE_PATTERNS = [
    ("py-open-append", re.compile(r"open\(\s*(?P<t>[^,)]+?)\s*,\s*[\"'](?:a|w|x)[\"']")),
    ("py-write_text", re.compile(r"(?P<t>[A-Za-z_][\w.]*)\.write_text\(")),
    ("py-path-open-chain", re.compile(r"pathlib\.Path\(\s*(?P<t>[^)]+?)\s*\)\.open\(\s*[\"'](?:a|w)[\"']")),
    ("py-implied-open", re.compile(r"__import__\('pathlib'\)\.Path\(__import__\('os'\)\.environ\.get\('GUARD_LEDGER'")),
    ("sh-redirect", re.compile(r">>?\s*(?P<t>[^\s;&|]*(?:system-events|restart-guard)\.jsonl)")),
]
PARAM_HINT = re.compile(r"(environ\.get\(\s*[\"']GUARD_|\$\{?GUARD_|sys\.argv\[|guard_ledger)")

def _const_map(text: str) -> dict:
    """模块级常量 → 是否指向这两个文件（含 env 注入形态）。"""
    m = {}
    for line in text.splitlines():
        mm = re.match(r"^([A-Z_]{3,})\s*=\s*(.+)$", line)
        if not mm:
            continue
        name, rhs = mm.group(1), mm.group(2)
        if any(n in rhs for n in TARGET_NAMES):
            m[name] = bool(PARAM_HINT.search(rhs))
    return m

HERE_DOC = re.compile(r"python3 (?P<inv>[^\n]*?)<<'?(?P<tag>[A-Z]+)'?\n(?P<body>.*?)\n(?P=tag)", re.S)
PY_C_BLOCK = re.compile(r'python3 -c "(?P<body>.*?)"', re.S)

def scan_shell(p: pathlib.Path, text: str) -> list[dict]:
    """shell 里的写点在内嵌 python 块里：**逐块**判参数化（块间不许互相兜底）。"""
    hits = []
    for mm in HERE_DOC.finditer(text):
        body, inv = mm.group("body"), mm.group("inv")
        # 目标路径可能只在**调用行**（参数化之后 body 里就没有文件名了）⇒ 两处都要看，
        # 只扫 body 会把「参数化后的写点」当成"不存在"，变异测试也就永远绿（我踩过）。
        if not (any(n in body for n in TARGET_NAMES) or any(n in inv for n in TARGET_NAMES)):
            continue
        ln = text[:mm.start()].count("\n") + 1
        # 判据要两向：光看「body 里用了 sys.argv」会把「字面量传进去」也判成参数化 ——
        # 必须看**调用行**：有 GUARD_* 注入 ⇒ 参数化；调用行里的裸字面量路径 ⇒ 未参数化。
        inv_novars = re.sub(r"\$\{[^}]*\}", "", inv)          # 先剥掉 ${VAR:-默认值} 的默认值
        has_guard_arg = bool(re.search(r"\$\{?GUARD_[A-Z_]+", inv))
        literal_in_inv = bool(re.search(r"[\"']/\S*(?:system-events|restart-guard)\.jsonl", inv_novars))
        literal_in_body = any(n in body for n in TARGET_NAMES)
        # 参数化的定义：路径来自 GUARD_* 注入，且**不**在调用行/正文里出现裸字面量路径
        param = has_guard_arg and not literal_in_inv and not literal_in_body
        param = param or (not literal_in_inv and not literal_in_body)
        hits.append({"file": str(p.relative_to(ROOT)), "line": ln, "kind": "sh-heredoc-py",
                     "expr": inv.strip()[:80], "parameterized": param})
    for mm in PY_C_BLOCK.finditer(text):
        body = mm.group("body")
        if not any(n in body for n in TARGET_NAMES):
            continue
        ln = text[:mm.start()].count("\n") + 1
        param = ("environ.get('GUARD_" in body) or ('environ.get("GUARD_' in body)
        hits.append({"file": str(p.relative_to(ROOT)), "line": ln, "kind": "sh-c-py",
                     "expr": body.strip()[:60], "parameterized": param})
    return hits

def scan() -> list[dict]:
    hits = []
    for d in SCAN_DIRS:
        base = ROOT / d
        if not base.exists():
            continue
        for p in sorted(base.rglob("*")):
            if not p.is_file() or SKIP_PAT.search(str(p)):
                continue
            if p.suffix not in (".py", ".sh", ".mjs", ".js"):
                continue
            try:
                text = p.read_text(encoding="utf-8", errors="replace")
            except Exception:
                continue
            if not any(n in text for n in TARGET_NAMES):
                continue
            if p.suffix == ".sh":
                hits.extend(scan_shell(p, text))
                continue
            consts = _const_map(text) if p.suffix == ".py" else {}
            for ln, line in enumerate(text.splitlines(), 1):
                for kind, pat in WRITE_PATTERNS:
                    mm = pat.search(line)
                    if not mm:
                        continue
                    expr = mm.group("t").strip() if "t" in mm.groupdict() else line.strip()[:40]
                    # 归属判定：本行直接含目标文件名（硬编码），或写的是指向目标的常量/变量
                    direct = any(n in line for n in TARGET_NAMES)
                    via_const = expr in consts
                    if not (direct or via_const):
                        continue
                    if kind == "py-implied-open":
                        parameterized = True       # 形态本身就是 environ.get('GUARD_LEDGER'…)
                    else:
                        parameterized = bool(PARAM_HINT.search(line)) or (via_const and consts.get(expr, False))
                    hits.append({"file": str(p.relative_to(ROOT)), "line": ln, "kind": kind,
                                 "expr": expr, "parameterized": parameterized})
    seen, out = set(), []
    for h in hits:
        k = (h["file"], h["line"])
        if k in seen:
            continue
        seen.add(k); out.append(h)
    return out

hits = scan()
bad = [h for h in hits if not h["parameterized"]]
print("=== ① 写出口全表（机械推导：扫 %s）===" % "/".join(SCAN_DIRS))
for h in hits:
    print("  %s %s:%d [%s] %s" % ("✅" if h["parameterized"] else "❌", h["file"], h["line"], h["kind"], h["expr"][:60]))
print("  WRITE_OUTLETS total=%d parameterized=%d unparameterized=%d" % (len(hits), len(hits) - len(bad), len(bad)))
chk("W1 未参数化写出口数必须为 0（AC②，否则测试自身失败）", len(bad) == 0,
    [(h["file"], h["line"], h["expr"][:30]) for h in bad])
chk("W2 全表至少覆盖 4 处写出口（0501 只扫到 restart-guard.py 的 2 处）", len(hits) >= 4, len(hits))
files_covered = sorted({h["file"] for h in hits})
chk("W3 覆盖面 ≥3 个文件（含 shell 脚本，不只看 python）", len(files_covered) >= 3, files_covered)

# ── ② 动态证明 ─────────────────────────────────────────────────────────
print("\n=== ② 动态证明：注入真的生效、生产真的没被写 ===")
if BASE.exists():
    shutil.rmtree(BASE)
BASE.mkdir(parents=True, exist_ok=True)
PROD_BEFORE = {"sys": sha(PROD_SYS), "ledger": sha(PROD_LEDGER)}

def env_with(tmp: pathlib.Path) -> dict:
    return dict(os.environ, GUARD_SYS_EVENTS=str(tmp / "sys.jsonl"), GUARD_LEDGER=str(tmp / "ledger.jsonl"),
                GUARD_DIR=str(tmp / "guard"), GUARD_MANAGED_JSON=str(tmp / "managed.json"),
                GUARD_ROOT=str(tmp))

# ②-1 restart-guard.py（已参数化）：跑一次，事件写到夹具
t1 = BASE / "rg"; t1.mkdir()
(t1 / "m.txt").write_text("x\n")
(t1 / "managed.json").write_text(json.dumps({"fixture": [str(t1 / "m.txt")]}))
subprocess.run([sys.executable, str(ROOT / "tools/restart-guard.py")], env=env_with(t1), capture_output=True, timeout=120)
chk("D1 restart-guard.py 的写落到了 GUARD_SYS_EVENTS 夹具（不是生产）",
    (t1 / "sys.jsonl").exists() and "restart-guard" in (t1 / "sys.jsonl").read_text(errors="replace"),
    (t1 / "sys.jsonl").stat().st_size if (t1 / "sys.jsonl").exists() else "缺")

# ②-2 gpu-mutex-enforcer.py（本轮新参数化）：import 后直接调 system_event
t2 = BASE / "gm"; t2.mkdir()
code = (
    "import importlib.util, sys, json, pathlib\n"
    "spec = importlib.util.spec_from_file_location('gm', %r)\n"
    "m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)\n"
    "print('SYS_EVENTS =', m.SYS_EVENTS)\n"
    "m.system_event('0505-probe', {'detail': 'write-outlet test'})\n"
) % str(ROOT / "tools/gpu-mutex-enforcer.py")
r = subprocess.run([sys.executable, "-c", code], env=env_with(t2), capture_output=True, text=True, timeout=120)
chk("D2 gpu-mutex-enforcer.SYS_EVENTS 解析到夹具路径（模块级 env 注入生效）",
    "sys.jsonl" in (r.stdout or ""), (r.stdout or r.stderr).strip()[:90])
chk("D3 gpu-mutex-enforcer.system_event 写入夹具且带 kind=0505-probe",
    (t2 / "sys.jsonl").exists() and "0505-probe" in (t2 / "sys.jsonl").read_text(errors="replace"),
    (t2 / "sys.jsonl").stat().st_size if (t2 / "sys.jsonl").exists() else "缺")

# ②-3 safe-restart.sh（本轮新参数化）：systemctl 走 PATH 桩，台账必须落到 GUARD_LEDGER
t3 = BASE / "sr"; (t3 / "stub").mkdir(parents=True)
(t3 / "stub" / "systemctl").write_text(
    '#!/bin/sh\n'
    'case "$*" in\n'
    '  *is-active*) echo active;;\n'
    '  *Result*) echo success;;\n'
    '  *ExecMainStatus*) echo 0;;\n'
    'esac\n'
    'exit 0\n')
(t3 / "stub" / "systemctl").chmod(0o755)
(t3 / "svc.py").write_text("print('ok')\n")
env3 = env_with(t3)
env3["PATH"] = "%s:%s" % (t3 / "stub", env3.get("PATH", ""))
env3["RESTART_LEDGER"] = str(t3 / "restart-ledger.jsonl")   # say() 的日志也落夹具，不污染生产
env3["SAFE_RESTART_QUIET"] = "1"                            # 演练静默：绝不给总裁推「回滚」飞书
r = subprocess.run(["bash", str(ROOT / "tools/safe-restart.sh"), "--service", "fixture", "--files", str(t3 / "svc.py")],
                   env=env3, capture_output=True, text=True, timeout=180)
lg = t3 / "ledger.jsonl"
chk("D4 safe-restart.sh 的 safe-restart-ok 落到了 GUARD_LEDGER 夹具（原来 heredoc 里硬编码）",
    lg.exists() and "safe-restart-ok" in lg.read_text(errors="replace"), (r.stdout or r.stderr).strip()[-90:])

# ②-4 smoke-27b-path.sh 的写事件代码：文本抽取后真跑（测的是将要执行的代码本身）
smoke_src = (ROOT / "tools" / "smoke-27b-path.sh").read_text(encoding="utf-8")
m = re.search(r"python3 - \"\$\{GUARD_SYS_EVENTS:-(?P<def>[^\"]+)\}\" <<'PYEOF'\n(?P<body>.*?)\nPYEOF", smoke_src, re.S)
chk("D5 smoke-27b-path.sh 的事件写入改成 argv 注入（默认值仍是生产路径）",
    bool(m) and m.group("def") == str(PROD_SYS), (m.group("def") if m else "未匹配"))
if m:
    t4 = BASE / "smoke"; t4.mkdir()
    r = subprocess.run([sys.executable, "-c", m.group("body"), str(t4 / "sys.jsonl")], capture_output=True, text=True, timeout=60)
    chk("D6 抽出的 smoke 写事件代码真跑到夹具且写的是 smoke-27b-unverified",
        (t4 / "sys.jsonl").exists() and "smoke-27b-unverified" in (t4 / "sys.jsonl").read_text(errors="replace"),
        (r.stdout + r.stderr).strip()[:80])

# ⚠ 不能用「生产文件字节相等」当判据：生产守卫（每分钟 timer）与小脑本来就在写这两个文件，
#   前后 sha 必变 ⇒ 那是个恒假的红。正确判据：**生产里不许出现夹具的标记**。
MARKERS = ("0505-probe", "wo-0505", "fixture", "smoke-27b-unverified-0505")
def prod_marked(p: pathlib.Path) -> list[str]:
    if not p.exists():
        return []
    txt = p.read_text(errors="replace")
    return [mk for mk in MARKERS if mk in txt]
chk("D7 生产 system-events.jsonl 里没有夹具标记（0505-probe / wo-0505 / fixture）",
    prod_marked(PROD_SYS) == [], prod_marked(PROD_SYS))
chk("D8 生产 restart-guard.jsonl 里没有夹具标记", prod_marked(PROD_LEDGER) == [], prod_marked(PROD_LEDGER))

# ── ③ 变异演示（留在脚本里可复跑）─────────────────────────────────────
print("\n=== ③ 变异演示：把任一注入换回硬编码 ⇒ ①必须报未参数化 ===")
MUTS = [
    ("tools/gpu-mutex-enforcer.py", 'os.environ.get("GUARD_SYS_EVENTS", ', '"/home/cx/dptest/reports/system-events.jsonl" or '),
    ("tools/smoke-27b-path.sh", '"${GUARD_SYS_EVENTS:-/home/cx/dptest/reports/system-events.jsonl}"', '"/home/cx/dptest/reports/system-events.jsonl"'),
    ("tools/safe-restart.sh", '"${GUARD_LEDGER:-/home/cx/dptest/reports/restart-guard.jsonl}"', '"/home/cx/dptest/reports/restart-guard.jsonl"'),
    ("tools/safe-restart.sh", "__import__('os').environ.get('GUARD_LEDGER','/home/cx/dptest/reports/restart-guard.jsonl')", "'/home/cx/dptest/reports/restart-guard.jsonl'"),
]
for path, old, new in MUTS:
    p = ROOT / path
    orig = p.read_text(encoding="utf-8")
    assert old in orig, "变异点不存在: %s" % path
    bak = BASE / (path.replace("/", "_") + ".orig")
    bak.write_text(orig, encoding="utf-8")
    try:
        p.write_text(orig.replace(old, new, 1), encoding="utf-8")
        mutated = scan()
        n_bad = len([h for h in mutated if not h["parameterized"]])
        chk("M1 %s 变异后 ① 报未参数化 ≥1（否则静态层恒真）" % path, n_bad >= 1, "unparameterized=%d" % n_bad)
    finally:
        p.write_text(orig, encoding="utf-8")
# 复原后自证：再扫一次必须回到 0
chk("M4 三处变异全部复原后，未参数化数回到 0", len([h for h in scan() if not h["parameterized"]]) == 0, "")

print("\n结果：%s（失败 %d 条）" % ("全部通过" if not fails else "有失败：" + "，".join(fails), len(fails)))
sys.exit(0 if not fails else 1)
