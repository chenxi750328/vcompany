#!/bin/bash
# dsh-preset-apply.sh —— 预设包(preset)变更闸门（2026-11-21 22:11 事故后新增）
# 事故：我直接写生产 ~/.dsh-02/profiles/web/node_modules/@vcompany/dsh-preset-*/cordis.patch.yml，
#       缩进写坏 ⇒ YAML 坏、persona 失效，重启后才发现。主配置有闸门，预设包当时是法外之地。
# 本闸门四步（与 dsh-config-apply.sh 同口径）：
#   ① 语义预检：preset-yaml-check.py（YAML 可解析 + persona 段完整），坏的连装都不装
#   ② 备份目标 + 安装候选
#   ③ 隔离探活：临时 DSH_HOME（node_modules 软链回真实包）+ 3099 端口起一次性实例，
#      再用它自己的 RPC 做【真加载】：agentPresets/list 里必须有这个 preset，且
#      session/create --preset <id> 必须成功（YAML 坏/组合失败会在这里炸，而不是重启后才发现）
#   ④ 通过则保留（重启正式服务由调用方/流程决定）；失败自动回滚，正式服务完全不碰
# 用法: dsh-preset-apply.sh <候选 cordis.patch.yml> --to <目标包目录> [--dry-run]
set -u
CAND="${1:?用法: dsh-preset-apply.sh <候选 cordis.patch.yml> --to <目标包目录> [--dry-run]}"
shift || true
TO=""; DRY=""
while [ $# -gt 0 ]; do
  case "$1" in
    --to) TO="${2:-}"; shift 2;;
    --dry-run) DRY="--dry-run"; shift;;
    *) echo "未知参数: $1" >&2; exit 1;;
  esac
done
[ -n "$TO" ] || { echo "缺 --to <目标包目录>" >&2; exit 1; }
[ -f "$CAND" ] || { echo "候选文件不存在: $CAND" >&2; exit 1; }
[ -d "$TO" ] || { echo "目标包目录不存在: $TO" >&2; exit 1; }
TARGET="$TO/cordis.patch.yml"
PKG=$(basename "$TO")
PRESET_ID="${PKG#dsh-preset-}"
LOG=/home/cx/dptest/reports/dsh-preset-apply.log
BAK="$TARGET.rollback-$(date +%Y%m%d-%H%M%S)"
PROBE_PORT=3099
say(){ echo "[$(date '+%F %T')] $*" | tee -a "$LOG"; }

say "① 语义预检（preset-yaml-check.py）"
CHK=$(python3 /home/cx/dptest/tools/preset-yaml-check.py "$CAND" 2>&1); CHK_RC=$?
echo "$CHK" | sed 's/^/     /' | tee -a "$LOG" >/dev/null
if [ "$CHK_RC" != 0 ]; then
  say "❌ 预检未通过（rc=$CHK_RC）⇒ 什么都没装（生产未触碰）"; exit 2
fi

say "② 备份 → $BAK"; cp "$TARGET" "$BAK" 2>/dev/null || say "   （目标原本不存在，跳过备份）"
say "③ 安装候选到 $TARGET"; cp "$CAND" "$TARGET" || { [ -f "$BAK" ] && cp "$BAK" "$TARGET"; exit 1; }

say "④ 隔离探活（临时 DSH_HOME + $PROBE_PORT，软链真实 node_modules）"
URLF=/home/cx/.dsh-02/url.txt; URLF_BAK=$(mktemp); [ -f "$URLF" ] && cp "$URLF" "$URLF_BAK"
PROBE_HOME=$(mktemp -d /tmp/dsh-preset-probe-XXXXXX); mkdir -p "$PROBE_HOME/profiles/web"
ln -s /home/cx/.dsh-02/profiles/web/node_modules "$PROBE_HOME/profiles/web/node_modules"
# 预设是「按 profiles/web/package.json + .dsh-market/state.json 注册」的，只拷 cordis.patch.yml
# 会让探活实例只剩内置 standard/ptc/minimal/cordis（2026-11-21 实测）⇒ 必须一并带上注册信息
cp /home/cx/.dsh-02/profiles/web/cordis.patch.yml "$PROBE_HOME/profiles/web/cordis.patch.yml"
[ -f /home/cx/.dsh-02/profiles/web/package.json ] && cp /home/cx/.dsh-02/profiles/web/package.json "$PROBE_HOME/profiles/web/package.json"
mkdir -p "$PROBE_HOME/profiles/web/.dsh-market"
[ -f /home/cx/.dsh-02/profiles/web/.dsh-market/state.json ] && cp /home/cx/.dsh-02/profiles/web/.dsh-market/state.json "$PROBE_HOME/profiles/web/.dsh-market/state.json"
PLOG=$(mktemp)
timeout 90 env DSH02_PORT=$PROBE_PORT DSH_HOME="$PROBE_HOME" /home/cx/.local/bin/dsh-02-web.sh >"$PLOG" 2>&1 &
PP=$!
ok=0; for i in $(seq 1 25); do sleep 2; [ -f "$PROBE_HOME/url.txt" ] && { ok=1; break; }; grep -qiE "error|invalid|failed" "$PLOG" && break; done
LOAD_OK=0
if [ "$ok" = 1 ]; then
  say "   探活实例已起，做真加载：agentPresets/list + session/create --preset $PRESET_ID"
  LIST_OK=0
  for t in 1 2 3 4 5 6; do
    if DSH_HOME="$PROBE_HOME" timeout 40 node /home/cx/dptest/tools/dsh-rpc.mjs call --method agentPresets/list --args '{}' --envelope empty --raw 2>>"$PLOG" \
       | grep -q "\"$PRESET_ID\""; then LIST_OK=1; break; fi
    sleep 3
  done
  if [ "$LIST_OK" = 1 ]; then
    if DSH_HOME="$PROBE_HOME" timeout 60 node /home/cx/dptest/tools/dsh-rpc.mjs create --preset "$PRESET_ID" --cwd /home/cx/dptest --title "preset-gate-probe" >>"$PLOG" 2>&1; then
      LOAD_OK=1
    else
      say "   ❌ session/create 用该 preset 失败（组合加载不通过）"
    fi
  else
    say "   ❌ agentPresets/list 里没有 $PRESET_ID（预设未被识别 ⇒ YAML 可能坏）"
  fi
fi
kill $PP 2>/dev/null; wait $PP 2>/dev/null
for op in $(ss -lntp 2>/dev/null | grep ":$PROBE_PORT" | grep -oE "pid=[0-9]+" | cut -d= -f2 | sort -u); do pkill -9 -P "$op" 2>/dev/null; kill -9 "$op" 2>/dev/null; done
sleep 1; rm -rf "$PROBE_HOME" 2>/dev/null
[ -s "$URLF_BAK" ] && cp "$URLF_BAK" "$URLF"

if [ "$LOAD_OK" != 1 ]; then
  say "❌ 真加载未通过 ⇒ 自动回滚（正式服务未被触碰）"
  tail -6 "$PLOG" | sed 's/^/     /' | tee -a "$LOG"
  [ -f "$BAK" ] && cp "$BAK" "$TARGET"; say "已回滚 ✓"; exit 3
fi
say "✅ 预检+真加载均通过"
[ "$DRY" = "--dry-run" ] && { [ -f "$BAK" ] && cp "$BAK" "$TARGET"; say "dry-run：已还原目标（生产不变）"; exit 0; }
say "已就位：重启正式服务后生效（重启按 DSH 纪律：systemctl --user restart dsh-02-web.service）"
exit 0
