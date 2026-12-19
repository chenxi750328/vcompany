#!/usr/bin/env python3
"""TSK-DEL-0457 AC6 可执行判据：投递封装对不存在会话必须拒绝，不得回报「已投递」。

判据（对应 AC6 + TC6）：
  G1 幽灵 sid       → 拒绝并报 E_TARGET_UNRESOLVED，信箱零新增（不建文件）
  G2 真 sid         → 正常入队（queued=true、delivered=false，不冒充已投递）
  G3 后台派发       → 队列消息真被 followup 投出并落 delivered.jsonl
  G4 死信           → 持续不可解析目标在 DEAD_AFTER 次后转 dead.jsonl 且停止重试
  G5 不谎报         → 拒绝渲染里不得出现「已投递」
  G6 回归           → canonicalSid 仍给裸 uuid 补 prefix（11-18 事故修复不回滚）

做法：把插件本体拷进临时目录 + 软链 @deepseek-ai（ESM 按导入文件路径解析，
不软链则 import 不了），设 DSH_HOME 隔离信箱，用桩 ctx 驱动，不碰真实信箱、不重启服务。
退出码 0=全绿，1=有红项。用法: python3 tools/check-deliver-guard.py
"""
import os
import shutil
import subprocess
import sys
import tempfile

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

BASE = "/home/cx/dptest"
PKG = f"{BASE}/tools/dsh-session-mail"
TEST = f"{PKG}/test/ac6-guard.mjs"
PROFILE_NM = "/home/cx/.dsh-02/profiles/web/node_modules"
DSH_NM = "/home/cx/.local/dsh-02/node_modules"


def build_sandbox(src=None):
    src = src or f"{PKG}/lib/index.js"
    t = tempfile.mkdtemp(prefix="deliver-guard-")
    os.makedirs(f"{t}/pkg/lib", exist_ok=True)
    shutil.copy2(src, f"{t}/pkg/lib/index.js")
    shutil.copy2(f"{PKG}/package.json", f"{t}/pkg/package.json")
    os.makedirs(f"{t}/node_modules/@deepseek-ai", exist_ok=True)
    linked = 0
    for root in (PROFILE_NM, DSH_NM):
        src = os.path.join(root, "@deepseek-ai")
        if not os.path.isdir(src):
            continue
        for name in os.listdir(src):
            dst = f"{t}/node_modules/@deepseek-ai/{name}"
            if os.path.exists(dst):
                continue
            os.symlink(os.path.join(src, name), dst)
            linked += 1
    shutil.copy2(TEST, f"{t}/ac6-guard.mjs")
    return t, linked


def main():
    ap = _UP()
    ap.add_argument("--src", default="", help="被测件路径（默认工作区版本；填 git show HEAD:… 的导出件可做「能判红」对照）")
    a = ap.parse_args()
    t, linked = build_sandbox(a.src or None)
    print("=" * 78)
    print("TSK-DEL-0457 AC6 判据：会话投递封装不得对幽灵 sid 回报「已投递」")
    print("=" * 78)
    print(f"沙箱={t}（DSH_HOME 隔离，@deepseek-ai 软链 {linked} 个）")
    print(f"被测件={a.src or (PKG + '/lib/index.js')}")
    try:
        p = subprocess.run([  # noqa: S603
            "node", f"{t}/ac6-guard.mjs"
        ], capture_output=True, text=True, timeout=180, cwd=t)
        out = (p.stdout or "") + (p.stderr or "")
        print(out.rstrip())
        rc = p.returncode
    finally:
        shutil.rmtree(t, ignore_errors=True)
    print("-" * 78)
    print("结论：" + ("全绿（ghost 拒绝 + 真投递可用 + 死信生效）" if rc == 0 else "有红项，见上"))
    return 0 if rc == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
