#!/bin/bash
# rescue-drill.sh —— 救援能力定期演练（质量活动 ✓ 不弄坏主力 ✗）
set -uo pipefail
cd "$(dirname "$0")/.." || exit 1
pass=0; fail=0
chk(){ if [ "$1" = "$2" ]; then echo "  ✅ $3"; pass=$((pass+1)); else echo "  ❌ $3（实际 $1）"; fail=$((fail+1)); fi; }
code=$(curl -s -o /dev/null -w '%{http_code}' -m 8 http://127.0.0.1:3089/ 2>/dev/null)
chk "$code" "401" "救援实例可达（3089 返回 $code）"
n=$(ls -d /home/cx/.config/dsh-guard/snapshots/dsh-02-web/*/ 2>/dev/null | wc -l)
[ "$n" -ge 1 ] && { echo "  ✅ 回滚快照存在（$n 份）"; pass=$((pass+1)); } || { echo "  ❌ 无回滚快照"; fail=$((fail+1)); }
cp /home/cx/.dsh-02/profiles/web/cordis.patch.yml /tmp/_drill.yml 2>/dev/null
timeout 150 tools/dsh-config-apply.sh /tmp/_drill.yml --dry-run >/tmp/_drill.out 2>&1
grep -q "探活通过" /tmp/_drill.out && { echo "  ✅ 修复工具可用（探活通过、未重启正式服务）"; pass=$((pass+1)); } || { echo "  ❌ 修复工具异常"; fail=$((fail+1)); }
rescue_patch=$(ls /home/cx/.dsh-rescue/profiles/web/cordis.patch.yml 2>/dev/null | wc -l)
chk "$rescue_patch" "0" "救援实例无自定义 patch（独立于主力 ✓）"
echo; echo "  演练结果: 通过 $pass ｜ 失败 $fail"
mkdir -p reports; echo "{\"ts\":$(date +%s),\"pass\":$pass,\"fail\":$fail}" >> reports/rescue-drill.jsonl
[ "$fail" = 0 ]
