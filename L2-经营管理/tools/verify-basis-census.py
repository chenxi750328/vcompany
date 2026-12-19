#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""「核验过」必须报基：谁写的名字（verified_by_ag）+ **留痕落在哪个 action / 哪个 by_session / 什么 ts**。

★ 由来（陈正齐 2026-11-29T11:22 自我更正，我认并机检化）：
  他复核 0570 时先看到 `verified_by_ag=chenzhengqi` 而 change_history 里没有 action=verified_by/field_set，
  差点下结论「我没核过 0570，这格是幽灵签名」。查全之后发现留痕在 **action=note**（行 8367，by_session=他的会话）。
  ⇒ 他错在只查了一类 action；而正确的做法是**读完两处再开口**。
  ⇒ 由此他提出一条同族规矩：**报「核验过」也必须报基** —— 必须给出 action / by_session / ts，
     否则「我核过」与「没核过」在台账上同形（VP 0685 要修的洞；0672 同族）。

★ 与 done-verify-gap.py 的分工（不许重复造）：
  · done-verify-gap.py 数的是**三态**（字段缺失／None／有人名）——「有没有名字」。
  · 本件数的是**基础**（basis）——「这个名字凭什么成立、落在哪条留痕上」。
    两者正交：有人名但无基 = 幽灵签名；有基但无人名 = 核验写了没人认领。

★ 分类（互斥四档）：
    modern      : change_history 有 action=verified_by（0685 之后的新写法）
    legacy_note : 无 verified_by，但有一条 **note 类** action，其 by 不是卡主（owner_seat）且带 by_session
                  ⇒ 核验写在质检人自己的 note 里（0685 之前的写法，0570 就是这种）
    legacy_note_mismatch : 有 note 类留痕，但**署名无一 == verified_by_ag** ⇒ 基不可信（第五档，陈正齐 12:45）
    ghost       : 有核验人名字，但上面几条都找不到 ⇒ **无基**
    unset       : 根本没有核验人名字
  未接入 = legacy_note + ghost（口径闭合：已接入 modern + 未接入 = 有名字的卡数）

用法：
  python3 tools/verify-basis-census.py                 # 全表清点
  python3 tools/verify-basis-census.py --id TSK-DEL-0570   # 单卡详单
  python3 tools/verify-basis-census.py --json
"""
import argparse
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REG = os.environ.get("TASK_REGISTRY") or os.path.join(ROOT, "data", "task-registry.jsonl")
sys.path.insert(0, os.path.join(ROOT, "tools"))
try:
    from _judge_guard import bucket_sum_line
except Exception:                                     # pragma: no cover
    bucket_sum_line = None

NOTE_ACTIONS = ("note", "note_overwritten", "note_cleared")


def roster_ids():
    """编制表里的合法席位 id（用来区分「名字是一个席位」与「名字是个词」）。"""
    ids = set()
    for p in (os.path.join(ROOT, "config", "dispatch", "roster.json"),
              os.path.join(ROOT, "config", "agnet", "clones.json")):
        try:
            d = json.load(open(p, encoding="utf-8"))
        except Exception:
            continue
        for k in ("seats", "clones", "agents", "members"):
            v = d.get(k)
            if isinstance(v, dict):
                ids |= set(v.keys())
            elif isinstance(v, list):
                for it in v:
                    if isinstance(it, dict):
                        for kk in ("id", "ag_id", "clone_id", "seat", "name"):
                            if it.get(kk):
                                ids.add(str(it[kk]))
    return ids


def value_kind(vba, ids):
    """核验人那一格**装的是什么**：一个席位 / 一个中文名（别名，查不到留痕）/ 一个非身份词。"""
    v = str(vba or "").strip()
    if not v:
        return "empty"
    if v in ids:
        return "seat"
    if all("\u4e00" <= ch <= "\u9fff" for ch in v) and v:
        return "chinese_name"
    return "not_an_identity"


def load_last(path):
    last = {}
    n = 0
    with open(path, encoding="utf-8", errors="ignore") as f:
        for i, line in enumerate(f, 1):
            line = line.strip()
            if not line:
                continue
            try:
                d = json.loads(line)
            except Exception:
                continue
            tid = d.get("id") or d.get("task_id")
            if not tid:
                continue
            n += 1
            last[tid] = (i, d)
    return last, n


def classify(tid, row):
    """返回 (class, basis)。basis 三件套：action / by_session / ts —— 少一件就不算基。"""
    ch = row.get("change_history") or []
    vba = str(row.get("verified_by_ag") or "").strip()
    owner = str(row.get("owner_seat") or "").strip()

    vb = [h for h in ch if h.get("action") == "verified_by"]
    if vb:
        h = vb[-1]
        return "modern", {"action": "verified_by", "by": h.get("by"), "by_session": h.get("by_session"),
                          "ts": h.get("ts"), "to": h.get("to"),
                          "reason_sha8": h.get("reason_sha8"), "note_sha8": h.get("note_sha8")}

    if vba:
        # 0685 之前的写法：核验写在**核验人自己**的 note 里
        # ★ 排序必须是「署名本人写的」优先，而不是「最后一条」：
        #   0570 实测：最后一条 note 是 VP 15:56:07 的关单说明（by=chenxiaojiu），
        #   真正的核验留痕是 14:46:24 那条 by=chenzhengqi 的 note。
        #   取 last 就会把「别人写的说明」当成「他核过的基」——**署名与留痕又同形了**，正是本件要治的病。
        # ★ 陈正齐 12:45：**卡主自己写的 note 也不能算"有基"**，但它证明"确实有人留过字"
        #   ⇒ 归 mismatch（署名不符），不归 ghost（无任何留痕）。0478 就是这个形状：
        #   vba=chenzhengqi、owner=chenxiaojiu、note 全是 chenxiaojiu 写的 ⇒ 他数 7 张、我原口径 6 张。
        cands_all = [h for h in ch
                     if h.get("action") in NOTE_ACTIONS and str(h.get("by_session") or "").strip()]
        cands = [h for h in cands_all if str(h.get("by") or "").strip() not in ("", owner)]
        same = [h for h in cands if str(h.get("by") or "").strip() == vba]
        pick, match = (same[-1], "by==verified_by_ag") if same else (
            (cands[-1], "by!=owner（署名不一致，弱基）") if cands else
            ((cands_all[-1], "by==owner（卡主自写，署名不符）") if cands_all else (None, None)))
        if pick is not None:
            # ★ 陈正齐 2026-11-29T12:45 §二：**第五档**。有 note 类留痕但**署名从来不是 verified_by_ag**
            #   ⇒ 名字在、核验说明不是他写的。这与本件要治的病同形：**「谁核的」与「谁写了这段字」同形**。
            #   实测 7 张（0478/0519/0558/0578/0608/0624/0632）被旧口径算进"有基"，实际是"基不可信"。
            _cls = "legacy_note" if same else "legacy_note_mismatch"
            return _cls, {"action": pick.get("action"), "by": pick.get("by"),
                          "by_session": pick.get("by_session"), "ts": pick.get("ts"),
                          "match": match,
                          "reason_head": str(pick.get("reason") or "")[:60]}
        return "ghost", {"action": None, "by_session": None, "ts": None,
                         "why": "有 verified_by_ag=%r 但 change_history 里既无 verified_by、也无核验人自己的 note 类留痕" % vba}
    return "unset", None



def triage(last, ids):
    """三类清单（陈正齐 12:45 §四）：① 脏值（值本身不是身份） ② 有值但完全无留痕 ③ 有 note 但署名不符。

    ★ 每行必须带「是否可恢复」列：能恢复的只有"曾经存在、且被 note_overwritten/lost_refs 记下了被覆盖"这一种，
      其余一律只能标『不可复算』。**补留痕 = 造历史**（VP 也这么说）。
    """
    out = []
    for tid, (ln, row) in last.items():
        cls, basis = classify(tid, row)
        vba = row.get("verified_by_ag")
        if cls in ("modern", "legacy_note"):
            continue
        if not str(vba or "").strip():
            continue          # 没名字的卡不在这三类里（它不属于"基不可信"，属于"还没人核"）
        kind = value_kind(vba, ids)
        if kind != "seat":
            cat, action = "①", "归一成 ag_id 或清空（这是**脏值**，不是缺留痕）"
        elif cls == "legacy_note_mismatch":
            cat, action = "③", "标『基不可信』；要锚只能第二席按新写法重核一次（不许代补）"
        else:
            cat, action = "②", "标『不可复算』（**不可补**，补=造历史）"
        rec = _recoverable(row)
        out.append({"id": tid, "line": ln, "verified_by_ag": vba, "value_kind": kind,
                    "category": cat, "class": cls, "recoverable": rec["ok"],
                    "recover_how": rec["how"], "action": action})
    out.sort(key=lambda d: (d["category"], d["id"]))
    return out


def _recoverable(row):
    """该卡是否有"被覆盖但记录在案"的留痕可恢复（lost_refs / note_overwritten 的 old_len>new_len）。"""
    for h in (row.get("change_history") or []):
        if h.get("action") == "note_overwritten":
            refs = h.get("lost_refs") or []
            if (row.get("id") in (refs or [])) or (h.get("old_len") or 0) > (h.get("new_len") or 0):
                return {"ok": True, "how": "note_overwritten old_len=%s→new_len=%s lost_refs=%s"
                                            % (h.get("old_len"), h.get("new_len"), refs)}
    return {"ok": False, "how": "无 note_overwritten/lost_refs ⇒ 无记录可恢复"}


def verify_object_absent(last):
    """CTO 2026-11-29T12:51 §三-②：有人被记为"核验过"，而卡上**没有被核验的那一签**。

    谓词：末行 status ∈ {done, closed} 且 `verified_by_ag` 非空，但 `agreements` 里没有 role=executor。
    ⇒ 这不是"核验没做"，是**核验的对象不存在**；两者在报表上都是"已核验"，处置却相反
      （前者去催核验；后者先问"被核的是什么"）。
    ★ 每条必须带**两个时刻**（CTO §四）：末行 `updated_ts` 与 executor 签的 `at`（不存在就是 absent）。
    """
    out = []
    for tid, (ln, row) in last.items():
        vba = str(row.get("verified_by_ag") or "").strip()
        st = str(row.get("status") or "")
        if not vba or st not in ("done", "closed"):
            continue
        execs = [a for a in (row.get("agreements") or [])
                 if isinstance(a, dict) and a.get("role") == "executor"]
        if execs:
            continue
        out.append({"id": tid, "line": ln, "status": st, "verified_by_ag": vba,
                    "row_updated_ts": row.get("updated_ts"), "executor_at": None,
                    "code": "E_VERIFY_OBJECT_ABSENT"})
    out.sort(key=lambda d: d["id"])
    return out


def value_split(rows_field="verified_by_ag"):
    """同一字段里"一个人的两种写法"与"根本不是人"的写法（CTO §三-③）。

    ★ 按字面分组会静默分裂：`陈方思` 与 `chenfangsi` 会被数成两个人。
      本函数只做**同字面内分裂**的机械检出，归一真源仍在 `tools/actor-alias.py`（L0 才能出规范名）。
    """
    import collections
    raw = collections.Counter()
    for tid, (_ln, row) in last.items() if isinstance(last, dict) else []:
        v = str(row.get(rows_field) or "").strip()
        if v:
            raw[v] += 1
    return dict(raw)

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--id", help="只详单这一张")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--limit", type=int, default=0, help="ghost/legacy 明细最多打几条")
    # ★ 2026-11-29T12:5x（我向陈正齐承诺"出逐张清单交 VP 决定补不补"）：
    #   「ghost 54」这个数只能证明量，不能证明"每张缺什么" ⇒ 单独一个开关出逐张清单，机读也给。
    ap.add_argument("--verify-object", action="store_true",
                    help="CTO §三-②：verified_by_ag 有值但**无 executor 签**（核验的对象不存在）")
    ap.add_argument("--triage", action="store_true",
                    help="三类清单（脏值/无留痕/署名不符）+ 是否可恢复 + 建议动作（**只出清单，不批量回写**）")
    ap.add_argument("--ghosts", action="store_true",
                    help="只出 ghost（有名字但无基）逐张清单：卡号 / 核验人格子 / 该格是不是席位 / 缺的是哪一件")
    a = ap.parse_args()

    last, nrows = load_last(REG)
    if a.id:
        if a.id not in last:
            print("找不到卡 %s" % a.id, file=sys.stderr)
            return 2
        ln, row = last[a.id]
        cls, basis = classify(a.id, row)
        print("卡 %s（末行 %d）status=%s verified_by_ag=%r owner_seat=%r"
              % (a.id, ln, row.get("status"), row.get("verified_by_ag"), row.get("owner_seat")))
        print("  分类 = %s" % cls)
        print("  基   = %s" % json.dumps(basis, ensure_ascii=False))
        return 0 if cls in ("modern", "legacy_note") else 3   # mismatch 与 ghost 同侧：都不可当"已核验"

    ids = roster_ids()
    if a.verify_object:
        items = verify_object_absent(last)
        if a.json:
            print(json.dumps({"domain_cards": len(last), "n": len(items), "items": items,
                              "code": ("E_VERIFY_OBJECT_ABSENT" if items else None)},
                             ensure_ascii=False, indent=1))
        else:
            print("已核验但**核验对象不存在**（有 verified_by_ag、无 executor 签）｜域 %d 卡｜**%d 张**"
                  % (len(last), len(items)))
            for i in items[:12]:
                print("  %-30s status=%-7s verified_by_ag=%-14r 末行 updated_ts=%s ｜executor 签=absent"
                      % (i["id"], i["status"], i["verified_by_ag"], i["row_updated_ts"]))
        return 0 if not items else 3
    if a.triage:
        items = triage(last, ids)
        if a.json:
            print(json.dumps({"domain": os.path.basename(REG), "items": items, "n": len(items),
                              "by_category": {c: sum(1 for i in items if i["category"] == c)
                                              for c in ("①", "②", "③")},
                              "note": "只出清单，不批量回写：可恢复的只有 note_overwritten/lost_refs 记下的那种，"
                                      "其余一律标『不可复算』（**补留痕 = 造历史**）"}, ensure_ascii=False, indent=1))
            return 0 if not items else 3
        print("基础清单（%s）｜共 %d 张 —— **只出清单，不批量回写**"
              % (os.path.basename(REG), len(items)))
        _b = {}
        for i in items:
            _b[i["category"]] = _b.get(i["category"], 0) + 1
        print("  ① 脏值 %d ／ ② 有值无留痕 %d ／ ③ 有 note 但署名不符 %d"
              % (_b.get("①", 0), _b.get("②", 0), _b.get("③", 0)))
        print("  %-6s %-16s %-10s %-6s %-6s %s" % ("卡号", "verified_by_ag", "值类别", "分类", "可恢复", "建议动作"))
        for i in items:
            print("  %-6s %-16s %-10s %-6s %-6s %s"
                  % (i["id"], str(i["verified_by_ag"])[:16], i["value_kind"], i["category"],
                     "是" if i["recoverable"] else "否", i["action"]))
            if i["recoverable"]:
                print("        └ %s" % i["recover_how"])
        return 0 if not items else 3
    if a.ghosts:
        _ghosts = []
        for tid, (ln, row) in last.items():
            cls, basis = classify(tid, row)
            if cls != "ghost":
                continue
            vba = row.get("verified_by_ag")
            _ghosts.append({"task_id": tid, "line": ln, "verified_by_ag": vba,
                            "value_kind": value_kind(vba, ids),
                            "missing": "action=verified_by/field_set 与 note 里的核验说明都没有",
                            "status": row.get("status"), "owner_seat": row.get("owner_seat")})
        _ghosts.sort(key=lambda d: d["task_id"])
        if a.json:
            print(json.dumps({"domain": os.path.basename(REG), "ghosts": len(_ghosts),
                              "by_value_kind": {k: sum(1 for g in _ghosts if g["value_kind"] == k)
                                                for k in sorted({g["value_kind"] for g in _ghosts})},
                              "items": _ghosts}, ensure_ascii=False, indent=1))
            return 0 if not _ghosts else 3
        print("ghost 清单（有核验人名字，但台账里找不到他核验的依据）｜域 %s｜共 %d 张"
              % (os.path.basename(REG), len(_ghosts)))
        print("缺的是哪一件：%s" % (_ghosts[0]["missing"] if _ghosts else "（无）"))
        for g in _ghosts:
            print("  %-14s 行%-6s 核验人=%-16r 值类别=%-14s status=%-11s owner=%r"
                  % (g["task_id"], g["line"], g["verified_by_ag"], g["value_kind"], g["status"], g["owner_seat"]))
        _k = {}
        for g in _ghosts:
            _k[g["value_kind"]] = _k.get(g["value_kind"], 0) + 1
        print("值类别分布：" + " ／ ".join("%s %d" % (k, v) for k, v in sorted(_k.items(), key=lambda kv: -kv[1])))
        return 0 if not _ghosts else 3
    tally = {"modern": [], "legacy_note": [], "legacy_note_mismatch": [], "ghost": [], "unset": []}
    kinds = {}
    for tid, (ln, row) in last.items():
        cls, basis = classify(tid, row)
        tally[cls].append((tid, ln, row.get("verified_by_ag"), basis))
        kinds[value_kind(row.get("verified_by_ag"), ids)] = kinds.get(value_kind(row.get("verified_by_ag"), ids), 0) + 1

    named = (len(tally["modern"]) + len(tally["legacy_note"])
             + len(tally["legacy_note_mismatch"]) + len(tally["ghost"]))
    print("域 = %s ｜ 卡数 %d（末行口径，每卡取最后一行）" % (os.path.basename(REG), len(last)))
    print("有核验人名字的卡 : %d ｜ 其中：modern %d ／ legacy_note %d ／ **legacy_note_mismatch %d** ／ **ghost %d**"
          % (named, len(tally["modern"]), len(tally["legacy_note"]),
             len(tally["legacy_note_mismatch"]), len(tally["ghost"])))
    print("  ★legacy_note_mismatch = 有 note 类留痕但**署名无一 == verified_by_ag**（基不可信，不计入『有基』）")
    if bucket_sum_line:
        print(bucket_sum_line([("已接入(有基·新写法)", len(tally["modern"])),
                               ("已接入(旧写法·本人 note)", len(tally["legacy_note"])),
                               ("未接入(旧写法·**署名不符**)", len(tally["legacy_note_mismatch"])),
                               ("未接入(**无基**·幽灵候选)", len(tally["ghost"]))],
                              named, label="核验留痕基础"))
    print("无核验人名字的卡 : %d（不参与上面的分母）" % len(tally["unset"]))
    print("核验人那一格**装的是什么**（同一张报表上必须分开，否则「名字是个词」与「名字是个人」同形）：")
    for k, v in sorted(kinds.items(), key=lambda kv: -kv[1]):
        print("   %-16s %d" % (k, v))
    _junk = [t for t, _l, v, _b in tally["ghost"] if value_kind(v, ids) != "seat"]
    if _junk:
        print("   ⚠ 其中 %d 张的核验人**不是一个席位**（如 %r）：无基 + 值非身份，双重不成立"
              % (len(_junk), sorted({str(v) for t, _l, v, _b in tally["ghost"]
                                     if value_kind(v, ids) != "seat"})[:4]))
    show = a.limit or 8
    for name, key in (("ghost（无基，必须人看）", "ghost"),
                      ("legacy_note_mismatch（有 note 但署名不符，基不可信）", "legacy_note_mismatch"),
                      ("legacy_note（旧写法，有基）", "legacy_note")):
        rows = tally[key]
        if not rows:
            continue
        print("\n%s：共 %d 张，列前 %d" % (name, len(rows), min(show, len(rows))))
        for tid, ln, vba, basis in rows[:show]:
            print("  %-14s 行%-6s verified_by_ag=%-14r %s"
                  % (tid, ln, vba, json.dumps(basis, ensure_ascii=False)[:150]))
    if a.json:
        print(json.dumps({"domain": os.path.basename(REG), "cards": len(last),
                          # 契约 §1（§9.327）批量自证：整表盘点 = 批量路径
                          "ran": len(last), "total": len(last), "batch_complete": True,
                          "tally": {k: len(v) for k, v in tally.items()},
                          "ghost_ids": [t for t, _l, _v, _b in tally["ghost"]],
                          "legacy_ids": [t for t, _l, _v, _b in tally["legacy_note"]],
                          "mismatch_ids": [t for t, _l, _v, _b in tally["legacy_note_mismatch"]]},
                         ensure_ascii=False))
    return 0 if not tally["ghost"] else 3


if __name__ == "__main__":
    sys.exit(main())
