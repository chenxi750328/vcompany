#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""`verified_by_ag` 那格的写入口径测量（906：它是 895 唯一依据，而它没有写入留痕）。

★ 本件不能回答什么：
  · 不判「这个人有没有真核过」—— 只判**台账里有没有留下"谁把它设成这个值"的动作**。
  · 不判该不该有核验人（那是 0682 的政策题）。
  · 不判自核是否**有意**：同一席位既签又核，可能真是独立复核，也可能是图省事，
    台账在这两种之间**没有分辨力**，本件只把这类卡列出来，不替审计下结论。

★ 为什么要有这件：`verified_by_ag` 是「done 是否真被核过」的唯一依据（895），
  但它由 gate 直接写进结果行，**change_history 里没有对应动作** ⇒
  「谁核的」与「谁写了自己的名字」在台账上**同形**（890 的形态落在最要紧的一格）。
"""
import argparse
import datetime as _dt
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REG = os.environ.get("TASK_REGISTRY") or os.path.join(ROOT, "data", "task-registry.jsonl")
CLONES = os.path.join(ROOT, "config", "agnet", "clones.json")
ROSTER = os.path.join(ROOT, "config", "dispatch", "roster.json")

# 非席位的"人"：总裁是人类（合法）；`wake` 之类是**机制名**，写进人名字段就是错的
HUMAN_OK = {"总裁", "president"}
MECH_NAMES = {"wake", "auto", "cron", "schedule", "system", "--"}


def now_iso():
    return _dt.datetime.now(_dt.timezone(_dt.timedelta(hours=8))).replace(microsecond=0).isoformat()


def load_last(path):
    last = {}
    with open(path, encoding="utf-8", errors="ignore") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                d = json.loads(line)
            except Exception:
                continue
            if isinstance(d, dict) and d.get("id"):
                last[d["id"]] = d
    return last


def resolver():
    """value → 席位 id 的解析链：clone_id / ledger_actor / roster.id / roster.name。"""
    m = {}
    try:
        for c in json.load(open(CLONES, encoding="utf-8")).get("clones", []):
            cid = str(c.get("clone_id") or "")
            if not cid:
                continue
            for k in (cid, c.get("ledger_actor")):
                if k:
                    m[str(k)] = cid
    except Exception:
        pass
    try:
        for a in json.load(open(ROSTER, encoding="utf-8")).get("ags", []):
            aid = str(a.get("id") or "")
            if not aid:
                continue
            m.setdefault(aid, aid)
            if a.get("name"):
                m.setdefault(str(a["name"]), aid)
    except Exception:
        pass
    return m


_EV_RE = None


def _note_states(row):
    """note 里有没有「可复算的核验痕迹」（VP 903：他读了 verified_by_ag 却没读 note）。

    ★ 为什么单列：`verified_by_ag` 是一个**结论字段**，note 是**过程字段**。
      只看结论字段 ⇒ 「谁核的、何时、核验件在哪」全在同一个对象的另一个键里（897 第三形态）。
      这四档的改法完全不同：
        note 空          ⇒ 连过程都没有（补不了证据，只能重核）
        note 有但无落点  ⇒ 有说法没地址（869：不可复算的来源比没有来源更危险）
        有核验件路径     ⇒ 可复算（读者能自己去读那个文件）
        给了 sha/commit  ⇒ 更强：能钉住是哪一版
    """
    global _EV_RE
    if _EV_RE is None:
        import re as _re
        _EV_RE = (_re.compile(r"reports/evidence/\S+"), _re.compile(r"\b[0-9a-f]{8}\b"))
    note = str(row.get("note") or "").strip()
    if not note:
        return "note_empty"
    ev, sha = _EV_RE
    if ev.search(note):
        return "has_evidence_path"
    if sha.search(note):
        return "has_sha_only"
    if "核验" in note:
        return "note_claim_only"
    return "note_no_trace"


def _recent_history_actions(row):
    return [str(c.get("action") or "") for c in (row.get("change_history") or []) if isinstance(c, dict)]


def measure(rows):
    res = resolver()
    has = [r for r in rows if str(r.get("verified_by_ag") or "").strip()]
    traced, untraced, mech, unknown, selfverify = [], [], [], [], []
    note_states, note_traced = {}, []
    for r in has:
        v = str(r["verified_by_ag"]).strip()
        acts = _recent_history_actions(r)
        # 写入留痕：change_history 里出现核验类动作（verif / 核验 / review 的 verified 动作）
        _ns = _note_states(r)
        note_states[_ns] = note_states.get(_ns, 0) + 1
        if _ns in ("has_evidence_path", "has_sha_only"):
            note_traced.append(r["id"])
        if any("verif" in a.lower() or "核验" in a for a in acts):
            traced.append(r["id"])
        else:
            untraced.append(r["id"])
        if v.lower() in MECH_NAMES:
            mech.append((r["id"], v))
            continue
        if v in HUMAN_OK:
            continue
        seat = res.get(v)
        if not seat:
            unknown.append((r["id"], v))
            continue
        # 自核：核验席位 == owner 席位，或与任一签名条目的会话所属席位相同（会话解析在 gate，这里只看 owner）
        if seat == str(r.get("owner_seat") or ""):
            selfverify.append((r["id"], v))
    return {
        "measured_at": now_iso(),
        "registry": REG,
        "cards_total": len(rows),
        "verified_set": len(has),
        "verified_rate": round(len(has) / len(rows), 4) if rows else 0.0,
        "write_trace_found": len(traced),
        "write_trace_missing": len(untraced),
        "mech_name_as_person": len(mech),
        "value_unresolvable": len(unknown),
        "self_verify_by_owner": len(selfverify),
        "samples": {
            "write_trace_missing": sorted(untraced)[:10],
            "mech_name_as_person": sorted(mech)[:10],
            "value_unresolvable": sorted(unknown)[:10],
            "self_verify_by_owner": sorted(selfverify)[:10],
        },
        # ★ 903：结论字段（verified_by_ag）之外，必须再看过程字段（note）
        "note_states": note_states,
        "note_with_recomputable_trace": len(note_traced),
        "note_without_recomputable_trace": len(has) - len(note_traced),
        "partition_ok": len(traced) + len(untraced) == len(has)
                        and sum(note_states.values()) == len(has),
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    if not os.path.exists(REG):
        print(json.dumps({"status": "error", "code": "E_NO_REGISTRY", "registry": REG},
                         ensure_ascii=False) if a.json else "E_NO_REGISTRY: %s" % REG)
        return 2
    m = measure(load_last(REG).values())
    if a.json:
        print(json.dumps(m, ensure_ascii=False, indent=1))
        return 0
    print("verified_by_ag 有值 %d / %d 张（%.1f%%）"
          % (m["verified_set"], m["cards_total"], 100 * m["verified_rate"]))
    print("★ 写入留痕：有 %d ｜**没有 %d**（change_history 里找不到『谁设了它』）"
          % (m["write_trace_found"], m["write_trace_missing"]))
    print("取值体检：机制名当人名 %d｜解析不出席位 %d｜与 owner 同席（疑似自核）%d"
          % (m["mech_name_as_person"], m["value_unresolvable"], m["self_verify_by_owner"]))
    print("★ note（过程字段）体检：可复算痕迹 %d ｜**没有可复算痕迹 %d**｜分档 %s"
          % (m["note_with_recomputable_trace"], m["note_without_recomputable_trace"],
             ", ".join("%s=%d" % (k, v) for k, v in sorted(m["note_states"].items()))))
    print("measured_at=%s｜★ 本件不判『有没有人真核过』，只判『台账有没有记谁设的』" % m["measured_at"])
    for k, v in m["samples"].items():
        if v:
            print("  %s: %s" % (k, ", ".join(str(x) for x in v[:6])))
    return 0 if m["partition_ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
