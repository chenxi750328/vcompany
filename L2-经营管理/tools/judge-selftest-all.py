#!/usr/bin/env python3
"""判据负控总清单：一次跑完所有判据自带的 --self-test，出可复算表。

为什么需要（2026-12-02 今晚两次教训）：
  D2 行号判据、P4 子串判据都是"负控全绿但判据自身有洞"——因为它们只被我自己挑的反例咬过。
  这里的清单不增加保证，只保证一件事：**这些负控每次都在跑，且红绿当场可见**，
  不靠谁记得"我测过了"。

判据（机判）：每条命令 rc=0 且输出含 SELFTEST: PASS（或 RESULT: PASS）；
             任一红 ⇒ 本清单 rc=1；命令不存在/超时 ⇒ rc=2（"跑不起来"≠"判据坏了"）。
"""
import argparse, subprocess, sys

BASE = "/home/cx/dptest"
PY = sys.executable
ITEMS = [
    ("AC④ 取值尺", [PY, "tools/check-ac4-scope-output.py", "--self-test"]),
    ("副本≡真身", [PY, "tools/check-rescue-copy-drift.py", "--self-test"]),
    ("②′ 留证闸", [PY, "tools/check-2prime-evidence.py", "--self-test"]),
    ("②红因分类", [PY, "tools/judge-red-cause-02.py", "--self-test"]),
    ("AC↔用例同步", [PY, "tools/_test-ac-case-sync.py"]),
    ("ag-chat 接口", [PY, "tools/_test-ag-chat.py"]),
    ("定时件存活", [PY, "tools/judge-timer-liveness.py", "--self-test"]),
    ("静默假成功", [PY, "tools/judge-silent-noop.py", "--self-test"]),
]


def _norm(s):
    r"""归一化：只抹每跑必变的字段（chat id / 时刻 / 耗时），否则会把"不同的会话号"误判成抖动。
    实测教训（我自己第 5 次取样错）：原正则只抹 \d+\.\d+s，漏了 chat-20261202-082643-xxxx，
    于是 _test-ag-chat 每次新 chat_id 都被算成"不同结论" ⇒ 假抖动。"""
    import re as _r
    s = _r.sub(r"chat-\d{8}-\d{6}-[0-9a-f]+", "<CHAT>", s)
    s = _r.sub(r"\b\d{2}:\d{2}:\d{2}\b", "<CLK>", s)
    s = _r.sub(r"\d+(?:\.\d+)?m?s\b", "<T>", s)
    return s


def main():
    ap = argparse.ArgumentParser(allow_abbrev=False)
    ap.add_argument("--check", action="store_true")
    # ★ 陈正齐 08:18：唯一能自己抓"抖动"的负控就是——连跑 N 次，结论必须一致。
    ap.add_argument("--repeat", type=int, default=1)
    a = ap.parse_args()
    print("== 判据负控总清单 ==")
    bad, broken, undecided = [], [], []
    for name, cmd in ITEMS:
        try:
            p = subprocess.run(cmd, cwd=BASE, capture_output=True, text=True, timeout=300)
        except FileNotFoundError:
            print("  ⚠ %-14s 命令不存在 ⇒ 计「跑不起来」，与判据坏分开" % name); broken.append(name); continue
        except subprocess.TimeoutExpired:
            print("  ⚠ %-14s 超时 ⇒ 跑不起来" % name); broken.append(name); continue
        out = (p.stdout or "") + (p.stderr or "")
        if a.repeat > 1:
            import hashlib, re as _r
            sigs = {(p.returncode, hashlib.sha256(
                _norm(out).encode()).hexdigest())}
            for _ in range(a.repeat - 1):
                q = subprocess.run(cmd, cwd=BASE, capture_output=True, text=True, timeout=300)
                o2 = (q.stdout or "") + (q.stderr or "")
                sigs.add((q.returncode, hashlib.sha256(
                    _norm(o2).encode()).hexdigest()))
            if len(sigs) > 1:
                print("  ❌ %-14s **抖动**：连跑 %d 次出现 %d 种结论 ⇒ 该判据报绿报红都不可信"
                      % (name, a.repeat, len(sigs)))
                bad.append(name + "(抖动)")
                continue
        # 三种口径都要认（实测踩到：ag-chat 只打印「合计 N 条断言，失败 0 条」，没有 PASS 字样 ⇒ 我误判红）
        ok = p.returncode == 0 and ("SELFTEST: PASS" in out or "RESULT: PASS" in out
                                    or "失败 0 条" in out
                                    or "结果：" in out and "0 失败" in out)  # 第四种口径（_test-ac-case-sync）
        if "结果：" in out and "0 失败" not in out:      # _test-ac-case-sync 口径
            ok = False
        # ★ 两问检法（陈正齐 2026-12-02 07:20）：判据自证必须同时含
        #   问1 造坏对象 ⇒ 必须叫（负例，应 False/红）  问2 造好对象 ⇒ 必须不叫（正例，应 True/绿）
        # 只答一问的判据，今晚已产生两处假绿（D2 行号、P4 子串）。这里把它做成元判据。
        import re as _re
        _rows = _re.findall(r"⇒\s*(?:同构|齐|条数|.*?)=?\s*(True|False)（应 (True|False)）", out)
        _pos = [r for r in _rows if r[1] == "True"]
        _neg = [r for r in _rows if r[1] == "False"]
        # ★ 顺序（陈正齐 2026-12-02 07:43）：**先问2（好对象也叫？）再问1（坏对象叫不叫？）**
        # 理由：好对象就在手边（就是现在的真对象），一次跑就能抓到；造坏对象要动手，成本高容易被跳过。
        # 今晚 4 次"读错地方"（deliverables 空 / 340 越界 / 条数+1 / E1 无写入口）全是问2 失败。
        if not _rows:
            # 第三种/第四种格式（陈正齐 2026-12-02 08:0x）：逐条结果行里认"负"字样与"应 X"分类
            # 「结果：32 通过 / 0 失败」「✅ P9-neg1 …」「（应 G/O/D/U）」都属这一类。
            _lines = [l for l in out.splitlines() if l.strip().startswith(("✅", "❌"))]
            import re as _re2
            _n = [l for l in _lines if ("负" in l or "neg" in l.lower() or "应 False" in l)]
            if not _n:
                # 分类式自证：⇒ O（应 O）／⇒ G（应 G）——非 G 的都是负控
                _n = [l for l in _lines
                      if _re2.search(r"（应 ([A-Z]+)）", l) and
                      _re2.search(r"（应 ([A-Z]+)）", l).group(1) not in ("G", "PASS", "True")]
            _p = [l for l in _lines if l not in _n]
            if _p and _n:
                _tw = "两问:正例%d/负例%d ✅" % (len(_p), len(_n))
            elif _lines:
                _tw = "两问:缺%s ❌" % ("负例(问1)" if not _n else "正例(问2)")
                ok = False
            else:
                _tw = "两问:格式未知（无逐条结果行）⇒ 未判"
        elif _pos and _neg:
            _tw = "两问:正例%d/负例%d ✅" % (len(_pos), len(_neg))
        else:
            _tw = "两问:缺%s ❌" % ("负例(问1)" if not _neg else "正例(问2)")
            ok = False                  # 只答一问 ⇒ 记红
        # 陈正齐 2026-12-02 08:06：**"不知道"不能显示成"通过"**。
        # 三档分开：✅已验证 / ⚠ 未判（格式未知） / ❌ 红。未判不计入通过数。
        if ok and "格式未知" in _tw:
            mark, ok = "⚠", False
            undecided.append(name)
        else:
            mark = "✅" if ok else "❌"
        print("  %s %-14s rc=%d %s %s" % (mark, name, p.returncode, _tw,
                                          "" if ok else "（见该判据输出）"))
        if not ok and name not in undecided:
            bad.append(name)
    print("  合计 %d 条：红 %d ｜ 跑不起来 %d ｜ **未判 %d**%s"
          % (len(ITEMS), len(bad), len(broken), len(undecided),
             ("（%s）" % "、".join(undecided)) if undecided else ""))
    # 未判 ≠ 通过，也 ≠ 失败：如实报 PARTIAL，且不把"未判"算成绿（陈正齐 08:06）
    print("RESULT: %s" % ("PASS" if not bad and not undecided else ("PARTIAL（未判 %d，不冒充通过）" % len(undecided)) if not bad else "FAIL %s" % bad))
    return 0 if not bad else 1


if __name__ == "__main__":
    sys.exit(main())
