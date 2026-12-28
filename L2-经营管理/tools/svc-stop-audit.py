#!/usr/bin/env python3
"""停服审计（2026-10-15 总裁批准）。目的：把"谁停了服务/什么时候停的"留证。

背景：2026-10-15 11:45:47 一次成批停服停了 strata（含 ollama/bsk/pm-panel/openclaw 等），
**systemd 不记录 stop 请求者** ⇒ 事后无法归因 ⇒ 本审计把现场固定下来：
  · 跟随 journal，匹配关键单元的停止类日志（Stopping/Deactivated/SIGTERM/stopped）
  · 命中即抓现场：时间线、8080 占用者、活跃会话、当时在跑的可疑命令（systemctl/cron/sudo）
  · 追加写 reports/svc-stop-audit.jsonl，并按去重窗口飞书告警
用法：svc-stop-audit.py [--selftest] [--once-from-journal]
"""
from __future__ import annotations
import argparse, json, pathlib, re, subprocess, sys, time, datetime

HERE = pathlib.Path('/home/cx/dptest')
OUT = HERE / 'reports/svc-stop-audit.jsonl'
UNITS = ['strata', 'ollama', 'bsk-daemon', 'bsk-bridge', 'pm-panel', 'openclaw-gateway',
         'cursor-v1-passthrough', 'cursor-sdk', 'cursor-bridge', 'dsh-02-web', 'weaviate']
PAT = re.compile(r'(Stopping|Deactivated|SIGTERM|shutting down|stopped)\b', re.I)


def match(line: str):
    if not PAT.search(line):
        return None
    for u in UNITS:
        if u in line:
            return u
    return None


def scene(unit):
    def sh(cmd):
        try:
            p = subprocess.run(['bash', '-lc', cmd], capture_output=True, text=True, timeout=20)
            return (p.stdout or p.stderr or '').strip()[:1200]
        except Exception as e:
            return f'(失败 {e})'
    return {
        'ts': datetime.datetime.now().isoformat(timespec='seconds'), 'unit': unit,
        'port8080': sh("ss -ltnp 2>/dev/null | grep ':8080' || echo none"),
        'sessions': sh('who | head -5'),
        'suspect_procs': sh("ps -eo pid,ppid,user,etime,args | grep -E '[s]ystemctl|[c]ron|[s]udo' | head -8"),
        'recent_stop_lines': sh("journalctl --since '-5 min' --no-pager 2>/dev/null | grep -iE 'Stopping|Deactivated|SIGTERM' | tail -10"),
    }


def alert(text):
    try:
        subprocess.run(['python3', str(HERE / 'tools/feishu-bridge/reply-im.py'), '--text-file', '-'],
                       input=text, text=True, timeout=60, capture_output=True)
    except Exception:
        pass


def selftest():
    cases = [('Oct 15 11:45:47 CXS1 systemd[1]: strata.service: Deactivated successfully.', 'strata'),
             ('xx ollama.service: Deactivated successfully.', 'ollama'),
             ('some unrelated log line', None),
             ('dsh-02-web.service: Scheduled restart job', None)]
    bad = 0
    for line, want in cases:
        got = match(line)
        ok = got == want
        bad += 0 if ok else 1
        print(f"  {'✅' if ok else '✗ '} {line[:52]!r} → {got}（期望 {want}）")
    print(f"\n  自测：{len(cases)-bad}/{len(cases)} 通过")
    return 1 if bad else 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--selftest', action='store_true'); ap.add_argument('--once-from-journal', action='store_true')
    ap.add_argument('--units', help='逗号分隔，覆盖默认关键单元表（演练用）')
    ap.add_argument('--quiet', action='store_true', help='不发飞书（演练用）')
    a = ap.parse_args()
    global UNITS
    if a.units:
        UNITS = [x.strip() for x in a.units.split(',') if x.strip()]
    if a.selftest:
        return selftest()
    seen = {}
    cmd = ['journalctl', '-f', '-n', '0', '--no-pager', '-o', 'short-iso'] if not a.once_from_journal \
        else ['journalctl', '--since', '-2 min', '--no-pager', '-o', 'short-iso']
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, text=True, bufsize=1)
    for line in p.stdout:
        unit = match(line)
        if not unit:
            continue
        now = time.time()
        if now - seen.get(unit, 0) < 120:      # 去重窗口：同一单元 2 分钟内只记一次
            continue
        seen[unit] = now
        rec = scene(unit); rec['line'] = line.strip()[:300]
        OUT.parent.mkdir(parents=True, exist_ok=True)
        with OUT.open('a') as f:
            f.write(json.dumps(rec, ensure_ascii=False) + '\n')
        if not a.quiet:
            alert(f"🛑 停服审计命中：**{unit}** 停止\n`{line.strip()[:160]}`\n现场已记 `reports/svc-stop-audit.jsonl`")
    return 0


if __name__ == '__main__':
    sys.exit(main())
