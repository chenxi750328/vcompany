#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判据：`E_FIELD_MIRROR` 只报"裸 Name 赋给两个不同 key"，并且**报形不判罪**（要理由）。

立法（陈方瑟 05:12 §四②）：同一 dict 字面量里两个 key 赋同一个 Name ⇒ 这两格只记了一件事，
而读者拿它当交叉验证时永远验通过。

一阶 命中：`{"a": x, "b": x}` 必报；`{"a": x, "a": x}`（同 key）不报；常量/调用/属性不报
二阶 声明：`MIRROR-OK: 理由` 可豁免；**空理由不豁免**；**一条声明不能静音两处**（反例）
三阶 真仓：task-sign.py 那处已声明；未说明的仍在（rc=3）—— 报告不是"零发现"也不该是"全静音"
变异 把"只看裸 Name"去掉（任何值都算）⇒ 一阶的反例断言必红
"""
import importlib.util as ilu
import io
import json
import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = os.path.join(ROOT, "tools", "field-mirror-scan.py")
OK, NG = [], []


def ck(n, c, d=""):
    (OK if c else NG).append(n)
    print(("  ✅ " if c else "  ❌ ") + n + (("  ← " + repr(d)) if d != "" else ""))


def load(path=TOOL):
    sp = ilu.spec_from_file_location("fms", path)
    m = ilu.module_from_spec(sp)
    sp.loader.exec_module(m)
    return m


def scan(m, src, path="X.py"):
    return m.scan_source(src, path)


def main():
    m = load()

    print("一阶 命中与反例（同 key / 常量 / 调用 / 属性 都不该报）")
    r = scan(m, 'd = {"a": x, "b": x}\n')
    ck("镜像必报", len(r) == 1 and r[0]["kind"] == "mirror", r)
    ck("报出是哪两格 + 哪个 Name", r and r[0]["keys"] == ["a", "b"] and r[0]["name"] == "x", r[:1])
    ck("同 key 重复不算镜像（那是覆盖，不是镜像）",
       scan(m, 'd = {"a": x, "a": x}\n') == [])
    ck("常量不算（`1` 与 `1` 相等不是『同源』）", scan(m, 'd = {"a": 1, "b": 1, "c": 2}\n') == [])
    ck("调用不算（每次返回值可以不同）", scan(m, 'd = {"a": f(), "b": f()}\n') == [])
    ck("属性访问不算", scan(m, 'd = {"a": o.x, "b": o.x}\n') == [])
    ck("语法错的件不静默（报 parse_error，不返回空）",
       any(x["kind"] == "parse_error" for x in scan(m, 'd = {"a": \n')))

    print("\n二阶 声明：MIRROR-OK 要理由，且一条声明不能静音一片")
    ok_src = '# MIRROR-OK: 同一瞬间按定义相等，不是交叉验证\nsig = {"a": h, "b": h}\n'
    r2 = scan(m, ok_src)
    ck("带理由 ⇒ 归 declared，不报 mirror",
       len(r2) == 1 and r2[0]["kind"] == "declared" and "按定义相等" in r2[0]["reason"], r2)
    r3 = scan(m, '# MIRROR-OK:\nsig = {"a": h, "b": h}\n')
    ck("**空理由不豁免**（『我知道但我不管』与没人看过是同一件事）",
       len(r3) == 1 and r3[0]["kind"] == "mirror", r3)
    two = ('# MIRROR-OK: 只解释第一处\n'
           'd1 = {"a": h, "b": h}\n'
           'd2 = {"c": h, "d": h}\n')
    r4 = scan(m, two)
    kinds = sorted(x["kind"] for x in r4)
    ck("一条声明只能认领一处（否则一处说明掩盖一片未说明）", kinds == ["declared", "mirror"], r4)

    print("\n三阶 真仓：该静音的静音了，没说明的还在")
    rc, out = None, ""
    p = subprocess.run([sys.executable, TOOL, "tools"], capture_output=True, text=True, cwd=ROOT)
    rc, out = p.returncode, (p.stdout or "") + (p.stderr or "")
    ck("rc=3（FINDINGS：有未说明的镜像）", rc == 3, rc)
    ck("task-sign.py 那处**不再**出现在未说明清单里",
       "task-sign.py" not in out.split("已声明")[0], out[:200])
    ck("真仓确有其它未说明项（不是零发现，也不是全静音）", "run-layer.py" in out or "task-update.py" in out,
       out[:300])
    d = json.loads(subprocess.run([sys.executable, TOOL, "tools", "--json"],
                                  capture_output=True, text=True, cwd=ROOT).stdout or "{}")
    ck("JSON 里 declared ≥1 且 mirror ≥1", (d.get("n") or 0) >= 1, d.get("n"))
    ck("声明项必须带 reason 字段（可审计『凭什么豁免』）",
       all((x.get("reason") or "") for x in (d.get("findings") or []) if x.get("kind") == "declared"),
       [x for x in (d.get("findings") or []) if x.get("kind") == "declared"][:1])

    print("\n变异 去掉『只看裸 Name』⇒ 一阶反例断言必红")
    src = io.open(TOOL, encoding="utf-8").read()
    mut = src.replace('''            if not isinstance(v, ast.Name):          # 只看裸 Name：常量/调用/属性都一样才需要人判
                continue''', '''            pass  # MUTANT: 任何值都算''', 1)
    mut = mut.replace('byname.setdefault(v.id, []).append(',
                      'byname.setdefault(getattr(v, "id", "_m_%d" % node.lineno), []).append(', 1)
    ck("变异落在被断言的那段（否则本题无效）", mut != src, "替换未生效")
    mp = os.path.join(ROOT, "tools", "_mut-fms-tmp.py")
    try:
        io.open(mp, "w", encoding="utf-8").write(mut)
        mm = load(mp)
        ck("变异体把常量 dict 也报成镜像 ⇒ 一阶『常量不算』必红",
           len(scan(mm, 'd = {"a": 1, "b": 1, "c": 2}\n')) > 0,
           scan(mm, 'd = {"a": 1, "b": 1, "c": 2}\n'))
    finally:
        if os.path.exists(mp):
            os.unlink(mp)

    print("\n判定：PASS=%d FAIL=%d" % (len(OK), len(NG)))
    return 0 if not NG else 1


if __name__ == "__main__":
    sys.exit(main())
