#!/bin/bash
# check-rules.sh —— AG 全局规则的【可自动执行检查】（规则没绑检查 = 嘴炮 ✗）
# 每条规则必须能在这里跑出一条判定：PASS / FAIL / 无自动检查（明说不装 ✓）
# 用法：bash tools/check-rules.sh   （只读，不改任何东西 ✓）
set -uo pipefail
cd "$(dirname "$0")/.." || exit 1
pass=0; fail=0; noc=0
C(){ # C <规则号> <说明> <命令...>
  local id="$1" desc="$2"; shift 2
  if out=$("$@" 2>&1); then echo "  ✅ [$id] $desc"; pass=$((pass+1))
  else echo "  ❌ [$id] $desc  ⇒ ${out:0:120}"; fail=$((fail+1)); fi
}
N(){ echo "  ⚠️  [$1] $2  ⇒ 【无自动检查·待补】"; noc=$((noc+1)); }

echo "=== AG 规则自动检查 $(date '+%F %T') ==="

# R1 提交必须用公司身份（映射表：chenxiaojiu@vcompany.local 等）
C R1 "提交身份符合 AGENTS.md 映射表" bash -c '
  a=$(git log -1 --format=%ae 2>/dev/null)
  case "$a" in *@vcompany.local) exit 0;; *) echo "最近提交者=$a 期望 *@vcompany.local"; exit 1;; esac'

# R2 受管服务必须活着（oneshot 看"上次运行成功"）
C R2 "受管服务存活（含 oneshot 判据）" bash -c '
  bad=""
  for s in feishu-bridge feishu-bridge-multi feishu-mirror llm-gate gpu-mutex-enforcer dsh-02-web strata-fault-watchdog; do
    st=$(systemctl --user is-active $s 2>/dev/null)
    if [ "$st" != active ]; then
      r=$(systemctl --user show -p Result --value $s 2>/dev/null); e=$(systemctl --user show -p ExecMainStatus --value $s 2>/dev/null)
      [ "$r" = success ] && [ "${e:-1}" = 0 ] || bad="$bad $s($st)"
    fi
  done
  [ -z "$bad" ] || { echo "未存活:$bad"; exit 1; }'

# R3 插件必须能加载（宿主升级后回归）
C R3 "插件冒烟测试通过（apply() 不抛）" bash tools/plugin-smoke.sh

# R4 配置改动必须走闸门（未被绕过）
C R4 "DSH/服务配置未被绕过安全闸门修改" bash -c '
  python3 /home/cx/dptest/tools/restart-guard.py >/tmp/_rg.out 2>&1
  grep -q "被绕过" /tmp/_rg.out && { echo "$(grep -m1 被绕过 /tmp/_rg.out)"; exit 1; }
  exit 0'

# R5 定时器节奏必须是"分钟级"（我曾写成每秒 ⇒ 刷屏 ✗）
C R5 "守护定时器不是秒级（防告警洪水）" bash -c '
  bad=""
  for t in restart-guard dsh-config-guard health-watch; do
    f=/home/cx/.config/systemd/user/$t.timer; [ -f "$f" ] || continue
    grep -qE "OnCalendar=\*:\*:" "$f" && bad="$bad $t"
  done
  [ -z "$bad" ] || { echo "秒级定时器:$bad"; exit 1; }'

# R6：CI 测的是用量检测脚本本身。超限样例必须报红，脚本才算通过。
# 超限却不报红，用例失败，这里才记失败。现场用量数字不是本条的输入。
C R6 "用量检测：超限必须报红" bash tools/_test-check-usage-light.sh

# R7-R10 由「嘴炮」升级为真判定（2026-10-14 对抗测试：发现规则只声明不检查）
C R7 "IM 回帖回到原渠道（入站超 30 分钟必须有同渠道出站）" python3 tools/check-quality-closure.py r7
C R8 "IM 来源会话不得静默（有入站必须有出站账本）"           python3 tools/check-quality-closure.py r8
C R9 "高危操作先有回滚方案（改配置 ⇒ 有更早备份 + 台账）"     python3 tools/check-quality-closure.py r9
C R10 "代签改动可关停且有审计证据（热配置/插件/审计/unit）"   python3 tools/check-quality-closure.py r10
C R11 "质量门标题与实现一致（ci.sh 标题含 ** 必须有 find/glob）" python3 tools/check-quality-closure.py r11

echo
echo "结果: 通过 $pass ｜ 失败 $fail ｜ 暂无自动检查 $noc"
[ "$fail" = 0 ]

# 2026-11-25 DP：注入件的索引行告诉所有 AG「全文去查 rule-resolve」——
# 那就必须保证每条已批规则都查得到。resolver 曾只读 11-23 快照，之后新批规则全 UNKNOWN。
# 注意：必须先把上面的 fail 结论记下来，否则我这段会把 R6 那类真红掩盖成 rc=0（我第一版就掩盖了）。
_rc_before=$([ "$fail" = 0 ] && echo 0 || echo 1)
echo "── 判据：每条已批规则都能按 id 取到全文 ──"
python3 tools/rule-resolve.py --check-all || { echo "[check-rules] ❌ resolver 取不到部分已批规则"; _rc_before=1; }
exit $_rc_before

