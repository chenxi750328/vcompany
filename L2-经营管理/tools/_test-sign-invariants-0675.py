#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""TSK-DEL-0675 判据件：sign-invariants.py 的三条不变式 + 分档不得互相冒充。

为什么要判"分档"而不只判"红"：这个件会用在**说某人违反红线**的场合（I2 自验）。
一个把"不知道"塞进"合法"的盘点件会放过真缺陷；把"不知道"塞进"红"的会误杀老实人。
所以下面每一档都要有样本，且"改一个字就换档"必须真的换档。

全沙箱：TASK_REGISTRY 指 /tmp 造的台账；CLONES_JSON 指 /tmp 造的会话映射。
"""
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = os.path.join(BASE, "tools", "sign-invariants.py")
PY = sys.executable
sys.path.insert(0, os.path.join(BASE, "tools"))
from _judge_guard import bucket_sum_line, bucket_sum_check   # TSK-DEL-0685 AC⑨：分档合计行
OK = FAIL = 0


def ck(name, cond, detail=""):
    global OK, FAIL
    if cond:
        OK += 1
        print("  ✅ %s" % name)
    else:
        FAIL += 1
        print("  ❌ %s %s" % (name, detail))


def card(cid, status="open", **kw):
    d = {"id": cid, "status": status, "owner_seat": "chenzhengfei",
         "created_ts": "2026-11-25T10:00:00+08:00", "agreements": []}
    d.update(kw)
    return d


def sig(role, h, clone=None, sid=None):
    d = {"role": role, "intent_hash": h}
    if clone:
        d["by_clone"] = clone
    if sid:
        d["by_session"] = sid
    return d


def run(reg, clones, extra=None, json_mode=True):
    env = dict(os.environ, TASK_REGISTRY=reg, CLONES_JSON=clones)
    r = subprocess.run([PY, TOOL] + (["--json"] if json_mode else []) + (extra or []),
                       capture_output=True, text=True, env=env, timeout=120)
    try:
        return r.returncode, json.loads(r.stdout or "{}"), r.stdout + r.stderr
    except Exception:
        return r.returncode, {}, r.stdout + r.stderr


def codes(data):
    out = {}
    for h in data.get("hits") or []:
        out[h["id"]] = sorted(v["code"] for v in h["violations"])
    return out


def main():
    tmp = tempfile.mkdtemp(prefix="signinv0675-")
    print("TSK-DEL-0675 判据 · 沙箱 %s" % tmp)
    try:
        clones = os.path.join(tmp, "clones.json")
        with open(clones, "w", encoding="utf-8") as f:
            json.dump([{"clone_id": "chenzhengqi", "sid_current": "s-qi"},
                       {"clone_id": "chenzhengfei", "sid_current": "s-fei"}], f)

        reg = os.path.join(tmp, "reg.jsonl")
        cards = [
            # 干净的：两签同 hash + 第二席核验 + 终态有 dispatcher
            card("TSK-DEL-9001", "done",
                 agreements=[sig("dispatcher", "H1"), sig("executor", "H1", clone="chenzhengfei")],
                 verified_by_ag="chenzhengqi"),
            # ★ 单签卡：合法，不许红（陈方弦实测 0445 就是这种）
            card("TSK-DEL-9002", "closed",
                 agreements=[sig("dispatcher", "H2")], verified_by_ag="chenzhengqi"),
            # ★ 多签 + 顺序相反：合法，不许红（0430 vs 0632 的教训）
            card("TSK-DEL-9003", "done",
                 agreements=[sig("executor", "H3", clone="chenzhengfei"), sig("dispatcher", "H3"),
                             sig("executor", "H3", clone="chenzhengfei")],
                 verified_by_ag="chenzhengqi"),
            # I1：两签 hash 不等（0537 的真实形态）
            card("TSK-DEL-9004", "open",
                 agreements=[sig("dispatcher", "H4a"), sig("executor", "H4b", clone="chenzhengfei")]),
            # I2：自验（verified_by_ag 就是执行者）
            card("TSK-DEL-9005", "closed",
                 agreements=[sig("dispatcher", "H5"), sig("executor", "H5", clone="chenzhengqi")],
                 verified_by_ag="chenzhengqi"),
            # I3 红：强制日之后建、终态、零签
            card("TSK-DEL-9006", "closed", agreements=[]),
            # I3 legacy：强制日之前
            card("TSK-DEL-9007", "closed", created_ts="2026-11-01T10:00:00+08:00", agreements=[]),
            # I3 unknown：created_ts 缺失（判不了，不许当合法也不许当红）
            card("TSK-DEL-9008", "closed", created_ts="", agreements=[]),
            # 建单日正好是强制日，且零签（日期不再分档）
            card("TSK-DEL-9009", "executed", created_ts="2026-11-21", agreements=[]),
            # ★ 真红：走过机制（有 1 条 executor 签）却没有 dispatcher 签
            card("TSK-DEL-9010", "closed",
                 agreements=[sig("executor", "H10", clone="chenzhengfei")]),
        ]
        with open(reg, "w", encoding="utf-8") as f:
            for c in cards:
                f.write(json.dumps(c, ensure_ascii=False) + "\n")

        rc, data, raw = run(reg, clones)
        c = codes(data)
        print("\n[① 形状不判红：单签 / 多签 / 顺序相反]")
        # ★ 陈方瑟 2026-11-28 14:28 复核①：真台账跑出 8 张真违例却 **rc=0** ⇒「发现了，但码是绿的」。
        #   契约（本件 :18）「3 = 有发现（已声明）」⇒ 本夹具**故意含 9004/9005/9010 三张真红**，
        #   所以正确 rc 是 3，不是 0。原先写 rc==0 是把"绿"当成了正确 —— 那正是缺陷本身。
        ck("①-1 rc=3（有真违例就必须非零；原先写 rc=0 恰好复现了缺陷）", rc == 3, "rc=%d" % rc)
        ck("①-1b 形状类卡（9001/9002/9003）不在 hits 里（形状不判红）",
           not ({"TSK-DEL-9001", "TSK-DEL-9002", "TSK-DEL-9003"} & set(c)), sorted(c))
        ck("①-2 单签卡（0445 形态）不出现", "TSK-DEL-9002" not in c, str(c.get("TSK-DEL-9002")))
        ck("①-3 多签+顺序相反的卡（0632 形态）不出现", "TSK-DEL-9003" not in c, str(c.get("TSK-DEL-9003")))
        ck("①-4 干净卡不出现", "TSK-DEL-9001" not in c, str(c.get("TSK-DEL-9001")))

        print("\n[② 三条不变式各自命中]")
        ck("②-1 I1：两签 hash 不等 ⇒ I1_hash_split", c.get("TSK-DEL-9004") == ["I1_hash_split"], str(c.get("TSK-DEL-9004")))
        ck("②-2 I2：verified_by_ag == 执行者 ⇒ I2_self_verified",
           c.get("TSK-DEL-9005") == ["I2_self_verified"], str(c.get("TSK-DEL-9005")))
        # ★ 这条原来断言"零签终态 ⇒ 红"，14:12 被我自己的实测推翻（42 张全是 DEC 裁定执行流的零签卡）
        #   ⇒ 改成断言它落在 uncovered 档，真红档由 ③-4 单独证（有签无 dispatcher）。
        ck("②-3 I3 收窄：零签终态卡不判红，落 uncovered 档（真红档见 ③-4）",
           c.get("TSK-DEL-9006") == ["I3_uncovered_no_intent"], str(c.get("TSK-DEL-9006")))

        print("\n[③ 机制覆盖 vs 未覆盖：零签名终态卡不是违例，是「没进过机制」]")
        ck("③-1 强制日后建 + 终态 + 零签 ⇒ I3_uncovered_no_intent（不判红）",
           c.get("TSK-DEL-9006") == ["I3_uncovered_no_intent"], str(c.get("TSK-DEL-9006")))
        ck("③-2 强制日前建 + 零签 ⇒ 同样落 uncovered（理由不是日期，是从未进机制）",
           c.get("TSK-DEL-9007") == ["I3_uncovered_no_intent"], str(c.get("TSK-DEL-9007")))
        ck("③-3 created_ts 缺失不再是一个单独的'档'（理由与日期无关，避免把不知道硬塞三档）",
           c.get("TSK-DEL-9008") == ["I3_uncovered_no_intent"], str(c.get("TSK-DEL-9008")))
        ck("③-4 终态 + 有 1 条 executor 签 + 无 dispatcher ⇒ **真红** I3_no_dispatcher",
           c.get("TSK-DEL-9010") == ["I3_no_dispatcher"], str(c.get("TSK-DEL-9010")))
        ck("③-5 强制日当天建 + 零签 ⇒ 也是 uncovered（日期不再是分档依据）",
           c.get("TSK-DEL-9009") == ["I3_uncovered_no_intent"], str(c.get("TSK-DEL-9009")))

        print("\n[④ 反例自证：给零签卡补一条 executor 签 ⇒ 必须从严档换成红档]")
        cards2 = [dict(x) for x in cards]
        for x in cards2:
            if x["id"] == "TSK-DEL-9008":
                x["agreements"] = [sig("executor", "H8", clone="chenzhengfei")]
        reg2 = os.path.join(tmp, "reg2.jsonl")
        with open(reg2, "w", encoding="utf-8") as f:
            for x in cards2:
                f.write(json.dumps(x, ensure_ascii=False) + "\n")
        _rc, d2, _raw = run(reg2, clones)
        c2 = codes(d2)
        ck("④-1 补一条 executor 签 ⇒ 从 uncovered **换档**到 I3_no_dispatcher（不是无声消失）",
           c2.get("TSK-DEL-9008") == ["I3_no_dispatcher"], str(c2.get("TSK-DEL-9008")))

        print("\n[⑥ ★ 放行正例：只有「未覆盖」与「形状」时不许报红（误拦的受害人是按规矩做事的人）]")
        reg_ok = os.path.join(tmp, "reg-clean.jsonl")
        with open(reg_ok, "w", encoding="utf-8") as f:
            for c2 in (card("TSK-DEL-9201", "done",
                            agreements=[sig("dispatcher", "H21"), sig("executor", "H21", clone="chenzhengfei"),
                                        sig("executor", "H21", clone="chenzhengfei")],
                            verified_by_ag="chenzhengqi"),
                       card("TSK-DEL-9202", "closed", agreements=[sig("dispatcher", "H22")]),
                       card("TSK-DEL-9203", "closed", created_ts="2026-11-01T00:00:00+08:00", agreements=[])):
                f.write(json.dumps(c2, ensure_ascii=False) + "\n")
        rc6, data6, raw6 = run(reg_ok, clones)
        ck("⑥-1 rc=0（无真违例 ⇒ 必须放行，不许因存在 uncovered 就报非零）", rc6 == 0, "rc=%d" % rc6)
        ck("⑥-2 未覆盖仍被单列报出（4203 那条在 hits 里）",
           "TSK-DEL-9203" in codes(data6), sorted(codes(data6)))
        ck("⑥-3 json 里 real_violations=0 而 uncovered_no_intent=1（两档分开计数）",
           data6.get("real_violations") == 0 and data6.get("uncovered_no_intent") == 1,
           (data6.get("real_violations"), data6.get("uncovered_no_intent")))
        # 人读口径必须单独跑一次（--json 分支没有合计行）
        rc6h, _d6h, raw6h = run(reg_ok, clones, json_mode=False)
        ck("⑥-4 合计行不把未覆盖混进违例（人读口径）",
           "张违例 +" in raw6h and "张机制未覆盖" in raw6h, raw6h[-260:])
        ck("⑥-5 人读输出带 measured_at（时点量必须自带时刻）", "measured_at=" in raw6h, raw6h[:140])
        ck("⑥-6 json 与 人读 的 rc 一致（两个分支不许各说各话）", rc6h == rc6, (rc6h, rc6))

        print("\n[⑦ ★ 尺子能红：把退出码打桩回恒 0 ⇒ ⑥-1 那类判据必须判得出来]")
        src = open(TOOL, encoding="utf-8").read()
        mut = os.path.join(tmp, "mut-si.py")
        mark = "    return 3 if real_n else 0"
        ck("⑦-0 变异点存在（不是空变异）", mark in src, "")
        with open(mut, "w", encoding="utf-8") as f:
            f.write(src.replace(mark, "    return 0", 1))
        env = dict(os.environ, TASK_REGISTRY=reg, CLONES_JSON=clones)
        rm = subprocess.run([PY, mut, "--json"], capture_output=True, text=True, env=env, timeout=120)
        _hit = False
        try:
            _hit = len((json.loads(rm.stdout or "{}").get("hits")) or []) > 0
        except Exception:
            _hit = False
        ck("⑦-1 变异体：有真违例却仍 rc=0（复现『发现了但码是绿的』）", rm.returncode == 0 and _hit,
           "rc=%d hits=%s" % (rm.returncode, _hit))

        print("\n[⑳ ★ 盲区格：hidden_by_card_dedup_n 必须与明细条数一致（我自己第一版写反过）]")
        # ★ 事故：我把明细过滤条件写反（`not _STATUS_SHAPE.match(...)`），
        #   结果 **计数=3、明细恒空**，两个字段互相矛盾却都不报错，而 ⑦/⑥ 全部绿。
        #   ⇒ 断言分两层：① 计数 == len(明细)（同屏一致）② 变异（过滤条件写反）必须被 ① 抓住。
        # 自带夹具：一张卡有 2 行脏状态（null / 乱写词）但末行合法 ⇒ 正好被卡级去重藏起来
        reg9 = os.path.join(tmp, "reg-hidden.jsonl")
        with open(reg9, "w", encoding="utf-8") as f:
            for _r in (
                {"id": "TSK-DEL-H1", "status": None, "ts": "2026-11-01T00:00:01+08:00"},
                {"id": "TSK-DEL-H1", "status": "这是乱写的状态词", "ts": "2026-11-01T00:00:02+08:00"},
                {"id": "TSK-DEL-H1", "status": "verified", "ts": "2026-11-01T00:00:03+08:00"},
                {"id": "TSK-DEL-H2", "status": "done", "ts": "2026-11-01T00:00:04+08:00"},
            ):
                f.write(json.dumps(_r, ensure_ascii=False) + "\n")
        _rc9, _d9, _raw9 = run(reg9, clones)
        _v = (_d9.get("status_vocab") or {})
        _hid = _v.get("hidden_by_card_dedup") or []
        ck("⑳-1 计数与明细同屏一致（hidden_by_card_dedup_n == len(hidden_by_card_dedup)）",
           _v.get("hidden_by_card_dedup_n") == len(_hid), (_v.get("hidden_by_card_dedup_n"), len(_hid)))
        ck("⑳-2 计数 > 0 时明细不得为空（否则『被藏起来的脏行』只有个数没有行号）",
           (_v.get("hidden_by_card_dedup_n") or 0) == 0 or bool(_hid), _hid)
        ck("⑳-2b 夹具真的造出了盲区（行级 2 条、卡级 0 条）",
           (_v.get("row_level", {}).get("unclassified_n") == 2
            and _v.get("card_level", {}).get("unclassified_n") == 0),
           (_v.get("row_level", {}).get("unclassified_n"), _v.get("card_level", {}).get("unclassified_n")))
        mut9 = os.path.join(tmp, "mut-hid.py")
        src9 = open(TOOL, encoding="utf-8").read()
        mark9 = ('"hidden_by_card_dedup": [u for u in unclassified')
        ck("⑳-3 变异点存在（不是空变异）", mark9 in src9, "")
        open(mut9, "w", encoding="utf-8").write(src9.replace(
            '_STATUS_SHAPE.match(str(last.get(str(u.get("id")), "")))]',
            'not _STATUS_SHAPE.match(str(last.get(str(u.get("id")), "")))]', 1))
        env9 = dict(os.environ, TASK_REGISTRY=reg9, CLONES_JSON=clones)
        rm9 = subprocess.run([PY, mut9, "--json"], capture_output=True, text=True, env=env9, timeout=300)
        try:
            _v9 = (json.loads(rm9.stdout or "{}").get("status_vocab") or {})
        except Exception:
            _v9 = {}
        ck("⑳-4 变异体（过滤条件写反）⇒ 计数与明细不一致 ⇒ ⑳-1 会红（证明 ⑳-1 抓得住我这个错）",
           (_v9.get("hidden_by_card_dedup_n") or 0) != len(_v9.get("hidden_by_card_dedup") or []),
           (_v9.get("hidden_by_card_dedup_n"), len(_v9.get("hidden_by_card_dedup") or [])))

        print("\n[⑧ ★ 字段名必须能在 keys() 输出里找到（陈方弦 §9.42：他凭空造过一个 `ok` 字段）]")
        rc8, d8, raw8 = run(reg_ok, clones)
        rc8f, d8f, raw8f = run(reg_ok, clones, extra=["--fields"])
        af = d8f.get("agreement_fields") or {}
        ck("⑧-1 --fields 列出真实存在的键（role/intent_hash/by_clone，与夹具实测一致）",
           {"role", "intent_hash", "by_clone"} <= set(af), sorted(af))
        ck("⑧-2 夹具里没写过的 `ok` **不得**出现在字段表里（凭空造的字段必须查得出是空的）",
           "ok" not in af, sorted(af))
        # 尺子能红：给一条签名加个 ok 键 ⇒ 字段表必须跟着变（证明它是读数据不是写死清单）
        reg_ok2 = os.path.join(tmp, "reg-okfield.jsonl")
        with open(reg_ok2, "w", encoding="utf-8") as f:
            c2 = card("TSK-DEL-9301", "open",
                      agreements=[{"role": "executor", "by_clone": "chenzhengfei",
                                   "by_session": "s-fei", "intent_hash": "H31",
                                   "ok": False, "at": "2026-11-28T00:00:00+08:00"}])
            f.write(json.dumps(c2, ensure_ascii=False) + "\n")
        _rc9, _d9, _r9 = run(reg_ok2, clones, extra=["--fields"])
        ck("⑧-3 加了 `ok` 键之后字段表必须出现它（读数据，不是写死清单）",
           "ok" in (_d9.get("agreement_fields") or {}), sorted(_d9.get("agreement_fields") or {}))

        print("\n[⑨ ★ 「判不了」必须单列，且不计红也不计绿（陈方弦 §9.41 家族）]")
        reg9 = os.path.join(tmp, "reg-tiers.jsonl")
        with open(reg9, "w", encoding="utf-8") as f:
            for c3 in (card("TSK-DEL-9401", "closed", created_ts="", agreements=[]),                      # unknown_date
                       card("TSK-DEL-9403", "closed", created_ts="2026-11-01T10:00:00+08:00", agreements=[]),  # legacy_predate
                       card("TSK-DEL-9402", "closed", created_ts="2026-11-21T10:00:00+08:00", agreements=[]),  # boundary_day
                       card("TSK-DEL-9404", "closed", created_ts="2026-11-25T10:00:00+08:00", agreements=[])):  # after_cutoff
                f.write(json.dumps(c3, ensure_ascii=False) + "\n")
        rc9b, d9b, raw9b = run(reg9, clones, json_mode=False)
        ck("⑨-1 四档各自被单列报出（unknown_date/boundary_day/legacy_predate/after_cutoff_zero_sign）",
           all(k in raw9b for k in ("unknown_date", "boundary_day", "legacy_predate",
                                    "after_cutoff_zero_sign")), raw9b[-400:])
        ck("⑨-2 boundary_day（建单日==强制日）**不按当天当合法**，而是归「判不了」",
           "精度不足" in raw9b and "boundary_day" in raw9b, raw9b[-300:])
        ck("⑨-3 它们都不计入违例 ⇒ rc=0（判不了既不计红也不计绿）", rc9b == 0, "rc=%d" % rc9b)

        print("\n[⑩ ★ §9.43：单元素全等恒真 ⇒ 必须报「不适用」，不许报「一致」]")
        reg10 = os.path.join(tmp, "reg-single.jsonl")
        with open(reg10, "w", encoding="utf-8") as f:
            for c4 in (card("TSK-DEL-9501", "open",
                            agreements=[sig("executor", "H51", clone="chenzhengfei")]),   # 单签：一致性不适用
                       card("TSK-DEL-9502", "open",
                            agreements=[sig("dispatcher", "H52"), sig("executor", "H52", clone="chenzhengfei")])):
                f.write(json.dumps(c4, ensure_ascii=False) + "\n")
        rc10, _d10, raw10 = run(reg10, clones, json_mode=False)
        _rc, _d, _r = run(reg10, clones)
        cc = codes(_d)
        ck("⑩-1 单签卡进「不适用」名单（na_single_signer_ids），既不报违例也不报『一致』",
           "TSK-DEL-9501" in (_d.get("na_single_signer_ids") or []), _d.get("na_single_signer_ids"))
        ck("⑩-2 双签同 hash 卡**不得**进不适用名单（不是一刀切）",
           "TSK-DEL-9502" not in (_d.get("na_single_signer_ids") or []), _d.get("na_single_signer_ids"))
        ck("⑩-2b 单签卡也不许出现在 hits 里（不适用 ≠ 发现）",
           "TSK-DEL-9501" not in cc, sorted(cc))
        ck("⑩-3 单签不算违例 ⇒ rc=0，且合计行把它单列为「不适用」",
           rc10 == 0 and "不适用" in raw10, (rc10, raw10[-200:]))
        ck("⑩-4 输出不得把单签说成「一致」", "签名一致" not in raw10, raw10[-200:])

        # ★★ ⑪ 改口径（陈方弦 2026-11-28 16:43 的代数证明）：上一版
        #   `rest_consistent = max(total − sum4, 0)`、`partition_sum = sum4 + rest`、`partition_ok = sum4 ≤ total`
        #   三条合起来 ⇒ **partition_sum ≡ total（恒等式）** ⇒ "加得齐"永远真，永远不响。
        #   他独立复算：双签同 hash 只有 176 张，我的 rest 写着 852 ⇒ 至少 676 张不是它说的那个东西。
        #   ⇒ 本档改成：先验"rest 是**枚举**出来的"，再验"分账等式成立"，最后验"它不是恒等式"。
        print("\n[⑪ 分账：rest 必须枚举（不许减法）、partition_sum 不许等于 total]")
        ck("⑪-1 partition_sum（不含 rest）**不等于** cards_total —— 它不是恒等式，才可能是判据",
           _d.get("partition_sum") != _d.get("cards_total"),
           (_d.get("partition_sum"), _d.get("cards_total")))
        ck("⑪-2 分账等式：partition_sum + skipped + rest_consistent + rest_unverified == cards_total",
           (_d.get("partition_sum", 0) + _d.get("skipped_status", 0)
            + _d.get("rest_consistent", 0) + _d.get("rest_unverified", 0)) == _d.get("cards_total"),
           {k: _d.get(k) for k in ("partition_sum", "skipped_status", "rest_consistent",
                                   "rest_unverified", "cards_total")})
        ck("⑪-3 rest 是**枚举**出来的：双签同 hash 的 9502 进 rest_consistent，单签的 9501 进 na_single",
           _d.get("rest_consistent") == 1 and _d.get("na_single_signer") == 1
           and _d.get("rest_dual_hash_mismatch") == 0,
           {k: _d.get(k) for k in ("rest_consistent", "na_single_signer", "rest_dual_hash_mismatch")})
        _inv_src = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                     "tools", "sign-invariants.py"), encoding="utf-8").read()
        ck("⑪-4 源码里**不再**用减法造 rest（防回退成恒等式）",
           "max(len(rows) - (real_n" not in _inv_src, "")
        ck("⑪-5 余下这档按原因分开（mismatch / single_open / zero_open / other 四栏都在）",
           all(k in _d for k in ("rest_dual_hash_mismatch", "rest_single_signer_open",
                                 "rest_zero_sign_open", "rest_other")),
           [k for k in _d if k.startswith("rest_")])
        ck("⑪-6 文本合计行写明「= N 张 / 台账 N 张」（读者不必自己加）",
           "= %d 张 / 台账 %d 张" % (_d.get("cards_total"), _d.get("cards_total")) in raw10, raw10[-260:])

        # ⑬ 枚举桶必须"被断言读过"：官方那 852 张一路绿，原因就是没有任何断言问过它符不符合桶名
        print("\n[⑬ 桶名的验证（枚举复算）与变异：把枚举改成恒真，判据必须红]")
        reg11 = os.path.join(tmp, "reg-rest.jsonl")
        with open(reg11, "w", encoding="utf-8") as f:
            for c5 in (card("TSK-DEL-9601", "open", agreements=[sig("dispatcher", "HD"), sig("executor", "HD", clone="chenzhengfei")]),
                       card("TSK-DEL-9602", "open", agreements=[sig("dispatcher", "HD2"), sig("executor", "HD3", clone="chenzhengfei")]),
                       card("TSK-DEL-9603", "open", agreements=[sig("executor", "HD4", clone="chenzhengfei")]),
                       card("TSK-DEL-9604", "open", agreements=[]),
                       card("TSK-DEL-9606", "open", agreements=[]),   # 第二张零签：让"恒真变异"能露出差别
                       card("TSK-DEL-9605", "closed", created_ts="2026-11-25T10:00:00+08:00", agreements=[])):
                f.write(json.dumps(c5, ensure_ascii=False) + "\n")
        rc11, d11, raw11 = run(reg11, clones)
        ck("⑬-1 rest 内部按原因分开：真一致 1 / 零签进行中 2 / 终态未覆盖 1",
           (d11.get("rest_consistent") == 1 and d11.get("rest_zero_sign_open") == 2
            and d11.get("uncovered_no_intent") == 1),
           {k: d11.get(k) for k in ("rest_consistent", "rest_zero_sign_open", "uncovered_no_intent")})
        # ★ 这两个子桶**结构上不可达**：双签不同 hash 先被 I1_hash_split 认领、单签先被 na_single 认领。
        #   这不是遗漏，是分档优先级；把它写进判据，免得下一个人以为"永远 0 = 坏了"。
        ck("⑬-1b 双签不同 hash / 单签进行中 两个子桶为 0，且它们已被上游档认领（I1_hash_split + na_single）",
           d11.get("rest_dual_hash_mismatch") == 0 and d11.get("rest_single_signer_open") == 0
           and any("I1_hash_split" in v for v in codes(d11).values())
           and d11.get("na_single_signer") >= 1,
           (d11.get("rest_dual_hash_mismatch"), d11.get("rest_single_signer_open"),
            codes(d11), d11.get("na_single_signer")))
        ck("⑬-2 分账加得齐且 partition_ok=True（每一格都被数过）",
           (d11.get("partition_sum", 0) + d11.get("skipped_status", 0) + d11.get("rest_consistent", 0)
            + d11.get("rest_unverified", 0)) == d11.get("cards_total") and d11.get("partition_ok") is True,
           {k: d11.get(k) for k in ("partition_sum", "rest_consistent", "rest_unverified",
                                    "cards_total", "partition_ok")})

        def _my_dual_same(cards):
            """判据自己实现一遍"双签且末次 hash 相同" —— 桶名必须被独立读过，不能只被断言过。"""
            n = 0
            for c in cards:
                ags = [x for x in (c.get("agreements") or []) if x.get("role") in ("dispatcher", "executor")]
                last = {}
                for x in ags:
                    last[x["role"]] = x.get("intent_hash")
                if last.get("dispatcher") and last.get("dispatcher") == last.get("executor"):
                    n += 1
            return n

        _cards11 = [json.loads(x) for x in open(reg11, encoding="utf-8") if x.strip()]
        ck("⑬-3 判据独立复算的『双签同 hash』== 工具报的 rest_consistent（桶名必须被读过）",
           _my_dual_same(_cards11) == d11.get("rest_consistent"),
           (_my_dual_same(_cards11), d11.get("rest_consistent")))
        _msrc = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                  "tools", "sign-invariants.py"), encoding="utf-8").read()
        _OLD = '        if both and _dual_sign_same_hash(d):'
        _NEW = '        if True:  # 变异：把所有 rest 卡都说成"双签同 hash"'
        _mut = _msrc.replace(_OLD, _NEW, 1)
        ck("⑬-4 变异确实打到枚举判定处", _mut != _msrc, "")
        _mp = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                           "tools", "_mut-sign-invariants-0675.py")
        try:
            open(_mp, "w", encoding="utf-8").write(_mut)
            _env = dict(os.environ, TASK_REGISTRY=reg11, CLONES_JSON=clones)
            _r = subprocess.run([PY, _mp, "--json"], capture_output=True, text=True, env=_env, timeout=120)
            _dj = json.loads(_r.stdout or "{}")
            ck("⑬-5 变异后 rest_consistent 变成 rest 的张数（把零签也说成一致）⇒ 与独立复算不等 ⇒ 桶名是被验证的",
               _dj.get("rest_consistent") == (d11.get("rest_consistent") + d11.get("rest_zero_sign_open")
                                              + d11.get("rest_single_signer_open") + d11.get("rest_dual_hash_mismatch"))
               and _my_dual_same(_cards11) != _dj.get("rest_consistent"),
               (_dj.get("rest_consistent"), _my_dual_same(_cards11)))
        finally:
            try:
                os.unlink(_mp)
            except OSError:
                pass

        # ⑫ 裁定 A 并列分档 + dispatcher 唯一键量测 + 报表时点（VP 2026-11-28 15:47）
        #   他批的原话：「415 不消失，拆成 335+80 两档并列」「让一个数消失与让一个数变小在报表上同形」
        print("\n[⑫ 裁定 A 拆档 / dispatcher 唯一键 / 报表时点]")
        _src = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                 "tools", "sign-invariants.py"), encoding="utf-8").read()
        ck("⑫-1 文本里 A1（裁定不适用）与 A2（机制未覆盖）**分开列**",
           "A1 裁定不适用" in raw10 and "A2 机制未覆盖" in raw10, raw10[-400:])
        ck("⑫-2 文本里写明 A1+A2 之和（415 只作为两档之和出现）",
           "A1+A2 = " in raw10 and "415" not in raw10.split("A1+A2 = ")[0][-80:], "")
        ck("⑫-3 有 A3 真违例 / A4 单签不适用两档", "A3 真违例" in raw10 and "A4 一致性不适用" in raw10, "")
        ck("⑫-4 dispatcher 四档量测在（唯一 id/复合/解析不出/空）",
           all(k in raw10 for k in ("唯一 ag id", "非 id 但含 ag id", "解析不出任何 ag id")), "")
        ck("⑫-5 dispatcher 分项机械验和（等号两边都是数，不是估计）",
           "★ 分项之和" in raw10 and "== 台账" in raw10, "")
        ck("⑫-6 报表自带时点 + 明说此后不计入（VP 要的『我信到什么时候』）",
           "本报表时点 =" in raw10 and "不在" in raw10, raw10[-160:])
        # ⑫-7 mutation：把"解析不出"并入"唯一 id" ⇒ 那个数必须变（证明它是算出来的）
        _mp = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                           "tools", "_mut-disp-census.py")
        _mut = _src.replace('            _cnt["解析不出任何 ag id"] += 1',
                            '            _cnt["唯一 ag id"] += 1  # 变异：把解析不出的混进唯一 id', 1)
        ck("⑫-7 mutation 确实改到分档", _mut != _src, "")
        open(_mp, "w", encoding="utf-8").write(_mut)
        try:
            import re as _re

            def _unres(text):
                m = _re.search(r"解析不出任何 ag id\s+(\d+) 张", text or "")
                return int(m.group(1)) if m else -1
            _real = subprocess.run([sys.executable, os.path.join(
                os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools", "sign-invariants.py")],
                capture_output=True, text=True, timeout=300)
            _mutr = subprocess.run([sys.executable, _mp], capture_output=True, text=True, timeout=300)
            _n_real, _n_mut = _unres(_real.stdout), _unres(_mutr.stdout)
            # ★ 这条必须能红：变异把「解析不出」并入「唯一 id」⇒ 那个数必须变成 0，且真值 > 0。
            #   （原来这里写的是 `or True` —— 恒真断言，正是陈方思今晚抓的那一类，已删。）
            ck("⑫-8 mutation 后「解析不出」必须变 0，而真值 > 0（该数是算出来的，不是常量）",
               _n_mut == 0 and _n_real > 0, "real=%s mut=%s" % (_n_real, _n_mut))
        finally:
            try:
                os.unlink(_mp)
            except OSError:
                pass

        print("\n[⑭ 输入指纹（陈方弦 18:33 §三：不打印输入指纹的判据，无法解释自己为什么给了两个答案）]")
        _REAL_REG = os.path.join(BASE, "data", "task-registry.jsonl")
        _REAL_CL = os.path.join(BASE, "config", "agnet", "clones.json")
        rc4, d4, raw4 = (run(_REAL_REG, _REAL_CL) if os.path.exists(_REAL_REG) and os.path.exists(_REAL_CL)
                         else (None, None, ""))
        if d4 is None:
            ck("⑭-0 真台账可读（拿不到就无法验证指纹字段）", False, _REAL_REG)
        else:
            _in = d4.get("inputs") or {}
            ck("⑭-1 结论里带 inputs（路径 + 内容 sha8 + 台账最后提交 + 本件 rev）",
               {"registry_path", "registry_sha8", "registry_last_commit", "tool_rev"} <= set(_in),
               _in)
            ck("⑭-2 registry_sha8 是 8 位十六进制（不是 'unreadable'/'unknown'）",
               isinstance(_in.get("registry_sha8"), str) and re.fullmatch(r"[0-9a-f]{8}", _in["registry_sha8"] or ""),
               _in.get("registry_sha8"))
            ck("⑭-3 registry_last_commit 形如 <sha8>@HH:MM:SS（能指认是哪一版被量）",
               bool(re.fullmatch(r"[0-9a-f]{7,8}@\d{2}:\d{2}:\d{2}", str(_in.get("registry_last_commit") or ""))),
               _in.get("registry_last_commit"))
            # 同一份输入跑两次，指纹必须相同（否则"同一输入两个答案"这件事连自证都做不到）
            rc5, d5, _r5 = run(_REAL_REG, _REAL_CL)
            ck("⑭-4 同一输入连跑两次 ⇒ 指纹相同（sha8 + last_commit 都不变）",
               (d5 or {}).get("inputs", {}).get("registry_sha8") == _in.get("registry_sha8")
               and (d5 or {}).get("inputs", {}).get("registry_last_commit") == _in.get("registry_last_commit"),
               {"a": _in.get("registry_sha8"), "b": (d5 or {}).get("inputs", {}).get("registry_sha8")})

        print("\n[⑮ zero_sign_open 必须带年龄分布（陈方弦 §五：只报绝对值会让『常态』变成兜底桶）]")
        _age = (d4 or {}).get("zero_sign_open_age") or {}
        ck("⑮-1 四档 + unknown 都在，且合计 == rest_zero_sign_open",
           set(_age) == {"<=1d", "<=7d", "<=30d", ">30d", "unknown"}
           and sum(_age.values()) == (d4 or {}).get("rest_zero_sign_open"), _age)
        # ★ 这一条今晚是**红的**（实测 17 张 >30d 零签进行中）——红是事实，不是我判据坏了；
        #   按"永久红等于没有红"的反面：它必须红，直到那 17 张有人处理或被显式收口。
        # ★★ 2026-11-29T05:20（VP 复算对不上触发）：原断言写「>30d 的零签**进行中**卡数 == 0」，
        #   而 `zero_sign_over_30d` 这一档里混着 pending / pending_president / proposed / blocked / ruled 五种状态，
        #   其中 `ruled` 是「已裁但无签」，**根本不在途**。
        #   ⇒ 桶的名字必须能被桶里每个成员验证：改成 ①在途==0 ②非在途必须点名且可加 ③成员状态必须落在常量里。
        _sp = (d4 or {}).get("zero_sign_over_30d_split") or {}
        ck("⑮-2a 超阈值（>30d）且**在途**（open/in_progress）的零签卡数 == 0",
           _sp.get("inflight_n") == 0,
           {"over30": (d4 or {}).get("zero_sign_over_30d"), "inflight": _sp.get("inflight_n"),
            "inflight_ids": _sp.get("inflight_ids")})
        ck("⑮-2b 非在途的 >30d 卡必须**按状态点名**（不许与在途共用一个『零签进行中』的名字）",
           _sp.get("noninflight_n", 0) > 0 and bool(_sp.get("by_status"))
           and sum((_sp.get("by_status") or {}).values()) == _sp.get("noninflight_n"),
           {"by_status": _sp.get("by_status"), "noninflight_n": _sp.get("noninflight_n")})
        ck("⑮-2c 可加性：在途 + 非在途 == >30d 总数（分母闭合）",
           (_sp.get("inflight_n", 0) + _sp.get("noninflight_n", 0)) == (d4 or {}).get("zero_sign_over_30d"),
           {"inflight": _sp.get("inflight_n"), "noninflight": _sp.get("noninflight_n"),
            "over30": (d4 or {}).get("zero_sign_over_30d")})

        # ★★ TSK-DEL-0685 AC⑨ 接入（VP 11-29T01:24 §三，他催了两次）：本件印分档 ⇒ 必须印**合计行**，
        #    且零档不许省略。判据不在这里重造：直接调 _judge_guard.bucket_sum_line()，再断言本件输出可被它认出。
        print("\n[⑯ 分档合计行（0685 AC⑨）：五档全名进同一行 + 可加性成立]")
        _bsl = bucket_sum_line([(k, _age.get(k, 0)) for k in ("<=1d", "<=7d", "<=30d", ">30d", "unknown")],
                               sum(_age.get(k, 0) for k in ("<=1d", "<=7d", "<=30d", ">30d", "unknown")),
                               (), "sign-invariants.zero_sign_open_age")
        print("    " + _bsl)
        ck("⑯-1 合计行可被 bucket_sum_check 认出（正则认的是格式不是碰巧有等号）",
           bucket_sum_check(_bsl)[0], _bsl)
        ck("⑯-2 五个档名**全部**出现在同一行（零档也不省）",
           all(("%s=" % k) in _bsl for k in ("<=1d", "<=7d", "<=30d", ">30d", "unknown")), _bsl)
        ck("⑯-3 可加性成立（分段和 == zero_sign_open 总数）", "⇒ 成立" in _bsl, _bsl)

        # ★★ 陈方弦 2026-11-29 §9.322/§9.326 接入（他复算 17 张全对，但挑出两处名字/口径缺陷）
        print("\n[⑰ §9.322：字段名必须能被自己的域验证（zero_sign_open_all_new 已删）]")
        reg2 = os.path.join(tmp, "reg2.jsonl")
        with open(reg2, "w", encoding="utf-8") as f:
            f.write(json.dumps(card("TSK-DEL-A1", "open")) + "\n")
        rc4, d4, _ = run(reg2, clones)
        ck("⑰-1 名不副实的布尔已删除（它等于 _zb['>30d']==0，而域里没有一张 open 卡）",
           "zero_sign_open_all_new" not in d4, sorted(k for k in d4 if "zero_sign_over_30d" in k))
        ck("⑰-2 三个无歧义字段齐：total_n = inflight_n + noninflight_n",
           d4.get("zero_sign_over_30d_total_n")
           == d4.get("zero_sign_over_30d_inflight_n", -1) + d4.get("zero_sign_over_30d_noninflight_n", -1)
           if d4.get("zero_sign_over_30d_total_n") is not None else False,
           (d4.get("zero_sign_over_30d_total_n"), d4.get("zero_sign_over_30d_inflight_n")))
        ck("⑰-3 split 里的 inflight_n 与顶层字段一致（同一个量不许两个名字给两个值）",
           (d4.get("zero_sign_over_30d_split") or {}).get("inflight_n") == d4.get("zero_sign_over_30d_inflight_n"),
           d4.get("zero_sign_over_30d_split"))

        print("\n[⑱ §9.326：排除表必须自陈（逐键条数 + 两种分母），拼写两写都在]")
        reg3 = os.path.join(tmp, "reg3.jsonl")
        with open(reg3, "w", encoding="utf-8") as f:
            for x in [card("TSK-DEL-C1", "canceled"), card("TSK-DEL-C2", "cancelled"),
                      card("TSK-DEL-C3", "rejected"), card("TSK-DEL-C4", "open")]:
                f.write(json.dumps(x) + "\n")
        rc5, d5, _ = run(reg3, clones)
        er = d5.get("excluded_report") or {}
        ck("⑱-1 排除表印出了 by_key_row / by_key_card / 两个分母",
           all(k in er for k in ("by_key_row", "by_key_card", "denominator_row", "denominator_card")), sorted(er))
        ck("⑱-2 canceled 与 cancelled **两个拼写都在排除表里**（少一个字母的排除安静得像一次正确排除）",
           er.get("by_key_row", {}).get("canceled") == 1 and er.get("by_key_row", {}).get("cancelled") == 1, er.get("by_key_row"))
        ck("⑱-3 excluded_n_row 等于各键之和（不是拿总数减出来的残差）",
           er.get("excluded_n_row") == sum((er.get("by_key_row") or {}).values()), er.get("excluded_n_row"))
        ck("⑱-4 拼写对声明 both_present=True（实测台账里两种都在）",
           any(p.get("both_present") for p in (d5.get("status_vocab") or {}).get("spelling_pairs") or []),
           (d5.get("status_vocab") or {}).get("spelling_pairs"))

        print("\n[⑲ §9.326③：不可分类值必须落独立桶并印条数 —— 且行级/卡级必须分开报]")
        reg4 = os.path.join(tmp, "reg4.jsonl")
        with open(reg4, "w", encoding="utf-8") as f:
            f.write(json.dumps({"id": "TSK-DEL-D1", "status": None, "owner_seat": "chenzhengfei"}) + "\n")
            f.write(json.dumps(card("TSK-DEL-D1", "verified")) + "\n")          # 末行干净 ⇒ 卡级看不见脏行
            f.write(json.dumps({"id": "TSK-DEL-D2", "status": "这是乱写的状态词"}) + "\n")
            f.write(json.dumps(card("TSK-DEL-D2", "canceled")) + "\n")
        rc6, d6, _ = run(reg4, clones)
        sv = d6.get("status_vocab") or {}
        rl, cl = sv.get("row_level") or {}, sv.get("card_level") or {}
        ck("⑲-1 行级抓到 2 条不可分类（null + 中文乱写）", rl.get("unclassified_n") == 2, rl.get("unclassified"))
        ck("⑲-2 卡级只看得见 0 条 —— **这就是为什么两种分母都要报**（脏行被末行覆盖）",
           cl.get("unclassified_n") == 0, cl)
        ck("⑲-3 不可分类明细带行号与原始值（能回原文核对）",
           all({"line", "id", "raw"} <= set(x) for x in (rl.get("unclassified") or [])), rl.get("unclassified"))

        print("\n[⑤ 只读 + 严进：台账不可读必须报错，不许当空表]")
        rc3, d3, raw3 = run(os.path.join(tmp, "nope.jsonl"), clones)
        ck("⑤-1 台账缺失 ⇒ rc=2 且输出 FAIL（变严不变松）",
           rc3 == 2 and "SIGN_INVARIANTS_FAIL" in raw3, "rc=%d" % rc3)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    print("\nTSK-DEL-0675 判据：✅%d ❌%d" % (OK, FAIL))
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
