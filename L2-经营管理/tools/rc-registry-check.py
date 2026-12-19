#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""退出码语义冲突机检：同一数字在不同工具里表不同意思 = 机器会修错东西

为什么（陈方弦 2026-11-26）：
  陈方思要给 stage 工具加 `rc=4 = 审计存疑`，而 `tools/ag-chat.py` 里 `4 = cannot_start`。
  两个相反处置共用一码 ⇒ 调用方只看 rc 就会把"审计失效"读成"对端没起来"，然后去重试对端。
  这不该靠人记得，要机扫。

口径（先说清，避免假绿）：
  · 来源只认**工具自己声明的 rc 表**：模块 docstring 里的 `N = 含义` 行，以及
    `"code": N, "error": "E_X"` 这样的结构化错误码。
  · 不认代码里 `sys.exit(2)` 这类散落调用（那只是"用了 2"，没说"2 是什么"）。
  · 判定：同一数字被 ≥2 个工具声明，且归一化后的含义不同 ⇒ 冲突。
    归一化 = 去空白/大小写、截取到首个分隔符（/｜，( 、=）为止的首词。

退出码：0 = 无冲突｜1 = 有冲突｜2 = 用法错/扫描失效
用法：
  python3 tools/rc-registry-check.py            # 扫 tools/*.py
  python3 tools/rc-registry-check.py --json
  python3 tools/rc-registry-check.py --self     # 只看声明表（不判冲突）
"""
import ast
import glob
import json
import os
import re
import sys

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RC_LINE = re.compile(r'^\s{0,6}(\d{1,2})\s*=\s*(\S.*?)\s*$')
CODE_JSON = re.compile(r'"code"\s*:\s*(\d{1,2})\s*,\s*"error"\s*:\s*"([A-Z_]+)"')


def declared(path):
    """返回 {rc: meaning}，来源：模块 docstring 的 `N = 含义` + `"code": N, "error": "E_X"`"""
    out = {}
    try:
        src = open(path, encoding='utf-8', errors='replace').read()
    except Exception:
        return out
    try:
        doc = ast.get_docstring(ast.parse(src)) or ''
    except SyntaxError:
        doc = ''
    for line in doc.split('\n'):
        m = RC_LINE.match(line)
        if m:
            out.setdefault(int(m.group(1)), m.group(2).strip())
    for m in CODE_JSON.finditer(src):
        out.setdefault(int(m.group(1)), 'E:' + m.group(2))
    return out


# ★ 顺序即优先级。踩过的坑（自报）：
#   ① WAIT 里写了裸「等」⇒ 把「**不等于**没派过」判成"等"（不是"不可判"）
#   ② WARN 里写了「proceed」⇒ 把「PASS (proceed)」判成 WARN（成功被判成"继续"）
#   ⇒ 教训：**关键词要能区分"提到某词"和"是该词所表处置"**，与标记劫持同族
BUCKETS = [
    ('OK/成功', r'\bPASS\b(?!.*WARN)|成功|已回复|queued|安全|干净|找到|未变'),
    ('RED/停', r'FAIL|blocked|有文件变化|重复派单|不合规|rejected|泄漏|写入'),
    ('RETRY/重试', r'重试\s*1|retry|退避'),
    ('NO-RETRY/幂等', r'幂等|不重试|已存在|duplicate|重复'),
    ('WAIT/等回执', r'超时未回|pending|仍可|需等|等待'),
    ('FIX/改命令', r'参数错误|invalid|用法错'),
    ('WARN/继续', r'WARN\b|^WARN|proceed but'),
    ('UNJUDGEABLE/不可判', r'查不到|不可判|取不到|cannot_start|未接单|不存在|没醒|被占|自身失败'),
]


def bucket(meaning):
    """把含义归到一个**处置类别**：同数字只有跨类别才算冲突。
    这样 ag-chat 的「未接单」与 task-ack-check 的「会话活着但没出现该 turn」判为同类（都不该重试），
    而 rc=2 的「等」/「改命令」/「不可判」/「继续」判为不同类（真的会让人做反事）。"""
    for name, rx in BUCKETS:
        if re.search(rx, meaning, re.I):
            return name
    return 'OTHER/' + meaning[:12]


def norm(meaning):
    s = meaning.strip().lower()
    for sep in ('/', '｜', '|', '，', ',', '(', '（', '=', '：', ':'):
        s = s.split(sep)[0]
    return re.sub(r'\s+', '', s)


def selftest():
    """判据自带反例：同码同义不红、同码异义必红"""
    cases = [
        ('同码同义',           {4: 'cannot_start（会话不存在）'}, {4: '目标会话文件不存在/取不到'}, False),
        ('同码异义',           {4: 'cannot_start'}, {4: '审计存疑'}, True),
        ('不同码',             {4: 'x'}, {5: 'y'}, False),
        ('等 vs 改命令（危险）', {2: '已接单但超时未回'}, {2: '参数错误'}, True),
        ('一个不重试一个重试',   {20: '重复（幂等，不重试）'}, {20: '不合规（重试 1 次）'}, True),
    ]
    bad = 0
    for name, a, b, expect in cases:
        clash = bucket(list(a.values())[0]) != bucket(list(b.values())[0]) and set(a) & set(b)
        ok = bool(clash) == expect
        bad += 0 if ok else 1
        print(f"  {'✅' if ok else '❌'} {name}")
    print(f" 自测 {len(cases)-bad}/{len(cases)} 判对")
    return 0 if bad == 0 else 2


def main():
    ap = _UP()
    ap.add_argument('--json', action='store_true')
    ap.add_argument('--self', action='store_true')
    ap.add_argument('--selftest', action='store_true')
    ap.add_argument('--root', action='append', default=None)
    ap.add_argument('--nonzero-only', action='store_true',
                    help='只报 rc>=2 的冲突（0=成功、1=红 是 Unix 约定，报告里不必当冲突）')
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    roots = a.root or [os.path.join(BASE, 'tools')]
    files = []
    for r in roots:
        files += sorted(glob.glob(os.path.join(r, '*.py')))
    table = {}
    for f in files:
        d = declared(f)
        if d:
            table[os.path.relpath(f, BASE)] = d
    if a.self:
        for f, d in sorted(table.items()):
            print(f" {f}")
            for k in sorted(d):
                print(f"   {k:2} = {d[k][:70]}")
        return 0
    by_num = {}
    for f, d in table.items():
        for k, v in d.items():
            by_num.setdefault(k, []).append((f, v, bucket(v)))
    clashes = []
    for k, rows in sorted(by_num.items()):
        if a.nonzero_only and k < 2:
            continue
        if len({n for _, _, n in rows}) > 1:
            clashes.append({'rc': k, 'buckets': sorted({n for _, _, n in rows}),
                            'decls': [{'file': f, 'meaning': v, 'bucket': n} for f, v, n in rows]})
    _rc = 0 if not clashes else 1
    if a.json:
        # ★★ 同一条判据（陈方弦 02:43 §二）：顶层 rc 与退出码同源，一个变量算一次。
        print(json.dumps({'rc': _rc, 'code': ('E_RC_CODE_CLASH' if clashes else 'OK'),
                          'tools_scanned': len(files), 'tools_declaring': len(table),
                          'clashes': clashes}, ensure_ascii=False, indent=1))
    else:
        print(f" 扫描 {len(files)} 个工具｜声明 rc 表的 {len(table)} 个｜冲突数字 {len(clashes)} 个")
        for c in clashes:
            print(f"  ❌ rc={c['rc']}  处置类别冲突：{' vs '.join(c['buckets'])}")
            for d in c['decls']:
                print(f"     [{d['bucket']}] {d['file']}: {d['meaning'][:56]}")
        if not clashes:
            print(" ✅ 未发现同码异义")
    return _rc


if __name__ == '__main__':
    sys.exit(main())
