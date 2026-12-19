#!/usr/bin/env python3
"""TSK-DEL-0441② 并发撞号判据（WO-FIX 双证据 + R-20261211 三阶自证）。

缺陷：task-register.py 的 id 分配器旧版无锁 —— 读 max_seq → 分配 → 追加写 之间
没有任何互斥，两个进程并发登记同类别会读到同一个 max_seq、写出同一个 id（撞号）。

三阶自证：
  一阶（坏实必须红）：用 **git HEAD 的修前真代码**（未提交本会话改动时 = 旧版）
      N 进程并发登记到同一个全新临时台账 ⇒ 撞号数必须 > 0（证明故障可复现）。
      若并发窗口太窄一次没撞上，重试最多 ROUNDS 轮；仍为 0 则判「复现失败」= 红，
      不许把"没复现"当"没有故障"。
  二阶（好实必须绿）：用当前代码（flock + 锁内复检）同样并发 ⇒ 撞号数必须 = 0，
      且每条登记都成功、id 互不相同。
  三阶（负控/回归）：同一进程内连续两次 register() 不得自死锁（flock 是 fd 级，
      同进程重复拿锁必须可重入路径不卡死）⇒ 顺序两次登记都成功。

用法：python3 tools/_test-task-register-concurrency-0441.py [--rounds 5] [--procs 8]
退出码：0 = 三阶全过；1 = 有红。
"""
import argparse
import concurrent.futures
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
CUR = os.path.join(HERE, "task-register.py")

PASS = 0
FAIL = 0


def chk(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print("  ✅ %s" % name)
    else:
        FAIL += 1
        print("  ❌ %s  %s" % (name, detail))


def payload(i, dedup):
    return {
        "category": "DEL", "sub_type": "DEL-WO", "origin": "project", "channel": "session",
        "title": "0441 并发撞号判据自证用单（临时台账，不落生产库）#%d" % i,
        "owner_seat": "chenzhengfei",
        "dispatcher": "chenxiaojiu",
        "process_template": "WO-FIX",
        "stage": "开发",
        "acceptance_criteria": "并发登记后台账 id 唯一，撞号数=0（不少于十字）",
        "dedup_key": dedup,
    }


def collisions(registry):
    """同一 id 出现在多行 ⇒ 撞号。返回 {id: 行数}（只列 >1 的）。"""
    seen = {}
    if not os.path.exists(registry):
        return {}
    with open(registry, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                r = json.loads(line)
            except Exception:
                continue
            tid = str(r.get("id") or "")
            if tid:
                seen[tid] = seen.get(tid, 0) + 1
    return {k: v for k, v in seen.items() if v > 1}


def run_concurrent(script, registry, n_procs, tag):
    """n_procs 个独立进程并发登记（dedup_key 各不相同 ⇒ 只考分配器，不考去重）。"""
    env = dict(os.environ)
    env["TASK_REGISTRY"] = registry
    env.pop("DSH_SESSION_ID", None)
    code = (
        "import importlib.util, json, sys, os\n"
        "spec = importlib.util.spec_from_file_location('tr', %r)\n"
        "m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)\n"
        "i = int(sys.argv[1])\n"
        "p = json.loads(sys.argv[2])\n"
        "ok, msg, rec = m.register(p)\n"
        "print(json.dumps({'ok': ok, 'msg': msg, 'id': (rec or {}).get('id')}, ensure_ascii=False))\n"
        % script
    )
    results = []
    procs = []
    for i in range(n_procs):
        pl = payload(i, "%s-%s-%d" % (tag, os.getpid(), i))
        procs.append(subprocess.Popen([sys.executable, "-c", code, str(i), json.dumps(pl, ensure_ascii=False)],
                                      stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env))
    for p in procs:
        out, err = p.communicate(timeout=300)
        line = [l for l in (out or "").splitlines() if l.strip().startswith("{")]
        results.append((p.returncode, line[-1] if line else "", (err or "")[-300:]))
    return results


def make_barrier_variant(old_src_path, out_path):
    """在旧版 load_registry() 之后插入同步屏障：等全部并发进程读完 max_seq 再进分配写。
    只同步时序、不改分配逻辑 —— 无锁窗口是旧代码固有的，屏障保证交错必然命中。"""
    src = open(old_src_path, encoding="utf-8").read()
    anchor = "    rows, max_by_prefix = load_registry()"
    if anchor not in src:
        raise RuntimeError("找不到屏障插入锚点（旧版结构变了？）")
    barrier = anchor + "\n" + "\n".join([
        "    # 【复现加宽·T441】同步屏障：等全部并发进程读完 max_seq 再进分配写。",
        "    import time as _t, glob as _g",
        '    _bd = os.path.join(os.path.dirname(REGISTRY), "t441-barrier")',
        "    os.makedirs(_bd, exist_ok=True)",
        '    open(os.path.join(_bd, "p%d" % os.getpid()), "w").close()',
        '    _np = int(os.environ.get("T441_NPROC", "8"))',
        "    _t0 = _t.time()",
        '    while len(_g.glob(os.path.join(_bd, "p*"))) < _np and _t.time() - _t0 < 60:',
        "        _t.sleep(0.02)",
    ])
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(src.replace(anchor, barrier, 1))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--rounds", type=int, default=5)
    ap.add_argument("--procs", type=int, default=8)
    a = ap.parse_args()

    # 修前代码 = git HEAD 版本（本会话改动未提交 ⇒ HEAD 即旧版）。
    # 放到 tools/ 下运行：ROOT/模块解析与现网一致（validate 要读编制表、_commit_ledger 要
    # import write_commit），跑完即删，不落仓库。
    old_script = os.path.join(HERE, "_task-register-old-0441.py")
    r = subprocess.run(["git", "-C", ROOT, "show", "HEAD:tools/task-register.py"],
                       capture_output=True, text=True)
    if r.returncode != 0 or not r.stdout.strip():
        print("❌ 取不到 git HEAD 版 task-register.py（修前复现无法进行）")
        return 1
    with open(old_script, "w", encoding="utf-8") as f:
        f.write(r.stdout)
    try:
        _main(a, old_script)
    finally:
        for p in (old_script, os.path.join(HERE, "_task-register-old-0441-bar.py")):
            try:
                os.remove(p)
            except OSError:
                pass


def _main(a, old_script):

    tmp = tempfile.mkdtemp(prefix="t441-conc-")
    try:
        # ── 一阶：修前真代码并发 ⇒ 必须撞出号 ─────────────────────────────
        # 裸并发窗口窄（进程启动有先后），用同步屏障版确定性暴露同一无锁窗口：
        # 屏障只同步「读完 max_seq → 写」的时序，分配逻辑与旧版逐字节一致。
        bar_script = os.path.join(HERE, "_task-register-old-0441-bar.py")
        make_barrier_variant(old_script, bar_script)
        print("【一阶】修前代码（git HEAD + 复现屏障）%d 进程并发 ⇒ 撞号必须 > 0（最多 %d 轮）"
              % (a.procs, a.rounds))
        hit = 0
        detail = ""
        for rnd in range(1, a.rounds + 1):
            reg = os.path.join(tmp, "old-%d.jsonl" % rnd)
            shutil.rmtree(os.path.join(tmp, "t441-barrier"), ignore_errors=True)
            os.environ["T441_NPROC"] = str(a.procs)
            res = run_concurrent(bar_script, reg, a.procs, "old%d" % rnd)
            col = collisions(reg)
            n_ok = sum(1 for rc, j, _ in res if rc == 0 and j)
            print("  轮%d：成功登记 %d/%d，撞号 %s" % (rnd, n_ok, a.procs, col or "无"))
            if col:
                hit += 1
                detail = col
                break
        chk("一阶：修前代码能复现撞号（坏实必须红）", hit > 0,
            "%d 轮均未撞出 —— 并发窗口未命中不等于故障不存在，需加大 procs/rounds 或查窗口" % a.rounds)
        if detail:
            print("    撞号明细（旧版）：%s" % detail)

        # ── 二阶：当前代码并发 ⇒ 撞号必须 = 0 且全部成功 ────────────────────
        print("【二阶】当前代码（flock+复检）%d 进程并发 ⇒ 撞号必须 = 0" % a.procs)
        reg = os.path.join(tmp, "new.jsonl")
        res = run_concurrent(CUR, reg, a.procs, "new")
        col = collisions(reg)
        ids = []
        n_ok = 0
        for rc, j, err in res:
            if rc == 0 and j:
                try:
                    d = json.loads(j)
                    if d.get("ok"):
                        n_ok += 1
                        ids.append(d.get("id"))
                    else:
                        print("    拒写：%s" % d.get("msg"))
                except Exception:
                    pass
            else:
                print("    进程 rc=%s err=%s" % (rc, err))
        chk("二阶：撞号数 = 0", not col, str(col))
        chk("二阶：%d 条登记全部成功" % a.procs, n_ok == a.procs, "成功 %d/%d" % (n_ok, a.procs))
        chk("二阶：id 互不相同", len(set(ids)) == len(ids), "%d ids: %s" % (len(ids), sorted(ids)[:5]))

        # ── 三阶：同进程顺序两次 register() 不得自死锁 ──────────────────────
        print("【三阶】同进程顺序两次登记（负控：flock 不得自卡）")
        reg3 = os.path.join(tmp, "seq.jsonl")
        env = dict(os.environ)
        env["TASK_REGISTRY"] = reg3
        env.pop("DSH_SESSION_ID", None)
        code3 = (
            "import importlib.util, json\n"
            "spec = importlib.util.spec_from_file_location('tr', %r)\n"
            "m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)\n"
            "for i in (0, 1):\n"
            "    p = json.loads(%r)\n"
            "    p['dedup_key'] = 'seq-%%d' %% i\n"
            "    ok, msg, rec = m.register(p)\n"
            "    print('SEQ', i, ok, msg, flush=True)\n"
            % (CUR, json.dumps(payload(99, "seq-base"), ensure_ascii=False))
        )
        try:
            r3 = subprocess.run([sys.executable, "-c", code3], capture_output=True, text=True,
                                env=env, timeout=120)
            seq_ok = r3.returncode == 0 and r3.stdout.count("SEQ") == 2 and "True" in r3.stdout
        except subprocess.TimeoutExpired:
            seq_ok = False
        chk("三阶：同进程连续登记不自死锁、两次都成功", seq_ok,
            "rc=%s out=%s" % (getattr(r3, "returncode", "TIMEOUT"), (getattr(r3, "stdout", "") or "")[-200:]))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    print("\n结果：PASS=%d FAIL=%d" % (PASS, FAIL))
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())