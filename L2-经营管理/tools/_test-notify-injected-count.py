#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""_test-notify-injected-count.py —— 通知里的「注入件现 N 条」必须能被人工数出来。

来由（2026-11-30T01:1x，总裁令「核对注入件确实包含本条」）：
  通知报 47 条（更早一封报 45 条），而注入段实际 48 行 ⇒ 计数器只认 `R-` 前缀，
  **GOV-* 规则在计数里不存在**。§9.429：计数必须能指认成员。
判据：
  ① 计数器 == 注入段首列 id 行数（现在都是 48）
  ② GOV-* 这类非 R- 前缀的 id 必须被数到（反例不红：不能只数 R-）
  ③ 去重：同一 id 出现两次只算一条
强度=behavior：真调 injected_ids()，与现算的 id 列表比。
"""
import importlib.util, re, sys

BASE = '/home/cx/dptest'
spec = importlib.util.spec_from_file_location('n', BASE + '/tools/rules-rework-notify.py')
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)

txt = open(BASE + '/config/rules/ag-rules.md', encoding='utf-8').read()
seg = txt.split('<!-- REGISTRY-AUTO:BEGIN -->')[-1].split('<!-- REGISTRY-AUTO:END -->')[0]
truth = [mm.group(1) for mm in re.finditer(r'^-\s+([A-Za-z][A-Za-z0-9._-]*)〔', seg, re.M)]
got = m.injected_ids()
ok = bad = 0

def chk(name, cond, detail):
    global ok, bad
    print(('  ✅ ' if cond else '  ❌ ') + name + '｜' + detail)
    ok, bad = (ok + 1, bad) if cond else (ok, bad + 1)

chk('① 计数器 == 注入段 id 行数', len(got) == len(truth), '计数 %d / 实际 %d' % (len(got), len(truth)))
gov = [x for x in truth if not x.startswith('R-')]
chk('② 非 R- 前缀 id 被数到', all(x in got for x in gov), '非 R- 的 %d 条：%s' % (len(gov), ','.join(gov)))
chk('③ 去重', len(got) == len(set(got)), '唯一 %d / 总数 %d' % (len(set(got)), len(got)))
print('\n判据：✅ %d ❌ %d' % (ok, bad))
sys.exit(1 if bad else 0)
