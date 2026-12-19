#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""TSK-DEL-0674 判据件：队列路径指错 ⇒ fail-closed 契约码 rc=22，不得抛 traceback。

来处：陈方弦 2026-11-28T13:35 独立复现 —— STAGE_QUEUE 指向目录 ⇒ `rc=1 + IsADirectoryError`。
非契约码（0/10/20/22 都不是）⇒ 调用方按契约码分档时只能读成"未知失败"，而真相是"配置指错了"。

他的判词（本件逐条钉住）：
  · **"读不到"与"没有"在代码里长得一样，但一个是配置错了、一个是真没有；把后者当默认，等于让配置错误静默通过** ⇒ 拒发（fail-closed）
  · **crash 不是一种状态，它是"没有状态"** ⇒ 必须在 traceback 之前变成契约码

全沙箱：五个 env（STAGE_QUEUE / STAGE_FORMAT_FIX / STAGE_PENDING / STAGE_SUBMISSIONS / TASK_REGISTRY）全指 tmp。
"""
import contextlib
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = os.path.join(BASE, "tools", "stage-president-item.py")
PY = sys.executable
OK = FAIL = 0
ARGS = ["--category", "GATE_SIGNOFF_GAP",
        "--doc", "docs/04-ops/任务闭环确定性机制_V5.md",
        "--by", "chenzhengfei",
        "--title", "队列路径指错时要不要拒发",
        "--options", json.dumps([{"label": "A：不动", "detail": "保持现状"},
                                 {"label": "B：改", "detail": "按建议调整"}], ensure_ascii=False)]

# ★ 六段齐 + 硬要素齐 + note【选项】与 --options 同名同序的 args：
#   只有这一套能**走过 note 闸**、真正摸到队列读写（实测 rc=0、队列 1 行）。
#   我第一次 T5 就栽在这：拿裸 ARGS 去打桩，先被 note 闸拦成 rc=20 ⇒
#   "关掉闸也没回到非契约形态"——那不是闸没用，是我根本没走到被测的那一行。
NOTE_SIX = ("【问题】队列路径指到目录会抛 traceback，给不出契约码\n"
            "【背景】陈方弦 13:35 独立复现\n"
            "【描述】rc=1 且 IsADirectoryError，调用方读成未知失败\n"
            "【根因】open() 直接怼目录，没有类型前置闸\n"
            "【措施】加前置闸，指错就 fail-closed 给 rc=22\n"
            "【决策建议】要您裁：按 fail-closed 落地\n"
            "【影响】读不到队列若当空集，去重会失效，同一议题重复上台\n"
            "【选项】A：拒发 rc=22（未落盘）；B：当空集放行")
OPTS_SIX = [{"label": "A：拒发 rc=22（未落盘）",
             "detail": "选完后果：队列路径错就立刻 rc=22 并点名路径，不会重复上台；执行人：陈正飞"},
            {"label": "B：当空集放行",
             "detail": "选完后果：读不到就当没记录，去重失效会重复上台；执行人：陈正飞"}]
ARGS_SIX = ARGS + ["--note", NOTE_SIX, "--options", json.dumps(OPTS_SIX, ensure_ascii=False)]


def ck(name, cond, detail=""):
    global OK, FAIL
    if cond:
        OK += 1
        print("  ✅ %s" % name)
    else:
        FAIL += 1
        print("  ❌ %s %s" % (name, detail))


def env_for(tmp, queue):
    return dict(os.environ,
                STAGE_QUEUE=queue,
                STAGE_FORMAT_FIX=os.path.join(tmp, "ff.jsonl"),
                STAGE_PENDING=os.path.join(tmp, "pending.jsonl"),
                STAGE_SUBMISSIONS=os.path.join(tmp, "subs.jsonl"),
                TASK_REGISTRY=os.path.join(tmp, "reg.jsonl"))


def run(env, args=None):
    r = subprocess.run([PY, TOOL] + (args or ARGS), capture_output=True, text=True, env=env, timeout=120)
    return r.returncode, (r.stdout or "") + (r.stderr or "")


def nq_rows(path):
    if not os.path.isfile(path):
        return 0
    return sum(1 for line in open(path, encoding="utf-8", errors="ignore") if line.strip())


def main():
    tmp = tempfile.mkdtemp(prefix="queue0674-")
    print("TSK-DEL-0674 判据 · 沙箱 %s" % tmp)
    try:
        # ---------- T1 目录 ----------
        print("\n[T1 STAGE_QUEUE 指向目录]")
        qdir = os.path.join(tmp, "qdir")
        os.makedirs(qdir, exist_ok=True)
        rc, out = run(env_for(tmp, qdir))
        ck("T1-1 rc=22（契约码，未落盘）", rc == 22, "rc=%d" % rc)
        ck("T1-2 输出点名 STAGE_QUEUE 且说明是目录",
           "STAGE_QUEUE" in out and "目录" in out, out[-200:])
        ck("T1-3 不再抛 traceback（无 Traceback / IsADirectoryError）",
           "Traceback" not in out and "IsADirectoryError" not in out, out[-200:])
        ck("T1-4 没有打成功标志 [stage] queued", "[stage] queued" not in out)
        ck("T1-5 未写任何队列行（目录里就是 0 个文件）", len(os.listdir(qdir)) == 0)
        # 六段齐的 args 会走过 note 闸 → 证明本闸在**真的会摸队列的那条路径**上也拦得住
        rc6, out6 = run(env_for(tmp, qdir), ARGS_SIX)
        ck("T1-6 六段齐的 args（会真正摸队列）同样 rc=22 且无 traceback",
           rc6 == 22 and "Traceback" not in out6, "rc=%d %s" % (rc6, out6[-160:]))

        # ---------- T2 不可读文件 ----------
        print("\n[T2 存在但不可读的文件]")
        q000 = os.path.join(tmp, "q000.jsonl")
        open(q000, "w").close()
        os.chmod(q000, 0o000)
        try:
            if os.geteuid() == 0:
                ck("T2 跳过（root 无视权限位，这条在本环境不可判 —— 不假装判过）", True)
            else:
                rc, out = run(env_for(tmp, q000))
                ck("T2-1 rc=22", rc == 22, "rc=%d" % rc)
                ck("T2-2 原因写「不可读」", "不可读" in out, out[-200:])
        finally:
            os.chmod(q000, 0o644)

        # ---------- T3 真空集不拦 ----------
        print("\n[T3 路径不存在 = 队列真空集，合法]")
        rc, out = run(env_for(tmp, os.path.join(tmp, "never-created.jsonl")))
        ck("T3-1 不被本闸拦（无「路径不可用」）", "路径不可用" not in out, out[-200:])
        ck("T3-2 也不是 rc=22（真空集 ≠ 读不到）", rc != 22, "rc=%d" % rc)
        ck("T3-3 输出仍含 [stage] 轨迹（说明走的是后续既有闸，不是静默返回）", "[stage]" in out)

        # ---------- T4 正常路径无回归 ----------
        print("\n[T4 普通可写文件：行为不变]")
        qok = os.path.join(tmp, "qok.jsonl")
        open(qok, "w").close()
        rc, out = run(env_for(tmp, qok))
        ck("T4-1 不出现「路径不可用」", "路径不可用" not in out, out[-200:])
        ck("T4-2 也不是 rc=22（后续 note self-check 照常生效）", rc != 22, "rc=%d" % rc)

        # ---------- T5 反例自证 ----------
        print("\n[T5 反例自证：把闸打桩成恒放行 ⇒ 必须退回非契约行为]")
        _env = env_for(tmp, qdir)
        _old = {k: os.environ.get(k) for k in ("STAGE_QUEUE", "STAGE_FORMAT_FIX",
                                               "STAGE_PENDING", "STAGE_SUBMISSIONS",
                                               "TASK_REGISTRY")}
        try:
            os.environ.update(_env)
            spec = importlib.util.spec_from_file_location("stage_cut_0674", TOOL)
            m = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(m)
            m._precheck_queues = lambda: []          # ★ 故意关掉闸
            sys.argv = [TOOL] + ARGS_SIX             # 必须六段齐，否则被 note 闸先拦，走不到队列
            code = None
            _buf = io.StringIO()                      # ★ 陈方弦 14:19 §9.36：要证明"反例走到了路径上"
            try:
                with contextlib.redirect_stdout(_buf):
                    m.main()
                code = 0
            except SystemExit as e:
                code = e.code if isinstance(e.code, int) else 1
            except Exception as e:                    # 非契约异常 = 反例成立
                code = "EXC:%s" % type(e).__name__
            inner_out = _buf.getvalue()
            ck("T5-1 关掉闸后不再是 rc=22（证明 T1 的红绿真取决于这道闸）",
               code != 22, "内层 code=%s" % code)
            ck("T5-2 关掉闸后出现非契约形态（异常或 rc=1，而不是 22）",
               isinstance(code, str) or code not in (0, 10, 20, 22), "内层 code=%s" % code)
            # ★★ 陈方弦 14:19 的 §9.36：T5-1/T5-2 只凭"行为不同"判，会被**前置闸污染** ——
            #   关掉目标闸后它仍被前置闸拦着，行为当然不同，绿得毫不含糊却完全没测到目标。
            #   故必须证明"反例真的走到了被测的那一行"：目录路径的唯一出口是 os.path.exists 为真
            #   ⇒ open(目录) ⇒ IsADirectoryError（SUT 第 779 行）。任何别的异常 = 没到路径上。
            ck("T5-3 ★ 反例真的到了被测行（异常类型必须正是 IsADirectoryError，不是别的闸）",
               code == "EXC:IsADirectoryError", "内层 code=%s｜输出尾部=%s" % (code, inner_out[-200:]))
            ck("T5-5 ★ 尺子能红：同样的判据在闸**开着**时必须判不出来（T1-6 是 rc=22、无异常）",
               rc6 == 22 and "IsADirectoryError" not in out6,
               "闸开着时 rc=%d ⇒ T5-3 判据确能区分" % rc6)
            ck("T5-4 反例输出里**没有**前置闸的字样（否则打桩的是空气）",
               not any(k in inner_out for k in ("E_RULING_SIX_SECTIONS_MISSING", "六段", "不是 JSON 数组", "--options")),
               inner_out[-200:])
        finally:
            for k, v in _old.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v

        # ---------- T6 ★ 放行分支正例（走完全部前置才允许说"我不会误拦"）----------
        # 陈方弦 14:19：「拦」的分支天然好测，「放」的分支天然难测 ⇒ 满屏"正确拦截"，
        # 而"该放行时是否放行"几乎无人验。误拦的受害人是按规矩做事的人。
        print("\n[T6 放行正例：真空集 + 六段齐 ⇒ 必须真的成功落盘（不是『没被拦』就算）]")
        qnew = os.path.join(tmp, "never-created-2.jsonl")
        rc6b, out6b = run(env_for(tmp, qnew), ARGS_SIX)
        ck("T6-1 rc=0（真成功，不是『没报错』）", rc6b == 0, "rc=%d %s" % (rc6b, out6b[-300:]))
        ck("T6-2 输出含成功标志 [stage] queued（走到最后一行）", "[stage] queued" in out6b, out6b[-300:])
        ck("T6-3 队列真的落了 1 行（回读，不看退出码）", nq_rows(qnew) == 1, nq_rows(qnew))
        # ★ 陈方弦 2026-11-28 14:35 追问：「路径不存在 ⇒ 不拒发」这条**是否真的走到了 open(QUEUE) 那一行**？
        #   光有"1 行存在"还不够（前置闸若也写了一行，判据会误绿）⇒ 必须读回**这一行的内容**：
        #   字段名与取值都要是本次这一单的，才证明是"写路径执行了"，不是"别的什么东西写了文件"。
        row6 = {}
        try:
            with open(qnew, encoding="utf-8") as f:
                row6 = json.loads(f.readline() or "{}")
        except Exception:
            row6 = {}
        ck("T6-4 回读该行的 category/note 与本次入参一致（证明是写路径写的，不是恰好有行）",
           str(row6.get("category") or "") == ARGS_SIX[ARGS_SIX.index("--category") + 1]
           and str(row6.get("note") or "") == ARGS_SIX[ARGS_SIX.index("--note") + 1],
           {k: row6.get(k) for k in ("category", "note", "by")})
        ck("T6-5 该行带 id 与 ts（不是半截行）",
           bool(str(row6.get("id") or "")) and bool(str(row6.get("ts") or "")),
           {k: row6.get(k) for k in ("id", "ts")})
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    print("\nTSK-DEL-0674 判据：✅%d ❌%d" % (OK, FAIL))
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
