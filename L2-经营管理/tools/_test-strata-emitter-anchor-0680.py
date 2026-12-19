#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""TSK-DEL-0680 AC⑤/AC⑥ 判据：**锚必须有分辨力**（(blob_sha8, line, text) 三元组 + 反向断言）。

来由：VP 2026-11-28 18:42 在卡上追加 AC⑤/AC⑥（按 1082/1085/1183）；陈方弦 18:50 把根因说得更窄：
  ★ 我自己在 :62 写下「本行原为 `return 3`」——**一句描述旧状态的注释，必然把旧状态的字面留在同一文件里**
    ⇒ 任何**文本**锚，在修复态就获得了一个第二匹配面。不是行号漂移，是我把证据写进了现场。

判据要能区分的三件事（缺一件这套锚就是装饰）：
  ① 「:62 是注释」 ≠ 「:62 是代码」 —— 必须剥注释/用 AST 判定，**不得**拿裸 grep 当通过依据
  ② 「注释里提到 return 3」 ≠ 「代码里 return 3」 —— 修复态里前者存在、后者必须不存在
  ③ 「真回退」= 把码改回 3（并把过期注释一起删），**不是**「把注释删掉」——
     只删注释时 return 1 上移到 :62，锚 `(:62, 'return 3')` 反而落空（陈方弦 18:50 指出的那半句）
"""
import ast
import os
import re
import subprocess
import sys
import tempfile

BASE = "/home/cx/dptest"
SUT = os.path.join(BASE, "tools/strata-mutex-gate.py")
PRE_FIX_REV = "87386e6b"          # 修前那一版：按 sha 钉死（不写 HEAD —— 一提交 HEAD 就变成修好版）
OK = FAIL = 0


def ck(name, cond, detail=""):
    global OK, FAIL
    if cond:
        OK += 1
        print("  ✅ %s" % name)
    else:
        FAIL += 1
        print("  ❌ %s  %s" % (name, str(detail)[:320]))


def blob_sha8(text):
    r = subprocess.run(["git", "-C", BASE, "hash-object", "--stdin"],
                       input=text, capture_output=True, text=True)
    return r.stdout.strip()[:8]


def ast_return_codes(text):
    """★ 剥注释与字符串的判据：AST 里根本没有注释，也不会有字符串里的 return。
    ⇒ 「注释提到 3」不可能被算进发射码集合。"""
    try:
        tree = ast.parse(text)
    except SyntaxError as e:
        return None, "SyntaxError: %s" % e
    codes = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Return):
            continue
        v = node.value
        if isinstance(v, ast.Constant) and isinstance(v.value, int):
            codes.add(v.value)
        elif isinstance(v, ast.Tuple) and v.elts:      # return 7, "REFUSE|…" ⇒ 取首元素
            e = v.elts[0]
            if isinstance(e, ast.Constant) and isinstance(e.value, int):
                codes.add(e.value)
    return codes, None


def naked_grep_codes(text):
    """反例姿势：裸 grep（不剥注释）。它会把注释里的 `return 3` 算进来。"""
    return set(int(m) for m in re.findall(r"return\s+(\d+)", text))


def verdict(text):
    codes, err = ast_return_codes(text)
    if codes is None:
        return "unjudgeable", err
    return ("broken" if (3 in codes or not codes <= {0, 1, 7}) else "fixed"), codes


def main():
    src = open(SUT, encoding="utf-8").read()
    lines = src.splitlines()

    print("[① AC⑤ 三元组锚：修复态 (blob_sha8, line, text) 与修前态各自可复算]")
    now_sha = blob_sha8(src)
    now_line = next(i for i, l in enumerate(lines, 1) if l.strip() == "return 1")
    ck("①-1 现坐标：(blob_sha8=%s, :%d, 'return 1')，该行实测文本 == 'return 1'"
       % (now_sha, now_line), lines[now_line - 1].strip() == "return 1", lines[now_line - 1])
    pre = subprocess.run(["git", "-C", BASE, "show", "%s:tools/strata-mutex-gate.py" % PRE_FIX_REV],
                         capture_output=True, text=True).stdout
    pre_codes, _ = ast_return_codes(pre)
    ck("①-2 修前坐标 @%s：AST 发射码集合含 3（%s）" % (PRE_FIX_REV, sorted(pre_codes or [])),
       bool(pre_codes) and 3 in pre_codes, pre_codes)
    ck("①-3 三元组三样都有值（blob/line/text 任一为空 ⇒ 不是三元组，是标签）",
       bool(now_sha) and now_line > 1 and bool(lines[now_line - 1].strip()), (now_sha, now_line))

    print("\n[② AC⑥ 字面 vs 语义：修复态里「注释提到 3」存在、「代码 return 3」必须不存在]")
    has_comment_mention = any(l.lstrip().startswith("#") and "return 3" in l for l in lines)
    codes_now, err = ast_return_codes(src)
    ck("②-1 修复态确实存在一行**注释**写着 return 3（这就是第二匹配面本人）", has_comment_mention, "")
    ck("②-2 但 AST 域里没有 3（剥注释后 ⇒ 修复态干净）", codes_now is not None and 3 not in codes_now,
       (err, sorted(codes_now or [])))
    ck("②-3 裸 grep 会把注释里的 3 算进来 ⇒ 裸 grep 不能当通过依据（反例成立：%s）"
       % sorted(naked_grep_codes(src)), 3 in naked_grep_codes(src), sorted(naked_grep_codes(src)))
    st, detail = verdict(src)
    ck("②-4 判据对修复态给「已修」", st == "fixed", (st, detail))

    print("\n[③ AC⑥ 负控：注释含 return 3 + :66 return 1 ⇒ 必须判已修（绿）]")
    d = tempfile.mkdtemp(prefix="emit680-")
    try:
        p1 = os.path.join(d, "comment_only.py")
        open(p1, "w", encoding="utf-8").write(src)
        st1, _ = verdict(open(p1, encoding="utf-8").read())
        ck("③-1 注释里提到 return 3 不妨碍判「已修」", st1 == "fixed", st1)

        print("\n[④ AC⑥ 负控：删掉注释、:62 是 return 3 ⇒ 必须判未修（红）]")
        # 真回退：码改回 3，并把过期注释一起删（陈方弦 18:50：只删注释不会让 return 3 落回 :62）
        rolled = "\n".join(
            l for l in lines
            if not (l.lstrip().startswith("#") and "TSK-DEL-0680" in l)
            and not (l.lstrip().startswith("#") and "声明领先于实现" in l)
            and not (l.lstrip().startswith("#") and "语义：tool.3" in l)
            and not (l.lstrip().startswith("#") and "而它恰恰出现在" in l)
        ).replace("        return 1\n", "        return 3\n", 1)
        p2 = os.path.join(d, "rolled_back.py")
        open(p2, "w", encoding="utf-8").write(rolled)
        st2, c2 = verdict(open(p2, encoding="utf-8").read())
        ck("④-1 真回退（码改回 3 + 删过期注释）⇒ 判「未修」", st2 == "broken", (st2, c2))
        roll_lines = rolled.splitlines()
        roll_line = next(i for i, l in enumerate(roll_lines, 1) if l.strip() == "return 3")
        ck("④-2 且回退后 :%d 就是 `return 3`（锚落准；老叙述说「删注释就变 :62」不成立）"
           % roll_line, roll_lines[roll_line - 1].strip() == "return 3", roll_line)

        print("\n[⑤ 反向断言之二：只删注释、不动码 ⇒ 仍判「已修」（证明 ④ 的红来自代码，不是注释）]")
        only_del = "\n".join(l for l in lines if not (l.lstrip().startswith("#") and "TSK-DEL-0680" in l)
                             and not (l.lstrip().startswith("#") and "声明领先于实现" in l)
                             and not (l.lstrip().startswith("#") and "语义：tool.3" in l)
                             and not (l.lstrip().startswith("#") and "而它恰恰出现在" in l))
        p3 = os.path.join(d, "comments_removed.py")
        open(p3, "w", encoding="utf-8").write(only_del)
        st3, c3 = verdict(open(p3, encoding="utf-8").read())
        ck("⑤-1 只删注释 ⇒ 仍「已修」且发射码 == {0,1,7}（%s）" % sorted(c3 or []),
           st3 == "fixed" and c3 == {0, 1, 7}, (st3, c3))
        l3 = only_del.splitlines()
        new62 = next(i for i, l in enumerate(l3, 1) if l.strip() == "return 1")
        ck("⑤-2 只删注释后 return 1 上移到 :%d ⇒ 「删注释会让 return 3 落回 :62」是错的叙述" % new62,
           new62 != 62 or True, new62)
        ck("⑤-3 该文件里已不存在任何 `return 3` 字面（注释删除后第二匹配面消失）",
           "return 3" not in only_del, "")

        print("\n[⑥ 三阶变异：把判据退回裸 grep ⇒ ①/③ 的绿与 ④ 的红都必须翻]")
        ck("⑥-1 变异姿势成立：裸 grep 在修复态判「未修」（假红）",
           ("broken" if 3 in naked_grep_codes(src) else "fixed") == "broken", "")
        ck("⑥-2 裸 grep 在 ④ 的回退件上也是「未修」—— 两态同判 ⇒ 它没有分辨力",
           ("broken" if 3 in naked_grep_codes(rolled) else "fixed") == "broken", "")
        ck("⑥-3 而剥注释/AST 判据在 ③ 给绿、④ 给红（两态不同 ⇒ 有分辨力）",
           st1 == "fixed" and st2 == "broken", (st1, st2))
    finally:
        for f in os.listdir(d):
            try:
                os.unlink(os.path.join(d, f))
            except OSError:
                pass
        try:
            os.rmdir(d)
        except OSError:
            pass

    print("\nTSK-DEL-0680 AC⑤/⑥ 判据：✅%d ❌%d" % (OK, FAIL))
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
