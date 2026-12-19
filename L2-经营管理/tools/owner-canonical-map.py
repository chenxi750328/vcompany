#!/usr/bin/env python3
"""owner-canonical-map.py — owner_seat 自由文本 → 规范席位 id 的归并表（只生成表，不改台账）

背景：台账 owner_seat 有 154 条空、另有 40+ 种自由文本（「陈小九(VP) 编排 · 陈正飞(开发) 实现」
「陈方思(syseng)+陈方弦(ARCH)」「执行AG」…）。按 owner 分批 backfill 之前必须先归并。

口径（VP 2026-11-22 定）：分两批
  批 A：能机械归并的（中文名/别名/带角色前缀）→ 本工具生成 reports/owner-canonical-map.jsonl
        字段 {raw, canonical, kind, evidence}；VP 批了才写回台账
  批 B：只能人填的（空值、无主语值如「执行AG」、非席位值如 kimi-writer、歧义词如 dev）
        → reports/owner-canonical-manual.jsonl 交 VP 逐条定

用法：
  python3 tools/owner-canonical-map.py --build      # 生成 A/B 两张表 + 汇总
  python3 tools/owner-canonical-map.py --summary     # 只看统计
"""
import collections, json, os, re, sys

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

ROOT = "/home/cx/dptest"
MAP_OUT = os.path.join(ROOT, "reports", "owner-canonical-map.jsonl")
MANUAL_OUT = os.path.join(ROOT, "reports", "owner-canonical-manual.jsonl")

# 中文名 / 别名 → 规范席位 id（依据：reports/smartag-roster.json 的姓名列 + clones.json）
ALIAS = {
    "陈小九": "chenxiaojiu", "陈小九(VP)": "chenxiaojiu", "陈小九（VP）": "chenxiaojiu",
    "VP(陈小九)": "chenxiaojiu", "chenxiaojiu (VP)": "chenxiaojiu", "chenxiaojiu-CTO": "chenxiaojiu",
    "陈正飞": "chenzhengfei", "开发(陈正飞)": "chenzhengfei",
    "陈方思": "chenfangsi", "陈方思(syseng)": "chenfangsi", "syseng": "chenfangsi",
    "陈正齐": "chenzhengqi", "陈正齐(测试)": "chenzhengqi", "test(陈正齐)": "chenzhengqi",
    "陈克劳": "chenkelao", "audit(陈克劳)": "chenkelao",
    "陈方瑟": "chenfangse", "QA(陈方瑟)": "chenfangse",
    "陈方弦": "chenfangxian", "陈方锦": "chenfangjin", "陈方筑": "chenfangzhu",
    "陈正洛": "chenzhengluo", "陈正秋": "chenzhengqiu", "陈小七": "chenxiaoqi",
    "陈克劳(审计)": "chenkelao", "陈正飞(开发)": "chenzhengfei", "陈正齐(测试)": "chenzhengqi",
    "DP": "chenxiaojiu",   # DP 是陈小九的分身，席位仍是 chenxiaojiu（clones.json: clone→seat）
}
PAREN = re.compile(r"[（(][^）)]*[）)]")
TRAIL = re.compile(r"\s+(?:派|被审方|编排|实现|验证|答复).*$")
# 多人写法：只归并「主责 = 第一人」，其余进 co_owners 供人工确认
MULTI_SPLIT = re.compile(r"\s*(?:\+|·|、|,|/)\s*")
ROLE_PREFIX = re.compile(r"^(?:VP\(陈小九\)|VP|DP|执行AG|执行)\s*$")


def roster_ids():
    p = os.path.join(ROOT, "reports", "smartag-roster.json")
    ids = set()
    if os.path.exists(p):
        d = json.load(open(p, encoding="utf-8"))
        for a in d.get("agents") or []:
            for k in ("ag", "ag_id", "id", "seat", "oldIds"):
                v = a.get(k)
                if isinstance(v, list):
                    ids.update(str(x) for x in v if x)
                elif v:
                    ids.add(str(v))
    # president 是合法 owner（总裁本人认领的单），不是席位但必须放行
    ids.add("president")
    return ids


def build():
    sys.path.insert(0, os.path.join(ROOT, "tools"))
    import taskstore
    allrows = taskstore.latest_all() or {}
    known = roster_ids()
    vals = collections.Counter(str(r.get("owner_seat") or "").strip() for r in allrows.values())

    A, B = [], []
    for raw, cnt in sorted(vals.items(), key=lambda kv: -kv[1]):
        if not raw:
            B.append({"raw": raw, "count": cnt, "kind": "空值", "note": "只能人填"})
            continue
        if raw in known:
            continue  # 已是规范值，不需要归并
        norm = TRAIL.sub("", PAREN.sub(lambda m: m.group(0), raw)).strip()
        if raw in ALIAS:
            A.append({"raw": raw, "canonical": ALIAS[raw], "kind": "别名/中文名",
                      "evidence": "smartag-roster.json 姓名列", "count": cnt})
            continue
        parts = [p.strip() for p in MULTI_SPLIT.split(norm) if p.strip()]
        canon = [ALIAS.get(p.strip()) for p in parts]
        if len(parts) > 1 and all(canon):
            A.append({"raw": raw, "canonical": canon[0], "co_owners": canon[1:],
                      "kind": "多人（主责=第一人）", "evidence": "split(+·、,/) 后逐段查别名",
                      "count": cnt, "note": "co_owners 需 VP 确认是否也要写 refs"})
            continue
        # 单段：去角色前缀/后缀后再查一次别名（「VP(陈小九) 派 SE+Arch」「陈克劳(审计)」）
        # 先试「·」分段（「陈小九(VP) 编排 · 陈正飞(开发) 实现 · 陈正齐(测试) 验证」）
        segs = [PAREN.sub("", x).strip() for x in re.split(r"·", raw)]
        segs = [re.sub(r"\s+(编排|实现|验证|答复|派).*$", "", x).strip() for x in segs]
        cs = [ALIAS.get(x) for x in segs if x]
        if len([x for x in segs if x]) > 1 and all(cs) and len(set(cs)) > 1:
            A.append({"raw": raw, "canonical": cs[0], "co_owners": sorted(set(cs[1:])),
                      "kind": "多人（· 分段，主责=第一段）",
                      "evidence": "按 · 分段、去括号角色、逐段查别名", "count": cnt,
                      "note": "co_owners 由 VP 确认是否写 refs"})
            continue
        single = TRAIL.sub("", raw).strip()
        if single in ALIAS:
            A.append({"raw": raw, "canonical": ALIAS[single], "kind": "别名+去角色后缀",
                      "evidence": "去「派/被审方答复/编排…」后缀后命中别名表", "count": cnt})
            continue
        bare = PAREN.sub("", raw).strip()
        if bare in ALIAS:
            A.append({"raw": raw, "canonical": ALIAS[bare], "kind": "别名+去括号角色",
                      "evidence": "去括号角色后命中别名表", "count": cnt})
            continue
        B.append({"raw": raw, "count": cnt, "kind": "需人工定性",
                  "note": "无主语/非席位/歧义"})

    with open(MAP_OUT, "w", encoding="utf-8") as f:
        for r in A:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    with open(MANUAL_OUT, "w", encoding="utf-8") as f:
        for r in B:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    return A, B, vals, known


def main():
    ap = _UP()
    ap.add_argument("--build", action="store_true")
    ap.add_argument("--summary", action="store_true")
    a = ap.parse_args()
    A, B, vals, known = build()
    out = {"distinct_owner_values": len(vals),
           "already_canonical": sum(c for v, c in vals.items() if v in known),
           "batch_A_map_rows": len(A), "batch_A_task_rows": sum(r["count"] for r in A),
           "batch_B_manual_rows": len(B), "batch_B_task_rows": sum(r["count"] for r in B),
           "map_file": os.path.relpath(MAP_OUT, ROOT),
           "manual_file": os.path.relpath(MANUAL_OUT, ROOT)}
    print(json.dumps(out, ensure_ascii=False, indent=1))
    if a.build:
        # ★ 2026-11-29T14:0x：AB 映射是**要被人抄进配置**的东西，剪断 = 抄不全还没人发现 ⇒ 完整输出
        _ab = json.dumps({"A": A, "B": B}, ensure_ascii=False, indent=1)
        print(_ab)
        if len(_ab) > 3000:
            print("# （上面是全文 %d 字节，未剪断；很长是因为 A/B 条目多）" % len(_ab))
    return 0


if __name__ == "__main__":
    sys.exit(main())
