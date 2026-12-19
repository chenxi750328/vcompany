#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判据件：closes.jsonl 只追加红线（SR-OPS-BOARD-001-02 · CTO 裁决②）

背景（陈正齐 2026-12-04T16:40 机检证据 §4/§10）：
  `tools/closes-write-guard.py:265` 把 `closes_file` **硬编码**成生产路径，无 env/arg 覆盖
  ⇒ 在这台机上跑 `--write` 就是**写生产** ⇒ 无法在沙箱副本上做"真写"机检。
  CTO 2026-12-04T16:40:12 批：加 env `CLOSES_FILE` 覆盖点，默认值仍是生产路径（零行为变化），
  已派陈方端改（文件所有者）。

本判据件要证明的三件事（缺一即视为判据未自证）：
  ① 覆盖点**存在且被读**（静态）—— 否则不跑写，直接 SKIP（三态，不冒充）
  ② 覆盖点**真生效**：指向副本 ⇒ 副本 +1 行、旧内容是新的前缀、**生产字节不变**
  ③ 反向：若覆盖点被忽略 ⇒ 必须红。这里用「无效路径」做负控 —— 指向不存在目录仍返回成功，
     说明它写的不是那个路径（即覆盖被忽略），此时若生产变了 ⇒ 直接红。

★ 安全设计（先声明，因为它比判据重要）：
  跑写之前**先把生产 closes.jsonl 备份到 /tmp**；跑完比对生产 sha，若变了 ⇒ 立即用备份恢复
  并把结果记为「覆盖点未生效 + 生产被写」，绝不留脏。
  这是「不越界」的硬判据，不是靠"我记得它支持覆盖"。

用法：
  python3 tools/_test-closes-append-sr-ops-board-001-02.py
退出码：0 全绿 ／ 1 有红 ／ 12 SKIP（覆盖点未落地，未跑任何写）
"""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = os.environ.get("CLOSES_TOOL") or os.path.join(ROOT, "tools", "closes-write-guard.py")
PROD = os.path.join(ROOT, "reviews-site", "data", "closes.jsonl")

FAIL, SKIP, COUNT = [], [], [0]


def check(name, cond, detail=""):
    COUNT[0] += 1
    print(("  ✅ " if cond else "  ❌ ") + name + (("  " + detail) if detail else ""))
    if not cond:
        FAIL.append(name)


def skip(name, why=""):
    print("  ⏭️  " + name + (("（未检：%s）" % why) if why else "（未检）"))
    SKIP.append(name)


def sha(path):
    if not os.path.exists(path):
        return ""
    return hashlib.sha256(open(path, "rb").read()).hexdigest()


def lines(path):
    if not os.path.exists(path):
        return -1
    return open(path, "rb").read().count(b"\n")


def main():
    print("=== 0. 前置：生产文件与工具 ===")
    for p, nm in ((TOOL, "closes-write-guard.py"), (PROD, "生产 closes.jsonl")):
        if not os.path.exists(p):
            print("SKIP: 缺 %s（%s）" % (nm, p))
            return 12
    prod_sha0, prod_n0 = sha(PROD), lines(PROD)
    print("  生产 closes.jsonl：%d 行  sha=%s" % (prod_n0, prod_sha0[:16]))

    # ---- 判据 ①（一阶·静态）：覆盖点存在 ----
    src = open(TOOL, encoding="utf-8").read()
    has_env = "CLOSES_FILE" in src
    # ★ 覆盖点"还没落地" ≠ "判据坏了" ⇒ 记未检（⏭️），不记红（❌）。
    #   这是三态纪律：通过 / 红（实现坏了）/ 未检（断定不了）。混成两态会让"待办"冒充"故障"。
    if not has_env:
        skip("①-1 工具源码含 CLOSES_FILE 覆盖点（静态）", "覆盖点未落地（陈方端待改）")
        skip("①-2 覆盖点读环境变量且默认回落生产路径", "同上")
        skip("② 覆盖点真生效（副本 +1 行、前缀、生产不变）", "同上，拒绝跑 --write")
        skip("③ 负控：无效路径必须报错", "同上")
        print("\n合计 执行 %d 条 + 未检 %d 条 = 应有 %d 条，失败 %d 条"
              % (COUNT[0], len(SKIP), COUNT[0] + len(SKIP), len(FAIL)))
        print("  ⚠️ 4 条**未检**：CLOSES_FILE 未落地 ⇒ 本件未跑任何写操作，生产未被碰（sha=%s）。"
              % sha(PROD)[:16])
        print("  ⇒ 这不是红，是**断定不了**；陈方端改完再跑本件。")
        return 12
    check("①-1 工具源码含 CLOSES_FILE 覆盖点（静态）", True, "已含")
    # ★ ①-2 第一版是**文本启发式**（看首个 "CLOSES_FILE" 之后 120 字符内有无 environ）
    #   ⇒ 首个出现落在**注释**里（"原先 closes_file 硬编码…CLOSES_FILE 指路"）⇒ 假红。
    #   第二版只认 FunctionDef 里的 env 读取 ⇒ 对"模块级内联"的合法写法误红（阶3 抓出来的）。
    #   第三版（本版）改成实现无关的两问：
    #     问1 全模块是否存在 `environ.get('CLOSES_FILE')`（不拘在函数里还是模块级）
    #     问2 所有 `open(...,'a')` 写点的**第一个实参不得是字面量生产路径**（必须是变量/调用）
    import ast as _ast
    _env_read = False
    _lit_write = []
    try:
        _tree = _ast.parse(src)
        for _n in _ast.walk(_tree):
            if isinstance(_n, _ast.Call) and isinstance(_n.func, _ast.Attribute) \
                    and _n.func.attr in ("get", "getenv"):
                if any(isinstance(a, _ast.Constant) and a.value == "CLOSES_FILE" for a in _n.args):
                    _env_read = True
            if isinstance(_n, _ast.Call) and isinstance(_n.func, _ast.Name) and _n.func.id == "open":
                _mode = ""
                if len(_n.args) >= 2 and isinstance(_n.args[1], _ast.Constant):
                    _mode = str(_n.args[1].value)
                for _kw in _n.keywords:
                    if _kw.arg == "mode" and isinstance(_kw.value, _ast.Constant):
                        _mode = str(_kw.value.value)
                if "a" in _mode and _n.args and isinstance(_n.args[0], _ast.Constant) \
                        and isinstance(_n.args[0].value, str) and _n.args[0].value.endswith("closes.jsonl"):
                    _lit_write.append(_n.args[0].value)
    except SyntaxError:
        pass
    check("①-2 覆盖点被真实读取，且没有写点用字面量路径（AST/实现无关）",
          _env_read and not _lit_write,
          "env 读取=%r ／ 字面量 close 写点=%s" % (_env_read, _lit_write or "无"))

    # ---- 备份生产（安全第一）----
    bak = tempfile.mkdtemp(dir="/tmp", prefix="closes-bak-")
    bakp = os.path.join(bak, "closes.jsonl")
    shutil.copy2(PROD, bakp)
    print("  已备份生产 → %s（sha=%s）" % (bakp, sha(bakp)[:16]))

    sb = tempfile.mkdtemp(dir="/tmp", prefix="closes-sb-")
    copy_p = os.path.join(sb, "closes.jsonl")
    shutil.copy2(PROD, copy_p)
    n0, s0 = lines(copy_p), sha(copy_p)
    print("  沙箱副本：%s  %d 行  sha=%s" % (copy_p, n0, s0[:16]))

    # 取一条合法 entry（复用末行的结构，改一个探针字段）
    last = [l for l in open(copy_p, encoding="utf-8").read().split("\n") if l.strip()][-1]
    entry = json.loads(last)
    entry["_probe"] = "SR-OPS-BOARD-001-02 append-only check"

    def run(entry_json, closes_file):
        env = dict(os.environ)
        env["CLOSES_FILE"] = closes_file
        return subprocess.run([sys.executable, TOOL, "--write", entry_json],
                              capture_output=True, text=True, env=env, cwd=ROOT, timeout=120)

    # ---- 判据 ②（一阶·动态 + 不越界）：覆盖点真生效 ----
    r = run(json.dumps(entry, ensure_ascii=False), copy_p)
    n1, s1 = lines(copy_p), sha(copy_p)
    new_bytes = open(copy_p, "rb").read()
    old_bytes = open(bakp, "rb").read()
    prod_sha1 = sha(PROD)
    check("②-1 覆盖点生效：副本行数 +1", r.returncode == 0 and n1 == n0 + 1,
          "rc=%d 行 %d→%d  stderr=%s" % (r.returncode, n0, n1, (r.stderr or "")[:80]))
    check("②-2 只追加：旧内容是新的**前缀**（逐字节只增不改）",
          new_bytes.startswith(old_bytes), "前缀=%r 增量=%d 字节"
          % (new_bytes.startswith(old_bytes), len(new_bytes) - len(old_bytes)))
    check("②-3 ★ 不越界：跑写期间**生产字节不变**",
          prod_sha1 == prod_sha0,
          "生产 sha %s→%s" % (prod_sha0[:16], prod_sha1[:16]))

    # ---- 判据 ③（负控）：无效路径必须报错；若"成功"则说明写的是别处 ----
    bad = os.path.join(sb, "no-such-dir", "closes.jsonl")
    prod_before_bad = sha(PROD)
    r3 = run(json.dumps(entry, ensure_ascii=False), bad)
    prod_after_bad = sha(PROD)
    check("③-1 负控：CLOSES_FILE 指向不存在目录 ⇒ 必须失败（不得静默成功）",
          r3.returncode != 0,
          "rc=%d stderr=%s" % (r3.returncode, (r3.stderr or "").strip()[:90]))
    check("③-2 负控期间生产不变（证明失败没被兜到生产去写）",
          prod_after_bad == prod_before_bad,
          "生产 sha=%s" % prod_after_bad[:16])

    # ---- 兜底：无论上面怎么判，生产若被写过必须恢复 ----
    final_prod = sha(PROD)
    if final_prod != prod_sha0:
        shutil.copy2(bakp, PROD)
        check("④-1 生产保护：已用备份恢复生产", sha(PROD) == prod_sha0,
              "恢复后 sha=%s" % sha(PROD)[:16])
    else:
        check("④-1 生产保护：全程生产未被写（无需恢复）", True, "sha=%s" % final_prod[:16])

    print("\n合计 执行 %d 条 + 未检 %d 条 = 应有 %d 条，失败 %d 条"
          % (COUNT[0], len(SKIP), COUNT[0] + len(SKIP), len(FAIL)))
    if SKIP:
        for nm in SKIP:
            print("     ⏭️  " + nm)
    print("  沙箱与备份保留：%s ｜ %s" % (sb, bak))
    return 1 if FAIL else 0


def _selftest():
    """三阶自证（R-20261211）：一阶证明坏实现会红，二阶证明不被等价改动骗，三阶证明打断后二阶必红。

    全部在 /tmp 上做；**不跑真工具对生产写入**。
    """
    import textwrap
    ok = []

    def rep(n, c, d=""):
        ok.append((n, bool(c)))
        print(("  ✅ " if c else "  ❌ ") + n + (("  " + d) if d else ""))

    d = tempfile.mkdtemp(dir="/tmp", prefix="closes-selftest-")

    # 阶1：工具**没有** CLOSES_FILE ⇒ 本判据件必须 SKIP（rc=12），不许冒充"测过"
    t1 = os.path.join(d, "t1_no_override.py")
    open(t1, "w", encoding="utf-8").write(
        "import sys,os\n"
        "P='/home/cx/dptest/reviews-site/data/closes.jsonl'\n"
        "if '--write' in sys.argv:\n"
        "    i=sys.argv.index('--write')\n"
        "    open(P,'a').write(sys.argv[i+1]+'\\n')\n"
        "    sys.exit(0)\n"
        "sys.exit(2)\n")
    r = subprocess.run([sys.executable, __file__], capture_output=True, text=True,
                       env=dict(os.environ, CLOSES_TOOL=t1), cwd=ROOT, timeout=120)
    rep("阶1（一阶·坏实现会红）：工具无 CLOSES_FILE ⇒ 判据件 SKIP（rc=12）而非冒充通过",
        r.returncode == 12 and "未检" in r.stdout,
        "rc=%d" % r.returncode)

    # 阶2：工具**有** CLOSES_FILE 但**忽略它**（写到固定 /tmp 路径）⇒ 判据②-1 必须红
    t2 = os.path.join(d, "t2_ignores.py")
    open(t2, "w", encoding="utf-8").write(
        "import sys,os\n"
        "CLOSES_FILE=os.environ.get('CLOSES_FILE','/home/cx/dptest/reviews-site/data/closes.jsonl')\n"
        "P='/tmp/closes-selftest-mutant-target.jsonl'\n"
        "if '--write' in sys.argv:\n"
        "    i=sys.argv.index('--write')\n"
        "    open(P,'a').write(sys.argv[i+1]+'\\n')\n"
        "    sys.exit(0)\n"
        "sys.exit(2)\n")
    if os.path.exists("/tmp/closes-selftest-mutant-target.jsonl"):
        os.unlink("/tmp/closes-selftest-mutant-target.jsonl")
    r2 = subprocess.run([sys.executable, __file__], capture_output=True, text=True,
                        env=dict(os.environ, CLOSES_TOOL=t2), cwd=ROOT, timeout=120)
    rep("阶2（二阶·不被骗）：工具读了 CLOSES_FILE 却写到别处 ⇒ 判据②-1 变红",
        r2.returncode != 0 and "②-1" in r2.stdout and "❌" in r2.stdout,
        "rc=%d" % r2.returncode)

    # 阶3（三阶）：把阶2的"写到别处"打断成"写到 CLOSES_FILE"⇒ 判据②-1 必须转绿
    #   ⇒ 证明阶2 的红只来自那个出口，不是恒红
    t3 = os.path.join(d, "t3_honors.py")
    open(t3, "w", encoding="utf-8").write(
        "import sys,os\n"
        "CLOSES_FILE=os.environ.get('CLOSES_FILE','/home/cx/dptest/reviews-site/data/closes.jsonl')\n"
        "if '--write' in sys.argv:\n"
        "    i=sys.argv.index('--write')\n"
        "    open(CLOSES_FILE,'a').write(sys.argv[i+1]+'\\n')\n"
        "    sys.exit(0)\n"
        "sys.exit(2)\n")
    r3 = subprocess.run([sys.executable, __file__], capture_output=True, text=True,
                        env=dict(os.environ, CLOSES_TOOL=t3), cwd=ROOT, timeout=120)
    rep("阶3（三阶·打断后必红、修复后必绿）：同一判据件对『尊重覆盖』的实现必须全绿",
        r3.returncode == 0 and "失败 0 条" in r3.stdout,
        "rc=%d" % r3.returncode)

    print("\n自证：%d/%d 通过" % (sum(1 for _, c in ok if c), len(ok)))
    print("  沙箱目录保留：%s" % d)
    return 0 if all(c for _, c in ok) else 1


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        sys.exit(_selftest())
    sys.exit(main())
