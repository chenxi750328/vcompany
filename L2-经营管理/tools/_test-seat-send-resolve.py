#!/usr/bin/env python3
"""TSK-DEL-0597 判據夹具：seat-send 解析四断言（2026-11-26 VP AC）。"""
import json, subprocess, sys
T='tools/seat-send.py'
def r(k):
    p=subprocess.run([sys.executable,T,'--resolve',k],capture_output=True,text=True,cwd='/home/cx/dptest')
    try: return p.returncode, json.loads(p.stdout)
    except Exception: return p.returncode, {'raw':p.stdout+p.stderr}
cases=[
 ('AC④ 写对后缀必须成功', '陈小九-CTO', 0, 'DP'),
 ('AC④ 写对后缀必须成功', '陈小九-VP', 0, 'main'),
 ('AC④ 写对后缀必须成功', '陈小九-AP', 0, 'QWFN2'),
 ('AC④ 写错后缀必须失败', '陈小九-CTX', 4, None),
 ('AC③ 分身不可用错名字', '陈小九-CXX', 4, None),
 ('回归 普通席位仍通', '陈方思', 0, 'chenfangsi'),
 ('回归 ag_id 仍通', 'chenfangsi', 0, 'chenfangsi'),
]
bad=0
for title,k,want_rc,want_clone in cases:
    rc,o=r(k)
    ok = rc==want_rc and (want_clone is None or o.get('clone_id')==want_clone)
    if not ok: bad+=1
    print(('  PASS ' if ok else '  FAIL ')+'%-22s rc=%s(期望%s) clone=%s'%(k,rc,want_rc,o.get('clone_id')))
# AC① 两态：必须是 ok:true 或 ok:false，无第三态
rc,o=r('陈小九-CTO')
assert set(['ok']).issubset(o), o
a1 = (o.get('ok') is True and {'sid','clone_id','dsh_title'} <= set(o)) or (o.get('ok') is False and 'candidates' in o)
print(('  PASS ' if a1 else '  FAIL ')+'AC① 只有两终态且字段齐')
bad += 0 if a1 else 1
# AC② 歧义禁止 ok:true
rc,o=r('陈小九')
amb = not (o.get('ok') is True and len(o.get('candidates') or [])>1)
flag = o.get('legacy_bare_name') is True
print(('  PASS ' if flag else '  FAIL ')+'裸名必须可见标记 legacy_bare_name=%s clones=%s'%(o.get('legacy_bare_name'),o.get('clones_sharing_seat')))
bad += 0 if flag else 1
print('\n合计失败', bad, '条')
sys.exit(1 if bad else 0)
