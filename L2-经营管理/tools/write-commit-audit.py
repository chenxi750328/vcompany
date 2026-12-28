#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""清点：谁在写这四个文件，写完会不会提交（TSK-DEC-0684 AC① 的机器侧）。

四个目标文件（AC① 指定）：
  rules/registry.json ｜ rules/proposals.jsonl ｜ rules/approvals.jsonl ｜ data/task-registry.jsonl

分类（先说清口径，因为"写"有三种同形）：
  · CONFIG = 写了 rules/*（低频、可回滚）⇒ 必须「写完即提交」，失败要回滚并报错
  · LEDGER = 只写 data/*（高频 append-only）⇒ 必须「写完尝试提交，失败落待提交清单」，不许拒写
  · 只读   = 路径出现在代码里但没有写动作（grep/open 'r'/json.load）⇒ 不在本单范围

「有没有提交」只认两件事，别的一律不算（这是我的旧坑：`git cat-file -e` 被我扫成了 commit）：
  ① 调用 tools/write_commit.py 的 commit_paths / 或本文件里有等价 add+commit
  ② subprocess 里出现 `commit` 这个**子命令**（不是 cat-file / log / show）

用法：python3 tools/write-commit-audit.py [--json] [--fail-on-config] [--tools DIR]
退出码：默认 0（只清点）｜带 --fail-on-config 时：存在「写 CONFIG 却不提交」的入口 ⇒ 1
"""
import argparse
import ast
import glob
import json
import os
import re
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TARGETS = {
    "rules/registry.json": "config",
    "rules/proposals.jsonl": "config",
    "rules/approvals.jsonl": "config",
    "data/task-registry.jsonl": "ledger",
}
WRITE_HINT = re.compile(r"open\([^)]*['\"][wa]\+?['\"]|json\.dump\(|\.write\(|\.writelines\(|_append_row|append_row\(")
COMMIT_CALL = re.compile(r"commit_paths\(|write_commit|from write_commit|import write_commit")
GIT_COMMIT = re.compile(r"['\"]commit['\"]")


def _seg(src, node):
    try:
        return ast.get_source_segment(src, node) or ""
    except Exception:
        return ""


_TAINT_CALLS = ("mkdtemp", "TemporaryDirectory", "NamedTemporaryFile", "mkstemp")


def _ev(node, consts, src):
    """静态求一个表达式"写的是哪个文件"。

    返回 (值, 是否沙箱/不可判)。**取值失败一律"不可判"，不许退化成 basename 子串匹配** ——
    我上一版就是拿 basename 子串当判据，于是：
      · `reviews-site/data/ag-capability-registry.json` 因为含 `registry.json` 被当成 `rules/registry.json`
      · `reports/memory-dream/proposals.jsonl` 被当成 `rules/proposals.jsonl`
      · `/home/cx/smartag/data/wo-registry.jsonl`（**仓库外**）被当成 `rules/registry.json`
      · 三个临时沙箱（mkdtemp 下的同名文件）各被算成一次真写
    ⇒ 报出的"7 个入口写 CONFIG 却不提交"**没有一个是真的**。这是同一个病的第二次发作：
      「名字里有它」不是「写了它」（第一次是「附近有写」不是「写了它」）。
    """
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value, None
    # f-string：`REG = f"{BASE}/rules/registry.json"` 是本仓最常见的写法之一，
    # 不支持它就等于把 rules-approve / rules-propose 这两个**真 CONFIG 写者**判成"没写"——
    # 少报一个也是错报，而且这个方向更危险（AC② 要的正是这一类）。
    if isinstance(node, ast.JoinedStr):
        parts = []
        for v in node.values:
            if isinstance(v, ast.Constant) and isinstance(v.value, str):
                parts.append(v.value)
            elif isinstance(v, ast.FormattedValue):
                val, t = _ev(v.value, consts, src)
                if t == "sandbox":
                    return None, "sandbox"
                if val is None:
                    return None, "unknown"
                parts.append(val)
        return "".join(parts), None
    if isinstance(node, ast.Name):
        v = consts.get(node.id)
        return (v, None) if v is not None else (None, "unknown")
    # `or` / 三元：取第一个能解析的分支（`REG = os.environ.get("TASK_REGISTRY") or join(BASE, ...)`
    # 是这批工具的标准写法；漏掉它会让我的清点从"多报 7 个假"翻车成"少报 20 个真"——两边都是错报）
    if isinstance(node, ast.BoolOp):
        for v in node.values:
            val, t = _ev(v, consts, src)
            if val and not t:
                return val, None
        return None, "unknown"
    if isinstance(node, ast.IfExp):
        for br in (node.body, node.orelse):
            val, t = _ev(br, consts, src)
            if val and not t:
                return val, None
        return None, "unknown"
    # Path(a) / "x" 这类 `/` 拼接
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
        a, ta = _ev(node.left, consts, src)
        b, tb = _ev(node.right, consts, src)
        if ta == "sandbox" or tb == "sandbox":
            return None, "sandbox"
        if a and b:
            return os.path.join(a, b), None
        return None, ta or tb or "unknown"
    if isinstance(node, ast.Call):
        _fn = _seg(src, node.func)
        # os.environ.get("X", <默认值>) / getenv 的默认值才是真路径
        if _fn.endswith(".get") or _fn.endswith("getenv"):
            if len(node.args) >= 2:
                return _ev(node.args[1], consts, src)
            return None, "unknown"
        fn = _seg(src, node.func)
        name = fn.split(".")[-1]
        if name in _TAINT_CALLS:
            return None, "sandbox"
        if name in ("join", "Path", "PurePath") or fn.endswith("Path"):
            parts, taint = [], None
            for a in node.args:
                v, t = _ev(a, consts, src)
                if t:
                    taint = taint or t
                if v:
                    parts.append(v)
            if taint == "sandbox":
                return None, "sandbox"
            if len(parts) == len(node.args):
                return os.path.join(*parts), None
            return None, taint or "unknown"
        if name in ("str", "abspath", "realpath", "expanduser") and node.args:
            return _ev(node.args[0], consts, src)
    return None, "unknown"


def _norm(path):
    """绝对路径 → 仓库相对（在仓库内）；相对路径 → 原样；仓库外 → None。"""
    if not path:
        return None
    p = os.path.normpath(path)
    if os.path.isabs(p):
        try:
            rel = os.path.relpath(p, BASE)
        except Exception:
            return None
        return None if rel.startswith("..") else rel.replace(os.sep, "/")
    return p.replace(os.sep, "/")


def scan_file(path):
    """只认**真写**：把"路径变量"求值出来，再看 open(...,'w'/'a') / write_text / json.dump 是否落在它上面。

    为什么不能用"路径出现处 ±60 行内有写动作"：我第一版就是这么写的，结果 180 个工具里
    扫出 47 个"写者"、45 个"写 CONFIG 却不提交"——**绝大多数只是读了 registry 又写了别的文件**。
    ⇒ 判据：**"附近有写"不是"写了它"**；单位与口径错了，报出的数比不报更坏（陈方弦 16:29 单位那条）。
    """
    src = open(path, encoding="utf-8", errors="ignore").read()
    if not any(os.path.basename(t) in src for t in TARGETS):
        return None
    try:
        tree = ast.parse(src)
    except Exception:
        return None
    # ① 常量表（模块级 BASE 之类），两轮足够覆盖 BASE = dirname(dirname(abspath(__file__)))
    consts = {}
    for n in ast.walk(tree):
        if isinstance(n, ast.Assign) and len(n.targets) == 1 and isinstance(n.targets[0], ast.Name):
            v, t = _ev(n.value, consts, src)
            if v and not t:
                consts[n.targets[0].id] = v
    # BASE/ROOT 这类"本文件所在仓库根"的写法求不出来，但可以按名字兜住
    for k in ("BASE", "ROOT", "REPO", "WS"):
        consts.setdefault(k, BASE)
    pv, sandbox_vars, unknown_vars = {}, set(), set()
    # ★ 沙箱性要**沿赋值链传播**：`sd = mkdtemp()` → `reg = os.path.join(sd, "task-registry.jsonl")`。
    #   只看一步会漏掉第二跳，于是"临时台账"被算成真写（这正是 7 个假 CONFIG 的来源之一）。
    def _ev2(node):
        for sub in ast.walk(node):
            if isinstance(sub, ast.Name) and sub.id in sandbox_vars:
                return None, "sandbox"
        return _ev(node, consts, src)
    for _ in range(3):
        for n in ast.walk(tree):
            if isinstance(n, (ast.Assign, ast.AnnAssign)) and n.value is not None:
                v, t = _ev2(n.value)
                rel = _norm(v) if v else None
                tgts = n.targets if isinstance(n, ast.Assign) else [n.target]
                for x in tgts:
                    if not isinstance(x, ast.Name):
                        continue
                    if t == "sandbox":
                        sandbox_vars.add(x.id)
                    elif rel in TARGETS:
                        pv[x.id] = rel
                    elif rel is None:
                        unknown_vars.add(x.id)
    writes, sandbox_hits, undecidable = {}, [], []
    for n in ast.walk(tree):
        if not isinstance(n, ast.Call):
            continue
        fn = _seg(src, n.func)
        args = [_seg(src, a) for a in n.args]
        hit = set()
        for anode in n.args:
            v, t = _ev2(anode)
            rel = _norm(v) if v else None
            if t == "sandbox":
                sandbox_hits.append(n.lineno)
                break
            if rel in TARGETS:
                hit.add(rel)
            elif isinstance(anode, ast.Name) and anode.id in pv:
                hit.add(pv[anode.id])
        if not hit:
            # ★ AC①d（VP 2026-11-29T19:15）：**求不出来必须计入「不可判」，不许猜、不许退化成子串匹配。**
            #   判据落点：只有当它是**写原语**且路径表达式里出现目标件的 basename 时才记 ——
            #   否则 "open(某求不出的路径,'w')" 会把每个写者都算成不可判，这一格就没意义了。
            # 只认**写原语**本身求不出：subprocess.run 里带了目标件名不算写（那是子进程里的事，
            # 我上面已经用 -c 的字符串匹配误伤过一次）—— 否则不可判这一格会被"提到"塞满。
            _is_write = (fn.endswith("open") or fn == "os.open"
                         or "write_text" in fn or "write_bytes" in fn or "json.dump" in fn
                         or "writelines" in fn)
            # ★ 必须**整名字面**命中，不许子串：`ag-capability-registry.json` 里含 `registry.json`，
            #   子串匹配会把它算成"可能写目标件"——AC①d 明说"不许退化成子串匹配"，我第一版就退化了一次。
            _expr = " ".join(args)
            _looks_target = any(('"%s"' % os.path.basename(t)) in _expr
                                or ("'%s'" % os.path.basename(t)) in _expr for t in TARGETS)
            if _is_write and _looks_target:
                undecidable.append({"line": n.lineno, "how": fn,
                                    "expr": (" ".join(args))[:110],
                                    "why": "路径求不出（变量/外部输入），且表达式里出现目标件名 ⇒ 不可判"})
            continue
        mode = args[1] if len(args) > 1 else ""
        write_open = fn.endswith("open") and re.search(r"['\"][wa]\+?['\"]", mode)
        # ★ 第三种写原语：os.open(path, O_WRONLY|O_APPEND|O_CREAT) + os.write（task-update 用的就是它，
        #   我最初的清点漏了 ⇒ 报"7 个已接入"而实际改了 8 个 —— 少报一个也是错报）
        low_os = fn == "os.open" and re.search(r"O_WRONLY|O_APPEND|O_CREAT|O_RDWR", " ".join(args))
        if write_open or low_os or "write_text" in fn or "write_bytes" in fn or "json.dump" in fn:
            for t in hit:
                writes.setdefault(t, []).append(n.lineno)
    if not writes and not sandbox_hits and not undecidable:
        return None
    commits = bool(COMMIT_CALL.search(src) or (GIT_COMMIT.search(src) and "subprocess" in src))
    return {"file": os.path.relpath(path, BASE), "targets": {t: {"kind": TARGETS[t],
            "write_lines": sorted(set(v))[:6]} for t, v in writes.items()}, "commits": commits,
            "sandbox_write": bool(sandbox_hits),
            "undecidable": undecidable[:6],
            "undecidable_n": len(undecidable)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--fail-on-config", action="store_true")
    ap.add_argument("--tools", default=os.path.join(BASE, "tools"))
    a = ap.parse_args()
    rows = []
    vanished = []      # ★ 清单里有、open 时已不在（别的会话在写）—— 必须记账，不许静默跳过
    for f in sorted(glob.glob(os.path.join(a.tools, "*.py"))):
        b = os.path.basename(f)
        if b.startswith("_test-") or b in ("write-commit.py", "write-commit-audit.py"):
            continue
        # ★ 2026-11-29 02:01：`os.listdir` 的快照与 `open` 之间，别的会话会新建/删除
        #   `_baseline-*.py`（实测崩在 `_baseline-task-sign-1476655.py` 不存在）。
        #   这不是"磁盘坏了"，是**清单与磁盘之间的正常时间差** ⇒ 必须记账，不许静默跳过：
        #   少扫一个件与"这个件没问题"在输出上同形（今晚第 N 次同族）。
        try:
            r = scan_file(f)
        except OSError as e:
            vanished.append({"path": os.path.relpath(f, BASE), "err": str(e)[:120]})
            continue
        if r:
            rows.append(r)
    # 只写沙箱（mkdtemp 下的同名文件）的不算写者：它们的"写"落不到仓里任何一个真实件上。
    # 上一版把它们算成写者 ⇒ 「7 个入口写 CONFIG 却不提交」全部是假的（见 _ev 的注释）。
    sandbox_only = [r for r in rows if not r["targets"]]
    # ★ 2026-11-29 02:05：判据件的**临时副本**（`_prefix-*` / `_baseline-*` / `_mut-*`）不是写者入口。
    #   但也不能静默丢：实测 `_prefix-288996-task-register.py`（某判据被 kill 后的残留）被算成
    #   "LEDGER 未接入 1 个" ⇒ 我一个人在清单里多出一条假待办。
    #   ⇒ 单列 transient_copies，并**把名字打出来**（少报一个也是错报，多报一个同样要能看见）。
    _TRANSIENT = ("_prefix-", "_baseline-", "_mut-", "_mutant")
    transient = [r for r in rows if r["targets"] and any(
        os.path.basename(r.get("file") or r.get("path") or "").startswith(_TRANSIENT)
        for _ in (0,))]
    writers = [r for r in rows if r["targets"] and r not in transient]
    cfg_bad = [r for r in writers if any(v["kind"] == "config" for v in r["targets"].values())]
    cfg_bad = [r for r in cfg_bad if not r["commits"]]
    led_bad = [r for r in writers if any(v["kind"] == "ledger" for v in r["targets"].values())
               and not r["commits"]]
    out = {"total_touching": len(rows), "writers": len(writers),
           "sandbox_only": [r["file"] for r in sandbox_only],
           "config_write_no_commit": [r["file"] for r in cfg_bad],
           "ledger_write_no_commit": [r["file"] for r in led_bad],
           "committing": [r["file"] for r in writers if r["commits"]], "rows": rows}
    if a.json:
        out["vanished"] = vanished
        # ★ 六格全给（AC①/①d）：写者 / 已接入 / 两个未接入 / 沙箱 / 不可判
        out["undecidable"] = [{"file": r["file"], "items": r.get("undecidable") or []}
                              for r in rows if r.get("undecidable_n")]
        out["undecidable_n"] = sum(r.get("undecidable_n", 0) for r in rows)
        out["six"] = {"writers": len(writers), "wired": len(out["committing"]),
                      "config_unwired": len(cfg_bad), "ledger_unwired": len(led_bad),
                      "sandbox_only": len(sandbox_only), "undecidable": out["undecidable_n"]}
        out["transient_copies"] = [os.path.basename(x.get("file") or x.get("path") or "?") for x in transient]
        out["scanned_ok"] = len(rows)
        out["listed"] = len(rows) + len(vanished)
        print(json.dumps(out, ensure_ascii=False, indent=1))
    else:
        print("写盘入口清点｜源码提到这四个文件 %d 个工具（域=直接写调用；经共享模块间接写的不在本域）"
              % len(rows))
        print("  其中有**真实写动作**（路径可静态求值到仓内四个文件）：%d 个" % len(writers))
        if sandbox_only:
            print("  另有 %d 个只写临时沙箱（mkdtemp 下同名文件，不算写者）：%s"
                  % (len(sandbox_only), ", ".join(r["file"] for r in sandbox_only)))
        print("  ✅ 写完即提交：%d 个  %s" % (len(out["committing"]), ", ".join(out["committing"]) or "—"))
        print("  ❌ 写 CONFIG 却不提交：%d 个" % len(cfg_bad))
        for r in cfg_bad:
            for tgt, v in r["targets"].items():
                if v["kind"] == "config":
                    print("     · %-42s %s 写于行 %s ⇒ 改法：提交前调 commit_paths([...], kind='config')"
                          % (r["file"], tgt, v["write_lines"]))
        print("  ⚠️ 写 LEDGER 却不提交：%d 个（AC⑥：不许做成阻塞式 ⇒ 失败落待提交清单，不拒写）" % len(led_bad))
        for r in led_bad:
            for tgt, v in r["targets"].items():
                if v["kind"] == "ledger":
                    print("     · %-42s %s 写于行 %s ⇒ 改法：落盘后 commit_paths([...], kind='ledger')"
                          % (r["file"], tgt, v["write_lines"]))
    if a.fail_on_config and cfg_bad:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
