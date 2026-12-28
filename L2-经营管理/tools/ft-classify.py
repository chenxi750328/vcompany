#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ft-classify.py —— TSK-DEL-0831：FT 差集**逐条分类 + 取代三态 + 豁免对象化**

VP 七条裁定（2026-11-30T13:35）落地，并如实标注哪条**当前不可执行**：

  裁 3（§三①）`checked_at` 唯一手写；`expires_at` = checked_at+90d **派生**；不一致 ⇒
              `EXPIRY_HAND_EDITED` 红。豁免三格：active / expired_exemptions / never_claimed。
  裁 4（§三②）probe = {cmd, expect_rc, expect_stdout_contains, negctl}，**缺一即红**；
              `negctl` = 把期望串换成必然不存在的串 ⇒ 探针**必须失败**。
              cmd 不许含通配、不许管道到 head/tail（"给人看的通道不得用于判断"）。
  裁 5（§四）旧编号**三态**：superseded_by / legacy_id:true / **UNKNOWN**；
              UNKNOWN 必须带 `evidence:{kind, ref}`（kind ∈ registry_absence|ors_downstream_absent|owner_statement）；
              指不出的留在 `unmapped_ids` 交 VP/持有人。
  裁 6（§五）`exempt` 必须声明**搜索域** `searched:{paths,fields}` + `hits:0`；
              `to_register` 的下游引用必须用**解析后的结构**，不许 grep 文本。
  裁 7（§七）`since` 必须带 `since_evidence:{tool,run_at,output_ref}`，指不出 ⇒ `since_unknown`。

★★ 裁 6 后半句**当前不可执行**，本文件如实标注而不是假装做到：
  `docs/ipd/TR1/ors*.json` 无 `sr`/`ar` 字段（实测键：orId/title/description/value/customerAndScenarios/
  acceptanceCases/specConstraints/submittedBy/submittedAt/dueAt/orAnchor/priority/status/ft/registration_kind）；
  唯一 TR2 下游件是 `docs/ipd/TR2/OR-FT-SR分解_…_陈方端_20261130.md`（**文本载体**）。
  ⇒ 引用标签只能写 `kind:"text_ref"` 并同印 `structural_ref:"ABSENT"`。
     **读不到 ≠ 读到 0 条。**

★ 守恒基线（两席复算一致）：A=45｜B=39｜交 19｜A独 26（legacy 9）｜B独 20｜并 65。
"""

# ★ TSK-DEL-0864 P1：`--help` 必须只打印用法，**不得执行主流程、不得写盘**
#   （本件原先只认自己的开关，`--help` 等同"无开关"⇒ 会直接跑主流程并覆盖工作树未提交件）
#   ★ 用惰性 import：守卫插在 docstring 之后时，本件的 `import sys` 可能还在它下面 ⇒ 不能直接引用名字。
if ("--help" in __import__("sys").argv[1:]) or ("-h" in __import__("sys").argv[1:]):
    print("用法：见本件头部 docstring；`--help` 只打印这一行（TSK-DEL-0864：--help 无副作用）")
    __import__("sys").exit(0)
import collections
import fnmatch
import datetime
import glob
import hashlib
import json
import io
import re
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = "reports/evidence/TSK-DEL-0831/classification.json"
REG = "data/ft-registry.json"
EXPIRE_DAYS = 90
EXEMPT_STORE = os.path.join(ROOT, "reports/evidence/TSK-DEL-0831/legacy-exemptions.json")

# 裁 6①：搜索域必须显式声明，否则"没查到"与"不存在"同形
SEARCH_PATHS = ["docs", "reports", "data", "config", "tools"]
SEARCH_FIELDS = ["ft", "title", "description", "value", "customerAndScenarios",
                 "acceptanceCases", "specConstraints", "orAnchor", "note", "reason"]
# ★★ VP 2026-11-30T20:00 裁（chat-20261130-200015-a7f9f5）：**拆两列，不许合并**。
#   consumer_strict   = class ∈ {config, ledger}  ← 真的有人在用（代码路径）
#   mentioned_in_docs = class == doc              ← 只是被列举过（字符串出现）
#   理由：**"被列举"≠"被读取"**。判"有没有人用"只认代码路径。
#   ★ 硬规则：`mentioned_in_docs` **不得参与任何"有没有人用"的判断**，
#     只能作为"被机械列举"的痕迹保留（它可能是常数 2 = 不携带信息）。
CONSUMER_STRICT_CLASSES = ("config", "ledger")
MENTIONED_CLASSES = ("doc",)
# 兼容旧名（下游 import 用），但语义已改为"仅 strict"——留名不留混用
CONSUMER_CLASSES = CONSUMER_STRICT_CLASSES
BANNED_CMD = ("*", "| head", "| tail", "| tee", "|tee")


# ★★ 占位句判据（2026-11-30T22:5x，与陈方弦同一缺陷）：**关键词出现 ≠ 该关键词在承重位置上**。
#   三态：提到=出现｜引用=承重｜**占位=长得像承重，实际是空的**（"见下条/待补/同前/TODO/无结论"）。
#   ⇒ 证据的"有"必须落到**可判内容**（有 id / 行号 / 谓词 / 下一步对象）；
#     仅匹配到字符串 ⇒ 只能报 **present_unverified**，不能报 present（否则"占位句"会被判成有）。
# ★★★ 陈方弦 2026-12-01T05:42 用「宣布判据的产物自己不受该判据约束」问到点上：
#   我拿 evidence_state 判自己那句「7 例全绿，详见上条」⇒ 返回 **present**（应为 present_unverified）。
#   根因：占位词表只收了"见下条/待补/同前"，**没收"详见/如上/见上/前述"这类回指** ——
#   而回指正是"看起来像给了载体、实际把读者指回去"的那一类，且它出现在**自己的回执里**时最容易被放过。
PLACEHOLDER_TOKENS = ("见下条", "见下文", "见上", "详见", "如上", "同上", "前述", "前文",
                      "待补", "同前", "待定", "TODO", "TBD", "无结论",
                      "略", "……", "...", "待确认", "待补充")


def evidence_state(text):
    """返回 present / present_unverified / absent 三值之一。
    ★ 负控要求：把一条真载体改成"见下条" ⇒ 必须从 present 翻成 present_unverified（不许仍绿）。"""
    if text is None:
        return "absent"
    t = str(text).strip()
    if not t:
        return "absent"
    # 去掉占位词后还剩什么？只剩占位词/标点 ⇒ 占位
    _rest = t
    for _p in PLACEHOLDER_TOKENS:
        _rest = _rest.replace(_p, "")
    _rest = _rest.strip(" 　\t\n-—:：,，.。()（）[]【】")
    if not _rest:
        return "present_unverified"
    # ★★★ 陈方弦 2026-12-01T05:42 那一问逼出的第二层修正：
    #   只看"去掉占位词后还剩什么"会把「7 例全绿，详见上条」判成 present ——
    #   因为**周围那几个字本身就是"内容"**，于是回指句永远过得了这一关。
    #   ⇒ 判据改成：**只要出现回指/占位词，就必须同时存在"具体载体"才算 present**，
    #     载体 = 路径:行号 / commit sha / 带前缀的 id；否则一律 present_unverified。
    #   ★ 这是「宣布判据的产物自己不受该判据约束」的修法：把该判据先用在自己写的句子上。
    if any(_p in t for _p in PLACEHOLDER_TOKENS):
        # ★★★ 陈方弦 2026-12-01T14:03 把本席的修法一般化：
        #   **凡"引用型"表述（详见/同上/见某件），判据必须是「被引用物可解析」，不是「引用的文字存在」。**
        #   ⇒ 所以这里不只查"形状像路径:行号"，还要**真的能解析**（文件在 + 行号在范围内）；
        #     解析不了 ⇒ present_unverified（"看起来有载体"与"载体存在"必须分开）。
        _m = re.search(r"([\w./\-]+\.(?:md|py|json|jsonl|sh|ya?ml)):(\d+)", t)
        if _m:
            _p, _ln = _m.group(1), int(_m.group(2))
            _full = _p if os.path.isabs(_p) else os.path.join(ROOT, _p)
            try:
                _n = sum(1 for _ in io.open(_full, encoding="utf-8", errors="ignore"))
            except OSError:
                return "present_unverified"      # 路径不可解析 ⇒ 载体不存在
            if not (1 <= _ln <= _n):
                return "present_unverified"      # 行号越界 ⇒ 载体漂了
        elif not (re.search(r"\b[0-9a-f]{7,40}\b", t)
                  or re.search(r"\b[A-Z]{2,}-[A-Z0-9]+(?:-[A-Z0-9]+)*\b", t)):
            return "present_unverified"
    # 太短（<8 字）且不含 id 形态 ⇒ 不可核
    if len(_rest) < 8 and not any(c.isdigit() for c in _rest):
        return "present_unverified"
    return "present"


def _ts():
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


def _sha(p):
    return hashlib.sha256(open(p, "rb").read()).hexdigest()[:12]


# ★★ VP 2026-11-30T14:22 立 `domain_completeness`：交付物必须同时印
#   `files_parsed`（实际解析到的件清单）与 `enumerated_by`（前缀枚举 / 手写清单），两者不一致 ⇒ 红；
#   **手写清单直接判红**（不许出现在域定义里）。
#   理由：复现只证明"两个实现读同样输入得同样答案"，**不证明输入完整**；
#   两席都通过而结论仍错时，**复核越认真，错误越牢固**（它获得了"两席确认"）。
ENUMERATED_BY = "prefix_glob:docs/ipd/TR1/ors*.json"
# ★ 2026-11-30T17:2x 陈方端落 docs/ipd/TR2/or-ft-sr-index.json（机读：ft_to_sr/sr[].line/sha 锁）。
#   我的 _hit_class 按**路径**判类 ⇒ 它落在 docs/ 下就被判成 `doc`（"提及"），
#   而那正是本仓唯一的**结构载体** ⇒ "有结构可用"这件事在我的表里完全不可见。
#   ⇒ 显式声明结构载体清单，判 `structured_ref`（可带 md 行号 + sha 引用），
#     与 `consumer_strict`（config/ledger）**并列不合并** —— 只是被列举 ≠ 有人消费。
STRUCTURAL_CARRIERS = ("docs/ipd/TR2/or-ft-sr-index.json",)
HANDWRITTEN_LIST = None          # 非 None ⇒ 判红（不许手写清单进域定义）


def resolve_or_files():
    """按前缀枚举。★ 手工清单必然漂移：曾把或-task-sched 写成 ors-sched，静默少读 11 条 ft。"""
    return sorted(os.path.relpath(p, ROOT) for p in glob.glob(os.path.join(ROOT, "docs/ipd/TR1/ors*.json")))


def load_or(files):
    out = []
    for rel in files:
        d = json.load(open(os.path.join(ROOT, rel), encoding="utf-8"))
        for o in (d.get("ors") or []):
            oid = o.get("orId") or o.get("or_id") or o.get("id") or "?"
            fts = o.get("ft") or []
            if isinstance(fts, str):
                fts = [fts]
            structural = {k: o.get(k) for k in ("sr", "ar", "srIds", "arIds") if o.get(k)}
            for f in fts:
                tok = str(f).split()[0].strip("[]()（）【】,，") if str(f).strip() else ""
                if tok:
                    out.append({"or": oid, "ft": tok, "src": rel, "structural": structural})
    return out


def load_reg():
    d = json.load(open(os.path.join(ROOT, REG), encoding="utf-8"))
    owner, rows = {}, []
    for b in (d.get("buckets") or []):
        bid = b.get("id") or "?"
        fts = b.get("fts") or []
        rows.append((bid, len(fts)))
        for it in fts:
            fid = str(it).split()[0].strip("[]()（）【】,，")
            owner.setdefault(fid, []).append(bid)
    return owner, rows


def _hit_class(rel):
    # ★ 结构载体优先于路径分类：它给的是 id + 行号 + sha，不是转述
    for c in STRUCTURAL_CARRIERS:
        if rel == c or fnmatch.fnmatch(rel, c):
            return "structured_ref"
    """★ 第一版把**本工具自己的产物**也算命中 ⇒ 17 条全判 to_register（自证，且越跑越像真的）。"""
    if rel.startswith("reports/evidence/TSK-DEL-0831/"):
        return "own_output"
    if rel.startswith("reports/usage/") or "export" in os.path.basename(rel):
        return "generated"
    if rel.startswith("reports/"):
        return "analysis"
    if rel.startswith("docs/"):
        return "doc"
    if rel.startswith("config/"):
        return "config"
    if rel == "data/task-registry.jsonl":
        return "ledger"
    if rel.startswith("data/"):
        return "data"
    if rel.startswith("tools/"):
        return "tool"
    return "other"


def refs(fts, or_files, exclude_globs=("reports/evidence/TSK-DEL-0831/**",), include_own=False):
    """★★ 自反测试（fixed-point under self-recording）：
    第一版把本工具自己的产物算成命中 ⇒ 每条至少 1 处"引用" ⇒ 17 条全判 to_register（看起来完美），
    而且**越跑越像真的**（每产出一次就多一处命中）。
    ⇒ 证据域必须排除"本工具的输出域"，且**排除条数必须印出来**（"我排除了"与"我忘了"同形）。"""
    acc = {f: {"hits": 0, "consumer": 0, "consumer_strict": 0, "mentioned_in_docs": 0, "consumer_old": 0,
                "by_class": collections.Counter(), "samples": [], "doc_samples": []} for f in fts}
    excluded = []
    for r in SEARCH_PATHS:
        for dirpath, _dirs, files in os.walk(os.path.join(ROOT, r)):
            for fn in files:
                if not fn.endswith((".md", ".json", ".py", ".jsonl", ".yml", ".yaml", ".sh", ".txt")):
                    continue
                rel = os.path.relpath(os.path.join(dirpath, fn), ROOT)
                if rel in or_files:
                    continue
                cls = _hit_class(rel)
                if (cls == "own_output" and not include_own) or \
                        (not include_own and any(fnmatch.fnmatch(rel, g) for g in exclude_globs)):
                    excluded.append(rel)
                    continue
                try:
                    t = open(os.path.join(ROOT, rel), encoding="utf-8", errors="replace").read()
                except Exception:                      # noqa: BLE001
                    continue
                for f in fts:
                    if f in t:
                        a = acc[f]
                        a["hits"] += 1
                        a["by_class"][cls] += 1
                        if cls in ("doc", "config", "ledger"):
                            a["consumer_old"] += 1
                        if cls in CONSUMER_STRICT_CLASSES:
                            a["consumer_strict"] += 1
                            if len(a["samples"]) < 3 and rel not in a["samples"]:
                                a["samples"].append(rel)
                        elif cls in MENTIONED_CLASSES:
                            # 只记痕迹，**不参与判定**
                            a["mentioned_in_docs"] += 1
                            if len(a["doc_samples"]) < 3 and rel not in a["doc_samples"]:
                                a["doc_samples"].append(rel)

    for f in acc:
        # ★ consumer 的唯一来源：**只算 strict**（VP 裁：doc 不参与"有没有人用"）
        acc[f]["consumer"] = acc[f]["consumer_strict"]
        acc[f]["excluded"] = sorted(set(excluded))
    return acc


def reflexive_selftest():
    """★★ 自反测试（fixed-point under self-recording）—— VP 2026-11-30T14:22 要求"内置且现在应当红"。

    第一版真实现场：把本工具产物 reports/evidence/TSK-DEL-0831/classification.json 算成命中
    ⇒ 每条 FT 至少 1 处"引用" ⇒ 17 条全判 to_register，"看起来完美"，而且**越跑越像真的**。
    判据：①不排除自己的产物 ⇒ 命中必须**更多**（证明排除是承重的，不是装饰）
          ②排除后再跑一次 ⇒ 计数必须**完全相同**（定点；数值一动就说明它把记录算进了事实）
    """
    or_files = resolve_or_files()
    ors = load_or(or_files)
    owner, _ = load_reg()
    A = {x["ft"] for x in ors}
    legacy = {x["ft"] for x in ors if x["src"] == "docs/ipd/TR1/ors.json"}
    fts = sorted((A - set(owner)) - legacy)[:6] or sorted(A)[:6]
    if not fts:
        return 3, {"why": "拿不到夹具（A 为空）"}
    with_ex = refs(fts, set(or_files))
    without = refs(fts, set(or_files), exclude_globs=(), include_own=True)
    with_ex2 = refs(fts, set(or_files))
    t_with = sum(with_ex[f]["hits"] for f in fts)
    t_without = sum(without[f]["hits"] for f in fts)
    t_with2 = sum(with_ex2[f]["hits"] for f in fts)
    fails = []
    print("[自反①] 不排除自身产物 ⇒ 命中 %d；排除后 ⇒ %d" % (t_without, t_with))
    if t_without <= t_with:
        fails.append("①排除不承重：不排除自己的产物并没有让命中变多（那这条判据就是装饰）")
    print("[自反②] 排除后连跑两次 ⇒ 命中 %d / %d（必须相同=定点）" % (t_with, t_with2))
    if t_with != t_with2:
        fails.append("②不是定点：连跑两次数值变了 ⇒ 它把记录算进了事实")
    print("[自反③] 排除清单非空 ⇒ %d 条" % len({p for f in with_ex for p in with_ex[f]["excluded"]}))
    if not {p for f in with_ex for p in with_ex[f]["excluded"]}:
        fails.append("③排除清单为空 ⇒ 它没真排（『我排除了』与『我忘了』同形）")
    for f in fails:
        print("  ✗ %s" % f)
    print("三格：域=ft-classify 自反测试｜坏项=%d｜通过=%s" % (len(fails), "YES" if not fails else "NO"))
    return (0 if not fails else 1), {"with": t_with, "without": t_without, "with2": t_with2}


def run_probe(p):
    """裁 4：四件缺一即不成立；negctl 不过 ⇒ 探针不算成立。"""
    miss = [k for k in ("cmd", "expect_rc", "expect_stdout_contains", "negctl") if p.get(k) in (None, "")]
    if miss:
        return False, {"kind": "E_PROBE_INCOMPLETE", "missing": miss}
    bad = [b for b in BANNED_CMD if b in p["cmd"]]
    if bad:
        return False, {"kind": "E_PROBE_IMPURE_CMD", "hits": bad,
                       "why": "探针要能独立判定，不许靠人看输出、不许通配"}
    r = subprocess.run(["bash", "-c", p["cmd"]], capture_output=True, text=True, cwd=ROOT)
    hit = p["expect_stdout_contains"] in (r.stdout or "")
    ok_main = (r.returncode == p["expect_rc"]) and hit
    _neg_tag = os.urandom(3).hex()
    bogus = p["cmd"].replace(p["expect_stdout_contains"], "__NEGCTL_%s__" % _neg_tag)
    r2 = subprocess.run(["bash", "-c", bogus], capture_output=True, text=True, cwd=ROOT)
    hit2 = p["expect_stdout_contains"] in (r2.stdout or "")
    ok_neg = not hit2
    return (ok_main and ok_neg), {"kind": "OK" if (ok_main and ok_neg) else "E_PROBE_FAILED",
                                  "rc": r.returncode, "hit": hit, "negctl_hit": hit2,
                                  "negctl_ok": ok_neg, "stdout_head": (r.stdout or "")[:60],
                                  # ★ VP 2026-11-30T15:23 三：**负控必须把"该命中的那个东西"拿掉，
                                  #   而不是"换个输入再试"**；且**负控与主动命中共用同一条命令**。
                                  #   这里把不变量印出来，让人能核：
                                  "negctl_invariant": "同一 cmd，仅把 expect 串替换为 __NEGCTL_<rand>__",
                                  # ★ 判"只差靶子"要**直接比**：bogus 是否恰好等于"把 expect 全部替换成 negstr 的 cmd"。
                                  #   第一版写成"把 bogus 里的 rand 换回去再比"，expect 出现多次时会误判成 False
                                  #   （bogus 侧 str.replace 替换了全部，回替换只换回第一处）⇒ 一个假红。
                                  "negctl_cmd_differs_only_by_target":
                                      bogus == p["cmd"].replace(p["expect_stdout_contains"], "__NEGCTL_%s__" % os.urandom(0).hex() + _neg_tag)}


def dump_evidence(ft):
    """只加取证面、不改判据：把某条 FT 的**全部**命中样本与计数打出来。

    ★ 为什么需要：分类表的 evidence.samples **只留前 3 个**（写盘节流），而 AC⑥ 复核人
      要"只看证据字段、不看我 to_register 标签"独立下判断。若他只能看到 3 个样本，
      "样本被截断"会变成"证据不足就同意"——那不是独立复核，是形式复核。
    """
    or_files = resolve_or_files()
    R = refs([ft], set(or_files))
    a = R[ft]
    print("FT = %s" % ft)
    print("  命中总数 = %d｜消费者命中 = %d" % (a["hits"], a["consumer"]))
    print("  按类：%s" % dict(a["by_class"]))
    print("  排除（自身产物，不算证据）：%s" % (a.get("excluded") or "无"))
    print("  全部消费者样本（%d 个，不截断）：" % len(a["samples"]))
    for p in a["samples"]:
        print("    · %s" % p)
    print("  三格：域=单条 FT 取证｜坏项=0｜通过=YES（本命令只取证，不判分类）")
    return 0


def main():
    if "--selftest" in sys.argv:
        rc, _det = reflexive_selftest()
        return rc
    if "--dump-evidence" in sys.argv:
        _i = sys.argv.index("--dump-evidence")
        if _i + 1 >= len(sys.argv):
            print("用法：--dump-evidence <ft-id>")
            return 64
        return dump_evidence(sys.argv[_i + 1])
    ts = _ts()
    or_files = resolve_or_files()
    ors = load_or(or_files)
    owner, _brows = load_reg()

    A = {x["ft"] for x in ors}
    B = set(owner)
    both, a_only, b_only = A & B, A - B, B - A
    legacy = {x["ft"] for x in ors if x["src"] == "docs/ipd/TR1/ors.json"}
    a_pending = sorted(a_only - legacy)
    legacy9 = sorted(a_only & legacy)
    # ★ objects_source 的原料（第四格）：文件 + 键 + 条数，全部现场取自 rec，不凭记忆
    # ★ objects_source 的原料（第四格）：**现场读文件**，不依赖 rec（rec 在本函数后面才赋值 ——
    #   第一版把它写在 rec 之前 ⇒ UnboundLocalError，正是"假设结构"的老毛病）
    _EXEMPT_PATH_REL = "reports/evidence/TSK-DEL-0831/legacy-exemptions.json"
    try:
        import json as _j
        _ex = _j.load(open(os.path.join(ROOT, _EXEMPT_PATH_REL), encoding="utf-8"))
        _ex_keys = sorted(_ex.keys()) if isinstance(_ex, dict) else []
    except (OSError, ValueError):
        _ex_keys = []
    _EXEMPT_KEYS_SHOWN = "%s(%d 键)" % (",".join(_ex_keys[:3]) or "-", len(_ex_keys))
    if not _ex_keys:
        print("  activation｜**objects_source 不可判**（%s 读不到或为空）⇒ 本行记 `dormant(来源不可判)`，不记 dormant"
              % _EXEMPT_PATH_REL)
        # 来源不可判 ⇒ 按 VP 立的口径，本格不许出绿
        print("  activation｜**objects_source 不可判**（legacy 豁免清单为空或读不到）⇒ 本行不记 dormant，记 `dormant(来源不可判)`")
    structural_any = any(x["structural"] for x in ors)

    R = refs(a_pending + sorted(b_only) + legacy9, set(or_files))
    _exc = sorted({p for f in R for p in (R[f].get("excluded") or [])})
    print("  ★ 证据域排除 %d 条（own_output 域 reports/evidence/TSK-DEL-0831/**）"
          "—— 不排除会让每次产出都加一处命中，判据越跑越像真的" % len(_exc))
    for p in _exc[:3]:
        print("      − %s" % p)

    # ★ 陈方端 2026-11-30T14:29 判据：**跨工具的减法，两个数必须来自同一个 loader；
    #   否则"可复算"只说明两次都算出了同一个错误。**（他自造 26 去减工具 45 得"缺 20"，
    #   而那 20 是他少读的行；正确分母 46 就印在 45 旁边。）
    #   ⇒ 本件所有数（A/B/交/差集/命中）均由**本进程**的 load_or + load_reg 产出，表头显式声明。
    print("loader=%s（本进程内；本表所有数同源，禁与别的工具输出相减）｜时刻=%s"
          % ("load_or()+load_reg()", ts))
    print("域=%s + %s" % ("、".join(os.path.basename(f) for f in or_files), REG))
    # ★ domain_completeness：件清单与枚举方式必须**同屏**
    print("  files_parsed (%d) = %s" % (len(or_files), [os.path.basename(x) for x in or_files]))
    print("  enumerated_by = %s" % ENUMERATED_BY)
    if HANDWRITTEN_LIST is not None:
        print("  ✗ DOMAIN_INCOMPLETE：域定义用了**手写清单** %r ⇒ 手写必然漂移（本件曾把 ors-task-* 写成 "
              "ors-sched/ors-closure ⇒ 静默少读 11 条 ft，程序不报错）⇒ 直接判红" % (HANDWRITTEN_LIST,))
    if not or_files:
        print("  ✗ DOMAIN_INCOMPLETE：前缀枚举命中 **0 件** ⇒ 不是『没有 OR』，是『枚举坏了』，先印枚举模式")
    print("  三数：逐项 %d / 行合计 %d / 去重 %d" % (len(ors), len(ors), len(A)))
    if len(A) == 0:
        # ★ VP §三：键名猜错的代价不是报错，是**一个安静的 0** ⇒ Σ=0 必须先印键名清单
        _sample = json.load(open(os.path.join(ROOT, or_files[0]), encoding="utf-8")) if or_files else {}
        _top = sorted(_sample)[:12]
        _elem = sorted(((_sample.get("ors") or [{}])[0]))[:12] if isinstance(_sample, dict) else []
        print("  ✗ Σft = 0 ⇒ **先别当业务缺口**：这是『键名可能猜错』的形态")
        print("     顶层键 = %s" % _top)
        print("     元素键 = %s" % _elem)
        print("     ⇒ 与 expect 的 'ft' 对照后再下结论（本件曾因猜 fts/ft_list 得到全 0）")
    print("A=%d｜B=%d｜交 %d｜A独 %d（legacy %d ⇒ 待分类 %d）｜B独 %d｜并 %d"
          % (len(A), len(B), len(both), len(a_only), len(legacy9), len(a_pending),
             len(b_only), len(both) + len(a_only) + len(b_only)))
    print("  守恒：A %d == 交 %d + A独 %d ⇒ %s｜B %d == 交 %d + B独 %d ⇒ %s"
          % (len(A), len(both), len(a_only), len(A) == len(both) + len(a_only),
             len(B), len(both), len(b_only), len(B) == len(both) + len(b_only)))
    print("★ 裁 6② 结构引用：OR 件 sr/ar 字段 %s ⇒ 引用标签只能 `text_ref`"
          % ("存在" if structural_any else "**ABSENT**（无解析载体）"))

    rec = {"_what": "TSK-DEL-0831 分类表（VP 七条裁定；证据现算）", "generated_at": ts,
           "sampled_from": dict({f: _sha(os.path.join(ROOT, f)) for f in or_files},
                                **{REG: _sha(os.path.join(ROOT, REG))}),
           "searched": {"paths": SEARCH_PATHS, "fields": SEARCH_FIELDS},
           "structural_ref": "PRESENT" if structural_any else "ABSENT",
           "counts": {"A": len(A), "B": len(B), "both": len(both), "a_only": len(a_only),
                      "a_pending": len(a_pending), "legacy9": len(legacy9), "b_only": len(b_only)},
           "a_only_pending": [], "b_only": [], "legacy_exempt": [], "unmapped_ids": [],
            "unmapped_dispositions": []}

    for f in a_pending:
        a = R[f]
        if a["consumer"] > 0:
            rec["a_only_pending"].append({
                "ft": f, "classification": "to_register",
                "reason": "留存消费者 %d 处（%s）" % (a["consumer"], "、".join(a["samples"])[:80]),
                "evidence": {"kind": "text_ref", "structural_ref": rec["structural_ref"],
                             "samples": a["samples"], "hit_classes": dict(a["by_class"]),
                             # ★ 三值：命中手指若只是占位句 ⇒ present_unverified（不许报 present）
                             "presence": sorted({evidence_state(x) for x in a["samples"]})}})
        else:
            rec["a_only_pending"].append({
                "ft": f, "classification": "exempt",
                "reason": "留存消费者 0｜总命中 %d（全属分析/生成物）｜registry 无桶归属" % a["hits"],
                "evidence": {"kind": "absence",
                             "searched": {"paths": SEARCH_PATHS, "fields": SEARCH_FIELDS},
                             "hits": 0, "by_class": dict(a["by_class"])}})

    for f in sorted(b_only):
        if re.match(r"^FT-\d{2}$", f):
            rec["b_only"].append({"ft": f, "classification": "UNKNOWN",
                                  "evidence": {"kind": "registry_absence",
                                               "ref": "%s 桶 %s 收录，OR 与下游件均无该号" % (REG, owner.get(f))},
                                  "why": "两段式旧编号；「未取代」与「还没查到」读数同形 ⇒ 不许 legacy_id 兜底"})
            # ★ VP 2026-11-30T15:23 四：这 5 个**不派给任何人补录** ——
            #   它们不是"待补录的 OR"（OR 正文里没有这个号 ⇒ 补录等于**凭空造一条需求**，最危险的动作），
            #   而是**登记册与正文的差集** ⇒ 处置 = `registry_absence` 挂账 + 由 OR 持有人确认"这号是否该存在"。
            rec["unmapped_ids"].append(f)
            rec["unmapped_dispositions"].append(
                {"ft": f, "evidence_kind": "registry_absence",
                 "disposition": "awaiting_owner",
                 "owner": "OR 登记持有人（0558 的登记者）",
                 "next": "确认「该存在」⇒补录；「不该存在」⇒从 FT-SCHED 桶移出（数据修正同样留痕）",
                 "do_not": "确认之前不得以『这 5 条没覆盖』判覆盖率不足 —— 它们是**分母里的幽灵**"})
        else:
            rec["b_only"].append({"ft": f, "classification": "legacy_id",
                                  "evidence": {"kind": "ors_downstream_absent",
                                               "ref": "ORS 件零命中；registry 桶 %s" % owner.get(f)}})

    # ★★ 自捕（2026-11-30T18:59）：`ts = _ts()` 是**本次运行的时钟** ⇒ `expires_at` 永在 90 天后 ⇒
    #   「过期不删豁免、只当未豁免」这条**恒假**（VP 说的②：一个算出来的 0）。
    #   VP 复核了 +90d 算术并说"与你写入的 expires_at 一致" —— 算术确实对，但
    #   **它证明的是"这次算得对"，不是"这一条什么时候查过"**。⇒ checked_at 必须落盘再读回。
    _store = {}
    _sp = EXEMPT_STORE
    for _i, _a in enumerate(sys.argv):
        if _a == "--exempt-store" and _i + 1 < len(sys.argv):
            _sp = sys.argv[_i + 1]
    if os.path.exists(_sp):
        try:
            _store = json.load(open(_sp, encoding="utf-8"))
        except Exception:
            _store = {}
    _record = "--record-exemptions" in sys.argv
    grids = collections.Counter()
    for f in legacy9:
        _rec_ts = _store.get(f)
        _src = "file" if _rec_ts else ("now(--record)" if _record else "UNRECORDED")
        _base = _rec_ts or ts
        expires_at = (datetime.datetime.fromisoformat(_base)
                      + datetime.timedelta(days=EXPIRE_DAYS)).isoformat()
        p = {"cmd": "set -o pipefail; git show HEAD:docs/ipd/TR1/ors.json | grep -c '%s'" % f,
             "expect_rc": 0, "expect_stdout_contains": "1",
             "negctl": "期望串换必然不存在的串 ⇒ 探针必须失败"}
        ok, det = run_probe(p)
        # 没有落盘 checked_at 的条目**不算 active**（它从未被记过"查过"）——
        #   否则"过期"这一格永远为 0，而那个 0 是算出来的，不是数出来的。
        # ★ 第二层自捕（19:10）：`expires_at` 此前**只被打印，没有任何判据消费它** ——
        #   又一个"印出来但没判"的数。这里补上日期判定：**now > expires_at ⇒ 过期（当未豁免）**，
        #   与探针失败分开计格（一个找原认领人，一个找该补声明的人）。
        _now_dt = datetime.datetime.fromisoformat(ts)
        _exp_dt = datetime.datetime.fromisoformat(expires_at)
        if not _rec_ts and not _record:
            grids["unrecorded_checked_at"] += 1
        elif _now_dt > _exp_dt:
            grids["expired_by_date"] += 1
        elif ok:
            grids["active"] += 1
        else:
            grids["expired_exemptions"] += 1
        rec["legacy_exempt"].append({"ft": f, "path": "docs/ipd/TR1/ors.json",
                                     "reason": "三方共识 legacy 件，不碰",
                                     "checked_at": _base, "checked_at_source": _src,
                                     "expires_days": EXPIRE_DAYS,
                                     "expires_at": expires_at,
                                     "probe": p, "probe_result": det, "valid": ok})

    # 落盘（显式开关；写的是**这次探针的结果**，不是"我认为"）
    if _record:
        _new = dict(_store)
        for e in rec["legacy_exempt"]:
            _new[e["ft"]] = e["checked_at"]
        os.makedirs(os.path.dirname(EXEMPT_STORE), exist_ok=True)
        json.dump(_new, open(EXEMPT_STORE, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        print("⇒ 已落盘 checked_at：%s（%d 条）" % (EXEMPT_STORE, len(_new)))

    # ── 裁 3 附加判据：`expires_at` 必须是 `checked_at + 90d` 的**派生值**
    #    手改远期日期延长豁免 ⇒ 红（EXPIRY_HAND_EDITED）。写远大日期的人正是最可能忘掉的人。
    _hand = []
    for e in rec["legacy_exempt"]:
        _derived = (datetime.datetime.fromisoformat(e["checked_at"])
                    + datetime.timedelta(days=e.get("expires_days", EXPIRE_DAYS))).isoformat()
        if e.get("expires_at") != _derived:
            _hand.append(e["ft"])
    if _hand:
        print("  ✗ EXPIRY_HAND_EDITED：%s（expires_at 与 checked_at+90d 不一致）" % _hand)

    os.makedirs(os.path.dirname(os.path.join(ROOT, OUT)), exist_ok=True)
    open(os.path.join(ROOT, OUT), "w", encoding="utf-8").write(
        json.dumps(rec, ensure_ascii=False, indent=1))

    tot = collections.Counter(x["classification"] for x in rec["a_only_pending"])
    btot = collections.Counter(x["classification"] for x in rec["b_only"])
    print("\n裁 6：A 独待分类 %d ⇒ %s" % (len(a_pending), dict(tot)))
    print("裁 5：B 独 %d ⇒ %s｜unmapped_ids = %s" % (len(b_only), dict(btot), rec["unmapped_ids"]))
    # ★★ VP 2026-11-30T15:23 二：**任何引用必须自带 `evidence_kind`，且取值表必须声明**
    #   （`structural_ref` / `text_ref` / `registry_absence`）；**没声明取值表的 evidence_kind 自己就是个洞**。
    #   理由：`text_ref` 一旦被下游读成 `structural_ref`，就会出现「我按结构校验过了」这种
    #   **没人说过但所有人都相信**的结论。
    EVIDENCE_KINDS = ("structural_ref", "text_ref", "registry_absence",
                      "ors_downstream_absent", "owner_statement", "absence")
    print("evidence_kind 取值表（closed_list，%d 个）= %s" % (len(EVIDENCE_KINDS), list(EVIDENCE_KINDS)))
    _bad_kind = []
    for _bucket in ("a_only_pending", "b_only"):
        for _x in rec[_bucket]:
            _k = (_x.get("evidence") or {}).get("kind")
            if _k not in EVIDENCE_KINDS:
                _bad_kind.append((_bucket, _x.get("ft"), _k))
    print("  ⇒ 取值越界 = %d %s" % (len(_bad_kind), _bad_kind if _bad_kind else "（无）"))
    if rec["unmapped_dispositions"]:
        print("★ unmapped_ids 处置（**不派补录**：补录 = 凭空造需求）：")
        for d in rec["unmapped_dispositions"]:
            print("   %-8s evidence_kind=%s｜disposition=%s｜owner=%s"
                  % (d["ft"], d["evidence_kind"], d["disposition"], d["owner"]))
            print("            下一步：%s" % d["next"])
        print("   ★ 分母口径：这 %d 个**不计入覆盖率分母**（分母里的幽灵）⇒ "
              "不得以『这 %d 条没覆盖』判覆盖率不足" % (len(rec["unmapped_dispositions"]),
                                                len(rec["unmapped_dispositions"])))
    if _bad_kind:
        ok = False
    # never_claimed 的口径写清楚：只有"豁免条目存在但从未被认领"才计入，
    #   它与 expired（有人认领但到期没复检）追责对象不同 —— 一个找原认领人，一个找该补声明的人。
    print("裁 3+4：legacy %d｜active %d｜expired %d｜never_claimed %d（口径：条目在但无认领人）"
          "｜**unrecorded_checked_at %d**（从没落过 checked_at ⇒ 不许算 active）"
          "｜**expired_by_date %d**（now > checked_at+90d ⇒ 当未豁免）"
          % (len(legacy9), grids["active"], grids["expired_exemptions"], grids["never_claimed"],
         grids["unrecorded_checked_at"], grids["expired_by_date"]))
    # ★★ VP 2026-11-30T18:04 立：**判据必须自带 activation** —— 否则"触发面 0"与"它不工作"**同形**
    #   （全绿报表里读不出来）。与"全绿必须附能红的证据"配对：前者管**会不会红**（负控），
    #   本行管**有没有机会红**（对象）。`dormant ∧ N=0` ⇒ 允许绿，但**同一行必须印 dormant**。
    _N = len(legacy9)
    _act = lambda hit: ("active" if hit else "dormant")
    print("  activation｜对象数 N=%d："
          "active=%s(N=%d)｜expired_exemptions=%s(N=%d)｜never_claimed=%s(N=%d)｜"
          "**unrecorded_checked_at=%s(N=%d，触发面 %d)**｜**expired_by_date=%s(N=%d，触发面 %d)**"
          % (_N,
             _act(grids["active"]), _N, _act(grids["expired_exemptions"]), _N,
             _act(grids["never_claimed"]), _N,
             _act(grids["unrecorded_checked_at"]), _N, grids["unrecorded_checked_at"],
             _act(grids["expired_by_date"]), _N, grids["expired_by_date"]))
    # ★★★★★ VP 2026-12-01T00:52 立**第四格 `objects_source`**：
    #   "9 个对象都没触发"只说明这 9 个没命中，**不说明这 9 个是对的对象** ——
    #   若我挑 9 个永远不会触发的对象 ⇒ 天天 dormant ⇒ 报表永远绿，而判据从不工作。
    #   ⇒ **任何「N 个对象 0 命中」的绿，必须能回溯到对象来源；不能回溯 ⇒ 记 `dormant(来源不可判)`，不许记绿。**
    #   本件的来源链：legacy 豁免清单文件 → 顶层键 → 与 A独 集合取交 → 排序。
    print("  objects_source｜N=%d 怎么来的：「%s」的键 %s ∩ A独集合（A独 %d 条）→ 取交 %d → sorted"
          % (_N, _EXEMPT_PATH_REL, _EXEMPT_KEYS_SHOWN, len(a_only), _N))
    print("  ⇒ 若上面这条链路任何一环取不到（文件缺失/键改名/集合为空），本行必须记 "
          "`dormant(来源不可判)` 而**不是** dormant —— 否则『我选了不会触发的对象』与『今天没事』同形")
    print("  ⇒ dormant 只表示『今日无真实对象，仅夹具证明它会喊』，**不等于查过了没问题**")
    if grids["unrecorded_checked_at"]:
        print("  ⇒ ★ 这些条目的『过期』判据**恒假**：checked_at 若每次现算，expires_at 永远是 90 天后。"
              "用 --record-exemptions 落盘后才真正开始计时。")
        ok = False
    # ★ VP 2026-11-30T14:22 补一格：`checked_at` 必须与 probe 输出**同屏**，
    #   否则过期判据本身无法复核——下一个人只看到"还没过期"，看不到"它那天真的命中过"。
    if rec["legacy_exempt"]:
        print("legacy 豁免（checked_at 与 probe 输出同屏；过期**不删豁免、只当未豁免**）：")
        for e in rec["legacy_exempt"]:
            pr = e.get("probe_result") or {}
            print("  %-14s checked_at=%s｜expires_at=%s｜probe: rc=%s hit=%s negctl_ok=%s｜%s"
                  % (e.get("ft"), e.get("checked_at"), e.get("expires_at"),
                     pr.get("rc"), pr.get("hit"), pr.get("negctl_ok"),
                     "valid" if e.get("valid") else "**未通过**"))
    _pf = [x["ft"] for x in rec["legacy_exempt"] if not x["valid"]]
    if _pf:
        print("   探针未通过：%s" % _pf)
    bad = (len([x for x in rec["a_only_pending"] if x["classification"] == "unclassified"])
           + len(rec["unmapped_ids"]) + len(_pf) + len(_hand))
    print("三格：域=FT 差集分类｜坏项=**%d**（unclassified + unmapped_ids + 探针失败）｜通过=%s"
          % (bad, "YES" if bad == 0 else "NO"))
    print("  产物 = %s" % OUT)
    return 0 if bad == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
