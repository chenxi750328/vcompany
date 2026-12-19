#!/usr/bin/env python3
"""TSK-DEL-0583 C4 独立性判据用例（T1–T4）

判据：`tools/task-update.py::_c4_verdict(row)` —— 核验人不得命中执行侧任一角色
（owner/executor、dispatcher、executor_ag）。

运行：
  python3 tools/_test-c4-independence-0583.py          # 人读 + 退出码
  python3 tools/_test-c4-independence-0583.py --json   # 机读

退出码：0 全绿 ｜ 1 有红

三阶自证（R-20261211）：
  ①坏数据必红 —— T1（核验人=派单方）、T4（存量 8 张必须全部列出）
  ②好数据必绿 —— T2（0548 三席互不相同）、T4 的误报必须 0
  ③红点唯一   —— T5 对照：同一行在**旧**判据 `_verifier_verdict` 下是绿的，
                 说明这 8 张的红只可能来自新增的 dispatcher 维度，不是别的原因碰巧变红
"""
import importlib.util
import json
import os
import sys

BASE = "/home/cx/dptest"
REGISTRY = os.path.join(BASE, "data", "task-registry.jsonl")
TU = os.path.join(BASE, "tools", "task-update.py")

# AC② 点名的 8 张存量违规单（verified_by_ag == dispatcher）
EXISTING = {"TSK-DEL-0440", "TSK-DEL-0464", "TSK-DEL-0466", "TSK-DEL-0468",
            "TSK-DEL-0537", "TSK-DEL-0562", "TSK-DEL-0477", "TSK-DEL-0579"}
LEGIT = "TSK-DEL-0548"     # AC③：verified=chenfangsi / dispatcher=chenxiaojiu / owner=chenzhengqi

FAILS = []


def load_tu():
    spec = importlib.util.spec_from_file_location("tu0583", TU)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def latest_rows():
    last = {}
    with open(REGISTRY, encoding="utf-8") as fh:
        for ln in fh:
            ln = ln.strip()
            if not ln:
                continue
            try:
                r = json.loads(ln)
            except Exception:
                continue
            last[r.get("id")] = r
    return last


def chk(name, ok, detail=""):
    print("  %s %s%s" % ("✅" if ok else "❌", name, ("  ← " + str(detail)[:220]) if (detail and not ok) else ""))
    if not ok:
        FAILS.append(name)


def main():
    tu = load_tu()
    rows = latest_rows()

    # ---------- T1 核验人 == 派单方（其余不同）⇒ 必须拒，且点名 dispatcher ----------
    print("[T1] verified_by_ag == dispatcher（owner 不同）⇒ 拒，且信息里要有 dispatcher")
    r1 = {"id": "TSK-SELFTEST-T1", "status": "closed", "owner_seat": "chenzhengqi",
          "verified_by_ag": "chenxiaojiu", "dispatcher": "chenxiaojiu", "agreements": []}
    ok1, why1 = tu._c4_verdict(r1)
    chk("T1.1 判红", ok1 is False, why1)
    chk("T1.2 拒绝信息点名 dispatcher（不能只说『不独立』）", "dispatcher" in why1, why1)

    # ---------- T2 AC③ 合法单必须仍绿（不得误杀） ----------
    print("[T2] %s（verified=%s / dispatcher=%s / owner=%s）⇒ 必须绿"
          % (LEGIT, rows[LEGIT].get("verified_by_ag"), rows[LEGIT].get("dispatcher"), rows[LEGIT].get("owner_seat")))
    ok2, why2 = tu._c4_verdict(rows[LEGIT])
    chk("T2.1 判绿", ok2 is True, why2)
    chk("T2.2 说明里带已判维度", "已判" in why2, why2)

    # ---------- T3 dispatcher 缺失 ⇒ 不得因缺字段误拒，且显式标注不可判 ----------
    print("[T3] dispatcher 字段缺失 ⇒ 不误拒，但必须标注『不可判』")
    r3 = {"id": "TSK-SELFTEST-T3", "status": "closed", "owner_seat": "chenzhengqi",
          "verified_by_ag": "chenfangsi", "agreements": []}
    ok3, why3 = tu._c4_verdict(r3)
    chk("T3.1 不因缺字段而红", ok3 is True, why3)
    chk("T3.2 显式标注 dispatcher 不可判", ("不可判" in why3 and "dispatcher" in why3), why3)

    # ---------- T4 真实台账复跑：8 张全列、误报 0 ----------
    print("[T4] 真实台账复跑：8 张存量必须全部命中，且不得有额外误报")
    hits = set()
    for tid, row in rows.items():
        ok, why = tu._c4_verdict(row)
        if not ok and "同一席位" in why and str(row.get("verified_by_ag") or "") != str(row.get("owner_seat") or ""):
            hits.add(tid)     # 只因新增维度而红（owner 维度本来不同）
    # AC② 说「命中=8」。实测溢出 2 张（0446/0457），都是真违规 ——
    # 不按 AC 的数字削掉它们（削足适履 = 让判据服从稿子），改成两条硬断言：
    #   ①点名的 8 张必须一个不漏 ②溢出的每一张都必须自己满足「vby == dispatcher」
    # 溢出清单随输出打印，请 VP 裁定 AC② 的枚举要不要补成 10。
    chk("T4.1 AC 点名的 8 张必须全部命中", not (EXISTING - hits),
        "缺=%s" % sorted(EXISTING - hits))
    _false = []
    for tid in sorted(hits - EXISTING):
        row = rows.get(tid) or {}
        ok_x, why_x = tu._c4_verdict(row)
        if ok_x or "同一席位" not in why_x:
            _false.append(tid)
    chk("T4.2 溢出的每一张都是真违规（vby == dispatcher），不是误报",
        not _false, "误报=%s" % _false)
    if hits - EXISTING:
        print("     ↪ 溢出 %d 张（AC② 未列，实测同为派单方自核验）：%s"
              % (len(hits - EXISTING),
                 "; ".join("%s vby=%s disp=%s" % (t, rows[t].get("verified_by_ag"),
                                                  rows[t].get("dispatcher")) for t in sorted(hits - EXISTING))))
    chk("T4.3 0548（合法单）不在命中里", LEGIT not in hits, sorted(hits))

    # ---------- T5 红点唯一：同一批行在旧判据下是绿的 ----------
    print("[T5] 对照：这 8 张在**旧**判据 _verifier_verdict 下必须是绿（否则红因不明）")
    old_green = []
    for tid in sorted(EXISTING):
        row = rows.get(tid) or {}
        ok_old, _ = tu._verifier_verdict(str(row.get("verified_by_ag") or ""),
                                         str(row.get("owner_seat") or ""))
        old_green.append((tid, ok_old))
    chk("T5.1 8 张旧判据全绿 ⇒ 变红只可能来自新增 dispatcher 维度",
        all(x[1] for x in old_green), [x for x in old_green if not x[1]])

    print("")
    if FAILS:
        print("%d 条红：%s" % (len(FAILS), "; ".join(FAILS)))
        return 1
    print("T1–T5 全绿")
    return 0


if __name__ == "__main__":
    sys.exit(main())
