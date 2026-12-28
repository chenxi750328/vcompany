#!/usr/bin/env python3
"""判据件：遗留字段死亡证明 + 字段"空"的四档（陈方弦 2026-11-29T01:20 两条判据）。

一阶 正例：构造台账，同一字段三种形态各 N 个 ⇒ 四档计数正确（键不存在/None/空串/有值）
二阶 反例 A：登记表缺 deprecated_at ⇒ rc=20 E_DEATH_CERT_INCOMPLETE
二阶 反例 B：登记了未解释的写入点 ⇒ rc=20 E_WRITER_FOUND（"有写者就不是遗留字段"）
二阶 反例 C：写入点已逐点解释为别的层（case/报表/夹具）⇒ rc=0（不许把同名不同层判成一物）
三阶 变异：把 find_writers 的层过滤摘掉（把"已知写入点"当不存在）⇒ 反例 C 翻红
"""
import json
import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = os.path.join(ROOT, "tools", "legacy-fields.py")
OKS, FAILS = [], []


def check(n, c, d=""):
    (OKS if c else FAILS).append(n)
    print(("  ✅ " if c else "  ❌ ") + n + (("  ← %s" % d) if d != "" else ""))


def run(led, reg, *args):
    env = dict(os.environ, LEGACY_LEDGER=led, LEGACY_REGISTRY=reg)
    r = subprocess.run([sys.executable, TOOL, "--json"] + list(args), capture_output=True, text=True, env=env)
    return r.returncode, r.stdout + r.stderr


def main():
    tmp = tempfile.mkdtemp(prefix="legacy-")
    led = os.path.join(tmp, "reg.jsonl")
    reg = os.path.join(tmp, "legacy.jsonl")
    rows = [{"id": "A"}, {"id": "B", "f": None}, {"id": "C", "f": ""}, {"id": "D", "f": "x"}]
    with open(led, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")

    print("一阶 四档计数")
    rc, out = run(led, reg, "--census", "f", "--layer", "top")
    try:
        j = json.loads(out[out.index("{"):])
    except Exception:
        j = {}
    check("rc=0", rc == 0, rc)
    check("键不存在=1 / None=1 / 空串=1 / 有值=1",
          (j.get("absent"), j.get("none"), j.get("empty"), j.get("value")) == (1, 1, 1, 1), j)

    print("\n二阶 A：登记缺 deprecated_at ⇒ E_DEATH_CERT_INCOMPLETE")
    with open(reg, "w", encoding="utf-8") as f:
        f.write(json.dumps({"field": "f", "layer": "top", "migrated_to": "g", "writer": "none",
                            "reader": "none"}, ensure_ascii=False) + "\n")
    rc, out = run(led, reg, "--check")
    check("rc=20 且报 E_DEATH_CERT_INCOMPLETE", rc == 20 and "E_DEATH_CERT_INCOMPLETE" in out, out[-120:])

    print("\n二阶 B：有未解释写入点 ⇒ E_WRITER_FOUND")
    with open(reg, "w", encoding="utf-8") as f:
        f.write(json.dumps({"field": "evidence_ref", "layer": "top", "deprecated_at": "x",
                            "migrated_to": "case.evidence_ref", "writer": "none", "reader": "none",
                            "note": "n"}, ensure_ascii=False) + "\n")
    rc, out = run(led, reg, "--check")
    check("rc=20 且报 E_WRITER_FOUND（同名写入点未解释）", rc == 20 and "E_WRITER_FOUND" in out, out[-160:])

    print("\n二阶 C：写入点逐点解释（case/报表/夹具层）⇒ rc=0（不许一物两名判成一物）")
    ent = {"field": "evidence_ref", "layer": "top", "deprecated_at": "x", "migrated_to": "case.evidence_ref",
           "writer": "none", "reader": "none", "note": "n",
           "writer_sites_known": [{"site": s, "why": "另一层"} for s in
                                 ("tools/task-amend.py:240", "tools/step1-vp-dispatch-check.py:80",
                                  "tools/task-field-source.py:99", "tools/task-mark-legacy-closure.py:85",
                                  "tools/task-mark-legacy-closure.py:154", "tools/test-cases-ts-third-state.py:14")]}
    with open(reg, "w", encoding="utf-8") as f:
        f.write(json.dumps(ent, ensure_ascii=False) + "\n")
    rc, out = run(led, reg, "--check")
    check("rc=0", rc == 0, out[-200:])

    print("\n三阶 变异：把'已知写入点'一律忽略 ⇒ 二阶 C 翻红")
    src = open(TOOL, encoding="utf-8").read()
    mut = os.path.join(ROOT, "tools", "_mut-legacy-%d.py" % os.getpid())
    with open(mut, "w", encoding="utf-8") as f:
        # 变异体要跟着判据改：登记键已从「文件:行号」改为「文件」，
        # 旧的替换串再也匹配不上 ⇒ 变异体等于原件 ⇒ 这条断言会假绿（今晚第 N 次"切片变了判据没变"）。
        _patched = src.replace(
            'known = {str(k.get("site")).split(":")[0]: k.get("why") for k in (e.get("writer_sites_known") or [])}',
            "known = {}", 1)
        assert _patched != src, "变异替换串失效：判据改了而变异体没改 ⇒ 这条断言没有牙"
        f.write(_patched)
    try:
        env = dict(os.environ, LEGACY_LEDGER=led, LEGACY_REGISTRY=reg)
        r = subprocess.run([sys.executable, mut, "--check"], capture_output=True, text=True, env=env)
        check("变异体判 rc=20（证明反例 C 有效）", r.returncode == 20, r.returncode)
    finally:
        os.remove(mut)

    print("\n判定：PASS=%d FAIL=%d" % (len(OKS), len(FAILS)))
    return 0 if not FAILS else 1


if __name__ == "__main__":
    sys.exit(main())
