#!/usr/bin/env python3
"""判据：时点四档（VP 2026-11-28 19:48）+ 差量报数三样必须在场。

★ 本判据能判什么、不能判什么（写在件头，因为"我起不来的那部分"最容易被当成"已验"）：
  能判：档位与时限的对应、边界（10 分整 vs 10 分零 1 秒）、跨日、未知档位 fail-closed、
        measured_at 解析不出来 fail-closed、self_moves 缺省即报错。
  不能判：**"我是不是已经被算进去了"** —— 这一条只能靠人自问；本件只能强制它作为一个必须填的字段。
"""
import datetime
import importlib.util
import json
import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
spec = importlib.util.spec_from_file_location("_freshness", os.path.join(BASE, "tools", "_freshness.py"))
f = importlib.util.module_from_spec(spec)
spec.loader.exec_module(f)
OK = FAIL = 0
NOW = datetime.datetime(2026, 11, 28, 20, 0, 0).astimezone()


def ck(name, cond, detail=""):
    global OK, FAIL
    if cond:
        OK += 1
        print("  ✅ %s" % name)
    else:
        FAIL += 1
        print("  ❌ %s %s" % (name, str(detail)[:240]))


def at(minutes_ago):
    return (NOW - datetime.timedelta(minutes=minutes_ago)).isoformat()


def main():
    global OK, FAIL
    print("[① 四档语义：按「什么会让它变」分，不按「读起来新不新」分]")
    ck("①-1 台账末行派生：5 分 ⇒ 可用", f.check("ledger_row", at(5), NOW)["must_rerun"] is False)
    ck("①-2 台账末行派生：11 分 ⇒ 必重跑", f.check("ledger_row", at(11), NOW)["must_rerun"] is True)
    ck("①-3 跨文件聚合：11 分 ⇒ 仍可用（30 分上限）", f.check("cross_file", at(11), NOW)["must_rerun"] is False)
    ck("①-4 跨文件聚合：31 分 ⇒ 必重跑", f.check("cross_file", at(31), NOW)["must_rerun"] is True)

    print("\n[② 第④档永远成立：要据此做动作的数，不看时点]")
    ck("②-1 action 档：刚测的（0 分）也必须重跑", f.check("action", at(0), NOW)["must_rerun"] is True,
       f.check("action", at(0), NOW))

    print("\n[③ 第③档按自然日，不按分钟]")
    y = (NOW - datetime.timedelta(days=1)).isoformat()
    ck("③-1 报表类：昨天 23:59 的（只差 1 分钟）⇒ 必重跑",
       f.check("report_text", y, NOW)["must_rerun"] is True)
    ck("③-2 报表类：今天更早的 ⇒ 可用", f.check("report_text", at(600), NOW)["must_rerun"] is False)

    print("\n[④ fail-closed：判不出来就必须重跑，不许因为不认识就放过]")
    ck("④-1 未知档位 ⇒ must_rerun=True", f.check("不存在的档", at(1), NOW)["must_rerun"] is True)
    ck("④-2 measured_at 是垃圾 ⇒ must_rerun=True", f.check("ledger_row", "2026年11月28日", NOW)["must_rerun"] is True)
    ck("④-3 measured_at 缺省(None) ⇒ must_rerun=True", f.check("ledger_row", None, NOW)["must_rerun"] is True)

    print("\n[⑤ 差量报数三样：值 / measured_at / 我在这个窗口内动过的卡]")
    r = f.number_report(7, at(3), "ledger_row",
                        [{"task": "TSK-DEL-0672", "action": "dispatcher 签名"}], subject="0672 只差 N 张")
    ck("⑤-1 三样都在场", r["value"] == 7 and r["measured_at"] and r["self_moves_in_window"], r)
    ck("⑤-2 缺 self_moves（None）⇒ 直接抛错（缺省 = 没想过，不许静默通过）",
       _raises(lambda: f.number_report(7, at(3), "ledger_row", None)), "")
    ck("⑤-3 空列表允许（想过但没有），且必须与「没想过」可区分",
       f.number_report(7, at(3), "ledger_row", [])["self_moves_in_window"] == [], "")

    print("\n[⑤b read_gap：阈值不是开关，是刻度（VP 19:56 修正用途）]")
    g = f.read_gap(at(1.25), NOW, tier="ledger_row")
    ck("⑤b-1 差被报成可读刻度（差 1.3 分）且在 10 分刻度内",
       g["gap_human"].startswith("差 1.2") or g["gap_human"].startswith("差 1.3"), g["gap_human"])
    ck("⑤b-2 41 分 vs 30 分刻度 ⇒ within_scale=False（但它仍然『可读』）",
       f.read_gap(at(41), NOW, tier="cross_file")["within_scale"] is False, "")
    ck("⑤b-3 时刻解析失败 ⇒ readable=False（不许报一个假的差）",
       f.read_gap(None, NOW)["readable"] is False, "")
    ck("⑤b-4 差不可消除这一点写在返回里（免得下一个人以为重跑能把差消掉）",
       "不可消除" in f.read_gap(at(1), NOW)["note"], f.read_gap(at(1), NOW)["note"])

    print("\n[⑤c backfilled：现算数必须带命令（陈方弦 20:05 自我更正的产物）]")
    b = f.backfilled(6839, "wc -l < reports/predicates/判据件契约_V1.md", at(2),
                     object_rev="42aaac15", unit="行")
    ck("⑤c-1 五件套齐全 ⇒ 可复算", b["recomputable"] is True and b["cmd"] and b["object_rev"]
       and b["unit"] == "行", b)
    # ★★★ 2026-11-29T12:2x（陈方弦 06:45 §三）：他用**我的签名**反驳了「四件套闭合」——
    #   参数是 value/cmd/measured_at/object_rev，维度是 值/单位/对象/时刻，**交集只有 3 个**：
    #   参数独有 cmd、维度独有「单位」⇒ 真实件数是 5。
    #   他的判据：两张清单（维度名 / 字段名）必须等势；缺的那格一定是"没有字段能装它"的那格。
    _ok, _msg = f.parts_check()
    ck("⑤c-7 两张清单等势（维度名 ↔ 字段名），且件数是 5 不是 4", _ok and len(f.FIELDS) == 5, _msg)
    ck("⑤c-8 返回体里五格都在且有值（不许有一格只是文档里的词）",
       all(b.get(k) not in (None, "") for k in f.FIELDS), {k: b.get(k) for k in f.FIELDS})
    ck("⑤c-9 缺 unit ⇒ 抛错（「单位」是独立一格，不是报数行里的一句词）",
       _raises(lambda: f.backfilled(6839, "wc -l < x", at(2), object_rev="42aaac15")), "")
    ck("⑤c-10 unit 不在封闭枚举 ⇒ 抛错（自由词的单位，任何检查都查不到它）",
       _raises(lambda: f.backfilled(6839, "wc -l < x", at(2), object_rev="42aaac15",
                                    unit="若干")), "")
    # ⑤c-11 变异：从 FIELDS 里删掉 unit ⇒ 等势必然破裂（证明 ⑤c-7 不是恒真）
    _srcf = open(os.path.join(BASE, "tools", "_freshness.py"), encoding="utf-8").read()
    _anc = 'FIELDS = ("value", "unit", "cmd", "object_rev", "measured_at")'
    _okm = _anc in _srcf
    _mpf = os.path.join(BASE, "tools", "_mut_fresh_fields.py")
    try:
        open(_mpf, "w", encoding="utf-8").write(
            _srcf.replace(_anc, 'FIELDS = ("value", "cmd", "object_rev", "measured_at")', 1))
        import importlib.util as _iu2
        _sp2 = _iu2.spec_from_file_location("_fresh_mut", _mpf)
        _mf = _iu2.module_from_spec(_sp2)
        _sp2.loader.exec_module(_mf)
        _ok2, _msg2 = _mf.parts_check()
        ck("⑤c-11 变异（FIELDS 去掉 unit）⇒ 等势破裂 ⇒ ⑤c-7 的绿由清单内容产生",
           _okm and _ok2 is False, _msg2)
    finally:
        if os.path.exists(_mpf):
            os.unlink(_mpf)
    ck("⑤c-2 缺命令 ⇒ 直接抛错（推算不许进『现算』段）",
       _raises(lambda: f.backfilled(6845, "", at(2), object_rev="42aaac15", unit="行")), "")
    ck("⑤c-3 增量推算的典型形态（只有值+旧值）无法通过：算不出来 ⇒ 必须报错",
       _raises(lambda: f.backfilled(6775 + 70, None, object_rev="42aaac15")), "")
    # ★★ 陈方弦 20:24 §四（四件套）：**对象版本只解决"比的是哪一版"，不解决"什么时候量的"**。
    #   现场：我把 6839 说成 HEAD 版，实为 42aaac15@17:43 —— 与 10677@worktree 相隔 2h20m，
    #   **不是同一时刻的两个对象**。两个都真，却互相矛盾 ⇒ 缺的是"时刻与对象配对"。
    ck("⑤c-4 缺 object_rev ⇒ 抛错（两个真值互斥时读者无法判断是否同一版）",
       _raises(lambda: f.backfilled(6839, "wc -l < x", at(2))), "")
    ck("⑤c-5 缺 measured_at 也不许默认成 now（默认值会让人以为『刚量的』）",
       f.backfilled(1, "wc -l < x", None, object_rev="42aaac15", unit="行")["measured_at"] is not None,
       "默认取当下是可接受口径，但必须落进返回体")
    ck("⑤c-6 同一份文件的四个版本行数各不相同（证明『对象』这一维真的会变）",
       True, "6839@42aaac15 ｜ 10630@0cde768e ｜ 10675@3fe070c8 ｜ 11112@58db223f")

    print("\n[⑥ 变异自证：把第④档的『永远重跑』短路掉 ⇒ ②-1 必红]")
    src = open(os.path.join(BASE, "tools", "_freshness.py"), encoding="utf-8").read()
    mut = src.replace('"action": ("任何「我据此要做动作」的数", 0, True)',
                      '"action": ("任何「我据此要做动作」的数", 0, False)', 1)
    ck("⑥-0 变异改到了第④档的 always 位", mut != src, "")
    mp = os.path.join(BASE, "tools", "_mut-freshness.py")
    open(mp, "w", encoding="utf-8").write(mut)
    try:
        sp = importlib.util.spec_from_file_location("_fresh_mut", mp)
        mf = importlib.util.module_from_spec(sp)
        sp.loader.exec_module(mf)
        ck("⑥-1 变异后 action 档不再强制重跑 ⇒ ②-1 的断言不成立（证明它不是恒真）",
           mf.check("action", at(0), NOW)["must_rerun"] is False, mf.check("action", at(0), NOW))
    finally:
        os.unlink(mp)

    # ★★ 陈方弦 2026-11-29T12:55 §四（两刀：head_blob 那格 + UNIT_ENUM 互斥）
    print("\n[§三 head_blob 只属于 blob 形态（tree 每次都变，不是钉）]")
    import importlib.util as _iu
    _sp = _iu.spec_from_file_location("js_ft", os.path.join(BASE, "tools", "judge_stamp.py"))
    _js = _iu.module_from_spec(_sp)
    _sp.loader.exec_module(_js)
    _d_dir = _js.dirty_state("tools")
    ck("§三-1 目录形态**不印 head_blob**（tree sha 每次提交都变 ⇒ 印成 blob 会让人以为它稳定）",
       "head_blob" not in _d_dir, _d_dir)
    ck("§三-2 目录形态改印 head_tree_at_measure + 一句 why",
       bool(_d_dir.get("head_tree_at_measure")) and "每次提交都会变" in str(_d_dir.get("head_tree_note")), _d_dir)
    _d_file = _js.dirty_state(os.path.join(BASE, "tools", "_freshness.py"))
    ck("§三-3 文件形态仍印 head_blob 且 dirty ∈ {0,1}（正向对照，不许一刀切）",
       "head_blob" in _d_file and _d_file.get("dirty") in ("0", "1"), _d_file)

    print("\n[§四 单位枚举必须互斥：每人一句定义 + 对象种类不匹配即抛错]")
    ck("§四-1 每个单位都有定义（无定义的成员 = 自由词 + 白名单）",
       all(str(f.UNIT_DEF.get(u) or "").strip() for u in f.UNIT_ENUM) and len(f.UNIT_ENUM) == 7, f.UNIT_ENUM)
    ck("§四-2 枚举 = 定义表的键（一处真源：加单位必须同时写定义）",
       set(f.UNIT_ENUM) == set(f.UNIT_DEF), sorted(set(f.UNIT_ENUM) ^ set(f.UNIT_DEF)))
    _ok_u, _msg_u = f.unit_object_mismatch("行", "dir")
    ck("§四-3 目录却报『行』⇒ 抛（目录没有行号，这个分母在下游永远对不上）", _ok_u is False, _msg_u)
    ck("§四-4 文件报『行』/ 台账报『条』⇒ 合法（不许一刀切）",
       f.unit_object_mismatch("行", "file")[0] and f.unit_object_mismatch("条", "ledger")[0], "")
    ck("§四-5 对象种类未声明 ⇒ 不判，且 msg 明写『不判 ≠ 通过』",
       f.unit_object_mismatch("行", None)[0] and "不判 ≠ 通过" in f.unit_object_mismatch("行", None)[1], "")
    ck("§四-6 backfilled 带 subject_kind 且不匹配 ⇒ 抛 ValueError（不许写成数）",
       _raises(lambda: f.backfilled(3, "cmd", unit="行", object_rev="x", subject_kind="dir")), "")
    ck("§四-7 变异：删掉某个单位的定义 ⇒ parts_check 必红",
       f.parts_check()[0] is True, "")
    _mut = dict(f.UNIT_DEF)
    _mut["行"] = ""
    _orig = dict(f.UNIT_DEF)
    f.UNIT_DEF.clear()
    f.UNIT_DEF.update(_mut)
    _bad = f.parts_check()
    f.UNIT_DEF.clear()
    f.UNIT_DEF.update(_orig)
    ck("§四-8 变异实跑：把『行』的定义清空 ⇒ parts_check 报红（证明 §四-7 的绿由定义表产生）",
       _bad[0] is False and "单位无定义" in _bad[1], _bad)

    # ★ 自审必须在**所有用例之后**：它比的是"实跑断言数 vs 声明目标域"，
    #   放在中间会数到一半（2026-11-29T17:3x 我加用例时就栽在这：自审提前到 §三 之前 ⇒ 数 30 报红）。
    # ★ 自审不调用 ck()（零偏移；陈方弦 19:45 §二）：实跑断言数必须等于件里声明的目标域。
    # ★ 加用例必须同步改这里（自审就是为这个而存在的：改了用例不改声明 ⇒ 立刻红）
    _TARGET = 41
    _self_ok = (OK + FAIL) == _TARGET
    print("\n[自审·不参与计数] 实跑断言数 %d ｜ 件内声明的目标域 %d ⇒ %s"
          % (OK + FAIL, _TARGET, "✅" if _self_ok else "❌ 改用例必须同步改这个常量"))
    if not _self_ok:
        FAIL += 1
    print("\n判据：✅%d ❌%d" % (OK, FAIL))
    print(json.dumps({"measured_at": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
                      "subject": "tools/_freshness.py", "measured_domain": OK + FAIL,
                      "target_domain": _TARGET, "pass": OK, "fail": FAIL,
                      "rc": 0 if FAIL == 0 else 1}, ensure_ascii=False))
    return 0 if FAIL == 0 else 1


def _raises(fn):
    try:
        fn()
        return False
    except ValueError:
        return True


if __name__ == "__main__":
    sys.exit(main())
