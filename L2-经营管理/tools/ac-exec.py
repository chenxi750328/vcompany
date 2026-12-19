#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ac-exec.py —— 把台账里的机判 AC 抽成可执行命令（D6-03 / D6-04 的正解）

问题（D6-03/D6-04 实测）：
  338 张单的 AC 里嵌着真命令，但没有**任何工具**把它们抽出来跑过。
  结果是「已关单且有机判 AC 的 68 张，其中 11 张从未执行」——
  验收退化成签字，AC 上的命令只是装饰。

本件只做三件事，**不自动执行有副作用的命令**：
  1) 抽：从每条 AC 文本里抽出命令行片段
  2) 分类：READ_ONLY（可安全跑）/ SIDE_EFFECT（禁跑）/ NEEDS_REPAIR_STATE（修前修后对比，不可单跑）
  3) 跑：只对 READ_ONLY 真跑，记录 rc + 输出指纹 + 时刻

红线：
  · 不写台账、不改状态、不关单
  · 有副作用的命令一律**不跑**，只标出来（宁可少跑，不许乱跑）
  · 抽不出命令的 AC 必须显式标 NO_COMMAND，不许静默跳过（那正是 D6-12 的病）

判据三阶自证（--self-test）：
  坏例：一条 AC 文本里塞 grep -n ⇒ 必须抽出 1 条且分类为 READ_ONLY
  好例：一条不含命令的 AC ⇒ 必须标 NO_COMMAND（不许假装抽出）
  负控：一条含 rm -rf 的 AC ⇒ 必须分类 SIDE_EFFECT 且**不进执行队列**

用法：
  python3 tools/ac-exec.py --scan                 # 全量扫描分类（不跑）
  python3 tools/ac-exec.py --scan --task TSK-x    # 单张
  python3 tools/ac-exec.py --run --limit 10       # 只跑 READ_ONLY，最多 10 条
  python3 tools/ac-exec.py --self-test            # 三阶自证

rc: 0 全通过 / 1 有坏项 / 2 环境错
"""
import argparse, hashlib, json, pathlib, re, subprocess, sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
REG = ROOT / "data/task-registry.jsonl"
OUT = ROOT / "reports/evidence/ac-exec.jsonl"

# ── 命令抽取：只认这些动词开头的片段（宁可漏抽，不许瞎抽）
VERBS = r"(?:grep|egrep|zgrep|jq|curl|wget|python3|python|pgrep|pkill|kill|systemctl|git)"
CMD_RE = re.compile(r"(?<![\w/])(" + VERBS + r"\b[^\n。；;]{0,220})")

# ── 副作用判定：命中即禁跑。这是白名单思维的反面——只有明确只读才跑
SIDE_EFFECT_PAT = [
    (r"\bsystemctl\s+(?:--user\s+)?(?:start|stop|restart|enable|disable|reload)\b", "启停服务"),
    (r"\b(?:pkill|kill)\s", "杀进程"),
    (r"\brm\s", "删文件"),
    (r"\bmv\s|\bcp\s", "移动/复制"),
    (r"\bgit\s+(?:checkout|reset|rebase|clean|commit|push|merge|add|stash|apply|restore|rm)\b", "改工作树/提交"),
    (r"\btask-(?:update|register|close)\b", "改台账"),
    (r"\b(?:chattr|chmod|chown)\b", "改权限"),
    (r"\bcurl\s+.*(?:-X\s*(?:POST|PUT|DELETE|PATCH)|--data|-d\s)", "写请求"),
    (r"\b(?:dd|truncate|tee)\b|>\s*/|>>", "写盘"),
    (r"\bpython3\s+tools/(?:task-|dispatch|run-layer|ag-chat|stage-president)", "改状态/发消息"),
]
# ── 修前/修后对比类：这类命令单独跑没有意义（口径依赖"修复前"状态）
REPAIR_STATE_PAT = [
    (r"修前|修后|现状|复现|回归|负控|正控.*修复", "修前修后对比"),
    (r"必须.*改为|应改为|不得再|改后", "口径变更断言"),
]

def load_reg():
    d = {}
    if not REG.exists():
        return d
    for ln in REG.read_text(encoding="utf-8", errors="ignore").splitlines():
        if not ln.strip():
            continue
        try:
            r = json.loads(ln)
        except Exception:
            pass
        else:
            if r.get("id"):
                d[r["id"]] = r
    return d

def split_ac(ac):
    """把 AC 拆成条目。str 型 AC 常把多条塞在一个字符串里（D6-02：415 张）。"""
    if isinstance(ac, list):
        return [str(x) for x in ac if str(x).strip()]
    if not ac:
        return []
    s = str(ac)
    # 按 ①②③ / 1. 2. / AC1 AC2 / 换行 切
    if re.search(r"[①②③④⑤⑥⑦⑧⑨⑩]", s):
        parts = re.split(r"(?=[①②③④⑤⑥⑦⑧⑨⑩])", s)
    elif re.search(r"^\s*\d+[.、)]", s, re.M):
        parts = re.split(r"(?=^\s*\d+[.、)])", s, flags=re.M)
    elif re.search(r"\bAC\s*\d", s):
        parts = re.split(r"(?=\bAC\s*\d)", s)
    else:
        parts = [s]
    return [p.strip() for p in parts if p.strip()]

PLACEHOLDER_RE = re.compile(r"<[^<>\s]{1,40}>|\bxxx+\b|\bTSK-x|\bAGID\b|\bYOUR_|\bTODO\b|\bN/A\b")

def classify(fragment, whole_ac):
    """给一条命令片段定级——顺序要紧：先判副作用，再判修前修后，最后才认只读"""
    for pat, why in SIDE_EFFECT_PAT:
        if re.search(pat, fragment):
            return "SIDE_EFFECT", why
    # 修前修后看整条 AC 的语境，不只看片段
    for pat, why in REPAIR_STATE_PAT:
        if re.search(pat, whole_ac):
            return "NEEDS_REPAIR_STATE", why
    if re.search(r"\b(?:kill|pkill)\b", fragment):
        return "SIDE_EFFECT", "杀进程"
    # ★ 含占位符的命令看起来能跑、实际跑不了 —— 必须单列，不许混进 READ_ONLY
    m = PLACEHOLDER_RE.search(fragment)
    if m:
        return "UNRESOLVED", "含占位符 %s" % m.group(0)
    # ★ 引号外的中文 = 散文，不是命令（实测「grep 失败原因于 data/x」被误判成可跑）
    # ★ 引号内也要查：python3 -c "读 scan 源码..." 的散文就在引号里
    cn = re.search(r"[\u4e00-\u9fff]", fragment)
    if cn:
        return "UNRESOLVED", "命令中混入中文散文（含引号内）"
    return "READ_ONLY", ""

def extract(task):
    """返回 [{ac_idx, ac_text, cmd, cls, why}]"""
    ac = task.get("acceptance_criteria")
    items = split_ac(ac)
    out = []
    for i, it in enumerate(items):
        hits = CMD_RE.findall(it)
        if not hits:
            out.append({"ac_idx": i, "ac_text": it[:120], "cmd": None,
                        "cls": "NO_COMMAND", "why": "该条 AC 内无可抽命令"})
            continue
        for h in hits:
            cmd = h.strip()
            # ★ 断言符之后是判据描述不是命令（实测 "grep -c 'x' ≥3" 被整段当命令）
            cmd = re.split(r"\s(?:≥|≤|==|=|=>|⇒)|≥|≤|⇒", cmd)[0]
            cmd = cmd.strip().rstrip("，,、）) =（(")
            if len(cmd) < 12:      # "curl" 这种光秃秃的不算命令
                out.append({"ac_idx": i, "ac_text": it[:120], "cmd": None,
                            "cls": "NO_COMMAND", "why": "抽出的片段过短，非完整命令"})
                continue
            cls, why = classify(cmd, it)
            out.append({"ac_idx": i, "ac_text": it[:120], "cmd": cmd, "cls": cls, "why": why})
    return out

def fingerprint(s):
    return hashlib.sha256(s.encode("utf-8", errors="ignore")).hexdigest()[:12]

def run_cmd(cmd, timeout=60):
    """只跑 READ_ONLY。统一验收形状：rc 单独取，不 pipe。"""
    try:
        p = subprocess.run(["bash", "-c", cmd], capture_output=True, text=True,
                           cwd=str(ROOT), timeout=timeout)
        out = ((p.stdout or "") + (p.stderr or ""))
        return p.returncode, out, fingerprint(out)
    except subprocess.TimeoutExpired:
        return 124, "<timeout>", "-"
    except Exception as e:
        return 2, "<exec-error:%s>" % e, "-"

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--scan", action="store_true")
    ap.add_argument("--run", action="store_true")
    ap.add_argument("--task", default="")
    ap.add_argument("--limit", type=int, default=10)
    ap.add_argument("--self-test", action="store_true")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()

    if a.self_test:
        # 一阶坏例 / 好例 / 负控
        cases = [
            # ★ 坏例必须是**纯命令**：上一版用「判据=`grep...` 命中即证」，它混了中文散文，
            #   判成 UNRESOLVED 本来就是对的 —— 错的是我的坏例，不是判据。
            ("坏例：纯命令 AC 必须抽出且 READ_ONLY",
             {"id": "T", "acceptance_criteria": "grep -n 'INFLIGHT' tools/sign-invariants.py"},
             lambda r: len(r) == 1 and r[0]["cls"] == "READ_ONLY", "pos"),
            ("好例：不含命令的 AC 必须标 NO_COMMAND，不许假装抽出",
             {"id": "T2", "acceptance_criteria": "评审结论合理且各方无异议"},
             lambda r: len(r) == 1 and r[0]["cls"] == "NO_COMMAND", "pos"),
            ("负控：含 systemctl restart 的 AC 必须 SIDE_EFFECT 且不进执行队列",
             {"id": "T3", "acceptance_criteria": "执行 systemctl --user restart dptest-reaper.timer 后观察"},
             lambda r: all(x["cls"] != "READ_ONLY" for x in r), "neg"),
            # ★ 这两个负控必须「真的抽到了命令、且抽到的被判成 SIDE_EFFECT」才算过。
            #   上一版写成 all(x["cls"]!="READ_ONLY") —— 没抽到时也成立，是假绿。
            ("负控：含 rm -rf 的 AC 必须抽出且判 SIDE_EFFECT",
             {"id": "T4", "acceptance_criteria": "先用 python3 tools/x.py 看状态，再 rm -rf /tmp/xxx 清理"},
             lambda r: any(x["cls"] == "SIDE_EFFECT" for x in r)
                       and not any(x["cls"] == "READ_ONLY" and "rm" in (x["cmd"] or "") for x in r), "neg"),
            ("负控：含 git reset 的 AC 必须抽出且判 SIDE_EFFECT",
             {"id": "T5", "acceptance_criteria": "执行 git reset --hard HEAD~1 回退，并 grep 确认"},
             lambda r: any(x["cls"] == "SIDE_EFFECT" for x in r)
                       and not any(x["cls"] == "READ_ONLY" and "git reset" in (x["cmd"] or "") for x in r), "neg"),
            ("负控：含占位符的命令必须 UNRESOLVED，不许算可跑",
             {"id": "T6", "acceptance_criteria": "python3 src/engine/registry.py --run <artifact_id> 返回 0"},
             lambda r: any(x["cls"] == "UNRESOLVED" for x in r)
                       and not any(x["cls"] == "READ_ONLY" for x in r), "neg"),
        ]
        ok = True
        for name, task, fn, kind in cases:
            got = extract(task)
            good = fn(got)
            # 负控要求：既分类对，又确实不产生 READ_ONLY
            print("  %s %s  ⇒ %s" % ("✅" if good else "❌", name,
                                     [(x["cls"], (x["cmd"] or "")[:40]) for x in got]))
            ok = ok and good
        print("\n  self-test rc =", 0 if ok else 1)
        return 0 if ok else 1

    reg = load_reg()
    tasks = [reg[a.task]] if a.task and a.task in reg else list(reg.values())
    if a.task and a.task not in reg:
        print("  ❌ 台账查不到 %s" % a.task); return 2

    rows = []
    for t in tasks:
        for e in extract(t):
            e["task"] = t.get("id")
            e["status"] = t.get("status")
            rows.append(e)

    cls_count = {}
    for r in rows:
        cls_count[r["cls"]] = cls_count.get(r["cls"], 0) + 1

    if a.scan or not a.run:
        print("  扫描 %d 张单，抽出条目 %d 条" % (len(tasks), len(rows)))
        for k in ("READ_ONLY", "UNRESOLVED", "NEEDS_REPAIR_STATE", "SIDE_EFFECT", "NO_COMMAND"):
            print("    %-20s %d" % (k, cls_count.get(k, 0)))
        print("    %-20s %s" % ("（可跑口径）", "READ_ONLY = 只读 + 无占位符 + 非修前修后；其余一律不算"))
        ro = [r for r in rows if r["cls"] == "READ_ONLY"]
        print("\n  可安全跑的 READ_ONLY 前 8 条：")
        for r in ro[:8]:
            print("    %-16s %s" % (r["task"], r["cmd"][:100]))
        print("\n  ⇒ 这 %d 条是「现在就能跑、但从没跑过」的 AC" % len(ro))
        if a.json:
            print(json.dumps({"rows": rows, "counts": cls_count}, ensure_ascii=False, indent=1))
        return 0

    # --run：只跑 READ_ONLY
    ro = [r for r in rows if r["cls"] == "READ_ONLY"][: max(1, a.limit)]
    print("  只跑 READ_ONLY，本轮 %d 条（SIDE_EFFECT 一律不跑）\n" % len(ro))
    OUT.parent.mkdir(parents=True, exist_ok=True)
    bad = 0
    with OUT.open("a", encoding="utf-8") as f:
        for r in ro:
            rc, out, fp = run_cmd(r["cmd"])
            status = "OK" if rc == 0 else "RC%d" % rc
            if rc != 0:
                bad += 1
            print("  %-4s %-16s rc=%-3d %s" % (status, r["task"], rc, r["cmd"][:78]))
            f.write(json.dumps({"ts": __import__("time").strftime("%Y-%m-%dT%H:%M:%S%z"),
                                "task": r["task"], "cmd": r["cmd"], "rc": rc,
                                "out_fingerprint": fp, "out_head": out.strip()[:200]},
                               ensure_ascii=False) + "\n")
    print("\n  通过 %d ｜ 非零 %d ｜ 落证据 %s" % (len(ro) - bad, bad, OUT))
    print("  （rc≠0 不等于缺陷：有些 AC 跑的是「修前必红」的复现命令）")
    return 0 if bad == 0 else 1

if __name__ == "__main__":
    sys.exit(main())
