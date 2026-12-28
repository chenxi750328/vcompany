#!/usr/bin/env python3
"""
stage-president-item.py — 层2·触发：任一 AG 判定某事件命中「总裁审批触发定义」时，
调本命令把事项推上总裁待办台队列。

这是『各 AG 自动触发上台机制』的统一入口。

数据源口径（2026-11-27 总裁令收口，三处一致）：
  · 本命令写 data/task-registry.jsonl（**唯一真源**，append-only）；queue 是兜底流，只在台账
    完全没有该 id 时才会被生成器用来建卡（打 source=legacy_queue）。
  · AG 不得直接写 reviews-site/data/pending-rulings.json（生成物，只有 auto-president-todo.py 能写）。
  · 层1·上台（auto-president-todo.py，定时/手动）读台账 + 兜底流，产出卡库存。
  · 口径全文 docs/02-org/总裁裁决台数据源单一真源_V1.md；判据 tools/_test-board-source-precedence.py。

用法：
  python3 tools/stage-president-item.py \
    --category HIGH_SEV_ANNOTATION_OPEN \
    --doc "TR2-IPD-review-package" --target 5 \
    --title "验收「及格线」到底在数什么？" \
    --note "【背景】…【要您裁】…【选项】…【VP 建议】…【签后效果】…" \
    --by "chenxiaoliu (QA)"

★ 绕法保质期（陈方弦 2026-11-29T13:32 §五，本件落法）：
  `--title` 已生效（9dcd993f 起三档来源词表 as-given / repaired(given) / rewritten(note) / rewritten(category)）。
  ⇒ 旧绕法「把标题塞进 --note 第一句，让 rewrite_title 从 note 里抽」**已失效，不要再用**：
    两套并存会互相覆盖 —— note 第一句会被当成 as-given 标题的一部分，与 --title 抢同一格。
  口径：**修法落地的那一次提交，必须同时把"绕法失效"写进同一处**；
        否则"能用"会一直比"该用"慢半步（旧绕法在文档和别人的记忆里还能活很久）。

REQ-013（总裁 2026-10-29「还是那个垃圾样」）：上台前自动质量校验
  1) 标题可读：无 seq 编号、无技术黑话（全大写机器 token / 文件路径 / 类别 id）、
     无 [触发·XXX] 前缀、长度 ≥ 8
  2) note 五要素：是什么(裁什么) / 背景 / 影响 / 选项 / 建议（缺要素自动补标准格式）
  3) 去重：(category,doc,target,title) 归一化 hash 对照队列 + 待办台，重复直接跳过
  4) 不合格 → 自动重写为标准格式（标题从 note 抽取 / 类别名兜底；note 补五段模板）
  5) 重写后仍不合格 → 拦截，不上台（exit 2）
  --dry-run：只打印将写入的行与校验结论，不写队列（测试 / 预演）

纪律：
  - 只 append 队列（幂等，id 去重由本脚本 + 上台脚本共同负责）
  - 不写 pending-rulings.json、不闭环、不签 reviewed_by、不发 IM
  - category 建议命中 president-approval-triggers.json 的 id；未命中给 WARNING 但仍推上
"""
import argparse
import hashlib
import importlib.util
import json
import os
import pathlib
import re
import sys
from datetime import datetime, timezone, timedelta

# TSK-GRV-0345：六段判据唯一实现（禁止本文件另写一份，口径漂移=再次漏卡）
_SPEC = importlib.util.spec_from_file_location(
    "ruling_six", pathlib.Path(__file__).with_name("ruling-six-sections.py"))
_ruling_six = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(_ruling_six)
SIX_ERR_CODE = _ruling_six.ERR_CODE

# TSK-GRV-0383 F6（总裁裁决项规范 V2 §3①，2026-12-03）：裁决项格式判据唯一真源。
# 本地 V1 format_gate 判据集（G1-G9）已删——V2 §0「一套判据函数三处共用，禁止各写一套」。
_SPEC_RUL = importlib.util.spec_from_file_location(
    "rul_item_gate", pathlib.Path(__file__).with_name("rul_item_gate.py"))
_rul_gate = importlib.util.module_from_spec(_SPEC_RUL)
_SPEC_RUL.loader.exec_module(_rul_gate)

# ★ 同一把尺：身份解析也走唯一实现（任何写法 → 唯一 ag_id；解析不了给候选）
_SPEC2 = importlib.util.spec_from_file_location(
    "_ag_identity", pathlib.Path(__file__).with_name("_ag_identity.py"))
_ag_identity = importlib.util.module_from_spec(_SPEC2)
_SPEC2.loader.exec_module(_ag_identity)

TZ = timezone(timedelta(hours=8))

# ★★ TSK-DEL-0731 AC2 第六层（实测才发现，且**不是我这单造成的**）：
#   15:02 落地的 40ff6e7d「流程两层模型：模版必填」让 task-register 硬性要求 process_template，
#   而 stage 侧从未传过它 ⇒ **15:02 起上台通道对所有人都是坏的**（每条都 E_NO_TEMPLATE rc=20）。
#   这正是 AC2 要治的病换个地方复发：检测/入口还在，出口被一个新闸堵死，而堵死表现为"没有新卡"。
#   ⇒ 上台口按触发类别挂默认模版（可在参数覆盖），并把选择打印出来（不静默）。
_TEMPLATE_BY_CATEGORY = {
    "GATE_SIGNOFF_GAP": "AUDIT-RECT",
    "AUDIT_REJECTED_NEEDS_RERULE": "AUDIT-RECT",
    "HIGH_SEV_ANNOTATION_OPEN": "WO-FIX",
    "CCB_UNRULED": "GOV-CHANGE",
    "BUDGET_COST_CHANGE": "BUDGET-REQ",
    "INDEPENDENT_REVIEW_ASSIGN": "GOV-CHANGE",
}
_DEFAULT_TEMPLATE = "GOV-CHANGE"
ROOT = "/home/cx/dptest"
# VP 2026-11-05 追加：测试沙箱化钩子（P0-c 依赖）。缺省回落生产路径，行为不变。
QUEUE = os.environ.get("STAGE_QUEUE", os.path.join(ROOT, "reports", "president-pending-queue.jsonl"))


def _queue_fingerprint(path=None):
    """队列文件的**域侧指纹**（size / mtime / sha256[:12]）。

    ★★ 2026-12-01T09:1x（陈方弦 P0 上报，我复现）：`--dry-run --amend/--supersede` **真的写了队列**，
       新建一条 queued 并把原行标 superseded，而输出仍印「DRY-RUN（未写队列）」。
       根因：`if _lineage:` 那段 append 在 dry-run 出口**之前**，且没看 a.dry_run。
    ★ 判据（他提，我采纳并做成机检）：
       **凡输出声明「我没做 X」，这句声明不能由工具自己给出，必须由 X 所在域给证据。**
       写盘类操作 ⇒ 报目标文件的 前后 mtime / size / hash；说「未写盘」就得证明「前后 hash 相同」。
       无痕迹与"抹掉了痕迹"同形 ⇒ 自证的「我没做」没有信息量。
    """
    p = path or QUEUE
    try:
        st = os.stat(p)
        with open(p, "rb") as f:
            _h = __import__("hashlib").sha256(f.read()).hexdigest()[:12]
        return {"path": p, "size": st.st_size,
                "mtime": __import__("datetime").datetime.fromtimestamp(st.st_mtime).isoformat(timespec="seconds"),
                "sha12": _h}
    except OSError:
        return {"path": p, "size": None, "mtime": None, "sha12": None}
TRIG = os.path.join(ROOT, "reports", "president-approval-triggers.json")
PENDING = os.environ.get("STAGE_PENDING", os.path.join(ROOT, "reviews-site", "data", "pending-rulings.json"))
# PB-20261104-VP-001 硬卡：不合格项进"待VP补全"队列（STAGE_FORMAT_FIX 可覆盖；测试沙箱化）
FORMAT_FIX_QUEUE = os.environ.get("STAGE_FORMAT_FIX", os.path.join(ROOT, "reports", "pending-format-fix.jsonl"))
# V5：提交日志（每次上台/去重命中都落一行，auto 统计 dup_count；STAGE_SUBMISSIONS 可覆盖）
SUBMISSIONS = os.environ.get("STAGE_SUBMISSIONS", os.path.join(ROOT, "reports", "stage-submissions.jsonl"))


def _coerce_options(value, where="--options"):
    """把 options 统一成 list —— 队列行里的 options 可能是**已解析的 list**
    （历史行/他席写入/JQ 直接给数组），也可能是 JSON 字符串。

    TSK-DEL-0469③（陈正齐 02:31 退回）：旧代码对 --amend/--supersede 取原行的 options
    后直接 json.loads()，遇 list 抛未捕获 TypeError ⇒ rc=1、无 JSON 输出、看起来像工具崩了。
    这里统一兜住：list 原样返回，字符串解析，其它类型抛 ValueError 由调用方转成明确错误码。
    """
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    if isinstance(value, list):
        return value
    if isinstance(value, dict):
        raise ValueError("%s 是对象不是数组（需要 [{label,detail}, …]）" % where)
    try:
        return json.loads(value)
    except (TypeError, ValueError) as e:
        raise ValueError("%s 既不是 JSON 数组也不是数组值（%s）" % (where, e))


def now_str():
    return datetime.now(TZ).isoformat(timespec="seconds")


def _commit_queue(reason=""):
    """队列「落盘即提交」（陈方瑟 2026-11-29T00:38 §三 实测：队列在 git 里几乎不存在）。

    实测数字：台账 data/task-registry.jsonl 有 463 个提交，而队列
    reports/president-pending-queue.jsonl 只有 12 个，最近一次 08b5ffd6(11-27 17:14)，
    之后工作区一直 M ⇒ 「待办台上现在有几张卡」任何人 git 都复算不出来，
    且队列是总裁裁决的唯一入口，它的变更史不可追溯。

    ★ 绝不做成阻塞式（同 AC⑥ 口径）：写盘成功 = 数据已在盘上；提交失败只记 ⚠，不抛、不改 rc。
      否则高频/并发写一遇 git index.lock 失败就拒写 ⇒ 丢队列行，比"史里没这一行"更坏。

    ★★ 陈方瑟 2026-11-29T01:40 §三：**"堆积的未提交行会被下一次 stage 一并提交，提交者记成陈小九"
       这句必须变成机检形态** —— 否则第一次补救提交会把几百行别人的行记成我的，
       而 **git 作者不可细分、队列行的 `by` 可细分**。
       ⇒ 本函数提交前先数"本次将被折叠的历史行按 by 分组"，>0 时把它写进 commit message：
         `折叠历史行：chenxiaojiu 12 / chenfangse 3 / …（共 N 行）`
       这样第一个读这条提交的人能看出"这不是一个人的一整天"，而不是从 git author 去猜。
    """
    try:
        _attrib = _pending_attribution()
    except Exception:
        _attrib = ""
    try:
        sys.path.insert(0, os.path.join(ROOT, "tools"))
        import write_commit
        _msg = "[TSK-DEL-0590] 队列落盘即提交 %s" % (reason or "")
        if _attrib:
            _msg += " ｜ " + _attrib
        r = write_commit.commit_ledger(QUEUE, message=_msg)
        if r.get("code") not in ("OK", "NO_CHANGE", "OUTSIDE_REPO", "UNTRACKED_BY_POLICY"):
            _log("[stage] ⚠ 队列已写但未提交（%s）—— 队列可追溯性暂缺一行" % r.get("code"))
    except Exception as e:                                     # 提交原语坏了也不许拖倒上台
        _log("[stage] ⚠ 队列提交原语异常：%s" % str(e)[:160])


def _pending_attribution():
    """队列里"尚未提交的历史行"按 by 分组（只数 git 里没有的那些行）。

    读法：`git diff --unified=0 -- <QUEUE>` 的新增行（`+{` 开头）里取 `"by"` 字段。
    返回 `折叠历史行：A n1 / B n2（共 N 行）`；没有未提交行时返回空串（多数情况）。
    """
    import subprocess
    try:
        r = subprocess.run(["git", "-C", ROOT, "diff", "--unified=0", "--", QUEUE],
                           capture_output=True, text=True, timeout=20)
        if r.returncode != 0:
            return ""
        add = [ln[1:] for ln in r.stdout.splitlines() if ln.startswith("+") and not ln.startswith("+++")]
        if not add:
            return ""
        counts = {}
        for ln in add:
            try:
                d = json.loads(ln)
            except Exception:
                continue
            who = str(d.get("by") or "(空)")
            who = who.split("/")[0]
            counts[who] = counts.get(who, 0) + 1
        if not counts:
            return ""
        top = sorted(counts.items(), key=lambda kv: -kv[1])
        return "折叠历史行：%s（共 %d 行）" % (" / ".join("%s %d" % (k, v) for k, v in top), sum(counts.values()))
    except Exception:
        return ""


def _log(msg="", end="\n"):
    """模块级日志（人读信息走 stderr）。

    ★ 2026-12-07 事故：main() 里定义了一个**嵌套** _log，但模块级还有两处调用（队列提交原语
    失败/异常的分支，约 178/180 行）。那些分支一走到就 `NameError: name '_log' is not defined`
    —— 而它们正是"队列已写但没提交"的兜底路径，于是**兜底自己崩了**，真正的错因被吞掉。
    这里补模块级别名：嵌套函数内部仍用自己的（局部遮蔽），模块级分支用这个。
    """
    print(msg, end=end, file=sys.stderr)


def _log_submission(task_id, status, legacy_id=""):
    """V5：提交日志（queued/duplicate 都落一行，auto 统计 dup_count）"""
    try:
        os.makedirs(os.path.dirname(SUBMISSIONS), exist_ok=True)
        row = {"ts": now_str(), "task_id": task_id, "status": status, "legacy_id": legacy_id}
        with open(SUBMISSIONS, "a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
    except Exception as e:
        _log(f"[stage] WARNING: 提交日志写入失败: {e}")


REGISTRY = os.environ.get("TASK_REGISTRY") or os.path.join(ROOT, "data", "task-registry.jsonl")


def _latest_registry_row(tid):
    """读台账最新一行（append-only：同 id 多行，最后一行生效）"""
    if not tid or not os.path.exists(REGISTRY):
        return None
    cur = None
    try:
        with open(REGISTRY, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    r = json.loads(line)
                except Exception:
                    continue
                if str(r.get("id")) == str(tid):
                    cur = r
    except Exception:
        return None
    return cur


def _verify_options_persisted(tid, opts):
    """TSK-DEL-0393 C22：落盘读回断言（校验通过 ≠ 数据落地）。

    入口 format_gate 认真校验了 --options，但 V5 组装 payload 时不带 options 键
    （老队列 251 行有 13 行含 options，现役主路径 0 行）⇒ 下游只能从 note 文本反推，
    反推失败就塞兜底「A：批准。/B：驳回。」。本函数在上台成功后读回台账最新行，
    label 逐条比对；不一致即返回问题列表（调用方 rc=20 退出）。
    """
    probs = []
    if not opts:
        return True, probs          # 无 --options 不在此断言（--options 必填，走前面校验）
    r = _latest_registry_row(tid)
    if not r:
        return False, ["C22: 落盘读回失败——台账里找不到 id=%s" % tid]
    got = r.get("options")
    if not got and isinstance(r.get("ruling"), dict):
        got = r["ruling"].get("options")
    if not got:
        probs.append("C22: 台账行 options 为空（ruling.options 也为空）——--options 被丢弃")
    else:
        try:
            want_labels = [str((o or {}).get("label", "")).strip() for o in opts]
            got_labels = [str((o or {}).get("label", "")).strip() for o in got]
            if want_labels != got_labels:
                probs.append("C22: options label 集合不一致：入参 %s vs 落盘 %s" % (want_labels, got_labels))
        except Exception as e:
            probs.append("C22: options 结构不可比对: %s" % e)
    return (not probs), probs


def known_categories():
    if not os.path.exists(TRIG):
        return {}
    try:
        with open(TRIG) as f:
            d = json.load(f)
        return {c.get("id"): c for c in d.get("categories", []) if c.get("id")}
    except (json.JSONDecodeError, OSError):
        return {}


def slug(s):
    s = re.sub(r"[^A-Za-z0-9]+", "-", str(s)).strip("-").upper()
    return s[:40] or "ITEM"


def _norm(s):
    return re.sub(r"\s+", " ", str(s or "")).strip().lower()


# ---------------- REQ-013 质量校验 ----------------

# 标题里的技术黑话特征：全大写多段机器 token（GATE_SIGNOFF_GAP / verified_by_ag 类）
_JARGON_TOKEN = re.compile(r"[A-Za-z][A-Za-z0-9]*(?:_[A-Za-z0-9]+)+")
# 裸文件路径（以扩展名结尾的斜杠路径）
_FILEPATH = re.compile(r"[\w./-]+\.(?:json|jsonl|md|py|html)(?:\s|$)")
# seq 编号
_SEQ = re.compile(r"(?:^|[\s(（])seq\s*=|\bseq\d+\b", re.I)
# [触发·XXX] 前缀
_TRIGGER_PREFIX = re.compile(r"^\s*\[[^\]]{0,24}\]\s*[·.．]")
# 截断 id（RUL-SEQ... / 以 / 结尾的 id）
_TRUNC_ID = re.compile(r"\b[A-Z][A-Z0-9-]{6,}(?:-[\w/]{0,12})?/$")


def title_problems(t):
    """返回问题列表；空列表 = 可读。判据：REQ-013 总裁怒斥三项 + 最小可读性。"""
    t = str(t or "").strip()
    probs = []
    if len(t) < 8:
        probs.append("标题过短(<8字)")
        return probs
    if _SEQ.search(t):
        probs.append("含 seq 编号")
    if _TRIGGER_PREFIX.search(t):
        probs.append("含 [触发·XXX] 前缀")
    if _JARGON_TOKEN.search(t):
        m = _JARGON_TOKEN.search(t)
        probs.append(f"含技术黑话 token「{m.group(0)}」")
    if _FILEPATH.search(t):
        probs.append("含裸文件路径")
    if _TRUNC_ID.search(t):
        probs.append("含截断 id")
    return probs


def note_problems(n):
    """五要素检查。裁=是什么/要您裁；其余按字面。返回缺失要素列表。"""
    n = str(n or "")
    missing = []
    if "裁" not in n:
        missing.append("是什么/要您裁")
    if "背景" not in n:
        missing.append("背景")
    if "影响" not in n and "不裁会怎样" not in n:   # V2 同义词（裁决卡 V2 用【不裁会怎样】）
        missing.append("影响")
    if "选项" not in n:
        missing.append("选项")
    if "建议" not in n and "决策建议" not in n:      # V2 同义词（V2 用【决策建议】）
        missing.append("建议")
    return missing


def _extract_json_object(text: str) -> dict:
    """TSK-DEL-0657（陈方弦 2026-11-28T05:51 报缺陷）：从**可能带前言**的 stdout 里取第一个 JSON 对象。

    事故形态：`task-register.py` 近期新增了一行前言
    `[test-cases] 建单时按 acceptance_criteria 落 N 条用例（避免执行者无法自愈）`
    打在 JSON **之前**，而 classify_register_result 用 `json.loads(整段 stdout)` ⇒ 解析失败 ⇒
    task_id='' ⇒ rc=0 仍走 registered 分支 ⇒ **先写队列行、后 C22 报「找不到 id=」**
    ⇒ 使用方看到「写成功却报失败」去重试 ⇒ 每重试一次多一条空 task_id 行、多一张重复卡
    （实测队列 376 行里空 task_id 98 行 = 26%，且自我放大）。

    口径：判据只认「能不能取到 id」，不认「stdout 是否恰好是一整段 JSON」——
    日志/前言是给人看的，解析不该因为多一行字就整条判据失效。
    """
    s = text or ""
    dec = json.JSONDecoder()
    i = s.find("{")
    while i >= 0:
        try:
            obj, _end = dec.raw_decode(s[i:])
        except ValueError:
            obj = None
        if isinstance(obj, dict):
            return obj
        i = s.find("{", i + 1)
    return {}


def guard_registered_id(outcome: str, task_id: str):
    """TSK-DEL-0657 AC②：registered 但 task_id 为空 ⇒ 返回问题串（调用方须非 0 退出），否则 None。

    为什么抽成纯函数：这条守卫必须能被机判（不必起子进程），
    且它必须在「写 QUEUE 行」与「打印 [stage] queued 成功标志」**之前**被调用 ——
    原先的错误形态正是「先写行、后报错」，写半条比不写更坏。
    """
    if outcome == "registered" and not str(task_id or "").strip():
        return ("register 返回 rc=0 但解析不到 id（stdout 可能带了前言/日志行）"
                "—— 拒绝写半条队列行，也不打印 [stage] queued 成功标志")
    return None


def classify_register_result(rc: int, stdout: str) -> dict:
    """把 task-register 的返回码 + 输出，判成 {outcome, task_id, problems}。

    2026-11-21（VP 复核③）：这段逻辑原先埋在 main() 里，**没有测试文件可跑**，
    于是「rc=10/20 契约没引入新问题」只能靠读代码 → 记「未验」。
    抽成纯函数后，tools/test-stage-rc-contract.py 可以逐分支断言。

    关键区分：rc=1 历史上**既表示去重命中、也表示校验失败**。
    混判会把校验失败打印成 `DUP（去重命中）id= `（空 id）⇒ 卡片看着"重复了"，其实没上台。
    判据只认 message：「去重失败」/「已存在」→ duplicate；其余 → rejected（并带真实缺字段）。
    """
    out = {"outcome": "unknown", "task_id": "", "problems": [], "raw_message": ""}
    # TSK-DEL-0657：用「取第一个 JSON 对象」替代 json.loads(整段)，容忍 task-register 的前言行
    result = _extract_json_object(stdout)
    out["raw_message"] = str(result.get("message") or "")
    out["task_id"] = (result.get("result") or {}).get("id") or result.get("id", "") or ""
    if not out["task_id"]:
        # TSK-DEL-0657 A5b：去重命中的 id 只在 message 里（「已存在: TSK-DEC-0001」），结构化字段为空。
        # 不兜这一手，duplicate 分支照样打 `DUP（去重命中）id=` 空 id —— 与本次修的缺陷同一族。
        _m = re.search(r"\bTSK-[A-Z]+-\d+\b", out["raw_message"])
        if _m:
            out["task_id"] = _m.group(0)
    if rc == 0:
        out["outcome"] = "registered"
        return out
    if rc == 1:
        msg = out["raw_message"]
        if "去重失败" in msg or msg.startswith("已存在"):
            out["outcome"] = "duplicate"
        else:
            out["outcome"] = "rejected"
            out["problems"] = [ln.strip(" ❌\n") for ln in msg.splitlines() if ln.strip().startswith("❌")] or [msg]
        return out
    out["outcome"] = "error"
    out["problems"] = [out["raw_message"] or f"task-register rc={rc}"]
    return out


def dedup_key(category, doc, target, title):
    h = hashlib.sha256()
    for p in (category, doc, target, title):
        h.update(_norm(p).encode("utf-8"))
        h.update(b"\n")
    return h.hexdigest()[:16]


def _is_on_board(stage_id, row=None):
    """TSK-DEL-0469：该 stage 行的卡是否已出现在总裁待办台（= 已上板，不可 amend）。"""
    try:
        pr = json.load(open(PENDING, encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return False
    items = []
    for k in ("president_items", "incomplete_items", "items"):
        items.extend(pr.get(k) or [])
    _hash = ((row or {}).get("quality") or {}).get("hash")
    for it in items:
        if not isinstance(it, dict):
            continue
        if str(it.get("id")) == str(stage_id):
            return True
        if _hash and str((it.get("quality") or {}).get("hash") or "") == _hash:
            return True
    return False


def _norm_ws(t):
    return " ".join(str(t or "").split())


def dedup_content_diff(stage_id, note, queue_path=None):
    """★ 陈方弦 2026-11-29T04:19 之后的第二刀：**去重键不含正文**（`dedup_key(category, doc, target, title)`），
    于是「同一件事的第 N 版」与「同一件事」在去重上同形 —— supersede 专门为版本设计，而 DUP 报出来的是**旧那一条**。

    实测（同一次会话）：hash 全是 `4e1ee8e22e5b0f61` 的四行，note 长度 825 / 1171 / 1180 / **1580** 字 ——
    正文全不同，hash 全相同 ⇒ 若按 DUP 给的 id 去读，读到的是**旧前提**（"无 ac_clause 可增补"那个已被推翻的版本）。

    本函数不改去重键（改键会让历史行的 hash 全部失效），只在 DUP 命中时**核一遍正文**：
    返回 same=True 才是幂等成功；False ⇒ 这是第 N 版，必须点明引用哪一行。
    """
    qp = queue_path or QUEUE
    want = _norm_ws(note)
    rows = []
    try:
        with open(qp, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    r = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if str(r.get("id")) == str(stage_id) or str(r.get("task_id")) == str(stage_id):
                    rows.append(r)
    except OSError:
        return {"found": False, "same": None, "why": "队列不可读 ⇒ 不可判"}
    if not rows:
        return {"found": False, "same": None, "why": "同键行在队列里找不到 ⇒ 不可判（不是相同）"}
    same = [r for r in rows if _norm_ws(r.get("note")) == want]
    newest = rows[-1]
    # ★★ 2026-11-29T15:1x（陈方弦 12:26 §二 补的一刀，实测成立）：**空正文不构成"同一件事"的证据**。
    #   事故形状：队列里最大的一组 18 行，正文全是空串 ⇒ `_norm_ws("")==_norm_ws("")` ⇒ same=True
    #   ⇒ 18 行互相判成「幂等成功」。空正文组比异文组更危险：它连"内容不同"都看不出来。
    #   口径：**至少一侧正文为空 ⇒ same=None（不可判）**，与 UNJUDGEABLE:NO_SIGNED_AT_SHA 同族 ——
    #   空正文 ≠ 相同正文；"不可判"也不是"不通过"。
    if not want.strip() or not str(newest.get("note") or "").strip():
        return {"found": True, "same": None,
                "rows_with_key": len(rows),
                "incoming_len": len(note or ""), "existing_len": len(newest.get("note") or ""),
                "newest_id": newest.get("id"), "newest_task_id": newest.get("task_id"),
                "newest_status": newest.get("status"),
                "identical_row": None,
                "why": ("同键行存在，但%s正文为空 ⇒ **不可判**（空正文 ≠ 相同正文；也不是不通过）"
                        % ("本次" if not want.strip() else "已有"))}
    return {"found": True, "same": bool(same),
            "rows_with_key": len(rows),
            "incoming_len": len(note or ""), "existing_len": len(newest.get("note") or ""),
            "newest_id": newest.get("id"), "newest_task_id": newest.get("task_id"),
            "newest_status": newest.get("status"),
            "identical_row": (same[0].get("id") if same else None),
            "why": ("同键且正文一致 ⇒ 幂等成功" if same else
                    "同键但正文不同 ⇒ **这是第 N 版，不是幂等成功**；按本 id 会读到旧前提")}


def existing_dedup_status():
    """返回 {id: status} —— 队列末行 + 台面/归档的卡状态。

    ★ 2026-11-29T16:5x：去重需要知道"命中的那张卡还活着吗"。
      实测坑：我的卡被血缘置 superseded 后再上台，DUP 静默挡掉 ⇒ 请求被吞，台上永远看不到。
    """
    out = {}
    try:
        if os.path.exists(QUEUE):
            for line in open(QUEUE, encoding="utf-8"):
                line = line.strip()
                if not line:
                    continue
                try:
                    r = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if r.get("id"):
                    out[str(r["id"])] = str(r.get("status") or r.get("state") or "")
    except OSError:
        pass
    try:
        pr = json.load(open(PENDING, encoding="utf-8"))
        for key in ("president_items", "incomplete_items", "archived_items", "items"):
            for it in (pr.get(key) or []):
                if isinstance(it, dict) and it.get("id"):
                    out[str(it["id"])] = str(it.get("status") or it.get("state") or "")
    except (OSError, ValueError):
        pass
    return out


def existing_dedup_states():
    """返回 (hashes, titles) 两集合：队列 + 总裁待办台现存事项。"""
    hashes, titles = set(), set()
    if os.path.exists(QUEUE):
        for line in open(QUEUE, encoding="utf-8"):
            line = line.strip()
            if not line:
                continue
            try:
                r = json.loads(line)
            except json.JSONDecodeError:
                continue
            if r.get("quality", {}).get("hash"):
                hashes.add(r["quality"]["hash"])
            hashes.add(dedup_key(r.get("category"), r.get("doc"), r.get("target"), r.get("title") or r.get("note")))
            if str(r.get("title") or "").strip():
                titles.add(_norm(r["title"]))
    try:
        pr = json.load(open(PENDING, encoding="utf-8"))
        # 真源字段是 president_items（历史误读 items → 台面去重失效，G-001 刷屏）
        board_items = []
        if isinstance(pr.get("president_items"), list):
            board_items.extend(pr["president_items"])
        if isinstance(pr.get("incomplete_items"), list):
            board_items.extend(pr["incomplete_items"])
        if isinstance(pr.get("items"), list):
            board_items.extend(pr["items"])
        for it in board_items:
            if not isinstance(it, dict):
                continue
            title = it.get("title") or it.get("note") or ""
            if str(title).strip():
                titles.add(_norm(title))
            # 台面卡也进 hash，避免同 category+doc+target+title 反复上台
            hashes.add(dedup_key(
                it.get("category") or it.get("trigger_category"),
                it.get("doc"),
                it.get("target"),
                title,
            ))
            # 稳定根因键：忽略 title 措辞差异，同 category+doc+target 视为已上台
            hashes.add(dedup_key(
                it.get("category") or it.get("trigger_category") or "GATE_SIGNOFF_GAP",
                it.get("doc"),
                it.get("target"),
                "",
            ))
    except (OSError, json.JSONDecodeError):
        pass
    return hashes, titles


_JARGON = re.compile(r'(RUL-[A-Z-]+|TSK-[A-Z-]+|/home/|/[A-Za-z0-9_.-]+|\.py\b|\.jsonl|seq\s*\d+|HLD|SR-\d+|AR-\d+)')


def _sanitize_title(t):
    """把机器字段从候选标题里剔掉（含卡号/路径/扩展名/seq）。

    ★★ 2026-11-29 01:19（VP 1172，他连踩 5 次 rc=20）：`rewrite_title` 的类别兜底把
    `--doc` 的**末段**（往往就是 `TSK-DEC-0688`）拼进了标题，然后被 G1 的"含机器字段"判据拦下
    —— **校验器问『用户写的 title 干净吗』，而它拿到的是重写器写的 title。**
    ⇒ 兜底产物必须自己先过同一把尺；否则工具会稳定地拒绝自己刚生成的东西。
    """
    return _JARGON.sub("", str(t or "")).strip(" （）()，,、:：-—")


def repair_title(given):
    """把**用户给的标题**修到合格：去掉 seq / [触发·X] 前缀 / 技术黑话 token / 截断 id。

    ★★★ 陈方弦 2026-11-29T04:52 §二/§五：他给了 `--title`，件把它换成
      「门禁签字缺口：这一项请您裁定」——**类别兜底串**，而去重键是拿它算的
      （`e574a03d5e94884e` 逐字命中），于是兜底串等价于"每个类别只能有一张卡"，
      而报的理由是"已存在"，不是"这一类已经有一张"。
    ⇒ 判据：**你给的东西即使不合格，也先修它；修不好才换别人的。**
      换掉的理由不是"它不合格"，而是"修完仍不合格"——两者处置人不同。
    返回 (修复后标题, 仍存在的问题列表)；问题非空 ⇒ 修复失败。
    """
    t = str(given or "").strip()
    t = _TRIGGER_PREFIX.sub("", t)          # [触发·X] 前缀
    t = _SEQ.sub(" ", t)                    # seq 编号
    t = _JARGON_TOKEN.sub(" ", t)           # 带下划线的英文 token（技术黑话）
    t = _FILEPATH.sub(" ", t)               # 裸文件路径
    t = _TRUNC_ID.sub(" ", t)               # 截断 id（6+hex…）
    t = re.sub(r"\s{2,}", " ", t).strip(" （）()，,、:：-—·")
    return t, title_problems(t)


def rewrite_title(title, note, cat_name, doc):
    """标题来源的**优先级就是这里写的顺序**：`--title` → note 抽取 → 类别兜底。

    合格判据 = `title_problems(t)` 为空（**唯一判据，别处不再另判**）。
    ★ 2026-11-29T12:55（arch §三）：help 原写"不合格会被自动重写"，
      读者会以为"合格"是走 `--title` 的充分条件 —— 而旧实现里它连必要条件都不是。
      返回的 `source` 现在有四值：`as-given` / `rewritten(note)` / `rewritten(category)` / `as-is`。

    标题不合格 → 从 note 抽可读问题；再不行用类别名兜底。返回 (新标题, 来源)。

    ★ 兜底**不再把 `--doc` 拼进标题**（那是 VP 1172：重写产物被 G1 拦下的根因）。
      `doc` 仍留给 note 模板使用，不参与标题生成。
    """
    note = str(note or "")
    # ★★★ 陈方弦 2026-11-29T04:52 §二：**`--title` 只排在最后一行 ⇒ 它是"最后一个才被问的人"。**
    #   他实测：给了 `--title` 照样被换成「门禁签字缺口：这一项请您裁定」，
    #   于是 `dedup_key` 算的是**兜底串**（e574a03d5e94884e），不是"你给的东西"——
    #   而台面 `--category` 是纪律要求必带 ⇒ `cat_name` 有值 ⇒ 兜底串 14 字 ≥10 ⇒ `:543` 必然 return
    #   ⇒ **在你那条命令形状里 `--title` 是死参数**（help 却写"不合格会被自动重写"，反向承诺）。
    #   判据：**用户显式给的值是"第一个才被问的人"；他能给却被排在兜底之后，等于给了他一个假开关。**
    _given = (title or "").strip()
    if _given:
        _g = _sanitize_title(_given)[:60]
        if not title_problems(_g):
            return _g, "as-given"
        _r, _rp = repair_title(_given)
        if _r and not _rp:
            return _r[:60], "repaired(given)"
    m = re.search(r"【要您裁】[:：]?\s*(.+?)(?:【|$)", note, re.S)
    cands = []
    if m:
        cands.append(m.group(1).strip().split("。")[0].split("；")[0])
    for sent in re.split(r"[。；！？!?\n]", note):
        s = sent.strip()
        if 8 <= len(s) <= 60:
            cands.append(s)
            break
    for c in cands:
        c = _sanitize_title(c)[:60]
        if not title_problems(c):
            return c, "rewritten(note)"
    if cat_name:
        t = _sanitize_title(cat_name) + "：请裁"
        if len(t) < 10:                       # G1 要求 ≥10 字；兜底也要够长
            t = _sanitize_title(cat_name) + "：这一项请您裁定"
        if not title_problems(t):
            return t, "rewritten(category)"
    return (title or "").strip(), "as-is"


def rewrite_note(note, title, cat_name, doc, target, by, options):
    """note 缺五要素 → 补标准五段。返回 (新note, 补了哪些)。"""
    note = str(note or "").strip()
    missing = note_problems(note)
    if not missing:
        return note, []
    if not note:
        note = f"{cat_name or '总裁审批事项'}：{doc}（target={target}，触发方={by}）"
        missing = note_problems(note)
    # note 原文保留一次：含「背景」字样直接作首块，否则套【背景】
    blocks = [note if "背景" in note else f"【背景】{note}"]
    if "裁" not in "\n".join(blocks):
        blocks.append(f"【要您裁】{title or '是否批准该事项'}")
    opts = []
    if options:
        try:
            oj = _coerce_options(options, "options")      # TSK-DEL-0469③：list 也认
            if isinstance(oj, list) and oj:
                opts = [str(o.get("label") if isinstance(o, dict) else o) for o in oj]
        except (ValueError, TypeError):
            pass
    if not opts:
        opts = ["A：批准", "B：驳回", "C：缓议"]
    if "选项" not in "\n".join(blocks):
        blocks.append("【选项】" + " / ".join(opts))
    if "建议" not in "\n".join(blocks):
        blocks.append(f"【VP 建议】无默认建议，请总裁裁（触发方={by}）")
    if "影响" not in "\n".join(blocks):
        blocks.append("【影响】不裁则该门禁/流程保持现状（缺口持续）")
    return ("\n".join(blocks)).strip(), missing


# [已删 · TSK-GRV-0383 F6] 本地 V1 判据集 format_gate(G1-G9) + _strip_key 已移除（2026-12-03）。
# 判据唯一真源 = tools/rul_item_gate.py::check（总裁裁决项规范 V2 §3①「一套判据函数三处共用，禁止各写一套」）。
# 调用点在「质量校验 2.5」处已改调 _rul_gate.check。V1 G1-G9 与统一判据的已知差异（留痕，供第二席复核）：
#   统一判据覆盖：六段在位、选项非空+每项「选完会发生什么/后果」+执行人、label 唯一、推荐项或建议；
#   V1 曾在本地额外卡而统一判据不卡：标题 10-120 字与黑话（入口「质量校验 1」标题管道已先卡）、
#     label 4-60 字、detail≥12 字、G3 note【选项】与 --options 一致性、G5 影响套话、G7 要您裁套话、G9 前缀互斥。
#   若总裁侧需要恢复上述任一条，必须加进统一判据（rul_item_gate.py），不得在本文件另写一套（V2 §0）。


def _precheck_queues():
    """队列路径的**存在性/类型**前置闸（陈方弦 2026-11-28T13:35 抓的 rc=1 Traceback）。

    他实测：STAGE_QUEUE 指向一个**目录** ⇒ `open()` 抛 IsADirectoryError ⇒ rc=1 + traceback。
    非契约码（0/10/20/22 都不是）⇒ 调用方按契约码分档时只能读成"未知失败"，而真相是"配置指错了"。

    语义（照他的判词，也照今晚同族的口径）：
      · 路径**不存在** = 队列还是空的（合法）⇒ 放行，按空集处理
      · 路径存在但**不是普通文件** 或 不可读 = **配置错** ⇒ fail-closed，rc=22（未落盘）+ 明确原因
    理由：把"读不到"当空集 ⇒ **去重失效** ⇒ 同一议题重复上台（今晚 62 项超软上限的一条成因）。
          **"读不到"与"没有"在代码里长得一样，但一个是配置错了、一个是真没有；
           把后者当默认，等于让配置错误静默通过。**
    另：**crash 不是一种状态，它是"没有状态"** —— 所以这里必须给出契约码，而不是让 traceback 出去。
    """
    bad = []
    for label, path in (("STAGE_QUEUE", QUEUE), ("STAGE_FORMAT_FIX", FORMAT_FIX_QUEUE)):
        if not os.path.exists(path):
            continue                      # 真空集：合法
        if not os.path.isfile(path):
            kind = "目录" if os.path.isdir(path) else "非普通文件"
            bad.append((label, path, "%s（不是文件）" % kind))
            continue
        try:
            with open(path, encoding="utf-8") as _f:
                _f.read(1)
        except OSError as e:
            bad.append((label, path, "不可读：%s" % e))
    return bad


def _verify_ref(ref):
    """在**队列 + 台面**里按所有 id 字段找 ref，返回命中清单（含命中在哪个字段）。

    ★ 陈方弦 2026-11-29T13:13 §一①：他先猜「按回执 id grep 会 0 命中」，实测**能**命中 ——
      但那是走 `task_id` 字段；而同一行还有行 id（`RUL-SEQ-…`）与卡 id（`TSK-DEC-…`）。
      **同一件事有三个名字，按不同字段建索引的消费者会把它算成三件事。**
      ⇒ 复核命令不许只认一个字段，且必须**说出命中的是哪个字段**（否则"查到了"与"查错了"同形）。
    """
    ref = str(ref or "").strip()
    hits = []
    # 队列
    try:
        for i, ln in enumerate(open(QUEUE, encoding="utf-8")):
            ln = ln.strip()
            if not ln:
                continue
            try:
                row = json.loads(ln)
            except json.JSONDecodeError:
                continue
            for k in ("id", "task_id", "stage_id", "ref", "target"):
                if str(row.get(k) or "") == ref:
                    hits.append({"where": "queue", "line_no": i + 1, "field": k,
                                 "id": row.get("id"), "task_id": row.get("task_id"),
                                 "category": row.get("category"), "doc": row.get("doc"),
                                 "by": row.get("by"), "ts": row.get("ts")})
                    break
    except OSError:
        pass
    # 台面
    try:
        pr = json.load(open(PENDING, encoding="utf-8"))
        items = []
        for _k in ("president_items", "incomplete_items", "items"):
            if isinstance(pr.get(_k), list):
                items.extend(pr[_k])
        for it in items:
            for k in ("id", "task_id", "stage_id", "ref", "target"):
                if str((it or {}).get(k) or "") == ref:
                    hits.append({"where": "board", "field": k, "id": it.get("id"),
                                 "task_id": it.get("task_id"), "category": it.get("category"),
                                 "doc": it.get("doc")})
                    break
    except (OSError, json.JSONDecodeError):
        pass
    return hits


def _cmd_verify(a):
    ref = a.verify
    hits = _verify_ref(ref)
    ok = bool(hits)
    if a.json:
        print(json.dumps({"verify": ref, "verified": ok, "hits_n": len(hits), "hits": hits,
                          "ts": now_str()}, ensure_ascii=False))
    else:
        print("[stage --verify] ref=%s ⇒ %s（命中 %d 处）"
              % (ref, "**已上台**" if ok else "**没有这一行**", len(hits)))
        for h in hits:
            print("   %-5s 字段=%-8s 行id=%s 卡id=%s category=%s doc=%s%s"
                  % (h.get("where"), h.get("field"), h.get("id"), h.get("task_id"),
                     h.get("category"), h.get("doc"),
                     (" line=%d" % h["line_no"]) if h.get("line_no") else ""))
        if len(hits) > 1:
            print("   ⚠ 同一件事命中 %d 处（不同字段/不同层）⇒ 按某个字段建索引的消费者会把它算成多件事" % len(hits))
    return 0 if ok else 3


def main():
    ap = argparse.ArgumentParser(description="把『必须总裁批』事项推上待办台队列（层2·触发，含 REQ-013 质量校验）")
    # TSK-DEC-0420（总裁裁 A，2026-11-22 18:47）：类别必须是触发定义里的 id。
    # choices 由 reports/president-approval-triggers.json 生成，不手抄常量 ——
    # 定义文件改了，这里自动跟着变；未知类别由 argparse 直接拒（退出码 2）。
    _cats_for_arg = sorted(known_categories().keys())
    ap.add_argument("--category", required=False, choices=_cats_for_arg or None,
                    metavar="CATEGORY",
                    help="触发类别 id（由 reports/president-approval-triggers.json 生成："
                         + ("、".join(_cats_for_arg) if _cats_for_arg else "定义文件缺失，跳过 choices 校验") + "）")
    ap.add_argument("--doc", required=False, help="关联文档 / 卡片 doc（--amend/--supersede 时可省略，取原行值）")
    ap.add_argument("--target", default=None, help="关联 seq / target 编号（可选）")
    ap.add_argument("--title", default="",
                    help="【建议必填·人话】一句话问题：请总裁裁什么（例：『functional_metrics 按哪个口径裁？』）。"
                         "禁止传机器字段（类别 id / 文件路径 / 截断句）。不合格会被自动重写，重写不了则拦截。")
    ap.add_argument("--options", required=False,
                    help="【必填（普通 stage）】JSON 数组：真实可选项，≥2个，每个含 label+detail。"
                         "形如 [{\"label\":\"A：...（推荐）\",\"detail\":\"一句话解释\"},{\"label\":\"B：...\",\"detail\":\"一句话解释\"}]。"
                         "不填=拒绝提交。总裁看不懂=VP失职（PB-20261104-VP-001）。")
    ap.add_argument("--note", default="", help="背景 + 建议方向（结构化：【背景】【要您裁】【选项】【VP 建议】【签后效果】；缺要素自动补标准格式）")
    # ★ TSK-DEC-0800 ①（总裁 12-01 要求：recommendation 必须是一句可执行建议）：
    #   卡面 `recommendation` 此前**没有写入通道** —— 队列行里没有这个键，
    #   于是 auto-president-todo.py 只能回退模板「看下方背景与选项后裁。」（0800 实测如此）。
    #   此处开一个**只增不改**的口：给了就落行，不给就不落键（旧流程零变化）。
    ap.add_argument("--recommendation", default="",
                    help="卡片【决策建议】：一句可执行建议（逐字印在待办台 recommendation 字段；不给=下游印模板套话）")
    ap.add_argument("--by", required=False, help="触发方 AG 席位（如 chenxiaoliu (QA)）；--amend/--supersede 时可省略")
    # ★ TSK-DEL-0731 AC2（VP 12:13 §二②）：`--by governance-enforce.py` 每轮 rc=20，
    #   stage-failures.jsonl 里该 caller 累计 3273 行 —— 检测有了、出口没有。
    #   ⇒ 机器代账**要支持，但不许静默顶替人**：必须同时写 --on-behalf-of <ag_id>（替谁记这笔账），
    #     台账落 dispatcher=该 ag_id + by_machine=<机器件名>，两个字段都在，"谁触发的"不会丢。
    ap.add_argument("--process-template", dest="process_template", default="",
                    help="流程模版（枚举由 tools/flow_snapshot.py 提供（本件不直读快照））；缺省按触发类别自动选")
    ap.add_argument("--on-behalf-of", dest="on_behalf_of", default="",
                    help="机器代账时必填：这台机器替哪个 ag_id 记账（--by 为 *.py/*.sh 时强制）")
    # ===== TSK-DEL-0469：上板前可修订（--amend），上板后只能 --supersede 并留血缘 =====
    ap.add_argument("--amend", default=None, metavar="STAGE_ID",
                    help="修订一张**尚未上板**（队列里 queued、总裁台看不到）的裁决卡：只传要改的字段，"
                         "其余取原行；原行 append 一条 status=superseded + superseded_by=<新版本>（不删行）")
    ap.add_argument("--supersede", default=None, metavar="STAGE_ID",
                    help="顶替一张**已上板**的裁决卡（必须配 --reason）：原行 append 标记 superseded_by，"
                         "新行带 supersedes=<原 id>；用于『原选项不可执行』，避免总裁白裁一轮")
    ap.add_argument("--reason", default="", help="--supersede 必填：一句话说明原卡为何不可用（写进血缘）")
    ap.add_argument("--withdraw", default=None, metavar="STAGE_ID",
                    help="**append-only 退役**一张不再需要的队列卡（误写/无需再裁）：追加一行 "
                         "status=withdrawn + by 署名 + reason，投影器据此把卡从台面撤下。"
                         "这不是「再制造一条多余记录」—— 多余记录是 status=queued（会在台上多一份菜单），"
                         "退役行是 status=withdrawn（把菜单撤下），两者在投影器里的处置相反。")
    ap.add_argument("--witness-seat", dest="witness_seat", default="",
                    help="自领单（owner_seat==dispatcher）时的见证席 ag_id（签 executor 的一方）")
    ap.add_argument("--owner", default="",
                    help="真实执行席（clone_id）。不传则落 owner_unresolved 并标 owner_is_default=true（0685）—— "
                         "「默认写 VP」是历史缺陷：不管谁的事都挂 VP 名下，责任字段从出生就是假的（2026-11-21 实测 178/341 挂他名下）")
    ap.add_argument("--backfilled-from", default=None,
                    choices=["card_only", "drafted_only"],
                    help="回填来源标记（VP 2026-11-21 批）：card_only=台面有卡台账无行；"
                         "drafted_only=只有建单草稿无交付。必须与 --evidence 成对出现，缺一拒写")
    ap.add_argument("--evidence", default=None,
                    help="回填凭证路径（必须真实存在）。写个不存在的路径比没写更坏 —— 它看起来有凭证")
    ap.add_argument("--sandbox-applied", action="store_true", help=argparse.SUPPRESS)
    ap.add_argument("--sandbox", default=None, metavar="DIR",
                    help="测试隔离：把**所有写路径**（队列/台面/格式修复队列/提交日志/台账）"
                         "一次性指到 DIR 并重启自身。"
                         "存在理由（2026-11-21 实证）：这些路径各自有 env 覆盖，但测试时只设了其中一个，"
                         "其余仍写生产 —— **半隔离比不隔离更危险，因为它让人以为已经隔离了**")
    ap.add_argument("--dry-run", action="store_true", help="只打印校验结论与将写入的行，不写队列（测试/预演用）")
    ap.add_argument("--verify", default=None, metavar="REF",
                    help="复核『已上台』：给任一 id（回执 id / 卡 id / RUL-SEQ 行 id），"
                         "在队列与台面里按**所有 id 字段**查，输出 verified/命中行。"
                         "存在理由（陈方弦 2026-11-29T13:13 §一①）：**『已上台』只能由一条命令复核**；"
                         "而同一行有**两个 id**（行 id 与卡 id），按不同字段建索引的消费者会把它算成两件事。")
    ap.add_argument("--json", action="store_true",
                    help="机读契约：stdout 仅输出单行 JSON {status,code,stage_id,task_id,problems,next_action,ts}，人读信息改走 stderr。"
                         "退出码 4 态：0=queued / 10=duplicate / 20=rejected / 2=invalid（调用方必须判 returncode，禁止裸 except:pass）。")
    a = ap.parse_args()
    if a.verify:
        return _cmd_verify(a)


    if a.sandbox and not a.sandbox_applied:
        _sd = os.path.abspath(a.sandbox)
        os.makedirs(_sd, exist_ok=True)
        _env = dict(os.environ)
        _env.update({
            "STAGE_QUEUE": os.path.join(_sd, "president-pending-queue.jsonl"),
            "STAGE_PENDING": os.path.join(_sd, "pending-rulings.json"),
            "STAGE_FORMAT_FIX": os.path.join(_sd, "pending-format-fix.jsonl"),
            "STAGE_SUBMISSIONS": os.path.join(_sd, "stage-submissions.jsonl"),
            "TASK_REGISTRY": os.path.join(_sd, "task-registry.jsonl"),
        })
        _argv = [sys.executable, os.path.abspath(__file__)] + \
                [x for x in sys.argv[1:] if x != "--sandbox"] + ["--sandbox-applied"]
        # 去掉 --sandbox 后面的那个 DIR
        _argv = [x for x in _argv if x != a.sandbox]
        os.execve(sys.executable, _argv, _env)

    # ★ 2026-12-04 16:33 总裁裁 A（TSK-DEC-0862）：**建卡时 owner 必填**。
    #   事故：TSK-DEC-0861 建卡没给 owner ⇒ owner_seat=owner_unresolved ⇒ 裁决后无人接，
    #   加上 auto-dispatch 的 SKIP_VP 跳过 VP，整条链静默停摆，直到总裁问「你没反应啊」。
    #   「没人被指定」不许伪装成"已有人"（旧注释说的正是这个），但也不许**留空**继续漂 —— 现在直接拒建。
    if not a.owner and not (a.amend or a.supersede or a.withdraw):
        print("[stage] ❌ 拒绝建单：缺 --owner（建卡必须写清谁执行这张卡）。\n"
              "[stage]   为什么：没有 owner 的卡裁决后会静默停摆（TSK-DEC-0861 实证，总裁 2026-12-04 16:33 裁 A）。\n"
              "[stage]   正确姿势：--owner <席位 ag_id>（如 chenxiaojiu / 陈方端 / 陈正齐）；\n"
              "[stage]   自领单请同时给 --witness-seat（见证席），否则 E_WITNESS_REQUIRED 永不闭环。",
              file=sys.stderr)
        return 2

    def _log(msg=""):
        """--json 时人读信息走 stderr（保证 stdout 仅单行 JSON）；否则 stdout。"""
        print(msg, file=(sys.stderr if a.json else sys.stdout))

    # 退出码 4 态契约（§6.1，调用方必须判 returncode）：
    #   exit(0)=queued ✅上台 / exit(10)=duplicate 同键已存在(幂等成功,不新增) /
    #   exit(20)=rejected 格式不合规(退回,写 pending-format-fix) / exit(2)=invalid 参数错
    def _emit(status, code, stage_id="", task_id="", problems=None, next_action="",
              candidates=None, extra=None, reason_code="", disposition=""):
        """--json 时输出单行机读 JSON；返回退出码（调用方 sys.exit 之）。

        ★★ 2026-11-29T18:3x（陈方弦 §9.371 通则 + 他量到本件 28 个出口的分布）：
          **码只装一个态；处置人必须另有字段承载，且该字段必填。**
          `22` 从此不回答"该先修谁"，只回答"处于没测到这一态" ⇒ 22 缺 disposition = 输出不完整 ⇒ 判 1。
          同构先例：① rc=3 + blocking｜② fail_kind + fail_reason｜③ 本节 rc=22 + disposition（第三次 ⇒ 写成通则）
        """
        if code == 22 and not str(disposition or "").strip():
            print(json.dumps({"status": "judge_broken", "code": 1,
                              "problems": ["E_MISSING_DISPOSITION: rc=22 必须带 disposition（author/env/caller）"],
                              "next_action": "本件作者修：22 只答态，处置人由 disposition 点名",
                              "ts": now_str()}, ensure_ascii=False))
            return 1
        if a.json:
            _payload = {
                "status": status, "code": code,
                "reason_code": reason_code or "", "disposition": disposition or "",
                "stage_id": stage_id or "", "task_id": task_id or "",
                "problems": problems or [], "next_action": next_action or "",
                "ts": now_str(),
            }
            if candidates:                     # TSK-DEL-0469：E_NO_STAGE_ID 时给候选 stage_id
                _payload["candidates"] = candidates
            if extra:                          # 去重正文核对等附加事实（不改既有键）
                _payload.update(extra)
            print(json.dumps(_payload, ensure_ascii=False))
        else:
            # 2026-11-24 19:27：非 --json 时原来**完全静默**（只 rc=2，stdout/stderr 全空）。
            # 实测代价：我对着 rc=2 空输出猜了两轮参数，还以为工具坏了。静默失败比报错更坏。
            if problems:
                print("[stage] %s：%s" % (status, "；".join(str(x) for x in problems)), file=sys.stderr)
                # ★ 陈方弦 2026-11-27T20:09:52 §三③：拒因原只落 stderr，而多数夹具只收 stdout ⇒
                #   他只能看到「空 stdout + rc=20」，等于**取不到当没有**。rc≠0 时把一句拒因也打到 stdout 末行。
                if code != 0:
                    print("[stage] 拒因（rc=%d）：%s" % (code, "；".join(str(x) for x in problems)[:300]))
            if next_action:
                print("[stage] 下一步：%s" % next_action, file=sys.stderr)
        return code
    # 回填凭证硬校验（VP 2026-11-21 批）：
    #   · 两个值必须落 **registry 行本身**（台账是唯一不会被重写的源），不落队列/派生件
    #   · 成对出现：只给一个 ⇒ 拒写（半个凭证等于没有凭证）
    #   · 路径必须真实存在 ⇒「写了个不存在的路径」比「没写」更坏，它看起来有凭证
    # ===== 队列前置闸（在任何队列读写之前；见 _precheck_queues 注释）=====
    _badq = _precheck_queues()
    if _badq:
        for _label, _path, _why in _badq:
            _log(f"[stage] ❌ {_label} 路径不可用：{_path} —— {_why}")
        _log("[stage] REJECTED（fail-closed）：读不到队列可能是配置错，不当空集；否则去重失效 ⇒ 同议题重复上台。")
        sys.exit(_emit("rejected", 22, stage_id="", task_id="", reason_code="E_QUEUE_PATH_NOT_WRITABLE",
                                     # ★ env_or_caller 必须拆（陈方弦 §四）："或"是把并档往后挪一层
                                     disposition=("caller" if os.environ.get("STAGE_QUEUE") else "env"),
                       problems=["%s=%s %s" % (l, p, w) for l, p, w in _badq],
                       next_action="把 STAGE_QUEUE / STAGE_FORMAT_FIX 指向可写的 jsonl 文件（不是目录）后重跑；"
                                   "本次未写任何队列行、未上台",
                       ))

    if a.backfilled_from or a.evidence:
        if not (a.backfilled_from and a.evidence):
            sys.exit(_emit("rejected", 64, reason_code="E_BACKFILL_EVIDENCE_PAIR", disposition="caller", problems=["回填凭证不完整：--backfilled-from 与 --evidence 必须同时给"],
                           next_action="两项一起给，否则拒写（半个凭证等于没有凭证）"))
        if not os.path.exists(a.evidence):
            sys.exit(_emit("rejected", 64, reason_code="E_EVIDENCE_PATH_MISSING", disposition="caller", problems=[f"evidence 路径不存在: {a.evidence}"],
                           next_action="凭证路径必须真实存在；写一个不存在的路径比不写更坏"))


    # ★ VP 2026-11-28 20:01 §二④：`--by chenxiaojiu (VP)` 会被 register 报「不是有效 ag_id」，
    #   而 `--as`（commit）反过来要中文名 —— 两个工具对"我是谁"的期望相反。
    #   ⇒ 入口自己消歧（不立归属纪律）：任何写法先解析成唯一 ag_id；解析不了**早退**并给候选，
    #     免得走到 register 才被拒（他说"白投的会是我"）。
    # ★ TSK-DEL-0731 AC2：机器代账（--by 形如 xxx.py / xxx.sh）先判形态，再走身份解析。
    _MACHINE_RE = re.compile(r"^[\w.\-]+\.(py|sh)$")
    a.by_machine = ""
    if getattr(a, "by", None) and _MACHINE_RE.match(str(a.by).strip()):
        _mach = str(a.by).strip()
        _ob = str(getattr(a, "on_behalf_of", "") or "").strip()
        if not _ob:
            _log("[stage] ❌ 机器代账缺 --on-behalf-of：--by %s 是机器件名" % _mach)
            _log("[stage]    机器不是 AG，不能自己占一个账位；必须写明替哪个 ag_id 记账")
            sys.exit(_emit("rejected", 64, reason_code="E_MACHINE_CALLER_NO_ON_BEHALF", disposition="caller", stage_id="", task_id="",
                           problems=["machine_caller_without_on_behalf_of"],
                           next_action="加 --on-behalf-of <裸 ag_id>（如 chenxiaojiu）后重新上台"))
        _obag, _obhow = _ag_identity.resolve(_ob)
        if not _obag:
            _log("[stage] ❌ --on-behalf-of 无法解析：%s" % (_obhow.get("reason"),))
            sys.exit(_emit("rejected", 64, reason_code="E_ON_BEHALF_UNRESOLVED", disposition="caller", stage_id="", task_id="",
                           problems=["on_behalf_of_unresolved"],
                           next_action="--on-behalf-of 只接受裸 ag_id（解析器给的候选见上）"))
        a.by_machine = _mach
        a.by = _obag
        _log("[stage] 机器代账：by=%s → dispatcher=%s（by_machine 同时落台账，不静默顶替）"
             % (_mach, _obag))

    if getattr(a, "by", None):
        _ag, _how = _ag_identity.resolve(a.by)
        if not _ag:
            _log("[stage] ❌ --by 无法解析：%s" % (_how.get("reason"),))
            _log("[stage]    接受的形态：" + "｜".join(_how.get("accepted_forms") or []))
            if _how.get("candidates"):
                _log("[stage]    近似候选：" + ", ".join(_how["candidates"]))
            _log("[stage]    " + (_how.get("hint") or ""))
            sys.exit(_emit("rejected", 64, reason_code="E_BY_NOT_AG_ID", disposition="caller", stage_id="", task_id="", problems=[_how.get("reason")],
                           next_action="按上面列出的形态重写 --by（裸 ag_id 优先）后重新上台；卡片没上台"))
        # ★★ 2026-11-29T02:4x 实测（我自己的会话）：`--by 陈小九-CTO` 被解析成 **`chenxiaojiu/DP`**
        #   （clones.json 里该分身的 actor 形态），而 register 的合法 ag_id 表只有裸 id ⇒ 走到 register 才被拒：
        #   「dispatcher=chenxiaojiu/DP 不是有效 ag_id」。**解析器与校验器对"我是谁"的期望又相反了一次**
        #   （VP 2026-11-28 20:01 §二④ 说的是 --by 与 --as 相反，这次是 --by 内部两段不一致）。
        #   修法：解析出 `ag/clone` 形态时，取**校验器认可的那一段**（优先 clone_id，回退 ag_id）。
        if "/" in str(_ag):
            _parts = [x for x in str(_ag).split("/") if x]
            _try = [x for x in _parts if _ag_identity.resolve(x)[0] and "/" not in _ag_identity.resolve(x)[0]]
            if _try:
                _log("[stage] --by 内部形态归一：%r → %r（校验器只认裸 ag_id）" % (_ag, _try[-1]))
                _ag = _try[-1]
        if _ag != a.by:
            _log("[stage] --by 规范化：%r → %s（%s）" % (a.by, _ag, _how))
        a.by = _ag

    def _find_existing(h, h_orig, h_root="", titles_want=()):
        """去重命中时**指向已有的那张卡**，并说明是**哪一条条件**命中的。

        ★★★ 陈方弦 2026-11-29T04:52 §四：`dup` 有 **5 个**触发条件，而这里只查 **2 个** hash
          ⇒ 其余三条（根因键 / 标题集合 t0 / 标题集合 title）命中时返回空串。
          判据（他立）：**一个由五个条件触发的判定，若解释只查其中两个，
          其余三个触发时它给不出理由 —— 而"给不出理由"与"没有理由"在输出上是同一个空字符串。**
        ⇒ 返回 (id, reason, store)；reason ∈ {hash, hash_orig, hash_root, title, title_orig, ""}；
          store ∈ {queue, pending, ""}。
        ★★ 陈方弦 2026-11-29T11:34 §9.321：命中必须同时输出 `dup_by` / `existing_id` /
          `existing_store`，三者缺一 ⇒ 报 `E_DUP_UNEXPLAINED`，**不许报 10「幂等成功」**。
          理由：那张"已存在"的卡是不是同一个东西，读者不知道 —— 而 10 读起来是"放心，重复了而已"。
        """
        want_titles = {_norm(t) for t in titles_want if str(t or "").strip()}
        # ★★ 台面也要查：`hash_root`/标题集合这两条是**对着台面**建立的
        #   （`existing_dedup_states()` 只给台面加根因键）⇒ 命中时 `existing_id` 若只查队列，
        #   就会"命中但指不出是谁" —— 而指不出是谁，读者只能看到"已存在"四个字。
        #   判据（arch §四 ②）：**每个触发条件必须配一个指向「是谁」的查询；配不出的条件不许存在。**
        try:
            _pr = json.load(open(PENDING, encoding="utf-8"))
            _items = []
            for _k in ("president_items", "incomplete_items", "items"):
                if isinstance(_pr.get(_k), list):
                    _items.extend(_pr[_k])
        except (OSError, json.JSONDecodeError):
            _items = []
        for it in _items:
            if not isinstance(it, dict):
                continue
            _t = str(it.get("title") or it.get("note") or "")
            _h = dedup_key(it.get("category") or it.get("trigger_category"),
                           it.get("doc"), it.get("target"), _t)
            _h_root = dedup_key(it.get("category") or it.get("trigger_category") or "GATE_SIGNOFF_GAP",
                                it.get("doc"), it.get("target"), "")
            if h and _h == h:
                return str(it.get("id") or ""), "hash", "pending"
            if h_orig and _h == h_orig:
                return str(it.get("id") or ""), "hash_orig", "pending"
            if h_root and _h_root == h_root:
                return str(it.get("id") or ""), "hash_root", "pending"
            if _t.strip() and _norm(_t) in want_titles:
                return str(it.get("id") or ""), "title", "pending"
        if not os.path.exists(QUEUE):
            return "", "", ""
        # ★★ 2026-12-07 实测：队列是 append-only、**同 id 多行**，去重必须按"最后一行为准"
        #   （本仓台账通行的 last-row-wins 口径）。不然：withdraw 追加的 status=withdrawn 行之后，
        #   前面那些 status=queued 的老行仍被逐行扫到 ⇒ 撤了旧卡反而"这一类再也发不出去"。
        _by_id = {}
        for _line in open(QUEUE, encoding="utf-8"):
            _line = _line.strip()
            if not _line:
                continue
            try:
                _r = json.loads(_line)
            except json.JSONDecodeError:
                continue
            _by_id[str(_r.get("id") or "")] = _r
        for r in list(_by_id.values()):
            # ★★ 已退役（withdrawn/superseded）的卡不该再挡新卡。
            #   事故：我为同一问题连发三张后发现重复，全部 withdraw；再想重发一张干净卡时，
            #   去重仍拿那三张 withdrawn 的行做 hash_root 命中 ⇒ "同键已存在，无需重复上台"，
            #   于是**撤掉旧卡的后果是这一类再也发不出去**。退役 = 人已经把它从台面撤下，
            #   它就该从去重池里退出（append-only 不变：只是不参与去重判定）。
            if str(r.get("status") or "").strip().lower() in ("withdrawn", "superseded", "done", "closed"):
                continue
            q = (r.get("quality") or {})
            # ★★ 2026-11-29T14:5x 实测出来的真缺口：**老的队列行没有 quality.hash**（质量校验前落库的），
            #   而 `existing_dedup_states()` 判真时会**现算** dedup_key(category,doc,target,title)。
            #   ⇒ 判真用的是"现算键"，解释只查"存下来的 hash" ⇒ 命中却指不出是谁（实测：
            #   行 {"id":"RUL-LEGACY-NOHASH-1","target":"SBX-2"} 无 hash 无 title，命中 h_root 但 existing_id=""）。
            #   判据（arch §9.321 的加强版）：**解释必须与判定用同一套键算法**——判定现算，解释也得现算。
            #   此处补三条现算键（根因/含标题/原始标题），与 existing_dedup_states 对齐。
            _computed_root = dedup_key(r.get("category"), r.get("doc"), r.get("target"), "")
            _computed_full = dedup_key(r.get("category"), r.get("doc"), r.get("target"),
                                       str(r.get("title") or r.get("note") or ""))
            rh = q.get("hash")
            # ★ 顺序即精度：**先精确、后粗**。先查"含标题的完整键"，最后才查忽略标题的根因键，
            #   否则 `dup_by` 会把"同一张卡"报成"同一类里的一张卡"（实测第一次写成根因键在前，
            #   同一张卡重复上台被报成 hash_root ⇒ 读者会以为"这类只能有一张"）。
            if rh and rh == h:
                return r.get("id", ""), "hash", "queue"
            if h and _computed_full == h:
                return r.get("id", ""), "hash", "queue(computed)"
            if rh and h_orig and rh == h_orig:
                return r.get("id", ""), "hash_orig", "queue"
            if h_orig and _computed_full == h_orig:
                return r.get("id", ""), "hash_orig", "queue(computed)"
            if rh and h_root and rh == h_root:
                return r.get("id", ""), "hash_root", "queue"
            if h_root and _computed_root == h_root:
                return r.get("id", ""), "hash_root", "queue(computed)"
            rh = None
            rt = _norm(str(r.get("title") or r.get("note") or ""))
            if rt and rt in want_titles:
                return r.get("id", ""), "title", "queue"
        return "", "", ""

    def _increment_dup_count(h, h_orig):
        """duplicate 时增量已有行的 dup_count（幂等成功计数，V5 依赖）。"""
        if not os.path.exists(QUEUE):
            return
        rows = []
        with open(QUEUE, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    rows.append(json.loads(line))
                except json.JSONDecodeError:
                    rows.append({"_raw": line})
        changed = False
        for r in rows:
            if not isinstance(r, dict) or "_raw" in r:
                continue
            rh = (r.get("quality") or {}).get("hash")
            if rh and (rh == h or rh == h_orig):
                r["dup_count"] = int(r.get("dup_count") or 0) + 1
                changed = True
        if changed:
            tmp = QUEUE + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                for r in rows:
                    f.write(json.dumps(r, ensure_ascii=False) + "\n")
            os.replace(tmp, QUEUE)

    # ===== 2026-12-01T09:1x：--withdraw 退役通道（append-only；在任何写盘之前处理完即退出）=====
    # 由来：`--dry-run --amend` 误写 (陈方弦 P0 上报) 在队列里留下一条 status=queued 的幽灵卡
    #   （RUL-SEQ-0792-cost-opt-v2，ts 与 dry-run 时刻精确对齐，options/note 与真卡完全相同 ⇒ 内容查重查不出）。
    # 它必须退场，但**不能删行**（append-only），也**不能手改队列**（那是工具写的件）。
    # ⇒ 用机制里的退役状态：追加一行 status=withdrawn（投影器 _QUEUE_RETRACT_STATUS 认它，会把卡撤下）。
    if getattr(a, "withdraw", None):
        _wid = str(a.withdraw).strip()
        _wrows = []
        try:
            for _l in open(QUEUE, encoding="utf-8", errors="replace"):
                if _l.strip():
                    _wrows.append(json.loads(_l))
        except OSError:
            _wrows = []
        # TSK-GRV-0378（2026-12-03 陈正飞·dev）：板卡 id 可能取自队列行的 task_id 字段
        #   （registry 桥接卡 id 经投影族合并成板卡 id），而 --withdraw 原来只匹配队列行 id
        #   ⇒ 板卡 id 与队列行 id 不一致时（0852 板卡 vs 0851-v2 队列行）必失败（孤儿卡）。
        #   加 task_id 兜底：id 或 task_id 任一命中即放行。append-only 不变（仍追加 status=withdrawn 行，
        #   不删原行）；投影器 _QUEUE_RETRACT_STATUS 认 withdrawn 撤卡。
        _wmatch = [r for r in _wrows if r.get("id") == _wid or r.get("task_id") == _wid]
        if not _wmatch:
            _log("[stage] ❌ --withdraw %s：队列里没有这个 id（id/task_id 均未命中；先查 id，别猜）" % _wid)
            sys.exit(_emit("not_found", 3, stage_id=_wid, next_action="id 不存在（id 或 task_id 都未命中）"))
        if not str(a.reason or "").strip():
            _log("[stage] ❌ --withdraw 必须给 --reason（退役要留事由；无署名的退场会让别人无法复核）")
            sys.exit(_emit("reason_required", 64, stage_id=_wid, next_action="补 --reason"))
        if not str(a.by or "").strip():
            _log("[stage] ❌ --withdraw 必须给 --by（投影器只认带署名的退役行，防匿名拉掉别人的卡）")
            sys.exit(_emit("by_required", 64, stage_id=_wid, next_action="补 --by"))
        _wrow = {"ts": now_str(),
                 "id": _wid, "status": "withdrawn", "by": a.by, "reason": a.reason,
                 "withdrawn_by": a.by, "withdraw_mechanism": "stage-president-item --withdraw"}
        # 域侧前后指纹（与 dry-run 同一条判据：写没写由域给证据）
        _fp_a = _queue_fingerprint()
        if a.dry_run:
            _log("[stage] DRY-RUN：将追加退役行（**未写**）：%s" % json.dumps(_wrow, ensure_ascii=False)[:200])
            _log("[stage] DRY-RUN 域证据：前 size=%s sha12=%s｜后 size=%s sha12=%s"
                 % (_fp_a.get("size"), _fp_a.get("sha12"),
                    _queue_fingerprint().get("size"), _queue_fingerprint().get("sha12")))
            sys.exit(_emit("dry_run", 0, stage_id=_wid, next_action="去掉 --dry-run 即真退役"))
        with open(QUEUE, "a", encoding="utf-8") as f:
            f.write(json.dumps(_wrow, ensure_ascii=False) + "\n")
        _fp_b = _queue_fingerprint()
        _log("[stage] ✅ 已退役 %s（append-only：追加 status=withdrawn，原行未删）" % _wid)
        _log("[stage] 域侧证据：前 size=%s sha12=%s｜后 size=%s sha12=%s（后>前 = 真写了这一行）"
             % (_fp_a.get("size"), _fp_a.get("sha12"), _fp_b.get("size"), _fp_b.get("sha12")))
        _log("[stage] 投影器会在下一轮 auto-president-todo 把它从台面撤下（_QUEUE_RETRACT_STATUS 认 withdrawn）")
        sys.exit(_emit("withdrawn", 0, stage_id=_wid, next_action="跑 auto-president-todo.py 刷新投影"))

    # ===== TSK-DEL-0469：--amend / --supersede 解析（在任何写盘之前）=====
    _amend_of = ""
    _supersede_of = ""
    _supersede_reason = ""
    _target_row = None
    if a.amend or a.supersede:
        if a.amend and a.supersede:
            sys.exit(_emit("invalid", 64, reason_code="E_AMEND_SUPERSEDE_EXCLUSIVE", disposition="caller", problems=["--amend 与 --supersede 只能给一个"]))
        _target_id = str(a.amend or a.supersede).strip()
        if os.path.exists(QUEUE):
            for _ln in open(QUEUE, encoding="utf-8"):
                _ln = _ln.strip()
                if not _ln:
                    continue
                try:
                    _r = json.loads(_ln)
                except json.JSONDecodeError:
                    continue
                if str(_r.get("id")) == _target_id:
                    _target_row = _r          # 同 id 多行 ⇒ 最新行生效
        if not _target_row and os.path.exists(PENDING):
            # 2026-11-24 19:28：stage_id 只在 QUEUE 里找，导致**已经上板的卡反而无法修订**。
            # 实测：TSK-DEC-0491 已出现在 8300 总裁待办台（reviews-site/data/pending-rulings.json），
            # 但 QUEUE 已被上台流程消费掉 ⇒ --amend/--supersede 一律 E_NO_STAGE_ID，卡死在死路上。
            # 上板后的真实来源是 PENDING，所以回落到它查（id 即上板后的 TSK-DEC-nnnn）。
            try:
                _pd = json.load(open(PENDING, encoding="utf-8"))
                for _k in ("president_items", "incomplete_items", "items"):
                    for _it in (_pd.get(_k) or []):
                        if isinstance(_it, dict) and str(_it.get("id")) == _target_id:
                            _target_row = _it
                            break
                    if _target_row:
                        break
            except Exception:
                pass
        if not _target_row:
            # TSK-DEL-0469：传事务号（如 TSK-DEC-0453）而不是队列行 id 时，别让人卡死在这条死路上
            _cands = []
            if os.path.exists(QUEUE):
                for _ln in open(QUEUE, encoding="utf-8"):
                    _ln = _ln.strip()
                    if not _ln:
                        continue
                    try:
                        _r = json.loads(_ln)
                    except Exception:
                        continue
                    if str(_r.get("doc")) == _target_id or str(_r.get("target")) == _target_id:
                        _cands.append({"stage_id": _r.get("id"), "doc": _r.get("doc"),
                                       "target": _r.get("target"), "status": _r.get("status")})
            sys.exit(_emit("invalid", 64, reason_code="E_NO_STAGE_ID", disposition="caller",
                           problems=["E_NO_STAGE_ID: 队列里找不到 stage_id=%s" % _target_id],
                           candidates=_cands[:10],
                           next_action=("队列行 id 才是 stage_id；你给的是事务号时，用上面 candidates 里的 stage_id 重试"
                                        if _cands else "先确认 stage_id（队列行的 id 字段）再修订")))
        if _is_on_board(_target_id, _target_row):
            if a.amend:
                sys.exit(_emit("rejected", 64, reason_code="E_ALREADY_ON_BOARD", disposition="caller", stage_id=_target_id,
                               problems=["E_ALREADY_ON_BOARD: %s 已在总裁待办台可见，不能 --amend" % _target_id],
                               next_action="已上板只能用 --supersede <stage_id> --reason <原因> 修订（保留血缘）"))
            if not str(a.reason or "").strip():
                sys.exit(_emit("rejected", 64, reason_code="E_SUPERSEDE_NEEDS_REASON", disposition="caller", stage_id=_target_id,
                               problems=["E_SUPERSEDE_NEEDS_REASON: 已上板的卡 supersede 必须给 --reason"],
                               next_action="补 --reason（一句话：原选项为何不可执行）"))
        # 只改想改的字段，其余取原行
        for _k, _src in (("category", "category"), ("doc", "doc"), ("title", "title"),
                         ("options", "options"), ("note", "note"), ("by", "by"),
                         ("recommendation", "recommendation")):
            if not getattr(a, _k, None):
                setattr(a, _k, _target_row.get(_src))
        if a.target is None:
            a.target = _target_row.get("target")
        _amend_of = _target_id if a.amend else ""
        _supersede_of = _target_id if a.supersede else ""
        _supersede_reason = str(a.reason or "").strip()

    _missing = [k for k in ("category", "doc", "options", "by") if not str(getattr(a, k, "") or "").strip()]
    if _missing:
        sys.exit(_emit("invalid", 64, reason_code="E_MISSING_REQUIRED_ARG", disposition="caller", problems=["缺必填参数: " + ", ".join("--" + m for m in _missing)],
                       next_action="普通 stage 必须给 --category/--doc/--options/--by"))

    cats = known_categories()
    cat_name = (cats.get(a.category) or {}).get("name") or (cats.get(a.category) or {}).get("label") or ""
    if a.category not in cats:
        # 2026-11-22 TSK-DEC-0420：前置拒绝，不再 WARNING 放行（审计 C3 实测缺陷）。
        # 放在任何写盘之前 —— 台账里不许出现「报错但写了半条」。
        _log(f"BLOCKED: category={a.category} 不在触发定义（{TRIG}）里。"
             f"可用类别：" + ("、".join(sorted(cats)) if cats else "（定义文件缺失或为空）"))
        return 2

    # ★★ 2026-11-30T21:2x（陈方弦实测）：**一次只报一个违规的校验器，把「N 条要求」变成「N 次往返」**
    #   他提交一张裁定卡，被闸门拒了 **6 次**（options 非 JSON → 六段不全 → 缺硬要素 → G1 机器字段
    #   → G8b 选项后果/执行人 → G3 label 不一致），每次只报当前一类，6 轮往返 ≈ 4 分钟。
    #   判据：**校验器的输出必须是"还差什么"的清单，不是"这一次错在哪"。**
    #   ⇒ 顺序闸门之前先跑一遍**只读预检**，把所有能独立判的违规一次性列全，再退出。
    #   只读：不写盘、不改 a.*（预检自己的 rewrite 结果只用于判定，不回写）。
    if not os.environ.get("STAGE_SKIP_PREFLIGHT"):
        _pf = []
        if a.options:
            try:
                _oj = _coerce_options(a.options)
                if not isinstance(_oj, list):
                    _pf.append(("E_OPTIONS_NOT_JSON", "--options 不是 JSON 数组（须 [{label,detail}]）"))
            except (ValueError, TypeError) as _e:
                _pf.append(("E_OPTIONS_NOT_JSON", "--options 不是 JSON 数组：%s" % _e))
        _six_pf = _ruling_six.check(a.note)
        if not _six_pf["ok"]:
            _pf.append(("E_SIX_ELEMENTS_MISSING",
                        "裁决卡六段不全：缺 %s；空 %s（六段=【问题】【背景】【描述】【根因】【措施】【决策建议】）"
                        % ("、".join(_six_pf["missing"]) or "（无）", "、".join(_six_pf["empty"]) or "（无）")))
        _hard_pf = [x for x in note_problems(a.note) if x in ("是什么/要您裁", "影响", "选项")]
        if _hard_pf:
            _pf.append(("E_HARD_ELEMENT_MISSING",
                        "note 缺硬要素 %s（须自写：要您裁/决策 + 影响 + 选项及各自后果）" % "、".join(_hard_pf)))
        _t_pf = str(a.title or "").strip()
        _tp = title_problems(_t_pf)
        if _tp and title_problems(rewrite_title(_t_pf, a.note, cat_name, a.doc)[0]):
            _pf.append(("E_TITLE_INVALID", "标题不合格且无法自动重写（%s）：%s" % ("; ".join(_tp), _t_pf[:40])))
        if _pf:
            _log("[stage] ⛔ 预检发现 %d 类问题（一次报全，不必逐轮试）：" % len(_pf))
            for _i, (_code, _msg) in enumerate(_pf, 1):
                _log("   %d) [%s] %s" % (_i, _code, _msg))
            sys.exit(_emit("invalid", 64, reason_code=_pf[0][0], disposition="caller",
                           problems=["[%s] %s" % (_c, _m) for _c, _m in _pf],
                           next_action="一次改完以上 %d 类后重提（预检只读，未写盘）" % len(_pf)))

    # ---- options JSON 合法性（用法错误直接退出）----
    if a.options:
        try:
            oj = _coerce_options(a.options)
            if not isinstance(oj, list):
                raise ValueError("not a list")
        except (ValueError, TypeError) as e:
            _log(f"[stage] BLOCKED: --options 不是 JSON 数组（{e}）。请改后重发。")
            sys.exit(_emit("invalid", 64, reason_code="E_OPTIONS_NOT_JSON", disposition="caller",
                           problems=[f"--options 不是 JSON 数组（{e}）"],
                           next_action="参数错误（--options 须为 JSON 数组 [{label,detail}]），修正后重发"))

    # ---- 质量校验 1：标题 ----
    t0 = str(a.title or "").strip()
    probs = title_problems(t0)
    title, title_src = t0, "as-given"   # 与 rewrite_title 的返回值同一套词表（不出现两个词说同一件事）
    _title_evidence = {"title_as_given": t0, "title_as_derived": t0,
                       "title_source": "as-given", "title_problems_on_given": probs}
    if probs:
        title, title_src = rewrite_title(t0, a.note, cat_name, a.doc)
        if title_problems(title):
            _log(f"[stage] BLOCKED（REQ-013 质量校验）：标题不合格且无法自动重写。")
            _log(f"  原标题：{t0!r}")
            _log(f"  问题：{'; '.join(probs) + ' → 重写后仍不合格'}")
            _log(f"  重写尝试：{title!r}（{title_src}）—— 若你原样重发仍被拒，说明是重写产物不合格，不是你的 title")
            _log(f"  请补 --title（人话问题句，无 seq 编号 / 无技术黑话 / 无 [触发·] 前缀）后重发。")
            sys.exit(_emit("invalid", 64, reason_code="E_TITLE_INVALID", disposition="caller",
                           problems=probs + ["标题重写后仍不合格"],
                           next_action="请补 --title（人话问题句，无 seq/黑话/[触发·] 前缀）后重发"))
        # ★ 三格同屏：原值 / 最终值 / 修或换的理由 —— 否则"被替换后才被读"看不见（arch §四 第四格）
        _log(f"[stage] REWRITE title: {t0!r} → {title!r}（{title_src}）"
             f"｜原值问题={probs}｜去重键用的是**最终值**")
        _title_evidence = {"title_as_given": t0, "title_as_derived": title,
                           "title_source": title_src, "title_problems_on_given": probs}

    # ---- 质量校验 2.6：六段硬卡（TSK-GRV-0345，QWFN2 2026-11-18）----
    # 事实：TSK-DEC-0337（416 字，仅【背景】1 段）、TSK-DEC-0338（493 字，仅问题/背景/措施 3 段）
    # 曾上了总裁台面——六段是裁定卡的可裁决前提，入口必须硬拦。
    # 判据用**调用方原始 note**（a.note），不用 rewrite_note 之后的文本，
    # 以免自动补要素把「没写」掩盖成「写了」。
    six = _ruling_six.check(a.note)
    if not six["ok"]:
        six_issues = _ruling_six.problems(a.note, id_hint=a.doc or "")
        fix_row = {
            "ts": now_str(), "category": a.category, "doc": a.doc,
            "target": a.target, "title": title, "note": a.note,
            "by": a.by, "options": a.options,
            "issues": six_issues,
            "code": SIX_ERR_CODE,
            "missing_sections": six["missing"],
            "empty_sections": six["empty"],
            "status": "needs_vp_fix",
        }
        if not a.dry_run:  # --dry-run 预演不污染生产待补全队列
            os.makedirs(os.path.dirname(FORMAT_FIX_QUEUE), exist_ok=True)
            with open(FORMAT_FIX_QUEUE, "a", encoding="utf-8") as f:
                f.write(json.dumps(fix_row, ensure_ascii=False) + "\n")
        _log(f"[stage] ⛔ {SIX_ERR_CODE}：裁决卡六段不全 → 不上总裁台，已退回提交人")
        _log(f"   已有段（{len(six['found'])}/6）：{'、'.join(six['found']) or '（无）'}")
        if six["missing"]:
            _log(f"   缺段：{'、'.join(six['missing'])}")
        if six["empty"]:
            _log(f"   有段但正文为空：{'、'.join(six['empty'])}")
        _log(f"   六段定义：【问题】【背景】【描述】【根因】【措施】【决策建议】")
        _log(f"   提交人 {a.by}：请补齐上述段落后重新 --note 提交（已入 {FORMAT_FIX_QUEUE}）")
        sys.exit(_emit("rejected", 64, reason_code="E_SIX_ELEMENTS_MISSING", disposition="caller", problems=six_issues,
                       next_action=(
                           f"{SIX_ERR_CODE}：补齐 {'、'.join(six['missing'] + six['empty'])} 后重提；"
                           f"六段=【问题】【背景】【描述】【根因】【措施】【决策建议】")))

    # ---- 质量校验 2：note 五要素 ----
    # AP 2026-11-15：决策+影响+选项必须调用方自带，禁止靠自动补丁蒙混上台
    orig_missing = note_problems(a.note)
    hard_missing = [x for x in orig_missing if x in ("是什么/要您裁", "影响", "选项")]
    if hard_missing:
        _log(f"[stage] BLOCKED：note 缺硬要素 {hard_missing}（须自写「要您裁/决策」+「影响」+「选项」，禁止空壳上台）")
        sys.exit(_emit("rejected", 64, reason_code="E_HARD_ELEMENT_MISSING", disposition="caller", problems=[f"缺硬要素：{x}" for x in hard_missing],
                       next_action="补全 note：【要您裁】具体决策 + 【影响】不裁会怎样 + 【选项】及每选项后果，再上台"))

    note, filled = rewrite_note(a.note, title, cat_name, a.doc, a.target, a.by, a.options)
    if filled:
        _log(f"[stage] REWRITE note: 补要素 {filled}（标准五段格式；硬要素已由调用方提供）")

    # ---- 质量校验 2.5：PB-20261104-VP-001 硬卡（总裁 2026-11-04 09:53）----
    # 不合格项不丢、不上总裁台 → 进"待VP补全"队列
    # TSK-GRV-0383 F6（总裁裁决项规范 V2 §3①）：入口判据统一为 _rul_gate.check
    # （唯一真源 tools/rul_item_gate.py；原本地 format_gate 已删，见文件头墓碑注释）。
    # 字段映射与 check_note 同口径（【影响】/【不裁会怎样】同义臂）；title 用质量校验 1 重写后的值；
    # options = --options（契约不变：调用方必传，落盘卡用这份）；缺失/非法 JSON → 判「没有选项」。
    _secs = _rul_gate.split_sections(note)
    try:
        _opts = _coerce_options(a.options, "--options") or []
    except ValueError:
        _opts = []
    _fmt = _rul_gate.check({
        "title": title,
        "note": note,
        "background": _secs.get("背景", ""),
        "stakes": _secs.get("要您裁", ""),
        "description": _secs.get("描述", ""),
        "root_cause": _secs.get("根因", ""),
        "actions": _secs.get("措施", ""),
        "impact": (_secs.get("影响", "") if "影响" in _secs else _secs.get("不裁会怎样", "")),
        "recommendation": _secs.get("决策建议", ""),
        "options": _opts,
    })
    fmt_ok, fmt_issues = _fmt["ok"], _fmt["problems"]
    if not fmt_ok:
        fix_row = {
            "ts": now_str(), "category": a.category, "doc": a.doc,
            "target": a.target, "title": title, "note": note,
            "by": a.by, "options": a.options,
            "issues": fmt_issues,
            "status": "needs_vp_fix",
        }
        # 陈方弦 12:56（实测）：本分支在 :890 之前**无条件**写 FORMAT_FIX_QUEUE，
        # 而 `if a.dry_run:` 的退出点在 :972 —— 比这里晚 ⇒ `--dry-run` 在这条分支上**有写副作用**
        # （他 12:44:07 那行脏数据就是这么来的，不是"忘了加判断"）。
        # 修法：与六段分支（:841）对齐，dry-run 一律不落痕。
        if not a.dry_run:
            os.makedirs(os.path.dirname(FORMAT_FIX_QUEUE), exist_ok=True)
            with open(FORMAT_FIX_QUEUE, "a", encoding="utf-8") as f:
                f.write(json.dumps(fix_row, ensure_ascii=False) + "\n")
        _log("[stage] ⚠️ 格式不合格 → "
             + ("（dry-run：**未**写入待补全队列）" if a.dry_run else "已入「待VP补全」队列")
             + "（不上总裁台）")
        for iss in fmt_issues:
            _log(f"   - {iss}")
        _log(f"   文件: {FORMAT_FIX_QUEUE}")
        _log(f"   VP 补全后重新上台。总裁不会看到这条。")
        sys.exit(_emit("rejected", 64, reason_code="E_FORMAT_INCOMPLIANT", disposition="caller", problems=fmt_issues,
                       next_action="格式/字段不合规，已入待VP补全队列 pending-format-fix.jsonl，补全后重新上台"))

    # ---- 质量校验 3：去重（双 hash：原始入参 + 重写后标题；空标题行以 note 为标识）----
    h = dedup_key(a.category, a.doc, a.target, title or t0)
    h_orig = dedup_key(a.category, a.doc, a.target, t0 or a.note)
    # 稳定根因键：同 category+doc+target 已上台则跳过（挡住 G-001「已 Xh」措辞漂移）
    h_root = dedup_key(a.category, a.doc, a.target, "")
    hashes, titles = existing_dedup_states()
    dup = (h in hashes or h_orig in hashes or h_root in hashes
           or (title and _norm(title) in titles)
           or (t0 and _norm(t0) in titles))
    if dup and not a.dry_run and not (_amend_of or _supersede_of):
        existing_id, dup_reason, existing_store = _find_existing(h, h_orig, h_root, (title, t0))
        _increment_dup_count(h, h_orig)  # V5：幂等成功计数（台面 dup_count 依赖）
        # ★★ 2026-11-29T16:5x 实测（我自己的卡）：命中的"已有卡"若已终态（superseded/withdrawn/done），
        #   去重就变成了**吞请求**：RUL-SEQ-TSK-DEC-0735-merge-pl 被血缘置 superseded 后，
        #   再上台被 DUP 静默挡掉 ⇒ 台上永远看不到这张卡，而我这边看到的是"DUP skipped（幂等）"。
        #   判据：**去重只能挡住"还在台面上的同一件事"，不能挡住"已经死掉的同一件事"。**
        _exist_status = ""
        if existing_id:
            try:
                _exist_status = str((existing_dedup_status().get(existing_id) or "")).strip()
            except Exception:
                _exist_status = ""
        if _exist_status in ("superseded", "withdrawn", "done", "closed", "cancelled"):
            _log("[stage] DUP-OVERRIDE：已有卡 %s 状态=%s（终态）⇒ 不当作幂等命中，改走新建"
                 % (existing_id, _exist_status))
            dup = False
        # ★ 命中条件必须点名：否则"这一类已经有一张卡"会被读成"你这件事已存在"（arch §四）
        _COND = {"hash": "同 category+doc+target+标题 的卡已存在",
                 "hash_orig": "同原始入参标题的卡已存在",
                 "hash_root": "同 category+doc+target 的卡已存在（**忽略标题** ⇒ 等价于『每类只能有一张』）",
                 "title": "待办台上已有同标题卡",
                 "": "**命中但指不出是哪一条**（条件与解释不一致，属件本身的缺陷）"}
        _log(f"[stage] DUP skipped：命中条件=**{dup_reason or 'UNEXPLAINED'}**（{_COND.get(dup_reason, dup_reason)}）"
             f"｜hash={h}｜hash_orig={h_orig}｜hash_root={h_root}"
             + (f"｜已有卡 {existing_id}" if existing_id else "｜**指不出已有卡**"))
        if not existing_id:
            # ★★ 判真却指不出"是哪张卡 / 在哪个库" ⇒ 这不是幂等成功，是本件的缺陷。
            #   报 10 会让调用方以为"已有卡、无需处理"，于是这张卡**永远不会被处理**。
            _log("[stage] ❌ E_DUP_UNEXPLAINED：去重判真（dup_by=%s）但两库都指不出 existing_id "
                 "⇒ 拒绝报「幂等成功」" % (dup_reason or "unexplained"))
            sys.exit(_emit("E_DUP_UNEXPLAINED", 64, reason_code="E_DUP_UNEXPLAINED", disposition="caller",
                           extra={"dup_by": dup_reason or "unexplained",
                                  # ★ 2026-11-29T15:4x：`_test-stage-title-precedence` 三阶读的是 `dup_reason`，
                                  #   而这条 20 分支只发了 `dup_by` ⇒ 同一件事两个键名，测试读到 None 判红。
                                  #   保留 `dup_by` 为规范名，补 `dup_reason` 同值别名给老读者（口径不变、不新增语义）。
                                  # ★ 退役条件（陈方弦 2026-11-29T15:55 §三③：别名是过渡不是终点）：
                                  #   等 `_test-stage-title-precedence` 三阶改读 `dup_by` 后**删掉本键**，
                                  #   退出口径 = 全仓 `grep -c '"dup_reason"'` 只剩本行注释时为 0 处读取。
                                  #   在此之前两条约束：①不加新语义（恒等 dup_by）②两者同时出现（判据读哪个都同值）。
                                  "dup_reason": dup_reason or "unexplained",
                                  "existing_id": "",
                                  "existing_store": "",
                                  "hashes": {"as_derived": h, "as_given": h_orig, "root": h_root},
                                  "why": ("去重五键判真，而解释查询指不出队列/待办台里的任何一行 ⇒ "
                                          "『它已存在』这句话此刻没有主语。先修件，再上台。")},
                           problems=["去重命中但 existing_id 为空（件本身缺陷，不是入参问题）"]))
        sys.exit(_emit("already_exists", 10, reason_code="E_SAME_CONTENT_ALREADY_STAGED", stage_id=existing_id,
                       # ★ 命中条件必须能被机读：`dup` 五条件、解释两条件 ⇒ 差额就是"给不出理由"
                       extra={"dup_by": dup_reason or "unexplained",
                              "existing_id": existing_id,
                              "existing_store": existing_store,
                              "dup_reason": dup_reason or "unexplained",
                              "dup_reason_text": _COND.get(dup_reason, str(dup_reason)),
                              "hashes": {"as_derived": h, "as_given": h_orig, "root": h_root}},
                       next_action=("同键已存在（幂等成功），无需重复上台；"
                                    "如需处理请引用已有卡" if existing_id
                                    else "命中去重但找不到已有卡 ⇒ 先修本件（dup 条件与解释不一致）")))

    now = now_str()
    if _amend_of or _supersede_of:
        # TSK-DEL-0469：版本号接在原 id 后面，血缘一眼可读（RUL-X → RUL-X-v2）
        _base = _amend_of or _supersede_of
        _n = 2
        if os.path.exists(QUEUE):
            for _ln in open(QUEUE, encoding="utf-8"):
                try:
                    _r = json.loads(_ln)
                except Exception:
                    continue
                if str(_r.get("id", "")).startswith(_base + "-v"):
                    try:
                        _n = max(_n, int(str(_r["id"]).rsplit("-v", 1)[1]) + 1)
                    except (ValueError, IndexError):
                        pass
        rid = f"{_base}-v{_n}"
    elif a.target is not None:
        # 2026-11-25 陈正齐实测（0530）：旧写法 `RUL-SEQ{a.target}-{doc.split('-')[0][:8]}`
        # 有两个缺陷，产出 `RUL-SEQTSK-DEL-0535-data/tas` 这种碎片 id：
        #   ① `RUL-SEQ` 与 target 之间没分隔符 ⇒ SEQ 和 TSK 粘成 "SEQTSK"
        #   ② --doc 实际常传**文件路径**（如 data/task-registry.jsonl），拿它按 '-' 切
        #      第一名是 "data/tas"，[:8] 还是 "data/tas" ⇒ 路径当文档标识，永远错
        # 坏 id 的危害不是难看：--supersede 时新卡靠 legacy_id 做别名，
        # 拼坏了 auto-president-todo.py 的别名回指就断链（DP/VP 13:37 那条注释即此机制）。
        # 修法：target 两侧用 '-' 明确分隔；doc 取 basename 去扩展名、只留 [A-Za-z0-9_-]，
        # 取不到就给 "nodoc"（宁可没信息，不要拼出看似有信息实则错误的片段）。
        _t = str(a.target or "").strip()
        _bn = os.path.basename(str(a.doc or "").strip()).rsplit(".", 1)[0]
        _ds = "".join(ch for ch in _bn if ch.isalnum() or ch in "_-")[:8] or "nodoc"
        rid = f"RUL-SEQ-{_t}-{_ds}" if _t else f"RUL-SEQ-unnamed-{_ds}"
    else:
        rid = f"RUL-{slug(a.category)}-{now[:19].replace('-', '').replace(':', '').replace('T', '-')}"

    _DRY_FP0 = _queue_fingerprint()      # ★ dry-run 起点指纹（任何写动作之前）
    _rec_line = " ".join(str(getattr(a, "recommendation", "") or "").split()).strip()
    _lineage = {}
    if _amend_of:
        _lineage = {"amend_of": _amend_of, "amended_at": now}
    elif _supersede_of:
        _lineage = {"supersedes": _supersede_of, "supersede_reason": _supersede_reason, "superseded_at": now}
    row = {
        "ts": now,
        "id": rid,
        # TSK-DEL-0657 AC②：预写行（--supersede/--amend 在调 register **之前**落盘）原先没有 task_id 键
        # ⇒ 队列里出现 task_id='' 的行（实测 98/376=26%）。先填派生 id 兜底，register 成功后
        # 由下方 `_fix` 修正行覆盖成真 task_id（append-only，最后一行是真值）。
        "task_id": rid,
        "category": a.category,
        "doc": a.doc,
        "target": a.target,
        "title": title,
        # 第 272/281 条：此前落 a.options（argparse 原始 JSON 字符串）⇒ 队列行 options 是 str；
        # 而 C22 只数 '{"label"' 出现次数、不校验类型 ⇒ 报"options(3) 已落库"但存的是字符串，
        # 下游 auto-president-todo.py 拿到的"选项"取决于怎么 parse（同块台面两种真相）。
        # 统一走 _coerce_options（幂等：list 原样返回、str 解析）。
        "options": _coerce_options(a.options),
        "note": note,
        "by": a.by,
        "status": "queued",
        # TSK-DEC-0800 ①：只在给了 --recommendation 时才落键（旧流程行形状零变化）
        **({"recommendation": _rec_line} if _rec_line else {}),
        **({"lineage": _lineage, "superseded_by": None} if _lineage else {}),
        "quality": {
            "req": "REQ-013",
            "hash": h,
            "hash_orig": h_orig,
            "title_source": title_src,
            # ★ 三格同屏（arch §四 第四格）：**你给的东西被替换后才被读** ——
            #   只报"最终标题"时，替换在报表上与"你没给"同形。
            **_title_evidence,
            "note_filled": filled,
            "title_problems_before": title_problems(t0),
            "checked_at": now,
        },
    }


    if _lineage and a.dry_run:
        # ★★ 2026-12-01T09:1x：dry-run 在这里**必须停手**（原实现漏了这一步 ⇒ 实测写了两行）
        _log("[stage] DRY-RUN：本该追加 **2 行**（新版本行 + 原行 superseded 副本），**已拦下不写**")
        _log("[stage] DRY-RUN 将写行①：%s" % json.dumps(row, ensure_ascii=False)[:200])
        _old_pv = dict(_target_row)
        _old_pv["status"] = "superseded"
        _old_pv["superseded_by"] = rid
        _log("[stage] DRY-RUN 将写行②：%s" % json.dumps(_old_pv, ensure_ascii=False)[:200])
    elif _lineage:
        # TSK-DEL-0469：append-only —— 不删原行，只追加两行：
        #   ① 新版本行（lineage 指向原卡）  ② 原行副本 status=superseded + superseded_by=<新 id>
        os.makedirs(os.path.dirname(QUEUE), exist_ok=True)
        _old = dict(_target_row)
        _old["status"] = "superseded"
        _old["superseded_by"] = rid
        _old["superseded_at"] = now
        if _supersede_reason:
            _old["supersede_reason"] = _supersede_reason
        with open(QUEUE, "a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
            f.write(json.dumps(_old, ensure_ascii=False) + "\n")
        _log(f"[stage] {'AMEND' if _amend_of else 'SUPERSEDE'} {_amend_of or _supersede_of} → {rid}"
             + (f"（原因：{_supersede_reason}）" if _supersede_reason else ""))
        _log(f"[stage] 原行未删，已追加 status=superseded + superseded_by={rid}（append-only）")
        # 2026-11-24 19:28：只标 QUEUE 不够 —— 卡一旦上板，总裁看的是 PENDING（pending-rulings.json）。
        # 实测：TSK-DEC-0491 supersede 后 8300 仍显示 status=pending_president 且选项还是被 VP 驳回的 A，
        # 等于「旧的被驳回方案还摆在总裁面前」。这里同步 PENDING 里同 id 卡的状态，append 血缘。
        try:
            if os.path.exists(PENDING):
                _pd = json.load(open(PENDING, encoding="utf-8"))
                _changed = 0
                for _k in ("president_items", "incomplete_items", "items"):
                    for _it in (_pd.get(_k) or []):
                        if isinstance(_it, dict) and str(_it.get("id")) == str(_supersede_of or _amend_of):
                            _it["status"] = "superseded"
                            _it["superseded_by"] = rid
                            _it["superseded_at"] = now
                            if _supersede_reason:
                                _it["supersede_reason"] = _supersede_reason
                            _changed += 1
                if _changed:
                    _tmp = PENDING + ".tmp"
                    with open(_tmp, "w", encoding="utf-8") as _f:
                        json.dump(_pd, _f, ensure_ascii=False, indent=1)
                    os.replace(_tmp, PENDING)
                    _log(f"[stage] 已同步台上状态：{_supersede_of or _amend_of} → status=superseded，superseded_by={rid}（{_changed} 处）")
                else:
                    _log(f"[stage] 台上未见 {_supersede_of or _amend_of}（可能尚未上板），无需同步")
        except Exception as _e:
            _log(f"[stage] ⚠️ 台上状态同步失败（队列已标，台上可能仍显旧卡）：{_e}")

    if not t0:
        _log(f"NOTE: 未填 --title，已用 note/类别名重写为：{row['title']}")
    
    # === 新流程：调 task-register.py 写入 task-registry.jsonl ===
    import subprocess
    # TSK-DEL-0393 C22（VP 2026-11-20 19:0x 实测）：校验过的 --options 必须在装配时带上。
    # 原 task_json 无 options 键 ⇒ 下游只能从 note 文本反推 ⇒ 反推失败塞兜底 A/B。
    _opts = []
    try:
        if a.options:
            _opts = _coerce_options(a.options) or []      # TSK-DEL-0469③：list 也兜住
        if not isinstance(_opts, list):
            _opts = []
    except Exception:
        _opts = []
    task_json = {
        "category": "DEC",
        "sub_type": "DEC-RULING",
        "origin": "president",
        "channel": "audit" if a.category in ("GATE_SIGNOFF_GAP", "AUDIT_REJECTED_NEEDS_RERULE", "CCB_UNRULED") else "conversation",
        "title": title,
        "status": "pending",
        # TSK-DEC-0685 AC④（VP 925：214 张卡 owner 全是 chenxiaojiu，173 张已终结）：
        # 缺省**不许**填 dispatcher 或当前会话席位 —— 默认值填成具体值，会让"没人被指定"
        # 看起来像"已有指定"，而 214 张卡走完全程没有一处逻辑读过 owner_is_default。
        # 正解是留空（896）：写 owner_unresolved，并由 task-update 拦住推进。
        "owner_seat": (a.owner or "owner_unresolved"),
        # 自领单必须给见证席（task-register 3.62 / TSK-DEL-0473），否则 E_WITNESS_REQUIRED 永久不可闭环
        **({"witness_seat": a.witness_seat} if getattr(a, "witness_seat", "") else {}),
        "owner_is_default": (not a.owner),
        "severity": "P1" if a.category in ("HIGH_SEV_ANNOTATION_OPEN", "GATE_SIGNOFF_GAP") else "P2",
        "dedup_key": (h + "#amend:" + _amend_of) if _amend_of else ((h + "#supersede:" + _supersede_of) if _supersede_of else h),
        "ref": f"stage:{a.category}:{a.doc}:{a.target or ''}",
        "acceptance_criteria": f"总裁已在待办台完成裁决（approved/rejected），裁决记录落库且台面状态更新为 ruled",
        # GRV-0339⑤（总裁 11-17）：六要素 note 常 800-1300 字，原 [:500] 会截断在【选项】/【影响】句中
        # （0326/0322 被截到恰好 500 字实证）。上台入口放开到 4000，渲染端由 serve.py 分支1c 负责不截断。
        "note": note[:4000],
        "action": row.get("action", "sign_verdict"),
        "trigger_category": a.category,
        "doc": a.doc,
        "target": a.target,
        "by": a.by,
        # TSK-DEC-0402 裁 A 的入口强制字段（2026-11-21）：上台路径原本没带 dispatcher/stage，
        # 0402-A 门落地后每一次上台都被 register 拒绝 ⇒ stage 又把 rc=1 当成「去重命中」，
        # 输出 `DUP（去重命中）id= `（空 id）而卡片根本没上台。责任人：陈小九（实现 0402-A 时漏改本路径）。
        # TSK-DEL-0731 AC2：模版必填（40ff6e7d 之后 register 硬要求）；缺省按类别选并打印
        "process_template": (getattr(a, "process_template", "") or
                             _TEMPLATE_BY_CATEGORY.get(a.category, _DEFAULT_TEMPLATE)),
        "dispatcher": a.by,
        # TSK-DEL-0731 AC2：机器代账留痕（dispatcher 是人的账位，by_machine 是真正触发者）
        **({"by_machine": a.by_machine} if getattr(a, "by_machine", "") else {}),
        "stage": "登记",
        # C22：顶层 options + ruling.options 双写（渲染侧读 registry.options；旧行为读 ruling.options）
        "options": _opts,
        # 回填标记与凭证落 **registry 行**（不被重写），不落派生件
        **({"backfilled_from": a.backfilled_from, "backfill_evidence": a.evidence}
           if a.backfilled_from else {}),
        **(_lineage or {}),
        "ruling": {"status": "pending", "options": _opts},
    }
    
    # ★ TSK-DEL-0731 AC2（陈方弦 2026-11-27 那条的续）：dry-run 必须拿**真载荷**（task_json）——
    #   否则 dry-run 通过而真跑被拒（他实测 rc=0 vs rc=20），"样例合法"是假的。
    if a.dry_run:
        # ★ 「未写队列」这句话由**域**给证据，不由本工具自己印（见 _queue_fingerprint 注释）
        _fp_before, _fp_after = _DRY_FP0, _queue_fingerprint()
        _same = (_fp_before.get("sha12") == _fp_after.get("sha12")
                 and _fp_before.get("size") == _fp_after.get("size"))
        _log("[stage] DRY-RUN 域侧证据（队列文件前后指纹）：")
        _log("        前：size=%s mtime=%s sha12=%s"
             % (_fp_before.get("size"), _fp_before.get("mtime"), _fp_before.get("sha12")))
        _log("        后：size=%s mtime=%s sha12=%s"
             % (_fp_after.get("size"), _fp_after.get("mtime"), _fp_after.get("sha12")))
        if not _same:
            _log("[stage] ❌ DRY-RUN **写了盘**（前后指纹不同）⇒ 这是缺陷，不是预演"
                 "（E_DRY_RUN_WROTE）；请按域证据排查是哪一段 append 漏了 dry-run 判断")
            sys.exit(_emit("dry_run_wrote", 4, stage_id=rid,
                           next_action="dry-run 污染队列：先修工具再重跑（本行不是上台成功）"))
        _log("[stage] DRY-RUN（**未写队列** —— 上方前后指纹相同，这是域给的证据，不是本工具的自述）")
        _log("[stage] DRY-RUN 已校验：参数形态 / 六段格式 / 去重 hash / 选项 JSON / register 载荷字段")
        _log("[stage] DRY-RUN **未校验**：queue 落盘写入 / auto-president-todo 投影 / 工作台可见性 "
             "⇒ dry-run 通过 ≠ 真跑通过；上台成功以 `[stage] queued id=` 为准")
        if dup:
            _log("[stage] DUP 命中（hash=%s）：真跑将跳过。" % h)
        _log(json.dumps(dict(row, register_payload=task_json), ensure_ascii=False, indent=2))
        sys.exit(_emit("queued", 0, stage_id=rid,
                       next_action="DRY-RUN 预演（未写队列）；去掉 --dry-run 即真上台"))
    # ★★★ TSK-DEL-0819 修复①（今晚实证两次）：原 `timeout=10` **太短** ——
    #   task-register.py 在台账 1739 行时一次登记要约 20–40 s，超时被杀 ⇒
    #   **行没写、队列没入、总裁台面上什么都没有**，而调用方只看到 TimeoutExpired。
    #   更坏的是：超时发生在**写之后**还是**写之前**无法从异常判断 ⇒ 必须去台账复核。
    #   ⇒ ①超时抬到 90 s（可容忍慢登记）；②超时后**必须回查台账**，把"到底写没写"印出来
    #      （fail-open 不许沉默；这与"失败必须打印写了哪一行"是同一条）。
    _REG_TIMEOUT = 90
    try:
        r = subprocess.run(
            ["python3", os.path.join(ROOT, "tools", "task-register.py"), "--json",
             json.dumps(task_json, ensure_ascii=False)],
            capture_output=True, text=True, timeout=_REG_TIMEOUT
        )
    except subprocess.TimeoutExpired:
        # 回查：这条 dedup_key 到底落盘了没有？
        import hashlib as _hl
        _dk = task_json.get("dedup_key") or ""
        _found = []
        try:
            for _line in open(os.path.join(ROOT, "data/task-registry.jsonl"), encoding="utf-8", errors="replace"):
                if _dk and _dk in _line:
                    _found.append(_line[:120])
        except OSError:
            pass
        _log("[stage] ❌ 登记超时（>%ds）｜dedup_key=%s｜台账回查：**%s**"
             % (_REG_TIMEOUT, _dk,
                ("已写入 %d 行（行在、队列未入 ⇒ 重跑会 DUP）" % len(_found)) if _found
                else "未写入（行不在 ⇒ 可直接重跑）"))
        if _found:
            for _f in _found[:2]:
                _log("        行：%s" % _f.replace("\n", " ")[:110])
        sys.exit(_emit("error", 64, next_action="登记超时；按上面的台账回查结果决定重跑或补队列"))
    
    tsk_id = ""
    _cls = classify_register_result(r.returncode, r.stdout)
    tsk_id = _cls["task_id"]
    if r.returncode in (0, 1):  # 0=新注册, 1=去重命中或校验失败（靠 message 区分，见 classify_register_result）
        try:
            if r.returncode == 1:
                if _cls["outcome"] == "rejected":
                    for _p in _cls["problems"]:
                        _log(f"[stage] ❌ {_p}")
                    _log(f"[stage] REJECTED（register 校验失败，不是去重）id= category={a.category} doc={a.doc} by={a.by}")
                    sys.exit(_emit("rejected", 64, reason_code="E_REGISTER_REJECTED", disposition="caller", stage_id="", task_id="", problems=_cls["problems"],
                                   next_action="register 校验失败：按 problems 补字段后重新上台（不是重复，卡片没上台）"))
                _dd = dedup_content_diff(a.supersede or tsk_id, a.note)
                _log(f"[stage] DUP（去重命中）id={tsk_id} (legacy={rid}) category={a.category} doc={a.doc} by={a.by} hash={h}")
                if _dd.get("same") is False:
                    _log(f"[stage] ⚠ **同键但正文不同**：既有 {_dd['existing_len']} 字 vs 本次 {_dd['incoming_len']} 字"
                         f"（同键 {_dd['rows_with_key']} 行，最新 {_dd['newest_id']}）⇒ 这是**第 N 版，不是幂等成功**")
                    _log("[stage]    去重键不含正文（category/doc/target/title），所以它区分不了版本；"
                         "按 DUP 给的 id 去读会读到**旧前提**")
                elif _dd.get("same") is None:
                    # ★ 2026-11-29T15:1x（陈方弦 12:26 §二 那一刀）：空正文不构成"同一件事"的证据。
                    #   队列里最大的一组 18 行正文全空 ⇒ 旧实现 `_norm_ws("")==_norm_ws("")` ⇒ 18 行互相
                    #   判成「幂等成功」。空正文组比异文组更危险：连"内容不同"都看不出来。
                    #   所以这里**不许报 10**（10 读起来是"放心，重复了而已"），改报 22=没测到/不可判。
                    _log(f"[stage] ⚠ **同键但正文不可判**：既有 {_dd['existing_len']} 字 / 本次 {_dd['incoming_len']} 字"
                         f"（同键 {_dd['rows_with_key']} 行）⇒ 空正文 ≠ 相同正文，也不是新版")
                _log_submission(tsk_id, "duplicate", rid)  # V5：提交日志
                if _dd.get("same") is None:
                    sys.exit(_emit("not_measured", 22, reason_code="E_DUP_BODY_EMPTY_UNJUDGEABLE", disposition="caller", stage_id=tsk_id, task_id=tsk_id,
                                   next_action=("同键行已存在，但至少一侧正文为空 ⇒ **不可判**（既不是幂等成功、"
                                                "也不是新版本）。请把本版前提写进 --note 后重试；"
                                                "或显式用 --supersede %s 引用已有卡" % (tsk_id,)),
                                   extra={"dedup_content": _dd, "reason_code": "E_DUP_UNJUDGEABLE_NULL_SIDE",
                                         "disposition": "author"}))
                _na = ("同键已存在（幂等成功），无需重复上台；如需处理请引用已有卡"
                       if _dd.get("same") is not False else
                       ("同键但正文不同：本次是第 N 版，请引用 %s（最新行），不要按 %s 读旧前提"
                        % (_dd.get("newest_id") or "新行", tsk_id)))
                sys.exit(_emit("already_exists", 10, reason_code="E_SAME_CONTENT_ALREADY_STAGED", stage_id=tsk_id, task_id=tsk_id,
                               next_action=_na, extra={"dedup_content": _dd}))
            # TSK-DEL-0657 AC②：registered 但取不到 id ⇒ **在此退出**（下面才是写 QUEUE 行与打成功标志）。
            # 原先的顺序是「先写队列行（task_id=''）→ 再 C22 报找不到 id=」⇒ 写半条 + 报失败 + 重试自增。
            _guard = guard_registered_id(_cls["outcome"], tsk_id)
            if _guard:
                _log(f"[stage] ❌ {_guard}")
                sys.exit(_emit("rejected", 22, stage_id=rid, task_id="", reason_code="E_REGISTER_STDOUT_UNPARSED", disposition="author",
                               problems=[_guard],
                               next_action="register 的 stdout 解析不到 id：先修 stdout 形状（或本工具的解析），"
                                           "**不要**用重试绕过——重试只会多写一条空 task_id 行",
                               extra={"reason_code": "E_REGISTER_STDOUT_UNPARSABLE", "disposition": "author"}))
            _log(f"[stage] registered id={tsk_id} (legacy={rid}) category={a.category} doc={a.doc} by={a.by} hash={h}")
            # 2026-11-26T12:02 修 BUG（陈方弦 §83.5 给出语义定位；其行号偏移不一致，我按实文件复核后落地）
            #   时间更正：前一行原写"15:22"是我凭估不查 date 生成的假时间，2026-11-26T12:10 按 date 实读更正。
            # 正常注册路径此前**从不写 president-pending-queue.jsonl**（只有 _lineage 的修正行会写），
            # 而纪律要求的成功标志 `[stage] queued id=…` 只打印在下方 except 分支里
            # ⇒ 看到那行 = 出了异常；正常上台既不写队列、也不打印该标记，但 :1131 无条件记 submissions=queued、
            #   :1132 无条件 rc=0 ⇒ 三处留痕里两处写"意图"，一处（队列）才是"事实"。
            # 后果：当天新上台的卡在队列里查不到 ⇒ --amend/--supersede 全部 E_NO_STAGE_ID（已上板却不可修订）。
            # 修法：正常路径补写队列行并打印 queued。_lineage 分支已由下方修正行写入，这里不再重复写（只补打印）。
            # 下方 except 那行保留（异常也要留痕），但其语义是"异常兜底留痕"，不是成功标志。
            if not _lineage:
                _q = dict(row)
                _q["task_id"] = tsk_id
                try:
                    with open(QUEUE, "a", encoding="utf-8") as _qf:
                        _qf.write(json.dumps(_q, ensure_ascii=False) + "\n")
                except Exception as _qe:
                    # TSK-DEL-0590 AC⑥（陈方弦 §95 复核指出）：这里原先只 _log 不退出，
                    # 随后 :1114 **无条件**打印 `[stage] queued`、C22 还会通过、rc=0
                    # ⇒ 写失败与写成功打印同一个成功标志。实测（QUEUE 只读）：
                    #    rc=0 / 打 ❌ / 打 [stage] queued / C22 ✅ 四件事同时发生。
                    # 修法：写失败即以非 0 退出，且**不再打成功标志**（退出发生在打印之前）。
                    _log(f"[stage] ❌ 队列写入失败：{_qe}（本次未落盘，后续 --amend/--supersede 将不可用）")
                    # ★ 陈方弦 2026-11-28 12:46 第③条：跨两个文件的原子性不能靠"后写的失败就不算数"保证 ——
                    #   台账里的卡**已经注册成功了**，队列没写 ⇒ 半条状态搬到了"台账有卡、队列无行"这一对文件之间。
                    #   处置：卡上落一条 stage_state=queue_failed 的痕迹，让下一个读者能看到"这张卡停在半个动作上"，
                    #   而不是只看到一张正常的卡。**不改卡状态**（它确实注册成功了），只标事实。
                    # ★★ 2026-11-28 13:0x 本席实测补正（把 55991744 第一版的两处洞都堵上）：
                    #   洞① 裁决卡（DEC）的 note 必须过 V2 判据（六要素+每选项三件套+不裁会怎样）
                    #        ⇒ 直接 `--note <裸标记>` 必被拒 RUL_V2_REJECTED；
                    #   洞② 第一版只看 stdout、不看 rc、也不回读 ⇒ **打了「已落痕」却一行没写**。
                    #        这正是本单自己的病的镜像：从「写成功却报失败」翻成「报成功却没写」。
                    #   修法：①「原 note + 标记」拼成整段（保住六要素）②必须 rc==0 **且回读命中**
                    #        才允许打成功标志；否则打 ❌ 并把 rc 与 stderr 尾巴一起吐出来。
                    try:
                        _reg_p = os.environ.get("TASK_REGISTRY") or os.path.join(ROOT, "data", "task-registry.jsonl")

                        def _last_row_of(_tid):
                            _row = None
                            with open(_reg_p, encoding="utf-8") as _rf:
                                for _ln in _rf:
                                    if not _ln.strip():
                                        continue
                                    try:
                                        _r = json.loads(_ln)
                                    except Exception:
                                        continue
                                    if _r.get("id") == _tid:
                                        _row = _r
                            return _row

                        _mark = ("【stage_state=queue_failed】上台时队列写入失败：%s。"
                                 "⇒ 本卡已注册但**未上台面**（president-pending-queue.jsonl 无对应行），"
                                 "修好队列可写性后须重跑 stage（禁止以 stdout 成功标志判上台成功）。"
                                 "留痕方=stage-president-item.py 的失败分支。" % str(_qe)[:200])
                        _prev_row = _last_row_of(tsk_id)
                        _prev_note = str((_prev_row or {}).get("note") or "").rstrip()
                        # ★ 标记必须放**最前**：task-update 写 change_history 时只截 str(note)[:120]
                        #   （task-update.py:1537）⇒ 追加在末尾的长 note 里，标记永远进不了 change_history，
                        #   而 TSK-DEL-0661 AC③ 要求的正是「change_history 里能看到这串」。实测：追加版命中 0 条。
                        _new_note = (_mark + "\n\n" + _prev_note) if _prev_note else _mark
                        # ★ 2026-11-29 00:27 实测（差分 B 跑出来的真缺陷）：
                        #   原实现走 `task-update --note`，而**裁决卡 note 要过 V2 校验**
                        #   （RUL_V2_REJECTED：选项缺『选完会发生什么』）⇒ 兜底留痕被兜底对象拒写，
                        #   「半条痕迹」根本落不了盘。⇒ 机器标记走专用通道 --mark-stage-state
                        #   （写 stage_state 字段 + change_history(action=stage_state)），不受正文校验管辖。
                        _pr = subprocess.run([sys.executable, os.path.join(ROOT, "tools", "task-update.py"),
                                              "--id", tsk_id,
                                              "--mark-stage-state", "queue_failed",
                                              "--reason-msg", "标记 stage_state=queue_failed（跨文件半条状态）"],
                                             capture_output=True, text=True, timeout=30)
                        _back = _last_row_of(tsk_id) or {}
                        _hit = str(_back.get("stage_state") or "") == "queue_failed" \
                            or "stage_state=queue_failed" in str(_back.get("note") or "")
                        if _pr.returncode == 0 and _hit:
                            # ★★ 2026-11-29T00:56 陈方瑟实测（我复现确认其条件性）：
                            #   这里原来**还会**再走一次 `task-update --note`，于是同一个失败事件留两条痕：
                            #     台账 3 行（注册 / stage_state / note），且第 3 行把卡的正文 note
                            #     前插成 `【stage_state=queue_failed】…` 原 note 只留在 note_overwritten 里。
                            #   ⇒ 三个后果：① 痕迹重复（"留痕存在"为真、"恰好一条"为假）
                            #     ② 一个"标记"改写了被标记对象的正文（副作用）
                            #     ③ 旧路径是否成功取决于正文能否过 V2 ⇒ 同一 bug 在两种内容上表现不同，
                            #        比"总是失败"更难发现（她的沙箱能过 V2，所以跑出 3 行；我的被 V2 拒，只有 2 行）。
                            #   修：机器通道成功 ⇒ 就是全部留痕，**不再走 note 通道**（幂等：一条事件一条痕）。
                            _log("[stage] 🔖 已在卡上落 stage_state=queue_failed（跨文件半条状态可见；note 未改写）")
                        else:
                            _log("[stage] ❌ 半条痕迹**未**落盘（task-update rc=%s，回读命中=%s）：%s"
                                 % (_pr.returncode, _hit, (str(_pr.stdout) + str(_pr.stderr))[-200:]))
                    except Exception as _me:
                        _log("[stage] ⚠️ 落 stage_state 失败：%s（至少队列失败已非 0 退出）" % _me)
                    sys.exit(_emit("rejected", 22, stage_id=tsk_id, task_id=tsk_id, reason_code="E_QUEUE_NOT_WRITTEN", disposition="env",
                                   problems=[f"QUEUE 未落盘：{_qe}"],
                                   next_action="队列未落盘 ⇒ 本次上台未完成（台账可能已有行、队列没有 "
                                               "⇒ 即 TSK-DEL-0590 的丢卡形态）。修复 QUEUE 可写性后重跑；"
                                               "禁止以 stdout 的成功标志判上台成功",
                                   extra={"reason_code": "E_QUEUE_NOT_WRITTEN", "disposition": "env"}))
            _commit_queue("queued id=%s" % tsk_id)
            _log(f"[stage] queued id={tsk_id} category={a.category} doc={a.doc} target={a.target} by={a.by} hash={h}")
            # 2026-11-24 15:45 修 BUG（总裁实测「目标项不存在: RUL-...-045342-v2」）：
            # --supersede/--amend 分支在调 task-register **之前**就把队列行写了，那时还没有 task_id，
            # 于是新版本行 task_id 恒为空 ⇒ 看板按 id 找不到目标项、点任何按钮都报「目标项不存在」。
            # append-only 补一条同 id 的修正行（最后一行是真值），把 task_id 补上。
            if _lineage:
                _fix = dict(row)
                _fix["task_id"] = tsk_id
                try:
                    with open(QUEUE, "a", encoding="utf-8") as f:
                        f.write(json.dumps(_fix, ensure_ascii=False) + "\n")
                    _log(f"[stage] 🔧 补齐 {rid} 的 task_id={tsk_id}（append-only 修正行；否则看板报「目标项不存在」）")
                except Exception as _e:
                    # 同理（TSK-DEL-0590 AC⑥）：补 task_id 失败会让看板按 id 找不到目标项、
                    # 点任何按钮都报「目标项不存在」—— 这是用户可见的功能损坏，不能只留一行 ⚠️ 就放过。
                    _log(f"[stage] ⚠️ 补 task_id 失败：{_e}")
                    sys.exit(_emit("rejected", 22, stage_id=tsk_id, task_id=tsk_id, reason_code="E_QUEUE_FIXROW_NOT_WRITTEN", disposition="env",
                                   problems=[f"QUEUE 修正行未落盘：{_e}"],
                                   next_action="修正行未落盘 ⇒ 看板将报「目标项不存在」。修复 QUEUE 可写性后重跑"))
            # C22 落盘读回断言：落盘后 options 必须非空且 label 与入参逐条一致，否则报错退出
            _ok, _probs = _verify_options_persisted(tsk_id, _opts)
            if not _ok:
                for _p in _probs:
                    _log(f"[stage] ❌ {_p}")
                sys.exit(_emit("rejected", 3, reason_code="E_OPTIONS_NOT_PERSISTED", disposition="author", stage_id=tsk_id, task_id=tsk_id, problems=_probs,
                               next_action="C22 落盘断言失败：--options 未真正落进台账，请检查 task-register 装配（禁止以 note 文本反推替代）"))
            else:
                _log(f"[stage] ✅ C22 落盘断言通过：options({len(_opts)}) 已落库，label 与入参一致")
        except Exception:
            # TSK-DEL-0590 补（陈方弦 §87 复核）：这里原先与正常路径**打印同一前缀**
            # `[stage] queued id=`，但语义相反 —— 它代表"后续步骤抛异常了，只把队列写了"。
            # 纪律把 `[stage] queued` 当"上台成功"的凭据 ⇒ 异常也会满足该判据。
            # 改前缀而非删行：保留留痕，同时让"成功"与"异常兜底"在文本上不可混淆。
            _commit_queue("error-queued id=%s" % rid)
            _log(f"[stage] ERROR-queued id={rid} category={a.category} doc={a.doc} target={a.target} by={a.by} hash={h} —— ⚠️ 这是异常兜底留痕，不是上台成功凭据")
    else:
        # fallback: 写旧队列（向后兼容）
        os.makedirs(os.path.dirname(QUEUE), exist_ok=True)
        with open(QUEUE, "a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
        _commit_queue("legacy queued id=%s" % rid)
        _log(f"[stage] queued (legacy) id={rid} category={a.category} doc={a.doc} target={a.target} by={a.by} hash={h}")
        if r.stderr:
            _log(f"[stage] WARNING: {r.stderr.strip()[:200]}")

    # V5：提交日志（queued）
    _log_submission(tsk_id or rid, "queued", rid)
    sys.exit(_emit("queued", 0, stage_id=rid, task_id=tsk_id,
                   next_action="已上台（队列已写），等待总裁/VP 裁决"))



if __name__ == "__main__":
    # ★ 2026-11-29T13:2x 实测：`--verify` 明明返回 3（没这一行），进程 rc 却是 0 ——
    #   因为 `main()` 的返回值被丢掉了 ⇒ **"查不到"与"查到了"在调用方看来同形**。
    #   `--verify` 存在的意义就是给自动化一条判据 ⇒ 出口必须真的带上结论。
    sys.exit(main())



