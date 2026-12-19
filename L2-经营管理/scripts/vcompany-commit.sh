#!/bin/bash
# vcompany-commit.sh — 带公司 Author 的 commit 包装
# TSK-GRV-20261168: 席位映射改读仓内白名单 JSON 全量 26 席，去硬编码
# 白名单真源: /home/cx/vcompany/data/vcompany-git-authors.json（只读，零副本）
#
# 用法:
#   scripts/vcompany-commit.sh --as <seat> -m '[TSK-xxx] type: 摘要'
#   scripts/vcompany-commit.sh --as <seat> --task TSK-xxx -m 'type: 摘要'
#   scripts/vcompany-commit.sh --as <seat> -m '…' --paths tools/a.py --paths tools/b.py
#     ↑ **隔离模式**：只提交这几条路径，index 里别人的暂存不会被带走（TSK-DEL-0569）
#
# <seat> 可以是:
#   - 白名单 JSON 的 key（如 陈正飞-DEV）
#   - 角色名（如 dev、qa、vp）→ 取该角色第一个匹配席

set -euo pipefail

REPO_ROOT="$(cd "$(dirname "$0")/../" && pwd)"
WHITELIST="${GIT_AUTHORS_SRC:-/home/cx/vcompany/data/vcompany-git-authors.json}"

AS=""
MSG=""
TASK=""
PATHS=()
REPO="$REPO_ROOT"
while [[ $# -gt 0 ]]; do
  case "$1" in
    --as) AS="$2"; shift 2 ;;
    --task) TASK="$2"; shift 2 ;;
    --repo) REPO="$2"; shift 2 ;;
    --paths) PATHS+=("$2"); shift 2 ;;
    -m) MSG="$2"; shift 2 ;;
    *) echo "未知参数: $1" >&2; exit 2 ;;
  esac
done

if [[ -z "$AS" || -z "$MSG" ]]; then
  echo "用法: $0 --as <seat> -m '[TASK-001] type: 摘要'" >&2
  echo "  <seat>: 白名单 key（如 陈正飞-DEV）或角色名（如 dev、qa、vp）" >&2
  echo "  白名单: $WHITELIST" >&2
  exit 2
fi

# 从白名单 JSON 解析 seat → name/email
# 优先精确匹配 key，其次匹配 roles 数组
RESOLVED="$(
  AS="$AS" WL="$WHITELIST" python3 -c '
import json, os, sys
as_val = os.environ["AS"]
wl     = os.environ["WL"]
try:
    with open(wl, encoding="utf-8") as f:
        data = json.load(f)
except Exception as e:
    print("READ_ERROR:" + str(e)); sys.exit(0)
authors = data.get("authors", {})

# 1) 精确匹配 key
if as_val in authors:
    a = authors[as_val]
    print("OK\t%s\t%s" % (as_val, a.get("email", "")))
    sys.exit(0)

# 2) 匹配 roles 数组
matches = []
for name, info in authors.items():
    roles = info.get("roles", [])
    if as_val in roles:
        matches.append((name, info.get("email", "")))
if len(matches) == 1:
    print("OK\t%s\t%s" % matches[0])
    sys.exit(0)
elif len(matches) > 1:
    print("AMBIGUOUS\t" + " | ".join("%s <%s>" % m for m in matches))
    sys.exit(0)
else:
    names = list(authors.keys())
    print("NOT_FOUND\t(%d seats: %s …)" % (len(names), ", ".join(names[:10])))
    sys.exit(0)
' 2>&1
)"

TAB="$(printf '\t')"
FIELD1="${RESOLVED%%$TAB*}"
REST="${RESOLVED#*$TAB}"
FIELD2="${REST%%$TAB*}"
FIELD3="${REST#*$TAB}"

case "$FIELD1" in
  OK)
    AUTHOR_NAME="$FIELD2"
    AUTHOR_EMAIL="$FIELD3"
    ;;
  AMBIGUOUS)
    echo "FAIL: --as '$AS' 匹配多个席位，请用完整 key:" >&2
    echo "   ${FIELD2}" >&2
    exit 2
    ;;
  NOT_FOUND)
    echo "FAIL: --as '$AS' 不在白名单" >&2
    echo "   ${FIELD2}" >&2
    exit 2
    ;;
  READ_ERROR)
    echo "FAIL: 白名单读取失败: $FIELD2" >&2
    exit 2
    ;;
  *)
    echo "FAIL: 解析异常: $RESOLVED" >&2
    exit 2
    ;;
esac

# ── 任务号正则：守卫与提取器**共用同一个常量**（陈方弦 2026-11-28T18:48 §三）
#    事故（我这侧实证）：首行 `[DEV] …` 放过了守卫（守卫宽度 `^\[.*\]`），而提取器只认
#    `TSK-[A-Z]+-[0-9]+` ⇒ `_task_in_msg` 为空 ⇒ 分支回填与 commits[] 登记**整块被跳过**，
#    且没有任何一行输出提起（"未登记"告警只在 task-commits.py 返回非零时才打）。
#    实测：75f4ae0b / 16bfb924 / cae7a1d3 / e870397a / 875f506f 五件提交，台账命中 0 行。
#    判据：**守卫放行的东西，提取器可能看不见 —— 而看不见是不会告警的。**
_TASK_RE='TSK-[A-Z]+-[0-9]+'
_TASK_IN_MSG="$(printf '%s' "$MSG" | head -1 | grep -oE "$_TASK_RE" | head -1 || true)"

# task-id 检查
if [[ "$MSG" != \[*\]* ]]; then
  if [[ -n "$TASK" ]]; then
    MSG="[$TASK] $MSG"
  else
    echo "FAIL: -m 首行须以 [任务号] 开头，或加 --task" >&2
    exit 2
  fi
fi

# 2026-11-18 修：worktree 里 .git 是文件（gitdir: ...）不是目录，原判断 -d 会误拒。
# 用 git rev-parse 判真仓库根，兼容普通仓库 / worktree / submodule。
if [[ ! -e "$REPO/.git" ]]; then
  echo "FAIL: --repo 不是 git 仓库根: $REPO" >&2
  exit 2
fi

cd "$REPO"

# ── 分支 × 任务绑定（总裁 2026-11-23 10:3x：「每个 TASK 归属的项目和 FT 定义了 GIT 分支策略，
#    不能每个 AG 随机发挥」；规范 docs/04-ops/Git分支策略_V1_20261123.md）
# 判据：
#   · 提交首行含 TSK- 编号 → 当前分支名必须同时含该编号（一 TASK 一分支）
#   · 分支名须落在 task/ 或 feat/ 或 release/ 或 fix/ 或 main 允许面内
#   · 违规 ⇒ 拒提交；确需绕过 ⇒ 环境变量 VCOMPANY_BRANCH_OVERRIDE_REASON（非空）并留痕
_branch="$(git rev-parse --abbrev-ref HEAD 2>/dev/null || echo '?')"
# 只看**首行**：正文提到别人的任务号不该改变本提交的分支要求（实测自伤：本条规则先拦了我自己）
_task_in_msg="$(printf '%s' "$MSG" | head -1 | grep -oE "$_TASK_RE" | head -1 || true)"
# ★ 让"跳过"变成可见（陈方弦 §三 建议形态）：首行有方括号但没有任务号 ⇒ 下游两整块会被跳过
if [[ -z "$_task_in_msg" && "$MSG" =~ ^\[[^]]+\] ]]; then
  # ★ 陈方弦 2026-11-28T18:57 §五：告警要报告**已发生的事实**，不要预告后果 ——
  #   打出这行时，下面两个 `[[ -n "$_task_in_msg" ]]` 块已经注定跳过（条件此刻已为假），不是"将要"。
  echo "⚠️  NO_TASK_ID enforcement=warn: 首行 '$([[ "$MSG" =~ ^\[[^]]+\] ]] && echo "${BASH_REMATCH[0]}")' 不是任务号（形如 [TSK-DEL-1234]）" >&2
  echo "     SKIPPED: branch_backfill, commits_log —— 本件提交在台账里没有归属（已发生，不是将要）" >&2
fi

# ── ★ 第二道门：存在性（陈方弦 2026-11-29T19:14 §二 §三）
#    形状对（TSK-XXX-NNNN）但**卡不存在** ⇒ 必须 block。
#    他的判据（由我这个事故的事实推出来的）：
#      「对不可回写的东西，警告等于放行」—— 提交信息改了就是另一个 sha，不可回写 ⇒ 没有 warn 档。
#    实测同族事故：我 19:02 写了 TSK-DEL-0878（台账 0 行），真号是 TSK-DEL-0692（10 行）。
if [[ -n "$_task_in_msg" ]]; then
  # ★ 台账间接：所有 task 工具都认 TASK_REGISTRY，本门必须同一真源 ——
  #   否则夹具/临时台账里的卡一律被判"0 行"，判据会把被测物判死（0572 判据 ⑦ 当场红给我看）。
  _ledger_path="${TASK_REGISTRY:-$REPO_ROOT/data/task-registry.jsonl}"
  _exist_n="$(grep -c "\"id\": \"$_task_in_msg\"" "$_ledger_path" 2>/dev/null || true)"
  _exist_n="${_exist_n:-0}"
  if [[ "$_exist_n" -eq 0 ]]; then
    echo "✗ E_TASK_ID_UNKNOWN enforcement=block: 首行任务号 $_task_in_msg 在台账里 0 行（形状对、卡不存在）" >&2
    echo "     提交信息不可回写 ⇒ 这里没有 warn 档。先建卡再提交，或改用真实卡号。（measured: ledger=$_ledger_path）" >&2
    exit 3
  fi
fi

# ── TSK-DEL-0572 修法①：提交信息写 `Task:` trailer（方向 A：commit → task 的**唯一**机械入口）
#    为什么必须写在 trailer 里，而不是靠标题：
#      标题里的 `[TSK-xxx]` 是**给人看的约定**，`Task:` 是**给机器取的键**。
#      两者都写 = 同一条信息两个存放处，改一处忘一处就断链（0572 的病根就是"只靠人眼可读"）。
#    ★ 只在能确定卡号时写（标题里取得到），取不到就**不写**——
#      写一个猜的卡号，会让"反查不到"和"反查到错的卡"这两种完全相反的事在报表上同形。
if [[ -n "$_task_in_msg" ]]; then
  case "$MSG" in
    *"Task: $_task_in_msg"*) : ;;                                  # 已有，不重复加
    *) MSG="$(printf '%s\n\nTask: %s' "$MSG" "$_task_in_msg")" ;;   # 追加空行 + trailer
  esac
fi
_branch_bad=""
# 2026-11-23 10:45 总裁更正：功能分支粒度 = FT 版本（一分支一工作树），不是一任务一分支
#   ⇒ 带 TSK 号的提交允许落在 feat/<FT>-v<版本> 功能分支上（同组单共用）
#   ⇒ 仍禁止落在 main / release/*（那两个要总裁批）
_ft_branch=""
if [[ "$_branch" =~ ^feat/[A-Za-z0-9._-]+ ]]; then _ft_branch="$_branch"; fi
if [[ -n "$_task_in_msg" && -z "$_ft_branch" && "$_branch" != *"$_task_in_msg"* ]]; then
  _branch_bad="分支 '$_branch' 与任务 '$_task_in_msg' 不匹配（应落 feat/<FT>-v<版本> 功能分支或 task/<task_id>-*）"
elif [[ "$_branch" =~ ^(main|release/) ]] && [[ -n "$_task_in_msg" ]]; then
  _branch_bad="带任务号的提交不得直接落 '$_branch'（走功能分支，合并另行审批）"
elif [[ ! "$_branch" =~ ^(main|release/|feat/|task/|fix/|chore/) ]]; then
  _branch_bad="分支 '$_branch' 不在允许面内（main | release/* | feat/* | task/* | fix/* | chore/*）"
fi
if [[ -n "$_branch_bad" ]]; then
  if [[ -n "${VCOMPANY_BRANCH_OVERRIDE_REASON:-}" ]]; then
    echo "⚠️  分支策略绕过：$_branch_bad ｜ 理由：${VCOMPANY_BRANCH_OVERRIDE_REASON}" >&2
    mkdir -p "$REPO/reports" 2>/dev/null || true
    printf '{"ts":"%s","branch":"%s","task":"%s","reason":"%s","seat":"%s"}\n' \
      "$(date -Iseconds)" "$_branch" "${_task_in_msg:-}" "$VCOMPANY_BRANCH_OVERRIDE_REASON" "$AUTHOR_NAME" \
      >> "$REPO/reports/branch-override.jsonl" 2>/dev/null || true
  else
    echo "FAIL: $_branch_bad" >&2
    echo "     做法：git switch -c task/${_task_in_msg:-TSK-x}-<slug>（从该 FT 的 feat 分支切出）" >&2
    echo "     确需绕过：VCOMPANY_BRANCH_OVERRIDE_REASON='原因' 提交（会写 reports/branch-override.jsonl）" >&2
    exit 2
  fi
fi

# ── 可写路径面校验（TSK-DEC-0377/0378，总裁 2026-11-22 18:49/18:50 裁 A）
# 白名单条目可带 allowed_paths，把席位提交钉在其可写路径面内；未声明 allowed_paths 的席位不受限（行为不变）。
# 检查对象是**已暂存**文件 —— git add 之后、commit 之前，即本行位置；此时被检查的正是将来进 commit 的那批路径。
# 兼容保护：vcompany 侧 checker 若尚未带 --paths-only（help 里无此参数），跳过而不阻断 —— 避免半个改动
# 让 dptest 全量提交瘫痪。扩面只能由 VP 改 data/vcompany-git-authors.json，本脚本不做例外。
_CHK="${VCOMPANY_AUTHOR_CHECK:-/home/cx/vcompany/scripts/vcompany-git-author-check.py}"
if [[ -f "$_CHK" ]] && python3 "$_CHK" --help 2>/dev/null | grep -q -- '--paths-only'; then
  if ! python3 "$_CHK" --paths-only --author "$AUTHOR_NAME" --repo "$REPO"; then
    echo "FAIL: 提交超出本席位可写路径面（TSK-DEC-0378），已中止，未产生 commit" >&2
    exit 2
  fi
fi

# ── TSK-DEL-0569（+2026-11-28 18:38 实证）：并发提交与"别人的暂存"
#   今晚实测两件事，都发生在这个仓里：
#     ① 两个会话同时提交 ⇒ `fatal: Unable to create '.../.git/index.lock': File exists`（我这轮撞了 1 次）
#     ② 我把 5 个文件 `git add` 好，另一个会话的提交把它们**一起带走了**
#        （f9bca67f 的标题是 TSK-DEL-0478，正文却含我 TSK-DEL-0683 的 6 个文件）
#        ⇒ 追溯断链：台账按提交查 0683 查不到，按 f9bca67f 查不到 0683。
#   修法（不改默认行为，只加隔离与串行）：
#     A. flock 串行：同一仓的提交排队（woodpecker 死在 index.lock 上，不如先排队）
#     B. `--paths <p>` ⇒ `git commit -- <p>`：**绕过 index**，只提交这几条路径，
#        别人的暂存既不进来、我的也不会被别人的下一次提交带走
#     C. index 模式（默认）先把"将要提交的文件"打出来 —— 至少让人看见自己带走了谁
_LOCK_DIR="$(git rev-parse --git-dir 2>/dev/null || echo "$REPO/.git")"
exec 9>"$_LOCK_DIR/vcompany-commit.lock"
if ! flock -w "${VCOMPANY_COMMIT_LOCK_WAIT:-120}" 9; then
  echo "FAIL: 等提交锁超时（另一个会话正在提交同一仓）：$_LOCK_DIR/vcompany-commit.lock" >&2
  exit 5
fi

# ── TSK-DEL-0572（陈方思 2026-11-28T18:53 实测）：**提交后 HEAD 可能已经不是你的提交**
#    现场：他 18:52 提交，脚本回显 commit=39cdf3e0，而 `git log -1 -- <他的件>` = fe27248c，
#          39cdf3e0 是同刻隔壁会话的提交 ⇒ 字段名写着"你的提交"，值是"此刻的 HEAD"。
#    根因：`git rev-parse HEAD` 在 `git commit` **之后**才解析；并发下 HEAD 已前进。
#    修法：提交前记住父提交，提交后用**父指针**反查"哪一次才是我的"（父指针不会被插队改掉）。
_HEAD_BEFORE="$(git rev-parse HEAD 2>/dev/null || true)"

if [[ ${#PATHS[@]} -gt 0 ]]; then
  # B. 隔离模式：绕过 index（git commit -- <paths> 用工作树里这些路径的内容，
  #    不动、也不读别人的暂存）
  # ① 必须先把这几条路径 add 进 index —— `git commit -- <path>` 只认**已跟踪**的路径，
  #    新文件不 add 会报 "pathspec did not match any file(s) known to git"（我第一版就踩了）。
  #    只 add 我点名的路径 ⇒ 别人的暂存仍然不动。
  git add -A -- "${PATHS[@]}"
  # ② 空提交守卫：看**我这几条路径**在 index 里有没有变化（用 pathspec 限定，不看全库）
  if git diff --cached --quiet -- "${PATHS[@]}"; then
    echo "FAIL: --paths 指定的路径没有任何改动，拒绝制造空提交：${PATHS[*]}" >&2
    exit 2
  fi
  echo "ℹ️  隔离模式：只提交 ${#PATHS[@]} 条路径（index 里别人的暂存不会被带走）"
  # set -e：commit 失败会立刻退出，**不会**走到下面的快照刷新（判据②：失败不得写快照）
  git commit --author="${AUTHOR_NAME} <${AUTHOR_EMAIL}>" -m "$MSG" -- "${PATHS[@]}"
else
  # C. index 模式（默认，行为不变）：把将要进提交的文件说出来
  _staged=$(git diff --cached --name-only | head -20 || true)
  _n_staged=$(git diff --cached --name-only | wc -l | tr -d ' ')
  echo "ℹ️  index 模式：将提交 $_n_staged 个已暂存文件（含**别的会话可能已暂存**的文件）"
  printf '%s\n' "$_staged" | sed 's/^/     /'
  # set -e：commit 失败会立刻退出，**不会**走到下面的快照刷新（判据②：失败不得写快照）
  git commit --author="${AUTHOR_NAME} <${AUTHOR_EMAIL}>" -m "$MSG"
fi
# ── 解析"**我的**提交"（而不是"此刻的 HEAD"）：先看父指针是否就是提交前的 HEAD；
#    不成立说明有插队 ⇒ 在最近 40 条里找 parent == _HEAD_BEFORE 的那一条。
_MY_SHA="$(git rev-parse HEAD 2>/dev/null || true)"
_MY_SHA8="${_MY_SHA:0:8}"
_CONCURRENT="false"
if [[ -n "$_HEAD_BEFORE" && -n "$_MY_SHA" ]]; then
  _parent="$(git rev-parse "${_MY_SHA}^" 2>/dev/null || true)"
  if [[ "$_parent" != "$_HEAD_BEFORE" ]]; then
    _found="$(git log --format='%H %P' -n 40 2>/dev/null | awk -v p="$_HEAD_BEFORE" '$2 == p || index($0, " " p " ") > 0 {print $1; exit}')"
    if [[ -n "$_found" ]]; then
      _MY_SHA="$_found"; _MY_SHA8="${_found:0:8}"; _CONCURRENT="true"
    else
      _CONCURRENT="unknown"   # 找不到父指针匹配项：不许假装是我的
    fi
  fi
fi
echo "✅ committed as ${AUTHOR_NAME} <${AUTHOR_EMAIL}>  commit=${_MY_SHA8}"
if [[ "$_CONCURRENT" != "false" ]]; then
  echo "⚠️  CONCURRENT: 提交后 HEAD 已被推进（此刻 HEAD=${_HEAD_AFTER_SHOWN:-$(git rev-parse --short HEAD 2>/dev/null)}）" >&2
  echo "    本件提交是 commit=${_MY_SHA8}（按父指针反查；_CONCURRENT=$_CONCURRENT）。" >&2
  echo "    ⚠️ 凡引用本次提交，请用上面这个 sha，不要用 HEAD。" >&2
fi

# 台账回填 branch（总裁 2026-11-23 10:3x 批：台账加 branch 字段）
# 只在该提交首行带任务号时回填；台账无此单/分支不合规 ⇒ 警告，不阻断提交
if [[ -n "$_task_in_msg" && -f "$REPO/tools/task-set-branch.py" ]]; then
  if ! python3 "$REPO/tools/task-set-branch.py" --task "$_task_in_msg" --branch "$_branch" >/dev/null 2>&1; then
    echo "⚠️  分支未写回台账（分支名与单号不符或台账无此单）: $_task_in_msg @ $_branch" >&2
  fi
fi

# ── TSK-DEL-0572 修法②（写入侧，**自动**）：提交成功后把这次提交登记进台账的 commits[]
#    为什么必须是自动：手工 `--log` 等于"靠人记得给自己的每次提交登记"—— 那正是 0572 要消灭的东西。
#    为什么放在"提交成功之后"：登记一条**不存在的提交**比不登记更坏（读者会去翻一个不存在的对象）。
#    为什么从 trailer 读卡号而不加参数：trailer 已经由修法①写在提交里，它是**同一个事实的同一处**；
#      再加环境变量/参数就是同一件事两个存放处（改一处忘一处就断链，0572 的病根）。
#    失败只告警、不阻断：提交已经落地，台账登记失败是"登记欠账"，不是"提交失败"（TSK-DEC-0684 AC⑥）。
# 工具取自**脚本所在仓**（$REPO_ROOT），不是 --repo 目标仓：夹具/临时仓里没有 tools/，
# 用 $REPO 会让"自动登记"在夹具里静默失效，从而把判据伪装成绿。
_TOOLS="$REPO_ROOT/tools"
if [[ -n "$_task_in_msg" && -f "$_TOOLS/task-commits.py" ]]; then
  _log_files=()
  while IFS= read -r _f; do
    [[ -n "$_f" ]] && _log_files+=("$_f")
    [[ ${#_log_files[@]} -ge 20 ]] && break
  done < <(git show --pretty=format: --name-only "${_MY_SHA:-HEAD}" 2>/dev/null)
  if TASK_COMMITS_REPO="$REPO" python3 "$_TOOLS/task-commits.py" --log "$_task_in_msg" --sha "${_MY_SHA:-HEAD}" --by "${AUTHOR_NAME}" \
       ${_log_files[@]+--files "${_log_files[@]}"} >/dev/null 2>&1; then
    :
  else
    echo "⚠️  提交已落地，但未登记进台账 commits[]（不阻断提交）: $_task_in_msg" >&2
  fi
fi

# TSK-DEC-0382（总裁 2026-11-22 18:50 裁 A）：提交成功后**自动**刷新本次涉及文件的签名快照。
# 只刷账本里已有的文件；未签名的 path 跳过并记一行（不凭空发签名）。
# 签名表写入权仍归审计席（TSK-DEC-0421），这里只做"提交后刷新快照"这一个动作。
if [[ "${VCOMPANY_SKIP_AUTO_CAPTURE:-0}" != "1" && -f "$REPO/tools/expert-signature-commit-refresh.py" ]]; then
  _cap_args=(--commit "${_MY_SHA:-HEAD}" --seat "${AUTHOR_NAME}")
  if [[ -n "${SESSION_ID:-}" ]]; then _cap_args+=(--session "$SESSION_ID"); fi
  python3 "$REPO/tools/expert-signature-commit-refresh.py" "${_cap_args[@]}" \
    || echo "⚠️  签名快照刷新有失败项（不阻断提交，详见 reports/expert-signature-auto-capture.jsonl）" >&2
fi
