#!/usr/bin/env python3
"""tools/gen-l1.py — 按 VC L1 编制规范生成各席 L1（data/<ag>/AGENTS.md）草稿

真源（只读）：
  /home/cx/vcompany/data/team-members.json          成员：displayName / orgRole / department / status / notes
  /home/cx/vcompany/docs/04-ops/L1_AGENTS编制规范_V1.md  L1 母版章节（7 节）
  /home/cx/dptest/config/dispatch/roster.json        派单视图（seat / capabilities / session）
  /home/cx/vcompany/data/ag-identity-registry.json   orgRole（次优先）
  config/dispatch/roster-overrides.json              总裁裁定覆盖层

产物（草稿，不落生效位置）：
  config/l1-drafts/<ag>.md

用法：
  python3 tools/gen-l1.py            # 生成全部缺 L1 的席位草稿
  python3 tools/gen-l1.py --only chenzhengxia
"""
import argparse
import json
import os
import sys
_m = __import__("os").path.dirname(__import__("os").path.abspath(__file__))
__import__("sys").path.insert(0, _m)
import role_zh as _role_zh

BASE = "/home/cx/dptest"
VC_MEMBERS = "/home/cx/vcompany/data/team-members.json"
VC_REG = "/home/cx/vcompany/data/ag-identity-registry.json"
ROSTER = os.path.join(BASE, "config/dispatch/roster.json")
OVERRIDES = os.path.join(BASE, "config/dispatch/roster-overrides.json")
OUT = os.path.join(BASE, "config/l1-drafts")

ROLE_NAME = _role_zh.table("role_zh")   # ★ 单一真源 config/roles/role-zh.json（2026-11-30 收敛）
ROLE_DOC = {
    "arch": "架构师.md", "syseng": "系统工程师.md", "req": "系统工程师.md", "dev": "开发.md",
    "test": "测试.md", "qa": "QA.md", "audit": "QA.md", "ccb": "CCB.md", "ccb_chair": "CCB.md",
    "pl": "PL.md", "po": "PO.md", "pm_po": "PO.md", "vp": "副总裁.md", "market": "市场.md",
    "ops": "环境维护.md", "probe": "运维探针.md", "general": "执行器.md", "other": "执行器.md",
}
CAPABILITY = {
    "arch": ["4+1 视图建模", "OR→架构追溯", "TR 冻结接口判定", "接口设计 SR-IF", "架构深审"],
    "syseng": ["需求分析 TR1/TR2", "OR→FEATURE→SR 分解", "系统约束", "追溯矩阵维护"],
    "dev": ["代码实现", "CI/CD 脚本", "构建与部署", "单测补全"],
    "test": ["测试用例设计", "多层级测试执行", "缺陷登记与复核"],
    "qa": ["质量门禁 PASS/FAIL", "集成评审闸门", "CHECKLIST 核对"],
    "audit": ["独立审计", "证据链复核", "不派项目活"],
    "ccb": ["变更控制评审", "裁决记录"],
    "ccb_chair": ["变更控制主持", "裁决记录"],
    "pl": ["里程碑跟踪", "风险登记"],
    "po": ["项目计划 4R", "资源与节奏", "验收组织"],
    "pm_po": ["项目计划 4R", "编排与派单", "验收组织"],
    "vp": ["编排调度", "验收问责", "上台机制"],
    "market": ["市场洞察", "竞品分析"],
    "ops": ["环境维护", "巡检脚本", "服务状态复算"],
    "probe": ["只读探针", "环境事实复算"],
    "other": ["（待总裁补岗位定义）"],
    "general": ["（待总裁补岗位定义）"],
}


def jload(p, d):
    try:
        return json.load(open(p, encoding="utf-8"))
    except Exception:
        return d


def build(only=None):
    members = {}
    for m in jload(VC_MEMBERS, {}).get("members", []):
        mid = m.get("memberId", "")
        members[mid[3:] if mid.startswith("ag-") else mid] = m
    vc = {}
    for a in jload(VC_REG, {}).get("agents", []):
        mid = a.get("memberId", "")
        vc[mid[3:] if mid.startswith("ag-") else mid] = a
    roster = {a["id"]: a for a in jload(ROSTER, {"ags": []})["ags"]}
    ov = jload(OVERRIDES, {})
    role_ov = {k: v["value"] for k, v in ov.get("orgRole", {}).items()}
    aliases = ov.get("aliases", {})

    out = {}
    canon = sorted({aliases.get(x, x) for x in (set(members) | set(roster) | set(vc))})
    for ag in canon:
        if only and ag != only:
            continue
        if os.path.exists(os.path.join(BASE, f"data/{ag}/AGENTS.md")):
            continue  # 已有 L1，不覆盖
        olds = [o for o, n in aliases.items() if n == ag]
        m = members.get(ag) or next((members[o] for o in olds if o in members), {})
        v = vc.get(ag) or next((vc[o] for o in olds if o in vc), {})
        r = roster.get(ag, {})
        seat = role_ov.get(ag) or r.get("seat") or v.get("orgRole") or m.get("orgRole") or ""
        name = m.get("displayName") or r.get("name") or ag
        role_cn = ROLE_NAME.get(seat, "未登记")
        role_doc = ROLE_DOC.get(seat, "执行器.md")
        caps = CAPABILITY.get(seat, CAPABILITY["other"])
        caps_from_roster = r.get("capabilities") or []
        lines = [
            f"# {name}（{role_cn}）· Agent 约定",
            "",
            f"> 编制：vcompany · {ag}",
            f"> 岗位：{seat or '未登记'}（{role_cn}）",
            f"> 上级：陈小九（VP/编排器）→ 总裁",
            f"> L2 职权 → vcompany docs/04-ops/roles/{role_doc}",
            "> L3 本项目 → data/projects/<projectId>/project-norms.json + roster.json（L1 不写 projectId）",
            "> L4 本工单 → vcompany docs/templates/PROMPT_WO-*.md（按工单类型）",
            "",
            "## 1. 岗位身份",
            "",
            f"- 席位：{name}（`{ag}`）｜岗位：{role_cn}"
            f"｜部门：{m.get('department', '未登记')}｜状态：{m.get('status', 'active')}",
            f"- 职责概要：按 L2 `{role_doc}` 执行本岗位职权；本项目追加要求见 `config/roles/{role_doc}`。",
            "",
            "## 2. 核心能力",
            "",
        ]
        lines += [f"- {c}" for c in caps]
        if caps_from_roster:
            lines += ["", f"- 派单视图登记能力域：{', '.join(caps_from_roster)}"]
        lines += [
            "",
            "## 3. 四工具个人用法",
            "",
            "- 派单写明「已建单 task_id」→ 直接认领执行，不重复登记；有疑问可问，别空转。",
            "- 派单只给口头需求（未建单）→ 自行判断：直接干，或先 `task-register` 登记。",
            "- `task-register` 会自动按 `dedup_key` 去重；用派单给的 key，别自拟。",
            "- `task-verify`：evidence before claims，门禁全绿才报完成。",
            "- `skill`：不确定流程时先调对应 skill，不自创流程。",
            "",
            "## 4. 输出格式与 outbox",
            "",
            f"- 任务记忆：`data/{ag}/inbox|processing|outbox|done/`",
            "- 交付件落 outbox，附证据路径（文件:行号）。",
            "",
            "## 5. 行为边界",
            "",
            "1. 不代总裁签字",
            "2. 不代其他席回答",
            "3. 不写 /home/cx/vcompany",
            "4. 台账历史行只追加不改",
            "5. 闭环禁止自我核验（`verified_by_ag` ≠ 执行者）",
            "6. 需总裁裁决 → 调 `stage-president-item.py` 上台，不在会话里口头请示",
            "",
            "## 6. 运行时基础设施",
            "",
            f"- DSH preset：`vcompany-{ag}`",
            f"- DSH 会话：{(r.get('session_id') or '未建')}",
            f"- 后端：{r.get('actual_backend') or r.get('backend') or '未登记'}",
            "",
            "## 7. 零人工纪律",
            "",
            "- 不向用户索要「帮我打开 / 粘贴 / 手工改」；能自己读的文件自己读。",
            "- 卡住就说明卡点与所需输入，不空转。",
            "",
            "## 记忆",
            "",
            f"- 真源：`data/{ag}/memory/recent.md`",
            f"- 教训：`data/{ag}/memory/lessons.jsonl`",
            "- 共享认知：`reports/claims.jsonl`（COG claim 层）",
            "",
            f"> 草稿生成：`tools/gen-l1.py`（{ag}）· 待总裁/VP 审定后落 `data/{ag}/AGENTS.md`",
        ]
        out[ag] = "\n".join(lines) + "\n"
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", default=None)
    args = ap.parse_args()
    docs = build(args.only)
    os.makedirs(OUT, exist_ok=True)
    for ag, text in docs.items():
        open(os.path.join(OUT, f"{ag}.md"), "w", encoding="utf-8").write(text)
    print("生成 %d 份 L1 草稿 → %s" % (len(docs), OUT))
    for ag in sorted(docs):
        print("   ", ag)
    return 0


if __name__ == "__main__":
    sys.exit(main())
