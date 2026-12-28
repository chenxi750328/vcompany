#!/bin/bash
# vcompany 的同构 CI。不写 /home/cx/vcompany（只读红线），所以脚本放在 dptest。
# 只跑四区机检和生产版本追溯。test/staging 仍是 planned，zones-check 对它们记警告、不记红。
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT" || exit 1
pass=0; fail=0
run(){ local name="$1"; shift
  if out=$("$@" 2>&1); then echo "  ✅ $name"; pass=$((pass+1))
  else echo "  ❌ $name"; echo "$out" | tail -6 | sed 's/^/       /'; fail=$((fail+1)); fi
}
echo "=== CI[vcompany] $(date '+%F %T') ci_root=$ROOT live=/home/cx/vcompany（只读，本脚本不写）==="
run "zones-check（vcompany）" python3 tools/zones-check.py --policy data/git-policy.json --project vcompany
run "prod-version-check（vcompany）" python3 tools/prod-version-check.py --policy data/git-policy.json --project vcompany
[ "${CI_SKIP_SELFTEST:-}" = 1 ] || run "三阶自证" bash tools/_test-ci-vcompany.sh
echo "--- CI[vcompany] 结果：pass=$pass fail=$fail ⇒ $([ "$fail" = 0 ] && echo PASS || echo FAIL)"
[ "$fail" = 0 ]
