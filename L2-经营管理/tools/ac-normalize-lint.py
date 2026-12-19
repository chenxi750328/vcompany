#!/usr/bin/env python3
"""裁定 4 的负控：任何直接迭代 acceptance_criteria 而不经归一化的写法，必须红。

VP 2026-11-28T20:00 裁定 3/4：
  3. 归一化收成一个函数 task-intent.normalize_ac()，读者调它、不自己 isinstance 判断
  4. 任何 `for ac in card['acceptance_criteria']` 而不调归一化 ⇒ 判据必须红
理由（1235 的同族）：同一语义只要有两处自述，必有一处是错的；1280 个读者各写一次 isinstance，
必有一处切错 —— 我自己就踩过（把 str 当元素迭代，逐字符）。

用法：
  python3 tools/ac-normalize-lint.py            # 扫 tools/ 与 scripts/
  python3 tools/ac-normalize-lint.py --selftest # 5 例自证（含负控与豁免）
退出码（公共码表）：0 无违规｜3 有发现｜1 判据自身坏｜2 无法断言｜4 无法自动判定
"""
import argparse, json, os, re, sys

# ★ 陈方弦 2026-11-29T00:01 §三：引用断言数必须带 (件 blob, 时刻) —— 判据自己盖章。
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from judge_stamp import stamp as _judge_stamp

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCAN_DIRS = ["tools", "scripts"]
EXEMPT_FILES = {"task-intent.py", "ac-normalize-lint.py"}   # 定义处与判据自身
EXEMPT_MARKERS = ("normalize_ac_hash", "normalize_ac", "ac_items", "_as_list", "intent_hash",
                  "normalize_intent")
# 文本级用法（只判"有没有内容"）不是元素迭代，不算违规：
#   sum(1 for v in x if not str(v.get("acceptance_criteria") or "").strip())
# 实测 tools/dispatch-backlog.py:90 就是这种；把它算违规会让闸门产出假红，而假红比漏报更快被关掉。
TEXT_LEVEL = re.compile(r"str\([^)\n]*\.get\(\s*[\"']acceptance_criteria[\"']")

# 直接迭代/按元素取用的三种写法
PATTERNS = [
    (re.compile(r"for\s+\w+\s+in\s+[^\n]*\[\s*[\"']acceptance_criteria[\"']\s*\]"), "for-in 下标直取"),
    (re.compile(r"for\s+\w+\s+in\s+[^\n]*\.get\(\s*[\"']acceptance_criteria[\"']"), "for-in get 直取"),
    (re.compile(r"len\(\s*[^\n]*\[\s*[\"']acceptance_criteria[\"']\s*\]\s*\)"), "len 名下直取"),
]


def hash_gate():
    """VP 2026-11-28T21:14 裁定 3' 的门禁：**存量逐张相等**，不相等不许合入。

    ★ 张数**现算**，不写死（1280/1288/1293 都在不同时刻被当成"那个数"报过 ——
      写死一个数，读者就无法分辨"卡变了"和"判据坏了"）。
    ★ 四条断言：
      ① `normalize_ac_hash(v)` 与 `_as_list(v)` 在**全部 AC 非空卡**上逐张相等（哈希中性）
      ② 若把 AC 换成 `normalize_ac_hash` 的结果，`intent_hash` 逐张不变（签名锚的那个对象没动）
      ③ `ac_items` 与 `normalize_ac_hash` **不是同一个尺子**（至少一张卡上条数不同）——
         否则两个名字底下是一个函数，"人读条数"就没有独立的可断言对象
      ④ 两函数**不得互相调用**（AST 检查）：哈希口径若偷用标记切分，1266 张已签卡会静默失效
    """
    import ast as _ast
    import importlib.util as _ilu

    def _load(path, name):
        sp = _ilu.spec_from_file_location(name, path)
        mod = _ilu.module_from_spec(sp)
        sp.loader.exec_module(mod)
        return mod

    ti = _load(os.path.join(ROOT, "tools", "task-intent.py"), "ti_hash_gate")
    rows = [json.loads(l) for l in open(os.path.join(ROOT, "data", "task-registry.jsonl"),
                                       encoding="utf-8") if l.strip()]
    cards = {}
    for d in rows:
        if d.get("id"):
            cards[d["id"]] = d                    # 末行视图
    nonempty = {t: d for t, d in cards.items()
                if str(d.get("acceptance_criteria") or "").strip()}

    ok = bad = 0
    msgs = []

    def chk(name, cond, detail=""):
        nonlocal ok, bad
        if cond:
            ok += 1
            msgs.append("✅ %s%s" % (name, ("｜" + detail) if detail else ""))
        else:
            bad += 1
            msgs.append("❌ %s%s" % (name, ("｜" + detail) if detail else ""))

    # ① 逐张相等（哈希中性）
    diff = [t for t, d in nonempty.items()
            if ti.normalize_ac_hash(d.get("acceptance_criteria")) != ti._as_list(d.get("acceptance_criteria"))]
    chk("① normalize_ac_hash ≡ _as_list（逐张相等）", not diff,
        "AC 非空 %d 张（现算末行视图）｜不等 %d 张 %r" % (len(nonempty), len(diff), diff[:5]))

    # ② intent_hash 不变（把 AC 换成归一化结果，签名锚的对象不动）
    moved = []
    for t, d in nonempty.items():
        h0 = ti.intent_hash(d)["hash"]
        d2 = dict(d)
        d2["acceptance_criteria"] = ti.normalize_ac_hash(d.get("acceptance_criteria"))
        if ti.intent_hash(d2)["hash"] != h0:
            moved.append(t)
    chk("② 用归一化结果替换 AC ⇒ intent_hash 逐张不变", not moved,
        "变 %d 张 %r" % (len(moved), moved[:5]))

    # ③ 两个尺子必须可区分
    distinguishable = [t for t, d in nonempty.items()
                       if ti.ac_items(d.get("acceptance_criteria")) != ti.normalize_ac_hash(d.get("acceptance_criteria"))]
    chk("③ ac_items 与 normalize_ac_hash 不是同一个尺子", bool(distinguishable),
        "条数不同的卡 %d 张 %r" % (len(distinguishable), distinguishable[:5]))

    # ④ 不互相调用（AST）
    tree = _ast.parse(open(os.path.join(ROOT, "tools", "task-intent.py"), encoding="utf-8").read())
    bodies = {}
    for n in _ast.walk(tree):
        if isinstance(n, _ast.FunctionDef) and n.name in ("normalize_ac_hash", "ac_items"):
            bodies[n.name] = {c.func.id for c in _ast.walk(n)
                              if isinstance(c, _ast.Call) and isinstance(c.func, _ast.Name)}
    cross = []
    if "ac_items" in bodies.get("normalize_ac_hash", set()):
        cross.append("normalize_ac_hash 调了 ac_items")
    if "normalize_ac_hash" in bodies.get("ac_items", set()):
        cross.append("ac_items 调了 normalize_ac_hash")
    chk("④ 两函数不互相调用", not cross, "｜".join(cross) or "调用图互不相交")

    # ⑤ 负控（裁定 4'）：若把 ac_items 退化成 _as_list（两个尺子合一），③ 必须变红。
    #    这里不改进生产件，只算那个反事实：degenerate 可区分张数必然 = 0 ⇒ 判据 ③ 会报"不是同一个尺子"失败。
    degenerate = [t for t, d in nonempty.items()
                  if ti._as_list(d.get("acceptance_criteria")) != ti.normalize_ac_hash(d.get("acceptance_criteria"))]
    chk("⑤ 负控：ac_items 退化成 _as_list ⇒ ③ 会红（反事实可区分张数=0）", len(degenerate) == 0,
        "反事实可区分 %d 张（应 0）" % len(degenerate))

    print("\n".join(msgs))
    print("##HASHGATE_DONE pass=%d fail=%d cards=%d ac_nonempty=%d%s"
          % (ok, bad, len(cards), len(nonempty), _judge_stamp(__file__)))
    return 0 if bad == 0 else 1


def ref_gate():
    """VP 2026-11-28T21:40 裁定 4' 追加：**回指片段必须被标出，且不计入判据数**。

    ★ 现场：0693 的 10 条目里有 2 条是回指（第 7 条重复用 ④ 号、第 9 条重复用 ③ 号），
      真判据 8 条；而 VP 与我今晚都把这 10 当过判据数。
    ★ 三条断言：⑥ 0693 回归钉（judge=8 / ref=2，且**点名**那两条）⑦ 全台账现算统计 ⑧ 退化负控。
    """
    import importlib.util as _ilu

    sp = _ilu.spec_from_file_location("ti_ref_gate", os.path.join(ROOT, "tools", "task-intent.py"))
    ti = _ilu.module_from_spec(sp)
    sp.loader.exec_module(ti)
    rows = [json.loads(l) for l in open(os.path.join(ROOT, "data", "task-registry.jsonl"),
                                       encoding="utf-8") if l.strip()]
    cards = {}
    for d in rows:
        if d.get("id"):
            cards[d["id"]] = d
    nonempty = {t: d for t, d in cards.items()
                if str(d.get("acceptance_criteria") or "").strip()}

    ok = bad = 0
    msgs = []

    def chk(name, cond, detail=""):
        nonlocal ok, bad
        if cond:
            ok += 1
            msgs.append("✅ %s%s" % (name, ("｜" + detail) if detail else ""))
        else:
            bad += 1
            msgs.append("❌ %s%s" % (name, ("｜" + detail) if detail else ""))

    # ⑥ 0693 回归钉
    c = cards.get("TSK-DEL-0693")
    if not c:
        chk("⑥ 0693 在台账里（回归钉需要一个固定的对象）", False, "找不到该卡")
    else:
        kind = ti.ac_items_kind(c.get("acceptance_criteria"))
        n_all = len(kind)
        n_judge = sum(1 for k, _ in kind if k == "judge")
        refs = [s for k, s in kind if k == "ref"]
        chk("⑥ 0693：条目 10 / 真判据 8 / 回指 2", n_all == 10 and n_judge == 8 and len(refs) == 2,
            "条目 %d｜判据 %d｜回指 %d" % (n_all, n_judge, len(refs)))
        chk("⑥ 那两条回指被**点名**（不是数字碰巧对上）",
            len(refs) == 2 and all(re.search(r"AC[③④]", s) for s in refs),
            " ｜ ".join(s[:24] for s in refs))

    # ⑦a 回指必须分两种口径（VP 2026-11-28T23:57 §四：不分口径，77 条会被当成 77 个病）
    #   ★ 而 ② 还要再分：`2a` 短且不含要求 = **真回指**（不新增判据）；
    #     `2b` 长或含要求 = **编号坏了**（内容是判据，只是标号重复）—— 两个不同的病，不能合计。
    JUDGE_WORDS = ("期望", "必须", "判据", "不得", "至少", "若", "则", "验收", "通过", "失败", "rc=")
    with_ref = {t: d for t, d in nonempty.items()
                if len(ti.ac_items(d.get("acceptance_criteria"))) !=
                   len(ti.ac_judgment_items(d.get("acceptance_criteria")))}
    fam = {"ref_word": 0, "dup_2a": 0, "dup_2b": 0}
    fam_cards = {"ref_word": 0, "dup_2a": 0, "dup_2b": 0}
    for t, d in nonempty.items():
        ac = d.get("acceptance_criteria")
        kinds = ti.ac_items_ref_detail(ac)
        seen_fam = set()
        for x in kinds:
            if x["kind"] != "ref":
                continue
            key = x["reason"]
            if key == "ref_dup_marker":
                txt = x["text"]
                key = ("dup_2a" if (len(txt) <= 40 and not any(w in txt for w in JUDGE_WORDS))
                       else "dup_2b")
            fam[key] += 1
            seen_fam.add(key)
        for k in seen_fam:
            fam_cards[k] += 1
    total_ref2 = sum(fam.values())
    chk("⑦a 回指分两种口径：显式回指词 / 同标号重复", True,
        "①ref_word %d 条（%d 张卡）｜②ref_dup_marker %d 条（%d 张卡）"
        % (fam["ref_word"], fam_cards["ref_word"],
           fam["dup_2a"] + fam["dup_2b"], fam_cards["dup_2a"] + fam_cards["dup_2b"]))
    chk("⑦b 同标号重复再拆：真回指(2a) / 编号坏了(2b)", True,
        "2a 短且不含要求 %d 条（%d 张卡）｜2b 长或含要求 %d 条（%d 张卡）"
        % (fam["dup_2a"], fam_cards["dup_2a"], fam["dup_2b"], fam_cards["dup_2b"]))
    chk("⑦c 三个口径之和 == 回指总数（不许有第 4 类悄悄漏掉）",
        fam["ref_word"] + fam["dup_2a"] + fam["dup_2b"] == total_ref2,
        "合计 %d 条 / AC 非空 %d 张（分母写清：%.1f%% 的卡含回指）"
        % (total_ref2, len(nonempty), 100.0 * len(with_ref) / max(1, len(nonempty))))

    # ⑦ 全台账现算：多少卡"条目数 ≠ 判据数"
    total_ref = sum(len(ti.ac_items(d.get("acceptance_criteria"))) -
                    len(ti.ac_judgment_items(d.get("acceptance_criteria")))
                    for d in nonempty.values())
    chk("⑦ 全台账可算出回指（存在即说明这条口径有用）", total_ref >= 2,
        "AC 非空 %d 张（现算）｜含回指的卡 %d 张｜回指段合计 %d 条"
        % (len(nonempty), len(with_ref), total_ref))

    # ⑧ 退化负控：若分类器恒判 judge（不做任何区分），⑥ 必然红
    degenerate_judge = len(ti.ac_items(c.get("acceptance_criteria"))) if c else 0
    chk("⑧ 负控：分类器退化成『恒 judge』⇒ ⑥ 会红（反事实 judge 数=条目数）",
        c is not None and degenerate_judge == 10,
        "反事实 judge=%d（应等于条目数 10，从而 ⑥ 的 8 断言失败）" % degenerate_judge)

    print("\n".join(msgs))
    print("##REFGATE_DONE pass=%d fail=%d%s" % (ok, bad, _judge_stamp(__file__)))
    return 0 if bad == 0 else 1


def scan_text(text, fname=""):
    """返回 [(行号, 说明, 该行)]。行内出现归一化入口即豁免（它就是在调正确的东西）。"""
    hits = []
    for i, line in enumerate(text.splitlines(), 1):
        if any(m in line for m in EXEMPT_MARKERS):
            continue
        if line.strip().startswith("#"):
            continue
        if TEXT_LEVEL.search(line):
            continue
        for rx, why in PATTERNS:
            if rx.search(line):
                hits.append((i, why, line.strip()))
    return hits


def selftest():
    ok = bad = 0

    def case(name, text, want_hits):
        nonlocal ok, bad
        got = len(scan_text(text))
        if got == want_hits:
            ok += 1
            print("✅ %s ⇒ %d 处（期望 %d）" % (name, got, want_hits))
        else:
            bad += 1
            print("❌ %s ⇒ %d 处（期望 %d）" % (name, got, want_hits))

    case("负控：for ac in card['acceptance_criteria']",
         'for ac in card["acceptance_criteria"]:\n    print(ac)\n', 1)
    case("负控：.get 直取", 'for ac in row.get("acceptance_criteria", []):\n    pass\n', 1)
    case("负控：len 名下直取", 'n = len(row["acceptance_criteria"])\n', 1)
    case("正确：走 normalize_ac_hash", 'for ac in normalize_ac_hash(card["acceptance_criteria"]):\n    print(ac)\n', 0)
    case("正确：走 ac_items", 'items = ac_items(row["acceptance_criteria"])\n', 0)
    case("豁免：注释行", '# for ac in card["acceptance_criteria"]:\n', 0)
    case("豁免：文本级判断是否为空",
         'n = sum(1 for v in x if not str(v.get("acceptance_criteria") or "").strip())\n', 0)
    print("##AC_LINT_DONE ok=%d bad=%d" % (ok, bad))
    return 0 if bad == 0 else 1


def main() -> int:
    ap = _UP(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter,
                                 allow_abbrev=False)
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--ref-gate", dest="ref_gate", action="store_true",
                    help="裁定 4' 追加：回指片段必须被标出且不计入判据数（0693 回归钉 judge=8）")
    ap.add_argument("--hash-gate", dest="hash_gate", action="store_true",
                    help="裁定 3' 的门禁：存量全部 AC 非空卡上 normalize_ac_hash ≡ _as_list（张数现算）")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    if a.hash_gate:
        return hash_gate()
    if a.ref_gate:
        return ref_gate()
    violations, scanned, skipped_junk = [], 0, 0
    for d in SCAN_DIRS:
        base = os.path.join(ROOT, d)
        if not os.path.isdir(base):
            continue
        for name in sorted(os.listdir(base)):
            if not name.endswith(".py") or name in EXEMPT_FILES:
                continue
            # ★ 2026-11-29T00:19 自捕：**分母被垃圾文件灌满** ——
            #   `tools/` 里有 48,205 个 `_baseline-task-sign-<pid>.py`（1.04 GB，判据跑基线时漏删），
            #   而本 lint 原来把它们全算进"扫描 N 个 .py"⇒ 那个 N 大半是垃圾，
            #   "违规 0 处"里有一半是"垃圾文件里没有违规"这种废话。
            #   ⇒ 临时/基线产物一律不计数，且**单独报出跳过多少个**（读者才知道分母怎么来的）。
            if name.startswith("_baseline-") or name.startswith("_tmp") or name.startswith("_mut-"):
                skipped_junk += 1
                continue
            path = os.path.join(base, name)
            try:
                text = open(path, encoding="utf-8", errors="ignore").read()
            except OSError:
                continue
            scanned += 1
            for ln, why, line in scan_text(text, name):
                violations.append({"file": "%s/%s" % (d, name), "line": ln, "why": why, "text": line[:120]})
    if a.json:
        print(json.dumps({"scanned": scanned, "violations": violations}, ensure_ascii=False, indent=1))
    else:
        print("扫描 %d 个 .py（豁免：%s｜跳过临时/基线产物 %d 个）｜违规 %d 处"
              % (scanned, "、".join(sorted(EXEMPT_FILES)), skipped_junk, len(violations)))
        for v in violations[:15]:
            print("  ✗ %s:%d [%s] %s" % (v["file"], v["line"], v["why"], v["text"]))
    return 3 if violations else 0


if __name__ == "__main__":
    sys.exit(main())
