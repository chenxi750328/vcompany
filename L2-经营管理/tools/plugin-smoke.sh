#!/bin/bash
# plugin-smoke.sh —— 插件冒烟测试（"上线前先在测试环境跑一遍"的那个环境）
# 为什么存在：browserctl 插件在宿主里 apply() 抛 TypeError，导致整组工具不可用 ✗
#   而唯一痕迹是 web.log 里一行 info 日志 ⇒ 作者（QW）和用户都不知道 ✗
# 做法：每个插件在【独立 node 进程】里用【近似真实宿主 ctx】跑一次 apply()，抛异常即失败
#      不重启 DSH、不改配置、不影响生产 ✓
# 用法：bash tools/plugin-smoke.sh
# 覆盖（2026-10-15 扩）：不再硬编码 3 项——profile plugins/ 全部插件 + 各 *-bundle/lib 入口自动枚举；
# 冒烟前先对每个目标跑 node --check（语法层与加载层分开判定）。
set -uo pipefail
PLUGINS=()
# ① profile 插件（扁平文件，每个都是入口）
for f in /home/cx/.dsh-02/profiles/web/plugins/*.js /home/cx/.dsh-02/profiles/web/plugins/*.mjs; do
  [ -f "$f" ] && PLUGINS+=("$f")
done
# ② bundle 入口（index.mjs 优先，其次 index.js）
for d in /home/cx/dptest/*-bundle/lib /home/cx/dptest/browserctl-plugin/lib; do
  [ -d "$d" ] || continue
  if [ -f "$d/index.mjs" ]; then PLUGINS+=("$d/index.mjs")
  elif [ -f "$d/index.js" ]; then PLUGINS+=("$d/index.js"); fi
done
[ "${#PLUGINS[@]}" -gt 0 ] || { echo "  ❌ 未发现任何插件 ⇒ 覆盖缺口（不是 PASS）"; exit 1; }

# LOAD_ONLY：apply() 需要真实宿主（端口/配置/文件日志/服务绑定），桩冒烟只验 import + apply 导出在位。
# 这些插件的依赖缺失/语法错误仍会被本脚本第 0 关与 import 关抓住（2026-10-15 实锤：qrcode 缺失即由此层发现）。
LOAD_ONLY=(
  /home/cx/dptest/dsh-mobile-bundle/lib/index.mjs
)

# plugin_config()：按插件路径/文件名给最小合法 config（插件配置项必填时用，2026-12-28 deepseek-account-tiers 事故）。
# 选「路径 · 文件名」双条件，避免撞名；未知插件仍按原样 {} 跑 apply（不放松原有判据）。
plugin_config() {
  local name
  name=$(basename "$1")
  case "$1" in
    /home/cx/.dsh-02/profiles/web/plugins/deepseek-account-tiers.js)
      echo '{"tier":"t1"}' ;;
    *)
      echo '{}' ;;
  esac
}

# 第 0 关：语法（node --check）——加载冒烟前的静态层
syn_bad=0
for p in "${PLUGINS[@]}"; do
  node --check "$p" >/tmp/_psmoke_nc.out 2>&1 || { echo "  ❌ 语法失败: $p"; head -3 /tmp/_psmoke_nc.out | sed 's/^/       /'; syn_bad=$((syn_bad+1)); }
done
[ "$syn_bad" = 0 ] || { echo; echo "  结果: 语法关失败 $syn_bad 个（加载冒烟跳过）"; exit 1; }
echo "  语法关通过（${#PLUGINS[@]} 个插件），进入 apply() 冒烟"

is_load_only() { local x; for x in "${LOAD_ONLY[@]}"; do [ "$x" = "$1" ] && return 0; done; return 1; }

pass=0; fail=0
for p in "${PLUGINS[@]}"; do
  [ -f "$p" ] || { echo "  ⏭  不存在，跳过: $p"; continue; }
  LOAD=0; is_load_only "$p" && LOAD=1
  CFG=$(plugin_config "$p")
  # 解析对齐宿主：@deepseek-ai/* 裸说明符走宿主 node_modules（0.2.0-rc.2），
  # 而非 profiles/node_modules symlink 森林（全局 0.1.0-rc.6）。
  # 插件在生产环境无恙（web.log 实证），冒烟裸 node 走 symlink 则 SyntaxError。
  LOADER_IMPORT='data:text/javascript,import{register}from"module";register(new URL("file:///home/cx/dptest/tools/psmoke-host-resolve.mjs"))'
  out=$(LOAD_ONLY_MODE=$LOAD node --input-type=module --import "$LOADER_IMPORT" -e "
function makeProxy(name) {
  const fn = function () { return makeProxy(name + '()'); };
  return new Proxy(fn, {
    get: (t, k) => {
      if (k === 'then') return undefined;            // 不当 thenable，避免 await 挂住
      if (k === Symbol.toPrimitive || k === 'toString') return () => name;
      if (k === 'length') return 0;
      if (k === 'get') return () => undefined;      // ctx.get(name) 返 undefined（不返回 Proxy，否则 ?. 不截断）
      return makeProxy(name + '.' + String(k));
    },
    apply: () => makeProxy(name + '()'),
    construct: () => makeProxy('new ' + name),
  });
}
const ctx = makeProxy('ctx');
try {
  const m = await import('$p');
  const apply = m.apply ?? m.default?.apply ?? m.default;
  if (typeof apply !== 'function') { console.log('SKIP: 无 apply 导出'); process.exit(0); }
  if (process.env.LOAD_ONLY_MODE === '1') { console.log('OK-LOAD'); process.exit(0); }
  await apply(ctx, ${CFG});
  console.log('OK');
} catch (e) { console.log('FAIL: ' + String(e).split('\n')[0].slice(0,140)); process.exit(1); }
" 2>&1 | tail -2)
  if echo "$out" | grep -q "^OK-LOAD"; then echo "  ✅ $(basename $(dirname $p))/$(basename $p)  import+导出正常（LOAD 级：apply 需真实宿主）"; pass=$((pass+1))
  elif echo "$out" | grep -q "^OK"; then echo "  ✅ $(basename $(dirname $p))/$(basename $p)  apply() 正常"; pass=$((pass+1))
  elif echo "$out" | grep -q "^SKIP"; then echo "  ⏭  $(basename $p)  跳过（无 apply）"; else
    echo "  ❌ $(basename $p)  $out"; fail=$((fail+1)); fi
done
echo; echo "  结果: 通过 $pass ｜ 失败 $fail"
mkdir -p /home/cx/dptest/reports
echo "{\"ts\":$(date +%s),\"pass\":$pass,\"fail\":$fail}" >> /home/cx/dptest/reports/plugin-smoke.jsonl
[ "$fail" = 0 ]
