#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""spec-effect-explain.py —— 把「这条规范怎么生效的、落到哪个实体」讲成人话 + 给证据。

总裁 2026-12-04 17:1x 指着规范表问：
  「这东西总裁看不懂啊，具体的生效措施是啥，怎么生效的，落到哪个实体上生效的？」

本件对每条规范的三类执行手段逐条落地核：
  gate   机判：命令能不能跑、多少行、**谁在什么时候调它**（pre-commit / timer / CI / 元素据）
  inject 注入：这段文字**真的在** config/rules/spec-digest.md 里吗？在第几行？谁加载该文件
  task   台账/模板：**有没有校验器**？只写了"模板校验"而没有代码 ⇒ 记「未落地（只是声明）」

判级（供 UI 解释，不改 spec_inject 的 L 级）：
  🟢 硬判  能被机器判红判绿，且有调用点
  🔵 注入  进了 AG 上下文，但不会自动红
  ⚪ 仅登记 只在登记表里写着
  ⚠️ 未落地 声明了机制却找不到实体（这是最容易骗人的一类）

用法：
  python3 tools/spec-effect-explain.py --id SPEC-144
  python3 tools/spec-effect-explain.py --all --json
rc：0 有至少一条真落地 ｜ 1 只有声明没有实体 ｜ 2 用法错
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LANDING = os.path.join(ROOT, "data/governance/spec-landing-state.json")
SPECS = os.path.join(ROOT, "data/governance/specs.json")
DIGEST = os.path.join(ROOT, "config/rules/spec-digest.md")
CALLER_GLOBS = [".git/hooks/pre-commit", "scripts/", "tools/", "reviews-site/serve.py"]


def _grep(pattern, paths, flags="-rIl"):
    try:
        r = subprocess.run(["grep", flags, "--", pattern] + paths, cwd=ROOT,
                           capture_output=True, text=True, timeout=30)
        return [x for x in (r.stdout or "").splitlines() if x.strip()]
    except Exception:
        return []


def _digest_line(text):
    if not os.path.isfile(DIGEST):
        return None
    needle = text.strip()[:24]
    if not needle:
        return None
    try:
        for i, line in enumerate(open(DIGEST, encoding="utf-8"), 1):
            if needle in line:
                return i
    except Exception:
        return None
    return None


def is_judge_file(rel):
    """判据件识别（与测试席 is_judge_file 同一口径，2026-12-04 19:5x）：
    本仓自造判据一律 tools/_sr-*/_test-* 或含 precheck/test 前缀。
    为什么必须排掉：**判据件里出现被测脚本名，是判据的输入，不是消费者。**
    把输入当消费点 ⇒ 自证代码给被测对象造出一个钩子 ⇒ "谁在跑"恒真。"""
    b = os.path.basename(rel or "")
    return (b.startswith("_") or b.startswith("test_") or "_test" in b
            or "precheck" in b or b.startswith("_sr-"))


def explain_gate(ref):
    cmd = ref.strip()
    script = None
    for tok in cmd.split():
        if tok.endswith(".py") or tok.endswith(".sh"):
            script = tok
            break
    if not script or not os.path.isfile(os.path.join(ROOT, script)):
        return {"measure": "命令式机判", "how": "跑一条命令，rc=0 绿 / 非 0 红",
                "entity": script or cmd, "status": "⚠️ 未落地", "why": "脚本不存在", "callers": []}
    n = sum(1 for _ in open(os.path.join(ROOT, script), encoding="utf-8", errors="ignore"))
    callers = []
    base = os.path.basename(script)
    for p in CALLER_GLOBS:
        full = os.path.join(ROOT, p)
        if os.path.isfile(full):
            try:
                if base in open(full, encoding="utf-8", errors="ignore").read():
                    callers.append(p)
            except Exception:
                pass
        elif os.path.isdir(full):
            for dirpath, _dn, fn in os.walk(full):
                for f in fn:
                    if not f.endswith((".py", ".sh", ".yml", ".yaml", ".js")):
                        continue
                    fp = os.path.join(dirpath, f)
                    if fp.endswith(base):
                        continue
                    try:
                        if base in open(fp, encoding="utf-8", errors="ignore").read():
                            callers.append(os.path.relpath(fp, ROOT))
                    except Exception:
                        pass
    # ★ 2026-12-04 19:5x（CTO，测试席 chat-20261204-195153 报）：判据件出现在"谁在跑"里是自指。
    #   处置：读数层过滤 + 单列打印，**不改 specs.json**（那是 syseng/架构的真源）。
    _self_ref = sorted({c for c in callers if is_judge_file(c)})
    callers = [c for c in callers if not is_judge_file(c)]
    return {"measure": "命令式机判", "how": "跑 %s，rc=0 绿 / 非 0 红" % script,
            "self_ref": _self_ref,
            "entity": "%s（%d 行）" % (script, n),
            "status": "🟢 硬判" if callers else "🟡 有命令无人调",
            "why": "" if callers else "全仓库找不到调用点：只能人手动跑，不会自动红",
            "callers": sorted(set(callers))}


def explain_inject(ref):
    ln = _digest_line(ref)
    loaders = _grep("spec-digest", [".git/hooks", "tools", "reviews-site", "config/rules"])
    if ln:
        return {"measure": "注入 AG 上下文", "how": "渲染进注入件，AG 每轮都能看到",
                "entity": "config/rules/spec-digest.md:%d" % ln, "status": "🔵 注入",
                "why": "", "callers": loaders[:6]}
    return {"measure": "注入 AG 上下文", "how": "应渲染进注入件",
            "entity": "config/rules/spec-digest.md（找不到该句）", "status": "⚠️ 未落地",
            "why": "注入件里没有这段文字 ⇒ AG 看不到", "callers": loaders[:6]}


def explain_task(ref):
    # 关键是：**有没有校验器**，而不是有没有写这句话
    needle = re.sub(r"[：:，,。；;、（()）\s]", "", ref)[:10]
    hits = _grep(needle, ["tools", "reviews-site"]) if needle else []
    hits = [h for h in hits if "spec-effect-explain" not in h and "specs.json" not in h]
    if hits:
        return {"measure": "台账/模板校验", "how": "建单或关单时被校验器检查",
                "entity": "校验器候选：" + "、".join(hits[:3]), "status": "🟢 硬判",
                "why": "", "callers": hits[:5]}
    return {"measure": "台账/模板校验", "how": "登记表写了要校验，但**没有校验器**",
            "entity": "（找不到任何代码检查它）", "status": "⚠️ 未落地",
            "why": "「模板校验」只是文字声明：建单时没有任何东西会因此拒绝", "callers": []}


SCAN_DIRS = ("tools", "scripts", "config", "rules", "reviews-site")
SCAN_SKIP_EXT = (".jsonl", ".log", ".md")
SELF = os.path.basename(__file__)


def scan_refs(sid):
    """全仓扫 SPEC id 的**真实引用**（排除台账/日志/文档，排除本文件）。

    为什么必须扫（2026-12-04 测试席指出）：只看规范自己声明的 enforcement，
    会把「代码里真有钩子、但规范没登记」这种判成"未落地"——那是反方向的假。
    为什么排除本文件：判据自己的自检代码里写了被测 id ⇒ 给被测对象造出一个引用 ⇒
    「它有钩子」恒真（他的自证阶5b 就是这么抓到自己的 4→3）。
    """
    hits = []
    for d in SCAN_DIRS:
        base = os.path.join(ROOT, d)
        for dp, _, fns in os.walk(base):
            for fn in fns:
                if fn.endswith(SCAN_SKIP_EXT) or fn.endswith(".pyc") or fn == SELF or "node_modules" in dp or "__pycache__" in dp:
                    continue
                fp = os.path.join(dp, fn)
                try:
                    if os.path.getsize(fp) > 2_000_000:
                        continue
                    txt = open(fp, encoding="utf-8", errors="ignore").read()
                except Exception:
                    continue
                if sid in txt:
                    hits.append(os.path.relpath(fp, ROOT))
    return hits


def is_fixture_ref(rel):
    """判据件/夹具里的引用不算「钩子」——它们证明判据自己认识这个 id，
    不证明生产路径按它办事。测试席 2026-12-04 被自己的自证坑过（4→3）。"""
    fn = os.path.basename(rel)
    return fn.startswith("_") or "precheck" in fn or "selftest" in fn or "_test" in fn


def landing_state(sid):
    """落地子状态（sidecar）：has_hook / never_had_means / None。

    为什么单立子文件而不改 status：总裁已批的词是「待落地」，把 32 条改成
    「无落地手段·待补/已落地·待核」等于换掉他批过的词表；而「待落地」确实把
    「从来没落过」与「今天刚补上钩子、待评审」混成一个词，责任人对不上。
    ⇒ 词表不动，加机读子字段，谁要细分谁读这个字段。
    """
    if not os.path.isfile(LANDING):
        return None
    try:
        d = json.load(open(LANDING, encoding="utf-8"))
    except Exception:
        return None
    for it in (d.get("items") or []):
        if it.get("id") == sid:
            return it
    return None


def explain(spec):
    refs_all = scan_refs(str(spec.get("id") or "")) if spec.get("id") else []
    refs = [r for r in refs_all if not is_fixture_ref(r)]
    fixture_refs = [r for r in refs_all if is_fixture_ref(r)]
    items = []
    for e in (spec.get("enforcement") or []):
        k = (e.get("kind") or "").strip()
        ref = e.get("ref") or ""
        if k == "gate":
            d = explain_gate(ref)
        elif k == "inject":
            d = explain_inject(ref)
        else:
            d = explain_task(ref)
        d["kind"] = k
        d["declared_ref"] = ref[:200]
        d["declared_what"] = (e.get("what") or "")[:200]
        items.append(d)

    hard = sum(1 for i in items if i["status"].startswith("🟢"))
    inj = sum(1 for i in items if i["status"].startswith("🔵"))
    miss = [i for i in items if i["status"].startswith("⚠️")]
    if spec.get("status") != "生效":
        plain = "未生效（%s）：还没签发，AG 与门禁都不按它办事。" % (spec.get("status") or "未标注")
        if hard or refs:
            plain += " ★ 但**已有 %d 条可判手段 / %d 处代码引用**——补登记即可签发，不是空头。" % (hard, len(refs))
    elif hard and inj:
        plain = "已生效：有 %d 条机器会判、%d 条写进 AG 上下文；%s" % (
            hard, inj, ("另有 %d 条只是声明、没有实体（见下）" % len(miss)) if miss else "无空头声明")
    elif hard:
        plain = "已生效：有 %d 条机器会判；没有进注入件，AG 不一定看得到。" % hard
    elif inj:
        plain = "已生效但只是「说给 AG 听」：没有机器判据，违反也不会红。"
    else:
        plain = "只有登记：没有任何执行手段。"
    ls = landing_state(str(spec.get("id") or ""))
    if ls and ls.get("landing_state") == "never_had_means":
        plain = "**从来没有过落地手段**（不是「还没来得及落地」）：SPEC id 在 tools/scripts/config/rules 里从未被任何机器读过（git log -S 排除核查件后亦 0）。要补的是机器钩子，不是文档。"
    elif ls and ls.get("landing_state") == "has_hook":
        ev = "、".join([e if isinstance(e, str) else str(e) for e in (ls.get("evidence") or [])])
        plain = "已有机器钩子（待评审够不够）：%s ⇒ 补登记后可签发。" % (ev or "见 data/governance/spec-landing-state.json")
    # 「未声明但有真实引用」= 落地了没登记。这与「声明了但没实体」是相反的假，
    # 只看 counts{0,0,0} 无法区分（0 手段 / 0 不合规 长得一样）。
    undeclared = refs if not items and refs else []
    if undeclared and not ls:
        plain = "**代码里真有钩子，但规范没登记**：%d 处引用（%s）；补登记后才判得出它在生效。" % (
            len(undeclared), "、".join(undeclared[:3]))
    return {"id": spec.get("id"), "title": spec.get("title"), "status": spec.get("status"),
            "level": spec.get("level"), "plain": plain, "items": items,
            "refs": refs[:8], "refs_n": len(refs), "fixture_refs": fixture_refs[:8],
            "undeclared_refs": undeclared[:8],
            "counts": {"hard": hard, "inject": inj, "missing": len(miss)}}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--id")
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    doc = json.load(open(SPECS, encoding="utf-8"))
    specs = doc.get("specs") or []
    if a.id:
        specs = [s for s in specs if s.get("id") == a.id]
        if not specs:
            print("找不到 %s" % a.id, file=sys.stderr)
            return 2
    elif not a.all:
        print("用法：--id SPEC-xxx 或 --all", file=sys.stderr)
        return 2
    out = [explain(s) for s in specs]
    if a.json:
        print(json.dumps(out, ensure_ascii=False))
    else:
        for r in out:
            print("=" * 70)
            print("%s ｜ %s ｜ %s" % (r["id"], r["title"][:46], r["status"]))
            print("人话：%s" % r["plain"])
            for i in r["items"]:
                print("  %s %s" % (i["status"], i["measure"]))
                print("      怎么生效：%s" % i["how"])
                print("      落到实体：%s" % i["entity"])
                if i["why"]:
                    print("      ✗ %s" % i["why"])
                if i["callers"]:
                    print("      谁在跑：%s" % "、".join(i["callers"][:4]))
                if i.get("self_ref"):
                    print("      ⟲ 自指引用（判据件提到它，属判据的输入、不是消费者，不计入谁在跑）：%s"
                          % "、".join(i["self_ref"][:4]))
    return 0 if any(r["counts"]["hard"] for r in out) else 1


if __name__ == "__main__":
    sys.exit(main())
