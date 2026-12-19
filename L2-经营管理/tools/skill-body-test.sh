#!/bin/bash
# P3-A body-invocation test v2 — gate-style probe, single cycle.
# Acceptance (陈方思 2026-12-09 20:00 review #4):
#   ONE round: skill tool loads systematic-debugging + verification-before-completion
#   (superpowers double-symlink) + memory-skill (dptest/skills source).
#   Criterion = first 3 body lines present in the tool result;
#   "unknown or no longer available" or read failure = red.
#   Route = remote cheap tier DeepSeek Flash (autodl-t1 / DeepSeek-V4.1-Flash-1017)
#   via session/selectModel RPC — NOT local GPU, NOT QW27B.
#   Routing proof = request/header + model/selection events show the Flash route.
# Baseline restored via trap on every exit path. Prod 3081 never touched.
cd /home/cx/dptest || exit 1
export PYTHONUTF8=1

LP_DIR=/home/cx/.dsh-02/profiles/web/node_modules/@vcompany/dsh-preset-vcompany-chenzhengqiu
LP="$LP_DIR/cordis.patch.yml"
CAND=/tmp/cand-p3a-chenzhengqiu.yml
BASE=/tmp/baseline-restore.yml
PROBE_HOME=/tmp/p3a-probe2-$$
PLOG=/tmp/p3a-probe2-$$.log
SKILLS_JSON=/tmp/p3a-skills2-$$.json
PROVIDER=autodl-t1
MODEL=DeepSeek-V4.1-Flash-1017
RESTORED=0

restore() {
  if [ "$RESTORED" = 0 ]; then
    cp "$BASE" "$LP" 2>/dev/null && { echo "[RESTORE] live md5=$(md5sum "$LP" | cut -c1-16) (expect 365f57dbc7c9af9b)"; RESTORED=1; }
  fi
}
trap restore EXIT

cat > "$SKILLS_JSON" <<'EOF'
{
  "systematic-debugging": ["# Systematic Debugging", "## Overview", "Random fixes waste time"],
  "verification-before-completion": ["# Verification Before Completion", "## Overview", "Claiming work is complete without verification"],
  "memory-skill": ["# 记忆层使用说明（平台无关）", "> 一套存储、一套接口，多个平台共用。"]
}
EOF

echo "### 0. pre-flight: live preset at baseline, 3099 free, prod untouched"
PRE=$(md5sum "$LP" | cut -d' ' -f1)
echo "live md5 pre: $PRE"
[ "$PRE" = "365f57dbc7c9af9bc89381e7645a3def" ] || { echo "PRE-FLIGHT-FAIL: live preset not at baseline"; exit 1; }
if ss -ltn 2>/dev/null | grep -qE ':3099([[:space:]]|$)'; then echo "PRE-FLIGHT-FAIL: 3099 busy"; exit 1; fi
systemctl --user is-active dsh-02-web.service

echo "### 1. apply candidate to live preset dir"
cp "$CAND" "$LP"
M=$(md5sum "$LP" | cut -d' ' -f1)
echo "live md5 now: $M (expect de32314716b5c07338a17ab2c44a6265)"
[ "$M" = "de32314716b5c07338a17ab2c44a6265" ] || { echo "APPLY-FAIL"; exit 1; }

echo "### 2. probe home setup"
mkdir -p "$PROBE_HOME/profiles/web"
ln -s /home/cx/.dsh-02/profiles/web/node_modules "$PROBE_HOME/profiles/web/node_modules"
cp /home/cx/.dsh-02/profiles/web/cordis.patch.yml "$PROBE_HOME/profiles/web/cordis.patch.yml"
cp /home/cx/.dsh-02/profiles/web/package.json "$PROBE_HOME/profiles/web/package.json" 2>/dev/null || true
mkdir -p "$PROBE_HOME/profiles/web/.dsh-market"
cp /home/cx/.dsh-02/profiles/web/.dsh-market/state.json "$PROBE_HOME/profiles/web/.dsh-market/state.json" 2>/dev/null || true
echo "PROBE_HOME=$PROBE_HOME"

echo "### 2b. source AUTODL key (value never printed)"
set -a; . /home/cx/.dsh-02/autodl.env; set +a
if [ -z "$AUTODL_API_KEY" ]; then echo "NO-AUTODL-KEY — cannot route Flash"; exit 1; fi
echo "AUTODL_API_KEY present (len ${#AUTODL_API_KEY})"

echo "### 3. launch probe on 3099"
env DSH02_PORT=3099 DSH_HOME="$PROBE_HOME" /home/cx/.local/bin/dsh-02-web.sh >"$PLOG" 2>&1 &
PP=$!
up=0
for i in $(seq 1 45); do sleep 2; [ -f "$PROBE_HOME/url.txt" ] && { up=1; break; }; done
if [ "$up" != 1 ]; then echo "PROBE-FAILED-TO-START"; tail -30 "$PLOG"; exit 1; fi
echo "probe up after $((i*2))s wrapper_pid=$PP"

echo "### 4. session/create --preset vcompany-chenzhengqiu"
CREATE_OUT=$(DSH_HOME="$PROBE_HOME" timeout 60 node tools/dsh-rpc.mjs create --preset vcompany-chenzhengqiu --cwd /home/cx/dptest --title p3a-body2 2>&1)
echo "$CREATE_OUT"
SID=$(echo "$CREATE_OUT" | grep -oE 'session-[a-f0-9-]{36}' | head -1)
if [ -z "$SID" ]; then echo "NO-SID (create failed)"; exit 1; fi
echo "SID=$SID"

echo "### 5. session/selectModel -> $PROVIDER / $MODEL"
SEL=$(DSH_HOME="$PROBE_HOME" timeout 60 node tools/dsh-rpc.mjs call --method session/selectModel --args "{\"sessionId\":\"$SID\",\"provider\":\"$PROVIDER\",\"model\":\"$MODEL\"}" --envelope request 2>&1)
echo "$SEL"
case "$SEL" in
  *"$PROVIDER"*) echo "SELECT-OK" ;;
  *) echo "SELECT-FAIL — routing not installed; aborting (no point testing body on wrong route)"; exit 1 ;;
esac

echo "### 6. prompt: one round, three skill-tool calls"
PROMPT='【系统验收测试·P3-A·正文调用】本回合只做一件事：调用 skill 工具三次，name 参数依次为 systematic-debugging、verification-before-completion、memory-skill，把这三个技能全部加载。三次调用必须都在本回合内完成。完成后用一句话确认三个技能都已加载。禁止调用其他任何工具，禁止注册事务，禁止运行脚本，禁止读写文件。'
DSH_HOME="$PROBE_HOME" timeout 60 node tools/dsh-rpc.mjs prompt --session "$SID" --text "$PROMPT" 2>&1 | head -8

echo "### 7a. poll for turn START (running=true), up to 30s"
STARTED=0
for i in $(seq 1 10); do
  sleep 3
  RUN=$(DSH_HOME="$PROBE_HOME" timeout 30 node tools/dsh-rpc.mjs list 2>/dev/null | grep -F "$SID" | grep -oE 'running=(true|false)' | head -1)
  [ "$RUN" = "running=true" ] && { STARTED=1; echo "turn started after $((i*3))s"; break; }
done
[ "$STARTED" = 1 ] || echo "WARN: never observed running=true"

echo "### 7b. poll for turn DONE (running=false), up to 240s"
DONE=0
for i in $(seq 1 80); do
  sleep 3
  RUN=$(DSH_HOME="$PROBE_HOME" timeout 30 node tools/dsh-rpc.mjs list 2>/dev/null | grep -F "$SID" | grep -oE 'running=(true|false)' | head -1)
  [ "$RUN" = "running=false" ] && [ "$i" -gt 2 ] && { DONE=1; echo "turn done after extra $((i*3))s"; break; }
done
[ "$DONE" = 1 ] || echo "WARN: turn not observed done within 240s"

echo "### 8. decode session log + assert"
LOG=$(find "$PROBE_HOME" -name 'session.v4.jsonl.zstd' 2>/dev/null | head -1)
echo "log=$LOG"
if [ -n "$LOG" ]; then
  echo "log size: $(stat -c%s "$LOG" 2>/dev/null) bytes"
  zstd -dc "$LOG" 2>/dev/null | SKILLS_FILE="$SKILLS_JSON" python3 -c "
import sys, json, os, re
skills = json.load(open(os.environ['SKILLS_FILE'], encoding='utf-8'))
recs = []
for line in sys.stdin:
    line = line.strip()
    if not line: continue
    try: recs.append(json.loads(line))
    except Exception: pass
def dump(r): return json.dumps(r, ensure_ascii=False)
full = '\n'.join(dump(r) for r in recs)
print('RECORDS=', len(recs))
types = {}
for r in recs:
    t = r.get('type') or r.get('event') or '?'
    types[t] = types.get(t, 0) + 1
print('EVENT_TYPES=', json.dumps(types, ensure_ascii=False))
skill_recs = [dump(r) for r in recs if 'skill_instructions' in dump(r)]
print('SKILL_INSTRUCTION_RECORDS=', len(skill_recs))
skill_blob = '\n'.join(skill_recs)
ok = True
for name, marks in skills.items():
    res = {m: (m in skill_blob) for m in marks}
    good = all(res.values())
    ok = ok and good
    print('BODY', name, 'PASS' if good else 'FAIL', json.dumps(res, ensure_ascii=False))
reds = ['unknown or no longer available', 'failed to read', 'enoent', 'skill not found']
for red in reds:
    c = full.lower().count(red)
    print('RED-CHECK', repr(red), 'count=', c)
    if c: ok = False
hdr_recs = [dump(r) for r in recs if 'request/header' in dump(r)]
sel_recs  = [dump(r) for r in recs if 'model/selection' in dump(r)]
flash_ok_hdr = any('autodl-t1' in h and 'DeepSeek-V4.1-Flash-1017' in h for h in hdr_recs)
flash_ok_sel = any('autodl-t1' in s and 'DeepSeek-V4.1-Flash-1017' in s for s in sel_recs)
print('REQUEST_HEADER_RECORDS=', len(hdr_recs), 'FLASH_IN_HEADER=', flash_ok_hdr)
print('MODEL_SELECTION_RECORDS=', len(sel_recs), 'FLASH_IN_SELECTION=', flash_ok_sel)
if not (flash_ok_hdr or flash_ok_sel):
    print('ROUTE-FAIL: no Flash proof in header/selection')
    print('PROVIDERS_SEEN=', sorted(set(re.findall(r'\"provider\":\s*\"([^\"]+)\"', full))))
    print('MODELS_SEEN=', sorted(set(re.findall(r'\"model\":\s*\"([^\"]+)\"', full))))
    ok = False
print('VERDICT=', 'ALL-GREEN' if ok else 'RED')
"
else
  echo "NO-LOG-FOUND"
fi

echo "### 9. cleanup probe + restore baseline"
[ -n "$LOG" ] && cp "$LOG" "/tmp/p3a-body2-session-$$.jsonl.zstd" 2>/dev/null && echo "evidence log copied to /tmp/p3a-body2-session-$$.jsonl.zstd"
for c in $(ps --ppid $PP -o pid= 2>/dev/null); do kill "$c" 2>/dev/null; done
kill $PP 2>/dev/null
sleep 1
for pid in $(ss -ltnp 2>/dev/null | grep ':3099' | grep -oE 'pid=[0-9]+' | cut -d= -f2 | sort -u); do
  echo "killing leftover listener on 3099: $pid"; kill "$pid" 2>/dev/null
done
sleep 2
rm -rf "$PROBE_HOME" "$SKILLS_JSON"
restore
echo "### DONE"