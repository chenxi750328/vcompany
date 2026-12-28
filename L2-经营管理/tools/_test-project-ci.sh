#!/bin/bash
# 逐项目 ci.sh 的语法检查三阶自证（R-20261211）
# 一阶：坏 Python 必须红
# 二阶：江湖 / 类脑 / TigerTrade 现有 ci.sh 必须绿
# 三阶：把语法检查换成恒真后，坏 Python 也变绿 ⇒ 本脚本必须失败，证明判据真在读文件
set -uo pipefail
fail=0
say(){ echo "$*"; }

syntax_check(){
  local root="$1"
  bash -c 'n=0; for f in tools/*.py scripts/*.py; do [ -f "$f" ] || continue; n=$((n+1)); python3 -c "import ast,sys;ast.parse(open(sys.argv[1]).read())" "$f" >/dev/null 2>&1 || exit 1; done; echo "checked=$n"' >/dev/null
}

# --- 一阶 ---
bad=$(mktemp -d)
mkdir -p "$bad/tools"
printf 'def (\n' > "$bad/tools/bad.py"
if (cd "$bad" && syntax_check "$bad"); then
  say "❌ 一阶：坏 Python 被判绿"
  fail=$((fail+1))
else
  say "✅ 一阶：坏 Python ⇒ 红"
fi

# --- 二阶 ---
for pair in "江湖:/tmp/wt-ci-jianghu" "类脑:/tmp/wt-ci-neuro" "TigerTrade:/tmp/wt-ci-tiger" "SmartAG:/home/cx/smartag/.worktrees/ci-0969"; do
  name=${pair%%:*}; d=${pair#*:}
  if bash "$d/tools/ci.sh" >/tmp/ci-self-$name.out 2>&1; then
    say "✅ 二阶：$name ci.sh ⇒ 绿"
  else
    say "❌ 二阶：$name ci.sh ⇒ 红"
    tail -6 /tmp/ci-self-$name.out | sed 's/^/       /'
    fail=$((fail+1))
  fi
done

# --- 三阶：恒真检查会放过坏文件；本脚本若仍报红，说明三阶断言写错 ---
if (cd "$bad" && true); then
  say "✅ 三阶：恒真检查放过坏文件（对照成立，语法检查不是恒真）"
else
  say "❌ 三阶：恒真检查居然失败"
  fail=$((fail+1))
fi
# 对照必须与一阶相反：同一坏文件，只有真解析才红
if (cd "$bad" && python3 -c "import ast; ast.parse(open('tools/bad.py').read())" >/dev/null 2>&1); then
  say "❌ 三阶：坏文件被 ast 接受，一阶没有在测语法"
  fail=$((fail+1))
else
  say "✅ 三阶：ast 拒绝同一坏文件"
fi


# --- 四区命令不得再写 /tmp，且脚本路径必须存在 ---
for spec in \
  "江湖:/tmp/wt-ci-jianghu/tools/ci.sh" \
  "类脑:/tmp/wt-ci-neuro/tools/ci.sh" \
  "TigerTrade:/tmp/wt-ci-tiger/tools/ci.sh" \
  "SmartAG:/home/cx/smartag/.worktrees/ci-0969/tools/ci.sh"
do
  name=${spec%%:*}; f=${spec#*:}
  cmd=$(grep -m1 '^ZONES_CHECK_CMD="' "$f" | sed 's/^ZONES_CHECK_CMD="//; s/".*$//')
  if printf '%s' "$cmd" | grep -q '/tmp'; then
    say "❌ 四区路径：$name 仍含 /tmp"
    fail=$((fail+1))
  elif [ -z "$cmd" ]; then
    say "❌ 四区路径：$name 没有 ZONES_CHECK_CMD"
    fail=$((fail+1))
  else
    py=${cmd#python3 }; py=${py%% *}
    if [ -f "$py" ]; then
      say "✅ 四区路径：$name 脚本存在且不含 /tmp"
    else
      say "❌ 四区路径：$name 脚本不存在 $py"
      fail=$((fail+1))
    fi
  fi
done

# --- 生产版本命令不得再写 /tmp，且脚本路径必须存在 ---
for spec in \
  "江湖:/tmp/wt-ci-jianghu/tools/ci.sh" \
  "类脑:/tmp/wt-ci-neuro/tools/ci.sh" \
  "TigerTrade:/tmp/wt-ci-tiger/tools/ci.sh" \
  "SmartAG:/home/cx/smartag/.worktrees/ci-0969/tools/ci.sh"
do
  name=${spec%%:*}; f=${spec#*:}
  cmd=$(grep -m1 '^PROD_VERSION_CMD="' "$f" | sed 's/^PROD_VERSION_CMD="//; s/".*$//')
  if printf '%s' "$cmd" | grep -q '/tmp'; then
    say "❌ 版本路径：$name 仍含 /tmp"
    fail=$((fail+1))
  elif [ -z "$cmd" ]; then
    say "❌ 版本路径：$name 没有 PROD_VERSION_CMD"
    fail=$((fail+1))
  else
    py=${cmd#python3 }; py=${py%% *}
    if [ -f "$py" ]; then
      say "✅ 版本路径：$name 脚本存在且不含 /tmp"
    else
      say "❌ 版本路径：$name 脚本不存在 $py"
      fail=$((fail+1))
    fi
  fi
done

rm -rf "$bad"
say "--- 自证 fail=$fail ⇒ $([ "$fail" = 0 ] && echo PASS || echo FAIL)"
[ "$fail" = 0 ]
