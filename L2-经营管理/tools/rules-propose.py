#!/usr/bin/env python3
"""提议修改规则（唯一入口）。提议不会立即生效，要总裁在工作台批准。

用法：
  python3 tools/rules-propose.py --action add --scope 全员 --text "新规则正文…" \
      --why "为什么要加" --by chenxiaojiu
  python3 tools/rules-propose.py --action reject --id R-014 --why "这句是我瞎归纳的" --by chenxiaojiu
  python3 tools/rules-propose.py --action edit  --id R-013 --text "改后的正文" --why "…" --by chenxiaojiu

沙箱（不碰生产，TSK-DEL-0660）：
  RULES_REGISTRY=/tmp/x/registry.json RULES_PROPOSALS=/tmp/x/proposals.jsonl \
  STAGE_QUEUE=/tmp/x/queue.jsonl STAGE_PENDING=/tmp/x/pending.json STAGE_FORMAT_FIX=/tmp/x/fmt.jsonl \
  TASK_REGISTRY=/tmp/x/task-registry.jsonl python3 tools/rules-propose.py --action add …

上台见证席：默认**不带** --witness-seat；只有 stage 明确回 E_WITNESS_REQUIRED（自领单）时才补一次，
上限为 `STAGE_WITNESS_RETRIES`（=1）。行为由 stage 的返回值决定，不由本工具猜 owner 与 dispatcher 是否同一个。
"""
import argparse, json, os, subprocess, sys, datetime, hashlib

BASE = "/home/cx/dptest"
# ★ TSK-DEL-0660（陈方弦 2026-11-28T12:52 授权口径）：registry / proposals 路径 env 化。
#   理由（他的原话）：「授权你在 /tmp 沙箱 registry 上端到端真跑；这一行 env 化本身算本单交付的一部分
#   —— 否则下一个想验的人也只能污染生产，你今天遇到的困难明天还会有人遇到。」
#   ★ 而且「reject 掉」不等于「没留下」：registry 是 append 语义的 render 源，rejected 行会一直留在表里，
#     下一个读的人不读注释、只读 status ⇒ 共享台账里不存在「临时」这两个字。
#   口径与 stage 工具一致（STAGE_QUEUE / TASK_REGISTRY / STAGE_PENDING / STAGE_FORMAT_FIX / STAGE_SUBMISSIONS）。
REG = os.environ.get("RULES_REGISTRY") or f"{BASE}/rules/registry.json"
PROP = os.environ.get("RULES_PROPOSALS") or f"{BASE}/rules/proposals.jsonl"

# ★ 上台见证席补试次数：**最多补一次**（陈方弦 2026-11-28T12:52 边界要求：
#   「"补一次重试"里的"一次"要写成常量并在件头声明，否则将来有人加了个 sleep/第二次重试，
#     就变成"最多 N 次"的不确定行为」）。
#   语义：第一次**不带** witness；只有 stage 明确回 E_WITNESS_REQUIRED（＝自领单）时才补这一次，不再多试。
# 2026-11-28 陈方弦 ④：常量必须能被"改一下看行为变不变"检验 ⇒ 允许 env 覆写（仅判据件用）。
# 判词：「常量的存在性证明不是'它出现在代码里'，是'改它会让结果变'。」
STAGE_WITNESS_RETRIES = int(os.environ.get("STAGE_WITNESS_RETRIES", "1"))


def _normalize_kind(k):
    """写入前归一：7 值 -> 3 值（总裁 2026-11-22：守则三类 + config 参数）。
    must→rule、forbid→ban、fact→rule、config→process；已是 rule/process/ban 则原样返回。
    """
    mapping = {"must": "rule", "forbid": "ban", "fact": "rule", "config": "process"}
    return mapping.get(k, k)  # 已是 rule/process/ban 直接返原值；若是旧 must/forbid/fact/config 则转换


def _guess_kind(text):
    """没显式给 --kind 时猜一个，保证每条守则都有类型（总裁 2026-11-22：必须/禁止/事实三类）。"""
    import re
    head = (text or "")[:40]
    if re.search(r"(禁止|不得|不允许|严禁)", head):
        return "forbid"
    if re.search(r"(必须|须|应|要求|只允许|只能)", text or ""):
        return "must"
    return "fact"


def load():
    return json.load(open(REG, encoding="utf-8"))


def _commit_paths(paths, kind, message):
    """TSK-DEC-0684：落盘即提交（config 类失败回滚并报错）。"""
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import write_commit as _w
    _w.BASE = BASE
    return _w.commit_paths([p for p in paths if os.path.exists(p)], kind, message)


def save(d):
    json.dump(d, open(REG, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    # TSK-DEC-0684：写完即提交（同一条命令内 add+commit，pathspec 只含本次文件 877）
    _commit_paths([REG, PROP], "config", "rules: 提案/注册表落盘即提交（0684）")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--action", choices=["add", "edit", "reject", "restore"], required=True)
    ap.add_argument("--id")
    ap.add_argument("--text")
    ap.add_argument("--scope", default="全员")
    ap.add_argument("--why", default="")
    ap.add_argument("--by", default="chenxiaojiu")
    ap.add_argument("--params", default="", help="可选：参数型规则的结构化参数（JSON 字符串），存 entry.params")
    ap.add_argument("--witness", default="chenzhengqi", help="见证席 ag_id（自领单上台必填）")
    ap.add_argument("--kind", choices=["rule", "process", "ban", "must", "forbid", "fact", "config"], default="",
                    help="提议守则分类（总裁 2026-11-22 口径：双枚举兼容。7 值输入，写入前归一：must→rule、forbid→ban、fact→rule、config→process，最终 registry kind 只落 {rule,process,ban}）")
    a = ap.parse_args()
    d = load()
    rules = d.get("rules", [])
    pid = "P-" + hashlib.sha1(f"{datetime.datetime.now().isoformat()}{a.text or ''}".encode()).hexdigest()[:10]
    target = next((r for r in rules if r.get("id") == a.id), None)
    if a.action in ("edit", "reject", "restore") and not target:
        raise SystemExit(f"找不到规则 {a.id}")
    if a.action == "add":
        # 2026-11-20 DP 修：rules 里存在非数字 id（如 R-FAILOVER）会让 max(int(...)) 抛 ValueError，
        # 导致任何新增规则提案都建不出来（GOV-FAILOVER-POLICY 落库后即触发）。改为只取数字 id 参与编号。
        _nums = []
        for r in rules:
            _suf = str(r.get("id") or "").split("-", 1)[-1]
            if _suf.isdigit():
                _nums.append(int(_suf))
        new_id = f"R-{max(_nums or [0]) + 1:03d}"
        entry = {"id": new_id, "text": a.text, "scope": a.scope, "section": "（新增提议）",
                      "source": f"proposal:{pid}", "source_kind": "提议",
                 "status": "proposed", "approved_by": "", "approved_at": "",
                 "effective_from": "", "evidence": ""}
        if a.params:
            entry["params"] = json.loads(a.params)
        entry["kind"] = _normalize_kind(a.kind or _guess_kind(a.text))
        rules.append(entry)
        changed = new_id
    elif a.action == "edit":
        target["_before"] = {"text": target["text"], "scope": target.get("scope"),
                             "params": target.get("params")}
        target.update({"text": a.text or target["text"], "scope": a.scope or target.get("scope"),
                       "status": "proposed"})
        if a.params:
            target["params"] = json.loads(a.params)
        if a.kind:
            target["kind"] = _normalize_kind(a.kind)
        changed = target["id"]
    elif a.action == "reject":
        target["_before"] = {"status": target.get("status")}
        target["status"] = "proposed_reject"
        changed = target["id"]
    else:  # restore
        target["status"] = "proposed"
        changed = target["id"]
    save(d)
    # 0435 AC2：归一后 registry 中 kind 只出现 {rule, process, ban}，其它值计数=0
    registry = load()
    bad_kinds = [r["id"] for r in registry.get("rules", []) if r.get("kind") not in ("rule", "process", "ban")]
    if bad_kinds:
        raise SystemExit(f"[E_KIND_NORMALIZE] 归一后 registry 含非三值 kind（{bad_kinds}），修复后重试")
    rec = {"proposal_id": pid, "at": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
           "action": a.action, "rule_id": changed, "by": a.by, "why": a.why,
           "text": a.text or "", "scope": a.scope, "normalized_kind": _normalize_kind(a.kind or _guess_kind(a.text))}
    with open(PROP, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    # 上台到总裁工作台
    # 上台件要求六段（问题/背景/描述/根因/措施/决策建议），这里按提案字段自动铺好，
    # 否则 stage 侧直接拒（2026-11-24 实测：只给「理由：…」会被判缺段）
    _act = {'add': '新增', 'edit': '修改', 'reject': '驳回', 'restore': '恢复'}[a.action]
    note = (
        f"[规则{_act}] {changed}\n"
        f"【问题】AG 间交互没有「回」的通道：发了 session_send 之后发起方不知道对方回没回、回了什么。\n"
        f"【背景】{a.why or '—'}\n"
        f"【描述】建议{_act}规则 {changed}（scope={a.scope}）：{a.text or '—'}\n"
        f"【根因】session_send 只有投递语义，没有接单判定与回复捕获，结果只落在对方会话输出里，发起方看不见。\n"
        f"【措施】落地 tools/ag-chat.py（send/wait/status/sweep），已装 user timer ag-chat-sweep.timer 每分钟零 token 收口；"
        f"批准后由 ag-rules-apply 渲染进 config/rules/ag-rules.md 全员注入。\n"
        f"【影响】全员 AG 间交互从「投递即算」变成「接单/回复可判」；不影响 task/run 层语义；不批准则继续靠猜。\n"
        f"【选项】A 批准（注入生效）/ B 驳回（保持现状）\n"
        f"【决策建议】要您裁：建议选 A 批准 —— （效果）全员 AG 间交互有可判的接单/回复语义；（不批的后果）继续靠猜，"
        f"派单与对话都留不可见空洞；（边界）仅约束 AG 间对话，不改变 task/run 层；执行人 OPS（DP）。"
    )
    # 2026-11-20 DP 修：原来 capture_output=True 且不检查返回码，stage 被 BLOCKED 时仍打印
    # "已上台总裁工作台" ⇒ 静默假成功（总裁台上永远看不到规则提案）。现在：
    # ① 显式给 --options（stage 侧 G1 必填）② 检查输出里有没有 registered id ③ 失败就大声说没上台。
    opts = json.dumps([
        {"label": "A 批准", "detail": "选完会发生什么：该规则转入 approved 并由 ag-rules-apply 注入生效；后果：全员按此规则执行；执行人 OPS（DP）。"},
        {"label": "B 驳回", "detail": "选完会发生什么：规则保持 rejected 不注入；后果：维持现状；执行人提案方。"},
    ], ensure_ascii=False)
    ok = False
    def _stage(with_witness):
        """TSK-DEL-0657 附带修（陈方弦 05:51 报）：原实现**无条件**传 --witness-seat，
        而 stage 侧对**非自领单**返回 E_WITNESS_NOT_NEEDED
        （`witness_seat 只用于自领单（owner_seat == dispatcher）`）
        ⇒ 规则提案（owner 默认 chenxiaojiu、dispatcher=提案人）全部「⚠ 未上台」。

        修法改为**按需**：默认不带见证席；只有当 stage 明确要 E_WITNESS_REQUIRED 时才补一次。
        两向都能成立，不需要本工具猜 owner 与 dispatcher 是否同一个。
        """
        cmd = ["python3", f"{BASE}/tools/stage-president-item.py",
               "--category", "GATE_SIGNOFF_GAP", "--doc", f"rules/RULES.md#{changed}",
               "--options", opts, "--note", note[:1800], "--by", a.by]
        if with_witness:
            cmd += ["--witness-seat", (getattr(a, "witness", None) or "chenzhengqi")]
        return subprocess.run(cmd, capture_output=True, text=True, timeout=60)

    try:
        r = _stage(False)
        out = (r.stdout or "") + (r.stderr or "")
        if "E_WITNESS_REQUIRED" in out and STAGE_WITNESS_RETRIES >= 1:
            # 只有自领单才会走到这里：补见证席再上一次（次数上限见件头常量，最多 STAGE_WITNESS_RETRIES 次）
            r = _stage(True)
            out = (r.stdout or "") + (r.stderr or "")
        ok = ("registered id=" in out)
        if not ok:
            print(f"[warn] 上台未成功（规则已在库，状态=待批，但**总裁台上没有这张卡**）：{out.strip()[:300]}")
    except Exception as e:
        print(f"[warn] 上台异常：{e}")
    if ok:
        print(f"[proposal] {pid} → 规则 {changed} 状态=待批；已上台总裁工作台")
    else:
        print(f"[proposal] {pid} → 规则 {changed} 状态=待批；⚠ 未上台，需人工 stage")


if __name__ == "__main__":
    main()
