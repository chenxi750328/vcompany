#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判据：card-anchors.py 只把「提交标题里的 [卡号]」当锚，不把「正文提到」当锚。

要防的错（很便宜就会犯）：用 `git log --grep='TSK-DEL-9002'` 或扫整条 message，
于是「同族 TSK-DEL-9002」这种**散文引用**被算成"这条卡的改动已落地"⇒
把一张没人动过的卡报成有锚，下一步就是据这个"锚"去关单。

★ 判据结构（三阶）：
  ① 正例：标题写了 [TSK-DEL-9001] ⇒ 9001 有锚
  ② 反例：只在**正文**提 [TSK-DEL-9002] ⇒ 9002 必须**无锚**（这条就是"只读标题"的证明）
  ③ 变异体：把实现改成读整条 message ⇒ ② 必须变红（证明 ② 不是恒绿）
  ④ 状态过滤：done 的卡不进在途统计（否则分母虚高）
  ⑤ 严进：台账不可读 ⇒ rc=2 报 FAIL，不许当"0 张无锚"卖掉

沙箱：CARD_ANCHORS_REPO 指临时 git 仓 + TASK_REGISTRY 指临时台账。
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile

BASE = "/home/cx/dptest"
SUT = os.path.join(BASE, "tools", "card-anchors.py")
PY = sys.executable
OK = FAIL = 0


def ck(name, cond, detail=""):
    global OK, FAIL
    if cond:
        OK += 1
        print("  ✅ %s" % name)
    else:
        FAIL += 1
        print("  ❌ %s %s" % (name, str(detail)[:300]))


def git(repo, *args):
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "-C", repo] + list(args),
                          capture_output=True, text=True, timeout=120)


def card(cid, status="open", title="沙箱卡"):
    return {"id": cid, "status": status, "owner_seat": "chenzhengfei",
            "created_ts": "2026-11-25T10:00:00+08:00", "title": title, "agreements": []}


def run(reg, repo, sut=None, extra=None):
    env = dict(os.environ, TASK_REGISTRY=reg, CARD_ANCHORS_REPO=repo)
    r = subprocess.run([PY, sut or SUT, "--json"] + (extra or []),
                       capture_output=True, text=True, env=env, timeout=180)
    try:
        return r.returncode, json.loads(r.stdout or "{}"), r.stdout + r.stderr
    except Exception:
        return r.returncode, {}, r.stdout + r.stderr


def main():
    tmp = tempfile.mkdtemp(prefix="anchors-")
    print("判据 · 沙箱 %s" % tmp)
    try:
        repo = os.path.join(tmp, "repo")
        os.makedirs(repo)
        git(repo, "init", "-q")
        open(os.path.join(repo, "a.txt"), "w").write("1")
        git(repo, "add", "-A")
        git(repo, "commit", "-q", "-m", "chore: 初始")
        open(os.path.join(repo, "b.txt"), "w").write("2")
        git(repo, "add", "-A")
        git(repo, "commit", "-q", "-m", "[TSK-DEL-9001] 修了 9001 的缺陷")
        open(os.path.join(repo, "c.txt"), "w").write("3")
        git(repo, "add", "-A")
        # ★ 9002 只出现在**正文**，标题里没有
        git(repo, "commit", "-q", "-m", "chore: 顺手提一句", "-m", "同族见 [TSK-DEL-9002]，本提交没动它")

        reg = os.path.join(tmp, "reg.jsonl")
        with open(reg, "w", encoding="utf-8") as f:
            for c in [card("TSK-DEL-9001"), card("TSK-DEL-9002"), card("TSK-DEL-9003", "done")]:
                f.write(json.dumps(c, ensure_ascii=False) + "\n")

        rc, d, raw = run(reg, repo)
        anc = {x["id"] for x in d.get("anchored_cards") or []}
        orp = {x["id"] for x in d.get("orphan_cards") or []}

        print("\n[① 正例：标题写了卡号 ⇒ 有锚]")
        ck("①-1 rc=0", rc == 0, "rc=%d %s" % (rc, raw[-200:]))
        ck("①-2 TSK-DEL-9001 在「有锚」里", "TSK-DEL-9001" in anc, sorted(anc))

        print("\n[①b 分类：审计/文档类提交不算「已修证据」]")
        # 沙箱仓再加一条 docs(audit) 提交，引用 9001（它有 code 锚）与 9002（无 code 锚）
        open(os.path.join(repo, "d.txt"), "w").write("4")
        git(repo, "add", "-A")
        git(repo, "commit", "-q", "-m", "docs(audit): 附几条记录 [TSK-DEL-9002]")
        rc_b, dB, _rawB = run(reg, repo)
        ancB = {x["id"]: x for x in dB.get("anchored_cards") or []}
        kinds9002 = [h["kind"] for h in (ancB.get("TSK-DEL-9002") or {}).get("anchors", [])]
        ck("①b-1 9002 现在有锚，但分类必须是 doc（审计附注≠修复）", kinds9002 == ["doc"], kinds9002)
        ck("①b-2 9001 的锚仍标 code", all(h["kind"] == "code" for h in (ancB.get("TSK-DEL-9001") or {}).get("anchors", [])),
           (ancB.get("TSK-DEL-9001") or {}).get("anchors"))
        rc_c, dC, _rawC = run(reg, repo, extra=["--only-code"])
        ancC = {x["id"] for x in dC.get("anchored_cards") or []}
        ck("①b-3 --only-code ⇒ 9002 退回无锚（只有 docs 提交）", "TSK-DEL-9002" not in ancC, sorted(ancC))
        ck("①b-4 --only-code ⇒ 9001 仍有锚", "TSK-DEL-9001" in ancC, sorted(ancC))

        print("\n[①c 回归：**标题里出现 docs( 这个词**的代码提交，不许被判成 doc]")
        # 2026-11-28 17:02 实测（VP 16:01 读 0677 时看出来的）：f4bfa2e2 的标题是
        #   `[TSK-DEL-0677] 锚分 code/doc 两类：审计席的 docs(audit) 附注也带卡号…`
        # 它**改了 tools/card-anchors.py**，却因为标题里出现 `docs(audit)` 被判成 doc。
        # ⇒ 判 kind 要看**动了什么文件**，不是看**标题里提到了什么词**。
        #   这是 890/892 那一族的第三次：**关键词锚的不是你以为的那个东西。**
        os.makedirs(os.path.join(repo, "tools"), exist_ok=True)
        open(os.path.join(repo, "tools", "x.py"), "w").write("# code\n")
        git(repo, "add", "-A")
        # ★ 用 9004（in-flight）：9003 在夹具里是 done，工具只报**在途卡** ⇒ 用 9003 会得空集，
        #   而那空集读起来像"分类失败"，实际是"这张卡不在清单里"。**空集与失败同形，又是一次。**
        git(repo, "commit", "-q", "-m",
            "[TSK-DEL-9004] 锚分 code/doc 两类：审计席的 docs(audit) 附注也带卡号，不能当已修证据")
        with open(reg, "a", encoding="utf-8") as f:
            f.write(json.dumps(card("TSK-DEL-9004"), ensure_ascii=False) + "\n")
        rc_d, dD, _rawD = run(reg, repo)
        ancD = {x["id"]: x for x in dD.get("anchored_cards") or []}
        kinds9003 = [h["kind"] for h in (ancD.get("TSK-DEL-9004") or {}).get("anchors", [])]
        ck("①c-1 标题含 `docs(audit)` 但改了 tools/*.py ⇒ 必须判 code（关键词不是证据）",
           kinds9003 == ["code"], kinds9003)
        rc_e, dE, _rawE = run(reg, repo, extra=["--only-code"])
        ancE = {x["id"] for x in dE.get("anchored_cards") or []}
        ck("①c-2 --only-code 里必须留着 9004（它真动了代码）", "TSK-DEL-9004" in ancE, sorted(ancE))

        print("\n[② 反例：只在正文提到 ⇒ 必须无锚]")
        ck("②-1 TSK-DEL-9002 不在「有锚」里", "TSK-DEL-9002" not in anc, sorted(anc))
        ck("②-2 TSK-DEL-9002 出现在「无锚」里", "TSK-DEL-9002" in orp, sorted(orp))

        print("\n[③ 变异体：改成读整条 message ⇒ ②-1 必须变红]")
        mut = os.path.join(BASE, "tools", "_mut-anchors-tmp.py")
        src = open(SUT, encoding="utf-8").read()
        # ★ 变异用「整函数替换」而不是字符串比对：解析循环改过两次，字符串匹配很容易失效
        #   （失效时负控就打空 —— 今天已经栽过一次）。这里直接换掉 commit_index 的实现：
        #   读整条 message（%B），并把正文行也当锚。
        def _mutant(src_text):
            i = src_text.index("def commit_index(")
            j = src_text.index("def main()")
            newfn = '''def commit_index(n):
    r = subprocess.run(["git", "log", "--format=%h%x09%B", "-n", str(n)],
                       cwd=REPO, capture_output=True, text=True)
    idx = collections.defaultdict(list)
    if r.returncode != 0:
        return idx, r.stderr.strip()
    _cur = None
    for line in r.stdout.splitlines():
        if "\\t" in line:
            _cur, _rest = line.split("\\t", 1)
            for tid in ID_RE.findall(_rest):
                idx[tid].append({"sha": _cur, "kind": "code", "subj": _rest[:70]})
        elif _cur:
            for tid in ID_RE.findall(line):
                idx[tid].append({"sha": _cur, "kind": "code", "subj": line.strip()[:70]})
    return idx, ""


'''
            return src_text[:i] + newfn + src_text[j:]

        body_variant = _mutant(src)
        ck("③-0 变异体确实改了 commit_index 实现（不是空变异）", body_variant != src, "")
        open(mut, "w", encoding="utf-8").write(body_variant)
        try:
            _rc2, d2, _raw2 = run(reg, repo, sut=mut)
            anc2 = {x["id"] for x in d2.get("anchored_cards") or []}
            ck("③-1 变异体把「正文提到」算成锚 ⇒ 9002 变成有锚（证明 ② 在区分，不是恒绿）",
               "TSK-DEL-9002" in anc2, sorted(anc2))
        finally:
            if os.path.exists(mut):
                os.remove(mut)
        print("\n[④ 状态过滤：done 卡不进在途统计]")
        ck("④-1 TSK-DEL-9003（done）既不在有锚也不在无锚", "TSK-DEL-9003" not in anc and "TSK-DEL-9003" not in orp,
           (sorted(anc), sorted(orp)))
        ck("④-2 在途分母 = 2（9001+9002）", d.get("inflight") == 2, d.get("inflight"))

        print("\n[⑤ 严进：台账不可读 ⇒ rc=2]")
        rc3, _d3, raw3 = run(os.path.join(tmp, "nope.jsonl"), repo)
        ck("⑤-1 缺台账 ⇒ rc=2 且输出 CARD_ANCHORS_FAIL", rc3 == 2 and "CARD_ANCHORS_FAIL" in raw3, "rc=%d" % rc3)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    print("\n判据：✅%d ❌%d" % (OK, FAIL))
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
