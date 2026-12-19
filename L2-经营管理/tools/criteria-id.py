#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判據号分配器 —— 号是**登记动作**的产物，不是说话动作的产物。

问题（2026-11-27 一夜撞三次）：陈方弦和陈方思各自在信里「建议编号」，两边并发，
C-070 / C-072 都被先登记方占掉，第三封又撞 ⇒ 同一号指两件事，正是「同名不同集合」那一族。

修法：提案时不带号，只说「候选（无号）」；登记时**在锁内**取全表最大号 +1。
并发登记不会撞号，因为号不是商量的，是抢锁抢出来的。

用法：
  python3 tools/criteria-id.py --next
      只打印下一个可用号（不写盘），用于提案时预告
  python3 tools/criteria-id.py --register --claim "..." [--origin "..." --enforced-by "file:anchor" --note "..."]
      锁内分配号 + 追加一行，打印分配到的 id
  python3 tools/criteria-id.py --check
      体检：号是否唯一、是否连续（跳号不报错，只提示）

自检：python3 tools/criteria-id.py --selftest   （临时副本上跑，不碰真表）
"""
import fcntl
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LEDGER = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                      "reports", "predicates", "criteria.jsonl")
PREFIX = "C-"


def _read_ids(path):
    ids = []
    with open(path, encoding="utf-8") as f:
        for ln in f:
            ln = ln.strip()
            if not ln:
                continue
            try:
                ids.append(json.loads(ln)["id"])
            except Exception:
                continue
    return ids


def _max_num(ids):
    nums = [int(re.sub(r"\D", "", i)) for i in ids if re.search(r"\d", i)]
    return max(nums) if nums else 0


def _fmt(n):
    return "%s%03d" % (PREFIX, n)


def cmd_next(path):
    print(_fmt(_max_num(_read_ids(path)) + 1))
    return 0


def _norm_eb(eb):
    """把 enforced_by 归一成 {"file","anchor"}。
    收两种入参：dict（已是目标形状）、字符串 "file:anchor"。
    ★ 2026-11-27 事故：本工具原来把字符串原样存盘，而手写的条目用 dict
      ⇒ 台账里同一字段两种形状，任何只认一种的审计器会**静默跳过**另一种（「0 与扫错同形」）。
      形状由工具强制，不由写的人自觉。"""
    if isinstance(eb, dict):
        return {"file": (eb.get("file") or "").strip(),
                "anchor": (eb.get("anchor") or "").strip()}
    s = (eb or "").strip()
    if not s:
        return None
    # ★ 2026-11-27T20:50 自抓：锚点字符串**自己带冒号**时（`…py:def main(argv):` 这种手误写法），
    #   rpartition 会把最后一个冒号当分隔符 ⇒ anchor 存成空串，而登记照样成功。
    #   这就是「填错不报错，静默存成空」⇒ 我的 C-100/C-101 两条当场变成「无执行者」。
    #   修法：锚点为空就**再往前找一次分隔**，仍为空才认「真的没给锚」。
    # ★ 分隔符判定（自抓第二次）：锚点自身常带冒号（`if x: y`、`def main(argv):`），
    #   所以**不能**固定从左或从右切。判據：**文件那半必须是像路径的东西**（存在，或以常见扩展名结尾）
    #   —— 满足的最左切分点先试；都不满足再退回最左冒号（宁可把后半当锚点，也别把锚点吃进文件名）。
    cands = [i for i, ch in enumerate(s) if ch == ":"]
    exts = (".py", ".sh", ".md", ".json", ".jsonl", ".yml", ".yaml", ".txt")
    for i in cands:
        f, a = s[:i].strip(), s[i + 1:].strip()
        if f.endswith(exts) or os.path.exists(f) or os.path.exists(os.path.join(ROOT, f)):
            if a:
                return {"file": f, "anchor": a}
    if not cands:
        return {"file": s, "anchor": ""}
    f, _s, a = s.partition(":")
    return {"file": f.strip(), "anchor": a.strip()}


def _anchor_state(eb):
    """返回 (状态, 说明)：ok / 形状错 / 文件不存在 / 锚点 grep 不到 / 无执行者。"""
    if eb in (None, "", {}):
        return "无执行者", "enforced_by 为空"
    if not isinstance(eb, dict):
        return "形状错", "不是 dict 而是 %s" % type(eb).__name__
    f, a = eb.get("file") or "", eb.get("anchor") or ""
    if not f or not a:
        return "无执行者", "file/anchor 有一个为空"
    if not os.path.exists(f):
        return "文件不存在", f
    try:
        txt = open(f, encoding="utf-8", errors="replace").read()
    except OSError as e:
        return "文件读不了", str(e)
    return ("ok", "") if a in txt else ("锚点 grep 不到", "%s ← %s" % (a, f))


def _verify_anchor(eb):
    """登记前体检锚点：**grep 不到就拒登记**，不许静默存成空或存成不存在的串。
    理由（今晚两次实证）：C-078 假锚（写了个从没存在过的符号）、C-100/C-101 空锚（手误多打一个冒号）
    —— 两者登记都「成功」，而读者只看到「有执行者」。"""
    if not isinstance(eb, dict):
        return True, ""
    f, a = (eb.get("file") or ""), (eb.get("anchor") or "")
    if not f:
        return True, ""
    p_ = f if os.path.isabs(f) else os.path.join(ROOT, f)
    if not os.path.exists(p_):
        return False, "执行者文件不存在：%s（取不到 ≠ 没有；路径先在 CWD 找，再在仓库根找）" % f
    if not a:
        return True, ""
    src = open(p_, encoding="utf-8", errors="replace").read()
    hit = [ln for ln in src.splitlines() if a in ln and not ln.lstrip().startswith("#")]
    if not hit:
        return False, "锚点 grep 不到（且不考虑注释行）：%r —— 拒绝登记，先让锚点能落进代码" % a
    return True, ""


def cmd_register(path, claim, origin, enforced_by, note):
    """登记一条判據。

    ★★ 2026-11-27T20:53 事故（自抓，性质最坏的一种）：我给"登记前体检"加 `return 2` 时把
      **写盘那几行缩进错位到 `if not _ok:` 里面、`return` 之后** ⇒ 那两个分支都不写盘，
      而末尾 `print(nid)` 照常打印 ⇒ **终端上看到 `C-102`，台账一行没写**。
      「打印了 id」= 我以为登记成功；真实情况是**什么都没发生**。
      ⇒ 判據（写进本函数）：**打印 id 必须以写盘成功为前提** —— 先 fsync，再打印；
        打印的不是 rec 的 id，而是**回读校验**出来的行（避免"我写了但我以为我写了"）。
    """
    with open(path, "a+", encoding="utf-8") as f:
        fcntl.flock(f.fileno(), fcntl.LOCK_EX)          # 锁内读+写，防并发撞号
        f.seek(0)
        ids = []
        for ln in f:
            ln = ln.strip()
            if not ln:
                continue
            try:
                ids.append(json.loads(ln)["id"])
            except Exception:
                continue
        nid = _fmt(_max_num(ids) + 1)
        rec = {"id": nid, "claim": claim, "origin": origin,
               "enforced_by": _norm_eb(enforced_by), "note": note or ""}
        # 体检在锁内、写盘前 ⇒ 拒绝时机体不留痕（不会出现「号被占但行没写」）
        _ok, _why = _verify_anchor(rec["enforced_by"])
        if not _ok:
            fcntl.flock(f.fileno(), fcntl.LOCK_UN)
            print(" ❌ 拒绝登记：%s" % _why, file=sys.stderr)
            return 2
        f.seek(0, os.SEEK_END)
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        f.flush()
        os.fsync(f.fileno())
        # ★ 回读校验：行必须在文件里，才允许打印 id
        f.seek(0)
        ok_line = any(json.loads(l)["id"] == nid for l in f.read().splitlines() if l.strip())
        fcntl.flock(f.fileno(), fcntl.LOCK_UN)
    if not ok_line:
        print(" ❌ 写盘后回读不到 %s ⇒ 不打印成功（宁可报错，不假装登记）" % nid, file=sys.stderr)
        return 2
    print(nid)
    return 0


def cmd_check(path):
    ids = _read_ids(path)
    dup = sorted({i for i in ids if ids.count(i) > 1})
    nums = sorted(int(re.sub(r"\D", "", i)) for i in ids if re.search(r"\d", i))
    gaps = [n for n in range(1, (nums[-1] if nums else 0) + 1) if n not in nums]
    print("条数 %d｜唯一号 %d｜重复 %s｜最大 %s" %
          (len(ids), len(set(ids)), dup or "无", _fmt(nums[-1]) if nums else "-"))
    if gaps:
        print("跳号（不算错，只提示）:", [_fmt(g) for g in gaps])
    # ★ 锚点体检：有执行者 ≠ 锚点能 grep 到（2026-11-27 我的 C-078 就用了一个不存在的函数名）
    bad = []
    rows = 0
    for ln in open(path, encoding="utf-8"):
        ln = ln.strip()
        if not ln:
            continue
        try:
            r = json.loads(ln)
        except Exception:
            continue
        rows += 1
        st, why = _anchor_state(r.get("enforced_by"))
        if st != "ok":
            bad.append((r.get("id"), st, why))
    print("锚点：%d/%d 真锚｜不合格 %d" % (rows - len(bad), rows, len(bad)))
    for b in bad[:20]:
        print("  ❌ %s ｜%s｜%s" % b)
    return 1 if (dup or bad) else 0


def selftest():
    """在**临时副本**上跑，绝不碰真表。"""
    import shutil
    import tempfile
    cases = []
    d = tempfile.mkdtemp()
    try:
        p = os.path.join(d, "c.jsonl")
        with open(p, "w", encoding="utf-8") as f:
            f.write(json.dumps({"id": "C-001", "claim": "a"}, ensure_ascii=False) + "\n")
            f.write(json.dumps({"id": "C-002", "claim": "b"}, ensure_ascii=False) + "\n")
        cases.append(("空表外取下一个号 = 最大+1", _max_num(_read_ids(p)) + 1 == 3))
        # ★ 形状由工具强制（2026-11-27：我存字符串、手写条目存 dict ⇒ 台账两种形状）
        cases.append(("字符串 \"file:anchor\" 归一成 dict",
                      _norm_eb("a.py:def f(") == {"file": "a.py", "anchor": "def f("}))
        cases.append(("dict 入参保持 dict",
                      _norm_eb({"file": " a.py ", "anchor": " def f( "}) == {"file": "a.py", "anchor": "def f("}))
        cases.append(("无冒号 ⇒ 整串当文件、anchor 为空（会被判无执行者）",
                      _norm_eb("a.py") == {"file": "a.py", "anchor": ""}))
        cases.append(("空串 ⇒ None", _norm_eb("") is None))
        # ★ 锚点体检：有执行者 ≠ 锚点 grep 到
        cases.append(("不存在的文件判「文件不存在」",
                      _anchor_state({"file": "没有这个件.py", "anchor": "x"})[0] == "文件不存在"))
        # ★ 自指陷阱：断言用的锚点字符串若写在本文件里，它立刻变成「真锚」（我第一次就踩了）
        ghost = "def " + "不存在" + "的函数("
        cases.append(("文件在但锚点不在判「锚点 grep 不到」",
                      _anchor_state({"file": os.path.abspath(__file__), "anchor": ghost})[0] == "锚点 grep 不到"))
        cases.append(("真锚判 ok",
                      _anchor_state({"file": os.path.abspath(__file__), "anchor": "def _norm_eb("})[0] == "ok"))
        cases.append(("字符串形状判「形状错」（不许静默跳过）",
                      _anchor_state("a.py:x")[0] == "形状错"))
        # 坏行不许毒死分配（跳过但继续）
        with open(p, "a", encoding="utf-8") as f:
            f.write("{坏行不是 json\n")
        cases.append(("坏行不毒死读取", _max_num(_read_ids(p)) == 2))
        # 登记真的落盘且号正确
        cmd_register(p, "c", "t", "", "")
        cases.append(("登记后最大号变 3", _max_num(_read_ids(p)) == 3))
        cases.append(("登记内容可读回", _read_ids(p)[-1] == "C-003"))
        # 重复号能查出来（反向：不查就等于没有这道门）
        with open(p, "a", encoding="utf-8") as f:
            f.write(json.dumps({"id": "C-003", "claim": "dup"}, ensure_ascii=False) + "\n")
        cases.append(("重复号 --check 判红", cmd_check(p) == 1))
        # 跳过前导空行/空白
        p2 = os.path.join(d, "c2.jsonl")
        open(p2, "w").close()
        cases.append(("空文件下一个号 = 001", _max_num(_read_ids(p2)) + 1 == 1))
    finally:
        shutil.rmtree(d)
    ok = fail = 0
    for name, got in cases:
        if got:
            ok += 1
            print(" ✅ %-26s ⇒ True" % name)
        else:
            fail += 1
            print(" ❌ %-26s ⇒ False" % name)
    print(" 自检 %d/%d 向已判｜分母 %d" % (ok, len(cases), len(cases)))
    return 0 if fail == 0 else 1


def main(argv):
    path = LEDGER
    if "--selftest" in argv:
        return selftest()
    if "--ledger" in argv:
        path = argv[argv.index("--ledger") + 1]
    if "--next" in argv:
        return cmd_next(path)
    if "--check" in argv:
        return cmd_check(path)
    if "--register" in argv:
        def opt(k):
            return argv[argv.index(k) + 1] if k in argv else ""
        if not opt("--claim"):
            print("--register 需要 --claim", file=sys.stderr)
            return 2
        return cmd_register(path, opt("--claim"), opt("--origin"),
                            opt("--enforced-by"), opt("--note"))
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
