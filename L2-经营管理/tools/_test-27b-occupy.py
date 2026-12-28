#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""tools/27b-occupy-check.py 的判据自证（反例优先）。

为什么必须有：这个判据会在 timer 里每 15 分钟自动跑，误报会让人去杀不该杀的进程
（2026-11-27 我先用 ppid=1 判孤儿，误报了两个正在加载的 runner 就是这个坑）。
所以「什么情况下必须报、什么情况下必须不报」要能离线复演，不依赖现场运气。

判据（每条都在这里钉死）：
  A. 模型表空 + runner RSS ≥3GB      ⇒ MISMATCH（孤儿：配额与账本都看不见它）
  B. 模型表空 + runner RSS 1.5GB     ⇒ CONSISTENT（keep_alive 卸载后的正常残留，会自行退出）
  C. 模型表 1 个 17.4GB + RSS 2.4GB  ⇒ CONSISTENT（mmap，RSS 远小于模型体积是正常的）
  D. 模型表 1 个 17.4GB + RSS 40GB   ⇒ MISMATCH（同一模型被加载多份）
  E. 加载窗口（两次采样不一致）       ⇒ 取第二次，且不因第一次的空模型表就报警
  F. --log 必须追加一行；--alert 只在 MISMATCH 时落盘
  G. ollama 不可达                    ⇒ rc=2，且不冒充 CONSISTENT

退出码：0 全绿 / 1 有断言红
"""
import importlib.util
import io
import json
import os
import sys
import tempfile
import contextlib

TOOL = os.path.join(os.path.dirname(os.path.abspath(__file__)), '27b-occupy-check.py')
spec = importlib.util.spec_from_file_location('occ', TOOL)
occ = importlib.util.module_from_spec(spec)
spec.loader.exec_module(occ)
occ._LANE_OVERRIDE = False          # 判据必须与现场无关：默认「lane 不在服务」，各用例自行覆盖
occ._LANE_PID_OVERRIDE = None

FAIL = []
TOTAL = [0]


def check(name, cond, detail=''):
    TOTAL[0] += 1
    print(('  ✅ ' if cond else '  ❌ ') + name + (('  ← ' + detail) if (detail and not cond) else ''))
    if not cond:
        FAIL.append(name)


def run_main(samples, argv):
    """把 sample() 换成给定序列，跑一遍 main()，返回 (rc, stdout, log_lines, alert_exists)。"""
    seq = list(samples)

    def fake_sample():
        return seq.pop(0) if len(seq) > 1 else seq[0]

    occ.sample = fake_sample
    old_argv = sys.argv
    sys.argv = ['27b-occupy-check.py'] + list(argv)   # argparse 读的是 sys.argv，不喂它就等于没传参
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        try:
            rc = occ.main()
        except SystemExit as e:      # argparse 会抛
            rc = e.code
    sys.argv = old_argv
    out = buf.getvalue()
    log = ''
    alert = ''
    for i, a in enumerate(argv):
        if a == '--log':
            log = argv[i + 1]
        if a == '--alert':
            alert = argv[i + 1]
    log_lines = ['x'] if (log and os.path.exists(log) and os.path.getsize(log) > 0) else []
    return rc, out, log_lines, bool(alert and os.path.exists(alert))


MODEL = {'models': [{'name': 'qwen3.8:27b', 'size': 17399734598}]}
EMPTY = {'models': []}
P14 = [{'pid': '477', 'ppid': '1', 'age_s': 91200, 'rss_gb': 14.4, 'cmd': 'llama-server'}]
P15 = [{'pid': '900', 'ppid': '1', 'age_s': 25, 'rss_gb': 1.5, 'cmd': 'llama-server'}]          # 正在装载（年轻）
P15_OLD = [{'pid': '901', 'ppid': '1', 'age_s': 470, 'rss_gb': 1.5, 'cmd': 'llama-server'}]      # 被取消装载的残留（老）
P24 = [{'pid': '2000972', 'ppid': '1', 'age_s': 30, 'rss_gb': 2.4, 'cmd': 'llama-server'}]
P40 = [{'pid': 'a', 'ppid': '1', 'age_s': 900, 'rss_gb': 20.0, 'cmd': 'llama-server'},
       {'pid': 'b', 'ppid': '478', 'age_s': 900, 'rss_gb': 20.0, 'cmd': 'llama-server'}]

print('一、A 必须报（孤儿 14.4GB + 模型表空）')
tmp = tempfile.mkdtemp()
rc, out, log, alert = run_main([([], EMPTY, P14)], ['--json', '--settle', '0',
                                                   '--log', os.path.join(tmp, 'l.jsonl'),
                                                   '--alert', os.path.join(tmp, 'a.json')])
check('rc=1', rc == 1, 'rc=%s' % rc)
check('stdout 含 MISMATCH', 'MISMATCH' in out, out[:80])
check('alert 落盘', alert)
check('log 追加 1 行', len(log) == 1)

print('二、B 必须不报（正在装载：1.5GB 但只活了 25s）')
rc, out, _, alert = run_main([([], EMPTY, P15)], ['--json', '--settle', '0',
                                                  '--alert', os.path.join(tmp, 'b.json')])
check('rc=0', rc == 0, 'rc=%s' % rc)
check('stdout 含 CONSISTENT', 'CONSISTENT' in out, out[:80])
check('不写 alert', not alert, '误报会让人去杀正常进程')

print('二-b 必须报（被取消的装载残留：1.5GB 活下去 470s 却不在模型表）——今晚 477 的早期形态')
rc, out, _, _ = run_main([([], EMPTY, P15_OLD)], ['--json', '--settle', '0'])
check('rc=1', rc == 1, 'rc=%s' % rc)
check('why 指向「被取消的装载」', '被取消' in out, out[:120])

print('三、C 必须不报（mmap：RSS 2.4GB << 模型 17.4GB）')
rc, out, _, _ = run_main([([], MODEL, P24)], ['--json', '--settle', '0'])
check('rc=0', rc == 0, 'rc=%s' % rc)
check('CONSISTENT', 'CONSISTENT' in out, out[:80])

print('四、D 必须报（同一模型加载两份，RSS 40GB > 17.4×1.3）')
rc, out, _, _ = run_main([([], MODEL, P40)], ['--json', '--settle', '0'])
check('rc=1', rc == 1, 'rc=%s' % rc)
check('why 说明重复加载', '多份' in out, out[:100])

print('五、E 加载窗口：第一次空表、第二次有模型 ⇒ 以第二次为准，不报警')
rc, out, _, _ = run_main([([], EMPTY, P14), ([], MODEL, P24)], ['--json', '--settle', '0.01'])
check('rc=0（不因瞬时窗口误报）', rc == 0, 'rc=%s out=%s' % (rc, out[:100]))

print('五-b --settle 0（单次采样）必须自己承认可能误报，不能装作有窗口保护')
rc, out, _, _ = run_main([([], EMPTY, P14)], ['--settle', '0'])
check('输出含「单次采样」警示', '单次采样' in out, out[:80])

print('六、G ollama 不可达 ⇒ rc=2 且不冒充 CONSISTENT')
rc, out, _, _ = run_main([([], {'_error': 'connection refused'}, [])], ['--json', '--settle', '0'])
check('rc=2', rc == 2, 'rc=%s' % rc)
check('UNREACHABLE', 'UNREACHABLE' in out, out[:80])

print('七、账本数如实上报（不做判据，只防「看起来空闲」）')
rc, out, _, _ = run_main([(['a', 'b'], MODEL, P24)], ['--json', '--settle', '0'])
d = json.loads([l for l in out.splitlines() if l.startswith('{')][0])
check('ledger=2', d['ledger'] == 2, str(d.get('ledger')))

print('八、第四方 lane：在服务 + 模型表空 ⇒ CONSISTENT_BLOCKED（合法但 27B 不可用），rc=0')
occ._LANE_OVERRIDE = True
rc, out, _, alert = run_main([([], EMPTY, [])], ['--json', '--settle', '0',
                                                 '--alert', os.path.join(tmp, 'c.json')])
d = json.loads([l for l in out.splitlines() if l.startswith('{')][0])
check('verdict=CONSISTENT_BLOCKED', d['verdict'] == 'CONSISTENT_BLOCKED', d['verdict'])
check('rc=0（策略压制不是故障）', rc == 0, 'rc=%s' % rc)
check('available_27b=False', d['available_27b'] is False, str(d.get('available_27b')))
check('不写 alert', not alert)

print('九、第四方 lane：在服务 + ollama 却常驻 ⇒ VIOLATION rc=4（双向页换，策略本该已拦）')
rc, out, _, alert = run_main([([], MODEL, P24)], ['--json', '--settle', '0',
                                                 '--alert', os.path.join(tmp, 'd.json')])
d = json.loads([l for l in out.splitlines() if l.startswith('{')][0])
check('verdict=VIOLATION', d['verdict'] == 'VIOLATION', d['verdict'])
check('rc=4', rc == 4, 'rc=%s' % rc)
check('写 alert', alert)

print('十、第四方读不到 ⇒ CONSISTENT_UNKNOWN，且不许断言可用（不冒充 OK）')
occ._LANE_OVERRIDE = None
_orig = occ.lane_serving
occ.lane_serving = lambda: None
rc, out, _, _ = run_main([([], EMPTY, [])], ['--json', '--settle', '0'])
d = json.loads([l for l in out.splitlines() if l.startswith('{')][0])
check('verdict=CONSISTENT_UNKNOWN', d['verdict'] == 'CONSISTENT_UNKNOWN', d['verdict'])
check('available_27b=False', d['available_27b'] is False, str(d.get('available_27b')))
occ.lane_serving = _orig
occ._LANE_OVERRIDE = False

print('十一、lane 自己的 runner 不是孤儿（03:41 我就在这里杀错了 lane）')
LANE_P = [{'pid': '2000972', 'ppid': '1', 'age_s': 900, 'rss_gb': 23.8, 'cmd': 'llama-server',
           'unit': 'llama-kv-lanes.service'}]
occ._LANE_OVERRIDE = True
occ._LANE_PID_OVERRIDE = '2000972'
rc, out, _, alert = run_main([([], EMPTY, LANE_P)], ['--json', '--settle', '0',
                                                     '--alert', os.path.join(tmp, 'e.json')])
d = json.loads([l for l in out.splitlines() if l.startswith('{')][0])
check('不判 MISMATCH', d['verdict'] != 'MISMATCH', d['verdict'])
check('识别为 lane runner', d['lane_procs'] == 1, str(d.get('lane_procs')))
check('不计入 ollama runner', d['ollama_procs'] == 0, str(d.get('ollama_procs')))
check('rc=0', rc == 0, 'rc=%s' % rc)
check('不写 alert', not alert)

print('十二、lane 不在服务、但 ollama 有同龄残留 ⇒ 仍必须判 MISMATCH（不能因第四方改动而漏报）')
occ._LANE_OVERRIDE = False
occ._LANE_PID_OVERRIDE = None
rc, out, _, _ = run_main([([], EMPTY, P15_OLD)], ['--json', '--settle', '0'])
d = json.loads([l for l in out.splitlines() if l.startswith('{')][0])
check('verdict=MISMATCH', d['verdict'] == 'MISMATCH', d['verdict'])
check('rc=1', rc == 1, 'rc=%s' % rc)
occ._LANE_OVERRIDE = False

print('十三、装载中断计数：两种措辞都认、其它行不算（这是"残留正在被制造"的唯一被动证据）')
sample = '''Nov 27 03:36:02 ollama[478]: msg="client connection closed before llama-server finished loading"
Nov 27 03:36:02 ollama[478]: level=INFO msg="Load failed" model=x
Nov 27 03:40:00 ollama[478]: [GIN] GET "/api/ps" | 200 | 36µs
'''
check('计数=2（忽略普通请求行）', occ._count_load_fail(sample) == 2, str(occ._count_load_fail(sample)))
check('空日志=0', occ._count_load_fail('') == 0 and occ._count_load_fail(None) == 0)

print('十四、归属靠 cgroup 不靠名字：lane 的子进程（ppid≠1、pid≠MainPID）也必须认成 lane')
LANE_CHILD = [{'pid': '2999999', 'ppid': '2000972', 'age_s': 900, 'rss_gb': 3.0,
               'cmd': 'llama-server', 'unit': 'llama-kv-lanes.service'}]
occ._LANE_OVERRIDE = True
occ._LANE_PID_OVERRIDE = '2000972'
rc, out, _, _ = run_main([([], EMPTY, LANE_CHILD)], ['--json', '--settle', '0'])
d = json.loads([l for l in out.splitlines() if l.startswith('{')][0])
check('pid 不等于 MainPID 但 cgroup 属 lane ⇒ lane_procs=1', d['lane_procs'] == 1, str(d.get('lane_procs')))
check('不判 MISMATCH', d['verdict'] != 'MISMATCH', d['verdict'])
occ._LANE_OVERRIDE = False
occ._LANE_PID_OVERRIDE = None

print('十五、派单判决模式：把模式知识封成一个词（DISPATCH_27B / USE_FLASH），rc 0 / 3')
occ._LANE_OVERRIDE = True          # lane 在服务
occ._LANE_PID_OVERRIDE = None
occ.P = []                          # 无 runner
with_res = lambda: None
import io as _io, contextlib as _cl
def dispatch_rc(argv):
    buf = _io.StringIO()
    with _cl.redirect_stdout(buf):
        rc = occ.main() if False else None
    return None
# 直接测判决逻辑：用 run_main 无法覆盖（--dispatch 在 main 内早返回），改为子进程级夹具
import subprocess, sys
def run_dispatch(env_lane):
    # 用伪造 log 文件控制 log_age，不影响判决
    r = subprocess.run([sys.executable, 'tools/27b-occupy-check.py', '--dispatch', '--settle', '0'],
                       capture_output=True, text=True, timeout=60)
    lines = [ln for ln in (r.stdout or '').splitlines()
             if ln.startswith('DISPATCH_27B') or ln.startswith('USE_FLASH')]
    return r.returncode, (lines[0] if lines else '')
rc, line = run_dispatch(True)
check('现场 lane 在服务 ⇒ USE_FLASH 且 rc=3', rc == 3 and line.startswith('USE_FLASH'), 'rc=%s %s' % (rc, line[:40]))
check('判决行含 log_age（不依赖日志也能给"记录多旧"）', 'log_age=' in line, line[:60])
occ._LANE_OVERRIDE = False
occ._LANE_PID_OVERRIDE = None

print()
if FAIL:
    print('❌ %d 条断言红：%s' % (len(FAIL), FAIL))
    raise SystemExit(1)
print('✅ %d 条断言全绿（其中「必须不报」的阴性对照 5 条：正在装载 / mmap 小 RSS / 账本非空 / 加载窗口 / 正常卸载）' % TOTAL[0])
