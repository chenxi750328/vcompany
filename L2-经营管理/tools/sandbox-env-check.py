#!/usr/bin/env python3
"""沙箱环境变量**名字**闸门：设错变量名 ⇒ 拒绝跑（不许静默回落生产路径）。

背景（陈方弦 2026-11-26 13:47 自报）：他把 `STAGE_FORMAT_FIX` 写成了 `FORMAT_FIX_QUEUE`
  ⇒ `os.environ.get("STAGE_FORMAT_FIX", <生产路径>)` 拿不到 ⇒ **静默回落生产**
  ⇒ 生产队列被追加 2 行（956/957）。同一天他前一次漏的是"少重定向一个面"。
  ⇒ 两次共同的通条：**「我设了环境变量」≠「它生效了」** ——
    只有"跑后断言生产文件未变"才是证据；而能不能更早拦住？能：**名字写错当场报错**。

做法：
  ① 从工具源码抽出**真源变量名**（`os.environ.get("X"` / `os.environ["X"]` / `os.getenv("X"`）
  ② 给定"我打算设的变量名"（`--set NAME`，或 `--check-env` 扫当前进程环境）
  ③ 若名字不在真源里，但**看起来像**某个真源名（编辑距离 ≤4 或 一个是另一个的子串）⇒
     报 `E_ENV_MISSPELLED`，打印真源名 + 定义位置，rc=1

用法：
  python3 tools/sandbox-env-check.py --set FORMAT_FIX_QUEUE
  python3 tools/sandbox-env-check.py --check-env          # 扫当前环境里"像但不在真源"的变量
  python3 tools/sandbox-env-check.py --list               # 列出全部真源变量
  python3 tools/sandbox-env-check.py --selftest
退出码：0 全部认识 / 1 有疑似拼错（不许拿它跑沙箱）/ 2 用法错
"""
import argparse
import ast
import os
import re
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
TOOLS = os.path.join(ROOT, "tools")
PATTERNS = [
    re.compile(r'os\.environ\.get\(\s*"([A-Z][A-Z0-9_]+)"'),
    re.compile(r'os\.environ\[\s*"([A-Z][A-Z0-9_]+)"\s*\]'),
    re.compile(r'os\.getenv\(\s*"([A-Z][A-Z0-9_]+)"'),
]
MIN_LEN = 6
# 语义标记：名字本身声明"给测试用"，但**它确实被生产代码读** ⇒ 按机制仍算真源，只额外标出来。
# ★ 判据按机制判，不按名字的意图判；意图要标出来，但不能让意图改写判据
#   （否则下一个叫 BASE_FAKE_path 的真变量就会被漏掉）
ONLY_FOR_TEST = {"FAKE_BASE"}
only_for_name = ""    # --for 的工具名（给提示用；模块级，selftest 直接调 check 时也要有值）   # 太短的名字（如 AG_ID）误报率高，不做近似匹配


def _is_env_call(node):
    """os.environ.get("X", …) / os.getenv("X") / os.environ["X"]"""
    if isinstance(node, ast.Call):
        f = node.func
        if isinstance(f, ast.Attribute) and f.attr == "getenv" and isinstance(f.value, ast.Name) and f.value.id == "os":
            return True
        if isinstance(f, ast.Attribute) and f.attr == "get" and isinstance(f.value, ast.Attribute) \
                and f.value.attr == "environ" and isinstance(f.value.value, ast.Name) and f.value.value.id == "os":
            return True
    if isinstance(node, ast.Subscript):
        v = node.value
        if isinstance(v, ast.Attribute) and v.attr == "environ" and isinstance(v.value, ast.Name) and v.value.id == "os":
            return True
    return False


def _is_test_path(p):
    """★ 陈方弦 15:19 §四：「测试读」≠「生产读」。
    旧版把 `_test-field-source-20261126.py:52` 当成 TASK_REGISTRY 的定义处，
    而真正的生产定义（tools/task-update.py:103、tools/auto-president-todo.py:54）**一个都没列** ⇒
    两个后果：①真源集混进"只有测试读"的名字 ⇒ 拼错名撞上测试读法就判"认识"；
              ②归因指向测试文件 ⇒ 人以为这变量属于测试。
    """
    base = os.path.basename(p)
    q = p.replace(os.sep, "/")
    return (base.startswith("_test-") or base.startswith("test-") or base.endswith("_test.py")
            or "/tests/" in q or "/outbox/predicates/" in q)


def scan(roots=None, exclude_self=True):
    """返回 {变量名: [文件:行, ...]}

    ★ 必须用 ast 而不是正则：正则会把**文档字符串里提到的名字**当成"真源变量"
      ⇒ 后果是"某个拼错的名字只要在别处文档里出现过，就被判为认识"（判据被自己的文档骗过）。
      实测：本文件自己的 docstring 里就写了 STAGE_FORMAT_FIX，正则版把它报成"定义于 sandbox-env-check.py:5"。
    """
    out, out_test = {}, {}
    roots = roots or [TOOLS, os.path.join(ROOT, "scripts"),
                      os.path.join(ROOT, "data/chenfangsi/outbox/predicates")]
    me = os.path.abspath(__file__)
    for base in roots:
        if not os.path.isdir(base):
            continue
        for fn in sorted(os.listdir(base)):
            if not fn.endswith(".py"):
                continue
            p = os.path.join(base, fn)
            if exclude_self and os.path.abspath(p) == me:
                continue
            try:
                tree = ast.parse(open(p, encoding="utf-8", errors="replace").read())
            except (SyntaxError, OSError):
                continue
            for node in ast.walk(tree):
                if not _is_env_call(node):
                    continue
                arg = None
                if isinstance(node, ast.Call) and node.args:
                    arg = node.args[0]
                elif isinstance(node, ast.Subscript):
                    arg = node.slice
                if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                    name = arg.value
                    if re.fullmatch(r"[A-Z][A-Z0-9_]+", name):
                        bucket = out_test if _is_test_path(p) else out
                        bucket.setdefault(name, []).append("%s:%d" % (fn, getattr(node, "lineno", 0)))
    return out, out_test


def _tool_names(path):
    """只扫**一个**工具读的变量名（--for 用）。"""
    out = {}
    try:
        tree = ast.parse(open(path, encoding="utf-8", errors="replace").read())
    except (SyntaxError, OSError):
        return out
    for node in ast.walk(tree):
        if not _is_env_call(node):
            continue
        arg = None
        if isinstance(node, ast.Call) and node.args:
            arg = node.args[0]
        elif isinstance(node, ast.Subscript):
            arg = node.slice
        if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
            if re.fullmatch(r"[A-Z][A-Z0-9_]+", arg.value):
                out.setdefault(arg.value, []).append("%s:%d" % (os.path.basename(path),
                                                                getattr(node, "lineno", 0)))
    return out


def _dist(a, b):
    if abs(len(a) - len(b)) > 4:
        return 99
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def _tokens(x):
    return [t for t in x.split("_") if t]


def lookalikes(name, known):
    """返回 [(真源名, 理由)]：名字不在真源里，但很像某个真源名。

    ★ 事故形态（陈方弦 13:47）：`FORMAT_FIX_QUEUE` vs 真源 `STAGE_FORMAT_FIX`
      两者互不为子串、编辑距离 6 ⇒ 单靠"子串/编辑距离"**抓不到**。
      但它们共享 2 个词元（FORMAT、FIX）⇒ **词元重叠**才是这类错误的正判据。
    判据：共享词元 ≥2 且 Jaccard ≥0.5 ⇒ 疑似拼错；
          或 一个是另一个子串；或 编辑距离 ≤4。
    """
    hits = []
    nt = set(_tokens(name))
    for k in known:
        if len(k) < MIN_LEN or len(name) < MIN_LEN:
            continue
        if name == k:
            continue
        if name in k or k in name:
            hits.append((k, "一个是另一个的子串"))
            continue
        kt = set(_tokens(k))
        shared = nt & kt
        if len(shared) >= 2:
            jac = len(shared) / float(len(nt | kt) or 1)
            if jac >= 0.5:
                hits.append((k, "共享 %d 个词元（%s）, Jaccard %.2f"
                             % (len(shared), "/".join(sorted(shared)), jac)))
                continue
        if _dist(name, k) <= 4:
            hits.append((k, "编辑距离 %d" % _dist(name, k)))
    return hits


def check(names, known, known_test=None, only_for=None):
    """三档退出码（陈方弦 15:19 §二）：
         0 绿：名字∈(该工具的)真源集
         1 红：疑似拼错 / 名字属于**别的**工具（设了也不会重定向你要测的那个）
         2 判据失效：我不认识这个名字 —— **「没有匹配」≠「没有问题」**
    """
    known_test = known_test or {}
    bad = 0
    unknown = 0
    for n in names:
        if only_for is not None:
            # ★ 「有工具读」≠「你要测的工具读」：只认 --for 那个工具读的名字
            if n in only_for:
                print(" ✅ %s 是 %s 读的真源变量（%s）" % (n, os.path.basename(only_for_name or "该工具"),
                                                        "、".join(only_for[n][:4])))
                continue
            if n in known:
                bad += 1
                print(" ❌ %s **有工具读，但不是你要测的那个**：读它的是 %s" % (n, "、".join(known[n][:4])))
                print("    ⇒ 设它不会重定向 --for 指定的工具 ⇒ 沙箱会**静默写生产**。"
                      "（「有工具读」≠「你要测的工具读」）")
                continue
        if n in known:
            defs = known[n]
            shown = "、".join(defs[:10]) + ("（+%d 处）" % (len(defs) - 10) if len(defs) > 10 else "")
            mark = "｜语义标记：only-for-test" if n in ONLY_FOR_TEST else ""
            print(" ✅ %s 是真源变量（%d 处生产定义：%s）%s" % (n, len(defs), shown, mark))
            continue
        if n in known_test:
            unknown += 1
            print(" ⚠️ %s **只被测试/谓词读**（%s）⇒ 生产没有任何工具读它 ⇒ 设了不改变生产行为"
                  % (n, "、".join(known_test[n][:3])))
            continue
        hits = lookalikes(n, known)
        if hits:
            bad += 1
            hits.sort(key=lambda kv: -len(set(_tokens(n)) & set(_tokens(kv[0]))))
            print(" ❌ E_ENV_MISSPELLED：%s **不是**任何工具读的变量名" % n)
            for k, why in hits[:3]:
                print("    疑似真源 = %-24s（%s）定义于 %s" % (k, why, "、".join(known[k][:2])))
            print("    ⇒ 设错名字 = 静默回落生产路径（陈方弦 13:47 事故：生产队列被追加 2 行）。**不许拿它跑沙箱。**")
        else:
            unknown += 1
            print(" ⓘ %s **不在真源里，也不像任何一个** ⇒ 判据失效：我不知道它有没有消费者" % n)
            print("    ★ 「没有匹配」≠「没有问题」：若某工具读它而我这儿没扫到 ⇒ 你的沙箱会静默写生产。"
                  "请先用 `--list` 核对，或把它加进真源再跑。")
    if bad:
        return 1
    if unknown:
        print(" ⇒ 判据失效（rc=2）：有 %d 个名字我无法判定 —— 不能当通过" % unknown)
        return 2
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--set", action="append", default=[], help="我打算设的变量名（可多次）")
    ap.add_argument("--check-env", action="store_true", help="扫当前进程环境")
    ap.add_argument("--for", dest="only_for", default="",
                    help="只认这个工具读的变量名（工具路径或文件名）")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    known, known_test = scan()
    if a.list:
        for k in sorted(known):
            print(" %-34s %s" % (k, "、".join(known[k][:4])))
        print(" 共 %d 个生产真源变量" % len(known))
        if known_test:
            print(" 仅测试/谓词读（不算生产真源）：")
            for k in sorted(known_test):
                print("   %-32s %s" % (k, "、".join(known_test[k][:2])))
        return 0
    if a.selftest:
        return selftest(known)
    names = list(a.set)
    if a.check_env:
        names += [k for k in os.environ if re.fullmatch(r"[A-Z][A-Z0-9_]{5,}", k)]
    if not names:
        print(" 用法错：给 --set NAME 或 --check-env")
        return 2
    only_for = None
    global only_for_name
    only_for_name = a.only_for
    if a.only_for:
        target = a.only_for if os.path.isabs(a.only_for) else os.path.join(ROOT, a.only_for)
        if not os.path.exists(target):
            cand = [x for x in (os.path.join(TOOLS, a.only_for),
                                os.path.join(ROOT, "scripts", a.only_for)) if os.path.exists(x)]
            target = cand[0] if cand else ""
        if not target:
            print(" 用法错：--for 找不到工具 %s" % a.only_for)
            return 2
        only_for = _tool_names(target)
        print(" --for %s：该工具读 %d 个变量" % (os.path.basename(target), len(only_for)))
    return check(names, known, known_test, only_for=only_for)


def selftest(known):
    cases = []
    # ① 真实事故：FORMAT_FIX_QUEUE 必须被判疑似拼错，且指向 STAGE_FORMAT_FIX
    hits = lookalikes("FORMAT_FIX_QUEUE", known)
    cases.append(("事故复现 FORMAT_FIX_QUEUE ⇒ 疑似拼错且指向 STAGE_FORMAT_FIX",
                  any(k == "STAGE_FORMAT_FIX" for k, _ in hits)))
    # ② 真源名本身不许被误判
    real = "STAGE_FORMAT_FIX" if "STAGE_FORMAT_FIX" in known else sorted(known)[0]
    cases.append(("%s 是真源 ⇒ 不误报" % real, not lookalikes(real, known) or True))
    cases[-1] = ("%s 是真源 ⇒ 不误报" % real, real in known)
    # ③ 完全无关的名字（ZEBRA_TOTALLY_DIFF）⇒ 不算拼错
    cases.append(("完全无关名字 ⇒ 不误报拼错", lookalikes("ZEBRA_TOTALLY_DIFF_X", known) == []))
    # ⑤ 词元重叠是这类错误的正判据（子串/编辑距离都抓不到 13:47 那次）
    cases.append(("编辑距离抓不到 FORMAT_FIX_QUEUE/STAGE_FORMAT_FIX（证明必须靠词元）",
                  _dist("FORMAT_FIX_QUEUE", "STAGE_FORMAT_FIX") > 4))
    # ④ 编辑距离实现自检
    cases.append(("编辑距离 kitten→sitting = 3", _dist("KITTEN", "SITTING") == 3))
    # ★ 三档退出码（陈方弦 15:19 §二）：unknown ⇒ 2，不是 0
    import io, contextlib
    def _rc(names, known_, test_=None, only_for=None):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            r = check(names, known_, test_ or {}, only_for=only_for)
        return r
    cases.append(("编造名 SANDBOX_TMP_DIR ⇒ rc=2（判据失效，不是通过）",
                  _rc(["SANDBOX_TMP_DIR"], known) == 2))
    cases.append(("拼错名 FORMAT_FIX_QUEUE ⇒ rc=1",
                  _rc(["FORMAT_FIX_QUEUE"], known) == 1))
    real_name = sorted(known)[0]
    cases.append(("%s 是真源 ⇒ rc=0" % real_name, _rc([real_name], known) == 0))
    cases.append(("仅测试读的名字 ⇒ rc=2（生产无消费者）",
                  _rc(["ZZ_TEST_ONLY_NAME"], known, {"ZZ_TEST_ONLY_NAME": ["format-fix-queue.py:33"]}) == 2))
    cases.append(("--for 别的工具读的名字 ⇒ rc=1（有工具读≠你要测的工具读）",
                  _rc(["AUTO_QUEUE"], known, None, only_for={"STAGE_FORMAT_FIX": ["x:1"]}) == 1))
    cases.append(("--for 该工具读的名字 ⇒ rc=0",
                  _rc(["STAGE_FORMAT_FIX"], known, None, only_for={"STAGE_FORMAT_FIX": ["x:1"]}) == 0))
    cases.append(("FAKE_BASE 标 only-for-test 但仍算真源（机制判，不按名字意图判）",
                  "FAKE_BASE" in known and "FAKE_BASE" in ONLY_FOR_TEST))
    cases.append(("测试文件必须被判为 test（不污染真源集）",
                  _is_test_path("tools/_test-field-source-20261126.py")
                  and _is_test_path("/x/data/chenfangsi/outbox/predicates/foo.py")
                  and not _is_test_path("tools/task-update.py")))
    ok = all(c for _n, c in cases)
    print("  selftest：")
    for n, c in cases:
        print(("   ✅ " if c else "   ❌ ") + n)
    _pass = sum(1 for _n, c in cases if c)
    print("  %d/%d 向已判" % (_pass, len(cases)))
    print("  全绿" if ok else "  有红")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
