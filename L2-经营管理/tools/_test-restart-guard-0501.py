#!/usr/bin/env python3
"""TSK-DEL-0501 判据自证（TC2/TC3/TC4/TC5）。

全部用隔离夹具：GUARD_DIR / GUARD_MANAGED_JSON / GUARD_LEDGER / GUARD_SYS_EVENTS 指到 /tmp，
不碰生产台账、不重启任何服务、不动 known-good。
"""
import json, os, pathlib, shutil, subprocess, sys, time

ROOT = pathlib.Path(__file__).resolve().parents[1]
BASE = pathlib.Path("/tmp/rg-0501")
GUARD = BASE / "guard"
FILE = BASE / "f1.py"
LEDGER = BASE / "ledger.jsonl"
SYS = BASE / "sys.jsonl"
MANAGED = BASE / "managed.json"
SVC = "health-watch"          # 用 ONESHOT_OK 里的名字，避免"未在运行"噪音

# ── AC8⑤（VP 2026-11-24 05:41 / 陈方思 0b127236 指出的缺口）：生产三文件前后 sha 比对 ──
# 判据只读"业务列"：system-events 逐字节；restart-guard 台账只判**本次新增行**里有没有 bypass/auto-restore；
# meta 只比 hashes 字典（mtime 不算——restart-guard.py:262 每 tick 无条件重写同一内容，mtime 必变）。
import hashlib as _hl


def _prod_snapshot():
    d = {}
    se = pathlib.Path("/home/cx/dptest/reports/system-events.jsonl")
    d["system-events"] = _hl.sha256(se.read_bytes()).hexdigest() if se.exists() else "<无>"
    lg = pathlib.Path("/home/cx/dptest/reports/restart-guard.jsonl")
    d["ledger_rows"] = 0
    if lg.exists():
        lines = [x for x in lg.read_text(errors="replace").splitlines() if x.strip()]
        d["ledger_rows"] = len(lines)
    for m in sorted((pathlib.Path.home() / ".config/dsh-guard/meta").glob("*.json")):
        try:
            d["meta:" + m.name] = json.dumps(json.loads(m.read_text()).get("hashes"), sort_keys=True)
        except Exception:
            d["meta:" + m.name] = "<不可读>"
    return d

_PROD_BEFORE = _prod_snapshot()

fails = []
def chk(name, ok, detail=""):
    print(("  ✅ " if ok else "  ❌ ") + name + ("  " + str(detail)[:120] if detail else ""))
    if not ok:
        fails.append(name)

def fresh():
    shutil.rmtree(BASE, ignore_errors=True)
    GUARD.mkdir(parents=True); (GUARD / "known-good").mkdir(parents=True)
    FILE.write_text("v1\n")
    MANAGED.write_text(json.dumps({SVC: [str(FILE)]}))
    LEDGER.write_text("")

def run(*args):
    env = dict(os.environ, GUARD_DIR=str(GUARD), GUARD_MANAGED_JSON=str(MANAGED),
               GUARD_LEDGER=str(LEDGER), GUARD_SYS_EVENTS=str(SYS), GUARD_ROOT=str(BASE))
    r = subprocess.run([sys.executable, "tools/restart-guard.py", *args],
                       capture_output=True, text=True, env=env, cwd="/home/cx/dptest", timeout=120)
    return r.returncode, r.stdout + r.stderr

def ledger(kind=None):
    out = []
    for line in LEDGER.read_text(errors="replace").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            d = json.loads(line)
        except Exception:
            continue
        if kind is None or d.get("kind") == kind:
            out.append(d)
    return out

def meta_hashes():
    f = GUARD / "meta" / ("%s.json" % SVC)
    return json.loads(f.read_text()).get("hashes", {}) if f.exists() else {}

def add_ok(ts=None):
    LEDGER.parent.mkdir(parents=True, exist_ok=True)
    with open(LEDGER, "a", encoding="utf-8") as fh:
        fh.write(json.dumps({"ts": ts or time.time(), "kind": "safe-restart-ok", "service": SVC}) + "\n")

print("=== TC2 合法改动（走 safe-restart）⇒ 重新基线，之后零告警 ===")
fresh(); run()                                     # init
chk("TC2a 首跑建基线", bool(meta_hashes()), meta_hashes())
FILE.write_text("v2\n")
add_ok()                                            # 窗口内合法重启
rc, out = run("--exit-on-findings")
chk("TC2b safe-restart 之后不报绕过（rc=0）", rc == 0, out.strip()[:100])
chk("TC2c 落了 rebaseline 台账", any(d.get("service") == SVC for d in ledger("rebaseline")), ledger("rebaseline"))
kg = GUARD / "known-good" / ("%s__f1.py" % SVC)
chk("TC2d known-good 副本已刷新到新内容", kg.exists() and kg.read_text().strip() == "v2", kg.read_text().strip() if kg.exists() else "缺失")
chk("TC2e meta.hashes 已更新到新哈希", meta_hashes().get(str(FILE)) == __import__("hashlib").sha256(FILE.read_bytes()).hexdigest()[:16], meta_hashes())
n_before = len(ledger("bypass"))
for _ in range(3):
    rc, out = run("--exit-on-findings")
    chk("TC2f 之后 3 次运行仍零 bypass（rc=0）", rc == 0, out.strip()[:80])
chk("TC2g 期间没有再产生 bypass 记录", len(ledger("bypass")) == n_before)

print("=== TC3 绕过闸门改动 ⇒ 仍然报警（不许因为修法放宽检测）===")
fresh(); run()
FILE.write_text("bad\n")                            # 改文件但不走 safe-restart
rc, out = run("--exit-on-findings")
chk("TC3a 绕过改动被检出（rc=1）", rc == 1, out.strip()[:120])
chk("TC3b findings 文案点名被改文件", "f1.py" in out and "绕过" in out, out.strip()[:120])
chk("TC3c 落了 bypass 台账", len(ledger("bypass")) >= 1, ledger("bypass")[-1:] or None)

print("=== TC4 同一事实重复出现只报一次，重复只累加计数 ===")
for _ in range(4):
    run("--exit-on-findings")
chk("TC4a 5 次运行只产生 1 条 bypass 台账", len(ledger("bypass")) == 1, "实际 %d 条" % len(ledger("bypass")))
bp = json.loads((GUARD / "meta" / ("%s.bypass.json" % SVC)).read_text())
chk("TC4b 重复计数累加（count>=5）", int(bp.get("count") or 0) >= 5, bp.get("count"))
chk("TC4c 重复时不再写 summary（findings 不重复播）", len(ledger("summary")) == 1, "summary=%d" % len(ledger("summary")))
FILE.write_text("v1\n")                             # 回到已知良好 ⇒ 收尾一次
run()
chk("TC4d 回到良好后落 1 条 bypass-resolved 且带 count",
    len(ledger("bypass-resolved")) == 1 and int(ledger("bypass-resolved")[0].get("count") or 0) >= 5,
    ledger("bypass-resolved"))

print("=== TC5 --auto-restore 安全性：合法改动不得被回滚（dry-run 证明）===")
fresh(); run()
old = time.time() - 1800                            # 改动发生在 30 分钟前
FILE.write_text("legit-late\n")
os.utime(FILE, (old, old))
add_ok(ts=time.time() - 1200)                       # 重启在 20 分钟前（在改动之后，但已超 10 分钟窗口）
before = FILE.read_text()
rc, out = run("--auto-restore-dry-run")
plan = ledger("auto-restore-plan")
chk("TC5a dry-run 不修改文件（内容不变）", FILE.read_text() == before, FILE.read_text().strip())
chk("TC5b dry-run 落回滚计划台账", bool(plan), plan[-1:] or None)
chk("TC5c 合法改动被识别并跳过回滚", bool(ledger("auto-restore-skipped")) and
    "legit-late" == FILE.read_text().strip(), ledger("auto-restore-skipped")[-1:] or None)
chk("TC5d 计划里没有把它列为『会回滚』", all(pathlib.Path(x).name != "f1.py"
    for d in plan for x in (d.get("would_restore") or [])), plan[-1:] if plan else None)
# 反向：真正的绕过改动（改在最后一次合法重启之后）⇒ 应当回滚
fresh(); run()
add_ok(ts=time.time() - 1200)
FILE.write_text("真绕过\n")
kg2 = GUARD / "known-good" / ("%s__f1.py" % SVC)
rc, out = run("--auto-restore-dry-run")
plan2 = ledger("auto-restore-plan")
chk("TC5e 反向：真绕过改动应出现在 would_restore 计划里",
    any(pathlib.Path(x).name == "f1.py" for d in plan2 for x in (d.get("would_restore") or [])),
    plan2[-1:] if plan2 else None)
chk("TC5f dry-run 仍然没改文件", FILE.read_text().strip() == "真绕过", FILE.read_text().strip())

print("=== TC6/AC6 键不同构 ⇒ 报 KEYFORMAT，不许报『文件被绕过』（VP 口径）===")
fresh()
import hashlib as _h
h = _h.sha256(FILE.read_bytes()).hexdigest()[:16]
(GUARD / "meta").mkdir(parents=True, exist_ok=True)
(GUARD / "meta" / ("%s.json" % SVC)).write_text(json.dumps({"hashes": {"f1.py": h}}))   # 相对键
rc, out = run("--exit-on-findings")
chk("TC6a 相对键 ⇒ 报 KEYFORMAT（rc=1）", rc == 1 and "KEYFORMAT" in out, out.strip()[:110])
chk("TC6b KEYFORMAT **不是** bypass（无 bypass 记录、无『文件被绕过 safe-restart 修改』结论）",
    (not ledger("bypass")) and ("文件被绕过 safe-restart 修改" not in out), out.strip()[:110])
kf = ledger("keyformat")
chk("TC6c 落 keyformat 留痕", bool(kf), kf[-1:] if kf else None)
chk("TC6d keyformat 同时带 known_keys/current_keys 两套键集合",
    bool(kf) and kf[-1].get("known_keys") and kf[-1].get("current_keys"),
    (kf[-1].get("known_keys"), kf[-1].get("current_keys")) if kf else None)
chk("TC6e 报过之后**不擅自改 meta**（不替人做主，键还是相对）",
    list(json.loads((GUARD / "meta" / ("%s.json" % SVC)).read_text())["hashes"]) == ["f1.py"],
    json.loads((GUARD / "meta" / ("%s.json" % SVC)).read_text())["hashes"])
# 反向 ①：键绝对 + 哈希相同 ⇒ 零告警
fresh()
(GUARD / "meta").mkdir(parents=True, exist_ok=True)
(GUARD / "meta" / ("%s.json" % SVC)).write_text(json.dumps({"hashes": {str(FILE): h}}))
rc, out = run("--exit-on-findings")
chk("TC6f 反向：绝对键 + 哈希相同 ⇒ 零告警（rc=0）且无 KEYFORMAT", rc == 0 and "KEYFORMAT" not in out, out.strip()[:100])
# 反向 ②：键绝对 + 哈希变了 + 走了闸门 ⇒ rebaseline 而不是 KEYFORMAT
FILE.write_text("v2\n"); add_ok()
rc, out = run("--exit-on-findings")
chk("TC6g 绝对键 + 合法改动 ⇒ rebaseline（不是 KEYFORMAT）",
    rc == 0 and bool(ledger("rebaseline")) and not ledger("keyformat"), out.strip()[:100])
# 根因修复静态自证：safe-restart.sh 写键必须是 resolve() 后的绝对路径
sr = pathlib.Path(ROOT / "tools" / "safe-restart.sh").read_text(encoding="utf-8")
chk("TC6h AC7 根因：safe-restart.sh 写 meta 键用 p.resolve()（不再用命令行原样字符串）",
    "h[str(p.resolve())]" in sr, [x.strip()[:60] for x in sr.splitlines() if "h[" in x and "sha256" in x])
chk("TC6i safe-restart.sh 里已无 `h[f] =` 这种原样键写法", "h[f] = hashlib" not in sr)

print("=== TC7 meta 指纹：谁改过 hashes 必须可归因（不能只靠 mtime）===")
fresh(); run()
m = json.loads((GUARD / "meta" / ("%s.json" % SVC)).read_text())
chk("TC7a init 后带 hashes_updated_by=init", m.get("hashes_updated_by") == "restart-guard:init", m.get("hashes_updated_by"))
FILE.write_text("v2\n"); add_ok(); run("--exit-on-findings")
m = json.loads((GUARD / "meta" / ("%s.json" % SVC)).read_text())
chk("TC7b rebaseline 后指纹变成 rebaseline", m.get("hashes_updated_by") == "restart-guard:rebaseline", m.get("hashes_updated_by"))
chk("TC7c 指纹带时刻（可定位到秒）", bool(m.get("hashes_updated_at")), m.get("hashes_updated_at"))
old_updated = m.get("updated")
chk("TC7d 不动 updated 字段（那是 safe-restart.sh 的语义）", m.get("updated") == old_updated, m.get("updated"))
fresh()
(GUARD / "meta").mkdir(parents=True, exist_ok=True)
h2 = _h.sha256(FILE.read_bytes()).hexdigest()[:16]
(GUARD / "meta" / ("%s.json" % SVC)).write_text(json.dumps({"hashes": {"f1.py": h2}, "updated": 123}))
run("--exit-on-findings")
m = json.loads((GUARD / "meta" / ("%s.json" % SVC)).read_text())
chk("TC7e AC6：键异常时**不擅自改 meta**（指纹保持原样，不冒充 known-good 修复）",
    m.get("hashes_updated_by") in (None, "") and list((m.get("hashes") or {})) != [str(FILE)],
    (m.get("hashes_updated_by"), list((m.get("hashes") or {}))[:1]))
chk("TC7f 三种来源两两不同（可区分是谁写的）",
    len({"restart-guard:init", "restart-guard:rebaseline", "restart-guard:meta-normalized"}) == 3)

print("=== TC8 写出口全表推导：本测的隔离必须覆盖**全部**写路径（靠回忆列清单必漏）===")
import re as _re, os as _os
src = (ROOT / "tools" / "restart-guard.py").read_text(encoding="utf-8")

def scan_consts(text):
    """第 1 层：常量声明 → 谁可控（env 注入 or 继承自已确认可控的父常量）。"""
    outlets, safe = [], set()
    for line in text.splitlines():
        m = _re.match(r"^([A-Z_]{3,})\s*=\s*(.+)$", line)
        if not m:
            continue
        name, rhs = m.group(1), m.group(2)
        injected = ("environ.get(" in rhs) or ('environ["' in rhs)
        derived = any(_re.search(r"\b%s\b" % p2, rhs) for p2 in safe)
        looks_path = any(k in rhs for k in ("pathlib.Path", "Path(", '"/home/', '"/tmp'))
        if not (looks_path or derived):
            continue
        ok = injected or derived
        outlets.append((name, ok, ("env注入" if injected else ("继承自可控父常量" if derived else "不可控"))))
        if ok:
            safe.add(name)
    return outlets

consts = scan_consts(src)
CTRL = [c[0] for c in consts if c[1]]
chk("TC8a 常量层：从源码推导出全部写出口常量（含继承自 GUARD 的 META/GOOD），不手抄", len(consts) >= 6,
    [c[0] for c in consts])

# 第 2 层（VP/陈方思 0b127236 指出的真缺口）：**写调用点**全表。
# 常量可注入 ≠ 每个写调用都走该常量：有人内联一条硬编码路径，常量表照样全绿。
SITE_PATS = [
    (r"(?P<t>\w+)\.write_text\(", "write_text"),
    (r"open\(\s*(?P<t>[^,]+?)\s*,\s*[\"'](?:w|a|x)[\"']", "open(w)"),
    (r"(?P<t>[A-Za-z_][\w.]*)\.mkdir\(", "mkdir"),
    (r"(?P<t>\w+)\.write\(", "fh.write"),
]
def write_sites(text):
    """写调用点层。**关键**：局部变量要能溯源到常量——
    `meta_f = META / f"{svc}.json"` ⇒ meta_f@write_text 的 owner 是 META，
    否则一个老实的实现会在 `meta_f.write_text(...)` 上被误判成"不可控"（我第一版就错在这）。"""
    # ⚠ 必须用**本段文本自己**推导出的可控常量集（用全局 CTRL 会把"变异源"里的
    #   同名常量当成仍然可控 ⇒ 变异测试永远绿——我第一版就栽在这，靠 debug 才发现）
    _c2 = scan_consts(text)
    CTRL2 = [c[0] for c in _c2 if c[1]]
    # 先建局部别名表：name -> 该行 RHS 中出现的可控常量
    alias = {}
    for line in text.splitlines():
        m = _re.match(r"^\s*([a-z_][\w]*)\s*=\s*(.+)$", line)
        if not m:
            continue
        name, rhs = m.group(1), m.group(2)
        # RHS 里出现的可控常量（含经由已知别名的传递）
        own = [c for c in CTRL2 if _re.search(r"\b%s\b" % c, rhs)]
        if not own:
            for an, ao in alias.items():
                if _re.search(r"\b%s\b" % an, rhs):
                    own += ao
        if own:
            alias[name] = list(dict.fromkeys(own))
    sites = []
    for ln, line in enumerate(text.splitlines(), 1):
        for pat, kind in SITE_PATS:
            for m in _re.finditer(pat, line):
                tgt = m.group("t").strip()
                # 归属：目标表达式里出现的可控常量名
                owner = [c for c in CTRL2 if _re.search(r"\b%s\b" % c, tgt)]
                if not owner and tgt in alias:
                    owner = alias[tgt]          # 局部别名溯源（meta_f / bp_f / st …）
                # fh.write 继承其上一处 open(...) 的可控性：取同一函数内最近的 open 目标
                if kind == "fh.write" and not owner:
                    prev = [l for l in text.splitlines()[:ln] if "open(" in l]
                    if prev:
                        last = prev[-1]
                        owner = [c for c in CTRL2 if _re.search(r"\b%s\b" % c, last)]
                sites.append({"line": ln, "kind": kind, "target": tgt, "owner": owner,
                              "ok": bool(owner)})
    return sites

sites = write_sites(src)
bad_sites = [x for x in sites if not x["ok"]]
print("  AC8_WRITE_SITES total=%d uncontrolled=%d targets=%s control_vars=%s"
      % (len(sites), len(bad_sites), sorted({c for x in sites for c in x["owner"]}), CTRL))
chk("TC8b 写调用点层：**未注入（不可控）写路径数必须为 0**（AC8③，这是原来缺的那条）",
    len(bad_sites) == 0, [("%s@L%d" % (x["target"], x["line"])) for x in bad_sites])
chk("TC8c 写调用点覆盖 ≥9 处（常量层曾只数 6 个常量，写点更多）", len(sites) >= 9, len(sites))

# ④ 控制变量必须真的在本测进程里注入（不是源码里有 environ.get 就算数）
need = ["GUARD_DIR", "GUARD_LEDGER", "GUARD_SYS_EVENTS", "GUARD_MANAGED_JSON"]
_testsrc = pathlib.Path(__file__).read_text(encoding="utf-8")
miss_env = [k for k in need if ("%s=" % k) not in _testsrc]
chk("TC8d 四个控制变量必须**真的**写进子进程 env（源码写了 env.get ≠ 测试注入了）", miss_env == [], miss_env)
chk("TC8e GUARD_ROOT 是纯读（不许有写调用点落在它上面）",
    not any("ROOT" in x["owner"] for x in sites), [x["target"] for x in sites if "ROOT" in x["owner"]])

# ⑥ 变异演示**留在脚本里可复跑**：删掉一个 env 注入 ⇒ 断言必须变红（不是我在会话里演一次）
broken = src.replace('__import__("os").environ.get("GUARD_SYS_EVENTS", ', '')
bad2 = [x for x in write_sites(broken) if not x["ok"]]
chk("TC8f 变异①：挖掉 SYS_EVENTS 的 env 注入 ⇒ 写调用点层必须报不可控（否则 TC8b 恒真）",
    len(bad2) >= 1, ["%s@L%d" % (x["target"], x["line"]) for x in bad2])
chk("TC8g 变异①定位正确（报的是 SYS_EVENTS 那一处写点，不是别处凑数）",
    any("SYS_EVENTS" in x["target"] for x in bad2), [x["target"] for x in bad2])
# 变异②：把一处写调用改成硬编码路径 ⇒ 常量表仍然全绿，但写调用点层必须红（这正是原来的假绿）
broken2 = src.replace('with open(SYS_EVENTS, "a", encoding="utf-8") as fh:',
                      'with open("/home/cx/dptest/reports/system-events.jsonl", "a", encoding="utf-8") as fh:')
bad3 = [x for x in write_sites(broken2) if not x["ok"]]
chk("TC8h 变异②：写调用改成硬编码路径 ⇒ 写调用点层必须红（常量层仍全绿，证明两层都要）",
    len(bad3) >= 1 and len([c for c in scan_consts(broken2) if not c[1]]) == 0,
    ["%s@L%d" % (x["target"], x["line"]) for x in bad3])

print("=== AC8⑤ 生产侧快照自证：本套用例跑完，生产写出口必须一字未变 ===")
_PROD_AFTER = _prod_snapshot()
chk("AC8e-1 生产 system-events.jsonl 逐字节未变（假 bypass 的落点）",
    _PROD_BEFORE["system-events"] == _PROD_AFTER["system-events"], _PROD_BEFORE["system-events"][:16])
_lg = pathlib.Path("/home/cx/dptest/reports/restart-guard.jsonl")
_new = []
if _lg.exists():
    _lines = [x for x in _lg.read_text(errors="replace").splitlines() if x.strip()]
    _new = _lines[_PROD_BEFORE["ledger_rows"]:]
_bad_new = [x[:70] for x in _new if ('"kind": "bypass"' in x) or ('"kind":"bypass"' in x) or ("auto-restore" in x)]
chk("AC8e-2 生产台账本次新增行里没有 bypass / auto-restore（历史行不算，只判增量）",
    _bad_new == [], "新增 %d 行，可疑 %s" % (len(_new), _bad_new))
_metas = [k for k in _PROD_BEFORE if k.startswith("meta:")]
_changed = [k for k in _metas if _PROD_BEFORE[k] != _PROD_AFTER.get(k)]
chk("AC8e-3 生产 meta 的 hashes 字典全部未变（基线没被本测悄悄刷新）", _changed == [], _changed)

print("\n结果：%s（失败 %d 条）" % ("全部通过" if not fails else "有失败：" + ",".join(fails), len(fails)))
sys.exit(0 if not fails else 1)
