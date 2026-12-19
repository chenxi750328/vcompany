#!/usr/bin/env python3
"""flow-templates-build.py —— 从真源文档生成 `config/flow/templates.json`（阶段链 + 枚举 id + 状态映射）

为什么要生成而不是手写：模版阶段链的真源由**声明件**给出（`config/flow/template-source.json`
的 `source` 字段），不是本文件里的一个字节。手抄一份 = 第二真源，文档一改就漂。
本件每次从**声明指定的**文档解析，并把**文档 blob** 记进产物，产物可追溯。

★ 2026-11-30T13:1x（VP）：「注释也在声明归属，改了代码不改注释 = 归属仍然错。」
  所以这里不再写死 `_V4.md`——写死过的版本会让下一个读者把「真源是 V4」当结论继承。

产物结构（机器可读，供 task-register / task-update / 看板 共用）：
```
{"meta": {...,"doc_blob","doc_lines"},
 "templates": {"IPD-FULL": {"stages": [{"id":"CDCP","name":"CDCP"}, ...],
                            "status_map": {...}, "gate": "...", "when": "...", "doc": "...#L279"}}}
```

判据（自带三阶自证）：
 ①一阶「坏实现会红」：任一阶段名映射不出枚举 id ⇒ rc=20，且**列出映射不出的那几个名字**（不静默丢弃）
 ②二阶「好实现会绿」：8 个模版全部解析出阶段链且每个阶段都有 id
 ③三阶「反向」：把某模版阶段名故意改成文档里没有的词 ⇒ 必须报错（`--self-check` 跑这条）
"""

# ★ TSK-DEL-0864 P1：`--help` 必须只打印用法，**不得执行主流程、不得写盘**
#   （本件原先只认自己的开关，`--help` 等同"无开关"⇒ 会直接跑主流程并覆盖工作树未提交件）
#   ★ 用惰性 import：守卫插在 docstring 之后时，本件的 `import sys` 可能还在它下面 ⇒ 不能直接引用名字。
if ("--help" in __import__("sys").argv[1:]) or ("-h" in __import__("sys").argv[1:]):
    print("用法：见本件头部 docstring；`--help` 只打印这一行（TSK-DEL-0864：--help 无副作用）")
    __import__("sys").exit(0)
import hashlib
import importlib.util
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
def _declared_doc():
    """真源 = 声明件的 source 字段（与 tools/workflow-api.py 共用同一份声明，不各写一份）。"""
    p = os.path.join(ROOT, "config/flow/template-source.json")
    d = json.load(open(p, encoding="utf-8"))
    src, ok = d.get("source"), d.get("approved_source")
    if not src:
        raise SystemExit("真源声明件缺 source（不可判，不许回落到硬编码）")
    if src != ok:
        raise SystemExit("真源变更未获批准：source=%s / approved_source=%s（裁定见 %s）" % (
            src, ok, (d.get("pending_change") or {}).get("ref") or "?"))
    return os.path.join(ROOT, src)


DOC = _declared_doc()
OUT = os.path.join(ROOT, "config/flow/templates.json")

# 中文阶段名 → 枚举 id（唯一真源在此；文档新增阶段名而这里没登记 ⇒ 报错，不猜拼音）
SLUG = {
    "CDCP": "CDCP", "TR1": "TR1", "PDCP": "PDCP", "TR2": "TR2", "TR3": "TR3",
    "TR4": "TR4", "TR5": "TR5",
    "REV 评审": "REV", "需求设计基线评审/基线钉住": "BASELINE",
    "开发": "DEV", "测试": "TEST", "验收门": "ACCEPT_GATE", "审计门": "AUDIT_GATE",
    'TR1+TR2+TR3 合并为"需求-设计"一段': "REQ_DESIGN", "基线评审": "BASELINE_REVIEW",
    "交付评审": "DELIVERY_REVIEW",
    "定位": "LOCATE", "修复": "FIX", "自测": "SELFTEST", "复核": "REVIEW", "关单": "CLOSE",
    "提案": "PROPOSE", "评审": "REVIEW", "批准": "APPROVE", "落地": "LAND", "验证": "VERIFY",
    "申请": "APPLY", "评估": "ASSESS", "执行": "EXECUTE", "核对": "RECHECK",
    "止血": "STOP_BLEED", "补单": "BACKFILL_ORDER", "复盘": "RCA", "整改": "RECTIFY",
    "立项": "INITIATE", "关闭": "CLOSE",
    "new": "NEW", "under_review": "UNDER_REVIEW", "dispatched": "DISPATCHED",
    "locating": "LOCATING", "solution": "SOLUTION", "reviewing": "REVIEWING",
    "testing": "TESTING", "pending_close": "PENDING_CLOSE", "closed；异议": "CLOSED",
    "ccb": "CCB",
}

# 状态 → 阶段 id（真源文档 §"各模板的阶段 → 系统状态映射"给了 WO-FIX 一张表；
# 其余模版按同一读法给，属**推断**，故在此显式标注 inferred=True，看板会把它印出来）
STATUS_MAP = {
    "WO-FIX": {"open": "LOCATE", "in_progress": "FIX", "done": "REVIEW", "verified": "CLOSE"},
    "GOV-CHANGE": {"open": "PROPOSE", "in_progress": "REVIEW", "pending": "APPROVE",
                   "pending_president": "APPROVE", "ruled": "LAND", "verified": "VERIFY"},
    "PB-FLOW": {"open": "NEW", "in_progress": "LOCATING", "done": "TESTING", "verified": "PENDING_CLOSE"},
    "IPD-FULL": {"open": "TR1", "in_progress": "TR2", "done": "ACCEPT_GATE"},
    # IPD-LITE 的阶段链里没有 ACCEPT_GATE（验收门只在 FULL 里）⇒ done 落交付评审。
    # 这是自证①抓到的一次真错：我按"两模版同族"惯性写，产物校验立刻把我拦住。
    "IPD-LITE": {"open": "REQ_DESIGN", "in_progress": "REQ_DESIGN", "done": "DELIVERY_REVIEW"},
    "AUDIT-RECT": {"open": "INITIATE", "in_progress": "RECTIFY", "done": "VERIFY"},
    "BUDGET-REQ": {"open": "APPLY", "in_progress": "ASSESS", "pending": "APPROVE", "done": "RECHECK"},
    "EMERGENCY": {"open": "STOP_BLEED", "in_progress": "STOP_BLEED", "done": "RCA"},
}
INFERRED = {"WO-FIX"}  # 这几张是文档里逐字给的，不算推断；其余是照同一读法补的


def load_templates():
    sp = importlib.util.spec_from_file_location("wa", os.path.join(ROOT, "tools/workflow-api.py"))
    m = importlib.util.module_from_spec(sp)
    sp.loader.exec_module(m)
    return m.load_templates()


def build():
    tpl, err = load_templates()
    problems = []
    if not tpl:
        problems.append("解析不到任何模版：%s" % (err or "?"))
    out = {}
    for name, v in (tpl or {}).items():
        stages = []
        for nm in v.get("stages") or []:
            sid = SLUG.get(nm)
            if not sid:
                problems.append("%s：阶段名『%s』没有登记枚举 id（在 SLUG 里补，不许猜）" % (name, nm))
                continue
            stages.append({"id": sid, "name": nm})
        sm = STATUS_MAP.get(name) or {}
        ids = {s["id"] for s in stages}
        bad = {k: v2 for k, v2 in sm.items() if v2 not in ids}
        if bad:
            problems.append("%s：状态映射指向不存在的阶段 %s" % (name, bad))
        out[name] = {"stages": stages, "stage_ids": [s["id"] for s in stages],
                     "status_map": sm, "status_map_inferred": name not in INFERRED,
                     "gate": v.get("gate"), "when": v.get("when"), "doc": v.get("doc")}
    if len(out) < 5:
        problems.append("只解析出 %d 个模版（<5）⇒ 不写产物，避免把残缺当现行" % len(out))
    blob = hashlib.sha256(open(DOC, "rb").read()).hexdigest()[:8]
    nlines = sum(1 for _ in open(DOC, encoding="utf-8"))
    # ★ VP 2026-11-30T16:02 五：**行数必须声明口径**，否则差 1 会被下一个人当成"数据不一致"去修。
    #   实测（2026-11-30T20:2x，现盘本件）五种口径**全部 = 1460**：
    #     wc -l / grep -c '' / python 迭代 / sed -n '$=' / awk END{NR}
    #   末字节 = 0x0a ⇒ 没有"末行缺换行"这个差 1 来源 ⇒ **本件的 1460 不是口径差**。
    #   ⇒ 口径声明不是为了解释某个差，而是为了**下一次出现差时能立刻判断它是口径还是真差**：
    #     三口径同屏 + agree 布尔 ⇒ 未来不一致时它自己会红。
    _raw = open(DOC, "rb").read()
    _n_iter = nlines
    _n_wc = _raw.count(b"\n")
    _n_nonblank = sum(1 for _l in _raw.decode("utf-8", "replace").splitlines() if _l.strip())
    _lines_check = {"iter": _n_iter, "wc_l": _n_wc, "nonblank": _n_nonblank,
                    "tail_byte_hex": _raw[-1:].hex(),
                    "agree": (_n_iter == _n_wc)}
    # ★ VP 2026-11-30T13:53 三：**digest 必须与算法规则成对存储**（同一处、同一对象）。
    #   只存值不存规则 ⇒ 将来有人换算法重算（git hash-object 得 cd69c183 vs sha256 c62a517d），
    #   两个都是"8 位 hash"，无法判断是**文件变了**还是**算法变了** —— 那就是判据自己制造假 stale。
    doc = {"meta": {"source": os.path.relpath(DOC, ROOT), "doc_blob": blob,
                    "hash_algo": "sha256[:8]",
                    "doc_lines": nlines,
                    # ★ 口径必须与值成对存储（同 hash_algo 那条）：只存数不存口径 ⇒ 断不了"是口径还是真差"
                    "doc_lines_unit": "iter(逐行迭代；末行缺换行也算 1 行)",
                    "doc_lines_check": _lines_check,
                    "built_by": "tools/flow-templates-build.py",
                    "ts": __import__("datetime").datetime.now().astimezone().isoformat(timespec="seconds")},
           "templates": out}
    return doc, problems


def main():
    doc, problems = build()
    if "--self-check" in sys.argv:
        # 三阶反向：故意注入一个文档里没有的阶段名，必须报错
        orig = SLUG.copy()
        try:
            SLUG.pop("定位", None)
            _d, p2 = build()
            ok = any("定位" in x for x in p2)
            print(json.dumps({"self_check": "SLUG 缺『定位』时必须报错", "ok": ok, "problems": p2[:3]},
                             ensure_ascii=False))
            return 0 if ok else 20
        finally:
            SLUG.clear()
            SLUG.update(orig)
    if problems:
        print(json.dumps({"ok": False, "problems": problems}, ensure_ascii=False, indent=1))
        return 20
    # ★★ 2026-12-05 12:4x（CTO，事故驱动）：**两个生成器写同一个文件，没有所有权 ⇒ 谁最后跑谁对。**
    #   现场：12:0x 我按业务规范（docs/ipd/…V1.md）把 IPD-FULL 编译成 12 门径、IPD-LITE 10 阶段；
    #        12:42:58 另一会话跑本件（真跑，非 dry-run）⇒ 两条 IPD 模板被按 V4 重生成回 13/5，
    #        缺 TR4A/TR6/ADCP/GA/EOL 的旧形态又回来了（静默覆盖，无人报错）。
    #   归属（总裁 2026-12-04 裁定）：V4 是**内部实现**，IPD 门径的业务真源是 IPD 规范，编译者是
    #   tools/flow-templates-ipd-build.py ⇒ 本件**不再生成 IPD-FULL/IPD-LITE**，只保留现值。
    _OWNED_ELSEWHERE = ("IPD-FULL", "IPD-LITE")
    _kept, _missing = {}, []
    if os.path.exists(OUT):
        try:
            _prev = (json.load(open(OUT, encoding="utf-8")).get("templates") or {})
        except Exception:
            _prev = {}
        for _k in _OWNED_ELSEWHERE:
            if _k in _prev:
                _kept[_k] = _prev[_k]
            else:
                _missing.append(_k)
    else:
        _missing = list(_OWNED_ELSEWHERE)
    if _missing:
        print(json.dumps({"ok": False, "problems": [
            "%s 不在产物里，而它们的归属是 tools/flow-templates-ipd-build.py —— 本件不代生成。" % _missing,
            "先跑 python3 tools/flow-templates-ipd-build.py（业务规范 → IPD 模板），再跑本件。"]},
            ensure_ascii=False, indent=1))
        return 20
    doc["templates"].update(_kept)
    # ★ 多真源必须逐份记 blob（原来只记 V4 一份 ⇒ IPD 模板改由 IPD 规范派生后，这份 meta 说的是假话）
    _srcs = {os.path.relpath(DOC, ROOT): doc["meta"]["doc_blob"]}
    for _k in _OWNED_ELSEWHERE:
        _d = str((_kept[_k] or {}).get("doc") or "").split("#")[0].strip()
        if _d and os.path.exists(os.path.join(ROOT, _d)):
            _srcs[_d] = hashlib.sha256(open(os.path.join(ROOT, _d), "rb").read()).hexdigest()[:8]
    doc["meta"]["sources"] = _srcs
    doc["meta"]["owned_elsewhere"] = list(_OWNED_ELSEWHERE)
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(doc, f, ensure_ascii=False, indent=1)
    print(json.dumps({"ok": True, "out": os.path.relpath(OUT, ROOT),
                      "templates": list(doc["templates"]),
                      "stages": {k: len(v["stages"]) for k, v in doc["templates"].items()},
                      "doc_blob": doc["meta"]["doc_blob"], "doc_lines": doc["meta"]["doc_lines"]},
                     ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
