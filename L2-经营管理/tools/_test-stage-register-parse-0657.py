#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""TSK-DEL-0657 · stage 链「写成功却报失败」+ 重试自增 的判据套件。

缺陷（陈方弦 2026-11-28T05:51 报，我沙箱 100% 复现）：
    task-register.py 在 JSON **之前**打一行前言
    `[test-cases] 建单时按 acceptance_criteria 落 N 条用例（避免执行者无法自愈）`，
    而 classify_register_result 用 json.loads(整段 stdout) ⇒ 解析失败 ⇒ task_id=''，
    rc=0 仍走 registered 分支 ⇒ **先写队列行（task_id=''）→ 再 C22 报「找不到 id=」**
    ⇒ 使用方看到「写成功却报失败」去重试 ⇒ 每次多一条空 task_id 行 + 多一张重复卡
    （实测队列 376 行里空 task_id 98 行 = 26%，自我放大）。

三阶自证（R-20261211）：
    ① 坏实现必须红：A1 把**修复前**那一版 classify 拿回来跑同一段带前言的 stdout ⇒ 必须取不到 id
       ★ 2026-11-28 12:46 陈方弦实测：原来这里的负例基线写的是 `git show HEAD:`，
         而修复已经 commit（2948312f）⇒ **HEAD 就是修好的版本** ⇒ 负例永远取不到「失败」⇒ 恒红。
         他原话：「钉 HEAD 的负例，修完之后就自动失效。」更糟的是下面「取不到 ⇒ 不作判」那一支，
         会让它从「红」悄悄变「跳过」。
       ⇒ 基线钉死为修复前 sha：FIX_COMMIT 的父提交（2948312f^），并在断言里核对基线确实不含修法。
    ② 修好必须绿：A1 现版本同一输入 ⇒ 必须取到 id；A3 端到端 rc=0 且队列 1 行
    ③ 真故障仍红：A5 rc=1 校验失败仍判 rejected（不许因为解析变宽松被当成 duplicate/成功）

运行：python3 tools/_test-stage-register-parse-0657.py
"""
import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SUT = os.path.join(ROOT, "tools", "stage-president-item.py")

FAILS = []
OKS = []


def check(name, cond, detail=""):
    (OKS if cond else FAILS).append(name)
    print(("  ✅ " if cond else "  ❌ ") + name + (("　" + detail) if detail and not cond else ""))


def load_module(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


# task-register 的真实输出形状（前言 + 缩进 JSON），2026-11-28T12:37:51 实测原文
PREFACED = (
    "[test-cases] 建单时按 acceptance_criteria 落 1 条用例（避免执行者无法自愈）\n"
    + json.dumps({"success": True, "message": "已注册: TSK-DEC-0670",
                  "result": {"id": "TSK-DEC-0670", "category": "DEC"}},
                 ensure_ascii=False, indent=2)
    + "\n"
)


def main():
    sut = load_module(SUT, "_sut_stage_0657")

    # ---------- A1：带前言的 stdout 必须能取到 id；**修复前那一版**必须取不到（负例有牙） ----------
    got = sut.classify_register_result(0, PREFACED)
    check("A1 现版本：前言+JSON ⇒ task_id=TSK-DEC-0670 且 outcome=registered",
          got["task_id"] == "TSK-DEC-0670" and got["outcome"] == "registered", str(got))

    # ★ 负例基线必须是**修复前**，不能是 HEAD（陈方弦 2026-11-28 12:46）：
    #   用 HEAD 的话，修复一 commit 负例就恒红；而「取不到就跳过」那一支会让它从红变跳过。
    PRE_FIX_REV = "2948312f^"        # 2948312f = [TSK-DEL-0657] 修 stage 链写成功却报失败
    base_src = subprocess.run(["git", "show", "%s:tools/stage-president-item.py" % PRE_FIX_REV],
                              cwd=ROOT, capture_output=True, text=True)
    # ★ 陈方弦 2026-11-28 13:17 §二：原来**一处 rev 供两条判据用** ⇒ 基线错一次扣两分，
    #   读者会误判成"整个 git 访问坏了"。改法：一个基线只记一分，且失败即**跳过**依赖它的后续断言
    #   （不是"不作判"，而是"本条已红、后续不再重复计分"）。
    if base_src.returncode != 0:
        check("A1 反例：取不到修复前基线 %s（git show 失败）—— 判据无法证伪，按红处理"
              "（一处失败只记一分，不连带后续断言）" % PRE_FIX_REV,
              False, base_src.stderr[:120])
    else:
        # 基线自检：修复前那版**必须不含**新解析逻辑，否则说明基线选错了（钉到了修好的版本）
        check("A1 基线自检：%s 版不含 _extract_json_object（确保钉的是修前版本）" % PRE_FIX_REV,
              "_extract_json_object" not in base_src.stdout,
              "基线里已含新函数 ⇒ 钉错了版本，负例恒红且原因不是判据有牙")
        # 修复前那一版也会 import 同目录的兄弟模块（ruling-six-sections.py 等）⇒ 临时副本必须落在 tools/ 里
        tmp = os.path.join(ROOT, "tools", "_prefix-stage-0657-tmp.py")
        try:
            open(tmp, "w", encoding="utf-8").write(base_src.stdout)
            prefix_mod = load_module(tmp, "_prefix_stage_0657")
            bad = prefix_mod.classify_register_result(0, PREFACED)
            check("A1 反例：修复前那一版（%s）同一输入 ⇒ task_id 为空（证明这条判据改前是红的）" % PRE_FIX_REV,
                  bad["task_id"] == "", str(bad))
        finally:
            if os.path.exists(tmp):
                os.remove(tmp)

    # 纯 JSON（无前言）仍要能解析 —— 修法不许把正常形状弄坏
    pure = sut.classify_register_result(0, json.dumps({"success": True, "result": {"id": "TSK-X-1"}}))
    check("A1b 纯 JSON 不受影响 ⇒ task_id=TSK-X-1", pure["task_id"] == "TSK-X-1", str(pure))

    # ---------- A2：registered + 空 id 必须被守卫拦住 ----------
    check("A2 守卫：registered+空 id ⇒ 给出问题串（不许继续）",
          bool(sut.guard_registered_id("registered", "")), "")
    check("A2 守卫：registered+有 id ⇒ 放行",
          sut.guard_registered_id("registered", "TSK-DEC-0001") is None, "")
    check("A2 守卫：duplicate+空 id ⇒ 不归它管（避免误伤去重分支）",
          sut.guard_registered_id("duplicate", "") is None, "")

    # 顺序断言：守卫必须出现在「写 QUEUE 行」与「打成功标志」之前
    src = open(SUT, encoding="utf-8").read()
    i_guard = src.find("_guard = guard_registered_id(")
    # 正常路径的那次写（变量名 _qf）；lineage 预写是另一处，单独由 A2b 断言
    i_queue = src.find('open(QUEUE, "a", encoding="utf-8") as _qf')
    i_oklog = src.find('[stage] queued id={tsk_id}')
    check("A2 顺序：守卫调用在正常路径写 QUEUE 之前（先判断、后落盘）",
          0 <= i_guard < i_queue, "guard@%d queue@%d" % (i_guard, i_queue))
    # A2b：lineage 预写行（register 之前落盘）不得留下空 task_id
    check("A2b lineage 预写行带 task_id 兜底（rid），不再产出空 task_id 行",
          '"task_id": rid,' in src, "未找到 task_id 兜底")
    check("A2 顺序：守卫调用在成功标志之前",
          0 <= i_guard < i_oklog, "guard@%d oklog@%d" % (i_guard, i_oklog))

    # ---------- A3/A4：端到端（沙箱化 QUEUE / 台账） ----------
    tmpd = tempfile.mkdtemp(prefix="t0657-e2e-")
    q = os.path.join(tmpd, "queue.jsonl")
    open(q, "w").close()
    reg = os.path.join(tmpd, "registry.jsonl")
    open(reg, "w").close()
    env = dict(os.environ, STAGE_QUEUE=q,
               STAGE_PENDING=os.path.join(tmpd, "pending.json"),
               STAGE_FORMAT_FIX=os.path.join(tmpd, "fmt.jsonl"),
               TASK_REGISTRY=reg)
    note = ("【问题】沙箱复现：doc 无台账卡号时的 pipeline\n"
            "【背景】TSK-DEL-0657 判据套件\n"
            "【描述】仅用于机判\n【根因】前言使 json.loads 失败\n【措施】改取第一个 JSON 对象\n"
            "【影响】不裁会怎样：空 task_id 行按 26% 速度增长\n"
            "【要您裁】是否按此口径修 stage 链\n【决策建议】建议修\n"
            "【选项】\nA：按此口径修 stage 链，选完会发生什么：id 非空；执行人 陈正飞\n"
            "B：保持现状不动，选完会发生什么：空 id 行继续涨；执行人 陈小九")
    opts = json.dumps([
        {"label": "A：按此口径修 stage 链", "detail": "选完会发生什么：id 非空；执行人 陈正飞"},
        {"label": "B：保持现状不动", "detail": "选完会发生什么：空 id 行继续涨；执行人 陈小九"},
    ], ensure_ascii=False)
    cmd = [sys.executable, SUT, "--category", "GATE_SIGNOFF_GAP",
           "--doc", "rules/registry.json#R-20261219",
           "--title", "沙箱：无卡号 doc 的空 id 回归", "--options", opts,
           "--note", note, "--by", "chenzhengfei"]

    r1 = subprocess.run(cmd, cwd=ROOT, env=env, capture_output=True, text=True, timeout=180)
    rows1 = [json.loads(l) for l in open(q, encoding="utf-8") if l.strip()]
    check("A3 第一次上台 ⇒ rc=0（修前是 rc=20「写成功却报失败」）", r1.returncode == 0,
          "rc=%d %s" % (r1.returncode, (r1.stdout + r1.stderr)[-300:]))
    check("A3 第一次上台 ⇒ 队列恰好 1 行", len(rows1) == 1, "行数=%d" % len(rows1))
    check("A4 doc 无台账卡号 ⇒ 落盘 task_id 非空", bool((rows1[0].get("task_id") or "").strip()) if rows1 else False,
          str(rows1[:1]))
    check("A4 C22 落盘读回通过（options label 与入参一致）",
          "C22 落盘断言通过" in (r1.stdout + r1.stderr), "")

    r2 = subprocess.run(cmd, cwd=ROOT, env=env, capture_output=True, text=True, timeout=180)
    rows2 = [json.loads(l) for l in open(q, encoding="utf-8") if l.strip()]
    check("A3 第二次同一提案 ⇒ rc=10 duplicate（不是 20 也不是 0）", r2.returncode == 10,
          "rc=%d %s" % (r2.returncode, (r2.stdout + r2.stderr)[-200:]))
    check("A3 第二次不增行 ⇒ 队列仍 1 行（重试不再自增）", len(rows2) == 1, "行数=%d" % len(rows2))

    # ---------- A5：真故障仍红（不许因为解析变宽松被当成成功） ----------
    rej = sut.classify_register_result(
        1, json.dumps({"success": False, "message": "校验失败:\n  ❌ 缺少必填字段: ['channel']"},
                      ensure_ascii=False))
    check("A5 rc=1 校验失败 ⇒ rejected（不是 duplicate、不是 registered）",
          rej["outcome"] == "rejected" and rej["task_id"] == "", str(rej))
    dup = sut.classify_register_result(
        1, "[前言行]\n" + json.dumps({"success": False, "message": "已存在: TSK-DEC-0001"},
                                    ensure_ascii=False))
    check("A5b rc=1 去重命中（带前言）⇒ duplicate 且取到 id",
          dup["outcome"] == "duplicate" and dup["task_id"] == "TSK-DEC-0001", str(dup))
    bare = sut.classify_register_result(0, "完全不是 JSON 的 stdout")
    check("A5c rc=0 但 stdout 无 JSON ⇒ 守卫必须拦住（guard 非空）",
          bool(sut.guard_registered_id(bare["outcome"], bare["task_id"])), str(bare))

    # ---------- A6：队列写失败时，已注册的卡必须留下可见的半条痕迹 ----------
    # 陈方弦 2026-11-28 12:46 第③条：「跨两个文件的原子性，不能靠"后写的那个失败就不算数"来保证 ——
    # 先写的那个已经存在了。」实测该形态：台账有卡、队列无行（卡:队列 = 1:0）。
    # 处置（陈小九 55991744 落的实现）：失败分支在卡上追加 note 【stage_state=queue_failed】。
    # ★ 本断言就是给那段实现配的判据：**没有它，那段代码写错了也没人知道**。
    tmpd2 = tempfile.mkdtemp(prefix="t0657-qfail-")
    # 队列文件要「读得到、追加不了」：0444 ⇒ 去重读（exists+open r）正常，open(...,"a") 得 EACCES。
    # ★ 我第一版用「队列路径是个目录」—— 结果先撞上 existing_dedup_states() 里未加保护的读，
    #   报 IsADirectoryError 直接 traceback（rc=1），根本没走到追加失败那一支。
    #   那是另一处缺口（去重读没有退化路径），本套件不冒充修它，另行记录。
    q_bad = os.path.join(tmpd2, "queue-readonly.jsonl")
    open(q_bad, "w").close()
    os.chmod(q_bad, 0o444)
    reg2 = os.path.join(tmpd2, "registry.jsonl")
    open(reg2, "w").close()
    env2 = dict(os.environ, STAGE_QUEUE=q_bad,
                STAGE_PENDING=os.path.join(tmpd2, "pending.json"),
                STAGE_FORMAT_FIX=os.path.join(tmpd2, "fmt.jsonl"),
                TASK_REGISTRY=reg2)
    cmd2 = list(cmd)
    r6 = subprocess.run(cmd2, cwd=ROOT, env=env2, capture_output=True, text=True, timeout=180)
    out6 = r6.stdout + r6.stderr
    check("A6 队列不可写 ⇒ rc=22（不许 rc=0 假装上台成功）", r6.returncode == 22,
          "rc=%d %s" % (r6.returncode, out6[-300:]))
    check("A6 队列不可写 ⇒ 不打 `[stage] queued` 成功标志",
          "[stage] queued" not in out6, out6[-200:])
    rows6 = []
    if os.path.exists(reg2):
        rows6 = [json.loads(l) for l in open(reg2, encoding="utf-8") if l.strip()]
    check("A6 半条状态确认：台账里**确实**建了卡（先写的那个已经存在）", len(rows6) >= 1,
          "台账行数=%d" % len(rows6))
    last6 = {}
    for r in rows6:
        last6[r.get("id")] = r
    # ★★ 2026-11-29T12:58 判定：这条断言**过期了**（与实现的有意变更抵触，实测 HEAD 也红）。
    #   实现侧 00:56 的裁决（见 stage-president-item.py「机器通道成功 ⇒ 就是全部留痕，不再走 note 通道」）：
    #     **标记不得改写被标记对象的正文** ⇒ 痕迹只落 `stage_state` 字段 + change_history，
    #     note 保持原样。而 A6 仍在断言"note 里含这串" ⇒ 判据件还停在旧契约上。
    #   判据：**实现按新口径改了，判据件必须同步改；否则"标记按新口径正确落盘"与"根本没落盘"同红。**
    #   ⇒ 新契约三件一起断言（缺一件就退化成旧的两难）：
    #     ① 卡上 `stage_state == "queue_failed"`（机读字段，不靠字符串搜索）
    #     ② change_history 有该事件（人读历史）
    #     ③ **note 未被改写**（标记不得产生副作用）—— 这一条今晚之前没人钉过
    _last = (list(last6.values())[:1] or [{}])[0]
    marked = [d for d in last6.values() if str(d.get("stage_state") or "") == "queue_failed"]
    check("A6 已注册的卡 stage_state=queue_failed（机读字段，不靠搜正文）", len(marked) == 1,
          "带标记的卡=%d 张；末行 stage_state=%r" % (len(marked), _last.get("stage_state")))
    _orig_note = note
    check("A6b' 标记**不得**改写被标记对象的正文（note 保持原样或为空）",
          str(_last.get("note") or "") == "" or str(_last.get("note") or "") == _orig_note,
          "note 前缀=%r" % str(_last.get("note") or "")[:80])
    # A6c（TSK-DEL-0661 AC③ 原文口径）：change_history 里也必须能看到这串。
    # ★ 这条只有在标记放**最前**时才成立 —— task-update.py:1537 写 change_history 时只取 str(note)[:120]，
    #   追加在长 note 末尾的标记永远进不去（实测追加版 change_history 命中 0 条、row.note 命中 1 条）。
    ch_note = " ".join(json.dumps(h, ensure_ascii=False) for h in (list(last6.values())[:1] or [{}])[0].get("change_history") or [])
    ch_hit = [d for d in last6.values()
              if any("stage_state=queue_failed" in json.dumps(h, ensure_ascii=False)
                     for h in (d.get("change_history") or []))]
    check("A6c 卡末行 change_history 含 stage_state=queue_failed（标记必须在 str(note)[:120] 内）",
          len(ch_hit) == 1, "change_history 命中=%d 张；样本=%s" % (len(ch_hit), ch_note[:160]))

    # 顺序断言：落痕迹必须在 sys.exit(_emit("rejected", 22 ...)) **之前**，否则进程先退、痕迹永远不写
    src6 = open(SUT, encoding="utf-8").read()
    i_mark = src6.find("stage_state=queue_failed】上台时队列写入失败")
    i_exit = src6.find('sys.exit(_emit("rejected", 22', i_mark if i_mark > 0 else 0)
    check("A6 顺序：落痕迹在 exit(rc=22) 之前",
          0 <= i_mark < i_exit, "mark@%d exit@%d" % (i_mark, i_exit))

    # ---------- A6b：一阶自证（A6 必须有牙）----------
    # 把落痕那一行替换成空标记 ⇒ 同一条 run 只会「建卡、不落痕」，A6 的绿必须跟着变红。
    # 没有这一条，A6 可能只是"卡里本来就有那串字" —— 那叫巧合，不叫判据（R11）。
    src_all = open(SUT, encoding="utf-8").read()
    # ★★ 2026-11-29T13:00：原变异体换的是 `_mark` 的**文案**，而那条路径 00:56 已按裁决停用
    #   （机器通道成功即全部留痕，不再走 note）⇒ **变异落在死代码上，A6b 变成恒真**。
    #   这正是「判据件崩了」与「判据件恒真」同形的那种：改了实现，变异体悄悄失效。
    #   新变异：把**真的落痕调用**改成写一个不在枚举里的值 ⇒ 卡照建、rc 仍 22、但标记写不进去 ⇒ A6 必须红。
    mut = src_all.replace('"--mark-stage-state", "queue_failed",',
                          '"--mark-stage-state", "__no_trace__",', 1)
    tmpd3 = tempfile.mkdtemp(prefix="t0657-mut-")
    mut_path = os.path.join(ROOT, "tools", "_mut-stage-0657-tmp.py")
    reg3 = os.path.join(tmpd3, "registry.jsonl")
    open(reg3, "w").close()
    q3 = os.path.join(tmpd3, "queue-readonly.jsonl")
    open(q3, "w").close()
    os.chmod(q3, 0o444)
    env3 = dict(os.environ, STAGE_QUEUE=q3,
                STAGE_PENDING=os.path.join(tmpd3, "pending.json"),
                STAGE_FORMAT_FIX=os.path.join(tmpd3, "fmt.jsonl"),
                TASK_REGISTRY=reg3)
    try:
        open(mut_path, "w", encoding="utf-8").write(mut)
        cmd3 = list(cmd)
        cmd3[0] = sys.executable
        cmd3[1] = mut_path
        r7 = subprocess.run(cmd3, cwd=ROOT, env=env3, capture_output=True, text=True, timeout=180)
        rows7 = [json.loads(l) for l in open(reg3, encoding="utf-8") if l.strip()] if os.path.exists(reg3) else []
        # 谓词必须与 A6 一致（stage_state 字段 / change_history），否则变异体与判据各测各的
        marked7 = [d for d in rows7
                   if str(d.get("stage_state") or "") == "queue_failed"
                   or "stage_state=queue_failed" in json.dumps(d.get("change_history") or [], ensure_ascii=False)]
        check("A6b 变异体（落痕调用写不进去）⇒ 卡照建、rc 仍 22 但**无**痕迹 ⇒ A6 的红绿真的取决于那段代码",
              r7.returncode == 22 and len(rows7) >= 1 and not marked7,
              "rc=%d 台账行数=%d 带痕迹=%d" % (r7.returncode, len(rows7), len(marked7)))
    finally:
        if os.path.exists(mut_path):
            os.remove(mut_path)

    print()
    # ★ 2026-11-28 陈方弦 §9.14 抓到的口径错：「✅26 ❌0」这个 26 是**执行断言行数**，
    #   而我写成了「A1–A6b 判定：26」⇒ 读者把 26 当成"检查项个数"（实际只有 12 个唯一编号）。
    #   **报数必须与被报对象同源**：断言行 ≠ 检查项。这里两个数都报，且区间由实际编号算出
    #   （原来手写死 "A1–A6b"，加了 A6c 之后摘要没跟上 ⇒ 任何 grep 'A1–A6c' 的门禁会判"没跑"）。
    ids = []
    for name in OKS + FAILS:
        m = re.match(r"A(\d+)([a-z]?)", name)
        if m:
            tag = "A" + m.group(1) + m.group(2)
            if tag not in ids:
                ids.append(tag)
    ids.sort(key=lambda t: (int(re.sub(r"[a-z]", "", t[1:])), t))
    span = "%s–%s" % (ids[0], ids[-1]) if ids else "A?"
    print("%s 判定：断言 %d 行｜✅%d ❌%d"
          % (span, len(OKS) + len(FAILS), len(OKS), len(FAILS)))
    print("  检查项 %d 个唯一编号（%s）｜平均每个编号 %.1f 行断言"
          % (len(ids), " ".join(ids), (len(OKS) + len(FAILS)) / float(len(ids) or 1)))
    # ★ 陈方弦 2026-11-28 15:08 的三元组口径：报数必须给 (分子定义, 分母定义, 单位是否同名)。
    #   "X/Y" 这个形状本身就在暗示"同一个整体里的两部分" —— 而这句话是形状说的，不是作者说的。
    #   本件单位不同名（断言行 ≠ 编号）⇒ 禁止写成 "26/12"，改写成下面这句自然语言。
    print("  口径：(分子=%d, 定义=断言行数) (分母=%d, 定义=唯一检查编号数) 单位=**不同名** "
          "⇒ 不写成 X/Y，覆盖率不适用" % (len(OKS) + len(FAILS), len(ids)))
    print("  " + json.dumps({"suite": "_test-stage-register-parse-0657",
                             "assertions": len(OKS) + len(FAILS),
                             "checks": len(ids), "ids": ids,
                             "ok": len(OKS), "fail": len(FAILS),
                             "span": span}, ensure_ascii=False))
    if FAILS:
        print("红项：" + " / ".join(FAILS))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
