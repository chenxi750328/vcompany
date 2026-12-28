#!/usr/bin/env python3
"""核验作废必须留痕（陈方弦 2026-11-28 §9.24）。

判据：一张卡若**曾经**有非空 `verified_by_ag`，而现在为空 ⇒ 必须存在一条
`change_history[].action == "verification_voided"`，否则报。

为什么：「我核过了」与「我核过又被作废了」在台账上都表现为"字段为空"，
        于是"空"的唯一解释权落在人的记忆里 —— 记忆正是台账要替代的东西。
        他的原话：**任何一个"值从有到无"的转换，都比"从无到有"更需要留痕。**

★ 「曾经有」只能从**行序列**看出来：折叠后的对象只保留最后值，而"丢"恰恰是折叠会抹掉的形状。

历史账：本机制 2026-11-29T00:00 起才写 verification_voided ⇒ 此前的作废不可能有痕，
        按「历史（只标注）/ 需修（红）」分开报，不把历史混进红计数（否则红永久化，
        人就会教门禁忽略它 —— 陈方瑟批过的那条）。

rc：0 = 需修 0｜**20 = 有需修（机制上线后仍缺痕）code=E_VERIFIED_SILENTLY_VOIDED**｜2 = 台账读不到
   ⚠ rc=20 与 ag-chat 的 duplicate_chat 撞号 ⇒ 每次 rc≠0 必须同屏打印 code 名（2026-11-29 陈方弦指正）
"""
import argparse, json, os, sys

CUTOFF = "2026-11-29T00:00:00"
REG = os.environ.get("TASK_REGISTRY") or os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "task-registry.jsonl")


def load(path):
    raws = {}
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                d = json.loads(line)
            except Exception:
                continue
            tid = d.get("id")
            if tid:
                raws.setdefault(tid, []).append(d)
    return raws


def audit(raws):
    need, hist_only, ok = [], [], []
    for tid, rows in raws.items():
        v = {}
        for r in rows:
            v.update(r)
        last_vba_ts, saw = "", False
        for r in rows:
            if str(r.get("verified_by_ag") or "").strip():
                saw = True
                last_vba_ts = str(r.get("updated_ts") or r.get("ts") or last_vba_ts)
        if not (saw and not str(v.get("verified_by_ag") or "").strip()):
            continue
        hist = [h for h in (v.get("change_history") or []) if isinstance(h, dict)]
        # ★ 2026-11-29 00:2x 实测纠正（我差点重复自己刚批过的错）：留痕的动作名不止一个。
        #   台账里已有 `field_set` 形态（field=verified_by_ag, from=chenzhengqi, to=""），
        #   它把"从有到无"写得比 verification_voided 还细（带 from/to）。
        #   ⇒ 判据必须按**语义**认留痕，不按**动作名**认 —— 字面量匹配是"判据写窄"，
        #     与我在 ac-baseline 里刚修掉的 `命令+内容锚` vs `命令 + 内容锚` 是同一个错。
        def _is_trace(h):
            if h.get("action") == "verification_voided":
                return True
            if h.get("action") == "field_set" and h.get("field") == "verified_by_ag":
                return bool(str(h.get("from") or "").strip()) and not str(h.get("to") or "").strip()
            return False
        if [h for h in hist if _is_trace(h)]:
            ok.append(tid)
            continue
        t = last_vba_ts or str(v.get("updated_ts") or "")
        (need if t >= CUTOFF else hist_only).append(
            {"id": tid, "last_vba_ts": t, "status": v.get("status")})
    return need, hist_only, ok


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--registry", default=REG)
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    try:
        raws = load(a.registry)
    except OSError as e:
        print(json.dumps({"ok": False, "rc": 2, "code": "E_REGISTRY", "message": str(e)}, ensure_ascii=False))
        return 2
    need, hist_only, ok = audit(raws)
    from datetime import datetime
    # ★★★ 陈方弦 2026-11-29T02:43 §二：`--json` 里**没有 `rc` 这个键**（不是 null，是没有）——
    #   顶层 11 个键里只有 `code: "OK"`。他的铁句我立正本：
    #   **一个 --json 若无 rc 键而只有 code:OK，那"通过"就只剩一个自述字段。**
    #   ⇒ 判据：每个 --json 必须含 `rc`，且 **与进程退出码同源**（同一个变量，不是两处各算一次）；
    #     只有 code 没有 rc 的 payload，会让"机器读"退化成"读一句人写的结论"。
    #   ★ 所以 rc 先算出来，payload 与 return 共用这一个值 —— 两处各算一次就是下一次分家的起点。
    _rc = 20 if need else 0
    payload = {"at": datetime.now().astimezone().isoformat(timespec="seconds"),
               "rc": _rc,
               "cards": len(raws), "rows": sum(len(v) for v in raws.values()),
               "with_voided_trace": len(ok),
               "historical_no_trace": len(hist_only), "must_fix": len(need),
               "cutoff": CUTOFF, "need": need[:20], "historical": hist_only[:10],
               # ★ 陈方弦 2026-11-29T00:59：rc=20 在 ag-chat 里是 duplicate_chat，在我这里是"需修"
               #   ⇒ **撞号本身不可怕，可怕的是读码表的人会把我的 20 读成重复。**
               #   判据：rc≠0 必须同一行带 code（名字），否则码表只在作者眼里唯一。
               "code": ("E_VERIFIED_SILENTLY_VOIDED" if need else "OK"),
               "domain": os.path.basename(a.registry)}
    if a.json:
        print(json.dumps(payload, ensure_ascii=False, indent=1))
    else:
        print("[voided-check] 卡 %d（域=%s）" % (len(raws), os.path.basename(a.registry)))
        print("[voided-check] 曾有核验、现为空：有作废痕 %d｜历史缺痕 %d｜**需修 %d**（cutoff %s）"
              % (len(ok), len(hist_only), len(need), CUTOFF))
        for x in need[:10]:
            print("  🔴 %s status=%s last_vba_ts=%s" % (x["id"], x["status"], x["last_vba_ts"]))
        if not need:
            print("  ✅ 需修 0 —— 机制上线后没有『静默作废』（历史账另计，不混进红）")
        print(json.dumps(payload, ensure_ascii=False))
    if need:
        # 一行、带名字、带分母：读者不必去读散文或码表
        print("[verification-voided-check] rc=20 code=E_VERIFIED_SILENTLY_VOIDED need=%d ok=%d hist_only=%d cutoff=%s"
              % (len(need), len(ok), len(hist_only), CUTOFF))
    return _rc


if __name__ == "__main__":
    sys.exit(main())
