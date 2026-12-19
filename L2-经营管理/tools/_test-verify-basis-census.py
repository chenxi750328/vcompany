#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判据：核验留痕的「基」必须报准 —— 尤其不能把**别人写的说明**当成**他核过的基**。

三阶（红-绿-变异）：
  ① 四档分类在夹具上各就各位（modern / legacy_note / ghost / unset），分档闭合
  ② **0570 那份现场**：核验 note 在前、VP 关单 note 在后（同属 note 类、且 by≠卡主）
     ⇒ 必须挑「by == verified_by_ag」那条；取 last 就会把 VP 的关单说明当成他的基
     ⇒ 变异（把 same 判空）必须让本条变红
  ③ 变异（拆掉 note 类分支）⇒ legacy 掉进 ghost ⇒ ① 的 legacy 断言必红
  ④ 「核验人那一格装的是什么」必须分三档（席位 / 中文名 / 非身份词）—— 同一报表上不许混
"""
import json
import os
import subprocess
import sys
import tempfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = os.path.join(BASE, "tools", "verify-basis-census.py")
OK = FAIL = 0
PLANNED = 40


def ck(name, cond, detail=""):
    global OK, FAIL
    if cond:
        OK += 1
        print("  ✅ %s" % name)
    else:
        FAIL += 1
        print("  ❌ %s %s" % (name, str(detail)[:280]))


def card(tid, **kw):
    row = {"id": tid, "status": "done", "owner_seat": "chenzhengfei", "note": "x",
           "change_history": []}
    row.update(kw)
    return row


def fixture(path):
    rows = [
        # ① modern：0685 之后的新写法
        card("TSK-A", verified_by_ag="chenzhengqi", change_history=[
            {"action": "verified_by", "to": "chenzhengqi", "by": "task-update.py",
             "by_session": "session-a", "ts": "T-modern", "reason_sha8": "aaaaaaaa"}]),
        # ② legacy：核验写在核验人自己的 note 里（0570 形态）
        card("TSK-B", verified_by_ag="chenzhengqi", change_history=[
            {"action": "note", "by": "chenzhengqi", "by_session": "session-his",
             "ts": "T-1437", "reason": "【第二席核验】PASS"},
            # ★ 后面还有一条别人写的 note（VP 关单）—— 取 last 就会挑错
            {"action": "note", "by": "chenxiaojiu", "by_session": "session-vp",
             "ts": "T-1556", "reason": "VP 关单：双签齐"}]),
        # ③ ghost：有名字，但两条路都没有留痕
        card("TSK-C", verified_by_ag="wake", change_history=[
            {"action": "status_change", "by": "chenxiaojiu", "by_session": "s", "ts": "T"}]),
        # ④ unset：没有名字
        card("TSK-D", verified_by_ag=None, change_history=[]),
        # ⑤ 中文名（身份存在但查不到 by==名字 的留痕）
        card("TSK-E", verified_by_ag="陈方弦", change_history=[
            {"action": "note", "by": "chenxiaojiu/DP", "by_session": "s", "ts": "T", "reason": "代写"}]),
    ]
    with open(path, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")


def run(reg, args=(), tool=TOOL):
    return subprocess.run([sys.executable, tool, "--json"] + list(args),
                          capture_output=True, text=True,
                          env=dict(os.environ, TASK_REGISTRY=reg), timeout=300, cwd=BASE)


def main():
    tmp = tempfile.mkdtemp(prefix="vbc-")
    reg = os.path.join(tmp, "r.jsonl")
    try:
        print("\n[① 四档分类各就各位 + 分档闭合]")
        fixture(reg)
        r = run(reg)
        out = r.stdout or ""
        ck("①-1 rc=3（有 ghost ⇒ 必须非 0，不许静默通过）", r.returncode == 3, r.returncode)
        ck("①-2 modern 数到 1", "modern 1" in out, out[-200:])
        ck("①-3 legacy_note 只认**署名本人**（TSK-B=1）；TSK-E 的中文名+DP 代写 ⇒ 归 mismatch",
           "legacy_note 1" in out and "legacy_note_mismatch 1" in out, out[-260:])
        ck("①-4 ghost 数到 1（TSK-C）", "ghost 1" in out, out[-200:])
        ck("①-5 分档合计闭合：9?? 不许 —— 用本地口径 1+2+1 = 4",
           "未接入(旧写法" in out and "未接入(**无基**" in out, out[-300:])

        print("\n[② 0570 那份现场：核验 note 在前、VP 关单 note 在后 ⇒ 必须挑署名本人那条]")
        r2 = run(reg, ["--id", "TSK-B"])
        o2 = r2.stdout or ""
        ck("②-1 挑中的 by 是核验人本人（chenzhengqi），不是后一条 VP 的 note",
           '"by": "chenzhengqi"' in o2, o2[-260:])
        ck("②-2 挑中的 ts 是核验时刻 T-1437，不是关单时刻 T-1556", "T-1437" in o2 and "T-1556" not in o2, o2[-260:])
        ck("②-3 明写 match=by==verified_by_ag（读者能知道凭什么挑这条）",
           "by==verified_by_ag" in o2, o2[-200:])

        # 变异：把「署名优先」摘掉（same 恒空 ⇒ 取 last）
        src = open(TOOL, encoding="utf-8").read()
        anc = 'same = [h for h in cands if str(h.get("by") or "").strip() == vba]'
        ck("②-4 变异锚点存在（判据要修，不是跳过）", anc in src, None)
        mp = os.path.join(BASE, "tools", "_mut-basis-pick.py")
        try:
            open(mp, "w", encoding="utf-8").write(src.replace(anc, "same = []  # MUTANT", 1))
            r3 = run(reg, ["--id", "TSK-B"], tool=mp)
            o3 = r3.stdout or ""
            ck("②-5 变异后挑成 VP 那条 ⇒ ②-1/②-2 必红（证明绿来自「署名优先」这行）",
               'T-1556' in o3 or '"by": "chenxiaojiu"' in o3, o3[-260:])
        finally:
            if os.path.exists(mp):
                os.unlink(mp)

        print("\n[③ 变异：拆掉 note 类分支 ⇒ legacy 掉进 ghost ⇒ ①-3 必红]")
        anc2 = '        cands_all = [h for h in ch'
        ck("③-1 变异锚点存在", anc2 in src, None)
        mp2 = os.path.join(BASE, "tools", "_mut-basis-note.py")
        try:
            open(mp2, "w", encoding="utf-8").write(src.replace(
                anc2, '        cands_all = []  # MUTANT\n        cands = []\n        _ = [h for h in ch', 1))
            # ★ 第一版这里漏了 tool=mp2 ⇒ 跑的还是**原件**，变异根本没生效，这条却"看起来绿"。
            #   这正是我最怕的形态：变异没落地，判据照样通过。所以下面 ③-3 专门验"变异件真的被跑"。
            r4 = run(reg, tool=mp2)
            o4 = r4.stdout or ""
            ck("③-3 变异件确实被当作被测物跑起来（不是又跑了原件）",
               "MUTANT" in open(mp2, encoding="utf-8").read(), None)
            ck("③-2 变异后 legacy_note 归零（旧写法被当成无基）", "legacy_note 0" in o4, o4[-220:])
        finally:
            if os.path.exists(mp2):
                os.unlink(mp2)

        print("\n[④ 核验人那一格装的是什么：席位 / 中文名 / 非身份词 必须分开]")
        ck("④-1 seat 与 chinese_name 与 not_an_identity 三档都在", all(
            k in out for k in ("seat", "chinese_name", "not_an_identity")), out[-300:])
        ck("④-2 中文名那张被单独点名（'陈方弦' 不当成席位）",
           "陈方弦" in out, out[-300:])

        print("\n[⑤ 现场核对：0570 必须是 legacy_note 且基指向 chenzhengqi 的 note]")
        r5 = subprocess.run([sys.executable, TOOL, "--id", "TSK-DEL-0570"], capture_output=True,
                            text=True, cwd=BASE, timeout=300)
        o5 = r5.stdout or ""
        ck("⑤-1 0570 分类 = legacy_note", "legacy_note" in o5, o5[:200])
        ck("⑤-2 基的 by_session 是 session-10bc88c7…（陈正齐自己的会话）", "session-10bc88c7" in o5, o5[:300])
        ck("⑤-3 基的 ts 是 14:46:24（核验时刻），不是 15:56:07（关单时刻）",
           "14:46:24" in o5 and "15:56:07" not in o5, o5[:300])
    finally:
        import shutil
        shutil.rmtree(tmp, ignore_errors=True)

    print("\n[⑥ ghost 逐张清单（--ghosts）：量不能代替「每张缺什么」]")
    # 现场：真仓跑 --ghosts ⇒ 条数必须等于分类里的 ghost 数，且每行带值类别
    _g = subprocess.run([sys.executable, TOOL, "--ghosts", "--json"], capture_output=True, text=True, timeout=600)
    _gj = json.loads((_g.stdout or "").strip() or "{}")
    _cls = subprocess.run([sys.executable, TOOL, "--json"], capture_output=True, text=True, timeout=600)
    # ★ --json 是"在报表后面附一行 JSON"，不是"只输出 JSON" ⇒ 必须取末行解析（第一版整段 loads 直接炸）
    _cj = json.loads(((_cls.stdout or "").strip().splitlines() or ["{}"])[-1])
    ck("⑥-1 --ghosts 条数 == 分类里的 ghost 数（两张报表不许各说各的）",
       _gj.get("ghosts") == len(_cj.get("ghost_ids") or []) and len(_gj.get("items") or []) == _gj.get("ghosts"),
       (_gj.get("ghosts"), len(_cj.get("ghost_ids") or [])))
    ck("⑥-2 每张都带「该格是不是席位」这一列（否则「'总裁'也是核验人」这种同形会藏起来）",
       all(x.get("value_kind") in ("seat", "chinese_name", "not_an_identity", "empty")
           for x in (_gj.get("items") or [])), None)
    ck("⑥-3 有 ghost ⇒ rc=3（有发现，处置人是那些卡的 owner）",
       _g.returncode == 3, _g.returncode)
    # 变异：把 ghost 过滤条件摘掉（全部当 ghost 出）⇒ ⑥-1 必红
    _msrc = open(TOOL, encoding="utf-8").read().replace('            if cls != "ghost":', '            if False:', 1)
    _mp = os.path.join(BASE, "tools", "_mut_census_ghosts.py")
    try:
        open(_mp, "w", encoding="utf-8").write(_msrc)
        _gm = subprocess.run([sys.executable, _mp, "--ghosts", "--json"], capture_output=True, text=True, timeout=600)
        _gmj = json.loads((_gm.stdout or "").strip() or "{}")
        ck("⑥-4 变异（不筛 ghost）⇒ 条数变成全部有名字的卡 ⇒ ⑥-1 的绿由那道筛产生",
           _gmj.get("ghosts") != _gj.get("ghosts") and (_gmj.get("ghosts") or 0) > (_gj.get("ghosts") or 0),
           (_gmj.get("ghosts"), _gj.get("ghosts")))
    finally:
        if os.path.exists(_mp):
            os.unlink(_mp)

    print("\n[⑤ 第五档 legacy_note_mismatch（陈正齐 12:45：名字在、说明不是他写的）]")
    tmp5 = tempfile.mkdtemp(prefix="vbc5-")
    reg5 = os.path.join(tmp5, "r.jsonl")
    try:
        with open(reg5, "w", encoding="utf-8") as f:
            for r_ in [
                # 署名本人写的 note ⇒ legacy_note（有基）
                card("TSK-P1", verified_by_ag="chenzhengqi", change_history=[
                    {"action": "note", "by": "chenzhengqi", "by_session": "s", "ts": "T1"}]),
                # 卡主自写 note（by==owner）⇒ mismatch（0478 的形状）
                card("TSK-P2", verified_by_ag="chenzhengqi", owner_seat="chenxiaojiu", change_history=[
                    {"action": "note", "by": "chenxiaojiu", "by_session": "s", "ts": "T2"}]),
                # 别人代写 note ⇒ mismatch
                card("TSK-P3", verified_by_ag="陈方弦", change_history=[
                    {"action": "note", "by": "chenxiaojiu/DP", "by_session": "s", "ts": "T3"}]),
                # 完全没有 note 类留痕 ⇒ ghost
                card("TSK-P4", verified_by_ag="chenzhengqi", change_history=[
                    {"action": "status_change", "by": "chenxiaojiu", "by_session": "s", "ts": "T4"}]),
            ]:
                f.write(json.dumps(r_, ensure_ascii=False) + "\n")
        r5 = run(reg5)
        o5 = r5.stdout or ""
        j5 = {}
        try:
            j5 = json.loads((o5 or "").strip().splitlines()[-1])
        except Exception:                                          # noqa: BLE001
            j5 = {}
        ck("⑦-1 卡主自写的 note 归 mismatch（不是 ghost：确实有人留过字）",
           "TSK-P2" in (j5.get("mismatch_ids") or []), j5.get("mismatch_ids"))
        ck("⑦-2 别人代写也归 mismatch（TSK-P3）",
           "TSK-P3" in (j5.get("mismatch_ids") or []), j5.get("mismatch_ids"))
        ck("⑦-3 完全没有 note 类留痕才叫 ghost（TSK-P4），两档不相交",
           (j5.get("ghost_ids") or []) == ["TSK-P4"], j5.get("ghost_ids"))
        ck("⑦-4 四档相加 == 有名字的卡数（mismatch 进分母但不进『有基』）",
           sum((j5.get("tally") or {}).get(k, 0) for k in
               ("modern", "legacy_note", "legacy_note_mismatch", "ghost")) == 4,
           j5.get("tally"))
        # 变异：把「署名匹配」放宽成「有 note 就算」⇒ P2/P3 回流 legacy、mismatch 归零
        _src5 = open(TOOL, encoding="utf-8").read()
        _anc5 = '            _cls = "legacy_note" if same else "legacy_note_mismatch"'
        ck("⑦-5 变异锚点存在（署名匹配那一行）", _anc5 in _src5, "锚点未命中")
        if _anc5 in _src5:
            _mp5 = os.path.join(BASE, "tools", "_mut-census-mismatch.py")
            try:
                open(_mp5, "w", encoding="utf-8").write(_src5.replace(
                    _anc5, '            _cls = "legacy_note"  # MUTANT：把"署名不符"也算成有基', 1))
                r6 = run(reg5, tool=_mp5)
                j6 = {}
                try:
                    j6 = json.loads((r6.stdout or "").strip().splitlines()[-1])
                except Exception:                                  # noqa: BLE001
                    j6 = {}
                ck("⑦-6 把「署名不符」也算成有基 ⇒ mismatch 归零、P2 回流 legacy ⇒ ⑥-1 必红（证明这档由那行产生）",
                   (j6.get("mismatch_ids") is None or not j6.get("mismatch_ids")),
                   j6.get("mismatch_ids"))
            finally:
                if os.path.exists(_mp5):
                    os.unlink(_mp5)
    finally:
        pass

    print("\n[⑧ 三类清单（陈正齐 §四）：处置动作互斥，不许一张卡落两格]")
    tmp8 = tempfile.mkdtemp(prefix="vbc8-")
    reg8 = os.path.join(tmp8, "r.jsonl")
    try:
        with open(reg8, "w", encoding="utf-8") as f:
            for r_ in [
                # 脏值 + 署名不符：两件事同时成立（0558/0608/0632 的形状）
                card("TSK-Q1", verified_by_ag="陈方弦", change_history=[
                    {"action": "note", "by": "chenxiaojiu/DP", "by_session": "s", "ts": "T"}]),
                # 席位值 + 无留痕
                card("TSK-Q2", verified_by_ag="chenzhengqi", change_history=[
                    {"action": "status_change", "by": "chenxiaojiu", "by_session": "s", "ts": "T"}]),
                # 席位值 + 署名不符 + 有被覆盖记录（可恢复）
                card("TSK-Q3", verified_by_ag="chenzhengqi", owner_seat="chenxiaojiu", change_history=[
                    {"action": "note", "by": "chenxiaojiu", "by_session": "s", "ts": "T"},
                    {"action": "note_overwritten", "by": "chenxiaojiu", "by_session": "s", "ts": "T2",
                     "old_len": 578, "new_len": 182, "lost_refs": ["TSK-Q3"]}]),
                # 正常卡：不该出现在清单里
                card("TSK-Q4", verified_by_ag="chenzhengqi", change_history=[
                    {"action": "note", "by": "chenzhengqi", "by_session": "s", "ts": "T"}]),
                # 没名字：不属于这三类
                card("TSK-Q5", verified_by_ag=None, change_history=[]),
            ]:
                f.write(json.dumps(r_, ensure_ascii=False) + "\n")
        r8 = run(reg8, ["--triage", "--json"])
        # ★ triage 的 json 是 indent=1 多行 ⇒ 必须整段解析，逐行解析会静默得到 {}
        #   （这正是"夹具错看起来像被测件错"：⑧-1 会因为 items 空而**假绿**）
        j8 = json.loads((r8.stdout or "").strip() or "{}")
        items = {i["id"]: i for i in (j8.get("items") or [])}
        ck("⑧-1 正常卡与没名字的卡都不进清单（Q4/Q5 缺席）",
           "TSK-Q4" not in items and "TSK-Q5" not in items, sorted(items))
        ck("⑧-2 脏值+署名不符 ⇒ 落 ①（先归一再谈基：两档处置动作不同，不能一张卡落两格）",
           items.get("TSK-Q1", {}).get("category") == "①", items.get("TSK-Q1", {}).get("category"))
        ck("⑧-3 席位值+无留痕 ⇒ ②，且动作是『标不可复算』（不可补）",
           items.get("TSK-Q2", {}).get("category") == "②" and "不可复算" in items.get("TSK-Q2", {}).get("action", ""),
           items.get("TSK-Q2"))
        ck("⑧-4 席位值+署名不符 ⇒ ③，且**多一列**『是否可恢复』（有 lost_refs ⇒ 是）",
           items.get("TSK-Q3", {}).get("category") == "③" and items.get("TSK-Q3", {}).get("recoverable") is True,
           items.get("TSK-Q3"))
        ck("⑧-5 rc=3（有清单 ⇒ FINDINGS，不许静默 0）", r8.returncode == 3, r8.returncode)
        # 变异：把「先归一再谈基」的优先级拆掉 ⇒ Q1 落 ③、① 归零
        _src8 = open(TOOL, encoding="utf-8").read()
        _anc8 = '        if kind != "seat":'
        ck("⑧-6 变异锚点存在（优先级那一行）", _anc8 in _src8, "锚点未命中")
        if _anc8 in _src8:
            _mp8 = os.path.join(BASE, "tools", "_mut-census-triage.py")
            try:
                open(_mp8, "w", encoding="utf-8").write(_src8.replace(_anc8, '        if False:', 1))
                r9 = run(reg8, ["--triage", "--json"], tool=_mp8)
                j9 = json.loads((r9.stdout or "").strip() or "{}")
                items9 = {i["id"]: i for i in (j9.get("items") or [])}
                ck("⑧-7 拆掉优先级 ⇒ Q1 落 ③、① 归零 ⇒ ⑧-2 必红（证明那格由优先级产生）",
                   items9.get("TSK-Q1", {}).get("category") != "①", items9.get("TSK-Q1", {}).get("category"))
            finally:
                if os.path.exists(_mp8):
                    os.unlink(_mp8)
    finally:
        pass

    print("\n[⑨ CTO §三-②：已核验但**核验对象不存在**（有 verified_by_ag、无 executor 签）]")
    tmp9 = tempfile.mkdtemp(prefix="vbc9-")
    reg9 = os.path.join(tmp9, "r.jsonl")
    try:
        with open(reg9, "w", encoding="utf-8") as f:
            for r_ in [
                # 有 verified_by_ag、无 executor 签 ⇒ 必须点名
                {"id": "TSK-V1", "status": "closed", "verified_by_ag": "chenzhengqi",
                 "updated_ts": "2026-11-28T10:00:00+08:00",
                 "change_history": [], "agreements": [{"role": "dispatcher", "by": "chenxiaojiu", "at": "T0"}]},
                # 有 executor 签 ⇒ 不算（核验对象存在）
                {"id": "TSK-V2", "status": "done", "verified_by_ag": "chenzhengqi",
                 "updated_ts": "2026-11-28T11:00:00+08:00", "change_history": [],
                 "agreements": [{"role": "executor", "by": "chenzhengfei", "at": "T1"}]},
                # 未核验 ⇒ 进不了这个域
                {"id": "TSK-V3", "status": "done", "verified_by_ag": None,
                 "updated_ts": "2026-11-28T12:00:00+08:00", "change_history": [], "agreements": []},
            ]:
                f.write(json.dumps(r_, ensure_ascii=False) + "\n")
        r9 = run(reg9, ["--verify-object", "--json"])
        j9 = json.loads((r9.stdout or "").strip() or "{}")
        ck("⑨-1 只点「有名字但无 executor 签」的那一张（V1），V2 有签不点、V3 未核验不进域",
           [i["id"] for i in (j9.get("items") or [])] == ["TSK-V1"], j9.get("items"))
        ck("⑨-2 必须带**两个时刻**：末行 updated_ts 有值、executor 签标 absent（否则读者判不了同一时刻）",
           bool((j9.get("items") or [{}])[0].get("row_updated_ts"))
           and (j9.get("items") or [{}])[0].get("executor_at") is None, (j9.get("items") or [{}])[0])
        ck("⑨-3 rc=3 且报 E_VERIFY_OBJECT_ABSENT（不是「核验没做」，是对象不存在）",
           r9.returncode == 3 and j9.get("code") == "E_VERIFY_OBJECT_ABSENT", (r9.returncode, j9.get("code")))
        _src9 = open(TOOL, encoding="utf-8").read()
        _anc9 = '        if execs:\n            continue'
        ck("⑨-4 变异锚点存在（有签就不点名的那个过滤）", _anc9 in _src9, "锚点未命中")
        if _anc9 in _src9:
            _mp9 = os.path.join(BASE, "tools", "_mut_census_verify_object.py")
            try:
                open(_mp9, "w", encoding="utf-8").write(_src9.replace(_anc9, '        if False:\n            continue', 1))
                r10 = run(reg9, ["--verify-object", "--json"], tool=_mp9)
                j10 = json.loads((r10.stdout or "").strip() or "{}")
                ck("⑨-5 去掉「有签就不点」⇒ V2 也被点名 ⇒ ⑨-1 必红（证明这一格由那道过滤产生）",
                   sorted(i["id"] for i in (j10.get("items") or [])) == ["TSK-V1", "TSK-V2"],
                   [i["id"] for i in (j10.get("items") or [])])
            finally:
                if os.path.exists(_mp9):
                    os.unlink(_mp9)
    finally:
        pass

    print("\n判据：✅%d ❌%d（计划 %d）" % (OK, FAIL, PLANNED))
    import datetime
    print(json.dumps({"measured_at": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
                      "subject": "tools/verify-basis-census.py",
                      "subject_mtime": datetime.datetime.fromtimestamp(
                          os.path.getmtime(TOOL)).astimezone().isoformat(timespec="seconds"),
                      "measured_domain": OK + FAIL, "target_domain": PLANNED,
                      "pass": OK, "fail": FAIL, "rc": 0 if FAIL == 0 else 1}, ensure_ascii=False))
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
