#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""AC「不得靠改判据/白名单变绿」的**路径判据**（不是意图判据）。

## 从哪来（2026-11-30T05:0x 陈方弦）
我在 TSK-DEL-0778 里写了第 ④ 条 AC：「不得靠改规则正文或改 census 白名单变绿（只许改实现面）」。
他一句话点破：**谁来判断"改的是实现面还是判据面"？** 没有机器判据，这条就退化成"请你自己诚实"——
而那正是我们两人整晚在反对的东西。

他给的形态（我照做）：
  判据 = `git diff --name-only` 的路径集合 ⊆ **实现面白名单**；
  且**白名单由 CCB 定，不由作者定**（否则作者把判据路径也加进白名单，这条 AC 就自己失效了）。

## 因此本件有三条硬规则
1. **路径判据**：范围内每个改动文件都必须落在 `impl_prefixes` 之下，否则 OUT_OF_SCOPE（rc=3）。
2. **白名单不许自我扩权**：若**本次范围内**改动了白名单文件本身 ⇒ WHITELIST_TOUCHED（rc=3）。
   ★ 这条是本件的核心：它让"作者改白名单把自己放进去"在同一范围内**必然被拦**。
3. **空跑不算绿**：范围内没有改动 ⇒ rc=22（NOT_MEASURED）。

退出码：0 全在实现面｜3 有越界/白名单被改｜22 没改动（空跑）｜64 用法错｜1 判据自身坏
"""
import argparse
import hashlib
import json
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_WL = os.path.join(ROOT, "config/ac-scope.json")
RC = {"OK": 0, "BROKEN": 1, "FINDINGS": 3, "NOT_MEASURED": 22, "USAGE": 64}


def git(repo, *args):
    r = subprocess.run(["git"] + list(args), cwd=repo, capture_output=True, text=True)
    return r.returncode, r.stdout.strip(), r.stderr.strip()


def load_wl(path):
    if not os.path.exists(path):
        return None, "白名单不存在: %s" % path
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f), None
    except Exception as e:
        return None, "白名单不是合法 JSON: %s" % e


def changed(repo, rng):
    rc, out, err = git(repo, "diff", "--name-only", rng)
    if rc != 0:
        return None, "git diff 失败（%s）: %s" % (rng, err or out)
    return [l for l in out.splitlines() if l.strip()], None


def judge(repo=ROOT, rng=None, wl_path=DEFAULT_WL):
    wl, err = load_wl(wl_path)
    if wl is None:
        return {"code": RC["BROKEN"], "why": err, "findings": [], "changed": 0}
    prefixes = [p for p in (wl.get("impl_prefixes") or []) if p]
    wl_rel = os.path.relpath(os.path.abspath(wl_path), os.path.abspath(repo))
    # 白名单自身 + 判据正文的路径，永远不算"实现面" —— 防止有人把它们写进 impl_prefixes
    guarded = [wl_rel] + [p for p in (wl.get("never_impl") or []) if p]

    if not rng:
        rng = "%s^..%s" % (wl.get("default_range_head", "HEAD"), wl.get("default_range_head", "HEAD"))
    files, err = changed(repo, rng)
    if files is None:
        return {"code": RC["BROKEN"], "why": err, "findings": [], "changed": 0}
    if not files:
        return {"code": RC["NOT_MEASURED"], "why": "范围 %s 内没有改动 ⇒ 空跑，不算绿" % rng,
                "findings": [], "changed": 0, "range": rng}

    findings = []
    for f in files:
        # ★ 判序要紧：先判「在不在实现面」，再判「在不在受保护面」。
        #   反过来的话，任何 docs/ 改动都会被打成 WHITELIST_TOUCHED（"改白名单"），
        #   而它其实只是"改了个不许改的正文" —— 两件事的处置不同，不能共用一个标签。
        if not any(f.startswith(p) for p in prefixes):
            findings.append({"path": f, "kind": "OUT_OF_SCOPE",
                             "why": "不在实现面白名单内（白名单：%s）" % ", ".join(prefixes)})
            continue
        if any(f == g or f.startswith(g.rstrip("/") + "/") for g in guarded):
            findings.append({"path": f, "kind": "WHITELIST_TOUCHED",
                             "why": "该路径虽在 impl 前缀内，但属受保护面（never_impl）⇒ 同批自我扩权，AC④ 失效"})

    wl_sha = hashlib.sha256(json.dumps(wl, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:12]
    hard = [x for x in findings if x["kind"] in ("WHITELIST_TOUCHED", "OUT_OF_SCOPE")]
    verdict = {
        "code": RC["FINDINGS"] if hard else RC["OK"],
        "range": rng, "changed": len(files), "in_scope": len(files) - len(hard),
        "bad": len(hard), "findings": findings, "whitelist_sha": wl_sha,
        "why": ("%d 个改动，%d 个越界/自我扩权" % (len(files), len(hard))) if hard
               else ("%d 个改动全部落在实现面" % len(files)),
    }
    return verdict


def main():
    ap = argparse.ArgumentParser(description="AC④ 路径判据：改动必须落在实现面白名单内，且不许同批改白名单")
    ap.add_argument("--repo", default=ROOT)
    ap.add_argument("--range", default=None, help="git 范围，如 abc123..def456；缺省读白名单 default_range_head")
    ap.add_argument("--whitelist", default=DEFAULT_WL)
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    v = judge(a.repo, a.range, a.whitelist)
    if a.json:
        print(json.dumps(v, ensure_ascii=False, indent=1))
    else:
        print("域=路径（AC④ 实现面白名单）｜坏项=%d｜通过=%d" % (v.get("bad", 0), v.get("in_scope", 0)))
        print("rc=%d（%s）｜范围 %s｜%s"
              % (v["code"], {0: "全绿", 3: "有越界", 22: "空跑未测", 64: "用法错", 1: "判据自身坏"}.get(v["code"], "?"),
                 v.get("range", "?"), v["why"]))
        for f in v["findings"]:
            print("  ❌ [%s] %s —— %s" % (f["kind"], f["path"], f["why"]))
    return v["code"]


if __name__ == "__main__":
    sys.exit(main())
