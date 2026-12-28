#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""_test-version-delivery.py — 判据：版本可交付、部署可验证（块 E）

要证的命题（总裁：「为什么没用 gstack 做部署验证和版本交付」）：
  ① `VERSION` 存在、格式合法（`step0-YYYY.MM.DD`），且与 `CHANGELOG.md` 头部版本一致；
  ② `CHANGELOG.md` **覆盖全部 STEP0 commit**（TSK-DEL-0542 的每一条 short sha 都要出现）
     —— 少一条就是"交付说明对不上代码"，评审时无从复核；
  ③ 部署验证件 `tools/wf-deploy-verify.py` 的聚合是真的：
     任一项红 ⇒ rc=1；全绿 ⇒ rc=0（用 `--fake` 注入结果，不依赖现场服务）；
  ④ 负控：把 `VERSION` 换成旧版本号 ⇒ ① 必须红（判据测的是内容，不是文件存在）。

只读：不改生产 VERSION/CHANGELOG（①用 `VERSION_FILE` 指向副本做负控）。
用法：python3 tools/_test-version-delivery.py
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PY = sys.executable
VER = os.path.join(ROOT, "VERSION")
CHG = os.path.join(ROOT, "CHANGELOG.md")
DEP = os.path.join(ROOT, "tools/wf-deploy-verify.py")
TASK = "TSK-DEL-0542"
FAILS, CELLS = [], []


def cell(name, ok, detail=""):
    CELLS.append(name)
    if not ok:
        FAILS.append(name)
    print(("%s %s" % ("✅" if ok else "❌", name)) + ("  ｜ " + detail if detail else ""))


def read(path):
    try:
        return open(path, encoding="utf-8").read()
    except OSError:
        return ""


BASE_FILE = os.path.join(ROOT, "data/release/baseline.json")


def step0_shas():
    """本期交付范围内的本单 commit = `git log <baseline>..HEAD --grep <TASK>`。

    为什么不用"全历史"：本单历史 48 条，跨多期交付；CHANGELOG 只该覆盖**本期**。
    也不许只扫最近 N 条 —— 实测会漏掉早期切片（等于覆盖面放水）。
    基线缺失 ⇒ 返回 None（判据必须红：没有基线就没法定义"本期"）。
    """
    try:
        base = json.load(open(BASE_FILE, encoding="utf-8"))["baseline_sha"]
    except (OSError, KeyError, json.JSONDecodeError):
        return None
    p = subprocess.run(["git", "log", "%s..HEAD" % base, "--grep", TASK,
                        "--pretty=%h|%s"], cwd=ROOT, capture_output=True, text=True)
    out = []
    for line in (p.stdout or "").splitlines():
        sha, _, subj = line.partition("|")
        if not sha.strip():
            continue
        # CHANGELOG 维护类提交无法在自己的正文里列出自己的 sha（先有鸡先有蛋）⇒ 明确豁免，
        # 且只豁免下面列名的几类，别的提交照样必须出现，不放水。
        # 提交脚本会给 subject 加 "[TSK-xxx] " 前缀，所以不能只用 startswith
        if "docs(changelog)" in subj:
            continue
        # VP 口径裁定（权内，2026-12-08，ag-chat 留痕）：STEP0 CHANGELOG 收产品/feat 变更；
        # docs(git) / docs(step0) / 架构席会签 属流程记录、非产品变更 ⇒ 同样豁免。
        # 仍只豁免列名类，不放水。
        if "docs(git)" in subj or "docs(step0)" in subj or "架构席会签" in subj:
            continue
        out.append(sha.strip())
    return out


def main():
    print("=" * 72)
    print("判据：版本交付 + 部署验证（块 E）")
    print("=" * 72)

    ver = read(VER).strip()
    chg = read(CHG)

    # ① VERSION 合法且与 CHANGELOG 头一致
    ok_fmt = bool(re.fullmatch(r"step0-\d{4}\.\d{2}\.\d{2}", ver or ""))
    ok_head = bool(ver) and ver in chg.split("\n## ")[0] + chg[:400]
    cell("① VERSION 合法（step0-YYYY.MM.DD）且与 CHANGELOG 头部一致",
         ok_fmt and ok_head, "VERSION=%r 格式=%s 头一致=%s" % (ver, ok_fmt, ok_head))

    # ② CHANGELOG 覆盖全部 STEP0 commit
    shas = step0_shas()
    missing = [s for s in (shas or []) if s not in chg]
    cell("② CHANGELOG 覆盖本期全部 STEP0 commit（基线缺失或少一条即红）",
         shas is not None and bool(shas) and not missing,
         "基线=%s commit=%s 条｜缺 %s" % (
             "有" if shas is not None else "缺失",
             len(shas) if shas else 0, missing[:4] or "无"))

    # ③ 部署验证聚合是真的
    def fake(payload):
        p = subprocess.run([PY, DEP, "--fake", json.dumps(payload)], capture_output=True,
                           text=True, cwd=ROOT, timeout=120)
        return p.returncode, (p.stdout or "") + (p.stderr or "")

    allred = {"temporal": True, "worker": True, "ports": True, "frontend": True}
    onered = dict(allred, worker=False)
    rc_ok, out_ok = fake(allred)
    rc_bad, out_bad = fake(onered)
    cell("③ 部署验证：全绿 rc=0、任一项红 rc=1（聚合真在判）",
         rc_ok == 0 and rc_bad == 1, "全绿 rc=%d｜单项红 rc=%d" % (rc_ok, rc_bad))

    # ④ 负控：旧版本号 ⇒ ① 红
    tmp = tempfile.mkdtemp(prefix="ver-")
    try:
        bad = os.path.join(tmp, "VERSION")
        open(bad, "w", encoding="utf-8").write("step0-2000.01.01\n")
        env = dict(os.environ, VERSION_FILE=bad)
        p = subprocess.run([PY, DEP, "--check-version"], capture_output=True, text=True,
                           cwd=ROOT, env=env, timeout=60)
        cell("④ 负控：旧版本号（与 CHANGELOG 头不符）⇒ 版本检查红",
             p.returncode == 1 and "VERSION" in (p.stdout + p.stderr).upper(),
             "rc=%d %s" % (p.returncode, (p.stdout or p.stderr).strip()[:90]))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    print("-" * 72)
    print("判据：✅ %d ❌ %d" % (len(CELLS) - len(FAILS), len(FAILS)))
    return 0 if not FAILS else 1


if __name__ == "__main__":
    sys.exit(main())
