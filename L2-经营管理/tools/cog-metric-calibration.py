#!/usr/bin/env python3
"""cog-metric-calibration.py — COG 指标防腐校准（WO-VER-COG-VERIFY-20261030 · L4 举证）。

审计退回建议 R-L3（陈克劳 · 2026-10-22 退回验证建议书 §L3/§4）：
  建指标校准机制——定期交叉核对真功能指标覆盖、记录口径/阈值变更、
  功能指标与流程指标同动，并纳入基线门。

本工具 = 该机制的「可复跑执行体」（开发席建机制，不代审计席判定）。

检查项（逐项 PASS/GAP，GAP 如实落证据，不刷绿）：
  C1 功能指标覆盖     验收门是否含**真实执行**用例（跑 harness / 真实唤起），而非仅谓词计数
  C2 功能-流程配对    每个「仅流程指标」用例（claims 计数）是否有对应真功能指标兜底
  C3 古德哈特信号     改进项是否==验收指标（自证结构）；改进是否已入主分支（时间锚）
  C4 口径变更留痕     指标口径/阈值变更是否有 append-only 日志（首跑初始化基线）
  C5 同动核对         基线门 gate_criteria 是否含真功能指标（非纯流程指标）

输出：reports/cog-metric-calibration.json（复跑证据）
      reports/cog-metric-calibration-log.jsonl（append-only 口径变更留痕）
退出码：0=无 GAP；1=有 GAP（供门禁挂接，GAP 如实上报，不刷绿）。

纪律：只读现状 + 追加留痕；不改判定逻辑、不代他席署名、不碰他席 WIP。
"""
import json
import hashlib
import re
from datetime import datetime
from pathlib import Path

BASE = Path("/home/cx/dptest")
ACCEPT = BASE / "tools" / "cog-acceptance.py"
BASELINE = BASE / "reports" / "baseline.json"
RETRO = BASE / "reports" / "VP-pilot-COG-retro-iter1.md"
M1 = BASE / "reports" / "wo" / "WO-AUDIT-05-runs" / "M1-ab-extraction.json"
LOG = BASE / "reports" / "cog-metric-calibration-log.jsonl"
OUT = BASE / "reports" / "cog-metric-calibration.json"


def sha16(p: Path) -> str:
    try:
        return hashlib.sha256(p.read_bytes()).hexdigest()[:16]
    except Exception:
        return "unreadable"


def read_text(p: Path) -> str:
    try:
        return p.read_text(encoding="utf-8")
    except Exception:
        return ""


def c1_functional_coverage() -> dict:
    """验收门是否含真实执行用例（harness / 真实唤起），而非仅谓词计数。"""
    src = read_text(ACCEPT)
    real_exec = {
        "case_req2_cross_session": bool(re.search(r"case_req2_cross_session", src)),
        "case_req5_long_context": bool(re.search(r"case_req5_long_context", src)),
        "case_rcog02_golden": bool(re.search(r"case_rcog02_golden", src)),
    }
    harness_refs = {
        "run-req2-req5.mjs": ("run-req2-req5.mjs" in src),
        "run-golden-tr3.mjs": ("run-golden-tr3.mjs" in src),
        "_EmbedLoad(稳态并发)": ("_EmbedLoad" in src),
    }
    n_real = sum(real_exec.values())
    ok = n_real >= 3 and all(harness_refs.values())
    return {
        "check": "C1 功能指标覆盖（验收门含真实执行用例）",
        "result": "PASS" if ok else "GAP",
        "evidence": {
            "real_exec_cases": real_exec,
            "harness_refs": harness_refs,
            "note": "真实执行用例=REQ-2/REQ-5/R-COG-02（跑 node harness / 稳态并发），"
                    "非仅 claims.jsonl 谓词计数",
        },
    }


def c2_functional_process_pairing() -> dict:
    """每个「仅流程指标」用例（claims 计数）是否有对应真功能指标兜底。"""
    src = read_text(ACCEPT)
    # 流程指标用例：判据仅数 claims.jsonl 行（无真实执行兜底）
    process_only = {
        "case_b_env_probe(环境事实计数)": bool(
            re.search(r'def case_b_env_probe', src) and
            re.search(r'"predicate": "port"', src)),
        "case_c_rule_lattice(规则落格计数)": bool(
            re.search(r'def case_c_rule_lattice', src) and
            re.search(r'"predicate": "rule"', src)),
    }
    # 对应的真功能兜底：REQ-2/REQ-5/R-COG-02 是「跨会话/长上下文/golden」，
    # 但「规则级定案唤起」(case A/C) 的真功能兜底 = 真实规则知识唤起，当前 case A
    # 仅判「prompt 含定案」(回显代理)，非真实规则知识唤起 → 规则维度无真功能兜底。
    rule_functional_fallback = bool(re.search(r"case_req2|case_req5|case_rcog02", src))
    # 规则级定案(规则维度)的真功能兜底 = 需真实规则知识唤起用例；当前缺失
    rule_recall_real = bool(re.search(r"规则.*真实唤起|rule.*real_exec|规则知识唤起.*harness", src))
    ok = rule_recall_real  # 规则维度有真功能兜底才算 PASS
    return {
        "check": "C2 功能-流程配对（流程指标用例有真功能兜底）",
        "result": "PASS" if ok else "GAP",
        "evidence": {
            "process_only_cases": process_only,
            "general_functional_fallback_exists": rule_functional_fallback,
            "rule_dimension_real_fallback_exists": rule_recall_real,
            "note": "REQ-2/REQ-5/R-COG-02 兜底了「跨会话/长上下文」维度；但「规则级定案唤起」"
                    "(A/C) 的真功能兜底(真实规则知识唤起)当前缺失——case A 仅判 prompt 含定案"
                    "(任务文本回显代理)，非真实规则知识唤起 ⇒ 规则维度仍为流程指标自证",
        },
    }


def c3_goodhart_signal() -> dict:
    """改进项==验收指标(自证结构)？改进是否已入主分支(时间锚)？"""
    retro = read_text(RETRO)
    m1 = read_text(M1)
    # 自证结构：改进项=extract_claims rule 抽取，验收指标=rule claim 计数
    improvement_is_rule_extraction = bool(
        re.search(r"extract_claims.*rule|扩展正则.*规则|rule 抽取", retro) or
        re.search(r"rule 抽取改进", m1))
    acceptance_is_rule_count = bool(
        re.search(r"用例 C PASS\(rule claim>0\)|rule_claims", retro + m1))
    self_proving = improvement_is_rule_extraction and acceptance_is_rule_count
    # 时间锚：改进是否已入主分支（HEAD 含 rule 抽取改进）
    import subprocess
    try:
        head_mem = subprocess.run(
            ["git", "show", "HEAD:tools/memory-audit.py"],
            capture_output=True, text=True, timeout=20).stdout
        improvement_in_head = bool(re.search(r'"predicate":\s*"rule"|predicate.*rule|规则.*requires', head_mem))
    except Exception:
        improvement_in_head = False
    ok = (not self_proving) and improvement_in_head
    return {
        "check": "C3 古德哈特信号（改进==验收指标 / 改进入主分支）",
        "result": "PASS" if ok else "GAP",
        "evidence": {
            "improvement_is_rule_extraction": improvement_is_rule_extraction,
            "acceptance_is_rule_count": acceptance_is_rule_count,
            "self_proving_structure(改进==验收指标)": self_proving,
            "improvement_in_HEAD(时间锚)": improvement_in_head,
            "note": "改进项(extract_claims rule 抽取)==验收指标(rule claim 计数)，且两者同席定义"
                    "(VP) ⇒ 古德哈特自证结构成立；且改进仅存于孤儿 commit 2d02bde（不在 HEAD）"
                    "⇒ 无时间锚 ⇒ L3 因果当前不可证（审计 R-L2 判据 3 不满足）",
        },
    }


def c4_threshold_change_log() -> dict:
    """指标口径/阈值变更是否有 append-only 日志（首跑初始化基线）。"""
    first_run = not LOG.exists()
    if first_run:
        # 初始化基线留痕（append-only 首条）
        entry = {
            "ts": datetime.now().isoformat(),
            "event": "baseline_initialized",
            "baseline_version": _baseline_version(),
            "gate_criteria": _gate_criteria(),
            "note": "cog-metric-calibration 首跑初始化口径基线（append-only 留痕起点）",
            "by": "chenzhengfei(开发席·建机制，不代审计席判定)",
        }
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    # 校验日志为有效 JSONL 且含 ≥1 条
    lines = [l for l in read_text(LOG).splitlines() if l.strip()]
    valid = True
    for l in lines:
        try:
            json.loads(l)
        except Exception:
            valid = False
            break
    ok = valid and len(lines) >= 1
    return {
        "check": "C4 口径变更留痕（append-only 日志）",
        "result": "PASS" if ok else "GAP",
        "evidence": {
            "log_path": str(LOG),
            "log_sha16": sha16(LOG),
            "first_run_initialized": first_run,
            "entries": len(lines),
            "valid_jsonl": valid,
            "note": "首跑初始化基线；后续口径/阈值变更须 append 一条（不覆盖历史）",
        },
    }


def c5_co_movement() -> dict:
    """基线门 gate_criteria 是否含真功能指标（非纯流程指标）。"""
    try:
        d = json.loads(read_text(BASELINE))
        gc = d.get("gate_criteria", [])
    except Exception:
        gc = []
    # 真功能指标关键词（跨会话/长上下文/golden/真实唤起/5/5）
    func_kw = re.compile(r"跨会话|长上下文|golden|真实唤起|5/5|R-COG-02|REQ-2|REQ-5")
    has_functional = any(func_kw.search(g) for g in gc)
    # 流程指标关键词（fail 数/FAIL→PASS/attributed_to）
    process_kw = re.compile(r"fail 数|FAIL→PASS|attributed_to|root_cause")
    has_process = any(process_kw.search(g) for g in gc)
    ok = has_functional and has_process
    return {
        "check": "C5 同动核对（基线门含真功能指标，非纯流程）",
        "result": "PASS" if ok else "GAP",
        "evidence": {
            "gate_criteria": gc,
            "has_functional_metric": has_functional,
            "has_process_metric": has_process,
            "note": "当前 gate_criteria 三条均为流程指标（fail 数下降/FAIL→PASS/attributed_to），"
                    "零真功能指标 ⇒ 功能指标与流程指标未同动 ⇒ L4 缺口（审计 §L3 原话："
                    "三条 gate_criteria 全是流程指标，一条产品效果指标都没有）",
        },
    }


def _baseline_version() -> str:
    try:
        return json.loads(read_text(BASELINE)).get("baseline_version", "unknown")
    except Exception:
        return "unknown"


def _gate_criteria():
    try:
        return json.loads(read_text(BASELINE)).get("gate_criteria", [])
    except Exception:
        return []


def main():
    import _cli
    _cli.parse_args(prog="tools/cog-metric-calibration.py",
                    description="cog-metric-calibration.py — COG 指标防腐校准（WO-VER-COG-VERIFY-202")
    checks = [
        c1_functional_coverage(),
        c2_functional_process_pairing(),
        c3_goodhart_signal(),
        c4_threshold_change_log(),
        c5_co_movement(),
    ]
    gaps = [c for c in checks if c["result"] == "GAP"]
    rec = {
        "ts": datetime.now().isoformat(),
        "wo": "WO-VER-COG-VERIFY-20261030",
        "layer": "L4 指标防腐（校准机制）",
        "baseline_version": _baseline_version(),
        "acceptance_sha16": sha16(ACCEPT),
        "checks": checks,
        "pass": sum(1 for c in checks if c["result"] == "PASS"),
        "gap": len(gaps),
        "by": "chenzhengfei(开发席·建校准机制，举证责任在项目组)",
    }
    OUT.write_text(json.dumps(rec, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"=== COG 指标防腐校准 {rec['baseline_version']} ===")
    for c in checks:
        print(f"  {c['check']}: {c['result']}")
    print(f"结果: PASS {rec['pass']} | GAP {rec['gap']}")
    print(f"证据: {OUT}")
    return 1 if gaps else 0


if __name__ == "__main__":
    import sys
    sys.exit(main())
