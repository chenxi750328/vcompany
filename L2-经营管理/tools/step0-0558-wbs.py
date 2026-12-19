#!/usr/bin/env python3
"""step0-0558-wbs.py — TSK-DEL-0558（STEP0 系统设计 V1 返工）的 IPD 工作分解与驱动

总裁 2026-11-27T23:5x：「按照 IPD 流程，这个 TASK 要分解成多少个子 TASK，workflow 是啥样的，
你可以按照流程写个计划或者脚本来执行啊，像你这样我催一下，动一下这么蠢。」

本脚本回答三件事：
  1) 分解多少张子单：8 张（W0–W7），每张一个可验收的中间产物；
  2) workflow 长什么样：串并行关系写在 DEPS 里，--status 直接打出「现在能动的是哪张、卡在等谁」；
  3) 怎么不靠人催：--drive 把「当前可动」的子单发给责任人（ag-chat 带 wait，一次调用拿到回执），
     并记录驱动时间；被驱动过的单子在窗口期内不重复打扰。

分解口径（关键设计判断，不是把 11 条判据平均切）：
  · 设计判断归系统工程师——但**落笔不是设计**。所以 W0 先出「改法清单」（锚点+原文+新文+判据命令），
    之后 W1–W3 三组文档改动交给开发/QA 机械替换，可并行；这样唯一的系统工程师不再是全链串行瓶颈。
  · 判据自查（W4）必须回系统工程师手上——判据是他写的，红绿只有他能判「判据不可执行」还是「交付不合格」。
  · 复审（W5）归架构师，核验（W6）归第二席且不得作者本人，定稿（W7）等总裁裁决 TSK-DEC-0536。

用法：
  python3 tools/step0-0558-wbs.py --status        # 看进度与「现在能动哪张」
  python3 tools/step0-0558-wbs.py --apply         # 建子单（幂等，按 dedup_key 去重）
  python3 tools/step0-0558-wbs.py --drive         # 把可动子单发给责任人（不重复打扰）
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from datetime import datetime, timezone, timedelta

ROOT = "/home/cx/dptest"
REGISTRY = os.path.join(ROOT, "data/task-registry.jsonl")
STATE = os.path.join(ROOT, "reports/step0-0558-wbs-state.json")
TZ = timezone(timedelta(hours=8))
PARENT = "TSK-DEL-0558"
DRIVE_WINDOW_H = 3          # 同一张子单 3 小时内不重复驱动
# 2026-12-01（TSK-DEL-0807）：W4 曾映射到另一张 verified 的坏卡（chats.jsonl NUL 字节那张），
# 不是 W4。映射指错不会报错，只会静默把驱动/状态发到无关的已终态卡上。
# 下列集合用于机械断言：WBS 里写死的 id 必须在台账存在，且不属这些终态。
TERMINAL_STATUSES = {"verified", "closed", "withdrawn", "superseded",
                     "rejected", "canceled"}

# ── IPD 分解：8 张子单 ────────────────────────────────────────────────────────────
WBS = [
    dict(key="W0", id="TSK-DEL-0655", owner="chenfangsi", deps=[],
         title="W0 改法清单：M1–M9/M3b 逐条给锚点+原文+新文+判据命令（不落笔文档）",
         scope="只出清单：reports/TSK-DEL-0558-改法清单-V2.md",
         acc=["清单对 M1/M2b/M3/M3b/M4/M5/M6/M7/M8/M9 各一条，含 §章节+原文片段+替换文本",
              "每条附一条可执行判据命令（grep/sed 级，第三方可跑）",
              "标注哪几条属「判据不可执行」需取代、哪几条属「交付不合格」需真改"]),
    dict(key="W1", id="TSK-DEL-0656", owner="chenfangjin", deps=["W0"],
         title="W1 §2 契约类落笔：M1 ack 契约 + M5 三栏契约 + M3b runs/*.json 取证对象",
         scope="docs/05-design/STEP0_系统设计_V1.md §2.1/§2.3",
         acc=["§2.3 含「只有 ack_by_turn 算接单」且 state=running 归未接单",
              "§2.1 为三栏契约（必填6/准必有/可选变体），全文不再把「29 字段」当事实",
              "§2.3 取证对象写 runs/*.json 并给出现测文件数（命令+时刻，不写死数字）"]),
    dict(key="W2", id="TSK-DEL-0657", owner="chenzhengfei", deps=["W0"],
         title="W2 §3 状态机类落笔：M3 补 in_progress→verified 边 + M3附 + M4 三张边集表",
         scope="docs/05-design/STEP0_系统设计_V1.md §3.1",
         acc=["§3.1 转移表 in_progress 行含 verified",
              "含「M3 附」跳过 done 的四条处置",
              "§3.1 含 DEC/DEV/GRV 三张独立边集表"]),
    dict(key="W3", id="TSK-DEL-0658", owner="chenfangse", deps=["W0"],
         title="W3 §0/§4/§5/§7 标注类落笔：M6/M7/M8/M9",
         scope="docs/05-design/STEP0_系统设计_V1.md §0.2/§4/§5.2/§7.2",
         acc=["§7.2 completed 标注为未实现","§5.2 标为纸面参数（未实测）",
              "§0.2 T13 与 M8 段一致写 rc=20","§4 步骤表含 ④.5 与 ⑤⑥ 双签"]),
    dict(key="W4", id="TSK-DEL-0636", owner="chenfangsi", deps=["W1", "W2", "W3"],
         title="W4 判据自查：11 条逐条跑红绿 + 取代语义（cases-supersede）落地判定",
         scope="逐条命令 + 证据文件；输出 reports/TSK-DEL-0558-判据自查-V2.md",
         acc=["11 条判据逐条给命令、输出、红绿",
              "取代项(2-fix2/5-fix)按取代后口径判，不按原判据判",
              "红项须区分「判据不可执行」与「交付不合格」并各给处置"]),
    dict(key="W5", id="TSK-DEL-0660", owner="chenfangxian", deps=["W4"],
         title="W5 REV-4 架构复审：核 M1–M9 是否真改（不与 0566 重复，0576 实现缺口单列）",
         scope="复审报告 reports/REV-4-0558-复审意见.md",
         acc=["逐条 M1–M9 给「真改/假改/未改」判定与证据行号",
              "给出是否可定稿的明确结论",
              "问题按必改/建议分级，必改项不得为空转述"]),
    dict(key="W6", id="TSK-DEL-0661", owner="chenzhengqi", deps=["W5"],
         title="W6 第二席独立核验（不得作者本人）：按 W5 结论抽验 5 条判据",
         scope="核验记录 + 抽验证据",
         acc=["抽验≥5 条，逐条给命令与输出",
              "与 W4 自查结果不一致的项必须列明分歧",
              "给出核验结论（放行/打回）"]),
    dict(key="W7", id="TSK-DEL-0662", owner="main", deps=["W6"],
         title="W7 定稿与关单：等总裁对 TSK-DEC-0536 的裁决后收口 0558",
         scope="0558 状态 → done/closed",
         acc=["TSK-DEC-0536 已裁且处置已落（六项缺陷先修或另立改进单）",
              "W1–W6 全部 completed 且证据可查",
              "第二席签名 verified_by_ag ≠ 执行者"]),
]


def now():
    return datetime.now(TZ)


def load_latest():
    latest = {}
    if not os.path.exists(REGISTRY):
        return latest
    with open(REGISTRY, encoding="utf-8", errors="replace") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                r = json.loads(line)
            except Exception:
                continue
            if isinstance(r, dict) and r.get("id"):
                latest[str(r["id"])] = r
    return latest


def assert_wbs_ids():
    """TSK-DEL-0807：机械断言 WBS 里写死的每个 id 都在台账存在且未终态。

    映射指错（例如 W4 指向另一张 verified 的坏卡）不会自然报错，
    只会把驱动/状态静默发到无关的已终态卡上。所以每次运行先校验，
    不满足即以非零退出码失败，并打印具体是哪个 key/id 不合格。
    """
    latest = load_latest()
    bad = []
    for u in WBS:
        row = latest.get(u["id"])
        if row is None:
            bad.append(f"{u['key']} id={u['id']} 不在台账 {REGISTRY}")
        elif str(row.get("status")) in TERMINAL_STATUSES:
            bad.append(f"{u['key']} id={u['id']} status={row.get('status')}"
                       f"（属终态集 {sorted(TERMINAL_STATUSES)}）")
    if bad:
        print("[assert] WBS id 校验失败（映射指向不存在或已终态的卡）：", file=sys.stderr)
        for b in bad:
            print(f"  ✗ {b}", file=sys.stderr)
        return False
    print(f"[assert] WBS id 校验通过：{len(WBS)}/{len(WBS)} 张卡在台账且非终态")
    return True


def hours_since(ts):
    try:
        d = datetime.fromisoformat(str(ts))
        if d.tzinfo is None:
            d = d.replace(tzinfo=TZ)
        return (now() - d).total_seconds() / 3600
    except Exception:
        return None


# 2026-11-28（陈方锦第 4 次被 E_AC_NOT_EXECUTABLE 挡住）：AC 必须是可机判的
# （命令 / rc=N / 文件:行 /「X ⇒ 必须 Y」），散文式 AC 会让 task-sign 直接拒签，
# 而建单器不会替发起方签名 ⇒ 每张子单都要人工补签。这里给每个单元固定补一条机械判据。
MECH_AC = {
    "W0": ["改法清单每条必须带「命令 + 现值 + 期望值」⇒ grep -c 'rc=' 清单 ≥ 10"],
    "W1": ["判据脚本 rc=0 ⇒ python3 reports/evidence/TSK-DEL-0633/judge_*.py 退出码为 0",
           "grep -c 'ack_by_turn' docs/05-design/STEP0_系统设计_V1.md ⇒ 必须 ≥ 3"],
    "W2": ["判据脚本 rc=0 ⇒ python3 reports/evidence/TSK-DEL-0634/judge_*.py 退出码为 0",
           "三张边集表各 grep -c 表头 ⇒ 均 ≥ 1"],
    "W3": ["判据脚本 rc=0 ⇒ python3 reports/evidence/TSK-DEL-0635/judge_*.py 退出码为 0"],
    "W4": ["每条判据给 rc 值 ⇒ grep -c 'rc=' 报告 ≥ 11",
           "假绿 4 条标「不计为绿」⇒ grep -c '不计为绿' 报告 = 4"],
    "W5": ["git diff W1..W3 提交 -- docs/05-design/STEP0_系统设计_V1.md ⇒ 变更行数 > 0 且写进报告"],
    "W6": ["抽验 5 条各带 rc ⇒ grep -c 'rc=' 报告 ≥ 5",
           "verified_by_ag 不得等于 W1-W3 承办人 ⇒ 机判不需人工"],
    "W7": ["python3 tools/step0-0558-wbs.py --status ⇒ 0632-0638 全为 done/closed",
           "关单 note 引 TSK-DEC-0536 与 TSK-DEC-0662 裁决号"],
}


def register_unit(u, apply=False):
    payload = {
        "id": u["id"], "kind": "设计", "category": "DEL", "status": "open",
        "stage": "设计",
        "origin": f"IPD 分解自 {PARENT}（STEP0 系统设计 V1 返工）",
        "channel": "workflow", "dispatcher": "DP",
        "title": u["title"], "owner_seat": u["owner"], "by": "DP",
        "parent": PARENT, "wbs_key": u["key"],
        "note": (f"【IPD WBS】{u['key']} / 父单 {PARENT}\n"
                 f"【范围】{u['scope']}\n"
                 f"【依赖】{','.join(u['deps']) or '无'}（按 WBS key，映射见 tools/step0-0558-wbs.py）\n"
                 f"【不做】不越出本单元范围；发现父单其它问题写回父单，不自行扩活"),
        "dedup_key": f"step0-0558-wbs-{u['key'].lower()}",
        "acceptance_criteria": list(u["acc"]) + MECH_AC.get(u["key"], []),
    }
    if u["deps"]:
        payload["stage"] = ""
        _idmap = {x["key"]: x["id"] for x in WBS}
        payload["blocked_by"] = [_idmap.get(d, d) for d in u["deps"]]
    cmd = [sys.executable, os.path.join(ROOT, "tools/task-register.py"),
           "--json", json.dumps(payload, ensure_ascii=False)]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    out = (r.stdout or "") + (r.stderr or "")
    ok = r.returncode == 0
    print(f"  {'✓' if ok else '✗'} {u['key']} {u['id']} → {u['owner']}  {out.strip().splitlines()[-1][:80] if out.strip() else ''}")
    return ok


def resolve_ids(latest):
    """台账为准：用 wbs_key 反查真实单号（task-register 建单时会按序重编号，脚本里的 id 只是期望值）。"""
    by_key = {}
    for rid, row in latest.items():
        k = str(row.get("wbs_key") or "")
        if k:
            by_key[k] = rid
        dk = str(row.get("dedup_key") or "")
        if dk.startswith("step0-0558-wbs-"):
            by_key.setdefault(dk.replace("step0-0558-wbs-", "").upper(), rid)
    for u in WBS:
        real = by_key.get(u["key"])
        if real:
            u["id"] = real
    return WBS


def status():
    latest = load_latest()
    resolve_ids(latest)
    print(f"父单 {PARENT}: {latest.get(PARENT, {}).get('status')}  更新 {str(latest.get(PARENT, {}).get('updated_ts'))[:16]}")
    print(f"{'key':4s} {'子单':14s} {'状态':11s} {'owner':13s} {'依赖':10s} {'更新':16s} 标题")
    done_keys, actionable = set(), []
    for u in WBS:
        row = latest.get(u["id"]) or {}
        st = str(row.get("status") or "未建单")
        upd = str(row.get("updated_ts") or "")[:16]
        deps_ok = all(str((latest.get(d["id"]) or {}).get("status")) in ("done", "completed", "closed", "verified")
                      for d in [x for x in WBS if x["key"] in u["deps"]])
        if st in ("done", "completed", "closed", "verified"):
            done_keys.add(u["key"])
        if st in ("open", "in_progress") and deps_ok:
            actionable.append(u)
        print(f"{u['key']:4s} {u['id']:14s} {st:11s} {u['owner']:13s} {','.join(u['deps']) or '-':10s} {upd:16s} {u['title'][:34]}")
    print("\n现在能动：" + ("、".join(f"{u['key']}({u['id']}→{u['owner']})" for u in actionable) or "无（等上游或已全闭）"))
    return actionable


def drive(actionable, force=False):
    state = {}
    if os.path.exists(STATE):
        try:
            state = json.load(open(STATE, encoding="utf-8"))
        except Exception:
            state = {}
    sent = []
    for u in actionable:
        last = state.get(u["id"], {}).get("last_drive")
        age = hours_since(last) if last else None
        if age is not None and age < DRIVE_WINDOW_H and not force:
            print(f"  · {u['key']} 刚驱动过（{age:.1f}h 前），跳过")
            continue
        text = (f"【IPD 子单派发】{u['id']}（父单 {PARENT}，{u['key']}）\n"
                f"目标：{u['title']}\n范围：{u['scope']}\n验收（逐条给证据）：\n"
                + "\n".join(f"  {i+1}) {a}" for i, a in enumerate(u["acc"]))
                + f"\n依赖已满足：{','.join(u['deps']) or '无'}。做完用 tools/task-update.py --id {u['id']} --status done 并附证据路径；"
                  f"若被卡住，24 小时内回写 blocked（必须带 NODISPATCH:/WAITSEAT:/WAITEXTERNAL: 前缀）。")
        # ★ 2026-12-01（TSK-DEL-0888）：--delivery 必填。与 dispatch-orchestrator 同口径：
        #   派单/催办 ⇒ defer（进摘要队列合并投，不打断对方一轮）。
        cmd = [sys.executable, os.path.join(ROOT, "tools/ag-chat.py"), "send",
               "--delivery", "defer",
               "--to", u["owner"], "--text", text, "--wait", "90"]
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=200)
        try:
            res = json.loads((r.stdout or "{}").strip().splitlines()[-1])
        except Exception:
            res = {"state": f"rc={r.returncode}"}
        print(f"  → {u['key']} {u['id']} → {u['owner']}: state={res.get('state')} chat={res.get('chat_id')}")
        state[u["id"]] = {"last_drive": now().isoformat(timespec="seconds"),
                          "state": res.get("state"), "chat_id": res.get("chat_id")}
        sent.append((u["id"], res.get("state")))
        json.dump(state, open(STATE, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    if not sent:
        print("  本次没有派发。")
    return sent


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--status", action="store_true")
    ap.add_argument("--drive", action="store_true")
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args()
    if not assert_wbs_ids():
        return 2
    if a.apply:
        print("[apply] 建子单（幂等）")
        for u in WBS:
            register_unit(u)
        # 2026-11-28：建单器会按序重编号 ⇒ 之前写死「期望单号」的 blocked_by 全部悬空（实测 9 处）。
        # 建完立刻按 wbs_key 反查真实单号并回写依赖，避免脚本跑一次就制造一批悬空指针。
        _latest = load_latest()
        resolve_ids(_latest)
        _by_key = {u["key"]: u["id"] for u in WBS}
        print("[apply] 回写真实依赖指针")
        for u in WBS:
            if not u.get("deps"):
                continue
            _deps = [_by_key.get(d, d) for d in u["deps"]]
            _cmd = [sys.executable, os.path.join(ROOT, "tools/task-update.py"),
                    "--id", u["id"], "--reason-msg", "WBS 依赖回写（真实单号）"]
            for _d in _deps:
                _cmd += ["--blocked-by", _d]
            _r = subprocess.run(_cmd, capture_output=True, text=True, timeout=60)
            print(f"  {'✓' if _r.returncode == 0 else '✗'} {u['id']} blocked_by={_deps}")
        # 2026-11-28（陈方锦第 4 次被 E_NOT_DOUBLE_SIGNED/E_AC_NOT_EXECUTABLE 挡住）：
        # 建单器不会替发起方签名，而 AC 若写成散文则 task-sign 直接拒 => 每张子单都要人工补签。
        # 这里把「建完就签 dispatcher」固化，签名失败要显式报出来（不许静默）。
        print("[apply] 自动签 dispatcher")
        for u in WBS:
            _s = subprocess.run([sys.executable, os.path.join(ROOT, "tools/task-sign.py"),
                                 "--task", u["id"], "--role", "dispatcher",
                                 "--note", "WBS 建单后自动签（step0-0558-wbs.py --apply）"],
                                capture_output=True, text=True, timeout=60)
            _ok = '"ok": true' in _s.stdout or '"ok":true' in _s.stdout
            print(f"  {'✓' if _ok else '✗'} {u['id']} dispatcher{'签名已存在' if not _ok else ''}")
    actionable = status()
    if a.drive:
        print("\n[drive] 驱动可动子单")
        drive(actionable, force=a.force)
    return 0


if __name__ == "__main__":
    sys.exit(main())
