#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""_test-rules-render-marker-uniq.py —— rules-render.py「注入标记必须唯一」的三阶自证。

背景（TSK-DEL-0942 业界雷达 2026-12-06 第 1 期 A1 ｜ 总裁授权直接改）：
  原实现 `cur.split(AG_BEGIN)[0]` / `cur.split(AG_END, 1)[1]` 取第一次出现的位置。
  文件里只要有**第二个标记字面量**（最正常的来源：文档里教人怎么用标记），
  head 就切在诱饵处、tail 切在第一个 END 之后 ⇒ 示例句被从中间截断、新块插进句子，
  旧的整块原样留着（两块并存），而 apply_inject 返回 ok=True，**零报错**。
  同型修复：上游 spec-kit 1.4.8「Ignore HTML comment blocks during Markdown section
  replacement」(#5683)。

三阶：
  一阶（坏实现）：诱饵件 ⇒ 修好后必须 ok=False **且文件字节不变**（fail-closed，不写半个字）。
  二阶（真件）  ：真实 config/rules/ag-rules.md ⇒ 仍 ok=True（闸不许把正常路径也拦住）。
  三阶（负控）  ：把闸摘掉（mutant）⇒ 同一诱饵件必须**重新变成静默写坏**（ok=True 且落盘后两块并存）。
                  只有三阶变红，才证明二阶的绿是这道闸挣来的，不是别的东西顺手挡住的。

退出码：0 全绿 ／ 1 有断言失败 ／ 2 环境不对（文件缺失等）。
"""
import hashlib
import importlib.util
import os
import re
import shutil
import sys
import tempfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(BASE, "tools", "rules-render.py")
LIVE = os.path.join(BASE, "config", "rules", "ag-rules.md")

BEGIN = "<!-- REGISTRY-AUTO:BEGIN -->"
END = "<!-- REGISTRY-AUTO:END -->"

ok_all = True


def say(tag, ok, detail=""):
    global ok_all
    print(f"{'✅' if ok else '❌'} {tag}{('：' + detail) if detail else ''}")
    if not ok:
        ok_all = False
    return ok


def load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    m._write_baseline = lambda *a, **k: "deadbeef0000"   # 测试不碰基线
    return m


def decoy_doc():
    """诱饵 = 文档里教人怎么用标记（写文档的正常行为，不是恶意输入）。"""
    return ("手写段开头\n"
            f"> 文档示例：标记 `{BEGIN}` 与 `{END}` 这样成对使用\n"
            f"{BEGIN}\n旧注入段\n{END}\n手写段结尾\n")


def sha(b):
    return hashlib.sha256(b).hexdigest()[:16]


def run_case(mod, doc, workdir, tag):
    """把 doc 写进临时注入件，跑 apply_inject（非 dry-run），返回 (ok, msg, 落盘后文本)。"""
    p = os.path.join(workdir, tag + "-ag-rules.md")
    with open(p, "w", encoding="utf-8") as f:
        f.write(doc)
    before = sha(open(p, "rb").read())
    mod.AG_MD = p
    ok, msg = mod.apply_inject([{"id": "R-TEST", "text": "x"}], dry_run=False)
    after_bytes = open(p, "rb").read()
    return ok, msg, after_bytes.decode("utf-8"), before, sha(after_bytes)


def main():
    for f in (SRC, LIVE):
        if not os.path.exists(f):
            print(f"❌ 环境不对，缺 {f}", file=sys.stderr)
            return 2

    tmp = tempfile.mkdtemp(prefix="marker-uniq-")
    try:
        fixed = load(SRC, "rules_render_fixed")

        # ── 一阶：坏实现（诱饵件）—— 必须被拦住且文件零改动
        ok, msg, after, before, after_sha = run_case(fixed, decoy_doc(), tmp, "decoy")
        say("一阶 诱饵件被拒（ok=False）", ok is False, f"返 {ok}｜{msg[:64]}…")
        say("一阶 文件字节未变（fail-closed，不写半个字）", before == after_sha,
            f"{before} → {after_sha}")
        say("一阶 报错里点明次数", ("× 2" in msg or "×2" in msg or "2" in msg) and "不唯一" in msg,
            msg[:80])

        # 缺标记（0 次）仍有自己的话术，不被新闸吃掉
        ok0, msg0, _, _, sha0 = run_case(fixed, "只有手写段，没有标记\n", tmp, "nomarker")
        say("一阶 0 次标记走原话术（缺标记）", ok0 is False and "缺标记" in msg0, msg0[:48])

        # 只有 END 重复（>1 之一）也要拦
        ok1, msg1, _, _, _ = run_case(
            fixed, f"头\n{END} 示例\n{BEGIN}\n旧\n{END}\n尾\n", tmp, "dupend")
        say("一阶 END 重复（×2）也被拦", ok1 is False and "不唯一" in msg1, msg1[:48])

        # ── 二阶：真件不许被拦（注意：run_case 会把 AG_MD 指到临时件，这里必须指回真件）
        fixed.AG_MD = LIVE
        live_ok, live_msg = fixed.apply_inject([], dry_run=True)
        say("二阶 真实 ag-rules.md 仍通过（dry-run）", live_ok is True, live_msg[:64])
        if BEGIN in open(LIVE, encoding="utf-8").read():
            n_b = open(LIVE, encoding="utf-8").read().count(BEGIN)
            n_e = open(LIVE, encoding="utf-8").read().count(END)
            say("二阶 现网文件确实是各 1 次（闸的前提成立）", n_b == 1 and n_e == 1,
                f"BEGIN×{n_b} END×{n_e}")

        # ── 三阶：负控 —— 摘掉闸，同一诱饵必须重新静默写坏
        mut_dir = os.path.join(tmp, "mutant")
        os.makedirs(mut_dir, exist_ok=True)
        src_txt = open(SRC, encoding="utf-8").read()
        mut_txt, n_sub = re.subn(r"if _nb != 1 or _ne != 1:", "if False:  # MUTANT", src_txt)
        mut_path = os.path.join(mut_dir, "rules-render-mutant.py")
        open(mut_path, "w", encoding="utf-8").write(mut_txt)
        say("三阶 变异体已生成（闸被摘掉 1 处）", n_sub == 1, f"替换 {n_sub} 处")

        mutant = load(mut_path, "rules_render_mutant")
        m_ok, m_msg, m_after, m_before, m_sha = run_case(mutant, decoy_doc(), tmp, "mutant")
        m_begins = m_after.count(BEGIN)
        say("三阶 负控确实静默写坏（ok=True，零报错）", m_ok is True, f"返 {m_ok}｜{m_msg[:48]}")
        say("三阶 落盘后两块并存（BEGIN×2 = 新旧并存）", m_begins == 2,
            f"BEGIN×{m_begins}｜sha {m_before} → {m_sha}")
        # 真判据：诱饵那**整行**被从中间切开（原行不再存在），片段被夹在新块两侧。
        # 反例（我第一次写错了）：用「文档示例」四个字是否还在判断 —— 前半句还在，恒真。
        decoy_line = decoy_doc().splitlines()[1]
        say("三阶 诱饵行被从中间切开（原行不再存在）", decoy_line not in m_after,
            "整行消失 = 被 block 截断")
        say("三阶 片段被夹在注入块两侧（句子中间插进了新块）",
            m_after.split(BEGIN)[0].rstrip().endswith("`")
            and m_after.index("这样成对使用") > m_after.index(BEGIN),
            f"head 结尾={m_after.split(BEGIN)[0][-6:]!r}｜后半句位置在块之后="
            f"{m_after.index('这样成对使用') > m_after.index(BEGIN)}")

        # ── 四阶：同型两处读者（读错值比写坏更阴，静默数出错的成员集合）
        import contextlib
        import io
        import subprocess

        decoy = os.path.join(tmp, "decoy-inject.md")
        open(decoy, "w", encoding="utf-8").write(decoy_doc())
        env = dict(os.environ, RULES_INJECT=decoy,
                   RULES_EFFECTIVENESS_OUT=os.path.join(tmp, "eff.json"))
        r = subprocess.run([sys.executable, os.path.join(BASE, "tools/rules-effectiveness.py")],
                           capture_output=True, text=True, env=env, timeout=120)
        say("四阶 rules-effectiveness：诱饵件下明说『标记不唯一』",
            "标记不唯一" in (r.stdout + r.stderr), f"rc={r.returncode}")
        r2 = subprocess.run([sys.executable, os.path.join(BASE, "tools/rules-effectiveness.py")],
                            capture_output=True, text=True, timeout=120)
        say("四阶 rules-effectiveness：真件不误报", "标记不唯一" not in (r2.stdout + r2.stderr),
            f"rc={r2.returncode}")

        notify = load(os.path.join(BASE, "tools/rules-rework-notify.py"), "rework_notify")
        fake = os.path.join(tmp, "fake-base")
        os.makedirs(os.path.join(fake, "config", "rules"), exist_ok=True)
        open(os.path.join(fake, "config", "rules", "ag-rules.md"), "w",
             encoding="utf-8").write(decoy_doc())
        notify.BASE = fake
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            got = notify.injected_ids()
        say("四阶 rules-rework-notify：诱饵件下返回空且喊一声",
            got == [] and "标记不唯一" in err.getvalue(),
            f"返 {got}｜stderr 有警告={'标记不唯一' in err.getvalue()}")
        notify.BASE = BASE
        say("四阶 rules-rework-notify：真件仍数得出成员", len(notify.injected_ids()) > 0,
            f"数到 {len(notify.injected_ids())} 条")

        print()
        print(f"{'全绿' if ok_all else '有红'}：三阶自证（含四阶·同型读者）"
              f"{'通过' if ok_all else '失败'}")
        return 0 if ok_all else 1
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
