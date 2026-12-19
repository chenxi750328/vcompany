#!/usr/bin/env python3
"""gui-ia-gate.py — GUI 信息架构门禁（P1 判据 A1/A2/A3）

口径（真源 reports/step0/GUI-规划-三面多层页面与交互台-20261203.md §8）：
  页 = 某一层 × 该层三面；层决定侧栏分段（L1 10-19 / L2 20-29 / L3 30-39 / L4 40-49 / L5 50-59）。

判据：
  A1 登记完整：每个侧栏项有 label/layer/order/owners/faces(三面齐全)/console；
             8300 每个 html 至少命中一条 site8300.patterns（否则 = 未归位）。
  A2 分段：order 落在所属层段内；且 bundle 里真实的 order 值必须等于登记值（防漂移）。
  A3 责任可解析：owners 里的 AG 名必须能在编制真源里找到；角色词（主持席/作者席/记忆席/机要席）白名单放行。
  A8 三段渲染属于 UI 层判据 → 本工具 SKIP（不静默过，明确报 SKIP 与理由）。

用法：
  python3 tools/gui-ia-gate.py --check            # 跑判据
  python3 tools/gui-ia-gate.py --render           # 生成派生件 reviews-site/data/gui-pages.json
  python3 tools/gui-ia-gate.py --selftest         # 三阶自证（一阶坏实例必红/二阶全绿/三阶负控）

rc: 0 全绿 ／ 1 有坏项 ／ 2 真源缺失或不可解析
"""
import argparse
import fnmatch
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REG = os.path.join(ROOT, "data/gui/pages.json")
SITE = os.path.join(ROOT, "reviews-site")
DERIVED = os.path.join(SITE, "data/gui-pages.json")
ROSTER = os.path.join(ROOT, "config/dispatch/roster.json")
OVERRIDES = os.path.join(ROOT, "config/dispatch/roster-overrides.json")

# bundle 目录（相对仓库根）
BUNDLES = {
    "dsh-gui-review": "gui-review-bundle/lib/client.js",
    "workflow-panel-bundle": "workflow-panel-bundle/lib/client.js",
    "vcompany-dashboards": "tools/dsh-plugins/vcompany-dashboards/lib/client.js",
}
# 角色级 owner（不是某个人，而是职位口径）
ROLE_WORDS = {"主持席", "作者席", "记忆席", "机要席", "评审席", "测试席", "开发席", "架构席", "需求席", "总裁"}
FACE_KEYS = ("data", "control", "management")


def load_registry(path=REG):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def load_roster():
    names, roles = set(), set()
    try:
        with open(ROSTER, encoding="utf-8") as f:
            r = json.load(f)
        for a in r.get("ags", []):
            if a.get("name"):
                names.add(a["name"])
            if a.get("id"):
                names.add(a["id"])
    except FileNotFoundError:
        pass
    try:
        with open(OVERRIDES, encoding="utf-8") as f:
            o = json.load(f)
        for _k, v in (o.get("orgRole") or {}).items():
            roles.add(v.get("value"))
    except FileNotFoundError:
        pass
    return names, roles


def bundle_orders(bundle):
    """从 client.js 里抽 (panel id → order)。返回 {id: order}。"""
    rel = BUNDLES.get(bundle)
    if not rel:
        return {}
    p = os.path.join(ROOT, rel)
    if not os.path.exists(p):
        return {}
    txt = open(p, encoding="utf-8").read()
    found = {}
    # 形如 { name: "sidebar.panellist", id: X, order: N, ... }
    for m in re.finditer(r'name:\s*"sidebar\.panellist",\s*id:\s*([A-Za-z_$][\w$]*|"[^"]+")\s*,\s*order:\s*(\d+)', txt):
        raw_id, order = m.group(1), int(m.group(2))
        found[raw_id.strip('"')] = order
    # 常量别名（TP/SP/RP/RULE/KB/RB/PANEL_ID）→ 反查声明（支持 var a="x", b="y"; 多变量声明）
    alias = {}
    for m in re.finditer(r'(?:var|const|let)\s+((?:\w+\s*=\s*"[^"]+"\s*,?\s*)+);', txt):
        for mm in re.finditer(r'(\w+)\s*=\s*"([^"]+)"', m.group(1)):
            alias[mm.group(1)] = mm.group(2)
    for var, real in alias.items():
        if var in found:
            found.setdefault(real, found[var])
    return found


def owner_resolvable(owner, names, roles):
    if owner in ROLE_WORDS:
        return True
    base = owner
    for suf in ("-CTO", "-main", "-AP", "-VP"):
        if base.endswith(suf):
            base = base[: -len(suf)]
    if base in names or base in ROLE_WORDS:
        return True
    if owner in roles or base in roles:
        return True
    return False


def check(reg, roster_names, roster_roles, site_dir=SITE):
    bad = []
    checks = []
    bands = reg.get("bands") or reg.get("layer_segments")
    pages = reg.get("dsh_sidebar", [])

    # A1 登记完整
    a1 = []
    for p in pages:
        miss = [k for k in ("id", "label", "band", "order", "owners", "faces", "console") if k not in p]
        if miss:
            a1.append("%s 缺字段 %s" % (p.get("id", "?"), ",".join(miss)))
            continue
        lack_faces = [f for f in FACE_KEYS if not p["faces"].get(f)]
        if lack_faces:
            if not p.get("empty_reason"):
                a1.append("%s 三面缺 %s 且未写 empty_reason" % (p["id"], ",".join(lack_faces)))
        if p["band"] not in bands:
            a1.append("%s 段 %s 未定义" % (p["id"], p.get("band")))
    # 8300 覆盖
    htmls = sorted(f for f in os.listdir(site_dir) if f.endswith(".html") and not f.startswith(".")) if os.path.isdir(site_dir) else []
    pats = reg.get("site8300", {}).get("patterns", [])
    un = [h for h in htmls if not any(fnmatch.fnmatch(h, pat) for pt in pats for pat in pt.get("match", []))]
    for u in un:
        a1.append("8300 未归位：%s" % u)
    checks.append(("A1 登记完整（侧栏 %d 项 / 8300 %d 页）" % (len(pages), len(htmls)), a1))

    # A2 分段 + 与 bundle 注册值一致
    a2 = []
    cache = {}
    for p in pages:
        if "band" not in p or "order" not in p:
            continue
        seg = bands.get(p["band"])
        if not seg:
            continue
        lo = seg.get("from", seg.get("order_from")); hi = seg.get("to", seg.get("order_to"))
        if not (lo <= p["order"] <= hi):
            a2.append("%s order=%s 不在 %s 段 %d-%d" % (p["id"], p["order"], p["band"], lo, hi))
        b = p.get("bundle")
        if b:
            if b not in cache:
                cache[b] = bundle_orders(b)
            real = cache[b].get(p["id"])
            if real is None:
                a2.append("%s 在 %s 里找不到 sidebar.panellist 注册" % (p["id"], b))
            elif real != p["order"]:
                a2.append("%s 登记 order=%s，bundle 实为 %s（漂移）" % (p["id"], p["order"], real))
    checks.append(("A2 分段与注册一致", a2))

    # A3 责任可解析
    a3 = []
    for p in pages:
        for face, owners in (p.get("owners") or {}).items():
            for o in owners:
                if not owner_resolvable(o, roster_names, roster_roles):
                    a3.append("%s.%s owner=%s 在编制里查不到" % (p.get("id", "?"), face, o))
    checks.append(("A3 责任可解析", a3))

    for name, items in checks:
        bad.extend(items)
        print("[%s] %s — %s" % ("OK " if not items else "RED", name, "全绿" if not items else "%d 处" % len(items)))
        for it in items:
            print("     - " + it)
    print("[SKIP] A8 三段渲染存在性 — UI 层判据，需浏览器核对（不静默通过）")
    return bad


def render(reg, out=DERIVED):
    segs = reg.get("bands") or reg.get("layer_segments")
    pages = []
    for p in reg.get("dsh_sidebar", []):
        pages.append({
            "id": p.get("id"), "label": p.get("label"), "layer": p.get("layer"), "band": p.get("band"),
            "band_name": segs.get(p.get("band"), {}).get("name"),
            "order": p.get("order"), "owners": p.get("owners"),
            "console": p.get("console"), "scope": p.get("scope"),
        })
    pages.sort(key=lambda x: (x["order"] or 0))
    doc = {
        "_comment": "派生件，由 tools/gui-ia-gate.py --render 从 data/gui/pages.json 生成，勿手改",
        "updated": reg.get("updated"),
        "bands": [{"id": k, **v} for k, v in segs.items()],
        "layers": [{"id": k, **v} for k, v in (reg.get("layer_defs") or {}).items()],
        "pages": pages,
        "site8300": reg.get("site8300"),
    }
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        json.dump(doc, f, ensure_ascii=False, indent=2)
        f.write("\n")
    print("rendered → %s（%d 页）" % (os.path.relpath(out, ROOT), len(pages)))
    return out


def selftest():
    """三阶自证：一阶坏实例必红 ／ 二阶正常全绿 ／ 三阶负控（改 order 造成漂移必红）"""
    reg = load_registry()
    names, roles = load_roster()
    ok = True

    # 二阶：正常
    bad = check(reg, names, roles)
    if bad:
        print("二阶（正常）应全绿，实际 %d 处坏项 → FAIL" % len(bad))
        ok = False
    else:
        print("二阶（正常）全绿 → PASS")

    # 一阶：坏实例（删一个 owner）
    import copy
    bad_reg = copy.deepcopy(reg)
    bad_reg["dsh_sidebar"][0]["owners"]["control"] = ["张三不存在"]
    b = check(bad_reg, names, roles)
    if any("张三不存在" in x for x in b):
        print("一阶（坏 owner）已抓到 → PASS")
    else:
        print("一阶（坏 owner）没抓到 → FAIL")
        ok = False

    # 三阶：负控（order 越段）
    bad2 = copy.deepcopy(reg)
    bad2["dsh_sidebar"][0]["order"] = 99
    b2 = check(bad2, names, roles)
    if any("不在 B1 段" in x for x in b2):
        print("三阶（order 越段）已抓到 → PASS")
    else:
        print("三阶（order 越段）没抓到 → FAIL")
        ok = False
    return 0 if ok else 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--render", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if not (a.check or a.render or a.selftest):
        ap.print_help()
        return 2
    if a.selftest:
        return selftest()
    try:
        reg = load_registry()
    except Exception as e:
        print("真源不可解析：%s" % e)
        return 2
    names, roles = load_roster()
    rc = 0
    if a.render:
        render(reg)
    if a.check:
        bad = check(reg, names, roles)
        reg_n = len(reg.get("dsh_sidebar", []))
        html_n = len([f for f in os.listdir(SITE) if f.endswith(".html") and not f.startswith(".")]) if os.path.isdir(SITE) else 0
        print("—" * 60)
        print("域：GUI 信息架构（侧栏 %d 项 / 8300 %d 页）｜ 坏项：%d ｜ 通过：%s"
              % (reg_n, html_n, len(bad), "是" if not bad else "否"))
        rc = 1 if bad else 0
    return rc


if __name__ == "__main__":
    sys.exit(main())
