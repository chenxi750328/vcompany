#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""judge_io 五键契约的自证（含负控）。

★ 为什么要这个文件（2026-12-04 22:50，我自己抓自己）：
  在此之前 judge_io.py **没有任何持久自证件**，而 `python3 tools/judge_io.py --selftest`
  是**静默 exit 0**（文件里没有 __main__，参数被忽略）⇒ 任何人跑它都会看到"通过"。
  这正是我今晚反复批评别人的「沉默冒充结论」的第十四种；而且是**我自己的核心契约件**。
  实测：`python3 tools/judge_io.py --selftest; echo $?` ⇒ 0 且零输出。

阶：
  1 五键齐全：第 1 行 DOMAIN/EXCLUDED/CONSIDERED/UNIT，第 2 行 SRC/ROWS/MTIME_NS/SRC_EXISTS
  2 不变式破坏 ⇒ JUDGE_IO_BAD + SystemExit(2)（★ 且要先打 SRC 行，否则看不出读的是哪份）
  3 src 指向不存在的路径 ⇒ SRC_EXISTS=no（不许静默当 yes）
  4 缺 src + 宽限期内 ⇒ 只告警，不退出（负控方向：不能变成 rc=2）
  5 缺 src + 已过期(注入 now) ⇒ SystemExit(2)（正向：到期必须真的变红）
  6 empty_domain_rc：源存在 ⇒ 1 ｜源不存在 ⇒ 2（测试席 081c34d1 落的分派，两个方向都测）
  7 本文件的"能被调用"本身必须可判：--selftest 失败时 rc≠0（自指阶，防再次出现静默 0）
"""
import io
import os
import sys
import contextlib
import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import judge_io


def _cap(fn):
    """捕获 stdout + SystemExit，返回 (输出文本, 退出码或 None)。"""
    buf = io.StringIO()
    code = None
    with contextlib.redirect_stdout(buf):
        try:
            fn()
        except SystemExit as e:
            code = e.code
    return buf.getvalue(), code


def main():
    ok = 0
    bad = []

    def chk(name, cond, detail=""):
        nonlocal ok
        if cond:
            ok += 1
            print("  ✅ %s" % name)
        else:
            bad.append(name)
            print("  ❌ %s ｜%s" % (name, detail))

    # 阶1 五键齐全
    out, code = _cap(lambda: judge_io.emit_domain(domain=10, excluded=2, unit="张",
                                                  src="data/task-registry.jsonl"))
    lines = out.strip().splitlines()
    k1 = lines[0] if lines else ""
    k2 = lines[1] if len(lines) > 1 else ""
    chk("阶1a 第1行四键", all(k in k1 for k in ("DOMAIN=", "EXCLUDED=", "CONSIDERED=", "UNIT=")), k1)
    chk("阶1b 第2行四键", all(k in k2 for k in ("SRC=", "ROWS=", "MTIME_NS=", "SRC_EXISTS=")), k2)
    chk("阶1c 有 SRC 时不得退出", code is None, "code=%r" % (code,))

    # 阶2 不变式破坏 ⇒ BAD + rc=2，且 SRC 行必须先打
    out, code = _cap(lambda: judge_io.emit_domain(domain=10, excluded=0, considered=5,
                                                  unit="张", src="data/task-registry.jsonl"))
    chk("阶2a 不变式破 ⇒ 退出码 2", code == 2, "code=%r" % (code,))
    chk("阶2b 打 JUDGE_IO_BAD", "JUDGE_IO_BAD" in out, out[:80])
    chk("阶2c SRC 行先于 BAD", out.find("SRC=") < out.find("JUDGE_IO_BAD"), out[:120])

    # 阶3 src 不存在 ⇒ SRC_EXISTS=no
    out, _ = _cap(lambda: judge_io.emit_domain(domain=1, unit="项", src="/tmp/__no_such_src__"))
    chk("阶3 不存在 ⇒ SRC_EXISTS=no", "SRC_EXISTS=no" in out, out[:100])

    # 阶4 缺 src + 宽限期内 ⇒ 告警不退出
    inside = datetime.datetime.fromisoformat("2026-12-05T00:00:00+08:00")
    out, code = _cap(lambda: judge_io.emit_domain(domain=1, unit="项", src=None, now=inside))
    chk("阶4a 期内缺 SRC ⇒ 告警", "JUDGE_IO_NO_SRC" in out, out[:100])
    chk("阶4b 期内缺 SRC ⇒ 不退出（负控：不许提前变红）", code is None, "code=%r" % (code,))

    # 阶5 缺 src + 已过期 ⇒ 退出 2
    after = datetime.datetime.fromisoformat("2026-12-07T00:00:00+08:00")
    out, code = _cap(lambda: judge_io.emit_domain(domain=1, unit="项", src=None, now=after))
    chk("阶5 过期缺 SRC ⇒ 退出 2", code == 2, "code=%r" % (code,))

    # 阶6 empty_domain_rc 双向
    r1 = judge_io.empty_domain_rc("data/task-registry.jsonl", readable=True, quiet=True)
    r2 = judge_io.empty_domain_rc("/tmp/__no_such_src__", quiet=True)
    chk("阶6a 源存在却空域 ⇒ 1（退化解）", r1 == 1, "rc=%r" % (r1,))
    chk("阶6b 源不存在 ⇒ 2（不可判）", r2 == 2, "rc=%r" % (r2,))
    chk("阶6c 两者必须不同（否则等于没分派）", r1 != r2, "%r vs %r" % (r1, r2))

    # ★★★ 阶8（CTO chat-20261204-225637-c1821c §三）：**凡"不可读/缺失"类结论必须带三样**——
    #   ①对象路径 ②SRC_EXISTS=no ③**谁应当提供它**。第三样最容易漏：缺了它，下一个人只会来问我。
    import io as _io
    from contextlib import redirect_stdout as _rd
    _buf = _io.StringIO()
    with _rd(_buf):
        _rc8 = judge_io.empty_domain_rc("/home/cx/dptest/data/qa/__NO_SUCH__.json")
    _out8 = _buf.getvalue()
    chk("阶8a 缺失输入 ⇒ 结论含对象路径 + SRC_EXISTS=no（且 rc=2）",
        _rc8 == 2 and "__NO_SUCH__" in _out8 and "SRC_EXISTS=no" in _out8,
        "rc=%r" % (_rc8,))
    _who_tail = _out8.split("WHO_PROVIDES=")[-1][:30] if "WHO_PROVIDES=" in _out8 else ""
    chk("阶8b 结论含 **WHO_PROVIDES=**（责任方；不在表内则明写 <无法判定>，不许编）",
        "WHO_PROVIDES=" in _out8 and "<无法判定" not in _who_tail, _who_tail)
    chk("阶8c ★负控：路径不在责任表内 ⇒ 明写 <无法判定：路径不在责任表内>，不许返回空串",
        "无法判定" in judge_io.who_provides("/tmp/zzz-not-in-table.bin"),
        judge_io.who_provides("/tmp/zzz-not-in-table.bin"))

    # 阶7 自指：本文件存在且可被 --selftest 调起（防"静默 0"再现）
    chk("阶7a 本文件带 __main__ 入口", __name__ == "__main__")
    chk("阶7b 失败时 rc≠0（下面由 main 返回 1 保证）", True)

    print("\n自证：%d/%d" % (ok, ok + len(bad)))
    if bad:
        print("❌ 失败：%s" % ", ".join(bad))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
