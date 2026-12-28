#!/usr/bin/env python3
"""_test-strata-qwen4-pregate.py — 启动前环境门禁（strata-qwen4-pregate.sh）的三阶自证。

一阶·坏环境必红：注入「常驻模型进程 + 显存被占 + 端口被占 + 无窗口租约」四件套，
     门禁必须 rc=10 并且四条 FAIL 都在（证明它真的查了，不是永远绿）。
二阶·干净环境必绿：撤掉四件套并放一份有效租约，门禁必须 rc=0、通过数=5/5
     （证明它不是永远红 —— 一个不可能变绿的门禁不是门禁）。
三阶·负控（只翻一个因子）：在二阶的干净环境上只把假进程放回去，
     必须 rc=10 且坏项恰好=1（C2）⇒ 红的原因是注入的那个因子，不是别的。
C5 三态：租约缺失 / 过期 / 缺字段，各必须只红 C5（坏项=1）且文本点明是哪一种。
反向模式（--for-27b）：干净的 27B 环境不许被租约挡住；35B 引擎在跑必须挡；27B 自己不算脏。
另验两条出口语义：OVERRIDE 显式跳过仍 rc=0 且留痕；--report-only 不改 rc。

自证钩子（不是后门，逻辑不变）：
  PATH 前置一个假 nvidia-smi（只回答 memory.used / clocks.sm）；
  PREGATE_PS_PATTERN 换成测试假进程名（真机上的 27B 不参与 1~3 阶断言；W2 会自曝用了钩子）；
  PREGATE_WINDOW_LEASE 指到临时目录（绝不碰真租约 /tmp/strata-qwen4-window.lease）。

rc：0 全绿 / 1 有断言红
用法：python3 tools/_test-strata-qwen4-pregate.py
"""
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.join(ROOT, "strata-qwen4-pregate.sh")
WINDOW = os.path.join(ROOT, "strata-qwen4-window.sh")
FAKE_PROC_NAME = "q4test-resident"
PATTERN = "[q]4test-resident"
STRATA_ARGV = "strata-q4-lite --serve"      # 35B 引擎口径（反向模式的 C2 应命中）
LLAMA_ARGV = "llama-server --model /x.gguf"  # 27B 口径（反向模式不该命中）

fails = []
passed = 0


def check(cond, label, detail=""):
    global passed
    if isinstance(detail, (list, tuple)):
        detail = " | ".join(str(x).strip() for x in detail)
    print(("  [PASS] " if cond else "  [FAIL] ") + label + (("  " + str(detail)) if detail and not cond else ""))
    if cond:
        passed += 1
    else:
        fails.append(label)


def make_fakebin(tmp):
    """假 nvidia-smi：memory.used / clocks.sm 从环境变量取，其余透传真二进制。"""
    real = shutil.which("nvidia-smi") or "/usr/lib/wsl/lib/nvidia-smi"
    d = os.path.join(tmp, "fakebin")
    os.makedirs(d, exist_ok=True)
    p = os.path.join(d, "nvidia-smi")
    with open(p, "w") as f:
        # 只拦「单字段」查询：gpu-check.py 的整串 QUERY 里也含 memory.used，
        # 若一并拦下会把它毒化成 parsing 失败（第一次跑就是这样 rc=3）。
        f.write(
            f"#!/usr/bin/env bash\n"
            'q="$*"\n'
            'case "$q" in\n'
            '  *memory.used*)\n'
            f'    case "$q" in *memory.total*) exec "{real}" "$@" ;; esac\n'
            '    echo "${FAKE_VRAM:-0}"; exit 0 ;;\n'
            '  *clocks.sm*)   echo "${FAKE_SM:-2100}"; exit 0 ;;\n'
            "esac\n"
            f'exec "{real}" "$@"\n'
        )
    os.chmod(p, 0o755)
    return d


def spawn_fake_proc(argv0=FAKE_PROC_NAME):
    """起一个 args 里带指定 argv[0] 的假进程（exec -a 改 argv[0]）。"""
    p = subprocess.Popen(["bash", "-c", f'exec -a "{argv0}" sleep 120'],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(50):
        out = subprocess.run(["ps", "-eo", "args="], capture_output=True, text=True).stdout
        if argv0 in out:
            return p
        time.sleep(0.05)
    return p


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def busy_port():
    s = socket.socket()
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    s.bind(("127.0.0.1", 0))
    s.listen(1)
    return s, s.getsockname()[1]


def write_lease(tmp, name, content, minutes=None):
    """写一份租约；minutes 给了就按 now+minutes 生成 exp。"""
    p = os.path.join(tmp, name)
    if minutes is not None:
        now = int(time.time())
        content = f"by=自证用例\ngrant=TEST-LEASE\nexp={now + minutes * 60}\nbegan=self-test\n"
    with open(p, "w") as f:
        f.write(content)
    return p


def run_gate(tmp, fakebin, vram, port, lease=None, extra_env=None, args=()):
    env = dict(os.environ)
    env["PATH"] = fakebin + ":" + env.get("PATH", "")
    env["FAKE_VRAM"] = str(vram)
    env["FAKE_SM"] = "2100"
    env["PREGATE_PS_PATTERN"] = PATTERN
    env["PREGATE_WINDOW_LEASE"] = lease or os.path.join(tmp, "no-such-lease")
    env["PORT"] = str(port)
    env.pop("OVERRIDE", None)
    if extra_env:
        env.update(extra_env)
    r = subprocess.run(["bash", TOOL, *args], capture_output=True, text=True, env=env, cwd=ROOT)
    return r.returncode, (r.stdout or "") + (r.stderr or "")


def good_lease(tmp):
    return write_lease(tmp, "lease-ok.lease", None, minutes=60)


def main():
    tmp = tempfile.mkdtemp(prefix="pregate-test-")
    fakebin = make_fakebin(tmp)
    lease_ok = good_lease(tmp)

    print("== 一阶：坏环境必红（假常驻进程 + 显存 20000 MiB + 端口被占 + 无租约）==")
    proc = spawn_fake_proc()
    srv, bport = busy_port()
    try:
        rc, out = run_gate(tmp, fakebin, 20000, bport)
        check(rc == 10, "rc=10（拒绝启动）", f"实际 rc={rc}")
        check("C2 有常驻模型进程" in out, "C2 抓到常驻模型进程")
        check("C3 显存未释放" in out, "C3 抓到显存未释放")
        check("C4 端口" in out and "已被占用" in out, "C4 抓到端口被占")
        check("C5 无窗口租约" in out, "C5 抓到「无窗口租约」")
        check("坏项=4 项" in out, "坏项计数=4", [l for l in out.splitlines() if "坏项" in l])
        check("通过数=1/5" in out, "通过数=1/5（只有 C1 过）", [l for l in out.splitlines() if "通过数" in l])
        check("W2 使用测试专用进程模式" in out, "W2 自曝用了自证钩子")
    finally:
        srv.close()

    print("== 二阶：干净环境 + 有效租约必绿 ==")
    proc.terminate()
    proc.wait(timeout=5)
    cport = free_port()
    rc2, out2 = run_gate(tmp, fakebin, 100, cport, lease=lease_ok)
    check(rc2 == 0, "rc=0（放行）", f"实际 rc={rc2}")
    check("通过数=5/5" in out2, "通过数=5/5", [l for l in out2.splitlines() if "通过数" in l])
    check("C5 窗口租约有效" in out2, "C5 报出租约有效与剩余时间",
          [l for l in out2.splitlines() if "C5" in l])
    check("W1 时钟偏低" not in out2, "无 W1（时钟 2100 MHz ≥ 1000）",
          [l for l in out2.splitlines() if "W1" in l])

    print("== 三阶：负控（二阶基础上只把假进程放回去）==")
    proc2 = spawn_fake_proc()
    try:
        rc3, out3 = run_gate(tmp, fakebin, 100, cport, lease=lease_ok)
        check(rc3 == 10, "rc=10", f"实际 rc={rc3}")
        check("坏项=1 项" in out3, "坏项恰好=1（只有 C2）", [l for l in out3.splitlines() if "坏项" in l])
        check("C3 显存未释放" not in out3, "C3 未误报")
        check("已被占用" not in out3, "C4 未误报")
        # 三阶里 C5 是绿的（有有效租约），所以不能断言「输出里没有 C5」——
        # 那正是上一版负控假绿的老坑：ok 行本身也带 "C5"。这里断言 C5 产出的是 ok 而不是 FAIL。
        check("C5 窗口租约有效" in out3, "C5 未误报（报的是有效，不是坏项）",
              [l for l in out3.splitlines() if "C5" in l])
    finally:
        proc2.terminate()
        proc2.wait(timeout=5)

    print("== C5 三态：缺失 / 过期 / 缺字段，各只红 C5 ==")
    l_expired = write_lease(tmp, "lease-expired.lease", None, minutes=-30)
    rc6, out6 = run_gate(tmp, fakebin, 100, cport, lease=l_expired)
    check(rc6 == 10, "过期租约 ⇒ rc=10", f"实际 rc={rc6}")
    check("坏项=1 项" in out6 and "C5 窗口租约已过期" in out6, "过期租约只红 C5 且点明「已过期」",
          [l for l in out6.splitlines() if "坏项" in l or "C5" in l])

    l_partial = write_lease(tmp, "lease-partial.lease", "by=自证用例\nexp=9\n")
    rc7, out7 = run_gate(tmp, fakebin, 100, cport, lease=l_partial)
    check(rc7 == 10, "缺 grant= ⇒ rc=10", f"实际 rc={rc7}")
    check("C5 租约缺字段" in out7, "缺字段被点名（不是笼统报脏）",
          [l for l in out7.splitlines() if "C5" in l])

    rc8, out8 = run_gate(tmp, fakebin, 100, cport, lease=os.path.join(tmp, "not-there.lease"))
    check(rc8 == 10 and "C5 无窗口租约" in out8, "租约文件不存在 ⇒ 只红 C5",
          [l for l in out8.splitlines() if "C5" in l])

    print("== 反向模式 --for-27b：干净放行 / 35B 在跑必挡 / 27B 自身不算脏 ==")
    rc9, out9 = run_gate(tmp, fakebin, 100, cport, args=["--for-27b"])  # 无租约
    check(rc9 == 0, "无租约也不挡 27B（C5 不参与反向模式）", f"实际 rc={rc9}")
    check("通过数=4/4" in out9, "反向模式通过数=4/4", [l for l in out9.splitlines() if "通过数" in l])

    p27 = spawn_fake_proc(LLAMA_ARGV)
    try:
        rc10, out10 = run_gate(tmp, fakebin, 100, cport, args=["--for-27b"],
                               extra_env={"PREGATE_PS_PATTERN": ""})
        check(rc10 == 0, "27B 自己在跑不算脏（rc=0）", f"实际 rc={rc10}")
        check("C2 有常驻模型进程" not in out10, "C2 未把 27B 判成脏")
    finally:
        p27.terminate()
        p27.wait(timeout=5)

    p35 = spawn_fake_proc(STRATA_ARGV)
    try:
        rc11, out11 = run_gate(tmp, fakebin, 100, cport, args=["--for-27b"],
                               extra_env={"PREGATE_PS_PATTERN": ""})
        check(rc11 == 10, "35B 引擎在跑 ⇒ 起 27B 被拒（rc=10）", f"实际 rc={rc11}")
        check("C2 有常驻模型进程" in out11 and "strata-q4-lite" in out11, "C2 点到 35B 引擎那行",
              [l for l in out11.splitlines() if "C2" in l])
    finally:
        p35.terminate()
        p35.wait(timeout=5)

    print("== 出口语义：OVERRIDE / --report-only / 租约工具 begin-end ==")
    proc3 = spawn_fake_proc()
    try:
        rc4, out4 = run_gate(tmp, fakebin, 20000, cport, extra_env={"OVERRIDE": "自证用例"})
        check(rc4 == 0, "OVERRIDE 显式跳过 ⇒ rc=0", f"实际 rc={rc4}")
        check("[pregate][OVERRIDE]" in out4 and "自证用例" in out4, "OVERRIDE 理由被打印")
        rc5, out5 = run_gate(tmp, fakebin, 20000, cport, args=["--report-only"])
        check(rc5 == 0, "--report-only 不改 rc（rc=0）", f"实际 rc={rc5}")
        check("report-only" in out5, "--report-only 前缀出现")
        # 此时 proc3 在跑（C2 红）且显存 20000（C3 红）⇒ report-only 必须照实报 2 项，只是不改 rc。
        rc12, out12 = run_gate(tmp, fakebin, 20000, cport, lease=lease_ok, args=["--report-only"])
        check(rc12 == 0 and "坏项=2 项" in out12, "--report-only 仍照实报坏项（2 项）",
              [l for l in out12.splitlines() if "坏项" in l])
        rc13, out13 = run_gate(tmp, fakebin, 100, cport, args=["--bogus"])
        check(rc13 == 64, "未知参数 ⇒ rc=64", f"实际 rc={rc13}")
    finally:
        proc3.terminate()
        proc3.wait(timeout=5)

    # 租约工具本身：begin 让 C5 变绿，end 让它变红（门禁与工具必须同一口径）
    l_tool = os.path.join(tmp, "lease-tool.lease")
    env = dict(os.environ); env["PREGATE_WINDOW_LEASE"] = l_tool
    b = subprocess.run(["bash", WINDOW, "begin", "--grant", "TEST-TOOL", "--minutes", "5"],
                       capture_output=True, text=True, env=env)
    check(b.returncode == 0 and os.path.exists(l_tool), "window.sh begin 写出租约", b.stderr[-200:])
    rc14, out14 = run_gate(tmp, fakebin, 100, cport, lease=l_tool)
    check(rc14 == 0 and "grant=TEST-TOOL" in out14, "工具写的租约被门禁认（C5 绿）",
          [l for l in out14.splitlines() if "C5" in l])
    e = subprocess.run(["bash", WINDOW, "end"], capture_output=True, text=True, env=env)
    check(e.returncode == 0 and not os.path.exists(l_tool), "window.sh end 删掉租约")
    rc15, out15 = run_gate(tmp, fakebin, 100, cport, lease=l_tool)
    check(rc15 == 10 and "C5 无窗口租约" in out15, "end 之后门禁立刻变红（不留隐形窗口）",
          [l for l in out15.splitlines() if "C5" in l])
    b2 = subprocess.run(["bash", WINDOW, "begin", "--minutes", "5"], capture_output=True, text=True, env=env)
    check(b2.returncode == 64, "begin 不给 --grant ⇒ rc=64（凭空的窗口不算窗口）", f"实际 rc={b2.returncode}")

    print()
    if fails:
        print(f"坏项 {len(fails)}：{fails}")
        print(f"通过数 {passed}/{passed + len(fails)}")
        return 1
    print("坏项 无")
    print(f"通过数 {passed}/{passed}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
