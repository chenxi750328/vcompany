#!/usr/bin/env python3
"""test-stage-rc-contract.py — stage 与 task-register 的返回码契约测试。

为什么有这个文件（VP 2026-11-21 复核③）：
  我把「rc=1 分流」写在 main() 里，只能靠读代码验 ⇒ VP 只能记「未验」。
  抽成 `classify_register_result()` 纯函数后，这里逐分支断言，命令一条、结果可复跑。

覆盖四条契约（stage 的退出码语义 0/10/20/2 + register 的 rc 0/1）：
  rc=0            ⇒ registered（卡片真的进台账）
  rc=1 + 去重信息  ⇒ duplicate（幂等，不新增）
  rc=1 + 校验失败  ⇒ rejected（**不是重复**，打印真实缺字段）
  其它 rc          ⇒ error（不许静默当成功）

跑法：python3 tools/test-stage-rc-contract.py
"""
import importlib.util as iu
import json
import subprocess
import sys

spec = iu.spec_from_file_location("stage", "/home/cx/dptest/tools/stage-president-item.py")
stage = iu.module_from_spec(spec)
spec.loader.exec_module(stage)

c = stage.classify_register_result
ok = True


def chk(name, cond, extra=""):
    global ok
    print(("  ✅ " if cond else "  ❌ ") + name + (f"  {extra}" if extra and not cond else ""))
    ok = ok and cond


# ── ① 纯函数分支（不碰台账）────────────────────────────────────────────────
r = c(0, json.dumps({"success": True, "message": "已注册: TSK-DEC-9999",
                     "result": {"id": "TSK-DEC-9999"}}))
chk("rc=0 → registered 且拿到 id", r["outcome"] == "registered" and r["task_id"] == "TSK-DEC-9999")

r = c(1, json.dumps({"success": False,
                     "message": "去重失败：dedup_key=abc 已存在 → TSK-DEC-0403 status=pending",
                     "result": {"id": "TSK-DEC-0403"}}))
chk("rc=1 + 「去重失败」→ duplicate（且带已有 id）",
    r["outcome"] == "duplicate" and r["task_id"] == "TSK-DEC-0403")

r = c(1, json.dumps({"success": False,
                     "message": "校验失败:\n  ❌ 缺少必填字段: ['dispatcher']\n  ❌ stage 与 blocked_by 都为空"}))
chk("rc=1 + 校验失败 → rejected（关键：不是 duplicate）", r["outcome"] == "rejected")
chk("rejected 带出真实缺字段（不是空标签）",
    len(r["problems"]) == 2 and "dispatcher" in r["problems"][0], str(r["problems"]))

r = c(1, json.dumps({"success": True, "message": "已存在（dry-run）: TSK-DEC-0001 status=open"}))
chk("rc=1 + 「已存在」→ duplicate", r["outcome"] == "duplicate")

r = c(2, "traceback: OSError")
chk("其它 rc → error（不许当成功/重复）", r["outcome"] == "error")

r = c(1, "not json at all")
chk("rc=1 + 非 JSON 输出 → rejected（messages 空时给原文）", r["outcome"] == "rejected" and r["problems"])

# ── ② 端到端：真跑 task-register 的两条 rc=1 路径 ───────────────────────────
# 注意：task-register **先校验后去重**，所以端到端样本必须字段合法，
# 否则测到的是「校验失败」而不是「去重命中」——第一版测试就栽在这里（自测自己先撒谎）。
base = {"category": "DEC", "sub_type": "DEC-RULING", "origin": "president", "channel": "conversation",
        "title": "契约测试：验证去重命中与校验失败的区分", "status": "pending", "owner_seat": "chenxiaojiu",
        "severity": "P2", "ref": "test:rc-contract",
        "acceptance_criteria": "同键登记必须返回去重命中；缺字段必须返回校验失败而不是去重",
        "action": "sign_verdict", "trigger_category": "GATE_SIGNOFF_GAP",
        # TSK-DEL-0657：原用 selftest —— register 现在按 clones.json 校验 ag_id，selftest 不是有效 ag_id
        # ⇒ 播种恒失败、后续 duplicate 断言跟着红。改用真实 ag_id（判据要能红，但不能红在「测试自己写错名字」上）。
        # 0523 判据体检（陈正齐 2026-11-28）：原 doc=reports/test.md 该文件不存在
        #   ⇒ task-register 校验 E_DOC_NOT_FOUND 拒卡 ⇒ 播种根本没发生 ⇒ 基线红、
        #   no_seed 变异也红但红错了原因（红在 doc 缺，不是 seed 跳过）。
        #   样本本就要求字段合法（见上方 L62 注释），改用存在的测试目标文件。
        "doc": "tools/task-register.py", "target": "", "by": "chenzhengfei",
        "dispatcher": "chenzhengfei", "stage": "登记",
        # 陈方瑟 2026-11-29T16:43（AC7 红）：40ff6e7d（11-29 15:02 流程两层模型）在 task-register
        #   新增 process_template 必填（:397-399 E_NO_TEMPLATE），本 base 没跟上 ⇒ 播种被拒 ⇒
        #   基线红、duplicate 断言根本没机会被测到。**同一个坑第 3 次**（0657 selftest / 0523 doc / 今天）。
        #   值取 config/flow/templates.json 的合法枚举之一（真源 8 个：AUDIT-RECT BUDGET-REQ EMERGENCY
        #   GOV-CHANGE IPD-FULL IPD-LITE PB-FLOW WO-FIX）。
        #   ★ 防复发：本件启动时 _assert_base_covers_required() 会比对 task-register 的必填集，
        #   新增必填而 base 没跟上时**本件自己先红**，而不是等人来查（别再红第 4 次）。
        "process_template": "WO-FIX",
        "options": [{"key": "A", "label": "A", "detail": "a"}],
        "ruling": {"status": "pending", "options": [{"key": "A", "label": "A", "detail": "a"}]}}

# 校验失败路径：去掉 dispatcher，dedup_key 用随机值（保证不撞已有卡）
p2 = dict(base, dedup_key="rc-contract-missing-dispatcher-20261121")
p2.pop("dispatcher")
rc = subprocess.run(["python3", "/home/cx/dptest/tools/task-register.py", "--json",
                     json.dumps(p2, ensure_ascii=False)], capture_output=True, text=True)
r = c(rc.returncode, rc.stdout)
chk("端到端：缺 dispatcher → rc=1 但判 rejected（回归 16:34 那个 bug）",
    rc.returncode == 1 and r["outcome"] == "rejected", f"rc={rc.returncode} outcome={r['outcome']}")

# 去重路径：**自建临时账本**（DP 判据体检 A-1，陈正齐 2026-11-25 修）
# 旧版去 data/task-registry.jsonl 里现找 TSK-DEC-0403 的 dedup_key，找不到就 chk(...,False) 判 FAIL
#   ⇒ 判据真假取决于"那张生产卡还在不在册"，与 task-register.py 对错无关（0401 撞号即同类）。
# task-register.py:36 本就留了口子：REGISTRY = os.environ.get("TASK_REGISTRY") or <生产路径>
#   ——「自测可经 TASK_REGISTRY 指向临时账本（不设置时行为完全不变，向后兼容）」。用上它。
import os as _os
import tempfile as _tf
from pathlib import Path as _P

_tmp = _P(_tf.mkdtemp(prefix="rc-contract-")) / "registry.jsonl"
_tmp.write_text("", encoding="utf-8")
_env = dict(_os.environ, TASK_REGISTRY=str(_tmp))
DEDUP = "rc-contract-dupkey-synthetic"
MUT = _os.environ.get("RC_CONTRACT_MUT", "").strip()
# ★ AC8（陈小九-VP 2026-11-29T16:44）：变异名拼错必须当场红，不许怂成基线。
#   「回显写在判据之前」—— 先印原值，再判认不认识。顺序反了，错值永远印不出来。
if MUT:
    print(f"!! 变异模式 RC_CONTRACT_MUT={MUT}（预期出现红灯，红灯=判据有效）!!")
_KNOWN_MUTANTS = ("no_seed",)
if MUT and MUT not in _KNOWN_MUTANTS:
    # 为什么必须是 rc=2 而不是 rc=1：rc=1 在本判据里意为「变异体被杀死了」（判据有效），
    #   而「我不认识这个变异名」既不是杀死也不是存活，是**这个实验没做**。三者不能同码。
    print(json.dumps({"fail_kind": "E_UNKNOWN_MUTANT", "env": "RC_CONTRACT_MUT",
                      "got": MUT, "known": list(_KNOWN_MUTANTS),
                      "why": "变异名不在已知集合 —— 本次未执行任何变异，不得按「基线通过」计"},
                     ensure_ascii=False))
    sys.exit(2)

if MUT != "no_seed":
    rs = subprocess.run(["python3", "/home/cx/dptest/tools/task-register.py", "--json",
                         json.dumps(dict(base, dedup_key=DEDUP), ensure_ascii=False)],
                        capture_output=True, text=True, env=_env)
    sc = c(rs.returncode, rs.stdout)
    chk("播种：合法卡片写进**临时**账本 rc=0 registered（生产台账不碰）",
        sc["outcome"] == "registered", f"rc={rs.returncode} {sc}")
    # ★ 陈方瑟 2026-11-29T16:43：**夹具失效**与**判据发现缺陷**必须分得开。
    #   同一个坑已红三次（0657 selftest 不是有效 ag_id / 0523 doc 文件不存在 / 今天 process_template 必填），
    #   前两次都被当成"判据坏了"查了半天，实际是"夹具没跟上必填集"。
    #   判据：播种失败且 problems 里有 E_ 开头的校验码 ⇒ 是本件夹具跟不上 register 的必填集，
    #   不是本件发现的缺陷。此时单独报一条红，措辞直指"夹具"而不是"契约"。
    if sc["outcome"] != "registered":
        _codes = [p for p in (sc.get("problems") or []) if str(p).startswith("E_")]
        if _codes:
            chk("夹具自检：base 必须满足 task-register 当前必填集（E_ 码 ⇒ 夹具失效，非判据缺陷）",
                False, "夹具失效：%s —— 补 base 字段，勿当契约缺陷查" % "; ".join(_codes))


p3 = dict(base, dedup_key=DEDUP)
rc = subprocess.run(["python3", "/home/cx/dptest/tools/task-register.py", "--json",
                     json.dumps(p3, ensure_ascii=False)], capture_output=True, text=True, env=_env)
r = c(rc.returncode, rc.stdout)
chk("端到端：同键已存在 → rc=1 且判 duplicate（判据不依赖生产台账在册）",
    rc.returncode == 1 and r["outcome"] == "duplicate", f"rc={rc.returncode} outcome={r['outcome']}")
_rows = [x for x in _tmp.read_text(encoding="utf-8").splitlines() if x.strip()]
chk("临时账本仍只有 1 行（duplicate 未新增）", len(_rows) == 1, f"{len(_rows)} 行")

print("结论", "PASS" if ok else "FAIL")
sys.exit(0 if ok else 1)
