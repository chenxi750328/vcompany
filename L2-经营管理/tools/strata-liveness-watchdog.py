#!/usr/bin/env python3
"""服务存活看门狗（2026-10-15 总裁批准新增）。

为什么要它：2026-10-15 11:45:47 一次"成批停服"把 strata 停了，**1 小时 8 分无人拉起**，
两个 QW 席位（provider=strata）每轮都 TRANSPORT/Connection error。
我原有的 strata-fault-watchdog 只管**输出质量纠偏**（撞上限/重复退化），**不含存活** ⇒ 形同虚设。

判据（两条都要过才算活）：
  1) systemctl is-active <unit> == active
  2) HTTP 探针 GET <probe_url> 返回 200（默认 http://127.0.0.1:8080/v1/models）

动作（坏则按序）：
  · 抓现场：8080 占用者 / 单元状态 / 最近 stop 相关日志 → reports/strata-outage-<ts>.md
  · 飞书告警（reply-im.py --text-file）
  · 自动拉起（systemctl [--user] start），带冷却 cooldown_seconds 与每小时次数上限 max_per_hour
  · 全程写 reports/strata-liveness-watchdog.log
  · 事件抑制：config/alert-events.yaml（suppress+match.service）
  · hold/mute：识别 strata.service.d/*hold* 或 ExecStartPre=/bin/false，或 config/strata-liveness.mute → 跳过告警

用法：
  --once            跑一轮
  --dry-run         只判定+抓现场+打印，**不告警不拉起**（验收/演练用）
  --target NAME     指定单元名（演练可用替身单元）
  --scope user|system
"""
from __future__ import annotations
import argparse, fcntl, json, os, pathlib, subprocess, sys, time, datetime

HERE = pathlib.Path('/home/cx/dptest')
LOG = HERE / 'reports/strata-liveness-watchdog.log'
STATE = HERE / 'data/strata-liveness-state.json'
LOCK = HERE / 'data/.strata-liveness.lock'
DEFAULTS = dict(target='strata', scope='system', probe_url='http://127.0.0.1:8080/v1/models',
                cooldown_seconds=600, max_per_hour=3, feishu=True)



def _decommissioned() -> bool:
    try:
        return json.loads((HERE / 'data' / 'strata-decommission.json').read_text(encoding='utf-8')).get('status') == 'decommissioned'
    except Exception:
        return False

def log(msg):
    line = f"{datetime.datetime.now().strftime('%F %T')} {msg}"
    print(line)
    try:
        LOG.parent.mkdir(parents=True, exist_ok=True)
        with LOG.open('a') as f:
            f.write(line + '\n')
    except Exception:
        pass


def load_state():
    try:
        return json.loads(STATE.read_text())
    except Exception:
        return {'restarts': []}


def save_state(st):
    try:
        STATE.parent.mkdir(parents=True, exist_ok=True)
        tmp = STATE.with_suffix(f'.tmp.{os.getpid()}')
        tmp.write_text(json.dumps(st))
        tmp.replace(STATE)
    except Exception as e:
        log(f'state 写失败: {e}')


def sh(cmd, timeout=20):
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return p.returncode, (p.stdout or '') + (p.stderr or '')
    except Exception as e:
        return 1, str(e)


def scene(target, scope):
    """抓现场：端口占用者 + 单元状态 + 最近 stop 日志。"""
    out = [f'# 服务停摆现场 {datetime.datetime.now().strftime("%F %T")}', f'- 目标单元: {target}（{scope}）', '']
    for title, cmd in (
        ('8080 监听者', ['bash', '-lc', "ss -ltnp 2>/dev/null | grep ':8080' || echo '(无人监听 8080)'"]),
        ('单元状态', ['bash', '-lc', f"systemctl {'' if scope=='system' else '--user '}status {target} --no-pager 2>&1 | head -8"]),
        ('最近停服日志', ['bash', '-lc', "journalctl --since '-30 min' --no-pager 2>/dev/null | grep -iE 'Stopping|Deactivated|SIGTERM|stopped' | tail -12 || true"]),
        ('当前登录会话', ['bash', '-lc', "who 2>/dev/null | head -5 || true"]),
    ):
        rc, o = sh(cmd)
        out += [f'## {title}', '```', o.strip()[:1500] or '(空)', '```', '']
    p = HERE / 'reports' / f"strata-outage-{datetime.datetime.now().strftime('%Y%m%d-%H%M%S')}.md"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text('\n'.join(out), encoding='utf-8')
    return p


def alert(text):
    try:
        subprocess.run(['python3', str(HERE / 'tools/feishu-bridge/reply-im.py'), '--text-file', '-'],
                       input=text, text=True, timeout=60, capture_output=True)
        return True
    except Exception as e:
        log(f'飞书告警失败: {e}')
        return False


def is_alive(target, scope, url):
    sc = [] if scope == 'system' else ['--user']
    rc, o = sh(['systemctl', *sc, 'is-active', target])
    active = o.strip() == 'active'
    rc2, o2 = sh(['curl', '-s', '-o', '/dev/null', '-w', '%{http_code}', '-m', '8', url])
    http = o2.strip()
    return active and http == '200', f'is-active={o.strip() or "?"} http={http or "?"}'


def load_suppress_events():
    """每轮读 config/alert-events.yaml（无 PyYAML 时用极简解析）。登记=加条目；撤销=删/suppress:false。"""
    cfg = HERE / 'config' / 'alert-events.yaml'
    if not cfg.is_file():
        return []
    try:
        raw = cfg.read_text(encoding='utf-8')
    except Exception:
        return []
    try:
        import yaml  # type: ignore
        data = yaml.safe_load(raw) or {}
        evs = data.get('events') or []
        return [e for e in evs if isinstance(e, dict)]
    except Exception:
        pass
    # 极简回退：扫 suppress: true + service: <name> + reason
    events, cur = [], None
    for line in raw.splitlines():
        s = line.strip()
        if s.startswith('- id:') or s.startswith('-id:'):
            if cur:
                events.append(cur)
            cur = {'id': s.split(':', 1)[1].strip().strip('"').strip("'"), 'match': {}}
        elif cur is None:
            continue
        elif s.startswith('service:'):
            cur.setdefault('match', {})['service'] = s.split(':', 1)[1].strip().strip('"').strip("'")
        elif s.startswith('suppress:'):
            cur['suppress'] = s.split(':', 1)[1].strip().lower() in ('true', 'yes', '1')
        elif s.startswith('reason:'):
            cur['reason'] = s.split(':', 1)[1].strip().strip('"').strip("'")
        elif s.startswith('until:'):
            cur['until'] = s.split(':', 1)[1].strip().strip('"').strip("'")
    if cur:
        events.append(cur)
    return events


def event_suppresses(target, reason_hint='hold'):
    """若 alert-events 登记了 match.service==target 且 suppress，则返回事件说明。"""
    import datetime as _dt
    now = _dt.datetime.now().strftime('%Y-%m-%d')
    for ev in load_suppress_events():
        if not ev.get('suppress', False):
            continue
        svc = (ev.get('match') or {}).get('service') or ev.get('service')
        if svc != target:
            continue
        until = ev.get('until')
        if until and str(until) < now:
            continue
        rid = ev.get('id') or 'event'
        reason = ev.get('reason') or reason_hint
        return f"alert-events:{rid} reason={reason}"
    return None


def intentional_hold(target, scope):
    """故意暂停 / 事件抑制：跳过飞书告警与自动拉起（不 start strata）。

    识别顺序：
      1) config/alert-events.yaml 中 suppress 且 match.service==target
      2) config/strata-liveness.mute 存在
      3) system strata：drop-in 文件名含 hold，或内容含 ExecStartPre=/bin/false
    """
    ev = event_suppresses(target, 'hold')
    if ev:
        return ev
    mute = HERE / 'config/strata-liveness.mute'
    if mute.is_file():
        return f'mute-file:{mute}'
    if target != 'strata' or scope != 'system':
        return None
    dropin_dir = pathlib.Path('/etc/systemd/system/strata.service.d')
    if not dropin_dir.is_dir():
        return None
    for conf in sorted(dropin_dir.glob('*.conf')):
        try:
            body = conf.read_text(encoding='utf-8', errors='replace')
        except Exception:
            continue
        name_l = conf.name.lower()
        compact = ''.join(body.split())
        if 'hold' in name_l or 'ExecStartPre=/bin/false' in compact:
            return f'hold-dropin:{conf}'
    return None



def main():
    ap = argparse.ArgumentParser()
    for k, v in DEFAULTS.items():
        ap.add_argument(f'--{k.replace("_","-")}', default=v)
    ap.add_argument('--once', action='store_true'); ap.add_argument('--dry-run', action='store_true')
    a = ap.parse_args()
    target, scope, url = a.target, a.scope, a.probe_url
    HERE.joinpath('data').mkdir(parents=True, exist_ok=True)
    with LOCK.open('w') as lk:                       # 单实例
        try:
            fcntl.flock(lk, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            log('已有实例在跑，退出'); return 0
        # TSK-DEC-20261176（总裁 2026-11-18 17:58 裁 B）：Strata 已正式停用 ⇒
        # 本看门狗不再自动拉起、不再飞书告警；只在日志留一行（幂等，不重复打扰）。
        if target.split('.')[0].startswith('strata') and _decommissioned():
            log(f'⏹ {target} 已正式停用（总裁裁 TSK-DEC-20261176=B），不拉起不告警'); return 0
        held = intentional_hold(target, scope)
        if held:
            log(f'⏸ {target} 已知暂停（{held}），跳过告警/拉起/现场'); return 0
        ok, why = is_alive(target, scope, url)
        if ok:
            log(f'✅ {target} 存活（{why}）'); return 0
        log(f'❌ {target} 不存活（{why}）')
        p = scene(target, scope); log(f'现场已抓: {p}')
        if a.dry_run:
            log('[dry-run] 本应：飞书告警 + 自动拉起'); return 1
        st = load_state(); now = time.time()
        st['restarts'] = [t for t in st.get('restarts', []) if now - t < 3600]
        if st['restarts'] and now - st['restarts'][-1] < float(a.cooldown_seconds):
            log(f"冷却中（上次 {int((now-st['restarts'][-1])/60)} 分钟前），只告警不拉起")
            if str(a.feishu).lower() in ('1', 'true', 'yes'):
                alert(f"⚠️ strata 不存活（{why}）｜冷却中未自动拉起｜现场：{p.name}")
            return 1
        if len(st['restarts']) >= int(a.max_per_hour):
            log(f"本小时已拉起 {len(st['restarts'])} 次（上限 {a.max_per_hour}），只告警")
            if str(a.feishu).lower() in ('1', 'true', 'yes'):
                alert(f"🛑 strata 反复停摆（本小时第 {len(st['restarts'])+1} 次）｜已停止自动拉起，请人工介入｜现场：{p.name}")
            return 1
        # user 作用域必须用当前用户的 user manager（用 sudo 会落到 root 的 user manager ⇒ not found）
        if scope == 'user':
            rc, o = sh(['systemctl', '--user', 'start', target], timeout=120)
        else:
            rc, o = sh(['sudo', '-n', 'systemctl', 'start', target], timeout=120)
            if rc != 0:
                rc, o = sh(['systemctl', 'start', target], timeout=120)
        st['restarts'].append(now); save_state(st)
        log(f'自动拉起 {target}: rc={rc} {o.strip()[:120]}')
        if str(a.feishu).lower() in ('1', 'true', 'yes'):
            alert(f"🔧 strata 停摆已自动拉起（{target}）｜原因探针：{why}｜现场：{p.name}｜" +
                  ("拉起成功，请复核" if rc == 0 else f"拉起失败(rc={rc})，需人工介入"))
        return 0 if rc == 0 else 1


if __name__ == '__main__':
    sys.exit(main())
