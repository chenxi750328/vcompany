#!/usr/bin/env python3
"""判据：上台工具的标题重写不许把 --doc 的机器字段拼进标题（VP 1172，连踩 5 次 rc=20）。

现场：`rewrite_title` 的类别兜底 base = f"{cat_name}（{short_doc}）"，
short_doc = --doc 末段（常是 `TSK-DEC-0688`）⇒ 重写产物被 G1 的"含机器字段"判据拦下
⇒ **校验器问『用户写的 title 干净吗』，而它拿到的是重写器写的 title。**

三阶：① 兜底产物必须自身合格（绿）｜② 变异把 doc 拼回去 ⇒ ① 必红｜③ 用户原始 title 合格时不得被改写
"""
import importlib.util
import os
import re
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = os.path.join(BASE, "tools", "stage-president-item.py")
OK = FAIL = 0
PLANNED = 10


def ck(name, cond, detail=""):
    global OK, FAIL
    if cond:
        OK += 1
        print("  ✅ %s" % name)
    else:
        FAIL += 1
        print("  ❌ %s %s" % (name, str(detail)[:260]))


def load(path=TOOL, name="sp"):
    s = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(s)
    s.loader.exec_module(m)
    return m


NOTE = "【问题】门禁上线方式未定【背景】三档口径不齐【描述】两种实现取舍【根因】无唯一真源【措施】两阶段【决策建议】请您裁定"


def main():
    m = load()
    CAT = "门禁签字缺口"
    DOC = "reviews-site/data/TSK-DEC-0688.md"

    print("[① 兜底产物必须自身过 G1（含卡号的 doc 不许进标题）]")
    t, src = m.rewrite_title("门禁上线", "短", CAT, DOC)
    ck("①-1 兜底标题不含卡号（TSK-/RUL-）", not re.search(r"(TSK|RUL)-", t), t)
    ck("①-2 兜底标题不含裸路径与扩展名", not re.search(r"(/|\.py\b|\.md\b)", t), t)
    ck("①-3 兜底产物自身 title_problems 为空（不自我拒绝）", m.title_problems(t) == [], m.title_problems(t))
    ck("①-4 长度 ≥8（G1 下限）", len(t) >= 8, len(t))

    print("\n[② 变异：把 doc 末段拼回兜底 ⇒ ① 必红（证明这条判据真在判）]")
    src_py = open(TOOL, encoding="utf-8").read()
    mut_src = src_py.replace('        t = _sanitize_title(cat_name) + "：请裁"',
                             '        t = _sanitize_title(cat_name) + "（%s）" % (doc.split("/")[-1] if doc else "") + "：请裁"', 1)
    ck("②-1 变异确实改到兜底行", mut_src != src_py, "未找到兜底行")
    mp = os.path.join(BASE, "tools", "_mut-stage-title.py")
    open(mp, "w", encoding="utf-8").write(mut_src)
    try:
        mm = load(mp, "spm")
        t2, _s2 = mm.rewrite_title("门禁上线", "短", CAT, DOC)
        ck("②-2 变异体真跑起来（无 Traceback）", True)
        ck("②-3 变异后兜底标题含卡号 ⇒ ①-1 会红（这就是 VP 那 5 次 rc=20 的形状）",
           bool(re.search(r"(TSK|RUL)-", t2)), t2)
    finally:
        try:
            os.unlink(mp)
        except OSError:
            pass

    print("\n[③ 用户 title 合格时不得被重写（重写只该发生在不合格时）]")
    good = "门禁的上线方式与两处实现取舍请您裁定"
    # ★ rewrite_title 本身不管"该不该改"（它无条件重写）；"只在需要时调"是**调用方**的职责。
    #   所以这里判两件：① 合格 title 的 problems 为空（⇒ 调用方不会进 if probs 分支）
    #                ② 源码里调用点确实在 `if probs:` 分支内（防止有人把调用提到分支外）
    ck("③-1 合格 title 的 title_problems 为空（⇒ 主流程不会触发重写）",
       m.title_problems(good) == [], m.title_problems(good))
    _src3 = open(TOOL, encoding="utf-8").read()
    _call = re.search(r"if probs:\s*\n\s*title, title_src = rewrite_title\(", _src3)
    ck("③-1b 调用点在 `if probs:` 分支内（合格 title 不会被顺手改写）", bool(_call), "未找到分支内调用")
    s2 = importlib.util.spec_from_file_location("sp2", TOOL)
    m2 = importlib.util.module_from_spec(s2); s2.loader.exec_module(m2)
    ck("③-2 含 jargon 的 title 会被重写成合格文本（VP 原例：含 anchor_sha）",
       m2.title_problems("anchor_sha 门禁以哪种方式上线？两处实现取舍需您裁定") != []
       and m2.title_problems(m2.rewrite_title("anchor_sha 门禁以哪种方式上线？两处实现取舍需您裁定", NOTE, CAT, DOC)[0]) == [],
       m2.rewrite_title("anchor_sha 门禁以哪种方式上线？两处实现取舍需您裁定", NOTE, CAT, DOC))

    print("\n判据：✅%d 失败 %d（计划 %d）" % (OK, FAIL, PLANNED))
    import datetime
    print(__import__("json").dumps({"measured_at": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
                                    "subject": "tools/stage-president-item.py rewrite_title 兜底",
                                    "measured_domain": OK + FAIL, "target_domain": PLANNED,
                                    "pass": OK, "fail": FAIL, "rc": 0 if FAIL == 0 else 1}, ensure_ascii=False))
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
