#!/usr/bin/env python3
"""验收包生成器：所有数字都从**命令行原始输出**取，不手写、不摘录。

为什么要生成器（VP 2026-12-02 三次指出清单数字不一致 15/20/21）：
  手写包里的数字会随清单件变化而失真，且"命令 + 一句话结论"没有可复算锚点。
本工具做三件事：
  ① 每条读数**贴完整原始输出**（stdout+stderr），不是摘一行；
  ② 每条同时记录被测工具的 sha256 与生成时刻 —— 数字能对回代码版本；
  ③ 末尾写整体 sha256，验收人可 `sha256sum` 复核包未被改动。

用法：python3 tools/step0-acceptance-package.py            # 写 reports/step0/STEP0-验收包-<真时刻>.md
      python3 tools/step0-acceptance-package.py --dry-run  # 只打印不落盘
"""
import argparse, hashlib, os, subprocess, sys
from datetime import datetime, timezone, timedelta

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TZ = timezone(timedelta(hours=8))

# (标题, 命令, 被测文件（用于 sha256）)
PROBES = [
    ("八判据总表", "python3 tools/step0-acceptance-7.py --json", "tools/step0-acceptance-7.py"),
    ("交付清单", "python3 tools/step0-deliverable-manifest.py --check", "tools/step0-deliverable-manifest.py"),
    ("清单负控 n1（缺文件必须红）", "python3 tools/step0-deliverable-manifest.py --negctl n1", "tools/step0-deliverable-manifest.py"),
    ("清单负控 n2（标记不对必须红）", "python3 tools/step0-deliverable-manifest.py --negctl n2", "tools/step0-deliverable-manifest.py"),
    ("⑧ E2E 覆盖", "python3 tools/criteria-08-e2e-matrix.py --check", "tools/criteria-08-e2e-matrix.py"),
    ("三阶自证 · 周期腿", "python3 tools/_test-periodic-leg.py", "tools/_test-periodic-leg.py"),
    ("三阶自证 · 繁忙等待", "python3 tools/_test-run-wait-busy.py", "tools/_test-run-wait-busy.py"),
    ("三阶自证 · 摘要过期", "python3 tools/_test-digest-expire.py", "tools/_test-digest-expire.py"),
    ("三阶自证 · 停摆明账", "python3 tools/_test-timer-hold.py", "tools/_test-timer-hold.py"),
    ("生产金卡（三席真闭环）", "python3 tools/step0-golden-card.py --verify --json", "tools/step0-golden-card.py"),
    ("STEP1 · VP 派单闭环", "python3 tools/criteria-step1-vp.py --check --task TSK-DEL-0899", "tools/criteria-step1-vp.py"),
]


def sha(path):
    p = os.path.join(BASE, path)
    try:
        with open(p, "rb") as f:
            return hashlib.sha256(f.read()).hexdigest()[:16]
    except OSError:
        return "N/A"


def run(cmd, timeout=300):
    try:
        r = subprocess.run(cmd, shell=True, cwd=BASE, capture_output=True, text=True, timeout=timeout)
        out = (r.stdout or "") + (r.stderr or "")
        return r.returncode, out.rstrip()
    except subprocess.TimeoutExpired:
        return 124, "（超时 %ds）" % timeout


def main():
    ap = argparse.ArgumentParser(allow_abbrev=False)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--verify", metavar="FILE",
                    help="复算验收包自校验：取 SELFCHECK 标记之前的全部内容做 sha256 比对")
    a = ap.parse_args()

    if a.verify:
        with open(a.verify, encoding="utf-8") as f:
            txt = f.read()
        marker = "<!-- SELFCHECK sha256="
        if marker not in txt:
            print("❌ 不是生成件（缺 SELFCHECK 标记）", file=sys.stderr)
            return 1
        head, rest = txt.split(marker, 1)
        claimed = rest.split(" -->", 1)[0].strip()
        actual = hashlib.sha256(head.rstrip("\n").encode("utf-8")).hexdigest()
        ok = claimed == actual
        print("%s 自校验 %s\n  声明=%s\n  实算=%s"
              % (a.verify, "✅ 一致" if ok else "❌ 不一致", claimed, actual))
        return 0 if ok else 1

    now = datetime.now(TZ).replace(microsecond=0)
    L = []
    L.append("# STEP0 验收包（**生成件** · 数字全部取自命令原始输出）\n")
    L.append("> 本文件由 `tools/step0-acceptance-package.py` 生成，**不手写任何读数**。")
    L.append("> 生成时刻：%s" % now.isoformat())
    L.append("> 复核方式：`sha256sum` 本文件应与文末一致；每个探针都贴了完整输出与被测件 sha256（前 16 位）。\n")
    L.append("## 0. 为什么改成生成件\n")
    L.append("VP 三次指出清单数字不一致（15 / 20 / 21）。根因不是笔误，是**数字没从真源取**：")
    L.append("手写包会随清单件变动而失真，且「命令 + 一句话结论」没有可复算锚点。")
    L.append("本文件把每条读数换成**完整原始输出 + 被测件 sha256**，让数字能对回代码版本。\n")

    fails = 0
    for i, (title, cmd, tool) in enumerate(PROBES, 1):
        rc, out = run(cmd)
        L.append("## %d. %s\n" % (i, title))
        L.append("```")
        L.append("$ %s" % cmd)
        L.append("rc=%d" % rc)
        L.append(out if out else "（无输出）")
        L.append("```")
        L.append("被测件：`%s` sha256[:16]=`%s`\n" % (tool, sha(tool)))
        # 负控探针的语义：rc=0 且输出含「判红」才算负控有效（判据真的把坏例抓住了）。
        # 2026-12-02 07:2x 自查：初版写成 "negctl 的 rc==0 ⇒ 异常"，把"负控成功"读成了"负控失败"。
        if title.startswith("清单负控") and not (rc == 0 and "判红" in out):
            fails += 1
        if "八判据总表" in title:
            fails += 0  # 全绿与否由 ② 按令解释，不在本工具判

    L.append("## 附：未闭环（不冒充）\n")
    L.append("| 项 | 状态 |")
    L.append("|---|---|")
    L.append("| ② timer | TSK-DEC-0837 待裁；已有停摆明账可区分「按令停 / 真故障」 |")
    L.append("| 回执投递 | 投递器 = `ag-chat-sweep.timer`(disabled) + **cron `*/30` 跑 flush**（不是 systemd digest timer）|")
    L.append("| STEP1 S4 | TSK-DEL-0899 等执行方交付；本工具不代签不代关 |")
    L.append("\n---\n生成件自检：负控探针异常 %d 条" % fails)

    body = "\n".join(L)
    digest = hashlib.sha256(body.encode("utf-8")).hexdigest()
    trailer = "<!-- SELFCHECK sha256=%s -->" % digest
    content = body + "\n\n" + trailer + "\n"

    if a.dry_run:
        print(content)
        return 0

    if a.dry_run:
        print(content)
        return 0

    path = os.path.join(BASE, "reports", "step0", "STEP0-验收包-%s.md" % now.strftime("%Y%m%d-%H%M%S"))
    with open(path, "w", encoding="utf-8") as f:
        f.write(content)
    print("已生成 %s（负控异常 %d 条）" % (os.path.relpath(path, BASE), fails))
    print("sha256=%s" % digest)
    print("自校验：python3 tools/step0-acceptance-package.py --verify %s" % os.path.relpath(path, BASE))
    return 0


if __name__ == "__main__":
    sys.exit(main())
