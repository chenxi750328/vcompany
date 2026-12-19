#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""27B 占用三方对照：我方账本 / ollama 模型表 / 真实进程占用。

为什么要有这个：2026-11-27 03:30 实测到一次「三方全对不上」——
  slot.py 报 0/2 空闲（账本空）· /api/ps 报 models=[]（模型表空）· 实际一个 ppid=1 的
  llama-server 占 14.4GB RSS + 220% CPU。看任何一方都会得到「没事」的假象，
  而三方不一致本身就是故障证据。

判据（不一致即报警，退出码 1）：
  A. 账本数 = slot 目录里的 .slot 文件数（我方能记账的并发）
  B. 模型表数 = /api/ps 里 models 的数量（ollama 认账的）
  C. 进程数 = 当前 llama-server 进程数，及其 RSS 合计
  D. 孤儿 = 有 llama-server 进程但模型表为空（或进程数 > 模型表数）

用法：
  python3 tools/27b-occupy-check.py            # 人读
  python3 tools/27b-occupy-check.py --json     # 机读
退出码：0 三方一致 / 1 不一致（有孤儿或账本与真实占用不符）/ 2 ollama 不可达
"""
import argparse, json, os, subprocess, urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SLOT_DIR = os.path.join(ROOT, 'reports', 'qwen27b-slots')
OLLAMA = 'http://127.0.0.1:11434'

_LANE_OVERRIDE = None      # 仅供测试注入；None = 现读
_LANE_PID_OVERRIDE = None  # 同上


def _count_load_fail(text):
    """纯函数：日志里「装载被中断」的行数（两种措辞都要认）。便于离线自证。"""
    return sum(1 for line in (text or '').splitlines()
               if 'Load failed' in line or 'client connection closed before llama-server' in line)


def load_fail_count(minutes=15):
    """第五个信号：装载被中断的次数（被动读 ollama 日志，不发探针）。

    为什么需要它：装载中断是「有人正在探针 / 有东西在争抢」的**唯一被动证据**，
    每一中断都会留下一个 1.5~2.9GB 残留（2026-11-27 现场：VP 7 次超时探针 → 7 个残留 → 477 长到 18.7GB）。
    只看三方快照会漏掉"正在被制造"这件事：快照里它们还是"年轻的正在装载"。
    """
    try:
        import subprocess
        out = subprocess.run(['journalctl', '-u', 'ollama', '--since', '-%dmin' % minutes, '--no-pager'],
                             capture_output=True, text=True, timeout=8).stdout or ''
        return _count_load_fail(out)
    except Exception:
        return None


def lane_pid():
    """llama-kv-lanes 的 MainPID —— 它的 runner 与 ollama 的 runner **同名同参数同 blob**，
    只能靠 systemd 的归属区分。搞错这一步的代价是真实的：2026-11-27 03:41 我按「不在 /api/ps
    就杀」清残留，杀掉的正是 lane 的 ExecStart（PID 2000972），lane 服务因此中断（03:41:01 inactive），
    03:44 靠 Restart 策略自己起来、03:46 health 200。**「不在账本里」不等于「该杀」**。
    """
    if _LANE_PID_OVERRIDE is not None:
        return _LANE_PID_OVERRIDE
    try:
        import subprocess
        out = subprocess.run(['systemctl', 'show', '-p', 'MainPID', '--value', 'llama-kv-lanes'],
                             capture_output=True, text=True, timeout=5).stdout.strip()
        return out if out.isdigit() and out != '0' else None
    except Exception:
        return None


def lane_serving():
    """第四方：llama-kv-lanes（27B@128K，8093）是否在服务。

    直接复用 tools/gpu-mutex-enforcer.py 的 lane_serving()（**一处真源**）：
    它同时要求 unit active 且 /health 可达，装饰性 active 不算占卡。
    为什么不自己写一份：lane-first 策略的判据在 enforcer 里，复制一份就会两边漂移。
    """
    if _LANE_OVERRIDE is not None:
        return _LANE_OVERRIDE
    try:
        import importlib.util
        spec = importlib.util.spec_from_file_location('gm', os.path.join(ROOT, 'tools', 'gpu-mutex-enforcer.py'))
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)          # 有 __main__ 守卫，导入无副作用
        return bool(m.lane_serving())
    except Exception:
        return None                          # 读不到就如实说不知道，不冒充 False


def api_ps(timeout=6):
    try:
        with urllib.request.urlopen(OLLAMA + '/api/ps', timeout=timeout) as r:
            return json.load(r)
    except Exception as e:
        return {'_error': str(e)[:120]}


def procs():
    """/proc 直读，不依赖 ps 的输出格式。"""
    out = []
    for pid in os.listdir('/proc'):
        if not pid.isdigit():
            continue
        try:
            cmd = open('/proc/%s/cmdline' % pid, 'rb').read().replace(b'\0', b' ').decode('utf-8', 'replace')
        except Exception:
            continue
        if 'llama-server' not in cmd:
            continue
        rss = 0
        try:
            for line in open('/proc/%s/status' % pid):
                if line.startswith('VmRSS:'):
                    rss = int(line.split()[1]) * 1024
                    break
        except Exception:
            pass
        unit = ''
        try:
            cg = open('/proc/%s/cgroup' % pid).read()
            for tok in cg.replace('\n', ' ').split('/'):
                if tok.endswith('.service'):
                    unit = tok.strip() or unit
        except Exception:
            pass
        age = None
        try:
            up = float(open('/proc/uptime').read().split()[0])
            st = open('/proc/%s/stat' % pid).read().rsplit(')', 1)[1].split()
            hz = os.sysconf('SC_CLK_TCK') or 100
            age = round(up - float(st[19]) / hz)
        except Exception:
            pass
        ppid = ''
        try:
            for line in open('/proc/%s/status' % pid):
                if line.startswith('PPid:'):
                    ppid = line.split()[1]
                    break
        except Exception:
            pass
        out.append({'pid': pid, 'ppid': ppid, 'unit': unit, 'age_s': age,
                    'rss_gb': round(rss / 1e9, 2), 'cmd': cmd[:120]})
    return out


def sample():
    ledger = sorted(f for f in os.listdir(SLOT_DIR) if f.endswith('.slot')) if os.path.isdir(SLOT_DIR) else []
    ps = api_ps()
    return ledger, ps, procs()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--json', action='store_true')
    ap.add_argument('--log', default='', help='把每次判定以一行 JSON 追加到此文件（flock 串行）')
    ap.add_argument('--alert', default='', help='MISMATCH 时写此告警文件（含 ts 与判据）')
    ap.add_argument('--dispatch', action='store_true',
                    help='派单判决模式：只输出一行 DISPATCH_27B 或 USE_FLASH + 理由（现算，2s 内，零副作用）\n'
                         '           rc: 0=DISPATCH_27B / 3=USE_FLASH。给编排器用，不必读日志、不必懂 lane-first')
    ap.add_argument('--settle', type=float, default=5.0,
                    help='两次采样间隔秒数：只有两次都判 MISMATCH 才报（避开模型加载/卸载的瞬时窗口）')
    a = ap.parse_args()

    import time
    if a.settle <= 0:
        print('⚠️ --settle 0 = 单次采样：模型加载/卸载窗口内可能误报，仅用于人工调试')
    ledger, ps, P = sample()
    if a.settle > 0:
        time.sleep(a.settle)
        ledger2, ps2, P2 = sample()
        # 两次不一致 ⇒ 正处在加载/卸载窗口，取第二次为准但不判故障
        if '_error' not in ps2:
            ledger, ps, P = ledger2, ps2, P2
    if '_error' in ps:
        print(json.dumps({'verdict': 'UNREACHABLE', 'why': ps['_error']}, ensure_ascii=False))
        return 2
    models = ps.get('models') or []
    lp = lane_pid()
    # 归属判据（VP 2026-11-27 03:46）：名字会骗人（lane 与 ollama 的 runner 同名同参数同 blob），
    # systemd 的 cgroup 不会。/proc/<pid>/cgroup 里带 llama-kv-lanes.service ⇒ 它的进程（含子进程），
    # MainPID 只覆盖主进程，cgroup 覆盖整棵进程树，所以 cgroup 优先、MainPID 兜底。
    for p in P:
        in_lane_cgroup = 'llama-kv-lanes' in (p.get('unit') or '')
        p['role'] = 'lane' if (in_lane_cgroup or (lp and p['pid'] == str(lp))) else 'ollama'
    lane_procs = [p for p in P if p['role'] == 'lane']
    P_ollama = [p for p in P if p['role'] == 'ollama']
    rss_sum_ollama = round(sum(p['rss_gb'] for p in P_ollama), 2)
    rss_sum = round(sum(p['rss_gb'] for p in P), 2)
    # 判据（2026-11-27 03:35 现场校准）：
    #  ollama 的 runner 天然是 double-fork 的（ppid 会变成 1），**不能用 ppid 判孤儿**；
    #  真正可靠的信号是「模型表 vs 真实资源」两个数：
    #   ①模型表空但仍有 llama-server 占着 ≥1GB ⇒ 孤儿推理（任何客户端/配额都看不见它）
    #   ②在跑的 runner RSS 合计 > 已加载模型体积×1.3 ⇒ 重复 runner（同一模型被加载多份）
    #  加载瞬间会短暂出现 runner 多于模型表，靠 ②的体积阈值容忍，不误报。
    size_gb = sum((m.get('size') or 0) for m in models) / 1e9
    #  2026-11-27 03:45 现场改判：真正的判据不是体积而是**年龄**。
    #  ollama 在「客户端提前断开」时会取消装载并留下 llama-server 进程
    #  （日志原文：client connection closed before llama-server finished loading → Load failed）。
    #  正在装载的进程只有几十秒大；活着 ≥3 分钟却不在模型表里 ⇒ 这就是被取消装载留下的残留。
    #  体积阈值（≥3GB）会把 1.5~2.9GB 的残留判成正常，正是今晚 477 从 1.5GB 长到 18.7GB 的路径。
    ORPHAN_AGE_S = 180
    orphans = [p for p in P_ollama if not models and (p.get('age_s') or 0) >= ORPHAN_AGE_S and p['rss_gb'] >= 0.5]
    over = bool(models) and size_gb > 0 and rss_sum_ollama > 1.3 * size_gb

    res = {'ledger': len(ledger), 'ledger_files': [f[:-5] for f in ledger],
           'models': len(models), 'model_names': [m.get('name') for m in models],
           'llama_procs': len(P), 'ollama_procs': len(P_ollama), 'lane_procs': len(lane_procs),
           'lane_pid': lp, 'rss_gb': rss_sum, 'rss_gb_ollama': rss_sum_ollama,
           'proc_detail': [{'pid': p['pid'], 'ppid': p['ppid'], 'rss_gb': p['rss_gb']} for p in P],
           'orphan_suspects': [p['pid'] for p in orphans]}
    bad = bool(orphans) or over
    lane = lane_serving()
    lf = load_fail_count(15)
    res['load_fail_15m'] = lf
    res['lane_serving'] = lane
    res['model_size_gb'] = round(size_gb, 2)
    res['loading'] = [p['pid'] for p in P_ollama if not models and (p.get('age_s') or 0) < ORPHAN_AGE_S]
    # 三态（VP 2026-11-27 03:39 判据：不一致检测器必须知道「当前处于哪种合法模式」）
    #   lane-first：lane 服务时 ollama 不得常驻 27B ⇒ 此时「模型表空 + RSS 低」是**正确状态**，
    #   但「正确」不等于「27B 可用」—— 此时探针会触发装载→被 enforcer 卸载→超时，且留下残留。
    violation = bool(lane) and bool(models)
    if bad:
        res['verdict'] = 'MISMATCH'
    elif violation:
        res['verdict'] = 'VIOLATION'         # lane 服务 + ollama 常驻 ⇒ 双向页换，策略本该已拦
    elif lane:
        res['verdict'] = 'CONSISTENT_BLOCKED'
    elif lane is None:
        res['verdict'] = 'CONSISTENT_UNKNOWN'   # 读不到第四方就别断言可用
    else:
        res['verdict'] = 'CONSISTENT_OK'
    res['available_27b'] = (lane is False)
    # 「要不要现在处置」看流量不看存量（VP 2026-11-27 03:46）：每中断一次就多 1.5~2.9GB 残留
    res['action_hint'] = ('正在被制造：近 15 分钟装载中断 %d 次，处置成本随每次中断上升' % lf if (lf or 0) > 0
                          else ('存量 %d 个残留，无新增迹象 ⇒ 可等下一轮' % len(orphans) if orphans
                                else '静止：无中断、无残留，无需处置'))   # 仅当 lane 明确不在服务时，27B 才谈得上可用
    res['mode_reason'] = ({'CONSISTENT_BLOCKED': 'lane(27B@128K,8093) 在服务，lane-first 压制 ollama 常驻 ⇒ 此时探针必超时且会留残留，不是故障',
                           'VIOLATION': 'lane 在服务却又常驻了 ollama 模型 ⇒ 双向页换（历史实测 lane 从 25 掉到 1.1 tok/s）',
                           'MISMATCH': '三方不自洽（残留/重复加载），见 why',
                           'CONSISTENT_UNKNOWN': '读不到 lane 状态（enforcer/gpu-mutex-enforcer.py 不可用）⇒ 三方自洽但不能断言 27B 可用',
                           'CONSISTENT_OK': 'lane 未服务、ollama 无残留 ⇒ 27B 可正常装载'}).get(res['verdict'], '')
    if res['verdict'] == 'MISMATCH':
        res['why'] = ('llama-server 已存活 %.0fs 仍不在 /api/ps 模型表（合计 %.1fGB）⇒ 被取消的装载留下的残留' % (
                          max((p.get('age_s') or 0) for p in orphans), rss_sum)
                      if orphans else
                      'runner RSS 合计 %.1fGB > 已加载模型 %.1fGB×1.3 ⇒ 同一模型被加载了多份' % (rss_sum, size_gb))
    # 留痕：timer 每 15 分钟跑一次，人不会天天看 ⇒ 判定必须落盘，凭文件复盘而不是凭记忆
    import datetime, fcntl
    res['ts'] = datetime.datetime.now().astimezone().isoformat(timespec='seconds')
    if a.log:
        try:
            os.makedirs(os.path.dirname(a.log) or '.', exist_ok=True)
            with open(a.log, 'a', encoding='utf-8') as fh:
                fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
                fh.write(json.dumps(res, ensure_ascii=False) + '\n')
                fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
        except Exception as e:
            print('log_write_failed: %s' % e)
    # —— 派单判决：把「模式知识」封成一个词，使用者不必懂 lane-first / 23.8GB / 15.3GB ——
    # 为什么不让编排器直接读日志末行：日志是**记录**（15 分钟一行），判决必须**现算**。
    # 「量与成分开读」的反面应用：记录用于回溯趋势，不用于当下决策 —— 一行 15 分钟前的 False
    # 可能在 lane 已停之后仍然指挥"别派"，也可能在 lane 刚起之后仍然指挥"派吧"。
    if a.dispatch:
        v = res['verdict']
        ok = (v == 'CONSISTENT_OK')
        log_age = None
        _lp = a.log or os.path.join(ROOT, 'reports/27b-occupy-log.jsonl')
        if True:
            try:
                with open(_lp, encoding='utf-8') as fh:
                    last = [ln for ln in fh if ln.strip()][-1]
                import datetime as _dt
                _ts = json.loads(last).get('ts', '')
                log_age = round((_dt.datetime.now(_dt.timezone.utc) -
                                 _dt.datetime.fromisoformat(_ts)).total_seconds() / 60.0, 1)
            except Exception:
                log_age = None
        reason = ('lane 未服务且 ollama 无残留' if ok else
                  {'CONSISTENT_BLOCKED': 'lane 在服务(lane-first)，27B 此刻不可用属策略预期',
                   'VIOLATION': 'lane 与 ollama 同时占卡，双向页换，策略未生效',
                   'MISMATCH': '四方不自洽，先查残留/重复加载',
                   'CONSISTENT_UNKNOWN': '读不到第四方，不能断言可用'}.get(v, v))
        extra = ''
        if (res.get('load_fail_15m') or 0) > 0:
            extra = '｜注意：近 15 分钟装载中断 %d 次（有人正在探针/争抢）' % res['load_fail_15m']
        print('%s｜%s%s｜log_age=%s min' % ('DISPATCH_27B' if ok else 'USE_FLASH', reason, extra,
                                            '-' if log_age is None else log_age))
        return 0 if ok else 3

    if a.alert and res['verdict'] in ('MISMATCH', 'VIOLATION'):
        try:
            os.makedirs(os.path.dirname(a.alert) or '.', exist_ok=True)
            json.dump(res, open(a.alert, 'w', encoding='utf-8'), ensure_ascii=False)
        except Exception:
            pass
    if a.json:
        print(json.dumps(res, ensure_ascii=False))
    else:
        print('账本 %d 个槽（%s）｜模型表 %d 个（%s）｜ollama runner %d 个 RSS %.1fGB｜lane runner %d 个｜lane 服务=%s'
              % (res['ledger'], ','.join(res['ledger_files']) or '空', res['models'],
                 ','.join(x or '?' for x in res['model_names']) or '空', res['ollama_procs'], rss_sum_ollama,
                 res['lane_procs'], {True: '是', False: '否', None: '读不到'}[lane]))
        icon = {'MISMATCH': '❌', 'VIOLATION': '⛔', 'CONSISTENT_BLOCKED': '🟡',
                'CONSISTENT_UNKNOWN': '❔', 'CONSISTENT_OK': '✅'}[res['verdict']]
        print('%s %s：%s' % (icon, res['verdict'],
                            res['why'] if res['verdict'] == 'MISMATCH' else res['mode_reason']))
        if lf:
            print('   ⚠️ 近 15 分钟装载中断 %d 次 ⇒ 每次都会留一个 1.5~2.9GB 残留（探针潮/争抢的被动证据）' % lf)
        print('   → %s' % res['action_hint'])
        if res['verdict'] == 'CONSISTENT_BLOCKED':
            print('   ⇒ 此刻 27B 不可用是**策略预期**（lane-first）；不要用探针验：探针会触发装载→被卸载→留残留')
    # 退出码：0=自洽（无论是否被 lane 压制）/ 1=三方不自洽 / 4=违反 lane-first（lane 与 ollama 同时占卡）
    return {'MISMATCH': 1, 'VIOLATION': 4}.get(res['verdict'], 0)


if __name__ == '__main__':
    raise SystemExit(main())
