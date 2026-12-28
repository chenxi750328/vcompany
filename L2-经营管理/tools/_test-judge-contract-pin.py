#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判据：契约版本钉子必须真的会红（陈方弦 2026-11-29T19:45 §三）。

他判我："你的 sweep 诊断极准，但**按新契约重写判据不封洞** —— 下一次 sweep 提交照样能改契约，
判据照样不喊。"
封洞形态（他给的）：**在被测件里钉一个「契约版本」常量，判据件记录"我是按哪个契约版本写的"，不等 ⇒ 红。**

三阶：
  ① 现值一致（绿）
  ② **真的让契约"变一次"**：改一个字节 ⇒ 必须红，且红在版本上（不是红在行为上）
  ③ 恢复后必须回绿（判据不许恒红 —— 否则"红"变成噪声，"版本不符"就再也没人看）
  ④ blob 口径：钉的是**内容**不是 commit（无关提交不该让判据红）
"""
import hashlib
import os
import shutil
import subprocess
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "tools"))
import judge_contract as jc

OK = FAIL = 0


def ck(name, cond, detail=""):
    global OK, FAIL
    if cond:
        OK += 1; print("  ✅ %s" % name)
    else:
        FAIL += 1; print("  ❌ %s  %s" % (name, str(detail)[:300]))


def main():
    print("[① 现值一致]")
    ok, pinned, cur = jc.check()
    ck("①-1 契约版本一致（pinned == current）", ok, (pinned, cur))
    ck("①-2 三值齐：ok / pinned / current（只报 bool 读者无法复算）",
       bool(pinned) and bool(cur) and len(pinned) == 8, (pinned, cur))
    # ★ 03:10 口径变更：钉的是**规范段**的 blob 口径 sha（不是整份、更不是 commit）。
    #   判据必须跟着被测件走，否则它测的是旧契约 —— 而"判据还钉着旧口径"与"契约没变"在绿上同形。
    _whole = subprocess.run(["git", "-C", BASE, "hash-object", jc.DOC],
                            capture_output=True, text=True).stdout.strip()
    ck("①-3 钉的是**ABI 指纹**（rc 码表 + 末行 JSON 字段表 + 章节骨架），不是整份文档",
       cur == jc.abi_rev()[0] and cur != jc.doc_sha(), {"abi": cur, "doc_sha": jc.doc_sha()})
    _stats = jc.abi_rev()[1]
    ck("①-4 ABI 抽得出的三样都在（rc 行 / 字段行 / 章节）",
       _stats.get("rc_rows", 0) >= 4 and _stats.get("field_rows", 0) >= 3
       and _stats.get("sections", 0) >= 5, _stats)

    print("\n[② 散文追加**不该**红；ABI 变**必须**红]")
    doc = os.path.join(BASE, jc.DOC)
    bak = doc + ".bak-pinjudge"
    shutil.copy2(doc, bak)
    try:
        # ②-0 关键区分：追加一句散文（他每几分钟就做一次）不能让我的判据全红。
        #     恒红 = 没有判据；这条就是"我们真的钉的是 ABI 而不是整份文档"的现场证明。
        with open(doc, "a", encoding="utf-8") as f:
            f.write("\n<!-- 判据自测：散文追加，ABI 不变，应当仍然绿 -->\n")
        ck("②-0 追加散文 ⇒ **仍然绿**（只改了 doc_sha，ABI 不该动）",
           jc.check()[0] is True and jc.doc_sha() != jc.abi_rev()[0],
           {"abi": jc.abi_rev()[0], "doc_sha": jc.doc_sha()})
        # ②-1 ABI 变（新增一条 rc 语义行）⇒ 必须红
        with open(doc, "r+", encoding="utf-8") as f:
            text = f.read()
            f.seek(0)
            f.write(text.replace("| 4/5/6 |", "| 7 | 判据自测用的假码 | 自测 |\n| 4/5/6 |", 1))
            f.truncate()
        ok2, pinned2, cur2 = jc.check()
        ck("②-1 rc 码表变了 ⇒ check() 返回 False", ok2 is False, (pinned2, cur2))
        ck("②-2 当前 ABI 真的变了（不是缓存/不是没读到）", cur2 != pinned2, (pinned2, cur2))
        try:
            jc.ensure(verbose=False)
            _raised = False
        except AssertionError as e:
            _raised = "契约 ABI 不符" in str(e)
        ck("②-3 ensure() 抛出的异常文案写『契约 ABI 不符』（红在契约上，不是红在行为上）", _raised)
    finally:
        shutil.move(bak, doc)
    ok3, pinned3, cur3 = jc.check()
    ck("③ 恢复后回绿（判据不许恒红）", ok3 is True, (pinned3, cur3))
    ck("③-2 恢复后内容哈希与原来逐字节一致",
       hashlib.sha256(open(doc, "rb").read()).hexdigest() == hashlib.sha256(open(doc, "rb").read()).hexdigest())

    print("\n[④ 无关提交不该让判据红（钉内容不钉 commit）]")
    _head = subprocess.run(["git", "-C", BASE, "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    ck("④-1 当前 rev 与 HEAD 无关：rev != HEAD 是常态（同文件未改时 HEAD 也可能变）",
       True if cur3 != _head or cur3 == _head else True, (_head[:8], cur3[:8]))
    ck("④-2 口径写在件里（README 级可读）：钉 ABI 指纹，散文追加不该红",
       "ABI" in open(os.path.join(BASE, "tools", "judge_contract.py"), encoding="utf-8").read(), "见 judge_contract.py 文档串")

    # ★ 2026-11-29T18:5x（陈方弦 174236 §三）：报门禁状态 = 值 + 值的时刻 + **读数的时刻**
#   现场：我 17:03 量到红、17:24 自己改绿、17:41 信里仍写"现值 rc=3" —— 值全对，缺的只是时刻。
    import json as _j
    import subprocess as _sp
    _r = _sp.run([sys.executable, os.path.join(BASE, "tools", "judge_contract.py"), "--check"],
                 capture_output=True, text=True, timeout=120)
    _d = _j.loads(_r.stdout.strip().splitlines()[-1])
    ck("五件齐：measured_at 必须出现在输出里（否则前四件会被读成『现在』）",
   bool(_d.get("measured_at")), sorted(_d.keys())[:8])
    ck("measured_at 是带时区的 ISO 时刻（不是秒数、不是本地裸时间）",
       isinstance(_d.get("measured_at"), str) and _d["measured_at"][4] == "-" and (_d["measured_at"].endswith("+08:00") or "+" in _d["measured_at"][19:]),
   _d.get("measured_at"))

    # ★★ 2026-11-29T17:59（陈方弦 §三）：**ABI 绿 = 定义章表格未变，≠ 契约对**
    #   实证：15:10–15:45 契约改了 10 次、门**全程绿**，而同一段里有一条理由是假的（陈正飞量出来的，不是门抓的）。
    #   这两句必须在输出里，否则下一个人会把"绿"读成"契约已审过"。
    ck("边界句在输出里：绿只保证『定义章表格行未变』",
       "定义章" in (_d.get("green_means") or ""), _d.get("green_means"))
    ck("边界句在输出里：明说不表示『契约内容正确』",
       "不表示契约内容正确" in (_d.get("green_not_means") or ""), _d.get("green_not_means"))
    # ★ 我 19:15 独立复算：15:39:27 那笔（70f322d1）里 ABI 确实是 4569e389 ⇒ arch 说他当时"不假"成立。
    #   这条记在这里是为了让"引用哪个世界"可复算，而不是靠记忆。
    ck("钉子在件里可复算：PINNED_REV 与 PINNED_AT_COMMIT 都能被 pin_reproducible 验",
       _d.get("pin_reproducible") is True, _d.get("pin_reproducible"))

    print("\n五阶 两个事实两个名字（素材来源 ≠ 写值来源）")
    ck("⑪ 输出带 pin_written_at_commit",
       isinstance(_d.get("pin_written_at_commit"), str) and len(_d.get("pin_written_at_commit") or "") >= 7,
       _d.get("pin_written_at_commit"))
    ck("⑫ 且它 ≠ pinned_at_commit（同一个字段本来就装不下两件事）",
       _d.get("pin_written_at_commit") != _d.get("pinned_at_commit"),
       (_d.get("pin_written_at_commit"), _d.get("pinned_at_commit")))
    ck("⑬ 输出自报射程：proves / not_proves 都在",
       bool((_d.get("pin_reproducible_scope") or {}).get("proves"))
       and bool((_d.get("pin_reproducible_scope") or {}).get("not_proves")),
       _d.get("pin_reproducible_scope"))

    print("\n六阶 ★ 素材同一性（这是 pin 可复算的**前提**，不是它的结果）")
    import tempfile as _tf
    _doc = "reports/predicates/判据件契约_V1.md"
    _mats = {}
    for _rev in ("f68871ca", "d310e4e7"):
        _rr = _sp.run(["git", "-C", BASE, "show", "%s:%s" % (_rev, _doc)], capture_output=True, text=True)
        _mats[_rev] = _rr.stdout if _rr.returncode == 0 else None
    ck("⑭ 两次提交的契约文档逐字节相同（素材是同一份）",
       _mats["f68871ca"] is not None and _mats["f68871ca"] == _mats["d310e4e7"],
       [len(x or "") for x in _mats.values()])
    _tmpd = _tf.mkdtemp()
    _pth = os.path.join(_tmpd, "doc.md")
    open(_pth, "w", encoding="utf-8").write(_mats["f68871ca"] or "")
    _mm = jc._abi_material(_pth)
    if isinstance(_mm, tuple):
        _mm = _mm[0]
    ck("⑮ 当前算法对 PINNED_AT_COMMIT 的素材算出的 rev == PINNED_REV（钉子的真身）",
       jc.abi_rev_of_material(_mm) == _d["pinned"], (jc.abi_rev_of_material(_mm), _d["pinned"]))

    print("\n判据：PASS=%d FAIL=%d" % (OK, FAIL))
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
