#!/usr/bin/env python3
"""_test-dsh-heap-watch.py — 堆内存预警的判据自证（离线，不碰生产）"""
import importlib.util
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location('hw', os.path.join(HERE, 'dsh-heap-watch.py'))
hw = importlib.util.module_from_spec(spec)
spec.loader.exec_module(hw)

FAIL = 0


def check(name, cond, detail=''):
    global FAIL
    if cond:
        print('  ✅ %s' % name)
    else:
        FAIL += 1
        print('  ❌ %s  ← %s' % (name, detail))


D = hw.decide
S = [{'mb': 30.0}]

print('一阶 · 该红必须红')
check('RSS 7.5 ≥ 7.2 ⇒ ALERT', D(7.5, 0, S, 6.5, 7.2, 100) == 'ALERT')
check('RSS 6.8 ≥ 6.5 ⇒ WARN', D(6.8, 0, S, 6.5, 7.2, 100) == 'WARN')
check('RSS 低但 NRestarts +1 ⇒ ALERT（已崩过，比 RSS 硬）', D(3.0, 1, S, 6.5, 7.2, 100) == 'ALERT')
check('单会话 115MB ≥ 100 ⇒ WARN', D(3.0, 0, [{'mb': 115.6}], 6.5, 7.2, 100) == 'WARN')

print('二阶 · 不该红不许红（阴性对照）')
check('RSS 5.6 + 会话 90MB + 无崩溃 ⇒ OK', D(5.6, 0, [{'mb': 90.1}], 6.5, 7.2, 100) == 'OK')
check('NRestarts delta=0 不是 ALERT', D(3.0, 0, S, 6.5, 7.2, 100) == 'OK')
check('delta=None（首次运行无基线）不是 ALERT', D(3.0, None, S, 6.5, 7.2, 100) == 'OK')
check('空会话列表不炸', D(1.0, 0, [], 6.5, 7.2, 100) == 'OK')

print('三阶 · 边界')
check('RSS 恰好等于 WARN 线 ⇒ WARN（>= 含等号）', D(6.5, 0, S, 6.5, 7.2, 100) == 'WARN')
check('会话恰好 100MB ⇒ WARN', D(1.0, 0, [{'mb': 100.0}], 6.5, 7.2, 100) == 'WARN')
check('会话 99.9MB ⇒ OK', D(1.0, 0, [{'mb': 99.9}], 6.5, 7.2, 100) == 'OK')

print()
if FAIL:
    print('❌ %d 条断言红' % FAIL)
    sys.exit(1)
print('✅ 全部断言通过')
