#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""_test-field-source-20261126.py —— TSK-DEL-0580 用例 T1~T8（含三阶自证）。

故障原型（都是实测，不是设想）：
  · 字段名两套：台账字段叫 `category`，多处代码 `d.get("kind")` ⇒ 静默 None，卡被漏统计且无报错。
  · 活动集三套：同一时刻「几张活单」答成 8 / 14 / 29。
  · AC 长度代理：`len(acceptance_criteria) < 150` 判「能不能派生用例」——方向全反（见 T3）。
  · 单一真源冒充全集：DEL 的活动集被当成「所有活单」。

三阶自证（本文件自己也要证明判据不是摆设）：
  一阶：坏样本必红 —— 每条用例都配一个「可复现的错法」，该错法必须被判红。
  二阶：修好后必绿 —— 同一断言在正确实现下必须绿。
  三阶：主树零改动 —— 所有注入都在 /tmp 副本上做；生产台账行数与文件哈希前后一致。

用法：
  python3 tools/_test-field-source-20261126.py          # 全跑
  python3 tools/_test-field-source-20261126.py T3 T5    # 只跑指定用例
  python3 tools/_test-field-source-20261126.py --mutants         # 只跑三阶自证（变异体矩阵）
退出码：0 全绿 / 1 有用例红。
"""
import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
BASE = os.path.dirname(HERE)
SRC = os.path.join(HERE, "task-field-source.py")
GATE = os.path.join(HERE, "field-source-gate.py")
GAP = os.path.join(HERE, "task-field-gap.py")
REGISTRY = os.path.join(BASE, "data", "task-registry.jsonl")
CFG = os.path.join(BASE, "config", "task-category-active.json")
CLASSES = os.path.join(BASE, "config", "task-status-classes.json")

results = []


def chk(name, ok, detail=""):
    results.append((name, ok))
    print("%s %s%s" % ("✅" if ok else "❌", name, ("  ｜ " + detail) if detail else ""))
    return ok


def load(cfg=None, registry=None):
    """按 env 覆盖加载真源模块（模块在 import 时读 env ⇒ 每次注入都要重新加载）。"""
    os.environ["TASK_CATEGORY_ACTIVE"] = str(cfg or CFG)
    os.environ["TASK_REGISTRY"] = str(registry or REGISTRY)
    os.environ["TASK_STATUS_CLASSES"] = str(CLASSES)
    spec = importlib.util.spec_from_file_location("task_field_source", SRC)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def tmp_cfg(mutate):
    """在 /tmp 副本上改词表；主树一个字节都不动（三阶）。"""
    d = tempfile.mkdtemp(prefix="fs-cfg-")
    p = os.path.join(d, "task-category-active.json")
    cfg = json.load(open(CFG, encoding="utf-8"))
    mutate(cfg)
    json.dump(cfg, open(p, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    return p, d


def rows_of(m):
    return m._rows()


def _sha(p):
    return hashlib.sha256(open(p, "rb").read()).hexdigest()


def _lines(p):
    with open(p, encoding="utf-8") as f:
        return sum(1 for _ in f)


# ───────────────────────── T1 字段名唯一入口 ─────────────────────────
def T1():
    m = load()
    rows = rows_of(m)
    tid = next(t for t in sorted(rows) if rows[t].get("category"))
    card = rows[tid]

    ok = True
    ok &= chk("T1-a 正确字段可读", m.field(card, "category") == card.get("category"),
              "%s.category=%r" % (tid, card.get("category")))

    try:
        m.field(card, "kind")
        ok &= chk("T1-b field(d,'kind') 必须 KeyError", False, "没有抛异常 —— 又回到 .get 静默 None")
    except KeyError as e:
        msg = str(e)
        ok &= chk("T1-b field(d,'kind') 抛 KeyError 并点名 category",
                  "category" in msg, msg[:120])

    ok &= chk("T1-c has(d,'kind') 不为真（不把 None 当存在）", m.has(card, "kind") is False)
    try:
        m.field(card, "nope_not_a_field")
        ok &= chk("T1-d 无别名错名也 KeyError", False, "静默返回了值")
    except KeyError:
        ok &= chk("T1-d 无别名错名也 KeyError", True)

    # 静态扫描：先证明扫描器有鉴别力（脏样本红），再证明真树绿
    dirty = tempfile.mkdtemp(prefix="fs-dirty-")
    good = tempfile.mkdtemp(prefix="fs-good-")
    os.makedirs(os.path.join(dirty, "tools"))
    os.makedirs(os.path.join(good, "tools"))
    open(os.path.join(dirty, "tools", "bad.py"), "w").write('v = r.get("kind")\n')
    open(os.path.join(good, "tools", "ok.py"), "w").write('v = fs.field(r, "category")\n')
    r_dirty = subprocess.run([sys.executable, GATE, "--root", dirty, "--discover"],
                             capture_output=True, text=True)
    r_good = subprocess.run([sys.executable, GATE, "--root", good, "--discover"],
                            capture_output=True, text=True)
    r_real = subprocess.run([sys.executable, GATE], capture_output=True, text=True)
    ok &= chk("T1-e 扫描器有鉴别力（脏=1 好=0 真树=0）",
              r_dirty.returncode == 1 and r_good.returncode == 0 and r_real.returncode == 0,
              "dirty=%d good=%d real=%d" % (r_dirty.returncode, r_good.returncode, r_real.returncode))
    shutil.rmtree(dirty, ignore_errors=True)
    shutil.rmtree(good, ignore_errors=True)
    return ok


# ─────────────────── T2 词表变动必须移动全部报表数字 ───────────────────
def _report(m):
    """三个报表口径，全部经真源入口。"""
    rows = rows_of(m)
    cats = m.covered_categories()
    tallies = {c: m.tally(c, rows) for c in cats}
    return {
        "tally": {c: (t["active"], t["waiting"], t["terminal"], t["total"]) for c, t in tallies.items()},
        "total_active": sum(t["active"] for t in tallies.values()),
        "active_cards": {c: len(m.active_cards(c, rows)) for c in cats},
    }


def T2():
    base_m = load()
    base = _report(base_m)
    n_pending = sum(1 for r in rows_of(base_m).values()
                    if r.get("category") == "DEC" and r.get("status") == "pending")

    bad_cfg, d = tmp_cfg(lambda c: c["categories"]["DEC"]["active"].remove("pending"))
    mut_m = load(cfg=bad_cfg)
    mut = _report(mut_m)

    ok = True
    ok &= chk("T2-a 删 DEC.pending ⇒ DEC 活动数下降恰为 pending 卡数",
              mut["tally"]["DEC"][0] == base["tally"]["DEC"][0] - n_pending,
              "base=%d mut=%d pending=%d" % (base["tally"]["DEC"][0], mut["tally"]["DEC"][0], n_pending))
    ok &= chk("T2-b 删 DEC.pending ⇒ active_cards('DEC') 同幅变化",
              mut["active_cards"]["DEC"] == base["active_cards"]["DEC"] - n_pending,
              "base=%d mut=%d" % (base["active_cards"]["DEC"], mut["active_cards"]["DEC"]))
    ok &= chk("T2-c 跨类合计随之变化（不是局部自欺）",
              mut["total_active"] == base["total_active"] - n_pending,
              "base=%d mut=%d" % (base["total_active"], mut["total_active"]))
    # 负控：DEL/GRV 不含 pending，数字**必须不动** —— 动了说明跨类串表（AC⑤ 的反向判据）
    ok &= chk("T2-d 负控：DEL/GRV 数字不动（未跨类串表）",
              mut["tally"]["DEL"] == base["tally"]["DEL"]
              and mut["tally"]["GRV"] == base["tally"]["GRV"])
    ok &= chk("T2-e 四桶可加（active+waiting+terminal+unknown==total）",
              all(sum(v[:3]) + sum(len(x) for x in mut_m.tally(c, rows_of(mut_m))["unknown"].values()) == v[3]
                  for c, v in mut["tally"].items()))
    shutil.rmtree(d, ignore_errors=True)
    return ok


# ───────────────────── T3 双向反例：长度判不了可验收性 ─────────────────────
ANCHORS_READY = ("TSK-DEL-0120",)
ANCHORS_SHORT_NOREADY = ("TSK-GRV-225", "TSK-GRV-226", "TSK-GRV-227")


def T3():
    m = load()
    rows = rows_of(m)
    ok = True

    for tid in ANCHORS_READY:
        ac = m.field(rows[tid], "acceptance_criteria") or ""
        ready, why = m.derive_ready(ac)
        ok &= chk("T3-a %s 短(AC %d 字)但可验收" % (tid, len(ac)),
                  ready and "command_expect" in why, "why=%s" % why)
        ok &= chk("T3-b %s 长度判据会判错（109<150 ⇒ 说不可派生，实际可）" % tid,
                  len(ac) < 150 and ready, "反例成立：长度代理在此处错")

    for tid in ANCHORS_SHORT_NOREADY:
        if tid not in rows:
            ok &= chk("T3-c %s 存在" % tid, False, "锚点卡不见了，用例失锚")
            continue
        ac = m.field(rows[tid], "acceptance_criteria") or ""
        ready, why = m.derive_ready(ac)
        ok &= chk("T3-c %s 短(AC %d 字)且不可验收" % (tid, len(ac)), not ready and why == [],
                  "why=%s" % why)

    # 双向反例的鉴别力：长度代理在这 4 张上必然错 ≥1 次
    errs = 0
    for tid in ANCHORS_READY + ANCHORS_SHORT_NOREADY:
        ac = m.field(rows[tid], "acceptance_criteria") or ""
        proxy = len(ac) >= 150
        real = m.derive_ready(ac)[0]
        errs += (proxy != real)
    ok &= chk("T3-d 长度代理在锚点上至少错 1 次（判据有鉴别力）", errs >= 1, "errs=%d" % errs)
    return ok


# ─────────── T4 三阶自证：基线绿 / 注入退回词表必红 / 主树零改动 ───────────
def T4():
    ok = True
    led = REGISTRY
    before = (_sha(led), _lines(led), _sha(SRC), _sha(CFG))

    # 一阶：基线绿
    m = load()
    base = _report(m)
    ok &= chk("T4 一阶 基线：三报表都是数字且 active≥0",
              base["total_active"] > 0, "total_active=%d" % base["total_active"])

    # 二阶：注入「退回旧词表」（DEC.active 换成 task-register.py 里那份 legacy 集合）
    legacy = ["pending", "ruled", "executed", "closed"]

    def mut(c):
        c["categories"]["DEC"]["active"] = list(legacy)
    bad_cfg, d = tmp_cfg(mut)
    mm = load(cfg=bad_cfg)
    mut_rep = _report(mm)
    consumers = [
        ("tally.DEC.active", base["tally"]["DEC"][0], mut_rep["tally"]["DEC"][0]),
        ("active_cards.DEC", base["active_cards"]["DEC"], mut_rep["active_cards"]["DEC"]),
        ("total_active", base["total_active"], mut_rep["total_active"]),
    ]
    silent = [n for n, a, b in consumers if a == b]
    ok &= chk("T4 二阶 注入退回词表 ⇒ 三个报表全部变化", not silent,
              "未变的口径（=没走入口）：%s" % (silent or "无"))

    # 三阶：主树零改动 + 生产台账行数不变
    after = (_sha(led), _lines(led), _sha(SRC), _sha(CFG))
    ok &= chk("T4 三阶 主树零改动（台账/真源/词表 sha256 与行数不变）", before == after,
              "ledger %d→%d 行" % (before[1], after[1]))
    shutil.rmtree(d, ignore_errors=True)
    return ok


# ───────────────── T5 证据字段形状负控（裸 str 是 1 条，不是 N 段） ─────────────────
def T5():
    m = load()
    rows = rows_of(m)
    ok = True
    for tid, minlen in (("TSK-DEL-0326", 2), ("TSK-DEL-20261112", 6)):
        if tid not in rows:
            ok &= chk("T5 %s 存在" % tid, False, "锚点卡不见了")
            continue
        vals = m.normalize_evidence(rows[tid])
        key = m.first_present(rows[tid], m.EVIDENCE_FIELDS)[0]
        raw = rows[tid][key] if key and isinstance(rows[tid][key], str) else ""
        old = [x for x in raw.split("+") if x.strip()]
        ok &= chk("T5-a %s 裸 str ⇒ 恰好 1 条（按 + 切会得到 %d 段）" % (tid, len(old)),
                  len(vals) == 1 and len(old) == minlen, "vals=%d old_split=%d" % (len(vals), len(old)))
        ok &= chk("T5-b %s 归一后形状只有 str" % tid, all(isinstance(v, str) for v in vals))

    kinds = set()
    for r in rows.values():
        for v in m.normalize_evidence(r):
            kinds.add(type(v).__name__)
    ok &= chk("T5-c 全库归一形状种类数=1", kinds == {"str"}, "kinds=%s" % sorted(kinds))

    # T5-d 存储形状是「测量」不是「断言」（AC⑤）：种类数必须能从数据里数出来。
    #      不冻结具体张数（台账天天涨），只断言可加总 / 不瞎 / 判据五类样本都对。
    sh = m.shape_stats()
    present = {k for k, v in sh["shapes"].items() if v}
    ok &= chk("T5-d-a 形状分布可加总（Σ各类 = 卡数）",
              sum(sh["shapes"].values()) == sh["cards"] == len(rows),
              "Σshapes=%d cards=%d rows=%d" % (sum(sh["shapes"].values()), sh["cards"], len(rows)))
    ok &= chk("T5-d-b 种类数 = 出现过的形状个数",
              sh["kinds"] == len(present), "kinds=%d present=%s" % (sh["kinds"], sorted(present)))
    ok &= chk("T5-d-c 测量不瞎：裸 str 与 list_dict 都真的数到了",
              {"bare_str", "list_dict"} <= present, "present=%s" % sorted(present))
    fx = [(None, "null"), ("", "bare_str"), ("a+b", "bare_str"), ([], "list_str"),
          (["a"], "list_str"), ([{"ref": "x"}], "list_dict"),
          ([{"ref": "x"}, "y"], "other"), ({"ref": "x"}, "other"), (123, "other")]
    wrong = [(repr(v), want, m.shape_of(v)) for v, want in fx if m.shape_of(v) != want]
    ok &= chk("T5-d-d shape_of 五类样本判对（%d 个固定样本）" % len(fx), not wrong, "错=%s" % wrong)
    ok &= chk("T5-d-e 现状与目标必须同时出现（目标 1 / 现状 %d，缺口就地报出）" % sh["kinds"],
              sh["kinds"] >= 1 and "target" not in sh,
              "kinds=%d shapes=%s 目标=1" % (sh["kinds"], sh["shapes"]))
    return ok


# ──────────────── T6 实现唯一：两种数法在同一子集上必须一致 ────────────────
SIZES = (62, 73, 89)


def T6():
    m = load()
    rows = rows_of(m)
    # 分层排序：按「各类别内序号」轮转，保证 62/73/89 三个子集里 DEL/GRV/DEC 都在
    by_cat = {}
    for tid in sorted(rows):
        by_cat.setdefault(rows[tid].get("category") or "?", []).append(tid)
    order, i = [], 0
    while len(order) < len(rows):
        for c in sorted(by_cat):
            if i < len(by_cat[c]):
                order.append(by_cat[c][i])
        i += 1
    ok = True
    for n in SIZES:
        sub = {tid: rows[tid] for tid in order[:n]}
        for cat in m.covered_categories():
            a = m.active_cards(cat, sub, allow_unknown=True)
            # 手写第二实现：只用 class_of + active_states，不调 active_cards
            act = set(m.active_states(cat))
            b = [tid for tid, r in sub.items() if r.get("category") == cat and r.get("status") in act]
            ok &= chk("T6 %3d 张 / %s：两实现一致" % (n, cat), sorted(a) == sorted(b),
                      "a=%d b=%d" % (len(a), len(b)))
        for cat in m.covered_categories():
            t = m.tally(cat, sub)
            unk = sum(len(v) for v in t["unknown"].values())
            ok &= chk("T6 %3d 张 / %s：四桶精确可加（无静默丢卡）" % (n, cat),
                      t["active"] + t["waiting"] + t["terminal"] + unk == t["total"],
                      "a%d w%d t%d u%d = %d" % (t["active"], t["waiting"], t["terminal"], unk, t["total"]))
    # 未命中样本必须可枚举（进人读档，不是消失）
    bad = m.unknown_states(rows)
    ok &= chk("T6 未收录状态可枚举并计数", isinstance(bad, dict),
              "种类=%d 例=%s" % (len(bad), sorted(bad)[:3]))
    return ok


# ─────────────────── T7 比率必带分母（只报一个即不合规） ───────────────────
def T7():
    """比率必须自带分母，且印出来的值必须能由「分子/分母」复算回来。

    台账是可变的（别人每天都在追加/改状态），所以这里**不冻结任何具体数字**：
    分母全部现场从 rows 里数出来，再断言「输出里的分母 == 现场数出来的分母」、
    「输出里的率 == 分子/分母」。冻结一份 15/154/1109 的写法会在台账一动就红，
    红的原因还不是判据坏了 —— 那种红会把人训练成「改断言」，正好毁掉判据。
    """
    m = load()
    rows = rows_of(m)
    st = m.evidence_stats()
    ok = True
    live_cards = len(rows)
    ok &= chk("T7-a 三个分母全部现场可数（裸字符串单 ≤ 有证据单 ≤ 全库卡）",
              0 < st["bare_str_cards"] <= st["with_evidence"] <= st["cards"] == live_cards,
              "bare=%d with_ev=%d all=%d 现场卡数=%d"
              % (st["bare_str_cards"], st["with_evidence"], st["cards"], live_cards))
    dens = (st["bare_str_cards"], st["with_evidence"], st["cards"])
    lines = [m.ratio_line("x", st["chars"], d) for d in dens]
    ok &= chk("T7-b 每行都同时含分子与它自己的分母（能复算）",
              all(("/ %d" % d) in ln for ln, d in zip(lines, dens)), " | ".join(lines))

    def _rate(num, den):
        v = float(num) / den
        return ("%.2f" if v < 10 else "%.1f") % v

    ok &= chk("T7-c 印出来的率 == 分子/分母（三个分母逐个复算，不是抄常数）",
              all(ln.rsplit("=", 1)[-1].strip() == _rate(st["chars"], d) for ln, d in zip(lines, dens)),
              "chars=%d 期望=%s 实际=%s"
              % (st["chars"], [_rate(st["chars"], d) for d in dens],
                 [ln.rsplit("=", 1)[-1].strip() for ln in lines]))
    ok &= chk("T7-d 分母为 0 时不出率（不印 inf）",
              "分母为 0" in m.ratio_line("x", 5, 0), m.ratio_line("x", 5, 0))
    # 只报一个比率 = 不合规：单行输出缺少另两个分母
    single = lines[0]
    ok &= chk("T7-e 单比率输出可被识别为不合规（缺另两个分母）",
              str(dens[1]) not in single and str(dens[2]) not in single,
              "单行=%s 另两个分母=%d/%d" % (single, dens[1], dens[2]))
    return ok


# ─────────── T8 适用范围：混算必须拒绝，分算须带类别与关单路径 ───────────
#: 关单路径是分类别真源里的数据（config/task-category-active.json → close_path），
#: 测试里不写死文案：写死就等于在测试里又抄了一份词表（正是 AC①/② 要杀的缺陷）。
CLOSE_PATH_DEL = "双签 → 第二席核验 → VP 关单"   # 仅用于「缺路径」负控的对照串
CLOSE_PATH_DEC = "裁定(ruled) → 执行(executed) → VP 关单"


def _closed_of(m, rows, cat):
    """该类别下 status=closed 的卡数 / 卡总数（现场从台账取，不抄任何人的文字）。"""
    return m.closed_cards(cat, rows)


def T8():
    print("T8 适用范围：跨类别混算必须拒绝；分算须带类别与关单路径；绝对句黑名单")
    m = load()
    rows = rows_of(m)
    ok = True
    d_n, d_t = _closed_of(m, rows, "DEC")
    l_n, l_t = _closed_of(m, rows, "DEL")
    g_n, g_t = _closed_of(m, rows, "GRV")
    p_dec, p_del = m.close_path("DEC"), m.close_path("DEL")

    # a 混算必须抛错：DEC 与 DEL/GRV 并进同一分母
    try:
        m.scoped_ratio("关单率", d_n + l_n + g_n, d_t + l_t + g_t,
                       ["DEC", "DEL", "GRV"], p_dec)
        ok &= chk("T8-a 跨类别混算被拒绝", False, "没抛错 ⇒ 混算能出数（正是要杀的缺陷）")
    except ValueError as e:
        ok &= chk("T8-a 跨类别混算被拒绝", "跨类别混算" in str(e), str(e)[:78])

    # b 缺关单路径必须抛错（没有路径的分母等于把「关单」的定义藏起来）
    try:
        m.scoped_ratio("关单率", d_n, d_t, ["DEC"], "   ")
        ok &= chk("T8-b 缺关单路径被拒绝", False, "没抛错")
    except ValueError as e:
        ok &= chk("T8-b 缺关单路径被拒绝", "缺关单路径" in str(e), str(e)[:78])

    # c 单类别分算：分子分母必须与现场数出来的完全一致，且输出带类别与关单路径。
    #   不冻结具体数字（台账每天在变）：冻结数会把「台账动了」误报成「判据坏了」。
    dec = m.scoped_ratio("关单", d_n, d_t, ["DEC"], p_dec)
    ok &= chk("T8-c DEC 分算 = 现场 closed/卡数，且带类别与关单路径",
              ("= %d / %d" % (d_n, d_t)) in dec and "DEC" in dec and p_dec in dec,
              "%s ｜ 现场 %d/%d" % (dec, d_n, d_t))

    # d 混算数 ≠ 分算数（拒绝混算有实际鉴别力，不是形式主义）
    mixed = m.ratio_line("关单", d_n + l_n + g_n, d_t + l_t + g_t)
    ok &= chk("T8-d 混算数与 DEC 分算数不同（拒绝混算有鉴别力）",
              mixed.rsplit("=", 1)[-1].strip() != dec.rsplit("=", 1)[-1].strip(),
              "mixed=%s dec=%s" % (mixed.rsplit("=", 1)[-1].strip(), dec.rsplit("=", 1)[-1].strip()))

    # e 绝对句黑名单：三类缺范围的句子必须各被判出
    bads = ["DEC 没有 dispatcher", "AC 不到 500 字写不出用例", "可签率 11%"]
    hits = [len(m.unscoped_claims(t)) for t in bads]
    ok &= chk("T8-e 三类绝对句全部被判缺范围", all(h >= 1 for h in hits), "命中条数=%r" % hits)

    # f 负控：自带类别/分母/时刻的句子 0 命中（有范围的句子不许被误杀）
    good = ("DEC 关单 " + ("%d / %d" % (d_n, d_t)) + " = 0.49〔类别 DEC｜关单路径 "
            + p_dec + "｜观测时刻 2026-11-26T09:00+08:00〕")
    ok &= chk("T8-f 负控：带范围与分母的句子 0 命中",
              m.unscoped_claims(good) == [], "%r" % (m.unscoped_claims(good),))
    return ok


# ─────────── 三阶自证的机器化：把 4 个变异体做成一次可复跑的命令 ───────────
#: 每个变异体只改 tools/task-field-source.py 的**一段源码**，期望它让 T8 变红。
#: 为什么要整棵树：load() 里 spec 的路径写死为 (BASE/tools/task-field-source.py)，
#: 所以「改源码」只能发生在副本树上；而 T8 只调用被测模块，不需要真门禁，
#: 但其余工具一律软链回真身，避免「变异体红是因为副本缺文件」这种假红。
MUTANTS = [
    ("M0 修前状态：R7 整块不存在",
     lambda s: s.replace("def scoped_ratio(", "def _gone_scoped_ratio(")
                 .replace("def unscoped_claims(", "def _gone_unscoped_claims(")),
    ("M1 允许跨类别混算", lambda s: s.replace("    if len(cats) != 1:", "    if len(cats) > 99:")),
    ("M2 缺关单路径也放行", lambda s: s.replace("    if not path:", "    if False:")),
    ("M3 输出里抹掉类别与关单路径",
     lambda s: s.replace('    scope = "〔类别 %s｜关单路径 %s〕" % (cats[0], path)',
                         '    scope = ""')),
    ("M4 绝对句黑名单失灵",
     lambda s: s.replace("def unscoped_claims(text):",
                         "ABSOLUTE_PATTERNS = ()\n\n\ndef unscoped_claims(text):")),
]


def _mutant_tree(mutator):
    """造一棵只改了被测源码的副本树；data/config/reports 与其余工具全部软链回真身。"""
    tree = tempfile.mkdtemp(prefix="fieldsrc-mut-")
    tools = os.path.join(tree, "tools")
    os.makedirs(tools)
    for name in os.listdir(HERE):
        os.symlink(os.path.join(HERE, name), os.path.join(tools, name))
    for sub in ("data", "config", "reports", "docs"):
        real = os.path.join(BASE, sub)
        if os.path.isdir(real):
            os.symlink(real, os.path.join(tree, sub))
    # 被测源码 + 本测试文件换成真副本（源码要打补丁；本文件要能被当脚本跑）
    for name in ("task-field-source.py", os.path.basename(__file__)):
        dst = os.path.join(tools, name)
        if os.path.islink(dst):
            os.unlink(dst)
        src = os.path.join(HERE, name)
        with open(src, "rb") as f:
            body = f.read()
        if name == "task-field-source.py":
            new = mutator(body.decode("utf-8"))
            if new == body.decode("utf-8"):
                raise RuntimeError("变异体没打上补丁（源码结构变了？）")
            body = new.encode("utf-8")
        with open(dst, "wb") as f:
            f.write(body)
    return tree


def mutants():
    """三阶自证的自动化：真身必绿 / 每个变异体必红，且红在**对应用例**上。"""
    print("三阶自证（机器化）：变异体只改 tools/task-field-source.py，跑 T8")
    cases = os.path.basename(__file__)
    real = subprocess.run([sys.executable, os.path.join(HERE, cases), "T8"],
                          capture_output=True, text=True)
    ok = chk("阶段3 真身必绿", real.returncode == 0,
             (real.stdout.strip().splitlines() or [""])[-1])
    bad = []
    for name, mut in MUTANTS:
        tree = _mutant_tree(mut)
        try:
            r = subprocess.run([sys.executable, os.path.join(tree, "tools", cases), "T8"],
                               capture_output=True, text=True)
            reds = [ln for ln in r.stdout.splitlines() if ln.startswith("❌")]
            hit = r.returncode != 0 and bool(reds)
            # 变异体必须红在 T8 本身，而不是「7 条全红」这种崩法
            informative = hit and len(reds) <= 2
            print("  %s %s ｜ RC=%d ｜ 红 %d 条：%s"
                  % ("✅" if informative else "❌", name, r.returncode, len(reds),
                     " / ".join(x[2:].split(" ｜ ")[0] for x in reds[:2]) or "无"))
            if not informative:
                bad.append(name)
        finally:
            shutil.rmtree(tree, ignore_errors=True)
    ok &= chk("阶段1/2 全部 %d 个变异体都必红（且红在 T8 自己）" % len(MUTANTS), not bad,
              "未按预期变红：%r" % (bad,))
    return ok


CASES = [("T1", T1), ("T2", T2), ("T3", T3), ("T4", T4), ("T5", T5), ("T6", T6), ("T7", T7),
         ("T8", T8)]


def main():
    if "--mutants" in sys.argv[1:]:
        ok = mutants()
        print("\n%s  三阶结论：%s" % ("✅" if ok else "❌",
                                     "修前必红 / 变异体必红 / 真身必绿" if ok else "自证不成立"))
        return 0 if ok else 1
    want = [a.upper() for a in sys.argv[1:]] or [n for n, _ in CASES]
    for name, fn in CASES:
        if name not in want:
            continue
        try:
            fn()
        except Exception as e:  # 用例自身崩了也是红，不许静默算过
            chk("%s 执行未抛异常" % name, False, "%s: %s" % (type(e).__name__, e))
    passed = sum(1 for _, ok in results if ok)
    total = len(results)
    print("\n%s  %d/%d 断言通过" % ("✅ 全绿" if passed == total else "❌ 有红", passed, total))
    return 0 if passed == total else 1


if __name__ == "__main__":
    sys.exit(main())
