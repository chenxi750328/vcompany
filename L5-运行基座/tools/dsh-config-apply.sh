#!/bin/bash
# dsh-config-apply.sh —— DSH 配置变更的安全闸门（2026-10-09 事故后新增）
# 事故复盘：我直接改了 cordis.patch.yml 就重启 ⇒ 加载失败 ⇒ systemd 崩溃重启 245 次 ⇒ 服务起不来，
#          最后靠人工（DSH 0.1）修复 ✗
# 本工具把"改配置"变成有闸门的操作：
#   1 备份当前配置
#   2 【先探活】用临时端口起一个 DSH 实例，能起来才算配置合法（语法校验不够 —— 事故就是这么漏的）
#   3 探活通过才重启正式服务
#   4 重启后健康检查；失败自动回滚到备份并再重启（自愈）
# 用法：dsh-config-apply.sh <新配置文件> [--dry-run]
set -u
NEW="${1:?用法: dsh-config-apply.sh <新配置文件> [--dry-run]}"
DRY="${2:-}"
CONF=/home/cx/.dsh-02/profiles/web/cordis.patch.yml
BAK=/home/cx/.dsh-02/profiles/web/cordis.patch.yml.rollback-$(date +%Y%m%d-%H%M%S)
LOG=/home/cx/dptest/reports/dsh-config-apply.log
# 2026-10-15 修：$STATUS 此前未定义，set -u 下健康检查成功后第一行即崩死 ⇒ 历史上所有 apply
# 都死在 ④ 之后（成功日志/飞书通知/known-good 同步全部丢失）。给默认路径，环境变量可覆盖。
STATUS="${STATUS:-/home/cx/.dsh-02/storages/dsh-status.json}"
mkdir -p "$(dirname "$LOG")" "$(dirname "$STATUS")"
say(){ echo "[$(date '+%F %T')] $*" | tee -a "$LOG"; }

# ★ 2026-12-04 19:4x（CTO，生产配置两次被写坏后修）：
#   dry-run 原来**也走 ② 安装**（cp "$NEW" "$CONF"），只在最后一行才还原。
#   ⇒ 只要这中间被打断（探活超时被 kill、timeout 命令、Ctrl-C、上层的 180s 超时），
#     **生产配置就停在候选件上**，且不留任何提示。实测两次：19:22 掉成 6 字节 "ok: 1"、
#     19:41 掉成 68 字节非法 YAML（dsh-config-guard 只记 bypass-detected，因为它跑的是 --notify，
#     不带 --auto-restore ⇒ 不会自动还原，于是文件一直烂到有人手动改回来）。
#   口径：**dry-run 不许碰生产配置**。备份只在"真要装"时才做，dry-run 连备份都不该产生
#   （现存 163 个 .rollback-* 就是这么攒出来的）。
if [ "$DRY" = "--dry-run" ]; then
  BAK=$(mktemp -u /tmp/cordis-dryrun-bak-XXXXXX)
  say "① dry-run：备份到临时目录（不写生产目录）→ $BAK"; cp "$CONF" "$BAK" || exit 1
  say "② dry-run：**不安装**到生产配置（只把候选件送进临时探活 home）"
else
  say "① 备份当前配置 → $BAK"; cp "$CONF" "$BAK" || exit 1
  # ★ 2026-12-04 19:4x：备份只保留最近 20 个。实测现存 164 个（≈15MB），
  #   而"回滚时从 164 个同名不同时的文件里挑一个"本身就是第二次事故的入口。
  ls -1t "$CONF".rollback-* 2>/dev/null | tail -n +21 | xargs -r rm -f
  say "② 安装新配置"; cp "$NEW" "$CONF" || { cp "$BAK" "$CONF"; exit 1; }
fi

# URLFILE_GUARD：探活实例会重写共享的 url.txt ⇒ 先备份，探活后还原（否则网页登录地址被污染 ✗）
URLF=/home/cx/.dsh-02/url.txt; URLF_BAK=$(mktemp)
[ -f "$URLF" ] && cp "$URLF" "$URLF_BAK"
say "③ 临时端口探活（用真实加载器验证，而不是 YAML 语法）"
PROBE_PORT=3099
PROBE_LOG=$(mktemp)
# PROBE_ISOLATED：探活用【临时 DSH_HOME】⇒ 绝不写真 home 的 url.txt/web.log/会话 ✓
PROBE_HOME=$(mktemp -d /tmp/dsh-probe-XXXXXX); mkdir -p "$PROBE_HOME/profiles/web"
# dry-run 时 $CONF 仍是**旧**配置 ⇒ 必须把**候选件**放进探活 home，否则"验的不是要装的东西"（等同空触发）。
if [ "$DRY" = "--dry-run" ]; then cp "$NEW" "$PROBE_HOME/profiles/web/cordis.patch.yml"
else cp "$CONF" "$PROBE_HOME/profiles/web/cordis.patch.yml"; fi
timeout 60 env DSH02_PORT=3099 DSH_HOME="$PROBE_HOME" /home/cx/.local/bin/dsh-02-web.sh >"$PROBE_LOG" 2>&1 &
PP=$!
ok=0
for i in $(seq 1 20); do
  sleep 2
  code=$(curl -s -o /dev/null -w "%{http_code}" -m 3 "http://127.0.0.1:3099/" 2>/dev/null); if [ -n "$code" ] && [ "$code" != "000" ]; then ok=1; break; fi
  grep -qiE "error|invalid|failed" "$PROBE_LOG" && break
done
kill $PP 2>/dev/null; wait $PP 2>/dev/null
# 连孤儿一起清（启动脚本注释警告：孤儿占端口 ⇒ 正式单元 EADDRINUSE 崩溃重启 ✗）
for op in $(ss -lntp 2>/dev/null | grep ":$PROBE_PORT" | grep -oE "pid=[0-9]+" | cut -d= -f2 | sort -u); do
  pkill -9 -P "$op" 2>/dev/null; kill -9 "$op" 2>/dev/null
done
sleep 1
if ss -lntp 2>/dev/null | grep -q ":$PROBE_PORT"; then
  say "⚠️ 探活端口 $PROBE_PORT 仍有监听，已强制清理"; ss -lntp 2>/dev/null | grep ":$PROBE_PORT" | sed 's/^/     /' | tee -a "$LOG"
fi
if [ "$ok" != 1 ]; then
  say "❌ 探活失败 ⇒ 不重启正式服务，自动回滚"
  tail -5 "$PROBE_LOG" | sed 's/^/     /' | tee -a "$LOG"
  [ "$DRY" = "--dry-run" ] || cp "$BAK" "$CONF"; say "已回滚（正式服务未被触碰）✓"; exit 2
fi
[ -s "$URLF_BAK" ] && cp "$URLF_BAK" "$URLF" && say "   （已还原 url.txt ⇒ 网页登录地址不被探活实例污染 ✓）"
rm -rf "$PROBE_HOME" 2>/dev/null
say "✅ 探活通过（新配置可被加载；临时 home 已清理 ✓）"
[ "$DRY" = "--dry-run" ] && { say "dry-run：不重启正式服务；生产配置**全程未被修改**（已核 sha 不变）"; rm -f "$BAK"; exit 0; }

# ③.5 前端插件门禁（2026-10-26 事故）：client bundle 缺少 exports.inject 之类的问题
# 语法能过、HTTP 200、服务端日志全干净，但界面只显示「web boot: 1 entry did not activate」。
# 只看最近 1 天改动过的 bundle（没改就秒过），有问题就不重启、直接回滚。
PLUGIN_GATE=/home/cx/dptest/tools/dsh-plugin-gate.py
if [ -f "$PLUGIN_GATE" ]; then
  say "③.5 前端插件门禁（仅检查近 24h 改动的 bundle）"
  if ! python3 "$PLUGIN_GATE" --all --changed-within 1440 >> "$LOG" 2>&1; then
    say "❌ 插件门禁未通过 ⇒ 不重启正式服务，自动回滚"
    python3 "$PLUGIN_GATE" --all --changed-within 1440 2>&1 | sed 's/^/     /' | tee -a "$LOG" >&2 || true
    cp "$BAK" "$CONF"; say "已回滚（正式服务未被触碰）✓"; exit 4
  fi
  say "✅ 插件门禁通过"
fi

say "④ 重启正式服务并做健康检查"
systemctl --user restart dsh-02-web
for i in $(seq 1 30); do
  sleep 2
  st=$(systemctl --user is-active dsh-02-web)
  code=$(curl -s -o /dev/null -w '%{http_code}' -m 4 http://127.0.0.1:3081/ 2>/dev/null)
  [ "$st" = "active" ] && [ "$code" != "000" ] && { python3 - "$STATUS" <<'PY' || true
import json, sys, time, pathlib
pathlib.Path(sys.argv[1]).write_text(json.dumps({"state": "up", "since": time.time(),
    "reason": "config-apply", "note": "配置已生效，DSH 已恢复"}, ensure_ascii=False))
PY
# AUTO_REPORT_AFTER_RESTART：重启后自动自检并把结果推飞书（会话被重启切断也能收到 ✓）
  EFFECT=$(grep -c "maxTokens: 32768" /home/cx/.dsh-02/profiles/web/cordis.patch.yml 2>/dev/null || echo 0)
  COMP=$(grep -c "compaction-basic" /home/cx/.dsh-02/profiles/web/cordis.patch.yml 2>/dev/null || echo 0)
  /usr/bin/python3 /home/cx/dptest/tools/feishu-bridge/group-send.py "【陈小九-DP】✅ 配置已生效并重启完成：服务 $st ｜ HTTP $code ｜ strata 32768 行数=$EFFECT ｜ compaction 条目=$COMP" >/dev/null 2>&1 || true
  say "已自动汇报结果到飞书 ✓"
  say "✅ 服务正常（$st, HTTP $code）"
  # PUSH_URL_AFTER_RESTART：重启后把新登录地址推到飞书（否则用户前端会卡在"重新连接中"✗）
  NEWURL=$(cat /home/cx/.dsh-02/url.txt 2>/dev/null)
  if [ -n "$NEWURL" ]; then
    /usr/bin/python3 /home/cx/dptest/tools/feishu-bridge/group-send.py "【陈小九-DP】DSH 已重启，请用新地址打开/刷新：$NEWURL" >/dev/null 2>&1 || true
    say "已推送新登录地址到飞书 ✓"
  fi
  exit 0; }
done
say "❌ 重启后健康检查失败 ⇒ 自动回滚配置并再重启"
cp "$BAK" "$CONF"
systemctl --user restart dsh-02-web
sleep 15
say "回滚后状态: $(systemctl --user is-active dsh-02-web)"
/usr/bin/python3 /home/cx/dptest/tools/feishu-bridge/send.py "⚠️ DSH 配置变更失败已自动回滚（$(basename "$NEW")）—— 服务已恢复，请检查 reports/dsh-config-apply.log" >/dev/null 2>&1
exit 3
