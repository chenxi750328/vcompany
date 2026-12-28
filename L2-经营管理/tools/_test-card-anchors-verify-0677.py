#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判据：卡里的"声称锚"必须能被 `git log --grep '<卡号>'` 复算（VP 2026-11-28 14:48 裁① = B）。

裁①硬约束（VP 原文要点）：**附的 sha 必须能被 git log --grep '<卡号>' 复算；
复算不到的一律不许当关单依据。**

三阶：
  一阶 坏实现必红：**修复前那一版** card-anchors.py（按 sha 22ba5ea0 钉死，不是 HEAD）
                    没有 --verify-claims（这个断面当时不存在）
  二阶 修后必绿：真提交 ⇒ confirmed；编造的 sha ⇒ not_in_repo；别人的提交 ⇒ not_in_card_commits
  三阶 尺子能红：note 里只有纯数字日期 `20261123` ⇒ **不许**被当成"声称锚"
        （我第一版就把它当 sha，报出 83 张"复算不到"，真数是 9 张有锚 —— 假缺陷比漏报更贵）
  ④ 放行正例：卡里没有任何声称 ⇒ 单列 no_claim，**不判红**（无锚 ≠ 没修）
"""
import json
import os
import re
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _judge_baseline as _jb  # ★ 陈方弦 §9.61：基线必须按 sha 钉死，不许写 HEAD
import tempfile

BASE = "/home/cx/dptest"
TOOL = os.path.join(BASE, "tools", "card-anchors.py")
PY = sys.executable
OK = FAIL = 0
ENV_GIT = ["-c", "user.name=陈正飞-DEV", "-c", "user.email=dev@vcompany.local"]


def ck(name, cond, detail=""):
    global OK, FAIL
    if cond:
        OK += 1
        print("  ✅ %s" % name)
    else:
        FAIL += 1
        print("  ❌ %s %s" % (name, str(detail)[:300]))


def git(repo, *args):
    return subprocess.run(["git", "-C", repo] + ENV_GIT + list(args),
                          capture_output=True, text=True)


def make_repo(repo):
    os.makedirs(repo, exist_ok=True)
    git(repo, "init", "-q")
    for tid, msg in (("TSK-DEL-9301", "[TSK-DEL-9301] 真锚：修了某个东西"),
                     ("TSK-DEL-9302", "[TSK-DEL-9302] 另一张卡")):
        p = os.path.join(repo, "f.txt")
        with open(p, "a", encoding="utf-8") as f:
            f.write(msg + "\n")
        git(repo, "add", "-A")
        git(repo, "commit", "-q", "-m", msg)
    sha_by = {}
    out = git(repo, "log", "--format=%h%x09%s").stdout
    for line in out.splitlines():
        if "\t" in line:
            sha, subj = line.split("\t", 1)
            for m in re.findall(r"\[((?:TSK|RUL)-[A-Za-z0-9\-]+)\]", subj):
                sha_by[m] = sha
    return sha_by


def card(tid, note="", anchor_sha=None, status="open"):
    d = {"id": tid, "status": status, "owner_seat": "chenzhengfei", "note": note,
         "created_ts": "2026-11-20T00:00:00+08:00", "agreements": [], "change_history": []}
    if anchor_sha:
        d["anchor_sha"] = anchor_sha
    return d


def run(repo, reg, extra=()):
    env = dict(os.environ, TASK_REGISTRY=reg, CARD_ANCHORS_REPO=repo)
    r = subprocess.run([PY, TOOL, "--verify-claims", "--json"] + list(extra),
                       capture_output=True, text=True, env=env, timeout=180)
    try:
        return json.loads(r.stdout), r
    except Exception:
        return {}, r


def main():
    global OK, FAIL
    tmp = tempfile.mkdtemp(prefix="anchors-")
    try:
        print("[一阶 坏实现必红：修复前那一版没有 --verify-claims（基线 sha 钉死，与 HEAD 无关）]")
        # ★ 变量名叫 pre 不叫 head（同 0679：名字会被下一个读者当判据来源）
        pre = _jb.baseline_src("tools/card-anchors.py", "22ba5ea0")[0]
        _bp = _jb.assert_baseline_is_broken(pre, _jb.normal_src("tools/card-anchors.py"), "verify_claim")
        ck("①-b ★ 基线是『修前』且 ≠ 当前（§9.61 ②：防基线漂移静默通过）", not _bp, _bp)
        ck("①-0 baseline 里没有 verify_claim / --verify-claims（断面当时不存在）",
           "verify_claim" not in pre, "")

        repo = os.path.join(tmp, "repo")
        sha_by = make_repo(repo)
        real = sha_by.get("TSK-DEL-9301", "")
        ck("①-1 沙箱仓造好了真锚（夹具自检：拿得到 sha 才谈复算）", bool(real), sha_by)

        print("\n[二阶 修后必绿：真锚 confirmed / 编造 not_in_repo / 别卡的 not_in_card_commits]")
        reg = os.path.join(tmp, "reg.jsonl")
        with open(reg, "w", encoding="utf-8") as f:
            f.write(json.dumps(card("TSK-DEL-9301", note="已修，commit=%s" % real),
                               ensure_ascii=False) + "\n")
            f.write(json.dumps(card("TSK-DEL-9302", anchor_sha="deadbeef1234"),
                               ensure_ascii=False) + "\n")
            f.write(json.dumps(card("TSK-DEL-9303", anchor_sha=sha_by.get("TSK-DEL-9302", "")),
                               ensure_ascii=False) + "\n")
        d, r = run(repo, reg)
        cards = d.get("cards") or {}
        conf = {x["id"]: x for x in (cards.get("confirmed") or [])}
        unv = {x["id"]: x for x in (cards.get("unverifiable") or [])}
        ck("②-1 真锚 ⇒ confirmed（能被 git log --grep 复算）", "TSK-DEL-9301" in conf,
           list(conf))
        ck("②-2 编造的 sha ⇒ unverifiable / not_in_repo（库里没有就是没有）",
           any(c["verdict"] == "not_in_repo" for c in unv.get("TSK-DEL-9302", {}).get("claims", [])),
           unv.get("TSK-DEL-9302"))
        ck("②-3 ★ 抄了**别人卡**的 sha ⇒ not_in_card_commits（回读标题回到别卡，不算本卡依据）",
           any(c["verdict"] == "not_in_card_commits"
               for c in unv.get("TSK-DEL-9303", {}).get("claims", [])),
           unv.get("TSK-DEL-9303"))
        ck("②-4 输出带 measured_at 与判定方式（可复算，不接受『我核过了』）",
           bool(d.get("measured_at")) and "git log" in str(d.get("method") or ""),
           (d.get("measured_at"), d.get("method")))

        print("\n[三阶 尺子能红：纯数字日期不许被当成声称锚]")
        reg2 = os.path.join(tmp, "reg2.jsonl")
        with open(reg2, "w", encoding="utf-8") as f:
            f.write(json.dumps(card("TSK-DEL-9304", note="2026-11-23 建单，日期 20261123"),
                               ensure_ascii=False) + "\n")
        d2, _r2 = run(repo, reg2)
        cards2 = d2.get("cards") or {}
        ck("③-1 note 里只有 `20261123` ⇒ 归入 no_claim（**不制造假缺陷**）",
           [x["id"] for x in (cards2.get("no_claim") or [])] == ["TSK-DEL-9304"],
           {k: [x["id"] for x in (cards2.get(k) or [])] for k in ("confirmed", "unverifiable", "no_claim")})

        print("\n[④ 放行正例：没有任何声称 ⇒ 单列 no_claim，不判红]")
        ck("④-1 无声称的卡既不进 confirmed 也不进 unverifiable", d2.get("unverifiable") == 0,
           d2.get("unverifiable"))
        ck("④-2 且工具 rc=0（无锚不是错误，是事实）", _r2.returncode == 0, _r2.returncode)

        print("\n判据：✅%d ❌%d" % (OK, FAIL))
        return 0 if FAIL == 0 else 1
    finally:
        import shutil
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
