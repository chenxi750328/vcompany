#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判据：`--title` 必须是"第一个才被问的人"；去重命中必须点名**是哪一条条件**。

陈方弦 2026-11-29T04:52 的三条现场：
 ① 他显式传 `--title`，件仍换成「门禁签字缺口：这一项请您裁定」（类别兜底串），
    于是 `dedup_key` 算的是**兜底串** `e574a03d5e94884e`（他逐字复现）——
    **兜底串每类别只有一个 ⇒ 等价于"每个类别只能有一张卡"**，而报的理由是"已存在"。
 ② `--title` 在 `rewrite_title` 里排在**最后一行** ⇒ 纪律要求必带 `--category` ⇒ 兜底串必命中 ⇒
    `--title` 是**死参数**；而 help 写"不合格会被自动重写"（反向承诺）。
 ③ `dup` 有 **5** 个触发条件，`_find_existing` 只查 **2** 个 hash ⇒ 其余三条命中时返回空串，
    而"给不出理由"与"没有理由"在输出上是同一个空字符串。

一阶 `repair_title` / `rewrite_title` 的优先级：先修你给的，修不好才换别人的
二阶 CLI：`--title` 合格 ⇒ 队列行 title == 你给的（不是兜底串），且 `title_as_given/derived/source` 同屏
三阶 去重命中 ⇒ `dup_reason` 点名条件；变异（改回只查 2 个 hash）⇒ `dup_reason` 变成 unexplained
"""
import json
import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = os.path.join(ROOT, "tools", "stage-president-item.py")
OK, NG = [], []


def ck(n, c, d=""):
    (OK if c else NG).append(n)
    print(("  ✅ " if c else "  ❌ ") + n + (("  ← " + repr(d)) if d != "" else ""))


NOTE = ("【问题】沙箱：标题优先级\n【背景】判据套件\n【描述】仅用于机判\n【根因】--title 排在兜底后\n"
        "【措施】先修你给的\n【影响】不裁会怎样：兜底串吃掉整类\n"
        "【要您裁】是否按「先修你给的标题」这个口径修本件\n【决策建议】建议修\n【选项】\n"
        "- A：修标题优先级 ⇒ 标题可用、整类不再被吞\n"
        "- B：不修维护现状 ⇒ 整类继续被吞\n")
OPTS = json.dumps([{"label": "A：修标题优先级", "detail": "选完会发生什么：标题可用；执行人 陈正飞"},
                   {"label": "B：不修维护现状", "detail": "选完会发生什么：整类被吞；执行人 陈小九"}],
                  ensure_ascii=False)


def run(args, env):
    r = subprocess.run([sys.executable, args[0]] + args[1:], cwd=ROOT, env=env,
                       capture_output=True, text=True, timeout=180)
    return r.returncode, (r.stdout or "") + (r.stderr or "")


def main():
    import importlib.util as ilu
    sp = ilu.spec_from_file_location("sp_mod", TOOL)
    m = ilu.module_from_spec(sp)
    sp.loader.exec_module(m)

    print("一阶 优先级：先修你给的")
    ok_title = "沙箱：无卡号 doc 的空 id 回归"
    ck("合格 --title ⇒ source=as-given", m.rewrite_title(ok_title, NOTE, "GATE_SIGNOFF_GAP", "d")[1] == "as-given",
       m.rewrite_title(ok_title, NOTE, "GATE_SIGNOFF_GAP", "d"))
    dirty = "沙箱 TSK-DEL-0061 的空 id 回归 seq=12"
    rep, probs = m.repair_title(dirty)
    ck("不合格但可修 ⇒ repair_title 修到合格（不换别人的）", rep and not probs, (rep, probs))
    src = m.rewrite_title(dirty, NOTE, "GATE_SIGNOFF_GAP", "d")
    ck("⇒ rewrite_title 对可修标题给 repaired(given)（不是 rewritten(category)）",
       src[1] == "repaired(given)" and "GATE_SIGNOFF_GAP" not in src[0], src)

    tmpd = tempfile.mkdtemp(prefix="tp-")
    q = os.path.join(tmpd, "queue.jsonl")
    open(q, "w").close()
    reg = os.path.join(tmpd, "registry.jsonl")
    open(reg, "w").close()
    env = dict(os.environ, STAGE_QUEUE=q, STAGE_PENDING=os.path.join(tmpd, "pending.json"),
               STAGE_FORMAT_FIX=os.path.join(tmpd, "fmt.jsonl"), TASK_REGISTRY=reg)
    base = [TOOL, "--json", "--category", "GATE_SIGNOFF_GAP", "--doc", "docs/04-ops/任务闭环确定性机制_V5.md",
            "--options", OPTS, "--note", NOTE, "--by", "chenxiaojiu"]
    try:
        print("\n二阶 CLI：--title 真的被用上，且三格同屏")
        rc, out = run(base + ["--title", ok_title], env)
        rows = [json.loads(l) for l in open(q, encoding="utf-8") if l.strip()]
        ck("首次上台 rc=0", rc == 0, rc)
        got = (rows[0] if rows else {}).get("title")
        ck("队列行 title == 你给的（不是「…：这一项请您裁定」兜底串）", got == ok_title, got)
        qt = ((rows[0] if rows else {}).get("quality") or {})
        ck("quality 里 as_given/as_derived/source 三格同屏",
           qt.get("title_as_given") == ok_title and qt.get("title_as_derived") == ok_title
           and qt.get("title_source") == "as-given", {k: qt.get(k) for k in
           ("title_as_given", "title_as_derived", "title_source")})
        ck("去重键用的确实是最终值（hash 可从 as_derived 复算）",
           qt.get("hash") == m.dedup_key("GATE_SIGNOFF_GAP", "docs/04-ops/任务闭环确定性机制_V5.md", None, ok_title),
           (qt.get("hash"), m.dedup_key("GATE_SIGNOFF_GAP", "docs/04-ops/任务闭环确定性机制_V5.md", None, ok_title)))

        print("\n三阶 去重命中必须点名条件（不是空串）")
        # 3a 同标题再发 ⇒ 命中"同键"（hash）
        rc2, out2 = run(base + ["--title", ok_title], env)
        mj = None
        for ln in out2.splitlines():
            if ln.strip().startswith("{"):
                try:
                    mj = json.loads(ln)
                except Exception:
                    pass
        ex = (mj or {}) if isinstance((mj or {}).get("dup_reason"), str) else ((mj or {}).get("extra") or {})
        ck("3a 同标题再发 ⇒ rc=10 duplicate", rc2 == 10, rc2)
        ck("3a dup_reason=hash（同 category+doc+target+标题）", ex.get("dup_reason") == "hash", ex.get("dup_reason"))
        ck("3a 指向已有的那张卡（stage_id 非空）", bool((mj or {}).get("stage_id")), (mj or {}).get("stage_id"))

        # 3b 同一 doc 但**不同标题** ⇒ 不许被吞（这正是修 --title 的收益，必须钉死）
        rc5, out5 = run(base + ["--title", "换一个措辞：同一 doc 的另一件事"], env)
        rows5 = [json.loads(l) for l in open(q, encoding="utf-8") if l.strip()]
        ck("3b 同 doc 不同事项 ⇒ rc=0 且队列增行（不再被兜底串吞掉）", rc5 == 0 and len(rows5) == 2, (rc5, len(rows5)))

        # 3c 台面已有同 cat+doc+target 的卡（标题不同）⇒ 命中"根因键"，必须**点名**它是"每类只能一张"
        pend = os.path.join(tmpd, "pending.json")
        json.dump({"president_items": [{"id": "RUL-TEST-1", "category": "GATE_SIGNOFF_GAP",
                                        "doc": "docs/04-ops/任务闭环确定性机制_V5.md",
                                        "target": None, "title": "台面上已有的另一件事"}]},
                  open(pend, "w", encoding="utf-8"), ensure_ascii=False)
        rc6, out6 = run(base + ["--title", "第三件事：台面已有同类卡"], env)
        mj6 = None
        for ln in out6.splitlines():
            if ln.strip().startswith("{"):
                try:
                    mj6 = json.loads(ln)
                except Exception:
                    pass
        ex6 = (mj6 or {}) if isinstance((mj6 or {}).get("dup_reason"), str) else ((mj6 or {}).get("extra") or {})
        ck("3c 台面同 cat+doc ⇒ rc=10 duplicate", rc6 == 10, rc6)
        ck("3c dup_reason=hash_root（点名是「忽略标题 ⇒ 每类只能一张」这条宽规则）",
           ex6.get("dup_reason") == "hash_root", ex6.get("dup_reason"))
        ck("3c 指向台面已有卡 RUL-TEST-1", (mj6 or {}).get("stage_id") == "RUL-TEST-1", (mj6 or {}).get("stage_id"))

        print("\n变异：回到「只查两个 hash」⇒ 命中宽规则时给不出理由（dup_reason=unexplained）")
        src_all = open(TOOL, encoding="utf-8").read()
        # 变异点选在**调用处**：把"根因键 + 标题集合"这两个入参去掉 ⇒ 等价于 arch 报的原缺陷
        # （dup 五条件、解释只查两 hash）⇒ 命中宽规则时给不出理由。只改队列那一处不够：
        # 台面那一段也会兜住 ⇒ 变异必须覆盖**所有**能给出理由的路径，否则变异体恒绿。
        mut = src_all.replace('_find_existing(h, h_orig, h_root, (title, t0))',
                              '_find_existing(h, h_orig, "", ())', 1)
        ck("变异落在被断言的那条路上", mut != src_all, "替换未生效 ⇒ 本题无效")
        mp = os.path.join(ROOT, "tools", "_mut-title-prec-tmp.py")
        try:
            open(mp, "w", encoding="utf-8").write(mut)
            rc7, out7 = run([mp] + base[1:] + ["--title", "第三件事：台面已有同类卡"], dict(env))
            mj7 = None
            for ln in out7.splitlines():
                if ln.strip().startswith("{"):
                    try:
                        mj7 = json.loads(ln)
                    except Exception:
                        pass
            ex7 = (mj7 or {}) if isinstance((mj7 or {}).get("dup_reason"), str) else ((mj7 or {}).get("extra") or {})
            ck("变异体 dup_reason=unexplained（「给不出理由」必须自曝，而不是留空）",
               ex7.get("dup_reason") == "unexplained", ex7.get("dup_reason"))
        finally:
            if os.path.exists(mp):
                os.unlink(mp)
    finally:
        for f in os.listdir(tmpd):
            os.unlink(os.path.join(tmpd, f))
        os.rmdir(tmpd)

    print("\n四阶 『已上台』必须一条命令可复核（arch 2026-11-29T13:13 §一①）")
    # 他先猜「按回执 id grep 会 0 命中」，实测能命中 —— 走的是 `task_id` 字段；
    # 而同一行还有行 id 与卡 id。⇒ 复核不许只认一个字段，且必须说出命中在哪个字段。
    rc_v, out_v = run(["tools/stage-president-item.py", "--verify", "TSK-DEC-0730", "--json"], dict(os.environ))
    try:
        _mv = json.loads([l for l in out_v.splitlines() if l.strip().startswith("{")][-1])
    except Exception:
        _mv = {}
    ck("4a 卡 id 可复核 ⇒ verified=True 且**点名字段**",
       _mv.get("verified") is True and ((_mv.get("hits") or [{}])[0].get("field") in ("task_id", "id")),
       (_mv.get("verified"), ((_mv.get("hits") or [{}])[0].get("field"))))
    ck("4b 卡 id 命中时也带行 id（两个名字同一行 ⇒ 消费者不该算成两件事）",
       ((_mv.get("hits") or [{}])[0].get("id") or "").startswith("RUL-"),
       ((_mv.get("hits") or [{}])[0].get("id")))
    rc_v2, out_v2 = run(["tools/stage-president-item.py", "--verify", "RUL-SEQ-TSK-DEL-0688-task-reg", "--json"], dict(os.environ))
    ck("4c 行 id 也能复核（同一行有两个 id，任一都要能查到）", rc_v2 == 0 and "TSK-DEC-0730" in out_v2, rc_v2)
    rc_v3, out_v3 = run(["tools/stage-president-item.py", "--verify", "TSK-NOT-EXIST-999", "--json"], dict(os.environ))
    ck("4d 不存在 ⇒ rc=**3**（不是 0 —— 否则『查不到』与『查到了』在调用方看来同形）", rc_v3 == 3, rc_v3)
    ck("4e 不存在 ⇒ verified=False 且 hits_n=0",
       '"verified": false' in out_v3.replace("False", "false") or '"verified":False' in out_v3, out_v3[-80:])

    print("\n判定：PASS=%d FAIL=%d" % (len(OK), len(NG)))
    return 0 if not NG else 1


if __name__ == "__main__":
    sys.exit(main())
