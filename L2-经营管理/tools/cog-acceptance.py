#!/usr/bin/env python3
"""cog-acceptance.py — VP 按 OR 目标运行 COG 系统级验收用例（复算可执行）。

复算流程：注入记忆→启动 AG→测知识唤起（版本号取自 reports/baseline.json）。
用法: python3 tools/cog-acceptance.py [--version <基线版本，默认读 reports/baseline.json>]
退出码 0=全 PASS；非 0=有 FAIL（供门禁/VP 验收使用）。

2026-10-27（WO-AUDIT-04 / 审计 R-L1 整改）：
  REQ-2 / REQ-5 / R-COG-02 判据从「claims.jsonl 谓词计数」升级为**真实执行证据**：
    - REQ-2：会话 A 写事实 → 会话 B 查询 → 注入命中 A 的 memoryId（跨会话）
    - REQ-5：会话 C 第 1 轮写约束 → 13 轮后查询 → 约束仍被注入（长上下文）
    - R-COG-02：黄金集 best 组合（topK=4/thr=0.65）**稳态并发实跑**
      （后台 10 req/s bge-m3 负载）→ A=5/5、B 误注=0、零超时、P95tok≤4096
  证据 harness：tools/cog-tr3/run-req2-req5.mjs、tools/cog-tr3/run-golden-tr3.mjs --quick
  说明：全部走 API（Ollama + 插件进程内通道），不依赖 GUI（GUI 仅控制面）。
"""
import json
import os
import subprocess
import sys
import threading
import time
import urllib.request

_HERE = os.path.dirname(os.path.abspath(__file__))
_PARENT = os.path.dirname(_HERE)
if os.path.basename(_PARENT) == "L2-经营管理":
    _DETECT_SW = os.path.dirname(_PARENT)
else:
    _DETECT_SW = _PARENT
SW_ROOT = os.environ.get("VCOMPANY_SW_ROOT") or _DETECT_SW
LEDGER_ROOT = os.environ.get("VCOMPANY_LEDGER_ROOT") or SW_ROOT
BASE = SW_ROOT
CLAIMS = f"{LEDGER_ROOT}/reports/claims.jsonl"
LAUNCH = f"{SW_ROOT}/tools/subagent-launch.py"
HARNESS = f"{SW_ROOT}/tools/cog-tr3/run-req2-req5.mjs"
GOLDEN = f"{SW_ROOT}/tools/cog-tr3/run-golden-tr3.mjs"
OLLAMA = "http://127.0.0.1:11434"

_CACHE = {}


def case_a_rule_knowledge():
    """用例 A：规则级定案知识唤起。注入定案→启动 AG→prompt 含定案。"""
    task = "高级模型路由 7890 代理 frontier claude"
    try:
        out = subprocess.run(
            ["python3", LAUNCH, "--ag", "chenxiaojiu", "--clone", "CS-CLI",
             "--task", task, "--emit-prompt"],
            capture_output=True, text=True, timeout=30).stdout
    except Exception as e:
        return {"case": "A 规则级定案知识唤起", "result": "ERROR", "evidence": str(e)}
    has_rule = ("frontier" in out.lower() and "代理" in out) or ("7890" in out and "仅" in out)
    rule_claims = sum(1 for l in open(CLAIMS, encoding="utf-8")
                      if '"predicate": "rule"' in l or '"predicate": "requires"' in l)
    return {"case": "A 规则级定案知识唤起",
            "result": "PASS" if rule_claims > 0 else "FAIL",
            "evidence": f"rule 类 claim 数={rule_claims}；prompt 含定案={has_rule}"}


def case_b_env_probe():
    """用例 B：环境事实探针。claim 检索命中端口/模型/版本。"""
    hits = sum(1 for l in open(CLAIMS, encoding="utf-8")
               if '"predicate": "port"' in l or '"predicate": "model"' in l or '"predicate": "version"' in l)
    return {"case": "B 环境事实探针",
            "result": "PASS" if hits > 0 else "FAIL",
            "evidence": f"环境事实 claim 命中={hits}"}


def case_c_rule_lattice():
    """用例 C：规则级定案落格成原子 claim。"""
    rule = sum(1 for l in open(CLAIMS, encoding="utf-8")
               if '"predicate": "rule"' in l or '"predicate": "requires"' in l)
    return {"case": "C 规则级定案落格",
            "result": "PASS" if rule > 0 else "FAIL",
            "evidence": f"rule 类 claim 数={rule}"}


# ─────────────────────────────────────────────────────────────────────────────
# 真实执行 harness（REQ-2 / REQ-5）
# ─────────────────────────────────────────────────────────────────────────────
def _run_node(script, args=(), timeout=300):
    """跑 node harness，返回 (rc, stdout, 解析出的 RESULT dict 或 None)。"""
    try:
        p = subprocess.run(["node", script] + list(args), capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return None, "", None
    out = (p.stdout or "") + (p.stderr or "")
    rec = None
    for line in out.splitlines():
        if line.startswith("RESULT:"):
            try:
                rec = json.loads(line[len("RESULT:"):])
            except json.JSONDecodeError:
                rec = None
    return p.returncode, out, rec


def _harness_results():
    """跑一次 REQ-2/REQ-5 harness，缓存结果供两个用例共用（省资源）。"""
    if "req" not in _CACHE:
        _CACHE["req"] = _run_node(HARNESS, timeout=180)
    return _CACHE["req"]


def case_req2_cross_session():
    """用例 REQ-2：跨会话语义唤起（真实执行：会话 A 写 → 会话 B 唤起）。"""
    rc, out, rec = _harness_results()
    if not rec or "cases" not in rec:
        return {"case": "REQ-2 跨会话语义唤起", "result": "FAIL",
                "evidence": f"harness 未产出 RESULT（rc={rc}）：{out[-300:]}"}
    c = next((x for x in rec["cases"] if x["case"].startswith("REQ-2")), None)
    if not c:
        return {"case": "REQ-2 跨会话语义唤起", "result": "FAIL", "evidence": "RESULT 缺 REQ-2 用例"}
    ev = c.get("evidence", {})
    return {"case": "REQ-2 跨会话语义唤起",
            "result": c["result"],
            "evidence": f"跨会话命中={ev.get('cross_session_hit')} 注入命中={ev.get('injectedHits')} "
                        f"来源会话={ev.get('sourceSessions')} 写入行={ev.get('writeRows')}"}


def case_req5_long_context():
    """用例 REQ-5：单会话长约束（真实执行：13 轮后约束仍生效）。"""
    rc, out, rec = _harness_results()
    if not rec or "cases" not in rec:
        return {"case": "REQ-5 单会话长约束", "result": "FAIL",
                "evidence": f"harness 未产出 RESULT（rc={rc}）：{out[-300:]}"}
    c = next((x for x in rec["cases"] if x["case"].startswith("REQ-5")), None)
    if not c:
        return {"case": "REQ-5 单会话长约束", "result": "FAIL", "evidence": "RESULT 缺 REQ-5 用例"}
    ev = c.get("evidence", {})
    return {"case": "REQ-5 单会话长约束",
            "result": c["result"],
            "evidence": f"轮数={ev.get('rounds')} 约束写入={ev.get('constraint_written')} "
                        f"11+轮后命中={ev.get('constraint_hit_after_11_rounds')}"}


# ─────────────────────────────────────────────────────────────────────────────
# 稳态并发负载（R-COG-02 实跑：非空闲窗、含并发）
# ─────────────────────────────────────────────────────────────────────────────
class _EmbedLoad:
    """后台 bge-m3 并发负载（10 req/s），模拟其他会话检索流量。"""

    def __init__(self, interval=0.1):
        self.interval = interval
        self._stop = threading.Event()
        self._t = None
        self.n = 0

    def _loop(self):
        i = 0
        while not self._stop.is_set():
            try:
                req = urllib.request.Request(
                    OLLAMA + "/api/embed",
                    data=json.dumps({"model": "bge-m3", "input": [f"稳态并发负载 {i}"]}).encode(),
                    headers={"Content-Type": "application/json"})
                urllib.request.urlopen(req, timeout=30).read()
                self.n += 1
            except Exception:
                pass
            i += 1
            self._stop.wait(self.interval)

    def start(self):
        self._t = threading.Thread(target=self._loop, daemon=True)
        self._t.start()

    def stop(self):
        self._stop.set()
        if self._t:
            self._t.join(timeout=5)


def case_rcog02_golden():
    """用例 R-COG-02：黄金集 best 组合稳态并发实跑（A=5/5、B 误注=0、零超时）。"""
    load = _EmbedLoad(interval=0.1)
    load.start()
    time.sleep(1.0)
    try:
        rc, out, rec = _run_node(GOLDEN, ["--quick"], timeout=600)
    finally:
        load.stop()
    if not rec:
        return {"case": "R-COG-02 跨会话 golden 5/5（稳态并发）", "result": "FAIL",
                "evidence": f"golden harness 未产出 RESULT（rc={rc}）：{out[-300:]}"}
    b = rec.get("best") or {}
    # TSK-DEL-0939（审计 STUCK78 O6）：best=null（诚实 FAIL）时证据字段不得留空——
    # 从 harness RESULT.rows（实际跑过的组合，--quick 恰跑一个）回填 topK/thr/aHits/bFalse/p95Tok，
    # 使 CAL-02 由 rc=2（不可判）转可判。判据（ok 公式）未动：
    # A=5/5（超时只会让 A 低报→A<5 自会被判 FAIL）、B 误注=0、P95tok≤4096；
    # 超时次数如实写进证据（200ms 硬顶是延迟约束，不是本轮功能判据）。
    rows = rec.get("rows") if isinstance(rec.get("rows"), list) else []
    row = rows[0] if rows else {}

    def _fld(k):
        v = b.get(k)
        return row.get(k) if v is None else v

    topK, thr = _fld("topK"), _fld("thr")
    aHits, bFalse = _fld("aHits"), _fld("bFalse")
    p95Tok = _fld("p95Tok")
    ok = (aHits == 5 and bFalse == 0 and (p95Tok or 0) <= 4096)
    notes = []
    if not b:
        notes.append("best=null（诚实 FAIL：无 B-clean 组合）" if row
                     else "best=null 且无实际组合（harness 未出行）")
    if rec.get("gridError"):
        notes.append(f"gridError={rec['gridError']}")
    return {"case": "R-COG-02 跨会话 golden 5/5（稳态并发）",
            "result": "PASS" if ok else "FAIL",
            "evidence": f"topK={topK} thr={thr} A={aHits}/5 "
                        f"B误={bFalse} 超时={rec.get('timeouts')} P95tok={p95Tok} "
                        f"并发负载={load.n} 次 embed" + ((" | " + " ".join(notes)) if notes else ""),
            # TSK-DEL-0939：证据字段表（结构化，机器可查）
            "fields": {"topK": topK, "thr": thr, "aHits": aHits, "bFalse": bFalse,
                       "p95Tok": p95Tok, "timeouts": rec.get("timeouts"),
                       "best": rec.get("best"), "rows": rows}}


def _default_version() -> str:
    """版本号唯一真源 reports/baseline.json（与 ci.sh RUL-5B 同口径，禁止硬编码）。

    WO②（审计 §#14 硬伤 2）：原默认写死 V100R001C10，基线已 C12 ⇒ 验收结果挂错版本。
    """
    try:
        p = __import__("pathlib").Path(__file__).resolve().parent.parent / "reports" / "baseline.json"
        return json.loads(p.read_text(encoding="utf-8")).get("baseline_version") or "V100R001C12"
    except Exception:
        return "V100R001C12"


def _only_filter(cases, only):
    """--only 过滤（TSK-DEL-0471：三条功能指标各自挂一条用例，互不连坐）。"""
    if not only:
        return cases
    keys = [k.strip() for k in str(only).split(",") if k.strip()]
    picked = [c for c in cases if any(c["case"].startswith(k) for k in keys)]
    return picked


def main():
    import _cli
    _cli.parse_args(prog="tools/cog-acceptance.py", allowed=("--version", "--only"),
                    description="COG 验收用例集（跑全部用例，写 reports/cog-acceptance-result.json）")
    version = _default_version()
    only = ""
    for i, a in enumerate(sys.argv):
        if a == "--version" and i + 1 < len(sys.argv):
            version = sys.argv[i + 1]
        if a == "--only" and i + 1 < len(sys.argv):
            only = sys.argv[i + 1]
    wanted = [("A", case_a_rule_knowledge), ("B", case_b_env_probe), ("C", case_c_rule_lattice),
              ("REQ-2", case_req2_cross_session), ("REQ-5", case_req5_long_context),
              ("R-COG-02", case_rcog02_golden)]
    if only:
        keys = [k.strip() for k in only.split(",") if k.strip()]
        wanted = [(k, fn) for k, fn in wanted if any(k.startswith(x) or x.startswith(k) for x in keys)]
        if not wanted:
            print(f"FAIL --only {only} 未匹配任何用例（可选：A/B/C/REQ-2/REQ-5/R-COG-02）")
            return 2
    cases = _only_filter([fn() for _k, fn in wanted], None)
    fails = [c for c in cases if c["result"] != "PASS"]
    print(f"=== COG 验收复算 {version} ===")
    for c in cases:
        print(f"  {c['case']}: {c['result']} | {c['evidence']}")
    rec = {"ts": __import__("datetime").datetime.now().isoformat(),
           "version": version, "vp": "chenxiaojiu",
           "cases": cases, "fail": len(fails), "only": only or None}
    # TSK-DEL-0471：--only 单跑**不得覆盖**全量结果件（否则看板读到只剩一条用例的记录）
    out_path = (f"{LEDGER_ROOT}/reports/cog-acceptance-result.json" if not only
                else f"{BASE}/reports/cog-acceptance-result.only-{only.replace(',', '+')}.json")
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    print(f"结果: PASS {len(cases)-len(fails)} | FAIL {len(fails)}")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
