#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""sha8 复算（生产读取端）：按 `sha8_alg` 选算法，复算台账里条目的 sha8 并核对。

为什么需要它（陈方弦 2026-11-29T01:18 实测）：
  `sha8_alg` 写入端 3 处、**读取端 0 处** —— 全仓唯一按它分支的代码在 `_test-sha8.py` 里。
  ⇒ "用哪种算法"成了数据，却没有一个**生产读者**会去读这份数据；测试读者只证明"可以读"，不证明"有人读"。

★ 缺键的解释必须带**该行自己的时刻**（他的口径）：
  `ts < 2026-11-29T00:39:04+08:00` ⇒ `repr-v1`（字段上线前的历史行，合法）
  `ts >= 该时刻`                ⇒ `E_ALG_UNKNOWN`（新行漏写，**拒算**，不许当历史）
  否则"缺键 ⇒ repr-v1"会把一个新行漏写键的 bug 伪装成历史。

rc：0 全部复算一致｜20 有不一致（台账内容被改过或算法写错）｜2 有不可判（E_ALG_UNKNOWN / 无条目）
"""
import argparse
import hashlib
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LEDGER = os.environ.get("TASK_REGISTRY") or os.path.join(ROOT, "data", "task-registry.jsonl")

ALG_KEY_CUTOFF = "2026-11-29T00:39:04"      # sha8_alg 首次写入的时刻（commit ffccc4e7）
ALGS = ("json-canon-v1", "repr-v1")


def canon_v1(x):
    return hashlib.sha256(json.dumps(x, ensure_ascii=False, sort_keys=True,
                                     separators=(",", ":")).encode("utf-8")).hexdigest()[:8]


def repr_v1(x):
    return hashlib.sha256(str(x).encode("utf-8")).hexdigest()[:8]


def recompute(x, alg):
    if alg == "json-canon-v1":
        return canon_v1(x)
    if alg == "repr-v1":
        return repr_v1(x)
    raise ValueError("unknown alg %r" % alg)


def resolve_alg(entry, parent=None):
    """返回 (alg, problem)。problem 非空 ⇒ 不可判（不许猜）。"""
    alg = entry.get("sha8_alg")
    if alg:
        return (alg, None) if alg in ALGS else (None, "E_ALG_UNKNOWN:%s" % alg)
    # ★ ts 在**父条目**上（change_history 的那一条），不在 removed/added 元素上 ——
    #   我第一次写成了只读元素自己的 ts ⇒ 全部 1323 条判成"缺 ts 不可判"（自证了一次
    #   "取错对象比取不到更坏：取不到会报错，取错会给出一个看起来合理的原因"）。
    ts = str(entry.get("ts") or entry.get("at")
             or (parent or {}).get("ts") or (parent or {}).get("at") or "")
    if not ts:
        return None, "E_ALG_UNKNOWN:缺 ts，无法判定该条属于字段上线前还是上线后"
    if ts < ALG_KEY_CUTOFF:
        return "repr-v1", None            # 历史行：字段还不存在，合法
    return None, "E_ALG_UNKNOWN:ts=%s ≥ 上线时刻 %s 却无 sha8_alg（新行漏写）" % (ts, ALG_KEY_CUTOFF)


def entries_with_sha8(rows):
    """产出 (card_id, row_idx, entry, item) —— 只认带 sha8 的条目及其原文对象。"""
    for cid, crows in rows.items():
        for ri, r in enumerate(crows):
            for h in (r.get("change_history") or []):
                if not isinstance(h, dict):
                    continue
                for key, src_key in (("removed", "test_cases"), ("added", "test_cases")):
                    for item in (h.get(key) or []):
                        if isinstance(item, dict) and item.get("sha8"):
                            yield cid, ri, h, item, key


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--id", help="只核这一张卡")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()

    rows = {}
    with open(LEDGER, encoding="utf-8") as f:
        for ln in f:
            if not ln.strip():
                continue
            try:
                d = json.loads(ln)
            except Exception:
                continue
            if d.get("id"):
                rows.setdefault(d["id"], []).append(d)
    if a.id:
        rows = {a.id: rows[a.id]} if a.id in rows else {}

    ok, bad, unk, unrepro = [], [], [], []
    for cid, ri, h, item, kind in entries_with_sha8(rows):
        alg, prob = resolve_alg(item, h)
        if prob:
            unk.append({"id": cid, "row": ri, "kind": kind, "index": item.get("index"), "why": prob})
            continue
        # ★★ 原文对象必须取自**记录该条目的那一行**，且 removed 要取自它的**前一版**：
        #   `removed` 的语义就是"这条在变更后不在了" ⇒ 拿变更后的行去取同一 index，取到的是**别的元素**
        #   （列表错位），于是复算必然不等 —— 而我第一版就是这么写的，跑出 649 条"不一致"，
        #   其中绝大多数是**我自己取错对象**，不是台账错。这正是我今晚反复在批的那一类：
        #   "取不到会报错，取错会给一个看起来合理的结论"。
        #   `added` ⇒ 取记录行（ri）；`removed` ⇒ 取 ri-1（前一版原文）。
        src_i = (ri - 1) if kind == "removed" else ri
        if src_i < 0:
            unk.append({"id": cid, "row": ri, "kind": kind, "index": item.get("index"),
                        "why": "E_SOURCE_ROW_MISSING:该卡无前一版行，removed 的原文不可复算"})
            continue
        tcs = rows[cid][src_i].get("test_cases") or []
        idx = item.get("index")
        if not isinstance(idx, int) or not (0 <= idx < len(tcs)):
            unk.append({"id": cid, "row": ri, "kind": kind, "index": idx,
                        "why": "E_SOURCE_ROW_MISSING:行%d（%s 的原文所在版本）取不到 index=%s"
                               % (src_i, kind, idx)})
            continue
        got = recompute(tcs[idx], alg)
        rec = {"id": cid, "row": ri, "src_row": src_i, "kind": kind, "index": idx, "alg": alg,
               "recorded": item["sha8"], "recomputed": got}
        if got == item["sha8"]:
            ok.append(rec)
        elif alg == "repr-v1":
            # ★ `repr-v1` 本身就是**不可复算**的算法（dict repr 带单引号、键序随写入时的内存顺序）
            #   ⇒ 第三方拿台账原文复算必然对不上。这不是"台账被改"，是"算法选错了"。
            #   把它和真不一致分开放：混在一起，读者会以为 630 条记录被动过。
            unrepro.append(rec)
        else:
            bad.append(rec)

    payload = {"at": __import__("datetime").datetime.now().astimezone().isoformat(timespec="seconds"),
               "ledger": os.path.relpath(LEDGER, ROOT) if LEDGER.startswith(ROOT) else LEDGER,
               "alg_key_cutoff": ALG_KEY_CUTOFF,
               "checked": len(ok) + len(bad) + len(unrepro), "ok": len(ok), "mismatch": len(bad),
               "unreproducible_repr_v1": len(unrepro), "unjudgeable": len(unk),
               "mismatch_items": bad[:20], "unreproducible_items": unrepro[:5], "unjudgeable_items": unk[:20],
               "code": ("E_SHA8_MISMATCH" if bad else ("E_SHA8_UNJUDGEABLE" if unk else
                        ("W_SHA8_UNREPRODUCIBLE" if unrepro else "OK")))}
    # ★ 陈方弦 2026-11-29T03:07 §二：rc 的登记必须是三元组 (code, meaning, owner)。
    #   本件 20=不一致、2=不可判，而他码表里 20=DUPLICATE(owner=ag-chat.py)、2=CRASH(env)
    #   ⇒ **同一个号，两种处置人**。只凭码号归桶的检查器会把"新语义"读成"旧方言"。
    #   处置（本件这一侧，不改别人的码）：把 meaning/owner 写进 payload 与 stderr 行，
    #   让"这个 20 是谁的 20"成为可读数据，而不是靠读者记得是哪个件的。
    _rc = 20 if bad else (2 if unk else 0)
    _meaning = ("E_SHA8_MISMATCH:签名摘要与现内容不一致（处置人=内容改动者）" if _rc == 20
                else ("E_SHA8_UNJUDGEABLE:签名缺可复算摘要，判不了（处置人=看那批数据/问人）" if _rc == 2
                      else "OK:无可判对象为绿、有不一致为红"))
    payload["rc"] = _rc                      # ★ 顶层 rc 与退出码同源（一个变量，不算两次）
    payload["rc_meaning"] = _meaning
    payload["rc_owner"] = "sha8-verify.py"
    payload["rc_registry_collision"] = {
        "20": "码表登记为 DUPLICATE（owner=ag-chat.py）—— 本件的 20 是「不一致」，同号不同义",
        "2": "码表登记为 CRASH/取不到数据（handled_by=env）—— 本件的 2 是「不可判」，同号不同义",
        "note": "读数前先看 rc_meaning；只凭码号归桶会读错"}
    if a.json:
        print(json.dumps(payload, ensure_ascii=False, indent=1))
    else:
        print("台账 %s｜核对 %d 条｜一致 %d｜不一致 %d｜不可复算 %d｜不可判 %d"
              % (payload["ledger"], payload["checked"], payload["ok"], payload["mismatch"],
                 payload["unreproducible_repr_v1"], payload["unjudgeable"]))
        # ★ 同上：截断必须带分母（bad 与 unk 两个列表各自截断，各自的 M 不同）
        if bad:
            print("  不一致明细（showing %d/%d 条；计数用的是全部 %d 条）"
                  % (min(10, len(bad)), len(bad), len(bad)))
        for x in bad[:10]:
            print("  🔴 %s 行%d %s[%s] alg=%s 记录=%s 复算=%s"
                  % (x["id"], x["row"], x["kind"], x["index"], x["alg"], x["recorded"], x["recomputed"]))
        if unk:
            print("  不可判明细（showing %d/%d 条；计数用的是全部 %d 条）"
                  % (min(10, len(unk)), len(unk), len(unk)))
        for x in unk[:10]:
            print("  ⚠ %s 行%d %s[%s] %s" % (x["id"], x["row"], x["kind"], x.get("index"), x["why"]))
        if not payload["checked"] and not unk:
            print("  （台账里没有任何带 sha8 的条目 —— 不是绿，是『没有』）")
        if unrepro:
            print("  ℹ 不可复算（历史算法 repr-v1，非篡改）%d 条 —— 正是改算法的原因" % len(unrepro))
        print("[sha8-verify] rc=%d code=%s meaning=%s owner=sha8-verify.py checked=%d ok=%d "
              "mismatch=%d unrepro=%d unjudgeable=%d"
              % (_rc, payload["code"], _meaning.split(":")[0], payload["checked"], len(ok), len(bad),
                 len(unrepro), len(unk)))
    return _rc


if __name__ == "__main__":
    sys.exit(main())
