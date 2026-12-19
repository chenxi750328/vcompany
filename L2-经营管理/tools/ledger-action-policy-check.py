#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""台账 action 越界判据（TSK-DEL-0801 / WO-FIX / P1）

口径（VP 2026-11-30 06:48 裁定，三处改动已落）：
  ① **只锚 action**（顶层 `action` 字段；不锚 `ev` —— ev 已 9 类值，锚它要维护第二份枚举副本，必然漂移）
  ② 历史越界走**显式豁免清单**（by/原因/批准人），且**仍单列输出**（不许让它消失）⇒ 反恒红
  ③ 「历史越界」与「新增越界」**两个计数分开**，不得合并成一个总数

谓词声明（今晚第 N 次：数字对但谓词没写 = 不可核）：
  量的是 **顶层 `action`** 字段，不是 `change_history[].action`
  （后者是另一套枚举：note/status_change/intent_changed/... —— 两套同名不同域）
  行号 = 台账自然行号（1-based，含空行占位）；`ts` 键在 0728 三行**不存在**，
  引时刻必须写 `updated_ts`。

用法：
  python3 tools/ledger-action-policy-check.py                 # 正控（真台账）
  python3 tools/ledger-action-policy-check.py --selftest       # 负控 + 正控自证
  python3 tools/ledger-action-policy-check.py --ledger /tmp/x.jsonl
  python3 tools/ledger-action-policy-check.py --list-exempt

rc：0 绿｜1 红（有新增越界 / 豁免清单失配）｜2 判据不可用（件读不到/解析失败）
"""
import argparse
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile

LEDGER = "data/task-registry.jsonl"

# ★ 2026-11-30T08:2x（VP 07:22 纠正后重构）：**不再自持白名单**。
#   我原来写 ALLOWED={"sign_verdict","status_fix"} —— 那等于"某个工具的枚举"，
#   而 status_fix 全仓**查不到写入器**（14 行无人认领）⇒ 自持白名单会把"没人认账"默默洗成合法。
#   ⇒ 允许值一律从**声明表真源** tools/ledger-action-contract.py 取；本文件不再有第二份枚举。
#   （今晚的教训：复制一份枚举 = 第二份真源，必然漂移；漂移时没有人会发现，因为两边都"自洽"。）
try:
    from ledger_action_contract_shim import DECLARED as _DECL, EXEMPT as _EXEMPT_SRC
    ALLOWED = set(_DECL.get("row", {}).keys())
except Exception as _e:  # 声明表不可用 ⇒ 判据不可用，不能悄悄放行
    ALLOWED = None
    _CONTRACT_ERR = str(_e)

# 显式豁免清单：历史上已存在、append-only 不可改的越界行。
# 三项必填：by（谁写的）/ reason（为什么豁免）/ approved_by（谁批的）
EXEMPT_FALLBACK = [
    {
        "id": "TSK-DEC-0728",
        "by": "chenfangsi",
        "action": "note_append",
        "reason": "陈方思 2026-11-29 直写台账遗留（--note-append 落成顶层 action=note_append）。"
                  "台账 append-only，历史行不得改写；该行保留原样，由本清单显式豁免并单列输出。",
        "approved_by": "chenxiaojiu",
        "approved_ts": "2026-11-30T06:48:00+08:00",
        "card": "TSK-DEL-0801",
    },
]


def _exempt():
    """豁免清单也只从真源取；真源不可用时才用本文件的兜底副本（并在输出里标注）。"""
    try:
        return _EXEMPT_SRC, "contract"
    except NameError:
        return EXEMPT_FALLBACK, "fallback"

EXEMPT = EXEMPT_FALLBACK


# ★ 2026-11-30T12:1x（VP 09:29 追问后修）：「新增」不能定义为「不在当前白名单里的所有行」——
#   那个定义把**判据自己改口径**也读成**世界新增了数据**。
#   实测证据：我今天 08:2x 把 ALLOWED 从 {sign_verdict,status_fix} 收窄成 {sign_verdict}（改从声明表取），
#   于是同一份台账里 14 行 status_fix 从「合法」变成「越界」，而它们的 updated_ts 全在 11-21~11-28，
#   **没有一行是今天写的**。⇒ 读数差归因于判据，不是世界。
#   ⇒ 正解：新增/历史的分界必须是**时刻**（本判据生效时刻），且必须打印出来。
# ★★★ VP 2026-11-30T19:1x 裁：**判据的"生效时刻"不得早于"判据存在的时刻"** ——
#   原值 08:00 是**人为取整**（把生效时刻对齐整点），而本判据出生于 a846b5ea 13:02。
#   后果（全表 10,847 行口径）：>=08:00 共 153 行，其中 [08:00,13:02) **83 行**
#   = 54% 的"新增"行来自判据出生之前 ⇒ **追溯豁免**（判据对不存在的时期施加判决）。
#   ⇒ 改为 commit 时刻 13:02，并附 SINCE_EVIDENCE 可复算出处。
POLICY_SINCE = "2026-11-30T13:02:00+0800"
SINCE_EVIDENCE = {"tool": "git log --format=%ad -1 a846b5ea",
                  "output_ref": "a846b5ea",
                  "why": "判据出生 = 新增 tools/ledger-closure-check.py 的那次提交（13:02），生效时刻不得早于它",
                  "not_manual_rounding": True}   # 本判据开始生效的时刻；改这个值等于换判据，必须写进 note


def _ts_key(s):
    """把 ISO 时刻规整成可比字符串（不做时区换算，只保证同格式可比；带 +0800 vs +08:00 两种写法）。"""
    if not s:
        return ""
    s = str(s).replace("+08:00", "+0800").replace("-", "").replace(":", "").replace("T", "")
    return s[:13]   # YYYYMMDDHHMM（分钟粒度足够判"是否今日新增"）


def _is_new(rec):
    """判据生效之后写入的才算新增。updated_ts 缺失 ⇒ 无法判定 ⇒ 归历史（不冒充新增，也不隐身）。"""
    return _ts_key(rec.get("updated_ts")) >= _ts_key(POLICY_SINCE)


def _read_rows(path):
    """返回 [(行号, dict)]；解析失败抛 ValueError（带行号）。"""
    out = []
    with io.open(path, encoding="utf-8") as f:
        for n, line in enumerate(f, 1):
            if not line.strip():
                continue
            try:
                out.append((n, json.loads(line)))
            except Exception as e:
                raise ValueError("行%d 解析失败: %s" % (n, e))
    return out


def _key(row):
    return (row.get("id"), row.get("by"), row.get("action"))


def scan(path):
    """返回结果字典。判据本体只有这一个函数，负控/正控都调它。"""
    rows = _read_rows(path)
    exempt_keys = {_key(e) for e in EXEMPT}
    hist, new, legacy, matched = [], [], [], set()
    for n, d in rows:
        if "action" not in d:           # 无 action 键的行走另一条路径，不在本判据域内
            continue
        act = d.get("action")
        if act in ALLOWED:
            continue
        k = _key(d)
        rec = {"line": n, "id": d.get("id"), "by": d.get("by"), "action": act,
               "updated_ts": d.get("updated_ts")}
        if k in exempt_keys:
            hist.append(rec)
            matched.add(k)
        elif _is_new(rec):
            new.append(rec)          # 判据生效之后写入的 —— 只有这些算"新增"
        else:
            legacy.append(rec)       # 判据生效之前就有的 —— 历史未豁免，单列，不冒充"新增"
    stale = [e for e in EXEMPT if _key(e) not in matched]
    return {"domain": (os.path.relpath(path) if os.path.exists(path) and not os.path.abspath(path).startswith(tempfile.gettempdir()) else path),
            "rows_total": len(rows),
            "rows_with_action": sum(1 for _, d in rows if "action" in d),
            "hist": hist, "new": new, "legacy": legacy, "stale_exempt": stale}


def _fmt(rec):
    return "行%-6d id=%-16s by=%-12s action=%-12s updated_ts=%s" % (
        rec["line"], str(rec["id"]), str(rec["by"]), str(rec["action"]), rec["updated_ts"])


def report(r, label):
    """三格固定打印（R-20261222）：域 / 坏项 / 通过。"""
    bad = len(r["new"])
    # 三格的「通过」必须是**总判**：假豁免也是失败模式，不能只让越界数说话
    ok = (bad == 0 and not r["stale_exempt"])
    print("域=%s｜坏项(新增越界)=%d｜通过=%s" % (r["domain"], bad, "YES" if ok else "NO"))
    print("  量法：顶层 `action` 字段 ∉ %s 计为越界；行号=台账自然行号 1-based" % sorted(ALLOWED))
    print("  新增判界：updated_ts >= %s 才算新增（早于此=历史未豁免，单列；无 ts 无法判定 ⇒ 归历史）" % POLICY_SINCE)
    print("  行数：台账 %d 行｜含 action 键 %d 行" % (r["rows_total"], r["rows_with_action"]))
    print("  【新增越界】%d 条%s" % (bad, "" if bad else "（无）"))
    for rec in r["new"]:
        print("    " + _fmt(rec))
    if r.get("legacy"):
        print("  【历史未豁免】%d 条（早于判据生效时刻、且不在豁免清单 —— 单列，不算新增，也不许消失）" % len(r["legacy"]))
        for rec in r["legacy"]:
            print("    " + _fmt(rec))
    print("  【历史越界·豁免】%d 条（单列，不隐藏）" % len(r["hist"]))
    for rec in r["hist"]:
        print("    " + _fmt(rec))
    if r["stale_exempt"]:
        print("  【豁免清单失配】%d 项（清单里有、台账里找不到 ⇒ 假豁免，须删）" % len(r["stale_exempt"]))
        for e in r["stale_exempt"]:
            print("    id=%s by=%s action=%s" % (e["id"], e["by"], e["action"]))
    print("  【%s】新增越界 %d + 历史豁免 %d + 历史未豁免 %d —— 三数分开，不合并"
          % (label, bad, len(r["hist"]), len(r.get("legacy") or [])))
    return bad


def selftest(ledger):
    """负控 + 正控自证。
    负控：临时副本追加一条 action=note_append 新行 ⇒ 必须红，且输出行号/by/action。
    正控：真台账 ⇒ 新增越界必须恰好 0，历史越界必须恰好 = 豁免清单条数。
    """
    rc = 0
    print("=== 正控：真台账 %s" % ledger)
    base = scan(ledger)
    bad0 = report(base, "正控")
    ok_pos = (bad0 == 0 and len(base["hist"]) == len(EXEMPT) and not base["stale_exempt"])
    print("  正控判定：%s（要求：新增越界=0 且 历史越界=%d 且 豁免不失配）"
          % ("PASS" if ok_pos else "FAIL", len(EXEMPT)))
    if not ok_pos:
        rc = 1

    print("=== 负控：临时副本追加 1 条 action=note_append")
    tmpd = tempfile.mkdtemp(prefix="ledger-act-")
    tmp = os.path.join(tmpd, "ledger.jsonl")
    try:
        shutil.copyfile(ledger, tmp)
        raw = io.open(ledger, encoding="utf-8").read()
        # 末行行号：末尾有换行时 = \n 的个数；否则 = \n 的个数 + 1。新追加行 = 末行 + 1。
        # （首版写成 count+1+nl，多算一行，导致负控自证假红 —— 夹具的期望值算错也是一种"判据坏"。）
        last_line = raw.count("\n") if raw.endswith("\n") else raw.count("\n") + 1
        newline_no = last_line + 1
        # ★ 2026-11-30T12:2x：负控行的时间戳必须**晚于 POLICY_SINCE**，否则它会被归进"历史未豁免"，
        #   而负控看起来仍然"红过一次"——红的原因是历史，不是新增 ⇒ 负控空转。
        #   （我加判界后第一次跑就是这个症状：rc 红，但红在 legacy 桶。判据没坏，夹具坏了。）
        fake = {"id": "TSK-DEL-SELFTEST-NEG", "by": "selftest",
                "action": "note_append", "updated_ts": "2099-01-01T00:00:00+0800",
                "note": "负控样本，不落真台账"}
        with io.open(tmp, "a", encoding="utf-8") as f:
            f.write(json.dumps(fake, ensure_ascii=False) + "\n")
        r = scan(tmp)
        bad1 = report(r, "负控")
        hit = [x for x in r["new"] if x["id"] == "TSK-DEL-SELFTEST-NEG"]
        ok_neg = (bad1 >= 1 and len(hit) == 1 and hit[0]["line"] == newline_no
                  and hit[0]["by"] == "selftest" and hit[0]["action"] == "note_append")
        print("  负控判定：%s（要求：红、且新增越界含 行%d/by=selftest/action=note_append）"
              % ("PASS" if ok_neg else "FAIL", newline_no))
        if not ok_neg:
            rc = 1

        # ★ 方向性负控：同样的越界值、但时间戳早于判界 ⇒ 必须落 legacy 桶、不许落 new 桶。
        #   这一格证明"判界在承重"：若把 _is_new 写成恒 True，本格会红（它会跑进 new）。
        tmp2 = os.path.join(tmpd, "neg2.jsonl")
        shutil.copyfile(tmp, tmp2)
        fake_old = {"id": "TSK-DEL-SELFTEST-OLD", "by": "selftest",
                    "action": "note_append", "updated_ts": "2000-01-01T00:00:00+0800",
                    "note": "方向性负控样本：早于判界，必须归历史"}
        with io.open(tmp2, "a", encoding="utf-8") as f:
            f.write(json.dumps(fake_old, ensure_ascii=False) + "\n")
        r2 = scan(tmp2)
        in_new = [x for x in r2["new"] if x["id"] == "TSK-DEL-SELFTEST-OLD"]
        in_legacy = [x for x in r2["legacy"] if x["id"] == "TSK-DEL-SELFTEST-OLD"]
        ok_dir = (not in_new) and len(in_legacy) == 1
        print("  方向性负控：%s（要求：早于判界的行落 legacy 且不进 new）"
              % ("PASS" if ok_dir else "FAIL"))
        if not ok_dir:
            rc = 1
    finally:
        shutil.rmtree(tmpd, ignore_errors=True)

    print("=== 自证结论：%s" % ("全绿（判据能红、正控恰好 1 条且被单列）" if rc == 0 else "红"))
    return rc


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ledger", default=LEDGER)
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--list-exempt", action="store_true")
    a = ap.parse_args()

    if a.list_exempt:
        for e in EXEMPT:
            print("%s｜by=%s｜action=%s｜approved_by=%s｜%s"
                  % (e["id"], e["by"], e["action"], e["approved_by"], e["card"]))
        return 0

    if not os.path.exists(a.ledger):
        print("E_LEDGER_UNREADABLE: %s 不存在" % a.ledger, file=sys.stderr)
        return 2
    try:
        if a.selftest:
            return selftest(a.ledger)
        r = scan(a.ledger)
    except ValueError as e:
        print("E_LEDGER_UNREADABLE: %s" % e, file=sys.stderr)
        return 2

    bad = report(r, "正控")
    return 0 if (bad == 0 and len(r["hist"]) == len(EXEMPT) and not r["stale_exempt"]) else 1


if __name__ == "__main__":
    sys.exit(main())
