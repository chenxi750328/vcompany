#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ledger-field-profile.py —— 台账字段画像：把"看起来像时刻"的字段先证明它是变量

VP 2026-11-30T14:26 立的三条：
★ A. **`distinct == 1` 的"时刻字段"根本不是时刻**（不是判别力不足，是**语义不成立**）。
     实测 `action=='status_fix'` 那 14 行里 `ts` distinct=**1**，恒为 '2026-11-01T04:35:08+08:00'
     ⇒ 它不携带"这次动作发生在何时"的任何信息 ⇒ 禁用于排序 / 时间窗 / 归属判据 / 格式指纹。
     我错的方式很典型：**没查 distinct 就用了它，因为"名字叫 ts"这件事看起来就是证据。**
★ B. **同一秒 + 非规范格式 = 批量改写的指纹**（两个条件都要：同秒证明"一次动作"，
     非规范格式证明"不是走主写入器"）⇒ 与"旁路写入器自带一套格式"互证。
★ C. **值域判据必须归一化后比较或枚举全部拼写，禁单值相等**；
     `== 'task-update'` 今天对、明天静默漏（:473 写 `task-update.py`、:1605 写 `task-update`）。
     归一化也必须留痕：**印出被归一化掉的原值清单**。

四层域声明（缺一，这个数只能算"某人的一次读数"）：
  ① 值域 ② 单位(population_unit) ③ 谓词(predicate) ④ **字段名（反引号原样）**
"""
import argparse
import collections
import datetime
import json
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LEDGER = os.path.join(ROOT, "data/task-registry.jsonl")
# 写入器**规范格式**：+08:00（带冒号）。+0800 等属旁路写入器的自带格式。
CANON = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\+08:00$")
TIME_NAME = re.compile(r"(^ts$|_ts$|^time$|^at$|_at$|_time$)")


def load(path=LEDGER):
    rows = []
    for line in open(path, encoding="utf-8"):
        line = line.strip()
        if not line:
            continue
        try:
            rows.append(json.loads(line))
        except Exception:
            continue
    return rows


def _norm_by(v):
    s = str(v or "")
    return s[:-3] if s.endswith(".py") else s


def profile(rows, field):
    vals = [r.get(field) for r in rows]
    present = [v for v in vals if v not in (None, "")]
    cnt = collections.Counter(present)
    out = {"field": field, "rows": len(rows), "present": len(present),
           "silent_empty": len(rows) - len(present),
           "distinct": len(cnt), "top": cnt.most_common(4),
           "constants": [v for v, n in cnt.items() if len(cnt) == 1],
           "noncanon": [v for v in cnt if isinstance(v, str) and TIME_NAME.search(field)
                        and not CANON.match(v)]}
    return out


def batch_fingerprint(rows, field):
    """同一秒 + 非规范格式 ⇒ 批量改写。返回 [(值, 行数, 对象数)]，只报 ≥2 行的。"""
    g = collections.defaultdict(list)
    for r in rows:
        v = r.get(field)
        if isinstance(v, str) and v and not CANON.match(v):
            g[v].append(r)
    hits = []
    for v, rs in g.items():
        if len(rs) >= 2:
            ids = {r.get("id") or r.get("task_id") for r in rs}
            hits.append((v, len(rs), len(ids)))
    return sorted(hits, key=lambda x: -x[1])


def value_domain(rows, field, canonical, aliases=()):
    """★ 判据形态：先指定 canonical，再算「单值相等会漏多少」。
    第一版我把 wanted 里所有拼写都加进"单值匹配"，于是单值与归一化恒等 ⇒ 判据自证失败
    —— **把要拦的东西写进了基线**（同族错法：基准本身要先能被区分）。"""
    vals = [str(r.get(field) or "") for r in rows]
    exact = collections.Counter(vals)
    norm = collections.Counter(_norm_by(v) for v in vals)
    miss = sorted(v for v in exact if v and _norm_by(v) == _norm_by(canonical) and v != canonical)
    return {"canonical": canonical,
            "exact_canonical": exact.get(canonical, 0),
            "exact_aliases": dict((a, exact.get(a, 0)) for a in aliases),
            "normalized": norm.get(_norm_by(canonical), 0),
            "missed_by_single_value": miss,
            "missed_rows": sum(exact.get(v, 0) for v in miss)}


# ★ D. **「格式」本身是一条数据质量数据**（2026-12-01 加）：
#    同一时刻字段实测至少 6 种形状共存 ⇒ 按"值相等"统计必在同一时刻分叉，
#    而 6 种形状里只有 1 种是写入器产出的规范形状。**报数前必须先声明"我按哪种格式/是否归一"**。
#    形状清单必须与"值"分开计数：形状分布是**生产者的指纹**，值分布是**内容的分布**。
SHAPES = [
    ("full+08:00",      re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\+08:00$")),
    ("full+0800",       re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\+0800$")),
    ("micro+08:00",     re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d+\+08:00$")),
    # ★ 时区被截断：`.123456+08:` —— 看起来有时区，其实只剩一个冒号。最毒的一种。
    ("micro+08(截断)",  re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d+\+08:$")),
    ("micro无时区",     re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d+$")),
    ("full无时区",      re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}$")),
    ("仅日期",          re.compile(r"^\d{4}-\d{2}-\d{2}$")),
    ("UTC_Z",           re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?Z$")),
    ("带空格",          re.compile(r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}")),
]


def shape_of(v):
    s = str(v)
    for name, pat in SHAPES:
        if pat.match(s):
            return name
    return "其它/%d字符" % len(s)


def fmt_distribution(rows, field):
    """形状分布 + 每种形状一个样本。空集必须打印输入规模与键（否则与"键错"同形）。"""
    vals = [r.get(field) for r in rows]
    present = [v for v in vals if v not in (None, "")]
    c = collections.Counter(shape_of(v) for v in present)
    samples = {}
    for v in present:
        samples.setdefault(shape_of(v), str(v))
    return {"field": field, "rows": len(rows), "present": len(present),
            "absent": len(rows) - len(present), "shapes": c.most_common(),
            "samples": samples, "n_shapes": len(c)}


def parse_ts(v):
    """容忍式解析：把 8 种形状归一成一个 aware datetime；**解析不了返回 None（必须单列，不许静默丢）**。"""
    if v in (None, ""):
        return None
    s = str(v).strip()
    s = re.sub(r"\+08:$", "+08:00", s)          # 截断时区补回来
    s = re.sub(r"([+-]\d{2})(\d{2})$", r"\1:\2", s)  # +0800 → +08:00
    s = s.replace("Z", "+00:00").replace(" ", "T")
    if re.match(r"^\d{4}-\d{2}-\d{2}$", s):
        s += "T00:00:00+00:00"
    try:
        dt = datetime.datetime.fromisoformat(s)
        return dt if dt.tzinfo else dt.replace(tzinfo=datetime.timezone.utc)
    except Exception:
        return None


def load_git_sha_index():
    """★ F. 「引用了 sha」与「sha 存在」是两件事（2026-12-01 加，陈方弦实证 36/793 指向不存在的提交）。
    返回 (set_of_full_sha, ok)。git 不可用 ⇒ ok=False ⇒ 该桶记 "未知"，**不得当成 0**。"""
    try:
        out = subprocess.run(["git", "log", "--all", "--format=%H"], cwd=ROOT,
                             capture_output=True, text=True, timeout=120).stdout
    except Exception:
        return set(), False
    idx = {l.strip() for l in out.splitlines() if len(l.strip()) == 40}
    return idx, bool(idx)


def check_ts_covers_commits(rows):
    """★ E. 跨字段矛盾（2026-12-01 加）：`updated_ts >= max(commits[].at)`。
    三格必须印：**连接键=什么｜两侧各多少对象｜可比多少**。
    ★ 空集必须打印输入规模与键：输入非零 + 键错 ⇒ 输出也是空 ⇒ 「域为 0 不许出绿」的守卫此时是绿的。
    ★ 解析不了的必须单列成桶：**"解析失败" ≠ "没有违反"**（与抽出 0 行同形的陷阱）。
    """
    cards = {}
    for r in rows:
        if r.get("id"):
            cards[r["id"]] = r
    with_c = [r for r in cards.values() if r.get("commits")]
    sha_idx, sha_ok = load_git_sha_index()
    cmp_ok = viol = unp_ut = unp_c = sha_unres = 0
    samples = []
    shape_ut = collections.Counter()
    for r in with_c:
        ut_raw = r.get("updated_ts")
        shape_ut[shape_of(ut_raw) if ut_raw not in (None, "") else "缺"] += 1
        ut = parse_ts(ut_raw)
        if ut is None:
            unp_ut += 1
            continue
        ats, bad_c = [], 0
        for c in r["commits"]:
            if isinstance(c, dict) and sha_ok:
                sh = str(c.get("sha") or "")
                if len(sh) == 40 and sh not in sha_idx:
                    sha_unres += 1
            at = parse_ts((c or {}).get("at")) if isinstance(c, dict) else None
            if at is None:
                bad_c += 1
            else:
                ats.append(at)
        if bad_c:
            unp_c += bad_c
        if not ats:
            continue
        cmp_ok += 1
        mx = max(ats)
        if ut < mx:
            viol += 1
            if len(samples) < 3:
                samples.append((r["id"], ut_raw, mx.isoformat(), len(ats)))
    return {"key": "board.id ↔ 自身 commits[]（同对象内）", "cards": len(cards),
            "with_commits": len(with_c), "comparable": cmp_ok, "violations": viol,
            "unparsed_updated_ts": unp_ut, "unparsed_commits_at": unp_c,
            "sha_unresolved": sha_unres, "sha_index_ok": sha_ok,
            "updated_ts_shapes": shape_ut.most_common(), "samples": samples}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ledger", default=LEDGER)
    ap.add_argument("--field", action="append")
    ap.add_argument("--filter", default=None, help="只画像 action==<此值> 的行")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    rows = load(a.ledger)
    print("域=台账字段画像｜时刻=%s｜四层声明：①值域=实测值域 ②单位=行数 ③谓词=%s ④字段名=反引号原样"
          % (datetime.datetime.now().astimezone().strftime("%Y-%m-%dT%H:%M:%S%z"),
             ("`action`==%r" % a.filter) if a.filter else "全表"))
    if a.filter:
        k, v = a.filter.split("==", 1)
        rows = [r for r in rows if str(r.get(k.strip())) == v.strip().strip("'\"")]
        print("  过滤后行数 = %d" % len(rows))
    bad = 0
    for f in (a.field or ["ts", "updated_ts", "by", "via", "id", "action"]):
        p = profile(rows, f)
        print("`%s`：有值 %d｜静默空 %d｜distinct **%d**｜top=%s"
              % (f, p["present"], p["silent_empty"], p["distinct"], p["top"]))
        if TIME_NAME.search(f) and p["distinct"] == 1 and p["present"] > 0:
            print("   ✗ CONSTANT_NOT_TIME：`%s` distinct=1（恒为 %r）⇒ **它不是时刻，是常量**，"
                  "禁用于排序/时间窗/归属判据/格式指纹" % (f, p["constants"][0]))
            bad += 1
        if TIME_NAME.search(f) and p["noncanon"]:
            print("   ○ 非规范格式值 %d 种（写入器恒产 +08:00）⇒ 属旁路写入器：%s"
                  % (len(p["noncanon"]), p["noncanon"][:3]))
            # ★ 2026-12-01 自纠：我上一版加"形状分布"时把这段**删掉了**，且不报错 ——
            #   **"加判据"这个动作会顺手删掉旧判据，而删除本身没有任何输出。**
            #   判据文件改动后必须跑 --selftest：它同时守住"新判据能红"与"旧判据还在"。
            for v, n, objs in batch_fingerprint(rows, f):
                if n >= 3:
                    print("   ✗ BATCH_REWRITE：`%s`=%r 共 **%d 行 / %d 对象**（同一秒 + 非规范格式）"
                          "⇒ 一次批量写，不是 N 次操作；**动作已证明，执行主体未定位**"
                          % (f, v, n, objs))
                    bad += 1
        if TIME_NAME.search(f):
            fd = fmt_distribution(rows, f)
            print("   ○ 形状分布（格式本身是数据质量数据）：%d 种｜%s"
                  % (fd["n_shapes"], "、".join("%s=%d" % (k, n) for k, n in fd["shapes"][:8])))
            for k, _n in fd["shapes"][:8]:
                print("       %-14s 样本 %s" % (k, fd["samples"].get(k)))
            if fd["n_shapes"] > 1:
                print("   ✗ SHAPE_SPLIT：同一字段 %d 种形状共存 ⇒ **按值相等统计必在同一时刻分叉**；"
                      "报数前必须声明按哪种格式/是否归一" % fd["n_shapes"])
                bad += 1
    # C：值域判据禁单值相等
    vd = value_domain(rows, "by", "task-update", ("task-update.py",))
    print("★ `by` 值域（禁单值相等）：`== 'task-update'` 命中 %d｜归一化后 %d"
          "｜单值相等会**静默漏掉** %s（%d 行）"
          % (vd["exact_canonical"], vd["normalized"],
             vd["missed_by_single_value"] or "无", vd["missed_rows"]))
    if vd["missed_by_single_value"]:
        print("   ⇒ 判据必须写成 normalize(v) in {'task-update'} 并**印出被归一化掉的原值清单**"
              "（归一化也要留痕）：%s" % vd["missed_by_single_value"])
    # E：跨字段矛盾（updated_ts >= max(commits[].at)）—— 三格必须印
    cc = check_ts_covers_commits(rows)
    print("★ 跨字段矛盾 `updated_ts >= max(commits[].at)`：")
    print("   连接键 = %s｜卡片 %d｜有 commits 的 %d｜**可比 %d**｜**违反 %d**"
          % (cc["key"], cc["cards"], cc["with_commits"], cc["comparable"], cc["violations"]))
    print("   解析失败（单列，**不等于没有违反**）：`updated_ts` %d 张｜`commits[].at` %d 条"
          % (cc["unparsed_updated_ts"], cc["unparsed_commits_at"]))
    print("   sha 无对象（第三桶）：%s ｜ git 索引 %s"
          % (("%d 条" % cc["sha_unresolved"]) if cc["sha_index_ok"] else "**未知**（git 不可用，不得当成 0）",
             "可用" if cc["sha_index_ok"] else "不可用"))
    if cc["sha_index_ok"] and cc["sha_unresolved"]:
        print("   ○ SHA_UNRESOLVED：这些条目的 `at` 有值、格式合法，但提交不存在 ⇒ "
              "**它是「自述时间」，不是「可核对时间」**（不计入违反，也不计入通过）")
    print("   有 commits 的卡的 `updated_ts` 形状：%s"
          % "、".join("%s=%d" % (k, n) for k, n in cc["updated_ts_shapes"]))
    # ★ 空集守卫：输入非零 + 键错 ⇒ 输出也是空 ⇒ 此时"域为 0 不许出绿"的守卫是绿的
    if cc["with_commits"] == 0:
        print("   ✗ EMPTY_SET_GUARD：有 `commits` 的卡 = 0，而输入 %d 张卡 ⇒ "
              "**空集可能是键错，不是没有问题**（键=%r）⇒ 本次不得判通过"
              % (cc["cards"], "commits"))
        bad += 1
    elif cc["comparable"] == 0:
        print("   ✗ EMPTY_SET_GUARD：可比 = 0（有 commits 却全解析失败）⇒ 同上，不得判通过")
        bad += 1
    elif cc["violations"]:
        for cid, ut, mx, n in cc["samples"]:
            print("   ✗ TS_BEHIND_COMMITS：%s `updated_ts`=%s < max(commits[].at)=%s（%d 条 commits）"
                  % (cid, ut, mx, n))
        bad += 1
    print("三格：域=台账字段画像｜坏项=%d｜通过=%s" % (bad, "YES" if bad == 0 else "NO"))
    return 0 if bad == 0 else 1


def selftest():
    fails = []
    td = os.path.join(ROOT, "reports/evidence/TSK-DEL-0826")
    os.makedirs(td, exist_ok=True)
    fx = os.path.join(td, "_fixture-field-profile.jsonl")
    rows = [
        # ① 常量 ts + 8 行同秒非规范格式（批量改写指纹）
        {"id": "X1", "action": "status_fix", "ts": "2026-11-01T04:35:08+08:00",
         "updated_ts": "2026-11-21T16:38:42+0800", "by": "task-update.py"},
        {"id": "X2", "action": "status_fix", "ts": "2026-11-01T04:35:08+08:00",
         "updated_ts": "2026-11-21T16:38:42+0800", "by": "task-update"},
        {"id": "X3", "action": "status_fix", "ts": "2026-11-01T04:35:08+08:00",
         "updated_ts": "2026-11-21T16:38:42+0800", "by": "task-update"},
        {"id": "Y1", "action": "open", "ts": "2026-11-01T04:35:08+08:00",
         "updated_ts": "2026-11-30T09:00:00+08:00", "by": "task-update"},
    ]
    open(fx, "w", encoding="utf-8").write("\n".join(json.dumps(r, ensure_ascii=False) for r in rows))
    r = load(fx)
    p = profile(r, "ts")
    print("[① 常量] ts distinct=%d ⇒ CONSTANT_NOT_TIME 应触发" % p["distinct"])
    if not (p["distinct"] == 1):
        fails.append("① 夹具没做出常量")
    bf = batch_fingerprint(r, "updated_ts")
    print("[② 批量指纹] 同秒非规范格式 %s ⇒ 应报 3 行/3 对象" % bf)
    if not bf or bf[0][1] != 3:
        fails.append("② 批量改写指纹没识别出来")
    vd = value_domain(r, "by", "task-update", ("task-update.py",))
    print("[③ 值域] canonical 单值 %d｜归一化 %d｜静默漏 %s（%d 行）"
          % (vd["exact_canonical"], vd["normalized"],
             vd["missed_by_single_value"], vd["missed_rows"]))
    if vd["exact_canonical"] != 3 or vd["normalized"] != 4:
        fails.append("③ 单值相等与归一化必须给出不同答案（这正是要拦的静默漏）")
    if not vd["missed_by_single_value"]:
        fails.append("③ 归一化没留痕（必须印出被归一化掉的原值）")
    # ④ 负控的负控：规范格式 + 不同秒 ⇒ 不许报批量
    ok_rows = [{"id": "Z1", "updated_ts": "2026-11-30T09:00:00+08:00"},
               {"id": "Z2", "updated_ts": "2026-11-30T09:00:01+08:00"}]
    print("[④ 负控] 规范格式 ⇒ 批量指纹必须为空：%s" % batch_fingerprint(ok_rows, "updated_ts"))
    if batch_fingerprint(ok_rows, "updated_ts"):
        fails.append("④ 规范格式被误报成批量改写")
    # ⑤ 形状分布：三种形状必须分别计数（不许合并成"有值"）
    sh_rows = [{"updated_ts": "2026-11-30T09:00:00+08:00"},
               {"updated_ts": "2026-11-30T09:00:00+0800"},
               {"updated_ts": "2026-11-30"},
               {"updated_ts": "2026-11-30T09:00:00.123456+08:"},
               {"updated_ts": None}]
    fd = fmt_distribution(sh_rows, "updated_ts")
    print("[⑤ 形状] %d 种 ⇒ %s｜缺 %d" % (fd["n_shapes"], fd["shapes"], fd["absent"]))
    if fd["n_shapes"] != 4 or fd["absent"] != 1:
        fails.append("⑤ 形状分布没把 4 种形状/1 个缺失分开计数")
    if parse_ts("2026-11-30T09:00:00.123456+08:") is None:
        fails.append("⑤ 截断时区 `+08:` 必须能解析回来（这是最毒的一种，解析不了会被静默丢）")

    # ⑥ 跨字段矛盾：updated_ts 早于 max(commits.at) ⇒ 必须报违反
    viol_rows = [{"id": "V1", "updated_ts": "2026-11-26T12:32:58+08:00",
                  "commits": [{"at": "2026-11-29T02:36:59+08:00"},
                              {"at": "2026-11-27T10:00:00+0800"}]}]
    cc = check_ts_covers_commits(viol_rows)
    print("[⑥ 矛盾] 可比 %d｜违反 %d｜样本 %s" % (cc["comparable"], cc["violations"], cc["samples"][:1]))
    if cc["violations"] != 1:
        fails.append("⑥ updated_ts 落后于 commits 必须被报为违反（含混合 `+0800` 形状）")

    # ⑦ 正控：updated_ts 恰等于 max(commits.at) ⇒ 不算违反（边界）
    ok_rows2 = [{"id": "V2", "updated_ts": "2026-11-29T02:36:59+08:00",
                 "commits": [{"at": "2026-11-29T02:36:59+0800"}]}]
    cc2 = check_ts_covers_commits(ok_rows2)
    print("[⑦ 边界] 相等 ⇒ 违反 %d（应为 0）" % cc2["violations"])
    if cc2["violations"] != 0:
        fails.append("⑦ 相等的边界被判成违反")

    # ⑧ 空集守卫：有卡但无 commits ⇒ 必须判"不得通过"，而不是静默空
    cc3 = check_ts_covers_commits([{"id": "V3", "updated_ts": "2026-11-30T09:00:00+08:00"}])
    print("[⑧ 空集] with_commits=%d ⇒ 应触发 EMPTY_SET_GUARD" % cc3["with_commits"])
    if cc3["with_commits"] != 0:
        fails.append("⑧ 空集夹具没造出来")

    # ⑨ 解析失败必须单列：updated_ts 是垃圾串 ⇒ unp，不是"没违反"
    cc4 = check_ts_covers_commits([{"id": "V4", "updated_ts": "not-a-time",
                                    "commits": [{"at": "2026-11-29T02:36:59+08:00"}]}])
    print("[⑨ 解析失败] unparsed_updated_ts=%d｜violations=%d ⇒ 必须单列且不算违反"
          % (cc4["unparsed_updated_ts"], cc4["violations"]))
    if cc4["unparsed_updated_ts"] != 1 or cc4["violations"] != 0:
        fails.append("⑨ 解析失败被静默丢掉（会伪装成'没有违反'）")

    for f in fails:
        print("  ✗ %s" % f)
    print("三格：域=ledger-field-profile 自证｜坏项=%d｜通过=%s" % (len(fails), "YES" if not fails else "NO"))
    return 0 if not fails else 1


if __name__ == "__main__":
    sys.exit(main())
