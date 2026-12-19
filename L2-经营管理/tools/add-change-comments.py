#!/usr/bin/env python3
"""给两处配置补改动注释（幂等）"""
import shutil
import time
import _cli
_cli.parse_args(prog="tools/add-change-comments.py",
                description="给两处配置补改动注释（幂等）")

STAMP = "2026-10-27"

# ---------- 1) cordis.patch.yml ----------
P1 = "/home/cx/.dsh-02/profiles/web/cordis.patch.yml"
src = open(P1, encoding="utf-8").read()

add1 = """      config:
        # 2026-10-27 DP：删除 summarizationProvider / summarizationModel（原 cursor-sdk / grok-4.7）。
        # 原因：Cursor 账号额度耗尽（kimi-k3/composer-2.5/grok-4.6/glm-5.2/claude-opus-5 实测全 500
        # "You're out of usage"），压缩必然失败并进入重试风暴。删除后 configured="" ，
        # summarizeWithLlm 回退 latest = 会话自己的模型。回退：cp cordis.patch.yml.bak-last-20261027-112930
"""
old1 = """      config:
        maxTokens: 16384 # 该模型输出上限 16384 ✓"""
new1 = add1 + """        maxTokens: 16384 # 该模型输出上限 16384 ✓"""
if "2026-10-27 DP：删除 summarizationProvider" in src:
    print("cordis.patch.yml: 摘要路由注释已存在，跳过")
elif src.count(old1) == 1:
    src = src.replace(old1, new1)
    print("cordis.patch.yml: 已加摘要路由改动注释")
else:
    print(f"cordis.patch.yml: 锚点命中 {src.count(old1)} 次，跳过")

# 128k 条目注释
add2 = """          # 2026-10-27 DP：补回 128k 档（此前漏配 → 吃全局默认 headroom 65536 →
          # 阈值被压到 min(98304, 131072-16384-65536)=49152，每步撞线致压缩死循环；
          # 补 16384 后阈值恢复到 98304）。回退：cp cordis.patch.yml.bak-128kfix-20261027-143248
          - provider: ollama
            model: qwen3.8:27b-128k
            headroomTokens: 16384
"""
old2 = """          - provider: ollama
            model: qwen3.8:27b-128k
            headroomTokens: 16384
"""
if "2026-10-27 DP：补回 128k 档" in src:
    print("cordis.patch.yml: 128k 注释已存在，跳过")
elif src.count(old2) == 1:
    src = src.replace(old2, add2)
    print("cordis.patch.yml: 已加 128k 补配注释")
else:
    print(f"cordis.patch.yml: 128k 锚点命中 {src.count(old2)} 次，跳过")

open(P1, "w", encoding="utf-8").write(src)

import yaml


class L(yaml.SafeLoader):
    pass


L.add_multi_constructor("tag:yaml.org,2002:js", lambda l, s, n: "<js>")
L.add_constructor("!js", lambda l, n: "<js>")
doc = yaml.load(open(P1, encoding="utf-8"), Loader=L)
print("cordis.patch.yml YAML 校验: OK, 顶层条目", len(doc))

# ---------- 2) run-128k.sh ----------
P2 = "/home/cx/dptest/kv-lanes/run-128k.sh"
src2 = open(P2, encoding="utf-8").read()
add3 = """# 2026-10-27 DP: slot-save-path 从 ./slots（根盘 /home/cx/dptest/kv-lanes/slots 一天写 95GB，
#   撑爆宿主 E 盘 969GB 导致 WSL 无法启动）迁到 H 盘 /mnt/h/kv-slots；并装 kv-slots-cleanup.timer
#   每小时只保留最新 8 个检查点。回退：cp run-128k.sh.bak-slotpath-20261027-164711 run-128k.sh
mkdir -p /mnt/h/kv-slots
"""
old3 = "mkdir -p /mnt/h/kv-slots\n"
if "2026-10-27 DP: slot-save-path" in src2:
    print("run-128k.sh: 注释已存在，跳过")
elif src2.count(old3) == 1:
    src2 = src2.replace(old3, add3)
    open(P2, "w", encoding="utf-8").write(src2)
    print("run-128k.sh: 已加改动注释")
else:
    print(f"run-128k.sh: 锚点命中 {src2.count(old3)} 次，跳过")

import subprocess
r = subprocess.run(["bash", "-n", P2], capture_output=True, text=True)
print("run-128k.sh 语法检查:", "通过" if r.returncode == 0 else r.stderr[:200])
