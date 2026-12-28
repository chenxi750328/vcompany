#!/bin/bash
# drill-safe-restart.sh —— safe-restart + restart-guard 的隔离演练（不碰生产）
# 2026-10-09：总裁要求"自己找测试环境演练"。此脚本用 /tmp 下的假服务与假清单，
# 验证四件事：① 走闸门重启成功 ② 无已知良好时不假装恢复 ③ 健康门失败⇒回滚到已知良好 ④ 绕过闸门⇒守卫检出
# 用法：bash tools/drill-safe-restart.sh
#
# ⚠️ 2026-11-25 审计留痕（陈小九/DP，commit 5447ccc4）：
#   2026-11-24 至 2026-11-25 期间，第 [D] 步（绕过检测）因 restart-guard.py 的时间窗
#   改为常量 APPROVE_WINDOW_SEC=600、源码里已无字面 `< 900`，那条 sed 一直匹配不到，
#   ⇒ [D] 步空转了整整8天却每次报「命中/通过」。该期间任何「演练通过」结论，
#   对「窗口=0 时能检出绕过」这一项**不成立**（它验的不是它以为在验的东西）。
#   自 2026-11-25 03:29 起改为 GUARD_APPROVE_WINDOW_SEC 环境变量，[D] 才真正验到窗口。
#   完整说明见 tools/DRILL-NOTES.md
set -uo pipefail
export SAFE_RESTART_QUIET=1   # 演练静默：故意造失败，但不打扰总裁 ✓
D=/tmp/drill2; rm -rf "$D"; mkdir -p "$D/guard"
echo "ok-v1" > "$D/ok.conf"; echo "bad-v1" > "$D/bad.conf"
printf '[Unit]\nDescription=drill ok\n[Service]\nType=simple\nExecStart=/bin/sleep infinity\n[Install]\nWantedBy=default.target\n' > /home/cx/.config/systemd/user/drill-ok.service
printf '[Unit]\nDescription=drill bad\n[Service]\nType=simple\nExecStart=/bin/false\n[Install]\nWantedBy=default.target\n' > /home/cx/.config/systemd/user/drill-bad.service
systemctl --user daemon-reload
echo "{\"drill-ok\":[\"$D/ok.conf\"],\"drill-bad\":[\"$D/bad.conf\"]}" > "$D/managed.json"
export GUARD_DIR="$D/guard" RESTART_LEDGER="$D/app.log" GUARD_MANAGED_JSON="$D/managed.json" GUARD_SYS_EVENTS="$D/system-events.jsonl"
# ^ 2026-11-25 DP：GUARD_SYS_EVENTS 原先漏了（restart-guard.py:19 支持但演练没 export）
#   ⇒ 演练 finding 落进生产 reports/system-events.jsonl，把小脑当成真实绕过事件唤醒
#   清单口诀：restart-guard 有几个 GUARD_* 隔离开关，演练就必须 export 几个，一个都不能少
HERE="$(cd "$(dirname "$0")" && pwd)"
GOOD_PROBE="curl -s -o /dev/null -w '%{http_code}' -m 3 http://127.0.0.1:3081/"
BAD_PROBE="curl -s -o /dev/null -w '%{http_code}' -m 2 http://127.0.0.1:9/"
pass=0; fail=0
chk(){ if [ "$1" = "$2" ]; then echo "  ✅ $3"; pass=$((pass+1)); else echo "  ❌ $3（期望 $2，实际 $1）"; fail=$((fail+1)); fi; }

echo "[A] 首次走闸门重启 drill-ok ⇒ 应成功并登记已知良好"
"$HERE/safe-restart.sh" --service drill-ok --files "$D/ok.conf" --probe "$GOOD_PROBE" >/dev/null 2>&1
chk "$(systemctl --user is-active drill-ok)" "active" "健康门通过"

echo "[B] drill-bad 无已知良好 + 起不来 ⇒ 不应假装恢复"
echo "bad-v2-broken" > "$D/bad.conf"
HEALTH_WAIT=8 "$HERE/safe-restart.sh" --service drill-bad --files "$D/bad.conf" --probe "$BAD_PROBE" >/dev/null 2>&1
chk "$(cat "$D/bad.conf")" "bad-v2-broken" "无回滚源时如实保留并告警（不假装已恢复）"

echo "[C] 改坏 ok.conf 后健康门失败 ⇒ 应回滚到已知良好 ok-v1"
echo "ok-v2-broken" > "$D/ok.conf"
HEALTH_WAIT=8 "$HERE/safe-restart.sh" --service drill-ok --files "$D/ok.conf" --probe "$BAD_PROBE" >/dev/null 2>&1
chk "$(cat "$D/ok.conf")" "ok-v1" "回滚源=已知良好副本"

echo "[D] 绕过闸门改文件 ⇒ 守卫应检出"
# 2026-11-25 DP：原来用 sed -i 's/< 900/< 0/' 改生产 restart-guard.py 再改回来。
#   该 sed 自 2026-11-24（窗口改为常量 600）起已匹配不到任何东西 ⇒ 演练 [D] 一直在空转，
#   却因为守卫读的是隔离台账（无 safe-restart-ok）照样报"命中"，属于假绿。
#   现在是环境变量：只 export，不碰生产源码，[D] 真的按"窗口=0"判定。
GUARD_APPROVE_WINDOW_SEC=0
export GUARD_APPROVE_WINDOW_SEC
echo "ok-v3-tampered" > "$D/ok.conf"
out=$(python3 "$HERE/restart-guard.py" 2>&1)
case "$out" in *"被绕过 safe-restart 修改"*) chk "detected" "detected" "绕过检测命中";; *) chk "missed" "detected" "绕过检测";; esac

systemctl --user stop drill-ok.service 2>/dev/null
rm -f /home/cx/.config/systemd/user/drill-ok.service /home/cx/.config/systemd/user/drill-bad.service
systemctl --user daemon-reload 2>/dev/null
echo; echo "演练结果: 通过 $pass 项，失败 $fail 项"
# 2026-11-25 DP：留痕必须出现在「人会看到的输出里」，否则只有知道要查的人才查得到。
echo "NOTE: 2026-11-24~25 期间第 [D] 步曾空转 8 天（窗口改常量后 sed 匹配不到），该期间的"
echo "      「窗口=0 检出绕过」结论不成立；已修复。详见 tools/DRILL-NOTES.md"
[ "$fail" = 0 ] || exit 1
