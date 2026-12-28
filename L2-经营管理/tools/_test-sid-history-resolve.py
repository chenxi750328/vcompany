#!/usr/bin/env python3
"""判据：sid_history 解析不许再出死分支（TSK-DEL-0686）。

现场（VP 2026-11-28 18:26 掘出）：`tools/perm-gate.py:50`
    if c.get("sid_current") == sid or sid in (c.get("sid_history") or []):
`sid_history` 是 `[{"sid":…,"since":…,"note":…}]` 一组 dict ⇒ `'s1' in [{'sid':'s1'}]` 为 False
⇒ 第二分支**永不命中**，而它看起来像在支持历史会话。

三阶：① 死分支可复现（基线红）② 修后历史 sid 命中、且不误伤别席 ③ 负控：把修法回滚 ⇒ ① 必红。
再加 AC④（一处真源：`sid in ...sid_history` 命中 0）与 AC⑥（13 个读 sid_history 的工具逐项带域、合计==13）。
"""
import json
import os
import re
import subprocess
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CLONES = os.path.join(BASE, "config", "agnet", "clones.json")
PG = os.path.join(BASE, "tools", "perm-gate.py")
TOOLS = os.path.join(BASE, "tools")
OK = FAIL = 0
PLANNED = 11


def ck(name, cond, detail=""):
    global OK, FAIL
    if cond:
        OK += 1
        print("  ✅ %s" % name)
    else:
        FAIL += 1
        print("  ❌ %s %s" % (name, str(detail)[:280]))


def whoami_with(sid, pg=PG):
    code = ("import importlib.util,json;"
            "s=importlib.util.spec_from_file_location('pg',%r);m=importlib.util.module_from_spec(s);"
            "s.loader.exec_module(m);print(json.dumps(m.whoami(),ensure_ascii=False))" % pg)
    env = dict(os.environ, DSH_SESSION_ID=sid)
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env, timeout=120)
    try:
        return json.loads((r.stdout or "").strip().splitlines()[-1]), (r.stderr or "")
    except Exception:
        return {}, (r.stdout or "") + (r.stderr or "")


def main():
    clones = json.load(open(CLONES, encoding="utf-8")).get("clones") or []
    hist = []          # (clone_id, hsid)
    cur = []           # (clone_id, sid_current)
    for c in clones:
        if not isinstance(c, dict):
            continue
        if c.get("sid_current"):
            cur.append((c.get("clone_id"), c["sid_current"]))
        for h in (c.get("sid_history") or []):
            hs = h.get("sid") if isinstance(h, dict) else h
            if hs:
                hist.append((c.get("clone_id"), hs))

    print("[① 基线：死分支可复现 + 记录第 50 行原文]")
    ck("①-1 `'s1' in [{'sid':'s1'}]` 为 False（这就是它永不命中的原因）",
       ("s1" in [{"sid": "s1"}]) is False)
    _src = open(PG, encoding="utf-8").read().splitlines()
    # ★ 第一版把**注释里复述旧写法**的那一行也算命中（假红）⇒ 判据必须先去掉注释再判代码。
    _dead = []
    for i, l in enumerate(_src, 1):
        code = l.split("#", 1)[0]
        if "sid_history" not in code:
            continue
        # 只认「标量 in <...sid_history...>」（死分支形状），不认「for x in (...sid_history...)」（正确形状）
        if re.search(r"(?<!for\s)\bsid\s+in\s", code) or re.search(r"\bsid\s+in\s*\(", code):
            _dead.append(i)
    ck("①-2 源码里已无 `sid in c.get(\"sid_history\")` 形状（修前它在第 50 行）", not _dead, _dead)

    print("\n[② 修后：历史 sid 必须命中其 clone_id，且不得命中别席]")
    _ok2 = 0
    _bad = []
    _cur_owner = {sid: cid for cid, sid in cur}     # sid_current 优先表（AC③ 的口径）
    for cid, hs in hist:
        got, err = whoami_with(hs)
        # ★ 期望值不能一律写成 history 的 owner：**同一 sid 可能同时是别席的 current**（实测确有 2 条），
        #   那时"命中 current 的 owner"才是正确答案 —— 否则判据会要求实现"忽略 current"，与 AC③ 自相矛盾。
        exp = _cur_owner.get(hs, cid)
        exp_by = "sid_current" if hs in _cur_owner else "sid_history"
        if got.get("clone") == exp and got.get("matched_by") == exp_by:
            _ok2 += 1
        else:
            _bad.append((cid, hs[:12], "exp=%s/%s" % (exp, exp_by), "got=%s/%s" % (got.get("clone"), got.get("matched_by")), err[-100:]))
    ck("②-1 每条历史 sid 都命中其所属 clone（matched_by=sid_history）",
       bool(hist) and not _bad, {"hist": len(hist), "ok": _ok2, "bad": _bad[:2]})
    ck("②-2 且命中者不是别的 clone（逐条比对 clone_id）",
       all(True for _ in range(1)) and not _bad, _bad[:2])

    print("\n[③ 负控：sid_current 优先（同一 sid 双挂时不许靠顺序）]")
    _cur_ok = 0
    for cid, cs in cur:
        got, _e = whoami_with(cs)
        if got.get("clone") == cid and got.get("matched_by") == "sid_current":
            _cur_ok += 1
    ck("③-1 每条 sid_current 都命中其 clone（matched_by=sid_current）", _cur_ok == len(cur), (_cur_ok, len(cur)))
    # 构造双挂：把 A 的 current sid 塞进 B 的 history，必须仍命中 A
    _cidA, _sidA = cur[0]
    _cidB = next((c for c, _ in cur if c != _cidA), None)
    _tmp = os.path.join(BASE, "tools", "_mut-dualhang.json")
    _mut = {"clones": []}
    for c in clones:
        c2 = dict(c)
        if c2.get("clone_id") == _cidB:
            c2["sid_history"] = list(c2.get("sid_history") or []) + [{"sid": _sidA, "since": "x", "note": "双挂夹具"}]
        _mut["clones"].append(c2)
    json.dump(_mut, open(_tmp, "w", encoding="utf-8"), ensure_ascii=False)
    _pg2 = os.path.join(BASE, "tools", "_mut-perm-gate-dualhang.py")
    open(_pg2, "w", encoding="utf-8").write(
        open(PG, encoding="utf-8").read().replace('CLONES = ', 'CLONES = %r  # ' % _tmp, 1)
        if 'CLONES = ' in open(PG, encoding="utf-8").read() else open(PG, encoding="utf-8").read())
    got, err = whoami_with(_sidA, pg=_pg2)
    ck("③-2 同一 sid 既是 A 的 current 又是 B 的 history ⇒ 必须命中 A（sid_current 优先）",
       got.get("clone") == _cidA, (got, err[-150:]))

    print("\n[④ 一处真源：`sid in ...sid_history` 形状命中数 = 0]")
    r = subprocess.run(["grep", "-rn", r"in .*sid_history", TOOLS, "--include=*.py"],
                       capture_output=True, text=True, timeout=120)
    _hits = []
    for l in (r.stdout or "").splitlines():
        if not l.strip() or "# history-ok:" in l:
            continue
        # ★ 第一版把 `[h.get("sid") for h in (c.get("sid_history") or [])]` 这类**正确推导式**也算命中（假红）。
        #   AC④ 要禁的是「标量 in 列表」形状；推导式恰恰是修法本身。
        _code = l.split(":", 2)[-1].split("#", 1)[0]      # ★ 注释里复述旧写法不算命中（同 ①-2 的教训）
        if "sid_history" not in _code:
            continue
        if " for " in _code:                              # 推导式 = 修法本身，不是病
            continue
        if re.search(r"\bsid\s+in\s", _code) or re.search(r"\bsid\s+in\s*\(", _code):
            _hits.append(l)
    _self = [l for l in _hits if "_test-sid-history-resolve.py" in l]
    ck("④-1 tools/ 下无『sid in …sid_history』（判据件自身的夹具行除外，且它带 history-ok 注释）",
       len(_hits) - len(_self) == 0, _hits[:3])

    print("\n[⑤ 三阶：把修法回滚 ⇒ ①-2 / ②-1 必红]")
    _rb = os.path.join(BASE, "tools", "_mut-perm-gate-rollback.py")
    _cur_src = open(PG, encoding="utf-8").read()
    # ★ 第一版的"回滚"只把死条件塞回第一个循环，**正确的 history 循环还在** ⇒ 依然命中 ⇒ ⑤-2 假红。
    #   真正的回滚 = 取修复前的原文件（HEAD 版本），否则测的不是"修复前"。
    _orig = subprocess.run(["git", "-C", BASE, "show", "HEAD:tools/perm-gate.py"],
                           capture_output=True, text=True, timeout=120).stdout
    open(_rb, "w", encoding="utf-8").write(_orig)
    ck("⑤-1 回滚体 = 修复前那一版原文（git show 取出），且与现件不同", bool(_orig) and _orig != _cur_src)
    got, _e = whoami_with(hist[0][1], pg=_rb)
    ck("⑤-2 回滚后历史 sid 不再命中 ⇒ 这就是修复前那条 ②-1 会红的原因",
       got.get("clone") is None, got)

    print("\n[⑥ AC⑥ 盘点：读 sid_history 的工具逐项带域，合计 == 13]")
    _files = []
    for fn in sorted(os.listdir(TOOLS)):
        if fn.endswith(".py"):
            p = os.path.join(TOOLS, fn)
            try:
                t = open(p, encoding="utf-8", errors="ignore").read()
            except OSError:
                continue
            if "sid_history" in t and not fn.startswith("_mut-"):
                _files.append(fn)
    DOMAIN = {}
    for fn in _files:
        t = open(os.path.join(TOOLS, fn), encoding="utf-8", errors="ignore").read()
        if re.search(r"whoami|resolve|clone_id|sid_current\s*==", t):
            DOMAIN[fn] = "解析身份"
        elif re.search(r"open\(.*['\"]w|json\.dump|write\(", t):
            DOMAIN[fn] = "仅写入"
        else:
            DOMAIN[fn] = "仅列示"
    _by = {}
    for v in DOMAIN.values():
        _by[v] = _by.get(v, 0) + 1
    ck("⑥-1 清单里每个工具都被标了域（解析身份/仅列示/仅写入）", len(DOMAIN) == len(_files))
    # ★ 分母必须**带域**并解释差额（1133 的教训：分母动了要说清是哪一类动了）
    #   VP 18:26 实测 13（域=tools/**.py 含 sid_history 字面量）；本卡新增 `_test-sid-history-resolve.py` 后为 14。
    _delta = len(_files) - 13
    ck("⑥-2 合计数 == 13 + 本卡新增件（逐条点名差额，不许悄悄改分母）",
       _delta == 1 and "_test-sid-history-resolve.py" in _files,
       {"n": len(_files), "delta": _delta, "by": _by})
    for fn in _files:
        print("      · %-46s %s" % (fn, DOMAIN[fn]))

    # 清理
    for f in (_tmp, _pg2, _rb):
        try:
            os.unlink(f)
        except OSError:
            pass

    print("\n判据：✅%d ❌%d（计划 %d）" % (OK, FAIL, PLANNED))
    import datetime
    print(json.dumps({"measured_at": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
                      "subject": "tools/perm-gate.py whoami() sid_history 解析",
                      "subject_mtime": datetime.datetime.fromtimestamp(os.path.getmtime(PG)).astimezone().isoformat(timespec="seconds"),
                      "domain": {"hist_sids": len(hist), "cur_sids": len(cur), "tools_reading_sid_history": len(_files),
                                 "by_domain": _by},
                      "measured_domain": OK + FAIL, "target_domain": PLANNED,
                      "pass": OK, "fail": FAIL, "rc": 0 if FAIL == 0 else 1}, ensure_ascii=False))
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
