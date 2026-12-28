#!/usr/bin/env python3
"""27B 推理服务（llama-kv-lanes，8093）存活看门狗（2026-10-27 总裁批准新增）。

背景：2026-10-27 08:50 起 8093 因 CUDA error 崩溃、无人拉起，
陈小九-Main 连续 5 轮 503 upstream down；本脚本负责：探测 → 抓现场 → 告警 → 自动拉起。

判据（都过才算活）：systemctl is-active llama-kv-lanes == active 且 GET /health == 200
动作：抓现场（8093 监听者/单元状态/最近日志）→ 飞书告警 → sudo -n systemctl start，
      带冷却 cooldown_seconds（默认 600）与每小时 max_per_hour（默认 3）。
用法：--once [--dry-run]
"""
import argparse, fcntl, json, os, pathlib, subprocess, sys, time, datetime

HERE = pathlib.Path('/home/cx/dptest')
LOG = HERE / 'reports/llama-8093-watchdog.log'
STATE = HERE / 'data/llama-8093-state.json'
LOCK = HERE / 'data/.llama-8093.lock'
MUTE = HERE / 'config/llama-8093.mute'
UNIT = 'llama-kv-lanes'
PROBE = 'http://127.0.0.1:8093/health'

def log(m):
    line = f"{datetime.datetime.now().strftime('%F %T')} {m}"
    print(line)
    try:
        LOG.parent.mkdir(parents=True, exist_ok=True)
        open(LOG, 'a').write(line + '\n')
    except Exception:
        pass

def sh(cmd, timeout=30):
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return p.returncode, (p.stdout or '') + (p.stderr or '')
    except Exception as e:
        return 1, str(e)

def scene():
    out = [f'# 8293 现场 {datetime.datetime.now().strftime("%F %T")}']
    for title, cmd in (
        ('8093 监听者', "ss -ltnp 2>/dev/null | grep ':8093' || echo '(无人监听 8093)'"),
        ('单元状态', f"systemctl status {UNIT} --no-pager 2>&1 | head -10"),
        ('最近日志', "tail -12 /home/cx/dptest/kv-lanes/llama-128k.log"),
        ('GPU', "/usr/lib/wsl/lib/nvidia-smi --query-gpu=memory.used,memory.free --format=csv,noheader 2>/dev/null || echo n/a"),
    ):
        _, o = sh(['bash', '-lc', cmd])
        out += [f'## {title}', '```', o.strip()[:2000] or '(空)', '```', '']
    p = HERE / 'reports' / f"llama-8093-outage-{datetime.datetime.now().strftime('%Y%m%d-%H%M%S')}.md"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text('\n'.join(out), encoding='utf-8')
    return p

def alert(text):
    try:
        subprocess.run(['python3', str(HERE / 'tools/feishu-bridge/reply-im.py'), '--text-file', '-'],
                       input=text, text=True, timeout=60, capture_output=True)
    except Exception as e:
        log(f'飞书告警失败: {e}')

def alive():
    _, o = sh(['systemctl', 'is-active', UNIT])
    active = o.strip() == 'active'
    rc, o2 = sh(['curl', '-s', '-o', '/dev/null', '-w', '%{http_code}', '-m', '8', PROBE])
    return active and o2.strip() == '200', f'is-active={o.strip() or "?"} http={o2.strip() or "?"}'

# 2026-11-24 CTO/DP：只打 /health 探不出「200 却拒真调用」（03:16 事故）。
# 追加两层：每分钟 light（TCP+health+受理队列+拒绝计数，~10ms），每 5 分钟真跑一次 1-token 生成。
# 硬约束：真调用失败**只告警不重启**——单槽(-np 1)下排队属正常，重启 27B 会把在飞的会话全打断。
PROBE_TOOL = HERE / 'tools/llama-8093-probe.py'

def deep_probe(chat=False):
    args = ['python3', str(PROBE_TOOL), '--once', '--json']
    if not chat:
        args.append('--light')
    try:
        p = subprocess.run(args, capture_output=True, text=True, timeout=180)
    except Exception as e:
        log(f'deep_probe 启动失败: {e}'); return
    try:
        r = json.loads(p.stdout)
    except Exception:
        log(f'deep_probe 输出不可解析 rc={p.returncode}: {(p.stdout or p.stderr or "")[:200]}'); return
    v = r.get('verdict')
    line = (f"probe[{'chat' if chat else 'light'}] {v} tcp={r.get('tcp_ms')}ms "
            f"health={r.get('health')}/{r.get('health_ms')}ms chat={r.get('chat')}/{r.get('chat_ms')}ms "
            f"queue={r.get('accept_queue')} ovf={r.get('TcpExtListenOverflows')} "
            f"drops={r.get('TcpExtListenDrops')}")
    if v in ('OK', 'SLOW'):
        log('🔎 ' + line)
        return
    log('⚠️ ' + line + (' | ' + (r.get('chat_err') or r.get('tcp_err') or '')[:200]))
    alert(f"⚠️ 27B(8093) 真调用探针异常（{v}，未重启）\n{line}")


def main():
    global PROBE, UNIT
    ap = argparse.ArgumentParser()
    ap.add_argument('--once', action='store_true'); ap.add_argument('--dry-run', action='store_true')
    ap.add_argument('--cooldown-seconds', type=int, default=600); ap.add_argument('--max-per-hour', type=int, default=3)
    ap.add_argument('--probe-url', default=PROBE); ap.add_argument('--unit', default=UNIT)
    ap.add_argument('--no-deep-probe', action='store_true', help='跳过 light/chat 深探针')
    a = ap.parse_args()
    PROBE = a.probe_url; UNIT = a.unit
    if MUTE.exists():
        log('已静音（config/llama-8093.mute 存在），跳过'); return 0
    with LOCK.open('w') as lk:
        try: fcntl.flock(lk, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError: log('已有实例在跑'); return 0
        ok, why = alive()
        if ok:
            log(f'✅ {UNIT} 存活（{why}）')
            if not a.no_deep_probe:
                deep_probe(chat=(int(time.strftime('%M')) % 5 == 0))
            return 0
        log(f'❌ {UNIT} 不存活（{why}）')
        p = scene(); log(f'现场: {p}')
        if a.dry_run:
            log('[dry-run] 本应：飞书告警 + 自动拉起'); return 1
        st = {}
        try: st = json.loads(STATE.read_text())
        except Exception: st = {}
        now = time.time(); rest = [t for t in st.get('restarts', []) if now - t < 3600]
        if rest and now - rest[-1] < a.cooldown_seconds:
            log('冷却中，只告警'); alert(f"⚠️ 27B(8093) 不存活（{why}）｜冷却中未自动拉起｜现场 {p.name}"); return 1
        if len(rest) >= a.max_per_hour:
            log('本小时拉起次数已达上限'); alert(f"🛑 27B(8093) 反复崩溃（本小时 {len(rest)} 次），已停止自动拉起｜现场 {p.name}"); return 1
        rc, o = sh(['sudo', '-n', 'systemctl', 'start', UNIT], timeout=120)
        rest.append(now); st['restarts'] = rest
        try:
            STATE.parent.mkdir(parents=True, exist_ok=True); STATE.write_text(json.dumps(st))
        except Exception as e: log(f'state 写失败: {e}')
        log(f'自动拉起 rc={rc} {o.strip()[:100]}')
        alert(f"🔧 27B(8093) 已自动拉起（{why}）｜rc={rc}｜现场 {p.name}")
        return 0 if rc == 0 else 1

if __name__ == '__main__':
    sys.exit(main())
