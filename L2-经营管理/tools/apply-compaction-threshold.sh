#!/bin/bash
# 把 compaction-basic.thresholdRatio 改成给定值（默认 0.5）：备份 → 内存 YAML 校验 → 落盘（热生效，无需重启）
set -uo pipefail
V="${1:-0.5}"; P=/home/cx/.dsh-02/profiles/web/cordis.patch.yml
cp -a "$P" "$P.bak-$(date +%Y%m%d-%H%M%S)" && echo "  ✅ 已备份 ✓"
python3 - "$V" <<'PY'
import pathlib, re, sys, yaml
v = sys.argv[1]; p = pathlib.Path('/home/cx/.dsh-02/profiles/web/cordis.patch.yml')
lines = p.read_text(encoding='utf-8').split('\n')
i = next(i for i,l in enumerate(lines) if 'compaction-basic' in l)
j = next(k for k in range(i, min(i+12, len(lines))) if re.match(r'^\s+thresholdRatio:', lines[k]))
lines[j] = f'        thresholdRatio: {v}  # 2026-10-12 优化：更早压缩 ⇒ 每次被压内容更大(降低 prefill 成本 + 减少 summary-not-smaller 失败)'
new = '\n'.join(lines)
d = yaml.safe_load(new)
cfg = None
def w(o):
    global cfg
    if isinstance(o, dict):
        if o.get('id') == 'compaction-basic': cfg = o.get('config')
        for x in o.values(): w(x)
    elif isinstance(o, list):
        for x in o: w(x)
w(d)
assert cfg and str(cfg.get('thresholdRatio')) == v, cfg
p.write_text(new, encoding='utf-8')
print('  ✅ 已写入并校验：compaction-basic.config =', cfg)
PY
