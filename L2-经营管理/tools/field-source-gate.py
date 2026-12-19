#!/usr/bin/env python3
"""field-source-gate.py — 字段名 / 活动态词表 / 可验收性判定的静态门禁（TSK-DEL-0580 AC① AC② AC④ AC⑤）。

背景（4 个实测实例，全部可从台账复算）：
  ① 字段名两套：台账字段是 `category`，多处代码写 `d.get("kind")`、`d.get("ev")` —— 静默拿 None，
     不报错、不区分「没这个键」和「值是 None」。实测 `tools/task-field-gap.py` 的
     `_im("task-status") if False` 是死代码，`_classify()` 任何异常都返回 "unknown"。
  ② 活动集三套答案：同一时刻「现在有几张活单」被答成 8 / 14 / 29（`config/task-status-classes.json`
     的 `_comment` 记着这件事）。全局表只解决「状态属于哪一类」，DEL/GRV/DEC 每类活动态不同，
     于是每个工具又各拍一份 —— 本单的真源是 `config/task-category-active.json`。
  ③ AC 长度代理：拿 `len(acceptance_criteria) < 150` 判断「AC 够不够」。
     实测反例 TSK-DEL-0120：AC 109 字，内含「python3 src/engine/registry.py --run <id> 返回成功（exit 0）」
     —— 长度短但可验收；TSK-GRV-225/226/227：AC 6 字「总裁验收确认」—— 短且不可验收。
     长度与可验收性无关，判据必须是四要素之一（文件:行号 / 命令+期望输出 / 字段名+取值 / 状态转移）。
  ④ 单一真源冒充全集：DEL 的活动集被当成「所有活单」用。实测按卡 1109 张里有 22 张属于
     `?` / `DESIGN` / `DEV` / `DSH-gateway-bug` 类别，任何跨类别合计必须显式声明排除了哪些类别。

判据（任一命中 = 阻断，退出码 1）：
  F1 字段名错名：`<obj>.get("kind"|"type"|"ev"|"evidence_ref"|"ac"|"owner")` —— 必须走 field()/has()
  F2 内联活动态词表：字面量列表/元组/集合以状态词开头（`["open","in_progress",…]`）
  F3 AC 长度代理：对 AC 取 len() 再与常数比较
  F4 未知状态静默归类：`return "unknown"` / `or "unknown"`
  F5 未声明的入口用户：文件 import 了 task-field-source 却没登记进 SCOPE（防止真源被绕过、悄悄长出第 N 套）
  F6 裸 evidence 迭代：`for e in r.get("evidence")` —— 存量里 evidence 有 4 种存储形状（null /
     list[dict] / list[str] / 裸 str，实测 955/137/2/15 张），裸 str 会被逐字符遍历：
     实测把 15 张裸字符串单放大成 2064 个「单字符证据」，虚增 137 倍。必须先 normalize_evidence()

允许出现的位置（唯一实现 = 本白名单，其余一律不合法）：
  tools/task-field-source.py        字段语义 + 状态分类 + 活动集 + 可验收性判定的唯一实现
  config/task-status-classes.json   全局状态分类（既有真源，本单不改）
  config/task-category-active.json  每类别活动集（引用全局表的分类，不复制状态名以外的语义）
  tools/field-source-gate.py        本门禁自身（规则表里必须写出被禁的字面量）
  tools/_test-field-source-20261126.py  三阶自证（必须能写出坏样本）
  行内豁免：`gate-allow: <理由>` —— 只允许出现在注释行，且理由不得为空

用法：
  python3 tools/field-source-gate.py             # 扫 SCOPE（=0 才通过）
  python3 tools/field-source-gate.py --all       # 另报全树库存（只统计，不判红）
  python3 tools/field-source-gate.py --root DIR  # 换根（自证用）
  python3 tools/field-source-gate.py --root DIR --discover  # 扫 DIR/tools 下全部文件（排除白名单）
  python3 tools/field-source-gate.py --selftest  # 三阶自证：坏样本必红 / 好样本必绿 / 真树必绿
"""
from __future__ import annotations

import os
import re
import sys

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

#: 已声明适用范围（AC⑤）：本门禁对这些文件判红/绿。其余文件只进库存报表 + 烧减清单。
SCOPE = [
    "tools/task-field-source.py",
    "tools/task-field-gap.py",
    "tools/_test-field-source-20261126.py",
]

#: 允许写出被禁字面量的文件（唯一实现 / 全局分类表 / 每类别活动集 / 本门禁 / 自证测试）
ALLOW = {
    "tools/task-field-source.py",
    "tools/field-source-gate.py",
    "tools/_test-field-source-20261126.py",
    "config/task-status-classes.json",
    "config/task-category-active.json",
}

STATUS_WORDS = (
    "open|in_progress|blocked|pending|closed|executed|ruled|verified|accepted|rejected|"
    "canceled|cancelled|done|proposed|stale|pending_dispatch|pending_president|"
    "pending_close|partial_done|pending_clarification|ruled_pending_execution|superseded|ready"
)

RULES = [
    ("F1", "字段名错名（.get 静默拿 None）——必须走 field()/has()",
     re.compile(r"""\.get\(\s*['"](?:kind|type|ev|evidence_ref|ac|owner)['"]\s*[,)]""")),
    ("F2", "内联活动态词表——必须走 active_states(category) / class_of(status)",
     re.compile(r"""[\[{(]\s*['"](?:%s)['"]\s*[,)}]""" % STATUS_WORDS)),
    ("F3", "AC 长度代理——可验收性判据必须是四要素之一（derive_ready）",
     re.compile(r"""len\s*\([^)\n]*(?:acceptance_criteria|ac_len|ac_text|AC)[^)\n]*\)\s*[<>]""")),
    ("F4", "未知状态静默归类——必须抛 UnknownState 或单列 unknown 并计数",
     re.compile(r"""(?:return|or)\s+['"]unknown['"]""")),
    ("F6", "裸 evidence 迭代——必须先 normalize_evidence()（裸 str 会被逐字符遍历）",
     re.compile(r"""for\s+\w+\s+in\s+[^:\n]{0,80}?(?:\.get\(\s*['"]evidence|\[\s*['"]evidence)""")),
]

#: 「唯一实现」里允许出现被禁字面量（规则表/别名表本身就要写出来）。
#: 自动跟随 RULES —— 加规则不必再改 scan_file()，避免「新规则悄悄对真源也生效」。
UNIQUE_IMPL_RULES = tuple(rid for rid, _d, _r in RULES)

WAIVER = re.compile(r"""#.*gate-allow:\s*(\S.*)$""")


def _strip_docstrings(src: str):
    """返回逐行 (行号, 内容, 是否在注释/文档字符串内)。

    判据只看可执行代码：在 docstring 里写反例（比如把 `len(acceptance_criteria) < 150`
    当反面教材贴出来）不该被判红，但那种写法也不执行。
    """
    out = []
    in_doc = False
    for i, line in enumerate(src.splitlines(), 1):
        stripped = line.strip()
        if stripped.startswith("#"):
            out.append((i, line, True))
            continue
        fences = line.count('"""') + line.count("'''")
        if not in_doc and fences == 0:
            out.append((i, line, False))
            continue
        if in_doc:
            if fences:
                in_doc = False
            out.append((i, line, True))
            continue
        if fences % 2 == 1:
            in_doc = True
            out.append((i, line, True))
        else:
            out.append((i, line, True))  # 单行 docstring
    return out


def scan_file(path: str, rel: str):
    """返回 [(规则号, 说明, rel:line, 原文)]。"""
    hits = []
    try:
        src = open(path, encoding="utf-8", errors="replace").read()
    except OSError:
        return hits
    allow_all = rel in ALLOW
    for lineno, line, inert in _strip_docstrings(src):
        if inert:
            continue
        m = WAIVER.search(line)
        if m and m.group(1).strip():
            continue
        for rid, desc, rx in RULES:
            if rx.search(line):
                if allow_all and rid in UNIQUE_IMPL_RULES:
                    # 唯一实现里允许出现被禁形状（规则表、别名表本身就要写这些字面量）
                    continue
                hits.append((rid, desc, "%s:%d" % (rel, lineno), line.strip()[:160]))
    return hits


def scan(root: str, files):
    hits = []
    for rel in files:
        p = os.path.join(root, rel)
        if os.path.isfile(p):
            hits.extend(scan_file(p, rel))
    return hits


def undeclared_users(root: str):
    """F5：import 了真源却没登记进 SCOPE 的文件。"""
    bad = []
    tools = os.path.join(root, "tools")
    if not os.path.isdir(tools):
        return bad
    for name in sorted(os.listdir(tools)):
        if not (name.endswith(".py") or name.endswith(".sh")):
            continue
        rel = "tools/" + name
        if rel in SCOPE or rel in ALLOW:
            continue
        try:
            src = open(os.path.join(tools, name), encoding="utf-8", errors="replace").read()
        except OSError:
            continue
        if "task-field-source" in src or "task_field_source" in src:
            bad.append(rel)
    return bad


def inventory(root: str):
    """全树库存：只报数，不判红（AC① 的 0 是烧减终态，不是今天的事实）。"""
    rows = []
    for d in ("tools", "scripts"):
        base = os.path.join(root, d)
        if not os.path.isdir(base):
            continue
        for name in sorted(os.listdir(base)):
            if not name.endswith(".py"):
                continue
            rel = "%s/%s" % (d, name)
            hits = scan_file(os.path.join(base, name), rel)
            if hits:
                rows.append((rel, hits))
    return rows


def _selftest() -> int:
    import shutil
    import tempfile

    tmp = tempfile.mkdtemp(prefix="field-gate-")
    ok = True

    def emit(rel, body):
        p = os.path.join(tmp, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True) if os.path.dirname(p) else None
        with open(p, "w", encoding="utf-8") as f:
            f.write(body)
        return p

    # ── 一阶：坏样本必红（每条规则各一个，规则失灵会被看见） ──
    bad = {
        "tools/f1.py": 'v = r.get("kind")\n',
        "tools/f2.py": 'ACT = ["open", "in_progress", "blocked"]\n',
        "tools/f3.py": "if len(acceptance_criteria) < 150: pass\n",
        "tools/f4.py": 'def cls(s):\n    return "unknown"\n',
        "tools/f6.py": 'for e in (r.get("evidence") or []):\n    n += 1\n',
    }
    for rel, body in bad.items():
        emit(rel, body)
    hits = scan(tmp, list(bad))
    seen = {h[0] for h in hits}
    for rid, _, _rx in RULES:
        if rid not in seen:
            print("❌ 一阶：规则 %s 没有命中坏样本（判据失灵）" % rid)
            ok = False
    if len(hits) != len(bad):
        print("❌ 一阶：坏样本 %d 个，命中 %d 条（应 %d 条，多余命中说明规则串味）：%s"
              % (len(bad), len(hits), len(bad), [h[2] for h in hits]))
        ok = False
    if ok:
        print("✅ 一阶：%d 个坏样本各被打中 1 条（%s 均有鉴别力）"
              % (len(bad), "/".join(rid for rid, _, _ in RULES)))

    # ── 二阶：好样本必绿（走入口的写法一条都不许命中） ──
    good_dir = tempfile.mkdtemp(prefix="field-gate-good-")
    good = {
        "tools/g1.py": 'from task_field_source import field\nv = field(r, "category")\n',
        "tools/g2.py": "from task_field_source import active_states\nACT = active_states(\"DEL\")\n",
        "tools/g3.py": 'from task_field_source import derive_ready\nready, why = derive_ready(ac)\n',
        "tools/g4.py": 'from task_field_source import class_of\nk = class_of(st) or None  # gate-allow: 回退到显式 None，非静默归类\n',
        "tools/g5.py": 'x = r.get("status")  # 读值是允许的，判存在才必须走 has()\n',
    }
    for rel, body in good.items():
        p = os.path.join(good_dir, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        open(p, "w", encoding="utf-8").write(body)
    gh = scan(good_dir, list(good))
    if gh:
        print("❌ 二阶：好样本被误判：%s" % [(h[0], h[2]) for h in gh])
        ok = False
    else:
        print("✅ 二阶：5 个合规样本 0 命中（含 1 条注释豁免、1 条读值写法）")

    # ── 三阶：真树必绿 + 未声明用户必空 ──
    real = scan(ROOT, SCOPE)
    if real:
        print("❌ 三阶：SCOPE 内真树命中 %d 条：" % len(real))
        for h in real[:10]:
            print("   [%s] %s  %s" % (h[0], h[2], h[3]))
        ok = False
    else:
        print("✅ 三阶：SCOPE %d 个文件 0 命中" % len(SCOPE))
    users = undeclared_users(ROOT)
    if users:
        print("❌ 三阶：有文件用了入口却未登记 SCOPE：%s" % users)
        ok = False
    else:
        print("✅ 三阶：无未声明的入口用户（F5）")

    shutil.rmtree(tmp, ignore_errors=True)
    shutil.rmtree(good_dir, ignore_errors=True)
    return 0 if ok else 1


def main() -> int:
    ap = _UP()
    ap.add_argument("--root", default=ROOT)
    ap.add_argument("--all", action="store_true", help="另报全树库存（只统计）")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--discover", action="store_true",
                    help="扫 --root/tools 下全部 .py/.sh（排除 ALLOW）——用于在临时树上验证扫描器有鉴别力")
    a = ap.parse_args()

    if a.selftest:
        return _selftest()

    if a.discover:
        tdir = os.path.join(a.root, "tools")
        files = []
        for fn in sorted(os.listdir(tdir)) if os.path.isdir(tdir) else []:
            rel = "tools/" + fn
            if fn.endswith((".py", ".sh")) and rel not in ALLOW:
                files.append(rel)
        hits = scan(a.root, files)
        print("--discover：扫 %s 下 %d 个文件（白名单 %d 个除外，只用于自证，不是生产口径）"
              % (tdir, len(files), len(ALLOW)))
        if hits:
            print("❌ 命中 %d 条：" % len(hits))
            for rid, desc, loc, text in hits:
                print("  [%s] %s\n        %s\n        %s" % (rid, desc, loc, text))
        else:
            print("✅ 0 命中")
        return 1 if hits else 0

    hits = scan(a.root, SCOPE)
    users = undeclared_users(a.root)
    print("SCOPE（已声明适用范围，%d 个文件）：" % len(SCOPE))
    for rel in SCOPE:
        exists = os.path.isfile(os.path.join(a.root, rel))
        print("   %s %s" % ("✓" if exists else "✗缺文件", rel))
    print("未在 SCOPE 内、因此本门禁不判红的类别：`?` / `DESIGN` / `DEV` / `DSH-gateway-bug`"
          "（按卡 22 张，见 config/task-category-active.json:not_covered）")
    if hits:
        print("\n❌ 命中 %d 条：" % len(hits))
        for rid, desc, loc, text in hits:
            print("  [%s] %s\n        %s\n        %s" % (rid, desc, loc, text))
    else:
        print("\n✅ SCOPE 内 0 命中")
    if users:
        print("❌ F5 未声明的入口用户：%s" % users)

    if a.all:
        rows = inventory(a.root)
        total = sum(len(h) for _, h in rows)
        print("\n库存（只统计，不判红；口径=行正则、含字段读值，属**过宽上界**）：")
        for rel, h in rows[:15]:
            print("   %-48s %4d  %s" % (rel, len(h), ",".join(sorted({x[0] for x in h}))))
        if len(rows) > 15:
            print("   … 其余 %d 个文件" % (len(rows) - 15))
        print("   合计 %d 条 / %d 个文件（tools + scripts）" % (total, len(rows)))
    return 1 if (hits or users) else 0


if __name__ == "__main__":
    sys.exit(main())
