#!/bin/bash
# 改 strata 座位的 temperature（热配置：立即生效，无需重启 DSH）。
# 用法：
#   set-strata-temperature.sh 0.3          # 全局默认
#   set-strata-temperature.sh 0.4 <model>  # 只改某模型（如 qwen3.8-flash-next-q2_0）
#   set-strata-temperature.sh off          # 关闭注入（engine 回到默认贪心）
#   set-strata-temperature.sh status       # 看当前值
set -uo pipefail
F=/home/cx/dptest/config/strata-sampling.json
AUDIT=/home/cx/dptest/reports/strata-sampling-audit.log
[ -f "$F" ] || { echo "  ✗ 热配置文件不存在: $F"; exit 1; }

case "${1:-status}" in
  status)
    python3 -c "import json;d=json.load(open('$F'));print('  enabled=',d.get('enabled'),' temperature=',d.get('temperature'),' models=',d.get('models'))"
    [ -f "$AUDIT" ] && { echo "  最近注入记录:"; tail -3 "$AUDIT" | sed 's/^/    /'; }
    exit 0;;
  off)
    python3 - "$F" <<'PY'
import json,sys,pathlib
p=pathlib.Path(sys.argv[1]); d=json.loads(p.read_text(encoding='utf-8'))
d['enabled']=False
p.write_text(json.dumps(d,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
print('  ✅ 已关闭注入（engine 回到默认贪心）')
PY
    exit 0;;
esac

V="$1"; M="${2:-}"
python3 - "$F" "$V" "$M" <<'PY'
import json,sys,pathlib
p=pathlib.Path(sys.argv[1]); v=sys.argv[2]; m=sys.argv[3]
d=json.loads(p.read_text(encoding='utf-8'))
try: t=float(v)
except ValueError: print('  ✗ 取值必须是数字 0..2，或 off'); raise SystemExit(1)
assert 0<=t<=2, '  ✗ 取值必须在 0..2'
if m: d.setdefault('models',{})[m]=t; what=f'model {m}'
else: d['temperature']=t; what='全局默认'
d['enabled']=True
p.write_text(json.dumps(d,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
print(f'  ✅ 已设置 {what} temperature={t}（热生效）')
PY
