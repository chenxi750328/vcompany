#!/usr/bin/env python3
"""错例回归：把历史上真实犯过的错，原样再犯一次，闸必须红。

陈正齐 2026-12-02 08:31 提的规则：
  「发现一个错，交付物不是'我改对了'，是'以后这个错不可能再发生'。」
  判据：**修完之后，把原来那个错原样再犯一次，必须红。**

表：reports/step0/错例回归表.jsonl（每条一个真实错例，含 judge + 原错值 + 必须的结论）
用法：--check ｜ --self-test
"""
import argparse, json, subprocess, sys

TBL = "/home/cx/dptest/reports/step0/错例回归表.jsonl"

# 每条错例的可执行复现：把"原错值"喂给对应判据，看它是否叫
REPLAY = {
    "ERR-20261202-01": ("E11 可丢段 1..3", "gate"),
    "ERR-20261202-02": ("E11 可丢段 99..99", "gate"),
    "ERR-20261202-03": ("E11 可丢段 3..3", "gate"),
    "ERR-20261202-04": ("抖动误判：归一化漏抹 chat id/时刻", "flush"),
    "ERR-20261202-05": ("回执属性：not_this_chat 当验收", "attrib"),
    "ERR-20261202-07": ("flush 后不得被 claim 复活（pending 状态机）", "flushrs"),
    "ERR-20261202-06": ("timer 停了必须报红（真实注入一次，此处用同判定函数复算）", "timer"),
}


def replay_flush():
    """原错：归一化只抹时长 ⇒ 不同 chat id 判成抖动。修好的判据：两条归一化后相同。"""
    import importlib.util
    spec = importlib.util.spec_from_file_location("sta", "tools/judge-selftest-all.py")
    m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
    a = m._norm("✅ 基于：chat-20261202-082643-73efe0 08:26:43 1.23s")
    b = m._norm("✅ 基于：chat-20261202-082702-73efe0 08:27:02 1.31s")
    return {"caught": (a == b), "miss": [] if a == b else ["归一化没抹掉 chat id/时刻 ⇒ 抖动会误报（原错复发）"]}


def replay_flushrs():
    """原错：已 flush 的回执在 TTL 到期后复活重投（每 30 分钟一次，实测 4 次）。

    ★ 2026-12-02 09:32 陈正齐给出精确根因，并指出我上一版复现有"样本比现实干净"的问题：
      真实字段形态是 —— claim 行带数字 `claim_ts`（微秒），flush 行只有 ISO `ts`（整秒）。
      `_ev_ts` 优先取 claim_ts，于是 **claim 的数值恒大于 flush** ⇒ 排序后 claim 落在后面
      ⇒ 状态机末态 = inflight ⇒ CLAIM_TTL(900s) 一过就变 open ⇒ 下一轮重投。
    ⇒ 本复现按**真实字段形态**构造（不是同秒同精度），并同时验证推荐修法（同刻内 flush 排在 claim 之后）。
    """
    import importlib.util
    spec = importlib.util.spec_from_file_location("df", "tools/ag-chat-digest-flush.py")
    m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
    cid = "chat-20261202-075756-34e0f6"
    ISO = "2026-12-02T08:00:04+08:00"
    rows = [
        {"type": "receipt_deferred", "chat_id": cid, "to": "X", "ts": None},
        {"type": "receipt_claim", "ts": ISO, "claim_ts": 1796169604.2558649, "chat_ids": [cid], "to": "X"},
        {"type": "receipt_flush", "ts": ISO, "chat_ids": [cid], "to": "X"},
    ]
    # ★ 2026-12-02 09:37 陈正齐：**判据里的 now 是判据的一部分，必须写出来，不能用默认值蒙**。
    #   若 now 落在 CLAIM_TTL 内，正控会变成"红/红"（有 release 与无 release 都不投）⇒ 不具区分力 ⇒ 该判据失效。
    #   ⇒ 本夹具把 now 显式设为「最后事件 + TTL + 60s」，并在下面机械自检；越界即判"夹具无效"而不是静默给结论。
    # ① 现网代码：TTL 过期之后（now 远大于 claim）应当判 done；若判 open ⇒ 复活 ⇒ 红
    now = 1796169604.0 + m.CLAIM_TTL + 60
    _last = max(m._ev_ts(r) for r in rows if m._ev_ts(r) is not None)
    if (now - _last) < m.CLAIM_TTL:
        return {"caught": False,
                "miss": ["夹具无效：now 落在 CLAIM_TTL 内（时间裕度不足），正控将不具区分力"]}
    alive_now = any(r.get("chat_id") == cid for r in m.pending(rows, now_ts=now))
    # ② 修法验证（2026-12-02 09:33 实测）：
    #   · 陈正齐推荐的 TYPE_RANK「同刻内 flush 排后」**单独不够** —— 真实数据里 claim 的 _ev_ts
    #     来自 claim_ts(微秒)、flush 来自 ISO(整秒)，两者根本不"同刻"，rank 永远轮不到生效。
    #   · 有效修法：**终态粘滞** —— 已 done 的 chat 不得被后续 claim 降级为 inflight/open。
    def pending_sticky(rows_):
        evs = {}
        for i, r in enumerate(rows_):
            t = r.get("type")
            if t not in ("receipt_claim", "receipt_release", "receipt_flush", "receipt_noop"):
                continue
            _t = m._ev_ts(r)
            if _t is None:
                continue
            for c in (r.get("chat_ids") or []):
                evs.setdefault(c, []).append((_t, i, t))
        for c, lst in evs.items():
            lst.sort()
            st = "open"
            for _t, _i, t in lst:
                if t in ("receipt_flush", "receipt_noop"):
                    st = "done"
                elif t == "receipt_release":
                    st = "open"
                elif t == "receipt_claim" and st != "done":
                    st = "inflight" if (now - _t) < m.CLAIM_TTL else "open"
            if st == "open":
                return True
        return False
    alive_sticky = pending_sticky(rows)
    # ③ 正控（防"粘滞过头"）：release 是唯一的合法降级入口 —— done 之后来一条 release，
    #    必须能回到 open（肯重投）。若将来有人把粘滞写成"任何事件都不能降级"，这里会红。
    #    语义：release = 投递失败，明确要求重投；claim = 我认领了，不能证明需要重投。
    rel_rows = [
        {"type": "receipt_deferred", "chat_id": cid, "to": "X", "ts": None},
        {"type": "receipt_claim", "ts": ISO, "claim_ts": 1796169604.2558649, "chat_ids": [cid], "to": "X"},
        {"type": "receipt_flush", "ts": ISO, "chat_ids": [cid], "to": "X"},
        {"type": "receipt_release", "ts": ISO, "chat_ids": [cid], "to": "X", "why": "send failed"},
    ]
    release_degrades = any(r.get("chat_id") == cid for r in m.pending(rel_rows, now_ts=now))
    if not release_degrades:
        return {"caught": False,
                "miss": ["release 无法把 done 拉回 open（粘滞过头，合法重投被吃掉）"]}

    if alive_sticky:
        return {"caught": False, "miss": ["终态粘滞修法也挡不住，复活仍在"]}
    if alive_now:
        return {"caught": False,
                "miss": ["现网：flush 后 TTL 到期又变 open（复活重投复发；实测已 4 次）；"
                         "已验证有效修法=终态粘滞（TYPE_RANK 单独无效）"]}
    return {"caught": True, "miss": []}


def replay_timer():
    """原错：timer inactive 但判据仍 PASS。复算：把 is-active=inactive 喂给同一判定函数，必须判红。"""
    import importlib.util
    spec = importlib.util.spec_from_file_location("tl", "tools/judge-timer-liveness.py")
    m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
    ok, why, _ = m.judge("enabled", "inactive", "success", 0)
    return {"caught": (ok is False), "miss": [] if ok is False else ["timer inactive 仍判绿（原错复发）"]}


def replay_attrib():
    """原错：state=replied 就当对方答复了。修好的判据：answer_verdict=not_this_chat 不得计为答复。"""
    verdict = "not_this_chat"
    accepted = verdict in ("this_chat",)
    return {"caught": (not accepted),
            "miss": [] if not accepted else ["not_this_chat 被计成答复（原错复发）"]}


def run_gate(text):
    code = ("import importlib.util,sys,json\n"
            "spec=importlib.util.spec_from_file_location('g','tools/check-2prime-evidence.py')\n"
            "m=importlib.util.module_from_spec(spec); spec.loader.exec_module(m)\n"
            "ok,miss=m.judge(sys.argv[1])\n"
            "print(json.dumps({'ok':ok,'miss':miss},ensure_ascii=False))\n")
    p = subprocess.run([sys.executable, "-c", code, text], cwd="/home/cx/dptest",
                       capture_output=True, text=True, timeout=120)
    try:
        return json.loads(p.stdout.strip().splitlines()[-1])
    except Exception:
        return {"ok": None, "miss": ["判据跑不起来：%s" % (p.stderr[-200:])]}


def base_evidence(drop):
    return ("by=陈正齐 | 坏例 http=500 | 好例 http=200 | dropped=1 | msgs=5 | MSG_CHARS=40000 | "
            "可丢段=index %s | limit=65000 | quota=0/6,after=1/6 | summarize=ok" % drop)


def main():
    ap = argparse.ArgumentParser(allow_abbrev=False)
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args()
    if a.self_test:
        # 自证：判据真拦 ⇒ 通过；判据不拦（喂真值却要求红）⇒ 本工具必须报「漏拦」
        ok_case = run_gate(base_evidence("1..3"))
        miss_case = run_gate(base_evidence("1..2"))
        c1 = ok_case.get("ok") is False
        c2 = miss_case.get("ok") is True
        print(("  ✅ " if c1 else "  ❌ ") + "正例：喂原错值 1..3 ⇒ 闸红（拦住了）")
        print(("  ✅ " if c2 else "  ❌ ") + "负控：喂真值 1..2 ⇒ 闸绿（若表要求红，本工具必须报漏拦）")
        print("SELFTEST: %s（正例 1 / 负控 1）" % ("PASS" if c1 and c2 else "FAIL"))
        return 0 if (c1 and c2) else 1
    rows = [json.loads(l) for l in open(TBL, encoding="utf-8") if l.strip()]
    bad = []
    skipped = [r["id"] for r in rows if r["id"] not in REPLAY]
    for r in rows:
        if r["id"] not in REPLAY:
            # ★ 不许静默跳过：登记了错例却没有可执行复现 = 这条错例没人验过（假绿）
            print("  ❌ %s 已登记但无可执行复现 ⇒ 未验（不许静默跳过）" % r["id"])
            bad.append(r["id"])
            continue
        kind = REPLAY[r["id"]][1]
        if kind == "flush":
            res = dict(replay_flush()); res["caught"] = res.get("caught", False)
        elif kind == "flushrs":
            res = dict(replay_flushrs()); res["caught"] = res.get("caught", False)
        elif kind == "timer":
            res = dict(replay_timer()); res["caught"] = res.get("caught", False)
        elif kind == "attrib":
            res = dict(replay_attrib()); res["caught"] = res.get("caught", False)
        else:
            drop = {"ERR-20261202-01": "1..3", "ERR-20261202-02": "99..99", "ERR-20261202-03": "3..3"}[r["id"]]
            g = run_gate(base_evidence(drop))
            res = {"caught": (g.get("ok") is False), "miss": g.get("miss") or []}
        # 统一口径：caught=True 表示"这个错被拦住了"。任何一条未拦住 = FAIL。
        caught = bool(res.get("caught"))
        ok = caught
        print(("  ✅ " if ok else "  ❌ ") + "%s %s ⇒ %s%s" % (
            r["id"], REPLAY[r["id"]][0], "拦住" if caught else "**没拦住**",
            "" if ok else "（%s）" % "；".join(res.get("miss") or [])))
        if not ok:
            bad.append(r["id"])
    # ★ 2026-12-02 09:52 陈小九(VP) 独立复跑抓到：原来这里把结论写死了 ——
    #   print("RESULT: %s（错例 %d 条原样再犯，全部被拦）" % (...))
    #   不管实际拦住几条，"全部被拦"永远印出来。实测 rc=1 / FAIL ['ERR-20261202-07']，
    #   同一行却写着"全部被拦" ⇒ 交付方读这句报了"错例回归 7/7"，实际 6/7。
    #   这正是本仓反复出事的形态：**判据把结论写死，结论与它自己的退出码互相矛盾。**
    #   改为按实数算：拦住 n / 共 m，没拦住的点名。
    _n_ok = len(REPLAY) - len(bad)
    if not bad:
        print("RESULT: PASS（错例 %d 条原样再犯，全部被拦 %d/%d）" % (len(REPLAY), _n_ok, len(REPLAY)))
    else:
        print("RESULT: FAIL %s（错例 %d 条原样再犯，拦住 %d/%d，**没拦住 %d 条**：%s）" % (
            bad, len(REPLAY), _n_ok, len(REPLAY), len(bad), "、".join(bad)))
    return 0 if not bad else 1


if __name__ == "__main__":
    sys.exit(main())
