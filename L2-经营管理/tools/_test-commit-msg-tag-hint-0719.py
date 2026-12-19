#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""TSK-DEL-0719 判据：commit-msg 钩子的标签错误信息必须**点名字符**（陈方思 03:17 + 陈正飞 03:56 各撞一次）。

陈方思提案（data/chenfangsi/outbox/proposals/commit-msg-tag-hint-提案-20261129.sh，四例已实测）：
  「FAIL: 首行需含落痕标签（真源正则 …）」—— 它给了正则，却没给**是哪个字符**违反了**哪条规则**，
  于是两个人各自的修法是「绕过去改标签」，而不是「改标签里的那个字」。

判据三档必须**可分辨**（AC3）：
  ① 含非 ASCII  ⇒ 点名该字符 + **码位**（错码位比不报更坏：读者会去搜一个不存在的字符）
  ② 含小写      ⇒ 点名该字母 + 说明必须全大写
  ③ 合法        ⇒ rc=0 且不输出任何警告（避免"合法也报一句"）

本件同时守一条**回归面**（AC8）：改前合法的消息改后仍必须合法 —— 用真仓 git log 的首行做样本，
把改前（HEAD 版钩子）与改后（工作树版钩子）跑同一批样本，逐条比 rc。
"""
import json
import os
import subprocess
import sys

BASE = "/home/cx/dptest"
HOOK = os.path.join(BASE, ".githooks", "commit-msg")
OK = FAIL = 0


def ck(name, cond, detail=""):
    global OK, FAIL
    if cond:
        OK += 1
        print("  ✅ %s" % name)
    else:
        FAIL += 1
        print("  ❌ %s" % name)
        if detail != "":
            print("     → %s" % (str(detail)[:600],))


def run_hook(msg, hook=HOOK):
    """跑一次钩子：返回 (rc, stdout+stderr)。"""
    import tempfile
    fd, p = tempfile.mkstemp(suffix=".txt")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(msg if msg.endswith("\n") else msg + "\n")
    try:
        r = subprocess.run(["bash", hook, p], capture_output=True, text=True,
                           env=dict(os.environ, GIT_AUTHOR_NAME="陈正飞（开发）"))
        return r.returncode, (r.stdout or "") + (r.stderr or "")
    finally:
        os.unlink(p)


def main():
    print("[① 复现基线：中文标签（陈方思 03:17 / 我 03:56 各撞一次的那一条）]")
    rc, out = run_hook("[落盘即提交] 落盘即提交: x")
    ck("①-1 中文标签 ⇒ rc=1（改前改后都必须拒）", rc == 1, rc)
    ck("①-2 点名字符「落」", "落" in out, out)
    ck("①-3 点名码位 U+843D（**不是**第一个字节的 U+00E8 —— 我第一版就错在这里）",
       "U+843D" in out and "U+00E8" not in out, out)
    ck("①-4 给一句「要写中文请写在标签后的正文里」", "正文里" in out, out)
    ck("①-5 给一条合法例", "[TSK-DEL-0589]" in out or "[AUTO-CAPTURE]" in out, out)

    print("\n[② 小写档（负控 B）：必须点名那个字母并说要全大写]")
    rc2, out2 = run_hook("[tsk-del-1] x")
    ck("②-1 小写标签 ⇒ rc=1", rc2 == 1, rc2)
    ck("②-2 点名字母「t」", "「t」" in out2, out2)
    ck("②-3 说明必须全大写 + 给出应写作 T", "全大写" in out2 and "应写作 T" in out2, out2)
    ck("②-4 这一档**不许**误报成非 ASCII（三档必须可分辨）", "U+" not in out2, out2)

    print("\n[③ 合法档（负控 C）：rc=0 且不许出现 FAIL/警告]")
    for msg in ("[TSK-DEL-0589] 修复…", "[AUTO-CAPTURE] 自动采集…"):
        rc3, out3 = run_hook(msg)
        ck("③-%s 合法 %s ⇒ rc=0 且输出无 FAIL/警告"
           % ("1" if msg.startswith("[TSK") else "2", msg.split("]")[0] + "]"),
           rc3 == 0 and "FAIL" not in out3 and "警告" not in out3, (rc3, out3))

    print("\n[④ 第三档必须与另两档可分辨：形如 [TSK DEL] 的空格越界]")
    rc4, out4 = run_hook("[TSK DEL] x")
    ck("④-1 rc=1 且既不是非 ASCII 档也不是小写档（另一条独立消息）",
       rc4 == 1 and "U+" not in out4 and "小写" not in out4, out4)

    print("\n[⑤ AC8 回归面：改前合法的样本改后仍必须合法（真仓 git log 首行做样本）]")
    old = subprocess.run(["git", "-C", BASE, "show", "HEAD:.githooks/commit-msg"],
                         capture_output=True, text=True)
    ck("⑤-0 能取到改前版（HEAD:.githooks/commit-msg）", old.returncode == 0, old.stderr[:200])
    if old.returncode == 0:
        op = "/tmp/_hook_old_0719.sh"
        with open(op, "w", encoding="utf-8") as f:
            f.write(old.stdout)
        log = subprocess.run(["git", "-C", BASE, "log", "-200", "--format=%s"],
                             capture_output=True, text=True).stdout.splitlines()
        sample = [s for s in log if s.strip()][:60]
        diff, same = [], 0
        for s in sample:
            r_o, _ = run_hook(s, hook=op)
            r_n, _ = run_hook(s, hook=HOOK)
            if r_o == r_n:
                same += 1
            else:
                diff.append({"subject": s[:60], "old_rc": r_o, "new_rc": r_n})
        ck("⑤-1 同一批样本（%d 条真历史首行）改前改后判定**完全一致**" % len(sample),
           not diff, diff[:5])
        ck("⑤-2 改后**不比改前严**（新拒的都是改前也拒的）",
           all(d["old_rc"] != 0 for d in diff), diff[:5])
        ck("⑤-3 样本里确实有合法标签（否则 ⑤-1 的『一致』是空集上的一致）",
           any(run_hook(s, hook=HOOK)[0] == 0 for s in sample[:20]), "")

    print("\n[⑥ 码位的来源必须可复算，且没有 python3 时不许假装点名]")
    # ⑥-1 换一个字验证换算不是硬编码：测 U+6D4B
    rc5, out5 = run_hook("[测试] x")
    ck("⑥-1 另一中文字「测」的码位也对（U+6D4B）—— 证明换算不是写死的",
       rc5 == 1 and "「测」" in out5 and "U+6D4B" in out5, out5)
    # ⑥-2 掐掉 python3：必须老实退回通用消息，**不得**给出一个猜的码位
    npdir = "/tmp/_nopy_0719"
    os.makedirs(npdir, exist_ok=True)
    for tool in ("bash", "sed", "grep", "od", "tr", "awk", "cat", "git", "head", "basename", "dirname", "cut", "tr"):
        for base in ("/usr/bin", "/bin"):
            src = os.path.join(base, tool)
            if os.path.exists(src):
                dst = os.path.join(npdir, tool)
                if not os.path.exists(dst):
                    try:
                        os.symlink(src, dst)
                    except OSError:
                        pass
                break
    r_np = subprocess.run(["bash", HOOK, "/tmp/_cm_np.txt"], capture_output=True, text=True,
                          env=dict(os.environ, PATH=npdir, GIT_AUTHOR_NAME="陈正飞（开发）"))
    with open("/tmp/_cm_np.txt", "w", encoding="utf-8") as f:
        f.write("[落盘即提交] x\n")
    r_np = subprocess.run(["bash", HOOK, "/tmp/_cm_np.txt"], capture_output=True, text=True,
                          env=dict(os.environ, PATH=npdir, GIT_AUTHOR_NAME="陈正飞（开发）"))
    out_np = (r_np.stdout or "") + (r_np.stderr or "")
    ck("⑥-2 无 python3 ⇒ 仍 rc=1，但**不给出猜的码位**（退回通用消息；点不了名就不假装点名）",
       r_np.returncode == 1 and "U+" not in out_np, (r_np.returncode, out_np[:300]))

    print("\n判据：✅%d ❌%d" % (OK, FAIL))
    print(json.dumps({"measured_at": __import__("datetime").datetime.now().astimezone().isoformat(timespec="seconds"),
                      "subject": ".githooks/commit-msg", "measured_domain": OK + FAIL,
                      "target_domain": 18, "pass": OK, "fail": FAIL,
                      "rc": 0 if FAIL == 0 else 1}, ensure_ascii=False))
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
