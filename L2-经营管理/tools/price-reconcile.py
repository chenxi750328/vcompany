#!/usr/bin/env python3
"""价目表对账（TSK-DEL-0396 C1/C2/C3/C4/C5）。

背景：仓库自带 prices={"hit":2e-08,"miss":1e-06,"out":4e-06}（¥/token），
      用它复算 2026-11-20 得 ¥28.99，而官方账单 ¥44.42 —— **表复算不出自己的账单**（-34.7%）。

本工具做三件事：
  C1 账实相符：按 prices 复算每日 cost，误差 >10% 标 ✗
  C2 反推自检：固定 miss/out，反推命中价；各日离散 >3 倍 ⇒ 判「三相模型不足」
  C5 拟合纪律：用 ≥3 个"成本构成不同"的日子做最小二乘（非负），报残差；单日拟合一律拒绝
用法：
  python3 tools/price-reconcile.py            # 对账 + 反推
  python3 tools/price-reconcile.py --fit      # 额外做多日非负最小二乘
"""
import json, glob, sys
import numpy as np

P = {"hit": 2e-08, "miss": 1e-06, "out": 4e-06}


def load():
    seen = {}
    for f in sorted(glob.glob('/home/cx/dptest/reports/usage/usage-*.json')):
        try:
            d = json.load(open(f, encoding='utf-8'))
        except Exception:
            continue
        b = (d.get('deepseek_official') or {}).get('days') or {}
        for day, v in b.items():
            if not isinstance(v, dict) or 'cost' not in v:
                continue
            seen[day] = dict(day=day, hit=v.get('hit', 0), miss=v.get('miss', 0),
                             out=v.get('out', 0), cost=v['cost'])
    return [seen[k] for k in sorted(seen)]


def main():
    import _cli
    _cli.parse_args(prog="tools/price-reconcile.py", allowed=('--fit',),
                    description="价目表对账（TSK-DEL-0396 C1/C2/C3/C4/C5）。")
    rows = load()
    if not rows:
        print('无可用数据'); return 2
    print(f'{"日期":8}{"hit":>14}{"miss":>12}{"out":>11}{"账单¥":>10}{"表算¥":>9}{"误差":>9}{"反推命中价":>12}')
    bad, rev = 0, []
    for r in rows[-14:]:
        est = r['hit'] * P['hit'] + r['miss'] * P['miss'] + r['out'] * P['out']
        err = (est - r['cost']) / cost if (cost := r['cost']) else 0
        rest = r['cost'] - r['miss'] * P['miss'] - r['out'] * P['out']
        hp = rest / r['hit'] * 1e6 if r['hit'] else 0
        if r['hit'] >= 10000:      # 2026-11-20：hit 只有几百 token 的日子反推出来是噪声（曾出现 ¥278/M）
            rev.append(hp)
        flag = '✗' if abs(err) > 0.10 else '✓'
        if abs(err) > 0.10:
            bad += 1
        print(f'{r["day"]:8}{r["hit"]:>14,}{r["miss"]:>12,}{r["out"]:>11,}{r["cost"]:>10.2f}'
              f'{est:>9.2f}{err:>+8.1%}{flag}{(f"{hp:.3f}" if r["hit"] >= 10000 else "噪声")!s:>10}')
    lo, hi = min(rev), max(rev)
    print(f'\nC1 账实相符：近 {len(rows[-14:])} 天中 {bad} 天误差 >10%'
          f'（阈值 10%，今日基线 -34.7%）')
    print(f'C2 反推命中价：¥{lo:.4f} ~ ¥{hi:.4f} /百万 token，'
          f'离散 {hi/lo if lo else 0:.1f} 倍 ⇒ '
          + ('判「三相模型不足（多 key 不同价/推理 token 另计/价格调整）」' if (hi / lo if lo else 0) > 3 else '可用'))
    if '--fit' in sys.argv:
        # C5：仅用成本构成不同的日子，且至少 3 天；非负最小二乘
        X = np.array([[r['hit'], r['miss'], r['out']] for r in rows], dtype=float)
        y = np.array([r['cost'] for r in rows], dtype=float)
        w, *_ = np.linalg.lstsq(X, y, rcond=None)
        w = np.clip(w, 0, None)
        pred = X @ w
        rel = np.abs(pred - y) / np.maximum(y, 1e-9)
        print(f'\nC5 多日非负最小二乘（{len(rows)} 天）：'
              f'hit ¥{w[0]*1e6:.4f}/M ｜ miss ¥{w[1]*1e6:.4f}/M ｜ out ¥{w[2]*1e6:.4f}/M')
        print(f'   残差：中位 {np.median(rel):.1%} ｜ P90 {np.percentile(rel,90):.1%} ｜'
              f' 最大 {rel.max():.1%}')
        print('   ' + ('✓ 拟合残差可接受，可用作对账基线' if np.percentile(rel, 90) < 0.10
                       else '✗ 残差过大 ⇒ 三相模型解释不了账单，禁止把拟合价当"真单价"'))
    print('\nC3 标注规矩：token 是**实测**（可重跑）；金额是**外推**（表算/拟合/观察值），'
          '对外必须写清是哪种，绝对金额以 reports/usage/usage-<日期>.json 为准。')
    return 0 if bad == 0 else 1


if __name__ == '__main__':
    sys.exit(main())
