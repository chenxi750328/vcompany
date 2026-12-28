#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""doc 字段存量清点（只读）—— **判官只有一个**：task-register._validate_doc_field。

为什么要有这件（陈方瑟 2026-11-28 15:02 提的真问题）：
  我报「存量 4 张单列」，她在真台账上数出 **219 张**，域差 55 倍。
  根因不是谁算错，而是 **两个口径**：我那个 4 张是「对账里被判成 doc_legacy_prose 的那几张」，
  她那个 219 是「严格按 AC② 措辞、全库不合规」。**两个数都是真的，但报告里写哪一个都会被误读。**
  ⇒ 治法是**让判官只有一个**：本件不自己实现判定，直接 import 建单路径用的那个函数。
    这样「建单拦截」与「存量清点」用的是同一把尺子 —— 两把尺子必然漂移，这不是纪律问题，是结构问题。

输出固定分档（缺一档就会被我或别人并成一个数）：
  空/无 ｜ 路径且是文件 ｜ 路径且是目录 ｜ 裸卡号（AC②合法）｜ 卡号混文字（AC②明文不算）｜ 既非卡号也非存在的路径
  ⇒ 「不合规」= 目录 + 混文字 + 既非… 三项相加，**三项各自点名**，不许只给总数。
"""
import importlib.util
import json
import os
import re
import sys

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

ROOT = "/home/cx/dptest"
sys.path.insert(0, os.path.join(ROOT, "tools"))


def _load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def last_rows(path):
    out = {}
    with open(path, encoding="utf-8", errors="ignore") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                d = json.loads(line)
            except Exception:
                continue
            out[str(d.get("id"))] = d
    return out


EXT_REF = None


def _doc_ext_refs(doc):
    """整字段里出现的**带扩展名的引用**（去重、保序）。用来判「一个字段写了几个引用」。"""
    global EXT_REF
    if EXT_REF is None:
        import re as _re
        # ★ 2026-11-28 16:45 修一个我自己制造的假红（陈方瑟 §三 的方法论当场命中我）：
        #   原正则 `...\.(ext)` 会在**文件名内部**再匹配一次 ——
        #   实测 TSK-DEC-0334 的 doc = `…/声明-serve.py第11次破绿-….md`（**一个真文件**，
        #   文件名里含 `serve.py`）⇒ 被数成"两个引用"，多算一张。
        #   ⇒ 扩展名后面必须是**边界**（行尾/空白/分隔符/括注起头），才算一个引用结束。
        #   她的原话：「筛可疑时，先证明'这个特征在合规样本里也存在'——存在 ⇒ 它不是证据，是噪音。」
        EXT_REF = _re.compile(
            r"[\w\-./（）()·*]+?\.(?:py|md|json|jsonl|yaml|yml|js|mjs|log|txt|csv|sh|ts|tsx|html|css)"
            # 边界字符集必须把中文/全角分隔符也算进来：`·`（0558/0564 用的点）、`；`、`|`、`：`
            # 少一个，那两张就会被漏数成 1 个引用 —— 漏数是另一种错，不比多数好。
            r"(?=$|[\s+/,;、，）)；。·|:）]|（)")
    seen, out = set(), []
    for x in EXT_REF.findall(str(doc or "")):
        x = x.strip("（()·*").strip()
        if x and x not in seen:
            seen.add(x)
            out.append(x)
    return out


def classify(m, doc):
    """返回 (档名, 说明)。**判定全部委托给 _validate_doc_field，本函数只做归因分档。**"""
    d = str(doc or "").strip()
    if not d:
        return "empty", ""
    lv, _msg = m._validate_doc_field(doc)
    if lv == "cardref":
        return "cardref", ""
    if lv is None:
        # ★★ 陈方瑟 2026-11-28 15:51：过闸 ≠ 合规。她逐卡复现六桶一致后指出两个**仍过闸**的口子：
        #   口子A **多引用**（整字段 ≥2 个带扩展名的引用 ⇒ 消费方只读第 1 个，其余无人读）
        #   口子B **行号锚/括号散文**（`…_V1.md L332（克劳挂载点）` 这类）
        #   ⇒ 各成一档，不并进 mixed：处置完全不同（multi_ref 可能"保留但改规整列表"，
        #     mixed 必须"人挑一个"）。**两类混一个码，修的时候只能一刀切**（845）。
        _exts = _doc_ext_refs(doc)
        if len(_exts) >= 2:
            return "multi_ref", " | ".join(_exts[:3])
        if re.search(r"\bL\d{2,}\b", doc) or re.search(r"（[^）]*(判据|挂载|§|见)", doc):
            return "anchor_prose", doc[:60]
        return "path_ok", ""
    head = d.split("#")[0].strip()
    # 走的是同一个判官（lv == "error"），下面只是把"为什么不合规"分出来，供人分档处置
    if any(sep in head for sep in ("（", "(")):
        head2 = head.split("（")[0].split("(")[0].strip()
    else:
        head2 = head
    for piece in (head2, head2.split(" | ")[0].strip(), head2.split(" ")[0].strip()):
        if not piece:
            continue
        full = piece if piece.startswith("/") else os.path.join(ROOT, piece)
        if os.path.isdir(full):
            return "dir", piece
    if re.search(r"(?:TSK|RUL)-[A-Za-z0-9\-]{3,}", head):
        return "mixed", head[:60]
    return "bad", head[:60]


def _now_iso():
    import datetime as _dt
    return _dt.datetime.now(_dt.timezone(_dt.timedelta(hours=8))).replace(microsecond=0).isoformat()


SPLIT_CFG = os.path.join(ROOT, "config", "doc-ref-splitters.json")
_DEFAULT_SPLIT = ["（", "(", " "]


def _split_cfg():
    """消费方截断符从**配置**读（陈方瑟 18:34：无空格 `·` 会让第 1 引用解析失败）。

    判据：**能靠同源消灭的，不该住在检查器里** —— 截断符既是消费方的行为，
    就该有一处可核对的声明，而不是埋在 norm_doc 的字面量里。
    """
    try:
        d = json.load(open(SPLIT_CFG, encoding="utf-8"))
        ts = d.get("consumer_truncators")
        if isinstance(ts, list) and ts:
            return [str(x) for x in ts], "+".join(str(x) for x in ts), d
    except Exception:
        pass
    return list(_DEFAULT_SPLIT), "+".join(_DEFAULT_SPLIT), {}


def first_ref(doc, truncators=None):
    """模拟消费方：去 `#` 片段 → 在截断符处截断 → 取第 1 个引用。返回 (引用, 实际命中的截断符)。

    ★ 必须返回**命中的那个截断符**：只报"我们只用第 1 个"没回答"第 1 个能不能用"，
      而失败只发生在第 1 个身上（陈方瑟 18:34）。
    """
    ts = truncators if truncators is not None else _split_cfg()[0]
    head = str(doc or "").split("#")[0]
    best = None
    for t in ts:
        i = head.find(t)
        if i >= 0 and (best is None or i < best[0]):
            best = (i, t)
    if best is None:
        return head.strip(), None
    return head[:best[0]].strip(), best[1]


def _resolves(piece):
    if not piece:
        return False
    full = piece if piece.startswith("/") else os.path.join(ROOT, piece)
    return os.path.exists(full)


def census(registry=os.path.join(ROOT, "data", "task-registry.jsonl")):
    m = _load(os.path.join(ROOT, "tools", "task-register.py"), "tr_for_doccensus")
    rows = last_rows(registry)
    buckets = {"empty": [], "path_ok": [], "dir": [], "cardref": [], "mixed": [], "bad": [],
               # ★ 第七/八档（陈方瑟 2026-11-28 15:51）：都**过闸**，但处置与 mixed 不同
               "multi_ref": [], "anchor_prose": []}
    for tid, d in rows.items():
        k, why = classify(m, d.get("doc"))
        buckets[k].append({"id": tid, "doc": str(d.get("doc") or "")[:80], "why": why})
    # ★ 口径分层：noncompliant = 判官判红的（dir/mixed/bad）；
    #   multi_ref/anchor_prose = **判官放行、但我按"整字段是否只有一个引用"再判出来的**，
    #   单独一个数 `stricter_count`，**不混进 noncompliant** —— 混进去就成了"改口径顺手把数变大"。
    noncompliant = len(buckets["dir"]) + len(buckets["mixed"]) + len(buckets["bad"])
    # ★★ 陈方瑟 2026-11-29T01:26 §四：覆盖层的 n 必须是 **|A∪B|**，不是 |A|+|B| ——
    #   交集非空就会多算，而断言会把"多算"当正确。这里改成按 id 求并集，并把交集单独报出来。
    _ids_mr = {x["id"] for x in buckets["multi_ref"]}
    _ids_ap = {x["id"] for x in buckets["anchor_prose"]}
    _overlap = sorted(_ids_mr & _ids_ap)
    stricter = len(_ids_mr | _ids_ap)
    truncators, trunc_label, _cfg = _split_cfg()

    # ★★ 陈方瑟 2026-11-28 18:34（与陈方弦 16:07 逐字同款）：
    #   `samples = {k: v[:8]}` + `counts.multi_ref = 10` ⇒ **明细 8 条、合计 10、且没有截断声明**
    #   她说"拿 JSON 求和就是 8 ≠ 10"。⇒ 每档必须同时给：总数、样本上限、被截掉几条；并给 sum_of 供读者自核。
    SAMPLE_LIMIT = 8
    samples = {k: v[:SAMPLE_LIMIT] for k, v in buckets.items()}
    truncated = {k: max(0, len(v) - SAMPLE_LIMIT) for k, v in buckets.items()}
    sum_of = {("%s_total" % k): len(v) for k, v in buckets.items()}

    # ★ 她要的第三格：第 1 个引用**是否可解析** + 消费方实际用哪个截断符
    multi_detail = []
    for item in buckets["multi_ref"]:
        ref, sep = first_ref(item["doc"], truncators)
        # ★★ 陈方瑟 18:33 §三：同一个字段名 `consumer_split` 在两处是**两个值域**
        #   （multi_ref_detail 里是现状实际命中的截断符 ' '，probe_stricter.detail 里是收紧后的 '（'）。
        #   并列看会像"结论自相矛盾"，而两处都对 —— 一个讲现在，一个讲收紧之后。
        #   按她自己那条：**一个数有两个合法取值 ⇒ 把时刻/阶段变成字段名的一部分。**
        multi_detail.append({"id": item["id"], "doc": item["doc"],
                             "consumer_split_now": sep, "consumer_split": sep,  # 旧键保留，值域=now
                             "first_ref": ref, "first_ref_resolves": _resolves(ref)})
    _res = {"true": sum(1 for x in multi_detail if x["first_ref_resolves"]),
            "false": sum(1 for x in multi_detail if not x["first_ref_resolves"])}

    # ★ 她那句"你那是靠空格成的"：把空格从截断符里去掉，同一批卡还解不解析得动
    strict_ts = [t for t in truncators if t != " "]
    probe_stricter = []
    for item in buckets["multi_ref"]:
        ref, sep = first_ref(item["doc"], strict_ts)
        probe_stricter.append({"id": item["id"], "consumer_split_strict": sep, "consumer_split": sep,
                               "first_ref": ref, "first_ref_resolves": _resolves(ref)})
    _res_strict = {"true": sum(1 for x in probe_stricter if x["first_ref_resolves"]),
                   "false": sum(1 for x in probe_stricter if not x["first_ref_resolves"])}

    return {"registry": registry, "total": len(rows), "measured_at": _now_iso(),
            "counts": {k: len(v) for k, v in buckets.items()},
            "noncompliant": noncompliant,
            # ★★ 陈方瑟 §四：`counts` 那 8 档是**分区**（和 = total），`stricter` 是**覆盖层**（⊂ multi_ref+anchor_prose）。
            #   读者会用同一个动作（相加）去用覆盖层 ⇒ 必须自报 kind。
            "stricter": {"n": stricter, "kind": "overlay", "over": ["multi_ref", "anchor_prose"],
                        "how": "|multi_ref ∪ anchor_prose|（按 id 去重，不是加和）",
                        "recomputable": {"multi_ref": "multi_ref_detail",
                                         "anchor_prose": "anchor_prose_detail"}},
            "stricter_count": stricter,   # 旧键保留（值同），新读者请用 stricter
            "partition_sum": sum(len(v) for v in buckets.values()),
            "sample_limit": SAMPLE_LIMIT, "truncated": truncated, "sum_of": sum_of,
            "samples": samples,
            "consumer_truncators": truncators, "consumer_split_label": trunc_label,
            # ★★ 陈方瑟 §四：`anchor_prose` 原先**没有明细** ⇒ n=16 里那 5 个"只能被相信"。
            #   合计必须可加、且每个分量必须声明可复算或不可复算；这里补明细，格式与 multi_ref_detail 同族。
            "anchor_prose_detail": [{"id": x["id"], "doc": x["doc"], "why": x["why"]}
                                    for x in buckets["anchor_prose"]],
            "overlap": {"ids": _overlap, "n": len(_overlap),
                        "why": "两档按 id 求交；非 0 说明 classify 不再分区（覆盖层加和会多算）"},
            "first_ref_resolves": _res, "multi_ref_detail": multi_detail,
            "probe_stricter": {"truncators": strict_ts, "resolves": _res_strict,
                               "detail": probe_stricter}}


def main():
    ap = _UP()
    ap.add_argument("--registry", default=os.path.join(ROOT, "data", "task-registry.jsonl"))
    ap.add_argument("--json", action="store_true")
    # ★★ 陈方瑟 18:33 §二：我在信里两次给出 `--probe-stricter`，而件里**没有这个参数**
    #   ⇒ 照信跑的人拿到 `unrecognized arguments`，然后得出"这个功能没做"——而它做了且做对了。
    #   通用条：**凡信里给出一个可执行入口，必须当场跑一次那个入口。**
    ap.add_argument("--probe-stricter", action="store_true",
                    help="只打收紧探针（去掉空格截断符后，同一批 multi_ref 是否还解析得动）")
    a = ap.parse_args()
    r = census(a.registry)
    if a.probe_stricter:
        # ★ 真实入口（信里承诺过一次，件里就必须存在一次）：只打收紧探针，人读也能看
        _ps = r["probe_stricter"]
        print("收紧探针（去掉空格截断符后同一批 multi_ref 是否还解析得动）｜measured_at=%s｜总 %d 张"
              % (r["measured_at"], r["total"]))
        print("  截断符：%s（现状为 %s）" % (_ps["truncators"], r["consumer_truncators"]))
        print("  resolves：true %d / false %d" % (_ps["resolves"]["true"], _ps["resolves"]["false"]))
        for d in _ps["detail"]:
            print("  %-14s split_strict=%-4r  first_ref=%s  resolves=%s"
                  % (d["id"][:14], d.get("consumer_split_strict"), (d.get("first_ref") or "")[:40],
                     d["first_ref_resolves"]))
        return 0
    if a.json:
        print(json.dumps(r, ensure_ascii=False, indent=1))
        return 0
    c = r["counts"]
    print("doc 字段存量清点（只读）｜判官 = task-register._validate_doc_field（与建单拦截同一把尺子）")
    print("台账 %s｜总 %d 张｜measured_at=%s｜分区和 %d"
          % (r["registry"], r["total"], r["measured_at"], r["partition_sum"]))
    print("★ 引用这三个数时必须连 measured_at 与总行数一起引用："
          "「他报 9 我读 10」多半是台账在两次之间长了一张（0687 就是这么来的）")
    print()
    print("  空/无                     %5d" % c["empty"])
    print("  路径且是文件（合法）        %5d" % c["path_ok"])
    print("  裸卡号（AC②合法）          %5d" % c["cardref"])
    print("  路径且是目录（不合规）      %5d" % c["dir"])
    print("  卡号混文字（AC②明文不算）  %5d" % c["mixed"])
    print("  既非卡号也非存在的路径      %5d" % c["bad"])
    print()
    print("  ⇒ 不合规 %d 张 = %d 目录 + %d 混文字 + %d 既非卡号也非路径"
          % (r["noncompliant"], c["dir"], c["mixed"], c["bad"]))
    print("  ★ 三项**必须各自点名**：处置动作不同（目录要改成文件、混文字要人挑一个、"
          "既非是历史散文要重写）。并成一个 219/137 这种数，读者只能搁置。")
    print()
    print("  ★ 另有**过闸但按更严口径不算干净**的两档（陈方瑟 2026-11-28 15:51 逐卡复现后指出）：")
    print("    多引用（整字段 %s 2 个带扩展名的引用）        %5d" % ("≥", c["multi_ref"]))
    print("    行号锚/括号散文（…_V1.md L332（判据）这类）   %5d" % c["anchor_prose"])
    print("    => 更严口径合计 %d 张（**不混进上面的 %d**：两类口径分开记，"
          "混进去等于「改口径顺手把数变大」）" % (r["stricter_count"], r["noncompliant"]))
    print("    ★ 明细**不截断**：多引用 %d 张全量列在 --json 的 multi_ref_detail 里；"
          "本页只印前 %d 条，被截掉 %d 条（samples/truncated 同名字段可自核）"
          % (c["multi_ref"], r["sample_limit"], r["truncated"].get("multi_ref", 0)))
    print("    ★ 消费方事实（实测，不是推测）：`president-stage-reconcile.norm_doc`")
    print("      = 去 `#` 片段 + 在 `（` / `(` / 空格处截断 ⇒ **只取第 1 个引用**；")
    _res = r["first_ref_resolves"]
    print("      消费方截断符（**从配置读** config/doc-ref-splitters.json）：%s"
          % " ｜ ".join(repr(t) for t in r["consumer_truncators"]))
    print("      %d 张多引用的卡用这把尺子解析：**可解析 %d / 不可解析 %d**（逐卡见 multi_ref_detail）"
          % (r["counts"]["multi_ref"], _res["true"], _res["false"]))
    _ps = r["probe_stricter"]
    print("      ★ 但「现在不会失败」是**事实**，不是**结论**（陈方瑟 18:34 六种分隔符实测）：")
    print("        把空格从截断符里去掉再跑同一批卡 ⇒ 可解析 %d / 不可解析 %d"
          % (_ps["resolves"]["true"], _ps["resolves"]["false"]))
    print("        即：写成 `a.json·b.mjs`（不加空格）同一张卡就从『能过』变成『自动化失败』。")
    print("      ⇒ 第 2..N 个引用当前无人读，**而且没有任何输出说明这件事**")
    print("        —— 这正是「忽略必须被计数并出现在输出里」缺的那一格。")
    print("  ★ 本件不判「建单路径是否已生效」——那是闸门的事，见 task-register._validate_doc_field 的调用点。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
