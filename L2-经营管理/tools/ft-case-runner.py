#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ft-case-runner.py —— 把 TSK-DEL-0642 的 test_cases 变成可执行的验收

立场：VP 是验收方。本工具只做「抽命令 → 跑 → 报 rc → 判过不过」，不改台账、不修数据。

用例分类（三档，不许混）：
  EXEC    用例正文里抽得出可执行命令 ⇒ 真跑，按 rc / 期望值判
  MANUAL  抽不出命令但是可判的断言 ⇒ 转人工核验清单（不得算通过）
  NOJUDGE 既抽不出命令也说不清期望 ⇒ 标 UNJUDGEABLE（静默跳过是红线）

三格固定打印（R-20261222）：通过 / 坏项 / 未判

读台账 test_cases 的顺序：末行胜，按 id 取最新一行。

用法：
  --list            只列三档分类与条数，不执行
  --run             跑 EXEC 档
  --run --filter D  只跑编号含 D 的
  --json            结构化输出
  --timeout N       单条命令超时（默认 120s）

rc: 0 全通过 / 1 有坏项 / 2 环境错
"""
import argparse, json, pathlib, re, subprocess, sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
LOG = ROOT / "data/task-registry.jsonl"
FT = "TSK-DEL-0642"

# 命令形态：必须是从行首或空白后开始的、看起来真能跑的片段
CMD_RE = re.compile(
    r"(?:^|[\s｜|(（：:])((?:timeout\s+\d+\s+)?(?:python3|bash|node|curl|systemctl|git|test|ls|grep)\s+[^\n｜|]{3,200}?)"
    r"(?=\s*(?:｜|\||;|$|，|。|⇒|→))"
)
EXP_RC = re.compile(r"rc\s*[=＝]\s*(-?\d+)")
EXP_0 = re.compile(r"(期望\s*rc\s*=\s*0|rc=0|须为\s*0|期望.*通过)")
MUST_RED = re.compile(r"(须红|应红|必须拒|须拒|期望.*红|判红)")

def cases():
    last = None
    for ln in LOG.read_text(encoding="utf-8", errors="ignore").splitlines():
        ln = ln.strip()
        if not ln:
            continue
        try:
            r = json.loads(ln)
        except Exception:
            continue
        if r.get("id") == FT:
            last = r
    return (last or {}).get("test_cases") or []

def classify(c):
    """返回 (档位, 命令列表, 期望rc, 说明)"""
    s = str(c)
    cmds = [m.group(1).strip() for m in CMD_RE.finditer(s)]
    cmds = [x for x in cmds if len(x) > 8 and not x.startswith("grep -c")]  # 排除统计类片段
    if cmds:
        m = EXP_RC.search(s)
        exp = int(m.group(1)) if m else (0 if EXP_0.search(s) else None)
        if MUST_RED.search(s) and exp == 0:
            exp = None  # 「须红」与「rc=0」同时出现 ⇒ 不能直接判，转人工
            return "MANUAL", cmds, None, "同一条里既有 rc=0 又有「须红」，期望冲突，须人工判"
        return "EXEC", cmds, exp, ""
    if re.search(r"(须|应|必须|不得|期望)", s):
        return "MANUAL", [], None, "可判但抽不出命令，转人工核验"
    return "NOJUDGE", [], None, "既抽不出命令也说不清期望"

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--run", action="store_true")
    ap.add_argument("--filter", default="")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--timeout", type=int, default=120)
    a = ap.parse_args()
    cs = cases()
    if not cs:
        print("  ❌ 台账里读不到 %s 的 test_cases" % FT)
        return 2
    buckets = {"EXEC": [], "MANUAL": [], "NOJUDGE": []}
    for i, c in enumerate(cs):
        k, cmds, exp, why = classify(c)
        if a.filter and a.filter not in str(c):
            continue
        buckets[k].append({"idx": i, "case": str(c)[:160], "cmds": cmds, "expect_rc": exp, "why": why,
                           # ★ 标记串来自用例本身（若它是 dict 且声明了 expect_marker）
                           "expect_marker": (c.get("expect_marker") if isinstance(c, dict) else None)})
        c_k = k
    print("=" * 80)
    print("域：FT 用例执行（%s，共 %d 条）" % (FT, len(cs)))
    print("=" * 80)
    print("  EXEC    %d 条（抽得出命令，可真跑）" % len(buckets["EXEC"]))
    print("  MANUAL  %d 条（可判但抽不出命令 → 人工核验清单，不得算通过）" % len(buckets["MANUAL"]))
    print("  NOJUDGE %d 条（说不清期望 → UNJUDGEABLE，静默跳过是红线）" % len(buckets["NOJUDGE"]))
    if a.list or not a.run:
        if buckets["NOJUDGE"]:
            print("\n  UNJUDGEABLE 明细（这些必须改写成可判形式）：")
            for x in buckets["NOJUDGE"][:20]:
                print("    [%d] %s" % (x["idx"], x["case"][:120]))
        if buckets["MANUAL"]:
            print("\n  人工核验清单（前 10）：")
            for x in buckets["MANUAL"][:10]:
                print("    [%d] %s" % (x["idx"], x["case"][:120]))
        return 0
    # 真跑
    ok = bad = err = 0
    bads = []
    for x in buckets["EXEC"]:
        for cmd in x["cmds"]:
            try:
                r = subprocess.run(["bash", "-c", cmd], capture_output=True, text=True,
                                   cwd=str(ROOT), timeout=a.timeout)
                rc = r.returncode
                tail = (r.stdout or r.stderr or "").strip().splitlines()
                whole = (r.stdout or "") + (r.stderr or "")
                tail = tail[-1][:120] if tail else ""
                # ★ CTO chat-20261204-194850 §二：PASS 条件必须是 `rc == expect_rc`
                #   **且** 输出含指定标记串 —— 不是"rc 非零就算过"。
                #   今天双方各 2~3 次都是"红了但不是我要的那红"（红的是另一条规则）。
                #   ★ 已有标记串读法：用例声明 expect_marker（可选）；没声明则保持原行为（向后兼容）。
                x["marker"] = (x.get("expect_marker") if isinstance(x, dict) else None)
                x["marker_ok"] = (x["marker"] in whole) if x.get("marker") else True
                if x["expect_rc"] is None:
                    ok += 1
                    print("  ✓ [%d] rc=%d（无声明期望，仅记录）  %s" % (x["idx"], rc, cmd[:70]))
                elif rc == x["expect_rc"] and not x.get("marker_ok", True):
                    # ★ 码对了但标记串不对 ⇒ **不算通过**（CTO chat-20261204-194850 §二）
                    bad += 1
                    bads.append((x["idx"], cmd, rc, x["expect_rc"], "缺标记串 %r" % x["marker"]))
                    print("  ❌ [%d] rc=%d 正确但输出**缺标记串 %r**（红了不是我要的那红）  %s  ｜ %s"
                          % (x["idx"], rc, x["marker"], cmd[:50], tail))
                elif rc == x["expect_rc"]:
                    ok += 1
                    print("  ✅ [%d] rc=%d == 期望%d  %s" % (x["idx"], rc, x["expect_rc"], cmd[:70]))
                else:
                    bad += 1
                    bads.append((x["idx"], cmd, rc, x["expect_rc"], tail))
                    print("  ❌ [%d] rc=%d != 期望%d  %s  ｜ %s" % (x["idx"], rc, x["expect_rc"], cmd[:60], tail))
            except subprocess.TimeoutExpired:
                err += 1
                bads.append((x["idx"], cmd, "timeout", x["expect_rc"], ""))
                print("  ⏱ [%d] 超时 %ds  %s" % (x["idx"], a.timeout, cmd[:70]))
            except Exception as e:
                err += 1
                print("  ⚠ [%d] 执行异常 %s  %s" % (x["idx"], e, cmd[:60]))
    print("\n" + "=" * 80)
    print("通过 %d ｜ 坏项 %d ｜ 异常/超时 %d ｜ 未判(MANUAL %d + NOJUDGE %d)"
          % (ok, bad, err, len(buckets["MANUAL"]), len(buckets["NOJUDGE"])))
    print("=" * 80)
    if a.json:
        print(json.dumps({"ok": ok, "bad": bad, "err": err,
                          "manual": len(buckets["MANUAL"]), "nojudge": len(buckets["NOJUDGE"]),
                          "bad_detail": [{"idx": i, "cmd": c, "rc": r, "expect": e, "tail": t}
                                         for i, c, r, e, t in bads]}, ensure_ascii=False, indent=1))
    return 0 if (bad == 0 and err == 0) else 1

if __name__ == "__main__":
    sys.exit(main())
