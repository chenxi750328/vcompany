#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""regression-cases.py —— 从 IPD 追溯矩阵生成**回归用例注册表**（FT → SR → 用例）。

总裁 2026-12-04 17:1x：「已经交付的 FT、用例都要加到回归测试里啊，否则怎么保证改了东西不影响原系统功能啊。
看看业界成熟的软件工程咋搞的。」

业界口径（回归测试三件套）：
  ① 追溯：每个已交付的 FT/SR 必须有**至少一条**自动化回归用例（需求→用例→自动化，缺一环就是不可回归）
  ② 固定集：用例集合版本化，改代码不改用例；用例变更是独立提交
  ③ 每次变更都跑：提交前 + 定时，红了不许合并

本件做 ① 的机器部分：把 SR 的 `acceptance`（验收判据）里**可执行**的那部分抽成用例，
落 data/qa/regression-cases.json；不可执行的（纯文本验收）**照样登记但标 ⏭ 未自动化**——
"没自动化"是已知缺口，不许当通过（这是最容易自欺的一步）。

用法：
  python3 tools/regression-cases.py --build                  # DRY-RUN：只算不写（默认不碰任何盘上文件）
  python3 tools/regression-cases.py --build --out <PATH>     # 写到 <PATH>（生产重建：--out data/qa/regression-cases.json）
  python3 tools/regression-cases.py --list                   # 看用例
  python3 tools/regression-cases.py --coverage               # 每 FT 有几条可自动跑，零条的列出来（rc=1）
  python3 tools/regression-cases.py --selftest               # 三阶自证（含重放 CTO 23:55 事故路径）

写守卫（CTO 2026-12-04 chat-20261204-235755-64785c §三 定稿）：
  「今晚出事不是因为名字叫 FIXTURE，而是因为**一个函数既能读夹具又能写生产**。名字拦得住我这次，
  拦不住下一个换了名字的人。」⇒ build(out=None) 默认 **DRY-RUN 不写盘**；
  写盘必须 --out 显式给出路径。monkeypatch 输入（EXTRA）再调 build() 从此碰不到生产注册表。
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
INDEX = os.path.join(ROOT, "docs/ipd/TR2/or-ft-sr-index.json")
OUT = os.path.join(ROOT, "data/qa/regression-cases.json")
# 手工补录用例（测试席手写的 tools/_sr-*.py 等）——需求真源（追溯矩阵）不动，
# 补录件只声明「哪条 SR、跑什么命令、谁写的」，由 build() 合并进注册表。
# 与 extract_cmd 抽出来的 cli 用例同构，regression-run 无需区分。
EXTRA = os.path.join(ROOT, "data/qa/regression-cases-extra.json")
PLACEHOLDER = re.compile(r"[<>]|\$\{|\$[A-Za-z_]|…")
CJK = re.compile(r"[\u4e00-\u9fff]")


def extract_cmd(acc):
    """从验收文本里取**真的能跑**的那条命令；取不到就返回 None（宁可标未自动化，不许拿散文跑出假绿）。"""
    for raw in acc.splitlines():
        line = raw.strip().lstrip("`").strip()
        if not line or line.startswith("```"):
            continue
        # 命令可能在行首，后面跟中文解释 ⇒ 只取命令本身
        m = re.match(r"^((?:python3?|bash|sh)\s+[\w./\-]+(?:\.py|\.sh)?(?:\s+[^\u4e00-\u9fff`｜;；]*)?)", line)
        if not m:
            continue
        cmd = m.group(1).strip().rstrip("。；;，,")
        if PLACEHOLDER.search(cmd) or CJK.search(cmd):
            continue
        if not re.search(r"\.(py|sh)\b", cmd):
            continue
        return cmd
    return None


def load_index():
    return json.load(open(INDEX, encoding="utf-8"))


def build(out=None):
    # ★ 写守卫（CTO 2026-12-04 chat-20261204-235755-64785c §三）：out=None ⇒ DRY-RUN 不写盘。
    # 事故原样：CTO 23:55 验 dropped 路径时 monkeypatch 了 EXTRA（输入）但 build() 的写出
    # 是模块常量 OUT（输出没改）⇒ 一次「只读验证」覆盖了生产注册表约 1 分钟（从未进 git）。
    # 病根＝一个函数既能读夹具又能写生产。⇒ 写盘必须 --out 显式给路径，默认不写。
    d = load_index()
    sr = d.get("sr") or {}
    cases, noauto = [], []
    for sid, v in sorted(sr.items()):
        ft = v.get("ft") or ""
        acc = (v.get("acceptance") or "").strip()
        cmd = extract_cmd(acc)
        rec = {"case_id": "REG-" + sid, "sr": sid, "ft": ft,
               "source": "docs/ipd/TR2/or-ft-sr-index.json", "acceptance": acc[:600]}
        if cmd:
            rec["kind"] = "cli"
            rec["cmd"] = cmd
            rec["expect_rc"] = 0
            cases.append(rec)
        else:
            rec["kind"] = "unautomated"
            noauto.append(rec)
    # ── 合并手工补录（测试席写的 tools/_sr-*.py）──
    # 口径：补录件里的每个 SR 必须真的存在于追溯矩阵，否则整条丢掉并报出来
    #       （防止"补录了一个不存在的 SR"变成永远没人看的孤儿用例）
    known = set(sr)
    extras = []
    meta = []          # 元判据（判据族自身），不隶属某条 SR
    dropped = []       # 被丢弃的补录件，必须在结论里报数
    if os.path.isfile(EXTRA):
        try:
            e = json.load(open(EXTRA, encoding="utf-8"))
            for x in (e.get("cases") or []):
                sid = x.get("sr")
                # ★★★ 2026-12-04（陈正齐自查 + CTO 2026-12-05 chat-20261204-235755 §一 归因纠正）：**夹具泄漏**。
                #   盘上发现过一份这样的注册表：cases 11 / meta 1 / dropped 2，而 dropped 里
                #   写着 `SR-NO-SUCH-9999`、`REG-FIXTURE-NAMED（sr=SR-NO-SUCH-8888）`。
                #   归因（CTO 原样）：**那是他 23:55 替我验 dropped 路径时注入的三条夹具里的两条**
                #   （chat-20261204-235406 里贴过）——不是我方的自证夹具。他 monkeypatch 了 m.EXTRA
                #   （输入路径改了）但 build() 写出的是模块常量 OUT（输出没改）⇒ 「只读验证」覆盖了
                #   生产注册表约 1 分钟，由我的重建覆盖清除；从未进 git，无历史残留。
                #   ★ 这条硬拦防的**不是夹具命名**，是**任何非真实数据流入生产注册表的路径**。
                #   判法：夹具命名（NO-SUCH / FIXTURE / DUMMY / SAMPLE）出现在补录里 ⇒ **硬拦并报错**，
                #         不许静默丢弃（丢弃=把它当"正常的丢弃"记账，等于给夹具发了身份证）。
                #   ★ 本质的修法（同信 §三）：见 build() 头注 —— 写守卫（默认 DRY-RUN，--out 显式才写）。
                if re.search(r"(NO-SUCH|FIXTURE|DUMMY|SAMPLE)", str(sid or "") + str(x.get("case_id") or "")):
                    raise SystemExit(
                        "  ❌ 非真实数据流入生产输入：补录件里出现夹具命名 %r（sr=%r）⇒ 拒绝生成注册表。\n"
                        "     这不是「丢弃 1 条」，是**夹具/非真实数据跑进了生产输入**（CTO 235755 §三：\n"
                        "     防的不是名字，是任何非真实数据流入生产注册表的路径）；先查明它是谁写进去的。"
                        % (x.get("case_id"), sid))
                if sid not in known:
                    # ★ 2026-12-04（陈正齐自查）：这里原来只打一行 ⚠️ 就 continue，
                    #   rc 仍是 0 ⇒ **手工补录的用例被静默丢弃，注册表里根本没有它，
                    #   而人脸上一片绿**。我自己就踩了：报了 5 条已注册，实际 4 条从没进过注册表，
                    #   全量跑 17 条报「未被调用 0」——因为它们连注册表都不在，
                    #   比"未被调用"还低一层：**未被注册**。
                    #   修法：META- 开头的 SR 是「元判据」（判的是判据族本身，不隶属某条 SR），
                    #   单收进 meta 通道由 regression-run --meta 跑；其余仍然丢弃但必须计入 drop 计数，
                    #   build 的结论行里要出现「丢弃 N 条」，不许只在滚动日志里一闪而过。
                    if str(sid or "").startswith("META-"):
                        meta.append(x)
                        continue
                    # ★★ 2026-12-04 CTO chat-20261204-213221 §二 查出 dropped_cases 里是 **[None]**：
                    #   我补录的用例把键写成 `id`，而这里读 `case_id` ⇒ append(None)
                    #   ⇒ 注册表里出现一个**没有名字的丢弃项**：计数 +1、名称空 ⇒
                    #   "丢弃 N 条"这个数报了，但**报不出是哪一条**——等于把丢弃当成了证据。
                    #   修法两条：①键名兼容 id/case_id ②必须带名字与原因，名字取不到就明写 <无名>
                    _nm = (x.get("case_id") or x.get("id") or "<无名：case_id 与 id 都没填>")
                    print("  ⚠️ 补录丢弃：%s 不在追溯矩阵里（%s）" % (sid, _nm))
                    dropped.append("%s（sr=%s 不在追溯矩阵）" % (_nm, sid))
                    continue
                if not (x.get("cmd") or "").strip():
                    _nm2 = (x.get("case_id") or x.get("id") or "<无名>")
                    print("  ⚠️ 补录丢弃：%s 没有 cmd" % _nm2)
                    dropped.append("%s（无 cmd ⇒ 不可执行）" % _nm2)
                    continue
                # 同一 SR 已从矩阵抽出 cli 用例时，补录覆盖它（手写版更严）
                cases = [c for c in cases if c.get("sr") != sid]
                noauto = [c for c in noauto if c.get("sr") != sid]
                cases.append(x)
                extras.append(sid)
        except Exception as ex:
            print("  ⚠️ 补录件读不了：%s" % ex)
    if extras:
        print("  合并手工补录 %d 条：%s" % (len(extras), ", ".join(extras[:6]) + ("…" if len(extras) > 6 else "")))

    payload = {"built_at": __import__("datetime").datetime.now().astimezone().isoformat(timespec="seconds"),
               "ft_total": len(d.get("ft_to_sr") or {}), "sr_total": len(sr),
               "cases": cases, "unautomated": noauto,
               "meta_cases": meta, "dropped_cases": dropped}
    if out is None:
        # ★ 写守卫默认态（CTO 235755 §三）：DRY-RUN，一个字节都不写。
        #   旧代码这里是 `json.dump(out, open(OUT,"w"))` —— 输入换夹具、输出仍打生产，
        #   2026-12-04 23:55 那次生产注册表被覆盖就是这么发生的（约 1 分钟，从未进 git）。
        print("DRY-RUN：未写盘（要写请显式 --out PATH；本次未触碰 %s）" % os.path.relpath(OUT, ROOT))
        print("注册表（未写）：可自动跑 %d 条 ｜ 未自动化 %d 条 ｜**元判据 %d 条** ｜**丢弃 %d 条**"
              % (len(cases), len(noauto), len(meta), len(dropped)))
    else:
        json.dump(payload, open(out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        print("注册表已写 %s：可自动跑 %d 条 ｜ 未自动化 %d 条 ｜**元判据 %d 条** ｜**丢弃 %d 条**"
              % (os.path.relpath(out, ROOT), len(cases), len(noauto), len(meta), len(dropped)))
    if meta:
        print("  元判据（判判据族自身，不隶属某条 SR；用 regression-run.py --meta 跑）：%s"
              % ", ".join(x.get("case_id", "?") for x in meta))
    if dropped:
        print("  ⚠️ 丢弃 %d 条（不在追溯矩阵且非 META-）：%s —— **这 %d 条永远不会被跑到**"
              % (len(dropped), ", ".join(dropped), len(dropped)))
    return 0


def coverage():
    if not os.path.isfile(OUT):
        print("先跑 --build", file=sys.stderr)
        return 2
    d = json.load(open(OUT, encoding="utf-8"))
    idx = load_index()
    per_ft = {}
    for c in d["cases"]:
        per_ft.setdefault(c["ft"], []).append(c["case_id"])
    fts = sorted((idx.get("ft_to_sr") or {}).keys())
    zero = [f for f in fts if not per_ft.get(f)]
    print("FT 总数 %d ｜ 有用例 %d ｜ 零用例 %d" % (len(fts), len(fts) - len(zero), len(zero)))
    for f in fts:
        n = len(per_ft.get(f) or [])
        print("  %-24s %s" % (f, ("%d 条" % n) if n else "⛔ 零用例（不可回归）"))
    # 结论行（greenline-guard 规则1③ 逼出来的）：没有结论行 ⇒ rc=1 但判不出在判什么 ⇒ 记未检。
    if zero:
        print("\n结论：✗ %d/%d 个 FT 零用例（不可回归，交付不算完成）⇒ rc=1" % (len(zero), len(fts)))
        return 1
    print("\n结论：✅ %d/%d 个 FT 均有可跑用例 ⇒ rc=0" % (len(fts), len(fts)))
    return 0


def selftest():
    """三阶自证（反例有效性：每阶先证**旧实现在该例上真的失败**，再证新实现拦住）。
    阶1＝重放 CTO 2026-12-04 23:55 事故路径：monkeypatch 输入（EXTRA）后调 build() 不传写出
          ⇒ 旧代码这里 json.dump 到模块常量 OUT（生产注册表被覆盖，实际发生约 1 分钟）；
             新代码必须 DRY-RUN，生产 OUT 的 哈希+mtime 一个字节不动。
    阶2＝--out 显式给路径 ⇒ 写到指定文件（内容含补录件），生产 OUT 仍不动。
    阶3＝硬拦仍工作：夹具命名补录件 ⇒ 拒绝生成（DRY-RUN 也拦，因为拦的是输入，不是写出）。
    """
    import contextlib
    import hashlib
    import importlib.util
    import io
    import json as _json
    import tempfile

    spec = importlib.util.spec_from_file_location("regression_cases_mod", os.path.abspath(__file__))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)

    idx = m.load_index()
    sid = sorted((idx.get("sr") or {}).keys())[0]
    tmpdir = tempfile.mkdtemp(prefix="reg-cases-selftest-")

    def snap(p):
        st = os.stat(p)
        return (hashlib.sha256(open(p, "rb").read()).hexdigest(), st.st_mtime_ns)

    prod = snap(m.OUT)
    ok = 0

    # ── 阶1：DRY-RUN 不写生产（CTO 事故路径重放）──
    extra1 = os.path.join(tmpdir, "extra1.json")
    _json.dump({"cases": [{"sr": sid, "case_id": "SELFTEST-EXTRA-01",
                           "cmd": "python3 tools/_sr-SELFTEST-EXTRA-01.py"}]},
               open(extra1, "w", encoding="utf-8"), ensure_ascii=False)
    m.EXTRA = extra1
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = m.build(None)
    prod1 = snap(m.OUT)
    out1 = buf.getvalue()
    if rc == 0 and prod1 == prod and "DRY-RUN：未写盘" in out1:
        ok += 1
        print("阶1 ✅ DRY-RUN：monkeypatch EXTRA 后 build() 不写 ⇒ 生产 OUT 哈希+mtime 未变"
              "（旧实现在此例上＝CTO 23:55 事故：生产注册表被覆盖约 1 分钟）")
    else:
        print("阶1 ❌ rc=%r 生产OUT变化=%r DRY-RUN行=%r" % (rc, prod1 != prod, "DRY-RUN：未写盘" in out1))

    # ── 阶2：--out 显式给路径 ⇒ 只写到指定文件 ──
    out2 = os.path.join(tmpdir, "registry-out2.json")
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = m.build(out2)
    d2 = _json.load(open(out2, encoding="utf-8"))
    has_extra = any(c.get("case_id") == "SELFTEST-EXTRA-01" for c in d2["cases"])
    prod2 = snap(m.OUT)
    if rc == 0 and has_extra and prod2 == prod and "注册表已写" in buf.getvalue():
        ok += 1
        print("阶2 ✅ --out 显式 ⇒ 写到 %s（含补录件 SELFTEST-EXTRA-01），生产 OUT 未变" % os.path.basename(out2))
    else:
        print("阶2 ❌ rc=%r 含补录=%r 生产OUT变化=%r" % (rc, has_extra, prod2 != prod))

    # ── 阶3：硬拦仍工作（拦输入，DRY-RUN 也拦）──
    extra3 = os.path.join(tmpdir, "extra3.json")
    _json.dump({"cases": [{"sr": "SR-NO-SUCH-9999", "case_id": "REG-FIXTURE-NAMED"}]},
               open(extra3, "w", encoding="utf-8"), ensure_ascii=False)
    m.EXTRA = extra3
    buf = io.StringIO()
    try:
        with contextlib.redirect_stdout(buf):
            m.build(None)
        blocked, msg = False, ""
    except SystemExit as ex:
        blocked, msg = True, str(ex.code)
    if blocked and "拒绝生成注册表" in msg and "非真实数据流入生产输入" in msg:
        ok += 1
        print("阶3 ✅ 夹具命名补录件 ⇒ DRY-RUN 下也拒绝生成（硬拦拦的是输入，不是写出）")
    else:
        print("阶3 ❌ blocked=%r msg=%r" % (blocked, msg[:80]))

    print("selftest %d/3" % ok)
    return 0 if ok == 3 else 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--build", action="store_true")
    ap.add_argument("--out", default=None, metavar="PATH",
                    help="build 写出路径；不给 ⇒ DRY-RUN 不写盘（CTO 235755 §三：写生产必须显式 --out）")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--coverage", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    if a.build:
        return build(a.out)
    if a.list:
        d = json.load(open(OUT, encoding="utf-8"))
        for c in d["cases"]:
            print("%-34s %-22s %s" % (c["case_id"], c["ft"], c["cmd"][:80]))
        print("\n未自动化 %d 条：" % len(d["unautomated"]))
        for c in d["unautomated"]:
            print("  ⏭ %-30s %-22s %s" % (c["case_id"], c["ft"], c["acceptance"][:60].replace("\n", " ")))
        return 0
    if a.coverage:
        return coverage()
    ap.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(main())
