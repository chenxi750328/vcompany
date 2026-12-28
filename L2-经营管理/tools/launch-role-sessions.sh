#!/bin/bash
# 启动各席位 session（每个角色用对应 preset）
# 用法: bash tools/launch-role-sessions.sh [role]
# 不传参数 = 启动所有角色

DSH_HOME="$HOME/.dsh-02"
WORKDIR="/home/cx/dptest"
PORT=3081
TOKEN=$(cat "$DSH_HOME/url.txt" 2>/dev/null | grep -oE 'token=[^&]+' | cut -d= -f2)

declare -A ROLES=(
  ["chenfangxian"]="陈方弦|架构师|@vcompany/dsh-preset-vcompany-chenfangxian"
  ["chenfangjin"]="陈方锦|架构师|@vcompany/dsh-preset-vcompany-chenfangjin"
  ["chenfangsi"]="陈方思|系统工程师|@vcompany/dsh-preset-vcompany-chenfangsi"
  ["chenfangduan"]="陈方端|系统工程师|@vcompany/dsh-preset-vcompany-chenfangduan"
  ["chenzhengfei"]="陈正飞|开发|@vcompany/dsh-preset-vcompany-chenzhengfei"
  # 2026-11-20 总裁：陈方筑编制已删除 ⇒ 不再建会话（若需恢复，先由总裁裁定恢复编制）
  ["chenzhengqi"]="陈正齐|测试|@vcompany/dsh-preset-vcompany-chenzhengqi"
  ["chenfangse"]="陈方瑟|测试|@vcompany/dsh-preset-vcompany-chenfangse"
  ["chenxiaoqi"]="陈小七|CCB|@vcompany/dsh-preset-vcompany-chenxiaoqi"
  ["chenfangyuan"]="陈方源|需求|@vcompany/dsh-preset-vcompany-chenfangyuan"
)

if [ -n "$1" ]; then
  KEYS=("$1")
else
  KEYS=("${!ROLES[@]}")
fi

for key in "${KEYS[@]}"; do
  IFS='|' read -r name role preset <<< "${ROLES[$key]}"
  if [ -z "$name" ]; then
    echo "❌ 未知角色: $key"
    echo "可用: ${!ROLES[@]}"
    exit 1
  fi
  
  echo "=== 启动 ${name}（${role}）==="
  echo "  preset: ${preset}"
  echo "  命令: dsh --profile web --session ${name} --preset ${preset}"
  echo ""
done

echo "提示: 在 DSH Web GUI (http://127.0.0.1:${PORT}) 中，"
echo "      通过左侧边栏的 AGENT 列表选择对应席位即可启动会话。"
