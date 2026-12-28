#!/usr/bin/env python3
"""contract-criterion-check.py —— 判据 vs 阅读材料的机械检验（VP 测验的机械化）

检验（VP chat_20261201-200341-891bfc）：
  把这个判据交给一个不懂它的人，问他「你现在要做什么才能算照办了？」
    · 答案是「点头 / 记下来 / 知道了」        ⇒ 阅读材料
    · 答案是一个必须产出、且可能失败的动作    ⇒ 判据

机械化口径：凡编号条目（### 9.N），自 SCOPE_FROM 起必须含一行
  「照办了 = <一条可跑命令> ⇒ <可判定的期望>」
不含者判坏项。缺该行的编号条目应改为论述（D.N），不占用「判据」这个词。

用法: python3 tools/contract-criterion-check.py [--file <p>] [--quiet]
rc: 0 全通过 / 1 有坏项 / 2 文件不存在
"""
import io, re, sys

DEF = "reports/predicates/判据件契约_V1.md"
SCOPE_FROM = (9, 796)          # 从 §9.796 起强制
MARK = re.compile(r"照办了\s*=")

def main(argv):
    p, quiet = DEF, False
    i = 1
    while i < len(argv):
        if argv[i] == "--file" and i + 1 < len(argv): p = argv[i+1]; i += 2
        elif argv[i] == "--quiet": quiet = True; i += 1
        else:
            print("用法: contract-criterion-check.py [--file <p>] [--quiet]"); return 64
    try:
        txt = io.open(p, encoding="utf-8").read()
    except FileNotFoundError:
        print("E_NOFILE: %s 不存在" % p); return 2
    parts = re.split(r"(?m)^### (9\.\d+[a-z]?) ", txt)[1:]
    pairs = list(zip(parts[0::2], parts[1::2]))
    bad, checked = [], 0
    for num, body in pairs:
        m = re.match(r"9\.(\d+)", num)
        if not m: continue
        if (9, int(m.group(1))) < SCOPE_FROM: continue
        checked += 1
        if not MARK.search(body): bad.append(num)
    unchecked = len(pairs) - checked
    if not quiet:
        print("  文件: %s" % p)
        print("  范围: 自 §9.%d 起（SCOPE_FROM 是历史事实，不改）" % SCOPE_FROM[1])
        # ★ 三取值：通过 / 不通过 / 未检 —— 「未检」不得并入「通过」
        print("  受检（>=9.%d） = %d｜坏项 = %d｜状态 = %s"
              % (SCOPE_FROM[1], checked, len(bad), "通过" if not bad else "不通过"))
        print("  未检（<9.%d）  = %d｜**状态 = 未检**（不是\"通过\"）"
              % (SCOPE_FROM[1], unchecked))
        if bad:
            print("  不通过条目: %s" % " ".join(bad))
    return 0 if not bad else 1

if __name__ == "__main__":
    sys.exit(main(sys.argv))
