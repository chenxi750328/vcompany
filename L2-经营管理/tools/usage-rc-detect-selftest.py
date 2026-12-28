#!/usr/bin/env python3
"""`usage_rc.detect_usage_error()` 的判据（陈方弦 2026-11-29T01:31 裁定：调用点归一并带负控）。

★ 为什么判据单独一件：`usage_rc.py` 是被 92 个件 import 的公共件，
  往它里面塞 selftest 会让每次 import 都多跑一遍；而判据必须能被单独跑红。
退出码：0 全绿｜1 判据自身坏（有断言红）
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from judge_stamp import stamp as _judge_stamp  # noqa: E402
from usage_rc import detect_usage_error as D  # noqa: E402

USAGE_STDERR = "usage: t.py [-h] --x X\nt.py: error: unrecognized arguments: --y\n"
CRASH_STDERR = ('Traceback (most recent call last):\n  File "t.py", line 1, in <module>\n'
                "ModuleNotFoundError: No module named 'zzz'\n")


def selftest():
    ok = bad = 0

    def chk(name, cond, detail="", src=None):
        nonlocal ok, bad
        _tag = (" [src=%s]" % src) if src else ""
        if cond:
            ok += 1
            print("✅ %s%s%s" % (name, ("｜" + detail) if detail else "", _tag))
        else:
            bad += 1
            print("❌ %s%s%s" % (name, ("｜" + detail) if detail else "", _tag))

    chk("① 正例：rc=2 + argparse 用法行 ⇒ E_USAGE", D(2, USAGE_STDERR) == "E_USAGE", src="arch §四")
    chk("② **负控：rc=2 + Traceback ⇒ None**（崩溃不许被洗成用法错 —— 处方正相反）",
        D(2, CRASH_STDERR) is None, "got=%r" % (D(2, CRASH_STDERR),), src="arch §四")
    chk("③ 负控：rc=2 + 什么 stderr 都没有 ⇒ None（沉默不许当用法错）", D(2, "") is None, src="自捕")
    chk("④ 域外：rc=0/1/3/64 一律 None（本函数只管 rc==2 那一格）",
        all(D(r, USAGE_STDERR) is None for r in (0, 1, 3, 4, 64)), src="自捕")
    # ★ 第一次写错（01:54）：我以为「删掉 Traceback 那行就该变 E_USAGE」，但删完剩下的
    #   `File …/ModuleNotFoundError` 里**没有任何用法形态** ⇒ 仍 None（判据是对的，fixture 错了）。
    #   真正的反事实是「把那个 token 换掉」，不是「删掉它」——删掉后判据少了两个理由，不是少了一个。
    chk("⑤ 反事实：把 `Traceback` 那个 token 换成 `usage:` ⇒ 同一份 stderr 变 E_USAGE（② 的红就靠这个 token）",
        D(2, CRASH_STDERR.replace("Traceback (most recent call last):", "usage: t.py")) == "E_USAGE", src="变体")
    chk("⑤b 带 Traceback 又带 usage ⇒ 仍 None：崩溃优先于用法错（否则真崩溃会被洗成「我打错了」）",
        D(2, CRASH_STDERR + "usage: t.py\n") is None, src="自捕")
    chk("⑥ 形态覆盖：unrecognized / required / invalid choice / usage: 四种都算",
        all(D(2, s) == "E_USAGE" for s in (
            "usage: t\n", "t: error: unrecognized arguments: --q\n",
            "t: error: the following arguments are required: --x\n",
            "t: error: argument --m: invalid choice: 'z'\n")), src="arch §四")
    chk("⑦ 大小写不敏感（不同 CLI 的大小写不同，判据不该靠写法）",
        D(2, "USAGE: t\n") == "E_USAGE" and D(2, "T: ERROR: UNRECOGNIZED ARGUMENTS: --q\n") == "E_USAGE", src="自捕")
    print("##USAGEDETECT_DONE ok=%d bad=%d%s" % (ok, bad, _judge_stamp(__file__)))
    return 0 if bad == 0 else 1


if __name__ == "__main__":
    sys.exit(selftest())
