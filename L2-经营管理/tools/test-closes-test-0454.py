#!/usr/bin/env python3
"""TSK-DEL-0454 测试：47 行 test 标注、折叠排除、三数复算、冲突硬报错。"""
from __future__ import annotations

import importlib.util
import json
import pathlib
import subprocess
import sys
import tempfile

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
PASS = 0
FAIL = 0


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"PASS {name} {detail}")
    else:
        FAIL += 1
        print(f"FAIL {name} {detail}")


def load_mod(name):
    spec = importlib.util.spec_from_file_location(name, HERE / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def write(path, rows):
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")


def fixture(tmp):
    real = []
    for i in range(30):
        real.append({"ts": f"2026-10-25T00:00:{i:02d}+08:00", "doc": "d", "seq": 1,
                     "target": 1, "status": "closed", "verified_by_ag": "陈克劳",
                     "source": "RR-05-correction"})
    test = []
    for i in range(21):
        test.append({"ts": f"2026-10-28T19:00:{i:02d}+08:00", "doc": "d", "seq": 2 + i,
                     "target": 2 + i, "status": "closed", "verified_by_ag": "陈克劳",
                     "source": "RR-05-correction-test", "test": True})
    p = tmp / "closes.jsonl"
    write(p, real + test)
    return p, real, test


def main():
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="closes0454-"))
    fold = load_mod("closes-fold")
    ann = load_mod("annotate-closes-test")

    # T1 三数 30/21/1（文件级，CLI 同源）
    p, real, test = fixture(tmp)
    rows = fold.load_rows(p)
    st = fold.stats(rows)
    check("T1 克劳真实行=30", st["kelao_real_rows"] == 30, str(st["kelao_real_rows"]))
    check("T1 克劳测试行=21", st["kelao_test_rows"] == 21, str(st["kelao_test_rows"]))
    check("T1 折叠后真实行=1", st["folded_real_rows"] == 1, str(st["folded_real_rows"]))
    check("T1 含克劳总行=51", st["kelao_total_rows"] == 51, str(st["kelao_total_rows"]))
    check("T1 折叠后含克劳=22", st["folded_kelao_rows"] == 22, str(st["folded_kelao_rows"]))
    r = subprocess.run([sys.executable, str(HERE / "closes-fold.py"), "--closes", str(p),
                        "--json", "--assert-expected"], capture_output=True, text=True)
    check("T1 CLI assert rc=0", r.returncode == 0, r.stdout.strip()[-120:])

    # T2 同一行 true+false ⇒ 硬报错（重复键 / list / dict 三种形态）
    conflict_lines = [
        '{"seq": 1, "verified_by_ag": "陈克劳", "test": true, "test": false}',
        '{"seq": 1, "verified_by_ag": "陈克劳", "test": [true, false]}',
        '{"seq": 1, "verified_by_ag": "陈克劳", "test": {"a": true, "b": false}}',
    ]
    for i, line in enumerate(conflict_lines, 1):
        cp = tmp / f"conflict-{i}.jsonl"
        cp.write_text(line + "\n", encoding="utf-8")
        r = subprocess.run([sys.executable, str(HERE / "closes-fold.py"), "--closes", str(cp)],
                           capture_output=True, text=True)
        check(f"T2-{i} 冲突硬报错 rc=2", r.returncode == 2, (r.stderr or r.stdout).strip()[:120])

    # T3 折叠排除 test：test 行后到不能把真实 open 行覆盖成 closed
    t3 = tmp / "t3.jsonl"
    write(t3, [
        {"doc": "d", "seq": 1, "target": 1, "status": "open", "verified_by_ag": "陈克劳"},
        {"doc": "d", "seq": 1, "target": 1, "status": "closed", "verified_by_ag": "陈克劳", "test": True},
        {"doc": "d", "seq": 2, "target": 2, "status": "closed", "verified_by_ag": "陈克劳", "test": True},
    ])
    folded = fold.fold_rows(fold.load_rows(t3))
    check("T3 test 行不参与折叠（seq1 仍 open）", folded[("d", "1")]["status"] == "open", str(folded[("d", "1")]))
    check("T3 仅 test 的 seq2 不进入折叠", ("d", "2") not in folded, str(list(folded)))

    # T4 append-only：合成 474 行（47 目标 + 427 非目标），只改 47 行且仅追加 test
    pre = tmp / "pre.jsonl"
    pre_rows = []
    for i in range(47):
        pre_rows.append({"ts": "2026-10-28T19:00:45+08:00", "doc": "d", "seq": 300 + i,
                         "target": 300 + i, "status": "closed", "verified_by_ag": "陈克劳",
                         "source": "RR-05-correction-test"})
    for i in range(427):
        pre_rows.append({"ts": "2026-10-25T00:00:00+08:00", "doc": "d", "seq": 400 + i,
                         "target": 400 + i, "status": "closed", "verified_by_ag": "陈方弦",
                         "source": "RR-05-correction"})
    write(pre, pre_rows)
    before = pre.read_text(encoding="utf-8").splitlines(keepends=True)
    r = ann.run(pre, apply=True)
    after = pre.read_text(encoding="utf-8").splitlines(keepends=True)
    changed = [i for i, (b, a) in enumerate(zip(before, after), 1) if b != a]
    check("T4 行数仍 474", len(after) == 474 and r["targets"] == 47, str(r))
    check("T4 47 行仅追加 test、其余逐字节不变", len(changed) == 47, str(len(changed)))
    check("T4 标注后 check 通过", ann.check(pre) == {"rows": 474, "targets": 47, "missing_test_true": []},
          str(ann.check(pre)))

    # T5 serve.closed_seqs_of 排除 test，且冲突硬报错
    spec = importlib.util.spec_from_file_location("serve0454", ROOT / "reviews-site" / "serve.py")
    serve = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(serve)
    check("T5 serve 折叠排除 test", serve.closed_seqs_of([
        {"seq": 1, "target": 1, "status": "open"},
        {"seq": 1, "target": 1, "status": "closed", "test": True},
        {"seq": 2, "target": 2, "status": "closed"},
    ]) == {2}, "seq1 不应 closed")
    try:
        serve.closed_seqs_of([{"seq": 3, "status": "closed", "test": [True, False]}])
        check("T5 serve 冲突硬报错", False, "未抛错")
    except ValueError as e:
        check("T5 serve 冲突硬报错", "同时 true/false" in str(e) or "非法" in str(e), str(e)[:80])

    # T6 生产三数
    work = ROOT / "reviews-site" / "data" / "closes.jsonl"
    r = subprocess.run([sys.executable, str(HERE / "closes-fold.py"), "--closes", str(work),
                        "--json", "--assert-expected"], capture_output=True, text=True)
    check("T6 生产 30/21/1", r.returncode == 0 and '"kelao_real_rows": 30' in r.stdout
          and '"kelao_test_rows": 21' in r.stdout
          and '"folded_real_rows": 1' in r.stdout
          and '"kelao_total_rows": 51' in r.stdout, r.stdout.strip()[-200:])

    print(f"\n{'ALL PASS' if FAIL == 0 else 'FAILED'} {PASS}/{PASS + FAIL}")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
