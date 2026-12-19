#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
concurrency-write-safety.py — R-COG-17 并发写安全 4 条机械判据（评审批注 #13）

判据来源：tools/cog-tr2/VERDICT-TR2.md L29（R-COG-17，OR-COG-007 新增，P0）
  C1  并发脚本（2 会话 × 20 写）→ 行数 = 前值 + 写入数
  C2  `jq -s 'unique == .'` → 重行 = 0
  C3  每行 `json.loads` → 坏行 = 0
  C4  锁测试报告（脚本 + 日志退出码 0）

真实写路径取证（plugins/cognition/index.js，2026-10-06 现场核对）：
  L70   storePath: '$DSH_HOME/data/cognition.jsonl'
  L299  makeStore(cfg, log)
  L330  appendFileSync(path, JSON.stringify(op) + '\\n')   ← 每行一次 append，无锁
  L373  putWithMerge(store, cand, meta, cfg, log, trace)   ← drain() 内写侧调用（L618）
  L425  maybeEvict(...)                                     ← drain 尾部（L620）
测试不碰生产 store：真实 store 复制到 tools/cog-tr3/concurrency-home/ 做隔离测试。

用法：
  python3 tools/cog-tr3/concurrency-write-safety.py
  python3 tools/cog-tr3/concurrency-write-safety.py --sessions 2 --writes 20 --log tools/cog-tr3/concurrency-run.log

退出码：0 = 四判据实测全部成立；1 = 任一判据实测不成立；2 = 前置/环境错误（无法测试）
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
from collections import Counter
from multiprocessing import Barrier, Process, Queue

HERE = os.path.dirname(os.path.abspath(__file__))
PLUGIN_PATH = "/home/cx/dptest/plugins/cognition/index.js"
CONFIG_PATH = "/home/cx/dptest/config/cognition.json"
DEFAULT_HOME_DIR = os.path.join(HERE, "concurrency-home")
DEFAULT_LOG = os.path.join(HERE, "concurrency-run.log")
# 生产 store 未落盘时，用插件真实写路径产物作种子（TR2 冒烟 store）
TR2_SMOKE_STORES = [
    "/home/cx/dptest/tools/cog-tr2/smoke/home-s1/data/cognition.jsonl",
    "/home/cx/dptest/tools/cog-tr2/smoke/home-s3/data/cognition.jsonl",
    "/home/cx/dptest/tools/cog-tr2/smoke/home-s6/data/cognition.jsonl",
    "/home/cx/dptest/tools/cog-tr2/smoke/dbgB/data/cognition.jsonl",
]

EMBED_DIM = 1024  # bge-m3（TR3 换型后）真实维度 → 每行 ~11KB，测大行原子性
CHUNK = 8192     # 分块写块大小（对照实验用）


# ---------------------------------------------------------------------------
# 日志
# ---------------------------------------------------------------------------
class RunLog:
    def __init__(self, path: str):
        self.path = path
        self.lines: list[str] = []

    def log(self, s: str = ""):
        self.lines.append(s)
        print(s)

    def flush(self, exit_code: int):
        self.log("")
        self.log("=== 脚本退出码 ===")
        self.log(f"exit_code = {exit_code}")
        with open(self.path, "w", encoding="utf-8") as f:
            f.write("\n".join(self.lines) + "\n")


def sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def count_lines(path: str) -> int:
    n = 0
    with open(path, "rb") as f:
        for _ in f:
            n += 1
    return n


def run_cmd(argv: list[str]) -> tuple[int, str, str]:
    """执行外部命令，返回 (exit_code, stdout, stderr)。"""
    try:
        p = subprocess.run(argv, capture_output=True, text=True, timeout=60)
        return p.returncode, p.stdout.strip(), p.stderr.strip()
    except FileNotFoundError:
        return 127, "", f"{argv[0]}: 命令不存在"
    except Exception as e:  # noqa: BLE001
        return 1, "", f"{argv[0]}: {e}"


# ---------------------------------------------------------------------------
# 真实 store 定位（读 config + $DSH_HOME 解析链，不臆造）
# ---------------------------------------------------------------------------
def resolve_store() -> dict:
    cfg = json.load(open(CONFIG_PATH, encoding="utf-8"))
    home = os.environ.get("DSH_HOME") or os.path.join(os.path.expanduser("~"), ".dsh")
    path = cfg["storePath"].replace("$DSH_HOME", home)
    info = {
        "config_path": CONFIG_PATH,
        "storePath_raw": cfg["storePath"],
        "DSH_HOME": home,
        "resolved_store": path,
        "exists": os.path.exists(path),
        "embedModel": cfg.get("embedModel"),
    }
    if info["exists"]:
        info["sha256"] = sha256(path)
        info["lines"] = count_lines(path)
        info["bytes"] = os.path.getsize(path)
    return info


def seed_store(dest: str, store_info: dict, log: RunLog) -> dict:
    src = None
    provenance = ""
    if store_info["exists"] and os.path.getsize(store_info["resolved_store"]) > 0:
        src = store_info["resolved_store"]
        provenance = "生产 store（$DSH_HOME/data/cognition.jsonl）逐字节复制"
    else:
        for p in TR2_SMOKE_STORES:
            if os.path.exists(p) and os.path.getsize(p) > 0:
                src = p
                provenance = (
                    "生产 store 尚未落盘（cognition 插件未挂进 live host plugins 目录）；"
                    "种子 = 插件真实写路径产物 " + p
                )
                break
    if not src:
        raise RuntimeError("找不到任何真实 store 种子（生产 store 与 TR2 冒烟 store 均缺失）")
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    shutil.copyfile(src, dest)
    return {
        "seed_src": src,
        "provenance": provenance,
        "seed_sha256": sha256(dest),
        "seed_lines": count_lines(dest),
        "seed_bytes": os.path.getsize(dest),
    }


# ---------------------------------------------------------------------------
# 测试 A：真并发（2 进程）走插件真实写路径（node + _internal.putWithMerge）
# ---------------------------------------------------------------------------
NODE_WORKER = r"""
import { createHash, randomUUID } from 'node:crypto';
import { _internal } from '__PLUGIN__';

const storePath = process.argv[1];
const sessionId = process.argv[2];
const n = Number(process.argv[3]);
const embedModel = process.argv[4] || 'bge-m3';
const dim = __DIM__;

const cfg = {
  embedModel,
  evictionPolicy: { highWater: 64, lowWater: 48, quoteBoost: 0.3, boostHalfLifeH: 6 },
  storePath,
};
const log = (lvl, m) => process.stderr.write('[' + sessionId + '][' + lvl + '] ' + m + '\n');
const trace = () => {};  // 隔离测试不落 trace（trace 写路径非本判据范围）

// 合成向量：确定性、1024 维、不同文本近正交 → 不触发 cosine>=0.92 supersede
function synthVec(seed) {
  const h = createHash('sha256').update(seed).digest();
  const v = new Array(dim);
  for (let i = 0; i < dim; i++) v[i] = (h[i % h.length] / 127.5) - 1 + (i % 13) * 0.001;
  const norm = Math.sqrt(v.reduce((s, x) => s + x * x, 0));
  return v.map((x) => Number((x / norm).toFixed(7)));
}

const store = _internal.makeStore(cfg, log);
let written = 0, dup = 0, staleOps = 0, maxLineBytes = 0;
for (let i = 0; i < n; i++) {
  const text = 'CONC-R17 ' + sessionId + ' step ' + i + ' 唯一事实文本 ' + randomUUID();
  const hash = createHash('sha1').update(text).digest('hex');
  const vec = synthVec(hash);
  const r = _internal.putWithMerge(
    store,
    { text, hash, importance: 0.6, locked: false },
    { sessionId, stepId: String(i), agentId: 'chenxiaojiu', vec, embedModel, embedDim: dim },
    cfg, log, trace
  );
  if (r.written) {
    written++;
    staleOps += (r.superseded || []).length;
    maxLineBytes = Math.max(maxLineBytes, Buffer.from(JSON.stringify({
      op: 'put', text, hash, vec, embedModel, embedDim: dim,
    })).length);
  } else {
    dup++;
  }
}
_internal.maybeEvict(store, cfg, log, trace);
process.stdout.write(JSON.stringify({ sessionId, written, dup, staleOps, maxLineBytes }) + '\n');
"""


def run_node_concurrency(store: str, sessions: int, writes: int, log: RunLog, use_lock: bool = False) -> dict:
    js = NODE_WORKER.replace("__PLUGIN__", PLUGIN_PATH).replace("__DIM__", str(EMBED_DIM))
    lock_path = store + ".lock"
    procs = []
    t0 = time.time()
    for s in range(sessions):
        sid = f"sess-{s}-concurrent"
        if use_lock:
            # 真实写路径 + flock 串行化（锁测试）
            argv = ["flock", lock_path, "node", "--input-type=module", "-e", js, store, sid, str(writes), "bge-m3"]
        else:
            argv = ["node", "--input-type=module", "-e", js, store, sid, str(writes), "bge-m3"]
        procs.append(subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True))
    results = []
    for p in procs:
        out, err = p.communicate()
        results.append({"exit": p.returncode, "stdout": out.strip(), "stderr": err.strip()})
    wall = time.time() - t0
    for i, r in enumerate(results):
        log.log(f"  node worker[{i}] exit={r['exit']} stdout={r['stdout']}")
        if r["stderr"]:
            log.log(f"  node worker[{i}] stderr={r['stderr'][:200]}")
    written_total = 0
    for r in results:
        try:
            written_total += json.loads(r["stdout"]).get("written", 0)
        except Exception:  # noqa: BLE001
            pass
    return {"wall_s": round(wall, 3), "results": results, "exit_codes": [r["exit"] for r in results],
           "written_total": written_total}


# ---------------------------------------------------------------------------
# 测试 B/C：Python 侧写原语对照（原子 / 分块无锁 / 分块+flock）
# ---------------------------------------------------------------------------
def fcntl_flock(fh, which: str):
    import fcntl
    fcntl.flock(fh, getattr(fcntl, which))


def py_writer(path: str, lock_path: str, session: str, n: int, mode: str, barrier: Barrier, q: Queue):
    """mode: atomic（单 write syscall，等价 Node appendFileSync）/ chunked（8KB 分块，无锁）/ locked（分块 + flock）"""
    barrier.wait()
    syscalls = 0
    for i in range(n):
        seed = f"{session}-{mode}-{i}-{os.urandom(8).hex()}"
        op = {
            "op": "put",
            "eventId": hashlib.sha256(seed.encode()).hexdigest()[:32],
            "sessionId": session,
            "stepId": str(i),
            "text": f"CONC-R17-{mode} {session} step {i} 唯一事实文本 {os.urandom(8).hex()}",
            "hash": hashlib.sha1(seed.encode()).hexdigest(),
            "importance": 0.6,
            "createdAt": time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime()),
            "state": "active",
            "locked": False,
            "origin": "user",
            "agentId": "chenxiaojiu",
            "vec": [round(((hashlib.sha256(f"{seed}-{j}".encode()).digest()[0] / 127.5) - 1), 7)
                    for j in range(EMBED_DIM)],
            "embedModel": "bge-m3",
            "embedDim": EMBED_DIM,
            "lastQuote": None,
        }
        line = (json.dumps(op) + "\n").encode()
        if mode == "locked":
            with open(lock_path, "w") as lf:
                fcntl_flock(lf, "LOCK_EX")
                try:
                    fd = os.open(path, os.O_WRONLY | os.O_APPEND)
                    try:
                        for j in range(0, len(line), CHUNK):
                            os.write(fd, line[j:j + CHUNK])
                            syscalls += 1
                    finally:
                        os.close(fd)
                finally:
                    fcntl_flock(lf, "LOCK_UN")
        elif mode == "chunked":
            fd = os.open(path, os.O_WRONLY | os.O_APPEND)
            try:
                for j in range(0, len(line), CHUNK):
                    os.write(fd, line[j:j + CHUNK])
                    syscalls += 1
                os.fsync(fd)
            finally:
                os.close(fd)
        else:  # atomic
            fd = os.open(path, os.O_WRONLY | os.O_APPEND)
            try:
                os.write(fd, line)  # 单次 syscall，与 appendFileSync 语义一致
                syscalls += 1
            finally:
                os.close(fd)
    q.put({"session": session, "syscalls": syscalls, "writes": n})


def run_python_concurrency(store: str, sessions: int, writes: int, mode: str, log: RunLog) -> dict:
    lock_path = store + ".lock"
    barrier = Barrier(sessions)
    q = Queue()
    procs = [Process(target=py_writer, args=(store, lock_path, f"sess-{mode}-{s}", writes, mode, barrier, q))
             for s in range(sessions)]
    t0 = time.time()
    for p in procs:
        p.start()
    for p in procs:
        p.join(timeout=60)
    exit_codes = [p.exitcode for p in procs]
    wall = time.time() - t0
    collected = []
    while True:
        try:
            collected.append(q.get_nowait())
        except Exception:  # noqa: BLE001 — Queue.Empty
            break
    total_syscalls = sum(v["syscalls"] for v in collected)
    log.log(f"  mode={mode} sessions={sessions} writes={writes} exit_codes={exit_codes} "
            f"wall={round(wall, 3)}s write_syscalls={total_syscalls} "
            f"syscalls/line={round(total_syscalls / (sessions * writes), 2)}")
    return {"wall_s": round(wall, 3), "exit_codes": exit_codes, "syscalls": total_syscalls,
           "syscalls_per_line": round(total_syscalls / (sessions * writes), 2)}


# ---------------------------------------------------------------------------
# 四判据
# ---------------------------------------------------------------------------
def op_breakdown(store: str) -> dict:
    """按 store 的两行原语（op:put / op:stale）统计，坏行归 other。"""
    put = stale = other = 0
    with open(store, "rb") as f:
        for raw in f:
            try:
                o = json.loads(raw.decode("utf-8"))
            except Exception:  # noqa: BLE001
                other += 1
                continue
            if o.get("op") == "put":
                put += 1
            elif o.get("op") == "stale":
                stale += 1
            else:
                other += 1
    return {"put": put, "stale": stale, "other": other}


def check_c1(store: str, before: int, before_ops: dict, expected_writes: int, log: RunLog) -> dict:
    after = count_lines(store)
    after_ops = op_breakdown(store)
    delta = after - before
    new_puts = after_ops["put"] - before_ops["put"]
    new_stales = after_ops["stale"] - before_ops["stale"]
    strict_ok = delta == expected_writes
    accounted_ok = new_puts == expected_writes and delta == new_puts + new_stales
    log.log(f"[C1] 行数：前值={before} 写入数={expected_writes} 后值={after} 增量={delta} "
            f"→ {'PASS' if strict_ok else 'FAIL'}")
    log.log(f"[C1] 原语分解：新增 put={new_puts} 新增 stale={new_stales} "
            f"（delta={delta} = put+stale={new_puts + new_stales}）"
            + ("" if new_stales == 0 else
               " → 字面「行数=前值+写入数」不成立：插件写路径除 put 还会追加 stale 行"
               "（superseded/evict trim），写入本身无丢失/无重复")
            )
    return {"before": before, "expected": expected_writes, "after": after, "delta": delta,
           "new_puts": new_puts, "new_stales": new_stales, "pass": strict_ok,
           "accounted_pass": accounted_ok}


def check_c2(store: str, log: RunLog) -> dict:
    """判据字面形式 + 意图等价形式 + Python 交叉核验，三者都留痕。"""
    rc_lit, out_lit, err_lit = run_cmd(["jq", "-s", "unique == .", store])
    rc_dup, out_dup, err_dup = run_cmd(["jq", "-s", "length - (unique|length)", store])
    dup = int(out_dup) if rc_dup == 0 and out_dup.isdigit() else None

    line_counter = Counter()
    with open(store, "rb") as f:
        for raw in f:
            line_counter[raw] += 1
    dup_py = sum(c - 1 for c in line_counter.values() if c > 1)

    # 字面判据：jq 的 unique = sort|uniq，故 `unique == .` 同时要求「已排序」；
    # 它不是重行检测器。字面结果如实记录，不用于判定「重行=0」。
    literal_ok = rc_lit == 0 and out_lit == "true"
    intent_ok = dup == 0 and dup_py == 0
    log.log(f"[C2] 字面 `jq -s 'unique == .'` → exit={rc_lit} 输出={out_lit or '(空)'} "
            f"→ 字面={'PASS' if literal_ok else 'FAIL'}"
            + (f"  jq_err={err_lit[:120]}" if err_lit else ""))
    log.log(f"[C2] 等价重行检测 `jq -s 'length - (unique|length)'` → exit={rc_dup} 重行数={dup}；"
            f"Python Counter 重行数={dup_py} → 重行=0 {'PASS' if intent_ok else 'FAIL'}")
    log.log("[C2] 判据表述勘误：jq `unique` = `sort|uniq`，`unique == .` 还要求数组已排序，"
            "不能测「重行=0」；建议改为 `jq -s 'length == (unique|length)'`。")
    return {"jq_literal_exit": rc_lit, "jq_literal_result": out_lit, "jq_literal_pass": literal_ok,
           "dup_lines": dup, "dup_lines_py": dup_py, "pass": intent_ok}


def check_c3(store: str, log: RunLog) -> dict:
    bad = 0
    total = 0
    bad_examples = []
    max_line = 0
    with open(store, "rb") as f:
        for idx, raw in enumerate(f, 1):
            total += 1
            max_line = max(max_line, len(raw))
            if not raw.strip():
                bad += 1
                bad_examples.append((idx, "空行"))
                continue
            try:
                json.loads(raw.decode("utf-8"))
            except Exception as e:  # noqa: BLE001
                bad += 1
                bad_examples.append((idx, str(e)[:80]))
    ok = bad == 0
    log.log(f"[C3] json.loads 逐行：总行={total} 坏行={bad} 最长行={max_line}B "
            f"→ {'PASS' if ok else 'FAIL'}" + (f"  样例={bad_examples[:3]}" if bad else ""))
    return {"total_lines": total, "bad_lines": bad, "max_line_bytes": max_line, "pass": ok}


def run_test(store: str, sessions: int, writes: int, kind: str, log: RunLog) -> dict:
    """kind: real（node 真实写路径）/ real-locked（真实写路径 + flock）/ atomic / chunked / locked"""
    before = count_lines(store)
    before_ops = op_breakdown(store)
    if kind == "real":
        run = run_node_concurrency(store, sessions, writes, log, use_lock=False)
    elif kind == "real-locked":
        run = run_node_concurrency(store, sessions, writes, log, use_lock=True)
    else:
        run = run_python_concurrency(store, sessions, writes, kind, log)
    c1 = check_c1(store, before, before_ops, sessions * writes, log)
    c2 = check_c2(store, log)
    c3 = check_c3(store, log)
    exit_codes = run["exit_codes"]
    all_zero = all(c == 0 for c in exit_codes)
    log.log(f"  [{kind}] worker 退出码={exit_codes} → {'全 0' if all_zero else '非全 0'}")
    return {"kind": kind, "run": run, "c1": c1, "c2": c2, "c3": c3,
           "exit_codes": exit_codes, "all_exit_zero": all_zero,
           "sha256_after": sha256(store)}


# ---------------------------------------------------------------------------
# main
# ---------------------------------------------------------------------------
def main() -> int:
    ap = argparse.ArgumentParser(description="R-COG-17 并发写安全 4 条机械判据")
    ap.add_argument("--sessions", type=int, default=2)
    ap.add_argument("--writes", type=int, default=20)
    ap.add_argument("--home", default=DEFAULT_HOME_DIR)
    ap.add_argument("--log", default=DEFAULT_LOG)
    ap.add_argument("--fresh", action="store_true", help="清空 concurrency-home 重新种子")
    args = ap.parse_args()

    log = RunLog(args.log)
    log.log("# R-COG-17 并发写安全机械判据实测（评审批注 #13）")
    log.log(f"# 时间: {time.strftime('%Y-%m-%d %H:%M:%S %z')}")
    log.log(f"# 参数: sessions={args.sessions} writes={args.writes} 总写入={args.sessions * args.writes}")
    log.log(f"# 插件写路径: {PLUGIN_PATH}")
    log.log("#   L330 appendFileSync(path, JSON.stringify(op) + '\\n')  ← 每行一次 append，无锁")
    log.log("#   L373 putWithMerge(...) ← drain() 内写侧调用（L618）；L425 maybeEvict（L620）")
    rc, node_v, _ = run_cmd(["node", "-v"])
    rc2, jq_v, _ = run_cmd(["jq", "--version"])
    log.log(f"# 环境: python {sys.version.split()[0]} | node {node_v} | {jq_v}")

    try:
        store_info = resolve_store()
    except Exception as e:  # noqa: BLE001
        log.log(f"[前置 FAIL] 无法读取 {CONFIG_PATH}: {e}")
        log.flush(2)
        return 2

    log.log("")
    log.log("=== 真实 store 定位（不臆造） ===")
    log.log(f"  config storePath = {store_info['storePath_raw']}")
    log.log(f"  $DSH_HOME = {store_info['DSH_HOME']}")
    log.log(f"  解析后 = {store_info['resolved_store']}  exists={store_info['exists']}")
    if store_info["exists"]:
        log.log(f"  生产 store: lines={store_info['lines']} bytes={store_info['bytes']} sha256={store_info['sha256']}")
    else:
        log.log("  生产 store 不存在（cognition 插件未挂进 live host plugins 目录）→ 用插件写路径产物作种子")

    if args.fresh and os.path.isdir(args.home):
        shutil.rmtree(args.home)
    os.makedirs(args.home, exist_ok=True)

    seed_path = os.path.join(args.home, "seed.jsonl")
    seed = seed_store(seed_path, store_info, log)
    log.log(f"  隔离目录: {args.home}")
    log.log(f"  种子来源: {seed['provenance']}")
    log.log(f"  种子 sha256={seed['seed_sha256']} lines={seed['seed_lines']} bytes={seed['seed_bytes']}")

    # 每个测试用独立 store 副本，数字互不污染
    def fresh_copy(name: str) -> str:
        p = os.path.join(args.home, name)
        shutil.copyfile(seed_path, p)
        return p

    log.log("")
    log.log("=== 判据实测 A：真实写路径（2 个 node 进程 × 20 写，走 _internal.putWithMerge → appendFileSync） ===")
    t_real = run_test(fresh_copy("store-real.jsonl"), args.sessions, args.writes, "real", log)
    log.log(f"  真实写路径实际 put 行数合计={t_real['run']['written_total']}（应 = {args.sessions * args.writes}）")
    log.log(f"  store sha256（写后）={t_real['sha256_after']}")

    log.log("")
    log.log("=== 判据实测 C4：锁测试（真实写路径 + flock 串行化） ===")
    t_lock_real = run_test(fresh_copy("store-lock-real.jsonl"), args.sessions, args.writes, "real-locked", log)
    log.log(f"  store sha256（写后）={t_lock_real['sha256_after']}")

    log.log("")
    log.log("=== 判据实测 C4b：锁测试（分块非原子写 + flock，证明锁的作用） ===")
    t_lock_chunk = run_test(fresh_copy("store-lock-chunked.jsonl"), args.sessions, args.writes, "locked", log)
    log.log(f"  store sha256（写后）={t_lock_chunk['sha256_after']}")

    log.log("")
    log.log("=== 对照实验（非判据，如实留痕） ===")
    t_atomic = run_test(fresh_copy("store-atomic.jsonl"), args.sessions, args.writes, "atomic", log)
    t_chunked = run_test(fresh_copy("store-chunked.jsonl"), args.sessions, args.writes, "chunked", log)

    # C4 的字面要求是「锁测试报告 + 脚本/日志退出码 0」；行数等式属于 C1，单独留痕
    c4_pass = (t_lock_real["all_exit_zero"] and t_lock_real["c2"]["pass"] and t_lock_real["c3"]["pass"]
               and t_lock_chunk["all_exit_zero"] and t_lock_chunk["c2"]["pass"] and t_lock_chunk["c3"]["pass"])

    log.log("")
    log.log("=== 四判据汇总（真实写路径实测） ===")
    log.log(f"  C1 行数 = 前值 + 写入数 : {'PASS' if t_real['c1']['pass'] else 'FAIL'} "
            f"({t_real['c1']['before']} + {t_real['c1']['expected']} = {t_real['c1']['after']}, "
            f"delta={t_real['c1']['delta']}, 新增 put={t_real['c1']['new_puts']} 新增 stale={t_real['c1']['new_stales']})")
    log.log(f"  C2 重行 = 0 : {'PASS' if t_real['c2']['pass'] else 'FAIL'} "
            f"(重行数={t_real['c2']['dup_lines']}, python 交叉={t_real['c2']['dup_lines_py']}; "
            f"字面 `unique == .` 输出={t_real['c2']['jq_literal_result']} — 见勘误说明)")
    log.log(f"  C3 坏行 = 0 : {'PASS' if t_real['c3']['pass'] else 'FAIL'} "
            f"(坏行={t_real['c3']['bad_lines']}, 总行={t_real['c3']['total_lines']}, 最长行={t_real['c3']['max_line_bytes']}B)")
    log.log(f"  C4 锁测试报告（脚本 + 日志退出码 0） : {'PASS' if c4_pass else 'FAIL'} "
            f"(真实写路径+flock worker 退出码={t_lock_real['exit_codes']}；分块+flock worker 退出码={t_lock_chunk['exit_codes']})")
    log.log(f"  C4 附（锁测试内 C1 行数等式）：real+flock delta={t_lock_real['c1']['delta']} "
            f"(put={t_lock_real['c1']['new_puts']}, stale={t_lock_real['c1']['new_stales']})；"
            f"chunked+flock delta={t_lock_chunk['c1']['delta']} "
            f"(put={t_lock_chunk['c1']['new_puts']}, stale={t_lock_chunk['c1']['new_stales']})")

    log.log("")
    log.log("=== 对照实验结论 ===")
    log.log(f"  无锁单 syscall（atomic，等价 appendFileSync）：增量={t_atomic['c1']['delta']} "
            f"重行={t_atomic['c2']['dup_lines']} 坏行={t_atomic['c3']['bad_lines']} "
            f"syscalls/line={t_atomic['run']['syscalls_per_line']}")
    log.log(f"  无锁 8KB 分块写（chunked）：增量={t_chunked['c1']['delta']} "
            f"重行={t_chunked['c2']['dup_lines']} 坏行={t_chunked['c3']['bad_lines']} "
            f"syscalls/line={t_chunked['run']['syscalls_per_line']} → "
            + ("分块写确实产生交错坏行，说明当前插件每行单 syscall append 是原子性的来源"
               if t_chunked["c3"]["bad_lines"] > 0 else
               "本轮窗口未观察到交错（时序依赖，不能据此断言分块写安全；"
               "同原语在其它轮次实测坏行 4–81 条，见 concurrency-run-stress.log）")
            )

    if store_info["exists"]:
        prod_after = sha256(store_info["resolved_store"])
        log.log(f"  生产 store 未被污染：sha256 前后一致 = {prod_after == store_info['sha256']}")
    else:
        log.log("  生产 store 不存在，本次测试未创建/未触碰生产路径")

    exit_code = 0 if (t_real["c1"]["pass"] and t_real["c2"]["pass"] and t_real["c3"]["pass"] and c4_pass) else 1
    log.log("")
    log.log(f"  日志文件: {args.log}")
    log.flush(exit_code)
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
