#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""verify-tr2-decomp.py —— TR2 分解件（OR→FT→SR）的机械校验。

为什么需要（2026-11-30T02:2x，陈方端交 13566fea 后我逐行复核）：
  39 条 SR 里 **7 条没有取数命令**（写「同上用例」或只写断言），而这份文档的口径是
  「每条 SR 必须能指认成员」。7 条不满足时文档仍然"看起来完整"——**没有人会红**。
  这与 TR1 那格（三份清单没门禁读）是同族：交付件进了仓库，判据没跟上。

判据（三条，全部机械）
  ① 每条 SR 行必须自带命令（反引号内的可执行片段）**或**显式写「复用 SR-xxx」（指名，不许「同上」）
  ② 每条 FT 的验收句必须含可执行关键词（命令/rc=/条/grep/实测）
  ③ OR→FT 与 FT→OR 双向无空挂：§2 表里出现的 OR 必须都在输入 OR 清单里；
     每个输入 OR 至少映射一个 FT；每个被引用的 FT 必须在本文件出现名字（新定义或在"已有"一列）

rc：0 全绿｜3 有发现｜22 未测到（文件/输入缺失）
★ 只判形态，不判语义（命令能否证明该 SR 是人的活）。
"""
import argparse, json, os, re, subprocess, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_DOC = os.path.join(ROOT, "docs/ipd/TR2/OR-FT-SR分解_基础设施_调度_闭环_V1_陈方端_20261130.md")
OR_FILES = ["docs/ipd/TR1/ors-dsh-infra.json", "docs/ipd/TR1/ors-task-sched.json", "docs/ipd/TR1/ors-task-closure.json"]

SR_RE = re.compile(r"SR-[A-Z0-9-]+")
FT_RE = re.compile(r"FT-[A-Z0-9][A-Z0-9-]*")
OR_ROW_RE = re.compile(r"^\|\s*(OR-[A-Z0-9-]+)")
REUSE_RE = re.compile(r"复用\s*(SR-[A-Z0-9-]+)")
# 相对指代：这些词出现在 SR 行里且没有命令 ⇒ 判红（"同上"在表格里换个人读不出来）
RELATIVE = ("同上", "见上", "同前", "如上")
# 行内的"可执行片段"：反引号内的东西算；另有裸命令形态也算
CMD_INLINE = re.compile(r"`[^`]{2,}`")


def _rows(text):
    return [l for l in text.splitlines() if l.strip().startswith("|")]


def _cols(line):
    return [c.strip() for c in line.strip().strip("|").split("|")]


def check_doc(path, or_ids):
    issues = []
    text = open(path, encoding="utf-8").read()
    rows = _rows(text)

    # ① SR 行：命令 or 指名复用
    sr_rows, sr_ids = [], set()
    for l in rows:
        m = SR_RE.search(l)
        if not m:
            continue
        sid = m.group(0)
        sr_ids.add(sid)
        sr_rows.append((sid, l))
        has_cmd = bool(CMD_INLINE.search(l))
        reuse = REUSE_RE.search(l)
        rel = [w for w in RELATIVE if w in l]
        if not has_cmd and not reuse:
            issues.append("SR %s：没有取数命令%s" % (sid, ("，且用了相对指代「%s」" % rel[0]) if rel else ""))
        elif rel and not has_cmd:
            issues.append("SR %s：用「%s」代替命令（相对指代不可复算）" % (sid, rel[0]))

    # ② FT 验收面：**只在有「验收」列的表里判**（§2 总表是"一句话描述"，不是验收句）。
    #    ★ 2026-11-30T02:3x 第一版把 §2 描述行当验收句 ⇒ 连报 10 条"全是形容词"，全是我的误报。
    ft_ids = set()
    for l in rows:
        c = _cols(l)
        if not c:
            continue
        for f in FT_RE.findall(" ".join(c)):
            ft_ids.add(f)
    ft_seen_in_accept, ft_accept_weak = set(), set()
    in_accept_table = False
    for l in rows:
        c = _cols(l)
        if c and any("验收" in x for x in c):
            in_accept_table = True
            continue
        if not l.strip().startswith("|"):
            in_accept_table = False
            continue
        if not in_accept_table or not c:
            continue
        m = FT_RE.search(" ".join(c))
        if not m:
            continue
        ft_seen_in_accept.add(m.group(0))
        if not re.search(r"`[^`]+`|rc=|\bgrep\b|实测|条|≠|≥|≤", l):
            ft_accept_weak.add(m.group(0))
    # 只在"文档里有验收表"时启用这一判据；没有验收列说明本文件不承担验收面（不硬判）
    if ft_seen_in_accept:
        # ★ 去重：FT 的验收面由它的 SR 行承担。若该 FT **至少有一条** SR 带命令，
        #   就不再把 FT 判红（否则同一缺陷会以 FT 和 SR 两种名义各红一次 ⇒ 计数虚高）。
        strong_ft = set()
        for l in rows:
            if not SR_RE.search(l):
                continue
            c = _cols(l)
            if len(c) >= 2 and FT_RE.search(c[1]) and re.search(r"`[^`]+`|rc=|\bgrep\b|实测|≠|≥|≤", l):
                strong_ft.add(FT_RE.search(c[1]).group(0))
        for f in sorted(ft_accept_weak - strong_ft):
            issues.append("FT %s：该 FT 下所有验收行都无命令/无阈值（全是形容词）" % f)

    # ③ OR ↔ FT 双向
    mapped_or = set()
    for l in rows:
        m = OR_ROW_RE.match(l)
        if not m:
            continue
        oid = m.group(1)
        mapped_or.add(oid)
        if oid not in or_ids:
            issues.append("OR %s：在 TR2 表里出现，但不在输入 OR 清单里（凭空造 OR）" % oid)
        if not FT_RE.search(l):
            issues.append("OR %s：一个 FT 都没映射（空挂）" % oid)
    for oid in sorted(or_ids - mapped_or):
        issues.append("OR %s：输入 OR 在 TR2 里没有对应行（漏分解）" % oid)

    return {
        "sr_n": len(sr_ids),
        "ft_n": len(ft_ids),
        "or_mapped": len(mapped_or),
        "or_input": len(or_ids),
        "issues": issues,
    }


def load_or_ids():
    ids = set()
    missing = []
    for rel in OR_FILES:
        p = os.path.join(ROOT, rel)
        if not os.path.exists(p):
            missing.append(rel)
            continue
        d = json.load(open(p, encoding="utf-8"))
        for o in d.get("ors") or []:
            if o.get("orId"):
                ids.add(o["orId"])
    return ids, missing


FT_TABLE = "tools/ft-bidirectional-table.py"


def call_ft_table(files=None):
    """调用他件的 ft 归属判据（**不复制量法**）。返回 {rc, summary, bad}。

    rc 语义直接沿用他件：0 = 全绿；3 = 有发现；其它（含 2/22/异常）= 未测到。
    ★ 缺件/超时/解析失败 ⇒ rc=None，由调用方映射成 22，绝不映射成 0。
    """
    cmd = [sys.executable, FT_TABLE, "--dir", "docs/ipd/TR1/"]
    if files:
        cmd += ["--files", ",".join(files)]
    try:
        q = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, timeout=120)
    except Exception as e:                     # noqa: BLE001 — 任何异常都必须是"未测到"
        return {"rc": None, "why": "调用失败：%s" % e}
    out = (q.stdout or "") + (q.stderr or "")
    summary, bad = None, None
    for line in out.splitlines():
        if line.startswith("[summary]"):
            summary = line.replace("[summary]", "").strip()
        elif line.startswith("E_"):
            bad = (bad + "；" if bad else "") + line.strip()
    return {"rc": q.returncode, "summary": summary, "bad": bad}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--doc", default=DEFAULT_DOC)
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    if not os.path.exists(a.doc):
        print("rc=22 未测到：%s 不存在" % a.doc)
        return 22
    or_ids, missing = load_or_ids()
    if not or_ids:
        print("rc=22 未测到：输入 OR 清单读不到（缺 %s）" % missing)
        return 22
    r = check_doc(a.doc, or_ids)
    # ★ 2026-11-30T08:0x（陈方端 §四，选 B：**调用而不是复制**）
    #   ft 归属域的量法只许有一份实现（tools/ft-bidirectional-table.py）。
    #   这里只消费它的 rc 与 summary 行，不复制它的字段/位置/域三件。
    #   rc 映射是硬的：0 绿 / 3 红 / **其它一律 22（未测到），不许当绿** —— 否则工具崩了会静默变绿。
    ext = call_ft_table()
    r["ft_table"] = ext
    if ext.get("rc") not in (0, 3):
        print("rc=22 未测到：ft 归属判据没跑成（rc=%s）—— 不许当绿" % ext.get("rc"))
        return 22
    if ext.get("rc") == 3:
        r["issues"].append("ft 归属域红：%s｜%s" % (ext.get("summary") or "?", ext.get("bad") or "见工具输出"))
    rc = 3 if r["issues"] else 0
    if a.json:
        print(json.dumps(dict(r, rc=rc, doc=os.path.basename(a.doc)), ensure_ascii=False, indent=1))
    else:
        print("SR %d｜FT %d｜OR 映射 %d/%d｜发现 %d"
              % (r["sr_n"], r["ft_n"], r["or_mapped"], r["or_input"], len(r["issues"])))
        for i in r["issues"][:20]:
            print("   ✗", i)
        print("rc=%d｜%s" % (rc, "有发现（逐条见上）" if rc else "全绿"))
    return rc


if __name__ == "__main__":
    sys.exit(main())
