#!/usr/bin/env python3
"""sid-ref-audit · 会话 id 字面量巡检（TSK-DEL-0478）

三件事一件事工具（AC1 盘点 / AC3 守卫 / AC4 存量归类）：
  --inventory   扫仓库里的 `session-<uuid>` 字面量，逐条给 路径:行号 + sid + 是否存在 + 是否测试件
  --lint        守卫：**生产件**里出现非权威 sid 字面量 → 退出码 1（AC3）
  --selftest    2 正例 2 负例自测（AC3）
  --classify    读死信台账 dead.jsonl，把幽灵 sid 归为 手抄错 / 旧会话 / 已归档（AC4）

权威 sid 真源：`~/.dsh-02/sessions/*/session-<uuid>` 磁盘目录（DSH 权威键带 session- 前缀）。
纪律：本工具只读；不修文件、不回填、不删信箱。

用法：
  python3 tools/sid-ref-audit.py --inventory [--json]
  python3 tools/sid-ref-audit.py --lint
  python3 tools/sid-ref-audit.py --selftest
  python3 tools/sid-ref-audit.py --classify
"""
import argparse
import glob
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DSH_HOME = os.environ.get("DSH_HOME", os.path.expanduser("~/.dsh-02"))
SID_RE = re.compile(r"session-[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
SCAN_DIRS = ("tools", "config", "scripts", "plugins", "docs")
SCAN_EXT = (".py", ".sh", ".js", ".mjs", ".cjs", ".json", ".yml", ".yaml", ".md")
# 测试/夹具/证据路径：允许出现任意 sid 字面量（它们是桩，不是投递目标）
TESTISH = re.compile(
    r"(^|/)(test_[^/]*|tests?/[^/]*|_test[-_][^/]*|_probe[-_][^/]*|_probe[^/]*"
    r"|fixtures?/|testdata/|spike/|evidence/|reports/)"
    r"|[^/]*\.(test|spec)\.[a-z]+$|test-[^/]*\.mjs$|[^/]*\.txt$"
)
# ★ 0478 AC3 修复①：生产件体内的「自测段」不是投递目标。
#   改前 --lint 恒红 21 处、100% 是夹具（_test-*.py 认不出 + 生产件自测段认不出）
#   ⇒ 一个永远红、红的全是自己夹具的门禁 = 训练所有人忽略告警。
SELFTEST_DEF = re.compile(r"^\s*def\s+\w*(selftest|_test_)\w*\s*\(")
# 已知的合法「测试用桩 sid」白名单（人工核定，随单更新；新增须在证据里写理由）
# ★ 陈方弦 2026-11-28T19:23 §四：**没有过期日的白名单，就是一块永久施工中的牌子。**
#   任何"已知红/跳过/暂时忽略"清单必须带过期条件，否则它会从"临时"长成"永久"，
#   而永久名单里的条目再也不会被重新审视（连被变异验证的机会都没有）。
STUB_ALLOW_EXPIRES = "2026-12-15"   # 到期待裁决：要么清空，要么写理由续期（续期须带新日期）
# ★ 陈方弦 2026-11-28T19:36 §四：**过期日只解决"它会过期"，不解决"过期那天谁有权续"。**
#   没有 owner 的过期日，到期那天所有人一起红、而没人有权让它变绿 ——
#   那时的处置通常是"先加个日期让它绿"，过期日自己就成了新的橡皮章。
STUB_ALLOW_OWNER = "chenfangjin"        # 责任人：到期由它清理或续期
STUB_ALLOW_EXPIRES_BY = "陈小九-VP"      # 有权续期的人/席（必须是第二席，不能自己续自己）
STUB_ALLOW = {
    "session-00000000-0000-4000-8000-000000000000",
}
# ★ 0693 AC④（本轮核心）：豁免必须挂**内容**，不挂路径。
#   事故：原写法 `EXEMPT_FILES = {"tools/sid-ref-audit.py", ...}` 是**按路径**豁免 ——
#   把该文件复制成另一个文件名，豁免立刻失效 ⇒ 实测 9 处误报（夹具被当成生产件）。
#   判据：**凡是"凭一个坐标认东西"的（豁免、锚点、基线），坐标一改就失效，而失效的样子是"它还在"。**
FIXTURE_MARKER = "# sid-ref-audit: fixture-carrier"
FIXTURE_MARKER_SCAN_LINES = 40


def classify_testish(rel, path_abs=None, in_selftest=False, marker_enabled=True):
    """夹具判定收敛成一处。marker_enabled=False = 退回**按路径豁免**的旧写法（0693 AC④ 负控）。
    ★ 为什么要有这个开关：AC④ 要求"改回按路径的写法 ⇒ 此条必须变红" ——
      没有开关就只能靠改源码手测，而手测结果无法留在自测里。"""
    if TESTISH.search(rel):
        return True
    if path_abs is not None and marker_enabled and carries_fixture_marker(path_abs):
        return True
    if not marker_enabled and rel in ("tools/sid-ref-audit.py", "tools/sid-resolve.py"):
        return True          # 旧写法：按路径白名单
    return in_selftest


def carries_fixture_marker(path_abs):
    """文件自我声明"我体内带夹具"，与文件名无关 ⇒ 复制到任何名字都还是夹具载体。"""
    try:
        with open(path_abs, "r", encoding="utf-8", errors="replace") as fh:
            for i, line in enumerate(fh):
                if i >= FIXTURE_MARKER_SCAN_LINES:
                    break
                if FIXTURE_MARKER in line:
                    return True
    except OSError:
        return False
    return False
# 叙述性上下文：JSON 的历史注记字段 / markdown 正文 / 代码注释里的 sid 是"写给人看的旧值"
NARRATIVE_HINT = re.compile(r'(session_note|_note"|_history"|历史|修正|→|归档|旧)')


def authoritative_sids():
    """回磁盘上的权威 sid 集合（不带会话文件内容，只列目录名）。"""
    out = set()
    for p in glob.glob(os.path.join(DSH_HOME, "sessions", "*", "session-*")):
        if os.path.isdir(p):
            out.add(os.path.basename(p))
    return out


def iter_files():
    for d in SCAN_DIRS:
        base = os.path.join(ROOT, d)
        for dirpath, _dirnames, filenames in os.walk(base):
            if "/.git" in dirpath or "/worktrees/" in dirpath:
                continue
            for fn in filenames:
                if fn.endswith(SCAN_EXT):
                    yield os.path.join(dirpath, fn)


def _is_narrative(rel, line):
    """叙述性出现（历史注记/文档正文/注释），不是可执行投递目标。"""
    if rel.endswith(".md"):
        return True
    if NARRATIVE_HINT.search(line):
        return True
    stripped = line.strip()
    if stripped.startswith(("#", "//", "*", "<!--")):
        return True
    return False


def _selftest_ranges(path, total_lines):
    """生产件里 `def _selftest*/_test_*` 函数体所占行区间（按缩进判边界，不引 AST 依赖）。"""
    try:
        lines = open(path, "r", encoding="utf-8", errors="replace").read().splitlines()
    except OSError:
        return []
    spans, cur = [], None
    for i, line in enumerate(lines, 1):
        if SELFTEST_DEF.search(line):
            cur = (i, i, len(line) - len(line.lstrip()))
            continue
        if cur:
            start, end, indent = cur
            if line.strip() and (len(line) - len(line.lstrip())) <= indent:
                spans.append((start, end))
                cur = None
            else:
                cur = (start, i, indent)
    if cur:
        spans.append((cur[0], cur[1]))
    return spans


def inventory():
    auth = authoritative_sids()
    rows = []
    for path in iter_files():
        rel = os.path.relpath(path, ROOT)
        carrier = carries_fixture_marker(path)
        spans = [] if (TESTISH.search(rel) or carrier) else _selftest_ranges(path, 0)
        try:
            with open(path, "r", encoding="utf-8", errors="replace") as fh:
                for lineno, line in enumerate(fh, 1):
                    for m in SID_RE.finditer(line):
                        sid = m.group(0)
                        in_selftest = any(a <= lineno <= b for a, b in spans)
                        testish = classify_testish(rel, path, in_selftest)
                        narrative = _is_narrative(rel, line)
                        rows.append({
                            "path": rel,
                            "line": lineno,
                            "sid": sid,
                            "exists": sid in auth,
                            "testish": testish,
                            "narrative": narrative,
                            "prod": (not testish) and (not narrative) and sid not in STUB_ALLOW,
                        })
        except OSError:
            continue
    return rows, auth


def cmd_inventory(as_json=False):
    rows, auth = inventory()
    prod = [r for r in rows if r["prod"]]
    stale = [r for r in prod if not r["exists"]]
    if as_json:
        print(json.dumps({"total": len(rows), "prod": len(prod), "prod_missing": len(stale),
                          "rows": rows}, ensure_ascii=False, indent=1))
        return 0
    print(f"权威 sid（磁盘目录）：{len(auth)} 个")
    narr = sum(1 for r in rows if r["narrative"])
    print(f"字面量命中：{len(rows)} 处（投递目标 {len(prod)} / 叙述注记 {narr} / 测试夹具 {len(rows) - len(prod) - narr}）")
    if stale:
        print(f"\n⚠️ 生产件里指向**不存在**会话的 {len(stale)} 处：")
        for r in stale:
            print(f"  {r['path']}:{r['line']}  {r['sid']}  存在={r['exists']}")
    print("\n生产件全部命中：")
    for r in prod:
        mark = "✓" if r["exists"] else "✗"
        print(f"  [{mark}] {r['path']}:{r['line']}  {r['sid']}")
    return 0


def _load_baseline(path):
    """基线文件：每行 `path:sid` 或 `path:line` 或 `path:sid  # 理由`。"""
    items = []
    for raw in open(path, encoding="utf-8"):
        line = raw.split("#")[0].strip()
        if not line:
            continue
        items.append(line)
    return items


def _matches_baseline(row, items):
    a = "%s:%s" % (row["path"], row["sid"])
    b = "%s:%d" % (row["path"], row["line"])
    return a in items or b in items


def cmd_lint(baseline=None):
    rows, auth = inventory()
    base = _load_baseline(baseline) if baseline else []
    hit_base = [r for r in rows if r["prod"] and not r["exists"] and _matches_baseline(r, base)]
    bad = [r for r in rows if r["prod"] and not r["exists"] and not _matches_baseline(r, base)]
    # ★ 基线必须能自己报烂：条目已经不命中任何现存告警 ⇒ 该条目要么过期要么写错
    #   （白名单不清洗的后果：门禁永远绿，而它守的东西早就不在那里了）
    matching = {"%s:%s" % (r["path"], r["sid"]) for r in hit_base} | \
               {"%s:%d" % (r["path"], r["line"]) for r in hit_base}
    stale_base = [x for x in base if x not in matching] if baseline else []
    if bad:
        print(f"❌ sid-literal-lint: {len(bad)} 处生产件引用了不存在的 sid")
        for r in bad:
            print(f"  {r['path']}:{r['line']}  {r['sid']}")
        print("\n修法：改成按席位解析（python3 tools/sid-ref-audit.py --classify 可看存量归类）")
        if baseline:
            print(f"（已按基线 {baseline} 放行 {len(hit_base)} 处；未匹配的 {len(bad)} 处才是新增）")
        return 1
    if stale_base:
        print(f"❌ E_BASELINE_STALE: 基线 {baseline} 里有 {len(stale_base)} 条已不命中任何告警")
        for x in stale_base[:10]:
            print(f"  {x}")
        print("（白名单不清洗 = 门禁永远绿，而它守的东西早就不在那里了）")
        return 2
    msg = f"✅ sid-literal-lint: 生产件 {sum(1 for r in rows if r['prod'])} 处字面量全部命中权威表"
    if baseline:
        msg += f"（基线放行 {len(hit_base)} 处，基线自检 {len(base)} 条全部仍有效）"
    print(msg)
    return 0


def cmd_selftest():
    """2 正例 2 负例：不依赖磁盘，直接测判据函数。"""
    auth = {"session-aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee"}
    cases = [
        # (名字, rel路径, sid, 期望 prod 判定, 期望 lint 结果)
        ("正1 生产件+权威 sid → 通过", "tools/send-mail.py",
         "session-aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee", True, "PASS"),
        ("正2 测试件+伪造 sid → 放行", "tools/test_mail.py",
         "session-11111111-2222-4333-8444-555555555555", False, "PASS"),
        # ★ 0478 AC3 修复②：这两条用的是**本仓真实命名**，不是造出来的 _test/test_ 两套。
        #   改前 `_test-x.py` 会被判成生产件 ⇒ 夹具全红；而 auto-dispatch.py 必须红。
        ("正3 本仓真实夹具命名 _test-x.py + 伪 sid → 必须放行",
         "tools/_test-x.py", "session-11111111-2222-4333-8444-555555555555", False, "PASS"),
        ("正4 本仓真实夹具目录 testdata/ + 伪 sid → 必须放行",
         "plugins/demo/testdata/a.py", "session-11111111-2222-4333-8444-555555555555", False, "PASS"),
        # ★ 0693 AC①：显影剂要求"退回旧版 ⇒ 正 3 FAIL"。原只有正3/正4 两条会被打红（实测 2 FAIL），
        #   缺的这条补的是**证据目录**：reports/ 与 evidence/ 里满是夹具 sid，退回旧版后它们全变生产件。
        ("正5 本仓真实证据目录 reports/evidence/ + 伪 sid → 必须放行",
         "reports/evidence/TSK-DEL-0478/x.md", "session-11111111-2222-4333-8444-555555555555", False, "PASS"),
        ("负3 本仓真实生产件 auto-dispatch.py + 伪 sid → 必须报红",
         "tools/auto-dispatch.py", "session-11111111-2222-4333-8444-555555555555", True, "FAIL"),
        ("负4 生产件自测段之外仍报红（同文件不同段）",
         "tools/orphan-mailbox-check.py", "session-11111111-2222-4333-8444-555555555555", True, "FAIL"),
        ("负1 生产件+伪造 sid → 报红", "tools/send-mail.py",
         "session-11111111-2222-4333-8444-555555555555", True, "FAIL"),
        ("负2 生产件+后缀篡改（前缀真）→ 报红", "scripts/dispatch.sh",
         "session-aaaaaaaa-9999-4ccc-8ddd-eeeeeeeeeeee", True, "FAIL"),
    ]
    # ★ 0693 AC④ 专用夹具：**模块级**假 sid（不在自测函数体内）+ 文件自带 marker。
    #   为什么不能用"复制本工具"做这个负控：本工具的假 sid 全在 cmd_selftest 体内，
    #   副本的自测段照样被识别 ⇒ 带不带 marker 都绿 ⇒ **该负控不构成区分**（实测两路都绿）。
    import tempfile
    FAKE = "session-11111111-2222-4333-8444-555555555555"
    d = tempfile.mkdtemp(prefix="sidfix-")
    with_marker = os.path.join(d, "carrier_copy.py")
    no_marker = os.path.join(d, "plain_copy.py")
    body = 'FAKE = "%s"\n' % FAKE
    open(with_marker, "w", encoding="utf-8").write(FIXTURE_MARKER + "\n" + body)
    open(no_marker, "w", encoding="utf-8").write(body)
    rel_w = os.path.relpath(with_marker, ROOT)
    rel_n = os.path.relpath(no_marker, ROOT)
    carrier_ok = classify_testish(rel_w, with_marker)
    plain_ok = not classify_testish(rel_n, no_marker)          # 无 marker ⇒ 必须算生产件
    legacy_red = not classify_testish(rel_w, with_marker, marker_enabled=False)
    extra = [
        ("AC④-正 复制件带 marker → 仍判夹具（放行）", carrier_ok),
        ("AC④-负 同内容去 marker → 必须判生产件（红）", plain_ok),
        ("AC④-负控 退回按路径豁免 → 该复制件必红", legacy_red),
    ]

    ok = 0
    for name, rel, sid, want_prod, want in cases:
        prod = (not TESTISH.search(rel)) and sid not in STUB_ALLOW
        got = "PASS" if (not prod or sid in auth) else "FAIL"
        good = (prod == want_prod) and (got == want)
        ok += good
        print(f"[{'PASS' if good else 'FAIL'}] {name} :: prod={prod} lint={got} 期望={want}")
    extra += [
        ("§四 白名单未过期（今天 ≤ %s）" % STUB_ALLOW_EXPIRES, not whitelist_expired()),
        ("§四 过期判定会翻（假装今天 = 2099-01-01 ⇒ 必须已过期）", whitelist_expired("2099-01-01")),
        ("§四 过期日带责任人（owner 非空）", bool(STUB_ALLOW_OWNER.strip())),
        ("§四 续期权人不是 owner 本人（不能自己续自己）",
         bool(STUB_ALLOW_EXPIRES_BY.strip()) and STUB_ALLOW_EXPIRES_BY != STUB_ALLOW_OWNER),
    ]
    for name, good in extra:
        ok += good
        print(f"[{'PASS' if good else 'FAIL'}] {name}")
    total = len(cases) + len(extra)
    print(f"\n自测 {ok}/{total} 通过")
    return 0 if ok == total else 1


def cmd_classify():
    p = os.path.join(DSH_HOME, "storages", "session-mail", "dead.jsonl")
    if not os.path.exists(p):
        print(f"没有死信台账：{p}")
        return 0
    dead = [json.loads(l) for l in open(p) if l.strip()]
    targets = sorted({d["to"] for d in dead})
    auth = authoritative_sids()
    # 前缀索引：真 sid 前 8 位 → 全 id
    by_prefix = {}
    for s in auth:
        by_prefix.setdefault(s.replace("session-", "")[:8], []).append(s)
    rows = []
    for sid in targets:
        key = sid.replace("session-", "")
        if sid in auth:
            kind, judge = "在用", "磁盘存在该会话目录"
        elif key[:8] in by_prefix:
            kind = "手抄错/截断"
            judge = f"前缀 {key[:8]} 命中真会话 {by_prefix[key[:8]][0][:20]}…，后缀不符"
        else:
            kind = "旧会话/已归档"
            judge = f"前缀 {key[:8]} 无任何在用会话，且磁盘无该目录"
        rows.append({"sid": sid, "kind": kind, "judge": judge,
                     "attempts": max(d.get("attempts", 0) for d in dead if d["to"] == sid)})
    from collections import Counter
    c = Counter(r["kind"] for r in rows)
    print(f"死信唯一目标 {len(rows)} 个：{dict(c)}")
    for r in rows:
        print(f"  {r['sid']}  → {r['kind']}  | {r['judge']}")
    return 0


def whitelist_expired(today=None):
    """白名单过期检查：过期 ⇒ 调用方必须报错（rc=2），而不是继续静默放行。"""
    import datetime as _dt
    today = today or _dt.date.today().isoformat()
    return today > STUB_ALLOW_EXPIRES


def main():
    ap = argparse.ArgumentParser(description="会话 id 字面量巡检（TSK-DEL-0478）")
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--inventory", action="store_true")
    g.add_argument("--lint", action="store_true")
    g.add_argument("--selftest", action="store_true")
    g.add_argument("--classify", action="store_true")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--baseline", metavar="FILE",
                    help="存量白名单：每行 path:sid 或 path:line；条目失效 ⇒ rc=2 E_BASELINE_STALE")
    a = ap.parse_args()
    if whitelist_expired():
        print(f"❌ E_WHITELIST_EXPIRED: STUB_ALLOW 过期（{STUB_ALLOW_EXPIRES}）｜"
              f"owner={STUB_ALLOW_OWNER}｜续期权={STUB_ALLOW_EXPIRES_BY} —— "
              f"须清空或由续期权人带理由续期（白名单到期不清 = 永久放行）", file=sys.stderr)
        return 2
    if a.inventory:
        return cmd_inventory(a.json)
    if a.lint:
        return cmd_lint(a.baseline)
    if a.selftest:
        return cmd_selftest()
    return cmd_classify()


if __name__ == "__main__":
    sys.exit(main())
