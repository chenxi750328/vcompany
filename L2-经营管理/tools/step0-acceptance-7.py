#!/usr/bin/env python3
"""step0-acceptance-7.py — STEP0 验收判据 ①–⑦ 统一跑批 + 判据⑦（反例自证闸门）

一句话口径：**没有反例的判据不是判据；只信自报 verdict 的 runner 是装绿通道。**

TSK-GRV-0355（P1）修的是后半个问题：旧实现只读被测工具自报的 `verdict`，
于是「什么都不查、只 print PASS」的假工具能拿 7/7 绿（实测），
「端到端腿rc=27 但顶层仍写 PASS」的实体也能记绿。现在每个判据都要过**结构核对**：

    一、不许只读 verdict（结构核对）
        SELFCOUNT_MISMATCH   自报 checks/negctl 条数 ≠ 输出里实列条数 ⇒ FAIL（"自报与实列不符"）
        ITEM_SCHEMA          检查项缺 id 或 ok 字段 ⇒ FAIL
                             （`checks[]` 按规范严判：id 必须是字符串、ok 必须是布尔）
        GREENWASH_RC_VERDICT 进程/本条 rc≠0 而自报 verdict=PASS ⇒ FAIL
        FAILED_CHECK_UNDER_PASS 自报 PASS，但列出的 check/negctl 里有 ok=False ⇒ FAIL
        NO_VERDICT           没有任何 verdict 字段 ⇒ 不可判，不算绿（旧实现按 rc=0 记 PASS）
        NO_EVIDENCE          自报 PASS 却一条结构化证据都没有 ⇒ FAIL（"只有 verdict 字样，无据"）
    二、致命腿不得降级（不因顶层 PASS 被吞）
        FATAL_LEG_FAILED     evidence 里存在 rc≠0 的端到端腿（名字含 e2e/end2end/closed），
                             或 incidents[] 非空 ⇒ 该判据不得为 PASS
    三、负控按判据分开计数（判据⑦）
        每条 criterion 的 negctl 条目必须归属到该 criterion_id，不许合并成一个大数；
        取不到本判据名下任何条目 ⇒ FAIL（NO_NEGCTL_ITEM，「没有反例自证」）
    四、超时/崩溃/缺失口径（不许混成绿）
        缺失 ⇒ SKIP(not_built)（code=NOT_BUILT）；超时 ⇒ FAIL（code=TIMEOUT）；
        崩溃 ⇒ FAIL（code=CRASH）。三者都不许落成 PASS。
    五、每条判据都带 `why`（凭什么这么判的一句话）+ `codes`（触发它的码）

用法
    python3 tools/step0-acceptance-7.py                       # 人读表
    python3 tools/step0-acceptance-7.py --json                # 单行 JSON（机器读）
    python3 tools/step0-acceptance-7.py --only 1,5,7          # 只跑指定判据
    python3 tools/step0-acceptance-7.py --tools-dir /tmp/x    # 换工具目录（自测用假工具）

退出码（三档，必须分开 —— 「不可判」不许混成「通过」）
    0   全绿且无 SKIP：①–⑥ 全 PASS，且 ⑦ 对①–⑥每条都拿到"会红"的证据
    1   任一红
    2   有 SKIP：有判据的工具还没落地（缺失 = 没落地 ≠ 绿）
    3   用法错误

逐条输出的字段：{criterion, tool, exists, rc, verdict, why, codes, evidence}
    verdict ∈ PASS / FAIL / SKIP(not_built)

判据⑦的判法（本文件自身的实现，不外包）
    对 ①–⑥ 每一条，要求对方的判据工具支持 `--negctl`：注入一条故障、跑一遍自己的判据、
    判据必须报红。本 runner 逐个真跑 `--negctl`，并且**只统计归属到本判据名下的条目**
    （顶层合并的大数不算数），断言下面三者至少成立一个：
        (a) rc ≠ 0
        (b) 输出里的 negctl 标记**全为 red**（JSON 的 verdict/red 字段，或文本行的 red/green）
        (c) 本判据名下 negctl 条目的 efficacy 字段（pass/ok/caught/…）全为 true
    以下情形判 ⑦ 失败，并在 evidence 里**点名是哪一条**：
        MISSING_FLAG     对方 argparse 不认 `--negctl`（未实现）
        GREEN            `--negctl` 跑出来是绿的（恒真式判据）——负控不红 = 判据无效
        CRASH            崩了（Traceback / 用法错误）且没有任何 negctl 标记——崩溃不证明判对
        NO_RED           无标记、rc=0（没有任何"报红"的证据，不许当通过）
        NO_NEGCTL_ITEM   本判据名下 0 条负控（不许拿别条的大数充数）
        NEGCTL_ITEM_SCHEMA  负控条目缺 id/name 或 ok 字段（无法逐条复核）
        TIMEOUT          负控跑不完 ⇒ 无法证明会红
    工具整体未落地（文件不存在）的条目，⑦ 记 SKIP(not_built) 并点名 —— 不许拿"没建"当绿。

边界（本 runner 是只读的）
    不写任何台账、不改任何工具。所有子进程都在本仓库根目录下跑，只收 stdout/stderr/rc。
"""
import argparse
import datetime as _dt
import json
import os
import re
import subprocess
import sys
import unicodedata

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_TOOLS_DIR = os.path.join(ROOT, "tools")
DEFAULT_TIMEOUT = 300   # ① 的 --negctl 实测 ~2~4min（网关/会话探活），180s 会假超时

# ①–⑥ 的台账（真源口径见 docs/04-ops/调度分层_STEP0-1-2_口径_V1_陈小九DP_20261124.md）
# 注意 ③④ 共用一个工具、⑤⑥ 共用一个工具：同一次运行若要分开判，工具须支持 `--criterion N`；
# 不支持就一次跑完，本 runner **按 criterion 字段把结果拆开**（拆不开就退回 rc，并注明）。
CRITERIA = [
    dict(id=1, name="①短名解析派单",
         tool="criteria-01-resolve-dispatch.py",
         expect="--seat <短名> 解析到唯一会话；解析不了/歧义 ⇒ rc≠0"),
    dict(id=2, name="②周期登记表+timer 报红",
         tool="criteria-02-schedule-registry.py",
         expect="登记表在而 timer 死 ⇒ rc=1 点名 E_TIMER_DEAD"),
    dict(id=3, name="③ack 必须真 turn",
         tool="criteria-03-04-ack-dedupe.py",
         expect="只有真产生该 task 的 turn 才算接单；未醒 ⇒ rc≠0"),
    dict(id=4, name="④同 task+seat 去重",
         tool="criteria-03-04-ack-dedupe.py",
         expect="同 task+同 seat 第二次入队 ⇒ rc≠0（E_DUPLICATE_ENQUEUE）"),
    dict(id=5, name="⑤闭环门禁",
         tool="criteria-05-06-closure-zombie.py",
         expect="缺 deliverables / verified_by_ag=执行者 ⇒ rc=3 且台账不写"),
    dict(id=6, name="⑥僵尸可见",
         tool="criteria-05-06-closure-zombie.py",
         expect="终态未回收的 run 必须出现在状态里（数量 + 名字）"),
    # ★ 2026-12-01 23:1x 总裁令：「每模版至少一条 E2E 实例，必须的啊」⇒ 升为机判第 8 条。
    #   判的是**实例**（真单 + 派单 + 真 turn 接单 + 交付物 + 关单且 verified_by≠执行者），
    #   不是"跑过工具"。现在 0/8 —— 红得诚实，比"绿着但没覆盖"好。
    dict(id=8, name="⑧每模版 ≥1 条 E2E 实例",
         tool="criteria-08-e2e-matrix.py",
         expect="8 个模版各一条真单，五件齐（E1..E5）；缺则 E2E_COVERAGE_GAP"),
]

RED_RE = re.compile(r"(?:\bred\b|\bRED\b|报红|判红|红|FAIL(?:ED)?|失败|✗|❌|×)", re.I)
GREEN_RE = re.compile(r"(?:\bgreen\b|\bGREEN\b|\bPASS(?:ED)?\b|全绿|绿|通过|✓|✅)", re.I)
NEG_HINT_RE = re.compile(r"(?:negctl|neg-ctl|负控|反例|inject|注入)", re.I)
NEGCTL_MISSING_RE = re.compile(
    r"(?:unrecognized arguments|unrecognized option|no such option|unknown option|invalid choice)"
    r".{0,80}--negctl|--negctl.{0,80}(?:not (?:recognized|supported|implemented)|unsupported)",
    re.I | re.S)
TRACEBACK_RE = re.compile(r"Traceback \(most recent call last\)")


# ---------------------------------------------------------------- 工具函数
def _short(s, n=160):
    s = (s or "").strip().replace("\r", "")
    s = re.sub(r"\s*\n\s*", " ｜ ", s)
    return s if len(s) <= n else s[: n - 1] + "…"


def _disp_w(s):
    """等宽对齐用的显示宽度（中文/全角算 2）。"""
    return sum(2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1 for ch in s)


def _pad(s, w):
    return s + " " * max(0, w - _disp_w(s))


_RUN_CACHE = {}


def run_proc(path, args, timeout):
    """跑一个子进程，返回 (rc|None, stdout, stderr, note)。超时不抛异常。

    同一 (工具, 参数) 只真跑一次：③④ / ⑤⑥ 是**多判据共用工具**，不支持 --criterion 时
    两条判据会拿到完全相同的调用 —— 重复跑既慢又可能让有副作用的工具行为不一致。
    （判据拆分在解析层做，不靠重复执行。）
    """
    key = (path, tuple(args))
    if key in _RUN_CACHE:
        return _RUN_CACHE[key]
    cmd = [sys.executable, path, *args]
    try:
        p = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, timeout=timeout)
        res = (p.returncode, p.stdout or "", p.stderr or "", "")
    except subprocess.TimeoutExpired:
        res = (None, "", "", f"timeout {timeout}s")
    except OSError as e:  # pragma: no cover - 权限/解释器问题
        res = (None, "", str(e), f"OSError: {e}")
    _RUN_CACHE[key] = res
    return res


def json_flags(path, cache):
    """尽量让工具只打机器可读的 JSON（避免人读表与 JSON 混在 stdout 里）。"""
    for flag in ("--json-only", "--json"):
        key = ("flag", path, flag)
        if cache.setdefault(key, supports_flag(path, flag)):
            return [flag]
    return []


def supports_flag(path, flag, timeout=20):
    """用 --help 探参数是否被实现（缓存由调用方负责）。"""
    rc, out, err, _ = run_proc(path, ["--help"], timeout)
    text = (out or "") + (err or "")
    return flag in text


# ---------------------------------------------------------------- JSON 形状
def json_objects(text):
    """把 stdout 里的 JSON 对象全取出来：可能是 1 个，也可能一行一个（多判据工具）。"""
    objs = []
    t = (text or "").strip()
    if not t:
        return objs
    try:
        whole = json.loads(t)
        if isinstance(whole, dict):
            return [whole]
        if isinstance(whole, list):
            return [o for o in whole if isinstance(o, dict)]
    except Exception:  # noqa: BLE001
        pass
    for ln in t.splitlines():
        ln = ln.strip()
        if ln.startswith("{") or ln.startswith("["):
            try:
                o = json.loads(ln)
            except Exception:  # noqa: BLE001
                continue
            if isinstance(o, dict):
                objs.append(o)
            elif isinstance(o, list):
                objs.extend([x for x in o if isinstance(x, dict)])
    return objs


def cid_of(obj):
    """`criterion: "STEP0-5"` / `criterion_id: 5` / `step: "3"` ⇒ 5 / 5 / 3。拿不到 ⇒ None。"""
    if not isinstance(obj, dict):
        return None
    for k in ("criterion", "criterion_id", "step", "criterion_no"):
        v = obj.get(k)
        if v is None or isinstance(v, bool):
            continue
        nums = re.findall(r"\d+", str(v))
        if nums:
            return int(nums[-1])   # "STEP0-5" ⇒ 5（取最后一个数，别把 STEP0 的 0 当判据号）
    return None


# 多判据工具把每条判据放在这些数组里（而不是一行一个 JSON）
SUB_CRITERIA_KEYS = ("criteria", "results", "checks_by_criterion", "criterion_results")


def sub_criteria(obj):
    """取 obj 里「带 criterion 标记的子判据对象」（③④ 的 criteria[]、⑤⑥ 的每行都是）。"""
    out = []
    if not isinstance(obj, dict):
        return out
    for k in SUB_CRITERIA_KEYS:
        v = obj.get(k)
        if isinstance(v, list):
            for it in v:
                if isinstance(it, dict) and cid_of(it) is not None:
                    out.append(it)
    return out


def select_objects(text, cid):
    """只取属于本判据的那个 JSON 对象。

    优先级：① 顶层对象自带 criterion==cid；② criteria[] 子对象 criterion==cid；
    ③ 都没有 ⇒ 退回全部顶层对象（并在证据里注明「无 criterion 标记」）。
    返回 (objs, scoped)。
    """
    tops = json_objects(text)
    if not tops:
        return [], False
    direct = [o for o in tops if cid_of(o) == cid]
    if direct:
        return direct, True
    kids = [c for o in tops for c in sub_criteria(o) if cid_of(c) == cid]
    if kids:
        return kids, True
    return tops, False


def all_cids_in(text):
    """这次输出里出现过哪些判据号（用来判断「聚合 rc」是不是本判据的 rc）。"""
    seen = set()
    for o in json_objects(text):
        c = cid_of(o)
        if c is not None:
            seen.add(c)
        for k in sub_criteria(o):
            seen.add(cid_of(k))
    return seen


def sibling_verdicts(text):
    """把输出里所有判据对象的 verdict 取出来：{cid: verdict}（聚合工具用）。"""
    res = {}
    for o in json_objects(text):
        c = cid_of(o)
        if c is not None:
            res.setdefault(c, read_verdict(o))
        for k in sub_criteria(o):
            res.setdefault(cid_of(k), read_verdict(k))
    return res


GREEN_VERDICTS = ("PASS", "GREEN", "OK", "OKAY", "SUCCESS", "GREEN_OK", "PASSED")


def read_verdict(obj):
    """读工具自报的 verdict（只认结构化字段；散文不算）。"""
    if not isinstance(obj, dict):
        return ""
    for k in ("verdict", "state", "result", "overall"):
        v = obj.get(k)
        if isinstance(v, bool):
            return "PASS" if v else "FAIL"
        if isinstance(v, str) and v.strip():
            return v.strip().upper()
    return ""


# ---------------------------------------------------------------- 结构核对
# 检查项容器：这些 key 里的数组就是「实列的检查项」
ITEM_LIST_KEYS = ("checks", "triplets", "items", "cases", "predicates",
                  "assertions", "results", "steps", "legs")
# 规范点名的形状：`checks[]` 必须严格有 id + ok（id 是非空字符串、ok 是布尔）
STRICT_ID_OK_KEYS = ("checks",)
ID_FIELDS = ("id", "check_id", "criterion", "criterion_id", "name", "title", "key", "predicate")
OK_FIELDS = ("ok", "pass", "passed", "effective", "caught", "hit", "failed", "verdict", "rc")
COUNT_SUFFIX_SUBS = ("summary", "counts", "count", "totals", "negctl_summary", "stats")


def declared_counts(container, list_key, allow_generic=True):
    """找「自报条数」字段：n_checks / checks_count / summary.n / negctl_summary.n …

    两条防串台规则（2026-12-01 实测踩过）：
      * `negctl` 的条数只能由 negctl 自己的汇总（negctl_summary / n_negctl …）给，
        不许拿 `summary.n`（那是「检查项/名字」的条数）去跟 negctl 比；
      * 泛用的 `n` / `count` / `total` 只允许给**主检查项列表**（allow_generic=True）用，
        而且不认名字里带 negctl 的汇总块（② 的 checks 有 5 条、negctl_summary.n=4，别拿 4 去比 5）。
    """
    res = []
    if not isinstance(container, dict):
        return res
    base = list_key[:-1] if list_key.endswith("s") else list_key
    names = [f"n_{list_key}", f"{list_key}_count", f"{list_key}_n", f"num_{list_key}",
             f"total_{list_key}", f"n_{base}", f"{base}_count",
             f"declared_{list_key}", f"reported_{list_key}", f"expected_{list_key}"]
    if list_key == "negctl":
        names += ["num_negctl", "negctl_total", "declared_negctl", "reported_negctl"]
    for nm in names:
        v = container.get(nm)
        if isinstance(v, int) and not isinstance(v, bool):
            res.append((nm, v))
    for sub in COUNT_SUFFIX_SUBS:
        d = container.get(sub)
        if not isinstance(d, dict):
            continue
        if list_key == "negctl":
            if "negctl" not in sub:
                continue
            for key in ("n", "count", "total"):
                v = d.get(key)
                if isinstance(v, int) and not isinstance(v, bool):
                    res.append((f"{sub}.{key}", v))
                    break
            continue
        if "negctl" in sub or not allow_generic:
            continue
        for key in (list_key, base, f"n_{list_key}", f"n_{base}", "n", "count", "total"):
            v = d.get(key)
            if isinstance(v, int) and not isinstance(v, bool):
                res.append((f"{sub}.{key}", v))
                break
    return res


def item_schema_audit(lst, list_key):
    """每条检查项必须有 id + ok（`checks[]` 严判；别的形状接受同义字段）。"""
    bad = []
    for i, it in enumerate(lst):
        if not isinstance(it, dict):
            bad.append(f"#{i}(不是对象)")
            continue
        if list_key in STRICT_ID_OK_KEYS:
            has_id = isinstance(it.get("id"), str) and it["id"].strip() != ""
            has_ok = isinstance(it.get("ok"), bool)
        else:
            has_id = any(isinstance(it.get(f), str) and it[f].strip() for f in ID_FIELDS)
            has_ok = any(f in it for f in OK_FIELDS)
        if not has_id or not has_ok:
            miss = ([] if has_id else ["id"]) + ([] if has_ok else ["ok"])
            bad.append(f"{it.get('id') or it.get('name') or '#' + str(i)}（缺 {'/'.join(miss)}）")
    return bad


def failed_ids(obj):
    """从工具自报的 JSON 里取出没过项的 id（checks[].ok=False / criteria[].verdict=FAIL）。"""
    bad = []
    if not isinstance(obj, dict):
        return bad
    for key in ("checks", "criteria", "failed", "problems", "negctl") + ITEM_LIST_KEYS:
        items = obj.get(key)
        if not isinstance(items, list):
            continue
        for it in items:
            if isinstance(it, dict):
                ok = it.get("ok", it.get("pass"))
                v = str(it.get("verdict", "")).strip().upper()
                if ok is False or v in ("FAIL", "RED"):
                    bad.append(str(it.get("id") or it.get("criterion") or it.get("predicate") or "?"))
            elif isinstance(it, str):
                bad.append(it)
    # 去重保序
    seen, out = set(), []
    for x in bad:
        if x not in seen:
            seen.add(x)
            out.append(x)
    return out


# —— 致命腿：端到端/闭环那条腿 rc≠0，或 incidents[] 非空 ⇒ 不许记绿
FATAL_LEG_RE = re.compile(r"(?:e2e|end2end|end[-_]?to[-_]?end|closed)", re.I)
RC_KEY_RE = re.compile(r"(?:^rc$|_rc$|_rcode$|_returncode$|^returncode$|^exit_code$)", re.I)
INCIDENT_KEYS = ("incidents", "incident", "blockers", "fatal")


def fatal_findings(obj):
    """扫「端到端腿 rc≠0」与「incidents 非空」。只认名字含 e2e/end2end/closed 的腿。"""
    found = []

    def walk(node, path, ctx_fatal):
        if isinstance(node, dict):
            nm = None
            for f in ("name", "leg", "id", "kind", "label", "step"):
                v = node.get(f)
                if isinstance(v, str) and v.strip():
                    nm = v.strip()
                    break
            leg_fatal = ctx_fatal or bool(nm and FATAL_LEG_RE.search(nm))
            if nm and FATAL_LEG_RE.search(nm):
                for rk in ("rc", "rcode", "returncode", "exit_code", "exit"):
                    v = node.get(rk)
                    if isinstance(v, int) and not isinstance(v, bool) and v != 0:
                        found.append((f"{path}{nm} 腿 rc={v}≠0（端到端/闭环腿失败）",
                                      "FATAL_LEG_FAILED"))
            for k, v in node.items():
                kl = str(k)
                if kl.lower() in NEG_KEYS:
                    # 负控条目**本来就该报红**（rc≠0 + 名字里常带 closed/闭环），
                    # 它不是"端到端腿"，扫致命腿时必须整个跳过，否则会把反例当正例算。
                    continue
                if kl.lower() in INCIDENT_KEYS:
                    if isinstance(v, list) and v:
                        found.append((f"{path}{kl} 非空（{len(v)} 条）："
                                      f"{_short(json.dumps(v, ensure_ascii=False), 120)}",
                                      "FATAL_LEG_FAILED"))
                    continue
                hit = bool(FATAL_LEG_RE.search(kl))
                fctx = leg_fatal or hit
                if isinstance(v, bool):
                    continue
                if isinstance(v, int):
                    if RC_KEY_RE.search(kl) and v != 0 and fctx:
                        found.append((f"{path}{kl}={v}（端到端/闭环腿 rc≠0，不得记绿）",
                                      "FATAL_LEG_FAILED"))
                elif isinstance(v, (dict, list)):
                    walk(v, f"{path}{kl}.", fctx)
        elif isinstance(node, list):
            for i, x in enumerate(node):
                walk(x, f"{path}#{i}.", ctx_fatal)

    walk(obj, "", False)
    seen, out = set(), []
    for why, code in found:
        if why in seen:
            continue
        seen.add(why)
        out.append(dict(code=code, why=why))
    return out


def effective_rc(obj, process_rc, aggregate, siblings_all_green):
    """本判据自己的 rc。

    - 本条 JSON 自带 rc ⇒ 就用它（多判据工具每条各自有 rc 时最准）；
    - 单判据工具 ⇒ 进程 rc 就是本条 rc；
    - 聚合工具（一次跑多条、每条没有自己的 rc）⇒ 进程 rc 是「各条的或」，所以：
        * 有兄弟判据没绿（它的红解释了聚合 rc）⇒ 不算到本条头上（否则④会被③带红）；
        * 兄弟全绿却聚合 rc≠0 ⇒ 这个非零 rc 没任何合法解释 ⇒ 必须算到本条头上
          （否则"全 PASS + rc=1"这种装绿就漏了 —— B2b 那条）。
    """
    if isinstance(obj, dict):
        for k in ("rc", "actual_rc", "process_rc"):
            own = obj.get(k)
            if isinstance(own, int) and not isinstance(own, bool):
                return own
    if not aggregate:
        return process_rc
    if process_rc in (0, None):
        return process_rc
    return process_rc if siblings_all_green else 0


def corroboration(obj):
    """自报 PASS 凭什么。返回 (ok, 说明)。一条结构化证据都没有 ⇒ 不算绿。"""
    if not isinstance(obj, dict):
        return False, "没有结构化 JSON 输出"
    n_items = 0
    for lk in ITEM_LIST_KEYS + ("negctl",):
        v = obj.get(lk)
        if isinstance(v, list):
            n_items += len(v)
    if n_items:
        return True, f"{n_items} 条结构化检查项"
    for k in ("codes", "predicates", "counts", "evidence", "fixtures", "units",
              "zombies", "summary", "metrics", "records", "probes"):
        v = obj.get(k)
        if isinstance(v, dict) and v:
            return True, f"{k} 有 {len(v)} 个观测字段"
        if isinstance(v, list) and v:
            return True, f"{k} 有 {len(v)} 条记录"
    return False, "除 verdict 外没有任何可复核的观测"


def structure_audit(obj, cid, process_rc, aggregate, siblings_all_green=True):
    """对一个判据的 JSON 做全部结构核对，返回 [{code, why}]。"""
    findings = []

    def add(code, why):
        findings.append(dict(code=code, why=why))

    if not isinstance(obj, dict):
        add("NO_VERDICT", "工具没打结构化 JSON（或 JSON 里没有本判据的对象）⇒ 不可判，不算绿")
        return findings

    self_v = read_verdict(obj)
    is_green = self_v in GREEN_VERDICTS

    # —— 一·1 自报条数 vs 实列条数（"自报与实列不符"）
    primary = next((lk for lk in ITEM_LIST_KEYS if isinstance(obj.get(lk), list)), None)
    for lk in ITEM_LIST_KEYS + ("negctl",):
        lst = obj.get(lk)
        if not isinstance(lst, list):
            continue
        for field, n in declared_counts(obj, lk, allow_generic=(lk == primary)):
            if n != len(lst):
                add("SELFCOUNT_MISMATCH",
                    f"自报与实列不符：{field}={n}，但 {lk} 实列 {len(lst)} 条")

    # —— 一·2 每条检查项必须有 id + ok
    for lk in ITEM_LIST_KEYS + ("negctl",):
        lst = obj.get(lk)
        if not isinstance(lst, list) or not lst:
            continue
        bad = item_schema_audit(lst, lk)
        if bad:
            add("ITEM_SCHEMA",
                f"{lk} 有 {len(bad)}/{len(lst)} 条缺字段（每条必须有 id + ok）："
                f"{_short('、'.join(bad), 140)}")

    # —— 一·3 进程/本条 rc 与自报 verdict 必须一致
    eff = effective_rc(obj, process_rc, aggregate, siblings_all_green)
    if is_green and isinstance(eff, int) and eff != 0:
        add("GREENWASH_RC_VERDICT",
            f"rc={eff} 却自报 verdict={self_v}（rc 与 verdict 不一致 ⇒ 装绿）")

    # —— 一·4 自报 PASS 但列出的检查项有红的
    if is_green:
        bad_items = failed_ids(obj)
        if bad_items:
            add("FAILED_CHECK_UNDER_PASS",
                f"自报 verdict={self_v}，但列出的检查项有未过：{_short(','.join(bad_items), 120)}")

    # —— 一·5 verdict 必须存在
    if not self_v:
        add("NO_VERDICT",
            f"输出里没有任何 verdict 字段（rc={process_rc}）⇒ 不可判，不许按 rc 记绿")

    # —— 一·6 自报 PASS 必须有结构化证据
    if is_green:
        ok, why = corroboration(obj)
        if not ok:
            add("NO_EVIDENCE", f"自报 verdict={self_v} 但{why} ⇒ 只有 verdict 字样，无据")

    # —— 二 致命腿不得降级
    findings.extend(fatal_findings(obj))
    return findings


# ---------------------------------------------------------------- negctl 解析
# ★ 语义坑（2026-12-01 实测，两个工具口径不同）：
#   在「负控」语境里 `verdict=PASS` 表示「注入故障后判据确实报红」，
#   不是「判据没报红」。所以**不许按 PASS/GREEN 的字面判**，只认每条的 efficacy 字段：
#       pass / passed / ok / caught / effective   （true = 负控有效）
#       failed                                    （true 或 >0 = 负控漏报）
#       expect_verdict vs actual_verdict          （相等 = 有效）
#       negctl_summary{n, failed, all_pass}       （汇总）
#   只有完全没有结构化证据时，才退回 rc 与"漏报"字样兜底。
NEG_KEYS = {"negctl", "negctl_cases", "negctl_items", "negative_control",
            "negative_controls", "neg_control", "负控", "反例"}
NEG_SUMMARY_KEYS = {"negctl_summary", "negctl_result"}
EFF_KEYS = ("pass", "passed", "ok", "caught", "effective", "hit")
GREEN_TEXT_RE = re.compile(r"(?:未报红|没报红|漏报|没抓住|抓不住|恒绿|never red|missed|not caught)", re.I)


# ★ 2026-12-01 22:2x（陈正齐独立复核 ⑦ 的发现）：负控集里**可能有正控**（"反例的反例"：
#   同 task 换席位 ⇒ 必须放行）。原实现把所有条目都按"必须报红"判 ⇒ 自带正控的判据
#   反而被 ⑦ 判绿不通过（实测判据④的 NEG-4-2 就是正控）。⑦ 因此奖励"只放负控"、
#   惩罚"再放一个正控"——方向反了。正控的判法是：它必须**保持绿**（该绿时绿），
#   所以正控不计入"必须红"，而是单独查 ok=true；正控若红了，说明判据过严（真缺陷）。
POSCTL_RE = re.compile(
    r"(?:正控|positive|基线|baseline|放行|区分力|expect[_ ]?green|should[_ ]?pass"
    r"|rc\s*[=＝]\s*0|都\s*rc\s*[=＝]?\s*0)", re.I)


def _is_posctl(it):
    """这条是不是正控（期望**绿**而不是期望红）？"""
    if not isinstance(it, dict):
        return False
    exp = it.get("expect_verdict", it.get("expected_verdict"))
    if isinstance(exp, str) and exp.strip().upper() in ("GREEN", "PASS", "PASSED", "OK", "RC0", "0"):
        return True
    for k in ("expect", "expected"):
        v = it.get(k)
        if isinstance(v, str) and POSCTL_RE.search(v):
            return True
    for k in ("name", "id"):
        v = it.get(k)
        if isinstance(v, str) and POSCTL_RE.search(v):
            return True
    if it.get("positive_control") is True:
        return True
    return False


def _eff_of(it):
    """这条负控有效吗？True/False/None（不知道）。"""
    if not isinstance(it, dict):
        return None
    for k in EFF_KEYS:
        v = it.get(k)
        if isinstance(v, bool):
            return v
    f = it.get("failed")
    if isinstance(f, bool):
        return not f
    if isinstance(f, int):
        return f == 0
    # 单条负控自带"观测到的结论"时：GREEN/未报红 = 没抓住；RED/抓住 = 有效。
    # （"PASS" 歧义太大——有的工具用它表示"负控通过"——所以不在此处下结论）
    for k in ("verdict", "actual_verdict", "observed", "observed_verdict", "result"):
        v = it.get(k)
        if isinstance(v, str) and v.strip():
            up = v.strip().upper()
            if up in ("GREEN", "未报红", "NOT_RED", "MISSED", "NOT_CAUGHT", "SILENT"):
                return False
            if up in ("RED", "CAUGHT", "REPORTED", "TRIPPED"):
                return True
            break
    exp = it.get("expect_verdict", it.get("expected_verdict"))
    act = it.get("actual_verdict", it.get("observed_verdict"))
    if isinstance(exp, str) and isinstance(act, str) and exp.strip() and act.strip():
        return exp.strip().upper() == act.strip().upper()
    return None


def _walk_negctl_json(obj, acc):
    if isinstance(obj, dict):
        for k, v in obj.items():
            kl = str(k).lower()
            if kl in NEG_KEYS:
                items = v if isinstance(v, list) else [v]
                for it in items:
                    if isinstance(it, dict):
                        acc["items"].append(it)
                    elif isinstance(it, bool):
                        acc["items"].append({"ok": it})
            elif kl in NEG_SUMMARY_KEYS and isinstance(v, dict):
                if any(kk in v for kk in ("failed", "all_pass", "n")):
                    acc["summary"] = v
            elif kl == "criteria" and isinstance(v, list):
                # 有的工具把负控结论放在 criteria[].verdict（PASS=负控有效 / FAIL=漏报）
                for c in v:
                    if isinstance(c, dict) and str(c.get("verdict", "")).strip().upper() in ("FAIL", "RED"):
                        acc["criterion_fail"].append(c.get("criterion"))
                    _walk_negctl_json(c, acc)
            else:
                _walk_negctl_json(v, acc)
    elif isinstance(obj, list):
        for it in obj:
            _walk_negctl_json(it, acc)


def direct_negctl(container):
    """只取**这一层**的 negctl 条目（不往下递归进 criteria[]，避免把别条的大数合并进来）。"""
    items = []
    if not isinstance(container, dict):
        return items
    for k, v in container.items():
        if str(k).lower() in NEG_KEYS:
            for it in (v if isinstance(v, list) else [v]):
                if isinstance(it, dict):
                    items.append(it)
                elif isinstance(it, bool):
                    items.append({"ok": it})
    return items


def negctl_scope(text, cid):
    """把负控条目**按判据分开计数**：只回本判据名下的条目。

    规则（顺序即是优先级）：
      1. 顶层对象自带 criterion：等于 cid 才取，它的 negctl 就是本判据的；
      2. 顶层对象里 criteria[] 子对象带 criterion：**只取等于 cid 的子对象**，
         且**不取顶层的合并大数**（③④ 的顶层 negctl 是 3+2=5 条的合并，逐条归属不成立）；
      3. 整次输出完全没有任何 criterion 标记 ⇒ 才是单判据工具，取它的 negctl。
    另外：条目自带 criterion 且不等于 cid 的，一律剔除。
    返回 (items, summary, criterion_fail, src_label)。
    """
    tops = json_objects(text)
    if not tops:
        return [], None, [], ""
    labeled = False
    for o in tops:
        if cid_of(o) is not None or sub_criteria(o):
            labeled = True
    items, summary, crit_fail, src = [], None, [], []
    for o in tops:
        kids = sub_criteria(o)
        if kids:
            mine = [c for c in kids if cid_of(c) == cid]
            for c in mine:
                got = direct_negctl(c)
                if got:
                    items.extend(got)
                    src.append(f"criterion={cid_of(c)}")
            continue                      # ← 关键：不走顶层合并数
        ocid = cid_of(o)
        if ocid is not None:
            if ocid == cid:
                got = direct_negctl(o)
                if got:
                    items.extend(got)
                    src.append(f"criterion={ocid}")
                for k in NEG_SUMMARY_KEYS:
                    d = o.get(k)
                    if isinstance(d, dict) and any(kk in d for kk in ("failed", "all_pass", "n")):
                        summary = summary or d
            continue
        if not labeled:                   # 单判据工具、无标记 ⇒ 全取（含嵌套）
            acc = {"items": [], "summary": None, "criterion_fail": []}
            _walk_negctl_json(o, acc)
            items.extend(acc["items"])
            summary = acc["summary"] or summary
            crit_fail.extend(acc["criterion_fail"])
            src.append("unlabeled")

    kept = []
    for it in items:
        ic = cid_of(it)
        if ic is not None and ic != cid:
            continue                      # 条目自带判据号且不是本条 ⇒ 剔除
        kept.append(it)
    return kept, summary, crit_fail, "、".join(sorted(set(src)))


def judge_negctl(tool_path, criterion, timeout, cache):
    """跑对方工具的 --negctl，给出 (ok: bool, code: str, evidence: str, n_items: int)。

    n_items 是**归属到本判据名下**的负控条目数（不是整次输出的大数）。
    """
    args = json_flags(tool_path, cache) + ["--negctl"]
    if cache.setdefault(("flag", tool_path, "--criterion"), supports_flag(tool_path, "--criterion")):
        args += ["--criterion", str(criterion)]
    rc, out, err, note = run_proc(tool_path, args, timeout)
    blob = (out or "") + "\n" + (err or "")
    rc_s = "timeout" if rc is None else str(rc)

    if note.startswith("timeout"):
        return False, "TIMEOUT", f"--negctl {note}（负控跑不完 ⇒ 无法证明会红）", 0
    if NEGCTL_MISSING_RE.search(blob) or (rc == 2 and re.search(r"--negctl", blob) and "usage:" in blob.lower()):
        return False, "MISSING_FLAG", "工具未实现 --negctl（argparse 不认该参数）⇒ 该条没有反例", 0

    items, summ, crit_fail, src = negctl_scope(out or "", criterion)
    if not items and not summ and not crit_fail and err:
        items, summ, crit_fail, src = negctl_scope(err, criterion)
    scope_note = f"（归属 {src}）" if src else ""

    # 三·1 本判据名下 0 条负控 ⇒ 没有反例自证（不许拿别条的大数充数）
    if not items and not crit_fail:
        # 只有"negctl_ok / negctl_rc"这类声明型证据时，也要求它至少属于本判据
        objs, _ = select_objects(out or "", criterion)
        declared = False
        for o in objs:
            if o.get("negctl_ok") is True:
                declared = True
            codes = o.get("codes")
            if isinstance(codes, dict):
                for k, v in codes.items():
                    if re.search(r"negctl.*rc", str(k), re.I) and isinstance(v, int) and v != 0:
                        declared = True
        if declared:
            return True, "RED_OK", f"--negctl 声明负控有效（negctl_ok / negctl_rc≠0），rc={rc_s}{scope_note}", 0
        if GREEN_TEXT_RE.search(blob):
            return False, "GREEN", f"--negctl rc={rc_s}，输出里出现「没报红/漏报」⇒ 负控无效", 0
        if TRACEBACK_RE.search(blob):
            return False, "CRASH", f"--negctl rc={rc_s} 且抛 Traceback、无负控结论 ⇒ 崩溃不证明判据判对了", 0
        if rc is not None and rc != 0:
            return False, "NO_NEGCTL_ITEM", (
                f"--negctl rc={rc_s}≠0，但本判据名下 0 条负控条目"
                f"（不许拿别条的大数充数）——没有反例自证{scope_note}"), 0
        return False, "NO_RED", f"--negctl rc={rc_s}、无任何负控结论 ⇒ 不许当通过", 0

    # 三·2 负控条目也必须可逐条复核（id/name + ok）
    bad_items = item_schema_audit(items, "negctl")
    if bad_items:
        return False, "NEGCTL_ITEM_SCHEMA", (
            f"{len(bad_items)}/{len(items)} 条负控缺 id/name 或 ok，无法逐条复核："
            f"{_short('、'.join(bad_items), 120)}{scope_note}"), len(items)

    # 三·3 自报条数 vs 实列条数
    if isinstance(summ, dict) and isinstance(summ.get("n"), int) and summ["n"] != len(items):
        return False, "SELFCOUNT_MISMATCH", (
            f"自报与实列不符：negctl_summary.n={summ['n']}，本判据实列 {len(items)} 条{scope_note}"), len(items)

    # 正控与负控分开判：负控必须红（efficacy=True），正控必须保持绿（ok=True）。
    pos = [i for i in items if _is_posctl(i)]
    neg = [i for i in items if not _is_posctl(i)]
    pos_bad = [i for i in pos if i.get("ok") is False or _eff_of(i) is False]
    if pos_bad:
        # ★ 2026-12-01 22:3x（陈正齐第二轮复核 §1.3）：正控失败**至少两种成因**，原措辞只写
        #   "判据过严" ⇒ 把"判据抓到了真缺陷"也记成判据不合格，等于"判据越准、判据越不合格"。
        #   两码并列，由 owner 二分：①POSCTL_BROKEN 判据过严 ②POSCTL_CAUGHT_DEFECT 被测物缺陷。
        #   工具可声明 posctl_cause=product_defect + defect_repro 主张②；未声明按①保守判。
        _names = _short("、".join(str(i.get("id") or i.get("name")) for i in pos_bad), 80)
        _claims = all(str(i.get("posctl_cause") or "").strip() in ("product_defect", "defect", "caught_defect")
                      for i in pos_bad)
        _code = "POSCTL_CAUGHT_DEFECT" if _claims else "POSCTL_BROKEN_OR_DEFECT"
        return False, _code, (
            "%d/%d 条**正控**（该绿时没绿）失败了：%s。两种成因必须二分：①判据过严（该绿判红，"
            "与恒红同类）②被测物缺陷（该绿而真红 = 判据抓到了真 bug）。本件未声明 posctl_cause ⇒ "
            "按①保守判；若主张②，请给 posctl_cause=product_defect + defect_repro（最小反例）"
            % (len(pos_bad), len(pos), _names)), len(items)
    effs = [_eff_of(i) for i in neg]
    if not neg and pos:
        return True, "RED_OK", (f"--negctl 只有 {len(pos)} 条**正控**且均保持绿（该绿时绿）；"
                                f"负控集为空（本条不因此判红，但见 ⑦ 的正控计数）"), len(items)
    if crit_fail:
        return False, "GREEN", (f"--negctl 自报负控结论 {crit_fail}=FAIL ⇒ 注入故障后判据没报红（rc={rc_s}）"), len(items)
    if isinstance(summ, dict) and isinstance(summ.get("failed"), int) and summ["failed"] > 0:
        return False, "GREEN", f"--negctl 汇总 failed={summ['failed']}/{summ.get('n')} ⇒ 有负控没报红", len(items)
    if any(e is False for e in effs):
        bad = sum(1 for e in effs if e is False)
        return False, "GREEN", f"--negctl {bad}/{len(items)} 条负控无效（注入故障后判据仍绿）{scope_note}", len(items)
    if all(e is True for e in effs):
        base = len(pos)
        extra = f"（含 {base} 条正控保持绿）" if base else ""
        s2 = f"，汇总 n={summ.get('n')} failed={summ.get('failed')}" if isinstance(summ, dict) and summ.get("n") else ""
        return True, "RED_OK", f"--negctl 本判据 {len(items)} 条负控全通过{extra}{s2}，rc={rc_s}{scope_note}", len(items)

    # 兜底：没有结构化结论
    if GREEN_TEXT_RE.search(blob):
        return False, "GREEN", f"--negctl rc={rc_s}，输出里出现「没报红/漏报」⇒ 负控无效", len(items)
    if TRACEBACK_RE.search(blob):
        return False, "CRASH", f"--negctl rc={rc_s} 且抛 Traceback、无负控结论 ⇒ 崩溃不证明判据判对了", len(items)
    if rc is not None and rc != 0:
        return True, "RED_BY_RC", f"--negctl rc={rc_s}≠0（无结构化结论，按 rc 判报红）{scope_note}", len(items)
    return False, "NO_RED", f"--negctl rc={rc_s}、无任何负控结论 ⇒ 不许当通过", len(items)


# ---------------------------------------------------------------- 单条判据
def eval_criterion(c, tools_dir, timeout, cache):
    path = os.path.join(tools_dir, c["tool"])
    exists = os.path.isfile(path)
    row = dict(criterion=c["id"], name=c["name"], tool=c["tool"], exists=exists,
               rc=None, verdict="", why="", codes=[], evidence="", expect=c["expect"])
    if not exists:
        row["verdict"] = "SKIP(not_built)"
        row["codes"] = ["NOT_BUILT"]
        row["why"] = f"工具 {c['tool']} 不存在 ⇒ 没落地（缺失记 SKIP，不记 PASS）"
        row["evidence"] = f"未建成：{c['tool']} 不存在（缺失记 SKIP，不记 PASS）"
        return row
    if os.path.getsize(path) == 0:
        row["verdict"] = "SKIP(not_built)"
        row["codes"] = ["NOT_BUILT"]
        row["why"] = f"工具 {c['tool']} 是空文件 ⇒ 没落地"
        row["evidence"] = f"未建成：{c['tool']} 是空文件"
        return row

    args = json_flags(path, cache)
    if cache.setdefault(("flag", path, "--criterion"), supports_flag(path, "--criterion")):
        args += ["--criterion", str(c["id"])]
    rc, out, err, note = run_proc(path, args, timeout)
    row["rc"] = rc
    if note.startswith("timeout"):
        row["verdict"] = "FAIL"
        row["codes"] = ["TIMEOUT"]
        row["why"] = f"跑批超时（{note}）——超时不是绿"
        row["evidence"] = f"跑批超时（{note}）——超时不是绿"
        return row
    if TRACEBACK_RE.search(err or ""):
        row["verdict"] = "FAIL"
        row["codes"] = ["CRASH"]
        row["why"] = f"工具崩溃 rc={rc}：Traceback（崩溃不证明判对）"
        row["evidence"] = f"工具崩溃 rc={rc}：{_short(err.splitlines()[-1] if err.strip() else err)}"
        return row
    if rc == 2 and not (out or "").strip() and "usage:" in (err or "").lower():
        row["verdict"] = "FAIL"
        row["codes"] = ["USAGE_ERROR"]
        row["why"] = "无参调用被当成用法错误（rc=2 usage）——接口不一致"
        row["evidence"] = ("接口不一致：无参调用被当成用法错误（rc=2 usage）——"
                           "判据工具必须支持「无参=自检/判定」模式")
        return row

    objs, scoped = select_objects(out, c["id"]) if (out or "").strip() else ([], False)
    obj = objs[0] if objs else None
    all_cids = all_cids_in(out or "")
    aggregate = any(cid != c["id"] for cid in all_cids)
    sibs = sibling_verdicts(out or "")
    all_green = all(v in GREEN_VERDICTS for v in sibs.values()) if sibs else True
    self_v = read_verdict(obj) if isinstance(obj, dict) else ""

    findings = structure_audit(obj, c["id"], rc, aggregate, all_green)
    if not scoped and len(objs) > 1:
        # 多个 JSON 却一个都不带 criterion 标记 ⇒ 无法确认哪份属于本判据（③④ 合并的根因）
        findings.append(dict(code="NO_SCOPE",
                             why=f"{len(objs)} 个 JSON 都没有 criterion 标记，无法归属到本判据"))
    row["codes"] = [f["code"] for f in findings]
    green = self_v in GREEN_VERDICTS
    self_red = self_v in ("RED", "FAIL", "FAILED", "ERROR")

    if green and not findings:
        row["verdict"] = "PASS"
        row["why"] = ("结构核对通过：自报 verdict 与 rc 一致，条目自报 == 实列，"
                      "每条有 id+ok，无致命端到端腿/incidents")
    elif self_red:
        row["verdict"] = "FAIL"
        row["why"] = f"工具自报 verdict={self_v}（rc={rc}）"
        if findings:
            row["why"] += "；且结构核对另有：" + "；".join(f"{f['code']}：{f['why']}" for f in findings)
    elif findings:
        row["verdict"] = "FAIL"
        row["why"] = "结构核对不通过：" + "；".join(f"{f['code']}：{f['why']}" for f in findings)
    else:
        # 既不是 PASS 也不是明确的 RED（或压根没有 verdict）：不可判 ⇒ 不算绿
        row["verdict"] = "FAIL"
        row["why"] = f"不可判（自报 verdict={self_v or '-'}，rc={rc}）⇒ 不许当通过"

    parts = [f"本条自报 verdict={self_v or '-'}", f"why={row['why']}"]
    if isinstance(obj, dict):
        s_rc = obj.get("rc")
        if isinstance(s_rc, int):
            parts.append(f"本条 rc={s_rc}")
    if aggregate:
        sib = sorted(x for x in all_cids if x != c["id"])
        parts.append(f"聚合进程 rc={rc}（同批还有判据 {sib}）")
    elif isinstance(rc, int):
        parts.append(f"进程 rc={rc}")
    if not scoped and len(objs) > 1:
        parts.append(f"无 criterion 标记，取首个 JSON（共 {len(objs)} 个）")
    if findings:
        parts.append("码 " + ",".join(row["codes"]))
    row["evidence"] = "；".join(parts)
    return row


def fmt_ids(ids, limit=5):
    ids = [str(x) for x in ids]
    if len(ids) <= limit:
        return ",".join(ids)
    return ",".join(ids[:limit]) + f"…(+{len(ids) - limit})"


def eval_negctl_gate(rows, tools_dir, timeout, cache):
    """判据⑦：对 ①–⑥ 逐条要 --negctl 的反例证据（按判据分开计数）。"""
    items = []
    for row in rows:
        cid = row["criterion"]
        path = os.path.join(tools_dir, row["tool"])
        if not row["exists"] or row["verdict"].startswith("SKIP"):
            items.append(dict(criterion=cid, code="SKIP", ok=None, n_negctl=0,
                              evidence=f"{row['name']}：工具未落地，无可判对象"))
            continue
        ok, code, ev, n_items = judge_negctl(path, cid, timeout, cache)
        items.append(dict(criterion=cid, code=code, ok=ok, n_negctl=n_items,
                          evidence=f"{row['name']}：{ev}"))

    if not items:
        return dict(criterion=7, name="⑦反例自证闸门", tool="(本 runner 自身)",
                    exists=True, rc=None, verdict="FAIL",
                    why="无可判对象：①–⑥ 一行都没跑，⑦ 不能凭空通过",
                    codes=["NO_TARGET"],
                    evidence="无可判对象：①–⑥ 一行都没跑，⑦ 不能凭空通过",
                    expect="①–⑥ 每条必须能 --negctl 注入故障并报红", items=[])

    judged = [i for i in items if i["ok"] is not None]
    bad = [i for i in judged if not i["ok"]]
    skipped = [i for i in items if i["ok"] is None]

    if bad:
        names = "、".join(f"{i['criterion']}（{i['code']}）" for i in bad)
        verdict = "FAIL"
        codes = sorted({i["code"] for i in bad})
        why = f"反例不合格 {len(bad)} 条：{names}"
        evidence = f"反例不合格 {len(bad)} 条：{names}"
    elif skipped:
        verdict = "SKIP(not_built)"
        codes = ["NOT_BUILT"]
        names = "、".join(str(i["criterion"]) for i in skipped)
        why = f"{len(skipped)} 条工具未落地（{names}），无法证明其反例——不可判≠通过"
        evidence = (f"可判 {len(judged)} 条全有反例；{len(skipped)} 条工具未落地（{names}），"
                    f"无法证明其反例——不可判≠通过")
    else:
        verdict = "PASS"
        codes = []
        why = f"①–⑥ 共 {len(judged)} 条，每条都在自己名下拿到 ≥1 条会红的负控"
        evidence = f"①–⑥ 共 {len(judged)} 条，--negctl 均报红（rc≠0 或 negctl 全 red）"

    # 逐条点名：判据号 = 码[本判据名下负控条数]（要求 3：按判据分开计数，不许合并成一个大数）
    detail = "；".join(f"{i['criterion']}={i['code']}[{i.get('n_negctl', 0)}条]" for i in items)
    return dict(criterion=7, name="⑦反例自证闸门", tool="(本 runner 自身)",
                exists=True, rc=None, verdict=verdict, why=why, codes=codes,
                evidence=evidence + " ｜按判据分开计数 " + detail,
                expect="①–⑥ 每条必须能 --negctl 注入故障并报红", items=items)


# ---------------------------------------------------------------- 输出
def emit(rows, tools_dir, only):
    green = sum(1 for r in rows if r["verdict"] == "PASS")
    red = sum(1 for r in rows if r["verdict"] == "FAIL")
    skip = sum(1 for r in rows if r["verdict"].startswith("SKIP"))
    if red:
        rc = 1
    elif skip:
        rc = 2
    else:
        rc = 0
    all_codes = []
    for r in rows:
        for c in (r.get("codes") or []):
            if c not in all_codes:
                all_codes.append(c)
    payload = dict(
        tool="step0-acceptance-7",
        ts=_dt.datetime.now().astimezone().isoformat(timespec="seconds"),
        tools_dir=tools_dir,
        only=only,
        criteria=[{k: r[k] for k in ("criterion", "tool", "exists", "rc", "verdict", "why", "codes", "evidence")}
                  for r in rows],
        summary=dict(total=len(rows), green=green, red=red, skipped=skip, rc=rc,
                     codes=all_codes),
    )
    return payload, rc, green, red, skip


def render_table(rows, payload):
    out = []
    out.append(f"STEP0 判据 ①–⑦ 跑批  {payload['ts']}")
    out.append(f"工具目录 {payload['tools_dir']}")
    w = (3, 26, 34, 6, 6, 17)
    head = (_pad("#", w[0]) + _pad("判据", w[1]) + _pad("工具", w[2]) + _pad("存在", w[3])
            + _pad("rc", w[4]) + _pad("判定", w[5]) + "凭什么（码 → 理由）")
    out.append(head)
    out.append("-" * (sum(w) + 60))
    for r in rows:
        rc = "-" if r["rc"] is None else str(r["rc"])
        codes = ",".join(r.get("codes") or []) or "-"
        out.append(_pad(str(r["criterion"]), w[0]) + _pad(r["name"], w[1]) + _pad(r["tool"], w[2])
                   + _pad("yes" if r["exists"] else "no", w[3]) + _pad(rc, w[4])
                   + _pad(r["verdict"], w[5]) + f"[{codes}] {r.get('why') or r['evidence']}")
    s = payload["summary"]
    out.append("")
    out.append(f"总判据 {s['total']} / 绿 {s['green']} / 红 {s['red']} / 跳过 {s['skipped']}"
               f"   ⇒ rc={s['rc']}（{'全绿' if s['rc'] == 0 else ('有红' if s['rc'] == 1 else '有跳过：不可判≠通过')}）")
    return "\n".join(out)


def main(argv=None):
    ap = argparse.ArgumentParser(description="STEP0 判据 ①–⑦ 统一跑批（⑦=反例自证闸门）")
    ap.add_argument("--json", action="store_true", help="输出单行 JSON（机器读）")
    ap.add_argument("--tools-dir", default=DEFAULT_TOOLS_DIR, help="判据工具所在目录（默认 <repo>/tools）")
    ap.add_argument("--only", default="", help="只跑指定判据，如 1,5,7")
    ap.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT, help=f"单工具超时秒数（默认 {DEFAULT_TIMEOUT}）")
    args = ap.parse_args(argv)

    only = [int(x) for x in args.only.replace(" ", "").split(",") if x.strip().isdigit()] if args.only else []
    if any(o < 1 or o > 7 for o in only):
        sys.stderr.write("E_BAD_ONLY: 判据编号只能是 1..7\n")
        return 3
    if 7 in only:  # ⑦ 的判据对象就是 ①–⑥，选 7 必须把它们一起跑
        only = sorted(set(only) | {1, 2, 3, 4, 5, 6})
    tools_dir = os.path.abspath(args.tools_dir)
    cache = {}

    rows = []
    for c in CRITERIA:
        if only and c["id"] not in only:
            continue
        rows.append(eval_criterion(c, tools_dir, args.timeout, cache))

    if not only or 7 in only:
        gate = eval_negctl_gate(rows, tools_dir, args.timeout, cache)
        if only and rows:
            gate["why"] += f"（--only 口径：⑦ 只覆盖本次跑了 {len(rows)} 条）"
            gate["evidence"] += f"（--only 口径：⑦ 只覆盖本次跑了 {len(rows)} 条）"
        rows.append(gate)

    payload, rc, green, red, skip = emit(rows, tools_dir, only or None)
    if args.json:
        print(json.dumps(payload, ensure_ascii=False))
    else:
        print(render_table(rows, payload))
    return rc


if __name__ == "__main__":
    sys.exit(main())
