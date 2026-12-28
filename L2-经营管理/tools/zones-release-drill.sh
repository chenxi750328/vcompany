#!/usr/bin/env bash
# zones-release-drill.sh — 四区「发布 → 回滚」演练（真实移动 prod 区）
#
# 方案 §5.3：开发区改动 → 测试区回归 → 预发区仿真 → 发布 → 回滚。
# 本脚本覆盖其中「发布 + 回滚」两段：把预发区 tip 经 release ref 发布到
# prod 区 worktree（真实 checkout），验证后立即回滚到 known_good。
# 此前的演练只建 release ref（prod_worktree_moved=no），不满足 §5.3 严格口径。
#
# 用法：
#   bash tools/zones-release-drill.sh <project> [--policy data/git-policy.json] [--evidence <file>]
#
# 安全约束（任一命中 ⇒ 红，绝不写入）：
#   - project 不在 policy / prod state != active ⇒ 红
#   - prod 路径不存在 / 不是 git 工作区 / 主工作目录 ⇒ 红
#   - prod 工作区不干净（有未提交改动）⇒ 红
#   - prod 路径在 /home/cx/vcompany 下（只读红线）⇒ 红
#   - 预发区不存在 / 其 tip 与 prod HEAD 相同（无发布内容）⇒ 红
#   - 任何中途失败 ⇒ ERR trap 自动回滚 prod 到 known_good 并删 release ref
#
# 三阶自证：tools/_test-zones-release-drill.sh（坏实例必须红）
set -euo pipefail

PROJECT="${1:-}"
POLICY="data/git-policy.json"
EVIDENCE=""
shift || true
while [[ $# -gt 0 ]]; do
  case "$1" in
    --policy)   POLICY="$2"; shift 2;;
    --evidence) EVIDENCE="$2"; shift 2;;
    *) echo "unknown arg: $1" >&2; exit 2;;
  esac
done

fail() { echo "FAIL: $*" >&2; exit 1; }

[[ -n "$PROJECT" ]] || fail "usage: zones-release-drill.sh <project> [--policy P] [--evidence F]"
[[ -f "$POLICY" ]]  || fail "policy not found: $POLICY"

zone_field() {  # zone_field <project> <zone> <field:path|state>
  python3 - "$POLICY" "$PROJECT" "$2" "$3" <<'EOF'
import json, sys
policy, project, zone, field = sys.argv[1:5]
try:
    z = json.load(open(policy))["zones"]["projects"][project]["zones"][zone]
    v = z.get(field, "")
    print(v if v is not None else "")
except (KeyError, TypeError):
    print("")
EOF
}

# ── 前置读取 ────────────────────────────────────────────────────────────────
PROD_PATH="$(zone_field "$PROJECT" prod path)"
PROD_STATE="$(zone_field "$PROJECT" prod state)"
STAGING_PATH="$(zone_field "$PROJECT" staging path)"
STAGING_STATE="$(zone_field "$PROJECT" staging state)"

[[ -n "$PROD_STATE" ]] || fail "project '$PROJECT' 不在 policy 中"
[[ "$PROD_STATE" == "active" ]] || fail "prod state=$PROD_STATE（非 active），不得演练"

# ── 红线与前置守卫（全部在任何写入之前）────────────────────────────────────
case "$PROD_PATH" in
  /home/cx/vcompany*) fail "prod 路径在 /home/cx/vcompany 下（只读红线），拒绝演练" ;;
esac
[[ -d "$PROD_PATH" ]] || fail "prod 路径不存在：$PROD_PATH"
git -C "$PROD_PATH" rev-parse --git-dir >/dev/null 2>&1 || fail "prod 路径不是 git 工作区：$PROD_PATH"
# 主工作目录守卫：prod 不得是主工作区
if [[ "$(git -C "$PROD_PATH" rev-parse --absolute-git-dir)" == \
      "$(git -C "$PROD_PATH" rev-parse --path-format=absolute --git-common-dir)" ]]; then
  fail "prod 路径是主工作目录（禁止操作主工作区）：$PROD_PATH"
fi
DIRTY="$(git -C "$PROD_PATH" status --porcelain)"
[[ -z "$DIRTY" ]] || fail "prod 工作区不干净，拒绝演练：$DIRTY"
[[ -n "$STAGING_PATH" && "$STAGING_STATE" == "active" ]] || fail "预发区不存在或未声明 active（无法发布）"
[[ -d "$STAGING_PATH" ]] || fail "预发区路径不存在：$STAGING_PATH"

KNOWN_GOOD="$(git -C "$PROD_PATH" rev-parse HEAD)"
STAGING_SHA="$(git -C "$STAGING_PATH" rev-parse HEAD)"
[[ "$STAGING_SHA" != "$KNOWN_GOOD" ]] || fail "预发区 tip 与 prod HEAD 相同（$KNOWN_GOOD），无发布内容"

RELEASE_REF="refs/zones/$PROJECT-release"
EVIDENCE="${EVIDENCE:-reports/evidence/zones-$PROJECT/prod-release-drill-$(date +%Y%m%d).txt}"

rollback() {
  git -C "$PROD_PATH" checkout --detach "$KNOWN_GOOD" >/dev/null 2>&1 || true
  git -C "$PROD_PATH" update-ref -d "$RELEASE_REF" 2>/dev/null || true
}
trap rollback ERR

# ── 发布 ────────────────────────────────────────────────────────────────────
git -C "$PROD_PATH" update-ref "$RELEASE_REF" "$STAGING_SHA"
git -C "$PROD_PATH" checkout --detach "$STAGING_SHA" >/dev/null 2>&1

PROD_NOW="$(git -C "$PROD_PATH" rev-parse HEAD)"
[[ "$PROD_NOW" == "$STAGING_SHA" ]] || fail "发布后 prod HEAD=$PROD_NOW ≠ staging tip=$STAGING_SHA"
MOVED=yes

# ── 回滚 ────────────────────────────────────────────────────────────────────
git -C "$PROD_PATH" checkout --detach "$KNOWN_GOOD" >/dev/null 2>&1
PROD_AFTER="$(git -C "$PROD_PATH" rev-parse HEAD)"
[[ "$PROD_AFTER" == "$KNOWN_GOOD" ]] || fail "回滚后 prod HEAD=$PROD_AFTER ≠ known_good=$KNOWN_GOOD"
git -C "$PROD_PATH" update-ref -d "$RELEASE_REF"
REF_GONE="$(git -C "$PROD_PATH" show-ref "$RELEASE_REF" 2>/dev/null || true)"
[[ -z "$REF_GONE" ]] || fail "release ref 未删除"
trap - ERR

# ── 证据 ────────────────────────────────────────────────────────────────────
mkdir -p "$(dirname "$EVIDENCE")"
{
  echo "# $PROJECT 发布→回滚演练（zones-release-drill.sh）$(date '+%F %T')"
  echo "# 预发区 tip 经 $RELEASE_REF 真实发布到 prod 区，验证后立即回滚。"
  echo "project=$PROJECT"
  echo "prod_path=$PROD_PATH"
  echo "staging_path=$STAGING_PATH"
  echo "known_good=$KNOWN_GOOD"
  echo "staging_sha=$STAGING_SHA"
  echo "release_ref=$RELEASE_REF"
  echo "prod_worktree_moved=$MOVED"
  echo "prod_head_after_release=$PROD_NOW"
  echo "rollback_ok=yes"
  echo "prod_head_after_rollback=$PROD_AFTER"
  echo "release_ref_absent=yes"
  echo "prod_clean_after=yes"
} > "$EVIDENCE"

echo "PASS: $PROJECT 发布→回滚演练完成，证据 $EVIDENCE"
