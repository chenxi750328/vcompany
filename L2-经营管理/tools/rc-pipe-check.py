#!/usr/bin/env python3
"""rc-pipe-check.py —— 禁止 `cmd | anything ; echo $?`（取到的是管道末端的 rc）

规则来源：陈小九-VP `chat_20261201-201640-c56eb2`
  「取 rc 的唯一允许形状：cmd >/tmp/out 2>&1 ; rc=$?（先落盘，再取 rc，再读文件）
   禁止 `cmd | anything ; echo $?` —— 因为 $? 永远是管道最后一个进程的。」

用法: python3 tools/rc-pipe-check.py [路径...] [--quiet]
  缺省路径 = tools/ scripts/
rc: 0 无违规 / 1 有违规 / 2 路径不存在
"""
import io, os, re, sys

DEF = ["tools", "scripts"]
# 违规形状：本行内出现 | … ; echo $? （$? 在管道之后取）
BAD = re.compile(r"\|[^;\n]*;\s*(echo\s+)?[\"']?\$?\?")

def scan(path):
    hits = []
    if os.path.isdir(path):
        for root, _, files in os.walk(path):
            for f in files:
                if f.endswith((".sh", ".py")):
                    hits += scan(os.path.join(root, f))
        return hits
    if not os.path.exists(path):
        return [("E_NOFILE", path, 0, "")]
    try:
        lines = io.open(path, encoding="utf-8", errors="ignore").read().splitlines()
    except OSError:
        return []
    for i, ln in enumerate(lines, 1):
        # 排除：注释行 / 文档串行 / 本检查器自身（它必须引用这条规则原文）
        t = ln.lstrip()
        if not t or t.startswith("#") or t.startswith("★") or '"""' in ln or "'''" in ln:
            continue
        if os.path.basename(path) == "rc-pipe-check.py":
            continue
        s = ln.split("#")[0]
        # 位置判定（正则漏判过，见三阶自证）：最后一个 ';' 之前有 '|'，且之后出现 $?
        semi = s.rfind(";")
        if semi > 0 and "|" in s[:semi] and re.search(r"\$\?", s[semi:]):
            mv = re.search(r"([A-Za-z_][A-Za-z0-9_]*)\s*=\s*\$\?", s)
            var = mv.group(1) if mv else None
            hits.append(("VIOLATION", path, i, ln.strip()[:110], var))
    return hits

def main(argv):
    paths, quiet = [], False
    for a in argv[1:]:
        if a == "--quiet": quiet = True
        elif a.startswith("-"): pass
        else: paths.append(a)
    paths = paths or DEF
    allh = []
    for p in paths:
        allh += scan(p)
    nofile = [h for h in allh if h[0] == "E_NOFILE"]
    viol = [h for h in allh if h[0] == "VIOLATION"]
    if not quiet:
        print("  扫描: %s" % ", ".join(paths))
        print("  违规: %d%s" % (len(viol), ("　" + " ".join("%s:%d" % (h[1], h[2]) for h in viol[:8])) if viol else ""))
        fatal = 0
        for h in viol[:12]:
            p, n, t = h[1], h[2], h[3]
            var = h[4] if len(h) > 4 else None
            cons = "未取变量"
            if var:
                try:
                    body = io.open(p, encoding="utf-8", errors="ignore").read()
                except OSError:
                    body = ""
                # 该变量是否进过判据（if / exit / && / || / test / [ ）
                used = re.search(r"(if\b[^\n]*\b%s\b|exit\s+\$?%s\b|&&[^\n]*\b%s\b|\|\|[^\n]*\b%s\b|\[\s+[^\]\n]*\$%s)"
                                 % (var, var, var, var, var), body)
                cons = "**有后果**" if used else "无后果（只进打印）"
                if used: fatal += 1
            print("    %s:%d  %s\n        ⇒ %s" % (p, n, t, cons))
        print("  ★ 有后果 = %d｜无后果 = %d" % (fatal, max(0, len(viol) - fatal)))
        print("  通过: %s" % ("YES" if not viol and not nofile else "NO"))
    if nofile:
        print("  E_NOFILE: %s" % nofile[0][1])
        return 2
    return 1 if viol else 0

if __name__ == "__main__":
    sys.exit(main(sys.argv))
