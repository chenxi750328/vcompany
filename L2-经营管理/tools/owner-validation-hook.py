#!/usr/bin/env python3
"""owner 校验回归守卫的"能叫醒人"接线（VP 2026-11-20 指定接法第 2、3 步）。

1) 跑 tools/test-owner-validation.py
2) 无论成败追加一条到 reports/owner-validation-results.jsonl（有轨迹才能回答"上次绿是什么时候"）
3) 有失败 ⇒ 写 reports/owner-validation-trigger.json（小脑 JSON_SOURCES 里的源，无冷却）
   注意：reports/vp-task-queue.jsonl 不是 JSONL 而是**被 tools/vp-task-ingest.py 整体重写**的单对象，
   往它 append 一行会破坏 JSON 且下次 ingest 会覆盖 ⇒ 不能作为追加通道。故改用独立 trigger 文件。
"""
import json, os, re, subprocess, sys, time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RESULTS = os.path.join(ROOT, 'reports', 'owner-validation-results.jsonl')
TRIGGER = os.path.join(ROOT, 'reports', 'owner-validation-trigger.json')


def main():
    import _cli
    _cli.parse_args(prog="tools/owner-validation-hook.py",
                    description="owner 校验回归 hook（cto-patrol.sh 裸调；写 results.jsonl + trigger）")
    t0 = time.time()
    p = subprocess.run([sys.executable, os.path.join(ROOT, 'tools', 'test-owner-validation.py')],
                       capture_output=True, text=True, timeout=120)
    out = (p.stdout or '') + (p.stderr or '')
    failing = sorted(set(re.findall(r'^(T\d+).*FAIL', out, re.M)))
    passed = len(re.findall(r'^(T\d+).*\bOK\b', out, re.M))
    total = passed + len(failing)
    skips = sorted(set(re.findall(r'^(T\d+)\s+SKIP', out, re.M)))
    untrusted = (p.returncode == 2) or bool(skips)
    rec = {'ts': time.strftime('%Y-%m-%dT%H:%M:%S%z'), 'rc': p.returncode,
           'total': total, 'passed': passed, 'failed': len(failing), 'failing_cases': failing,
           'skips': skips, 'untrusted': untrusted,
           'ms': int((time.time() - t0) * 1000)}
    with open(RESULTS, 'a', encoding='utf-8') as f:
        f.write(json.dumps(rec, ensure_ascii=False) + '\n')
    # 红 ⇒ 写 trigger；绿 ⇒ 清 trigger（避免小脑反复叫）
    if p.returncode != 0 or failing or untrusted:
        note = ('owner 校验回归红（第10类：拦截器判据未被测试覆盖）' if failing
                else 'owner 校验不可信：有 SKIP 用例，判据未被验证（rc=2）' if untrusted
                else 'owner 校验异常退出')
        with open(TRIGGER, 'w', encoding='utf-8') as f:
            json.dump({'ts': rec['ts'], 'failing': failing, 'skips': skips,
                       'untrusted': untrusted, 'total': total, 'note': note}, f, ensure_ascii=False)
    else:
        # 变绿不删文件（删了会触发小脑"文件消失"事件），改写为 failing:[] ⇒ summarize 返回 None，静默
        with open(TRIGGER, 'w', encoding='utf-8') as f:
            json.dump({'ts': rec['ts'], 'failing': [], 'total': total, 'note': 'green'}, f, ensure_ascii=False)
    verdict = ('FAIL' if failing else 'UNTRUSTED' if untrusted else 'PASS')
    print(json.dumps({'verdict': verdict, 'ok': verdict == 'PASS', 'passed': passed,
                      'failed': len(failing), 'failing': failing, 'skips': skips,
                      'rc': rec['rc']}, ensure_ascii=False))
    return 0 if verdict == 'PASS' else 1


if __name__ == '__main__':
    sys.exit(main())
