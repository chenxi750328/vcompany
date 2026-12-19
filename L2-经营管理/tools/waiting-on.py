#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""台账「在等谁」只读盘点（TSK-DEL-0671 之前的测量件，不建单不写卡）。

来处：陈小九-VP 2026-11-28T13:31 ——「0657 这类『修完，只差你签』最容易被我拖死：
它不是问题单、不是阻塞、不进红项，只等一个人点一下」。
接单后我先**量**再谈要不要加机制（VP 口径：先量后建，建单用 dedup_key 不自拟）。

★ 这个件存在的第一个理由，是它量出来的第一个结论：
  把"在等"当成一个数会得出"304 张在等"这种虚数 —— 里面大部分是「还没开工」和「机制上不可满足的存量」。
  分开之后 actionable 只有几十张。**同一个数字的两种组成，决定要不要上机制。**

分类口径（每条都写清"为什么它算在等"）：
  await_verification   : status=done 且 verified_by_ag 空 —— 活干完了，差第二席核验
  await_dispatcher_sign: open/in_progress 且 **executor 已签、dispatcher 未签** —— 活干完了，只差派单方点一下
                         ★ 这一类就是 VP 说的「修完，只差你签」；我第一版**漏了它**：
                           我把"open 但缺签"笼统算成"还没开工"，于是我自己名下那三张
                           （0670/0672/0674，executor 都签了、只差 dispatcher）在报表里**根本不出现**。
                           一个盘点件漏掉它要盘的那一类，比没有这个件更坏 —— 它会给人"我这儿没有卡"的错觉。
  await_close_sign     : status=in_progress 且双签不全 —— 活干完了，差某方补签（真卡点）
  await_accept         : status=open 且 executor 未签 —— 已派未接（在某人队列里，未必是卡点）
  sign_hash_mismatch   : 两签都在但 intent_hash 不等 —— 内容被改过，两边都要重签
  legacy_unsatisfiable : 建于双签强制日之前 —— 当时没有双签要求，今天按新门禁永远满足不了
                         （单独列，**不进 actionable**：它不产生任何"消除动作"，
                           混进红项就会训练人跳过这一项 —— VP 今天的判据化）

用法：
  python3 tools/waiting-on.py                 # 人读
  python3 tools/waiting-on.py --json          # 机读
  python3 tools/waiting-on.py --by-seat chenzhengfei
  python3 tools/waiting-on.py --all           # 含 legacy_unsatisfiable 明细
只读：本件**不写**台账、不写卡、不改任何 state。
"""
import argparse
import collections
import datetime
import importlib.util
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REG = os.environ.get("TASK_REGISTRY") or os.path.join(ROOT, "data", "task-registry.jsonl")
TZ = datetime.timezone(datetime.timedelta(hours=8))
# 双签强制日（V4.1 关单复核口径：created_ts >= 此日才在终态重查双签）
DUAL_SIGN_CUTOFF = datetime.datetime(2026, 11, 21, 0, 0, 0, tzinfo=TZ)
TERMINAL = {"withdrawn", "rejected", "closed", "archived", "superseded", "verified"}

ACTIONABLE = ("await_verification", "await_dispatcher_sign", "await_close_sign",
              "await_accept", "sign_hash_mismatch")


def _parse(ts):
    try:
        v = datetime.datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
        return v if v.tzinfo else v.replace(tzinfo=TZ)
    except Exception:
        return None


def load_last():
    last = {}
    with open(REG, encoding="utf-8", errors="ignore") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                d = json.loads(line)
            except Exception:
                continue          # 坏行不猜：坏行本身由 check-ledger-nul 等件去查
            if d.get("id"):
                last[d["id"]] = d
    return last


def _load_ac_checker():
    """AC 可执行性判定必须用**gate 用的那一把尺**（tools/task-intent.py:has_executable_ac），
    否则预判和真实签名结果会不一致 —— 那就成了一个"看着分好了、签下去还是被拒"的假分档。"""
    try:
        spec = importlib.util.spec_from_file_location(
            "task_intent_mod", os.path.join(os.path.dirname(os.path.abspath(__file__)), "task-intent.py"))
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
        return getattr(m, "has_executable_ac", None)
    except Exception:
        return None


def classify(rows, now):
    out = []
    for tid, d in rows.items():
        st = str(d.get("status") or "")
        if st in TERMINAL:
            continue
        ags = d.get("agreements") or []
        roles = {a.get("role") for a in ags}
        hashes = {a.get("intent_hash") for a in ags if a.get("intent_hash")}
        created = _parse(d.get("created_ts"))
        upd = _parse(d.get("updated_ts") or d.get("created_ts"))
        age = (now - upd).total_seconds() / 3600 if upd else None

        kind = None
        waiting_on = None
        if st == "done" and not str(d.get("verified_by_ag") or "").strip():
            kind, waiting_on = "await_verification", "第二席核验"
        elif st in ("open", "in_progress"):
            miss = [r for r in ("dispatcher", "executor") if r not in roles]
            if "dispatcher" in miss and "executor" not in miss:
                # 执行席已签、派单方没签 —— 「只差你签」，与 in_progress/open 无关（真卡点，优先级最高）
                kind, waiting_on = "await_dispatcher_sign", "dispatcher"
            elif miss and st == "in_progress":
                kind, waiting_on = "await_close_sign", "+".join(miss)
            elif miss and st == "open":
                # open 卡没签 = 还没接；只有"dispatcher 已签、只差 executor"才算真在某人队列里
                if "dispatcher" in roles and "executor" in miss:
                    kind, waiting_on = "await_accept", "executor"
            elif len(hashes) > 1:
                # ★ 2026-11-28 17:00 恢复：这两行被我早先一次"整段替换"误删。
                #   后果是判据 ②-4/③-2/④-1 三条红 —— **红抓到的不是产品缺陷，是我的编辑事故**。
                #   这正是"判据要有牙"的实际用途：它替我看了一段我 git diff 没细读的替换。
                kind, waiting_on = "sign_hash_mismatch", "重签双方"
        if not kind:
            continue
        legacy = created is not None and created < DUAL_SIGN_CUTOFF
        out.append({
            "id": tid, "status": st, "kind": kind, "waiting_on": waiting_on,
            "wait_hours": round(age, 1) if age is not None else None,
            "owner_seat": d.get("owner_seat"), "dispatcher": d.get("dispatcher"),
            "legacy_unsatisfiable": bool(legacy),
        })
    return out


def summarize(items):
    act = [i for i in items if not i["legacy_unsatisfiable"] and i["kind"] in ACTIONABLE]
    leg = [i for i in items if i["legacy_unsatisfiable"]]
    res = {"actionable_total": len(act), "legacy_total": len(leg), "buckets": {}}
    for k in ACTIONABLE:
        sel = [i for i in act if i["kind"] == k]
        ages = sorted(i["wait_hours"] for i in sel if i["wait_hours"] is not None)
        res["buckets"][k] = {
            "count": len(sel),
            "median_hours": round(ages[len(ages) // 2], 1) if ages else 0,
            "longest_hours": round(ages[-1], 1) if ages else 0,
            "waiting_on": dict(collections.Counter(i["waiting_on"] for i in sel).most_common(6)),
            "oldest": [i["id"] for i in sorted(sel, key=lambda x: -(x["wait_hours"] or 0))[:5]],
        }
    res["legacy_buckets"] = dict(collections.Counter(i["kind"] for i in leg).most_common())
    return res, act, leg


def main():
    ap = argparse.ArgumentParser(description="台账「在等谁」只读盘点")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--by-seat", default="")
    ap.add_argument("--all", action="store_true", help="含 legacy_unsatisfiable 明细")
    ap.add_argument("--only-sign", action="store_true",
                    help="只列「现算」的等签清单：status∈(open,in_progress) 且缺 dispatcher 签（VP 2026-11-28 14:45 要求）")
    a = ap.parse_args()

    if not os.path.isfile(REG):
        print("RECONCILE_FAIL 台账不可读：%s（变严不变松：不猜）" % REG)
        return 2
    rows = load_last()
    now = datetime.datetime.now(TZ)
    items = classify(rows, now)
    if a.by_seat:
        items = [i for i in items if (i["owner_seat"] or "") == a.by_seat]
    res, act, leg = summarize(items)

    # ★ 分派顺序：--only-sign 是**更窄的问题**（谁在等我），必须先判它，否则 --json 会把它吞掉
    #   （我这个 bug 的形态很典型：两个开关都想说话时，宽的那个先返回，窄的那个永远不生效）。
    if a.json and not a.only_sign:
        print(json.dumps({"ts": now.isoformat(), "measured_at": now.replace(microsecond=0).isoformat(),
                          "registry": REG, "summary": res,
                          "actionable": act, "legacy": leg if a.all else len(leg)},
                         ensure_ascii=False, indent=1))
        return 0

    # ★ VP 2026-11-28 14:24：await_dispatcher_sign 是**时点量**，被当现状读过（他 14:03 看到的 4 张，
    #   14:24 已签掉）。⇒ 输出必须自带测量时刻，且**每张卡在打印时重算**（本工具本来就是每次从台账重算，
    #   不做缓存）；引用本输出的人必须连 measured_at 一起引用，否则下一个人会拿旧结论当现状。
    if a.only_sign:
        # ★ VP 2026-11-28 14:45：「等你的」清单请改成现算 —— 拿记忆当缓存，就会有陈旧读。
        #   我今晚报了四次同一张清单（0675/0674 他早签了、0660 已重签、415 裁了两遍）⇒ 每次他要花一轮核对。
        #   ⇒ 本节只做一件事：**现读台账、现算、现打印**，不引用任何历史结论。
        rows_now = rows
        live = []
        for tid, d in rows_now.items():
            if str(d.get("status") or "") not in ("open", "in_progress"):
                continue
            ags = [x for x in (d.get("agreements") or []) if isinstance(x, dict)]
            roles = {x.get("role") for x in ags}
            if "dispatcher" in roles:
                continue
            ih = str(d.get("intent_hash") or (ags[-1].get("intent_hash") if ags else "") or "")
            live.append((tid, str(d.get("status")), str(d.get("owner_seat") or ""),
                         "executor 已签" if "executor" in roles else "零签名", ih[:12]))
        # ★ 机器读者（--json）拿到的 stdout 必须是**纯 JSON**：
        #   原先人读行也打进 stdout，于是 `| python3 -c "json.load(sys.stdin)"` 直接炸
        #   —— 「给人看的」和「给机器看的」混在一个流里，就是一个字段回答两个问题（陈方弦 §9.x）。
        _out = sys.stderr if a.json else sys.stdout

        def _p(*args):
            print(*args, file=_out)
        _p("等签清单（现算，非缓存）｜measured_at=%s｜台账 %s"
              % (now.replace(microsecond=0).isoformat(), REG))
        _p("★ 口径：status∈(open,in_progress) 且 agreements 里**没有 dispatcher 签**。现读现算，不引用任何历史结论。")
        if not live:
            print("  （空：当前没有在途卡缺 dispatcher 签）")
            return 0
        # ★ 分两档（§9.41）：**零签名的卡不该混进"只差你签"** —— 它还没开工，
        #   混进去等于把"没人启动"报成"等你点一下"，那是替我自己的欠账找替身。
        only_sign = [x for x in live if x[3] == "executor 已签"]
        zero = [x for x in live if x[3] != "executor 已签"]
        # ★★ VP 2026-11-28 15:51：「一个桶名说『只差签』，而这个桶里装的全是『签不了』——
        #   读者会以为再催一下就通，实际要改的是 AC。」
        #   他 15:48 实签 0592/0607 两张都是 `E_AC_NOT_EXECUTABLE: 验收标准里没有任何机械判据`。
        #   ⇒ 把「只差签」拆成「可签」「签不了（AC 无机械判据）」两档，**桶名不再替读者下结论**。
        #   判据用的必须是 gate 用的那一把尺（task-intent.has_executable_ac），否则预判与真实签名会分叉。
        _ac_ok = _load_ac_checker()
        if _ac_ok is None:
            _p("  ⛔ AC 可执行性判定器不可用（tools/task-intent.py 载不进来）"
                  "⇒ **不猜**：本清单不分档，只报『只差签 N 张，能否签未判定』")
            for tid, st, owner, why, ih in sorted(only_sign):
                _p("  [只差 dispatcher 签·能否签未判定] %-16s %-12s owner=%-14s intent=%s"
                      % (tid, st, owner, ih))
            only_sign_unjudged = True
        else:
            only_sign_unjudged = False
            signable, not_exec = [], []
            for tid, st, owner, why, ih in sorted(only_sign):
                _row = rows_now.get(tid) or {}
                (signable if _ac_ok(_row) else not_exec).append((tid, st, owner, ih))
            for tid, st, owner, ih in signable:
                _p("  [上次测量：只差 dispatcher 签·AC 可签] %-16s %-12s owner=%-14s intent=%s"
                      % (tid, st, owner, ih))
            for tid, st, owner, ih in not_exec:
                _p("  [上次测量：只差签但 AC 不可签]      %-16s %-12s owner=%-14s intent=%s"
                      % (tid, st, owner, ih))
            if not_exec:
                _p("      ★ 这 %d 张**再催也不会通**：要改的是 AC（加机械判据），不是签名动作。"
                      % len(not_exec))
                _p("        预判口径 = tools/task-intent.py 的 has_executable_ac（与 gate 同一把尺）")
        if a.json:
            # ★ VP 2026-11-28 15:01（第 832 条）：**清单必须现算、必须能被别人引**。
            #   所以 --only-sign 也要出 JSON：三个桶（只差 dispatcher 签 / 零签名）+ measured_at，
            #   且**分母写出来**（在途卡总数），否则"4 张"这种数读者无法判断基。
            print(json.dumps({
                "measured_at": now.replace(microsecond=0).isoformat(),
                "registry": REG,
                "definition": "status∈(open,in_progress) 且 agreements 里没有 dispatcher 签（VP 2026-11-28 14:45 口径）",
                # ★ 这个数必须是**在途卡数**，不是台账总行数 —— 我第一版写了 len(rows)=1360，
                #   那是全部状态的行数（含 done/closed）。分母错一位，上面的 3 就不是"3/1360"而是"3/在途N"。
                #   这类错今天已经咬过一次（failed 缺基），所以这里直接算在途。
                "inflight_total": sum(1 for _t, _d in rows.items()
                                      if str(_d.get("status") or "") in ("open", "in_progress")),
                "missing_dispatcher_sign": len(only_sign),
                "missing_dispatcher_sign_ids": [c[0] for c in only_sign],
                # ★ VP 2026-11-28 15:51：机器读者也不许拿到一个合并数 —— 分档进 JSON。
                "signable": ([] if only_sign_unjudged else
                             [{"id": t, "status": st, "owner_seat": ow, "intent_hash": ih}
                              for t, st, ow, ih in signable]),
                "signable_count": (None if only_sign_unjudged else len(signable)),
                "ac_not_executable": ([] if only_sign_unjudged else
                                      [{"id": t, "status": st, "owner_seat": ow, "intent_hash": ih,
                                        "why": "E_AC_NOT_EXECUTABLE（AC 无机械判据 ⇒ 催签无用，要改 AC）"}
                                       for t, st, ow, ih in not_exec]),
                "ac_not_executable_count": (None if only_sign_unjudged else len(not_exec)),
                "partition_ok": (None if only_sign_unjudged
                                 else (len(signable) + len(not_exec) == len(only_sign))),
                "missing_dispatcher_detail": [
                    {"id": c[0], "status": c[1], "owner_seat": c[2], "intent_hash": c[4]}
                    for c in sorted(only_sign)],
                "zero_signature": len(zero),
                "zero_signature_ids": [c[0] for c in zero][:40],
                "note": "零签名 = 还没开工，不是「等签」；两者分开，不许加成一个数",
            }, ensure_ascii=False, indent=1))
            return 0
        # ★ VP 2026-11-28 16:01（对 887 的延伸）：桶名不写"现在只差"，写"我上一次测量时只差"。
        #   差把"现在还是不是这样"的判断权交回给读者 —— 因为**任何 measured_at 都不能说明"现在还是这样"**。
        _p("  ⇒ **上次测量（measured_at=%s）只差签 %d 张** ── 桶名同理：都是「那一刻」，不是「此刻」"
           % (now.replace(microsecond=0).isoformat(), len(only_sign)))
        _p("  [零签名：还没开工，不计入「只差签」] %d 张%s"
              % (len(zero), "（" + ", ".join(x[0] for x in sorted(zero)[:6]) + "…）" if zero else ""))
        return 0

    print("在等谁（只读）｜台账 %s｜measured_at=%s（**时点量**：签名可能在下一秒发生；引用请连时刻一起引用）"
          % (REG, now.replace(microsecond=0).isoformat()))
    print("★ 别把 actionable 与 legacy 加在一起看：前者有消除动作，后者机制上不可满足")
    print()
    for k in ACTIONABLE:
        b = res["buckets"][k]
        if not b["count"]:
            continue
        print("  %-20s %3d 张｜中位 %6.1fh｜最长 %6.1fh｜在等 %s"
              % (k, b["count"], b["median_hours"], b["longest_hours"],
                 ", ".join("%s×%d" % (kk, vv) for kk, vv in b["waiting_on"].items())))
        if b["oldest"]:
            print("     最久：%s" % ", ".join(b["oldest"]))
    print()
    print("  actionable 合计 %d 张｜legacy_unsatisfiable %d 张（%s）"
          % (res["actionable_total"], res["legacy_total"],
             ", ".join("%s×%d" % kv for kv in res["legacy_buckets"].items()) or "无"))
    if a.all:
        print()
        print("  legacy 明细：")
        for i in sorted(leg, key=lambda x: -(x["wait_hours"] or 0))[:20]:
            print("    %s %s %s 等 %.1fh" % (i["id"], i["status"], i["kind"], i["wait_hours"] or 0))
    return 0


if __name__ == "__main__":
    sys.exit(main())
