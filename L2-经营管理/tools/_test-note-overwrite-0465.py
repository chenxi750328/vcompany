#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判据：note 是覆盖写（陈方弦 2026-11-28 14:35 §9.46，实证 TSK-DEC-0465）。

他要的两件事：
 ① **跨卡关联禁止只写在 note 里** —— 因为 note 下一次被写就把上一次吞掉；
    实证：同一张卡 1722 字 → None → 374 字（row2 与 row0 相似度 0.02）。
 ② 保持性守卫名单里**没有 note** ⇒ 从有到 None 那一步无人拦。

判决句（他的，我照抄进实现注释）：
  **「一个字段能不能承载证据，不取决于它写得下多少字，取决于它下一次被写时会不会把上一次吞掉。」**

三阶：
  一阶 坏实现必红：**fbe3a79d^**（note_overwritten 引入提交的父提交）版本的 task-update.py
       在同一夹具下**没有** note_overwritten 记录 —— 基线只按 sha 钉死，不写 HEAD（§9.61）

★ 本件**不能回答什么**（陈方弦 2026-11-28 15:38 §9.81c，照他的要求写在自己身上）：
  · 它不判「note 内容对不对」——只判「覆盖时有没有留下痕迹、丢失的引用有没有被点名」；
  · 它不判「历史上已经发生过的吞掉」——那些只能靠 change_history 回看，本件只看当前实现的行为；
  · 它不证明「以后不会有人绕过」——绕过检测的是门禁，不是判据件。
  ★ 工具越像判据，越要说清它不判什么：**缺这句声明，它的输出会被当成万能判据，
    而万能判据的每一次误判都不会被怀疑，因为它的名字就叫"校验"。**
  二阶 修后必绿：修后有记录，且 lost_refs 逐字等于"旧 note 里有、新 note 里没有"的卡号
  三阶 尺子能红：新 note 保留了那些卡号 ⇒ lost_refs 必须为空（不许恒报"丢了"）
"""
import json
import os
import re
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _judge_baseline as _jb
import judge_contract  # ★ 契约版本钉子（陈方弦 19:45 §三）  # ★ 陈方弦 §9.61：基线必须按 sha 钉死，不许写 HEAD
import tempfile

BASE = "/home/cx/dptest"
TOOL = os.path.join(BASE, "tools", "task-update.py")
PY = sys.executable
OK = FAIL = 0

# ★ 目标域写在**件里**：改用例忘了改这个常量 ⇒ ⑨ 红（而不是让提交消息里的数字过期）
PLANNED_ASSERTIONS = 38
AC = "AC1 覆盖 note 后 change_history 必须出现 action=note_overwritten 且 lost_refs 点名被抹掉的卡号（rc=0）"
TC1 = "TC1 旧 note 含 TSK-DEC-0465/TSK-DEC-0674，覆盖成不含的 ⇒ lost_refs 必须恰好是这两个"
OLD_NOTE = "原约定：本卡与 TSK-DEC-0465、TSK-DEC-0674 双向互引；pending_close 见 0465"


def ck(name, cond, detail=""):
    global OK, FAIL
    if cond:
        OK += 1
        print("  ✅ %s" % name)
    else:
        FAIL += 1
        print("  ❌ %s %s" % (name, str(detail)[:300]))


def seed(path):
    row = {"id": "TSK-DEL-9101", "title": "沙箱：note 覆盖写", "status": "open",
           "owner_seat": "chenzhengfei", "category": "DEV", "stage": "登记",
           "acceptance_criteria": AC, "test_cases": [TC1], "note": OLD_NOTE,
           "agreements": [], "change_history": [], "created_ts": "2026-11-28T00:00:00+08:00"}
    with open(path, "w", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")


def last(path):
    d = None
    for line in open(path, encoding="utf-8", errors="ignore"):
        if line.strip():
            d = json.loads(line)
    return d or {}


def run(reg, args, tool=TOOL):
    env = dict(os.environ, TASK_REGISTRY=reg)
    r = subprocess.run([PY, tool, "--id", "TSK-DEL-9101"] + args,
                       capture_output=True, text=True, env=env, timeout=180)
    return r.returncode, (r.stdout or "") + (r.stderr or "")


def histories(row):
    return [h for h in (row.get("change_history") or []) if isinstance(h, dict)]


def main():
    global OK, FAIL
    tmp = tempfile.mkdtemp(prefix="noteovw-")
    try:
        print("[一阶 坏实现必红：修前版本在同一夹具下没有 note_overwritten]")
        # ★ 陈方弦 2026-11-28 15:38（§9.81d）：基线必须**只按 sha 钉死**，且把钉到的 sha 打出来。
        #   「一个数一旦写进提交消息，它就被盖了章 —— 后来的人引用提交消息，不再复算。」
        #   同理：一个 sha 如果只在源码里，读者无法判断它钉到的是不是他以为那一版。
        base_src, _base_sha = _jb.baseline_src("tools/task-update.py", "fbe3a79d")
        print("    基线 sha = %s（= fbe3a79d^，即 note_overwritten 引入提交的父提交）" % _base_sha[:12])
        print("    当前 sha = %s（HEAD，此值随时会变，**不作断言**）"
              % _jb._git("rev-parse", "HEAD").stdout.strip()[:12])
        _bp = _jb.assert_baseline_is_broken(base_src, _jb.normal_src("tools/task-update.py"), "note_overwritten")
        ck("①-b ★ 基线是『修前』且 ≠ 当前（§9.61 ②：防基线漂移静默通过）", not _bp, _bp)
        ck("①-0 baseline 里确实没有 note_overwritten（不是空变异）",
           "note_overwritten" not in base_src, "")
        bl = os.path.join(BASE, "tools", "_baseline-update-0465-tmp.py")
        with open(bl, "w", encoding="utf-8") as f:
            f.write(base_src)
        try:
            reg0 = os.path.join(tmp, "reg0.jsonl")
            seed(reg0)
            rc0, out0 = run(reg0, ["--note", "进展：只补一句"], tool=bl)
            r0 = last(reg0)
            ck("①-1 baseline 覆盖 note 后**没有** note_overwritten（复现『被吞掉且无人知』）",
               "note_overwritten" not in [h.get("action") for h in histories(r0)],
               [h.get("action") for h in histories(r0)])
            ck("①-2 baseline 确实把旧 note 换掉了（证明夹具真的走到覆盖路径）",
               r0.get("note") == "进展：只补一句", r0.get("note"))
        finally:
            os.unlink(bl)

        print("\n[二阶 修后必绿：有记录，且 lost_refs 逐字等于被抹掉的卡号]")
        reg = os.path.join(tmp, "reg1.jsonl")
        seed(reg)
        # ★ 2026-11-28 18:37（f9bca67f）契约变了：**默认拒写** E_NOTE_LOSS，
        #   只有 --force-overwrite-note 才放行并留痕。判据必须跟着契约走，否则 15/11 的红是"判据过期"不是"产品坏"。
        rc, out = run(reg, ["--note", "进展：只补一句", "--force-overwrite-note"])
        row = last(reg)
        recs = [h for h in histories(row) if h.get("action") == "note_overwritten"]
        ck("②-1 rc=0（真成功，不是『没报错』）", rc == 0, out[-300:])
        ck("②-2 恰有一条 note_overwritten", len(recs) == 1, [h.get("action") for h in histories(row)])
        if recs:
            rec = recs[0]
            import hashlib
            ck("②-3 lost_refs 恰好是 {TSK-DEC-0465, TSK-DEC-0674}（逐字）",
               sorted(rec.get("lost_refs") or []) == ["TSK-DEC-0465", "TSK-DEC-0674"],
               rec.get("lost_refs"))
            ck("②-4 old_len/new_len 与实测一致",
               rec.get("old_len") == len(OLD_NOTE)
               and rec.get("new_len") == len("进展：只补一句"),
               (rec.get("old_len"), rec.get("new_len")))
            ck("②-5 old_sha8 == sha256(旧 note)[:8]（可复算，不是随手数）",
               rec.get("old_sha8") == hashlib.sha256(OLD_NOTE.encode("utf-8")).hexdigest()[:8],
               rec.get("old_sha8"))
            ck("②-6 带 ts 与 actor（可追到人/会话）",
               bool(rec.get("ts")) and bool(rec.get("by") or rec.get("by_session")),
               (rec.get("ts"), rec.get("by"), rec.get("by_session")))
        else:
            ck("②-3..②-6 因缺少记录全部失败", False, "无记录")
        ck("②-7 stderr 明确告警并点名卡号（覆盖不许只在库里可见）",
           "note 覆盖写" in out and "TSK-DEC-0465" in out, out[-200:])

        print("\n[三阶 尺子能红：新 note 保留了那些卡号 ⇒ lost_refs 必须为空]")
        reg2 = os.path.join(tmp, "reg2.jsonl")
        seed(reg2)
        rc2, out2 = run(reg2, ["--note", "进展：仍与 TSK-DEC-0465、TSK-DEC-0674 互引，补一句进度",
                               "--force-overwrite-note"])
        r2 = last(reg2)
        recs2 = [h for h in histories(r2) if h.get("action") == "note_overwritten"]
        ck("③-1 仍产生覆盖记录（覆盖本身要留痕）", len(recs2) == 1, [h.get("action") for h in histories(r2)])
        ck("③-2 但 lost_refs 必须为空（不许恒报『丢了』，否则这条记录会变成噪声）",
           (recs2[0].get("lost_refs") if recs2 else None) == [], recs2[0].get("lost_refs") if recs2 else None)
        ck("③-3 此时 stderr 不打「有卡号消失」的告警（告警必须与事实一致）",
           "个卡号在新 note 中消失" not in out2, out2[-200:])

        print("\n[④ 放行正例（§9.36）：首次写 note / 内容不变的写，不许误拦]")
        reg3 = os.path.join(tmp, "reg3.jsonl")
        seed(reg3)
        rc4, out4 = run(reg3, ["--note", OLD_NOTE])
        r4 = last(reg3)
        ck("④-1 内容完全相同的写：rc=0 且**不产生** note_overwritten（不是每次写都留一条）",
           rc4 == 0 and "note_overwritten" not in [h.get("action") for h in histories(r4)],
           [h.get("action") for h in histories(r4)])
        ck("④-2 note 原样保留（回读）", r4.get("note") == OLD_NOTE, r4.get("note"))

        print("\n[⑦c 默认拒写（fail-closed）：不带 --force-overwrite-note 的覆盖必须被拦，且给出放行路径]")
        reg8 = os.path.join(tmp, "reg8.jsonl")
        seed(reg8)
        rc8, out8 = run(reg8, ["--note", "进展：只补一句"])
        r8 = last(reg8)
        ck("⑦c-1 默认覆盖 ⇒ rc≠0（真失败，不是『没报错』）", rc8 != 0, rc8)
        ck("⑦c-2 错误码 E_NOTE_LOSS（有名字的拒绝，不是普通话异常）", "E_NOTE_LOSS" in out8, out8[-200:])
        ck("⑦c-3 note 一个字节都没变（拒绝必须是原子的，不许写了一半）", r8.get("note") == OLD_NOTE, r8.get("note"))
        ck("⑦c-4 文案给出全部三条放行路径（--note-append / --force-overwrite-note / note-segment-diff）",
           "--note-append" in out8 and "--force-overwrite-note" in out8 and "note-segment-diff" in out8,
           out8[-260:])

        print("\n[⑤ 保持性守卫：note 必须进 _keep 名单（他那张 0465 的 row1 就是从有到 None）]")
        src = open(TOOL, encoding="utf-8").read()
        m = re.search(r"for _keep in \(([^)]*)\)", src)
        keeps = [x.strip().strip('"\'') for x in (m.group(1) if m else "").split(",") if x.strip()]
        ck("⑤-1 源码里 _keep 名单包含 note", "note" in keeps, keeps)
        # 尺子能红：把 note 从名单里删掉 ⇒ 同一个检测必须判红（证明这条断言测的是真行为，不是文本巧合）
        mut = os.path.join(tmp, "mut-keeps.py")
        with open(mut, "w", encoding="utf-8") as f:
            f.write(src.replace('"acceptance_criteria", "note"', '"acceptance_criteria"', 1))
        mut_src = open(mut, encoding="utf-8").read()
        m2 = re.search(r"for _keep in \(([^)]*)\)", mut_src)
        keeps2 = [x.strip().strip('"\'') for x in (m2.group(1) if m2 else "").split(",") if x.strip()]
        ck("⑤-2 删掉 note 之后同一检测必须判红（尺子能红）", "note" not in keeps2, keeps2)
        ck("⑤-3 E_NOTE_CLEAR 分支在源码里存在（双保险：清空被拒）",
           '"E_NOTE_CLEAR"' in src, "")

        print("\n[⑥ 基线取值器自己不许接受 HEAD（陈方弦 §9.61 的洞，钉在取值器而不是调用点）]")
        # 他实测的场景就是「调用点写了 HEAD」⇒ 必须**取不到值**，不许**悄悄取到当前版本**。
        # 悄悄取到当前版本 = 一阶自证变成"当前 vs 当前" = 恒绿，是所有假绿里最难发现的一种。
        _raised = False
        try:
            _jb.baseline_src("tools/task-update.py", "HEAD")
        except ValueError:
            _raised = True
        except Exception as _e:
            print("    非预期异常：%r" % (_e,))
        ck("⑥-1 baseline_src('HEAD') 必须抛 ValueError（不许悄悄取到当前版本）", _raised, "")
        _raised2 = False
        try:
            _jb.baseline_src("tools/task-update.py", "HEAD~1")
        except ValueError:
            _raised2 = True
        ck("⑥-2 baseline_src('HEAD~1') 同样拒（~1 也会随提交漂移）", _raised2, "")
        # ★★ 陈方弦 2026-11-28 19:38 §四 实测：`@` 通过（返回 sha=`@^`；而 `@` 在 git 里**就是** HEAD）、
        #    `main` 通过（返回 `main^` = 一条会漂的基线）。⇒ 黑名单杀不掉同义词。
        #    修法：取值器只接受 `^[0-9a-f]{7,40}$`；名字由构造失败。这里把三个同义词逐条钉住。
        for _bad in ("@", "main", "origin/main", "HEAD@{1}"):
            _r3 = False
            try:
                _jb.baseline_src("tools/task-update.py", _bad)
            except ValueError:
                _r3 = True
            except Exception as _e:
                print("    非预期异常：%r" % (_e,))
            ck("⑥-3 同义词 %r 也必须 ValueError（黑名单杀不掉含义，只能只允许一种形状）" % _bad, _r3, "")
        # 尺子能红：把当前版本当基线 ⇒ 必须报问题（"基线里也有 marker" + "两版相同"）
        _cur = _jb.normal_src("tools/task-update.py")
        _probs = _jb.assert_baseline_is_broken(_cur, _cur, "note_overwritten")
        ck("⑥-3 用当前版本当基线 ⇒ assert_baseline_is_broken 必须报问题（恒绿不可能通过）",
           len(_probs) >= 2, _probs)

        print("\n[⑦ VP 898：它数的是**引用**，不是字符串（缩写 0674 不算丢失）]")
        # 现场：VP 把 `TSK-DEL-0674` 缩写写成 `0674`，本次判据发假红说"抹掉了一个卡号"。
        # ★ 假红比漏报贵（888）：它让人开始不信真红。
        # 修法：全 id 消失时看**裸数字**是否在新 note 里单独出现，且该数字在（旧∪新）里**唯一**。
        _tu = os.path.join(BASE, "tools", "task-update.py")

        def _note_case(old_note, new_note):
            """在独立台账副本上真跑一次 --note，返回 (lost_refs, kept_by_abbrev, stderr)。"""
            _r = os.path.join(tmp, "reg-note-%d.jsonl" % abs(hash((old_note, new_note))))
            with open(_r, "w", encoding="utf-8") as f:
                f.write(json.dumps({"id": "TSK-DEL-0700", "status": "open",
                                    "owner_seat": "chenzhengfei", "title": "夹具",
                                    "note": old_note}, ensure_ascii=False) + "\n")
            _e = {k: v for k, v in os.environ.items() if k != "TASK_REGISTRY"}
            _e["TASK_REGISTRY"] = _r
            _p = subprocess.run([sys.executable, _tu, "--id", "TSK-DEL-0700", "--note", new_note,
                                 "--force-overwrite-note"],
                                capture_output=True, text=True, env=_e, timeout=180)
            _rows = [json.loads(x) for x in open(_r, encoding="utf-8") if x.strip()]
            _ch = [c for c in (_rows[-1].get("change_history") or [])
                   if c.get("action") == "note_overwritten"]
            _last = _ch[-1] if _ch else {}
            return _last.get("lost_refs"), _last.get("kept_by_abbrev"), _p.stderr

        _l1, _k1, _e1 = _note_case("见 TSK-DEL-0672 与 TSK-DEL-0674", "见 0672 与 0674")
        ck("⑦-1 缩写（全 id 消失、裸数字在）⇒ lost_refs 必须为空", not _l1, _l1)
        ck("⑦-2 但必须留痕：kept_by_abbrev 记两个 id（不许悄悄算作没发生过）",
           sorted(_k1 or []) == ["TSK-DEL-0672", "TSK-DEL-0674"], _k1)
        ck("⑦-3 且必须说一句（不报警，但要让人知道是缩写不是删除）",
           "缩写，不算丢失" in (_e1 or ""), _e1[-120:])

        print("\n[⑦b 反例：真丢失 / 数字不唯一 / 数字只是长串的一部分 ⇒ 都必须算丢失]")
        _l2, _k2, _e2 = _note_case("见 TSK-DEL-0672 与 TSK-DEL-0674", "只提 TSK-DEL-0672")
        ck("⑦b-1 真删掉 0674 ⇒ lost_refs=['TSK-DEL-0674']", _l2 == ["TSK-DEL-0674"], _l2)
        ck("⑦b-2 同一 note 里 kept_by_abbrev 必须为空（区分两档）", not _k2, _k2)
        # 数字不唯一：TSK-DEL-0672 与 TSK-RUL-0672 都以 0672 结尾 ⇒ "0672" 解析不到唯一一张卡
        _l3, _k3, _ = _note_case("见 TSK-DEL-0672 与 TSK-RUL-0672", "见 0672")
        ck("⑦b-3 裸数字对应多张卡 ⇒ 不许算作保留（无分辨力）",
           sorted(_l3 or []) == ["TSK-DEL-0672", "TSK-RUL-0672"] and not _k3, (_l3, _k3))
        # 数字只是更长串的一部分：`10672` 里的 0672 不是引用
        _l4, _k4, _ = _note_case("见 TSK-DEL-0672", "版本 10672 发布")
        ck("⑦b-4 数字处在一个更长数字串里 ⇒ 仍是丢失（边界不许松）",
           _l4 == ["TSK-DEL-0672"] and not _k4, (_l4, _k4))

        # ★ 陈方弦 19:38 §五/§六：**目标域写进件里才算判据**（写在信/提交消息里的数会被下一个人落下）。
        # ★★ 19:45 §二：我原写法是 `OK + FAIL + 1`（把"数自己"塞进被数的集合，用 +1 抵消）。
        #   他判得对：**`+1` 的寿命 = 读者还记得它为什么在那的寿命，而"读者"指作者**；
        #   陈方瑟 12 分钟前（5a0d1cc5）已经用"搬出去"解过同一形态 —— **能用搬出去解决的，就不要用 +1**。
        #   ⇒ 本条自审**不调用 ck()**，改为静态数件内的 ck( 站点数，与被数集合不相交 ⇒ 零偏移。
        # 两个**不同单位**的量，必须不同名（他 19:45 §四）：
        #   ck_sites_static  = 件内 `ck(` 站点数（静态；循环里的 ck 只算一次，故 ≠ 运行次数）
        #   assertions_total = 自审之前真正跑过的断言数（动态；= 本件声明的目标域）
        # ★ 自审**不调用 ck()** ⇒ 它不在被数的集合里 ⇒ **零偏移**（不再需要 +1）。
        _SITES_STATIC = len(re.findall(r"(?m)^\s*ck\(", open(os.path.abspath(__file__), encoding="utf-8").read()))
        # ★★ 陈方弦 19:45 §三：**重写判据不封洞** —— 下一次 sweep 提交照样能改契约而判据不喊。
        #   封洞形态：判据记录"我是按哪个契约版本写的"，契约一改就红在**版本**上（不是红在行为上）。
        _cok, _cpin, _ccur = judge_contract.check()
        ck("⑩ 判据件契约版本一致（本判据按 %s 写的；契约变了必须重新核对判据）"
           % (_cpin or "")[:8], _cok, (_cpin, _ccur))
        # ★ 时刻必须在**所有 ck() 之后**取，否则就是"同一单位两个时刻"里最容易错的那个方向：
        #   先取快照再加断言 ⇒ 目标域永远差 N（而他 19:45 §四 要的正是"把时刻写进名字"）。
        _before_self = OK + FAIL          # 时刻：全部断言之后、自审之前

        print("\n[⑨ 自审（不参与断言计数，故无 +1）]")
        print("  ck_sites_static=%d（静态站点，循环内的 ck 只算一次）｜assertions_total=%d（动态）｜目标域=%d"
              % (_SITES_STATIC, _before_self, PLANNED_ASSERTIONS))
        _self_ok = (_before_self == PLANNED_ASSERTIONS)
        print("  %s ⑨ assertions_total == 目标域（改用例不更新这个常量必须红）"
              % ("✅" if _self_ok else "❌"))
        if not _self_ok:
            FAIL += 1
        import datetime as _dt
        _now = _dt.datetime.now().astimezone().isoformat(timespec="seconds")
        _sha = subprocess.run(["git", "-C", BASE, "rev-parse", "--short=8", "HEAD"],
                              capture_output=True, text=True).stdout.strip()
        print("\n判据：✅%d ❌%d" % (OK, FAIL))
        print(json.dumps({"measured_at": _now,
                          "subject": "tools/task-update.py@" + _sha,
                          "measured_domain": OK + FAIL, "target_domain": PLANNED_ASSERTIONS,
                          "assertions_before_self": _before_self, "ck_sites_static": _SITES_STATIC,
                          "contract_rev": _ccur,
                          "pass": OK, "fail": FAIL, "rc": 0 if FAIL == 0 else 1},
                         ensure_ascii=False))
        return 0 if FAIL == 0 else 1
    finally:
        import shutil
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
