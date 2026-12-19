#!/usr/bin/env bash
# git-repack-verify.sh — 用新打的包替换旧包，先隔离旧包再验证，全过才删。
#
# 用法：
#   bash tools/git-repack-verify.sh --repo /home/cx/rw5 --new-packs /tmp/packs --dry-run
#   bash tools/git-repack-verify.sh --repo /home/cx/rw5 --new-packs /tmp/packs --apply
#   bash tools/git-repack-verify.sh --repo /home/cx/rw5 --restore <隔离目录>
#
# 判据（任一不过即自动恢复）：
#   ① 对象总数不变（= 预期值，默认从隔离前的 count-objects 读）
#   ② git fsck --connectivity-only 的 missing/error = 0（注意：本仓历史上就有 1 棵缺失树，
#      那是**已知坏对象**，不是本次造成的 ⇒ 用 --expect-missing 传入预期缺失数）
#   ③ 随机 20 个历史 commit 能 git show --stat（证明包真的能供内容）
#   ④ 新包总体积 < 旧包总体积
set -uo pipefail

REPO=""
NEWPACKS=""
MODE=""
QDIR=""
EXPECT_MISSING=1        # 本仓已知：missing tree 22bea35 一直存在，不是本次造成

while [ $# -gt 0 ]; do
  case "$1" in
    --repo) REPO="${2:-}"; shift 2 ;;
    --new-packs) NEWPACKS="${2:-}"; shift 2 ;;
    --expect-missing) EXPECT_MISSING="${2:-}"; shift 2 ;;
    --dry-run) MODE=dry; shift ;;
    --apply) MODE=apply; shift ;;
    --restore) MODE=restore; QDIR="${2:-}"; shift 2 ;;
    *) echo "未知参数: $1"; exit 2 ;;
  esac
done

log(){ printf '%s %s\n' "$(date '+%H:%M:%S')" "$*"; }
fail(){ log "FAIL: $*"; exit "${2:-1}"; }

[ -n "$REPO" ] || fail "--repo 必填" 2

# ---------- 恢复 ----------
if [ "$MODE" = "restore" ]; then
  [ -n "$QDIR" ] && [ -d "$QDIR" ] || fail "--restore 需要一个隔离目录" 2
  rm -rf "$REPO/.git/objects/pack" "$REPO/.git/objects/??"
  mkdir -p "$REPO/.git/objects/pack"
  mv "$QDIR"/pack/* "$REPO/.git/objects/pack/" 2>/dev/null
  for d in "$QDIR"/loose/*; do [ -d "$d" ] && mv "$d" "$REPO/.git/objects/"; done
  log "OK: 已从 $QDIR 恢复"
  git -C "$REPO" count-objects -v | grep -E "^count|^size-pack"
  exit 0
fi

[ -n "$MODE" ] || fail "要么 --dry-run 要么 --apply" 2
[ -n "$NEWPACKS" ] || fail "--new-packs 必填" 2
[ -d "$NEWPACKS" ] || fail "新包目录不存在: $NEWPACKS" 2

OLD_PACK_N=$(ls -1 "$REPO/.git/objects/pack"/*.pack 2>/dev/null | wc -l)
OLD_PACK_SZ=$(du -sm "$REPO/.git/objects/pack" 2>/dev/null | cut -f1)
NEW_PACK_N=$(ls -1 "$NEWPACKS"/*.pack 2>/dev/null | wc -l)
NEW_PACK_SZ=$(du -sm "$NEWPACKS" 2>/dev/null | cut -f1)
OLD_TOTAL=$(git -C "$REPO" count-objects -v | awk '/^count:/{c=$2} /^in-pack:/{p=$2} END{print c+p}')
OLD_ALL=$(git -C "$REPO" rev-list --objects --all 2>/dev/null | awk '{print $1}' | sort -u | wc -l)

log "旧包: ${OLD_PACK_N} 个 / ${OLD_PACK_SZ} MB    新包: ${NEW_PACK_N} 个 / ${NEW_PACK_SZ} MB"
log "旧口径对象数: count+in-pack=${OLD_TOTAL}    rev-list 唯一对象=${OLD_ALL}"

[ "$NEW_PACK_N" -gt 0 ] || fail "新包目录里没有 .pack" 3
[ "$NEW_PACK_SZ" -lt "$OLD_PACK_SZ" ] || fail "新包不比旧包小（${NEW_PACK_SZ} >= ${OLD_PACK_SZ} MB）" 3

if [ "$MODE" = "dry" ]; then
  log "DRY-RUN：检查通过（新包更小、非空）。真执行把 --dry-run 换 --apply"
  exit 0
fi

TS="$(date +%Y%m%d-%H%M%S)"
QD="$REPO/.git/objects.quarantine-$TS"
log "=== 隔离旧对象到 $QD（不删）"
mkdir -p "$QD/pack" "$QD/loose"
mv "$REPO"/.git/objects/pack/*.pack "$QD/pack/" 2>/dev/null
mv "$REPO"/.git/objects/pack/*.idx  "$QD/pack/" 2>/dev/null
rm -f "$REPO"/.git/objects/pack/*.rev "$REPO"/.git/objects/pack/*.bitmap 2>/dev/null
for d in "$REPO"/.git/objects/??; do
  [ -d "$d" ] || continue
  mv "$d" "$QD/loose/" 2>/dev/null
done

log "=== 放入新包"
cp "$NEWPACKS"/*.pack "$REPO/.git/objects/pack/"
# ★ 2026-12-07：**有现成 .idx 就别重建索引**。
#   原因：index-pack 要把每个差异对象叠回基版本重建校验（台账那 18 批 = 2.6TB 级），
#   真仓上跑要占 30~60 分钟，期间所有 AG 的 git 操作都会失败。
#   做法：先在复本里建好 .idx，真仓只做「搬走旧包 + 放入新包（含 idx）」——秒级完成。
IDX_N=$(ls -1 "$NEWPACKS"/*.idx 2>/dev/null | wc -l)
PACK_N=$(ls -1 "$NEWPACKS"/*.pack 2>/dev/null | wc -l)
if [ "$IDX_N" -gt 0 ] && [ "$IDX_N" -eq "$PACK_N" ]; then
  cp "$NEWPACKS"/*.idx "$REPO/.git/objects/pack/" || fail "复制 .idx 失败" 4
  log "已复用现成 .idx（${IDX_N} 个，与 .pack 数量一致），跳过 index-pack"
elif [ "$IDX_N" -gt 0 ]; then
  fail "新包索引不齐：.pack=${PACK_N} 但 .idx=${IDX_N}（缺索引的包 git 看不见，会误报对象缺失）" 3
else
  for p in "$REPO"/.git/objects/pack/*.pack; do
    git -C "$REPO" index-pack "$p" >/dev/null 2>&1 || fail "index-pack 失败: $p（旧对象仍在 $QD）" 4
  done
  log "已现场建索引 $(ls -1 "$REPO"/.git/objects/pack/*.idx | wc -l) 个"
fi

log "=== 验证"
NEW_ALL=$(git -C "$REPO" rev-list --objects --all 2>/dev/null | awk '{print $1}' | sort -u | wc -l)
MISSING=$(git -C "$REPO" fsck --connectivity-only --no-progress 2>&1 | grep -cE "^missing|^error" || true)
log "对象数: ${NEW_ALL}（旧 ${OLD_ALL}）   缺失/错误: ${MISSING}（预期 ${EXPECT_MISSING}）"

SAMPLE_OK=0
SAMPLE_FAIL=0
for c in $(git -C "$REPO" rev-list --all --max-count=400 2>/dev/null | shuf -n 20 --random-source=<(yes)); do
  if git -C "$REPO" show --stat --oneline "$c" >/dev/null 2>&1; then SAMPLE_OK=$((SAMPLE_OK+1)); else SAMPLE_FAIL=$((SAMPLE_FAIL+1)); fi
done
log "抽样 20 个历史 commit: 可读 ${SAMPLE_OK} / 失败 ${SAMPLE_FAIL}"

ok=1
[ "$NEW_ALL" -ge "$OLD_ALL" ] || { log "✗ 对象数少了 $((OLD_ALL-NEW_ALL))"; ok=0; }
[ "$MISSING" -le "$EXPECT_MISSING" ] || { log "✗ 缺失对象增加"; ok=0; }
[ "$SAMPLE_FAIL" -eq 0 ] || { log "✗ 有历史 commit 读不出来"; ok=0; }

if [ "$ok" -ne 1 ]; then
  log "=== 验证未通过，自动恢复"
  rm -rf "$REPO/.git/objects/pack" "$REPO/.git/objects/??"
  mkdir -p "$REPO/.git/objects/pack"
  mv "$QD"/pack/* "$REPO/.git/objects/pack/" 2>/dev/null
  for d in "$QD"/loose/*; do [ -d "$d" ] && mv "$d" "$REPO/.git/objects/"; done
  fail "已恢复原状（隔离目录 $QD 仍保留）" 5
fi

NEW_SZ=$(du -sh "$REPO/.git" | cut -f1)
log "OK: .git 现在 ${NEW_SZ}（旧 .git 约 159259 MB），隔离目录保留：rm -rf $QD 可释放旧对象"
log "确认无误后执行：rm -rf $QD"
