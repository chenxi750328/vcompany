#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判据：`_judge_guard.mutation_bites` / `mutation_before_read` 两个守卫本身。

★ 起因（陈方瑟 chat-20261129-051735 §五/§六）：
  我 ⑫-5e 的变异打在 `stricter = len(_ids_mr | _ids_ap)`，而 ⑫-5c 读的是它**上一行**的 `_overlap`
  ⇒ 变异体与原件在 5c 的眼里同形（她实测：变异体 stricter.n=17 而 overlap.n 仍是 0）⇒ 5c 照样绿。
  她给的口径：**变异位置必须早于断言读取点**；判别法：变异后把断言读的那个值打印出来。

本判据证明三件事：
  ① `mutation_bites` 对"同形"和"变了"两种情形给出相反结论（否则它自己也是装饰）；
  ② `mutation_before_read` 能判出上游/同行/下游三种位置；
  ③ **用真实文件复现她的结论**：拿 doc-field-census.py 里旧 ⑫-5e 的变异锚点与 5c 的读取锚点比，
     必须判"在下游" —— 这条把别人的实测变成可重复的机检，而不是留在信里。
"""
import json
import os
import sys

BASE = "/home/cx/dptest"
sys.path.insert(0, os.path.join(BASE, "tools"))
import _judge_guard as G  # noqa: E402

OK = FAIL = 0


def ck(name, cond, detail=""):
    global OK, FAIL
    if cond:
        OK += 1
        print("  ✅ %s" % name)
    else:
        FAIL += 1
        print("  ❌ %s  %s" % (name, str(detail)[:300]))


def main():
    print("\n[① mutation_bites：同形必须报 False，变了必须报 True]")
    ok1, m1 = G.mutation_bites("同形", 0, 0)
    ck("①-1 原件/变异体读到同一个值 ⇒ ok=False（并直说是『变异没打到上游』）",
       ok1 is False and "同形" in m1, m1)
    ok2, m2 = G.mutation_bites("变了", 0, 16)
    ck("①-2 读到不同值 ⇒ ok=True", ok2 is True, m2)
    ok3, _ = G.mutation_bites("同形但都是 16", 16, 16)
    ck("①-3 判据不是「看是不是 0」：16→16 也报 False（避免凑巧成立）", ok3 is False, _)

    print("\n[② mutation_before_read：上游 / 同行 / 下游 三态]")
    src = "a = 1\n_probe = f(x)\nassert _probe\n"
    oku, mu = G.mutation_before_read(src, "f(x)", "assert _probe", "上游")
    ck("②-1 变异在读取点之前 ⇒ ok", oku is True, mu)
    oks, ms = G.mutation_before_read(src, "_probe = f(x)", "_probe = f(x)", "同行")
    ck("②-2 同一行 ⇒ ok（这一行就是那个值的生产者；第一版写成严格小于，自己红了）",
       oks is True, ms)
    okd, md = G.mutation_before_read("assert _probe\n_probe = f(x)\n", "f(x)", "assert _probe", "下游")
    ck("②-3 变异在读取点之后 ⇒ 不 ok（值已被算完缓存）", okd is False, md)
    okn, mn = G.mutation_before_read(src, "不存在的锚点", "assert _probe", "缺锚")
    ck("②-4 锚点找不到 ⇒ 不 ok（不许静默当通过）", okn is False, mn)

    print("\n[③ 用真实文件复现陈方瑟的结论：旧 ⑫-5e 的变异在 5c 的下游]")
    census = os.path.join(BASE, "tools", "doc-field-census.py")
    src_c = open(census, encoding="utf-8").read()
    # 旧 ⑫-5e 的变异锚点（判据里用来 replace 的那串）与 ⑫-5c 真正读的值：
    ok5e, msg5e = G.mutation_before_read(
        src_c, "stricter = len(_ids_mr | _ids_ap)", "_overlap = sorted(_ids_mr & _ids_ap)",
        "旧 ⑫-5e vs ⑫-5c")
    ck("③-1 机检判出「旧 ⑫-5e 的变异落在 ⑫-5c 读取点之后」⇒ 她的实测在判据里可重复",
       ok5e is False, msg5e)
    # 新 ⑫-5f：直接变异 _overlap 那一行 ⇒ 必须判上游/同行
    ok5f, msg5f = G.mutation_before_read(
        src_c, "_overlap = sorted(_ids_mr & _ids_ap)", "_overlap = sorted(_ids_mr & _ids_ap)",
        "新 ⑫-5f vs ⑫-5c")
    ck("③-2 新 ⑫-5f（变异 _overlap 那一行）被判同行/上游 ⇒ 打到了 5c 的输入上",
       ok5f is True, msg5f)
    ck("③-3 两个锚点在文件里都真实存在（否则 ③-1/③-2 是空转）",
       "stricter = len(_ids_mr | _ids_ap)" in src_c
       and "_overlap = sorted(_ids_mr & _ids_ap)" in src_c, None)

    print("\n[④ 判据 ⑫-5f 已在被测判据件里生效（不只看守卫，看它用上了没有）]")
    jf = open(os.path.join(BASE, "tools", "_test-doc-field-0670.py"), encoding="utf-8").read()
    ck("④-1 _test-doc-field-0670.py 里确实用了 mutation_bites", "mutation_bites" in jf, None)
    ck("④-2 且 ⑫-5f 会真的把 & 改成 | 造变异", "_ids_mr | _ids_ap" in jf, None)
    ck("④-3 ⑫-5c 的名字里已标明它是「结构定理」（不许再把恒真式伪装成数据判据）",
       "结构定理" in jf, None)

    print("\n[⑤ 字符串级判据必须先剥注释/字符串：陈正齐 11:42 实测，我复算）]")
    import re as _re
    _src = open(os.path.join(BASE, "tools", "strata-mutex-gate.py"), encoding="utf-8").read()
    _naive = {int(x) for x in _re.findall(r"return (\d+)", _src)}
    _clean = G.rc_literals(_src, anchored=False)
    ck("⑤-1 未剥注释的朴素正则确实会抓到注释里的值（复现他的 {0,1,3,7}）",
       3 in _naive, sorted(_naive))
    ck("⑤-2 剥掉注释后只剩真的 return（{0,1,7}），3 消失（那是 :62 注释里的『本行原为 return 3』）",
       _clean == {0, 1, 7}, sorted(_clean))
    ck("⑤-3 字符串字面量里的 return 也被剥（字符串里的数字不是发射码）",
       G.rc_literals('x = "return 5"\nreturn 0\n', anchored=False) == {0}, None)
    ck("⑤-4 docstring 里的 return 也被剥",
       G.rc_literals('def f():\n    """return 9"""\n    return 2\n', anchored=False) == {2}, None)
    ck("⑤-5 剥噪声不吞换行（行号仍可对齐 —— 否则「这一行在哪」就答不出来了）",
       G.strip_py_noise(_src).count("\n") == _src.count("\n"),
       (G.strip_py_noise(_src).count("\n"), _src.count("\n")))
    # 变异：把 strip_py_noise 变成恒等 ⇒ ⑤-2 必红
    # ★ 第一版这里判的是**被测量的件**（strata-mutex-gate.py）里有没有 strip_py_noise ⇒ 必然 False，
    #   于是 ⑤-6 恒红。锚点要在**守卫件**里找 —— 锚点选错与变异没落地，在输出上都是"这条红"。
    _guard_src = open(os.path.join(BASE, "tools", "_judge_guard.py"), encoding="utf-8").read()
    _okanc = "def strip_py_noise(src):" in _guard_src
    _mp = os.path.join(BASE, "tools", "_mut_guard_strip.py")
    try:
        open(_mp, "w", encoding="utf-8").write(
            _guard_src.replace("def strip_py_noise(src):",
                               "def strip_py_noise(src):\n    return src  # MUTANT", 1))
        import importlib.util as _iu
        _sp = _iu.spec_from_file_location("_g_mut", _mp)
        _mg = _iu.module_from_spec(_sp)
        _sp.loader.exec_module(_mg)
        ck("⑤-6 变异（剥噪声变恒等）⇒ 又抓到 3 ⇒ ⑤-2 的绿由剥噪声这步产生",
           _okanc and _mg.rc_literals(_src, anchored=False) == _naive, sorted(_mg.rc_literals(_src, anchored=False)))
    finally:
        if os.path.exists(_mp):
            os.unlink(_mp)

    print("\n判据：✅%d ❌%d" % (OK, FAIL))
    print(json.dumps({"judge_ok": FAIL == 0, "cases_ok": OK, "cases_fail": FAIL,
                      "subject": "tools/_judge_guard.py@mutation-bites",
                      "by": {"tool": os.path.basename(__file__)}}, ensure_ascii=False))
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
