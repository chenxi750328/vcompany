#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""执行者签名普查：给 TSK-DEC-0700（裁决类免签/签谁）提供可判形态的数据。

来由（陈方瑟 2026-11-29T01:2x，我复跑一致）：
  **1209/1418 张卡根本没有 executor 签名**（她口径 1209/1409，差 9 张见 --json 的 domain 说明）；
  其中 **317 张 status=closed** —— 已关单却没有执行者签名行 ⇒ 这是"自我核验"旁路的现场。
  她的建议（她的原话）：「D：执行者 = executor 签名的 by_session；缺失 ⇒ C4 拒（判不了就不许绿），
  并在报表里单列 no_executor_sig + closed 但无 executor 签 两张表。」

本工具只出数据，不裁。另带形状守卫：
  全库有 **2 行把 list 字段写成整数**（TSK-DEL-0434 / TSK-DEL-0505：agreements=1、test_cases=3、rev=2）
  ⇒ 裸消费者 `for a in row['agreements']` 抛 TypeError 整批中断；包了 try/except 就静默少两行。
  这里一律 isinstance 守卫 + 计数（E_FIELD_SHAPE），不崩、也不假装没发生。

rc：0 干净｜20 有形状异常（会让别的消费者崩/静默）｜2 只有"缺 executor 签"这类数据债
用法：tools/executor-sig-census.py [--json] [--table no_exec|closed_no_exec] [--limit N]
"""
import json
import os
import sys

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LEDGER = os.environ.get("TASK_REGISTRY") or os.path.join(ROOT, "data", "task-registry.jsonl")
LIST_FIELDS = ("agreements", "test_cases", "cases_checked", "change_history", "evidence_refs")


def as_list(v):
    """列表字段守卫：非 list 一律当空，但**记账**（调用方负责把计数报出来）。"""
    return v if isinstance(v, list) else []


def _ledger_rev():
    """台账内容 sha：同 git hash-object 的算法（blob 形态），不依赖工作树干净与否。

    ★ 为什么不写 git HEAD：HEAD 变了而台账没变时，两个 HEAD 报同一份数据会让读者以为"数变了"。
      内容 sha 只随内容变，正好回答"数变了还是口径变了"这个问题。
    """
    import hashlib
    try:
        data = open(LEDGER, "rb").read()
    except OSError:
        return None
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def main():
    ap = _UP()
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--table", choices=("no_exec", "closed_no_exec", "no_exec_zero_commit", "commits_key_absent"))
    ap.add_argument("--limit", type=int, default=10)
    a = ap.parse_args()

    rows, cards, shape = [], {}, []
    with open(LEDGER, encoding="utf-8") as f:
        for i, ln in enumerate(f, 1):
            if not ln.strip():
                continue
            try:
                d = json.loads(ln)
            except Exception:
                shape.append({"line": i, "id": None, "why": "E_JSON_INVALID"})
                continue
            rows.append(d)
            if not isinstance(d.get("id"), str):
                shape.append({"line": i, "id": d.get("id"), "why": "E_NO_ID"})
                continue
            for k in LIST_FIELDS:
                v = d.get(k)
                if v is not None and not isinstance(v, list):
                    shape.append({"line": i, "id": d.get("id"), "why": "E_FIELD_SHAPE:%s=%s" % (k, type(v).__name__)})
            if "title" not in d or "status" not in d:
                shape.append({"line": i, "id": d.get("id"), "why": "E_PARTIAL_ROW:缺 title/status"})
            cards.setdefault(d["id"], []).append(d)

    no_sig, no_exec, has_exec, closed_no_exec, exec_by = [], [], [], [], {}
    # ★ 陈方瑟 2026-11-29T02:25 §六：317 里有一批**没有产物的裁决卡** —— 它们"缺 exec 签"
    #   不是漏签，而是**没有产物可签**。若不单列，317 会被读成 317 个流程违规。
    #   她的口径：「『缺』与『不该有』必须两格」（与 0643/0647 同族）。
    no_exec_zero_commit = []
    no_exec_commit_absent = []      # commits 键不在（老卡从没记过产物 —— 不可当"0 个产物"）
    no_exec_commit_unshape = []     # commits 键在但形状不认识
    for cid, cs in cards.items():
        last = cs[-1]
        allsig = [x for r in cs for x in as_list(r.get("agreements")) if isinstance(x, dict)]
        roles = {str(x.get("role") or "") for x in allsig}
        if not allsig:
            no_sig.append(cid)
        if "executor" in roles:
            has_exec.append(cid)
            exec_by[cid] = [str(x.get("by_session") or "") or str(x.get("by") or "") for x in allsig
                            if str(x.get("role") or "") == "executor"]
        else:
            no_exec.append(cid)
            if str(last.get("status") or "") == "closed":
                closed_no_exec.append(cid)
            # ★★ 缺键 ≠ 空列表 ≠ 0：我第一版写 `last.get("commits")` 默认 0 ⇒ 1216 张被算成"无产物"，
            #   而其中大多数是**根本没有 commits 这个键**（老卡从没记过产物）。这正是我今晚批过三次的形状。
            if "commits" in last:
                _cms = last.get("commits")
                _n = len(_cms) if isinstance(_cms, list) else (int(_cms) if isinstance(_cms, int) else None)
                if _n == 0:
                    no_exec_zero_commit.append(cid)
                elif _n is None:
                    no_exec_commit_unshape.append(cid)
            else:
                no_exec_commit_absent.append(cid)

    # ★★★ 陈方瑟 2026-11-29T04:09（chat-...670e04）：**"有/没有"必须按角色分格** —— 这条我认，
    #   而且本件从一开始就是用 `{role}` 集合分格的。但她把差异归因成"部分 dispatcher 签被算成 executor 签"，
    #   实测**不成立**：两字段实测 **agreements 有 exec 而 sign_history 无 = 41 张｜反向 = 0 张**
    #   ⇒ 不是"两种角色的签互相顶替"，是**两个字段**（签名有两个写入口，只有一个维护历史）。
    #   她的 1275 是 sign_history 口径；我的 1230/1247 是 agreements 口径 —— 差在这，不在角色。
    #   ⇒ 判据：**"缺签"以 agreements 为准**（gate check_agreement 读的就是它），
    #      `sign_history` 只能回答"曾否签过"；**两字段不一致必须单独成格**（今天 41 张，全部单方向）。
    def _cells(field):
        c = {"both": 0, "exec_only": 0, "disp_only": 0, "none": 0}
        for _cid, cs in cards.items():
            rs = set()
            for r in cs:
                for x in as_list(r.get(field)):
                    if isinstance(x, dict) and x.get("role"):
                        rs.add(str(x["role"]))
            e, d2 = "executor" in rs, "dispatcher" in rs
            c["both" if (e and d2) else ("exec_only" if e else ("disp_only" if d2 else "none"))] += 1
        c["missing_executor"] = c["disp_only"] + c["none"]
        return c

    def _has(field):
        out = set()
        for _cid, cs in cards.items():
            for r in cs:
                for x in as_list(r.get(field)):
                    if isinstance(x, dict) and str(x.get("role") or "") == "executor":
                        out.add(_cid)
        return out

    _ag, _sh = _has("agreements"), _has("sign_history")
    _fields_compared = {
        "authority": "agreements（gate check_agreement 读这份；sign_history 只是事件流水，只能答『曾否签过』）",
        "agreements": _cells("agreements"),
        "sign_history": _cells("sign_history"),
        "disagreement": {
            "agreements_has_exec_history_not": len(_ag - _sh),
            "history_has_exec_agreements_not": len(_sh - _ag),
            "direction": "单方向：agreements 记了、history 没记（写入口不维护历史）",
            "table": sorted(_ag - _sh)[:20],
            "why_it_matters": ("同一张卡，两个字段对『有没有 executor 签』给出相反答案 ⇒ "
                               "按 history 数码会把缺口报多，按 agreements 数字码会漏掉『历史没记』这个缺陷"),
        },
        "warn": "两个字段的口径差 **不是**『角色互相顶替』——反向集合为空即证；把它归因成角色混合会去修错的地方",
    }
    payload = {
        "fields_compared": _fields_compared,
        "ledger": os.path.relpath(LEDGER, ROOT) if LEDGER.startswith(ROOT) else LEDGER,
        "rows": len(rows), "cards": len(cards),
        "no_any_sig": len(no_sig), "has_executor_sig": len(has_exec), "no_executor_sig": len(no_exec),
        "closed_without_executor_sig": len(closed_no_exec),
        "no_any_sig_ratio": round(len(no_sig) / max(1, len(cards)), 4),
        "no_executor_sig_ratio": round(len(no_exec) / max(1, len(cards)), 4),
        "shape_anomalies": len(shape),
        "shape_anomaly_rows": shape[:12],
        "tables": {"no_exec": no_exec, "closed_no_exec": closed_no_exec,
                   "no_exec_zero_commit": no_exec_zero_commit,
                   "commits_key_absent": no_exec_commit_absent},
        "no_exec_commits_zero": len(no_exec_zero_commit),
        "no_exec_commits_key_absent": len(no_exec_commit_absent),
        "no_exec_commits_unshape": len(no_exec_commit_unshape),
        "no_exec_with_commits": len(no_exec) - len(no_exec_zero_commit) - len(no_exec_commit_absent)
                                 - len(no_exec_commit_unshape),
        # ★ 陈方瑟 §二：卡数不许单飞 —— rows/cards/measured_at 必须同屏（今晚来回三次：1418/1409、405/415、9507/9510）
        # ★★ 陈方瑟 2026-11-29T20:30 asks(2)：**每个普查结论都要带 REV + 时刻** ——
        #   否则台账涨了，读者分不清"数变了"还是"口径变了"。
        #   台账没有 rev 字段 ⇒ 用内容 sha（git hash-object 同一算法，不依赖工作树是否干净）。
        # ★★★ 陈方瑟 2026-11-29T20:47：`sign_history` 还有没有维护责任方？若没有，
        #   它就会继续以「曾否签过」的名义在生产单方向卡（现 41 张）。
        #   ⇒ 本件选口径 ②：**门禁显式声明它不参与缺签判定**（不是废弃字段 —— 别处读它，
        #     且"曾经签过"是真信息；废弃会把真信息一起丢掉）。
        #   ⇒ 而且**声明必须可被攻击**：`_test-sig-history-not-authority.py` 用"把 sign_history
        #     填满 vs 清空"两个夹具证明缺签计数不变 —— 声明若只是一句话，下一次重构就会漂。
        "field_authority": {
            "agreements": "authority｜缺签判定的唯一依据（gate check_agreement 读它）",
            "sign_history": ("event-log｜只答『曾否签过』，**不参与缺签判定**；"
                             "与 agreements 不一致时，按 agreements 记账，并把不一致单独成格"),
            "gate_declaration": ("本件的 missing_executor_sig 计数**不读 sign_history**；"
                                 "证明方式=把 sign_history 清空/填满两次跑，计数必须完全相同"),
            "why_not_deprecate": ("废弃会把一条真信息（那天有人签过）一起丢掉；"
                                 "而『曾经签过』对追查写入端丢字段是唯一线索 ⇒ 留字段、撤权威。"),
        },
        "ledger_rev": _ledger_rev(),
        "ledger_rows": len(rows),
        "ledger_cards": len(cards),
        "measured_at": __import__("datetime").datetime.now().astimezone().isoformat(timespec="seconds"),
        "note": "executor 缺失时**不许**用 owner_seat / git author 顶替：前者只表派给谁，后者是产物级事实（一卡多 commit、裁决卡 0 commit）。",
        "code": "E_FIELD_SHAPE" if shape else ("W_EXECUTOR_SIG_MISSING" if no_exec else "OK"),
    }
    # ★★ 陈方瑟 2026-11-29T02:25 §五：`--table` 单表模式原来 **恒 rc=0**，整跑却是 0/20/2 ——
    #   同一份发现、两条输出路径、两个 rc。这正是我今晚批过的「两条输出路径=两个判据=隐形双 rc」，
    #   而这次是我自己的件。⇒ rc **只在下面算一次**，两条路径都打印、都返回同一个值。
    #   （单表模式不因为"我只问了一张表"就宣称全仓干净。）
    _rc = 20 if shape else (2 if no_exec else 0)
    _rc_line = "[executor-sig-census] rows=%d cards=%d measured_at=%s rc=%d code=%s" % (
        payload["rows"], payload["cards"], payload["measured_at"], _rc, payload["code"])
    if a.table:
        lst = payload["tables"][a.table]
        print("%s：%d 张" % (a.table, len(lst)))
        for cid in lst[:a.limit]:
            print("  " + cid)
        print(_rc_line + "（单表模式 rc 与整跑一致：不因只问一张表就宣称全仓干净）")
        return _rc
    if a.json:
        print(json.dumps(payload, ensure_ascii=False, indent=1))
    else:
        print("台账 %s｜行 %d｜卡 %d" % (payload["ledger"], payload["rows"], payload["cards"]))
        print("无任何签名 %d（%.1f%%）｜有 executor 签 %d｜**缺 executor 签 %d（%.1f%%）**"
              % (len(no_sig), 100 * payload["no_any_sig_ratio"], len(has_exec), len(no_exec),
                 100 * payload["no_executor_sig_ratio"]))
        print("★ closed 且无 executor 签 %d 张（自我核验旁路现场）" % len(closed_no_exec))
        print("★★ 缺 executor 签的 %d 张按「有没有产物」分格（缺键 ≠ 0）：commits 键不在 **%d**｜"
              "commits==[] **%d**｜形状不认识 %d｜有产物仍缺签 **%d**"
              % (len(no_exec), len(no_exec_commit_absent), len(no_exec_zero_commit),
                 len(no_exec_commit_unshape),
                 len(no_exec) - len(no_exec_commit_absent) - len(no_exec_zero_commit)
                 - len(no_exec_commit_unshape)))
        print("形状异常 %d 处%s" % (len(shape), ("：" + "; ".join("%s %s" % (x["id"], x["why"]) for x in shape[:4]))
                                     if shape else ""))
        print(_rc_line)
    return _rc


if __name__ == "__main__":
    sys.exit(main())
