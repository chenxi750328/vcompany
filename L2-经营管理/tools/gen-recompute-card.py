#!/usr/bin/env python3
"""生成 STEP0 复算卡：每一格都真跑一遍，带 rc 与时间戳。禁止手填。

陈正齐 2026-12-02 07:42：我上一版卡里有一格填的是"改判据之后将会得到的数" ——
「现读」列一旦出现计划值，整张卡就从"你自己跑"退回"信我"，而且长得很像证据。
故：卡必须由脚本生成，每行带 rc=<code> @<HH:MM:SS>，来源是本脚本刚跑出来的。
"""
import datetime, subprocess, sys

BASE = "/home/cx/dptest"
PY = sys.executable
ROWS = [
    ("①短名派单", ["tools/criteria-01-resolve-dispatch.py"], "解析不到唯一会话"),
    ("②调度登记", ["tools/criteria-02-schedule-registry.py"], "登记表坏（按令停也是红）"),
    ("②红因", ["tools/judge-red-cause-02.py", "--check"], "D=缺陷红 / U=无停摆记录（不许当合法）"),
    ("③④接单去重", ["tools/criteria-03-04-ack-dedupe.py"], "投递当接单 / 重复入队没 rc≠0"),
    ("⑤⑥闭环僵尸", ["tools/criteria-05-06-closure-zombie.py"], "缺交付物能关单 / 僵尸不可见"),
    ("⑧E2E矩阵", ["tools/criteria-08-e2e-matrix.py"], "某类流程模板跑不通"),
    ("②′留证", ["tools/check-2prime-evidence.py", "--id", "TSK-GRV-0369"], "rc=2 证据不存在（≠读数不齐）"),
    ("负控总表", ["tools/judge-selftest-all.py", "--check"], "判据自证退化成只答一问"),
    ("AC↔用例", ["tools/_test-ac-case-sync.py"], "用例不是切自该条判据"),
    ("AC变更史", ["tools/ac-version-report.py", "--id", "TSK-GRV-0369"], "抬头与内容身份不符"),
    ("STEP1", ["tools/criteria-step1-vp.py", "--check", "--task", "TSK-GRV-0369"], "本卡是 CTO 派，不能当 STEP1 样本"),
    ("STEP1负控", ["tools/criteria-step1-vp.py", "--negctl"], "S1–S5 咬合力坏了"),
]


def main():
    out = ["# STEP0 复算卡（由 tools/gen-recompute-card.py 生成，每格均为真跑）", "",
           "> **本卡禁止手填。** 每行的现读列 = 脚本刚跑出的 rc 与时刻；改判据后请重跑本脚本。",
           "> **本卡有效期 = 生成时刻。** 若重跑与卡不符，以重跑为准，并请重新生成"
           "（判据可能抖动，见卡尾稳定性检查）。", "",
           "| # | 命令 | 现读（真跑） | 红了说明什么 |", "|---|------|-------------|-------------|"]
    reds = []
    for name, cmd, meaning in ROWS:
        t = datetime.datetime.now().strftime("%H:%M:%S")
        # ★ 陈正齐 2026-12-02 08:27：卡让判据件继承父环境 ⇒ 父环境指生产台账时判据以"真单"跑。
        # 显式把台账/登记根指到一次性沙箱，并关闭调度事件投递（夹具不得混进生产信箱）。
        _sb = "/tmp/recompute-card-%d" % os.getpid()
        os.makedirs(_sb, exist_ok=True)
        _env = dict(os.environ, TASK_REGISTER_ROOT=_sb,
                    TASK_REGISTRY=os.path.join(_sb, "task-registry.jsonl"),
                    DISPATCH_SCHED_EVENT_NO_DELIVER="1")
        p = subprocess.run([PY] + cmd, cwd=BASE, capture_output=True, text=True, timeout=300,
                           env=_env)
        tail = [l for l in (p.stdout or "").strip().splitlines() if l.strip()]
        last = tail[-1][:52] if tail else ""
        out.append("| %s | `%s` | rc=%d @%s ｜ %s | %s |" % (name, " ".join(cmd), p.returncode, t, last, meaning))
        if p.returncode not in (0,):
            reds.append("%s(rc=%d)" % (name, p.returncode))
    out += ["", "## 口径三条（今晚被反例咬出来的）",
            "1. rc 必须在**没有管道**的那一行取（`cmd > f; echo $?`）。",
            "2. 判据读的位置必须=事实存在的位置：恒红与恒绿一样没用。",
            "3. 版本号是**内容的身份**，不是变更日志行数。", "",
            "## 非零退出码", "  " + ("、".join(reds) if reds else "无（全部 rc=0）"), "",
            "## 稳定性（默认不跑，耗时 ×3）",
            "  单次运行不足以确定判据是否可靠 —— 抖动比恒红/恒绿更难发现。要查：",
            "  `python3 tools/judge-stability.py --cmd \"python3 tools/judge-selftest-all.py --check\" --repeat 3`",
            "  输出 STABILITY: 稳定 / **抖动**；抖动即该判据报绿报红都不可信。"]
    path = BASE + "/reports/step0/STEP0-复算卡-%s.md" % datetime.datetime.now().strftime("%Y%m%d-%H%M")
    open(path, "w", encoding="utf-8").write("\n".join(out) + "\n")
    print("written: %s" % path)
    print("非零 rc: %s" % (reds or "无"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
