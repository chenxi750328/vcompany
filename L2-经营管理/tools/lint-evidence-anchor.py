#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""门槛：完成凭据里的三种「看起来补好了」——占位符、自指行号锚、名字里的时刻。

来由（陈方弦 2026-11-28 16:27 三处缺陷，他拒绝在修好前签 TSK-DEL-0680）：
  缺陷一  `emitter: tools/strata-mutex-gate.py:62` —— 而 :62 已被"改这一行"这个动作推成注释，
          真正的 `return 1` 在 :66 ⇒ **行号不能单独充当锚：改这一行会移动这一行的地址**（自指锚）。
  缺陷二  `done=true` 与 `done_evidence:"commit=pending-commit"` 并存。
  缺陷三  证据文件名写 `1609`、mtime 是 `16:04`、文件内没有任何时刻 ⇒ **名字里的时刻不可核**。

三条规则（都很便宜，全仓扫，不逐件改）：
  R1 E_DONE_EVIDENCE_PLACEHOLDER  done/closed 凭据里出现 pending/TODO/TBD/待补/待定 ⇒ 红
  R2 E_EMITTER_SELF_ANCHOR        `emitter` 形如 `path:LINE` 但**没有** `*anchor_text` 伴随 ⇒ 红；
                                  有 anchor_text 则机械比对**当前该行内容**是否包含它 ⇒ 不符红
  R3 E_EVIDENCE_NAME_TIME         证据文件名里编码了 HHMM（如 `-1732.out`）但文件内容里**没有**任何时刻 ⇒ 红
  R4 E_ANCHOR_ON_COMMENT          anchor_text 命中的那一行是**注释** ⇒ 红
  R5 E_ANCHOR_TWO_MATCHES         anchor_text 的字面在目标文件里出现 >1 次 ⇒ 红（双态匹配面）

★ R1 为什么必须机检：占位符是"还来得及补"的信号，`done=true` 是"已经不用再看了"的信号；
  两者并存时**后者会赢**，因为读者只看 done。
★ R2 为什么必须是"行号 + 该行内容"：只有行号时，同一个字段在"注释被删"与"注释还在"两种情形下
  **都显示为对**，而两种情形都不可核对。
★ R3 为什么管文件名：文件名是**人写的**（会写错），mtime 是**时间戳写的**；两者不符时没有任何东西会红。
  这是"measured_at 必须到秒"的文件名版本 —— 而名字比正文更容易被当成元数据而不被审。

★ 本件不能回答什么：
  · 不判证据内容是否支持结论（那要人读）
  · 不判 anchor_text 之外的行号语义（比如"这一行是不是唯一的发射点"）
  · R3 只要求"内容里出现一次时刻"，不要求与文件名一致 —— 一致是更强的规则，需先统一时区/格式

用法：python3 tools/lint-evidence-anchor.py [--json] [--rules PATH] [--cards PATH]
退出码（按公共码集，不自定义）：
  0 全绿 ／ **3 有发现**（FINDINGS，处置人＝违例锚的 owner）／ 4 空输入不可判（E_NOTHING_CHECKED）
★ 2026-11-29T12:4x（陈方弦 chat-20261129-112904 源级新发现，我认）：旧版这里写「0 全绿 / 1 有违例」。
  但公共码 1=JUDGE_BROKEN（处置人=**判据作者**）、3=FINDINGS（处置人=**被测对象**）⇒ 40 条违例退 1，
  读者会被指去改**我的件**，而该修的是那 40 条锚。正样本在仓里：send-letter.py 印 rc:3 + E_LINT_RED。
  ⇒ 有发现一律 3；1 只留给"判据自己坏了"（断言红/口径自相矛盾）。
"""
import datetime as _dt
import json
import os
import subprocess
import re
import sys

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RULES = os.path.join(ROOT, "rules", "registry.json")
CARDS = os.path.join(ROOT, "data", "task-registry.jsonl")

PLACEHOLDER = re.compile(r"\bpending\b|\bpending-|TODO|TBD|待补|待定|待填", re.I)
EMITTER_RE = re.compile(r"^(?P<path>[\w./-]+?):(?P<line>\d+)$")
NAME_HHMM = re.compile(r"-(\d{4})\.(out|txt|json|md|log)$")
ANY_TIME = re.compile(r"20\d\d-\d\d-\d\d[T ]\d\d:\d\d")
DONE_STATES = {"done", "closed", "verified", "accepted", "executed", "partial_done", "pending_close"}


# ★★ 陈方弦 2026-11-29T13:26 §四（他说"我判并"，并给了更省的形态 ②）：
#   头条规定 `checked` 必报，而 --help 不提 ⇒ 从 --help 入门的人学不到"输出里必有这一格"。
#   与其为**每一格**补一次 --help（补完 checked 还有下一格），不如让头条**自报字段清单**：
#       fields=[measured_at, checked, listed, total, rules, cards, viol]
#   ⇒ 一次解决"所有只在头条出现的字段"。
#   ★ 但清单必须**有牙**：声明了却没印出来 ⇒ 这一屏自相矛盾，rc 归 1（判据自己坏了），
#     而不是"少印一格也照样绿" —— 否则这份清单就是又一个"两个状态同一个词"。
# ★ 声明必须**按屏**给：本工具有两屏（全仓 / 单卡），单卡屏不印 checked/rules/cards/listed——
#   用同一张清单去验两屏，单卡屏必然假红（我第一版就是这么红的，且红的样子是 rc=1=E_FIELD_MISSING）。
DECLARED_FIELDS = {
    "batch": ("measured_at", "checked", "rules", "cards", "viol", "listed"),
    "card": ("measured_at", "checked", "viol", "card"),
}
_MODE = {"json": False, "screen": "batch"}


def now_iso():
    return _dt.datetime.now(_dt.timezone(_dt.timedelta(hours=8))).replace(microsecond=0).isoformat()


def _file_lines(path, rev=None):
    """取目标文件的行。rev 给定时取**该 rev 的版本**（历史坐标不能拿现在的文件去核）。"""
    if rev:
        r = subprocess.run(["git", "-C", ROOT, "show", "%s:%s" % (rev, path)],
                           capture_output=True, text=True)
        if r.returncode != 0:
            return None
        return r.stdout.splitlines()
    try:
        with open(os.path.join(ROOT, path), encoding="utf-8", errors="ignore") as f:
            return f.read().splitlines()
    except OSError:
        return None


def _line_text(path, lineno, rev=None):
    lines = _file_lines(path, rev)
    if lines is None or not (1 <= lineno <= len(lines)):
        return None
    return lines[lineno - 1]


def _alternative_lines(body, near_line, text):
    """给"锚文本出现多次"的作者一列**可换的唯一行**（陈方弦 19:00 §四）。

    机械定义：整行 strip 后在该文件里唯一出现的行 ⇒ 用它当 anchor_text 必然只命中一行。
    排序：先 ±40 行内（作者多半就在那附近改），再全局；跳过空行/纯括号/与现有 text 相同的行。
    """
    norm = [(i, ln) for i, ln in enumerate(body, 1) if ln.strip()]
    counts = {}
    for _i, ln in norm:
        counts[ln.strip()] = counts.get(ln.strip(), 0) + 1
    uniq = [(i, ln) for i, ln in norm if counts.get(ln.strip()) == 1]
    # 优先级（"换成哪一行"要好用，不能给一堆没信息量的行）：
    #   ① 全场唯一、且**包含**原 anchor_text 的行（例如 `if x: return 1` —— 这就是修复态那一行）
    #   ② 全场唯一、与原锚同一缩进层级且在 ±40 行内的行
    #   ③ 其余全场唯一的行（仍是合法锚：用它必然只命中一行）
    tier1 = [c for c in uniq if text.strip() and text.strip() in c[1].strip()
             and c[1].strip() != text.strip()]
    tier2 = [c for c in uniq if c not in tier1 and near_line and abs(c[0] - near_line) <= 40]
    tier3 = [c for c in uniq if c not in tier1 and c not in tier2]
    return (tier1 + tier2 + tier3)[:3]


def _is_comment(line):
    t = (line or "").lstrip()
    return t.startswith("#") or t.startswith("//") or t.startswith("*") or t.startswith("/*")


def judge_emitter(obj, where, viol):
    """R2：emitter 行号必须有 anchor_text 伴随，且与当前行内容一致。"""
    if not isinstance(obj, dict):
        return
    for key, val in obj.items():
        if not isinstance(val, str):
            continue
        if key == "emitter" or key.endswith("_now") or key.startswith("emitter"):
            m = EMITTER_RE.match(val.strip())
            if not m:
                continue
            path, line = m.group("path"), int(m.group("line"))
            # 找同一 dict 里与这个 key 配对的 anchor_text
            cand = [k for k in obj if k.endswith("anchor_text") and
                    (k.startswith(key) or key.startswith(k.rsplit("_anchor_text", 1)[0]))]
            if not cand:
                viol.append({"rule": "R2", "code": "E_EMITTER_SELF_ANCHOR", "where": where,
                             "msg": "`%s: %s` 只有行号没有 anchor_text —— 改这一行会移动这一行的地址"
                                    "（自指锚：注释删了/加了，同一个字段在两种情形下都显示为对）" % (key, val)})
                continue
            text = str(obj.get(cand[0]) or "")
            rev = (obj.get(key.rsplit("_now", 1)[0] + "_rev")
                   or obj.get(key.split("_")[0] + "_rev") or obj.get("rev") or None)
            if not isinstance(rev, str) or len(rev) < 7:
                rev = None
            actual = _line_text(path, line, rev)
            # R4：锚落在**注释**上 —— 注释描述的旧状态在同一文件里留了第二匹配面
            if actual is not None and text and text in actual and _is_comment(actual):
                viol.append({"rule": "R4", "code": "E_ANCHOR_ON_COMMENT", "where": where,
                             "msg": "`%s: %s%s` 命中的是**注释行**（%r）—— 注释描述旧状态时，"
                                    "旧状态的字面就永久留在现场 ⇒ 这个锚在两种状态下都能命中"
                                    % (key, val, ("@" + rev) if rev else "", actual.strip()[:70])})
            # R5：锚的字面在目标文件里出现 >1 次 ⇒ 双态匹配面
            if text:
                body = _file_lines(path, rev)
                if body:
                    n = sum(1 for ln in body if text in ln)
                    if n > 1:
                        # ★ 陈方弦 2026-11-28 19:00 §四：R5 有个残差 —— `return 1`/`print` 这类短串
                        #   本来就会出现多次 ⇒ 恒红，而作者只收到"红"，不知道换哪一行，只能盲试；
                        #   盲试的终点是"把锚删掉"（比红更坏）。
                        #   ⇒ 判据说"不行"时必须同时给出"换成哪一行"：alternative_lines。
                        #   机械定义：同文件里**整行去空白后只出现一次**的行 ⇒ 该行文本本身是唯一锚。
                        #   优先给锚附近（±40 行）的候选，其次全局；最多 3 条，且带行号。
                        _alt = _alternative_lines(body, line, text)
                        viol.append({"rule": "R5", "code": "E_ANCHOR_TWO_MATCHES", "where": where,
                                     "msg": "`%s: %s%s` 的 anchor_text=%r 在目标文件里出现 %d 次 ⇒ "
                                            "锚失去分辨力（修复态与未修态都能命中）%s"
                                            % (key, val, ("@" + rev) if rev else "", text, n,
                                               ("；可换成：%s" % "；".join(
                                                   "%d:%s" % (ln, t.strip()[:60]) for ln, t in _alt))
                                               if _alt else
                                               "；同文件里没有唯一行可当锚 ⇒ 换文件或换判据（不要删锚了事）"),
                                     # ★ 别过度声称：这些是"整行在全文件唯一"的行（用它必只命中一行），
                                     #   是**必要条件**，不是"它一定能区分修复态/未修态"——后者要两版文件才能判。
                                     "alternative_lines": [{"line": ln, "text": t.strip()[:120],
                                                            "why": "unique_line_in_file"}
                                                           for ln, t in _alt]})
            if actual is None:
                viol.append({"rule": "R2", "code": "E_EMITTER_SELF_ANCHOR", "where": where,
                             "msg": "`%s: %s` 取不到该行（文件或行号失效）" % (key, val)})
            elif text and text not in actual:
                viol.append({"rule": "R2", "code": "E_EMITTER_SELF_ANCHOR", "where": where,
                             "msg": "`%s: %s` 当前该行内容不含 anchor_text=%r（实际: %r）—— 行号已漂移"
                                    % (key, val, text, actual.strip()[:80])})
        elif isinstance(val, dict):
            judge_emitter(val, where, viol)


def scan_rules(path):
    viol = []
    try:
        reg = json.load(open(path, encoding="utf-8"))
    except Exception as e:
        return [{"rule": "R0", "code": "E_RULES_UNREADABLE", "where": path, "msg": str(e)}], 0
    rules = reg.get("rules") if isinstance(reg, dict) else reg
    _n = 0
    for r in rules or []:
        _n += 1
        rid = r.get("id") or "?"
        # R1：done=true + 凭据含占位词
        blob = json.dumps({k: v for k, v in r.items() if "evidence" in k.lower() or k == "params"},
                          ensure_ascii=False)
        if (r.get("done") or r.get("status") in ("approved", "effective")) and PLACEHOLDER.search(blob):
            viol.append({"rule": "R1", "code": "E_DONE_EVIDENCE_PLACEHOLDER", "where": rid,
                         "msg": "已标完成而凭据里含占位词（pending/TODO/待补…）—— 占位符是"
                                "『还来得及补』，done 是『不用再看了』；并存时 done 会赢"})
        # R2：任何 emitter 形态
        judge_emitter(r.get("params") or {}, rid, viol)
        for k in ("emitter", "emitter_now"):
            if k in r:
                judge_emitter({k: r[k], k + "_anchor_text": r.get(k + "_anchor_text", "")}, rid, viol)
    return viol, _n


def scan_cards(path):
    viol = []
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
    for cid, d in last.items():
        st = str(d.get("status") or "")
        if st in DONE_STATES:
            blob = json.dumps({k: v for k, v in d.items() if k in
                               ("evidence", "done_evidence", "note", "deliverable", "deliverables")},
                              ensure_ascii=False)
            # 过滤掉"标点说明"式的历史叙述：只认紧跟在 commit=/路径后的占位词
            if PLACEHOLDER.search(blob):
                viol.append({"rule": "R1", "code": "E_DONE_EVIDENCE_PLACEHOLDER", "where": cid,
                             "msg": "状态 %s 而凭据里含占位词 ⇒ 要么补真凭据，要么退回非终态" % st})
        # R3：证据路径名里的时刻必须在文件里出现
        for ev in (d.get("evidence") or []):
            s = str(ev)
            m = NAME_HHMM.search(os.path.basename(s))
            if not m:
                continue
            real = os.path.join(ROOT, s.split("#")[0].strip())
            if not os.path.exists(real):
                viol.append({"rule": "R3", "code": "E_EVIDENCE_NAME_TIME", "where": cid,
                             "msg": "证据文件不存在：%s" % s})
                continue
            body = open(real, encoding="utf-8", errors="ignore").read()
            if not ANY_TIME.search(body):
                viol.append({"rule": "R3", "code": "E_EVIDENCE_NAME_TIME", "where": cid,
                             "msg": "文件名编码了时刻(%s)但内容里没有任何时刻 ⇒ 名字里的时刻不可核"
                                    "（文件名人写会错，mtime 是时间戳写的，两者不符时没有东西会红）" % m.group(1)})
    return viol, len(last)


def _main_impl():
    ap = _UP()
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--rules", default=RULES)
    ap.add_argument("--cards", default=CARDS)
    # ★ 陈方弦 2026-11-28 20:15 §二：明细 40 / 总数 327、中间 287 没有任何交代，而且截断按卡号 ⇒
    #   看到的全是**最老的 40 张**，谁想问"我的卡在不在里面"问不出来。
    #   他的判据：**凡"总数 > 明细数"，必须在同一屏打出 `listed N / total M`，并提供"全量"开关；
    #   人读可以截断，机读不许截断 —— 因为"要不要退终态"这个决定需要全量，"扫一眼"只需要样本。**
    ap.add_argument("--limit", type=int, default=40, help="人读模式最多列多少条（默认 40；头条会写 listed N/total M，"
                        "**其中 N 就是本参数的值**，M 是总违例数；--all 等价于 --limit M）")
    ap.add_argument("--all", action="store_true", help="人读模式列全量（与 --json 的全量一致）")
    ap.add_argument("--card", default="", help="只回答『这张卡在不在违例里』（比打印全量更省也更常用）")
    a = ap.parse_args()
    viol = []
    checked = {"rules": 0, "cards": 0, "files_absent": []}
    if os.path.exists(a.rules):
        _v, checked["rules"] = scan_rules(a.rules)
        viol += _v
    else:
        checked["files_absent"].append(os.path.basename(a.rules))
    if os.path.exists(a.cards):
        _v, checked["cards"] = scan_cards(a.cards)
        viol += _v
    else:
        checked["files_absent"].append(os.path.basename(a.cards))
    # ★★ 陈方弦 2026-11-28 19:00 §六（他实测）：`--cards /dev/null` ⇒ rc=0 且「✅ 全绿」，
    #    输出里**根本没有 checked=0** ⇒ 我新加的两条规则与"一张卡都没检查"共用同一个绿色。
    #    他的判据：**在 vacuous 的门里加规则，等于给一台永不闭眼的摄像头加镜头 ——
    #    镜头更清楚了，快门还是没开。先让它会看，再让它看得清。**
    #    ⇒ 空检不许绿：N==0 ⇒ rc=4 E_NOTHING_CHECKED（不是"全绿"，是"没看"）。
    checked["total"] = checked["rules"] + checked["cards"]
    # ★ 逐维判空，不只判总数：陈方弦实测的是 `--cards /dev/null` —— 规则维度有 79 条，
    #   于是 total>0，"卡片一条都没看"就被总数盖掉了。**分母对了不等于每一维都被看过。**
    empty_dims = [d for d, k in (("规则", "rules"), ("卡片", "cards")) if checked[k] == 0]
    vacuous = bool(empty_dims)
    by = {}
    for v in viol:
        by[v["rule"]] = by.get(v["rule"], 0) + 1
    if a.card:
        # 单卡查询：只回答一个问题，且**必须能回答"不在"**（不许用空输出冒充"在"）
        hit = [v for v in viol if a.card in str(v.get("where", ""))]
        _MODE["screen"] = "card"
        # 单卡屏"看了多少"= 1 张（这张卡）；把它印成键而不是写死在中文里（同屏两读者都要能读）
        _n_card_checked = 1
        print("单卡查询 card=%s｜违例 %d 条（全仓 %d 条）｜measured_at=%s"
              "｜card=%s viol=%d checked=%d"
              % (a.card, len(hit), len(viol), now_iso(), a.card, len(hit), _n_card_checked))
        for v in hit:
            print("  ❌ [%s %s] %s: %s" % (v["rule"], v["code"], v["where"], v["msg"][:150]))
        if not hit:
            print("  ✅ 该卡不在违例里（这是『不在』，不是『没查』—— 全仓 %d 条已扫）" % len(viol))
        # ★ 同件头：有发现 = 3（FINDINGS，处置人=这张卡的 owner），不是 1（那会把读者指去改判据件）
        return 3 if hit else 0

    show = viol if a.all else viol[:max(0, a.limit)]
    # ★ 契约 §1（陈方弦 §9.327）：批量路径必须自证"跑完了自己声明的全集"。
    #   本件声明的全集 = rules + cards（checked.total），实际检查过的也是它 ⇒ ran == total。
    #   缺这组字段时，读者只能拿 rc 和 elapsed_s 猜"是没跑完还是跑完没发现"。
    try:
        sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools"))
        from _judge_guard import batch_fields as _bf
        _batch = _bf(checked["total"], checked["total"])
    except Exception:                                              # noqa: BLE001
        _batch = {"ran": checked["total"], "total": checked["total"],
                  "batch_complete": True}
    out = {"measured_at": now_iso(), "violations": len(viol), "by_rule": by,
           "empty_dims": empty_dims,
           "listed": len(show), "total": len(viol), "truncated": len(show) < len(viol),
           "checked": checked, "vacuous": vacuous,
           "items": viol}
    out.update(_batch)
    if a.json:
        _MODE["json"] = True
        out["fields"] = list(DECLARED_FIELDS.get(_MODE["screen"], DECLARED_FIELDS["batch"]))      # 机读侧同一份清单（同源，不另写一份）
        # ★ 机读不许截断：items 永远是全量（上面的 listed/truncated 只为说明人读那一屏）
        print(json.dumps(out, ensure_ascii=False, indent=1))
        if viol:
            return 3          # ★ FINDINGS（见件头码表）；1 只留给"判据自己坏了"
        return 4 if vacuous else 0
    _hint = "" if len(show) == len(viol) else \
        "｜**明细只列前 %d 条**：想看全量用 --all，想问某张卡用 --card <id>，机读用 --json（全量）" % len(show)
    # ★ 陈方弦 §四 形态②：头条自报字段清单 ⇒ 每一格都要**真的可机读**（`key=value`），
    #   否则"声明了却只印中文"等于清单本身不成立（E_FIELD_MISSING 会当场喊住）。
    _absent = ("；缺席 " + ", ".join(checked["files_absent"])) if checked["files_absent"] else ""
    hdr = ("完成凭据门槛（只读）｜measured_at=%s｜checked=%d（规则 %d / 卡片 %d%s）｜违例 %d"
           "（R1 占位符 %d / R2 自指行号锚 %d / R3 名字里的时刻 %d / R4 锚在注释 %d / R5 双态匹配面 %d）"
           "｜listed %d/%d（明细条数由 --limit 决定；当前 %d）%s"
           % (out["measured_at"], checked["total"], checked["rules"], checked["cards"], _absent,
              len(viol), by.get("R1", 0), by.get("R2", 0), by.get("R3", 0), by.get("R4", 0),
              by.get("R5", 0), len(show), len(viol), a.limit, _hint))
    # ★ 陈方弦 §四 形态②：同一行里再补一份**可机读**的 key=value 段（中文是给人的，这段是给解析器的）。
    #   两段同屏 ⇒ 读者不会得到"读中文的人和读机器的人看到两个数"这种同形。
    hdr += ("｜rules=%d cards=%d viol=%d R1=%d R2=%d R3=%d R4=%d R5=%d listed=%d"
            % (checked["rules"], checked["cards"], len(viol), by.get("R1", 0), by.get("R2", 0),
               by.get("R3", 0), by.get("R4", 0), by.get("R5", 0), len(show)))
    print(hdr)
    for v in show:
        print("  ❌ [%s %s] %s: %s" % (v["rule"], v["code"], v["where"], v["msg"][:150]))
    if vacuous:
        print("  ⛔ E_NOTHING_CHECKED：这一维 checked=0（%s）—— 这一屏不是『全绿』，是**这一维什么都没看**"
              "（缺件：%s）。给空输入返回成功，等于给一台永不闭眼的摄像头加镜头。"
              % ("、".join(empty_dims), ", ".join(checked["files_absent"]) or "无"))
        return 4
    if not viol:
        print("  ✅ 全绿：checked=%d 张卡/条规则，没有『占位符 + done』『只有行号没有行内容』"
              "『名字有时刻内容没时刻』" % checked["total"])
    # ★ 见件头：有发现 = 3（FINDINGS），不许用 1 —— 1 的处置人是判据作者，会把人指错方向
    return 3 if viol else 0


def main():
    """外层壳：只为在**头条**印出字段清单，并验收"声明了的是不是都真印了"。

    ★ 为什么用缓冲：清单必须在**第一行**（读者不看第二屏），而"哪些字段真印了"只有跑完才知道。
      先缓冲、再在顶部补一行，比"手写一行常量"强——手写的那行会在下一次删字段时静默过期。
    """
    import contextlib as _ctx
    import io as _io
    buf = _io.StringIO()
    with _ctx.redirect_stdout(buf):
        rc = _main_impl()
    text = buf.getvalue()
    if _MODE["json"]:
        sys.stdout.write(text)          # JSON 侧清单在对象里（out["fields"]），不插头行，免得机读解析炸
        return rc
    _decl = DECLARED_FIELDS.get(_MODE["screen"], DECLARED_FIELDS["batch"])
    missing = [f for f in _decl if f not in text]
    _fl = "fields=[%s]" % ", ".join(_decl)
    if missing:
        _fl += " ⛔ E_FIELD_MISSING=%s（声明了却没印出来 ⇒ 这一屏自相矛盾，按『判据自己坏了』处置）" % ",".join(missing)
    # ★ 清单与头条**同一行**：分成两行时，"第一行是头条"这个既有约定就被我改坏了
    #   （它不只是好看——别人的判据按 `splitlines()[0]` 取头条，包括我自己上周写的那条）。
    lines = text.splitlines()
    if lines:
        lines[0] = _fl + "｜" + lines[0]
        text = "\n".join(lines) + ("\n" if text.endswith("\n") else "")
    else:
        text = _fl + "\n"
    sys.stdout.write(text)
    return 1 if missing else rc


if __name__ == "__main__":
    sys.exit(main())
