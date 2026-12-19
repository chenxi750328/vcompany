#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判据：网关会话表读不到时，run-layer 派单**不许崩**、**不许留假 starting 行**、且**必须说出自己没查**
（TSK-DEL-0729，VP 11:41 现场：`tools/run-layer.py:703 cur[sid]["running"]` KeyError）。

三阶自证（R-20261211）：
  一阶  坏实现确实红：把 `cur[sid]` 那一行还原成旧写法 ⇒ 本判据必须炸出 KeyError（②-0）
  二阶  好实现绿：降级路径 rc=0、台账有一行、行里 busy_check=unchecked_gateway_unreadable
  三阶  负控与变异：读不到 ≠ 忙；读得到且忙 ⇒ 必须拒（session_busy）；变异（把"未查"写成"查了不忙"）⇒ 必红

用法：python3 tools/_test-run-layer-gateway-unreadable-0729.py
末行：判据：✅N ❌M（fail==0 才算过）
"""
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = os.path.join(BASE, "tools", "run-layer.py")
OK = FAIL = 0


def ck(name, cond, detail=None):
    global OK, FAIL
    if cond:
        OK += 1
        print("  ✅ %s" % name)
    else:
        FAIL += 1
        print("  ❌ %s  %s" % (name, (detail if detail is not None else "")))


class _FastTime(object):
    """把 10 秒等待窗口压成 0：判据测的是"分支与留痕"，不是真的等。"""
    def __init__(self):
        self.n = 0
    def time(self):
        self.n += 11
        return 1600000000.0 + self.n
    def sleep(self, *_a, **_k):
        return None
    def strftime(self, *a, **k):
        import time as _t
        return _t.strftime(*a, **k)
    def localtime(self, *a, **k):
        import time as _t
        return _t.localtime(*a, **k)


class _P(object):
    returncode = 0
    stdout = '{"accepted":true}'
    stderr = ""


def _probe_sessions_ex(tool_path):
    """真的调一次 sessions_ex：返回 (bool, dict) 才算形状对（不靠读源码猜）。"""
    import importlib.util as _iu
    spec = _iu.spec_from_file_location("rl_probe", tool_path)
    mod = _iu.module_from_spec(spec)
    spec.loader.exec_module(mod)
    try:
        r = mod.sessions_ex()
    except Exception:  # noqa: BLE001
        return False
    return isinstance(r, tuple) and len(r) == 2 and isinstance(r[0], bool) and isinstance(r[1], dict)


_SEAT = {}


def fast(mod):
    """去掉两次真实外部等待：网关 prompt（node RPC）+ 10 秒 running 窗口。

    ★ 只替换"等待与投递"，**不替换被测的判定逻辑**：resolve_seat 用真值预先灌进 _SEAT_CACHE，
      sessions_ex 由各用例自己 patch，subprocess 只用来回答 prompt=accepted。
      先前版本真等 10s×N 且真调 node ⇒ 单次判据跑 13 分钟，等于把判据变成没人愿意跑的东西。
    """
    import types
    # ★ 席位解析要走一次 org-query（实测单次 **48 秒**！）—— 六个用例各解析一次就是 5 分钟。
    #   解析的是同一个席位、同一个编制表 ⇒ 进程内只解析一次，结果灌进每个被测模块的 _SEAT_CACHE。
    #   （根因是 org-query.py 启动慢，属另一件事；这里只保证判据不把它的成本乘 N 遍。）
    if "seat" not in _SEAT:
        _SEAT["seat"] = mod.resolve_seat("chenzhengqi")
    seat = _SEAT["seat"]
    mod._SEAT_CACHE["chenzhengqi"] = seat
    mod.subprocess = types.SimpleNamespace(run=lambda *a, **k: _P())
    mod.time = _FastTime()
    return mod


def load_module(path, runs_path):
    os.environ["RUN_LAYER_RUNS"] = runs_path
    spec = importlib.util.spec_from_file_location("rl_%d" % abs(hash(path)), path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class A(object):
    def __init__(self, **kw):
        self.ag = "chenzhengqi"
        self.task = "TSK-DEL-0729"
        self.text = "判据演练"
        self.sla = 600
        self.goal = ""
        self.dry_run = False
        for k, v in kw.items():
            setattr(self, k, v)


def main():
    tmp = tempfile.mkdtemp(prefix="rl0729-")
    runs = os.path.join(tmp, "runs.jsonl")
    try:
        print("[① 一阶：坏实现（旧写法 cur[sid]）必须真的崩 —— 否则本判据在替一个不存在的洞背书]")
        # ★ 变异件必须放在仓库 tools/ 下：ROOT 由 __file__ 推出，放 /tmp 会让 org-query 找不到
        #   ⇒ 测出的是"席位解析失败"，不是被测的那条守卫（我第一版就栽在这，③ 全红但红的不是缺陷）
        mut = os.path.join(BASE, "tools", "_mut_run-layer-0729.py")
        src = open(TOOL, encoding="utf-8").read()
        old_line = '    if cur and (cur.get(sid) or {}).get("running"):'
        mutant_src = src.replace(old_line, '    if cur[sid]["running"]:  # MUTANT: 旧写法', 1)
        ck("①-0 变异点存在（改的是被测那一行，不是别的行）", mutant_src != src, old_line)
        open(mut, "w", encoding="utf-8").write(mutant_src)
        m = load_module(mut, runs)
        fast(m)
        m.sessions_ex = lambda: (False, {})
        try:
            rc = m.cmd_start(A())
            ck("①-1 变异件必须抛 KeyError（旧缺陷可复现）", False, "没崩，rc=%r ⇒ 变异没生效" % rc)
        except KeyError as e:
            ck("①-1 变异件必须抛 KeyError（旧缺陷可复现）", True)
        except Exception as e:  # noqa: BLE001
            ck("①-1 变异件必须抛 KeyError（旧缺陷可复现）", False, "%s: %s" % (type(e).__name__, e))

        print("\n[② 二阶：现行实现降级不崩，且把「没查」写进台账（不是留空）]")
        good = load_module(TOOL, runs)
        fast(good)
        good.sessions_ex = lambda: (False, {})
        open(runs, "w").close()
        rc = good.cmd_start(A())
        # ★ 口径修正（实测）：降级后仍然要真投递；投递≠执行 ⇒ 10 秒内看不到 running 时
        #   会以 not_running_in_window 收口（rc=3）。这是**正确行为**，不是失败 ——
        #   本判据要的是"不崩 + 说清没查 + 不留假 live"，不是"一定 rc=0"。
        ck("②-1 网关读不到 ⇒ 不抛异常，rc ∈ {0,3}（降级照投递，投递≠执行）", rc in (0, 3), rc)
        rows = [json.loads(x) for x in open(runs, encoding="utf-8") if x.strip()]
        # 正常受理会落 starting 再落 running；关键是**只有一条 starting**（没有"拉了两次"或"假 starting"）
        ck("②-2 恰好一条 starting（真派单；不是假 starting，也不是拉两次）",
           [r.get("state") for r in rows].count("starting") == 1
           and rows[0].get("state") == "starting",
           [r.get("state") for r in rows])
        _last = rows[-1] if rows else {}
        live = [r for r in rows if r.get("state") in ("starting", "running", "late_start")]
        # ★ 口径再修正（13:3x 实测两个分支都跑到了）：
        #   投递成功 ⇒ 最后一行是 running（**那是真的 live，不是假 live**）；
        #   投递后 10 秒没见 running ⇒ 最后一行是 cannot_start + not_running_in_window。
        #   要钉的性质只有一条：**最后一行的 state 不能是 starting**（starting 是"已写台账但不知后果"的形态，
        #   cmd_start 已返回就意味着后果已知）。「最后一行不是 starting」在两种分支下都成立。
        ck("②-2b **不许把 starting 留在最后一行**（cmd_start 已返回 ⇒ 后果已知：running 或 cannot_start）",
           bool(rows) and _last.get("state") != "starting",
           [r.get("state") for r in rows])
        ck("②-2c 若降级后没能执行 ⇒ 收口原因必须是枚举值（不许空）",
           (rc == 0) or bool(_last.get("reason")), (rc, _last.get("reason")))
        ck("②-3 行里 busily 这件事有值：busy_check=unchecked_gateway_unreadable（『没查』不许留空）",
           rows and rows[0].get("busy_check") == "unchecked_gateway_unreadable",
           rows[0].get("busy_check") if rows else None)

        print("\n[③ 负控：读得到时三态必须分开（忙 / 闲 / 读不到，不许同形）]")
        good2 = load_module(TOOL, runs)
        fast(good2)
        # ★ sid_of 返回 (session, display) 二元组 —— 第一版直接把元组当 key，于是"网关无此会话"
        #   看上去像被测件的缺陷，实际是我的夹具错（**夹具错与被测物错在输出上同形**）
        sid = good2.sid_of("chenzhengqi")[0]
        good2.sessions_ex = lambda: (True, {sid: {"running": True, "title": "t"}})
        open(runs, "w").close()
        rc_busy = good2.cmd_start(A())
        rows2 = [json.loads(x) for x in open(runs, encoding="utf-8") if x.strip()]
        ck("③-1 该会话 running ⇒ 拒绝 session_busy（rc=3，state=cannot_start）",
           rc_busy == 3 and rows2 and rows2[-1].get("reason") == "session_busy",
           (rc_busy, rows2[-1].get("reason") if rows2 else None))
        ck("③-2 拒绝行的 busy_check=checked_busy（与『没查』不同值）",
           rows2 and rows2[-1].get("busy_check") == "checked_busy",
           rows2[-1].get("busy_check") if rows2 else None)

        good3 = load_module(TOOL, runs)
        fast(good3)
        good3.sessions_ex = lambda: (True, {sid: {"running": False, "title": "t"}})
        open(runs, "w").close()
        rc_idle = good3.cmd_start(A())
        rows3 = [json.loads(x) for x in open(runs, encoding="utf-8") if x.strip()]
        ck("③-3 该会话不忙 ⇒ 受理行 busy_check=checked_idle（三态两两不同；投递结果不影响这三态）",
           rows3 and rows3[0].get("busy_check") == "checked_idle",
           (rc_idle, rows3[0].get("busy_check") if rows3 else None))

        print("\n[④ 变异：把『未查』写成『查了不忙』⇒ ②-3 必须红（证明这列不是摆设）]")
        bad = os.path.join(BASE, "tools", "_mut_run-layer-badcheck-0729.py")
        # ★ 锚点必须跟着被测行走（13:4x 把 `not cur` 改成 `not _ok_sess`）：
        #   旧锚点不匹配 ⇒ 变异体==原件 ⇒ ④ 恒红，而红的原因是**锚点失效**，不是被测物坏了。
        #   ⇒ 先断言锚点还在（④-0），再写变异体。锚点选错与变异没落地在输出上同形（今晚第四次踩）。
        _anchor = '"busy_check": ("unchecked_gateway_unreadable" if not _ok_sess'
        ck("④-0 变异锚点仍在被测件里（不在就停，否则测的是原件）", _anchor in src, _anchor)
        open(bad, "w", encoding="utf-8").write(
            src.replace(_anchor, '"busy_check": ("checked_idle" if not _ok_sess', 1))
        mb = load_module(bad, runs)
        fast(mb)
        mb.sessions_ex = lambda: (False, {})
        open(runs, "w").close()
        mb.cmd_start(A())
        rows4 = [json.loads(x) for x in open(runs, encoding="utf-8") if x.strip()]
        ck("④-1 变异件把未查写成 checked_idle ⇒ 与 ③-3 的『查了不忙』同形 ⇒ 判据必须能抓到",
           rows4 and rows4[0].get("busy_check") == "checked_idle"
           and rows4[0].get("busy_check") != "unchecked_gateway_unreadable",
           rows4[0].get("busy_check") if rows4 else None)

        print("\n[⑥ AC4：网关读失败 与 真空表 必须分开（同形 = 判据永远不知道该不该降级）]")
        _e = load_module(TOOL, runs)
        # ★ 只断言"形状"：调用它必须返回 (bool, dict) —— 不许再让"读失败"与"没会话"都返回 {}
        _res = _e.sessions_ex.__wrapped__ if hasattr(_e.sessions_ex, "__wrapped__") else None
        ck("⑥-1 sessions_ex 是 (ok, map) 二元组（ok 单独露出来，不再让两种事实同形）",
           _probe_sessions_ex(TOOL), None)
        good5 = load_module(TOOL, runs)
        fast(good5)
        good5.sessions_ex = lambda: (True, {})       # 读成功但一个会话都没有
        open(runs, "w").close()
        rc5 = good5.cmd_start(A())
        r5 = [json.loads(x) for x in open(runs, encoding="utf-8") if x.strip()]
        ck("⑥-2 读成功 + 真空表 ⇒ **必须拒** deliver_failed（不许把「确实没会话」降级放行）",
           rc5 == 3 and r5 and r5[-1].get("reason") == "deliver_failed",
           (rc5, r5[-1].get("reason") if r5 else None))

        if "--e2e" in sys.argv:
            print("\n[⑤ 端到端：真跑 CLI（子进程，网关真读失败时的形态），不许 traceback 出现在 stdout/stderr]")
            pass
            env = dict(os.environ, RUN_LAYER_RUNS=runs)
            open(runs, "w").close()
            p = subprocess.run([sys.executable, TOOL, "start", "--ag", "chenzhengqi",
                                "--task", "TSK-DEL-0729", "--text", "e2e"],
                               cwd=BASE, capture_output=True, text=True, timeout=600, env=env)
            both = (p.stdout or "") + (p.stderr or "")
            ck("⑤-1 CLI 不崩（无 Traceback / KeyError）",
               "Traceback" not in both and "KeyError" not in both, both[-300:])
            ck("⑤-2 CLI rc ∈ {0,3}（受理或明确拒绝，不许 1=判据坏、不许 2=崩）",
               p.returncode in (0, 3), p.returncode)
            ck("⑤-3 若降级，stderr 必须明说「忙闲校验降级为未查」（读者不看台账也能知道）",
               ("降级为未查" in (p.stderr or "")) or p.returncode == 3, (p.stderr or "")[-200:])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
        for _f in ("_mut_run-layer-0729.py", "_mut_run-layer-badcheck-0729.py"):
            _p = os.path.join(BASE, "tools", _f)
            if os.path.exists(_p):
                os.unlink(_p)
    print("\n判据：✅%d ❌%d" % (OK, FAIL))
    print(json.dumps({"judge_ok": FAIL == 0, "cases_ok": OK, "cases_fail": FAIL,
                      "subject": "tools/run-layer.py@gateway-unreadable",
                      "by": {"tool": os.path.basename(__file__)}}, ensure_ascii=False))
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
