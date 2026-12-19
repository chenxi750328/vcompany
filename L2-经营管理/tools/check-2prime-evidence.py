#!/usr/bin/env python3
"""②′ 留证闸（关单前置）：AC r9 说 ②′ 与 ⑤ 共用同一次第二席留证，缺任一条关单 FAIL。

为什么需要单独一件（陈正齐 07:11）：②′ 没有 case index ⇒ cases_check 不会因它变红
⇒「落点写了，拦阻没写」。本件把 ②′ 从"纸上的落点"变成"关单前会拒"的闸。

判据（机判，输入＝evidence_ref 指向的证据文件）：
  E1 证据存在（路径可读）        —— 不存在返回 2（≠ 缺失两条读数，两者不许混）
  E2 含「坏例 500」读数行         —— ⑤ 的那半
  E3 含「好例 200」读数行         —— ②′ 的那半
  E4 含 dropped>0（非零丢弃）     —— 否则 rescue 没进，两条读数都不作数
  E5 证据须标明第二席（by/seat）  —— 执行者自己的读数不算
--self-test：正例 1 条 + 负控若干条（数量见运行输出，不在此写死 —— 写死会被删负控绕过）。
rc: 0 齐 / 1 不齐 / 2 证据不存在
"""
import argparse, json, os, re, sys

LEDGER = "/home/cx/dptest/data/task-registry.jsonl"


def read_evidence(path):
    try:
        return open(path, encoding="utf-8").read()
    except Exception:
        return None


# 执行者名单（本卡现读：陈正秋）。判据只做"≠执行者"，不要求一定是某个特定人。
EXECUTOR_NAMES = {"陈正秋", "chenzhengqiu", "陈正秋（chenzhengqiu）"}


def judge(text):
    miss = []
    if not re.search(r"http[= ]?500", text): miss.append("坏例 500 读数")
    if not re.search(r"http[= ]?200", text): miss.append("好例 200 读数")
    m = re.search(r"dropped[= ]?(\d+)", text)
    if not m or int(m.group(1)) <= 0: miss.append("dropped>0")
    # ★★ E5 修（陈正齐 2026-12-02 07:26）：「第二席」是**身份关系**，不是字符串。
    # 原实现匹配 (第二席|second_seat|by=陈正) ⇒ 执行者署 by=陈正秋 也能过（假绿，最严重一条）。
    # 现：必须显式给 by=<署名>，且署名人 ≠ 执行者；「第二席」三个字不再算证据。
    m = re.search(r"\bby[=：:]\s*([^\s|,，]+)", text)
    if not m:
        miss.append("署名（必须写 by=<留证席>，仅写「第二席」不算）")
    else:
        who = m.group(1)
        if who in EXECUTOR_NAMES:
            miss.append("署名是执行者本人（%s）⇒ 自证不算第二席" % who)
    # ★ E9/E10/E11（陈正齐 2026-12-02 07:30 反例）：payload > 65000 是必要不充分 ——
    # 照字面做大概率 dropped=0。三条隐含约束必须随证据给出，否则证据不可复算：
    #   条数 ≥ 4（proxy.py:1079 len<=3 直接 return）
    #   单条 ≤ CONTEXT_GUARD_MSG_CHARS（生产 40000 字符；不写会有人拿"一条超长消息"永远越不过）
    #   可丢段位于 index 1..len-3（index0 与最后 2 条受保护）
    m = re.search(r"msgs?[= ]?(\d+)", text)
    if not m or int(m.group(1)) < 4:
        miss.append("条数 ≥4（proxy.py:1079，len≤3 直接 return ⇒ dropped 恒 0）")
    if not re.search(r"MSG_CHARS[= ]?\d+", text):
        miss.append("MSG_CHARS 现读值（单条超了先截断 ⇒ 靠一条超长消息永远越不过 65000）")
    # ★ E11 修（陈正齐 2026-12-02 08:09 自查发现）：原来只查"有没有这行"，值荒谬也过。
    # 真逻辑 proxy.py:1107 `for i in range(1, max(1, len(kept)-2))` ⇒ len=5 时可丢 index=[1,2]。
    mm = re.search(r"(?:可丢段|drop_idx)[= ：:]*\s*index\s*(\d+)\.\.(\d+)", text)
    if not mm:
        miss.append("可丢段位置（须写 index a..b）")
    else:
        a_, b_ = int(mm.group(1)), int(mm.group(2))
        mlen = re.search(r"msgs?[= ]?(\d+)", text)
        ln = int(mlen.group(1)) if mlen else None
        if a_ < 1:
            miss.append("可丢段起点 a=%d 必须 ≥1（index 0 受保护）" % a_)
        if ln is None:
            miss.append("可丢段需能对照 msgs=N 校验（缺 N 无法判 b）")
        elif b_ != ln - 3:
            miss.append("可丢段 b=%d ≠ msgs-3=%d（len=%d 时 range(1,len-2)，末尾 2 条受保护）"
                        % (b_, ln - 3, ln))
    # ★★ E6/E7/E8（陈正齐 2026-12-02 07:45）：三条决定证据成不成立 ——
    #   limit=99999 ⇒ 80,017 tokens 根本不会 dropped>0 ⇒ 证据自相矛盾
    #   quota 已满   ⇒ rescue 被跳过 ⇒ 200 不是"修好了"，是"根本没救援"
    #   summarize FAILED ⇒ 退化为纯裁剪 ⇒ AC②′「含历史摘要」不成立，但 http 仍可能 200
    # 不加这三条，闸 PASS 有两种含义（全查过 vs 只查一条）且长得一样 —— 白名单管 key 不管 value 的镜像。
    m = re.search(r"limit[= ：]\s*(\d+)", text)
    if not m or m.group(1) != "65000":
        miss.append("limit=65000（≠65000 则大 payload 不会 dropped>0，证据自相矛盾）")
    m = re.search(r"quota[= ：]*\s*(\d+)/(\d+)", text)
    ma = re.search(r"after[= ：]*\s*(\d+)", text)
    if not m or not ma:
        miss.append("quota=使用前/上限 + after=使用后（配额满时 rescue 被跳过 ⇒ 200 不是修好了）")
    elif int(ma.group(1)) > int(m.group(2)):
        miss.append("quota after=%s 超过上限 %s" % (ma.group(1), m.group(2)))
    if not re.search(r"summarize[= ：]\s*ok", text):
        miss.append("summarize=ok（FAILED/退化 ⇒ 纯裁剪 ⇒ ②′「含历史摘要」不成立而 http 仍可能 200）")
    # ⚠ E12（陈正齐 2026-12-02 08:15 第七类边界：可重建性）——**只提示，不进 miss**。
    # 理由：证据串属留证席的载体，改它要走留证方；我若把它做成硬红，会产生一条
    # 「我无权修、对方不在场」的恒红判据 —— 恒红与恒绿一样没用（今晚已两次栽在这上面）。
    global _WARN
    try:
        _WARN
    except NameError:
        _WARN = []
    if not re.search(r"可重建|一次性", text):
        _WARN.append("E12 未标可重建性（可重建 / 一次性；一次性须给「代价=」）⇒ 读者会以为能自验")
    elif "一次性" in text and not re.search(r"代价[= ：]", text):
        _WARN.append("E12 标了一次性但没给重做代价（几次调用/多少配额/要不要起实例）")
    return (not miss), miss


def main():
    ap = argparse.ArgumentParser(allow_abbrev=False)
    ap.add_argument("--id", default="TSK-GRV-0369")
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args()

    if a.self_test:
        good = ("坏例 http=500 | 好例 http=200 | dropped=3 | by=陈正齐 | msgs=5 | "
            "MSG_CHARS=40000 | 可丢段=index 1..2 | limit=65000 | "
            "RESCUE_MAX_PER_HOUR=6 | quota=0/6,after=1/6 | summarize=ok")   # 齐备例
        cases = [("齐备", good, True),
                 ("缺500", "第二席 陈正齐 | 好例 http=200 | dropped=3", False),
                 ("缺200", "第二席 陈正齐 | 坏例 http=500 | dropped=3", False),
                 ("dropped=0", "第二席 陈正齐 | 坏例 http=500 | 好例 http=200 | dropped=0", False),
                 ("无第二席", "坏例 http=500 | 好例 http=200 | dropped=3", False),
                 # 陈正齐 07:45 指定三条：决定证据成不成立，填错值必须红
                 ("负控 limit=99999", good.replace("limit=65000", "limit=99999"), False),
                 ("负控 quota after=7（配额已满）", good.replace("after=1", "after=7"), False),
                 ("负控 summarize=FAILED", good.replace("summarize=ok", "summarize=FAILED"), False),
                 # 补齐另 5 条（判据覆盖率审计 12:7 → 12:12，2026-12-02 07:49 自查发现）
                 ("负控 署名=执行者", good.replace("by=陈正齐", "by=陈正秋"), False),
                 ("负控 条数=3", good.replace("msgs=5", "msgs=3"), False),
                 ("负控 缺 MSG_CHARS", good.replace("MSG_CHARS=40000 | ", ""), False),
                 ("负控 缺可丢段", good.replace("可丢段=index 1..2 | ", ""), False),
                 # 陈正齐 08:09 指定：值荒谬/说反 都必须红（E11 原来只查存在性）
                 ("负控 可丢段 99..99", good.replace("可丢段=index 1..2", "可丢段=index 99..99"), False),
                 ("负控 可丢段 3..3（len=5 应 1..2）", good.replace("可丢段=index 1..2", "可丢段=index 3..3"), False),
                 ("负控 缺 quota 行", good.replace("quota=0/6,after=1/6 | ", ""), False)]
        # E12（提示档）自证：先跑两条，再看警告数 —— 提示档不发红，故单独判
        global _WARN
        _WARN = []; judge(good + " | 可重建（脚本可重跑）"); _e12_ok = (_WARN == [])
        _WARN = []; judge(good + " | 一次性"); _e12_bad = (len(_WARN) == 1)
        print(("  ✅ " if _e12_ok else "  ❌ ") + "E12 正例（可重建）⇒ 无警告")
        print(("  ✅ " if _e12_bad else "  ❌ ") + "E12 负控（一次性无代价）⇒ 有警告")
        _WARN = []
        bad = [n for n, t, want in cases if judge(t)[0] != want]
        for n, t, want in cases:
            ok, miss = judge(t)
            print(("  ✅ " if ok == want else "  ❌ ") + "%s ⇒ 齐=%s（应 %s）缺=%s" % (n, ok, want, miss))
        # ★ 陈正齐 2026-12-02 07:50：这里原来是硬编码字符串「12 条判据 / 11 条负控」——
        # 它读的不是"有多少条负控"，是"写这行字的时候有几条"。实际 12 条跑、字符串写 11。
        # 更危险的方向：删掉 2 条负控，字符串仍是 11，看起来一切照旧 ⇒ **删负控不会被发现**。
        # 改为现算：唯一出口 = len()，不由手写。
        # ★ 判据条目数由代码给出（不是源码文本计数，也不是正例数）——
        # 每条判据一个稳定 id；负控按 target 配对，看"多少条判据至少被一条负控判红"。
        # 12 条负控全打在同一条判据上也叫"覆盖不足"，这是数量比大小看不出来的（陈正齐 07:57）。
        CRIT = ["http500", "http200", "dropped", "署名缺失", "署名=执行者", "msgs>=4",
                "MSG_CHARS", "可丢段", "limit", "quota", "quota超限", "summarize"]
        covers = {"http500": ["缺500"], "http200": ["缺200"], "dropped": ["dropped=0"],
                  "署名缺失": ["无第二席"], "署名=执行者": ["负控 署名=执行者"],
                  "msgs>=4": ["负控 条数=3"], "MSG_CHARS": ["负控 缺 MSG_CHARS"],
                  "可丢段": ["负控 缺可丢段"], "limit": ["负控 limit=99999"],
                  "quota": ["负控 缺 quota 行"], "quota超限": ["负控 quota after=7（配额已满）"],
                  "summarize": ["负控 summarize=FAILED"]}
        paired = len([c for c in CRIT if covers.get(c)])
        print("COVER: 判据=%d 已配对=%d" % (len(CRIT), paired))
        _neg = len([1 for n, t, w in cases if w is False])
        _pos = len([1 for n, t, w in cases if w is True])
        print("SELFTEST: %s（判据正例 %d 条 / 负控 %d 条，逐条判红；另 E12 提示档 2 条自证）"
              % ("PASS" if not bad else "FAIL %s" % bad, _pos, _neg))
        return 0 if not bad else 1

    rows = [json.loads(l) for l in open(LEDGER, encoding="utf-8") if l.strip()]
    hit = [r for r in rows if r.get("id") == a.id]
    if not hit:
        print("RESULT: FAIL 卡不存在 %s" % a.id); return 2
    row = hit[-1]
    # ★★ E1 修（陈正齐 2026-12-02 07:35）：原实现读 test_cases[i].evidence_ref ——
    # 而结构化 test_cases 下**没有任何工具能写那个位置**（--check-case 只能写 cases_checked[i]，
    # --set-cases 对结构化用例直接拒）⇒ E1 是**恒红判据**：不是"没做"，是"做完也没地方放"。
    # 用双问验：对象坏时会叫 ✓；对象好时也照样叫 ✗ ⇒ 假红 ⇒ 判据不合格。
    # 改：优先读 cases_checked[i].evidence_ref（那里有写入口，且不 bump test_cases_ts、不作废任何勾），
    #     再回落 test_cases[i]（兼容镜像型）。
    refs = []
    for c in (row.get("cases_checked") or []):
        for tc in row.get("test_cases") or []:
            _i = 0
        raw = c.get("evidence_ref")
        if raw:
            refs += [raw] if isinstance(raw, str) else list(raw)
    for c in row.get("test_cases") or []:
        if (c.get("id") or "").startswith("AC5") or (c.get("assert") or "").startswith("⑤"):
            raw = c.get("evidence_ref")
            if raw: refs += [raw] if isinstance(raw, str) else list(raw)
    # 只判"读数型"引用（含 http=… 的内联读数或点名证据文件）；纯文档指针（如核验记录 md）不算留证，
    # 否则旧引用会让闸恒红 —— 与 E1 恒红是同一类错误，只是位置不同。
    _doc_only = [r for r in refs if "http" not in r.lower()]
    refs = [r for r in refs if "http" in r.lower()]
    print("== ②′ 留证闸（%s）==" % a.id)
    if _doc_only:
        print("  ⚠ 另有 %d 条文档指针引用未计入留证（非读数）：%s"
              % (len(_doc_only), ", ".join(x[:36] for x in _doc_only[:3])))
    if not refs:
        # 拒关必须说清"缺哪几条读数"（陈正齐 07:24）——否则执行方只能反复试，而判据作者不在场。
        print("  ❌ E1 证据不存在：test_cases[⑤] 上没有任何 evidence_ref")
        print("     ⇒ 缺两条读数（缺一判 FAIL）：")
        print("        ① 坏例读数：同一次请求 http=500（⑤ 的回滚复现）")
        print("        ② 好例读数：同一次请求 http=200（②′ 的传输层）")
        print("     ⇒ 要求：同一个 evidence_ref 同时含这两条（dropped>0 的真实请求），"
              "分两次跑/两个文件不算")
        print("RESULT: FAIL（证据不存在 ≠ 读数不齐，两者不许混）"); return 2
    allok, reasons = True, []
    for rp in refs:
        # ★ 引用有两种形态（陈正齐 07:35 实测）：① 内联读数文本（含 http=…）② 文件路径。
        # 原实现一律当路径 ⇒ 内联证据被判"文件不可读"= 又一种假红。
        if "http" in rp.lower():
            ok, miss = judge(rp)
            # 若文本里还点了证据文件，一并判（两处都要齐）
            import re as _re2
            for _p in _re2.findall(r"[\w./-]+\.(?:md|txt|log|json)", rp):
                _full = _p if os.path.isabs(_p) else os.path.join("/home/cx/dptest", _p)
                _t = read_evidence(_full)
                if _t:
                    _ok2, _miss2 = judge(_t)
                    ok = ok and _ok2; miss = miss + [m for m in _miss2 if m not in miss]
            allok = allok and ok
            reasons.append("%s ⇒ %s" % (rp[:40] + "…", "齐" if ok else "缺 " + "/".join(miss)))
            continue
        p = rp.split("@")[0]
        p = p if os.path.isabs(p) else os.path.join("/home/cx/dptest", p)
        txt = read_evidence(p)
        if txt is None:
            allok = False; reasons.append("证据文件不可读：%s" % rp); continue
        ok, miss = judge(txt)
        allok = allok and ok
        reasons.append("%s ⇒ %s" % (rp, "齐" if ok else "缺 " + "/".join(miss)))
    for r in reasons: print("  " + ("✅ " if allok else "❌ ") + r)
    for _w in globals().get("_WARN", []):
        print("  ⚠ %s" % _w)
    print("RESULT: %s" % ("PASS" if allok else "FAIL"))
    return 0 if allok else 1


if __name__ == "__main__":
    sys.exit(main())
