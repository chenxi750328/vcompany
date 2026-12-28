#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判据：占位符盘点必须**判内容不判摘要**，且三类分格覆盖全域（陈正齐 2026-11-29 chat-…120130）。

他反驳我「见 options = 占位符」：18 张里 options[].detail 空 = 0 张 ⇒ 那是摘要+指针。
这条判据把三种口径的**误伤面**摆在一起，让口径自己说话：
  对 detail 判 ⇒ 误伤 0（对）｜对 note 判 ⇒ 误伤 15（错）｜恒 False ⇒ 漏 1（错）
末行：判据：✅N ❌M
"""
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = os.path.join(BASE, "tools", "placeholder-census.py")
OK = FAIL = 0


def ck(name, cond, detail=None):
    global OK, FAIL
    if cond:
        OK += 1
        print("  ✅ %s" % name)
    else:
        FAIL += 1
        print("  ❌ %s  %s" % (name, detail if detail is not None else ""))


def card(cid, status="ruled", note="", options=None):
    d = {"id": cid, "status": status, "note": note}
    if options is not None:
        d["options"] = options
    return d


def mkreg(path, cards):
    with open(path, "w", encoding="utf-8") as f:
        for c in cards:
            f.write(json.dumps(c, ensure_ascii=False) + "\n")


def run(reg, extra=None):
    env = dict(os.environ, TASK_REGISTRY=reg)
    p = subprocess.run([sys.executable, TOOL, "--json"] + (extra or []), cwd=BASE,
                       capture_output=True, text=True, timeout=300, env=env)
    try:
        return p.returncode, json.loads(p.stdout or "{}"), p.stdout + p.stderr
    except Exception:
        return p.returncode, {}, p.stdout + p.stderr


def main():
    tmp = tempfile.mkdtemp(prefix="ph-census-")
    try:
        print("[① 三类分格：摘要+指针 / 真占位 / 无 options —— 必须各归各位]")
        reg = os.path.join(tmp, "reg.jsonl")
        mkreg(reg, [
            # 摘要+指针：note 写"见 options"，detail 有实质内容 ⇒ 合格（不算违规）
            card("TSK-DEC-A1", note="A｜做 D2 — 后果与执行人见 options",
                 options=[{"detail": "选完会发生什么：26 条 invalid reflog 记录消失"}]),
            # 真占位符：detail 全空 ⇒ 违规
            card("TSK-DEC-A2", note="随便写", options=[{"detail": ""}, {"detail": "  "}]),
            # 真占位符：detail 全是占位词 ⇒ 违规
            card("TSK-DEC-A3", note="x", options=[{"detail": "同上"}, {"detail": "TBD"}]),
            # 无 options 字段 ⇒ 不可判，独立桶
            card("TSK-DEC-A4", note="两处已验收的修复…见 options"),
            # withdrawn 必须被排除
            card("TSK-DEC-A5", status="withdrawn", note="见 options", options=[{"detail": ""}]),
            # 非 DEC 前缀不进域
            card("TSK-DEL-B1", options=[{"detail": ""}]),
        ])
        rc, c, raw = run(reg)
        ck("①-1 域只含 TSK-DEC-*（DEL 不进）且 withdrawn 被排除（5-1）",
           c.get("domain") == 4, c.get("domain"))
        ck("①-2 摘要+指针（detail 有实质）⇒ 归 ok，**不算违规**", "TSK-DEC-A1" not in c.get("placeholder_ids", [])
           and "TSK-DEC-A1" not in c.get("no_options_ids", []), c.get("buckets"))
        ck("①-3 真占位符（detail 全空 / 全占位词）⇒ 抓到 2 张",
           c.get("placeholder_ids") == ["TSK-DEC-A2", "TSK-DEC-A3"], c.get("placeholder_ids"))
        ck("①-4 无 options 字段 ⇒ 独立桶（**不许**被算成合格）",
           c.get("no_options_ids") == ["TSK-DEC-A4"], c.get("no_options_ids"))
        ck("①-5 有真占位符 ⇒ rc=3（FINDINGS，不是 1）", rc == 3, rc)
        b = c.get("buckets", {})
        ck("①-6 三类之和 == 域（分格覆盖，不许有落空处）",
           sum(b.get(k, 0) for k in ("ok", "placeholder", "no_options")) == c.get("domain"),
           (b, c.get("domain")))
        ck("①-7 口径链逐节可复算（分母→排除→指针 三节都在，且各带条数）",
           len(c.get("chain") or []) >= 3 and all("n" in s for s in c["chain"]),
           c.get("chain"))

        # TSK-DEL-0923 弱判据矫正（2026-12-05，陈正齐）：原式 `ran == total == domain`
        # 三个操作数全取自被测件同一个 dict（域也是它自己数的）⇒ 实现把 ran/total/domain 一起写成同一个数
        # 就绿（"同源自证"形态①）。现改为：ran/total 必须等于**夹具里我手写的域 4**（外部事实），
        # 且必须被"逐卡结论"撑住（ok 计数 + 两张清单长度 == ran）⇒ 报「跑了 4 张」就得真有 4 张落在桶里。
        _b = c.get("buckets", {})
        _np = len(c.get("placeholder_ids") or [])
        _nn = len(c.get("no_options_ids") or [])
        # 桶计数必须与逐卡清单对得上：「ok」没有清单，所以只能由 域-两类问题数 反推，
        # 否则 ok 是个自由变量，可以把任何差额吸进去（变异体实测：ok=4、清单全空 曾骗过旧式）。
        _counts_ok = (_b.get("placeholder") == _np and _b.get("no_options") == _nn
                      and _b.get("ok") == c.get("domain") - _np - _nn)
        _decided = _b.get("ok", 0) + _np + _nn
        ck("①-8 批量自证：ran/total 必须等于夹具域 4（外部事实），且桶计数与逐卡清单互相对得上；batch_complete=True",
           c.get("ran") == 4 and c.get("total") == 4 and c.get("domain") == 4
           and _counts_ok and _decided == c.get("ran") and c.get("batch_complete") is True,
           (c.get("ran"), c.get("total"), c.get("domain"), _b, "np=%d nn=%d decided=%d" % (_np, _nn, _decided),
            c.get("batch_complete")))

        print("\n[② 变异 A：恒 False（从不判占位）⇒ 漏掉真占位，判据必须红]")
        mod_path = os.path.join(tmp, "mut_false.py")
        src = open(TOOL, encoding="utf-8").read()
        anchor = '    substantive = [d for d in ds if not is_placeholder(d)]'
        ck("②-0 变异锚点存在", anchor in src, anchor)
        open(mod_path, "w", encoding="utf-8").write(
            src.replace(anchor, '    substantive = list(ds)  # MUTANT: 恒认为有实质', 1))
        env = dict(os.environ, TASK_REGISTRY=reg, PLACEHOLDER_CENSUS_TOOL=mod_path)
        p = subprocess.run([sys.executable, mod_path, "--json"], cwd=BASE,
                           capture_output=True, text=True, timeout=300, env=env)
        m = json.loads(p.stdout or "{}")
        ck("②-1 恒 False 把 2 张真占位洗成合格 ⇒ 本判据的 ①-3 会红（证明会拦漏）",
           m.get("placeholder_ids") == [], m.get("placeholder_ids"))

        print("\n[③ 变异 B：对 note 判（我原来的口径）⇒ 误伤面 > 0，判据必须红]")
        mod2 = os.path.join(tmp, "mut_note.py")
        open(mod2, "w", encoding="utf-8").write(
            src.replace('def card_verdict(card):',
                        'def card_verdict(card):  # MUTANT: 按 note 判\n'
                        '    if POINTER_RE.search(str(card.get("note") or "")):\n'
                        '        return {"kind": "placeholder", "pointer_note": True, "n_details": 0}', 1))
        p2 = subprocess.run([sys.executable, mod2, "--json"], cwd=BASE,
                            capture_output=True, text=True, timeout=300, env=env)
        m2 = json.loads(p2.stdout or "{}")
        ck("③-1 按 note 判 ⇒ A1（detail 齐全）被误伤 ⇒ 本判据 ①-2 会红",
           "TSK-DEC-A1" in m2.get("placeholder_ids", []), m2.get("placeholder_ids"))
        ck("③-2 误伤数可以被直接读出来（口径裁决靠这个数，不靠争辩）",
           len(m2.get("placeholder_ids", [])) > len(m.get("placeholder_ids", [])),
           (m2.get("placeholder_ids"), m.get("placeholder_ids")))

        print("\n[⑤ 双域：同一个词在两个域里各数一次，两个数都必须能看到（陈正齐 15:14 钉出来的）]")
        # ★ 他钉出我原来那条链「两个错互相抵消 ⇒ 14 对、链错」：
        #   域混（用宽域命中数接着算可判域）+ 重复排除（withdrawn 减两次）。
        #   ⇒ 判据要求：两个域的分母与命中**都印出来**，且两数不等时必须自报"引用要写域"。
        _d = m.get("domains") or {}
        _r = subprocess.run([sys.executable, TOOL], cwd=BASE, capture_output=True, text=True, timeout=900, env=env)
        _o = _r.stdout or ""
        ck("⑤-1 输出里有宽域与可判域两组读数（不是一个数）",
           bool(_d.get("wide")) and bool(_d.get("judgeable")), list(_d.keys()))
        ck("⑤-2 宽域命中 ⊇ 可判域命中（排除只能让集合变小）",
           set(_d.get("judgeable", {}).get("ids") or []) <= set(_d.get("wide", {}).get("ids") or []),
           (_d.get("wide", {}).get("ids"), _d.get("judgeable", {}).get("ids")))
        ck("⑤-3 两域命中不相同时，输出必须点明『引用要写域』",
           (_d.get("wide", {}).get("hits") == _d.get("judgeable", {}).get("hits"))
           or ("引用时必须写明是哪个域" in (_o or "")), (_d.get("wide", {}).get("hits"), _d.get("judgeable", {}).get("hits")))
        ck("⑤-4 两个域的分母也一起印（只印命中数会让读者以为分母相同）",
           ("宽域" in (_o or "")) and ("可判域" in (_o or "")), (_o or "")[:200])

        print("\n[⑥ 变异：把宽域改成和可判域同一个数据源 ⇒ ⑤-3/⑤-2 必红]")
        mut3 = os.path.join(tmp, "mut_domain.py")
        open(mut3, "w", encoding="utf-8").write(
            src.replace('_wide = {k: v for k, v in dom.items() if str(v.get("status")) not in ()}',
                        '_wide = dict(keep)   # MUTANT: 宽域被写成可判域', 1))
        pm = subprocess.run([sys.executable, mut3, "--json"], cwd=BASE, capture_output=True, text=True, timeout=600, env=env)
        mm = json.loads(pm.stdout or "{}")
        dm = mm.get("domains") or {}
        ck("⑥-1 变异体可跑（不是靠异常红的）", bool(dm.get("wide")), pm.returncode)
        ck("⑥-2 变异后宽域命中 == 可判域命中 ⇒ 说明这个双域读数确实来自两个不同域",
           dm.get("wide", {}).get("hits") == dm.get("judgeable", {}).get("hits"),
           (dm.get("wide"), dm.get("judgeable")))

        print("\n[④ 空域：没有卡时必须 rc=4 不可判（不许当绿）]")
        reg2 = os.path.join(tmp, "empty.jsonl")
        open(reg2, "w").close()
        rc2, c2, _ = run(reg2)
        ck("④-1 空域 ⇒ rc=4", rc2 == 4, rc2)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print("\n判据：✅%d ❌%d" % (OK, FAIL))
    print(json.dumps({"judge_ok": FAIL == 0, "cases_ok": OK, "cases_fail": FAIL,
                      "subject": "tools/placeholder-census.py"}, ensure_ascii=False))
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
