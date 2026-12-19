#!/usr/bin/env bash
# _test-zones-release-drill.sh — zones-release-drill.sh 三阶自证
# 一阶：坏实例必须红（未知项目/脏 prod/主工作区/无发布内容/只读红线）
# 二阶：正常实例必须绿（scratch 仓真演练，prod 真实移动后回滚）
# 三阶：证据与终态断言（prod HEAD 复原、release ref 删除、证据字段齐全）
set -uo pipefail
cd "$(dirname "$0")/.."   # 集成 worktree 根
DRILL="tools/zones-release-drill.sh"
PASS=0; FAIL=0
ok()   { PASS=$((PASS+1)); echo "  ok: $1"; }
bad()  { FAIL=$((FAIL+1)); echo "  BAD: $1"; }
chk()  { if eval "$2"; then ok "$1"; else bad "$1"; fi; }

T="/tmp/zrd-test-$$"
rm -rf "$T"; mkdir -p "$T"
export GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@t GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@t

# ── fixture：主仓 + staging worktree + prod worktree ──────────────────────
git init -q "$T/repo"
git -C "$T/repo" commit -q --allow-empty -m c1
git -C "$T/repo" worktree add -q -b staging "$T/staging" 
echo marker > "$T/staging/marker.txt"
git -C "$T/staging" add -A; git -C "$T/staging" commit -q -m c2
git -C "$T/repo" worktree add -q --detach "$T/prod" HEAD
PROD_KNOWN="$(git -C "$T/prod" rev-parse HEAD)"
STAGING_SHA="$(git -C "$T/staging" rev-parse HEAD)"

cat > "$T/policy.json" <<EOF
{"zones":{"status":"test","projects":{"scratch":{
  "zones":{
    "staging":{"path":"$T/staging","state":"active"},
    "prod":{"path":"$T/prod","state":"active"}}}}}}
EOF
# 负控用 policy 变体
sed "s|$T/prod|$T/repo|" "$T/policy.json" > "$T/policy-main.json"          # prod=主工作区
sed "s|$T/prod|/home/cx/vcompany|" "$T/policy.json" > "$T/policy-ro.json"  # 只读红线
python3 - "$T/policy.json" "$T/policy-same.json" <<'EOF'
import json,sys
p=json.load(open(sys.argv[1]))
z=p["zones"]["projects"]["scratch"]["zones"]
z["prod"]["path"]=z["staging"]["path"]   # prod==staging ⇒ 无发布内容
json.dump(p,open(sys.argv[2],"w"))
EOF

echo "== 一阶：坏实例必须红 =="
bash "$DRILL" nosuch --policy "$T/policy.json" >/dev/null 2>&1; chk "未知项目 ⇒ 红" "[ $? -ne 0 ]"
bash "$DRILL" scratch --policy "$T/policy-main.json" >/dev/null 2>&1; chk "prod=主工作区 ⇒ 红" "[ $? -ne 0 ]"
bash "$DRILL" scratch --policy "$T/policy-ro.json" >/dev/null 2>&1; chk "prod 在 vcompany 只读红线 ⇒ 红" "[ $? -ne 0 ]"
bash "$DRILL" scratch --policy "$T/policy-same.json" >/dev/null 2>&1; chk "staging tip==prod HEAD ⇒ 红" "[ $? -ne 0 ]"
# 脏工作区：在 prod worktree 里制造未提交改动（未跟踪文件即触发 porcelain 非空）
echo "dirty" > "$T/prod/dirty.txt"
bash "$DRILL" scratch --policy "$T/policy.json" >/dev/null 2>&1; chk "prod 工作区不干净 ⇒ 红" "[ $? -ne 0 ]"
rm -f "$T/prod/dirty.txt"; git -C "$T/prod" checkout -q --detach "$PROD_KNOWN" 2>/dev/null || true

echo "== 二阶：正常实例必须绿 =="
EV="$T/evidence.txt"
bash "$DRILL" scratch --policy "$T/policy.json" --evidence "$EV" >"$T/run.log" 2>&1; RC=$?
chk "正常演练 rc=0" "[ $RC -eq 0 ]"
chk "证据文件已生成" "[ -f \"$EV\" ]"

echo "== 三阶：终态与证据断言 =="
chk "prod HEAD 复原到 known_good" "[ \"\$(git -C "$T/prod" rev-parse HEAD)\" = \"$PROD_KNOWN\" ]"
chk "release ref 已删除" "[ -z \"\$(git -C "$T/prod" show-ref refs/zones/scratch-release 2>/dev/null)\" ]"
chk "证据含 prod_worktree_moved=yes" "grep -q 'prod_worktree_moved=yes' \"$EV\""
chk "证据含 rollback_ok=yes" "grep -q 'rollback_ok=yes' \"$EV\""
chk "证据 staging_sha 正确" "grep -q \"staging_sha=$STAGING_SHA\" \"$EV\""
chk "证据 known_good 正确" "grep -q \"known_good=$PROD_KNOWN\" \"$EV\""

rm -rf "$T"
echo "结果: PASS=$PASS FAIL=$FAIL"
[ "$FAIL" -eq 0 ]
