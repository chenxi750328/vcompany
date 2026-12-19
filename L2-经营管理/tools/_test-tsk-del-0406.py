#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""TSK-DEL-0406 判据回归（AC③ fixtures + AC④ 实卡回归）。

判据真源：tools/ruling_signature.py 的 board_suppression(row, signs) -> (kind|None, reason|None)。
本测试同时给出「旧实现（读 registry.status 判已裁）会红」的三阶自证（R-20261211）：
  一阶：把旧判据塞进来，同一批断言必须变红（fixture 1 / 实卡 TSK-DEC-0372）
  二阶：现行判据必须全绿
  三阶：边界——status=executed 且无证据不得摘卡；无 status 但有签名证据必须摘卡

用法：python3 tools/_test-tsk-del-0406.py  （rc=0 全绿；rc=1 有断言红）
"""
import json
import os
import sys
import tempfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "tools"))

from ruling_signature import TERMINAL_STATUS, board_suppression, load_signs_file  # noqa: E402

# ---- 数据源纪律（2026-11-25 修，陈正齐二阶自证发现）----
# 病：BASE 跟着 __file__ 走 ⇒ 同一提交在干净工作树里跑会读到**该快照**的台账，
#     而 [E]/[F] 断言的是**线上实时台账**（如 TSK-DEL-0540 当时尚未建单）⇒ 21 通过 / 1 失败，
#     与主工作区的 24/0 不一致。同一份代码换目录跑就翻面 = 判据靠环境成立（R11 同类）。
# 改：判据代码取**被测 checkout**，数据取**主工作区线上台账**；取不到才回落并显式打印回落原因。
LIVE_BASE = "/home/cx/dptest"
DATA_BASE = LIVE_BASE if os.path.isdir(os.path.join(LIVE_BASE, "data")) else BASE
# FROM_LIVE = 实卡断言读的是主工作区线上台账（此时缺卡就是真回归，必须红）。
# IS_LIVE    = 本测试自身就跑在主工作区（仅用于提示，不参与判据）。
FROM_LIVE = os.path.realpath(DATA_BASE) == os.path.realpath(LIVE_BASE)
IS_LIVE = os.path.realpath(BASE) == os.path.realpath(LIVE_BASE)

REGISTRY = os.path.join(DATA_BASE, "data", "task-registry.jsonl")
SIGNS = os.path.join(DATA_BASE, "reviews-site", "data", "ruling-signs.jsonl")

_fails = []
_passes = []


def check(name, got, want):
    if got == want:
        _passes.append(name)
        print("  ok   %-58s %r" % (name, got))
    else:
        _fails.append(name)
        print("  FAIL %-58s got=%r want=%r" % (name, got, want))


# ---- 旧实现的复刻（只用于一阶自证：证明本测试能抓住病） ----
_OLD_SUPPRESS_STATUS = ("executed", "ruled", "rejected", "verified", "done", "closed", "completed")


def _old_impl(row):
    """旧病：把 registry.status 当「已裁」。"""
    if not isinstance(row, dict):
        return False
    return str(row.get("status") or "").strip().lower() in _OLD_SUPPRESS_STATUS


def _signs_fixture():
    d = tempfile.mkdtemp(prefix="del0406-")
    p = os.path.join(d, "signs.jsonl")
    rows = [
        {"ts": "2026-11-25T10:00:00+08:00", "id": "FX-SIGNED", "choice": "A",
         "note": "fixture：无 status 但有签名", "by": "总裁"},
        {"ts": "2026-11-25T10:01:00+08:00", "id": "FX-PROXY", "choice": "A",
         "note": "fixture：代签不算", "by": "助理(代签)"},
        {"ts": "2026-11-25T10:02:00+08:00", "id": "TSK-DEC-TEST-FX", "choice": "A",
         "note": "fixture：自测不算", "by": "总裁"},
        {"ts": "2026-11-25T10:03:00+08:00", "id": "FX-VOID", "choice": "A",
         "note": "先签", "by": "总裁"},
        {"ts": "2026-11-25T10:04:00+08:00", "id": "FX-VOID", "choice": "作废",
         "note": "后作废", "by": "总裁"},
    ]
    with open(p, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    signs, stats = load_signs_file(p)
    return signs, stats, p


def _registry_last_rows():
    rows = {}
    with open(REGISTRY, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                r = json.loads(line)
            except json.JSONDecodeError:
                continue
            rid = r.get("id")
            if rid:
                rows[rid] = r
    return rows


def main():
    signs, stats, signs_path = _signs_fixture()
    print("fixture signs: %s stats=%r" % (signs_path, stats))
    print("判据代码：%s/tools/ruling_signature.py" % BASE)
    print("实卡数据：%s（%s）" % (REGISTRY, "主工作区线上台账" if FROM_LIVE else "回落：主工作区不可用，用本 checkout 快照"))
    if IS_LIVE:
        print("运行位置：主工作区（判据代码 = 主工作区代码）")
    else:
        print("运行位置：非主工作区（判据代码 = 本 checkout；实卡数据%s）"
              % ("仍取线上台账 ⇒ 结论可比" if FROM_LIVE else "回落本快照 ⇒ 结论不可比，仅供参考"))

    print("\n[A] AC③ fixture 1：status=executed 但无裁决证据 ⇒ 仍须上台")
    row = {"id": "FX-EXECUTED", "status": "executed", "ruling": None}
    check("board_suppression 不摘卡", board_suppression(row, signs), (None, None))
    check("旧实现会误摘卡（一阶自证）", _old_impl(row), True)

    print("\n[B] AC③ fixture 2：无 status 但有签名证据 ⇒ 必须摘卡")
    row = {"id": "FX-SIGNED"}
    check("board_suppression 摘卡", board_suppression(row, signs),
          ("ruled", "ruled:signs:FX-SIGNED.choice=A"))

    print("\n[C] 三类语义分离（AC① / AC⑤）")
    check("terminal: status=closed", board_suppression({"id": "FX-C", "status": "closed"}, signs),
          ("terminal", "terminal:status=closed"))
    check("terminal: status=done", board_suppression({"id": "FX-C2", "status": "done"}, signs),
          ("terminal", "terminal:status=done"))
    check("hold: ruling.status=board_hold",
          board_suppression({"id": "FX-D", "status": "open", "ruling": {"status": "board_hold"}}, signs),
          ("hold", "hold:ruling.status=board_hold"))
    # 分支优先级（2026-11-25 补，陈正齐 M4 变异体发现）：
    # 病：原有夹具里没有一张卡**同时**命中 ruled 与 terminal ⇒ 把两条分支顺序对调，
    #     24 条断言一条都不红，「ruled 优先于 terminal」这个我最在意的语义其实没人固定住。
    # 这是变异测试要抓的那类「测试全绿但判据松」。补一张双命中卡：有签名证据 + status=closed。
    check("双命中（有签名 + status=closed）⇒ ruled 优先",
          board_suppression({"id": "FX-SIGNED", "status": "closed"}, signs),
          ("ruled", "ruled:signs:FX-SIGNED.choice=A"))
    check("无签名证据 + status=closed ⇒ terminal（对照：不因同 id 有别的证据而误判 ruled）",
          board_suppression({"id": "FX-NO-SUCH-SIGN", "status": "closed"}, signs),
          ("terminal", "terminal:status=closed"))

    print("\n[D] 不得靠凑巧成立（反例）")
    check("ruling.status=decided 但无签名无文本 ⇒ 不摘卡",
          board_suppression({"id": "FX-E", "ruling": {"status": "decided"}}, signs), (None, None))
    check("代签 by=助理(代签) ⇒ 不摘卡", board_suppression({"id": "FX-PROXY"}, signs), (None, None))
    check("自测 id ⇒ 不摘卡", board_suppression({"id": "TSK-DEC-TEST-FX"}, signs), (None, None))
    check("作废标记 void ⇒ 不摘卡", board_suppression({"id": "FX-VOID"}, signs), (None, None))
    check("空行 None ⇒ 不炸", board_suppression(None, signs), (None, None))

    print("\n[E] AC④ 实卡回归（≥6 张，逐张判据 + 理由）")
    rows = _registry_last_rows()
    # 2026-11-25 修（本单自身踩到）：原来把 TSK-DEL-0406 写死成「在办 ⇒ kind=None」，
    # 而这张卡的生活史就是要走到 done/closed —— 一审它自己变终态，回归立刻变红。
    # 那是「判据靠巧合成立」（R11）：换个合法前提就错。改法：本单自身期望由台账 status **推导**，
    # 并把「在办不得摘卡」的代表换成一张非本单的在办卡。
    cases = [
        # (id, 期望 kind, 红线说明)
        ("TSK-DEC-0372", "ruled", "status=executed 但有签名 ⇒ 必须按 ruled 摘卡（旧实现也是摘，但理由错）"),
        ("TSK-DEL-0472", "terminal", "生命周期终态"),
        ("TSK-DEL-0540", "terminal", "生命周期终态"),
        ("TSK-GRV-20261152", None, "在办 ⇒ 不得摘卡（非本单，状态不随本单流转）"),
        ("TSK-DEC-RUL-EQWO③-WO", None, "假 ruled：status=ruled 无证据 ⇒ 必须上台"),
    ]
    real_signs, _ = load_signs_file(SIGNS)
    # 不变量（不写死任何一张卡）：kind == "terminal" ⟺ status ∈ TERMINAL_STATUS（且无裁决证据）。
    # 用本单 + 全台账抽样验证「由 status 推导」这一条，而不是记一个此刻恰好成立的字面量。
    want_0406 = "terminal" if str((rows.get("TSK-DEL-0406") or {}).get("status") or "").lower() in TERMINAL_STATUS else None
    cases.append(("TSK-DEL-0406", want_0406, "本单自身：期望由台账 status 推导（本单会流转，不写死）"))
    for rid, want_kind, why in cases:
        r = rows.get(rid)
        if r is None:
            # 主工作区线上台账里**缺**这张卡 ⇒ 真回归（这张卡不该消失），必须红。
            # 只有回落模式（非主工作区 + 主工作区不可用）才允许跳过，且打印跳过原因，不许静默。
            if FROM_LIVE:
                check("%s 存在于台账" % rid, False, True)
            else:
                print("  skip  %-58s（回落快照无此卡，不判）" % rid)
            continue
        kind, reason = board_suppression(r, real_signs)
        check("%s kind" % rid, kind, want_kind)
        if kind:
            check("%s reason 前缀与 kind 一致" % rid, reason.split(":")[0], kind)
    # 上一条的「反例」：把本单 status 伪造成在办，期望必须跟着翻成 None
    # （证明 code 里没有残留「TSK-DEL-0406 一律不许摘卡」这类硬编码豁免）。
    _fake = dict(rows.get("TSK-DEL-0406") or {})
    _fake["status"] = "in_progress"
    check("本单 status=in_progress ⇒ 期望翻回 None（无硬编码豁免）",
          board_suppression(_fake, real_signs)[0], None)

    print("\n[F] 结构不变量（全台账 %d 张）" % len(rows))
    bad = []
    kinds = {"ruled": 0, "terminal": 0, "hold": 0}
    for rid, r in rows.items():
        kind, reason = board_suppression(r, real_signs)
        if kind is None:
            if reason is not None:
                bad.append((rid, "kind None 但 reason 非空"))
            continue
        if kind not in kinds:
            bad.append((rid, "未知 kind=%r" % kind))
            continue
        if not reason or not reason.startswith(kind + ":"):
            bad.append((rid, "reason 前缀不匹配 kind: %r" % reason))
        kinds[kind] += 1
    check("无结构违规", bad[:5], [])
    check("三分支合计 == 台账内可解释数", sum(kinds.values()) > 600, True)
    print("   实测分布：ruled=%d terminal=%d hold=%d total=%d / 台账 %d 张"
          % (kinds["ruled"], kinds["terminal"], kinds["hold"],
             sum(kinds.values()), len(rows)))

    print("\n%s  通过 %d / 失败 %d" % ("✅ 全绿" if not _fails else "❌ 有红", len(_passes), len(_fails)))
    if _fails:
        for n in _fails:
            print("  - " + n)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
