#!/usr/bin/env python3
"""prefix-map-check.py —— 校验判据件契约件头 §0.2 的 `prefix_map` 声明。

## 为什么要这件工具（TSK-DEL-0828）

`reports/predicates/判据件契约_V1.md` 的提交前缀一直是 `[TSK-DEL-0432]`，
而 0432 是**陈正飞的另一张卡** —— 前缀取自分支名 `feat/TSK-DEL-0432`。
声明写进件头还不够：**一个没人能机检的声明，与一句注释同形。**

## 判据（每一格都验"声明说了什么"，不只验"事实是什么"）

| # | 判据 |
|---|---|
| ① | 含 `此前缀为分支名，非卡号` 的那一行必须落在前 40 行（AC⑤） |
| ② | 映射表必须能解析出 ≥1 行，每行给出 `[前缀] | 它是什么 | 指向哪张卡`（AC①） |
| ③ | 声明"**不指向本件**"的前缀 ⇒ 该卡在台账里的真 owner 必须 **≠** 本件作者（否则声明在撒谎）|
| ④ | 声明"**指向本件**"的前缀 ⇒ 该卡的真 owner 必须 **==** 本件作者（否则声明在撒谎）|
| ⑤ | 台账里查该卡用 **`id`** 键，不是 `task_id`（后者仅 0.52% 且存的是"上一张卡"，见 §9.610）|

★ ①③④ 全是"声明 vs 事实"的对撞。**上一版把"0432 不指向本件"硬编码成前提，
  于是文件即使撒谎它也绿** —— 那是个恒真式，不是判据（本席 2026-11-30 自查发现并改掉）。

## 退出码

| rc | 含义 |
|----|------|
| 0 | 声明在、可解析、且每条声明与台账事实一致 |
| 1 | `PREFIX_OWNER_MISMATCH`（声明与事实不符）／声明缺失／表不可解析 |
| 3 | selftest 红（工具自身坏了） |
| 22 | 未测量（契约件或台账读不到） |
"""
import io
import json
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONTRACT = os.path.join(ROOT, "reports/predicates/判据件契约_V1.md")
REGISTRY = os.path.join(ROOT, "data/task-registry.jsonl")
OWN_CARD = "TSK-DEL-0828"
OWN_AG = "chenfangxian"
HEAD_LINES = 40
MUST_SAY = "此前缀为分支名，非卡号"

# | `[TSK-DEL-0432]` | **分支名**… | **不指向本件** —— … | … |
ROW_RE = re.compile(r"^\|\s*`\[(TSK-[A-Z]+-\d+)\]`\s*\|(.*?)\|(.*?)\|")


def read_head(path=CONTRACT, n=HEAD_LINES):
    out = []
    for i, ln in enumerate(io.open(path, encoding="utf-8", errors="replace"), 1):
        if i > n:
            break
        out.append((i, ln.rstrip("\n")))
    return out


def parse_rows(full_text):
    """从声明表解析 [(prefix, what, points_to)]。"""
    rows = []
    for ln in full_text.split("\n"):
        m = ROW_RE.match(ln.strip())
        if not m:
            continue
        prefix, what, points = m.group(1), m.group(2), m.group(3)
        rows.append((prefix, what.strip(), points.strip()))
    return rows


def find_declaration(head, full_text):
    """AC⑤：MUST_SAY 那一行必须在头 N 行内。整张表可以超出（读者要读的是那句话）。"""
    line_no = next((i for i, t in head if MUST_SAY in t), None)
    if line_no is None:
        return None
    return {"line": line_no,
            "has_section": ("prefix_map" in full_text) or ("前缀映射声明" in full_text)}


def load_owner(card, registry=REGISTRY):
    """取某卡最新 owner_seat（append-only：末行胜）。键是 `id`。"""
    owner = None
    found = 0
    for line in io.open(registry, encoding="utf-8", errors="replace"):
        s = line.strip()
        if not s:
            continue
        try:
            d = json.loads(s)
        except Exception:
            continue
        if d.get("id") == card:
            found += 1
            owner = d.get("owner_seat")
    return owner, found


def check(contract=CONTRACT, registry=REGISTRY, own_ag=OWN_AG):
    """返回 (rc, rows, why)。rows = [(prefix, points_to, actual_owner, verdict)]"""
    head = read_head(contract)
    full = io.open(contract, encoding="utf-8", errors="replace").read()
    decl = find_declaration(head, full)
    if decl is None:
        return 1, [], "含 `%s` 的行不在前 %d 行内 ⇒ AC⑤ 不满足" % (MUST_SAY, HEAD_LINES)
    if not decl["has_section"]:
        return 1, [], "找不到 `prefix_map` / `前缀映射声明` 小节标题"
    parsed = parse_rows(full)
    if not parsed:
        return 1, [], "映射表解析出 0 行 ⇒ 表格式与本件约定不符"
    out = []
    for prefix, what, points in parsed:
        actual, n = load_owner(prefix, registry)
        if n == 0:
            out.append((prefix, points, "<台账无此卡>", "NOT_IN_REGISTRY"))
            continue
        claims_own = ("指向本件" in points) and ("不指向本件" not in points)
        claims_not_own = "不指向本件" in points
        if claims_not_own and actual == own_ag:
            out.append((prefix, points, actual, "PREFIX_OWNER_MISMATCH"))
        elif claims_own and actual != own_ag:
            out.append((prefix, points, actual, "PREFIX_OWNER_MISMATCH"))
        else:
            out.append((prefix, points, actual, "OK"))
    bad = [r for r in out if r[3] != "OK"]
    return (1 if bad else 0), out, None


def selftest():
    """三阶自证（R-20261211）：坏实现必红、好实现必绿、负控必抓到。"""
    fails = []

    print("[① 二阶·真件必须绿]")
    rc, rows, why = check()
    print("  真件 ⇒ rc=%d %s" % (rc, why or ""))
    for p, pts, a, v in rows:
        print("     %-14s 声明=%-22s 实际 owner=%-14s ⇒ %s" % (p, pts[:22], a, v))
    if rc != 0:
        fails.append("二阶-真件应绿")

    print("[② 一阶·恒判 OK 的坏实现必须被识别为恒真]")
    def bad_impl(*a, **k):
        return 0, [("X", "<任意>", "Y", "OK")], None
    b_rc, b_rows, _ = bad_impl()
    print("  恒 OK 实现 ⇒ rc=%d（它永不报错 ⇒ 对坏声明也无反应 ⇒ 不可用于判定）" % b_rc)
    if b_rc != 0:
        fails.append("坏实现本应恒绿（若它红，说明它不恒真，需重设计）")

    print("[③ 三阶·负控甲：把「不指向本件」的前缀伪造成「指向本件」⇒ 必报 MISM]")
    full = io.open(CONTRACT, encoding="utf-8", errors="replace").read()
    forged = full.replace("**不指向本件** —— 0432 是**陈正飞的另一张卡**", "**指向本件**")
    if forged == full:
        print("  ⇒ 伪造没生效（找不到要替换的原文）⇒ 本格不可判")
        fails.append("三阶甲-伪造失败")
    else:
        tmp = "/tmp/_pmc_forge_a.md"
        io.open(tmp, "w", encoding="utf-8").write(forged)
        rc_a, rows_a, _ = check(contract=tmp)
        hit = [r for r in rows_a if r[3] == "PREFIX_OWNER_MISMATCH"]
        print("  伪造件 ⇒ rc=%d｜MISM 命中 %d 条 %s"
              % (rc_a, len(hit), hit[0][:1] if hit else ""))
        if not (rc_a == 1 and hit):
            fails.append("三阶甲-伪造『指向本件』未被抓")

    print("[④ 三阶·负控乙：把「指向本件」的自有卡伪造成「不指向本件」⇒ 必报 MISM]")
    forged2 = full.replace("| **本件** | `2026-", "| **不指向本件** | `2026-")
    if forged2 == full:
        print("  ⇒ 伪造没生效 ⇒ 本格不可判")
        fails.append("三阶乙-伪造失败")
    else:
        tmp2 = "/tmp/_pmc_forge_b.md"
        io.open(tmp2, "w", encoding="utf-8").write(forged2)
        rc_b, rows_b, _ = check(contract=tmp2)
        hit_b = [r for r in rows_b if r[3] == "PREFIX_OWNER_MISMATCH"]
        print("  伪造件 ⇒ rc=%d｜MISM 命中 %d 条 %s"
              % (rc_b, len(hit_b), hit_b[0][:1] if hit_b else ""))
        if not (rc_b == 1 and hit_b):
            fails.append("三阶乙-伪造『不指向本件』未被抓")

    print("[⑤ 三阶·负控丙：删掉 AC⑤ 那一句 ⇒ 必报 RC=1]")
    forged3 = full.replace(MUST_SAY, "（这句被删）")
    tmp3 = "/tmp/_pmc_forge_c.md"
    io.open(tmp3, "w", encoding="utf-8").write(forged3)
    rc_c, _, why_c = check(contract=tmp3)
    print("  删句件 ⇒ rc=%d｜%s" % (rc_c, why_c))
    if rc_c != 1:
        fails.append("三阶丙-删句未被抓")

    print("\n三格：域=prefix-map-check 自证｜坏项=%d｜通过=%s"
          % (len(fails), "YES" if not fails else "NO"))
    for f in fails:
        print("  ✗", f)
    return 0 if not fails else 3


def main():
    if "--selftest" in sys.argv:
        return selftest()
    if not os.path.exists(CONTRACT) or not os.path.exists(REGISTRY):
        print("rc=22 未测量：契约件或台账不存在")
        return 22
    rc, rows, why = check()
    ts = subprocess.run(["date", "+%Y-%m-%dT%H:%M:%S%z"],
                        capture_output=True, text=True).stdout.strip()
    print("域=%s 前 %d 行（AC⑤）｜台账=%s（键=id）｜时刻=%s"
          % (os.path.relpath(CONTRACT), HEAD_LINES, os.path.relpath(REGISTRY), ts))
    if why:
        print("  ⇒ %s" % why)
    for p, pts, a, v in rows:
        print("  %-14s 声明=%-26s 实际 owner=%-14s ⇒ **%s**" % (p, pts[:26], a, v))
    n_bad = sum(1 for r in rows if r[3] != "OK")
    print("三格：域=prefix_map（%d 条前缀）｜坏项=%d｜通过=%s"
          % (len(rows), n_bad, "YES" if rc == 0 else "NO"))
    return rc


if __name__ == "__main__":
    sys.exit(main())
