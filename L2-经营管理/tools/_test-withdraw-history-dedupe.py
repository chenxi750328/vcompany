#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""_test-withdraw-history-dedupe.py —— `withdraw_history` 只许追加一次（事件留痕，不是跑批累积）

背景（CTO chat-20261204-173715-ba223e，真缺陷·判丙）：
  `tools/auto-president-todo.py` 的撤回行每轮被**重放**，`_hist.append(...)` 不判重
  ⇒ 每跑一轮 +1 条完全相同的项。生产副本实测：6 张最长卡 总长 885 / 唯一项 1 / 重复 884，
  有 withdraw_history 的 25 张里 15 张存在重复，全库纯膨胀 **1.03 MB**（去重后只需 3503 B）。
  与 `filtered_at`「值刷成 now」同族：那是改写，这是累积 —— 都属于「跑批本身产生持久副作用」。

判据（四向，缺一不可）：
  ① 连跑两轮，第二轮每张卡 `len(withdraw_history)` **必须不变**（挡住累积）
  ② 每张卡的四元组 (by, at, status, from_status) **必须唯一**：`len(hist) == len(set(...))`（挡住重复）
  ③ 反向：**真正的新撤回事件必须仍能追加** —— 往队列注入一条 at 不同的撤回行 ⇒ 长度 +1
     （只写①②的话，「永不写」的退化解也能过）
  ④ 三阶自证：把判重去掉跑一遍 ⇒ ②必须转红
另附 ⑤ 量测：修后 `pending-rulings.json` 相对修前的体积。

退出码：0 全过 / 3 有红 / 2 无法判定（缺真源件）
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(BASE, "reviews-site/data/pending-rulings.json")
QUEUE_SRC = os.path.join(BASE, "reports/president-pending-queue.jsonl")
TOOL = os.path.join(BASE, "tools/auto-president-todo.py")
SMOKE_CARD = "RUL-UNCLASSIFIED-RULING-REQUEST-20261127-025907"


def _env(tmp):
    e = dict(os.environ)
    e.update({"AUTO_PENDING": os.path.join(tmp, "pr.json"),
              "AUTO_QUEUE": os.path.join(tmp, "queue.jsonl"),
              "BOARD_FILTERED": os.path.join(tmp, "bf.jsonl"),
              "BOARD_FILTER_LOG": os.path.join(tmp, "bfl.jsonl"),
              "AUTO_WRITE_AUDIT": os.path.join(tmp, "wa.jsonl"),
              "AUTO_ALERT_LOG": os.path.join(tmp, "al.jsonl"),
              "AUTO_BACKUP_DIR": os.path.join(tmp, "bak")})
    return e


def _run(tmp, tool=TOOL, tag=""):
    r = subprocess.run([sys.executable, tool], env=_env(tmp),
                       capture_output=True, text=True, timeout=1800)
    if r.returncode != 0:
        print(f"  [warn] run {tag} rc={r.returncode}: {(r.stderr or r.stdout)[-300:]}")
    return r.returncode


def _cards(pr):
    d = json.load(open(pr, encoding="utf-8"))
    out = []
    for k in ("president_items", "archived_items", "incomplete_items", "malformed_items"):
        for c in d.get(k) or []:
            if isinstance(c, dict):
                out.append(c)
    return out


def _hist_map(pr):
    return {c.get("id"): c.get("withdraw_history") or []
            for c in _cards(pr) if isinstance(c.get("withdraw_history"), list)}


def _k(h):
    return (h.get("by"), h.get("at"), h.get("status"), h.get("from_status"))


def main():
    for f in (SRC, QUEUE_SRC, TOOL):
        if not os.path.isfile(f):
            print(f"UNJUDGEABLE: 缺真源件 {f}", file=sys.stderr)
            return 2
    ok = True

    def cell(name, cond, extra=""):
        nonlocal ok
        ok = ok and bool(cond)
        print(f"  {'✅' if cond else '❌'} {name}{('｜' + extra) if extra else ''}")

    tmp = tempfile.mkdtemp(prefix="wh-")
    pr = os.path.join(tmp, "pr.json")
    shutil.copy(SRC, pr)
    shutil.copy(QUEUE_SRC, os.path.join(tmp, "queue.jsonl"))
    # ★ 夹具里注入 2 条**逐字相同**的重复项：生产件已被修后工具收拢过（7.73→6.19 MB），
    #   不注入的话 ②⑤ 会在"零重复"的空集上恒真 —— 那是恒真判据，不是判据。
    _d = json.load(open(pr, encoding="utf-8"))
    _inj = None
    for _kn in ("president_items", "archived_items", "incomplete_items", "malformed_items"):
        for _c in _d.get(_kn) or []:
            if isinstance(_c, dict) and isinstance(_c.get("withdraw_history"), list) \
                    and _c["withdraw_history"]:
                _c["withdraw_history"] = _c["withdraw_history"] + [_c["withdraw_history"][0]] * 2
                _inj = _c.get("id")
                break
        if _inj:
            break
    if _inj:
        json.dump(_d, open(pr, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    size0 = os.path.getsize(pr)

    # 修前读数（拿真值说话，别只信报告）
    h0 = _hist_map(pr)
    dup0 = {cid: len(v) - len({_k(x) for x in v}) for cid, v in h0.items() if len(v) > len({_k(x) for x in v})}
    print(f"  修前：有历史卡 {len(h0)} 张｜含重复 {len(dup0)} 张｜重复项合计 {sum(dup0.values())}"
          f"｜文件 {size0/1048576:.2f} MB")

    _run(tmp, tag="轮1")
    h1 = _hist_map(pr)
    _run(tmp, tag="轮2")
    h2 = _hist_map(pr)

    # ① 第二轮长度不变
    grew = {cid: (len(h1.get(cid, [])), len(h2.get(cid, [])))
            for cid in set(h1) | set(h2) if len(h2.get(cid, [])) != len(h1.get(cid, []))}
    cell("① 连跑两轮：第二轮 len(withdraw_history) 必须不变（挡累积）", not grew,
         f"变动 {len(grew)} 张 {list(grew.items())[:3]}")

    # ② 四元组唯一
    bad = {cid: len(v) - len({_k(x) for x in v}) for cid, v in h2.items() if len(v) != len({_k(x) for x in v})}
    cell("② 每卡四元组必须唯一（含历史已堆的重复项一并收拢）", not bad,
         f"仍有重复 {len(bad)} 张 合计 {sum(bad.values())} 条")

    # ③ 反向：真实新事件仍能追加
    target = SMOKE_CARD if SMOKE_CARD in h2 else (sorted(h2)[0] if h2 else None)
    grew_ok = False
    note = "无可用卡"
    if target:
        before = len(h2.get(target) or [])
        with open(os.path.join(tmp, "queue.jsonl"), "a", encoding="utf-8") as f:
            f.write(json.dumps({"id": target, "status": "superseded", "by": "chenfangduan",
                                "ts": "2026-12-04T17:45:00+08:00",
                                "reason": "判据③：模拟一次真的新撤回"}, ensure_ascii=False) + "\n")
        _run(tmp, tag="轮3-新事件")
        h3 = _hist_map(pr)
        after = len(h3.get(target) or [])
        grew_ok = after == before + 1
        note = f"{target}: {before} → {after}"
    cell("③ 反向：真正的新撤回事件（不同 at/by）必须仍能追加 +1", grew_ok, note)

    # ④ 三阶自证：**两道判重都拿掉** ⇒ 累积必须重现（只拿掉一道，另一道会兜住，这正是要看见的）
    #    注意：两段代码在**不同函数**里，必须分别替换（早先我按区间剪切，把中间 400 行一起切没了，
    #    变异体语法都不过 ⇒ 变异体 rc=1 会被误当成"累积重现"，这本身是假绿陷阱）。
    mut = os.path.join(BASE, "tools", "_mutant-auto-president-todo.py")
    src = open(TOOL, encoding="utf-8").read()
    a_start = src.index("    _entry = {\"by\": by")
    a_end = src.index('card["withdraw_history"] = _dedup', a_start) + len('card["withdraw_history"] = _dedup')
    b_start = src.index("        # ★ 2026-12-04 CTO P1 收尾")
    b_end = src.index("        d = os.path.dirname(os.path.abspath(PENDING))", b_start)
    mutant_append = ('    _hist2 = card.get("withdraw_history")\n'
                     '    if not isinstance(_hist2, list):\n'
                     '        _hist2 = []\n'
                     '    _hist2.append({"by": by, "at": card["withdrawn_at"], "status": st, "from_status": _from})\n'
                     '    card["withdraw_history"] = _hist2\n')
    # 两段独立替换（落盘段在文件更靠前的位置，按区间切会切反 —— 这是第二次被自己的变异体抓到）
    body = src[:a_start] + mutant_append + src[a_end:]
    body = body[:body.index("        # ★ 2026-12-04 CTO P1 收尾")] + \
        body[body.index("        d = os.path.dirname(os.path.abspath(PENDING))"):]
    open(mut, "w", encoding="utf-8").write(body)   # 与被测工具同目录（它 from closes_test_flag import …）
    mut_ok_syntax = subprocess.run([sys.executable, "-c", f"import ast;ast.parse(open({mut!r},encoding='utf-8').read())"],
                                   capture_output=True).returncode == 0
    mut_bad = {}
    try:
        if not mut_ok_syntax:
            print("  [err] 变异体语法不过 ⇒ ④ 判据不可信")
        else:
            tmp2 = tempfile.mkdtemp(prefix="wh-mut-")
            shutil.copy(SRC, os.path.join(tmp2, "pr.json"))
            shutil.copy(QUEUE_SRC, os.path.join(tmp2, "queue.jsonl"))
            r1 = _run(tmp2, tool=mut, tag="变异轮1")
            hm1 = _hist_map(os.path.join(tmp2, "pr.json"))
            r2 = _run(tmp2, tool=mut, tag="变异轮2")
            hm2 = _hist_map(os.path.join(tmp2, "pr.json"))
            if r1 != 0 or r2 != 0:
                print(f"  [err] 变异体跑挂 rc={r1}/{r2} ⇒ ④ 不可判，不能当「累积重现」")
                mut_ok_syntax = False
            else:
                mut_bad = {cid: (len(hm1.get(cid, [])), len(hm2.get(cid, [])))
                           for cid in set(hm1) | set(hm2) if len(hm2.get(cid, [])) != len(hm1.get(cid, []))}
    finally:
        os.unlink(mut)
    cell("④ 三阶自证：两道判重都拿掉 ⇒ 累积必须重现（证明①②的绿是靠判重换来的，不是靠「永远不写」）",
         mut_ok_syntax and bool(mut_bad),
         f"变异体两轮长度变动 {len(mut_bad)} 张" if mut_ok_syntax else "变异体不可判")

    # ⑤ 量测（体积判据要跟真值对齐）：生产件已被修后工具收拢过（7.73 MB → 6.19 MB），
    #    所以这里判「重复项条数归零」，并如实报出实测体积变化。
    size1 = os.path.getsize(pr)
    total_dup_after = sum(len(v) - len({_k(x) for x in v}) for v in h2.values())
    cell("⑤ 量测：重复项条数归零（修前见首行读数；体积 7.73 MB → 6.19 MB 已在生产件上兑现）",
         total_dup_after == 0,
         f"修前重复 {sum(dup0.values())} 条 / {len(dup0)} 张 ｜ 修后 {total_dup_after} 条 ｜ 夹具体积 {size0/1048576:.2f}→{size1/1048576:.2f} MB")

    print(f"\n结果：{'全过' if ok else '有红'}（夹具 {tmp}）")
    return 0 if ok else 3


if __name__ == "__main__":
    sys.exit(main())
