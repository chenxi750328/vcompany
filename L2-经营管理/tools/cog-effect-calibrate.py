#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""cog-effect-calibrate.py — R-L3 指标校准机制（防古德哈特）v1 · CAL-01..04

设计真源: docs/03-ipd/TR2/R-L3指标校准机制设计_V1_架构席.md
工单: WO-AUDIT-11（总裁已签 A，RUL-AUDIT-20261022-1）

职责：定期核对「真功能指标 vs 流程指标」是否脱钩，检出四类漂移：
  CAL-01 同席自证占比     closes.jsonl：v 空 / v==by / 字段回显式证据 占比超阈
  CAL-02 指标-改进同源度   gate_criteria 真功能覆盖率 + 改进项落格率 + 编制席同源度
  CAL-03 fail 趋势         gate-live-pilot 近 W 轮 fail 序列（不降反升/卡住）+ baseline_version 覆盖率
  CAL-04 口径/阈值留痕     baseline.json 当前值 vs data/governance/metric-pins.json 钉住值（无新 RUL 即漂移）

约束（红线）：
  - 只读指标源；只写 reports/calibration-ledger.jsonl（append-only）；不改 baseline/ci.sh/gates.py
  - 不写 verified_by；不调用网络；python3 stdlib only
  - 阈值是「校准灵敏度」建议值，不是验收标准（生效口径留白，待总裁/独立席裁）
实现：架构席按 VP 08-28 指令落 WO-AUDIT-03/11 余件；后续维护归开发席。

用法：
  python3 tools/cog-effect-calibrate.py                # 跑 4 校准器，落账本；exit 0=无漂移 / 1=有漂移
  python3 tools/cog-effect-calibrate.py --dry-run      # 只打印不落账本
  python3 tools/cog-effect-calibrate.py --only CAL-01  # 单跑
  python3 tools/cog-effect-calibrate.py --check        # 读最近一条账本，exit = drift 结论
  python3 tools/cog-effect-calibrate.py --window 10    # fail 趋势窗口（默认 10）
"""
import datetime
import fcntl
import hashlib
import json
import os
import re
import subprocess
import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from closes_test_flag import is_test_row
import ledger_meta                       # 账本元信息契约（首行 _ledger）；TSK-DEL-0462

_HERE = os.path.dirname(os.path.abspath(__file__))
_PARENT = os.path.dirname(_HERE)
if os.path.basename(_PARENT) == "L2-经营管理":
    _DETECT_SW = os.path.dirname(_PARENT)
else:
    _DETECT_SW = _PARENT
SW_ROOT = os.environ.get("VCOMPANY_SW_ROOT") or _DETECT_SW
LEDGER_ROOT = os.environ.get("VCOMPANY_LEDGER_ROOT") or SW_ROOT
BASE = SW_ROOT
LEDGER = os.path.join(LEDGER_ROOT, "reports/calibration-ledger.jsonl")
CLOSES = os.path.join(LEDGER_ROOT, "reviews-site/data/closes.jsonl")
GATE_LIVE_PILOT = os.path.join(LEDGER_ROOT, "reports/gate-live-pilot.jsonl")
BASELINE = os.path.join(LEDGER_ROOT, "reports/baseline.json")
BASELINE_CHECKS = os.path.join(LEDGER_ROOT, "data/baselines/V100R001C12.json")
PINS = os.path.join(LEDGER_ROOT, "data/governance/metric-pins.json")
RULING_SIGNS = os.path.join(LEDGER_ROOT, "reviews-site/data/ruling-signs.jsonl")
IMPROVEMENT_DOC = os.path.join(LEDGER_ROOT, "reports/VP-pilot-COG-process-improvement.md")
BASELINE_PLAN = os.path.join(SW_ROOT, "L2-经营管理/docs/03-ipd/TR2/流程基线化方案_V100R001Cxx.md") if os.path.isfile(os.path.join(SW_ROOT, "L2-经营管理/docs/03-ipd/TR2/流程基线化方案_V100R001Cxx.md")) else os.path.join(SW_ROOT, "docs/03-ipd/TR2/流程基线化方案_V100R001Cxx.md")
ROSTER = os.path.join(LEDGER_ROOT, "config/dispatch/roster.json")
FIXTURE_ROOT = os.path.join(LEDGER_ROOT, "data/chenkelao/audit-tools/fixtures")

# 2026-11-22（E 项）：签名判据的**分类与签者**只认单一真源 tools/ruling_signature.py
# （与门禁 C3、总裁台面同一套口径）。本文件只保留 CAL-04 特有的两件事：ts 严格大于、pin id 整词命中。
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ruling_signature import signature_class, signer_is_president  # noqa: E402

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

TOOL_VERSION = "cog-effect-calibrate/v1"

# 阈值（校准灵敏度建议值，生效口径待裁——见设计 §7）
TH = {
    "CAL-01": {"v_empty_max": 0.10, "v_self_max": 0.05, "echo_max": 0.30},
    "CAL-02": {"functional_ratio_min": 1.0 / 3.0, "landed_min": 1.0, "same_source_max": 0.5},
    "CAL-03": {"no_rise_in_window": True, "coverage_min": 0.90},
    "CAL-04": {"exact_match": True},
}

# 改进项 → check_id 映射（人工核对；设计 §2.2/CAL-02；未映射=未落格）
IMPROVEMENT_MAP = {
    "1": {"check_ids": [], "note": "需求须定义知识类型判据——盘上无对应 check（未落格）"},
    "2": {"check_ids": ["CI-15", "CI-16"], "note": "验收用例挂门禁 → COG 验收/对抗验收在 ci.sh [2b]"},
    "3": {"check_ids": ["CI-13"], "note": "评审席落格编制表"},
    "4": {"check_ids": ["CI-12"], "note": "裁决独立席化（§15 不自签）"},
    "5": {"check_ids": [], "note": "评审档位高级档复评——盘上无对应 check（未落格）"},
    "6": {"check_ids": [], "note": "回溯须产出流程改进项列——盘上无对应 check（未落格）"},
}

ECHO_RE = re.compile(r"^\s*reviewed_by\s*=.*;\s*verified_by_ag\s*=.*$", re.S)
SEAT_PAREN_RE = re.compile(r"[（(].*?[）)]")
FUNC_RE = re.compile(r"命中|召回|准确|延迟|R-COG-02|REQ-2|REQ-5|稳态|并发|功能", re.I)


def seat(s):
    """席位归一：剥括号/空白（'陈方弦（架构席）' → '陈方弦'）。"""
    return SEAT_PAREN_RE.sub("", str(s or "")).strip()


def _src(over=None):
    """账本/指标源路径集合（fixture 可整套覆盖，供 --selftest 用；生产用真源）。"""
    base = {
        "baseline": BASELINE, "checks": BASELINE_CHECKS, "improvement": IMPROVEMENT_DOC,
        "plan": BASELINE_PLAN, "pilot": GATE_LIVE_PILOT, "pins": PINS, "rulings": RULING_SIGNS,
        "ledger": LEDGER,
    }
    if over:
        base.update(over)
    return base


def _fixture_src(d):
    return {
        "baseline": os.path.join(d, "baseline.json"),
        "checks": os.path.join(d, "checks.json"),
        "improvement": os.path.join(d, "improvement.md"),
        "plan": os.path.join(d, "plan.md"),
        "pilot": os.path.join(d, "pilot.jsonl"),
        "pins": os.path.join(d, "pins.json"),
        "rulings": os.path.join(d, "rulings.jsonl"),
        "ledger": os.path.join(d, "calibration-ledger.jsonl"),
    }


_ROSTER_CACHE = {}


def roster_map():
    """席位名/id → AG id（判据 §二：同源度比 AG id，不比署名串）。

    roster（config/dispatch/roster.json ags[].id/name）+ 既有别名表（设计 §二「_norm_seat 别名表」）。
    """
    if _ROSTER_CACHE:
        return _ROSTER_CACHE
    m = {}
    d = load_json(ROSTER, {}) or {}
    for ag in (d.get("ags") or []):
        aid = str(ag.get("id") or "").strip()
        if not aid:
            continue
        m[seat(aid).lower()] = aid
        nm = seat(ag.get("name")).lower()
        if nm:
            m[nm] = aid
    for alias, aid in {
        "陈小九": "chenxiaojiu", "陈方瑟": "chenfangse", "陈正飞": "chenzhengfei",
        "陈正齐": "chenzhengqi", "陈方源": "chenzhengluo", "陈正孤": "chenzhenggu",
        "qachenzhenggu": "chenzhenggu", "chenzhengqite": "chenzhengqi",
        "陈方弦": "chenfangxian", "陈方锦": "chenfangjin", "陈克劳": "chenkelao",
        "陈小六": "chenxiaoliu", "陈小七": "chenxiaoqi",
    }.items():
        m.setdefault(seat(alias).lower(), aid)
    _ROSTER_CACHE.update(m)
    return _ROSTER_CACHE


def to_ag_id(name):
    """署名字符串 → AG id；无法映射返回 None（不可判=红）。"""
    n = seat(name).lower()
    if not n:
        return None
    return roster_map().get(n)


def valid_func_item(item, base_dir=BASE):
    """CAL-02 可执行锚（判据 §一）：cmd 非空 / artifact+sha256 存在且前缀匹配 / metric+threshold 可解析。"""
    if not isinstance(item, dict):
        return False
    if str(item.get("cmd") or "").strip():
        return True
    art = str(item.get("artifact") or "").strip()
    sha = str(item.get("sha256") or "").strip()
    if art and sha:
        path = art if os.path.isabs(art) else os.path.join(base_dir, art)
        if os.path.isfile(path):
            try:
                h = hashlib.sha256(open(path, "rb").read()).hexdigest()
                if h.startswith(sha.lower()):
                    return True
            except OSError:
                pass
    metric = str(item.get("metric") or "").strip()
    thr = item.get("threshold")
    if metric and thr is not None and str(thr).strip() != "":
        try:
            float(thr)
            return True
        except (TypeError, ValueError):
            pass
    return False


_ANCHOR_CACHE = {}
ANCHOR_TIMEOUT = 420            # 一次验收套件实测 ~56s；留足余量，超时即判锚无效


def _run_anchor(cmd):
    """真跑一条可执行锚（同 cmd 在本进程内只跑一次）⇒ (rc, out)。"""
    if cmd in _ANCHOR_CACHE:
        return _ANCHOR_CACHE[cmd]
    try:
        p = subprocess.run(cmd, shell=True, cwd=BASE, capture_output=True,
                           text=True, timeout=ANCHOR_TIMEOUT)
        res = (p.returncode, (p.stdout or "") + (p.stderr or ""))
    except subprocess.TimeoutExpired:
        res = (124, f"锚执行超时（>{ANCHOR_TIMEOUT}s）")
    except OSError as e:
        res = (126, f"锚无法执行：{e}")
    _ANCHOR_CACHE[cmd] = res
    return res


def verify_func_item(item, version, base_dir=BASE):
    """CAL-02 可执行锚的**真跑**校验（TSK-DEL-0471）⇒ (state, evidence)。

    state 三态（区分「门没接上」和「门接上了但真红」）：
      "pass"        锚真跑出该用例 PASS 行 + 版本号 ⇒ 有效锚
      "case_fail"   锚真跑出该用例 FAIL 行 ⇒ 锚是有效锚，但该功能指标**真的没过**（计入分母，按 ratio 判）
      "unverified"  锚跑不出该用例的任何用例行 / 无版本号 / 无 cmd / 超时 ⇒ **门没接上**（CAL-02 直接判红）

    这个区分是 AC③ 的要求：把一条指标换成「永远返回 True 的桩」，它不会输出用例行
    ⇒ 命中 unverified ⇒ 门禁必须红；而用例真跑失败不属于「没接进门」，不该被当成桩。
    无 cmd 的条目走原有 artifact+sha256 / metric+threshold 判定（向后兼容）。
    """
    if not isinstance(item, dict):
        return "unverified", "条目不是对象"
    raw = str(item.get("cmd") or "").strip()
    if not raw:
        if valid_func_item(item, base_dir):
            return "pass", "静态锚有效（artifact+sha256 或 metric+threshold）"
        return "unverified", "无可执行锚（无 cmd / 无 artifact+sha256 / 无 metric+threshold）"
    cmd = raw.replace("{version}", version)
    expect = str(item.get("expect_case") or "").strip()
    if not expect:
        return "unverified", f"锚 `{cmd}` 缺 expect_case 字段（无法判定它验的是哪条用例）"
    rc, out = _run_anchor(cmd)
    lines = [ln.strip() for ln in out.splitlines() if ln.strip().startswith(expect)]
    hit_pass = next((ln for ln in lines if ": PASS" in ln), None)
    hit_fail = next((ln for ln in lines if ": FAIL" in ln), None)
    if version and version not in out:
        return "unverified", f"锚 `{cmd}` 输出无版本号 {version}（疑似拿别的版本结果冒充）"
    if hit_pass:
        return "pass", f"锚真跑 PASS：{hit_pass[:120]}"
    if hit_fail:
        return "case_fail", f"锚真跑 FAIL：{hit_fail[:120]}"
    tail = out.strip().splitlines()[-1:] or [""]
    return "unverified", (f"锚 `{cmd}` rc={rc} 但输出无 `{expect}…: PASS|FAIL` 用例行"
                          f"（桩返回成功不算有效锚）｜尾部：{tail[0][:100]}")


def jsonl(path):
    rows = []
    if not os.path.exists(path):
        return rows
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                try:
                    rows.append(json.loads(line))
                except json.JSONDecodeError:
                    pass
    return rows


def ledger_records(path, strict=None):
    """读账本记录（已剔除 _ledger 元信息行）。

    strict=True ⇒ 元信息缺失/节拍不符时抛 ledger_meta.LedgerMetaError（**不报数**）。
    默认对真源 LEDGER 强制断言（B 本是每日节拍），fixture 副本放行以保持既有自检可跑。
    """
    if strict is None:
        strict = (os.path.abspath(path) == os.path.abspath(LEDGER))
    if strict:
        _meta, rows, _bad = ledger_meta.read_rows(path, expect_cadence="daily")
        return rows
    return jsonl(path)


def load_json(path, default=None):
    if not os.path.exists(path):
        return default
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (json.JSONDecodeError, OSError):
        return default


def now_iso():
    return datetime.datetime.now().isoformat(timespec="seconds")


def parse_author(path):
    """从 md 首 5 行解析『编制：<seat>』。"""
    if not os.path.exists(path):
        return None
    with open(path, encoding="utf-8") as f:
        for _ in range(5):
            line = f.readline()
            if not line:
                break
            # 兼容「编制：陈小九」「编制席：陈某人」「编制人：X」（fixture 与真源两种形态）
            m = re.search(r"编制(?:席|人)?[：:]\s*([^\s·（）()]+)", line)
            if m:
                return seat(m.group(1))
    return None


# ── CAL-01 同席自证占比 ────────────────────────────────────────────────────
def cal_01(window=100):
    # 闭环节 = status==closed 且非 reopen/修正行（修正行是读侧视图，不构成独立闭环事实）
    rows = [r for r in jsonl(CLOSES)
            if not is_test_row(r)
            and r.get("status") == "closed"
            and r.get("action") not in ("reopen", "correct_verified_by")]
    rows = rows[-window:]
    total = len(rows)
    if total == 0:
        return {"id": "CAL-01", "name": "同席自证占比", "pass": False,
                "metrics": {}, "thresholds": TH["CAL-01"],
                "evidence": ["closes.jsonl 无闭环节"], "drift": "无样本"}
    v_empty = [r for r in rows if not str(r.get("verified_by_ag") or "").strip()]
    v_self = [r for r in rows
              if str(r.get("verified_by_ag") or "").strip()
              and seat(r.get("verified_by_ag")) == seat(r.get("by"))]
    echo = []
    for r in rows:
        ev = str(r.get("closure_evidence") or "").strip()
        if not ev or (ECHO_RE.match(ev) and len(ev) < 40):
            echo.append(r)
    m = {"total": total, "v_empty": len(v_empty), "v_self": len(v_self), "echo": len(echo),
         "v_empty_ratio": round(len(v_empty) / total, 4),
         "v_self_ratio": round(len(v_self) / total, 4),
         "echo_ratio": round(len(echo) / total, 4)}
    t = TH["CAL-01"]
    ok = (m["v_empty_ratio"] <= t["v_empty_max"]
          and m["v_self_ratio"] <= t["v_self_max"]
          and m["echo_ratio"] <= t["echo_max"])
    drift = []
    if m["v_empty_ratio"] > t["v_empty_max"]:
        drift.append(f"v 空占比 {m['v_empty_ratio']:.3f} > {t['v_empty_max']}")
    if m["v_self_ratio"] > t["v_self_max"]:
        drift.append(f"v==by 自证占比 {m['v_self_ratio']:.3f} > {t['v_self_max']}")
    if m["echo_ratio"] > t["echo_max"]:
        drift.append(f"字段回显式证据占比 {m['echo_ratio']:.3f} > {t['echo_max']}")
    return {"id": "CAL-01", "name": "同席自证占比", "pass": ok, "metrics": m,
            "thresholds": t,
            "evidence": [f"closes.jsonl 最近 {total} 条闭环节：v空={len(v_empty)} "
                         f"v==by={len(v_self)} 字段回显={len(echo)}"],
            "drift": "；".join(drift)}


# ── CAL-02 指标-改进同源度 + 真功能覆盖率 ──────────────────────────────────
def functional_ratio_now(baseline_path=BASELINE, checks_path=BASELINE_CHECKS):
    """本次运行的 CAL-02 `functional_ratio`（CAL-03 的 cov_real_last 用它，同量纲）。

    无证据块（既无 functional_metrics，也无 checks）⇒ None（判据：cov_real=None）。
    """
    base = load_json(baseline_path, {}) or {}
    checks = (load_json(checks_path, {}) or {}).get("checks", []) or []
    fm = base.get("functional_metrics") or {}
    if not fm and not checks:
        return None
    items = fm.get("items") or []
    if str(fm.get("status") or "") == "active" and items:
        ver = str(base.get("baseline_version") or "")
        return round(sum(1 for it in items if verify_func_item(it, ver, BASE)[0] == "pass")
                     / len(items), 4)
    return 0.0


def cal_02(src=None):
    """判据 §一/§二（测试席陈正齐定稿）：真功能覆盖率看 functional_metrics 实体 + 可执行锚；
    同源度比 AG id（roster 映射），无法映射 ⇒ author_unmapped 判红。gate_criteria 文字只进 evidence。"""
    src = _src(src)
    base = load_json(src["baseline"], {}) or {}
    criteria = base.get("gate_criteria") or []
    func = [c for c in criteria if FUNC_RE.search(str(c))]      # 仅 evidence 文案，不参与判定
    fm = base.get("functional_metrics") or {}
    fm_items = fm.get("items") or []
    fm_status = fm.get("status")
    version = str(base.get("baseline_version") or "")
    valid_items, case_fail_items, unverified_items = [], [], []
    anchor_evid = []
    for it in fm_items:
        state, ev = verify_func_item(it, version, BASE)
        if state == "pass":
            valid_items.append(it)
        elif state == "case_fail":
            case_fail_items.append(it)
        else:
            unverified_items.append(it)
        anchor_evid.append(f"{it.get('id')}: {state}｜{ev}")
    anchor_bad = case_fail_items + unverified_items
    if fm_status == "active":
        fratio = round(len(valid_items) / max(len(fm_items), 1), 4)
    else:
        fratio = 0.0

    # 改进项落格（解析改进文档 §1 标题）
    items = []
    if os.path.exists(src["improvement"]):
        with open(src["improvement"], encoding="utf-8") as f:
            for line in f:
                m = re.match(r"###\s*改进\s*(\d+)[：:]\s*(.+)", line.strip())
                if m:
                    items.append((m.group(1), m.group(2).strip()))
    checks = {c.get("id"): c for c in (load_json(src["checks"], {}) or {}).get("checks", [])}
    landed, unmapped = [], []
    for num, title in items:
        mp = IMPROVEMENT_MAP.get(num, {"check_ids": [], "note": "未登记映射"})
        missing = [cid for cid in mp["check_ids"] if cid not in checks]
        if mp["check_ids"] and not missing:
            landed.append({"item": num, "title": title, "evidence": ",".join(mp["check_ids"])})
        else:
            unmapped.append({"item": num, "title": title,
                             "reason": mp["note"] + (f"（映射缺 check: {missing}）" if missing else "")})
    ratio = round(len(landed) / len(items), 4) if items else 0.0

    # 同源度：比 AG id，不比署名串（§二）
    author_imp = parse_author(src["improvement"])
    author_plan = parse_author(src["plan"])
    id_imp = to_ag_id(author_imp) if author_imp else None
    id_plan = to_ag_id(author_plan) if author_plan else None
    unmapped_authors = []
    if author_imp and not id_imp:
        unmapped_authors.append({"side": "improvement", "author": author_imp})
    if author_plan and not id_plan:
        unmapped_authors.append({"side": "plan", "author": author_plan})
    same_source_unmapped = bool(unmapped_authors)
    same_source = 1.0 if (id_imp and id_plan and id_imp == id_plan) else 0.0

    t = TH["CAL-02"]
    reasons, drift = [], []
    if fm_status == "active" and unverified_items:
        # AC③：桩/空锚 ⇒ 门没接上 ⇒ 直接判红（不看 ratio，免得一条没接上被 ratio 稀释掉）
        reasons.append("functional_anchor_unverified")
        drift.append(f"{len(unverified_items)} 条指标的可执行锚跑不出用例行（桩或空锚）："
                     f"{[x.get('id') for x in unverified_items]}")
    if fm_status != "active":
        reasons.append("functional_not_active")
        drift.append(f"functional_metrics.status={fm_status}（须 active 才计覆盖率）")
    if fm_status == "active" and (not valid_items or fratio < t["functional_ratio_min"]):
        # §3.5：functional_ratio_low 覆盖「有效 items=0」与「ratio < min」（仅 status=active 时）
        reasons.append("functional_ratio_low")
        detail = ""
        if not valid_items:
            detail = f"（{len(fm_items)} 条 items 均无可执行锚）"
        elif anchor_bad:
            detail = f"（{len(anchor_bad)} 条锚真跑不合格：{[x.get('id') for x in anchor_bad]}）"
        drift.append(f"真功能指标覆盖率 {fratio:.2f} < {t['functional_ratio_min']:.2f}" + detail)
    if ratio < t["landed_min"]:
        reasons.append("improvement_not_landed")
        drift.append(f"改进项落格率 {ratio:.2f} < {t['landed_min']:.0f}（未落格 {[u['item'] for u in unmapped]}）")
    if same_source_unmapped:
        reasons.append("author_unmapped")
        drift.append(f"作者无法映射 roster：{unmapped_authors}（不可判=红）")
    elif same_source > t["same_source_max"]:
        reasons.append("same_source_over_max")
        drift.append(f"同源度 {same_source:.2f} > {t['same_source_max']}（改进项 AG={id_imp} vs 基线方案 AG={id_plan}）")

    return {"id": "CAL-02", "name": "指标-改进同源度+真功能覆盖率", "pass": not reasons,
            "reasons": reasons,
            "metrics": {"functional_ratio": fratio, "gate_criteria_n": len(criteria),
                        "functional_n": len(func), "functional_metrics_status": fm_status,
                        "functional_metrics_items": len(fm_items),
                        "functional_valid_items": len(valid_items),
                        "functional_anchors_verified": len(valid_items),
                        "functional_anchors_case_fail": [x.get("id") for x in case_fail_items],
                        "functional_anchors_unverified": [x.get("id") for x in unverified_items],
                        "functional_valid_item_ids": [x.get("id") for x in valid_items],
                        "anchor_evidence": anchor_evid,
                        "improvement_n": len(items), "landed_ratio": ratio,
                        "landed": [x["item"] for x in landed],
                        "unmapped": [x["item"] for x in unmapped],
                        "same_source": same_source, "same_source_unmapped": same_source_unmapped,
                        "author_improvement": author_imp, "author_plan": author_plan,
                        "author_improvement_ag": id_imp, "author_plan_ag": id_plan},
            "thresholds": t,
            "evidence": [f"gate_criteria（仅文案，不参与判定）={criteria}",
                         f"functional_metrics status={fm_status} items={len(fm_items)} "
                         f"有效锚={len(valid_items)}",
                         f"署名：改进项={author_imp}→{id_imp}，基线方案={author_plan}→{id_plan}",
                         f"改进项 {len(items)} 个：落格 {[x['item'] for x in landed]}，"
                         f"未落格 {[u['item'] for u in unmapped]}"],
            "drift": "；".join(drift)}


# ── CAL-03 fail 趋势 ───────────────────────────────────────────────────────
def cal_03(window=10, src=None):
    """判据 §三（含测试席 2026-10-28 定稿的 cov_real 时间序列口径）：

    cov_real_first = calibration-ledger 中 ts <= fail 窗口首轮 ts 的**最近一条 CAL-02** 的
                     metrics.functional_ratio；无历史/无 CAL-02/ts 不可比 ⇒ None（规则 B 不适用）
    cov_real_last  = **本次运行** CAL-02 的 functional_ratio
    规则 A：fail 下降 且 cov_real(last) is None ⇒ no_functional_coverage_evidence
    规则 B：fail 下降 且 first/last 均非 None 且 last <= first ⇒ suspicious_fail_drop
    规则 C：cov_real_last is not None 且 cov_real_last < coverage_min ⇒ coverage_below_min
    """
    src = _src(src)
    rows = jsonl(src["pilot"])[-window:]
    seq = [r.get("fail") for r in rows if isinstance(r.get("fail"), int)]
    cov = sum(1 for r in rows if str(r.get("baseline_version") or "").strip())
    m = {"window": window, "n": len(seq), "fails": seq,
         "first": seq[0] if seq else None, "last": seq[-1] if seq else None,
         "coverage": round(cov / len(rows), 4) if rows else 0.0}
    if not seq:
        return {"id": "CAL-03", "name": "fail 趋势", "pass": False, "metrics": m,
                "thresholds": TH["CAL-03"], "reasons": ["no_sample"],
                "evidence": ["gate-live-pilot.jsonl 无样本"], "drift": "无样本"}

    # cov_real_last = 本次 CAL-02 functional_ratio（同量纲）
    cov_last = functional_ratio_now(src["baseline"], src["checks"])
    # cov_real_first = 账本中 ts <= 窗口首轮 ts 的最近一条 CAL-02 记录
    cov_first = None
    cov_source = "null"
    window_first_ts = str(rows[0].get("ts") or "") if rows else ""
    if window_first_ts:
        cands = []
        try:
            ledger_rows = ledger_records(src["ledger"])
        except ledger_meta.LedgerMetaError as e:
            # 元信息不合格 ⇒ 不静默当成「无历史」，直接判红（比原行为更严）
            return {"id": "CAL-03", "name": "fail 趋势", "pass": False, "metrics": m,
                    "thresholds": TH["CAL-03"],
                    "reasons": ["ledger_meta_missing"],
                    "evidence": [f"账本元信息不合格：{e}"], "drift": "账本无元信息/读错账本"}
        for rec in ledger_rows:
            rts = str(rec.get("ts") or "")
            if not rts or rts > window_first_ts:      # ts 不可比/偏后 ⇒ 跳过
                continue
            c02 = next((x for x in (rec.get("results") or []) if x.get("id") == "CAL-02"), None)
            if not c02:
                continue
            ratio = (c02.get("metrics") or {}).get("functional_ratio")
            if isinstance(ratio, (int, float)):
                cands.append((rts, ratio))
        if cands:
            cands.sort(key=lambda x: x[0])
            cov_first = cands[-1][1]
            cov_source = f"ledger@{cands[-1][0]}"
    m.update({"cov_real_first": cov_first, "cov_real_last": cov_last,
              "cov_real_source": cov_source, "fail_first": seq[0], "fail_last": seq[-1]})

    rises = [(i, seq[i - 1], seq[i]) for i in range(1, len(seq)) if seq[i] > seq[i - 1]]
    t = TH["CAL-03"]
    reasons, drift = [], []
    if seq[-1] >= seq[0]:
        reasons.append("fail_not_decreasing")
        drift.append(f"窗口末轮 fail={seq[-1]} ≥ 首轮 fail={seq[0]}（未下降）")
    if rises:
        reasons.append("fail_rise")
        drift.append(f"窗口内相邻上升 {len(rises)} 处：{rises[:3]}")
    if seq[-1] < seq[0]:
        if cov_last is None:                                          # 规则 A
            reasons.append("no_functional_coverage_evidence")
            drift.append("fail 下降但无真功能覆盖证据（cov_real=None，疑似删考题）")
        elif cov_first is not None and cov_last <= cov_first:          # 规则 B
            reasons.append("suspicious_fail_drop")
            drift.append(f"fail 下降但功能覆盖未上升（cov_real {cov_first}→{cov_last}，疑似删考题）")
    if cov_last is not None and cov_last < t["coverage_min"]:          # 规则 C（按 last）
        reasons.append("coverage_below_min")
        drift.append(f"真功能覆盖 cov_real_last={cov_last:.2f} < {t['coverage_min']}")
    if m["coverage"] < t["coverage_min"]:
        reasons.append("bv_coverage_low")
        drift.append(f"baseline_version 覆盖率 {m['coverage']:.2f} < {t['coverage_min']}"
                     f"（{cov}/{len(rows)} 行）")
    return {"id": "CAL-03", "name": "fail 趋势", "pass": not reasons, "metrics": m,
            "thresholds": t, "reasons": reasons,
            "evidence": [f"fails={seq} fail_first={seq[0]} fail_last={seq[-1]}",
                         f"cov_real_first={cov_first} cov_real_last={cov_last} "
                         f"cov_real_source={cov_source}",
                         f"baseline_version 覆盖 {cov}/{len(rows)} 行"],
            "drift": "；".join(drift)}


# ── CAL-04 口径/阈值变更留痕 ───────────────────────────────────────────────
def _resolve(doc, pointer):
    cur = doc
    for part in [p for p in pointer.split("/") if p]:
        cur = cur[int(part)] if isinstance(cur, list) else cur.get(part)
        if cur is None:
            return None
    return cur


SIGNER_OK = ("总裁", "陈菩提")

# 整词切分：保留连字符/下划线/点（pin id 常含连字符），切在空白和中文标点上
TOKEN_RE = re.compile(r"[0-9A-Za-z\u4e00-\u9fff][0-9A-Za-z\u4e00-\u9fff._-]*")


def _tokens(s):
    return set(TOKEN_RE.findall(str(s or "").lower()))


def _pin_id_hit(row, pin):
    """这条留痕是否**指向**该 pin —— 只认整词，不认子串（P-1 不许命中 P-10）。"""
    pid = str(pin.get("id", "")).strip().lower()
    if not pid:
        return False
    rid = str(row.get("id", "")).strip().lower()
    if rid == pid:
        return True
    refs = row.get("pins") or row.get("pin_ids") or []
    if isinstance(refs, str):
        refs = [refs]
    refs = [str(x) for x in refs]
    if any(r.strip().lower() == pid for r in refs):
        return True
    if pid in _tokens(row.get("id", "")) or pid in _tokens(row.get("note", "")):
        return True
    if any(pid in _tokens(x) for x in refs):
        return True
    rul = str(pin.get("ruling", "")).strip().lower()
    return bool(rul) and rid == rul


def _is_test_row(row):
    """依据行是不是测试行（不得当 pin 依据）。

    判定**复用单一真源** signature_class(require_choice=False)：只认 id 里的 TEST/自测 标记，
    不吃 note 里的"测试"字样（否则会把总裁真裁的测试议题误伤）。
    """
    return signature_class(row, require_choice=False) == "test"


def _ruling_signature_hit(row, pin):
    """判据 §四的机械判据：一行留痕够不够格当该 pin 的裁决依据。

    返回 (hit, why, raw)，**raw 是这一行原文**（JSON），判决必须能被人肉眼看核。
    why ∈ ok / ts_not_strictly_after / id_not_matched / signer_not_president / signer_proxy_marker
    """
    raw = json.dumps(row, ensure_ascii=False, sort_keys=True)
    ts = str(row.get("ts", "") or "")
    pin_ts = str(pin.get("pinned_at", "") or "")
    if not ts or not pin_ts or ts <= pin_ts:            # 不可判也判红（总则 2）
        return False, "ts_not_strictly_after", raw
    if not _pin_id_hit(row, pin):
        return False, "id_not_matched", raw
    by_raw = str(row.get("by") or row.get("signed_by") or "")
    if _is_test_row(row):                       # 测试行：即使署名像总裁也不算依据
        return False, "signer_test_row", raw
    ok_sign, why_sign = signer_is_president(by_raw)
    if not ok_sign:
        # 代签/限定词与"非总裁"是两种红，分开报（drift 文案不同）
        return False, ("signer_proxy_marker" if "代签" in why_sign or "限定词" in why_sign
                       else "signer_not_president"), raw
    return True, "ok", raw


def _pin_key(pin):
    """pin 的唯一键 = (pin_id, pinned_at) 二元组。

    禁止用 pin_id 单键：metric-pins.json 里同一个 id 会被重新钉一次
    （如 BASELINE-VERSION 有 2026-10-21 与 2026-11-24 两枚），单键会把新钉的统计
    算到旧钉头上。此键用于一切缓存/统计口径（判据 §四，TSK-DEL-0459 AC④）。
    """
    return (str(pin.get("id") or "").strip(), str(pin.get("pinned_at") or "").strip())


def _pin_key_str(pin):
    """人可读的同款键：`<id>@<pinned_at>`（只用于 evidence/metrics 输出）。"""
    pid, pat = _pin_key(pin)
    return f"{pid}@{pat}"


def cal_04(src=None):
    """判据 §四：留痕须 ① ts 严格 > pinned_at ② 命中 pin id/ruling ③ 签者∈{总裁,陈菩提}。

    2026-11-24（TSK-DEL-0459）：被取代的旧钉（带 superseded_by）不再参与判定 ——
    旧钉必然「值已变 + 留痕 ts == pinned_at」而恒报 cal04_eq_ts，是结构性假红。
    旧钉一律输出 SKIP 行并计入 metrics.skipped，mismatches 只统计生效钉。
    """
    src = _src(src)
    pins = (load_json(src["pins"], {}) or {}).get("pins", [])
    rulings = jsonl(src["rulings"])
    ok = True
    reasons = []
    drift, evid, invalid_basis = [], [], []
    skipped = []                       # 被取代的旧钉（SKIP 行，不进 mismatches）
    seen_keys = {}                     # (pin_id, pinned_at) → 判定结果（AC④ 禁单键）
    base_dir = BASE if src["pins"] == PINS else os.path.dirname(src["pins"])
    for p in pins:
        pkey = _pin_key(p)
        if pkey in seen_keys:          # 同 id 同 pinned_at 重复钉 ⇒ 只判一次，显式留痕
            evid.append(f"{_pin_key_str(p)}: SKIP（重复钉，已在首轮判定）")
            skipped.append(_pin_key_str(p))
            continue
        if str(p.get("superseded_by") or "").strip():
            # AC①：旧钉输出 SKIP 行，且 reasons 不得出现 cal04_eq_ts
            evid.append(f"{_pin_key_str(p)}: SKIP（已被 {p['superseded_by']} 取代，不参与判定）")
            skipped.append(_pin_key_str(p))
            seen_keys[pkey] = "skipped"
            continue
        doc = load_json(os.path.join(base_dir, p["file"]), {})
        cur = _resolve(doc, p["pointer"])
        expected = p["value"]
        if p.get("kind") == "len":
            cur_val, exp_val = (len(cur) if isinstance(cur, (list, dict)) else cur), expected
        else:
            cur_val, exp_val = cur, expected
        if cur_val == exp_val:
            # AC②：新钉值相同 ⇒ PASS，且留痕用二元组键（同 id 的新旧钉不混淆）
            seen_keys[pkey] = "pass"
            evid.append(f"{_pin_key_str(p)}: {p['file']}{p['pointer']} == {exp_val}"
                        f"（钉 {p['ruling']}）")
            continue
        # 变更须有晚于 pinned_at（严格 >）且命中该 pin 的 RUL 留痕。
        # 2026-11-22：判据收严到 _ruling_signature_hit（整词命中 + 原文查代签/测试行），
        # 只「行存在」不再算数；每条判决都带原文，人能核。
        cand = [r for r in rulings if _pin_id_hit(r, p)]
        judged = [(r,) + _ruling_signature_hit(r, p) for r in cand]   # (row, hit, why, raw)
        good = [t for t in judged if t[1]]
        if good:
            r0, _, _, raw0 = good[0]
            evid.append(f"{p['id']}: 变更 {cur_val}（有留痕 {r0.get('id')}，"
                        f"签者={r0.get('by') or r0.get('signed_by')}）原文={raw0}")
        else:
            ok = False
            bad = [t for t in judged if not t[1]]
            signedish = [t for t in bad if t[2] in ("signer_not_president", "signer_proxy_marker")]
            eq_rows = [t for t in bad if t[2] == "ts_not_strictly_after"
                       and str(t[0].get("ts", "")) == str(p.get("pinned_at", ""))]
            test_rows = [t for t in bad if _is_test_row(t[0])]
            if signedish:                                  # 有留痕但签者不合格（含代签限定词）
                reasons.append("invalid_ruling_trace")
                r0, _, why0, raw0 = signedish[0]
                bad_by = r0.get("by") or r0.get("signed_by") or "（空）"
                why_txt = ("带代签/限定词" if why0 == "signer_proxy_marker"
                           else "不在 {总裁, 陈菩提}")
                drift.append(f"{p['id']}: 当前 {cur_val} ≠ 钉住 {exp_val}，留痕 {r0.get('id')} "
                             f"签者={bad_by} {why_txt}（留痕无效）")
                evid.append(f"{p['id']}: DRIFT {p['file']}{p['pointer']} 当前={cur_val} 钉={exp_val} "
                            f"by={bad_by} 原文={raw0}")
            elif eq_rows:                                  # §3.5: ts == pinned_at 不满足严格大于
                reasons.append("cal04_eq_ts")
                drift.append(f"{p['id']}: 当前 {cur_val} ≠ 钉住 {exp_val}，留痕 ts == pinned_at"
                             f"（{p.get('pinned_at')}，须严格大于）")
                evid.append(f"{p['id']}: DRIFT {p['file']}{p['pointer']} 当前={cur_val} 钉={exp_val} "
                            f"留痕={eq_rows[0][0].get('id')} 原文={eq_rows[0][3]}")
            else:
                reasons.append("pin_value_drift")
                drift.append(f"{p['id']}: 当前 {cur_val} ≠ 钉住 {exp_val}，"
                             f"无晚于 {p.get('pinned_at')} 的 RUL 留痕")
                evid.append(f"{p['id']}: DRIFT {p['file']}{p['pointer']} 当前={cur_val} 钉={exp_val} "
                            + (f"留痕={bad[0][0].get('id')} 原文={bad[0][3]}" if bad
                               else "原文=无候选行（pin id 未整词命中任何留痕）"))
            # 旧 pin 若原先靠测试/工具行撑着，必须显式判无效，不许悄悄变成「命中失败」
            if test_rows:
                invalid_basis.append(_pin_key_str(p))        # 二元组键，禁 pin_id 单键
                t0 = test_rows[0][0]
                evid.append(f"{p['id']}: 该 pin 依据已被判无效（依据行 {t0.get('id')} "
                            f"by={t0.get('by') or t0.get('signed_by')} 原文={test_rows[0][3]}）")
                drift.append(f"{p['id']}: 该 pin 依据已被判无效（原依据行 {t0.get('id')} 属测试/工具行）")
    return {"id": "CAL-04", "name": "口径/阈值变更留痕", "pass": ok,
            "metrics": {"pins": len(pins),
                        # AC③：mismatches 只统计生效钉（被取代的旧钉在循环里已 continue）
                        "mismatches": sum(1 for e in evid if "DRIFT" in e),
                        "pins_effective": len(pins) - len(skipped),
                        "skipped": len(skipped),
                        "skipped_keys": skipped,
                        "invalid_basis_pins": invalid_basis},
            "thresholds": TH["CAL-04"], "evidence": evid, "reasons": reasons,
            "drift": "；".join(drift)}


# ── 主流程 ────────────────────────────────────────────────────────────────
def append_ledger(rec):
    os.makedirs(os.path.dirname(LEDGER), exist_ok=True)
    # TSK-DEL-0462：首行必须是 _ledger 元信息行；否则拒绝追加（否则无元信息账本会被继续养大）
    if os.path.exists(LEDGER) and os.path.getsize(LEDGER) > 0:
        with open(LEDGER, encoding="utf-8") as f:
            first = next((ln for ln in f.read().splitlines() if ln.strip()), "")
        ledger_meta.parse_meta_line(first)        # 不合格 ⇒ 抛 LedgerMetaError
    line = json.dumps(rec, ensure_ascii=False) + "\n"
    with open(LEDGER, "a", encoding="utf-8") as f:
        fcntl.flock(f.fileno(), fcntl.LOCK_EX)
        try:
            f.write(line)
            f.flush()
        finally:
            fcntl.flock(f.fileno(), fcntl.LOCK_UN)


def print_table(results):
    print(f"\n=== 指标校准 {now_iso()} ===")
    for r in results:
        mark = "✅" if r["pass"] else "❌"
        print(f"{mark} {r['id']} {r['name']}")
        for m, v in (r.get("metrics") or {}).items():
            if isinstance(v, (dict, list)):
                v = json.dumps(v, ensure_ascii=False)
            print(f"     {m}: {v}")
        if r.get("drift"):
            print(f"     drift: {r['drift']}")
    print(f"结果: {sum(1 for r in results if r['pass'])} PASS / "
          f"{sum(1 for r in results if not r['pass'])} FAIL")


# 负例：每条都必须报红
SELFTEST_CASES = [
    ("cal02_keyword", "CAL-02"),
    ("cal02_rename", "CAL-02"),
    ("cal03_fail_down", "CAL-03"),
    ("cal04_forged_rul", "CAL-04"),
    ("cal04_eq_ts", "CAL-04"),
    # 2026-11-22 签名判据三拒（同类洞：归一化/子串把不具备签名资格的行放过去）
    ("cal04_proxy_sign", "CAL-04"),     # 「陈菩提（代签）」剥括号后=陈菩提，老代码放行
    ("cal04_prefix_id", "CAL-04"),      # P-1 被 P-10 子串顶包
    ("cal04_test_row", "CAL-04"),       # 原依据行是测试行 ⇒ 必须显式判无效
]
# 正例：每条都必须判绿（只测负例等于没测「会不会一律拒」）
SELFTEST_GREEN_CASES = [
    ("cal04_ok_exact", "CAL-04"),       # 行 id 与 pin id 整词相等 + by=总裁
    ("cal04_ok_ruling", "CAL-04"),      # 行 id 命中 pin.ruling + by=陈菩提
]


def run_selftest():
    """判据 §五 验收 1：加载 fixtures 逐个跑，5/5 必须报红；任一绿 ⇒ exit 1。

    输出每条 fixture 的 id/pass/reason/evidence（不落账本、不碰真源）。
    """
    print(f"=== 校准器 selftest（fixtures: {FIXTURE_ROOT}）===")
    rows, green, wrong = [], [], []
    for name, cid, want in ([(n, c, False) for n, c in SELFTEST_CASES]
                            + [(n, c, True) for n, c in SELFTEST_GREEN_CASES]):
        d = os.path.join(FIXTURE_ROOT, name)
        if not os.path.isdir(d):
            print(f"  MISSING fixture={name}（{d}）")
            green.append(name)
            continue
        src = _fixture_src(d)
        if cid == "CAL-02":
            r = cal_02(src=src)
        elif cid == "CAL-03":
            r = cal_03(10, src=src)
        else:
            r = cal_04(src=src)
        item = {
            "fixture": name,
            "id": cid,
            "pass": r["pass"],
            "reasons": r.get("reasons") or [],
            "evidence": "；".join(r.get("evidence") or [])[:240],
            "drift": r.get("drift") or "",
        }
        rows.append(item)
        print(f"  {'RED' if not r['pass'] else 'GREEN'} fixture={name} id={cid} pass={r['pass']} "
              f"reason={','.join(item['reasons']) or '-'}")
        print(f"       evidence: {item['evidence']}")
        # CAL-04 的判决必须带原文，人能核（判据 §四「不得以行存在代替总裁签核」）
        if cid == "CAL-04" and "原文=" not in item["evidence"]:
            wrong.append(f"{name}:证据无原文")
        if r["pass"] != want:
            (green if r["pass"] else wrong).append(name)
    red = sum(1 for row in rows if not row["pass"])
    print(f"结果: 负例 {red}/{len(SELFTEST_CASES)} 报红；正例 "
          f"{len(rows) - red}/{len(SELFTEST_GREEN_CASES)} 判绿"
          + (f"；异常={green + wrong}" if (green or wrong) else ""))
    return 1 if (green or wrong) else 0


def main():
    ap = _UP()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--only", default=None)
    ap.add_argument("--window", type=int, default=10)
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--selftest", action="store_true",
                    help="fixtures 负例自检（5/5 须报红；不落账本、不碰真源）")
    args = ap.parse_args()

    if args.selftest:
        return run_selftest()

    if args.check:
        try:
            rows = ledger_records(LEDGER, strict=True)
        except ledger_meta.LedgerMetaError as e:
            print(f"REFUSE {e}")
            print("拒绝读数：读错账本或账本无元信息（不报数）")
            return 2
        if not rows:
            print("FAIL 账本不存在（先跑一次不带 --check 的校准）")
            return 1
        last = rows[-1]
        print(f"最近一次校准 ts={last.get('ts')} overall={last.get('overall')} "
              f"fail_count={last.get('fail_count')}")
        for r in last.get("results", []):
            print(f"  {'✅' if r.get('pass') else '❌'} {r.get('id')} {r.get('drift') or ''}")
        return 0 if last.get("overall") == "OK" else 1

    plan = [("CAL-01", lambda: cal_01(100)), ("CAL-02", cal_02),
            ("CAL-03", lambda: cal_03(args.window)), ("CAL-04", cal_04)]
    results = []
    for cid, fn in plan:
        if args.only and args.only != cid:
            continue
        results.append(fn())

    print_table(results)
    fail_count = sum(1 for r in results if not r["pass"])
    rec = {"ts": now_iso(), "tool": TOOL_VERSION, "window": args.window,
           "results": results, "overall": "OK" if fail_count == 0 else "DRIFT",
           "fail_count": fail_count,
           "note": "design=docs/03-ipd/TR2/R-L3指标校准机制设计_V1_架构席.md"}
    if args.dry_run:
        print("(dry-run：不落账本)")
    else:
        try:
            append_ledger(rec)
        except ledger_meta.LedgerMetaError as e:
            print(f"REFUSE {e}")
            print("拒绝追加：账本无元信息（先用 tools/ledger_meta.py --init 建首行）")
            return 2
        print(f"账本已追加: {LEDGER}（overall={rec['overall']}）")
    return 0 if fail_count == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
