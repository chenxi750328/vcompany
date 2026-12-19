#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判据：TSK-DEL-0679④（陈方弦 chat-20261129-115533 报）—— ABI 的**扫描面必须等于定义域**。

他踩响的现场（我复现，不是转述）：
```
在 §8 变更记录里写一行  | `missing_rc` | 215 | **213** | **−2** |
⇒ judge_contract ABI  bf048a8f → c2b0f4c2 ⇒ 所有判据件红在「版本不符」
而**没有任何接口被改过**。读者的第一反应必然是改 PINNED_REV —— 那一步就把散文写进了接口。
```
本件的判据（每条都能红）：
  ① 负控·绿：在 §7/§8/§9 各加一行同形表格行 ⇒ ABI 素材**逐字节不变**
  ② 正控·红：§1 退出码表改一个 rc 行 ⇒ ABI 素材必须变
  ③ 正控·红：§3 字段表改一个字段行 ⇒ ABI 素材必须变
  ④ 越界要看得见：§7/§8 的同形行必须被 `outside` 报出来，带**章名与行号**（只报个数看不出越界）
  ⑤ 变异：把定义域收窄去掉（恢复全文扫）⇒ ① 必红
  ⑥ 真契约：当前 ABI == PINNED_REV，且越界告警不改变 rc（11 行合法散文表不该让门永远红）
"""
import importlib.util
import json
import os
import subprocess
import sys
import tempfile

BASE = "/home/cx/dptest"
PY = sys.executable
MOD = os.path.join(BASE, "tools", "judge_contract.py")
OK = FAIL = 0


def ck(name, cond, detail=""):
    global OK, FAIL
    if cond:
        OK += 1
        print("  ✅ %s" % name)
    else:
        FAIL += 1
        print("  ❌ %s  %s" % (name, str(detail)[:400]))


def load(path=MOD, name="jc_under_test"):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


BASE_DOC = """# 契约

## 1. 退出码

| rc | 含义 | 处置 |
|---|---|---|
| 0 | 全绿 | — |
| 1 | 有违例 | 被测对象 |

## 3. 机器结果行

| 字段 | 含义 |
|---|---|
| `target_digest` | 被测对象摘要 |
| `key_scheme` | 对齐键版本 |

### 3.1 补充

| 字段 | 含义 |
|---|---|
| `reader` | 取数方式版本 |

## 7. 分母

| 名字 | 算法 |
|---|---|
| `domain_digest` | sha256(...) |

## 8. 变更记录

| 何 | 值 |
|---|---|
| 随便 | 一行 |
"""

EXTRA_DOC = BASE_DOC.replace("""| 随便 | 一行 |""", """| 随便 | 一行 |
| `missing_rc` | 215 | 213 | −2 |
| 5 | 假 rc 行 | 不该进 ABI |

## 9. 附录

| `sneaky_field` | 也不该进 ABI |
| 3 | 也不该 |""")

RC_CHANGED = BASE_DOC.replace("| 1 | 有违例 | 被测对象 |", "| 1 | 有违例（改了） | 被测对象 |")
FIELD_CHANGED = BASE_DOC.replace("| `reader` | 取数方式版本 |", "| `reader_v2` | 取数方式版本 |")


def material_of(mod, text):
    d = tempfile.mkdtemp(prefix="jc-")
    p = os.path.join(d, "doc.md")
    open(p, "w", encoding="utf-8").write(text)
    try:
        return mod._abi_material(p)
    finally:
        os.unlink(p)
        os.rmdir(d)


def main():
    jc = load()

    print("\n[① 负控·绿：§7/§8/§9 里加同形表格行 ⇒ ABI 素材逐字节不变]")
    m1, s1 = material_of(jc, BASE_DOC)
    m2, s2 = material_of(jc, EXTRA_DOC)
    ck("①-1 加了 4 行（§8 两行 + §9 一整章）后素材完全相同", m1 == m2,
       {"diff": [a for a in m2.splitlines() if a not in m1.splitlines()]})
    # ★ ①-1 第一版就是红在这行 diff=`## 9. 附录` 上的：素材里曾经含**全部** `## ` 章名
    #   ⇒ 新加一章散文也把 ABI 改掉。骨架不是接口，所以现在只钉定义章身份。
    NO_TABLE_NEW_SECTION = BASE_DOC + "\n## 10. 新章（纯散文，没有任何表格）\n\n正文一段。\n"
    m5, _ = material_of(jc, NO_TABLE_NEW_SECTION)
    ck("①-4 加一整章纯散文（无表格）⇒ 素材仍不变（加章不许让判据件全红）", m5 == m1,
       {"diff": [a for a in m5.splitlines() if a not in m1.splitlines()]})
    RENAMED = BASE_DOC.replace("## 1. 退出码", "## 1bis. 退出码")
    m6, s6 = material_of(jc, RENAMED)
    ck("①-5 把 §1 改名 ⇒ 素材必须变（收窄规则靠章名认表，章名没了就不该静默）", m6 != m1,
       [a for a in m6.splitlines() if a not in m1.splitlines()][:2])
    ck("①-6 §1 改名后 rc 表被判「缺定义章」（E_ABI_DEFN_MISSING 的来源）",
       "rc_table" in (s6.get("missing_defn") or []), s6.get("missing_defn"))
    ck("①-2 越界行数从 2（§7 那一行 + 表头？）变成更多，且被报出",
       s2.get("outside_count", 0) > s1.get("outside_count", 0),
       {"base": s1.get("outside_count"), "extra": s2.get("outside_count")})
    ck("①-3 §9 出现在越界章列表里（新加的章同样要被看见）",
       any("9." in x for x in (s2.get("outside_sections") or [])), s2.get("outside_sections"))

    print("\n[② 正控·红：§1 退出码表改一行 ⇒ 素材必须变]")
    m3, _ = material_of(jc, RC_CHANGED)
    ck("②-1 rc 表变了 ⇒ 素材不等（定义域内的改动照样被钉住）", m3 != m1,
       [a for a in m3.splitlines() if a not in m1.splitlines()][:3])

    print("\n[③ 正控·红：§3 字段表改一行 ⇒ 素材必须变]")
    m4, _ = material_of(jc, FIELD_CHANGED)
    ck("③-1 字段表变了 ⇒ 素材不等", m4 != m1,
       [a for a in m4.splitlines() if a not in m1.splitlines()][:3])

    print("\n[④ 越界必须带位置（只报个数看不出越界）]")
    items = s2.get("outside") or []
    ck("④-1 每条都有 kind/line/section", all(
        {"kind", "line", "section"} <= set(o) for o in items), items[:2])
    ck("④-2 §7 与 §8 的行都在清单里",
       any("7." in o["section"] for o in items) and any("8." in o["section"] for o in items),
       sorted({o["section"] for o in items}))
    ck("④-3 定义章（§1/§3）的行**不许**出现在越界清单里",
       not any(o["section"].startswith(("## 1.", "## 3.")) for o in items),
       sorted({o["section"] for o in items}))

    print("\n[⑤ 变异：去掉定义域收窄（恢复全文扫）⇒ ①-1 必红]")
    src = open(MOD, encoding="utf-8").read()
    # ★ 收窄之后判定点从两处变成三处（rc / 字段 / 枚举）；变异必须把**三处**都放开，
    #   否则只放开两处时枚举表仍被挡住 ⇒ 变异不彻底，"恢复全文扫"这个词就不成立。
    needles = ['            if RC_SECTION_RE.match(cur2):',
               '            if FIELD_SECTION_RE.match(cur2) or RC_SECTION_RE.match(cur2):',
               '        if ENUM_SECTION_RE.search(cur) and ENUM_ROW_RE.match(ln):']
    for n in needles:
        assert n in src, "变异锚点不在（判据要修，不是跳过）: %r" % n
    mut = (src.replace(needles[0], "            if True:")
              .replace(needles[1], "            if True:")
              .replace(needles[2], "        if ENUM_ROW_RE.match(ln):"))
    mp = os.path.join(BASE, "tools", "_mut_jc_scope.py")
    try:
        open(mp, "w", encoding="utf-8").write(mut)
        jcm = load(mp, "jc_mut")
        mm, _ = material_of(jcm, EXTRA_DOC)
        ck("⑤-1 变异体上 §8/§9 的行被吸进 ABI ⇒ 素材与基线不等（原来的绿不是空的）",
           mm != m1, [a for a in mm.splitlines() if a not in m1.splitlines()][:3])
    finally:
        if os.path.exists(mp):
            os.unlink(mp)

    print("\n[⑦ 真契约：ABI 钉住，且越界告警不把门变红]")
    r = subprocess.run([PY, MOD], capture_output=True, text=True, cwd=BASE, timeout=300)
    try:
        d = json.loads(r.stdout[r.stdout.find("{"):])
    except Exception:
        d = {}
    ck("⑦-1 当前 ABI == PINNED_REV（定义收窄后已重钉，理由写在源码注释里）",
       d.get("current") == d.get("pinned") and d.get("current"),
       {"pinned": d.get("pinned"), "current": d.get("current")})
    ck("⑦-2 rc=0（越界只是 warn_codes，不让门永远红）", r.returncode == 0,
       "rc=%d out=%s" % (r.returncode, (r.stdout or "")[-200:]))
    ck("⑦-3 越界告警同时存在（既不判红，也不许消失）",
       "E_ABI_ROW_OUTSIDE_SECTION" in (d.get("warn_codes") or []),
       d.get("warn_codes"))
    ck("⑦-4 真契约的越界行数与章名可复算（**2 行，全在 §7**：domain_digest / sites_digest）",
       (d.get("outside_rows") or {}).get("count") == 2
       and (d.get("outside_rows") or {}).get("sections") == ["## 7. 分母"],
       {"n": (d.get("outside_rows") or {}).get("count"),
        "secs": (d.get("outside_rows") or {}).get("sections")})
    # ★ ⑦-4 第一版写的是「11 行：§1.1.3 枚举 9 + §7 2」。收窄之后那 9 行不再算越界：
    #   它们是 `fail_kind` 的**封闭枚举**，已并入 ABI（改了要有人解释）。所以这里的分母从 11 变 2，
    #   并且 §1.1.3 的 5 个值必须真的被抽到 —— 否则"并入 ABI"只是嘴上说。
    # ★ 2026-11-29T13:0x：陈方弦在 §1.1.3 加了 `not_measured`（判据跑了但不构成判定，rc=22）⇒
    #   枚举从 5 个变 6 个，本断言红。红得有道理：这是**接口变了一次**，不是散文。
    #   ⇒ 期望集合显式写出新值（写=复核）；下一步是把 judge_contract 的钉子重钉并留理由。
    ck("⑦-5 §1.1.3 封闭枚举 6 个值真的进了 ABI（含 2026-11-29T12:53 新增的 not_measured）",
       d.get("abi_rows", {}).get("enum_values") ==
       ["crash", "not_measured", "null", "skip", "timeout", "unavailable"],
       d.get("abi_rows", {}).get("enum_values"))
    ck("⑦-6 枚举表头行没被当成枚举行（否则 enum_values 里会多出一个『fail_kind』）",
       "fail_kind" not in (d.get("abi_rows", {}).get("enum_values") or []),
       d.get("abi_rows", {}).get("enum_values"))

    ck("⑦-7 ★ 两个数的域都写出来了，且相加成立（enum_values + enum_header = 总行）"
       "（陈方弦 12:31：一物两数必有一缝）",
       (d.get("abi_rows", {}).get("enum_rows_incl_header")
        == (d.get("abi_rows", {}).get("enum_values_n") or 0) + (d.get("abi_rows", {}).get("enum_header_n") or 0))
       and "成立" in (d.get("abi_rows", {}).get("enum_sum") or ""),
       d.get("abi_rows", {}).get("enum_sum"))
    _src_enum = open(os.path.join(BASE, "tools", "judge_contract.py"), encoding="utf-8").read()
    _noexcl = _src_enum.replace(
        'if _f and _e.group(1) == _f.group(1):\n                enum_rows.append("enum_header=%s" % _e.group(1))\n                continue',
        'if False:\n                pass', 1)
    ck("⑦-8 变异锚点存在（去掉表头排除规则）", _noexcl != _src_enum, "锚点未命中")
    if _noexcl != _src_enum:
        _mp = os.path.join(BASE, "tools", "_mut_jc_enum.py")
        try:
            open(_mp, "w", encoding="utf-8").write(_noexcl)
            _r = subprocess.run([sys.executable, _mp, "--json"], capture_output=True, text=True, timeout=300)
            _dm = json.loads(_r.stdout[_r.stdout.find("{"):]) if "{" in (_r.stdout or "") else {}
            ck("⑦-9 变异后 enum_values 里出现『fail_kind』⇒ ⑦-6 的绿由那条排除规则产生（不是恒真）",
               "fail_kind" in ((_dm.get("abi_rows") or {}).get("enum_values") or []),
               (_dm.get("abi_rows") or {}).get("enum_values"))
        finally:
            if os.path.exists(_mp):
                os.unlink(_mp)

    print("\n[⑧ 钉子必须能从仓库复算 + 「变了」必须回答「变在哪里」（陈方弦 115533 §二 §四）]")
    import importlib.util as _iu
    _sp = _iu.spec_from_file_location("jc8", os.path.join(BASE, "tools", "judge_contract.py"))
    _jc = _iu.module_from_spec(_sp)
    _sp.loader.exec_module(_jc)
    _okp, _gotp, _whyp = _jc.pin_reproducible()
    ck("⑧-1 现行钉子可从 PINNED_AT_COMMIT 复算出来（钉子不可复算 ⇒ 「不符」无法区分『接口变了』与『钉子记错』）",
       _okp is True and _gotp == _jc.PINNED_REV, (_okp, _gotp, _whyp))
    ck("⑧-2 --diff 对现行状态报「无漂移」（重钉后必须自洽，否则钉了个对不上的值）",
       _jc.abi_drift().get("verdict") == "E_ABI_DRIFT_NONE", _jc.abi_drift().get("verdict"))
    # 正控：钉到一个 ABI 不同的提交 ⇒ 复算必须失败（这就是"钉子坏了"的形态）
    _save = _jc.PINNED_AT_COMMIT
    _jc.PINNED_AT_COMMIT = "f966a0c7"      # 陈方弦实测：该 rev 的 ABI 是 c2b0f4c2（含 §8 那行被误吸）
    _ok2, _got2, _w2 = _jc.pin_reproducible()
    ck("⑧-3 正控：钉到 ABI 不同的提交 ⇒ 复算 False（并且能说出复算值是哪个）",
       _ok2 is False and _got2 and _got2 != _jc.PINNED_REV, (_ok2, _got2))
    _d = _jc.check_ex()
    ck("⑧-4 钉子不可复算时 rc=1（JUDGE_BROKEN·处置人=作者），**不是** 3（FINDINGS·处置人=契约 owner）",
       _d.get("rc") == 1 and _d.get("verdict") == "E_ABI_PIN_NOT_REPRODUCIBLE",
       (_d.get("rc"), _d.get("verdict")))
    _jc.PINNED_AT_COMMIT = _save
    # ⑧-5 漂移必须给出行级增删（不是只给两个 sha8）
    _dr = _jc.abi_drift()
    ck("⑧-5 --diff 报的增删是**行内容**而不是两个摘要（否则「变在哪里」仍然答不出来）",
       isinstance(_dr.get("added"), list) and isinstance(_dr.get("removed"), list)
       and ("count_added" in _dr), sorted(_dr.keys()))
    # ⑧-6 变异：把漂移比较改成"永远相等" ⇒ 用 f966a0c7 当钉子时必须报出非零漂移
    _src = open(os.path.join(BASE, "tools", "judge_contract.py"), encoding="utf-8").read()
    _mp = os.path.join(BASE, "tools", "_mut_jc_drift.py")
    try:
        _mut = _src.replace('"verdict": ("E_ABI_DRIFT_NONE" if a == b else "E_ABI_DRIFT")',
                            '"verdict": "E_ABI_DRIFT_NONE"', 1)
        open(_mp, "w", encoding="utf-8").write(_mut)
        _sp2 = _iu.spec_from_file_location("jcm", _mp)
        _jcm = _iu.module_from_spec(_sp2)
        _sp2.loader.exec_module(_jcm)
        _jcm.PINNED_AT_COMMIT = "f966a0c7"
        ck("⑧-6 变异（漂移判定恒为无）⇒ 对 f966a0c7 也报无漂移 ⇒ ⑧-2 的绿由比较产生",
           _mut != _src and _jcm.abi_drift().get("verdict") == "E_ABI_DRIFT_NONE"
           and _jcm.abi_drift().get("count_added", 0) > 0,
           _jcm.abi_drift().get("verdict"))
    finally:
        if os.path.exists(_mp):
            os.unlink(_mp)

    print("\n判据：✅%d ❌%d" % (OK, FAIL))
    print(json.dumps({"judge_ok": FAIL == 0, "cases_ok": OK, "cases_fail": FAIL,
                      "subject": "tools/judge_contract.py@abi-scope",
                      "measured": {"current_abi": d.get("current"),
                                   "outside_rows": (d.get("outside_rows") or {}).get("count")},
                      "by": {"tool": os.path.basename(__file__)}}, ensure_ascii=False))
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
