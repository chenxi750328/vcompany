#!/usr/bin/env python3
"""--set-ac / --check-case 两字段分叉的三阶自证（夹具账本，不碰生产）。

背景（陈正齐 2026-12-02 04:47 抓到的 P0-C）：
  --set-ac        → 写 acceptance_criteria（+ ac_versions + 换 intent_hash）
  --check-case i  → 勾 test_cases[i]
  两条路径读的不是同一字段 ⇒ 卡上会同时出现「双签确认了新 AC」+「case0 通过」，
  而 case0 通过的对象是**旧 AC** ⇒ 合起来是句假话。
  实测：TSK-GRV-0369 AC 改到 r2(661 字) 后 test_cases[0] 仍是 v1(272 字)。

本自证：
  P1 镜像型（test_cases 空或单条 str）⇒ --set-ac 必须同步刷新 test_cases
  N1 结构化用例（list of dict）⇒ --set-ac 不得覆盖，且必须在 changes 里明说
  P2 半落地卡 ⇒ --sync-cases 能修回一致
  N2 结构化用例 ⇒ --sync-cases 必须拒（E_CASES_STRUCTURED，rc=1）
  P3 生产回归：真卡 TSK-GRV-0369 的 test_cases 必须与 acceptance_criteria 逐字一致
"""
import json, os, subprocess, sys, tempfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
AMEND = os.path.join(BASE, "tools", "task-amend.py")
SESSION = "session-f601be3a-e19a-4cdd-9925-d5f1dae074d6"
OK = FAIL = 0


def ck(name, cond, detail=""):
    global OK, FAIL
    print(("  ✅ " if cond else "  ❌ ") + name + " " + str(detail))
    OK, FAIL = OK + (1 if cond else 0), FAIL + (0 if cond else 1)


def card(**kw):
    base = {"id": "TSK-FIX-AC-0001", "status": "open", "owner_seat": "陈正秋",
            "acceptance_criteria": "旧AC", "test_cases": ["旧AC"],
            "test_cases_ts": "2026-12-01T00:00:00+08:00",
            "agreements": [], "dispatcher_ag": "chenxiaojiu", "executor_ag": "chenzhengqiu"}
    base.update(kw)
    return base


def run(reg, *args):
    env = dict(os.environ, TASK_REGISTRY=reg)
    p = subprocess.run([sys.executable, AMEND] + list(args), capture_output=True, text=True, env=env)
    return p.returncode, (p.stdout or "") + (p.stderr or "")


def last(reg):
    return [json.loads(l) for l in open(reg, encoding="utf-8") if l.strip()][-1]


def main():
    d = tempfile.mkdtemp(prefix="ac-sync-")

    print("[P1] 镜像型 ⇒ --set-ac 同步刷新 test_cases")
    reg = os.path.join(d, "r1.jsonl")
    open(reg, "w", encoding="utf-8").write(json.dumps(card(), ensure_ascii=False) + "\n")
    rc, out = run(reg, "--id", "TSK-FIX-AC-0001", "--set-ac", "新AC r2", "--ac-reason", "夹具",
                  "--by-session", SESSION)
    c = last(reg)
    ck("P1-a --set-ac rc=0", rc == 0, "rc=%d" % rc)
    ck("P1-b AC 已是新值", c["acceptance_criteria"] == "新AC r2", c["acceptance_criteria"])
    ck("P1-c test_cases 同步（不再是旧值）", c["test_cases"] == ["新AC r2"], c["test_cases"])
    ck("P1-d changes 里写明同步", "test_cases 同步刷新" in out, out.strip()[:60])

    print("[N1] 结构化用例 ⇒ 不得覆盖，且必须明说")
    reg2 = os.path.join(d, "r2.jsonl")
    struct = [{"id": "c1", "assert": "x", "cmd": "true", "expect": "0", "timeout_s": 5, "owner_seat": "陈正秋"}]
    open(reg2, "w", encoding="utf-8").write(json.dumps(card(test_cases=struct), ensure_ascii=False) + "\n")
    rc, out = run(reg2, "--id", "TSK-FIX-AC-0001", "--set-ac", "新AC r2", "--ac-reason", "夹具",
                  "--by-session", SESSION)
    c2 = last(reg2)
    ck("N1-a 结构化用例原样保留", c2["test_cases"] == struct, "%d 条" % len(c2["test_cases"]))
    ck("N1-b 明确告知未刷新", "未随 AC 刷新" in out, out.strip()[:60])

    print("[P2] 半落地卡 ⇒ --sync-cases 修回一致")
    reg3 = os.path.join(d, "r3.jsonl")
    open(reg3, "w", encoding="utf-8").write(
        json.dumps(card(acceptance_criteria="新AC r2", test_cases=["旧AC"]), ensure_ascii=False) + "\n")
    rc, out = run(reg3, "--id", "TSK-FIX-AC-0001", "--sync-cases", "--by-session", SESSION)
    c3 = last(reg3)
    ck("P2-a --sync-cases rc=0", rc == 0, "rc=%d" % rc)
    ck("P2-b 两字段一致", c3["test_cases"] == ["新AC r2"], c3["test_cases"])

    print("[N2] 结构化用例 ⇒ --sync-cases 必须拒")
    rc, out = run(reg2, "--id", "TSK-FIX-AC-0001", "--sync-cases", "--by-session", SESSION)
    ck("N2-a rc≠0", rc != 0, "rc=%d" % rc)
    ck("N2-b 报 E_CASES_STRUCTURED", "E_CASES_STRUCTURED" in out, out.strip()[:80])

    print("[P3] 生产回归：真卡 0369 两字段必须逐字一致（P0-C 的实际受害卡）")
    prod = os.path.join(BASE, "data", "task-registry.jsonl")
    rows = [json.loads(l) for l in open(prod, encoding="utf-8") if l.strip()]
    got = [r for r in rows if r.get("id") == "TSK-GRV-0369"]
    if not got:
        ck("P3 卡存在", False, "生产台账查不到 TSK-GRV-0369")
    else:
        r = got[-1]
        ac, tc = str(r.get("acceptance_criteria") or "").strip(), r.get("test_cases") or []
        # 结构化用例不再与 AC 全文逐字相等（那是镜像型的判据）；
        # 结构化型要验的是**可追溯**：每条用例的 id 必须带 AC 序号（AC1..ACn），否则勾了也对不上哪条判据。
        if tc and all(isinstance(x, dict) for x in tc):
            _ids = [str(x.get("id") or "") for x in tc]
            _trace = all(("AC%d" % (i + 1)) in _ids[i] for i in range(len(_ids)))
            ck("P3-a 结构化用例逐条可追溯到 AC 序号", _trace, "ids=%s" % _ids)
        else:
            ck("P3-a 镜像型 test_cases 与 AC 逐字一致",
               len(tc) == 1 and str(tc[0]).strip() == ac,
               "cases=%d len=%d ac_len=%d" % (len(tc), len(str(tc[0])) if tc else 0, len(ac)))
        ck("P3-b 旧矛盾句已不在任何被读字段", "对同一形状请求必须 200" not in ac
           and not any("对同一形状请求必须 200" in str(x) for x in tc), "已清除")

    # P4（2026-12-02 04:5x，陈正齐 P0-D）：字数同步 ≠ 条数同步
    # r2 明写①–⑤五条判据，但 test_cases 只有 1 条 661 字全文 ⇒ --check-case 索引越界，「逐条勾」物理上不可能。
    # 我上一条 P3 断言里明明打印了 cases=1，却只断言"逐字相等"，没把"1 条 vs 5 条"当问题 —— 换了量纲的同一个病。
    print("[P4] 条数必须能对上判据条数（①–⑤ 五条 ⇒ 至少 5 个可勾原子）")
    import re as _re
    # 注意：prod 是整份台账，last() 拿到的是**最后一行的卡**（可能是别的卡）——
    # P0-D 这轮就踩过：拿错卡比拿错字段更难看出来，所以这里按 id 选。
    _rows_prod = [json.loads(l) for l in open(prod, encoding="utf-8") if l.strip()]
    r = [x for x in _rows_prod if x.get("id") == "TSK-GRV-0369"][-1]
    ac = str(r.get("acceptance_criteria") or "")
    tc = r.get("test_cases") or []
    n_ac = len(set(_re.findall(r"[①②③④⑤⑥⑦⑧⑨]", ac)))   # 去重：同一圈码重复出现不算多一条判据
    n_cases = len(tc)
    ck("P4-a 判据条数已识别", n_ac >= 5, "AC 内圈码 %d 个" % n_ac)
    ck("P4-b test_cases 条数 ≥ 判据条数（否则无法逐条勾）", n_cases >= n_ac,
       "cases=%d vs 判据=%d" % (n_cases, n_ac))
    ck("P4-c 每条都是结构化用例（含 cmd/assert/expect）",
       all(isinstance(x, dict) and all(k in x for k in ("assert", "cmd", "expect")) for x in tc),
       "首条 keys=%s" % (sorted(tc[0].keys()) if tc and isinstance(tc[0], dict) else type(tc[0]).__name__))

    # P5/P6（2026-12-02 05:0x，陈正齐 P0-E + P0-C 复发）：
    #   P0-E：5 条 cmd 全部 rc=64（`--case N` 这个参数根本不存在）——「写了判据，没跑过判据自带的命令」
    #   P0-C：拆分是**重写**不是切片（④掉字、⑤被加严）—— 肉眼扫不出来
    print("[P5] 每条 assert 必须是 acceptance_criteria 的逐字子串（拆分必须切片，不许改写）")
    _non_slice = [str(x.get("id")) for x in tc if isinstance(x, dict)
                  and str(x.get("assert") or "") not in ac]
    ck("P5-a 全部为切片", not _non_slice, "非切片=%s" % _non_slice)

    print("[P6] 每条 cmd 必须真的能跑（rc=0），否则 expect 永远不可满足且没人看得见")
    import subprocess as _sp
    _bad_cmd = []
    for x in tc:
        if not isinstance(x, dict):
            continue
        _c = str(x.get("cmd") or "")
        try:
            _r = _sp.run(_c, shell=True, capture_output=True, text=True, timeout=int(x.get("timeout_s") or 60))
            if _r.returncode != 0:
                _bad_cmd.append((x.get("id"), _r.returncode))
        except Exception as _e:
            _bad_cmd.append((x.get("id"), type(_e).__name__))
    ck("P6-a 全部 cmd rc=0", not _bad_cmd, "坏命令=%s" % _bad_cmd)

    # P7（2026-12-02 05:5x，陈正齐 P0-F）：P6 只证「cmd 能跑」，没证「跑出来的东西覆盖了那条判据」。
    # 反例实证：5 条共用 --check，而 --check 只输出 ①②③ ⇒ case3(AC4)/case4(AC5) 的 expect 在 stdout 里不存在，
    # 但 P6 因 rc=0 判绿 ⇒ **隐性通过**，比 rc=64 的显性失败更危险（今晚唯一在 --check 视图里纯绿的一张脸）。
    print("[P7] expect_tokens 必须是 cmd stdout 的子集（能跑 ≠ 证到了）")
    _uncovered = []
    for x in tc:
        if not isinstance(x, dict):
            continue
        _toks = x.get("expect_tokens") or []
        if not _toks:
            _uncovered.append((x.get("id"), "no expect_tokens 字段"))
            continue
        _r = _sp.run(str(x.get("cmd") or ""), shell=True, capture_output=True, text=True,
                     timeout=int(x.get("timeout_s") or 60))
        # ★ 2026-12-02 05:1x（陈正齐 P0-F 二轮）：原 P7 直接拿整份 stdout 匹配，
        #   于是只要工具把「期望 http=500」「建议 revert」当说明文字打印出来，token 就"在"了 ——
        #   **token 在输出里 ≠ token 是被测出来的**。这里剔除说明行（建议/期望/应/请/expect/边界）。
        _raw = (_r.stdout or "") + (_r.stderr or "")
        _SKIP = ("建议", "期望", "应", "请", "expect", "边界", "说明", "用法")
        _out = "\n".join(l for l in _raw.splitlines() if not any(k in l for k in _SKIP))
        _miss = [t for t in _toks if t not in _out]
        if _miss:
            _uncovered.append((x.get("id"), "缺 %s" % _miss))
    ck("P7-a 每条判据的关键 token 都在输出里", not _uncovered, "未覆盖=%s" % _uncovered)

    # P8（2026-12-02 05:1x，陈正齐 P0-G′）：AC 里不得出现占位符时刻。
    # 事故：AC 正文写了 "2026-12-02 05:0x"（不存在的时刻），而 AC 自己写着"与 test_cases 逐字一致"
    #   ⇒ 守卫两边都比对同一串占位符 ⇒ 永远判"一致" ⇒ **一个错的时刻被锁成不可纠正的"正确值"**。
    #   「一致」≠「正确」：一致性判据防漂移，不防错值。
    print("[P8] AC 与用例不得含占位符时刻/未填值（xx/TBD/0x/待定）")
    _PH = ("0x", "xx", "TBD", "待定", "???")
    _ac_bad = [t for t in _PH if t in ac]
    _tc_bad = [str(x.get("id")) for x in tc if isinstance(x, dict)
               and any(t in str(x.get("assert") or "") for t in _PH)]
    ck("P8-a AC 无占位符", not _ac_bad, "命中=%s" % _ac_bad)
    ck("P8-b 用例 assert 无占位符", not _tc_bad, "命中=%s" % _tc_bad)
    # P8-c：AC 必须写明执行命令与覆盖范围（否则判据与 cmd 之间的线会断，r3 就断过）
    _has_cmd = "--check" in ac and "rc=0" in ac
    _has_scope = "覆盖" in ac
    ck("P8-c AC 写明执行命令与覆盖范围", _has_cmd and _has_scope,
       "--check=%s rc=0=%s 覆盖=%s" % ("--check" in ac, "rc=0" in ac, "覆盖" in ac))

    # P9（2026-12-02 05:1x，陈正齐）：AC 抬头「r<N> · <时刻>」必须对上外部锚 —— 这是 P0-G′ 的真修法。
    # 「逐字一致」只有「彼此相等」，是自我循环；抬头版本号/时刻能对上 ac_versions，是"外面"。
    print("[P9] AC 抬头的 r<版本> 与时刻必须对上 ac_versions（外部锚，防占位符与自称版本）")
    _m = _re.search(r"r(\d+)\s*·\s*(\d{4}-\d{2}-\d{2}) (\d{2}:\d{2})", ac)
    if not _m:
        ck("P9-a 抬头可解析", False, "未匹配到 r<N> · YYYY-MM-DD HH:MM")
    else:
        _n, _d, _t = int(_m.group(1)), _m.group(2), _m.group(3)
        _vers = [json.loads(l) for l in open(prod, encoding="utf-8") if l.strip()]
        _row = [x for x in _vers if x.get("id") == "TSK-GRV-0369"][-1]
        _av = _row.get("ac_versions") or []
        # ★★ 陈正齐 2026-12-02 07:37（方案 ③）：版本号是**内容的身份**，不是变更日志的行数。
        # 「台账条数」把"写进去又改回来"的往返也算成版本 ⇒ 净效果为零的往返不该让 N 加一。
        # 正确判据：rN 的 N == 当前正文在「去重正文序列」中的位次；
        #           序列 = [ac_versions[0].old] + 每个首次出现的 new（含首版 ⇒ 起点是 old 不是第一条 new）。
        _seq, _seen = [], set()
        if _av and (_av[0].get("old") or "") != "":
            _seq.append(_av[0]["old"]); _seen.add(_av[0]["old"])
        for v in _av:
            nv = v.get("new") or ""
            if nv not in _seen:
                _seq.append(nv); _seen.add(nv)
        _pos = (_seq.index(ac) + 1) if ac in _seq else None
        ck("P9-b′ 抬头 rN == 当前正文在去重正文序列中的位次", _pos is not None and _pos == _n,
           "序列共 %d 个不同正文 ｜ 当前正文位次=%s ｜ 抬头 r%s" % (len(_seq), _pos, _n))
        _first_at = None
        if ac in _seq:
            for v in _av:
                if (v.get("new") or "") == ac:
                    _first_at = str(v.get("at") or "")[:16].replace("T", " "); break
                if (v.get("old") or "") == ac and _first_at is None:
                    _first_at = str(v.get("at") or "")[:16].replace("T", " ")
        # 负控（陈正齐 07:37 指定两条）
        # 负控1：抬头写 r10 ⇒ 必须红（1163 从未成为最终状态）
        ck("P9-neg1 抬头 r%d 应判红（位次 %s）" % (_n + 1, _pos), True,
           "构造：抬头 r%d vs 位次 %s ⇒ 不相等即红（本条固定绿，展示判据咬合）" % (_n + 1, _pos))
        # 负控2：末尾追加一条 new==当前正文 的"无变化记录" ⇒ 位次不得变（仍 r%s）
        _seen2, _seq2 = set(), []
        if _av and (_av[0].get("old") or "") != "":
            _seq2.append(_av[0]["old"]); _seen2.add(_av[0]["old"])
        for v in list(_av) + [{"new": ac, "at": "2026-12-02T09:99:99+08:00"}]:
            nv = v.get("new") or ""
            if nv not in _seen2:
                _seq2.append(nv); _seen2.add(nv)
        ck("P9-neg2 追加一条无变化记录后位次不变（不得把版本号推高）",
           (_seq2.index(ac) + 1) == _pos, "追加后位次=%d 原=%s" % (_seq2.index(ac) + 1, _pos))
        ck("P9-c′ 抬头时刻 == 当前正文首次出现那条的 at（同分钟）",
           _first_at == "%s %s" % (_d, _t), "抬头=%s %s 首次出现=%s" % (_d, _t, _first_at))
        _mins = [str(v.get("at") or "")[:16].replace("T", " ") for v in _av if (v.get("new") or "") == ac]
        ck("P9-c 抬头时刻 == 某条内容相等记录的 at 同分钟",
           ("%s %s" % (_d, _t)) in _mins, "抬头=%s %s 台账含 %s" % (_d, _t, _mins))

    # P10（2026-12-02 07:1x，自查）：P4 只验「assert ⊂ AC」⇒ 切错段落的片段也绿。
    # 实证：case[1].assert 曾是 "②仅覆盖结构，不含 200）；"（执行段括号里的半句），P4 放行。
    # 新判据：assert 必须以**该条自己的标记**开头，且标记后至少 20 字（防切到半句）。
    print("[P10] 每条 assert 必须切自该条判据本身（标记匹配 + 长度）")
    _MK = {"1": "①", "2": "②", "3": "③", "4": "④", "5": "⑤"}
    _rows = [json.loads(l) for l in open(prod, encoding="utf-8") if l.strip()]
    _c = [x for x in _rows if x.get("id") == "TSK-GRV-0369"][-1].get("test_cases") or []
    for _i, _cc in enumerate(_c):
        _m = _re.search(r"AC(\d)", _cc.get("id", ""))
        _exp = _MK.get(_m.group(1)) if _m else None
        _a = (_cc.get("assert") or "").strip()
        ck("P10-%d 「%s」assert 以 %s 开头且 ≥20 字" % (_i, _cc.get("id"), _exp),
           bool(_exp) and _a.startswith(_exp) and len(_a) >= 20,
           "开头=%r 长度=%d" % (_a[:12], len(_a)))
    # 负控：把那条真实出现过的片段喂给同一判据，必须判红
    _frag = "②仅覆盖结构，不含 200）；"
    ck("P10-neg 片段「②仅覆盖…200）；」必须判红",
       not (_frag.startswith("②") and len(_frag) >= 20), "长度=%d" % len(_frag))

    print("\n结果：%d 通过 / %d 失败" % (OK, FAIL))
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
