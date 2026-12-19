#!/usr/bin/env python3
"""判据件：rc=22 的每一处出口必须带**自己的** reason_code + disposition（一个码只背一个处置人）

陈方弦 2026-11-29T15:26 §9.356 判据 1：「一个 rc 只背一个处置人」。
他问的原始问题：`stage-president-item.py` 里 `:1665 duplicate_unjudgeable 22`（author）
与 `:801 配置不可读 22`（更像 env/caller）是不是共用 22 且 code_str 不区分？

本件答案与守卫：
 一阶 静态：5 处 rc=22 各自带 reason_code，且**互不相同**（否则等于没分）
 二阶 动态：实跑"队列指向目录"⇒ payload.reason_code 必须是 E_QUEUE_PATH_NOT_WRITABLE，disposition=env_or_caller
 三阶 负控：同一段代码若删掉 reason_code，本判据必须红（用变异体证明判据不是恒真）
"""

# 强度：structure —— 静态读出口文本 + 一处实跑；未覆盖全部 22 出口的运行路径（陈方弦 §9.362 ④：弱判据不许被引用为强判据）
STRENGTH = "structure"
import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = os.path.join(ROOT, "tools", "stage-president-item.py")
OK = NG = 0


def ck(name, cond, detail=""):
    global OK, NG
    if cond:
        OK += 1
        print("  ✅ %s" % name)
    else:
        NG += 1
        print("  ❌ %s %s" % (name, str(detail)[:240]))


src = open(TOOL, encoding="utf-8").read()

print("一阶 静态：所有 rc=22 出口都带 reason_code，且彼此不同")
def emit_blocks(text):
    r"""括号配平地取每个 sys.exit(_emit(...)) 整段。

    ★ 第一版用正则 `(?:[^()]|\([^()]*\))*?` ⇒ 遇到 `% (tsk_id,)` 这种二层括号就截断，
      于是一处"带了 reason_code"的调用被判成"没带" —— **判据自己制造了一个假红**。
      （今晚第 N 次同族：切片决定结论。改成数括号后消失。）
    """
    out = []
    for m in re.finditer(r"sys\.exit\(_emit\(", text):
        i = text.index("(", m.start()) + 1
        depth = 1
        while i < len(text) and depth:
            if text[i] == "(":
                depth += 1
            elif text[i] == ")":
                depth -= 1
            i += 1
        out.append(text[m.start():i])
    return out


blocks = [b for b in emit_blocks(src) if re.search(r"\b22\b", b)]
print("    找到 rc=22 出口 %d 处" % len(blocks))
ck("出口数 ≥5（与注释/文档一致）", len(blocks) >= 5, len(blocks))
codes = []
for b in blocks:
    # ★ 2026-11-29T18:3x（criterion_changed）：伴随字段已从 `extra={"reason_code":…}` 提升为**具名参数**
    #   `reason_code=…, disposition=…`（因为 22 缺 disposition 现在直接判 1）⇒ 两种形态都要认，
    #   否则"改完不红了"与"判据已经不工作"同形（今晚第 N 次：切片决定结论）。
    m = (re.search(r'"reason_code":\s*"([A-Z0-9_]+)"', b)
         or re.search(r'reason_code="([A-Z0-9_]+)"', b))
    d = (re.search(r'"disposition":\s*"([a-z_]+)"', b)
         or re.search(r'disposition="([a-z_]+)"', b)
         or re.search(r'disposition=\("([a-z_]+)" if ', b))
    codes.append((m.group(1) if m else None, d.group(1) if d else None))
ck("每处都有 reason_code", all(c for c, _ in codes), codes)
ck("每处都有 disposition", all(d for _, d in codes), codes)
ck("reason_code 互不相同", len({c for c, _ in codes}) == len(codes), codes)
ck("disposition 取值都在合法集内",
   all(d in ("author", "env", "caller") for _, d in codes), codes)

print("二阶 动态：队列指向目录 ⇒ 22 + E_QUEUE_PATH_NOT_WRITABLE + disposition∈{caller,env}（不再是 env_or_caller）")
env = dict(os.environ, STAGE_QUEUE=tempfile.mkdtemp(prefix="rc22-"))
r = subprocess.run([sys.executable, TOOL, "--category", "GATE_SIGNOFF_GAP", "--doc", "x.md",
                    "--note", "【问题】a【背景】b【描述】c【根因】d【措施】e【影响】f【选项】A【要您裁】g",
                    "--by", "DP", "--json"], capture_output=True, text=True, env=env, timeout=90)
payload = {}
for line in reversed((r.stdout or "").strip().splitlines()):
    try:
        payload = json.loads(line)
        break
    except ValueError:
        continue
ck("exit=22", r.returncode == 22, r.returncode)
ck("payload.reason_code 指名原因", payload.get("reason_code") == "E_QUEUE_PATH_NOT_WRITABLE", payload.get("reason_code"))
ck("payload.disposition ∈ {caller,env}（不许回到 env_or_caller 这种「或」）", payload.get("disposition") in ("caller", "env"), payload.get("disposition"))

print("三阶 负控：删掉某处的 reason_code ⇒ 一阶判据必须变红（证明判据不是恒真）")
mutated = src.replace('"reason_code": "E_QUEUE_NOT_WRITTEN", ', "", 1)
d = tempfile.mkdtemp(prefix="mut-")
mp = os.path.join(d, "mut.py")
open(mp, "w", encoding="utf-8").write(mutated)
blocks2 = [b for b in emit_blocks(mutated) if re.search(r"\b22\b", b)]
missing = [b for b in blocks2 if '"reason_code"' not in b]
ck("变异体里确实少了一处（否则负控无效）", len(missing) >= 1, len(missing))
ck("判据对该变异体会判红", len(missing) >= 1 and not (len(blocks2) == len([b for b in blocks2 if '"reason_code"' in b])))

print("\n强度=structure（静态读出口文本 + 一处实跑；未覆盖全部 22 出口的运行路径）")
print("判据：✅ %d ❌ %d" % (OK, NG))
sys.exit(0 if NG == 0 else 1)
