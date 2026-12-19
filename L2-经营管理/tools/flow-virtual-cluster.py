#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""flow-virtual-cluster.py —— 把「非业务开发」的 TASK 聚成虚拟项目 / 虚拟 OR / 虚拟 FT。

总裁 2026-11-30T00:0x 口径（原话）：
  「没有 FT 的 TASK，要看是不是 GOV 的 TASK，非业务开发的 OR，那也可以单独归类到虚拟项目、
    虚拟 OR 和虚拟 FT，比如 GOV task，可以聚类成很多虚拟的 OR 和 FT。」

⇒ 本件只做**聚类与登记**，三条边界：
```
① 虚拟 = 承认它不是需求分析产物，所以**编号前缀 V**（VPROJ-V / VOR-V / VFT-V），
   与真 OR/FT 永不同形 ⇒ 谁看见 V 就知道"这条不是从 OR 分析出来的"。
② 聚类必须**可核**：每条虚拟 OR 落"命中了哪些关键词 + 成员卡 id 全量"，
   不许只落一个数字（只给计数 = 没有分母的比例）。
③ 成员不硬分：一张卡命中多族 ⇒ **全部记入**（多对多），不按优先序抢归属。
   ★ 与《覆盖 = 静默丢信息》同族：抢归属就是把"它也算这一族"这件事悄悄删掉。
```

真源：
  data/flow/flows.jsonl / flow-members.jsonl（现有归属，末行胜）
  data/task-registry.jsonl（标题）
输出台账（append-only）：
  data/flow/virtual-ors.jsonl   虚拟项目/OR/FT 提案与成员
默认 dry-run；--apply 才建实例并挂接（建完仍可 append unlink 改）。
"""
from __future__ import annotations
import argparse, collections, json, os, subprocess, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FLOWS = os.path.join(ROOT, "data/flow/flows.jsonl")
MEMBERS = os.path.join(ROOT, "data/flow/flow-members.jsonl")
VORS = os.path.join(ROOT, "data/flow/virtual-ors.jsonl")
REG = os.path.join(ROOT, "data/task-registry.jsonl")
TOOL = os.path.join(ROOT, "tools/flow-instance.py")

# 非业务归属：这些流实例下的卡 = "没有 FT 的 TASK"（治理/巡查/平台自身）
NON_BIZ_FLOWS = ("FLW-SYS-GOV", "FLW-SYS-OPS", "FLW-PLATFORM")

# 虚拟 OR 族（关键词命中即记；多族可同时命中）
FAMILIES = [
    ("RULING",   "裁决与请示流转",       ["裁", "请示", "上台", "批", "CCB", "决议", "RUL-", "DEC", "签"]),
    ("GATE",     "门禁/判据/测试有效性", ["门禁", "闸门", "校验", "判据", "测试", "用例", "回归", "复跑", "自检", "质量"]),
    ("LEDGER",   "台账/签名/闭环追溯",   ["台账", "落账", "签名", "双签", "回执", "关单", "开单", "建单", "追溯", "审计"]),
    ("IDENT",    "身份/编制/注入件",     ["身份", "编制", "席位", "分身", "注册", "花名", "改名", "注入", "AG分工"]),
    ("SESSION",  "会话/上下文/记忆",     ["会话", "上下文", "压缩", "割接", "记忆", "交接", "heap", "OOM"]),
    ("INFRA",    "服务/端口/环境可靠",   ["服务", "端口", "部署", "重启", "GPU", "磁盘", "代理", "ollama", "systemd", "看门狗", "定时"]),
    ("COST",     "成本/用量/预算",       ["预算", "成本", "费用", "token", "用量", "订阅", "单价", "账单"]),
    ("DOC",      "文档/规范/报告",       ["文档", "规范", "契约", "设计", "模板", "说明", "报告", "日报", "汇报"]),
    ("BOARD",    "看板/工作台/界面",     ["看板", "工作台", "页面", "前端", "界面", "按钮", "展示"]),
    ("DISPATCH", "派单/巡查/值班",       ["派单", "派发", "分派", "接单", "催", "值班", "巡查", "巡检", "轮询"]),
    ("DATA",     "数据/备份/归档",       ["数据", "备份", "恢复", "归档", "快照", "导出", "日志"]),
    ("RULE",     "规则提案与变更",       ["R-", "规则", "提议", "提案", "守恒", "kind"]),
    # ★ 补两族（dry-run 首轮 241 张未覆盖，抽样后发现两类有名字却漏了词）：
    #   「评审意见 seq N 闭环确认」成批出现 —— 这是**评审闭环**，不是裁决；
    #   「ci/构建/硬编码」一类 —— 是**工程卫生**，既非治理也非业务特性。
    ("REVIEW",   "评审意见与闭环确认",   ["评审", "意见", "闭环确认", "REV-", "答复"]),
    ("HYGIENE",  "工程卫生/构建/脚本",   ["ci.sh", "CI", "构建", "脚本", "硬编码", "lint", "shard"]),
    # ★ 2026-11-30T02:2x（dry-run 第 3 轮）：未覆盖的 80 张里 64 张 DEL + 14 张 GRV。
    #   GRV = 长期职责/巡查，标题常写「团队阻塞核查」「环境扫描」「处理 TODO」，一个族词都不含
    #   ⇒ 用**类目字段**兜（类目是机器字段，不是猜），并配关键词以便读者核对为什么归这一族。
    ("OPSRECUR", "巡查/长期职责（非业务）", ["长期职责", "巡查", "巡检", "核查", "扫描", "监控", "TODO"]),
]

# 类目 → 族（**只做机器可读的映射，不做语义猜测**）：DEC/RUL 类即裁决请示，GRV 类即巡查职责
CAT_FAMILY = {"DEC": "RULING", "RUL": "RULING", "GRV": "OPSRECUR"}


def _read(p):
    rows = []
    if not os.path.exists(p):
        return rows
    with open(p, encoding="utf-8") as f:
        for ln in f:
            ln = ln.strip()
            if ln:
                try:
                    rows.append(json.loads(ln))
                except Exception:
                    pass
    return rows


def _append(p, rows):
    with open(p, "a", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    return len(rows)


def load():
    cards = {}
    for r in _read(REG):
        # ★ 2026-11-30T02:2x 修：台账主键是 `task_id`，本件原读 `id` ⇒ 全部键成 None，
        #   于是每张卡的 title 都读成空 ⇒ 关键词一个都命不中 ⇒ **稳定输出"0 个虚拟 OR / 覆盖 0 张"**。
        #   这个错**不会红**：0 个聚类是合法输出，页面也不报错，只有对数的人才看得见。
        k = r.get("task_id") or r.get("id")
        if k:
            cards[k] = r
    # ★★★ 2026-11-30T02:2x 第二个更严重的错：原实现 `live[task_id] = r` 是**按 task 单键**做末行胜，
    #   而成员关系是 **(flow, task) 多对多**（总裁 2026-11-29 定的模型）。后果：
    #   一张卡挂 5 个 FLOW 时只剩最后一行那个 ⇒ "它属于哪个 FLOW"被一个字段同时答了两问；
    #   实测 23 个实例、2700 行台账被压成 1505 个 task ⇒ 非业务卡只剩 155 张（页面显示 FLW-SYS-GOV 挂 554）。
    #   ⇒ 正确做法：末行胜按 (flow, task) 判定 action，再按 task 聚合出"它挂在哪些 FLOW"。
    _last = {}
    for r in _read(MEMBERS):
        _last[(r.get("flow_id"), r.get("task_id"))] = str(r.get("action") or "link")
    live = {}          # task -> {flow, ...}
    for (f, t), act in _last.items():
        if act == "link" and f and t:
            live.setdefault(t, set()).add(f)
    return cards, live


def zero_guard(gov, groups):
    """有分母、零分子 ⇒ 这是**异常**，不是结论。返回 True 表示应判红（rc=3）。

    实测来由：本件两版都输出「非业务卡 155 张 → 虚拟 OR 0 个，覆盖 0%」且退出码 0，
    两个 bug（主键读错、多对多压成单值）在这套输出下完全是"合法结果"。
    """
    return bool(gov) and not groups


def cluster(cards, live):
    # 非业务 = **一个业务 FLOW 都没挂**（不是"最后一个 FLOW 是非业务"）
    gov = [t for t, fs in live.items() if fs and set(fs) <= set(NON_BIZ_FLOWS)]
    out = []
    for slug, name, kws in FAMILIES:
        members, hits = [], collections.Counter()
        for t in gov:
            _c = cards.get(t) or {}
            # ★ 2026-11-30T02:2x 第三处：原来只匹配 **title**。实测 155 张非业务卡里含「门禁/台账/会话」的 0 张，
            #   因为它们多是 TSK-DEC/RUL 类的**请示与裁决**卡，字面标题是"要不要立项""谁才是作者"，
            #   族名不在标题里而在**类目与编号**里。⇒ 匹配文本 = 标题 + task_id + category（三者都可核）。
            text = "%s %s %s" % (_c.get("title") or "", t, _c.get("category") or "")
            m = [k for k in kws if k in text]
            # 类目兜底：命中就记，来源写进 hit_keywords（`category:DEC`），读者能看出"不是靠标题猜的"
            _cat = str(_c.get("category") or "")
            if CAT_FAMILY.get(_cat) == slug:
                m.append("category:%s" % _cat)
            if not m:
                continue
            members.append(t)
            for k in m:
                hits[k] += 1
        if not members:
            continue
        members.sort()
        out.append({
            "vor_id": "VOR-V-GOV-%s" % slug,
            "vft_id": "VFT-V-GOV-%s" % slug,
            "vproj_id": "VPROJ-V-GOV",
            "name": name,
            "slug": slug,
            "hit_keywords": [k for k, _ in hits.most_common()],
            "member_n": len(members),
            # ★ 成员全量落库：只给计数就没有分母
            "members": members,
        })
    return gov, out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()

    cards, live = load()
    gov, groups = cluster(cards, live)
    covered = {t for g in groups for t in g["members"]}
    # ★★ 2026-11-30T02:2x：**0 个聚类不许静默通过**。
    #   本件前两版都稳定输出"非业务卡 155 张 → 虚拟 OR 0 个，覆盖 0 张"，退出码 **0** ——
    #   两个 bug（读错主键、把多对多压成单值）在这套输出下**完全是合法结果**。
    #   ⇒ 有分母、零分子 ⇒ rc=3（有发现），并在 note 里写明"0 是异常不是结论"。
    _zero_suspect = zero_guard(gov, groups)
    report = {
        "ok": not _zero_suspect,
        "non_biz_cards": len(gov),
        "virtual_ors": len(groups),
        "covered": len(covered),
        "coverage_pct": round(100.0 * len(covered) / len(gov), 1) if gov else 0.0,
        "uncovered": sorted(set(gov) - covered),
        "groups": [{k: g[k] for k in ("vor_id", "vft_id", "name", "hit_keywords", "member_n")}
                   for g in groups],
        "note": ("虚拟编号带 V 前缀（VPROJ-V/VOR-V/VFT-V）⇒ 与需求分析产物永不同形；"
                 "一张卡可属多族（多对多，不抢归属）；成员全量落 members 字段"),
        "apply": bool(a.apply),
    }
    if _zero_suspect:
        report["rc"] = 3
        report["note"] += ("｜★ 有 %d 张非业务卡却聚出 0 族：**这几乎一定是判据/主键/匹配面的错**，"
                           "不是「这些卡不属于任何族」。先查卡片主键是否 `task_id`、成员是否按 (flow,task) 末行胜、"
                           "匹配面是否只看了标题。" % len(gov))
    if a.apply:
        rows, created, linked = [], [], []
        for g in groups:
            rows.append({"kind": "virtual-or-ft", "ts": _now(),
                         "vproj_id": g["vproj_id"], "vor_id": g["vor_id"], "vft_id": g["vft_id"],
                         "name": g["name"], "hit_keywords": g["hit_keywords"],
                         "member_n": g["member_n"], "members": g["members"],
                         "by": "flow-virtual-cluster.py", "basis": "总裁 2026-11-30：非业务 TASK 聚类成虚拟项目/OR/FT"})
            fid = "FLW-VFT-GOV-%s" % g["slug"]
            ex = {r.get("flow_id") for r in _read(FLOWS)}
            if fid not in ex:
                rc = subprocess.run([sys.executable, TOOL, "create", "--template", "IPD-FULL",
                                     "--title", "虚拟 FT｜GOV·%s" % g["name"],
                                     "--main", g["members"][0], "--project", g["vproj_id"],
                                     "--flow-id", fid,
                                     "--basis", "虚拟 FT（非业务聚类，%s 卡）" % g["member_n"]],
                                    capture_output=True, text=True)
                created.append({"flow_id": fid, "rc": rc.returncode,
                                "out": (rc.stdout or "").strip()[:160]})
            rl = subprocess.run([sys.executable, TOOL, "link", "--flow", fid, "--role", "sub",
                                 "--basis", "虚拟 FT 聚类（%s）" % g["vor_id"],
                                 "--task"] + g["members"],
                                capture_output=True, text=True)
            linked.append({"flow_id": fid, "rc": rl.returncode,
                           "out": (rl.stdout or "").strip()[:120]})
        n = _append(VORS, rows)
        report["wrote"] = {"virtual_ors.jsonl": n, "flows_created": created, "links": linked}
    if a.json:
        print(json.dumps(report, ensure_ascii=False, indent=1))
    else:
        print("非业务卡 %d 张（%s）→ 虚拟 OR %d 个，覆盖 %d 张（%.0f%%，未覆盖 %d 张）"
              % (len(gov), "/".join(NON_BIZ_FLOWS), len(groups), len(covered),
                 report["coverage_pct"], len(report["uncovered"])))
        for g in groups:
            print("  %-28s %-22s %4d 张  关键词 %s"
                  % (g["vor_id"], g["name"], g["member_n"], ",".join(g["hit_keywords"][:5])))
        if _zero_suspect:
            print("  ⚠️ 非业务卡 %d 张却聚出 0 族 ⇒ rc=3：先查主键（task_id）、成员口径（(flow,task) 末行胜）、"
                  "匹配面（标题+编号+类目）" % len(gov))
    return 3 if _zero_suspect else 0


def _now():
    import datetime
    return datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8))).isoformat(timespec="seconds")


if __name__ == "__main__":
    sys.exit(main())
