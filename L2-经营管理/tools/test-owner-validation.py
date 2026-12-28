#!/usr/bin/env python3
"""owner 校验回归用例（拒单路径也要被测——拒单代码挂了会表现为"该拒的没拒、静默放行"）。

跑法：python3 tools/test-owner-validation.py
覆盖：
  T1 未映射（拼错）→ bucket=unmapped，含 Top2 候选
  T2 外部写入方 → bucket=unmapped，kind=外部
  T3 真人待登记 → bucket=pending（放行+告警）
  T4 多人串写 → bucket=ok 且 multi=True
  T5 已退役席位 → bucket=retired（A5）
  T6 现役登记席（registered 不是退役）→ bucket=ok
  T7 validate() 返回 (errors, warnings) 元组 —— 防止 2026-11-20 的 TypeError 回归
  T8 建单入口对 chenfanzhu 真的解包成功且判失败（不 return 裸 int）
退出码：0=全绿 ｜ 2=有 SKIP（不可信，CI/patrol 不得当通过）｜ 1=有 FAIL
"""
import importlib.util, os, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
def load(name, path):
    sp = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(sp); sp.loader.exec_module(m); return m

doc = load('doc', os.path.join(ROOT, 'tools/dfx-session-doctor.py'))
reg = load('reg', os.path.join(ROOT, 'tools/task-register.py'))

def _clone_status(cid):
    """工作树 clones.json 里某 clone 的 status；不存在返回 None。
    注意：本仓 clones.json 的提交版可能远落后于工作树（实测 HEAD 7 个 vs 工作树 30 个），
    ⇒ 在干净 checkout 里退役判据查不到名单。这时 T5 必须 SKIP 并出声，不能假装通过。"""
    import json
    try:
        for c in json.load(open(os.path.join(ROOT, 'config/agnet/clones.json'), encoding='utf-8'))['clones']:
            if str(c.get('clone_id')) == cid:
                return str(c.get('status') or 'active')
    except Exception:
        return None
    return None


CASES = [
    ('T1', 'chenfanzhu', 'unmapped'),
    ('T2', 'kimi-writer', 'unmapped'),
    ('T3', 'chenfangxiao', 'pending'),
    ('T4', '陈小九(VP)+陈正飞(DEV)', 'ok'),
    ('T5', 'chenfangzhu', 'retired'),
    ('T6', 'chenzhengfei', 'ok'),
]
fail = 0
skipped = 0
for n, raw, want in CASES:
    if n == 'T5' and _clone_status('chenfangzhu') is None:
        print('T5 SKIP（clones.json 无 chenfangzhu 记录 ⇒ 退役判据无法验证；'
              '这本身是第 11 类：退役名单不在库里）')
        skipped += 1
        continue
    b = doc.owner_bucket(raw)
    ok = b['bucket'] == want
    if n == 'T4':
        ok = ok and b['multi'] is True
    if n == 'T2':
        ok = ok and b.get('kind') == '外部'
    if n == 'T1':
        ok = ok and bool(b.get('candidates'))
    print('%s %-28r → %-9s (期望 %-9s) %s' % (n, raw, b['bucket'], want, 'OK' if ok else 'FAIL'))
    fail += 0 if ok else 1

# T7 validate() 必须返回元组
try:
    out = reg.validate({'id': 'TSK-DEL-TEST', 'category': 'DEL', 'title': 't', 'owner_seat': 'chenfanzhu'})
    ok7 = isinstance(out, tuple) and len(out) == 2
except Exception as e:
    ok7 = False; print('T7 异常:', repr(e))
print('T7 validate() 返回 (errors,warnings) 元组 →', 'OK' if ok7 else 'FAIL')
fail += 0 if ok7 else 1

# T8 拒单确实进了 errors
ok8 = ok7 and any('OWNER_UNMAPPED' in x for x in out[0])
print('T8 chenfanzhu 进 errors 且带 OWNER_UNMAPPED →', 'OK' if ok8 else 'FAIL')
fail += 0 if ok8 else 1

print('\n结果：%d 失败 / %d SKIP / %d 用例' % (fail, skipped, len(CASES) + 2 - skipped))
# rc 语义（VP 2026-11-20）：0=全绿 ｜ 2=有 SKIP（**不得当 0 用**，本次发布不可信）｜ 1=有 FAIL
if fail:
    print('rc=1 有 FAIL ⇒ 拦截器判据可能失效')
    sys.exit(1)
if skipped:
    print('rc=2 有 SKIP ⇒ **不可信**：不是"少一条用例但其他都绿"，是"这条判据没被验证"')
    sys.exit(2)
print('rc=0 全绿（无 SKIP）')
sys.exit(0)
