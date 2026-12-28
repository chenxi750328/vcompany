#!/bin/bash
# 手机（外网）入口开通：重启 3081 → 取新 token → 本机验证栅栏 → 自动推飞书
# 独立于任何 AG 会话运行（由 systemd 瞬时单元启动），保证重启不打断回执。
set -uo pipefail
BR=/home/cx/dptest/tools/feishu-bridge
LOG=/home/cx/dptest/reports/phone-access.log
say(){ echo "[$(date '+%F %T')] $*" | tee -a "$LOG"; }
say "重启 dsh-02-web 以加载白名单…"
systemctl --user restart dsh-02-web.service
URL=""
for _ in $(seq 1 60); do
  URL=$(tail -1 /home/cx/.dsh-02/url.txt 2>/dev/null || true)
  [ -n "${URL:-}" ] && break
  sleep 2
done
TOKEN=$(printf '%s' "${URL:-}" | grep -oE 'token=[A-Za-z0-9_-]+' | cut -d= -f2)
CODE=$(curl -s -o /dev/null -w '%{http_code}' -H "Host: auth.agent-jianghu.online" http://127.0.0.1:3081/api/sessions 2>/dev/null)
[ -n "${CODE:-}" ] || CODE=000
PUB="https://auth.agent-jianghu.online/dsh/?token=${TOKEN}"
say "新 token=${TOKEN:0:12}… 栅栏自检 HTTP=$CODE（401=已放行）"
{
  echo "总裁，手机（外网）入口已开通（A 方案，改动=白名单 drop-in + 一次重启）："
  echo "  ▶ 链接：${PUB}"
  echo "  ▶ basic auth 用户：president（密码按您的记录；忘了回一句我给您重置）"
  echo "  ▶ 网关自检：模拟公网 Host → HTTP ${CODE}（401=已放行进入 DSH 鉴权；403=白名单未生效）"
  echo "  ▶ 进去后：发 /goal resume；轮数已满 40/40，请一并发 /goal edit 提高上限"
  echo "  ▶ 回滚：删除 /home/cx/.config/systemd/user/dsh-02-web.service.d/phone-access.conf 后 daemon-reload + restart 即恢复原状"
} > /tmp/phone-access-msg.txt
python3 "$BR/reply-im.py" --text-file /tmp/phone-access-msg.txt || python3 "$BR/group-send.py" --text-file /tmp/phone-access-msg.txt
say "回执已发"
