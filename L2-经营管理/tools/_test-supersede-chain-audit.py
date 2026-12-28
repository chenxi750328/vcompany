#!/usr/bin/env python3
"""_test-supersede-chain-audit.py — 顶替链体检的判据自证（离线夹具，不碰生产）

三阶自证：
  一阶（坏样本必须红）：断头 / 重复 queued / 只活在别名里 / 自指 —— 每类都要被抓到
  二阶（好样本必须绿）：健康链必须 0 发现（否则这就是个"永远报警"的哨兵）
  三阶（不许误报）：正常 supersede 链（旧行 status=superseded + superseded_by=新 id）不得被报成断头
"""
import importlib.util
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location('audit', os.path.join(HERE, 'supersede-chain-audit.py'))
aud = importlib.util.module_from_spec(spec)
spec.loader.exec_module(aud)

FAIL = 0


def check(name, cond, detail=''):
    global FAIL
    if cond:
        print('  ✅ %s' % name)
    else:
        FAIL += 1
        print('  ❌ %s  ← %s' % (name, detail))


print('一阶 · 坏样本必须被抓到')

# 1) 断头：superseded_by 指向不存在的别名
rows = [
    {'id': 'TSK-DEC-0619', 'status': 'superseded', 'superseded_by': 'TSK-DEC-0619-v2'},
    {'id': 'TSK-DEC-0620', 'status': 'superseded', 'superseded_by': 'TSK-DEC-0620-v2'},
]
f, total = aud.audit(rows)
check('断头被抓到', any(x['superseded_by'] == 'TSK-DEC-0619-v2' for x in f['dangling']), str(f['dangling']))
check('合计 > 0', total > 0, total)

# 2) 重复 queued
rows = [{'id': 'TSK-DEC-0620-v2', 'status': 'queued'}] * 3
f, _ = aud.audit(rows)
check('幂等重复 3 行 ⇒ dup_identical（不是高危）',
      f['dup_identical'] and f['dup_identical'][0]['rows'] == 3 and not f['dup_conflict'],
      str(f['dup_identical']) + str(f['dup_conflict']))

# 3) 只活在别名里
rows = [{'id': 'TSK-DEC-0621-v2', 'status': 'queued'}]
f, _ = aud.audit(rows)
check('只活在别名里被抓到', f['alias_only'] and f['alias_only'][0]['id'] == 'TSK-DEC-0621-v2', str(f['alias_only']))

# 4) 自指
rows = [{'id': 'TSK-DEC-0622', 'status': 'queued', 'superseded_by': 'TSK-DEC-0622'}]
f, _ = aud.audit(rows)
check('自指被抓到', bool(f['self_ref']), str(f))

print('一阶补 · 同 id 两版内容必须判高危（dup_conflict），不能混进 dup_identical')
rows = [{'id': 'TSK-DEC-0900', 'status': 'queued', 'title': '旧方向：要不要加探针'},
        {'id': 'TSK-DEC-0900', 'status': 'queued', 'title': '新方向：该读什么'}]
f, _ = aud.audit(rows)
check('两版内容 ⇒ dup_conflict', bool(f['dup_conflict']) and not f['dup_identical'],
      str(f['dup_conflict']) + str(f['dup_identical']))

print('一阶补2 · 扇形误标：一个后继收编 >3 个不同前驱必须报 fanin')
rows = [{'id': 'OLD-%d' % i, 'status': 'superseded', 'superseded_by': 'NEW-1'} for i in range(5)]
rows.append({'id': 'NEW-1', 'status': 'queued'})
f, _ = aud.audit(rows)
check('5 前驱 → 1 后继 ⇒ fanin 报警', f['fanin'] and f['fanin'][0]['predecessors'] == 5, str(f['fanin']))
rows = [{'id': 'OLD-A', 'status': 'superseded', 'superseded_by': 'NEW-1'},
        {'id': 'NEW-1', 'status': 'queued'}]
f, _ = aud.audit(rows)
check('1 前驱 → 1 后继 ⇒ 不报 fanin（正常顶替）', not f['fanin'], str(f['fanin']))

print('二阶 · 好样本必须绿（否则是永远报警的哨兵）')
rows = [
    {'id': 'RUL-X-1', 'status': 'queued'},
    {'id': 'TSK-DEC-0700', 'status': 'superseded', 'superseded_by': 'TSK-DEC-0701'},
    {'id': 'TSK-DEC-0701', 'status': 'queued'},
]
f, total = aud.audit(rows)
check('健康链 0 发现', total == 0, json.dumps(f, ensure_ascii=False))

print('三阶 · 不许误报')
rows = [
    # 正常的 supersede：旧行标 superseded 且指向一个真实存在的最终 id
    {'id': 'TSK-DEC-0700', 'status': 'superseded', 'superseded_by': 'TSK-DEC-0702'},
    {'id': 'TSK-DEC-0702', 'status': 'queued'},
    # 同一 id 一 queued 一 superseded 不算重复 queued
    {'id': 'TSK-DEC-0703', 'status': 'superseded'},
]
f, total = aud.audit(rows)
check('正常 supersede 不报断头', not f['dangling'], str(f['dangling']))
check('一 queued 一 superseded 不算重复', not f['dup_identical'] and not f['dup_conflict'],
      str(f['dup_identical']) + str(f['dup_conflict']))
check('整体 0 发现', total == 0, json.dumps(f, ensure_ascii=False))

print('五阶 · 基线对比：新增印章与历史遗留必须分开（否则把修事故的副作用当长期缺陷）')
cur = [{'id': 'A', 'superseded_by': 'X'}, {'id': 'B', 'superseded_by': 'X'}]
base = [{'id': 'A', 'superseded_by': 'X'}]
d = aud.diff_baseline(cur, base)
check('B 是新增印章', [x['id'] for x in d['new_stamp']] == ['B'], str(d['new_stamp']))
check('A 不是新增（基线与现状一致）', all(x['id'] != 'A' for x in d['new_stamp']), str(d['new_stamp']))
d2 = aud.diff_baseline([{'id': 'A', 'superseded_by': 'Y'}], [{'id': 'A', 'superseded_by': 'X'}])
check('改向被单独归类', d2['changed_stamp'] and d2['changed_stamp'][0]['id'] == 'A', str(d2['changed_stamp']))

print('四阶 · 命令行层：二次编码行能解开、坏行计入 unparsable 而非崩溃')
import tempfile
with tempfile.NamedTemporaryFile('w', suffix='.jsonl', delete=False, encoding='utf-8') as fh:
    fh.write(json.dumps({'id': 'TSK-DEC-0800', 'status': 'queued'}) + '\n')
    fh.write(json.dumps(json.dumps({'id': 'TSK-DEC-0800', 'status': 'queued'})) + '\n')  # 二次编码
    fh.write('{bad json\n')
    tmp = fh.name
r = subprocess.run([sys.executable, os.path.join(HERE, 'supersede-chain-audit.py'),
                    '--queue', tmp, '--json'], capture_output=True, text=True, timeout=60)
d = json.loads(r.stdout)
check('二次编码行被解平 ⇒ 同一 id 计 2 行', d['findings']['dup_identical'] and d['findings']['dup_identical'][0]['rows'] == 2,
      str(d['findings']['dup_identical']))
check('坏行计入 unparsable=1', d['unparsable'] == 1, d['unparsable'])
check('有发现时 rc=1', r.returncode == 1, r.returncode)
os.unlink(tmp)

print()
if FAIL:
    print('❌ %d 条断言红' % FAIL)
    sys.exit(1)
print('✅ 全部断言通过')
