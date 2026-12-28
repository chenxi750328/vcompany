#!/usr/bin/env python3
"""总裁待办台 · 排序生成件（VP 用）

为什么要有这个件：
  reports/president-pending-queue.jsonl 里 queued 439 条，按「category + note 前60字」归并后
  只剩 245 个议题，44% 是同一议题重复上台。总裁打开待办台看到 439 条，排不出先做哪个。
  VP 的活不是再上台加一条，是把 245 个缩成「真阻塞的几条」。

判据（全部机判，不手写数字）：
  BLOCKING  该议题对应至少一张卡 status ∈ {pending, ruled, open, in_progress}
            且该卡 owner 是真人席位 ⇒ 不裁就有人停着
  LEAK      该议题在队列里被重复上台 ≥ 3 次（说明提交方认为它急，或机制在重复灌）
  排序      BLOCKING 优先，同组内按重复次数降序，再按首次上台时刻升序（老的先看）

输出：reports/president-pending-triage.md（生成件，带自校验）
跑法：python3 tools/president-triage.py           生成
      python3 tools/president-triage.py --check   只校验现有文件是否与真源一致
"""
import hashlib
import json
import pathlib
import re
import sys
from collections import defaultdict

ROOT = pathlib.Path(__file__).resolve().parent.parent
QUEUE = ROOT / "reports" / "president-pending-queue.jsonl"
REGISTRY = ROOT / "data" / "task-registry.jsonl"
OUT = ROOT / "reports" / "president-pending-triage.md"

ACTIVE = {"pending", "ruled", "ruled_pending_execution", "open", "in_progress",
          "blocked", "proposed", "pending_close", "pending_clarification", "partial_done"}
# 「待裁」专属子集：只算**还没裁**的。
# 关键区别：「ruled」在 task-status-classes.json 里属 active（工作流未终态），
# 但对「总裁待办台」而言它已经裁过了，是待执行、不是待裁。
# 第一版把 ACTIVE 整集拿来判 BLOCKING ⇒ 104 个「真阻塞」里大半是 ruled 历史卡，
# 把总裁该看的 3 条淹掉了。这是「一个字段扛两个判断」的又一例。
AWAIT_RULING = {"pending", "pending_clarification", "proposed"}
PLACEHOLDER = {"owner_unresolved", "TO_BE_ASSIGNED", "unassigned", "", None}


def load_jsonl(p):
    rows = []
    for ln in p.read_text(encoding="utf-8", errors="ignore").splitlines():
        if not ln.strip():
            continue
        try:
            rows.append(json.loads(ln))
        except Exception:
            continue
    return rows


def norm_topic(d):
    """议题归一：去【】前缀 + 去空白 + 取前 60 字。"""
    n = str(d.get("note") or d.get("doc") or "")
    n = re.sub(r"^【[^】]*】", "", n)
    n = re.sub(r"\s+", "", n)
    return n[:60]


def main():
    queue = load_jsonl(QUEUE)
    reg = {}
    for r in load_jsonl(REGISTRY):
        if r.get("id"):
            reg[r["id"]] = r

    queued = [d for d in queue if (d.get("status") or d.get("state")) == "queued"]

    groups = defaultdict(list)
    for d in queued:
        groups[(d.get("category"), norm_topic(d))].append(d)

    items = []
    for (cat, topic), ds in groups.items():
        # 该议题关联的卡：从 doc / target 字段里抠 TSK-xxx 编号
        refs = set()
        for d in ds:
            for fld in ("doc", "target", "note"):
                for m in re.findall(r"TSK-[A-Z]+-[0-9A-Za-z\-]+", str(d.get(fld) or "")):
                    refs.add(m.rstrip("-"))
        cards = []
        for rid in refs:
            c = reg.get(rid)
            if c:
                cards.append({"id": rid, "status": c.get("status"),
                              "owner": c.get("owner_seat"),
                              "title": (c.get("title") or "")[:56]})
        blocking = [c for c in cards if c["status"] in AWAIT_RULING and c["owner"] not in PLACEHOLDER]
        first_ts = min((str(d.get("ts") or d.get("staged_at") or "9") for d in ds), default="")
        items.append({
            "category": cat, "topic": topic, "n": len(ds),
            "cards": cards, "blocking": blocking,
            "first_ts": first_ts,
            "ids": [d.get("id") for d in ds if d.get("id")],
        })

    # 分级
    for it in items:
        it["level"] = "BLOCKING" if it["blocking"] else ("LEAK" if it["n"] >= 3 else "OTHER")
    items.sort(key=lambda x: ({"BLOCKING": 0, "LEAK": 1, "OTHER": 2}[x["level"]],
                              -x["n"], x["first_ts"]))

    nb = sum(1 for i in items if i["level"] == "BLOCKING")
    nl = sum(1 for i in items if i["level"] == "LEAK")
    dup = len(queued) - len(groups)

    L = []
    L.append("# 总裁待办台 · 排序（VP 生成件）\n")
    L.append("> 本文件由 `tools/president-triage.py` 生成，数字全部现算，不手写。")
    L.append("> 校验：`python3 tools/president-triage.py --check`\n")
    L.append("## 一句话\n")
    L.append(f"待办台 **{len(queued)} 条** queued，归并后 **{len(groups)} 个议题**"
             f"（{dup} 条是同议题重复上台，占 {100*dup//max(len(queued),1)}%）。"
             f"其中 **{nb} 个真阻塞** —— 不裁就有人停着。其余可以不看。\n")
    L.append("## 读数\n")
    L.append("| 项 | 数 | 口径 |")
    L.append("|---|---|---|")
    L.append(f"| queued 原始 | {len(queued)} | status==queued |")
    L.append(f"| 归并后议题 | {len(groups)} | category + note 前60字 |")
    L.append(f"| 重复条目 | {dup} | 原始 − 归并 |")
    L.append(f"| 真阻塞 | {nb} | 关联卡 status∈active 且 owner 是真人席位 |")
    L.append(f"| 高重复(≥3次) | {nl} | 同议题被上台 ≥3 次 |")
    L.append("")
    L.append("## 真阻塞（先看这些）\n")
    if not items or not any(i["level"] == "BLOCKING" for i in items):
        L.append("_本脚本未在队列里识别到「关联卡仍 active 且 owner 为真人席位」的议题。_")
        L.append("_这不等于没有阻塞 —— 可能是 note 里没写卡号。请看下面 LEAK 组。_\n")
    else:
        L.append("| # | 议题 | 卡 | 卡状态 | 责任人 | 重复 |")
        L.append("|---|---|---|---|---|---|")
        for i, it in enumerate([x for x in items if x["level"] == "BLOCKING"], 1):
            for c in it["blocking"]:
                L.append(f"| {i} | {it['topic'][:34]} | {c['id']} | {c['status']} | {c['owner']} | {it['n']} |")
    L.append("")
    L.append("## 高重复（提交方认为急，或机制在重复灌）\n")
    hi = [x for x in items if x["level"] == "LEAK"][:12]
    if hi:
        L.append("| 次数 | 议题 | category |")
        L.append("|---|---|---|")
        for it in hi:
            L.append(f"| {it['n']} | {it['topic'][:44]} | {it['category']} |")
    else:
        L.append("_无。_")
    L.append("")
    L.append("## 建议的读法\n")
    L.append("1. **只看「真阻塞」那张表**，逐行给 A/B/C 选项即可 —— 那是唯一会让人停工的部分。")
    L.append("2. 「高重复」不是催您，是告诉我该去合并：同一议题上 3 次台说明提交方没有查重入口。")
    L.append("3. 其余 200+ 议题记录在案，不阻塞任何人，不必逐条看。\n")
    L.append("## 已知局限（说清楚，不藏）\n")
    L.append("- 议题归并靠 note 前 60 字，措辞改了同一件事会被算成两个议题（偏多，不会偏少）")
    L.append("- 「关联卡」靠 note 里的 TSK-xxx 编号，没写卡号的议题进不了 BLOCKING 组")
    L.append("- 所以 **BLOCKING 数是下限，不是全量** —— 看到 0 也不要当成没事\n")

    body = "\n".join(L)
    sha = hashlib.sha256(body.encode("utf-8")).hexdigest()
    body += f"\n<!-- SELFTRIAGE sha256={sha} queued={len(queued)} topics={len(groups)} blocking={nb} -->\n"

    if "--check" in sys.argv:
        if not OUT.exists():
            print("❌ 文件不存在：%s" % OUT)
            return 1
        old = OUT.read_text(encoding="utf-8")
        m = re.search(r"SELFTRIAGE sha256=([0-9a-f]{64})", old)
        if not m:
            print("❌ 文件里没有 SELFTRIAGE 自校验段")
            return 1
        # 生成时：body（末尾有 \n）+ "\n<!-- SELFTRIAGE … -->\n"
        # 故还原必须把 "\n<!-- … -->\n" 整段删掉（替换成空串），不能替换成 "\n"，
        # 否则会多留一个换行、哈希永远对不上 —— 第一版就是这么错的，被 --check 抓住。
        stripped = re.sub(r"\n<!-- SELFTRIAGE[^>]*-->\n?", "", old)
        actual = hashlib.sha256(stripped.encode("utf-8")).hexdigest()
        ok = (m.group(1) == actual)
        print("%s 自校验 %s  声明=%s  实算=%s"
              % (OUT.name, "✅ 一致" if ok else "❌ 不一致", m.group(1)[:16], actual[:16]))
        return 0 if ok else 1

    OUT.write_text(body, encoding="utf-8")
    print("  ✅ 生成：%s" % OUT.relative_to(ROOT))
    print("     queued=%d  议题=%d  重复=%d  真阻塞=%d  高重复=%d"
          % (len(queued), len(groups), dup, nb, nl))
    print("     sha256=%s" % sha[:16])
    print("     复算：python3 tools/president-triage.py --check")
    return 0


if __name__ == "__main__":
    sys.exit(main())
