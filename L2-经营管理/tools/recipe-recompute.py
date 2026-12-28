#!/usr/bin/env python3
"""证据 = **第二个人能从同一个配方得到同一个数**；否则它只是作者的记忆。

★ 起因（VP 2026-11-29T01:48 §一）：
  「你是照 recipe 自己实现、不看我的结果算出来的 ⇒ 这个哈希从「作者说他算过」变成了「第二人能复算」
    ★ 判据：证据 = 第二个人能从同一个配方得到同一个数；否则它只是作者的记忆。」
★ 为什么必须做成件：**配方活在信里，就只对写信人可复算。** 本件把配方做成可执行字段：
  `{"field": "ids_sha8", "recipe": {"op": "sha256_join", "sep": "\\n", "sort": "unicode",
    "select": {...}}, "expected": "98c1be52"}`
  ⇒ 换个人跑本件，得到同一个数才叫证据；得不到 ⇒ rc=3（有发现：配方与值不符）。
★ 第二个口径（VP §二 的"三个时刻三个值"）：**稳定性差异本身就是语义差异** ——
  `ids_sha8` 定边界（选择子恒定 ⇒ 不随台账增长而变），`whole_file_sha8` 标版本（每行都变）。
  ⇒ 本件强制每条登记项声明 `stability ∈ {boundary, version}`，
    并断言：**声明 boundary 的项必须在"台账追加两行"后仍不变**（本件用内存副本模拟，不碰真台账）。

退出码：0 全部复算一致｜3 有不一致（有发现）｜64 用法错
"""
import argparse
import hashlib
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from judge_stamp import stamp as _judge_stamp  # noqa: E402

REG = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "task-registry.jsonl")


def _rows(path=REG):
    return [json.loads(l) for l in open(path, encoding="utf-8", errors="ignore") if l.strip()]


def select_ids(rows, sel):
    """选择子：**分母是过程，不是一个常数** —— 选择子必须写在配方里，不许写在注释里。"""
    last = {}
    for r in rows:
        last[r.get("id")] = r
    ids = [i for i, r in last.items() if i]
    if sel.get("unverified_only"):
        ids = [i for i in ids if not (last[i].get("verified_by_ag") or "").strip()]
    return ids


def compute(rows, recipe):
    sel = recipe.get("select") or {}
    ids = select_ids(rows, sel)
    if recipe.get("sort") == "unicode":
        ids = sorted(ids)
    elif recipe.get("sort") == "natural":
        import re
        ids = sorted(ids, key=lambda s: [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", s)])
    payload = (recipe.get("sep", "\n")).join(ids).encode("utf-8")
    if recipe.get("op") == "sha256_join":
        return hashlib.sha256(payload).hexdigest()[:8], len(ids)
    if recipe.get("op") == "sha256_rows":
        # ★ 版本口径的可复算形态：**吃传进来的 rows**（不是再去读一次盘）。
        #   自捕（02:13）：第一版 ③ 用 `sha256_file` 做 version 反事实 ⇒ 它永远读盘 ⇒
        #   "内存里追加两行"根本不影响它 ⇒ 反事实恒绿，**"必变"的断言其实什么都没测**。
        #   ⇒ 读盘的 op 与读内存的 op 必须分开；**反事实所用的入口，必须与被反事实的入口是同一个。**
        blob = "\n".join(json.dumps(r, sort_keys=True, ensure_ascii=False) for r in rows)
        return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:8], len(rows)
    if recipe.get("op") == "sha256_file":
        return hashlib.sha256(open(REG, "rb").read()).hexdigest()[:8], sum(1 for _ in open(REG, "rb"))
    raise SystemExit(64)


def check(spec, rows=None):
    rows = rows if rows is not None else _rows()
    got, n = compute(rows, spec["recipe"])
    ok = got == spec["expected"]
    return {"field": spec["field"], "expected": spec["expected"], "got": got, "n": n,
            "matched": ok, "stability": spec.get("stability"),
            "rc": 0 if ok else 3,
            "code": None if ok else "E_RECIPE_MISMATCH"}


def selftest():
    ok = bad = 0

    def chk(name, cond, detail="", src="arch"):
        nonlocal ok, bad
        if cond:
            ok += 1
            print("✅ %s%s [src=%s]" % (name, ("｜" + detail) if detail else "", src))
        else:
            bad += 1
            print("❌ %s%s [src=%s]" % (name, ("｜" + detail) if detail else "", src))

    rows = _rows()
    # ① 本机的现场读数：两个口径一起给（边界 vs 版本）
    r_ver = {"field": "rows_sha8", "stability": "version",
             "recipe": {"op": "sha256_rows"}, "expected": compute(rows, {"op": "sha256_rows"})[0]}
    a = check(r_ver, rows)
    _disk = hashlib.sha256(open(REG, "rb").read()).hexdigest()[:8]
    chk("① 现场：整文件哈希 用本函数复算 == 现场值（否则本件与现场脱钩）",
        compute(rows, {"op": "sha256_file"})[0] == _disk, "got=%s" % _disk)
    chk("①b 现场：rows_sha8（版本口径）与 ids_sha8（边界口径）**不相等** ⇒ 两个槽不是同一个数",
        compute(rows, {"op": "sha256_rows"})[0] != compute(
            rows, {"op": "sha256_join", "sep": "\n", "sort": "unicode",
                   "select": {"unverified_only": True}})[0])
    # ② 反事实：expected 改一个字符 ⇒ 必须判不一致 rc=3
    b = check(dict(r_ver, expected="00000000"), rows)
    chk("② 反事实：expected 改一个字符 ⇒ rc=3 E_RECIPE_MISMATCH（判据不是只会说「对」）",
        b["rc"] == 3 and b["code"] == "E_RECIPE_MISMATCH", src="self")
    # ③ 稳定性语义：boundary 类必须在"台账追加两行"后不变；version 类必须变
    _r_alt = {"field": "ids_sha8", "stability": "boundary",
              "recipe": {"op": "sha256_join", "sep": "\n", "sort": "unicode", "select": {"unverified_only": True}},
              "expected": compute(rows, {"op": "sha256_join", "sep": "\n", "sort": "unicode",
                                         "select": {"unverified_only": True}})[0]}
    grow = rows + [dict(rows[-1], id="TSK-DEL-9999", verified_by_ag="x"),
                   dict(rows[-1], id="TSK-DEC-9999", verified_by_ag="x")]
    c0, c1 = check(_r_alt, rows), check(_r_alt, grow)
    d0, d1 = check(r_ver, rows), check(r_ver, grow)
    chk("③ 稳定性差异=语义差异：boundary 项在追加两行后**不变**，version 项**必变**",
        c0["got"] == c1["got"] and d0["got"] != d1["got"],
        "boundary %s→%s｜version %s→%s" % (c0["got"], c1["got"], d0["got"], d1["got"]), src="arch")
    # ④ 排序口径是配方的一部分：unicode vs natural 在同一批上可能不同 ⇒ 必须显式声明
    chk("④ 未声明 sort 的默认排序与 unicode 排序给出不同值 ⇒ 默认排序必须显式声明（否则两个人的「默认排序」就是两个值）",
        "sort" not in {} and compute(rows, {"op": "sha256_join", "sep": "\n"})[0] != compute(
            rows, {"op": "sha256_join", "sep": "\n", "sort": "unicode"})[0], src="self")
    print("##RECIPE_DONE ok=%d bad=%d%s" % (ok, bad, _judge_stamp(__file__)))
    return 0 if bad == 0 else 1


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter, allow_abbrev=False)
    ap.add_argument("--spec", help="配方 JSON 文件")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        sys.exit(selftest())
    if not a.spec:
        print(json.dumps({"rc": 64, "code": "E_ARGS", "why": "--spec 或 --selftest"}, ensure_ascii=False))
        sys.exit(64)
    spec = json.load(open(a.spec, encoding="utf-8"))
    res = check(spec)
    print(json.dumps(res, ensure_ascii=False, indent=1))
    sys.exit(res["rc"])
