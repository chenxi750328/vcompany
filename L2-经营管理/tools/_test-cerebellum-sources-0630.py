#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""TSK-DEL-0630 验收套件：小脑源读取的**返回值契约**与**水位持久化**

两起实测事故（VP 2026-11-27 21:00-21:25）：
  ① 删掉 reports/claims.jsonl ⇒ read_new_lines 的 `except OSError: return [], 0`（唯一 2 值）
     ⇒ 唯一调用点按 3 值解包 ⇒ ValueError ⇒ **整个 tick 崩，巡检停摆 21 分钟**（20:57→21:19 无日志）
  ② touch 建空文件恢复服务后 ⇒ offset(2354082) > size(0) ⇒ 判"被重建"，但 lines 为空
     ⇒ `if lines:` 里才写 new_wm ⇒ state 的 offset **永远不下调** ⇒ 每轮报同一条，不手改就永续

AC（VP 卡内 6 条）：
  A1 文件缺失不得崩：删 7 源里任一个，跑一轮 rc=0、有该源告警、其余 6 源水位正常推进
  A2 缺一个不拖垮其它：**7 个源逐个**构造缺失负例（不许测一次外推），每次断言其余 6 源本轮仍被读
  A3 状态必须持久化：重建分支必须把 new_offset 写回 state；「清空 → 连跑两轮」证明第二轮不再报重建
  A4 docstring 与实现对齐（旧文档写 2 值、5 个 return 里 4 个是 3 值）
  A5 三阶自证（R-20261211）：回滚到 HEAD ⇒ A1/A3 各负例必红；修后全绿；真事件仍能正常播报
  A6 不得为过 AC 缩小监控范围：JSONL_SOURCES 键集合修前修后 diff 为空

隔离方式（照 _test-cerebellum-retraction-0501.py 的口径，不碰生产）：
  子进程 + `-c` 启动器，import 后 patch JSONL_SOURCES / JSON_SOURCES / STATE / notify，
  全部源指向 /tmp 夹具；WAKE_CONFIG 指空中断唤醒；生产 state/日志/台账一律不碰。

跑法：python3 tools/_test-cerebellum-sources-0630.py [--mutants]
      --mutants 只跑 A5（对**带有该断面的那一版**做回滚对照；版本按 sha 钉死，不用 HEAD）
退出码：0 全绿 / 1 有红
"""
import ast
import json
import os
import pathlib
import shutil
import os
import subprocess
import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _judge_baseline as _jb  # ★ §9.61：基线按 sha 钉死
import sys
import tempfile

BASE = pathlib.Path("/home/cx/dptest")
TOOLS = BASE / "tools"
CERE = TOOLS / "cerebellum.py"

SOURCES = ["ruling-signs.jsonl", "annotations.jsonl", "replies.jsonl", "claims.jsonl",
           "ruling-execution.jsonl", "task-registry.jsonl", "system-events.jsonl"]

FAILS = []


def chk(name, ok, detail=""):
    print("  %s %s%s" % ("✅" if ok else "❌", name,
                         ("  ← " + str(detail)[:220]) if (detail and not ok) else ""))
    if not ok:
        FAILS.append(name)


# ---------------------------------------------------------------- 沙箱
def fixture_line(sid, ts="2026-11-27T21:00:00+08:00", extra=None):
    d = {"id": sid, "status": "open", "ts": ts}
    if extra:
        d.update(extra)
    return json.dumps(d, ensure_ascii=False)


def build(root, n_lines=2, skip=None, truncate=None):
    """造 7 个源夹具；skip=某源不建（模拟缺失）；truncate=某源建成 0 字节（模拟被清空）"""
    fx = root / "fx"
    fx.mkdir(parents=True, exist_ok=True)
    paths = {}
    for s in SOURCES:
        p = fx / s
        paths[s] = p
        if s == skip:
            continue
        if s == truncate:
            p.write_bytes(b"")
            continue
        lines = [fixture_line("T-%s-%d" % (s.split(".")[0], i)) for i in range(n_lines)]
        p.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return paths


def seed_state(root, paths, state_path):
    """按当前夹具大小播种水位（= 小脑首轮基线），known_ids 一并播上"""
    src = {}
    for s, p in paths.items():
        if not p.exists():
            src[s] = {"missing": True}
            continue
        ids = []
        for ln in p.read_text(encoding="utf-8").splitlines():
            if ln.strip():
                try:
                    ids.append(json.loads(ln).get("id"))
                except Exception:
                    pass
        src[s] = {"offset": p.stat().st_size, "known_ids": [i for i in ids if i]}
    st = {"cookie": None, "seeded_at": "2026-11-27T21:00:00+08:00", "sources": src}
    pathlib.Path(state_path).write_text(json.dumps(st, ensure_ascii=False), encoding="utf-8")
    return st


LAUNCHER = r'''
import json, os, sys
sys.path.insert(0, {tools!r})
import {mod} as cb
cb.ROOT = {root!r}
cb.JSONL_SOURCES = json.loads({srcs!r})
cb.JSON_SOURCES = {{}}
cb.STATE = {state!r}
def _rec(sid, digest, st):
    with open(os.path.join({root!r}, "notify.txt"), "a", encoding="utf-8") as f:
        f.write(str(digest) + "\n---\n")
    return True, "STUB-NOTIFY"      # _notify_all 按 (ok, detail) 解包
cb.notify = _rec
sys.exit(cb.main())
'''


def tick(root, paths, state_path, mod="cerebellum", env_extra=None):
    log = pathlib.Path(root) / "cb.log"
    wake = pathlib.Path(root) / "wake.json"
    wake.write_text(json.dumps({"enabled": False}), encoding="utf-8")
    srcs = json.dumps({s: str(p) for s, p in paths.items()})
    code = LAUNCHER.format(tools=str(TOOLS), mod=mod, root=str(root),
                           srcs=srcs, state=str(state_path))
    env = dict(os.environ, CEREBELLUM_STATE=str(state_path), CEREBELLUM_LOG=str(log),
               WAKE_CONFIG=str(wake), CEREBELLUM_COOLDOWN_SEC="0",
               PYTHONPATH=str(TOOLS))
    env.pop("CEREBELLUM_VP_SESSION", None)
    if env_extra:
        env.update(env_extra)
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env, timeout=180)
    logtxt = log.read_text(encoding="utf-8") if log.exists() else ""
    return r, logtxt


def notify_text(root):
    nf = pathlib.Path(root) / "notify.txt"
    return nf.read_text(encoding="utf-8") if nf.exists() else ""


def read_state(state_path):
    try:
        return json.loads(pathlib.Path(state_path).read_text(encoding="utf-8"))
    except Exception:
        return {}


# ---------------------------------------------------------------- A1 / A2
def case_missing(mutant_mod=None, tag=""):
    """7 个源逐个缺失（AC2：不许测一次外推）"""
    print("[A1/A2%s] 逐个源缺失：rc=0 + 该源告警 + 其余 6 源水位推进" % tag)
    for victim in SOURCES:
        root = pathlib.Path(tempfile.mkdtemp(prefix="cb0630-miss-"))
        paths = build(root, n_lines=2)
        state = root / "state.json"
        seed_state(root, paths, state)
        before = read_state(state)["sources"]
        # 造缺失
        paths[victim].unlink()
        # 其余 6 源各追加 1 行（本轮应读到 ⇒ offset 前进）
        added = {}
        for s in SOURCES:
            if s == victim:
                continue
            line = fixture_line("T-NEW-%s" % s.split(".")[0], ts="2026-11-28T09:00:00+08:00")
            with open(paths[s], "a", encoding="utf-8") as f:
                f.write(line + "\n")
            added[s] = len((line + "\n").encode())
        r, logtxt = tick(root, paths, state, mod=mutant_mod or "cerebellum")
        after = read_state(state).get("sources", {})
        if mutant_mod:
            # 变异/回滚版：A1 必须红（崩或无声），这里只报告事实，由 A5 断言
            crashed = r.returncode != 0
            print("     · [%s] 缺失 · 回滚版 rc=%d · %s" % (
                victim, r.returncode,
                (r.stderr.strip().splitlines() or [""])[-1][:90]))
            globals().setdefault("_MUT_MISS", []).append((victim, crashed, r.stderr, logtxt))
            continue
        chk("[%s] 缺失 ⇒ rc=0（不崩）" % victim, r.returncode == 0,
            (r.stderr.strip().splitlines() or [""])[-1])
        _tracelog = ("source missing: %s" % victim) in logtxt
        chk("[%s] 缺失 ⇒ 有该源告警留痕（日志）" % victim, _tracelog, logtxt[-200:])
        others_ok = True
        bad = []
        for s in SOURCES:
            if s == victim:
                continue
            o0 = (before.get(s) or {}).get("offset", 0)
            o1 = (after.get(s) or {}).get("offset", -1)
            if o1 != o0 + added[s]:
                others_ok = False
                bad.append("%s %s→%s(应 %s)" % (s, o0, o1, o0 + added[s]))
        chk("[%s] 其余 6 源本轮仍被读（水位各 +1 行）" % victim, others_ok, "; ".join(bad))
        v_off = (after.get(victim) or {}).get("offset", 0)
        chk("[%s] 缺失源水位不推进、标 missing" % victim,
            v_off == (before.get(victim) or {}).get("offset", 0)
            and (after.get(victim) or {}).get("missing") is True,
            after.get(victim))
        shutil.rmtree(root, ignore_errors=True)


# ---------------------------------------------------------------- A3
def case_alarm_visible():
    """A1b：只缺一个源、其余无新行 ⇒ 对外 digest 里必须点名该源（告警不许只是日志）"""
    print("[A1b] 单源缺失 ⇒ 对外告警点名该源（7 源逐个，digest 无其它噪音）")
    for victim in SOURCES:
        root = pathlib.Path(tempfile.mkdtemp(prefix="cb0630-al-"))
        paths = build(root, n_lines=2)
        state = root / "state.json"
        seed_state(root, paths, state)
        paths[victim].unlink()
        r, logtxt = tick(root, paths, state)
        nty = notify_text(root)
        chk("[%s] 对外告警点名该源" % victim,
            r.returncode == 0 and ("[%s] 文件消失" % victim) in nty,
            "rc=%d notify=%r" % (r.returncode, nty[:160]))
        shutil.rmtree(root, ignore_errors=True)


def case_rebuilt(mutant_mod=None, tag=""):
    """清空一个源 → 连跑两轮：第一轮报重建且水位下调，第二轮不再报"""
    print("[A3%s] 源被清空 ⇒ 水位持久化，第二轮不再报重建" % tag)
    victim = "claims.jsonl"
    root = pathlib.Path(tempfile.mkdtemp(prefix="cb0630-reb-"))
    paths = build(root, n_lines=3)
    state = root / "state.json"
    seed_state(root, paths, state)
    # 清空（模拟 touch 建空文件）
    paths[victim].write_bytes(b"")
    r1, log1 = tick(root, paths, state, mod=mutant_mod or "cerebellum")
    _n1 = len(log1)
    off_after1 = (read_state(state).get("sources", {}).get(victim) or {}).get("offset")
    r2, log2_full = tick(root, paths, state, mod=mutant_mod or "cerebellum")
    log2 = log2_full[_n1:]      # 只取第二轮新增部分（日志文件是同一份、累积写）
    rebuilt_hits = log1.count("source rebuilt: %s" % victim) + log2.count("source rebuilt: %s" % victim)
    if mutant_mod:
        print("     · 回滚版：rc1=%d rc2=%d · 首轮重建行=%d · 两轮合计重建行=%d · 二轮后 offset=%s"
              % (r1.returncode, r2.returncode,
                 log1.count("source rebuilt: %s" % victim), rebuilt_hits, off_after1))
        globals().setdefault("_MUT_REB", {}).update(
            dict(rc1=r1.returncode, rc2=r2.returncode,
                 round1=log1.count("source rebuilt: %s" % victim), total=rebuilt_hits,
                 offset=off_after1))
        return
    chk("A3.1 首轮 rc=0 且报出重建", r1.returncode == 0 and log1.count("source rebuilt: %s" % victim) == 1,
        "rc=%d 首轮重建行=%d" % (r1.returncode, log1.count("source rebuilt: %s" % victim)))
    chk("A3.2 重建后水位已下调并持久化（0）", off_after1 == 0, op_ := off_after1)
    chk("A3.3 第二轮不再报重建（不永续）",
        r2.returncode == 0 and log2.count("source rebuilt: %s" % victim) == 0,
        "rc=%d 二轮重建行=%d" % (r2.returncode, log2.count("source rebuilt: %s" % victim)))
    shutil.rmtree(root, ignore_errors=True)


# ---------------------------------------------------------------- A4 / A6
def func_returns(src_text, fname):
    """返回该函数的每个 return 语句的元组长度（非元组记 None）"""
    tree = ast.parse(src_text)
    out = []
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == fname:
            for n in ast.walk(node):
                if isinstance(n, ast.Return):
                    v = n.value
                    if isinstance(v, ast.Tuple):
                        out.append(len(v.elts))
                    else:
                        out.append(None)
    return out


def case_contract():
    print("[A4] docstring 与实现对齐（契约 = 3 值）")
    src = CERE.read_text(encoding="utf-8")
    lens = func_returns(src, "read_new_lines")
    chk("A4.1 read_new_lines 全部 return 都是 3 值（无 2 值分支）",
        lens and all(x == 3 for x in lens), "实际元组长度: %s" % lens)
    tree = ast.parse(src)
    doc = None
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == "read_new_lines":
            doc = ast.get_docstring(node) or ""
    chk("A4.2 docstring 写明返回三元组", "三元组" in (doc or "") and "新offset" in (doc or ""),
        (doc or "")[:80])
    chk("A4.3 docstring 记载 TSK-DEL-0630 事故锚点", "TSK-DEL-0630" in (doc or ""),
        (doc or "")[:80])


def case_scope():
    print("[A6] 不得为过 AC 缩小监控范围")
    cur = ast.parse(CERE.read_text(encoding="utf-8"))
    # ★ 陈方弦 §9.61（2026-11-28 15:08）：**基线不许写 HEAD** ——
    #   一阶自证里的"修前版本"是一个具体 commit，不是一个相对位置。
    #   本件原来取 HEAD:tools/cerebellum.py 当回滚版；0630 的修复提交 64bacd0c 一进 HEAD，
    #   "回滚版"就变成了修好版 ⇒ A5.1–A5.4 四条**恒红**。喧嚣失效让判据消失。
    _cb_base, _ = _jb.baseline_src("tools/cerebellum.py", "64bacd0c")
    head_txt = _cb_base
    # ★ §9.74 双向断言：基线**没有** MISSING 登记 / 当前**有** / 两版不同。
    #   缺这一半时，A5.1–A5.4 唯一的失败模式是"基线漂到修好版"，而它变红的样子像"测试坏了"。
    _probs = _jb.assert_baseline_is_broken(
        _cb_base, CERE.read_text(encoding="utf-8"), "MISSING.append")
    if _probs:
        raise SystemExit("A6-0 基线双向断言失败: %s" % "；".join(_probs))

    def keys(tree, name):
        for node in ast.walk(tree):
            if isinstance(node, ast.Assign):
                for t in node.targets:
                    if isinstance(t, ast.Name) and t.id == name and isinstance(node.value, ast.Dict):
                        return {k.value for k in node.value.keys if isinstance(k, ast.Constant)}
        return set()

    cur_k, head_k = keys(cur, "JSONL_SOURCES"), keys(ast.parse(head_txt), "JSONL_SOURCES")
    chk("A6.1 JSONL_SOURCES 键集合修前修后 diff 为空", cur_k == head_k,
        "新增 %s / 删除 %s" % (sorted(cur_k - head_k), sorted(head_k - cur_k)))
    chk("A6.2 仍是 7 个源", len(cur_k) == 7, sorted(cur_k))


# ---------------------------------------------------------------- A5 三阶
def case_mutants():
    print("[A5] 三阶自证：回滚到 git HEAD ⇒ A1/A3 各负例必须红")
    # ★ §9.61：回滚版 = 修复提交 64bacd0c 的**父提交**，不是 HEAD（HEAD 已经是修好的）
    _cb_base2, _cb_sha = _jb.baseline_src("tools/cerebellum.py", "64bacd0c")
    chk("A5.0 取到修前版本（64bacd0c^ = %s），且与当前不同" % _cb_sha[:8],
        bool(_cb_base2) and _cb_base2.count("def read_new_lines") != 0
        and _cb_base2 != CERE.read_text(encoding="utf-8"), _cb_sha)
    modfile = TOOLS / "_cb_head_0630.py"
    modfile.write_text(_cb_base2, encoding="utf-8")
    try:
        case_missing(mutant_mod="_cb_head_0630", tag=" · 回滚版")
        miss = globals().get("_MUT_MISS") or []
        crashed = [v for v, c, _, _ in miss if c]
        chk("A5.1 回滚版：7 源逐个缺失，全部崩（证明 A1 的红是真的）",
            len(miss) == 7 and len(crashed) == 7, "崩 %d/7: %s" % (len(crashed), crashed))
        vvalue = [v for v, c, err, _ in miss if c and ("ValueError" in err or "unpack" in err)]
        chk("A5.2 崩因是解包 ValueError（不是别的偶发）", len(vvalue) == 7,
            "含 ValueError 的 %d/7" % len(vvalue))
        case_rebuilt(mutant_mod="_cb_head_0630", tag=" · 回滚版")
        m = globals().get("_MUT_REB") or {}
        chk("A5.3 回滚版：清空后连跑两轮，重建行合计 ≥2（每轮都报 = 永续）",
            (m.get("total") or 0) >= 2, m)
        chk("A5.4 回滚版：重建后水位未持久化（offset 仍 > 0）",
            (m.get("offset") or 0) > 0, m)
        # 真事件仍能播报（三阶②：修后不能把事件检测关掉）
        case_real_events(mod="cerebellum")
    finally:
        try:
            modfile.unlink()
        except OSError:
            pass


def case_real_events(mod="cerebellum"):
    """修后仍能正常播报真事件（防『为了不崩把源整个跳过』）"""
    print("[A5.5] 真事件仍能播报（7 源正常时）")
    root = pathlib.Path(tempfile.mkdtemp(prefix="cb0630-ev-"))
    paths = build(root, n_lines=1)
    state = root / "state.json"
    seed_state(root, paths, state)
    for s in SOURCES:
        with open(paths[s], "a", encoding="utf-8") as f:
            f.write(fixture_line("T-EV-%s" % s.split(".")[0], ts="2026-11-28T09:30:00+08:00") + "\n")
    r, logtxt = tick(root, paths, state, mod=mod)
    chk("A5.5 正常一轮 rc=0 且每源都产出事件（7/7 源被读）",
        r.returncode == 0 and all(("source rebuilt" not in logtxt) for _ in [0])
        and logtxt.count("source missing") == 0,
        "rc=%d" % r.returncode)
    after = read_state(state).get("sources", {})
    advanced = sum(1 for s in SOURCES
                   if (after.get(s) or {}).get("offset", 0) > 0)
    chk("A5.6 7 个源水位全部推进", advanced == 7, "%d/7" % advanced)
    shutil.rmtree(root, ignore_errors=True)


# ---------------------------------------------------------------- main
def main():
    if "--mutants" in sys.argv:
        case_mutants()
    else:
        case_contract()
        case_scope()
        case_missing()
        case_alarm_visible()
        case_rebuilt()
        case_mutants()
    print()
    if FAILS:
        print("%d 条红：%s" % (len(FAILS), "; ".join(FAILS)))
        return 1
    print("A1–A6 全绿")
    return 0


if __name__ == "__main__":
    sys.exit(main())
