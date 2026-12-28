# -*- coding: utf-8 -*-
"""exec_task.py —— 裁决 → 执行单（总裁 2026-12-04 16:33 裁 A / TSK-DEC-0862）。

为什么单独成文件：这段逻辑要有独立判据（tools/_test-ruling-exec.py 三阶自证），
不能埋在 serve.py 的请求处理里——那只能靠"点一次按钮看看"验收。

口径：
 · 只有选了 A/B/C 才建执行单（「驳回」= 不干活，不建）；
 · owner 取裁决卡的 owner_seat；仍是 owner_unresolved 的（老卡）**照样建单但标 blocked**，
   不许因为"没人"就把活丢掉——卡在台账里比消失强；
 · AC 取自所选选项的「选后会发生什么」，执行人取自「执行人：」段；
 · 同一张卡同一选项**只建一张**（幂等）：靠 exec 队列里 (parent, choice) 去重。
"""
from __future__ import annotations

import json
import os
import uuid

QUEUE = "reports/ruling-exec-queue.jsonl"
_ROOT_DP = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # /home/cx/dptest


def _queue_path(reg_path):
    return os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(reg_path))) if os.path.basename(
        os.path.dirname(os.path.abspath(reg_path))) == "data" else os.path.dirname(os.path.abspath(reg_path)), QUEUE)


def _seen(q, parent, choice):
    try:
        for line in open(q, encoding="utf-8"):
            try:
                r = json.loads(line)
            except Exception:
                continue
            if r.get("parent") == parent and r.get("choice") == choice:
                return r.get("exec_id")
    except FileNotFoundError:
        pass
    return None



def _roster_names():
    """ag_id → 席位名 的对照（派单只认 ag_id，人写的是席位名）。"""
    try:
        r = json.load(open(os.path.join(_ROOT_DP, "config", "dispatch", "roster.json"), encoding="utf-8"))
        out = {}
        for a in (r.get("ags") or []):
            if a.get("name") and a.get("id"):
                out[str(a["name"])] = str(a["id"])
                out[str(a["id"])] = str(a["id"])
        return out
    except Exception:
        return {}


def _resolve_owner_from_detail(detail, card):
    """从选项 detail 的「执行人：…」里取第一个可解析的席位，映射成 ag_id。

    没写执行人 / 解析不到 / 解析到的就是卡片 owner ⇒ 返回 None（交回原逻辑）。
    """
    if not detail or "执行人：" not in detail:
        return None
    seg = detail.split("执行人：")[-1]
    for stop in ("。", "；", "\n", "代价"):
        seg = seg.split(stop)[0]
    names = _roster_names()
    # ★ 顺序取「文本里最先出现的那个」= 主责（人写「A 与 B」时 A 是主），
    #   不能按名字长度排——实测会把「陈小九-CTO 与 陈方瑟」判成陈方瑟（长度并列，排序不稳）。
    hits = []
    for nm, ag in names.items():
        i = seg.find(nm) if nm else -1
        if i >= 0:
            hits.append((i, -len(nm), ag))
    # 命中就让执行人说话（哪怕它就是卡片 owner —— 那是"一致"，不是"没解析到"；
    # 早一步的写法会把它误当成"没解析到"然后退到下一个名字，A 选项因此被派给见证人）。
    return sorted(hits)[0][2] if hits else None

def spawn(reg_path, card, choice, by, ts, qpath=None):
    """返回执行单行（dict）；重复 (parent, choice) 返回既有的标记。"""
    if str(choice) not in ("A", "B", "C"):
        return None
    q = qpath or _queue_path(reg_path)
    parent = str(card.get("id") or "")
    dup = _seen(q, parent, choice)
    if dup:
        return {"id": dup, "dup": True, "parent": parent, "choice": choice,
                "owner_seat": card.get("owner_seat")}

    opts = []
    r = card.get("ruling")
    if isinstance(r, dict) and isinstance(r.get("options"), list):
        opts = r["options"]
    picked = None
    for o in opts:
        if str((o or {}).get("label") or "").strip().upper().startswith(choice):
            picked = o
            break
    detail = str((picked or {}).get("detail") or "")
    label = str((picked or {}).get("label") or "")
    has_marker = "选后会发生什么" in detail
    head = detail.split("执行人：")[0].replace("选后会发生什么：", "")
    ac = [x.strip() for x in head.replace("；", ";").split(";") if x.strip()]
    ac_source = "option" if has_marker else ("detail" if ac else "fallback")
    # ★★ 2026-12-05T10:2x（总裁裁 TSK-DEC-0882 选项 C 时实测）：
    #   执行单的 owner 原来**只取卡片 owner_seat**，而选项 detail 里明明写着「执行人：陈小九-CTO 与 陈方瑟」——
    #   于是「设计监控单一真源」这张单被派给了陈正齐（测试席）。**派给错的人 = 派单即失败**，
    #   而且失败得很难看：单子有 owner、状态 pending，看起来在跑，实际没人该接。
    #   口径：裁决文本里写了执行人的，执行人 > 卡片默认 owner（选项是总裁看过的那一份）。
    owner = _resolve_owner_from_detail(detail, card) or str(card.get("owner_seat") or "").strip()
    blocked = (not owner) or owner == "owner_unresolved"

    eid = "TSK-EXE-%s-%s" % (str(ts).replace("-", "").replace(":", "").replace("T", "")[:14],
                            uuid.uuid4().hex[:3])
    row = {
        "id": eid, "category": "EXE", "sub_type": "EXE-RULING-FOLLOWUP",
        "origin": "president", "channel": "ruling", "parent": parent,
        "title": ("执行总裁裁决 %s 选项 %s：%s" % (parent, choice, label[:80])).strip(),
        "status": "blocked_owner_missing" if blocked else "pending",
        "owner_seat": owner or "owner_unresolved",
        "owner_missing": blocked,
        "ruled_choice": choice, "ruled_by": by, "ruled_at": ts,
        "dedup_key": "exec:%s:%s" % (parent, choice),
        "ref": "ruling:%s" % parent,
        # ★ 2026-12-05：选项 detail 里 `选后会发生什么：` 那段才是验收；分隔符现在是全角「；」，
        #   但原文常写成「A，先出件（…）再开。」这种一句话 —— 单条 AC 也要保留完整句，
        #   不许截成碎片（曾担心按字切，实测是按「；」切，但一句话 detail 会退化成 1 条 ⇒ 可接受，
        #   真正要防的是空：空 AC 的执行单等于没验收）。
        "acceptance_criteria": "；".join(ac)[:600] or ("按裁决 %s 选项 %s 执行（选项未写验收，须 owner 补）" % (parent, choice)),
        "ac_source": ac_source,
        "note": (("执行人（选项原文）：" + detail.split("执行人：")[-1][:200]) if "执行人：" in detail else ""),
        "created_ts": ts,
    }
    with open(reg_path, "a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")
    try:
        os.makedirs(os.path.dirname(q), exist_ok=True)
        with open(q, "a", encoding="utf-8") as f:
            f.write(json.dumps({"ts": ts, "exec_id": eid, "owner_seat": row["owner_seat"],
                                "parent": parent, "choice": choice, "blocked": blocked},
                               ensure_ascii=False) + "\n")
    except Exception:
        pass
    return row
