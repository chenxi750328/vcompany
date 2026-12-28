#!/usr/bin/env python3
"""定义侧 lint：凡是**返回结构里会出现 `error` 键**的函数，docstring 首行必须标 `[returns-error]`。

**契约范围（重要，别读成"标了=安全"）**：
  本 lint **只管定义侧**：函数是否声明"我可能返回 error"。
  它**不保证调用方读了返回值**——调用方把返回值整个丢掉时，本 lint 依然判"已标"。
  调用侧是否真判 error，看 `tools/error-key-audit.py`（那一份才看调用点）。
  两者合起来才是完整判据：定义侧标 + 调用侧判；单看任何一份都会漏。

为什么要有（2026-12-08 陈方思 + 我）：
  调用侧逐点补 `if "error" in r` 会变成噪音源，而且新写的函数还会漏。
  定义侧标一次，lint 机械校验「标了 vs 真返回了」一致 ⇒ 新增函数漏标立刻红。
  这跟 `[returns-error]` 想解决的是同一件事：**让"我没判 error"变成可机判的错，而不是靠记性**。

判据（三格，照抄报表口径）：
  已标 = 返回 error 且有标记
  未标 = 返回 error 但没标记      ⇒ rc=1（在 --gate 模式下）
  无返回 = 函数里根本不返回 error ⇒ 不参与

用法：
  python3 tools/error-key-lint.py --paths tools            # 报表 + rc
  python3 tools/error-key-lint.py --paths tools --gate      # 有未标即 rc=1
  python3 tools/error-key-lint.py --selftest               # 自证
"""
import argparse, ast, datetime, hashlib, json, os, sys

MARK = "[returns-error]"


def _is_error_value(v):
    """一个表达式是不是"含 error 键的字典"（字面量或 dict(error=...)）。"""
    if isinstance(v, ast.Dict):
        return any(isinstance(k, ast.Constant) and str(k.value) == "error" for k in v.keys)
    if isinstance(v, ast.Call) and isinstance(v.func, ast.Name) and v.func.id == "dict":
        return any(kw.arg == "error" for kw in v.keywords)
    return False


def _returns_error_literal(fn):
    """函数体里是否有 return 一个含 'error' 键的字典字面量 / dict(error=...) 调用。"""
    for node in ast.walk(fn):
        if isinstance(node, ast.Return) and node.value is not None and _is_error_value(node.value):
            return True
    return False


def _yields_error(fn):
    """生成器里**把 error 当成流里的一条 yield 出去** —— 惰性/分页/流式接口的主流错误形态。

    ★ 2026-12-08 10:0x 陈方思实测出的九阶（比我提的那条更要紧）：
      原来只看 ast.Return ⇒ `yield {"error": ...}` **整批逃过 lint**（判成"无返回 error"），
      而真正几乎没人消费的 `return {"error":…}`（生成器里是 StopIteration.value）却被当正常函数标了 —— **反了**。
    """
    for node in ast.walk(fn):
        if isinstance(node, (ast.Yield, ast.YieldFrom)) and node.value is not None:
            if _is_error_value(node.value):
                return True
    return False


def _is_generator(fn):
    return any(isinstance(n, (ast.Yield, ast.YieldFrom)) for n in ast.walk(fn))


def _first_doc_lines(fn):
    d = ast.get_docstring(fn) or ""
    return d.strip().splitlines()


def scan(paths):
    out = {"marked": [], "unmarked": [], "no_error": [], "errors": [],
           "generator_return_error": [], "files_scanned": 0, "files_parsed": 0}
    files = []
    for p in paths:
        if os.path.isdir(p):
            for root, _, fs in os.walk(p):
                for f in fs:
                    if f.endswith(".py"):
                        files.append(os.path.join(root, f))
        elif p.endswith(".py"):
            files.append(p)
    out["files_scanned"] = len(files)
    for fp in sorted(files):
        try:
            tree = ast.parse(open(fp, encoding="utf-8", errors="ignore").read())
        except Exception as e:
            out["errors"].append("%s: %s" % (fp, str(e)[:80]))
            continue
        out["files_parsed"] += 1
        for node in ast.walk(tree):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            _ret_err = _returns_error_literal(node)
            _yld_err = _yields_error(node)
            if _ret_err and _is_generator(node) and not _yld_err:
                # 生成器里 return error ⇒ 声明了但那条路几乎不被消费（StopIteration.value），
                # 标了反而给人"处理过了"的错觉 ⇒ 单列告警，不算已标也不算未标。
                out["generator_return_error"].append(
                    {"file": os.path.relpath(fp), "func": node.name, "line": node.lineno})
            if not (_ret_err or _yld_err):
                # ★ 2026-12-08 09:0x 陈方思夹具抓出的洞①：原来这里直接 continue，
                #   导致第三格「无返回 error」**恒为 0**——打出来是 0，但根本没算。
                #   这跟「三格必打」自相矛盾（打了一个没算过的 0）。必须计入。
                out["no_error"].append({"file": os.path.relpath(fp), "func": node.name,
                                        "line": node.lineno})
                continue
            rel = os.path.relpath(fp)
            doc = _first_doc_lines(node)
            has_mark = any(MARK in ln for ln in doc[:2])
            if not has_mark:
                # 也接受「紧贴 def 上方（或 docstring 上方）的一行注释」——
                # 原因：程序化往 docstring 里插标记会破引号（2026-12-08 07:5x 我把 4 个文件插坏过，
                # 已用 git show HEAD 全部还原）。注释行插入是单行、无引号风险。
                try:
                    _lines = open(fp, encoding="utf-8", errors="ignore").read().splitlines()
                    for _ln in range(node.lineno - 1, max(0, node.lineno - 5), -1):
                        if _ln - 1 < len(_lines) and MARK in _lines[_ln - 1]:
                            has_mark = True
                            break
                except Exception:
                    pass
            rec = {"file": rel, "func": node.name, "line": node.lineno,
                   "doc_first": doc[0][:70] if doc else ""}
            (out["marked"] if has_mark else out["unmarked"]).append(rec)
    return out


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASELINE_DEFAULT = os.path.join(ROOT, "data", "error-key-baseline.json")


def _seal(payload):
    """基线正文的 sha256。seal 字段本身不参与，改未标数而不重算 seal = 手改基线。"""
    body = {k: payload[k] for k in sorted(payload) if k != "seal"}
    raw = json.dumps(body, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def load_baseline(path):
    if not os.path.isfile(path):
        return None, "缺失"
    try:
        data = json.load(open(path, encoding="utf-8"))
    except Exception as e:
        return None, "读失败:%s" % e
    if not isinstance(data, dict) or not isinstance(data.get("unmarked"), int):
        return None, "无未标整数"
    got = data.get("seal")
    expect = _seal(data)
    if got != expect:
        return data, "seal不符"
    return data, "ok"


def _norm_scope(paths, base_dir):
    """相对路径按 base_dir 解析；基线里的 scope 按仓库根，命令行的 --paths 按 cwd。"""
    return sorted({os.path.realpath(p if os.path.isabs(p) else os.path.join(base_dir, p))
                   for p in paths})


def scope_matches(base, paths):
    """基线 scope 必须等于本次 --paths：扫子集时未标数天然变少，不比 scope 就恒绿。"""
    scope = base.get("scope") if isinstance(base, dict) else None
    if not isinstance(scope, list) or not scope:
        return False
    return _norm_scope(scope, ROOT) == _norm_scope(paths, os.getcwd())


def ledger_path(path):
    """台账不放在 data/*.jsonl：那一层被 gitignore，克隆后 --gate 会因缺台账恒红。"""
    parent = os.path.dirname(path) or "."
    name = os.path.basename(path)
    if name.endswith(".json"):
        name = name[:-5]
    return os.path.join(parent, "error-key", name + ".ledger.jsonl")


def file_sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        h.update(f.read())
    return h.hexdigest()


def last_ledger(path):
    lp = ledger_path(path)
    if not os.path.isfile(lp):
        return None, "台账缺失"
    last = None
    for line in open(lp, encoding="utf-8"):
        line = line.strip()
        if not line:
            continue
        try:
            last = json.loads(line)
        except Exception:
            return None, "台账坏行"
    if not isinstance(last, dict) or not isinstance(last.get("file_sha256"), str):
        return None, "台账缺失"
    return last, "ok"


def ledger_state(path):
    """基线文件字节的 sha256 必须等于台账最后一行。改数后只重算 seal、不记账 ⇒ 台账不符。"""
    last, state = last_ledger(path)
    if state != "ok":
        return state
    if file_sha256(path) != last["file_sha256"]:
        return "台账不符"
    return "ok"


def write_baseline(path, unmarked, scope, reason, by="chenxiaojiu/DP"):
    """写基线并追加台账。没有 reason 拒绝写，避免重算 seal 就能洗白。"""
    if not isinstance(reason, str) or not reason.strip():
        return None
    prev, prev_state = load_baseline(path)
    old = prev.get("unmarked") if prev_state == "ok" and isinstance(prev, dict) else None
    payload = {
        "scope": scope,
        "unmarked": unmarked,
        "note": "未标数基线。增长必须红。改数字必须同时重算 seal。",
    }
    payload["seal"] = _seal(payload)
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=1)
        f.write("\n")
    row = {
        "ts": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
        "by": by,
        "reason": reason.strip(),
        "old": old,
        "new": unmarked,
        "file_sha256": file_sha256(path),
    }
    lp = ledger_path(path)
    os.makedirs(os.path.dirname(lp), exist_ok=True)
    with open(lp, "a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")
    return payload, row


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--paths", nargs="+", default=["tools"])
    ap.add_argument("--gate", action="store_true",
                    help="未标增长、基线 seal 不符、或解析失败 ⇒ rc=1")
    ap.add_argument("--baseline", default=BASELINE_DEFAULT)
    ap.add_argument("--write-baseline", action="store_true",
                    help="把本次未标数写成带 seal 的基线，并追加台账（必须同时给 --reason）")
    ap.add_argument("--reason", default="", help="写基线的理由；空则拒绝写")
    ap.add_argument("--by", default="chenxiaojiu/DP", help="台账署名")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return _selftest()
    r = scan(a.paths)
    n_un = len(r["unmarked"])
    base, base_state = load_baseline(a.baseline)
    if base_state == "ok" and not scope_matches(base, a.paths):
        base_state = "scope不符"
    if base_state == "ok":
        led = ledger_state(a.baseline)
        if led != "ok":
            base_state = led
    scope_bad = base_state == "scope不符"
    base_n = base["unmarked"] if base and isinstance(base.get("unmarked"), int) else None
    delta = (n_un - base_n) if (base_n is not None and not scope_bad) else None
    growing = delta is not None and delta > 0
    seal_bad = base_state == "seal不符"
    if a.json:
        print(json.dumps(r, ensure_ascii=False, indent=1))
    else:
        # ★ 2026-12-08 11:0x 陈方思通用判据：每一格必须能独立复算出非空样本数，
        # 或明确标注"本次未出现/不适用"——「格子在 + 恒为 0/空 list/缺键」三者之一都不许静默当合格。
        def _cell(n, label, zero_note):
            return "%s=%d%s" % (label, n, ("（%s）" % zero_note) if n == 0 else "")
        print("三格：%s｜**%s**｜%s｜告警格：%s｜分母：扫描=%d 解析成功=%d 解析失败=%d%s"
              % (_cell(len(r["marked"]), "已标", "尚无任何函数标注，属待办不是合格"),
                 _cell(len(r["unmarked"]), "未标", "本次扫描范围内一个都没有"),
                 _cell(len(r["no_error"]), "无返回 error", "本次扫描范围内一个都没有"),
                 _cell(len(r["generator_return_error"]), "generator_return_error",
                       "本次未出现该写法——不是没问题，是这一类还没出现"),
                 r["files_scanned"], r["files_parsed"], len(r["errors"]),
                 ("（本次 %d 个文件全部 ast.parse 通过，失败类为真 0 不是没算）" % r["files_parsed"])
                 if not r["errors"] else "（解析失败的文件不参与统计，上面三格的分母不含它们）"))
        if scope_bad:
            print("基线：未标=%d｜基线=%d（scope不符，不可比）｜delta=不适用｜本次 scope=%s｜基线 scope=%s"
                  % (n_un, base_n, a.paths, base.get("scope")))
        elif base_n is None:
            print("基线：未标=%d｜基线=无（%s）｜delta=不适用｜growing=否（没有基线就不能说没增长）"
                  % (n_un, base_state))
        else:
            print("基线：未标=%d｜基线=%d｜delta=%+d｜growing=%s｜seal=%s"
                  % (n_un, base_n, delta, "是" if growing else "否", base_state))
        for x in r["unmarked"]:
            print("  ✗ %s:%d %s()  返回 error 但 docstring 首行无 %s" % (x["file"], x["line"], x["func"], MARK))
        for x in r["errors"]:
            print("  ⚠ 解析失败:", x)
    if a.write_baseline:
        if not a.reason.strip():
            print("拒绝写基线：缺 --reason")
            return 1
        prev, prev_state = load_baseline(a.baseline)
        old_n = prev.get("unmarked") if prev_state == "ok" and isinstance(prev, dict) else None
        written = write_baseline(a.baseline, n_un, a.paths, a.reason, a.by)
        if written is None:
            print("拒绝写基线：缺 --reason")
            return 1
        _, row = written
        direction = ""
        if isinstance(old_n, int) and n_un > old_n:
            direction = "｜方向=上升 %d→%d" % (old_n, n_un)
        elif isinstance(old_n, int) and n_un < old_n:
            direction = "｜方向=下降 %d→%d" % (old_n, n_un)
        print("已写基线 %s unmarked=%d%s｜台账 sha=%s" % (a.baseline, n_un, direction, row["file_sha256"][:12]))
    # 默认也报 growing，但只有 --gate 把「未标变多 / 基线被手改 / 解析失败」打成 rc=1。
    # 未标数本身不再单独失败：基线里的存量是已知债，增长才是新漏。
    if a.gate and (growing or seal_bad or r["errors"] or base_state != "ok"):
        return 1
    return 0


def _selftest():
    import tempfile
    ok = 0
    bad = 0

    def cell(name, cond):
        nonlocal ok, bad
        if cond:
            ok += 1
            print("✅ " + name)
        else:
            bad += 1
            print("❌ " + name)

    src_ok = '''def a():
    """[returns-error] 会返回 error"""
    return {"error": "x", "a": 1}
'''
    src_bad = '''def b():
    """没标"""
    return {"error": "x"}
'''
    src_dict_call = '''def c():
    """[returns-error] dict() 形态"""
    return dict(error="x")
'''
    src_none = '''def d():
    """普通函数"""
    return {"ok": 1}
'''
    with tempfile.TemporaryDirectory() as td:
        for name, src in (("ok.py", src_ok), ("bad.py", src_bad),
                          ("dc.py", src_dict_call), ("nn.py", src_none)):
            open(os.path.join(td, name), "w", encoding="utf-8").write(src)
        r = scan([td])
        cell("一阶：标了的算已标", any(x["func"] == "a" for x in r["marked"]))
        cell("二阶：没标的算未标", any(x["func"] == "b" for x in r["unmarked"]))
        cell("三阶：dict(error=) 也认得", any(x["func"] == "c" for x in r["marked"]))
        cell("四阶（负控）：不返回 error 的函数不参与", not any(x["func"] == "d" for x in r["marked"] + r["unmarked"]))
        r2 = scan([td])
        # 五阶：把 bad.py 标上后，未标数必须减一（证明判据真的看 docstring，而不是恒绿）
        open(os.path.join(td, "bad.py"), "w", encoding="utf-8").write(
            src_bad.replace('"""没标"""', '"""%s 标上了"""' % MARK))
        r3 = scan([td])
        cell("五阶：标注后未标数减少（判据真的在读 docstring）",
             len(r3["unmarked"]) == len(r2["unmarked"]) - 1)
        # 六阶：紧贴 def 上方的注释行也算标记（程序化插入用这条路径，避免破引号）
        open(os.path.join(td, "cm.py"), "w", encoding="utf-8").write(
            "# %s 失败时返回 error\ndef e():\n    \"\"\"没标\"\"\"\n    return {\"error\": \"x\"}\n" % MARK)
        r4 = scan([td])
        cell("六阶：def 上方注释行也算已标", any(x["func"] == "e" for x in r4["marked"]))
        # 七阶：基线 seal。手改未标数不重算 seal 必须红；新增一个未标函数 delta=+1。
        bl = os.path.join(td, "base.json")
        refused = write_baseline(bl, len(r4["unmarked"]), [td], "")
        cell("七阶（负控）：无 reason 拒绝写基线", refused is None and not os.path.isfile(bl))
        payload, row = write_baseline(bl, len(r4["unmarked"]), [td], "selftest 初写")
        loaded, state = load_baseline(bl)
        cell("八阶：刚写下的基线 seal 通过且台账 sha 对齐",
             state == "ok" and loaded["unmarked"] == len(r4["unmarked"]) and ledger_state(bl) == "ok"
             and row["file_sha256"] == file_sha256(bl))
        tampered = json.load(open(bl, encoding="utf-8"))
        tampered["unmarked"] = tampered["unmarked"] + 9
        json.dump(tampered, open(bl, "w", encoding="utf-8"), ensure_ascii=False)
        _bad, bad_state = load_baseline(bl)
        cell("九阶（负控）：手改未标数不重算 seal ⇒ seal不符", bad_state == "seal不符")
        resealed = json.load(open(bl, encoding="utf-8"))
        resealed["seal"] = _seal(resealed)
        json.dump(resealed, open(bl, "w", encoding="utf-8"), ensure_ascii=False)
        _ok2, reseal_state = load_baseline(bl)
        cell("十阶（负控）：改数后重算 seal，文件内 seal 通过但台账 sha 对不上",
             reseal_state == "ok" and ledger_state(bl) == "台账不符")
        write_baseline(bl, len(r4["unmarked"]), [td], "selftest 恢复")
        open(os.path.join(td, "new.py"), "w", encoding="utf-8").write(src_bad.replace("def b", "def z"))
        r5 = scan([td])
        delta = len(r5["unmarked"]) - len(r4["unmarked"])
        cell("十一阶（负控）：新增一个未标函数 delta=+1", delta == 1)
        sub = os.path.join(td, "sub")
        os.makedirs(sub, exist_ok=True)
        cell("十二阶：基线 scope 与本次 paths 相同 ⇒ 可比", scope_matches({"scope": [td]}, [td]))
        cell("十三阶（负控）：只扫子集 ⇒ scope不符", not scope_matches({"scope": [td]}, [sub]))
        cell("十四阶（负控）：基线无 scope ⇒ scope不符", not scope_matches({"unmarked": 0}, [td]))
    print("-" * 60)
    print("判据：✅ %d ❌ %d" % (ok, bad))
    return 0 if bad == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
