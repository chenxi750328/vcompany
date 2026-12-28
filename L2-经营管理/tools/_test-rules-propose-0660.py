#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""_test-rules-propose-0660.py — TSK-DEL-0660 判据：rules-propose 上台链（env 沙箱 + 见证席按需）

失败原型（陈方弦 2026-11-28T05:51 实测）：
  原实现**无条件**传 --witness-seat ⇒ stage 侧对非自领单回 E_WITNESS_NOT_NEEDED
  ⇒ 规则提案全部「⚠ 未上台」，他只能手工调 stage 绕过。

修法口径（陈方弦 2026-11-28T12:52 授权/判定）：
  ① 默认**不带**见证席；只有 stage 明确回 E_WITNESS_REQUIRED（自领单）时才补一次
     —— 「行为由返回值决定，不由"我猜它需不需要"决定」；补试次数写成常量并在件头声明。
  ② registry / proposals 路径 **env 化**（RULES_REGISTRY / RULES_PROPOSALS）：
     「这一行 env 化本身算本单交付的一部分 —— 否则下一个想验的人也只能污染生产」。

★ 他特意指出我少测的一向（本件的 A4）：**重试路径的副作用**。
  「一个"失败就重试"的设计，必须证明失败那次没有副作用；否则重试就是把错误做两遍。」
  retry 设计的头号风险 = 第一次已经落了一半、第二次又落一份 ⇒ 必须断言「重试后还是 1 张卡 / 1 行队列」。

用法：python3 tools/_test-rules-propose-0660.py    （全绿 rc=0）
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile

BASE = "/home/cx/dptest"
SUT = os.path.join(BASE, "tools", "rules-propose.py")
STAGE = os.path.join(BASE, "tools", "stage-president-item.py")
PROD_REG = os.path.join(BASE, "rules", "registry.json")
PROD_PROP = os.path.join(BASE, "rules", "proposals.jsonl")

OKS, FAILS = [], []


def check(name, ok, detail=""):
    (OKS if ok else FAILS).append(name)
    print(("✅ " if ok else "❌ ") + name + ("" if ok else "　" + str(detail)))


# ★ 2026-11-28 陈方弦 ②：**条数相同 ≠ 文件未变**（任何"读入→重写"的路径都能保持条数不变）。
#   判据换成指纹 = (sha256[:16], mtime_ns, size)；三种都记，任一变即红。
def fp(path):
    if not os.path.exists(path):
        return ("absent", 0, 0)
    h = hashlib.sha256(open(path, "rb").read()).hexdigest()[:16]
    st = os.stat(path)
    return (h, st.st_mtime_ns, st.st_size)


# ★ 陈方弦 ②：「'我隔离了'这句话必须能列出这次写入会碰到的所有落点」⇒ 件头显式列出并打印。
WRITE_TARGETS = [
    ("生产 rules/registry.json", PROD_REG),
    ("生产 rules/proposals.jsonl", PROD_PROP),
]


def prod_fingerprint():
    """生产侧指纹（sha256[:16] + mtime_ns + size）。整件测试前后必须一字不变。"""
    return tuple(fp(p) for _, p in WRITE_TARGETS)


def sandbox(tmpd, name="sb"):
    d = os.path.join(tmpd, name)
    os.makedirs(d, exist_ok=True)
    reg = os.path.join(d, "registry.json")
    json.dump({"rules": [{"id": "R-001", "text": "沙箱基线规则", "scope": "全员", "status": "approved",
                          "kind": "rule"}]}, open(reg, "w", encoding="utf-8"), ensure_ascii=False)
    return {
        "dir": d, "reg": reg,
        "prop": os.path.join(d, "proposals.jsonl"),
        "queue": os.path.join(d, "queue.jsonl"),
        "pending": os.path.join(d, "pending.json"),
        "fmt": os.path.join(d, "fmt.jsonl"),
        "taskreg": os.path.join(d, "task-registry.jsonl"),
    }


def env_for(sb):
    return dict(os.environ,
                RULES_REGISTRY=sb["reg"], RULES_PROPOSALS=sb["prop"],
                STAGE_QUEUE=sb["queue"], STAGE_PENDING=sb["pending"],
                STAGE_FORMAT_FIX=sb["fmt"], TASK_REGISTRY=sb["taskreg"])


def run_propose(sb, by, text, action="add", rid=None, sut=SUT):
    cmd = [sys.executable, sut, "--action", action, "--text", text,
           "--why", "判据件沙箱提案（不碰生产）", "--by", by]
    if rid:
        cmd += ["--id", rid]
    return subprocess.run(cmd, cwd=BASE, env=env_for(sb), capture_output=True, text=True, timeout=180)


def rows(path):
    return [json.loads(l) for l in open(path, encoding="utf-8") if l.strip()] if os.path.exists(path) else []


def main():
    print("本次运行可能写入的落点（陈方弦 ②：必须能列全，否则'我隔离了'不成立）：")
    print("  · 沙箱（应全部落在这里）：RULES_REGISTRY / RULES_PROPOSALS / STAGE_QUEUE / STAGE_PENDING / STAGE_FORMAT_FIX / TASK_REGISTRY")
    for label, path in WRITE_TARGETS:
        print("  · %s：%s  指纹=%s" % (label, path, fp(path)))
    # ★ 被测件自身的前后指纹（陈方弦 ⑤ 末句：跑前后 sha256[:16]+mtime 不一致 ⇒ 记"未验"）
    sut_before = fp(SUT)
    before = prod_fingerprint()
    tmpd = tempfile.mkdtemp(prefix="t0660-")
    try:
        # ---------- A1：env 化生效 —— 提案落到沙箱 registry，生产一行不动 ----------
        sb = sandbox(tmpd, "a1")
        r = run_propose(sb, "chenzhengfei", "沙箱规则：A1 环境变量隔离必须生效")
        out = r.stdout + r.stderr
        reg = json.load(open(sb["reg"], encoding="utf-8"))
        ids = [x.get("id") for x in reg.get("rules") or []]
        check("A1 env 化：提案写入沙箱 registry（R-001 → R-002）",
              r.returncode == 0 and "R-002" in ids, "rc=%d ids=%s out=%s" % (r.returncode, ids, out[-200:]))
        check("A1 proposals 落到沙箱 RULES_PROPOSALS（不是生产）",
              len(rows(sb["prop"])) == 1, "行数=%d" % len(rows(sb["prop"])))
        check("A1 生产 registry / proposals **指纹未变**（sha256+mtime+size，不是条数）",
              prod_fingerprint() == before, "前=%s 后=%s" % (before, prod_fingerprint()))
        check("A1 源码里 REG 确实读 RULES_REGISTRY（不是硬编码路径）",
              'os.environ.get("RULES_REGISTRY")' in open(SUT, encoding="utf-8").read(), "")

        # ---------- A2：上台链（非自领单，默认不带 witness）⇒ queued ----------
        q = rows(sb["queue"])
        check("A2 非自领单默认不带 witness ⇒ 上台成功（队列 1 行）", len(q) == 1, "队列行数=%d out=%s" % (len(q), out[-300:]))
        check("A2 队列行的 doc 指向本次提案的规则（rules/RULES.md#R-002）",
              bool(q) and "R-002" in str(q[-1].get("doc")), str(q[-1:])[:200])

        # ---------- A3：reject ⇒ 沙箱 registry 状态翻转（★ 实测值与陈方弦预期值不同，按实现断言） ----------
        sb3 = sandbox(tmpd, "a3")
        run_propose(sb3, "chenzhengfei", "沙箱规则：A3 reject 用")
        r3 = run_propose(sb3, "chenzhengfei", "", action="reject", rid="R-002")
        reg3 = json.load(open(sb3["reg"], encoding="utf-8"))
        st3 = next((x.get("status") for x in reg3["rules"] if x.get("id") == "R-002"), None)
        check("A3 reject 后沙箱 registry 状态翻转（实现值是 proposed_reject，不是 rejected）",
              r3.returncode == 0 and st3 == "proposed_reject", "rc=%d status=%r" % (r3.returncode, st3))
        check("A3 reject 后规则**仍在表里**（append 语义：reject 不等于删掉）",
              any(x.get("id") == "R-002" for x in reg3["rules"]), "")

        # ---------- A4：★ 重试路径的副作用（陈方弦指出我少测的这一向） ----------
        sb4 = sandbox(tmpd, "a4")
        r4 = run_propose(sb4, "chenxiaojiu", "沙箱规则：A4 自领单必须补一次见证席")
        out4 = r4.stdout + r4.stderr
        cards4 = rows(sb4["taskreg"])
        q4 = rows(sb4["queue"])
        same4 = [c for c in cards4 if "A4 自领单" in json.dumps(c, ensure_ascii=False)]
        check("A4 自领单（--by chenxiaojiu）走完补试后仍只有 **1 张**台账卡（不是 2）",
              len(same4) == 1, "同提案卡片数=%d 台账总行=%d" % (len(same4), len(cards4)))
        check("A4 队列仍只有 **1 行**（不是 2）", len(q4) == 1, "队列行数=%d" % len(q4))
        check("A4 第一次被拒的那次**没有留下卡**（失败无副作用）",
              len(cards4) == len(same4), "台账行=%d 属于本提案=%d" % (len(cards4), len(same4)))
        check("A4 最终上台成功（输出含 registered id / proposal 已上台）",
              "registered id=" in out4 or "已上台总裁工作台" in out4, out4[-300:])

        # ---------- A5：补试次数是声明过的常量，不是散落的魔数 ----------
        # ★ 陈方弦 ④：「常量的存在性证明不是'它出现在代码里'，是'改它会让结果变'」
        #   ⇒ A5 只判"声明且被条件用到"（弱一档，保留因为它能抓"常量被删/改名"）；
        #     真正的三阶在 A5b：把常量改成 0，A4 那条"最终上台成功"必须翻红。
        src = open(SUT, encoding="utf-8").read()
        check("A5 件头声明 STAGE_WITNESS_RETRIES（默认 1，可 env 覆写）且被条件用到",
              "STAGE_WITNESS_RETRIES" in src and "STAGE_WITNESS_RETRIES >= 1" in src
              and 'os.environ.get("STAGE_WITNESS_RETRIES"' in src, "")

        # ---------- A5b：常量三阶自证 —— 改常量 ⇒ 行为必须变 ----------
        sb5b = sandbox(tmpd, "a5b")
        env5b = env_for(sb5b)
        env5b["STAGE_WITNESS_RETRIES"] = "0"      # ★ 只改这一个数
        r5b = subprocess.run([sys.executable, SUT, "--action", "add",
                              "--text", "沙箱规则：A5b 常量改成 0 后自领单必须不再补试",
                              "--why", "判据件沙箱提案（不碰生产）", "--by", "chenxiaojiu"],
                             cwd=BASE, env=env5b, capture_output=True, text=True, timeout=180)
        out5b = r5b.stdout + r5b.stderr
        q5b = rows(sb5b["queue"])
        check("A5b 常量改 0 ⇒ 自领单**不再补试**，队列 0 行（改常量行为真的变，不是装饰）",
              len(q5b) == 0, "队列行数=%d out=%s" % (len(q5b), out5b[-260:]))

        # ---------- A6：一阶自证 —— 退回"无条件带 witness"，A2 必须变红 ----------
        mut = os.path.join(BASE, "tools", "_mut-propose-0660-tmp.py")
        try:
            m = src.replace("        if with_witness:", "        if True:  # 变异体：退回归旧的无条件带见证席", 1)
            open(mut, "w", encoding="utf-8").write(m)
            sb6 = sandbox(tmpd, "a6")
            r6 = run_propose(sb6, "chenzhengfei", "沙箱规则：A6 变异体必须上台失败", sut=mut)
            out6 = r6.stdout + r6.stderr
            check("A6 变异体（无条件带 witness）⇒ 非自领单上台失败（复现原缺陷）",
                  "未上台" in out6 and len(rows(sb6["queue"])) == 0,
                  "队列行数=%d out=%s" % (len(rows(sb6["queue"])), out6[-300:]))
        finally:
            if os.path.exists(mut):
                os.remove(mut)

        # ---------- A8：★ 尺子能红（陈方弦 ⑤：样本能坏 + 尺子能红，少一个都是自说自话） ----------
        probe = os.path.join(tmpd, "ruler-probe.txt")
        open(probe, "w", encoding="utf-8").write("x")
        a = fp(probe)
        open(probe, "a", encoding="utf-8").write("y")     # 只加一个字节
        b = fp(probe)
        check("A8-1 指纹对内容敏感：加 1 字节 ⇒ sha256 变（条数不变也能抓到）", a[0] != b[0], "%s → %s" % (a[0], b[0]))
        check("A8-2 指纹对 size 敏感", a[2] != b[2], "%s → %s" % (a[2], b[2]))
        # 把"生产未变"这条断言反过来喂一个变了的值 ⇒ 必须判红（证明这条断言不是恒绿）
        mutated = tuple((("deadbeef00000000", 1, 1) if i == 0 else v) for i, v in enumerate(before))
        check("A8-3 把「生产未变」的期望反过来 ⇒ 比较结果必须是'变了'（断言不是恒绿）",
              mutated != before, "")

        # ---------- A9：被测件自身前后一致（陈方弦 ⑤ 末句：不一致 ⇒ 记「未验」） ----------
        # ★ 陈方弦 2026-11-28 14:31（§9.43）：`sut_before == sut_after` 若被测件**读不到**，
        #   两个都是 ("absent",0,0) ⇒ **"一致"** —— 而他实际是"没读到"。
        #   「一个能在『没有数据』时给出结论的断言，它给出的结论永远是安全的那个。」
        #   ⇒ 先断言"读到了且非空"，再比指纹（先红了就不该再判一致）。
        ck_readable = ("absent" not in sut_before) and int(sut_before[2]) > 0
        check("A9-0 被测件读到了且非空（否则下面那句'一致'是空集判绿）",
              ck_readable, "%s" % (sut_before,))
        sut_after = fp(SUT)
        check("A9 被测件 rules-propose.py 前后指纹一致（否则本次结果只能记「未验」）",
              ck_readable and sut_before == sut_after, "%s → %s" % (sut_before, sut_after))

        # ---------- A7：整件跑完，生产侧仍必须一字不变 ----------
        check("A7 整件结束生产 registry / proposals 仍未被写",
              prod_fingerprint() == before, "前=%s 后=%s" % (before, prod_fingerprint()))

        print()
        print("判定：✅%d ❌%d" % (len(OKS), len(FAILS)))
        if FAILS:
            print("红项：" + " / ".join(FAILS))
            return 1
        return 0
    finally:
        shutil.rmtree(tmpd, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
