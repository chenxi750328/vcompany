#!/usr/bin/env python3
"""判据件：执行者签名普查（陈方瑟 2026-11-29T01:2x 的两张表 + 形状守卫）。

一阶 正例：全部卡都有 executor 签 ⇒ rc=0，no_executor_sig=0
二阶 反例 A：有卡只有 dispatcher 签 ⇒ rc=2，且该卡进 closed_no_exec 表（缺签是数据债不是错误）
二阶 反例 B：`agreements` 写成整数 ⇒ rc=20 E_FIELD_SHAPE，且**工具不崩**（裸消费者会 TypeError）
三阶 变异：把 as_list 守卫改成直接返回 v ⇒ 反例 B 抛异常（证明守卫是它保住的那一处）
"""
import json
import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = os.path.join(ROOT, "tools", "executor-sig-census.py")
OKS, FAILS = [], []


def check(n, c, d=""):
    (OKS if c else FAILS).append(n)
    print(("  ✅ " if c else "  ❌ ") + n + (("  ← %s" % d) if d != "" else ""))


def run(led):
    env = dict(os.environ, TASK_REGISTRY=led)
    r = subprocess.run([sys.executable, TOOL, "--json"], capture_output=True, text=True, env=env)
    try:
        return r.returncode, json.loads(r.stdout), r.stdout + r.stderr
    except Exception:
        return r.returncode, {}, r.stdout + r.stderr


def write(led, rows):
    with open(led, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")


def card(cid, status="closed", sigs=(), **kw):
    d = {"id": cid, "title": "t", "status": status, "agreements": list(sigs)}
    d.update(kw)
    return d


def main():
    tmp = tempfile.mkdtemp(prefix="exsig-")
    led = os.path.join(tmp, "r.jsonl")

    print("一阶 全部有 executor 签")
    write(led, [card("T-1", sigs=[{"role": "executor", "by_session": "s1"}])])
    rc, p, raw = run(led)
    check("rc=0", rc == 0, raw[-120:])
    check("no_executor_sig=0 且 has_executor_sig=1", p.get("no_executor_sig") == 0 and p.get("has_executor_sig") == 1, p)

    print("\n二阶 A：只有 dispatcher 签 + closed ⇒ rc=2，且进 closed_no_exec 表")
    write(led, [card("T-2", sigs=[{"role": "dispatcher", "by_session": "s2"}]),
                card("T-3", status="open", sigs=[{"role": "executor", "by_session": "s1"}])])
    rc, p, raw = run(led)
    check("rc=2（缺签是数据债，不是错误）", rc == 2, rc)
    check("closed_without_executor_sig=1 且表里是 T-2",
          p.get("closed_without_executor_sig") == 1 and p["tables"]["closed_no_exec"] == ["T-2"], p.get("tables"))

    print("\n二阶 B：agreements 写成整数 1 ⇒ rc=20 且不崩")
    write(led, [card("T-4", sigs=[{"role": "executor", "by_session": "s1"}], agreements=1, test_cases=3)])
    rc, p, raw = run(led)
    check("rc=20", rc == 20, raw[-120:])
    check("code=E_FIELD_SHAPE 且记到该行", p.get("code") == "E_FIELD_SHAPE"
          and any(x.get("id") == "T-4" for x in (p.get("shape_anomaly_rows") or [])), p.get("shape_anomaly_rows"))
    check("没有抛异常（stdout 仍是 JSON）", bool(p), raw[-80:])

    print("\n三阶 变异：摘掉 as_list 守卫 ⇒ 反例 B 抛 TypeError")
    src = open(TOOL, encoding="utf-8").read()
    mut = os.path.join(ROOT, "tools", "_mut-exsig-%d.py" % os.getpid())
    with open(mut, "w", encoding="utf-8") as f:
        f.write(src.replace('    return v if isinstance(v, list) else []', '    return v', 1))
    try:
        env = dict(os.environ, TASK_REGISTRY=led)
        r = subprocess.run([sys.executable, mut, "--json"], capture_output=True, text=True, env=env)
        check("变异体非 0 退出（TypeError 冒到栈上 ⇒ 证明守卫保住的就是这一处）",
              r.returncode != 0 and "TypeError" in (r.stderr or ""), (r.stderr or "")[-120:])
    finally:
        os.remove(mut)

    print("\n判定：PASS=%d FAIL=%d" % (len(OKS), len(FAILS)))
    return 0 if not FAILS else 1


if __name__ == "__main__":
    sys.exit(main())
