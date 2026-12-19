#!/usr/bin/env python3
"""_test-evidence-ref.py — T4 stage 判据单一解析函数 表驱动用例（CCB-20261210 §2.2 / TSK-DEL-0954）。

三阶自证（R-20261211）：
  一阶（好实现绿）：规范形态/真实 4 段形态命中台面 ⇒ valid；commit/ci/log 各态如预期；
  二阶（坏实现反例必红）：§2.2.3 反例 stage:TSK-XXX:not-exist 必须红；
    规范形态 queue_id 不在台面必须红（§2.2.2「强制校验 queue_id 真实存在」）；
    commit 非 hex / 不存在、ci 缺失/空/超 90 天 必须红；
  三阶（负控）：台面文件不可读 ⇒ stage fail-closed 全红（不得静默放行）；
    同一输入两次解析 ⇒ 同一结论（§2.2.4 acceptance1 确定性）。
两侧一致性（§2.2.4）：门禁适配（task-gate 形状 (ok,info,errors)）与催办适配
  （exception-candidates 的 legal_wait:staged 判定）对同一 ref 结论一致。
"""
import datetime as dt
import json
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import evidence_ref as ER  # noqa: E402

PASS = 0
FAIL = []


def check(name, cond, detail=""):
    global PASS
    if cond:
        PASS += 1
    else:
        FAIL.append("%s %s" % (name, detail))


def mk_surface(tmp, queue_rows=(), board_items=None, board_lists=None):
    qp = os.path.join(tmp, "queue.jsonl")
    bp = os.path.join(tmp, "board.json")
    with open(qp, "w", encoding="utf-8") as f:
        for r in queue_rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    bd = board_lists if board_lists is not None else {
        "president_items": board_items or [], "archived_items": []}
    with open(bp, "w", encoding="utf-8") as f:
        json.dump(bd, f, ensure_ascii=False)
    return qp, bp


def P(ref, qp, bp, root=None):
    return ER.parse_evidence_ref(ref, root=root or REPO, queue_path=qp, board_path=bp)


# ---------- 固定台面：队列 2 行 + board 1 项 ----------
_tmp = tempfile.mkdtemp(prefix="ev-ref-test-")
QP, BP = mk_surface(_tmp,
                    queue_rows=[{"id": "RUL-X-1", "task_id": "TSK-DEC-0601", "status": "queued"},
                                {"id": "RUL-Y", "task_id": "TSK-DEL-0001", "status": "superseded"}],
                    board_items=[{"id": "TSK-DEL-0002", "task_id": "TSK-DEL-0002",
                                  "title": "board 桥接项"}])

# ---------- 一阶：好实现 ----------
# 规范形态 stage:<task_id>:<queue_id>，queue_id 在台面 ⇒ valid（§2.2.2 卡A语义）
r = P("stage:TSK-DEC-0601:RUL-X-1", QP, BP)
check("canonical-valid", r["valid"] and r["kind"] == "stage", r.get("reason", ""))
check("canonical-target", r.get("target") == "RUL-X-1", str(r.get("target")))

# 真实 4 段形态 stage:<category>:<doc>:<target>，target 段命中台面 ⇒ valid
r = P("stage:GATE_SIGNOFF_GAP:tools/x.py:TSK-DEL-0001", QP, BP)
check("real-form-queue-hit", r["valid"], r.get("reason", ""))

# board 桥接（stage-orphan-check v2 教训：只查队列会把 27/31 在台面项误判孤儿）
r = P("stage:CCB_UNRULED:docs/x.md:TSK-DEL-0002", QP, BP)
check("real-form-board-hit", r["valid"], r.get("reason", ""))

# superseded 队列行也算「存在」（CCB 字面是存在性；status 过滤是 stage-orphan-check 的活）
r = P("stage:TSK-DEL-0001:RUL-Y", QP, BP)
check("superseded-row-counts", r["valid"], r.get("reason", ""))

# commit：真实 vcompany 提交（陈正齐核验席纪要 commit）
GOOD_SHA = "8f5cbe5486f07c14120241fd9606b7ca76f4e7dc"
r = ER.parse_evidence_ref("commit:" + GOOD_SHA, root=REPO)
check("commit-valid", r["valid"] and r["kind"] == "commit", r.get("reason", ""))
check("commit-info", r["info"].get("sha") == GOOD_SHA and "@vcompany.local" in r["info"].get("email", ""),
      json.dumps(r.get("info", {}), ensure_ascii=False))

# ci：临时产物文件
art_dir = os.path.join(_tmp, "artifacts")
os.makedirs(art_dir, exist_ok=True)
art = os.path.join(art_dir, "ci.json")
with open(art, "w", encoding="utf-8") as f:
    f.write('{"ok": true}')
r = ER.parse_evidence_ref("ci:artifacts/ci.json", root=_tmp)
check("ci-valid", r["valid"] and r["kind"] == "ci", r.get("reason", ""))
r = ER.parse_evidence_ref("browser:artifacts/ci.json", root=_tmp)
check("browser-valid", r["valid"], r.get("reason", ""))

# ---------- 二阶：反例必须红 ----------
# §2.2.3 反例：stage:TSK-XXX:not-exist（队列无此 id）⇒ invalid
r = P("stage:TSK-XXX:not-exist", QP, BP)
check("counter-example-red", not r["valid"], "反例必须红（CCB §2.2.3）")

# 规范形态但 queue_id 是假的（task 在台面也不能放行：§2.2.2 强制校验 queue_id 存在）
r = P("stage:TSK-DEC-0601:RUL-FAKE", QP, BP)
check("canonical-qid-missing-red", not r["valid"], "queue_id 不存在必须红")

# 真实形态无任何段命中台面 ⇒ 红（声称上台但台面无法核验）
r = P("stage:GATE_SIGNOFF_GAP:tools/task-gate.py:", QP, BP)
check("real-form-miss-red", not r["valid"], "无段命中必须红")

# stage: 空内容 / 裸 stage
r = P("stage:", QP, BP)
check("stage-empty-red", not r["valid"])
r = P("stage", QP, BP)
check("stage-no-colon-red", not r["valid"])

# commit 坏态：非 hex / 不存在
r = ER.parse_evidence_ref("commit:zzz", root=REPO)
check("commit-nonhex-red", not r["valid"])
r = ER.parse_evidence_ref("commit:0000000000000000000000000000000000000000", root=REPO)
check("commit-nonexist-red", not r["valid"])

# ci 坏态：不存在 / 空文件 / 超 90 天
r = ER.parse_evidence_ref("ci:artifacts/nope.json", root=_tmp)
check("ci-missing-red", not r["valid"])
empty = os.path.join(_tmp, "artifacts", "empty.json")
open(empty, "w").close()
r = ER.parse_evidence_ref("ci:artifacts/empty.json", root=_tmp)
check("ci-empty-red", not r["valid"])
stale = os.path.join(_tmp, "artifacts", "stale.json")
with open(stale, "w", encoding="utf-8") as f:
    f.write("x")
old = dt.datetime.now().timestamp() - 91 * 86400
os.utime(stale, (old, old))
r = ER.parse_evidence_ref("ci:artifacts/stale.json", root=_tmp)
check("ci-stale-red", not r["valid"])

# 未知 kind / 无冒号 / 空输入
r = ER.parse_evidence_ref("doc:foo.md", root=REPO)
check("unknown-kind-red", not r["valid"] and "未知证据类型" in r["reason"], r.get("reason", ""))
r = ER.parse_evidence_ref("no-colon-here", root=REPO)
check("no-colon-red", not r["valid"])
r = ER.parse_evidence_ref("", root=REPO)
check("empty-ref-red", not r["valid"])
r = ER.parse_evidence_ref(None, root=REPO)
check("none-ref-red", not r["valid"])

# ---------- 三阶：负控 ----------
# 台面文件不可读 ⇒ fail-closed 全红（不得静默放行）
r = P("stage:TSK-DEC-0601:RUL-X-1", "/nonexistent/q.jsonl", "/nonexistent/b.json")
check("fail-closed-missing-surface", not r["valid"], "台面不可读必须红，不得静默放行")
r = P("stage:GATE_SIGNOFF_GAP:tools/x.py:TSK-DEL-0001", "/nonexistent/q.jsonl", "/nonexistent/b.json")
check("fail-closed-missing-surface-2", not r["valid"])

# 确定性（acceptance1 §2.2.4）：同一输入 ⇒ 同一结论
DET_REFS = ["stage:TSK-XXX:not-exist", "stage:TSK-DEC-0601:RUL-X-1",
            "stage:GATE_SIGNOFF_GAP:tools/task-gate.py:",
            "stage:CCB_UNRULED:docs/x.md:TSK-DEL-0002", "commit:" + GOOD_SHA, "ci:artifacts/ci.json"]
for ref in DET_REFS:
    a = P(ref, QP, BP)
    b = P(ref, QP, BP)
    check("determinism:" + ref[:40], a["valid"] == b["valid"] and a["kind"] == b["kind"]
          and a["reason"] == b["reason"], "同一输入两次解析结论必须一致")

# 返回值形状契约（两侧适配都依赖）
r = P("stage:TSK-DEC-0601:RUL-X-1", QP, BP)
check("shape-contract", set(r.keys()) >= {"kind", "target", "valid", "reason", "info"}, str(sorted(r.keys())))
check("valid-is-bool", isinstance(r["valid"], bool))

# ---------- 两侧一致性（§2.2.4）：模拟门禁/催办两适配 ----------
# 门禁适配形状 (ok, info, errors)；催办适配 legal_wait:staged 判定。同一 ref 结论一致。
def gate_adapter(ref):  # 模拟 task-gate.evidence_from_ref 的委托语义
    res = P(ref, QP, BP)
    if res["valid"]:
        return True, res["info"], []
    return False, {}, [res["reason"]]


def reminder_adapter(ref):  # 模拟 exception-candidates 的 legal_wait:staged 判定
    if not str(ref or "").startswith("stage:"):
        return None
    res = P(ref, QP, BP)
    return "legal_wait:staged" if res["valid"] else None


for ref in ["stage:TSK-XXX:not-exist", "stage:TSK-DEC-0601:RUL-X-1",
            "stage:GATE_SIGNOFF_GAP:tools/task-gate.py:", "stage:CCB_UNRULED:docs/x.md:TSK-DEL-0002"]:
    g_ok = gate_adapter(ref)[0]
    rw = reminder_adapter(ref)
    check("cross-side-consistent:" + ref[:40], g_ok == (rw is not None),
          "门禁与催办对同一 ref 必须同结论（§2.2.4）")

# ---------- 真实台面冒烟（只读，不写） ----------
REAL_Q = os.path.join(REPO, "reports", "president-pending-queue.jsonl")
REAL_B = os.path.join(REPO, "reviews-site", "data", "pending-rulings.json")
if os.path.exists(REAL_Q) and os.path.exists(REAL_B):
    r = ER.parse_evidence_ref("stage:TSK-XXX:not-exist", root=REPO,
                              queue_path=REAL_Q, board_path=REAL_B)
    check("real-surface-counter-example-red", not r["valid"], "真实台面上反例也必须红")
    # 真实台账里找一条 stage ref 段命中真实台面的卡 ⇒ 必须 valid（数据驱动）
    reg = os.path.join(REPO, "data", "task-registry.jsonl")
    if os.path.exists(reg):
        surface, _meta = ER.load_stage_surface(queue_path=REAL_Q, board_path=REAL_B)
        found_valid = found_invalid = 0
        with open(reg, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line or '"stage:' not in line:
                    continue
                try:
                    d = json.loads(line)
                except Exception:
                    continue
                ref = str(d.get("ref") or "")
                if not ref.startswith("stage:"):
                    continue
                segs = [s.strip() for s in ref.split(":", 1)[1].split(":") if s.strip()]
                if any(s in surface for s in segs):
                    found_valid += 1
                    rr = ER.parse_evidence_ref(ref, root=REPO, queue_path=REAL_Q, board_path=REAL_B)
                    check("real-hit-valid:" + str(d.get("id"))[:20], rr["valid"], rr.get("reason", ""))
                else:
                    found_invalid += 1
        check("real-surface-both-branches-exist", found_valid > 0 and found_invalid > 0,
              "真实台账应同时覆盖命中/未命中两分支（valid=%d invalid=%d）" % (found_valid, found_invalid))

print(json.dumps({"pass": PASS, "fail": len(FAIL), "failures": FAIL[:20]}, ensure_ascii=False, indent=1))
sys.exit(1 if FAIL else 0)