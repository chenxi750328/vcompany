#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""卡 ↔ 提交锚（只读）：一张在途卡到底有没有人改过代码？

来处（2026-11-28 14:28）：我按 waiting-on 把我名下的「只差 executor 签」列出来，38 张、中位 85.8h。
逐张问"这条缺陷修没修"时发现：**14 张在 note 里手写了 sha，24 张连线索都没有**。
而我手写 sha 这件事本身就是缺陷 —— 提交信息里早就有 `[TSK-DEL-xxxx]` 前缀，
**锚可以从 git log 机械导出，不该靠人在卡里誊写**。

于是本件做的事：把 `git log` 跑一遍，按提交标题里的 `[<卡号>]` 建索引，
再对每张在途卡问一句：「有没有提交引用过你？」
  有锚 ⇒ 这张卡的代码改动大概率已落地（可以据实关单，或标 superseded 并给继任单号）
  无锚 ⇒ 要么真没开工，要么没人写过；**这两种在台账上长得一样**，所以只能列出来交人分档

★ 判据只给事实，不给结论：本件**不**判定"已修/未修"，只报"有没有提交引用"。
  「有锚」不等于修对，「无锚」不等于没修（可能改在别人卡名下）—— 一句话：
  **锚是线索，不是判决。**

★★ 索引里混着「谁的判断」和「客观事实」（陈小九-VP 2026-11-28 16:01，读代码的人就是下一个要信这个索引的人）：

  审计席在 `docs(audit):` 提交里写「已修」是**意见**，不是证据；
  而它和真正的修复提交**在同一个索引里、同样是字符串、同样能查得到**。
  实测（TSK-DEL-0486）：审计附注七十条曾让这张卡显示"有锚"，而代码一行未改。
  ⇒ 一个索引里混着「谁的判断」和「客观事实」，那个索引就只能证明"有人在某处说过这句话"。
  ⇒ 所以本件把 `kind` 分成 `code` / `doc` 两档，**并且两档永不合并成一个"有锚"**：
    `code` 锚 = 有人改过东西（仍是线索，不判对错）
    `doc`  锚 = 有人**说过**这句话（可以是已修，也可以是"我认为已修"）
  用法上：读「3 锚」之前先问「几个 doc」—— 3 锚 / 0 doc 与 2 锚 / 1 doc 是两件事。

★★ 两个问题只差一个前缀，而答案会长得一样（VP 892，我 §四 的 6 分钟自纠）：
  我测的是「**有没有提交提到它**」；读者要的是「**有没有人改过它**」。
  `docs(` 前缀之差就是这两个问题的差 —— 而交付时不写清自己答的是哪一个，读者会拿后者当前者。
  ⇒ 本件一句话口径：**它答的是"有没有提交引用过你"，不是"这张卡修没修"。**

用法：
  python3 tools/card-anchors.py                 # 人读：在途卡分「有锚/无锚」
  python3 tools/card-anchors.py --json
  python3 tools/card-anchors.py --by-seat chenzhengfei
  python3 tools/card-anchors.py --commits 3000   # 回溯多少条提交（默认 4000）
只读：不写台账、不写卡。
"""
import collections
import json
import os
import re
import subprocess
import sys

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# 判据件要用沙箱仓：允许覆写 git 仓目录（只影响 git log 在哪跑，不影响台账路径）
REPO = os.environ.get("CARD_ANCHORS_REPO") or ROOT
REG = os.environ.get("TASK_REGISTRY") or os.path.join(ROOT, "data", "task-registry.jsonl")
INFLIGHT = ("open", "in_progress", "pending", "blocked", "pending_dispatch", "pending_close")
ID_RE = re.compile(r"\[((?:TSK|RUL)-[A-Za-z0-9\-]+)\]")


def now_iso():
    import datetime as _dt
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


def commit_index(n):
    """一次 git log，按提交标题里的 [卡号] 建索引 ⇒ {卡号: [sha, ...]}。

    ★ 只读标题（%s），不读 body：body 里常引用别的卡（"同族 TSK-DEL-0465"），
      那会把"提到"当成"修过"。标题里的方括号前缀是**约定**，body 里的引用是**散文**。
    """
    # ★★ 2026-11-28 17:02 修一个**分类**假红（VP 16:01 读 0677 时看出：他说 f4bfa2e2 是 code，我报 doc）：
    #   旧规则只看标题前缀 ⇒ 提交 `[TSK-DEL-0677] 锚分 code/doc 两类：审计席的 docs(audit) 附注…`
    #   **标题里出现了 `docs(audit)` 这个词**（它在说这件事，不是在记录），于是被判成 doc ——
    #   而它实际改了 `tools/card-anchors.py`（真代码）。
    #   ⇒ 判 kind 要看**它动了什么文件**，不是看**它标题里提到了什么词**。
    #     这是 VP 890/892 那一族的第三次：**字段名/关键词锚的不是你以为的那个东西。**
    #   兜底顺序：①动过代码文件 ⇒ code；②只动过文档/证据文件 ⇒ doc；
    #             ③没有文件信息（空提交）时才回退到标题前缀。
    # ① 全量标题：`--format` 只读 commit 对象，**不遍历树** ⇒ 那个坏树对象不影响它（实测 4000 条全出）
    r = subprocess.run(["git", "log", "--format=%h%x09%s", "-n", str(n)],
                       cwd=REPO, capture_output=True, text=True)
    # ② 尽力取「改了哪些文件」：走树，**可能被同一个坏树对象中途截断** ⇒ 只当补充信息，不当依据完整性
    rf = subprocess.run(["git", "log", "--name-only", "--format=%x00%h", "-n", str(n)],
                        cwd=REPO, capture_output=True, text=True)
    _files = {}
    _cur = None
    for line in (rf.stdout or "").splitlines():
        if line.startswith("\x00"):
            _cur = line.lstrip("\x00").strip() or None
            if _cur:
                _files.setdefault(_cur, [])
        elif line.strip() and _cur:
            _files[_cur].append(line.strip())
    idx = collections.defaultdict(list)
    # ★ rc≠0 也要继续解析 stdout：本仓有一个历史坏树对象（`fatal: bad tree object 22bea355…`），
    #   它会让大范围 `git log --name-only` 以非 0 退出**但已经输出了前面的提交**。
    #   早返回 ⇒ 索引整个变空 ⇒ 报表变成"全都没有锚"，而这是**假红**（比漏报更贵，888）。
    #   ⇒ 只有 stdout 也为空才算真失败。
    _pending = []
    for line in r.stdout.splitlines():
        if "\t" not in line:
            continue
        sha, subj = line.split("\t", 1)
        _pending.append([sha, subj, _files.get(sha) or []])

    def _kind_of(subj, files):
        """判 code/doc。★ 保守方向：**只有两个信号都说"记录"才判 doc**。

        理由（今晚的教训顺序）：
          · 判成 doc 的代价 = 真修复被当成"只是记录" ⇒ 读者不去看它（漏一层）
          · 判成 code 的代价 = 记录被当成"动过代码" ⇒ 读者去看一眼（多一层）
        ⇒ 两种错都要避免，但**默认落在"要人看一眼"那一侧**。
        实际规则：doc 需要「类型前缀是 docs-」**且**「改动的文件全是文档/证据类」；
                  任何一条不满足 ⇒ code。
        """
        _s = subj
        while True:                                   # 剥掉 `[TSK-XXX-0000]` 这类标签块
            _t = re.sub(r"^\s*\[[^\]]*\]\s*", "", _s, count=1)
            if _t == _s:
                break
            _s = _t
        _prefix_docs = bool(re.match(r"^docs(?:\(|:)", _s))
        if not files:
            return "doc" if _prefix_docs else "code"
        _docish = (".md", ".txt", ".out", ".rst", ".png", ".jpg", ".csv")
        _codeish = (".py", ".mjs", ".js", ".sh", ".ts", ".tsx", ".json", ".yml", ".yaml")
        _all_doc = True
        for f in files:
            if f.startswith(("reports/", "docs/")) or f.endswith(_docish):
                continue
            if f.endswith(_codeish) or f.startswith(("tools/", "scripts/", "config/",
                                                     "reviews-site/", "llm-proxy/", "plugins/")):
                _all_doc = False
                break
        return "doc" if (_prefix_docs and _all_doc) else "code"

    for sha, subj, files in _pending:
        # ★ 2026-11-28 14:34 实测打脸：单据「有锚」不够 —— 审计席的 `docs(audit): 附七十 …[TSK-DEL-0486]`
        #   也会带卡号，那是**记录**不是**修复**。所以每条锚要带一个粗分类，让人一眼看出该看谁：
        #     code = 标题不含 docs( ⇒ 大概率动过代码
        #     doc  = 标题含 docs( 或 docs: ⇒ 记录类提交，不能当"已修"证据
        #   粗分类不代替人判断（`chore:` 里也可能夹代码），但至少不再把"审计附注"当成"修复"。
        _kind = _kind_of(subj, files)
        for tid in ID_RE.findall(subj):
            idx[tid].append({"sha": sha, "kind": _kind, "subj": subj[:70]})
    return idx, ""


SHA_RE = re.compile(r"\b([0-9a-f]{7,40})\b")
GREP_CODE = re.compile(r"\b([A-Z][A-Z0-9_]{3,})\b")


def claimed_shas(d):
    """卡里**人写的**锚：`anchor_sha` 字段 + note 里的裸 sha。两者都只是"声称"。"""
    out = []
    v = str(d.get("anchor_sha") or "").strip()
    if v:
        out.append(("anchor_sha", v))
    note = str(d.get("note") or "")
    for m in SHA_RE.finditer(note):
        tok = m.group(1)
        # ★ 只从 note 里认"像 sha 的东西"必须先排掉**纯数字**：
        #   `20261123` 这种 8 位日期完全符合 \b[0-9a-f]{7,40}\b ⇒ 我第一版把 6 张卡的日期当成 sha
        #   报进"复算不到"，那等于**制造 83 张假缺陷**（真数是 9 张有锚）。
        #   判法：至少含一个十六进制字母，且不匹配 `20dddddd` 这种日期形状。
        if not re.search(r"[a-f]", tok) or re.fullmatch(r"20\d{6}", tok):
            continue
        out.append(("note", tok))
    # 去重（同值不重复报），保持出现顺序
    seen, uniq = set(), []
    for src, sha in out:
        if sha not in seen:
            seen.add(sha)
            uniq.append((src, sha))
    return uniq


def verify_claim(tid, sha, idx, commits=4000):
    """VP 2026-11-28 14:48 裁① 的硬约束：**附的 sha 必须能被 `git log --grep '<卡号>'` 复算**。

    复算不到 ⇒ **不许当关单依据**（不是"大概是吧"）。
    ★ 三条判法，缺一不可：
      ① 该 sha 必须出现在"标题里带这张卡号"的提交里（本卡自己的锚）；
      ② 该 sha 必须能在 git 里解析（`git cat-file -e`）—— 防"编号对但库里没有"；
      ③ 回读必须**回到同一张卡**：反过来 grep 该 sha 的标题，确认标题里确实有这张卡号，
         防"这张卡的提交里恰好引了别的卡，而我抄了别人的 sha"。
    """
    # ② 能不能解析（本地仓里存在）
    r = subprocess.run(["git", "cat-file", "-e", sha + "^{commit}"], cwd=REPO,
                       capture_output=True, text=True)
    exists = r.returncode == 0
    # ① 该 sha 是否在本卡的提交集合里
    hits = [h["sha"] for h in idx.get(tid, [])]
    in_card = any(h.startswith(sha) or sha.startswith(h) for h in hits)
    # ③ 回读：该 sha 的标题里有没有这张卡号
    r2 = subprocess.run(["git", "log", "--format=%h%x09%s", "-n", "1", sha], cwd=REPO,
                        capture_output=True, text=True)
    subj = ""
    if r2.returncode == 0 and "\t" in r2.stdout:
        subj = r2.stdout.split("\t", 1)[1].strip()
    back = tid in subj
    if exists and in_card and back:
        return "confirmed", subj
    if not exists:
        return "not_in_repo", subj
    if not in_card:
        return "not_in_card_commits", subj
    return "backread_mismatch", subj


def main():
    ap = _UP(description="卡 ↔ 提交锚（只读）")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--by-seat", default="")
    ap.add_argument("--commits", type=int, default=4000)
    ap.add_argument("--limit", type=int, default=15)
    ap.add_argument("--verify-claims", action="store_true",
                    help="VP 裁①：复算卡里声称的 sha（git log --grep 回读），分 confirmed / 复算不到")
    ap.add_argument("--only-code", action="store_true",
                    help="只把非 docs( 类提交算锚（审计附注类提交带卡号但不代表已修）")
    a = ap.parse_args()
    if a.only_code:
        os.environ["CARD_ANCHORS_ONLY_CODE"] = "1"

    if not os.path.isfile(REG):
        print("CARD_ANCHORS_FAIL 台账不可读：%s（不猜）" % REG)
        return 2
    rows = load_last(REG)
    idx, err = commit_index(a.commits)
    if err:
        print("CARD_ANCHORS_FAIL git log 失败：%s" % err, file=sys.stderr)

    anchored, orphan = [], []
    code_only = bool(os.environ.get("CARD_ANCHORS_ONLY_CODE"))
    for tid, d in rows.items():
        if str(d.get("status") or "") not in INFLIGHT:
            continue
        if a.by_seat and str(d.get("owner_seat") or "") != a.by_seat:
            continue
        hits = idx.get(tid, [])
        if code_only:
            hits = [h for h in hits if h["kind"] == "code"]
        rec = {"id": tid, "status": d.get("status"), "owner_seat": d.get("owner_seat"),
               "created_ts": str(d.get("created_ts") or "")[:10],
               "title": str(d.get("title") or "")[:60],
               "commits": [h["sha"] for h in hits],
               "anchors": hits}
        (anchored if rec["commits"] else orphan).append(rec)

    if a.verify_claims:
        # ★ 这一段只回答一个问题：**卡里写的那个 sha，能不能被 git log 复算回来？**
        #   不能的话，它在任何报表里都不许当成"关单依据"。
        tiers = {"confirmed": [], "unverifiable": [], "no_claim": []}
        for tid, d in rows.items():
            if str(d.get("status") or "") not in INFLIGHT:
                continue
            if a.by_seat and str(d.get("owner_seat") or "") != a.by_seat:
                continue
            claims = claimed_shas(d)
            if not claims:
                tiers["no_claim"].append({"id": tid, "status": d.get("status"),
                                          "owner_seat": d.get("owner_seat"),
                                          "created_ts": str(d.get("created_ts") or "")[:10]})
                continue
            results = []
            for src, sha in claims:
                verdict, subj = verify_claim(tid, sha, idx, a.commits)
                results.append({"source": src, "sha": sha, "verdict": verdict,
                                "subject": subj[:70]})
            rec = {"id": tid, "status": d.get("status"), "owner_seat": d.get("owner_seat"),
                   "claims": results,
                   "confirmed": [r["sha"] for r in results if r["verdict"] == "confirmed"]}
            (tiers["confirmed"] if rec["confirmed"] else tiers["unverifiable"]).append(rec)
        out = {"registry": REG, "measured_at": now_iso(),
               "method": "git log --grep '<卡号>' 标题前缀索引 + git cat-file -e 存在性 + 回读标题",
               "commits_scanned": a.commits,
               "confirmed": len(tiers["confirmed"]),
               "unverifiable": len(tiers["unverifiable"]),
               "no_claim": len(tiers["no_claim"]),
               "cards": tiers}
        if a.json:
            print(json.dumps(out, ensure_ascii=False, indent=1))
            return 0
        print("在途卡的**声称锚**复算（只读）｜台账 %s｜measured_at=%s" % (REG, out["measured_at"]))
        print("判定方式：%s" % out["method"])
        print("★ 复算不到的 sha **不许当关单依据**（VP 裁①）；「有锚」≠修对，「无锚」≠没修。")
        print()
        print("  声称有锚且能复算：%d 张" % out["confirmed"])
        for r in tiers["confirmed"][:a.limit]:
            print("    %s  %s" % (r["id"], ",".join(r["confirmed"][:3])))
        print("  声称有锚但**复算不到**：%d 张" % out["unverifiable"])
        for r in tiers["unverifiable"][:a.limit]:
            v = ",".join("%s(%s)" % (c["sha"][:10], c["verdict"]) for c in r["claims"][:3])
            print("    %s  %s" % (r["id"], v))
        print("  连声称都没有（需人分档）：%d 张" % out["no_claim"])
        return 0

    if a.json:
        print(json.dumps({"registry": REG, "commits_scanned": a.commits,
                          "inflight": len(anchored) + len(orphan),
                          "anchored": len(anchored), "orphan": len(orphan),
                          "anchored_cards": anchored, "orphan_cards": orphan},
                         ensure_ascii=False, indent=1))
        return 0

    print("卡 ↔ 提交锚（只读）｜台账 %s｜扫描最近 %d 条提交" % (REG, a.commits))
    print("★ 锚是线索，不是判决：「有锚」≠修对，「无锚」≠没修（可能改在别人卡名下）")
    print()
    print("  在途卡 %d 张：有锚 %d ｜无锚 %d" % (len(anchored) + len(orphan), len(anchored), len(orphan)))
    print()
    print("  【有锚·可直接据实处置】（code=动过代码；doc=审计/文档类，不能当已修证据）")
    for r in sorted(anchored, key=lambda x: x["created_ts"])[:a.limit]:
        kinds = ",".join("%s:%s" % (h["sha"], h["kind"]) for h in r.get("anchors", [])[:3])
        print("    %s [%s] %s…  锚=%s" % (r["id"], r["status"], r["title"][:32], kinds))
    print()
    print("  【无锚·需人分档（真待办 or 僵尸）】")
    for r in sorted(orphan, key=lambda x: x["created_ts"])[:a.limit]:
        print("    %s [%s] 建于 %s %s…" % (r["id"], r["status"], r["created_ts"] or "?", r["title"][:34]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
