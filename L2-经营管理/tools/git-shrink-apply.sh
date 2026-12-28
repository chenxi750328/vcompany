#!/usr/bin/env bash
# git-shrink-apply.sh — 把 /home/cx/dptest 的 .git 换成"缩身后的仓"，老仓整份留档。
#
# 背景（2026-12-07）：dptest 仓 156 GB，其中 99.9% 是 data/ 台账被存了 4422 个版本；
#   历史上还有一个对象丢失（missing tree 22bea35 = 旧 reports/review 树），
#   导致 gc / bundle / filter-repo / repack 全部 fatal 失败 —— 既压不小，也备份不了。
#   已用 tar|zstd 做字节级归档（147 GB，绕开 git 对象逻辑）。
#   缩身后的仓 /home/cx/rw3 由 filter-repo 重写（剔 data/ reports/ tmp/ backups/ netdfx/ .worktrees/）：
#   3430 提交 / 31 分支 / 2 标签 / fsck 零问题 / .git 30 MB。
#
# 三种处置（总裁裁定用 mode 参数区分）：
#   mode=3  （推荐）老仓整份留档：mv .git → /home/cx/dptest-archive.git，再把新仓 .git 换进来
#   mode=2  缩身：老仓只留 tar 归档（147 GB 已存在），换完后删掉老 .git，磁盘腾 156 GB
#   mode=1  不动：脚本直接退出（什么都不做）
#
# 用法：
#   bash tools/git-shrink-apply.sh --dry-run --mode 3      # 只体检，不动手
#   bash tools/git-shrink-apply.sh --apply  --mode 3       # 真执行
#   bash tools/git-shrink-apply.sh --rollback <ts>         # 回滚到 .git.old-<ts>
#
# 退出码：0 成功 / 2 参数错 / 3 前置检查不过 / 4 切换失败（已自动回滚）/ 5 切换后验证失败（已自动回滚）
set -uo pipefail

REPO="/home/cx/dptest"
NEWREPO="/home/cx/rw3"
ARCHIVE="/home/cx/dptest-archive.git"
TS="$(date +%Y%m%d-%H%M%S)"

DRY=0
APPLY=0
MODE=""
ROLLBACK=""

while [ $# -gt 0 ]; do
  case "$1" in
    --dry-run) DRY=1; shift ;;
    --apply)   APPLY=1; shift ;;
    --mode)    MODE="${2:-}"; shift 2 ;;
    --rollback) ROLLBACK="${2:-}"; shift 2 ;;
    *) echo "未知参数: $1"; exit 2 ;;
  esac
done

log(){ printf '%s %s\n' "$(date '+%H:%M:%S')" "$*"; }
fail(){ log "FAIL: $*"; exit "${2:-1}"; }

# ---------- 回滚 ----------
if [ -n "$ROLLBACK" ]; then
  OLD="$REPO/.git.old-$ROLLBACK"
  [ -d "$OLD" ] || fail "找不到 $OLD" 3
  [ -d "$REPO/.git" ] && mv "$REPO/.git" "$REPO/.git.shrunk-$TS"
  mv "$OLD" "$REPO/.git" || fail "回滚 mv 失败" 4
  log "OK: 已回滚到 $ROLLBACK（新仓 .git 暂存在 .git.shrunk-$TS）"
  git -C "$REPO" log --oneline -1
  exit 0
fi

[ -n "$MODE" ] || fail "缺 --mode（1 不动 / 2 缩身 / 3 老仓留档）" 2
case "$MODE" in 1|2|3) ;; *) fail "mode 只能是 1/2/3" 2 ;; esac

if [ "$MODE" = "1" ]; then log "mode=1：按裁定不动。退出。"; exit 0; fi

# ---------- 前置检查（不通过一律不切） ----------
log "=== 前置检查"

[ -d "$REPO/.git" ] || fail "主仓 .git 不存在" 3
[ -d "$NEWREPO/.git" ] || fail "新仓 $NEWREPO/.git 不存在（先跑 filter-repo 那一步）" 3

CUR_SIZE="$(du -sm "$REPO/.git" | cut -f1)"
NEW_SIZE="$(du -sm "$NEWREPO/.git" | cut -f1)"
log "现仓 .git=${CUR_SIZE} MB   新仓 .git=${NEW_SIZE} MB"

[ "$NEW_SIZE" -lt "$CUR_SIZE" ] || fail "新仓不比现仓小（${NEW_SIZE} >= ${CUR_SIZE}）" 3

# 新仓必须在"该有的东西在、坏的东西不在"上自洽
git -C "$NEWREPO" rev-parse --verify -q HEAD >/dev/null || fail "新仓无 HEAD" 3
NCOUNT="$(git -C "$NEWREPO" rev-list --all --count)"
NCONF="$(git -C "$NEWREPO" rev-parse --verify -q HEAD:.gitignore >/dev/null && echo ok || echo no)"
NFSCK="$(git -C "$NEWREPO" fsck --connectivity-only --no-progress 2>&1 | grep -cE '^missing|^error' || true)"
log "新仓提交=${NCOUNT}  fsck问题=${NFSCK}  .gitignore=${NCONF}"
[ "$NFSCK" -eq 0 ] || fail "新仓 fsck 有 ${NFSCK} 个问题，拒绝切换" 3

# 现仓不应有正在进行的 git 写操作（避免换目录时掐断别人）
if pgrep -f "git (commit|rebase|merge|gc|repack)" >/dev/null 2>&1; then
  fail "检测到进行中的 git 写操作，稍后再试（避免掐断其他会话的提交）" 3
fi

# 归档存在性（mode 2 会删老 .git，必须先确认有字节级归档）
ARCHIVE_TAR="$(ls -1 /mnt/d/backup-dptest/dptest-dotgit-*.tar.zst 2>/dev/null | tail -1)"
if [ -n "$ARCHIVE_TAR" ]; then
  log "字节级归档在: $ARCHIVE_TAR（$(du -h "$ARCHIVE_TAR" | cut -f1)）"
else
  log "⚠ 没找到字节级归档"
  [ "$MODE" = "2" ] && fail "mode=2 会删除老 .git ⇒ 必须先有字节级归档" 3
fi

if [ "$DRY" = "1" ] && [ "$APPLY" = "0" ]; then
  log "=== DRY-RUN：以上检查全过；真执行请把 --dry-run 换成 --apply"
  log "计划：mv $REPO/.git → $REPO/.git.old-$TS"
  if [ "$MODE" = "3" ]; then log "      mv $REPO/.git.old-$TS → $ARCHIVE（老仓整份留档，仍可 git log 查任意老编号）"; fi
  if [ "$MODE" = "2" ]; then log "      rm -rf $REPO/.git.old-$TS（删老仓，腾 ${CUR_SIZE} MB）"; fi
  log "      mv $NEWREPO/.git → $REPO/.git"
  log "      验证：git log -1 / git status / fsck；任一失败自动回滚"
  exit 0
fi

[ "$APPLY" = "1" ] || fail "要么 --dry-run 要么 --apply" 2

# ---------- 执行 ----------
log "=== 切换（model=$MODE）"
mv "$REPO/.git" "$REPO/.git.old-$TS" || fail "mv 现仓 .git 失败" 4

if [ "$MODE" = "3" ]; then
  if [ -e "$ARCHIVE" ]; then
    mv "$ARCHIVE" "$ARCHIVE.bak-$TS" 2>/dev/null || true
  fi
  mv "$REPO/.git.old-$TS" "$ARCHIVE" || fail "老仓移到 $ARCHIVE 失败" 4
  log "老仓已留档: $ARCHIVE"
fi

mv "$NEWREPO/.git" "$REPO/.git" || {
  log "新仓换入失败，正在回滚"
  [ "$MODE" = "3" ] && mv "$ARCHIVE" "$REPO/.git.old-$TS" 2>/dev/null
  mv "$REPO/.git.old-$TS" "$REPO/.git" 2>/dev/null
  fail "mv 新仓 .git 失败（已回滚）" 4
}

# ---------- 切换后验证 ----------
log "=== 验证"
ok=1
VCOUNT="$(git -C "$REPO" rev-list --all --count 2>/dev/null || echo 0)"
log "提交数: $VCOUNT"
[ "$VCOUNT" -gt 0 ] || ok=0

VFSCK="$(git -C "$REPO" fsck --connectivity-only --no-progress 2>&1 | grep -cE '^missing|^error' || true)"
log "fsck 问题数: $VFSCK"
[ "$VFSCK" -eq 0 ] || ok=0

NDIRTY="$(git -C "$REPO" status --porcelain 2>/dev/null | wc -l)"
log "工作树变更条目: $NDIRTY（含未跟踪/忽略策略内的产物，非 0 正常）"

git -C "$REPO" log --oneline -1 || ok=0

if [ "$ok" -ne 1 ]; then
  log "验证失败，正在回滚"
  [ "$MODE" = "3" ] && mv "$ARCHIVE" "$REPO/.git.old-$TS" 2>/dev/null
  rm -rf "$REPO/.git"; mv "$REPO/.git.old-$TS" "$REPO/.git"
  fail "切换后验证失败（已回滚）" 5
fi

if [ "$MODE" = "2" ]; then
  log "删除老仓 .git.old-$TS（$(du -sh "$REPO/.git.old-$TS" 2>/dev/null | cut -f1)）"
  rm -rf "$REPO/.git.old-$TS"
fi

log "OK: 切换完成。回滚命令: bash $0 --rollback $TS"
du -sh "$REPO/.git" | cut -f1
exit 0
