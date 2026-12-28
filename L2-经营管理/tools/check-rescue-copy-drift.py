#!/usr/bin/env python3
"""副本 ≡ 真身：机判测试副本与 proxy.py 的 rescue 分支是否仍同构。

为什么必须机判（陈正齐 2026-12-02）：②③④ 跑的是测试脚本里**手工复制**的 if/else，
从不碰 proxy.py；今日同构所以结论成立，但没人保证明天还同构 ⇒ 漂移后静默假绿。

判据（陈正齐 07:07 修订后）：
  D1 两份 if/else 在 ast 层面逐节点相等（去注释/空白/行号）—— 唯一硬判据
  行号：**不再当判据**。职责是「现算并打印」：副本 L87-96 ↔ 真身 L1152-1161。
        理由：行号是人工维护的数值，必然过期。本轮实证——同一段代码，
        我量 1152、陈正齐量 1155-1165、真值 1152-1161，三个人三个数。
        要引用位置就引用**本工具的输出**，不引用源码位置。
  D1 边界（明写）：只保证「该 if 节点本身」不变，不保证其上游语句不变
        （例如在 if 之前新增 kept = normalize(kept)，节点不变但行为已变）。
--self-test 负控 5 类：原样必绿；system→sys / 拼接符 / insert 位置 / 常量文本 改一字必红。
rc: 0 同构 / 1 漂移 / 2 定位失败（≠ 同构）
"""
import argparse, ast, re, sys

COPY = "/home/cx/dptest/tools/_test-context-guard-rescue.py"
REAL = "/home/cx/dptest/llm-proxy/proxy.py"


def _norm(n):
    return ast.dump(n, annotate_fields=True, include_attributes=False)


def find_branch(tree):
    """取「首条 system 并入 / 否则 kept.insert(0,…)」那个**最小** If 节点。

    踩过两次：proxy.py 有 4 层嵌套 if 都"包含"这段 insert（1127→1142→1144→1152），
    按"包含"取第一个永远是外层 ⇒ 拿外层比内层副本 ⇒ 假红。必须取最小。
    """
    cands = []
    for n in ast.walk(tree):
        if isinstance(n, ast.If):
            seg = ast.unparse(n)
            if "kept.insert(0" in seg and "isinstance(kept[0]" in seg:
                cands.append((len(seg), n))
    return min(cands)[1] if cands else None


def main():
    ap = argparse.ArgumentParser(allow_abbrev=False)
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args()

    cif = find_branch(ast.parse(open(COPY, encoding="utf-8").read()))
    rif = find_branch(ast.parse(open(REAL, encoding="utf-8").read()))

    if a.self_test:
        if cif is None:
            print("SELFTEST: FAIL（副本里找不到 insert 分支）"); return 1
        base = _norm(cif)
        muts = [
            ("原样", base, True),
            ("system→sys", base.replace("'system'", "'sys'"), False),
            ("拼接符 \\n\\n→\\n", base.replace("'\\n\\n'", "'\\n'"), False),
            ("insert(0→insert(1)", base.replace("Constant(value=0)", "Constant(value=1)"), False),
            ("dict→list", base.replace("Dict(", "List("), False),
            ("常量文本改一字", base.replace("'content'", "'contente'"), False),
        ]
        bad = [n for n, got, want in muts if (got == base) != want]
        for n, got, want in muts:
            print(("  ✅ " if (got == base) == want else "  ❌ ") + "%s ⇒ 同构=%s（应 %s）" % (n, got == base, want))
        print("SELFTEST: %s（%d 负控）" % ("PASS" if not bad else "FAIL %s" % bad, len(muts) - 1))
        return 0 if not bad else 1

    if cif is None or rif is None:
        print("RESULT: FAIL 定位失败（副本=%s 真身=%s）⇒ 这是判据找不到对象，不等于不一致"
              % (cif is not None, rif is not None))
        return 2
    same = _norm(cif) == _norm(rif)
    print("== 副本 ≡ 真身（行号现算，不作判据）==")
    print("  副本 %s L%d-%d  ↔  真身 %s L%d-%d"
          % (COPY.rsplit('/', 1)[-1], cif.lineno, cif.end_lineno,
             REAL.rsplit('/', 1)[-1], rif.lineno, rif.end_lineno))
    print(("  ✅ D1 结构逐节点相等" if same else "  ❌ D1 结构已漂移 —— ②③④ 结论不再对 proxy.py 成立"))
    print("  边界：D1 只保证该 if 节点本身不变，不保证其上游语句不变")
    refs = re.findall(r"L\d+-\d+", open(COPY, encoding="utf-8").read())
    if refs:
        print("  ⚠ 副本里仍有写死的行号引用 %s —— 不作判据（人工数值必过期），建议删除改用本工具输出" % refs)
    print("RESULT: %s" % ("PASS" if same else "FAIL"))
    return 0 if same else 1


if __name__ == "__main__":
    sys.exit(main())
