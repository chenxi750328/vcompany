#!/usr/bin/env bash
# SmartAG-COG 独立审计 · 机械巡检（无人值守）
# 席：陈克劳（独立审计员）。只读账本 + 复跑机械判据 + 追加巡检账本；不改被测物、不写意见书、不建会话。
# 由 crontab 每小时触发；防「模型抖动/会话停止」导致审计数据断档。
#
# 退出码：0 = 本轮巡检跑完（无论门禁红绿，脚本本身成功）；非 0 = 巡检脚本自身故障。
# 账本：reports/cog-audit-patrol.jsonl（只追加，一行一轮 JSON）。
# 阅读：tail reports/cog-audit-patrol.jsonl | python3 -m json.tool（或见 docs）。

set -uo pipefail

ROOT="/home/cx/dptest"
cd "$ROOT" || { echo "FATAL cannot cd $ROOT" >&2; exit 2; }

LEDGER="reports/cog-audit-patrol.jsonl"
LOCK="data/.cog-audit-patrol.lock"
TS="$(date -Iseconds)"

# ---- 单例锁：上一轮没跑完就跳过本轮（防叠跑 / 防模型抖动时并发） ----
exec 9>"$LOCK"
if ! flock -n 9; then
  echo "{\"ts\":\"$TS\",\"skipped\":\"locked (previous run still active)\"}" >> "$LEDGER"
  exit 0
fi

# ---- 工具：安全跑一条命令，回收退出码（不让 set -e 中断整轮） ----
run_rc() { "$@" >/dev/null 2>&1; echo $?; }

# ========== 1) 门禁全量（gates.py）：统计 FAIL 条目 ==========
GATES_OUT="$(python3 scripts/checklist/gates.py 2>&1)"
GATES_RC=$?
GATES_FAIL_N="$(printf '%s\n' "$GATES_OUT" | grep -c 'exit=1')"
GATES_FAIL_IDS="$(printf '%s\n' "$GATES_OUT" | awk '/exit=1/{print $1}' | paste -sd, -)"
GATES_TOTAL="$(printf '%s\n' "$GATES_OUT" | grep -cE '^[A-Z]+-[0-9]')"

# ========== 2) 专家署名账本全账本回放（现行行是否全对得上） ==========
REPLAY_OUT="$(python3 tools/expert-signature-replay.py 2>&1)"; REPLAY_RC=$?
# 漂移明细（2026-10-28 修：从「破绿」改成「指名到件+归属席」，否则报178轮也没人知道该谁补）
REPLAY_DRIFT="$(printf '%s\n' "$REPLAY_OUT" | python3 -c "
import sys,re
out=[]
for ln in sys.stdin:
    if not ln.startswith('FAIL '): continue
    m=re.match(r'FAIL (\S+) .*? seat (.+?) sid ', ln)
    if m: out.append(f'{m.group(1)}→{m.group(2).strip()}')
    else:
        m2=re.match(r'FAIL (\S+)', ln)
        if m2: out.append(m2.group(1))
print(';'.join(out))
" 2>/dev/null)"

# ========== 2.5) 本席自有「效果+古德哈特」独立核验器（交叉印证，不替项目组门） ==========
#   只读项目物、只写本席账本 data/chenkelao/audit-ledger/；rc=1 表示有效果/古德哈特告警。
EFFECT_RC="$(run_rc python3 data/chenkelao/audit-tools/cog-effect-calibrate.py --quiet)"

# ========== 3) gate_criteria 三条（基线项目目标）机械复算 ==========
#   B1 fail 数是否下降：取 gate-live-pilot 最近两轮 fail 比较
#   B2 baseline_version 是否落账：最近 N 行是否全缺
#   B3 归因账本/工具是否存在
CRIT_JSON="$(python3 - <<'PY'
import json, os
def rows(p):
    if not os.path.isfile(p): return []
    out=[]
    for l in open(p, encoding="utf-8"):
        l=l.strip()
        if not l: continue
        try: out.append(json.loads(l))
        except Exception: pass
    return out

gp = rows("reports/gate-live-pilot.jsonl")
fails = [r.get("fail") for r in gp if isinstance(r.get("fail"), int)]
# B1 趋势：最近两轮
b1_last2 = fails[-2:] if len(fails) >= 2 else fails
b1_decreasing = (len(b1_last2) == 2 and b1_last2[1] < b1_last2[0])
# B2 baseline_version：最近 10 行是否全缺
bv_recent = [r.get("baseline_version") for r in gp[-10:]]
b2_has_version = any(bv for bv in bv_recent)
# B3 归因账本/工具存在性
b3_attr_log = os.path.isfile("reports/attribution-log.jsonl")
b3_attr_tool = os.path.isfile("tools/attribution-classify.py")

# C13 交付物存在性（改进是否落格）
c13 = {
    "data/baselines": os.path.isdir("data/baselines") and bool(os.listdir("data/baselines")) if os.path.isdir("data/baselines") else False,
    "tools/baseline-build.py": os.path.isfile("tools/baseline-build.py"),
    "tools/attribution-classify.py": b3_attr_tool,
    "reports/attribution-log.jsonl": b3_attr_log,
}

# closed 计数（43 条批注 10/12 三步）
closed_n = None
try:
    import sys
    sys.path.insert(0, "scripts/checklist")
    import gates
    closes = rows("reviews-site/data/closes.jsonl")
    ann = {a.get("seq"): a for a in rows("reviews-site/data/annotations.jsonl")}
    rep = {}
    for r in rows("reviews-site/data/replies.jsonl"):
        k = r.get("seq", r.get("target"))
        if k is not None: rep[k] = r
    last = {}
    for c in closes:
        k = c.get("seq", c.get("target"))
        if k is not None: last[k] = c
    closed_n = sum(1 for k in last if gates._oct12_closed(last.get(k), ann.get(k, {}), rep.get(k, {}))[0])
except Exception as e:
    closed_n = f"ERR:{e}"

# ─── 版本停滞检测（本席自办 R-X3：让「没发版本」本身成为可检测异常）───
import datetime as _dt
_stall = None; _vmstat = None; _ms = False
try:
    _b = json.load(open("reports/baseline.json", encoding="utf-8"))
    _ts = _b.get("ts")
    if _ts:
        _stall = (_dt.datetime.now().astimezone() - _dt.datetime.fromisoformat(_ts)).days
except Exception:
    pass
try:
    _vmstat = json.load(open("data/version-manifest.json", encoding="utf-8")).get("status")
except Exception:
    pass
_ms = os.path.isfile("data/milestones.json")

# ─── 停滞检测（本席自办 2026-10-28：连续 N 轮同一个红 = 机制失效，不是红本身）───
# 教训：报 165 次同一个红 = 信息量为 0；只有「连续多少轮没动」才是真信号。
import re as _re
def _norm(s): return _re.sub(r"\d+", "N", s)
_streak = {}
try:
    # 2026-11-20 修（陈克劳·审计席自办）：rows() 返回账本**全部**行，含 kind=audit-nudge。
    # nudge 行自 2026-10-29T11:00:02 起每轮同秒追加、且无 alerts 字段
    # ⇒ _last_round 指向 nudge 行 ⇒ 下面 "if _idx[-1] != _last_round" 恒真
    # ⇒ _streak 全部 key 每轮被清 0 ⇒ max_streak 恒 0，STALL/STUCK 阈值永不达成（失效 22 天）。
    # 必须只按 kind=audit-patrol 的行计轮次。
    _hist = [r for r in rows("reports/cog-audit-patrol.jsonl")
             if (r.get("kind") or "audit-patrol") == "audit-patrol"]
    _pos = {}
    for _i, _r in enumerate(_hist):
        for _a in (_r.get("alerts") or []):
            _pos.setdefault(_norm(_a), []).append(_i)
    _p = _pos.get("__never__")
    _last_round = len(_hist) - 1
    for _k, _idx in _pos.items():
        # 2026-10-28 修：该告警若未出现在最后一轮 = 已消失 → streak 归 0。
        # 否则红都消了 STUCK 还在喊（实测：replay 已 40/40 全绿，STUCK 仍报它）。
        if _idx[-1] != _last_round:
            _streak[_k] = 0
            continue
        _t = 1
        for _j in range(len(_idx) - 1, 0, -1):
            if _idx[_j] - _idx[_j - 1] == 1:
                _t += 1
            else:
                break
        _streak[_k] = _t
except Exception:
    pass

# ─── 审计席署名被写检测（本席自办 R-X2：持续发现有人把本席写成核验席）───
_audit_names = {"陈克劳", "chenkelao"}
_audit_sig = []
try:
    for _c in gates._last_closes().values():
        if str(_c.get("verified_by_ag") or "").strip() in _audit_names:
            _audit_sig.append(_c.get("seq"))
except Exception:
    pass

print(json.dumps({
    "fail_trend_last2": b1_last2,
    "fail_decreasing": b1_decreasing,
    "baseline_version_present": b2_has_version,
    "attribution_log_exists": b3_attr_log,
    "attribution_tool_exists": b3_attr_tool,
    "c13_deliverables": c13,
    "c13_all_present": all(c13.values()),
    "annotations_closed_count": closed_n,
    "version_stall_days": _stall,
    "manifest_status": _vmstat,
    "milestones_exists": _ms,
    "auditor_sig_stamped_n": len(_audit_sig),
    "auditor_sig_seqs": sorted(_audit_sig, key=lambda x: (x is None, x)),
    "alert_streak": _streak,
    "max_streak": max(_streak.values()) if _streak else 0,
}, ensure_ascii=False))
PY
)"

# ========== 4) 组装告警：任一机械回归则 alert=true ==========
ALERT_JSON="$(python3 - "$GATES_FAIL_N" "$GATES_RC" "$REPLAY_RC" "$CRIT_JSON" "$EFFECT_RC" "$REPLAY_DRIFT" <<'PY'
import json, sys
gates_fail_n = int(sys.argv[1] or 0)
gates_rc = int(sys.argv[2] or 0)
replay_rc = int(sys.argv[3] or 0)
crit = json.loads(sys.argv[4])
effect_rc = int(sys.argv[5] or 0)
replay_drift = (sys.argv[6] if len(sys.argv) > 6 else "").strip()

alerts = []
if gates_fail_n > 0:
    alerts.append(f"gates FAIL×{gates_fail_n}")
if replay_rc != 0:
    alerts.append(f"signature-replay 破绿(exit!=0){('：' + replay_drift) if replay_drift else ''}")
if not crit.get("fail_decreasing"):
    # 2026-10-29 修口径：这个数来自 reports/gate-live-pilot.jsonl（ci.sh 每天 03:10 写），
    # 与 gates.py 的 54 门 FAIL 数**不是一个维度**（ci.sh 跑插件/前端/演练/COG验收等 20+ 项）。
    # 以前写成"gate fail"，与 04:00 巡检同时出现 "gates FAIL×1" 会让人以为数据打架。
    alerts.append(f"ci.sh fail 未下降 {crit.get('fail_trend_last2')}（ci.sh 口径≠gates.py 门禁数）")
if not crit.get("baseline_version_present"):
    alerts.append("ci 账本缺 baseline_version")
if not crit.get("c13_all_present"):
    _c13 = crit.get("c13_deliverables") or {}
    _miss = [k for k, v in _c13.items() if not v]
    _ok = len(_c13) - len(_miss)
    alerts.append(f"C13 {_ok}/{len(_c13)} 缺: {','.join(_miss)}")
cn = crit.get("annotations_closed_count")
if isinstance(cn, int) and cn == 0:
    alerts.append("批注 closed=0")
if effect_rc != 0:
    alerts.append("效果+古德哈特独立核验告警(详见本席 effect-calibrate 账本)")
# R-X3：版本停滞（本席自办，不需总裁裁）
# 2026-11-25 修（陈克劳·审计席自办，R11 判据不得靠巧合成立）：
#   旧判据「baseline.json.ts 距今≥7 天 ⇒ 版本停滞N天未发布」是误报源——
#   baseline.ts 是「当前基线的发布时间」，不是「距上次发版天数」。
#   反例（R11 必须附）：C13 于 2026-11-18 发布（reports/baseline.json
#   baseline_version=V100R001C13，ratified_via TSK-DEC-0328 待办台签字 A，
#   ratified_at 2026-11-18T17:53:47），11-25 时 baseline.ts 距今 7 天 ⇒ 旧判据误报
#   「版本停滞7天未发布」，但 C13 已发布且在门禁跑了 7 天（tools/ci.sh:60/61 读 C13 跑
#   cog-acceptance/cog-adversarial-acceptance）。⇒「基线年龄」≠「未发版」。
#   正确信号=「有已排期/承诺的发布逾期未落地」，需可靠排期源；version-manifest.status
#   是死字段（无人更新/消费，2026-11-25 审计确认），不作判据。现无可靠排期源 ⇒ 本项
#   暂不 fire；待排期源接入后按「排期逾期未落地」重定义，不得退回「基线年龄」。
_vs = crit.get("version_stall_days")
# if isinstance(_vs, int) and _vs >= 7:
#     alerts.append(f"版本停滞{_vs}天未发布(baseline未变)")   # ← 误报源，已停用（见上注 + C13 反例）
if crit.get("manifest_status") == "draft":
    alerts.append("version-manifest 仍为 draft")
if crit.get("milestones_exists") is False:
    alerts.append("milestones.json 缺失")
# R-X2：审计席署名被写（本席自办）
_asn = crit.get("auditor_sig_stamped_n")
if isinstance(_asn, int) and _asn > 0:
    alerts.append(f"审计席署名被写{_asn}条(seq={crit.get('auditor_sig_seqs')})，本席未核验")

# ─── 停滞升级（本席自办 2026-10-28）：同一个红连续 N 轮不动 = 处置机制失效 ───
# 阈值：24 轮≈1天 → 标 STALL；72 轮≈3天 → 标 STUCK（更高优先级）。
_streak = crit.get("alert_streak") or {}
_ms = crit.get("max_streak") or 0
if _ms >= 72:
    worst = max(_streak.items(), key=lambda kv: kv[1]) if _streak else ("?", 0)
    alerts.append(f"STUCK:处置机制失效 最长停滞{_ms}轮≈{_ms//24}天 [{worst[0][:40]}]")
elif _ms >= 24:
    worst = max(_streak.items(), key=lambda kv: kv[1]) if _streak else ("?", 0)
    alerts.append(f"STALL:停滞{_ms}轮≈{_ms//24}天 [{worst[0][:40]}]")

print(json.dumps({"alert": bool(alerts), "alerts": alerts}, ensure_ascii=False))
PY
)"

# ========== 5) 落巡检账本（只追加一行） ==========
python3 - "$TS" "$GATES_RC" "$GATES_FAIL_N" "$GATES_FAIL_IDS" "$GATES_TOTAL" "$REPLAY_RC" "$CRIT_JSON" "$ALERT_JSON" "$EFFECT_RC" <<'PY' >> "$LEDGER"
import json, sys, re, os
ts, grc, gfn, gids, gtotal, rrc, crit, alert, erc = sys.argv[1:10]
# ---- WO-4 PATROL-VALUE：每轮信息量 / 闭环率指标（落账本，可复算「165轮≈0」）----
# 信息量 = 相对上一轮的告警信号(新增+消失)条数；0=纯重复（报同一个红，信息量为0）。
# 闭环率 = 本轮门禁通过率 = (门禁总数-FAIL数)/门禁总数。
def _sig(x): return re.sub(r"\d+", "N", str(x))
alert_obj = json.loads(alert)
alerts_now = [_sig(a) for a in (alert_obj.get("alerts") or [])]
prev_alerts = []
try:
    _ledger = os.environ.get("PATROL_LEDGER", "reports/cog-audit-patrol.jsonl")
    if os.path.exists(_ledger):
        _lines = [l for l in open(_ledger, encoding="utf-8") if l.strip()]
        # 2026-11-20 修（同一根因第二处）：_lines[-1] 恒是 nudge 行（无 alerts 字段）
        # ⇒ prev_alerts 恒 [] ⇒ new_alerts 恒 = 本轮全部告警 ⇒ info_content 恒 = 告警条数
        # ⇒ "repeat_round": info_content == 0 恒 False。repeat_round 因此是假绿标签。
        # 必须按 kind 过滤后取最后一个 patrol 行。
        for _l in reversed(_lines):
            _o = json.loads(_l)
            if (_o.get("kind") or "audit-patrol") == "audit-patrol":
                prev_alerts = [_sig(a) for a in (_o.get("alerts") or [])]
                break
except Exception:
    prev_alerts = []
new_alerts = [a for a in alerts_now if a not in prev_alerts]
cleared_alerts = [a for a in prev_alerts if a not in alerts_now]
info_content = len(new_alerts) + len(cleared_alerts)
try:
    _gt = int(gtotal); _fn = int(gfn)
    closure_rate = round((_gt - _fn) / _gt, 4) if _gt else None
except Exception:
    closure_rate = None
row = {
    "ts": ts,
    "seat": "chenkelao (独立审计员)",
    "kind": "audit-patrol",
    "trigger": "cron-hourly",
    "gates": {"rc": int(grc), "fail_n": int(gfn), "fail_ids": gids or None, "total_n": (int(gtotal) if gtotal else None)},
    "signature_replay_rc": int(rrc),
    "effect_calibrate_rc": int(erc),
    "criteria": json.loads(crit),
    **alert_obj,
    "metrics": {
        "info_content": info_content,
        "new_alerts": new_alerts,
        "cleared_alerts": cleared_alerts,
        "repeat_round": info_content == 0,
        "closure_rate": closure_rate,
        "gates_total_n": (int(gtotal) if gtotal else None),
        "gates_fail_n": int(gfn),
    },
    "note": "机械巡检；意见书(三值/归因/判断)仍由总裁建会话时陈克劳本席产出。本行不代签、signature≠已审。effect_calibrate 为本席自有独立核验器(交叉印证)。metrics=WO-4 PATROL-VALUE 每轮信息量/闭环率(可复算)。",
}
print(json.dumps(row, ensure_ascii=False))
PY

# ========== 5.5) 告警必须上台（2026-10-28 修 D-2：此前只写账本=总裁看不到） ==========
# 去重规则：alerts 指纹与上次相同 且 未超 6h → 不重复刷屏；变化或超期 → 立即上台。
STAGE_STATE="$ROOT/data/chenkelao/audit-ledger/patrol-staged.json"
python3 - "$ROOT" "$TS" "$ALERT_JSON" "$STAGE_STATE" <<'PY'
import json, os, subprocess, sys, hashlib
from datetime import datetime, timedelta
root, ts, alert_json, state_path = sys.argv[1:5]
alerts = json.loads(alert_json)
if not alerts.get("alert"):
    print("[patrol] no alert → skip staging")
    raise SystemExit(0)
names = sorted(alerts.get("alerts") or [])
# 指纹必须归一化数字：停滞轮数/fail 数每轮都在变，否则指纹永远变 → 去重失效（2026-10-28 实测踩到）。
import re as _re
fp_names = sorted(_re.sub(r"\d+", "N", x) for x in names)
fp = hashlib.sha256("|".join(fp_names).encode()).hexdigest()[:16]
prev = {}
if os.path.exists(state_path):
    try: prev = json.load(open(state_path))
    except Exception: prev = {}
now = datetime.fromisoformat(ts)
last_ts = prev.get("ts")
recent = False
if prev.get("fp") == fp and last_ts:
    try:
        recent = (now - datetime.fromisoformat(last_ts)) < timedelta(hours=6)
    except Exception:
        recent = False
if recent:
    print(f"[patrol] alert unchanged (fp={fp}) within 6h → skip staging")
    raise SystemExit(0)
note = "巡检告警(自动上台)：" + "；".join(names) + f"（指纹{fp}）"
cmd = ["python3", os.path.join(root, "tools/stage-president-item.py"),
       "--category", "GATE_SIGNOFF_GAP",
       "--doc", "reports/cog-audit-patrol.jsonl",
       "--target", "PATROL-ALERT",
       "--note", note,
       "--by", "chenkelao (独立审计员)"]
r = subprocess.run(cmd, capture_output=True, text=True)
os.makedirs(os.path.dirname(state_path), exist_ok=True)
# 必须 merge，不能覆盖：整字典重写会把 woke_at/prev_alerts 冲掉，
# 导致频度闸门以为"从未唤醒过"→ 每次 stage 都唤醒（2026-10-28 实测踩到）。
_prev_state = {}
if os.path.exists(state_path):
    try: _prev_state = json.load(open(state_path))
    except Exception: _prev_state = {}
_prev_state.update({"ts": ts, "fp": fp, "alerts": names})
json.dump(_prev_state, open(state_path, "w"), ensure_ascii=False)
if r.returncode == 0 and "[stage] queued" in (r.stdout or ""):
    print(f"[patrol] staged → {r.stdout.strip().splitlines()[-1]}")
    at = subprocess.run(["python3", os.path.join(root, "tools/auto-president-todo.py")], capture_output=True, text=True)
    print("[patrol] auto-todo:", (at.stdout or "").strip().splitlines()[-1] if at.stdout else "(no output)")
else:
    print(f"[patrol] STAGE FAILED rc={r.returncode} out={r.stdout!r} err={r.stderr[:200]!r}")
PY

# ========== 5.6) 唤醒审计席会话（2026-10-28 修关键断点：巡检必须能触发本席干活） ==========
# 背景：总裁问「巡检难道没有触发你这个会话干活的事件么」——答：原来没有。
# 此前巡检=纯脚本，只写 jsonl，无任何唤醒通路 → 165 轮空转、审计会话 2 天没醒。
# 现在：新情况（新指纹/超期）→ stage 之后 + dsh-rpc prompt 到 roster 里的审计席会话 → 触发本席新一轮。
# 红线遵守：prompt 到【已有会话】= 唤醒，不是建会话；不代任何席。
if [ "${PATROL_NO_WAKE:-0}" != "1" ]; then
python3 - "$ROOT" "$TS" "$ALERT_JSON" "$STAGE_STATE" <<'PY'
import json, os, subprocess, sys
root, ts, alert_json, state_path = sys.argv[1:5]
a = json.loads(alert_json)
if not a.get("alert"):
    raise SystemExit(0)
# 只在「本轮刚 stage 过」时唤醒（即新指纹或超 6h），避免每小时自唤醒烧上下文
try:
    st = json.load(open(state_path))
except Exception:
    st = {}
if st.get("ts") != ts:
    print("[patrol] wake: state.ts != 本轮 ts → 非新情况，跳过唤醒")
    raise SystemExit(0)

# ─── 频度闸门（总裁 2026-10-28：别频繁触发，小时级或紧急事件就够）───
# 规则：距上次唤醒 < MIN_WAKE_MIN 分钟 → 不唤醒；只有「紧急升级」可突破。
from datetime import datetime as _dtm
MIN_WAKE_MIN = int(os.environ.get("PATROL_MIN_WAKE_MIN", "60"))
_prev = st.get("prev_alerts") or []
_cur_norm = sorted(__import__("re").sub(r"\d+", "N", x) for x in (a.get("alerts") or []))
_prev_norm = sorted(__import__("re").sub(r"\d+", "N", x) for x in _prev)
# 紧急升级判定（只有这三种才允许突破 60 分钟闸门）：
_urgent = []
_new_stuck = [x for x in _cur_norm if x.startswith("STUCK") and not any(y.startswith("STUCK") for y in _prev_norm)]
if _new_stuck:
    _urgent.append("STUCK首次出现")
_sig_now = next((x for x in _cur_norm if "审计席署名被写" in x), "")
_sig_prev = next((y for y in _prev_norm if "审计席署名被写" in y), "")
if _sig_now and not _sig_prev:
    _urgent.append("新发现署名被写")
_lw = st.get("woke_at")
if _lw and not _urgent:
    try:
        _gap = (_dtm.fromisoformat(ts) - _dtm.fromisoformat(_lw)).total_seconds() / 60.0
        if _gap < MIN_WAKE_MIN:
            print(f"[patrol] wake: 频度闸门 — 距上次唤醒 {_gap:.0f} 分钟 < {MIN_WAKE_MIN} 分钟，且非紧急 → 跳过")
            raise SystemExit(0)
    except Exception:
        pass
print(f"[patrol] wake: 通过频度闸门 urgent={_urgent or '无'}")
# 从 roster 取审计席 session_id（不硬编码）
sid = None
try:
    ros = json.load(open(os.path.join(root, "config/dispatch/roster.json")))
    for ag in ros.get("ags", []):
        if ag.get("id") == "chenkelao":
            sid = ag.get("session_id"); break
except Exception as e:
    print(f"[patrol] wake: roster 读取失败 {e}")
if not sid:
    print("[patrol] wake: roster 无 chenkelao.session_id → 跳过")
    raise SystemExit(0)
alerts = a.get("alerts") or []
text = ("【巡检触发·自动】审计巡检发现新情况，请本席按 L4 出意见/处置：\n"
        + "\n".join(f"- {x}" for x in alerts)
        + f"\n\n账本 reports/cog-audit-patrol.jsonl（最后一行 ts={ts}）。"
        + "若是 STUCK/STALL，重点是「处置机制失效」而非重复报红；"
        + "署名被写则先出声明+盯账本更正；版本停滞则问项目组发布计划。")
cmd = ["node", os.path.join(root, "tools/dsh-rpc.mjs"), "prompt",
       "--session", sid, "--text", text]
r = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
ok = r.returncode == 0
print(f"[patrol] wake {'OK' if ok else 'FAILED'} → session {sid[:20]}… rc={r.returncode} {(r.stdout or '').strip()[:120]} {(r.stderr or '').strip()[:160]}")
if ok:
    try:
        st["woke_at"] = ts
        st["prev_alerts"] = a.get("alerts") or []
        json.dump(st, open(state_path, "w"), ensure_ascii=False)
    except Exception:
        pass
PY
fi

# ========== 5.7) 催办责任席（2026-10-29 总裁指示：巡检看到"该干且有人负责"的件，顺手催他）==========
# 背景：总裁问「你巡检的时候，怎么不顺手把这个给催了？以后看到类似的，你都要催他。」
# 此前巡检只做「报红给总裁(上台)+唤醒本席」，对"有责任席的开放件"只报症状(如版本停滞13天)，
# 从不去催责任席(如 VP)。现在：巡检对 nudge-registry 里的开放件 + 自动检出的 replay 漂移 owner，
# 主动催办其会话（dsh-rpc prompt 到已有会话 = 催，不是建会话；不代答/不代签/不扮席）。
# 频度：每件默认 6h 冷却（PATROL_NUDGE_COOLDOWN_H），避免刷屏；urgent=true 可突破。
# 数据：data/chenkelao/audit-ledger/nudge-registry.jsonl（一行一件，本席维护）。
# 测试：PATROL_NUDGE_DRY_RUN=1 只打印将催的件+目标会话，不真发。
python3 - "$ROOT" "$TS" "$ALERT_JSON" <<'PY'
import json, os, re, subprocess, sys
from datetime import datetime
root, ts, alert_json = sys.argv[1:4]
alerts = json.loads(alert_json)
REG = os.path.join(root, "data/chenkelao/audit-ledger/nudge-registry.jsonl")
LEDGER = os.path.join(root, "reports/cog-audit-patrol.jsonl")

# 读 roster（席位→会话）
ros = {}
try:
    ros = {a.get("id"): a.get("session_id") for a in
           json.load(open(os.path.join(root, "config/dispatch/roster.json"))).get("ags", [])}
except Exception:
    pass

# 读 registry
items = {}
if os.path.exists(REG):
    for l in open(REG, encoding="utf-8"):
        l = l.strip()
        if not l: continue
        try:
            r = json.loads(l)
            if r.get("id"): items[r["id"]] = r
        except Exception:
            pass

# 本轮 replay 破绿的 owner 集（自动检出 + 用于自动关闭已消失件）
cur_owners = set()
for a in (alerts.get("alerts") or []):
    m = re.search(r"signature-replay 破绿.*?→\s*([A-Za-z][A-Za-z0-9]*)", a)
    if m: cur_owners.add(m.group(1))

# 自动 upsert：replay 漂移 → 责任席（非本席才催）
# 去重：该 owner 已有开放件覆盖 replay/serve/capture/署名 → 不重复建 auto 件（防双催）
for owner in sorted(cur_owners):
    if owner == "chenkelao" or owner not in ros: continue
    covered = any(
        it.get("owner_seat") == owner and it.get("status") == "open"
        and any(k in (it.get("item") or "") for k in ("replay", "serve.py", "capture", "署名"))
        for it in items.values())
    if covered: continue
    iid = f"replay-drift-{owner}"
    if iid not in items:
        items[iid] = {"id": iid,
                      "item": f"signature-replay 破绿（{owner} 席的 capture 漂移，需补 capture/署名）",
                      "owner_seat": owner, "since": ts, "status": "open",
                      "last_nudged_at": "", "last_nudged_rc": "", "auto": True}
    else:
        items[iid]["status"] = "open"  # 重新出现 → 重新开放

# 自动关闭：auto 件若本轮 alert 已消失
for iid, it in items.items():
    if it.get("auto") and it.get("status") == "open" and it.get("owner_seat") not in cur_owners:
        it["status"] = "closed"
        it["closed_at"] = ts
        it["closed_reason"] = "对应 alert 消失（自动关闭，未再催）"

# 催办
COOLDOWN_H = float(os.environ.get("PATROL_NUDGE_COOLDOWN_H", "6"))
DRY = os.environ.get("PATROL_NUDGE_DRY_RUN") == "1"
now = datetime.fromisoformat(ts)
nudges = []
for iid in sorted(items):
    it = items[iid]
    if it.get("status") != "open": continue
    owner = it.get("owner_seat")
    sid = ros.get(owner)
    if not sid or owner == "chenkelao":
        nudges.append({"id": iid, "owner": owner, "rc": "skip(本席/无会话,由wake步处理)"})
        continue
    last = it.get("last_nudged_at") or ""
    within = False
    if last:
        try:
            within = ((now - datetime.fromisoformat(last)).total_seconds() < COOLDOWN_H * 3600
                      and not it.get("urgent"))
        except Exception:
            within = False
    if within:
        nudges.append({"id": iid, "owner": owner, "rc": f"cooldown(<{COOLDOWN_H:g}h)"})
        continue
    msg = ("【审计巡检·催办｜独立审计席 陈克劳】"
           + it.get("item", "")
           + f"\n责任席：{owner}。请处置并回报；完成后本巡检自动停催该件（6h 内不重复刷屏）。"
           + f"\n巡检账本：reports/cog-audit-patrol.jsonl（ts={ts}）。")
    if DRY:
        nudges.append({"id": iid, "owner": owner, "sid": sid[:24] + "…", "rc": "DRY_RUN",
                       "msg": msg[:120] + "…"})
        continue
    rc = "err"
    try:
        r = subprocess.run(["node", os.path.join(root, "tools/dsh-rpc.mjs"), "prompt",
                            "--session", sid, "--text", msg],
                           capture_output=True, text=True, timeout=180)
        rc = "ok" if r.returncode == 0 else f"rc{r.returncode}:({(r.stdout or '')+(r.stderr or '')}[:80])"
    except Exception as e:
        rc = f"err:{type(e).__name__}"
    nudges.append({"id": iid, "owner": owner, "rc": rc})
    it["last_nudged_at"] = ts
    it["last_nudged_rc"] = rc

# 回写 registry（按 id 去重整行重写）
os.makedirs(os.path.dirname(REG), exist_ok=True)
with open(REG, "w", encoding="utf-8") as f:
    for iid in sorted(items):
        f.write(json.dumps(items[iid], ensure_ascii=False) + "\n")

# 追加一行巡检账本（kind=audit-nudge，只追加）
row = {"ts": ts, "seat": "chenkelao (独立审计员)", "kind": "audit-nudge",
       "trigger": "cron-hourly", "nudges": nudges,
       "note": "催办责任席（总裁 2026-10-29 指示）：对开放件催其会话；只催不代答/不代签/不建会话。"}
with open(LEDGER, "a", encoding="utf-8") as f:
    f.write(json.dumps(row, ensure_ascii=False) + "\n")
print(json.dumps({"nudges": nudges}, ensure_ascii=False))
PY

# ========== 6) 控制台回显（cron 会把它写进日志文件） ==========
echo "[cog-audit-patrol] $TS  gates_fail=$GATES_FAIL_N($GATES_FAIL_IDS)  replay_rc=$REPLAY_RC  effect_rc=$EFFECT_RC  $(printf '%s' "$ALERT_JSON")"
exit 0
