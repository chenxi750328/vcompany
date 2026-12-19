#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ft-trace-export.py — FT 证据导出 / 校验（FT-TRACE-EXPORT-001）

契约真源：docs/ipd/TR2/FT-TRACE-EXPORT-001-字段契约_V1_架构席.md
  §一 20 行字段表（必 15 / 选 5）
  §二 落点 reports/ft-trace-export.jsonl，键 (ft_id, evidence_ref)，末行胜，append-only
  §三 缺项三态 delivered / undelivered / none_declared（0 行 ⇒ 必须写 none_declared 行）
  §四 rc_namespace=judge：0 通过 / 1 判据自身坏 / 2 无法断言 / 3 有发现 / 4 需人判
  §五 门禁调用：--check --in … --registry … --ft-source … --out -

作者：陈方端（syseng）｜2026-11-30

schema_digest 的算法（**必须现算，禁止手写常数**）：
  取 FIELD_SPEC 里**声明顺序**的字段名，用单个换行符 "\n" 连接，sha256 取前 12 位十六进制。
  复现：python3 tools/ft-trace-export.py --print-digest
  说明：契约表里 #14 单元格写着三列（subject / object / predicate）、#15 写着两列
  （source_line / source_text），故"20 行"对应 **23 个字段名**；本工具按 23 个名字现算并声明。
"""

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
from datetime import datetime

EXPORT_SCHEMA = "ft-trace-export/v1"

# (字段名, 是否必填) —— 顺序 = 契约表 §一 的声明顺序（#14/#15 展开为独立字段名）
FIELD_SPEC = [
    ("export_schema", True),    # 1
    ("ft_id", True),            # 2
    ("or_id", True),            # 3
    ("sr_id", True),            # 4
    ("task_id", True),          # 5
    ("evidence_ref", True),     # 6
    ("gate_rc", True),          # 7
    ("gate_tool", True),        # 8
    ("ts", True),               # 9
    ("lineage_status", True),   # 10
    ("delivery", True),         # 11
    ("consumer", True),         # 12
    ("observed", False),        # 13
    ("subject", False),         # 14
    ("object", False),
    ("predicate", False),
    ("source_line", False),     # 15
    ("source_text", False),
    ("supersedes", False),      # 16
    ("ag_id", True),            # 17
    ("ttl_class", False),       # 18
    ("export_run_id", True),    # 19
    ("schema_digest", True),    # 20
]
REQUIRED = [n for n, r in FIELD_SPEC if r]
DELIVERY = ("delivered", "undelivered", "none_declared")
LINEAGE = ("fresh", "legacy", "backfilled", "n/a")

# 负控 ④ 的落地：本模块**不持有** digest 常数。下面这个变量只允许是 None；
# 谁把它改成字面量，--selftest / --check 会立刻 rc=1（判据不能靠作者诚实）。
LITERAL_DIGEST = None


# 契约件（架构席的件，本工具只读）：值 = sha256("\n".join(每行第 2 个单元格，去首尾空白与首尾反引号、保留内部反引号))[:12]
CONTRACT_PATH = "docs/ipd/TR2/FT-TRACE-EXPORT-001-字段契约_V1_架构席.md"
# 架构席原文写的值。**它是可复算的**（见 script_digest），不是手抄常数：
#   2026-11-30T06:4x 实测：按上述口径得 fabda95b2bf3，与该文一致；
#   换个口径（保留反引号 / 去掉全部反引号与空格 / 只用 23 个实现字段名）各得不同值，
#   所以"算不出来"从来不是值错，是**域不同**。
CONTRACT_DIGEST = "fabda95b2bf3"


def schema_digest():
    """实现侧 digest：23 个字段名（导出物的实际字段集），"\n" 连接，sha256[:12]。"""
    return hashlib.sha256("\n".join(n for n, _ in FIELD_SPEC).encode("utf-8")).hexdigest()[:12]


def _count_cells(path=CONTRACT_PATH):
    """只数"选择规则命中几行"，不参与取数（切片只能展示，不能取数）。"""
    import re as _re
    txt = _contract_text(path)
    if txt is None:
        return -1
    return sum(1 for ln in txt.split("\n") if _re.match(r"^\|\s*\d+\s*\|", ln))


def _contract_text(path=CONTRACT_PATH):
    try:
        return open(path, encoding="utf-8").read()
    except OSError:
        return None


def contract_digest(path=CONTRACT_PATH):
    """**行级单元格原文口径**：取首列为数字的行（表头与分隔行不算）的第 2 单元格，
    去首尾空白 → 去首尾反引号（保留内部）→ 保留空格 → 换行连接 → sha256[:12]。

    实测 = fabda95b2bf3。两个判断**同时成立**（架构席 §9.524）：
      · 它**是** bug 的副产品（作者的 strip 只去首尾反引号，第14/15行内部反引号留在"名字"里）；
      · 它**可复算** —— 一个 bug 只要被同样重犯一次，它就稳定可复算。
    ⇒ **可复算 ≠ 合法**：本口径**不是**契约的规范口径（规范 = ```json field_names``` 23 名 ⇒ ff757e31d9fa）。"""
    import re as _re
    txt = _contract_text(path)
    if txt is None:
        return None
    cells = []
    for line in txt.split("\n"):
        line = line.strip()
        if not _re.match(r"\|\s*\d+\s*\|", line):
            continue
        parts = line.strip("|").split("|")
        if len(parts) >= 2:
            cells.append(parts[1].strip().strip("`"))
    if not cells:
        return None
    return hashlib.sha256("\n".join(cells).encode("utf-8")).hexdigest()[:12]


def canon_names(path=CONTRACT_PATH):
    """契约里的机读规范清单：```json field_names [ … ]```。没有 ⇒ None（= 口径未定义）。"""
    import json as _json
    import re as _re
    txt = _contract_text(path)
    if txt is None:
        return None
    m = _re.search(r"json field_names\s*\n\s*(\[[^\]]*\])", txt)
    if not m:
        return None
    try:
        return _json.loads(m.group(1))
    except _json.JSONDecodeError:
        return None


def _err(code):
    print(code, file=sys.stderr)


def _load_jsonl(path):
    rows = []
    with open(path, encoding="utf-8") as fh:
        for ln, line in enumerate(fh, 1):
            line = line.strip()
            if not line:
                continue
            try:
                rows.append((ln, json.loads(line)))
            except json.JSONDecodeError as exc:
                raise ValueError(f"{path}:{ln} 不是合法 JSON：{exc}") from exc
    return rows


def _load_fts(ft_source):
    """从 TR2 目录解析 FT 编号 → 有无定义。"""
    fts = set()
    if not os.path.isdir(ft_source):
        return fts
    pat = re.compile(r"\bFT-(?:\d{2}|[A-Z0-9]+(?:-[A-Z0-9]+)+)\b")
    for name in sorted(os.listdir(ft_source)):
        if not name.endswith(".md"):
            continue
        with open(os.path.join(ft_source, name), encoding="utf-8", errors="ignore") as fh:
            fts.update(m.rstrip("-") for m in pat.findall(fh.read()))
    return fts


def _load_ors(ft_source):
    ors = set()
    tr1 = os.path.join(os.path.dirname(ft_source.rstrip("/")), "TR1")
    if os.path.isdir(tr1):
        for name in sorted(os.listdir(tr1)):
            if not name.endswith(".json"):
                continue
            try:
                data = json.load(open(os.path.join(tr1, name), encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            for o in data.get("ors", []) or []:
                if isinstance(o, dict) and o.get("orId"):
                    ors.add(o["orId"])
    return ors


def _load_srs(ft_source):
    srs = set()
    if not os.path.isdir(ft_source):
        return srs
    pat = re.compile(r"\bSR-[A-Z0-9-]+-\d{2}\b")
    for name in sorted(os.listdir(ft_source)):
        if name.endswith(".md"):
            with open(os.path.join(ft_source, name), encoding="utf-8", errors="ignore") as fh:
                srs.update(pat.findall(fh.read()))
    return srs


def _registry_ids(path):
    ids = set()
    if not path or not os.path.exists(path):
        return ids
    with open(path, encoding="utf-8", errors="ignore") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                o = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(o, dict) and o.get("id"):
                ids.add(o["id"])
    return ids


def _as_of(rows):
    """末行胜：同 (ft_id, evidence_ref) 取 ts 最大者。"""
    best = {}
    for ln, r in rows:
        key = (r.get("ft_id"), r.get("evidence_ref"))
        prev = best.get(key)
        if prev is None or str(r.get("ts") or "") >= str(prev[1].get("ts") or ""):
            best[key] = (ln, r)
    return best


def check(inp, registry, ft_source):
    if LITERAL_DIGEST is not None:
        _err("E_SCHEMA_DIGEST_LITERAL: 代码里出现手写 digest 常数（契约 §五 负控 ④）")
        return 1
    try:
        rows = _load_jsonl(inp)
    except (OSError, ValueError) as exc:
        _err(f"UNJUDGEABLE:DATA_MISSING {exc}")
        return 2
    if not rows:
        _err(f"UNJUDGEABLE:DATA_MISSING {inp} 为空（0 行不许当 0 问题）")
        return 2

    digest = schema_digest()
    fts = _load_fts(ft_source)
    ors = _load_ors(ft_source)
    srs = _load_srs(ft_source)
    tasks = _registry_ids(registry)

    findings = []          # rc=3
    human = []             # rc=4
    non_delivered = 0

    for ln, r in rows:
        # ① 结构闸：digest / 版本（判据自身坏 ⇒ rc=1）
        if r.get("schema_digest") != digest:
            _err(f"E_SCHEMA_DIGEST: 行{ln} 记 {r.get('schema_digest')!r} ≠ 现算 {digest!r}")
            return 1
        if r.get("export_schema") != EXPORT_SCHEMA:
            _err(f"E_SCHEMA_VERSION: 行{ln} export_schema={r.get('export_schema')!r} 本工具只认 {EXPORT_SCHEMA}")
            return 1

        # ② 必填
        for name in REQUIRED:
            if r.get(name) in (None, "", [], {}):
                findings.append(f"E_SCHEMA_MISSING:{name} 行{ln}")

        # ③ 枚举
        if r.get("delivery") not in DELIVERY:
            findings.append(f"E_SCHEMA_MISSING:delivery 行{ln} 取值 {r.get('delivery')!r} 不在 {DELIVERY}")
        if r.get("lineage_status") not in LINEAGE:
            human.append(f"E_LINEAGE_STATUS 行{ln} 取值 {r.get('lineage_status')!r} 不在 {LINEAGE}")

        # ④ 交付态统计 + consumer 自证
        if r.get("delivery") != "delivered":
            non_delivered += 1
            if r.get("delivery") == "none_declared" and not r.get("consumer"):
                findings.append(f"E_SCHEMA_MISSING:consumer 行{ln} none_declared 必须带理由")
        ag = str(r.get("ag_id") or "")
        cons = str(r.get("consumer") or "")
        targets = [c.strip() for c in re.split(r"[;；,，]", cons) if c.strip()]
        if ag and targets and all((ag in c) or (f"data/{ag}" in c) for c in targets):
            findings.append(f"E_CONSUMER_SELF:{ag} 行{ln} consumer 只指到作者本人")

        # ⑤ 血缘
        ft, orid, srid, tid = r.get("ft_id"), r.get("or_id"), r.get("sr_id"), r.get("task_id")
        # "n/a" 是契约的显式「无值」标记（lineage_status 同域），不参与血缘追溯
        _NA = {"n/a", "-", "none", ""}
        ft, orid, srid, tid = (None if v in _NA else v for v in (ft, orid, srid, tid))
        if ft and fts and ft not in fts:
            findings.append(f"E_LINEAGE_DANGLING:{ft} 行{ln}（TR2 分解表查不到）")
        if orid and ors and orid not in ors:
            findings.append(f"E_LINEAGE_DANGLING:{orid} 行{ln}（TR1 清单查不到）")
        if srid and srs and srid not in srs:
            findings.append(f"E_LINEAGE_DANGLING:{srid} 行{ln}（SR 表查不到）")
        if tid and tasks and tid not in tasks:
            findings.append(f"E_LINEAGE_DANGLING:{tid} 行{ln}（台账查不到）")

        # ⑥ ts 须在门禁之后（有 gate_ts 时才可判）
        gate_ts = r.get("gate_ts")
        if gate_ts and str(r.get("ts") or "") < str(gate_ts):
            findings.append(f"E_TS_BEFORE_GATE 行{ln} ts={r.get('ts')} < gate_ts={gate_ts}")

    # ⑦ 0 行必须声明：TR2 里每个 FT 都要有行（末行胜后）
    if fts:
        covered = {r.get("ft_id") for _, r in _as_of(rows).values()}
        for ft in sorted(fts - covered):
            findings.append(f"E_EVIDENCE_ABSENT:{ft}（导出物 0 行且无 none_declared 声明）")

    # 分母先行（CTO 2026-11-30T03:53 口径：判据的输出里，分母比结论更早暴露错误）
    _cov = {r.get("ft_id") for _, r in _as_of(rows).values() if r.get("ft_id")}
    print(f"[summary] rows={len(rows)}｜ft_expected={len(fts)}｜ft_covered={len(_cov & fts)}｜"
          f"ft_absent={len(fts - _cov)}｜delivered={len(rows) - non_delivered}｜non_delivered={non_delivered}",
          file=sys.stderr)
    for f in findings:
        _err(f)
    if non_delivered:
        _err(f"E_NON_DELIVERED:{non_delivered}")
    if human:
        for h in human:
            _err(h)
        return 4
    return 3 if findings else 0


def export(ft_source, registry, out, run_id, ag_id):
    """导出：TR2 里的每个 FT → 一条 none_declared 行（没有证据就明确声明）。

    真实证据来自 claims.jsonl / 台账；本版只做"绝不漏 FT"的骨架——
    没有证据的 FT 必须出行，否则 0 行会被读成 0 问题（契约 §三）。
    """
    digest = schema_digest()
    fts = sorted(_load_fts(ft_source))
    if not fts:
        _err(f"UNJUDGEABLE:DATA_MISSING {ft_source} 里解析不到任何 FT")
        return 2
    ts = datetime.now().astimezone().isoformat(timespec="seconds")
    lines = []
    for ft in fts:
        lines.append(json.dumps({
            "export_schema": EXPORT_SCHEMA,
            "ft_id": ft,
            "or_id": "n/a",
            "sr_id": "n/a",
            "task_id": "n/a",
            "evidence_ref": "none",
            "gate_rc": -1,
            "gate_tool": "tools/ft-trace-export.py",
            "ts": ts,
            "lineage_status": "n/a",
            "delivery": "none_declared",
            "consumer": "none:从未触及（导出器骨架，证据源未接入）",
            "ag_id": ag_id,
            "export_run_id": run_id,
            "schema_digest": digest,
        }, ensure_ascii=False))
    if out == "-":
        for ln in lines:
            print(ln)
    else:
        with open(out, "a", encoding="utf-8") as fh:
            for ln in lines:
                fh.write(ln + "\n")
    print(f"[export] FT={len(lines)} run_id={run_id} digest={digest} out={out}", file=sys.stderr)
    return 0


def selftest():
    """契约 §五 四条负控，一阶自证：坏夹具必须红，好夹具必须绿。"""
    import tempfile

    ok = True
    digest = schema_digest()

    # 守卫在场时（代码里有手写常数），后面的用例全部"未判"而不是"失败"——
    # 否则读者会把"被短路"读成"用例坏了"（陈方弦 2026-11-30T07:27 指出）。
    _lit = globals().get("LITERAL_DIGEST")
    if _lit is not None:
        print(f"  ⛔ 守卫在场：代码里有手写 digest 常数（{_lit}）")
        print("  ⬜ 其余 5 条用例**未判**（被守卫短路，非失败）——请去掉常数后重跑 --selftest")
        print("  ✅ 守卫本身有效：--check 会以 rc=1 拦下（E_SCHEMA_DIGEST_LITERAL）")
        print(f"\n自证：❌ 不可判（守卫在场，rc=1）")
        return 1

    def base(**kw):
        r = {
            "export_schema": EXPORT_SCHEMA, "ft_id": "FT-FIX-001", "or_id": "n/a",
            "sr_id": "n/a", "task_id": "n/a", "evidence_ref": "reports/x.txt:1",
            "gate_rc": 0, "gate_tool": "tools/x.py", "ts": "2026-11-30T04:00:00+08:00",
            "lineage_status": "fresh", "delivery": "delivered",
            "consumer": "陈小九-CTO", "ag_id": "chenfangduan",
            "export_run_id": "run-fix", "schema_digest": digest,
        }
        r.update(kw)
        return r

    ft_dir = tempfile.mkdtemp(prefix="ftsrc-")
    ft_src = os.path.join(ft_dir, "ft-fix.md")
    with open(ft_src, "w", encoding="utf-8") as fh:
        fh.write("| OR-X-001 | **FT-FIX-001** | x |\n")

    def run(rows, expect, label):
        nonlocal ok
        fd, path = tempfile.mkstemp(suffix=".jsonl")
        os.close(fd)
        with open(path, "w", encoding="utf-8") as fh:
            for r in rows:
                fh.write(json.dumps(r, ensure_ascii=False) + "\n")
        err = f"/tmp/ft-trace-expect-{label}.stderr"
        _stderr, sys.stderr = sys.stderr, open(err, "w", encoding="utf-8")
        try:
            rc = check(path, None, ft_dir)
        finally:
            sys.stderr.close()
            sys.stderr = _stderr
        txt = open(err, encoding="utf-8").read()
        good = rc == expect
        ok = ok and good
        print(f"  {'✅' if good else '❌'} {label}: rc={rc}（期望 {expect}）{'' if good else ' | ' + txt[:200]}")
        os.unlink(path)

    # 好夹具：先证明绿（否则后面的红不知在判什么）
    good_rows = [base()]
    fd, d = tempfile.mkstemp(suffix=".jsonl"); os.close(fd)
    with open(d, "w", encoding="utf-8") as fh:
        fh.write(json.dumps(good_rows[0], ensure_ascii=False) + "\n")
    _s, sys.stderr = sys.stderr, open("/tmp/ft-trace-good.stderr", "w")
    try:
        rc = check(d, None, ft_dir)
    finally:
        sys.stderr.close(); sys.stderr = _s
    good = rc == 0
    ok = ok and good
    print(f"  {'✅' if good else '❌'} 一阶正向：合法行必须 rc=0｜rc={rc}")
    os.unlink(d)

    # ① 删一个必填字段 ⇒ E_SCHEMA_MISSING + rc=3
    r1 = base(); r1.pop("gate_tool")
    run([r1], 3, "neg1-missing-field")

    # ② 改 schema_digest 一个字符 ⇒ rc=1（结构闸）
    bad = digest[:-1] + ("0" if digest[-1] != "0" else "1")
    run([base(schema_digest=bad)], 1, "neg2-digest-1char")

    # ③ consumer 改成作者本人 ⇒ E_CONSUMER_SELF + rc=3
    run([base(consumer="chenfangduan")], 3, "neg3-consumer-self")

    # ④ 手写 digest 常数 ⇒ rc=1
    global LITERAL_DIGEST
    LITERAL_DIGEST = "deadbeefcafe"
    run([base()], 1, "neg4-literal-digest")
    LITERAL_DIGEST = None

    # ⑤ 一个 FT 0 行 ⇒ E_EVIDENCE_ABSENT + rc=3
    with open(ft_src, "a", encoding="utf-8") as fh:
        fh.write("| OR-X-002 | **FT-FIX-002** | y |\n")
    run([base()], 3, "neg5-evidence-absent")
    import shutil; shutil.rmtree(ft_dir, ignore_errors=True)

    # ⑤ CONTRACT_DIGEST 只许影响判词、不许影响 rc（display-only，架构席 2026-11-30T09:2x 未核项）
    #    证明方式：把常数改成必错值 ⇒ --print-digest 仍 rc=0，但判词必须变"不可复算"。
    _tmpd = tempfile.mkdtemp(prefix="ftdisp-")
    _copy = os.path.join(_tmpd, "ft_trace_copy.py")
    _src = open(os.path.abspath(__file__), encoding="utf-8").read()
    _mut = _src.replace('CONTRACT_DIGEST = "fabda95b2bf3"', 'CONTRACT_DIGEST = "000000000000"', 1)
    open(_copy, "w", encoding="utf-8").write(_mut)
    _r = subprocess.run([sys.executable, _copy, "--print-digest"], capture_output=True, text=True)
    _out = _r.stdout + _r.stderr
    good5 = _r.returncode == 0 and "不可复算" in _out
    ok = ok and good5
    print(f"  {'✅' if good5 else '❌'} 负控⑥：改错 CONTRACT_DIGEST ⇒ 判词变「不可复算」但 rc 仍 0"
          f"（display-only，不参与门禁）｜rc={_r.returncode}")
    shutil.rmtree(_tmpd, ignore_errors=True)

    print(f"\n自证：{'✅ 全绿' if ok else '❌ 有红'}｜digest={digest}")
    return 0 if ok else 1


def main():
    ap = argparse.ArgumentParser(description="FT 证据导出 / 校验（FT-TRACE-EXPORT-001）")
    ap.add_argument("--check", action="store_true", help="校验导出物")
    ap.add_argument("--in", dest="inp", default="reports/ft-trace-export.jsonl")
    ap.add_argument("--registry", default="data/task-registry.jsonl")
    ap.add_argument("--ft-source", default="docs/ipd/TR2/")
    ap.add_argument("--out", default="-")
    ap.add_argument("--export", action="store_true", help="导出（无证据的 FT 写 none_declared 行）")
    ap.add_argument("--run-id", default=datetime.now().strftime("run-%Y%m%d-%H%M%S"))
    ap.add_argument("--ag", default="chenfangduan")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--print-digest", action="store_true")
    ap.add_argument("--print-matrix", action="store_true",
                    help="打印 table_cell_digest 的完备枚举（反引号 3 种 × 空格 2 种 = 6 档）——封闭词必须附枚举表")
    ap.add_argument("--print-fields", action="store_true",
                    help="打印 impl_digest 的域：23 个字段名（逐名逐序），供他人独立复算")
    a = ap.parse_args()
    if a.print_matrix:
        import re as _re
        txt = _contract_text()
        if txt is None:
            print("UNJUDGEABLE:契约件不可读", file=sys.stderr)
            return 2
        cells = [ln.split("|")[2].strip() for ln in txt.split("\n")
                 if _re.match(r"^\|\s*\d+\s*\|", ln)]
        print(f"域=首列是数字的行（^\\|\\s*\\d+\\s*\\|）的第2单元格｜本次命中 {len(cells)} 行"
              f"｜**完备枚举 = 反引号 3 种 × 空格 2 种 = 6 档**（封闭词必须附枚举表）")

        def _n(c, bt, sp):
            x = c.strip("`") if bt == "one" else (c.replace("`", "") if bt == "all" else c)
            return x.replace(" ", "") if sp == "drop" else x

        for bt, btl in (("one", "各去一"), ("all", "去全部"), ("keep", "全留")):
            for sp, spl in (("keep", "留空格"), ("drop", "去空格")):
                v = hashlib.sha256("\n".join(_n(c, bt, sp) for c in cells).encode()).hexdigest()[:12]
                mark = "  ← 基线（契约声明值）" if (bt, sp) == ("one", "keep") else ""
                print(f"  反引号={btl:4s}／{spl:3s} ⇒ {v}{mark}")
        print("判据｜**只换一处**才可归因：反引号与空格同时换 ⇒ 值当然变，但归因断掉。")
        return 0
    if a.print_fields:
        names = [n for n, _ in FIELD_SPEC]
        print(f"域=实现字段集（FIELD_SPEC），共 {len(names)} 名｜归一化=逐名不排序/不改大小写/不去空格/换行连接")
        for i, n in enumerate(names, 1):
            print(f"  {i:2d}. {n}")
        print("现算命令（他人独立复算，不依赖本工具的 digest 代码）= "
              "python3 tools/ft-trace-export.py --print-fields | "
              "sed -n 's/^ *[0-9][0-9]*\\. //p' | "
              "python3 -c \"import sys,hashlib;"
              "d=sys.stdin.read().rstrip(chr(10));"
              "print(hashlib.sha256(d.encode()).hexdigest()[:12])\"")
        print(f"值 = {schema_digest()}｜复算方式 = 把上面 23 名按此顺序以 \\n 连接后 sha256[:12]")
        return 0
    if a.print_digest:
        print(f"impl_digest｜域=23 实现字段名｜归一化=逐名不排序/不改大小写/不去空格/换行连接 = {schema_digest()}")
        cd = contract_digest()
        _n = _count_cells()
        print(f"table_cell_digest｜域=选择规则「首列是数字的行（^\\|\\s*\\d+\\s*\\|）的第2单元格」"
              f"｜本次命中 {_n} 行（**20 是本次计数、不是规则**：换一份表这个数自己会变）"
              f"｜归一化=去首尾空白→去首尾反引号(留内部)→保留空格→换行连接"
              f"｜契约声明 {CONTRACT_DIGEST}｜值 = {cd or 'UNREADABLE'}｜{'可复算' if cd == CONTRACT_DIGEST else '不可复算'}")
        print("判定｜本口径是否=契约规范口径 = **否**（规范口径 = 下方 ```json field_names``` 23 名块）"
              "｜可复算 ≠ 合法：一个 bug 只要被同样重犯一次，它就「可复算」")
        print("现算命令 = python3 tools/ft-trace-export.py --print-digest")
        cn = canon_names()
        if cn is None:
            print("canon_block = ABSENT（契约未定义字段名清单 ⇒ digest 口径不存在，作者须补）")
        else:
            same = cn == [n for n, _ in FIELD_SPEC]
            print(f"canon_block = {len(cn)} 名｜与实现逐名逐序 {'一致' if same else '不一致'}")
        return 0
    if a.selftest:
        return selftest()
    # ★ 2026-11-30T13:4x 自纠（arg-wiring-check.py 在我自己件上抓到）：`--check` 原来声明了却从不被读，
    #   因为"不导出就校验"是默认分支 ⇒ 开关是空壳。现在给它一个真实语义：与 --export 互斥。
    if a.check and a.export:
        print("E_ARG_CONFLICT:--check 与 --export 互斥（校验读已有导出物，导出生成新导出物）", file=sys.stderr)
        return 2
    if a.export:
        return export(a.ft_source, a.registry, a.out, a.run_id, a.ag)
    return check(a.inp, a.registry, a.ft_source)   # a.check 为真时即此路径（默认也是它）


if __name__ == "__main__":
    sys.exit(main())
