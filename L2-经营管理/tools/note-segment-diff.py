#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""note 段名机检（只读）：一次 note 重写有没有"丢段"。

来处（陈方弦 2026-11-28 13:59 裁示 ②）：不许开 `--note-append` 旁路，改走"合规化迁移"，
并给了最便宜的机检 —— **新旧 note 的段名集合必须相等**。理由是我今天的事故：
`regex 【选项】.*` 贪婪吃掉了后面所有段，而**文本比对看不出来（整段都变了），段名集合一眼就看出来**。

★ 但我第一次跑这条机检时自己又犯了同族错：用了 `【[^】]{1,24}】`（限长 24），
  而我的补充段名有 50+ 字 ⇒ 那个段被判"不存在"，结论错报成"9 段 = 9 段、无新增"。
  这正是 §9.21：**「不存在」的范围必须用命令表达** —— 我把上界写成 24，就是给"不存在"设了个假边界。
  ⇒ 本件一律 `【[^】]*】` **无上界**，并额外输出"最长段名长度"，让限长类缺陷无法藏身。

用法：
  python3 tools/note-segment-diff.py --task TSK-DEC-0674          # 该卡全部历史版本两两比
  python3 tools/note-segment-diff.py --all --limit 20             # 全台账扫"历史上丢过段"的卡
  python3 tools/note-segment-diff.py --task X --from 0 --to 2     # 指定版本
退出码：0 无丢段｜1 有卡丢段｜2 台账不可读（不猜）
只读：不写台账、不改卡。
"""
import json
import os
import re
import sys

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REG = os.environ.get("TASK_REGISTRY") or os.path.join(ROOT, "data", "task-registry.jsonl")
SEG = re.compile(r"【[^】]*】")          # ★ 无上界：限长会把长段名静默判成"不存在"
# 五段结构里的"实质段"：丢了这些才叫"读者读到的意思少了一块"。
# 其余（【源：…】【注】这类元信息段）丢了要报，但不能与实质段混成一个数 ——
# 否则 87 这个数就没法用于决策（陈方弦 706：否定必须给出字段/范围，不能只给一个总量）。
SUBSTANTIVE = ("【问题】", "【背景】", "【描述】", "【根因】", "【措施】", "【要您裁】",
               "【影响】", "【选项】", "【决策建议】", "【建议】")


def segs(text):
    return SEG.findall(str(text or ""))


def unclosed(text):
    """有 `【` 却没有配对的 `】` ⇒ 这一段**被我静默丢掉了**。

    ★ 陈方思 2026-11-28 15:45：「判据可以有『我不判』的分支，但不许有『我不说』的分支。」
      忽略必须被**计数并出现在输出里** —— 否则"段名丢了"与"段名写坏了"在报告上同形。
    """
    t = str(text or "")
    return max(t.count("【") - len(SEG.findall(t)), 0)


def load_versions(path):
    """{id: [note_str, ...]} 按台账行序（同一卡多次 --note 各留一行）。"""
    out, order = {}, []
    with open(path, encoding="utf-8", errors="ignore") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                d = json.loads(line)
            except Exception:
                continue
            tid = d.get("id")
            if not tid:
                continue
            if tid not in out:
                out[tid] = []
                order.append(tid)
            out[tid].append(str(d.get("note") or ""))
    return out, order


def segment_bodies(text):
    """{段名: 该段正文}（段名到下一个段名之间）。用于区分「段名改了」与「内容真的没了」。"""
    out = {}
    marks = [(m.start(), m.group(0)) for m in SEG.finditer(text)]
    for k, (pos, name) in enumerate(marks):
        end = marks[k + 1][0] if k + 1 < len(marks) else len(text)
        out.setdefault(name, text[pos + len(name):end].strip())
    return out


def shingles(text, k=8):
    t = re.sub(r"\s+", "", str(text or ""))
    return {t[x:x + k] for x in range(0, max(0, len(t) - k + 1))} or ({t} if t else set())


def contained(old_body, new_text, thresh=0.5):
    """旧段正文的 8 字切片有多少比例还出现在新 note 里。

    ★ 为什么不用"前 30 字当探针"：实测 TSK-DEC-20261133 的 v1 把四个段压成一段无【】正文，
      段落标记被去掉、文字也重排过 ⇒ 探针一定打不中，而结论会错报成"内容也没了"。
      「内容还在不在」必须用**可容忍重排的相似度**，不能用前缀精确匹配。
    """
    body = re.sub(r"\s+", "", str(old_body or ""))
    newn = re.sub(r"\s+", "", str(new_text or ""))
    if not body:
        return 1.0
    # ★ 短段（≤8 字，如「建议选 A。」）没有 8 字切片可分 ⇒ 直接用整段包含判断。
    #   不做这个兜底，短段会被恒判"内容没了"：这正是 ②-1 那条判据抓出来的假红。
    if len(body) <= 8:
        return 1.0 if body in newn else 0.0
    a = shingles(old_body)
    if not a:
        return 1.0
    b = shingles(new_text)
    return len(a & b) / float(len(a))


# ★ 代码里出现过的硬编码上界（有人再写 `{1,24}` 这类形状规则时，把它登记在这里，
#   本件就会在"最长段名恰好等于上界"时判"边界可疑"—— 因为那正是边界切掉东西的样子）。
# ★ 陈方弦 2026-11-28 15:45（§9.76c）实测：同一件、同一对象、命令行只差一半 ⇒ **结论相反**：
#     python3 tools/note-segment-diff.py --task TSK-DEC-0674                  ⇒ rc=0
#     SEG_CAP_HINTS=51 python3 … --task TSK-DEC-0674                          ⇒ rc=1（边界可疑）
#     SEG_CAP_HINTS=60 …                                                      ⇒ rc=0
#   那"差的一半"不在 argv 里。**「复制命令」不等于「复制口径」：环境变量在复制时会被静默丢掉。**
#   ⇒ 修法两条：① 增加 `--seg-cap 51` 显式参数（可与环境变量等价，但**看得见**）
#              ② 一旦口径来自环境变量，输出**必须回显来源**，让抄走命令行的人知道自己漏了什么。
_CAP_SRC = "默认（内置空集）"
CAP_HINTS = frozenset(
    int(x) for x in str(os.environ.get("SEG_CAP_HINTS") or "").replace(" ", "").split(",") if x
)
if CAP_HINTS:
    _CAP_SRC = "环境变量 SEG_CAP_HINTS=%s（★复制命令不会带上它）" % ",".join(str(x) for x in sorted(CAP_HINTS))


def diff_versions(tid, versions, i, j, quiet=False):
    a, b = versions[i], versions[j]
    sa, sb = segs(a), segs(b)
    lost = [s for s in dict.fromkeys(sa) if s not in sb]
    added = [s for s in dict.fromkeys(sb) if s not in sa]
    longest = max((len(s) for s in sb), default=0)
    _unclosed = unclosed(b)
    # ★ 段名丢了不等于内容丢了：台账里大量是【建议】→【决策建议】这类**改名**。
    #   区分办法：旧段正文的 8 字切片重合率 ≥0.5 ⇒ 内容还在（重排/改名/并段），否则 ⇒ 内容缺失。
    #   不分这两档，"丢段 87"这种数就没法用来决策（读者无法判断是重排还是改意）。
    ob = segment_bodies(a)
    renamed, dropped = [], []
    for name in lost:
        body = ob.get(name) or ""
        frac = contained(body, b)
        if frac >= 0.5:
            renamed.append(name)
        else:
            dropped.append(name)
    # ★ 第三档：末版是不是"裁定后的压缩"。实测 TSK-DEC-20261205：v0 五段 258 字，
    #   v2 变成「【已裁 A·落地中】总裁 11-17T23:19 裁 A…本卡不再作为待裁项」132 字 ——
    #   这是**合法压缩**，不是丢段。不区分它会得出"85 张被改意"这种吓人但错的结论。
    # ★ 抽样验证后扩充（陈方弦 §9.21：每一条"不存在"都要能被命令反驳）：
    #   实测 3/3 抽样全是合法改写 —— 20261223 是"上台纠错补记"、20261215 是"同题合并进 0327"。
    #   所以"合法改写"的标记不止裁定，还有**合并/退回重写/不再作为待裁项/上台纠错**。
    RULED = ("已裁", "裁定", "已关闭", "落地中", "已落地", "CLOSED", "closed", "已决",
             "合并", "退回重写", "不再作为待裁项", "上台", "纠错", "并入", "迁移")
    tail = b
    post_ruled = any(k in tail for k in RULED)
    rec = {"id": tid, "from": i, "to": j, "lost": lost, "added": added,
           "renamed": renamed, "dropped": dropped, "post_ruled": post_ruled,
           "segments": [len(sa), len(sb)], "longest_seg_len": longest,
           # ★ 陈方思 2026-11-28 15:45：「判据可以有『我不判』的分支，但不许有『我不说』的分支。」
           #   有 `【` 没 `】` 的段会被 SEG 静默丢掉 ⇒ 必须计数并出现在输出里，
           #   否则"段名丢了"与"段名写坏了"在报告上同形，而修法完全不同。
           "unclosed_segment_name": _unclosed,
           "chars": [len(a), len(b)]}
    # ★ 陈方弦 2026-11-28 14:41（§9.49 补一）：**任何"按形状检索"的规则（限长/限量/限格式），
    #   其边界必须由数据决定并**打印出来**；手写的上界会把"我没考虑到"伪装成"它不存在"。**
    #   机检化（他给的判据原文）：**检索类判据必须同时输出「命中 n 条」与「边界值」；
    #   边界值贴到上限 ⇒ 直接判"边界可能切掉了东西"，不许报绿。**
    #   ⇒ 本件：段名正则无上界（数据决定），并额外报「最长段名」；
    #     若最长段名恰好等于代码里任何一处硬编码上界（下面 CAP_HINTS 里的数），判"边界可疑"。
    boundary_suspect = longest in CAP_HINTS
    rec["boundary_suspect"] = boundary_suspect
    if not quiet:
        flag = "❌丢段" if lost else ("⚠️边界可疑" if boundary_suspect else "✅")
        print("  %s %s v%d→v%d 段 %d→%d 字 %d→%d 最长段名 %d（边界值；上限=%s）"
              % (flag, tid, i, j, len(sa), len(sb), len(a), len(b), longest,
                 "无（由数据决定）" if not CAP_HINTS else sorted(CAP_HINTS)))
        if renamed:
            print("      段名消失但内容还在（重排/改名/并段）：%s" % "／".join(renamed))
        if dropped:
            print("      ★内容也没了：%s" % "／".join(dropped))
        if added:
            print("      新增的段：%s" % "／".join(added))
    return rec


def main():
    ap = _UP(description="note 段名机检（只读）")
    ap.add_argument("--task", default="")
    ap.add_argument("--from", dest="i0", type=int, default=None)
    ap.add_argument("--to", dest="j0", type=int, default=None)
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--limit", type=int, default=20)
    ap.add_argument("--json", action="store_true")
    # ★ §9.76c：口径必须能在命令行里写出来。给了它就以它为准，并在输出回显"口径来自 --seg-cap"。
    ap.add_argument("--seg-cap", default="",
                    help="硬编码段名上界（逗号分隔，如 51,60）；等价于 SEG_CAP_HINTS 但**看得见**")
    a = ap.parse_args()
    global CAP_HINTS, _CAP_SRC
    if str(a.seg_cap or "").strip():
        CAP_HINTS = frozenset(int(x) for x in str(a.seg_cap).replace(" ", "").split(",") if x)
        _CAP_SRC = "--seg-cap %s（显式参数，可复制）" % ",".join(str(x) for x in sorted(CAP_HINTS))

    if not os.path.isfile(REG):
        print("NOTE_SEGMENTS_FAIL 台账不可读：%s（不猜）" % REG)
        return 2
    vers, order = load_versions(REG)

    # ★ §9.76c：口径来源必须回显。抄走命令行的人若漏了环境变量，就会得到相反的结论而不知道自己漏了什么。
    if not a.json:
        print("口径来源 = %s" % _CAP_SRC)
        if _CAP_SRC.startswith("环境变量"):
            print("  ⚠️ 本结论依赖环境变量，**复制命令行不等于复制口径**；"
                  "等价可复制写法：--seg-cap %s" % ",".join(str(x) for x in sorted(CAP_HINTS)),
                  file=sys.stderr)

    if a.task:
        if a.task not in vers:
            print("NOTE_SEGMENTS_FAIL 台账里没有这张卡：%s" % a.task)
            return 2
        v = vers[a.task]
        if len(v) < 2:
            print("  %s 只有 1 个版本（%d 字）—— 没有可比的" % (a.task, len(v[0])))
            return 0
        pairs = [(a.i0 if a.i0 is not None else 0, a.j0 if a.j0 is not None else len(v) - 1)]
        recs = [diff_versions(a.task, v, i, j) for i, j in pairs]
        # ★ 退出码的口径：段名变了但内容还在（改名/并段）**不算红** —— 只有"内容也没了"才红。
        #   否则 rc=1 会把 87 张里合法的那些一起报成问题，等于训练人忽略这个码（686）。
        # ★ §9.49 补一：边界值贴到上限 ⇒ **不许报绿**（"边界可能切掉了东西"比"丢段"更该先看）
        bad = any(r["dropped"] for r in recs) or any(r.get("boundary_suspect") for r in recs)
        if any(r.get("boundary_suspect") for r in recs):
            print("  ⚠️ 有段名的长度**恰好等于**代码里登记的上界 %s ⇒ 边界可能把更长的段名切掉了，"
                  "本节结论不许当绿（§9.49 补一）" % sorted(CAP_HINTS), file=sys.stderr)
        if a.json:
            print(json.dumps(recs, ensure_ascii=False, indent=1))
        return 1 if bad else 0

    # --all：逐卡比"首版 → 末版"，报丢段
    if not a.all:
        print("要么 --task <id>，要么 --all（不给默认动作，避免看起来像跑过了）")
        return 2
    bad, checked = [], 0
    for tid in order:
        v = vers[tid]
        if len(v) < 2:
            continue
        checked += 1
        r = diff_versions(tid, v, 0, len(v) - 1, quiet=True)
        if r["lost"]:
            bad.append(r)
    dropped_any = [r for r in bad if r.get("dropped")]
    need = [r for r in dropped_any if not r.get("post_ruled")]
    subst = [r for r in need if any(x in SUBSTANTIVE for x in r["dropped"])]
    print("note 段名机检｜台账 %s｜有历史版本的卡 %d 张" % (REG, checked))
    print("  段名有变化 %d 张 —— 其中段名改了但**内容还在** %d 张；**内容也没了** %d 张"
          % (len(bad), len(bad) - len(dropped_any), len(dropped_any)))
    print("  内容也没了 %d 张 —— 其中 %d 张末版带「已裁/落地中/已关闭」标记（**裁定后的合法压缩**），"
          "%d 张需要人看" % (len(dropped_any), len(dropped_any) - len(need), len(need)))
    print("  需要人看的 %d 张里，丢实质段 %d 张、丢元信息段 %d 张"
          % (len(need), len(subst), len(need) - len(subst)))
    print("  ★ 丢段 ≠ 改意：可能是合规重排、也可能是把元信息并进正文 —— 这是线索，要人看一眼" )
    for r in (subst or need or bad)[:a.limit]:
        print("  ❌ %s v%d→v%d 段 %d→%d｜丢：%s" % (r["id"], r["from"], r["to"], r["segments"][0],
                                                  r["segments"][1], "／".join(r["lost"])))
    if a.json:
        print(json.dumps(bad, ensure_ascii=False, indent=1))
    return 1 if need else 0


if __name__ == "__main__":
    sys.exit(main())
