#!/usr/bin/env python3
"""判据件：sha8 复算（生产读取端）——三阶 + 端到端写入/读取对接。

来由（陈方弦 2026-11-29T01:18）：
  `sha8_alg` 写入端 3 处、**读取端 0 处**（唯一按它分支的代码在 _test-sha8.py 里）
  ⇒ 自描述字段没有生产读者 = 注释的另一种写法。
本件证明：① 读侧会按 alg 分支 ② 缺键的解释按**该行 ts** 分历史/漏写 ③ 端到端：写侧真写出的条目，读侧能复算一致。

三阶：
  一阶 正例：canon-v1 写对 ⇒ rc=0 ok=1
  二阶 反例：篡改 sha8 ⇒ rc=20 mismatch=1（不许当绿）；缺 alg 且 ts≥cutoff ⇒ rc=2 unjudgeable（不许当历史）
  三阶 变异：把 resolve_alg 的"缺键⇒repr-v1"无条件化 ⇒ 二阶第二条翻红
"""
import json
import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = os.path.join(ROOT, "tools", "sha8-verify.py")
UPD = os.path.join(ROOT, "tools", "task-update.py")
OKS, FAILS = [], []


def check(name, cond, detail=""):
    (OKS if cond else FAILS).append(name)
    print(("  ✅ " if cond else "  ❌ ") + name + (("  ← %s" % detail) if detail != "" else ""))


def canon(x):
    import hashlib
    return hashlib.sha256(json.dumps(x, ensure_ascii=False, sort_keys=True,
                                     separators=(",", ":")).encode()).hexdigest()[:8]


def write_ledger(path, rows):
    with open(path, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")


def row_with(cid, tcs, entry, ts="2026-11-29T01:00:00+08:00"):
    return {"id": cid, "status": "done", "test_cases": tcs,
            "change_history": [dict({"action": "test_cases_changed", "ts": ts}, **entry)]}


def run(led, extra=()):
    env = dict(os.environ, TASK_REGISTRY=led)
    r = subprocess.run([sys.executable, TOOL, "--json"] + list(extra), capture_output=True, text=True, env=env)
    try:
        return r.returncode, json.loads(r.stdout), (r.stdout + r.stderr)
    except Exception:
        return r.returncode, {}, (r.stdout + r.stderr)


def main():
    tmp = tempfile.mkdtemp(prefix="sha8v-")
    led = os.path.join(tmp, "reg.jsonl")
    tc0 = [{"id": "C1", "desc": "d1"}, {"id": "C2", "desc": "d2"}]

    print("一阶 正例：canon-v1 记录忠实 ⇒ 一致")
    write_ledger(led, [row_with("T-OK", tc0, {"added": [
        {"index": 1, "sha8": canon(tc0[1]), "sha8_alg": "json-canon-v1", "head": "x"}]})])
    rc, p, raw = run(led)
    check("rc=0", rc == 0, raw[-160:])
    check("ok=1 且 mismatch=0", p.get("ok") == 1 and p.get("mismatch") == 0, p)

    print("\n二阶 反例 A：sha8 被改一个字符 ⇒ 必须红（不许当绿）")
    write_ledger(led, [row_with("T-BAD", tc0, {"added": [
        {"index": 1, "sha8": "deadbeef", "sha8_alg": "json-canon-v1", "head": "x"}]})])
    rc, p, _ = run(led)
    check("rc=20", rc == 20, rc)
    check("mismatch=1", p.get("mismatch") == 1, p)

    print("\n二阶 反例 B：新行漏写 sha8_alg（ts 在 cutoff 之后）⇒ 不可判，不许解释成历史")
    write_ledger(led, [row_with("T-NOKEY", tc0, {"added": [
        {"index": 0, "sha8": canon(tc0[0]), "head": "x"}]}, ts="2026-11-29T01:00:00+08:00")])
    rc, p, _ = run(led)
    check("rc=2（不可判，不是绿）", rc == 2, rc)
    check("unjudgeable=1 且成因是 E_ALG_UNKNOWN", p.get("unjudgeable") == 1
          and "E_ALG_UNKNOWN" in json.dumps(p.get("unjudgeable_items"), ensure_ascii=False), p.get("unjudgeable"))

    print("\n二阶 反例 C：缺键但 ts 在 cutoff 之前 ⇒ 按 repr-v1 解释（历史合法）")
    write_ledger(led, [row_with("T-OLD", tc0, {"added": [
        {"index": 0, "sha8": canon(tc0[0]), "head": "x"}]}, ts="2026-11-28T10:00:00+08:00")])
    rc, p, _ = run(led)
    check("按 repr-v1 解释（不是不可判）", p.get("unjudgeable") == 0, p.get("unjudgeable"))
    check("repr-v1 复算不一致 ⇒ 归『不可复算』而不是『被篡改』",
          p.get("unreproducible_repr_v1") == 1 and p.get("mismatch") == 0, p.get("code"))

    print("\n三阶 端到端：写侧（task-update --test-cases-replace）真写 ⇒ 读侧能复算")
    e2e = os.path.join(tmp, "e2e.jsonl")
    base = {"id": "T-E2E", "status": "done", "owner_seat": "chenzhengfei",
            "created_ts": "2026-11-29T00:00:00+08:00", "updated_ts": "2026-11-29T00:00:00+08:00",
            "test_cases": [{"id": "C1", "desc": "d1"}, {"id": "C2", "desc": "d2"}]}
    write_ledger(e2e, [base])
    env = dict(os.environ, TASK_REGISTRY=e2e,
               DSH_SESSION_ID="session-f601be3a-e19a-4cdd-9925-d5f1dae074d6")
    # --test-cases-replace 是"每条一次"的语义（单条不能是数组字面量，工具会拒 E_CASES_NESTED）
    r = subprocess.run([sys.executable, UPD, "--id", "T-E2E",
                        "--test-cases-replace", json.dumps({"id": "C1", "desc": "d1"}),
                        "--reason", "e2e"], capture_output=True, text=True, env=env)
    check("写侧 rc=0", r.returncode == 0, r.stdout[-160:])
    rows = [json.loads(l) for l in open(e2e, encoding="utf-8") if l.strip()]
    has_alg = "sha8_alg" in json.dumps(rows[-1], ensure_ascii=False)
    check("写侧确实落了 sha8_alg（样本：%s）" % has_alg, has_alg, "")
    rc2, p2, raw2 = run(e2e)
    check("读侧核对到条目（checked ≥ 1）", p2.get("checked", 0) >= 1, p2.get("checked"))
    check("读侧一致（ok ≥ 1 且 mismatch=0）", p2.get("ok", 0) >= 1 and p2.get("mismatch") == 0, raw2[-200:])

    print("\n三阶 变异：把『缺键 ⇒ repr-v1』无条件化 ⇒ 反例 B 翻红")
    src = open(TOOL, encoding="utf-8").read()
    mut = os.path.join(ROOT, "tools", "_mut-sha8-%d.py" % os.getpid())
    with open(mut, "w", encoding="utf-8") as f:
        f.write(src.replace('''    if ts < ALG_KEY_CUTOFF:''', '''    if True:''', 1))
    try:
        write_ledger(led, [row_with("T-NOKEY", tc0, {"added": [
            {"index": 0, "sha8": canon(tc0[0]), "head": "x"}]}, ts="2026-11-29T01:00:00+08:00")])
        env = dict(os.environ, TASK_REGISTRY=led)
        rr = subprocess.run([sys.executable, mut, "--json"], capture_output=True, text=True, env=env)
        jj = json.loads(rr.stdout) if rr.stdout.strip().startswith("{") else {}
        check("变异体把新行漏键当历史（unjudgeable=0）⇒ 反例 B 会翻红",
              jj.get("unjudgeable") == 0, jj.get("code"))
    finally:
        os.remove(mut)

    print("\n判定：✅%d ❌%d" % (len(OKS), len(FAILS)))
    return 0 if not FAILS else 1


if __name__ == "__main__":
    sys.exit(main())
