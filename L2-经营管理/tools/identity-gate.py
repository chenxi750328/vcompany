#!/usr/bin/env python3
# tools/identity-gate.py — 身份闸门（2026-11-16 串台事故后新增）
# 用法:
#   python3 tools/identity-gate.py              # 每轮开工/恢复后第一件事，打印身份块
#   python3 tools/identity-gate.py --json       # 机读输出
#   python3 tools/identity-gate.py --check      # rc=1 若会话未登记 / 与 AGNET 漂移
#   python3 tools/identity-gate.py --assert <clone_id>   # 本会话==clone 才 rc=0（供其他工具调用）
#   rc: 0 通过 / 1 未登记或配置错 / 2 没取到会话号（不可判定）
#
# 原理: 身份只认 config/agnet/clones.json（sid_current ↔ clone_id）+ agnet.yaml (L2)。
#       压缩摘要 / persona 自报 / "我是 VP" 文本叙述一律不作数。
import argparse, json, os, sys, yaml

# TSK-DEL-0975 两根拆分：SW_ROOT=软件根（__file__ 算出，零字面量）；
# LEDGER_ROOT=台账根（clones.json 等活名册，CONFIG-SPLIT.md 口径）。
# 本机两根同为仓根；克隆时由 VCOMPANY_LEDGER_ROOT 指台账根。
SW_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LEDGER_ROOT = os.environ.get("VCOMPANY_LEDGER_ROOT") or SW_ROOT

# 各分身红线（L5/total）：闸门打印，随身份块注入上下文，防止串台套用错红线
REDLINES = {
    "main": [
        "不代替总裁签字 / 裁决 / 建单-自关闭环",
        "不把同一人的自查写成独立复核；凡需复核必须另一席",
        "不写 production apps.json、不重启 feishu-bridge / meeting-room.py（属 DP/CTO）",
        "不在 %s 主工作目录 checkout/rebase/reset --hard/clean" % SW_ROOT,
        "不写 /home/cx/vcompany；台账历史行只追加不改",
    ],
    "DP": [
        "不代替总裁签字 / 裁决；不自我质检（复核交 main 或第二席）",
        "不替 VP 做编排器角色决策（派单/收敛交 main）；不替 AP 答",
        "infra 写操作（apps.json / systemctl / group-add / bridge）仅此分身可做，做完落格",
        "不写 seat/workstation 席位记忆以外的叙事（mem-write 会话绑定校验）",
        "不在 /home/cx/vcompany；不改 AG/分身注册信息（clones.json/agnet.yaml 只随总裁裁定变更）",
    ],
    "QWFN2": [
        "不写 apps.json / 不重启 bridge（属 DP）；不做编排决策（属 main）",
        "不代替总裁签字；不自我质检",
        "接管时先跑 whoami --check，rc=0 才接活",
    ],
    "QWFN": [
        "默认路由已切 main；本会话 standby，仅总裁直接指令可唤醒",
        "不写 apps.json / 不重启 bridge（属 DP）",
        "不替别的分身答；不自我质检",
    ],
    "CS-CLI": ["纯文本任务；34 turn 0 tool_call ⇒ 不接工具任务", "不碰 apps.json / bridge"],
    "CS-SDK": ["按 L4-CS-SDK 执行；不碰 cure apps.json / bridge", "不代答、不自我质检"],
    "CS-BRG": ["archived：不接 IM 投递 / 不接新活"],
    "cog-auditor": ["只读 claims.jsonl + 探针；不写席位/工作区记忆", "不自我质检"],
}

# ── 会话级 role 多值化（TSK-DEL-0339 · 总裁 2026-11-17 裁 A，提案 TSK-DEC-20261205）──
#
# 校验口径（本块的注释就是规则真源，改规则先改这里）：
#   1) session_roles 必须 ⊆ roles_allowed；越界 = 配置错误 → 闸门 FAIL，不降级放行。
#   2) 无 session_roles 的存量 clone → 回退 clone.role（单值语义），行为与改前一致。
#   3) 红线合并：多 role 时取【并集】而非交集——红线是「不得做」的集合，
#      取交集会让兼任者绕开其中一条（如同时 dev+ops 时，只用 dev 红线 ⇒ infra 闸门失效）；
#      并集才安全：任一 role 的红线都不可豁免。
ROLE_REDLINES = {
    "vp": ["不代替总裁签字 / 裁决 / 建单-自关闭环（§15）", "编排者不自签、不自我质检"],
    "pl": ["不自我验收；派单必须带 task_id", "不代总裁裁决"],
    "dev": ["按 AR 契约实现；不自签验收（verified_by_ag ≠ 执行者）"],
    "test": ["用例逐条留证；不自我核验"],
    "qa": ["不代替测试席执行；结论须可复算"],
    "arch": ["不写实现代码（交开发席）；架构评审须独立席位"],
    "syseng": ["需求/分解不替代总裁裁决"],
    "ops": ["infra 写操作仅授权分身可做并落格；DSH 配置改动走 dsh-config-apply.sh 闸门"],
    "probe": ["只做探针，不接项目活"],
    "audit": ["独立审计不接项目活、不自我质检"],
}
DEFAULT_REDLINE = "按 AGENTS.md §编制/红线执行；不代签、不自我质检"


def resolve_roles(clone):
    """(roles, source) 或 (None, 失败原因)。

    source = "session_roles" 表示走多值化新口径；"role(legacy)" 表示存量回退。
    """
    cid = clone.get("clone_id", "?")
    allowed = clone.get("roles_allowed")
    sess = clone.get("session_roles")
    if sess is None:
        legacy = str(clone.get("role") or "").strip()
        if not legacy:
            return None, "clone %s 既无 session_roles 也无 role，身份不可复算" % cid
        return [legacy], "role(legacy)"
    if not isinstance(sess, list) or not sess:
        return None, "clone %s 的 session_roles 必须是非空数组（当前: %r）" % (cid, sess)
    if not isinstance(allowed, list) or not allowed:
        return None, "clone %s 有 session_roles 但缺 roles_allowed（须先声明可兼任集合）" % cid
    bad = [r for r in sess if r not in allowed]
    if bad:
        return None, "clone %s 的 session_roles 越界: %s ∉ roles_allowed=%s" % (cid, bad, allowed)
    return list(dict.fromkeys(sess)), "session_roles"


def merge_redlines(cid, roles):
    """红线 = clone 级红线 ∪ 各 role 红线（并集语义，见上方注释 3）。"""
    out = list(REDLINES.get(cid, [DEFAULT_REDLINE]))
    for role in roles:
        for r in ROLE_REDLINES.get(role, []):
            out.append(r)
    return list(dict.fromkeys(out))


def load():
    clones = json.load(open(os.path.join(LEDGER_ROOT, "config/agnet/clones.json"), encoding="utf-8"))  # TSK-DEL-0975：活名册走台账根
    return clones


def load_agnet(seat):
    """按席位名取 agnet.yaml（L2 画像）。

    2026-11-25 陈克劳双轨取证（DEFECT-3 / TSK-DEL-0538）：原实现写死
    `chenxiaojiu.agnet.yaml` ⇒ 无论哪个会话跑，AG 行恒为陈小九，
    连审计席在自己会话里跑都得到 ag_id=chenxiaojiu。
    身份闸门是所有会话开工第一步，它错 = 所有身份判断的地基错。

    现在按 `clones[N].seat` 取对应文件（30 个 clone 的 seat 30/30 齐全）。
    找不到就返回 (None, 原因) —— **不静默回退到陈小九**，
    因为"显示成陈小九"比"显示成未知"危害大得多：前者看起来有答案。
    """
    seat = str(seat or "").strip()
    if not seat:
        return None, "clone 没有 seat 字段，无法确定席位"
    pth = os.path.join(SW_ROOT, "config/agnet/%s.agnet.yaml" % seat)  # TSK-DEL-0975：席位说明在软件仓（CONFIG-SPLIT.md）
    if not os.path.exists(pth):
        return None, "席位 %s 无 agnet.yaml（该席未建 L2 画像）" % seat
    try:
        return yaml.safe_load(open(pth, encoding="utf-8")), ""
    except Exception as e:
        return None, "席位 %s 的 agnet.yaml 解析失败: %s" % (seat, e)


def resolve(clones, sid):
    for c in clones.get("clones", []):
        if c.get("sid_current") == sid or c.get("session_id") == sid:
            return c
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--session", default=os.environ.get("DSH_SESSION_ID", ""))
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--assert", dest="assert_clone", default=None)
    args = ap.parse_args()

    sid = (args.session or "").strip()
    if not sid:
        print("identity-gate: FAIL — 没取到会话号（DSH_SESSION_ID 为空且未传 --session），"
              "不可判定，不等于「未登记」", file=sys.stderr)
        print("  修复: python3 tools/identity-gate.py --session <session-id>", file=sys.stderr)
        return 2
    clones = load()
    clone = resolve(clones, sid)
    if not clone:
        print("identity-gate: FAIL — 会话 %s 未登记在 clones.json（sid_current 无匹配）" % sid, file=sys.stderr)
        print("  真源: config/agnet/clones.json ｜ 修复: tools/whoami.py --register <clone_id>", file=sys.stderr)
        return 1
    cid = clone["clone_id"]
    # ag_id 的真源是 clone["seat"]（席位级），不是 agnet.yaml、更不是写死的某席位
    seat = str(clone.get("seat") or "").strip()
    agnet, agnet_why = load_agnet(seat)
    identity = (agnet or {}).get("L2_role", {}).get("identity") or {}
    if args.assert_clone:
        return 0 if cid == args.assert_clone else 1

    roles, roles_src = resolve_roles(clone)
    if not roles:
        print("identity-gate: FAIL — " + roles_src, file=sys.stderr)
        print("  真源: config/agnet/clones.json（session_roles ⊆ roles_allowed）", file=sys.stderr)
        return 1
    red = merge_redlines(cid, roles)
    task = "身份闸门" if not clone.get("l4_tasks") else clone["l4_tasks"][0]["id"]

    out = {
        # ag_id 取 clone["seat"]（席位真源）；画像字段来自该席位的 agnet.yaml，
        # 取不到就给空串 + 原因，**绝不回退到别的席位**
        "ag_id": seat or (clone.get("clone_id") or ""),
        "name": (identity or {}).get("name") or "",
        "org_seat": (identity or {}).get("org_seat") or "",
        "feishu_identity": (identity or {}).get("feishu_identity") or "",
        "agnet_yaml": ("ok" if agnet else "missing"),
        "agnet_why": agnet_why,
        "session_id": sid,
        "clone": cid,
        "clone_role": clone.get("role", ""),
        "session_roles": roles,
        "roles_source": roles_src,
        "roles_allowed": clone.get("roles_allowed") or [],
        "dsh_title": clone.get("dsh_title", ""),
        "ledger_actor": clone.get("ledger_actor") or seat,
        "scope": clone.get("scope", []),
        "l4_tasks": [t["id"] for t in clone.get("l4_tasks", [])],
        "redlines": red,
        "naming_ruling": clones.get("_naming_ruling", ""),
        "source": "config/agnet/clones.json + agnet.yaml(L2)",
        "memory_hint": "任何摘要/压缩与此块不一致 ⇒ 以本块为准；本块由身份闸门每轮输出，不是席位记忆的一部分",
    }
    if args.json:
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return 0
    print("<!-- IDENTITY-GATE v1 -->")
    print("ag: %s（%s）| seat: %s | feishu: %s" % (out["ag_id"], out["name"], out["org_seat"], out["feishu_identity"]))
    print("clone: %s（%s）｜ dsh_title: %s ｜ 台账 actor: %s" % (out["clone"], out["clone_role"], out["dsh_title"], out["ledger_actor"]))
    print("roles: %s（来源 %s）｜ roles_allowed: %s" % (
        ", ".join(out["session_roles"]) or "-",
        out["roles_source"],
        ", ".join(out["roles_allowed"]) or "-",
    ))
    print("session: %s（DSH_PROFILE=%s）" % (out["session_id"], os.environ.get("DSH_PROFILE", "?")))
    print("scope: %s" % ", ".join(out["scope"]))
    print("L4: %s" % ", ".join(out["l4_tasks"]))
    print("本 clone 红线（不得越权/套错席）:")
    for r in red:
        print("  - " + r)
    print("命名裁定（总裁 2026-11-15）：%s" % out["naming_ruling"])
    print("真源：%s ｜ 摘要/压缩叙述不得覆盖本块" % out["source"])
    print("<!-- /IDENTITY-GATE -->")
    return 0


if __name__ == "__main__":
    sys.exit(main())
