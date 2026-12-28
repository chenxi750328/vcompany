import json, re, sys
from pathlib import Path

def parse_clone():
    path = Path('/home/cx/dptest/config/agnet/clones.json')
    if not path.exists():
        print('文件不存在', file=sys.stderr)
        sys.exit(1)
    data = json.loads(path.read_text(encoding='utf-8'))
    all_sids = []
    for c in data.get('clones', []):
        sid = c.get('sid_current')
        if sid:
            all_sids.append(sid)
        history = c.get('sid_history', [])
        for h in history:
            all_sids.append(h.get('sid'))
    return all_sids

if __name__ == '__main__':
    import _cli
    _cli.parse_args(prog="tools/test_identity_gate.py",
                    description="test_identity_gate")
    all_sids = parse_clone()
    # 模拟当前会话 id
    current_session = 'session-48137f95-f858-41e0-abb3-13050d874c82'
    print('sid_current/sid_history:', len(all_sids))
    print('当前会话:', current_session)
    if current_session in all_sids:
        print('OK: 当前会话已登记')
    else:
        print('FAIL: 当前会话未登记')
        # 打印前 5 个 sid 的前 8 位以便检查是否相似
        for sid in all_sids[:5]:
            if sid.startswith('session-'):
                print('前缀相似:', sid[:20])
        sys.exit(1)
