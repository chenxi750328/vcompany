#!/bin/bash
# safe-restart.sh —— 唯一正确的"改文件+重启服务"姿势（2026-10-09 事故后）
# 为什么存在：今天三次事故全是"改文件 → systemctl restart → 祈祷"造成的 ✗
# 流程：① 快照旧版 ② 预检（临时实例/探测命令）③ 重启 ④ 健康门 ⑤ 失败自动回滚 ⑥ 记台账
# 用法：safe-restart.sh --service llm-gate --files a.py,b.py --probe "curl -s -m 3 localhost:PORT/health" [--probe-cmd "..."]
set -uo pipefail
SVC=""; FILES=""; PROBE=""; PROBE_CMD=""; HEALTH_WAIT="${HEALTH_WAIT:-40}"
while [ $# -gt 0 ]; do case "$1" in
  --service) SVC="$2"; shift 2;; --files) FILES="$2"; shift 2;;
  --probe) PROBE="$2"; shift 2;; --probe-cmd) PROBE_CMD="$2"; shift 2;;
  --wait) HEALTH_WAIT="$2"; shift 2;; *) echo "未知参数 $1"; exit 64;; esac; done
[ -z "$SVC" ] && { echo "用法: safe-restart.sh --service X --files a,b --probe '<cmd>'"; exit 64; }
GUARD="${GUARD_DIR:-/home/cx/.config/dsh-guard}"; SNAP="$GUARD/snapshots/$SVC"; LEDGER="${RESTART_LEDGER:-/home/cx/dptest/reports/restart-ledger.jsonl}"
mkdir -p "$SNAP" "$(dirname "$LEDGER")"
STAMP=$(date +%Y%m%d-%H%M%S); say(){ echo "[$(date '+%F %T')] $*" | tee -a "$LEDGER"; }

say "① 快照当前版本（用于回滚）→ $SNAP/$STAMP"
IFS=',' read -ra FL <<< "$FILES"
for f in "${FL[@]}"; do [ -f "$f" ] && { mkdir -p "$SNAP/$STAMP/$(dirname "$f")"; cp "$f" "$SNAP/$STAMP/$f"; echo "   $f sha=$(sha256sum "$f" | cut -c1-16)"; }; done

if [ -n "$PROBE_CMD" ]; then
  say "② 预检：$PROBE_CMD"
  if ! eval "$PROBE_CMD" >>"$LEDGER" 2>&1; then
    say "❌ 预检失败 ⇒ 不重启（服务保持原状）"; exit 2
  fi
  say "   ✅ 预检通过"
else
  say "② 预检：未提供（跳过 —— 高风险服务建议提供）"
fi

say "③ 重启 $SVC"
systemctl --user restart "$SVC"
ok=0
code=""
for i in $(seq 1 $((HEALTH_WAIT/2))); do
  sleep 2
  st=$(systemctl --user is-active "$SVC")
  # ONESHOT（timer 驱动的 oneshot 服务）：两次运行之间本来就不 active
  #   ⇒ 判据改为"上次运行成功"（Result=success 且 ExecMainStatus=0），否则会误判失败并回滚 ✗
  if [ "$st" != "active" ]; then
    res=$(systemctl --user show -p Result --value "$SVC" 2>/dev/null)
    ec=$(systemctl --user show -p ExecMainStatus --value "$SVC" 2>/dev/null)
    if [ "$res" = "success" ] && [ "${ec:-1}" = "0" ]; then st="active"; fi
  fi
  [ "$st" = "active" ] || continue
  if [ -z "$PROBE" ]; then ok=1; break; fi
  code=$(eval "$PROBE" 2>/dev/null)
  [ -n "$code" ] && [ "$code" != "000" ] && { ok=1; break; }
done
if [ "$ok" = 1 ]; then
  say "✅ 健康门通过（$SVC active，探测=$code）"
  # 登记"已知良好"（守卫据此判定后续改动是否走了闸门 ✓）
  META="$GUARD/meta"; GOOD="$GUARD/known-good"
  mkdir -p "$META" "$GOOD"
  # TSK-DEL-0505：台账路径必须可注入（原来 heredoc 里硬编码 /home/cx/dptest/reports/restart-guard.jsonl）
  # 复用 GUARD_LEDGER —— restart-guard.py 读同一变量 ⇒ 一条真源
  python3 - "$SVC" "$FILES" "$META" "$GOOD" "${GUARD_LEDGER:-/home/cx/dptest/reports/restart-guard.jsonl}" <<'PY'
import hashlib, json, pathlib, sys, time
svc, files, meta, good = sys.argv[1], sys.argv[2].split(','), pathlib.Path(sys.argv[3]), pathlib.Path(sys.argv[4])
guard_ledger = pathlib.Path(sys.argv[5])   # TSK-DEL-0505：第 5 个参数 = 台账路径（可注入）
h = {}
for f in files:
    p = pathlib.Path(f)
    if not p.exists(): continue
    # 2026-11-24 TSK-DEL-0501 AC7 根因修复：键必须是**规范绝对路径**。
    # 原来用命令行原样传入的字符串做键 —— 传相对路径就写成相对键，
    # 而 restart-guard 的 cur 永远用 MANAGED 的绝对路径 ⇒ 恒判"文件被绕过"，永久假红。
    h[str(p.resolve())] = hashlib.sha256(p.read_bytes()).hexdigest()[:16]
    (good / f"{svc}__{p.name}").write_bytes(p.read_bytes())
m = meta / f"{svc}.json"
d = json.loads(m.read_text()) if m.exists() else {}
d["hashes"] = h; d["updated"] = time.time()
m.write_text(json.dumps(d))
print("   已知良好已登记:", svc, h)
PY
  python3 -c "
import json,time,pathlib,sys
__import__('pathlib').Path(__import__('os').environ.get('GUARD_LEDGER','/home/cx/dptest/reports/restart-guard.jsonl')).open('a',encoding='utf-8').write(json.dumps({'ts':time.time(),'kind':'safe-restart-ok','service':'$SVC'},ensure_ascii=False)+'\n')"
  exit 0
fi

# ROLLBACK_FROM_KNOWN_GOOD：优先回滚到【上次成功登记的已知良好】，它才是"能跑起来的版本"
say "❌ 健康门失败 ⇒ 回滚（优先用已知良好副本）"
restored=0
for f in "${FL[@]}"; do
  KG="$GUARD/known-good/${SVC}__$(basename "$f")"
  if [ -f "$KG" ]; then cp "$KG" "$f"; say "   还原 $f ← 已知良好"; restored=1
  elif [ -f "$SNAP/$STAMP/$f" ]; then cp "$SNAP/$STAMP/$f" "$f"; say "   还原 $f ← 本次快照（无已知良好，可能同样是坏版本）"; restored=1; fi
done
if [ "$restored" = 0 ]; then say "   ⚠️ 无可用回滚源 ⇒ 保持现状并升级告警（不假装已恢复）"; fi
systemctl --user restart "$SVC"; sleep 8
say "回滚后状态: $(systemctl --user is-active "$SVC")"
# SAFE_RESTART_QUIET=1 ⇒ 静默（演练用；演练失败不该打扰总裁 ✗）
if [ "${SAFE_RESTART_QUIET:-0}" != "1" ]; then
  /usr/bin/python3 /home/cx/dptest/tools/feishu-bridge/send.py "⚠️ safe-restart 失败已自动回滚：$SVC（快照 $STAMP）" >/dev/null 2>&1
else
  say "（演练静默：未推送飞书 ✓）"
fi
exit 3
