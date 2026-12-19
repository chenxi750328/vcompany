#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""baseline-build.py — C13 交付物 1+2：基线文件（可执行检查清单）生成 / 校验 / 结构判据 / 人读渲染。

设计真源: docs/03-ipd/TR2/C13交付物设计_V1_架构席.md
  D0: reports/baseline.json 保持版本指针单一真源（本工具只读、不改）；
      data/baselines/<ver>.json 只承载 checks[]（一文件一职责，字段零重叠）。
  D1: JSON 为源、代码为消费者。--build/--migrate 按内置固定映射表生成（映射表迁移时与
      tools/ci.sh、scripts/checklist/gates.py 逐项人工核对，--crosscheck 可机械复核）。

子命令:
  --migrate [--out PATH]           C12 初版一次性迁移（默认 out=data/baselines/V100R001C12.json）
  --build --version V --out PATH   按映射表生成基线 JSON（写 gitCommit/generatedAt/sha256）
  --verify PATH                    重算 sha256（对除 sha256 字段外全文的规范序列化）比对；
                                   exit 0=一致，exit 1=不一致（篡改探针判据）
  --check [PATH]                   结构判据 BL-01..04 + BL-10，逐条 PASS/FAIL，聚合 exit 0/1
  --render [PATH]                  生成人读 md（reports/baseline-<id>.md；必须生成，禁止手写）
  --crosscheck                     机械复核：ci 项命令逐条比对 tools/ci.sh（迁移「人工核对」可复跑）

约束:
  - python3 stdlib only（json/hashlib/subprocess/datetime/re/os/sys/ast），无第三方依赖
  - checks[].command 约定自仓库根 /home/cx/dptest 执行（消费者 cd 到根后 bash -c "$command"）
  - 红线：不写 verified_by；不改 reports/baseline.json（版本指针真源）；台账 append-only
"""
import argparse
import ast
import datetime
import hashlib
import json
import os
import re
import subprocess
import sys

BASE = "/home/cx/dptest"
POINTER = os.path.join(BASE, "reports/baseline.json")
CI_SH = os.path.join(BASE, "tools/ci.sh")
GATES_PY = os.path.join(BASE, "scripts/checklist/gates.py")
DEFAULT_OUT = os.path.join(BASE, "data/baselines/V100R001C12.json")

SCHEMA_VERSION = "baseline-v1"
SUPPORTED_VERSION = "V100R001C13"  # C13 发布，映射表检查集与 C12 相同，仅版本号升
ATTRIBUTIONS = ("WORKER", "FLOW", "TOOL")
# 设计 §7 RACI：owner_ag 按归因自动填（TOOL→开发席、FLOW→VP、WORKER→该席上一级=VP）
OWNER_BY_ATTR = {
    "TOOL": "chenzhengfei",   # 开发席
    "FLOW": "chenxiaojiu",    # VP
    "WORKER": "chenxiaojiu",  # VP（上一级）
}

# ─────────────────────────────────────────────────────────────────────────────
# 固定映射表（附录 A + gates.py CHECKS 23 判据 + 验收集）
# command 为 tools/ci.sh 现项的逐字命令（CI-15/16 将 ${BASELINE_VER} 内联为指针读取，
# 其余与 ci.sh 逐字一致，可用 --crosscheck 机械复核）。
# ─────────────────────────────────────────────────────────────────────────────
CI_ITEMS = [
    {"id": "CI-01", "title": "Python 语法（tools/*.py）", "tier": "ci", "attributionOnFail": "TOOL",
     "command": r"""bash -c 'for f in tools/*.py; do python3 -c "import ast,sys;ast.parse(open(sys.argv[1]).read())" "$f" || exit 1; done'"""},
    {"id": "CI-02", "title": "JS/MJS 语法（tools/**/*.mjs|js）", "tier": "ci", "attributionOnFail": "TOOL",
     "command": r"""bash -c 'n=0; while IFS= read -r f; do n=$((n+1)); node --check "$f" || exit 1; done < <(find tools -type d -name node_modules -prune -o -type f \( -name "*.mjs" -o -name "*.js" \) -print); echo "checked=$n"'"""},
    {"id": "CI-03", "title": "DSH 插件语法（bundle lib/ + profile plugins/）", "tier": "ci", "attributionOnFail": "TOOL",
     "command": r"""bash -c 'n=0; bad=0; for f in $(find /home/cx/dptest/*-bundle/lib /home/cx/dptest/browserctl-plugin/lib /home/cx/.dsh-02/profiles/web/plugins -maxdepth 1 \( -name "*.js" -o -name "*.mjs" \) 2>/dev/null); do n=$((n+1)); node --check "$f" || { echo "$f"; bad=$((bad+1)); }; done; echo "checked=$n bad=$bad"; [ "$bad" = 0 ]'"""},
    {"id": "CI-04", "title": "Shell 语法（tools/*.sh）", "tier": "ci", "attributionOnFail": "TOOL",
     "command": r"""bash -c 'for f in tools/*.sh; do bash -n "$f" || exit 1; done'"""},
    {"id": "CI-05", "title": "AG 规则检查（check-rules.sh R1–R11）", "tier": "ci", "attributionOnFail": "FLOW",
     "command": "bash tools/check-rules.sh"},
    {"id": "CI-06", "title": "插件语法门（check-plugin-syntax.py）", "tier": "ci", "attributionOnFail": "TOOL",
     "command": "python3 tools/check-plugin-syntax.py"},
    {"id": "CI-07", "title": "插件冒烟（plugin-smoke.sh）", "tier": "ci", "attributionOnFail": "TOOL",
     "command": "bash tools/plugin-smoke.sh"},
    {"id": "CI-08", "title": "DSH 前端自检（dsh-frontend-check.py）", "tier": "ci", "attributionOnFail": "TOOL",
     "command": "python3 tools/dsh-frontend-check.py"},
    {"id": "CI-09", "title": "DSH 客户端半体冒烟（subagent-route-bundle/test-client.mjs）", "tier": "ci", "attributionOnFail": "TOOL",
     "command": "node subagent-route-bundle/test-client.mjs"},
    {"id": "CI-10", "title": "重启闸门演练（drill-safe-restart.sh）", "tier": "ci", "attributionOnFail": "TOOL",
     "command": "bash tools/drill-safe-restart.sh"},
    {"id": "CI-11", "title": "reply-im 渠道/陈旧上下文测试", "tier": "ci", "attributionOnFail": "WORKER",
     "command": "bash tools/test-reply-im.sh"},
    {"id": "CI-12", "title": "裁决独立席化（§15 不自签）", "tier": "ci", "attributionOnFail": "WORKER",
     "command": r"""bash -c 'python3 -c "
import json
from datetime import datetime
PILOT_START = datetime(2026,10,13)
bad=[]
for l in open(\"reviews-site/data/verdicts.log.jsonl\",encoding=\"utf-8\"):
    if not l.strip(): continue
    v=json.loads(l)
    if v.get(\"by_ag\")==\"dispatch-check\" and not v.get(\"confirmed_by\"):
        ts=v.get(\"ts\",\"\")
        try:
            d=datetime.fromisoformat(ts.replace(\" +\",\"+\"))
            if d.tzinfo is None: d=d.replace(tzinfo=None)
            else: d=d.replace(tzinfo=None)
            if d>=PILOT_START: bad.append(v)
        except Exception: bad.append(v)
print(\"新自签裁决数(试点后):\",len(bad))
exit(1 if bad else 0)"'"""},
    {"id": "CI-13", "title": "评审席落格编制表", "tier": "ci", "attributionOnFail": "FLOW",
     "command": r"""bash -c 'python3 -c "
import json
reg={x[\"ag\"] for x in json.load(open(\"/home/cx/smartag/data/ag-capability-registry.json\",encoding=\"utf-8\"))}
bad=[r for r in (json.loads(l) for l in open(\"reviews-site/data/replies.jsonl\",encoding=\"utf-8\")) if r.get(\"author\") and r[\"author\"].split(\"（\")[0].split(\"(\")[0].strip() not in reg and \"总裁\" not in r[\"author\"] and \"陈小九\" not in r[\"author\"] and \"陈方笑\" not in r[\"author\"] and \"chenfangxiao\" not in r[\"author\"]]
print(\"未落格评审席答复数:\",len(bad))
exit(1 if bad else 0)"'"""},
    {"id": "CI-14", "title": "闭环签字强制（总裁10/12三步·RUL-2C）", "tier": "ci", "attributionOnFail": "WORKER",
     "command": r"""bash -c 'python3 /home/cx/smartag/scripts/closure-stats.py >/tmp/_ci_closure.out 2>&1; tail -6 /tmp/_ci_closure.out; grep -q "^PASS closure" /tmp/_ci_closure.out'"""},
    {"id": "CI-15", "title": "COG 验收用例执行（VP 按 OR 目标）", "tier": "acceptance", "attributionOnFail": "FLOW",
     "sub_of": None,
     "command": r"""bash -c 'V=$(python3 -c "import json;print(json.load(open(\"reports/baseline.json\",encoding=\"utf-8\"))[\"baseline_version\"])"); python3 tools/cog-acceptance.py --version "$V" >/tmp/_cog_acc.out 2>&1; grep -q "FAIL 0" /tmp/_cog_acc.out || { tail -4 /tmp/_cog_acc.out; exit 1; }'"""},
    {"id": "CI-16", "title": "对抗验收 AGENT（验收 AGENT vs 项目组+流程）", "tier": "acceptance", "attributionOnFail": "FLOW",
     "sub_of": None,
     "command": r"""bash -c 'V=$(python3 -c "import json;print(json.load(open(\"reports/baseline.json\",encoding=\"utf-8\"))[\"baseline_version\"])"); python3 tools/cog-adversarial-acceptance.py --version "$V" >/tmp/_cog_adv.out 2>&1; grep -q "FAIL 0" /tmp/_cog_adv.out || { tail -4 /tmp/_cog_adv.out; exit 1; }'"""},
    {"id": "CI-17", "title": "受管服务存活", "tier": "ci", "attributionOnFail": "TOOL",
     "command": r"""bash -c 'for s in feishu-bridge feishu-bridge-multi feishu-mirror llm-gate gpu-mutex-enforcer dsh-02-web; do [ "$(systemctl --user is-active $s 2>/dev/null)" = active ] || { echo "$s 不存活"; exit 1; }; done'"""},
    {"id": "CI-18", "title": "DSH 0.2 端到端会话冒烟（dsh02-smoke-session.py）", "tier": "ci", "attributionOnFail": "TOOL",
     "command": r"""bash -c 'TOK=$(sed -n "s/.*token=\([^& ]*\).*/\1/p" /home/cx/.dsh-02/url.txt | head -1); [ -n "$TOK" ] || { echo "/home/cx/.dsh-02/url.txt 无 token"; exit 1; }; timeout 330 python3 -u tools/dsh02-smoke-session.py --url http://127.0.0.1:3081 --token "$TOK" --preset vcompany-chenxiaojiu --prompt "只回复：OK" --cwd /home/cx/dptest --timeout 280 --archive-after'"""},
    {"id": "CI-19", "title": "配置未被绕过闸门修改", "tier": "ci", "attributionOnFail": "TOOL",
     "command": r"""bash -c 'python3 tools/restart-guard.py >/tmp/_ci_rg.out 2>&1; grep -q "被绕过" /tmp/_ci_rg.out && { grep -m1 被绕过 /tmp/_ci_rg.out; exit 1; }; exit 0'"""},
]

# gates.py CHECKS 的 23 判据（id 集与 gates.py 一致，可用 --crosscheck 机械复核）。
# attributionOnFail 初值按交付物 4 判定序性质回填（初判≠定案，最终以独立验证席复核为准）。
GATE_ITEMS = [
    {"id": "REQ-02", "title": "OR 九字段分解完整", "attributionOnFail": "FLOW"},
    {"id": "REQ-05", "title": "OR 锚点完整", "attributionOnFail": "FLOW"},
    {"id": "ARCH-07", "title": "交付范围核查（qa-delivery-scope-check）", "attributionOnFail": "WORKER"},
    {"id": "ARCH-08", "title": "架构文档高 severity 批注闭环签字", "attributionOnFail": "WORKER"},
    {"id": "CODE-01", "title": "证据路径真实存在", "attributionOnFail": "TOOL"},
    {"id": "CODE-03", "title": "测试执行（pytest）", "attributionOnFail": "TOOL"},
    {"id": "CODE-04", "title": "vcompany 无 COG/SmartAG 产物写入", "attributionOnFail": "TOOL"},
    {"id": "CODE-07", "title": "P0 SR 均有证据路径", "attributionOnFail": "FLOW"},
    {"id": "CODE-08", "title": "P0 无 open 遗留", "attributionOnFail": "WORKER"},
    {"id": "TP-02", "title": "TB-001 用例全带 verifyTier", "attributionOnFail": "FLOW"},
    {"id": "TP-03", "title": "P0 场景均有命令", "attributionOnFail": "FLOW"},
    {"id": "TP-04", "title": "样本存在 + 分解表命中", "attributionOnFail": "FLOW"},
    {"id": "TP-06", "title": "测试方案会签（人工）", "attributionOnFail": "WORKER"},
    {"id": "TC-01", "title": "AR 交付物引用真实路径", "attributionOnFail": "FLOW"},
    {"id": "TC-03", "title": "用例含断言", "attributionOnFail": "FLOW"},
    {"id": "TC-04", "title": "pass/fail 成对记录", "attributionOnFail": "TOOL"},
    {"id": "TC-06", "title": "VERDICT 计数与证据一致", "attributionOnFail": "TOOL"},
    {"id": "RR-01", "title": "批注全覆盖有答复", "attributionOnFail": "WORKER"},
    {"id": "RR-05", "title": "闭环签字三步（10/12 三步·RUL-2C）", "attributionOnFail": "WORKER"},
    {"id": "DEC-01", "title": "裁决记录四要素", "attributionOnFail": "FLOW"},
    {"id": "DEC-03", "title": "决议件可解析且含决议字段", "attributionOnFail": "FLOW"},
    {"id": "DEC-04", "title": "无自签候选（人工）", "attributionOnFail": "WORKER"},
    {"id": "DEC-05", "title": "verdict 文件引用中文路径", "attributionOnFail": "TOOL"},
]

# ci.sh [4] skip 项 → knownGaps（无自动检查 = 明说，不装 ✓）
KNOWN_GAPS = [
    {"id": "KG-01", "title": "单元测试覆盖率", "reason": "无测试框架接入（ci.sh [4] skip）", "dueAt": None},
    {"id": "KG-02", "title": "端到端回归", "reason": "依赖真人/IM 触发（ci.sh [4] skip）", "dueAt": None},
    {"id": "KG-03", "title": "性能回归门", "reason": "prefill/decode 未设阈值（ci.sh [4] skip）", "dueAt": None},
    {"id": "KG-04", "title": "依赖漏洞扫描", "reason": "ci.sh [4] skip", "dueAt": None},
]


# ─────────────────────────────────────────────────────────────────────────────
# 生成
# ─────────────────────────────────────────────────────────────────────────────
def _git_commit():
    try:
        r = subprocess.run(["git", "-C", BASE, "rev-parse", "HEAD"],
                           capture_output=True, text=True, timeout=15)
        return r.stdout.strip() if r.returncode == 0 else ""
    except Exception:
        return ""


def _canonical(doc):
    """sha256 的规范序列化：除 sha256 字段外的全文（sort_keys + 紧凑分隔符，UTF-8）。"""
    body = {k: v for k, v in doc.items() if k != "sha256"}
    return json.dumps(body, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


def build_doc(version):
    if version != SUPPORTED_VERSION:
        raise SystemExit(
            f"映射表当前只覆盖 {SUPPORTED_VERSION}；--build {version} 须先更新映射表（走 PR），拒绝生成错误基线")
    checks = []
    for it in CI_ITEMS:
        c = {
            "id": it["id"],
            "title": it["title"],
            "command": it["command"],
            "tier": it["tier"],
            "owner_ag": OWNER_BY_ATTR[it["attributionOnFail"]],
            "attributionOnFail": it["attributionOnFail"],
            "expected": "exit 0",
            "sub_of": it.get("sub_of"),
        }
        checks.append(c)
    for it in GATE_ITEMS:
        checks.append({
            "id": f"G-{it['id']}",
            "title": it["title"],
            "command": f"python3 {GATES_PY} {it['id']}",
            "tier": "gate",
            "owner_ag": OWNER_BY_ATTR[it["attributionOnFail"]],
            "attributionOnFail": it["attributionOnFail"],
            "expected": "exit 0",
            "sub_of": None,
        })
    doc = {
        "schemaVersion": SCHEMA_VERSION,
        "baselineId": version,
        "gitCommit": _git_commit(),
        "generatedAt": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
        "generatedBy": f"tools/baseline-build.py --build ({os.environ.get('USER', 'unknown')}@dev-seat)",
        "checks": checks,
        "acceptance": {
            "projectAcceptance": ["CI-15"],
            "userAcceptance": [],
            "adversarial": ["CI-16"],
        },
        "knownGaps": KNOWN_GAPS,
        "supersedes": None,
    }
    doc["sha256"] = hashlib.sha256(_canonical(doc)).hexdigest()
    return doc


def cmd_build(version, out):
    doc = build_doc(version)
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        f.write(json.dumps(doc, ensure_ascii=False, indent=2) + "\n")
    print(f"[build] 写出 {out}")
    print(f"[build] baselineId={doc['baselineId']} checks={len(doc['checks'])} "
          f"knownGaps={len(doc['knownGaps'])} gitCommit={doc['gitCommit'] or '(none)'}")
    print(f"[build] sha256={doc['sha256']}")
    return 0


def cmd_migrate(out):
    return cmd_build(SUPPORTED_VERSION, out)


# ─────────────────────────────────────────────────────────────────────────────
# 校验（防篡改）
# ─────────────────────────────────────────────────────────────────────────────
def cmd_verify(path):
    try:
        doc = json.load(open(path, encoding="utf-8"))
    except Exception as e:
        print(f"[verify] FAIL 无法解析 {path}: {e}")
        return 1
    stored = doc.get("sha256", "")
    calc = hashlib.sha256(_canonical(doc)).hexdigest()
    if stored == calc:
        print(f"[verify] PASS sha256 一致 {calc}")
        return 0
    print(f"[verify] FAIL sha256 不一致（被篡改？）\n  文件内: {stored}\n  重算:   {calc}")
    return 1


# ─────────────────────────────────────────────────────────────────────────────
# 结构判据 BL-01..04 + BL-10
# ─────────────────────────────────────────────────────────────────────────────
SCRIPT_RE = re.compile(r"(?:[\w.\-]+/)+[\w.\-]+\.(?:py|sh|mjs|js)\b")


def _probe_command(cmd):
    """BL-02 探活：命令引用的脚本必须真实存在；内联 python 须语法可解析。返回 (ok, evidence)。"""
    refs = SCRIPT_RE.findall(cmd)
    if refs:
        def _exists(r):
            return any(os.path.exists(c) for c in (r, os.path.join(BASE, r), "/" + r))
        missing = [r for r in refs if not _exists(r)]
        if missing:
            return False, f"引用脚本不存在: {missing[:3]}"
        return True, f"引用脚本 {len(refs)} 个均存在"
    m = re.search(r'python3 -c "(.*?)"\'?$', cmd, re.S)
    if m:
        try:
            ast.parse(m.group(1).replace('\\"', '"'))
            return True, "内联 python 语法 OK（无脚本引用）"
        except SyntaxError as e:
            return False, f"内联 python 语法错误: {e}"
    return True, "无脚本引用（服务/环境类判据）"


def _gates_ids():
    try:
        ns = {}
        code = open(GATES_PY, encoding="utf-8").read()
        m = re.search(r"^CHECKS\s*=\s*\{(.*?)^\}", code, re.S | re.M)
        if m:
            return set(re.findall(r'"([A-Z]+-\d+)"', m.group(1)))
    except Exception:
        pass
    return None


def cmd_check(path):
    results = []

    def add(cid, ok, evidence):
        results.append((cid, "PASS" if ok else "FAIL", evidence))

    # BL-01
    doc = None
    try:
        doc = json.load(open(path, encoding="utf-8"))
        add("BL-01", True, f"JSON 可解析 {path}（schemaVersion={doc.get('schemaVersion')}）")
    except Exception as e:
        add("BL-01", False, str(e))
        for cid in ("BL-02", "BL-03", "BL-10"):
            add(cid, False, "BL-01 失败，跳过")
        _print_results(results)
        return 1

    # BL-02
    bad = []
    for c in doc.get("checks", []):
        ok, ev = _probe_command(c.get("command", ""))
        if not ok:
            bad.append(f"{c.get('id')}: {ev}")
    add("BL-02", not bad, f"checks={len(doc.get('checks', []))} 条命令探活" + (f"；失败={bad[:3]}" if bad else " 全部 OK"))

    # BL-03
    badattr = [c.get("id") for c in doc.get("checks", []) if c.get("attributionOnFail") not in ATTRIBUTIONS]
    add("BL-03", not badattr, f"attributionOnFail ∈ {{WORKER,FLOW,TOOL}} checks={len(doc.get('checks', []))}"
        + (f"；违规={badattr[:5]}" if badattr else ""))

    # BL-04（ci.sh 无硬编码版本，防回归）
    try:
        ci_text = open(CI_SH, encoding="utf-8").read()
        n = ci_text.count("V100R001C")
        add("BL-04", n == 0, f"tools/ci.sh 硬编码版本串数={n}（期望 0）")
    except Exception as e:
        add("BL-04", False, str(e))

    # BL-10（指针与清单一致）
    try:
        pointer = json.load(open(POINTER, encoding="utf-8"))
        same = pointer.get("baseline_version") == doc.get("baselineId")
        add("BL-10", same, f"reports/baseline.json.baseline_version={pointer.get('baseline_version')} "
            f"vs baselineId={doc.get('baselineId')}")
    except Exception as e:
        add("BL-10", False, str(e))

    _print_results(results)
    return 0 if all(r[1] == "PASS" for r in results) else 1


def _print_results(results):
    print(f"=== baseline-build.py --check ===")
    for cid, verdict, ev in results:
        print(f"  {cid}: {verdict} | {ev}")
    nfail = sum(1 for r in results if r[1] == "FAIL")
    print(f"结果: PASS {len(results)-nfail} | FAIL {nfail}")


# ─────────────────────────────────────────────────────────────────────────────
# 人读渲染
# ─────────────────────────────────────────────────────────────────────────────
def cmd_render(path):
    doc = json.load(open(path, encoding="utf-8"))
    bid = doc.get("baselineId", "unknown")
    out = os.path.join(BASE, "reports", f"baseline-{bid}.md")
    lines = [
        f"# 基线 {bid} · 人读视图",
        "",
        f"> **本文件由 `tools/baseline-build.py --render` 生成，禁止手写。**",
        f"> 机读真源：`data/baselines/{bid}.json`（sha256={doc.get('sha256')}）",
        f"> 生成时间：{doc.get('generatedAt')} ｜ gitCommit：`{doc.get('gitCommit')}` ｜ 生成者：{doc.get('generatedBy')}",
        "",
        "## checks（按 tier）",
        "",
    ]
    for tier in ("ci", "gate", "acceptance"):
        items = [c for c in doc.get("checks", []) if c.get("tier") == tier]
        lines.append(f"### tier={tier}（{len(items)} 项）")
        lines.append("")
        lines.append("| id | title | owner_ag | 归因(FAIL时) | expected |")
        lines.append("|---|---|---|---|---|")
        for c in items:
            lines.append(f"| {c['id']} | {c['title']} | {c['owner_ag']} | {c['attributionOnFail']} | {c['expected']} |")
        lines.append("")
    acc = doc.get("acceptance", {})
    lines += [
        "## acceptance（验收集互引）",
        "",
        f"- projectAcceptance: {acc.get('projectAcceptance')}",
        f"- userAcceptance: {acc.get('userAcceptance')}",
        f"- adversarial: {acc.get('adversarial')}",
        "",
        "## knownGaps（无自动检查·明说，不装 ✓）",
        "",
    ]
    for g in doc.get("knownGaps", []):
        lines.append(f"- **{g['id']}** {g['title']}：{g.get('reason') or ''}（dueAt={g.get('dueAt')}）")
    lines += [
        "",
        "---",
        f"版本指针真源：`reports/baseline.json`（baseline_version={bid}，总裁 ratified，本工具只读）。",
    ]
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    print(f"[render] 写出 {out}")
    return 0


# ─────────────────────────────────────────────────────────────────────────────
# 迁移核对（人工核对的机械复核）
# ─────────────────────────────────────────────────────────────────────────────
# CI-15/16 在 ci.sh 中用 ${BASELINE_VER} 变量，映射表内联了指针读取；
# 这两条按「核心片段均出现」核对，其余按逐字子串核对。
FRAGMENT_ITEMS = {
    "CI-15": ["python3 tools/cog-acceptance.py", "grep -q 'FAIL 0' /tmp/_cog_acc.out", "tail -4 /tmp/_cog_acc.out"],
    "CI-16": ["python3 tools/cog-adversarial-acceptance.py", "grep -q 'FAIL 0' /tmp/_cog_adv.out", "tail -4 /tmp/_cog_adv.out"],
}


def cmd_crosscheck():
    ci_text = open(CI_SH, encoding="utf-8").read()
    ok_all = True
    print("=== baseline-build.py --crosscheck（映射表 vs tools/ci.sh / gates.py）===")
    for it in CI_ITEMS:
        if it["id"] in FRAGMENT_ITEMS:
            miss = [f for f in FRAGMENT_ITEMS[it["id"]] if f not in ci_text]
            ok = not miss
            ev = f"核心片段核对" + (f"；缺失={miss}" if miss else " 全部命中")
        else:
            ok = it["command"] in ci_text
            ev = "逐字子串命中 ci.sh" if ok else "未在 ci.sh 逐字命中"
        ok_all &= ok
        print(f"  {it['id']}: {'OK  ' if ok else 'MISS'} {ev}")
    gids = _gates_ids()
    if gids is None:
        ok_all = False
        print("  GATES: MISS 无法解析 gates.py CHECKS")
    else:
        mapped = {g["id"] for g in GATE_ITEMS}
        missing = sorted(gids - mapped)
        extra = sorted(mapped - gids)
        ok = not missing and not extra
        ok_all &= ok
        print(f"  GATES: {'OK  ' if ok else 'MISS'} gates.py CHECKS={len(gids)} 映射={len(mapped)}"
              + (f"；缺={missing} 多={extra}" if not ok else "（id 集一致）"))
    print(f"结果: {'PASS' if ok_all else 'FAIL'}")
    return 0 if ok_all else 1


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--build", action="store_true")
    g.add_argument("--migrate", action="store_true")
    g.add_argument("--verify", metavar="PATH")
    g.add_argument("--check", action="store_true")
    g.add_argument("--render", action="store_true")
    g.add_argument("--crosscheck", action="store_true")
    p.add_argument("--version", default=SUPPORTED_VERSION)
    p.add_argument("--out", default=DEFAULT_OUT)
    args = p.parse_args()

    if args.build:
        return cmd_build(args.version, args.out)
    if args.migrate:
        return cmd_migrate(args.out)
    if args.verify:
        return cmd_verify(args.verify)
    if args.check:
        return cmd_check(args.out)
    if args.render:
        return cmd_render(args.out)
    if args.crosscheck:
        return cmd_crosscheck()
    p.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(main())
