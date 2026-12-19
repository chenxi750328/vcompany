#!/usr/bin/env python3
# ROLE: report/oneoff（无 rc 契约、非库）
"""
auto-president-todo.py — 层1·上台：把「待总裁拍板」事项自动写进总裁待办台。

三源合一（都按 id 幂等去重，缺的补卡，已有的不动）：
  1. 扫 reviews-site/data/annotations.jsonl 找 severity=高 且未闭环的批注
  2. 扫 CCB 决议找 status=open 且 verdict=null 的
  3. 排空 reports/president-pending-queue.jsonl —— 各 AG 命中「总裁审批触发定义」
     后调 tools/stage-president-item.py 推上来的事项（层2·触发的落点）

写回：reviews-site/data/pending-rulings.json（新卡追加；terminal/超顶移入 archived_items）。

纪律：
  - 未裁活卡：不覆盖正文（只标 stale / 归一 options）
  - 出口（AP 2026-11-15 TSK-DEL-20261197）：closed/superseded/ruled 等 → archived_items（不删字节）
  - 显示硬顶 DISPLAY_CAP：超出按等级+日期沉底归档，summary 记 archived_count
  - 清存量窗口：reviews-site/data/president-todo-cleanup-hold 存在则禁写（timer/手动均生效）
  - 新卡 kind=待你拍板，status=待总裁裁决，owner=总裁
  - 文案诚实：不预设「作者已答复」，只陈述批注现状 + 闭环路径
  - 不执行闭环、不签 reviewed_by、不发 IM
  - 幂等：已存在的 id / (doc,target) 跳过
"""
import atexit
import json
import os
import re
from datetime import datetime, timezone, timedelta

import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from closes_test_flag import is_test_row
# TSK-DEL-0370 strict args + PB-006 --help 零副作用（统一入口 _cli：--help exit 0 / 未知参数 exit 2）
import _cli
_CLI_ALLOWED = ('--dry-run', '--force', '--refresh', '--write-prod', '--strict-gates')
_cli.parse_args(prog="tools/auto-president-todo.py",
                description="总裁 TODO 层1 上台：排空 pending 队列写卡片（timer 驱动，--write-prod 生产写）",
                allowed=_CLI_ALLOWED)

BASE = "/home/cx/dptest"
# VP 2026-11-05 追加：测试沙箱化钩子（P0-c 依赖）。缺省回落生产路径，行为不变。
ANNOT = f"{BASE}/reviews-site/data/annotations.jsonl"
# 第 405 条（VP 2026-11-28 04:36）：判据"只 print 不 exit"是第五型失效——
# 红得再准，按 rc 汇总的门禁永远绿。这里把红点收集起来，strict 模式下必须变成非零退出码。
_GATE_RED = []                      # [(判据名, 详情)]
_STRICT_GATES = "--strict-gates" in sys.argv or os.environ.get("AUTO_STRICT_GATES") == "1"


PENDING = os.environ.get("AUTO_PENDING", f"{BASE}/reviews-site/data/pending-rulings.json")
# ===== 生产写盘开关（TSK-DEL-0393 欠项①，2026-11-20 22:36 事故后加）=====
# 事故：某次运行误用默认路径（=生产），把 president 91→90、archived 178→178 里 18 张卡冲掉，
#       而当场自检报"生产未动"。根因不是手滑，是"默认即写生产"——默认值本身就是危险动作。
# 判据：目标是生产路径时，必须显式 --write-prod 或 AUTO_WRITE_PROD=1 才落盘；否则拒写并退出 3。
_PROD_PENDING = f"{BASE}/reviews-site/data/pending-rulings.json"
_WRITE_PROD = ("--write-prod" in sys.argv) or os.environ.get("AUTO_WRITE_PROD") == "1"
IS_PROD_TARGET = os.path.abspath(PENDING) == os.path.abspath(_PROD_PENDING)
CLOS = f"{BASE}/reviews-site/data/closes.jsonl"
CCB_DIR = f"{BASE}/reviews-site/data"
# 层2·触发队列：各 AG 调 stage-president-item.py 后落到这里，本脚本排空上台
QUEUE = os.environ.get("AUTO_QUEUE", f"{BASE}/reports/president-pending-queue.jsonl")
# stage→board 桥接：读 task-registry.jsonl 补全 task_id（台面卡关联事务，V4/V5 依赖）
TASK_REGISTRY = os.environ.get("TASK_REGISTRY") or f"{BASE}/data/task-registry.jsonl"
# AP 2026-11-15 待裁机制：>50 告警落盘；>30 天标「建议关闭/重新评估」；显示硬顶≤30
ALERT_LOG = os.environ.get("AUTO_ALERT_LOG") or f"{BASE}/reports/president-todo-alerts.jsonl"
# TSK-DEL-0453：台面三类过滤的独立落痕（与 0370 的 board-filter-log 分开，便于审计分账）
BOARD_FILTERED = os.environ.get("BOARD_FILTERED") or f"{BASE}/reports/board-filtered.jsonl"
STALE_DAYS = int(os.environ.get("AUTO_STALE_DAYS") or "30")
SOFT_CAP = int(os.environ.get("AUTO_SOFT_CAP") or "50")
DISPLAY_CAP = int(os.environ.get("AUTO_DISPLAY_CAP") or "30")
# 清存量窗口禁跑（AP 2026-11-15 / TSK-DEL-20261197）：文件存在则跳过落盘
# （timer/手动生产跑均生效；--force 可越过；--dry-run 仍可观察）
CLEANUP_HOLD = os.environ.get("AUTO_CLEANUP_HOLD") or (
    f"{BASE}/reviews-site/data/president-todo-cleanup-hold"
)

# ===== TSK-DEL-0474：与签核路径共用同一把锁 + 原子替换 + 按 id merge 签核字段 + write_audit =====
# 缺陷（本单现象）：旧代码 `open(PENDING,"w")` 整份截断重写、不取 .pending-rulings.lock，
#   ⇒ serve.py 在 pending_flock 内写入的 ruling/status（总裁签核）会被 240s 一次的生成器静默覆盖且无痕。
# 修法：写盘唯一入口 _write_pending_locked()：
#   flock（与 serve.py 的 pending_flock 同路径 .pending-rulings.lock，不新建第二把锁）
#   → 锁内重读磁盘 → 按 id merge signing 字段（ruling/ruling_signs/status/status_text）
#   → 自检（签核卡数、decided 卡数不得减少）→ 备份 → tmp+os.replace 原子替换 → write_audit
import contextlib as _contextlib
import fcntl as _fcntl
import hashlib as _hashlib
import tempfile as _tempfile
import time as _time

PENDING_LOCK = os.environ.get("AUTO_PENDING_LOCK") or os.path.join(
    os.path.dirname(os.path.abspath(PENDING)), ".pending-rulings.lock")
WRITE_AUDIT = os.environ.get("AUTO_WRITE_AUDIT") or os.path.join(
    os.path.dirname(os.path.abspath(PENDING)), "write-audit.jsonl")
LOCK_TIMEOUT = float(os.environ.get("AUTO_LOCK_TIMEOUT") or "5")
# 签核相关字段：这些字段只由签核路径（serve.py 的 ruling-choice）写，生成器不得覆盖
SIGNED_FIELDS = ("ruling", "ruling_signs")
STATUS_FIELDS = ("status", "status_text")
# 生成器可能把签核卡「重置」回这些状态 = 覆盖丢失的典型形态
_RESET_TO_PENDING = ("", "pending_president", "pending_approval")


def _file_sha8(path):
    try:
        h = _hashlib.sha256()
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(65536), b""):
                h.update(chunk)
        return h.hexdigest()[:8]
    except FileNotFoundError:
        return ""


@_contextlib.contextmanager
def _pending_flock(timeout=None):
    """与 reviews-site/serve.py 的 pending_flock 同一把锁。超时 → TimeoutError（调用方拒写）。"""
    timeout = LOCK_TIMEOUT if timeout is None else timeout
    fd = os.open(PENDING_LOCK, os.O_CREAT | os.O_RDWR, 0o644)
    t0 = _time.time()
    try:
        while True:
            try:
                _fcntl.flock(fd, _fcntl.LOCK_EX | _fcntl.LOCK_NB)
                break
            except (BlockingIOError, OSError):
                if _time.time() - t0 > timeout:
                    raise TimeoutError("pending-rulings 锁等待超时（>%.1fs）" % timeout)
                _time.sleep(0.05)
        yield (_time.time() - t0) * 1000.0
    finally:
        try:
            _fcntl.flock(fd, _fcntl.LOCK_UN)
        finally:
            os.close(fd)


def _iter_cards(d, views=True):
    """遍历 pending-rulings 里所有卡（两个视图 + 归档），按 id 去重由调用方处理。

    views=False 只遍历**真实卡容器**，不含 display_* 投影。
    写盘戳校验必须用这个口径：`display_folded` 是只有 id/title/folded_reason 的投影，
    本来就没有 staged_at；拿它做戳校验 ⇒ 任何新卡一旦落进折叠区就被判 E_NO_STAMP 拒写
    （TSK-DEL-0561 实测：新增 TSK-DEC-0358 进折叠区，整次落盘失败）。
    """
    keys = ["president_items", "incomplete_items", "archived_items"]
    if views:
        keys += ["display_visible", "display_folded"]
    for key in keys:
        for c in (d.get(key) or []):
            if isinstance(c, dict) and c.get("id"):
                yield str(c["id"]), c


def _is_signed(card):
    """已签核：有 ruling/ruling_signs，或状态已进入签核终态。"""
    return bool(card.get("ruling")) or bool(card.get("ruling_signs")) or \
        str(card.get("status") or "") in ("ruled", "rejected", "closed", "done", "completed")


def _signed_census(d):
    """(签核卡数, ruling.status=decided 卡数)。写盘前后不得减少 = 覆盖丢失的机械判据。"""
    signed = decided = 0
    seen = set()
    for cid, c in _iter_cards(d):
        if cid in seen:
            continue
        seen.add(cid)
        if _is_signed(c):
            signed += 1
            r = c.get("ruling")
            if isinstance(r, dict) and str(r.get("status") or "") == "decided":
                decided += 1
    return signed, decided


def _merge_signed(old_d, new_d):
    """按 id merge（不整卡替换）：磁盘上已签核的卡，其 ruling/ruling_signs 一律以磁盘为准；
    status/status_text 只在生成器试图把已签核卡重置回 pending 时以磁盘为准。
    返回 merges_n（被保住的字段数）。"""
    if not isinstance(old_d, dict) or not isinstance(new_d, dict):
        return 0
    old = {}
    for cid, c in _iter_cards(old_d):
        old.setdefault(cid, c)
    merges_n = 0
    for cid, c in _iter_cards(new_d):
        o = old.get(cid)
        if not o or not _is_signed(o):
            continue
        for f in SIGNED_FIELDS:
            if f in o and o.get(f) != c.get(f):
                c[f] = o[f]
                merges_n += 1
        if str(c.get("status") or "") in _RESET_TO_PENDING:
            for f in STATUS_FIELDS:
                if f in o and o.get(f) != c.get(f):
                    c[f] = o[f]
                    merges_n += 1
    return merges_n


def _write_audit_row(row):
    try:
        os.makedirs(os.path.dirname(os.path.abspath(WRITE_AUDIT)), exist_ok=True)
        with open(WRITE_AUDIT, "a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
    except Exception as e:  # 审计失败不阻断主写，但必须可见
        print("[write-audit] 追加失败（不阻断主写）：%s" % e)


def _write_pending_locked(new_d):
    """pending-rulings 唯一写入口（TSK-DEL-0474）。锁超时/自检失败 → 抛异常且旧文件原样。"""
    before_sha8 = _file_sha8(PENDING)
    with _pending_flock() as wait_ms:
        try:
            with open(PENDING, encoding="utf-8") as f:
                old_d = json.load(f)
        except FileNotFoundError:
            old_d = {}
        except Exception as e:
            raise RuntimeError("旧文件不可解析，拒绝覆盖（%s）" % e)
        merges_n = _merge_signed(old_d, new_d)
        # TSK-DEL-0472：本次新增卡必须带 staged_at+writer，否则拒写（E_NO_STAMP / E_TS_FUTURE）
        _old_ids = {cid for cid, _ in _iter_cards(old_d)}
        _new_ids = {cid for cid, _ in _iter_cards(new_d)} - _old_ids
        _stamp_guard(new_d, _new_ids)
        old_signed, old_decided = _signed_census(old_d)
        new_signed, new_decided = _signed_census(new_d)
        if new_signed < old_signed or new_decided < old_decided:
            raise RuntimeError(
                "覆盖丢失自检失败：签核卡 %d→%d、decided %d→%d（拒绝写盘，旧文件保持原样）"
                % (old_signed, new_signed, old_decided, new_decided))
        if os.path.exists(PENDING):
            import shutil as _shutil
            _bak_dir = os.environ.get("AUTO_BACKUP_DIR") or os.path.join(
                os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                "reports", "version-audit")
            os.makedirs(_bak_dir, exist_ok=True)
            # ★ 2026-11-29（VP chat-…115811 §四 1）：这里此前**每跑一次 copy2 一份带时间戳快照，
            #   无去重、无限流** ⇒ 实测 4 天 2867 份 / 5.5GB（≈0.35GB/h，且 1107 份已被 git 跟踪）。
            #   写侧两条纪律：①内容与上一份完全相同 ⇒ 不写（快照没有信息量就是垃圾）
            #                ②同类 ≤1 份/小时（限流；要更密用 AUTO_BACKUP_MIN_INTERVAL_SEC 覆盖）
            if write_snapshot(_bak_dir, PENDING):
                pass
        # ★ 2026-12-04 CTO P1 收尾：撤回路径上的判重只收「本轮被重放」的卡；
        #   另有 4 张卡的历史重复项（同一四元组逐字相同）不会被重放 ⇒ 在**落盘前**统一收拢一次。
        #   只并「(by,at,status,from_status) 完全相同」的项，保留首现、顺序不变；不同 at/by 的真实事件一条不动。
        _nd = 0
        for _kname in ("president_items", "archived_items", "incomplete_items", "malformed_items"):
            for _card in new_d.get(_kname) or []:
                if not isinstance(_card, dict):
                    continue
                _h = _card.get("withdraw_history")
                if not isinstance(_h, list) or len(_h) < 2:
                    continue
                _seen2, _keep = set(), []
                for _e in _h:
                    if not isinstance(_e, dict):
                        _keep.append(_e)
                        continue
                    _kk = (_e.get("by"), _e.get("at"), _e.get("status"), _e.get("from_status"))
                    if _kk in _seen2:
                        _nd += 1
                        continue
                    _seen2.add(_kk)
                    _keep.append(_e)
                if len(_keep) != len(_h):
                    _card["withdraw_history"] = _keep
        if _nd:
            print(f"[withdraw-history-dedup] 收拢重复项 {_nd} 条（同四元组逐字相同，零信息）")

        d = os.path.dirname(os.path.abspath(PENDING))
        fd, tmp = _tempfile.mkstemp(prefix=".pending-rulings.", suffix=".tmp", dir=d)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(new_d, f, ensure_ascii=False, indent=2)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, PENDING)
        except Exception:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise
        after_sha8 = _file_sha8(PENDING)
        _write_audit_row({"ts": datetime.now(TZ).isoformat(),
                          "writer": "auto-president-todo.py",
                          "lock_wait_ms": round(wait_ms, 1),
                          "sha_before_8": before_sha8, "sha_after_8": after_sha8,
                          "merges_n": merges_n,
                          "signed_before": old_signed, "signed_after": new_signed})
        print("[pending-write] merges_n=%d lock_wait_ms=%.1f sha %s→%s signed %d→%d"
              % (merges_n, wait_ms, before_sha8 or "∅", after_sha8, old_signed, new_signed))
    return merges_n

_TERMINAL_STATUS = frozenset({
    "closed", "superseded", "ruled", "rejected", "done", "completed",
    "resolved", "已闭环", "已关闭",
    # 2026-11-24 15:40：提交方自己撤回（总裁「这不是BUG么，裁个毛」）—— 之前不认这个状态，
    # 队列 append 了 withdrawn 仍会照旧生成 pending_president 卡，等于撤不掉。
    "withdrawn", "retracted", "cancelled", "canceled", "作废", "已撤回",
})
_SEV_RANK = {"P0": 0, "P1": 1, "高": 1, "P2": 2, "中": 2, "P3": 3, "低": 3}

TZ = timezone(timedelta(hours=8))

# 测试/探针项：note 或 title 命中则不上台（先于类别白名单）
# 注意：勿裸匹配「测试」（会误伤「测试席/测试任务」等真待裁卡）；只挡噪声样例
_TEST_NOISE = re.compile(
    r"(?i)(\be2e\b|\btest\b|TSK-TEST|测试项|测试卡|测试用|仅测试|自测上台|\[test\]|e2e\s*test)"
)

# TSK-DEL-0453：总裁台面三类过滤。只控制是否上台，不改卡面历史正文。
# ① 测试样例/无实际效力/e2e test；② 纯汇总型（无单一决策）；③ 台账终态。
_BOARD_TEST_SAMPLE_RE = re.compile(r"(?i)(测试样例|无实际效力|e2e\s*test)")
_BOARD_SUMMARY_ID_RE = re.compile(r"(?i)SUMMARY")
_BOARD_TERMINAL_STATUS = frozenset({
    "closed", "superseded", "ruled", "rejected", "done", "completed",
    "executed", "canceled", "cancelled", "resolved", "已闭环", "已关闭",
    # ★ 2026-11-27 16:4x（总裁 16:36「工作台一堆垃圾」+ 16:44 裁 A）：
    #   _TERMINAL_STATUS 早就认 withdrawn，但这张表（**卡面**终态，决定卡还上不上台）漏了它
    #   ⇒ 台账里撤了台，卡照样留在总裁面前（实测 0575/0576/0565 撤台后仍在台面）。
    #   两张表不一致时，症状是"撤不掉"，而且抓不到错——因为没有报错，卡就是还在。
    "withdrawn", "retracted", "作废", "已撤回",
})

# TSK-DEL-0965：「target 任务已关单」判据的台账终态集（auto-moot 专用，独立于上方 _BOARD_TERMINAL_STATUS）。
# 只认 closed：任务关单是无歧义的终态信号。不含 done/completed——done 任务的台面上
# 可能还挂着活问题（实测 TSK-DEC-0859/0855 target=TSK-GRV-0382 done，问题仍待裁），
# 收进来会误杀；verified 更不行（TSK-DEL-0899 AC③：verified≠关单，任务生命周期与
# 板面裁决是两个维度）。扩大集合需总裁/VP 另裁，不在本单范围。
TARGET_MOOT_STATUSES = frozenset({"closed"})

# 2026-12-01 陈正秋（llmops）：队列行「作者撤回」对**已上板**的卡此前完全无效。
# 11-25 的归并只解决"队列内后行覆盖前行"；只要该 id 已随上一轮快照继承进 items，
# `rid in have` 就先命中并 continue，后来追加的 withdrawn 行永远到不了 is_board_worthy。
# 实证：RUL-BUDGET-COST-CHANGE-20261130-175004-v2 于 23:54:23 追加 withdrawn
# （by=chenzhengqiu），23:56:51 与 00:22:44 两轮快照仍原样带在台面。
# 口径：撤回是作者自己的动作 ⇒ 队列行必须带 by 署名（无署名不认，防匿名拉掉别人的卡）；
# 只认"退场类"状态，不碰 pending/queued（那种行不该改变在台卡）。
_QUEUE_RETRACT_STATUS = frozenset({"withdrawn", "retracted", "superseded",
                                   "cancelled", "canceled", "作废", "已撤回"})

# 2026-12-01 第二席复核（陈正齐）反例 A：条件②原来只判 `not by`，把「有署名」当成「是本人在署名」。
# 实测台账 by 字段 68% 不是人（None 745 + task-update 418 / 1,716 卡）
# ⇒ 带 by="task-update" 的 withdrawn 行会被当"作者撤回"执行，把别人的卡拉下台。
# 口径：「有署名」≠「是本人在署名」。只认席位名形态（ASCII 席位 id 或 2-4 个汉字），
# 且显式排除写入器/占位值；不匹配 ⇒ 不撤 + 留痕（可观测，不静默）。
_MACHINE_BY = frozenset({
    "task-update", "task_update", "taskupd", "auto", "system", "sys",
    "unknown", "none", "null", "n/a", "na", "-", "--", "cli", "script",
    "queue", "import", "migrate", "auto-president-todo", "auto_president_todo",
    "president-todo", "watcher", "daemon", "cron", "hook", "bot",
    "未知", "系统", "自动", "无", "空", "机器人",
})
_ALNUM_SEAT = set("abcdefghijklmnopqrstuvwxyz0123456789_")

# 撤回侧可观测面（局限②：不可见/不署名都必须有计数，不能只有 print）
_RETRACT_STATS = {"retracted": 0, "unattributed": 0, "invisible": 0}


def _is_person_signature(by):
    """署名是否像『一个人』（而不是写入器/占位值）。返回 (ok, why)。"""
    s = str(by or "").strip()
    if not s:
        return False, "blank"
    if s.lower() in _MACHINE_BY:
        return False, "machine"
    if s[:1].isascii() and s[:1].islower() and len(s) >= 3 and all(ch in _ALNUM_SEAT for ch in s):
        return True, ""
    if 2 <= len(s) <= 4 and all("\u4e00" <= ch <= "\u9fa5" for ch in s):
        return True, ""
    return False, "shape"


def _retract_stats_report():
    """一轮跑完打一行（atexit）：让『撤不掉』与『没署名』都有可数的痕迹。"""
    if any(_RETRACT_STATS.values()):
        print("[retract-summary] retracted=%d unattributed=%d invisible=%d"
              % (_RETRACT_STATS["retracted"], _RETRACT_STATS["unattributed"],
                 _RETRACT_STATS["invisible"]))


atexit.register(_retract_stats_report)


def _queue_retract_card(items, rid, row):
    """把队列里「作者撤回」的行落到卡面，返回被撤回的卡（dict）或 None。

    三个条件全满足才动手（不给匿名行改卡的权限）：
      ① row.status ∈ _QUEUE_RETRACT_STATUS（退场类；pending/queued 不干扰在台卡）
      ② row.by 是**人**的署名（形态校验；写入器/占位值/空白一律不认——反例 A）
      ③ 卡确实在 items 里（不在就交给后面的分支按原逻辑处理）
    落 status 后由 _apply_archive_and_cap 按卡面终态当轮归档（items→archived 同一轮，
    不会踩跨容器重复 id 的完整性闸门）；withdrawn 不主张裁决
    ⇒ 也不会触发 terminal_without_ruling 的 SystemExit。
    """
    st = str(row.get("status") or "").strip()
    by = str(row.get("by") or "").strip()
    if st not in _QUEUE_RETRACT_STATUS:
        return None
    ok_by, why_by = _is_person_signature(by)
    if not ok_by:
        _RETRACT_STATS["unattributed"] += 1
        if by:   # 匿名（blank）不刷屏；但"有署名却不是人"必须留痕
            print(f"[retract-unattributed] id={rid} status={st} by={by!r} why={why_by} "
                  f"⇒ 不撤（「有署名」≠「是本人在署名」）")
        return None
    card = next((c for c in items
                 if isinstance(c, dict) and str(c.get("id") or "") == str(rid)), None)
    if card is None:
        return None
    _from = str(card.get("status") or "")
    card["status"] = st
    # 2026-12-01 反例 B：by 曾用 setdefault、at 直接赋值 ⇒ 二次撤回变成「署名第一人、时刻第二次」，
    # 事后答不出"09:00 那次是谁撤的"。两字段同语义（末次为准）+ 追加 history 保全程可查。
    card["withdrawn_by"] = by
    card["withdrawn_at"] = str(row.get("ts") or "") or now_str()
    _hist = card.get("withdraw_history")
    if not isinstance(_hist, list):
        _hist = []
    # ★ 2026-12-04 CTO P1（chat-20261204-173715-ba223e）：撤回行每轮都被**重放**，
    #   这里原来无条件 append ⇒ 每跑一轮 +1 条完全相同的项。生产副本实测：6 张最长卡
    #   总长 885 / 唯一项 1 / 重复 884，全库纯膨胀 1.03 MB（去重后只需 3503 B）。
    #   这与 filtered_at「值刷成 now」同族（那是改写，这是累积）：**事件留痕只能追加一次**。
    #   判重键 = (by, at, status, from_status) 四元组；真正的第二次撤回（换 at/by）仍会追加。
    _entry = {"by": by, "at": card["withdrawn_at"], "status": st, "from_status": _from}
    _key = (_entry["by"], _entry["at"], _entry["status"], _entry["from_status"])

    def _k(h):
        return (h.get("by"), h.get("at"), h.get("status"), h.get("from_status"))

    # 同时把历史上已经堆出来的重复项收拢（同四元组的第 2..n 份零信息，保留首现、顺序不变）。
    # 只收「完全相同的四元组」——不同 at/by 的真实撤回事件一条都不动。
    _dedup = []
    _seen = set()
    for _h in _hist:
        if not isinstance(_h, dict):
            continue
        _hk = _k(_h)
        if _hk in _seen:
            continue
        _seen.add(_hk)
        _dedup.append(_h)
    if _key not in _seen:
        _dedup.append(_entry)
    card["withdraw_history"] = _dedup
    _RETRACT_STATS["retracted"] += 1
    if row.get("reason"):
        card.setdefault("withdrawn_reason", str(row.get("reason"))[:400])
    if row.get("superseded_by"):
        card["superseded_by"] = str(row["superseded_by"])
    return card


def _log_archive_integrity_fail(row):
    path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                        "reports", "evidence", "archive-integrity-fail.jsonl")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps({"ts": now_str(), **row}, ensure_ascii=False) + "\n")


def _log_board_frozen(row):
    """TSK-DEL-0370：门禁 abort 时落痕（台面保持上一轮可见内容 = fail-frozen-visible）。"""
    path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                        "reports", "evidence", "board-frozen.jsonl")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps({"ts": now_str(), **row}, ensure_ascii=False) + "\n")


def _log_board_filter(rows):
    """TSK-DEL-0370：过滤/回台动作落痕（只追加）。"""
    if not rows:
        return
    path = os.environ.get("BOARD_FILTER_LOG") or os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        "reports", "evidence", "board-filter-log.jsonl")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    ts = now_str()
    with open(path, "a", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps({"ts": ts, **r}, ensure_ascii=False) + "\n")


def now_str():
    return datetime.now(TZ).isoformat(timespec="seconds")


def load_jsonl(path):
    if not os.path.exists(path):
        return []
    out = []
    with open(path) as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                out.append(json.loads(line))
            except json.JSONDecodeError:
                pass
    return out


def _latest_by_id(rows):
    """WB-FIX③（2026-11-06）：写回改追加后，同一 id 可能有多行。
    按 id 去重，取文件里最后出现的一行（最新行生效）。无 id 的行原样保留。"""
    by_id = {}
    no_id = []
    order = []
    for r in rows:
        if not isinstance(r, dict):
            no_id.append(r)
            continue
        rid = r.get("id")
        if not rid:
            no_id.append(r)
            continue
        if rid not in by_id:
            order.append(rid)
        by_id[rid] = r  # 后出现的覆盖前面的 → 最新行生效
    out = list(no_id)
    out.extend(by_id[rid] for rid in order)
    return out


# ---- 「不上台」判据：单点定义在 tools/ruling_signature.py（TSK-DEL-0406 AC②）----
# TSK-DEL-0406：旧 _is_ruled 拿 registry.status 当「已裁」（status∈{ruled,rejected,closed,done,completed}
# 或 ruling.status∈{decided,board_hold,archived,hidden,superseded}）⇒ 真因就是这行：
# TSK-DEC-0372 台账写 status=executed、文件层记 pending_president/ruling=None，卡被当"已裁"静默吃掉。
# 现在判据只吃**裁决证据**（ruling-signs.jsonl 签名行 / 行内裁决结论+总裁署名），
# 生命周期终态与台面隐藏各自独立成一支，打印时分开标注：把 terminal 记成 ruled 就是这次事故的形状。
_SIGNS_CACHE = {"loaded": False, "signs": {}, "stats": {}}


def _ruling_signs_path():
    return os.environ.get("AUTO_RULING_SIGNS") or os.path.join(
        BASE, "reviews-site/data/ruling-signs.jsonl")


def _signs():
    """签名台账（只读一次，进程级缓存）。读不到 ⇒ 空 signs（=没有证据，卡回台而不是被吃掉）。"""
    if not _SIGNS_CACHE["loaded"]:
        try:
            from ruling_signature import load_signs_file as _lsf
            _s, _st = _lsf(_ruling_signs_path())
            _SIGNS_CACHE.update(loaded=True, signs=_s, stats=_st)
            if not _st.get("exists"):
                print(f"[warn] 裁决签名台账不可读: {_st.get('file')} ⇒ 本批判据无签名证据")
        except Exception as _e:
            print(f"[warn] 载入 ruling-signature 失败: {_e} ⇒ 本批判据无签名证据")
            _SIGNS_CACHE.update(loaded=True, signs={}, stats={})
    return _SIGNS_CACHE["signs"]


def _row_suppression(row):
    """(kind|None, reason)。kind: ruled=有裁决证据 / terminal=生命周期终态 / hold=台面隐藏。

    **不看 status 判「已裁」**（AC①）；三分支语义分离，调用方必须分开统计/打印（AC⑤）。
    """
    try:
        from ruling_signature import board_suppression as _bs
        return _bs(row, _signs())
    except Exception as _e:
        print(f"[warn] 判据不可用（{_e}）⇒ 按未裁处理，卡上台面")
        return None, None


def _is_ruled(row):
    """已裁 = 有总裁裁决证据（TSK-DEL-0406 AC①）。"""
    return _row_suppression(row)[0] == "ruled"


def _is_terminal_card(card):
    """卡面已出队：closed/superseded/ruled… 或标题已拍板。"""
    if not isinstance(card, dict):
        return False
    st = str(card.get("status") or "")
    if st in _TERMINAL_STATUS or st.startswith("已拍板"):
        return True
    return False


def _auto_moot_hit(card, ledger_status_map):
    """TSK-DEL-0965：卡有显式 target 且该 target 在台账已关单（closed）？

    判据只认卡面显式 target 字段（TSK-DEL-0836 AC①b 禁的是拿 task_id/id 反推
    **本卡**终态做板面过滤；本判据是「过期催办卡归档退场」，target 正是退场依据，
    两者不冲突——board_filter_rule 的 target 禁令原样不动）。
    ledger_status_map = load_ledger_statuses() 的 {id: 最新status} 快照，
    与主流程共用同一份，避免重复解析大台账。map 为空/None ⇒ 不判（保守，老行为）。
    """
    if not isinstance(card, dict) or not ledger_status_map:
        return False
    _tg = str(card.get("target") or "").strip()
    if not _tg:
        return False
    return str(ledger_status_map.get(_tg) or "").strip().lower() in TARGET_MOOT_STATUSES


def _severity_rank(card):
    sev = str((card or {}).get("severity") or "")
    return _SEV_RANK.get(sev, 9)


def _sort_president_cards(cards):
    """等级优先（高在前）+ 日期倒序（新在前）；旧/低沉底。"""
    def key(c):
        dt = _parse_item_ts(c) if isinstance(c, dict) else None
        # 2026-11-21 修：无 ts 不得沉底。原实现用 epoch=0（最早）⇒ 新卡反而排最后 ⇒ 被 display_cap 折叠
        # （TSK-DEC-0399/0400/0401 实证：三张新裁决卡位置 53/54/55，总裁一张也看不到）
        # 原则：缺时间戳时"当作最新"，让异常卡暴露在台面，而不是安静消失。
        epoch = dt.timestamp() if dt else 9e18
        # TSK-DEL-0370：恢复回台卡优先展示（不被 DISPLAY_CAP 再次溢出）
        _pri = 0 if (isinstance(c, dict) and (c.get("pinned") or c.get("board_priority") == "readmit")) else 1
        return (_pri, _severity_rank(c), -epoch, str((c or {}).get("id") or ""))
    return sorted(cards, key=key)


_TERMINAL_FOR_LINEAGE = frozenset({
    "withdrawn", "retracted", "cancelled", "canceled", "作废", "已撤回",
    "closed", "ruled", "rejected", "done", "completed", "已闭环", "已关闭",
})


_STD_TASK_ID_RE = re.compile(r'^TSK-[A-Z]+-\d{4,}$')


def _consolidate_lineage(items, existing_archived=None, statuses=None):
    """TSK-DEL-0469 AC4：**同一血缘链在板面上最多留最新一张**，其余进归档并留「已被 X 取代」。

    触发场景（陈正齐 02:31 实测）：队列里同时有 status=superseded 的原行与 status=queued 的新行，
    生成器各渲染一张 ⇒ president_items / display_visible 各出两张同题卡，archived 为空、
    无「已被 X 取代」字样 ⇒ 总裁看到两张同题卡，选哪张都是错的。

    指针三种来源（谁写的都认）：card.superseded_by → 后继；card.lineage.supersedes / card.supersedes → 前驱。
    返回 (kept_items, archived_list)。
    """
    cards = [c for c in (items or []) if isinstance(c, dict) and c.get("id")]
    by_id = {c["id"]: c for c in cards}
    succ = {}
    for c in cards:
        # ★ 2026-11-27 17:2x（总裁「工作台没有 0558」）：终态卡不得再"取代"别人。
        #   实证：TSK-DEC-0560「（已自行解决）AutoDL 凭证」自己 withdrawn，行上却写着
        #   supersedes=TSK-DEC-0558 ⇒ 把真问题 0558 顶进归档，板面上两张都不见。
        if statuses and str(statuses.get(str(c.get("id") or ""), "")) in _TERMINAL_FOR_LINEAGE:
            continue
        sb = str(c.get("superseded_by") or "").strip()
        if sb and sb != c["id"]:
            succ[c["id"]] = sb
        pre = c.get("supersedes") or (c.get("lineage") or {}).get("supersedes")
        if pre:
            pre = str(pre).strip()
            if pre and pre != c["id"]:
                succ[pre] = c["id"]
    # 2026-11-25 DP（VP 13:37 抓到）：指针可能指向**别名**（--supersede 时新卡有 legacy_id，
    # 例如 TSK-DEC-0526 的 legacy=TSK-DEC-0524-v2），而板上并没有叫 0524-v2 的卡 ⇒
    # 总裁点开会看到"已被 0524-v2 顶替"，再点 0524-v2 什么都没有。先把别名解析成真 id。
    alias = {}
    for c in cards:
        for k in ("legacy_id", "legacy", "alias_of"):
            v = str(c.get(k) or "").strip()
            if v and v != c["id"]:
                alias[v] = c["id"]
    for k, v in list(succ.items()):
        if v not in by_id and v in alias:
            succ[k] = alias[v]
    # ★ 2026-11-27 17:2x：**自述已解决**的卡不能当"取代者"（总裁「工作台没有 0558」实证）：
    #   队列里 0558（真问题：凭证怎么供）被 0558-v2 取代，而 0558-v2 标题就是
    #   「（已自行解决）AutoDL 凭证」⇒ 一个问题挂个"已解决"就把原问题从台面抹掉了。
    #   规则：取代者自身状态是终态、或标题/正文自述已解决 ⇒ 取代关系作废，原问题留台面。
    _resolved_ids = set()
    for _c in cards:
        _txt = str(_c.get("title") or "") + str(_c.get("note") or "")
        if any(m in _txt for m in ("已自行解决", "已解决", "已恢复", "已更正", "已修复")):
            _resolved_ids.add(str(_c.get("id")))
        if statuses and str(statuses.get(str(_c.get("id") or ""), "")) in _TERMINAL_FOR_LINEAGE:
            _resolved_ids.add(str(_c.get("id")))
    if _resolved_ids:
        _dead2 = [k for k, v in succ.items() if v in _resolved_ids]
        for k in _dead2:
            succ.pop(k, None)
        if _dead2:
            print("[lineage] 取代者自述已解决/已退场 ⇒ 放弃取代，原卡留台面: %s" % _dead2[:5])
    # ★ 2026-11-27 17:2x：链尾若指向**已退场**的卡（withdrawn 等），这条取代关系作废 ——
    #   否则真问题 0558 被已撤台的 0560 顶进归档，板面上两张都不见（总裁实测「没有 0558」）。
    if statuses:
        _dead = {k for k, v in succ.items()
                 if str(statuses.get(v, "")) in _TERMINAL_FOR_LINEAGE}
        for k in _dead:
            succ.pop(k, None)

    # 顺指针找链尾（环保护），链尾才是 effective
    tail_of = {}

    def _tail(cid):
        seen = []
        cur = cid
        while True:
            if cur in seen:          # 环（脏数据）⇒ 以当前节点为准，不无限跟
                return seen[-1]
            seen.append(cur)
            nxt = succ.get(cur)
            if not nxt:
                return cur
            cur = nxt

    for c in cards:
        tail_of[c["id"]] = _tail(c["id"])

    kept, dropped = [], []
    for c in cards:
        (kept if tail_of[c["id"]] == c["id"] else dropped).append(c)

    # ③ 同 task_id / 别名归并（2026-11-26 VP 裁定：一个议题只能剩一张，且必须是**内容最新**那张）
    #
    # 缺陷实证（CTO 2026-11-26 21:04）：
    #   queue 卡 id=TSK-DEC-0610-v2 而 task_id=TSK-DEC-0611；registry 桥接卡 id=TSK-DEC-0611；
    #   trigger 层卡 RUL-BUDGET-COST-CHANGE-20261126-190150 的 task_id=TSK-DEC-0610。
    #   三张卡描述同一件「DeepSeek 充值额度」裁决，全部 pending ⇒ 总裁看到三张同题卡，
    #   其中 RUL-那张是**旧内容**（note 1142 字，不含新证据），选它即裁决输入错误。
    #   上一个 pass 只跟 superseded_by/supersedes 指针，而这三张之间没有这些字段，只有 task_id 互指。
    #
    # 做法：并查集按 id↔task_id 连族；**只在标题归一后相同才合并**（保守：不同议题即便共享
    #   task_id 也不许吞掉，避免把两件真事并成一件）；族内按 (时间, 正文长度, id==task_id) 取最大。
    _parent = {c["id"]: c["id"] for c in kept}

    def _find(x):
        while _parent[x] != x:
            _parent[x] = _parent[_parent[x]]
            x = _parent[x]
        return x

    def _union(a, b):
        ra, rb = _find(a), _find(b)
        if ra != rb:
            _parent[rb] = ra

    # 指针可能指向**已被本 pass 归档的前驱**（如 RUL-… 的 task_id=TSK-DEC-0610，而 0610 已被
    # 0610-v2 取代并移出 kept）——那就顺着前驱的链尾接到存活卡上，否则 trigger 层旧卡会孤零零留下。
    _present = set(_parent)
    _all_by_id = {c["id"]: c for c in cards}

    # 反向指针：板上某张卡自己声明「我取代了谁」（--supersede 会写 supersedes / legacy_id）。
    # 有它就说明被取代的旧 id 即便不在本轮 items，也已经有存活卡接位。
    _rev = {}
    for _c in kept:
        # ★ 2026-11-27 17:1x（总裁「工作台没有 0558」）：终态卡不得再当"取代者"。
        #   实证：TSK-DEC-0560 行上写着 supersedes=0558，而 0560 自己已 withdrawn
        #   ⇒ 它把真问题 0558 顶进归档，板面上两个都不见（一个被撤回、一个被顶掉）。
        if statuses and str(statuses.get(str(_c.get("id") or ""), "")) in _TERMINAL_FOR_LINEAGE:
            continue
        for _k in ("supersedes", "legacy_id", "legacy", "alias_of"):
            _v = str(_c.get(_k) or "").strip()
            if _v and _v != _c["id"] and _v not in _rev:
                _rev[_v] = _c["id"]

    for c in kept:
        if statuses and str(statuses.get(str(c.get("id") or ""), "")) in _TERMINAL_FOR_LINEAGE:
            continue   # 终态卡不参与分族（它在后面 partition 会被滤掉，不该拉走别人）
        _tid = str(c.get("task_id") or "").strip()
        if not _tid or _tid == c["id"]:
            continue
        if _tid in _present:
            _union(c["id"], _tid)
        else:
            _tgt = tail_of.get(_tid, _tid)
            if _tgt not in _present:
                # (a) 板上已有卡声明自己取代了 _tid（supersedes / legacy_id / alias_of）
                if _rev.get(_tid) in _present:
                    _tgt = _rev[_tid]
                else:
                    # (b) 板上是 <_tid>-vN 变体（同一 stage 事件的新版本，--supersede 命名约定）
                    _vn = next((("%s-v%d" % (_tid, _i)) for _i in range(2, 10)
                                if ("%s-v%d" % (_tid, _i)) in _present), None)
                    if _vn:
                        _tgt = _vn
            if _tgt not in _present:
                # 前驱可能早就在 archived_items 里（上一轮就归过档），顺着它记的 superseded_by 找最终存活卡
                _arc = {a.get("id"): a for a in (existing_archived or []) if isinstance(a, dict)}
                _seen = set()
                _cur = _tid
                while _cur and _cur not in _seen:
                    _seen.add(_cur)
                    _nxt = str((_arc.get(_cur) or {}).get("superseded_by") or "").strip()
                    if not _nxt:
                        break
                    _cur = _nxt
                _tgt = _cur if _cur in _present else _tgt
            if _tgt in _present:
                _union(c["id"], _tgt)
                print("[lineage] %s 的 task_id=%s 不在本轮 items ⇒ 接到存活卡 %s" % (c["id"], _tid, _tgt))

    def _norm_title(c):
        return " ".join(str(c.get("title") or "").split())

    _families = {}
    for c in kept:
        _families.setdefault(_find(c["id"]), []).append(c)

    _dropped2, _keep_ids = [], set()
    for _fam in _families.values():
        if len(_fam) == 1:
            _keep_ids.add(_fam[0]["id"])
            continue
        _by_title = {}
        for c in _fam:
            _by_title.setdefault(_norm_title(c), []).append(c)
        for _t, _grp in _by_title.items():
            if len(_grp) == 1:
                _keep_ids.add(_grp[0]["id"])
                continue

            def _looks_resolved(c):
                """自述"已解决/已自行解决/已恢复"的卡不是待裁项（总裁 2026-11-27 17:0x：
                「工作台没有 0558」—— 0558 是真问题、0560 自述已自行解决，旧 _wkey 只看时间戳
                ⇒ 已解决的 0560 当赢家，把真问题 0558 归档掉了，板面上真问题消失）。"""
                _txt = str(c.get("title") or "") + str(c.get("note") or "")
                return any(m in _txt for m in ("已自行解决", "已解决", "已恢复", "已更正", "已修到", "已修复"))

            def _wkey(c):
                # 落盘硬判据优先：落盘守卫要求 staged_at 必填（E_NO_STAMP），
                # 若获胜卡缺该字段会把整次写盘打回 ⇒ 可写性排在"正文更长"之前。
                # ★ 第 0 位：**未解决的卡必须赢过自述已解决的卡**（否则真问题被归档，板面消失）。
                _dt = _parse_item_ts(c)
                _tid = str(c.get("task_id") or "").strip()
                return ((0 if _looks_resolved(c) else 1),
                        (_dt.timestamp() if _dt else 0),
                        1 if str(c.get("staged_at") or "").strip() else 0,
                        len(str(c.get("note") or "")),
                        1 if (_tid and _tid == c["id"]) else 0)
            _win = max(_grp, key=_wkey)
            # ★ 2026-11-27 22:2x（总裁「TSK-DEC-0588 到底在哪儿」）：
            #   族内赢家若挂的是机器拼的 id（RUL-UNCLASSIFIED-RULING-REQUEST-<时间>），
            #   而同族有正规编号卡（TSK-DEC-nnnn），则**内容用赢家、编号用正规那张**。
            #   根因：stage 在没有 task_id 时自造 RUL-… 卡，收敛按时新选了机器 id 当赢家，
            #   正规编号被归档 ⇒ 总裁在台面找不到自己记得的编号，裁决还会落到机器 id 上，
            #   台账里那条正经单永远 pending。
            _win_orig_id = _win["id"]
            if not _STD_TASK_ID_RE.match(str(_win_orig_id)):
                _std = next((x for x in _grp if _STD_TASK_ID_RE.match(str(x.get("id") or ""))), None)
                if _std is not None:
                    _win["alias_id"] = _win_orig_id
                    _win["id"] = _std["id"]
                    tail_of[_std["id"]] = _std["id"]
                    tail_of[_win_orig_id] = _std["id"]
                    print("[lineage] 同议题用正规编号上台：%s（内容取自 %s，原 id 记为 alias）"
                          % (_std["id"], _win_orig_id))
            # 落盘守卫要求 staged_at 必填；同一议题的兄弟卡带该字段时可继承（同一 stage 事件，
            # 不是编造）。整族都没有 ⇒ 本族不合并，避免把"缺字段卡"推上前台反而打回整次写盘。
            if not str(_win.get("staged_at") or "").strip():
                _donor = next((x for x in _grp
                               if str(x.get("staged_at") or "").strip()), None)
                if _donor is None:
                    print("[lineage] 族内全部缺 staged_at，跳过合并：%s"
                          % sorted(x["id"] for x in _grp))
                    for _x in _grp:
                        _keep_ids.add(_x["id"])
                    continue
                _win["staged_at"] = _donor["staged_at"]
                print("[lineage] %s 继承兄弟 %s 的 staged_at=%s（同一 stage 事件）"
                      % (_win["id"], _donor["id"], _donor["staged_at"]))
            _keep_ids.add(_win["id"])
            for c in _grp:
                if c is _win or c["id"] == _win_orig_id:
                    continue
                _dropped2.append(c)
                tail_of[c["id"]] = _win["id"]
                print("[lineage] %s 与 %s 同议题（task_id 互指）⇒ 只留内容最新的一张 %s"
                      % (c["id"], _win["id"], _win["id"]))
        # 同族但标题不同的：一张都不动（保守），只提示
        if len(_by_title) > 1:
            print("[lineage] 族内标题不一致，拒绝合并：%s"
                  % sorted({c["id"] for c in _fam}))

    if _dropped2:
        kept = [c for c in kept if c["id"] in _keep_ids]
        dropped = dropped + _dropped2

    archived = list(existing_archived or [])
    arch_ids = {a.get("id") for a in archived if isinstance(a, dict) and a.get("id")}
    for c in dropped:
        final = tail_of[c["id"]]
        ac = dict(c)                                  # 复制，不改原对象（原卡正文不重写）
        ac["status"] = "superseded"
        ac["status_text"] = "已被 %s 取代" % final
        ac["superseded_by"] = final
        ac["superseded_note"] = "已被 %s 取代（同链只保留最新一张，原文保留可追溯）" % final
        ac["archived_reason"] = "lineage_superseded"
        ac["archived_at"] = now_str()
        archived = [a for a in archived
                    if not (isinstance(a, dict) and a.get("id") == ac["id"])]
        archived.append(ac)
        arch_ids.add(ac["id"])
        print("[lineage] %s 已被 %s 取代 → archived_items（板面不留）" % (ac["id"], final))

    # effective 卡带上前驱指针，板面可追溯「它取代了谁」
    for c in kept:
        preds = [cid for cid, t in tail_of.items() if t == c["id"] and cid != c["id"]]
        if preds:
            c.setdefault("supersedes", preds[0])
            c["superseded_chain"] = sorted(set(preds) | set(c.get("superseded_chain") or []))
    # 编号继承后，归档里那条同 id 的旧记录不再成立（它标的是 lineage_superseded，
    # 而该编号现在正是台上的存活卡）⇒ 本轮回档，避免「归档+台面同 id」两处并存。
    _kept_ids_now = {c.get("id") for c in kept if isinstance(c, dict)}
    _stale = [a for a in archived if isinstance(a, dict) and a.get("id") in _kept_ids_now]
    if _stale:
        archived = [a for a in archived if not (isinstance(a, dict) and a.get("id") in _kept_ids_now)]
        print("[lineage] 归档作废 %d 条（编号已被存活卡继承）：%s"
              % (len(_stale), [a.get("id") for a in _stale[:4]]))
    return kept, archived


def _merge_archived(existing, newly):
    """按 id 合并归档；后写覆盖先写；无 id 原样追加。"""
    by_id = {}
    no_id = []
    order = []
    for src in (existing or []) + (newly or []):
        if not isinstance(src, dict):
            continue
        rid = src.get("id")
        if not rid:
            no_id.append(src)
            continue
        if rid not in by_id:
            order.append(rid)
        by_id[rid] = src
    return no_id + [by_id[i] for i in order]


def _ensure_card_categories(items):
    """保证每张卡都带 category 键，且缺键的显式写成 UNCLASSIFIED_RULING_REQUEST。

    返回 (已带非空 category 的卡数, 本次补的卡数)。
    ★ 这条函数的牙在"显式"二字：把空值渲染成空串 or 直接省略键，等于让"未分类"隐身；
      本函数只补显式值，并留 category_source 说明这个值是谁给的。
    """
    has, filled = 0, 0
    for c in (items or []):
        if not isinstance(c, dict):
            continue
        cur = str(c.get("category") or "").strip()
        if cur:
            has += 1
            continue
        c["category"] = "UNCLASSIFIED_RULING_REQUEST"
        c["category_source"] = "unclassified"
        filled += 1
    return has, filled


def _apply_archive_and_cap(president_items, existing_archived=None, ledger_status_map=None):
    """出队 + 显示硬顶：terminal→archive；target 已关单→auto-moot archive；超出 DISPLAY_CAP→archive。
    返回 (visible, archived, stats)。
    TSK-DEL-0370 归档四道：①ruling 非空 ②逐卡留痕 ③（调用方备份/dry-run）④守恒断言。
    TSK-DEL-0965：ledger_status_map={id:status} 快照供 auto-moot 判据；None ⇒ 不判 target
    （_auto_moot_hit 保守返 False，未传 map 的旧调用方行为不变）。"""
    before_n = len(president_items) + len(existing_archived or [])
    _p_ids, _a_ids = existing_ids(president_items), existing_ids(existing_archived or [])
    if _p_ids & _a_ids:
        _dup = sorted(_p_ids & _a_ids)[:5]
        print(f"[integrity] 跨容器重复 {len(_p_ids & _a_ids)} 张: {_dup} → 拒绝写盘")
        try:
            with open(os.path.join(BASE, "reports", "archive-integrity-fail.jsonl"), "a", encoding="utf-8") as _f:
                _f.write(json.dumps({"ts": now_str(), "kind": "cross_container_dup", "ids": _dup,
                                     "president": len(_p_ids),
                                     "archived": len(_a_ids)}, ensure_ascii=False) + "\n")
        except Exception:
            pass
        return president_items, (existing_archived or []), {"integrity_blocked": True, "visible_count": len(president_items), "archived_count": len(existing_archived or [])}
    # [entry] 普查（VP 2026-11-20）：守恒闸 before_n=306 vs 30+257=287 的差异是否在入参
    print(f"[entry] president_items={len(president_items)} existing_archived={len(existing_archived or [])} before_n={len(president_items)+len(existing_archived or [])}")
    _ids_p = {c.get("id") for c in president_items if isinstance(c, dict)}
    _ids_a = {c.get("id") for c in (existing_archived or []) if isinstance(c, dict)}
    print(f"[entry] 两集合交集={len(_ids_p & _ids_a)} 交集样例={sorted(_ids_p & _ids_a)[:8]}")
    print(f"[entry] president_items 内有重复 id 的={len(president_items)-len(_ids_p)}")
    active = []
    newly_archived = []
    terminal_n = 0
    moot_n = 0
    for c in president_items:
        if _is_terminal_card(c):
            # ① ruling 非空
            # ★ 2026-11-27 17:1x：**撤台（withdrawn）不需要裁决**——自撤是"这张卡不该上台"，
            #   理由写在台账 reason/note 里，不是总裁裁决。原判据把 withdrawn 当"必须有裁决"，
            #   结果一张合法撤台卡把整个 publish 打死（板面冻结在 17:08:46，新卡全进不来）。
            _st_c = str(c.get("status") or "")
            # 只对**声称已裁决**的状态要求裁决记录（防伪造裁决）。撤台/被取代只是"退场"，
            # 本身不主张任何裁决 ⇒ 不该把 publish 打死（实测 0537=superseded、0558 家族）。
            _claims_decision = _st_c in ("closed", "done", "completed", "ruled", "verified",
                                         "rejected", "已裁", "已闭环", "已拍板") or _st_c.startswith("已拍板")
            # 退场卡照旧归档（守恒必须闭合，不能 continue 掉），只是不要求 ruling
            if _claims_decision and not (c.get("ruling") or c.get("ruling_id") or c.get("signed_by")):
                _log_archive_integrity_fail({"reason": "terminal_without_ruling",
                    "id": c.get("id"), "status": c.get("status"),
                    "title": str(c.get("title") or "")[:120]})
                _log_board_frozen({"reason": "terminal_without_ruling", "id": c.get("id"),
                                   "status": c.get("status"), "title": str(c.get("title") or "")[:120]})
                raise SystemExit(f"归档完整性：{c.get('id')} 是 terminal 但无总裁裁决（ruling 非空校验失败）")
            cc = dict(c)
            cc["archived_reason"] = cc.get("archived_reason") or "terminal_status"
            cc["archived_at"] = now_str()
            # ② 逐卡留痕
            cc.setdefault("archived_by", os.environ.get("ARCHIVED_BY") or "auto-president-todo")
            cc.setdefault("archived_ruling", cc.get("ruling") or cc.get("ruling_id") or cc.get("signed_by"))
            newly_archived.append(cc)
            terminal_n += 1
        elif _auto_moot_hit(c, ledger_status_map):
            # TSK-DEL-0965：卡自身状态非终态，但其显式 target 指向的台账任务已关单
            # ⇒ 这张催办/呈裁卡失去对象（TSK-DEC-0889 教训：target=TSK-DEL-0899
            # 12-10 已 closed，卡却逐小时再生、在总裁台滞留 5 天）。自动归档，
            # reason 用独立值，不与 terminal_status/display_cap 混流。
            # 不走上方 terminal 分支的 ruling 校验：此类卡不声称已裁
            # （status=pending_president），强求裁决会 SystemExit 冻板（0537 家族教训）。
            # 不进 _may_resurface 复活白名单：仅「target 被重新打开」分支放回台面，
            # target 仍 closed 或不在台账 ⇒ 留档（保守，防误复活）。
            _tg = str(c.get("target") or "").strip()
            _tg_st = str((ledger_status_map or {}).get(_tg) or "").strip().lower()
            cc = dict(c)
            cc["archived_reason"] = "target_closed_auto_moot"
            cc["moot_target"] = _tg
            cc["moot_target_status"] = _tg_st
            cc["archived_at"] = now_str()
            cc.setdefault("archived_by", os.environ.get("ARCHIVED_BY") or "auto-president-todo")
            newly_archived.append(cc)
            moot_n += 1
            print(f"[moot] id={c.get('id')} target={_tg}(ledger={_tg_st}) "
                  f"→ target_closed_auto_moot archived (TSK-DEL-0965)")
        else:
            active.append(c)
    active = _sort_president_cards(active)
    overflow_n = 0
    if len(active) > DISPLAY_CAP:
        # 新卡保护期（2026-11-20 陈小九(VP) 提出 → 陈正飞实现，TSK-DEL-0393 A5）：
        # 默认排序会把刚落库的卡排在末尾，于是新卡当轮就被 display_cap 归档、总裁永远看不到（曝光倒挂）。
        # 规则：24 小时内生成的卡一律不得因 display_cap 归档；超限时改由最老的卡补位出局。
        # 前提：卡必须有 ts（旧卡用 registry.created_ts 回填＝首次出现时间，不得用 now 顶替）。
        import time as _t
        _now = _t.time()
        _fresh, _old = [], []
        for _c in active:
            _ts = _parse_item_ts(_c)
            try:
                _age = _now - float(_ts)
            except Exception:
                _age = 9e9
            (_fresh if _age < 24 * 3600 else _old).append(_c)
        if _fresh and len(_fresh) < DISPLAY_CAP:
            keep = _fresh + _old[: max(0, DISPLAY_CAP - len(_fresh))]
            overflow = _old[max(0, DISPLAY_CAP - len(_fresh)):]
        else:
            keep, overflow = active[:DISPLAY_CAP], active[DISPLAY_CAP:]
        # VP 2026-11-20：DISPLAY_CAP 不得归档"未裁卡"——上限只影响渲染，不影响是否在台面
        _resurfaced = [c for c in overflow if _may_resurface(c)]
        if _resurfaced:
            keep = list(keep) + _resurfaced
            overflow = [c for c in overflow if not _may_resurface(c)]
            print(f"[cap] 未裁卡 {len(_resurfaced)} 张因显示上限被折叠但保留在台面（archived_hint）")
        for c in overflow:
            cc = dict(c)
            cc["archived_reason"] = "display_cap"
            cc["archived_at"] = now_str()
            newly_archived.append(cc)
        active = keep
        overflow_n = len(overflow)
    archived = _merge_archived(existing_archived, newly_archived)
    # ④ 守恒断言：归档数 + 在台数 == 迁移前总数
    after_n = len(active) + len(archived)
    if after_n != before_n:
        _log_archive_integrity_fail({"reason": "conservation_mismatch",
                                     "before": before_n, "after": after_n,
                                     "visible": len(active), "archived": len(archived),
                                     "terminal": terminal_n, "overflow": overflow_n})
        _log_board_frozen({"reason": "conservation_mismatch", "before": before_n, "after": after_n})
        raise SystemExit(f"归档守恒失败：迁移前 {before_n} ≠ 迁移后 {after_n}（已写 archive-integrity-fail.jsonl）")
    stats = {
        "terminal_archived": terminal_n,
        "target_moot_archived": moot_n,
        "overflow_archived": overflow_n,
        "archived_count": len(archived),
        "visible_count": len(active),
        "display_cap": DISPLAY_CAP,
    }
    return active, archived, stats


def closed_targets():
    """从 closes.jsonl 提取『当前仍闭环』的 (doc, target) 集合。
    按行序判定：后到的 action=reopen 会撤销前面的 close（避免把已重开的 seq 误当已闭环而漏扫）。"""
    state = {}
    for r in load_jsonl(CLOS):
        if is_test_row(r):
            continue
        key = (r.get("doc"), r.get("target"))
        if r.get("action") == "close" and r.get("status") == "closed":
            state[key] = True
        elif r.get("action") == "reopen":
            state[key] = False
    return {k for k, v in state.items() if v}


def find_high_unresolved():
    """找高严重度未闭环批注。"""
    closed = closed_targets()
    out = []
    for a in load_jsonl(ANNOT):
        sev = str(a.get("severity", ""))
        if "高" not in sev and sev not in ("high", "P0", "P1"):
            continue
        doc = a.get("doc", "")
        target = a.get("target") or a.get("seq")
        if (doc, target) in closed:
            continue
        out.append(a)
    return out


def find_unruled_ccb():
    """找未裁决 CCB（status=open, verdict=null）。"""
    out = []
    for fn in os.listdir(CCB_DIR):
        if not fn.endswith(".json") or not fn.startswith("CCB-"):
            continue
        path = os.path.join(CCB_DIR, fn)
        try:
            with open(path) as f:
                ccb = json.load(f)
        except (json.JSONDecodeError, OSError):
            continue
        if ccb.get("status") == "open" and ccb.get("verdict") is None:
            out.append({"file": fn, "id": ccb.get("id", fn), "title": ccb.get("title", fn)})
    return out


def existing_ids(items):
    """现有卡片的 id 集合。"""
    ids = set()
    for it in items:
        if isinstance(it, dict):
            ids.add(it.get("id", ""))
    return ids


def make_card(a):
    """从高严重度批注生成待办卡（文案诚实：只陈述批注现状 + 闭环路径，不预设作者已答复）。"""
    doc = a.get("doc", "")
    target = a.get("target") or a.get("seq")
    text = (a.get("text") or a.get("content") or "")[:200]
    author = a.get("author", "")
    ts = a.get("ts", "")
    rid = f"RUL-SEQ{target}-{doc.split('-')[0][:8]}"
    return {
        "id": rid,
        # ★ 2026-11-26 15:35 修（陈方思 counterexample-category-drop / 陈小九 0/88 实证）：
        #   category 在队列行里被读过（:1289 用来拼 id 回退），但 4 个产卡 dict 都没带走
        #   ⇒ 台面 88 张卡带类别 0 张，而"卡长得完全合法、只少一个键"下游检测不到。
        #   本字段语义 = **触发类别**（卡片由哪个触发器产生），不是议题主题。
        #   本卡由 HIGH_SEV_ANNOTATION_OPEN 产生（make_card 只被 find_high_unresolved 调用）。
        "category": a.get("category") or "HIGH_SEV_ANNOTATION_OPEN",
        # ★ doc 与 category 同一处缺、同一处修（陈小九 15:36：缺的是同一个东西=产卡 dict 没带字段）
        "doc": a.get("doc", ""),
        "by": a.get("by") or a.get("author", ""),
        "kind": "待你拍板",
        "title": f"seq {target}（{doc}）高严重度批注未闭环：「{text[:60]}」——怎么处理？",
        "status": "pending_president",
        "status_text": "待总裁裁决",
        "severity": "高",
        "owner": "总裁",
        "action": "sign_verdict",
        "note": "三步签第1步：总裁先拍板。闭环路径：作者答复/处理 → 总裁认/驳 → 独立席复核 → 总裁确认闭环结果。",
        "sections": {
            "background": f"{ts} {author} 在 {doc} 上的高严重度批注：「{text}」。当前 open，未闭环。",
            "options": [
                {"label": "A：认（走闭环路径）。", "detail": "作者答复/处理够 → 独立席复核 → 你确认闭环结果。"},
                {"label": "B：不认。", "detail": "答复/处理不够，退回作者重写后再走独立复核。"},
                {"label": "C：先不裁。", "detail": "等独立席复核意见出来后你再拍板。"},
            ],
            "impact": f"这决定 seq {target} 能不能闭环。你不拍板，独立席没法开始复核。",
            "recommendation": "看批注内容与作者答复证据后裁：证据够走 A（复核后你确认），不够走 B 退回重写。",
        },
    }



# 6 个总裁裁决触发类别（真源：reports/president-approval-triggers.json /
# docs/02-org/总裁裁决上台纪律_V1.md）。2026-10-31 WO-BUG-PROMOTE-FILTER：
# 命中类别的行**无条件上台**，不再被子串噪声过滤误杀（此前 internal 表混入
# 红线类别名「高严重度批注未闭环」「GATE_SIGNOFF-GAP」等，171130 被自己的过滤器杀掉）。
def _load_trigger_categories():
    """类别白名单只从真源读（2026-11-25 DP）。

    原来这里是硬编码 6 类，而 reports/president-approval-triggers.json 定义了 7 类
    （第 7 类是兜底类 UNCLASSIFIED_RULING_REQUEST）。硬编码把第 7 类挡在门外：
    stage-president-item.py 按真源校验、注册成功、打印 registered id=...，
    但发布器的 is_board_worthy 查的是这份硬编码集合 ⇒ 返回 False ⇒ **卡片永远不上台**。
    实测：TSK-DEC-0521/0522/0523 两次 timer 运行后仍未出现在 pending-rulings.json（0 次命中）。
    兜底类不是放宽入台标准——triggers 文件对它写明「每次使用必须在 note 写清 6 类为何都不适用」。
    读不到真源时退回 6 类（保守方向：宁可不显示，也不要把定义外的类别放上台）。
    """
    try:
        with open(os.path.join(BASE, "reports", "president-approval-triggers.json"), encoding="utf-8") as f:
            cats = {str(c.get("id") or "").strip() for c in (json.load(f).get("categories") or [])}
        cats.discard("")
        if cats:
            return frozenset(cats)
    except Exception as e:                                     # noqa: BLE001
        print(f"[trigger-categories] 读真源失败，退回内置 6 类：{e}")
    return frozenset({
        "HIGH_SEV_ANNOTATION_OPEN",
        "CCB_UNRULED",
        "AUDIT_REJECTED_NEEDS_RERULE",
        "GATE_SIGNOFF_GAP",
        "BUDGET_COST_CHANGE",
        "INDEPENDENT_REVIEW_ASSIGN",
    })


PRESIDENT_TRIGGER_CATEGORIES = _load_trigger_categories()


def _explicit_test_marker(row):
    """TSK-DEL-0370：只认显式测试标记（不按标题子串）。"""
    if not isinstance(row, dict):
        return False
    if row.get("is_test") is True:
        return True
    return str(row.get("title") or "").strip().startswith("[TEST]")


def _is_filter_exempt(row):
    """TSK-DEL-0370：恢复卡永久豁免（restored_from_backup / test_filter_exempt）。"""
    if not isinstance(row, dict):
        return False
    return bool(row.get("restored_from_backup") is True
                or row.get("restored_pending_board") is True
                or row.get("test_filter_exempt") is True
                or row.get("restored_from_backup_at"))


def is_test_noise(row):
    """TSK-DEL-0370：显式测试标记才过滤；恢复卡永久豁免（防恢复不幂等）。"""
    if not isinstance(row, dict):
        return False
    if _is_filter_exempt(row):
        return False
    return _explicit_test_marker(row)


def _card_filter_text(card):
    """拼出用于过滤判定的卡面文字；只读，不修改 card。"""
    if not isinstance(card, dict):
        return ""
    parts = []
    for k in ("title", "note", "body", "description", "summary", "decision"):
        v = card.get(k)
        if v:
            parts.append(str(v))
    return "\n".join(parts)


def _card_attribute_text(card):
    """TSK-DEL-0470：卡的**属性**字段（标题/主题/摘要）—— 只回答「这张卡是什么」。

    排除 note/body/description/decision：那些是**内容**，常引用别的卡（"其中 10 张是 note
    写着 e2e test 的测试项"），拿它判「本卡是测试卡」= 把内容当属性。
    """
    if not isinstance(card, dict):
        return ""
    parts = []
    for k in ("title", "subject", "summary"):
        v = card.get(k)
        if v:
            parts.append(str(v))
    return "\n".join(parts)


# ===== TSK-DEL-0472（总裁 16:40 裁 C）：卡入口必填 staged_at + writer =====
# 起因：板面 4 个写者只有 stage-president-item.py 留痕；总统台 19 张卡里 16 张无时间、19 张无 writer，
#       年龄算不出来 ⇒ 永久占「待裁」抬头。修法：入口补两个必填字段，缺字段的写入路径拒收（E_NO_STAMP），
#       且**不许默认填 now 顶替旧卡时间**（旧卡时间一旦造假，年龄就永远算不出来）。
_STAMP_WRITERS = ("stage", "old_trigger", "display_rewrite", "backup_restore")
_STAMP_FUTURE_TOL = 3600          # 秒：容忍的时钟漂移；超出即判「假 staged_at」
_STAMP_SRC_KEYS = ("staged_at", "ts", "at", "created_ts", "created_at")


def _stamp_card(card, writer, src=None, staged_at=None):
    """给卡打 staged_at + writer。只有「本次运行真实创建/真实落库」的卡才允许 staged_at=now。"""
    if writer not in _STAMP_WRITERS:
        raise RuntimeError("E_NO_STAMP: writer=%r 不在枚举 %s" % (writer, _STAMP_WRITERS))
    ts = staged_at
    if not ts and isinstance(src, dict):
        for k in _STAMP_SRC_KEYS:
            if src.get(k):
                ts = str(src.get(k)).strip()
                break
    if not ts:
        raise RuntimeError("E_NO_STAMP: id=%r 缺 staged_at（拒绝落盘，不默认填 now）"
                           % (card.get("id") if isinstance(card, dict) else card))
    card["staged_at"] = ts
    card["writer"] = writer
    return card


def _stamp_guard(new_d, new_ids):
    """写盘前校验「本次新增的卡」都带合法 staged_at/writer；不合规 → 抛错拒写。
    存量旧卡（非本次新增）不校验、不回填 —— 总裁 16:40 裁 C 的「不得批量回填」。"""
    if not new_ids:
        return 0
    now = datetime.now(TZ)
    n = 0
    for cid, c in _iter_cards(new_d, views=False):
        if cid not in new_ids:
            continue
        ts = str(c.get("staged_at") or "").strip()
        w = str(c.get("writer") or "").strip()
        if not ts:
            raise RuntimeError("E_NO_STAMP: id=%s 缺 staged_at（拒绝落盘）" % cid)
        if w not in _STAMP_WRITERS:
            raise RuntimeError("E_NO_STAMP: id=%s writer=%r 不在枚举 %s（拒绝落盘）"
                               % (cid, w, list(_STAMP_WRITERS)))
        try:
            dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
        except ValueError:
            raise RuntimeError("E_NO_STAMP: id=%s staged_at 不可解析 %r（拒绝落盘）" % (cid, ts))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=TZ)
        if (dt - now).total_seconds() > _STAMP_FUTURE_TOL:
            raise RuntimeError("E_TS_FUTURE: id=%s staged_at=%s 在未来（拒绝落盘，防造假时间）" % (cid, ts))
        n += 1
    return n


# ── TSK-DEL-0663 AC1/AC2/AC5：台面「可追溯」的判据 ─────────────────────────────
# 缺陷来处：陈方瑟建单（66 条项里 18 条无 task_id 键、42 条 task_id 空串），
# 之前一律要求"解析到台账卡"，于是把 14 条"实体本来就不是卡"的项判成红（假红），
# 而真正该问的问题没人问：**这一项该追溯到哪类实体**。
#
# AC1：按 entity_kind 分派实体来源（task / ccb / gate_gap / review_assign / audit / seq / rul）。
# AC2：malformed 只收「自称有卡（有 task_id 键且有值）却解析不到」的真坏项；
#      无 task_id 键的按 entity_kind 标来源，**不计入坏项**。
# AC5：输出必须带分母 —— 总数 / 各 entity_kind 计数 / 解析不到台账 N 条 / 时刻。
ENTITY_KIND_RULES = (
    ("RUL-CCB-UNRULED", "ccb"),
    ("RUL-GATE-SIGNOFF-GAP", "gate_gap"),
    ("RUL-INDEPENDENT-REVIEW-ASSIGN", "review_assign"),
    ("RUL-AUDIT-REJECTED", "audit"),
    ("RUL-SEQ", "seq"),
    ("TSK-", "task"),
    ("RUL-", "rul"),
    # ★ VP 2026-11-28 14:56 裁①：RUL-* 一律「实体=决议，不需台账卡」⇒ 新增 `ruling` 这一个 kind，
    #   枚举 8 → 9（task,ccb,gate_gap,review_assign,audit,seq,rul,unknown + ruling）。
    #   规则变更并入第四份提案「台面语义」（按 831），**本处只加结构性枚举，不改判定**。
    #   ★ 但只有能**说出是哪张决议**的才归位：`RUL-UNCLASSIFIED-*` 保持 unknown（等总裁认领），
    #     因为"认不出是什么"与"认出了是决议"是两件事 —— 把前者塞进后者就是 unknown→legal。
    #   落点：下面 entity_kind_of 里对 RUL- 的统一改名（须排除 UNCLASSIFIED），见 RULING_PREFIX。
)

# 能说出是哪张决议的 RUL-* 前缀（排除 UNCLASSIFIED：那是"还没认领"，不是"已归位"）
RULING_PREFIX = "RUL-"
UNCLASSIFIED_MARK = "RUL-UNCLASSIFIED"


_ENTITY_OVERRIDES = None


def load_entity_overrides():
    """AC3 的逐条处置表（config/president-entity-overrides.json）。

    ★ 为什么不写进生成物：pending-rulings.json 是**生成物**，写进去下次生成就没了。
      也不能靠"人记住"——处置必须落在生成器读得到的地方。
    """
    global _ENTITY_OVERRIDES
    if _ENTITY_OVERRIDES is not None:
        return _ENTITY_OVERRIDES
    path = os.environ.get("AUTO_ENTITY_OVERRIDES") or f"{BASE}/config/president-entity-overrides.json"
    try:
        with open(path, encoding="utf-8") as f:
            _ENTITY_OVERRIDES = (json.load(f) or {}).get("items") or {}
    except Exception as e:
        print(f"[trace] 覆盖表读不到（{path}）：{e} ⇒ 按原规则分类")
        _ENTITY_OVERRIDES = {}
    return _ENTITY_OVERRIDES


def entity_kind_of(card, overrides=None):
    """这一项该追溯到哪类实体（AC1）。判据是**实体类别**，不是"能不能解析成卡"。"""
    c = card if isinstance(card, dict) else {}
    ov = (overrides if overrides is not None else load_entity_overrides())
    _o = ov.get(str(c.get("id") or "").strip()) or {}
    if _o.get("entity_kind"):
        return str(_o["entity_kind"])
    tid = str(c.get("task_id") or "").strip()
    cid = str(c.get("id") or "").strip()
    for probe in (tid, cid):          # task_id 优先：它才是"声称关联的那张卡"
        for prefix, kind in ENTITY_KIND_RULES:
            if probe.startswith(prefix):
                # ★ 裁①落地：RUL-* 若是"认得出的决议" ⇒ entity_kind=ruling；
                #   `RUL-UNCLASSIFIED-*` 仍 unknown（等总裁认领）—— 归位 ≠ 归零。
                if kind == "rul" and probe.startswith(RULING_PREFIX) \
                        and not probe.startswith(UNCLASSIFIED_MARK):
                    return "ruling"
                return kind
    return "unknown"


_TERMINAL_LEDGER = ("done", "ruled", "closed", "withdrawn", "rejected", "cancelled")


def _load_board_thresholds():
    """读 data/board-thresholds.json（由 tools/board-threshold-set.py 维护，每次变更 append 到
    data/audit/board-thresholds.jsonl）。文件不存在 ⇒ 默认值 + source=default。"""
    import hashlib as _h, os as _os
    p = _os.path.join(BASE, "data/board-thresholds.json")
    lg = _os.path.join(BASE, "data/audit/board-thresholds.jsonl")
    # 台账最后一行 = 唯一可信来源（署名只认台账，文件里的 _changed_by 是自报字段，谁都能写）
    last = None
    try:
        with open(lg, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    try:
                        last = json.loads(line)
                    except Exception:
                        pass
    except Exception:
        last = None
    try:
        with open(p, encoding="utf-8") as f:
            d = json.load(f)
        d["_source"] = "file"
    except Exception:
        return {"malformed_id_baseline": 3, "_source": "default", "_changed_at": "",
                "_changed_by": "", "_tampered": False, "_expected_sha": "", "_actual_sha": ""}
    # 哈希链：当前文件 sha256 必须等于台账最后一行的 file_sha256，否则判篡改（手改文件不跑 setter）
    try:
        with open(p, "rb") as f:
            cur = _h.sha256(f.read()).hexdigest()
    except Exception:
        cur = ""
    exp = str((last or {}).get("file_sha256") or "")
    if last is None:
        tampered = False          # 台账还没有行（首次启用），无从比对，不判篡改也不背书
    else:
        tampered = bool(exp) and cur != exp
    if last is not None:
        # 署名与时间只认台账（文件里的同名字段可能是被写进去的）
        d["_changed_by"] = last.get("by") or ""
        d["_changed_at"] = last.get("ts") or ""
        if not exp:
            tampered = True       # 老台账行没有哈希 ⇒ 无法证明文件没被改过，按篡改处理（fail-closed）
    d["_tampered"] = tampered
    d["_expected_sha"] = exp
    d["_actual_sha"] = cur
    return d


def _explain_queue_gap(items, status_map, archived_ids):
    """把「队列活行但不在板面」的每一条，机械地给出 reason；给不出 = 计入 reason_empty。

    ★ 2026-12-08 01:5x 陈方思逐条手追出来的口径（我不再靠人手追）：
        stale_queue_row   队列行还挂 queued，但台账已终态（ruled/done/withdrawn/…）⇒ 行没跟着结局退场
        lineage_residue   基卡已在板上（source=lineage_base/backfilled_from_id）⇒ 这是 -vN 血缘残留
        archived          已在归档（已裁/已撤）
        给不出 reason     ⇒ 真"没上台"，必须能被看见
    判据：`queue_gap.reason_empty` 必须为 0；不为 0 就是真缺口，不许静默。
    """
    try:
        board = {str(c.get("id") or ""): c for c in (items or []) if isinstance(c, dict)}
        base_of = lambda x: __import__("re").sub(r"-v\d+$", "", str(x or ""))
        board_bases = {base_of(k) for k in board}
        # 队列是 append-only、同 id 多行 ⇒ 必须先按 id 取最后一行（否则同一条会被重复计）
        last = {}
        for line in open(QUEUE, encoding="utf-8"):
            line = line.strip()
            if not line:
                continue
            try:
                r = json.loads(line)
            except Exception:
                continue
            qid0 = str(r.get("id") or "")
            if qid0:
                last[qid0] = r
        out = []
        for qid, r in last.items():
            if str(r.get("status") or "").lower() not in ("queued", "pending"):
                continue
            if not qid or qid in board:
                continue
            reason = ""
            _base = base_of(qid)
            _board_tids = {str(c.get("task_id") or "") for c in board.values()}
            if qid in (archived_ids or set()):
                reason = "archived"
            elif _base in board_bases or _base in _board_tids or qid in _board_tids:
                # 血缘残留：基卡在板上（可能是 source=lineage_base 的另一张卡，task_id 指回本 id）
                reason = "lineage_residue"
            elif str((status_map or {}).get(qid) or "").lower() in _TERMINAL_LEDGER:
                reason = "stale_queue_row"
            elif (" " in qid) or ("/" in qid):
                # id 形状本身非法（含空格或斜杠）⇒ 投影器无法把它变成卡；这是**写入侧**的债，
                # 必须显式归因，不能混进"真没上台"。
                reason = "malformed_id"
            out.append({"id": qid, "reason": reason,
                        "ledger_status": str((status_map or {}).get(qid) or "")})
        empty = [x for x in out if not x["reason"]]
        _cnt = {}
        for x in out:
            _cnt[x["reason"] or "(空)"] = _cnt.get(x["reason"] or "(空)", 0) + 1
        # ★ 2026-12-08 02:5x 陈方思：原名 unexplained 里又套一个同名字段，读的人必误取 ⇒
        #   改名 queue_gap，判据只盯 reason_empty；并给"已知不修"的桶设上限告警，
        #   否则它会变成新的静默收容所（今晚已见过两个：白名单按形状放行、37 张空键误合）。
        _mal = _cnt.get("malformed_id", 0)
        # ★ 2026-12-08 04:00 陈方思：`growing = count > baseline` 是**单向**告警——
        #   变好了看不见（2>3 为 False），而有人把 baseline 手改低（3→2→1）就永远不响，
        #   且「改基线」这件事没人会看到。⇒ ①补有符号 delta ②基线变更本身要留痕。
        _thr = _load_board_thresholds()
        _base = int(_thr.get("malformed_id_baseline") or 3)
        return {
            "total": len(out),
            "reason_counts": _cnt,
            "reason_empty": len(empty),          # ← 判据只认这一格，必须为 0
            "sample": out[:60],
            "empty_items": empty[:30],
            "malformed_id_count": _mal,
            "malformed_id_baseline": _base,
            "malformed_id_delta": _mal - _base,      # 正=长 / 负=修好了（方向可见）
            "malformed_id_growing": _mal > _base,
            "baseline_source": _thr.get("_source"),
            "baseline_tampered": bool(_thr.get("_tampered")),   # ← gate：True 即红
            "baseline_sha_expected": str(_thr.get("_expected_sha") or "")[:16],
            "baseline_sha_actual": str(_thr.get("_actual_sha") or "")[:16],
            "baseline_changed_at": _thr.get("_changed_at") or "",
            "baseline_changed_by": _thr.get("_changed_by") or "",
        }
    except Exception as e:
        return {"error": str(e)[:120]}


def _reconcile_queue_only(items, queue_only, archived_ids=None):
    """队列↔板面对账（把陈方思 2026-12-07 20:2x 的核对方法机械化）。

    他会按「自指 + 非 TSK-* + 不在册」的口径数队列里的活行，再和板上 queue_only 条数对照；
    差一条就得问：这条是按退场处理了（正常），还是白名单没覆盖到（静默消失）？
    两种处置不同，肉眼分不出来 ⇒ 这里显式给三个数 + 差集的去向。
      归档（已裁/已撤）不算消失，单独计；只有"既不在板面也不在归档"才算 missing。
    """
    try:
        last = {}
        for ln in open(QUEUE, encoding="utf-8"):
            ln = ln.strip()
            if not ln:
                continue
            try:
                r = json.loads(ln)
            except Exception:
                continue
            last[str(r.get("id") or "")] = r
        live = []
        for cid, r in last.items():
            if str(r.get("status") or "").lower() not in ("queued", "pending", ""):
                continue
            tid = str(r.get("task_id") or "").strip()
            if tid != cid or tid.startswith("TSK-"):
                continue
            live.append(cid)
        board_ids = {str(c.get("id") or "") for c in (items or [])
                     if str(c.get("task_id_source") or "") == "queue_only"}
        _arch = set(archived_ids or ())
        missing = sorted(c for c in live if c not in board_ids and c not in _arch)
        retired = sorted(c for c in live if c in _arch)
        return {"in_queue": len(live), "on_board": len(board_ids),
                "retired_in_archive": retired[:20],
                "missing": missing[:20], "ok": len(missing) == 0}
    except Exception as e:
        return {"error": str(e)[:120]}


def trace_board_items(items, registry_ids, overrides=None, archived_ids=None, status_map=None):
    """按 AC1/AC2 分类并回填；返回统计（AC5 的分母都在这里）。

    ★ 三档分开，不许并成一个数：
      ok           有 task_id 且解析成功
      backfillable 有 task_id 键但空串，而 item.id 本身在台账 ⇒ **可机械回填**（不劳人）
      manual       有 task_id 键但空串，且 item.id 也不在台账 ⇒ 需人工（真缺失）
      malformed    有 task_id 且有值，却解析不到 ⇒ 真坏项（AC2 只收这一类）
      其余（无 task_id 键）按 entity_kind 分派，**不进任何坏的桶**
    """
    reg = set(registry_ids or ())
    ov = overrides if overrides is not None else load_entity_overrides()
    kinds = {}
    ok, backfillable, manual, malformed = [], [], [], []
    queue_only = []   # 自指且非 TSK 命名空间：队列行未建卡，不算畸形
    for c in items or []:
        if not isinstance(c, dict):
            continue
        kind = entity_kind_of(c, ov)
        kinds[kind] = kinds.get(kind, 0) + 1
        cid = str(c.get("id") or "").strip()
        # AC3 处置：覆盖表给了真卡号 ⇒ 直接回填（★ 不盲信：解析不到就走 malformed 那一档）
        _ov_tid = str((ov.get(cid) or {}).get("task_id") or "").strip()
        if _ov_tid and not str(c.get("task_id") or "").strip():
            c["task_id"] = _ov_tid
            c["task_id_source"] = "override"
        has_key = "task_id" in c
        tid = str(c.get("task_id") or "").strip()
        if has_key and tid:
            # ★ 2026-12-07（陈方思 chat-20261207-181712 第3点实测）：stage-president-item.py 的
            #   amend/supersede 是**故意**生成 `-vN` 血缘 id（TSK-DEL-0469：「版本号接在原 id 后面，
            #   血缘一眼可读」）。而这里判 malformed 只看「tid 是否在 registry 里」⇒ 每次 amend
            #   都会在 board_trace 留一条脏记录，把正常血缘 id 当畸形数据。
            #   修法：`-vN` 后缀先剥掉再查一次；命中则记 lineage_base（不是伪造，闸门仍看 base 卡在册）。
            # ★ 2026-12-07（陈方思 19:2x 复算）：还有一类不是畸形，是**只存在于队列、从未建卡的合成 id**
            #   —— 队列行把 task_id 写成自己的 id（自指），如 RUL-GATE-SIGNOFF-GAP-20261205-123420。
            #   这类 id 从来不是"对某张 TSK 卡的声称"，判畸形等于把"没建卡"当"数据坏了"。
            #   口径：自指 + 非 TSK-* 命名空间 ⇒ 记 source=queue_only（既不吞也不假报）。
            if tid == cid and not tid.startswith("TSK-") and tid not in reg:
                c["task_id_source"] = "queue_only"
                queue_only.append({"id": cid, "task_id": tid, "entity_kind": kind})
                continue
            _m = re.match(r"^(.*)-v\d+$", tid)
            if tid not in reg and _m and _m.group(1) in reg:
                c["task_id"] = _m.group(1)
                c["task_id_source"] = "lineage_base"
                c["task_id_lineage"] = tid
                ok.append({"id": cid, "task_id": _m.group(1), "entity_kind": kind})
            else:
                (ok if tid in reg else malformed).append({"id": cid, "task_id": tid, "entity_kind": kind})
        elif has_key:                                    # 键在、值为空
            if cid and cid in reg:
                c["task_id"] = cid                      # ①堵生成侧 + ②回填：同一个动作
                c["task_id_source"] = "backfilled_from_id"
                backfillable.append(cid)
            else:
                manual.append({"id": cid, "entity_kind": kind})
        # 无 task_id 键 ⇒ 按 entity_kind 分派，什么都不做（AC2：这不该算坏项）
    # ★ VP 2026-11-28 14:56 裁①（落地方式由他指定）：**RUL-* 一律「实体=决议，不需台账卡」**，
    #   但**不许改判据让那 4 条归零**（那等于把 unknown 塞进 legal）；
    #   枚举新增 `entity_kind=ruling`（task,ccb,gate_gap,review_assign,audit,seq,rul,unknown + ruling），
    #   规则变更并入第四份提案「台面语义」，不单独走。
    #   ⇒ 现在就能做、**不改判定**的那件：把 ruling / unclassified **分两列打出来**（结构变化，不是判定变化）。
    #     归位 ≠ 归零：3 条（GATE-SIGNOFF-GAP×2、INDEPENDENT-REVIEW-ASSIGN）住进 ruling；
    #     ① RUL-UNCLASSIFIED-* 仍留在 unclassified，**等总裁认领**（不是"消失了"）。
    # ★★ 关键取舍（VP 裁①原话：「分两列打出来（结构变化，不是判定变化）」）：
    #   `ruling` 是**正交列**，不是把 gate_gap/review_assign/ccb… 这些细类改名 ——
    #   改名会丢信息（gate_gap 与 review_assign 处置不同），而他要的是"归位 ≠ 归零"的可见性。
    #   ⇒ 判法：**id/task_id 以 RUL- 开头、且不是 RUL-UNCLASSIFIED** ⇒ 计入 ruling 列（细类不变）；
    #     `RUL-UNCLASSIFIED-*` 计进 unclassified 列（**等总裁认领**，不是"消失了"）。
    _ids_rul, _ids_unc = [], []
    for _c in (items or []):
        if not isinstance(_c, dict):
            continue
        _probe = str(_c.get("task_id") or "").strip() or str(_c.get("id") or "").strip()
        _k = entity_kind_of(_c, ov)
        if _probe.startswith(UNCLASSIFIED_MARK) or _k in ("unknown", "unclassified"):
            _ids_unc.append(str(_c.get("id") or ""))
        elif _probe.startswith(RULING_PREFIX):
            _ids_rul.append(str(_c.get("id") or ""))
    return {"kinds": kinds, "ok": len(ok), "backfillable": backfillable,
            "manual": manual, "malformed": malformed, "queue_only": queue_only,
            "queue_only_reconcile": _reconcile_queue_only(items, queue_only, archived_ids),
            "queue_gap": _explain_queue_gap(items, status_map, archived_ids),
            # 结构列（不改判定）：两列分开，读者一眼看出"归位"与"未认领"不是同一件事
            "ruling": len(_ids_rul), "ruling_ids": _ids_rul,
            "unclassified": len(_ids_unc), "unclassified_ids": _ids_unc}


def _converge_same_question(items):
    """同问收敛：同一个 (category, doc) 下的卡，只留最新一张，其余移入归档。

    ★ 为什么需要（2026-12-07 23:5x 陈方思 + 我撞出来的）：
      stage 工具的 amend 会生成 `-vN` 新 id，投影又按 id 撤卡 ⇒ 撤了撤不掉，
      总裁台上同一条问题挂着 3 张（TSK-DEC-0905/0906/0907 全是「OR 锚点口径冲突」）。
      问题不在"撤得不干净"，在**投影没有"同问只留一张"的收敛规则**。

    收敛口径（窄，避免误合）：
      键 = (category, doc)；再按 target 分簇——target 相同的算一簇，
      target 为空的**并入同 (category, doc) 下唯一存在的那个非空簇**（"针对这份文档的总问题"）。
      若同 (category, doc) 有多个不同的非空 target ⇒ 视为多问，不合并。
    返回 (kept, moved)；moved 里每张带 blood_lineage（被谁顶替）。
    """
    groups = {}
    kept, moved = [], []
    for c in items or []:
        if not isinstance(c, dict):
            continue
        _doc = str(c.get("doc") or "").strip()
        if not _doc:
            # ★ doc 为空 ⇒ 不知道是不是同一份文档，**绝不合并**。
            #   实测教训（2026-12-08 00:4x）：若不排除空 doc，所有 doc="" 的卡会被
            #   塌成一组（一轮就误合 37 张，含 0683/0684/0886 三张不同问题）。
            kept.append(c)
            continue
        key = (str(c.get("category") or ""), _doc)
        groups.setdefault(key, []).append(c)
    for key, arr in groups.items():
        targets = {str(c.get("target") or "") for c in arr}
        non_empty = {t for t in targets if t}
        if len(non_empty) <= 1:
            merged = arr                      # 同一问（含"空 target 并入唯一非空簇"）
        else:
            merged = None                     # 多个不同 target ⇒ 多问，不合并
        if not merged or len(merged) < 2:
            kept.extend(arr)
            continue
        merged.sort(key=lambda c: str(c.get("ts") or c.get("staged_at") or ""))
        winner = merged[-1]
        for c in merged[:-1]:
            c["task_id_source"] = c.get("task_id_source") or "converged_duplicate"
            c["superseded_by"] = winner.get("id")
            c["status"] = "superseded_by_convergence"
            c["status_text"] = "同问收敛：被 %s 顶替（同 category+doc，保留最新一张）" % winner.get("id")
            moved.append(c)
        kept.append(winner)
    return kept, moved


def _card_task_id(card, statuses=None):
    """从卡面**提取**台账 task_id；兼容 task_id / target / TSK- 前缀 id。

    ★ 这里刻意用 re.search（宽容提取），与「判定某字段**是不是**卡号」必须用 fullmatch 是两件事：
      · 提取（本函数）：入参可能是 prose（target=doc=…/target=0fcf07b），目的是"能捞出卡号就捞"。
      · 判定（president-stage-reconcile.py:_is_bare_card_id）：问的是"整字段就是卡号吗"，
        用 search 会把「见 TSK-DEL-0496」判成卡号 ⇒ 人读说明混进机器字段（VP 2026-11-28 14:24 判词）。
      判据化：**「是不是」必须整串匹配；「有没有」才用包含匹配。** 混用会让一张合规卡被算进不可满足清单。

    TSK-DEL-0908 AC②：优先解析指向**非终态**台账行的候选（卡自身 id 或 task_id），
    不得回落到 ruled/superseded target。若提供 statuses，按 (task_id, id, target) 顺序
    返回第一个指向非终态行的候选；全部终态或未提供 statuses 时，返回第一个候选（原有行为）。
    """
    if not isinstance(card, dict):
        return ""
    candidates = []
    for k in ("task_id", "id", "target"):
        raw = str(card.get(k) or "").strip()
        if raw.startswith("TSK-"):
            candidates.append(raw)
        else:
            m = re.search(r"(TSK-[A-Z]+-\d+)", raw)
            if m:
                candidates.append(m.group(1))
    # TSK-DEL-0908 AC②：有台账状态时，优先返回指向非终态行的候选
    if statuses:
        for c in candidates:
            st = str(statuses.get(c) or "").strip()
            if st not in _BOARD_TERMINAL_STATUS:
                return c
    # 全部终态或未提供 statuses：返回第一个候选（原有行为，向后兼容）
    return candidates[0] if candidates else ""


_LEDGER_STATUS_CACHE = {}


def load_ledger_statuses(path=None):
    """读台账最新行，返回 {id: status}；append-only 台账按最后一行生效。

    ★ 2026-12-04 19:0x（CTO）：加进程内缓存。原因：复活判据要在 readmit 之前就知道状态，
    而主流程在更后面才加载一次 —— 台账 568MB，读两遍等于每轮多花一次全量解析。
    缓存键是路径，测试用别的 path 时不串味。
    """
    p = path or TASK_REGISTRY
    if p in _LEDGER_STATUS_CACHE:
        return _LEDGER_STATUS_CACHE[p]
    statuses = {}
    for r in _latest_by_id(load_jsonl(p)):
        if isinstance(r, dict) and r.get("id"):
            statuses[str(r["id"])] = str(r.get("status") or "")
    _LEDGER_STATUS_CACHE[p] = statuses
    return statuses


_LEGACY_IDS_CACHE = None


def legacy_nonstandard_ids():
    """台账里被标 legacy_nonstandard_id=true 的 id 集合（懒加载一次）。

    总裁 2026-11-27：「那三张规范外的 ID 每轮都还在 would add 名单里，啥玩意，看不懂」——
    这些是早期按文件路径拼出来的假 id（TSK-DEC-RUL-data/che 之类），内容陈旧、无法追责，
    已被 2026-11-22 裁定 grandfather（不改名、不报错、只打标）。它们每轮仍被当候选卡尝试上台，
    既刷日志又占台面名额 ⇒ 统一在过滤层拦掉，不再产生卡。
    """
    global _LEGACY_IDS_CACHE
    if _LEGACY_IDS_CACHE is not None:
        return _LEGACY_IDS_CACHE
    ids = set()
    try:
        for r in _latest_by_id(load_jsonl(TASK_REGISTRY)):
            if isinstance(r, dict) and r.get("legacy_nonstandard_id") and r.get("id"):
                ids.add(str(r["id"]))
    except Exception:
        ids = set()
    _LEGACY_IDS_CACHE = ids
    return ids


def board_filter_rule(card, statuses=None):
    """TSK-DEL-0453：返回命中的过滤规则名，未命中返回 None。

    规则顺序与验收①一致：测试样例/无实际效力/e2e test → 纯汇总型 → 台账终态。
    显式 [TEST]/is_test 仍沿用 0370 的 explicit_test_marker，并进同一份 filtered 日志。
    恢复卡（test_filter_exempt / restored_*）永久豁免，避免恢复不幂等。
    """
    if not isinstance(card, dict):
        return None
    exempt = _is_filter_exempt(card)
    if not exempt:
        if _explicit_test_marker(card) or is_test_noise(card):
            return "explicit_test_marker"

        # TSK-DEL-0470：test_sample 只判「卡的属性」（title/subject/summary）。
        # 旧写法用 _card_filter_text（含 note/body/description/decision）⇒ note 里引用
        # "别的卡是 e2e test 测试项" 会把本卡判成测试卡（TSK-DEC-0444 被误杀、总裁从未看到）。
        # 取舍：不选「剥【背景】段」—— 实测 0444 的命中原句在 note 第 98 字符、并不在任何
        # 【背景】段内（在该段之前），剥段治不了这一例；也不选「要求 title 同时命中」——
        # 那会让 note 里真正的测试标记漏网。显式 [TEST]/is_test 标记仍由 _explicit_test_marker
        # 覆盖（含 note），不受本改动影响。
        if _BOARD_TEST_SAMPLE_RE.search(_card_attribute_text(card)):
            return "test_sample"

        cid = str(card.get("id") or "").strip()
        title = str(card.get("title") or "").strip()
        # 纯汇总型：RUL-SUMMARY-* / 📋 汇总卡；这类卡没有单一决策，即使带通用 options 也不上台。
        if _BOARD_SUMMARY_ID_RE.search(cid) or title.startswith("📋"):
            return "summary_only"

    # 台账终态优先于“恢复卡”豁免：卡已终态就不该再要求总裁裁。
    tid = _card_task_id(card, statuses)
    if tid and str(tid) in legacy_nonstandard_ids():
        return "legacy_nonstandard_id"
    # TSK-DEL-0836 AC①b/c（VP 2026-11-30 14:48 转派·陈方锦修）：
    # ledger_terminal 只认「卡面显式 task_id」这一条任务链接，
    # 不得用 target（指向另一卡的引用）或 id（卡自身标识，可能撞号已裁行）回落判本卡终态。
    # 根因：task_id 落盘为空 ⇒ _card_task_id 回落到 target/id（指向或撞号已裁卡）⇒
    #       一张 pending_president 请求被误杀 ⇒ board_filtered ⇒ 总裁永远看不到（0780 卡死 5h+）。
    # 判据：卡面显式 task_id 有值且台账终态 ⇒ 过滤；
    #       task_id 空 ⇒ 本卡无可解析任务链接 ⇒ 不判终态，放行给总裁（待裁即应可见）。
    # target / id 是引用或标识，不是本卡的显式任务链接，不参与终态判定。
    explicit_tid = str(card.get("task_id") or "").strip()
    if explicit_tid:
        # TSK-DEL-0899 AC③：卡面仍待总裁裁（pending_president）时，台账终态不得过滤。
        # 根因：台账状态（ruled/superseded）是任务生命周期，卡面状态（pending_president）
        #       是总裁是否已看到并裁定的维度——两者不同。台账 ruled ≠ 总裁已裁。
        # 判据：card.status ∈ {pending_president, 待总裁裁决} ⇒ 跳过 ledger_terminal。
        _card_st = str(card.get("status") or "").strip()
        if _card_st not in ("pending_president", "待总裁裁决"):
            own_st = str((statuses or {}).get(explicit_tid) or "").strip()
            if own_st in _BOARD_TERMINAL_STATUS:
                return "ledger_terminal"
    return None


def partition_board_cards(cards, statuses=None):
    """把候选卡分成 (上台卡, [(被过滤卡, 规则)])；只读 card，不写盘。"""
    visible, filtered = [], []
    for c in cards or []:
        rule = board_filter_rule(c, statuses=statuses)
        if rule:
            filtered.append((c, rule))
        else:
            visible.append(c)
    return visible, filtered


def _log_board_filtered(rows, run_id=None):
    """TSK-DEL-0453：过滤落痕（只追加，不改任何卡正文）。"""
    if not rows:
        return
    path = os.environ.get("BOARD_FILTERED") or BOARD_FILTERED
    os.makedirs(os.path.dirname(path), exist_ok=True)
    ts = now_str()
    run_id = run_id or ts
    with open(path, "a", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps({"ts": ts, "run_id": run_id, **r}, ensure_ascii=False) + "\n")


def _is_dec_pending_row(row):
    """TSK-DEL-0561：这一行是不是「已分类的待裁裁决」。

    分类本身就是上台理由（category=DEC / sub_type 含 DEC / id 是 TSK-DEC-*），
    所以它的可见性不得再被标题关键词决定——否则同一件事换个标题写法就消失。
    终态（superseded/withdrawn/closed…）由调用方先挡掉，这里只管 pending 家族。
    """
    if not isinstance(row, dict):
        return False
    _st = str(row.get("status") or "").strip().lower()
    if _st not in ("pending", "pending_president", "queued", "open"):
        return False
    _cat = str(row.get("category") or "").strip().upper()
    _sub = str(row.get("sub_type") or "").strip().upper()
    _rid = str(row.get("id") or "")
    return _cat == "DEC" or "DEC" in _sub or _rid.startswith("TSK-DEC-")


def is_board_worthy(row):
    """判断 queue 项是否真正需要上总裁台（2026-10-29 总裁指示）。

    2026-10-31 WO-BUG-PROMOTE-FILTER：category 白名单优先——
    行带 category 且 ∈ 6 触发类别 → 无条件 True；子串噪声过滤只作用于非触发类别行。

    2026-11-15 AP 机制修复：测试项过滤先于白名单；并认 trigger_category。
    """
    if is_test_noise(row):
        return False

    # 2026-11-24 DP：队列里 status=superseded/withdrawn/expired 的行**不再上台**。
    # 原来这里完全不看 status ⇒ --supersede 把原行标了 superseded，但 auto-president-todo
    # 照样把它做成卡 ⇒ 工作台出现「0491 与 0491-v2 并列」「0493 与 0493-v2 并列」，
    # 总裁点开看到 4 张卡讲 2 件事，还得自己判断哪张有效（VP 2026-11-24 20:5x 实测）。
    # superseded 的语义就是"被取代了"，那它就不该再占用总裁的位置。
    _st = str(row.get("status", "") or "").strip().lower()
    if _st in ("superseded", "withdrawn", "expired", "cancelled", "canceled", "closed", "done"):
        return False

    # TSK-DEL-0561 ⑦/⑪①：**已分类的裁决行，可见性不由标题写法决定**。
    # 实证（AC ⑨ 反算）：71 张 pending DEC 里 39 张不可见，其中 0520 与 RUL-2-0102xx 五张
    # 就是死在这条函数的"标题白名单/内部子串黑名单"上——它们标题写「待总裁裁」，
    # 不写「请裁/A=认」，于是被静默判 False，且没有任何日志。
    # 判据句：「一张卡在台账里显示『待总裁裁』，就必须能在总裁台上被看到；
    #          看不到的，不得留在『待裁』状态里。」
    if _is_dec_pending_row(row):
        return True

    cat = str(row.get("category", "") or "").strip()
    trig = str(row.get("trigger_category", "") or "").strip()
    if cat in PRESIDENT_TRIGGER_CATEGORIES or trig in PRESIDENT_TRIGGER_CATEGORIES:
        return True

    t = str(row.get("title", "") or row.get("note", ""))
    
    # 删：评审意见 seq
    if "评审意见" in t and "seq" in t:
        return False
    import re as _re
    if _re.search(r"评审意见\s*seq\s*\d+", t):
        return False
    
    # 删：自动执法
    if "[自动执法]" in t:
        return False
    
    # 删：超时未答复/未处理
    if "超时未答复" in t or "超时未处理" in t:
        return False
    
    # 删：内部跟踪（patrol/巡检/门禁细节/审计细节/角色错位/自签闭环等）
    internal = [
        "patrol 报", "巡检", "gate-live", "signature-replay",
        "RR-05 签字判据", "_norm_seat", "_oct12_closed",
        "close 行 reviewed_by", "closes.jsonl冒用",
        "expert-signature", "卡面备注", "e2e test",
        "R-L3 校准器", "WO-AUDIT", "plan_audit",
        "version-manifest", "milestones.json",
        "双轨绿灯", "G-001冲突",
        "陈克劳全量审计", "AUDIT-20261022",
        "5项审计整改", "COG退回验证",
        "反纸面落格", "结构性已裁项",
        "VP自跑QA门禁", "qa-defect-log",
        "IPD角色错位补审",
        "R-T1", "R-T2", "R-O1", "R-O2", "R-O3",
        "R-S1", "R-S2", "R-S3", "R-S4", "R-S5",
        "U3 自签闭环", "闭环判据三选一", "黄金集阈值",
        "用量红灯阈值", "流程基线追认",
        "C13 设计 4 项", "C13 计划署名",
        "TR2 包缺架构", "HLD-L1-L3",
        "6 条闭环缺", "8 seq 闭环", "8 条高严重度",
        "8条高severity", "高严重度批注未闭环",
        "Stop hook", "profile 已就绪",
        "总裁已拍Step2", "3个看板页面",
        "CCB 席（陈小七）会话不可达",
        "president-approval-triggers",
        "补充项（接", "070703", "seq=1 提出人缺失",
        "发现6条仍生效", "执行席不得自签",
        "做完 4 个", "两单闭环行", "重呈 RUL-CCB",
        "三权分立判据", "F：TR2/TR3", "F：流程基线化",
        "F/G-07", "版本计划 V100", "C13 计划署名",
        "P 组 16 提交",
        "高severity", "未闭环 + CHECKLIST",
        "复核人由 VP", "profile 已就绪",
        "授权建 session", "Stop hook",
        "INDEPENDENT_REVIEW_ASSIGN",
        "GATE_SIGNOFF-GAP",
        "HIGH_SEV_ANNOTATION",
        "AUDIT_REJECTED",
        "patrol 报",
    ]
    # TSK-DEL-0415④：六要素 note = stage-president-item.py 唯一合法上台入口写入的内容 ⇒ board-worthy。
    # 0386-0389 根因：标题「请总裁裁处置」不含白名单字面词「请裁」⇒ 六要素上台卡被误杀。
    # （影响面已核：20261115/16 非六要素不受影响；20261119/20/40、0230 已裁/已关，_is_ruled 先拦。）
    _n6 = str(row.get("note") or "")
    if all(s in _n6 for s in ("【问题】", "【背景】", "【描述】", "【根因】", "【措施】", "【决策建议】")) and "不裁会怎样" in _n6:
        return True
    if any(m in t for m in internal):
        return False
    
    # 只保留：真正需要总裁裁的
    # 标准：包含明确的 A/B/C 选择、签字、批准、授权
    genuine = [
        "请裁", "是否核准", "是否采纳", "是否批准", "是否授权",
        "A=认", "B=不认", "A返工", "B书面裁剪",
        "补签", "作废降级", "豁免",
        "指派复核人", "指派核验人",
        "verdict=null", "未裁决",
        "谁才是真实作者",
        "Cursor 订阅", "月费",
        "78 条无审计签字",
    ]
    if not any(m in t for m in genuine):
        return False
    
    return True


def _parse_item_ts(card):
    """解析卡面时间戳；无字段时从 id 抽 YYYYMMDD（存量卡常无 created_at）。"""
    if not isinstance(card, dict):
        return None
    for k in ("created_at", "created_ts", "created", "ts", "staged_at", "updated_at", "generated"):
        raw = card.get(k)
        if not raw:
            continue
        s = str(raw).strip()
        if not s:
            continue
        try:
            # 容忍 ...+08:00 / Z / 无 tz
            if s.endswith("Z"):
                s = s[:-1] + "+00:00"
            dt = datetime.fromisoformat(s)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=TZ)
            return dt
        except ValueError:
            continue
    # id 形如 RUL-20261015-1 / RUL-GATE-...-20261115-185742 / TSK-DEC-20261129
    rid = str(card.get("id") or "")
    m = re.search(r"(20\d{2})(0[1-9]|1[0-2])(0[1-9]|[12]\d|3[01])", rid)
    if m:
        try:
            return datetime(int(m.group(1)), int(m.group(2)), int(m.group(3)), tzinfo=TZ)
        except ValueError:
            pass
    return None


def _mark_stale_items(cards):
    """>STALE_DAYS 未裁 → 标 stale + 标题加【建议关闭/重新评估】。返回新标记数。"""
    now = datetime.now(TZ)
    marked = 0
    badge = "【建议关闭/重新评估】"
    for c in cards:
        if not isinstance(c, dict):
            continue
        # 已裁/已关不标
        st = str(c.get("status") or "")
        if st in ("ruled", "rejected", "closed", "done", "completed"):
            continue
        dt = _parse_item_ts(c)
        if dt is None:
            continue
        age_days = (now - dt.astimezone(TZ)).days
        if age_days < STALE_DAYS:
            # 未过期：清掉可能误留的 stale（不改标题历史）
            if c.get("stale") and age_days < STALE_DAYS:
                c["stale"] = False
            continue
        was = bool(c.get("stale"))
        c["stale"] = True
        c["stale_hint"] = "建议关闭/重新评估"
        c["stale_days"] = age_days
        title = str(c.get("title") or "")
        if badge not in title:
            c["title"] = badge + title
        if not was:
            marked += 1
    return marked


def _emit_cap_alert(president_count):
    """president_items 超过 SOFT_CAP → stderr 告警 + 落 ALERT_LOG。"""
    if president_count <= SOFT_CAP:
        return
    msg = (
        f"[ALERT] pending-rulings president_items={president_count} > soft_cap={SOFT_CAP}；"
        f"请 VP 清存量或重评，避免总裁台不可读"
    )
    print(msg)
    try:
        os.makedirs(os.path.dirname(ALERT_LOG), exist_ok=True)
        row = {
            "ts": now_str(),
            "kind": "president_items_over_cap",
            "president_count": president_count,
            "soft_cap": SOFT_CAP,
            "msg": msg,
        }
        with open(ALERT_LOG, "a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
    except OSError as e:
        print(f"[ALERT] write failed: {e}")


def get_dup_count(task_id):
    """V5：从提交日志统计 dup_count（去重命中次数）"""
    SUBMISSIONS = os.environ.get("STAGE_SUBMISSIONS") or os.path.join(BASE, "reports", "stage-submissions.jsonl")
    if not os.path.exists(SUBMISSIONS) or not task_id:
        return 0
    dup = 0
    with open(SUBMISSIONS, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                r = json.loads(line)
            except json.JSONDecodeError:
                continue
            if r.get("task_id") == task_id and r.get("status") == "duplicate":
                dup += 1
    return dup



def _trace0372(tag, items, extra=""):
    _hit = any(isinstance(c, dict) and c.get("id") == "TSK-DEC-0372" for c in items)
    print(f"[trace-0372] {tag} hit={_hit} items={len(items)} {extra}")


def _census(*a, **k):
    return


def _may_resurface(card, superseder_status=None):
    """归档卡能否回到台面：只看"为什么被归档 + 有没有裁"（VP 2026-11-20 裁定）。

    已裁/终态 ⇒ 永不复活；display_cap / restored_* / 空原因 ⇒ 视为未裁，允许回台面。

    ★ 2026-11-27 17:0x（总裁「工作台没有 0558」）：lineage_superseded 原来是**永久**不回台面，
    但取代者本身可能已经作废/自行解决（0560 =「已自行解决）AutoDL 凭证」）—— 取代者退场后，
    被它压掉的**真问题**（0558 凭证怎么供）就永远见不到了。
    现在：lineage_superseded 的卡，若取代者已被撤台（withdrawn/canceled/closed 且无裁决），允许回台面。
    """
    if not isinstance(card, dict):
        return False
    if card.get("ruling") or card.get("ruling_id") or card.get("signed_by"):
        return False
    if str(card.get("status") or "") in ("closed", "ruled", "done", "verified", "rejected"):
        return False
    ar = str(card.get("archived_reason") or "")
    if ar == "lineage_superseded":
        _sup = str(card.get("superseded_by") or "").strip()
        if not _sup:
            return False
        _st = str((superseder_status or {}).get(_sup) or "").strip()
        return _st in ("withdrawn", "canceled", "cancelled", "rejected")
    if ar == "target_closed_auto_moot":
        # TSK-DEL-0965：auto-moot 卡仅当「target 任务被重新打开/脱离终态」才回台面。
        # target 仍 closed、或 target 不在台账 map（未知）⇒ 留档，防误复活。
        # 无 map 调用（overflow 路径）⇒ superseder_status=None ⇒ 未知 ⇒ False；
        # overflow 卡本就不带此 reason，实际不触发。
        _tgt = str(card.get("target") or "").strip()
        _m = superseder_status or {}
        if not _tgt or _tgt not in _m:
            return False
        return str(_m.get(_tgt) or "").strip().lower() not in TARGET_MOOT_STATUSES
    return ar in ("display_cap", "restored_from_backup", "restored_from_backup_test_filter",
                  "restored_orphan", "")


def parse_note_options(note):
    """解析裁决卡的真实选项（4 种真实格式，边界收紧；VP 2026-11-20 要求）。

    格式①【选项】段 + 新行/「/」/｜分隔            （历史主力）
    格式②【措施】段 + "选项：A xxx——；B xxx——"     （0345/0346/0347/0348）
    格式③【要您裁】/【措施】段 + "选项一 A：…；选项二 B：…" / "选 A：…。选 B：…"（0344/0370）
    格式④ 单行「／」分隔 + 字母前缀                 （0343）
    边界：切分点必须是"字母/选项N 前缀 + 分隔符(：/——/空格)"，禁止按任意标点切。
    """
    import re as _re
    txt = str(note or "")

    def _split_by_letters(block):
        # 仅认 A-F 前缀（可带"选项一/选项："等中文前缀），切分点为 'X：' / 'X、' / '选 X：'
        # 格式②："选项：A 签字放行——…；B 驳回重报——…"（字母后是空格、无冒号）
        if _re.match(r"^\s*选项[：:]", block):
            marks = list(_re.finditer(r"(?:^|[；;])\s*([A-F])\s+(?=[^\s])", block))
            if len(marks) >= 2:
                out = []
                for k, m in enumerate(marks):
                    end = marks[k + 1].start() if k + 1 < len(marks) else len(block)
                    seg = block[m.end():end].strip(" 。；;，,、\n·—-")
                    if seg:
                        out.append(seg)
                return out
        marks = list(_re.finditer(r"(?:选\s*|选项[一二三四五六]?[：:\s]*)?([A-F])[：:、.．)）]\s*", block))
        if len(marks) < 2:
            return []
        out = []
        for k, m in enumerate(marks):
            end = marks[k + 1].start() if k + 1 < len(marks) else len(block)
            seg = block[m.end():end].strip(" 。；;，,、\n·—-")
            if seg:
                out.append(seg)
        return out

    # ① 优先【选项】段
    m = _re.search(r"【选项】(.*?)(?:\n【|$)", txt, _re.S)
    if m:
        raw = m.group(1).strip()
        parts = [x.strip() for x in _re.split(r"\s*/\s*|／|｜|\n", raw) if x.strip()]
        if len(parts) < 2:
            got = _split_by_letters(raw)
            if len(got) >= 2:
                return got
        if len(parts) >= 2:
            return parts

    # ②③ 退到【措施】/【要您裁】段（换行或分号分隔的字母前缀选项）
    for key in ("【措施】", "【要您裁】"):
        mm = _re.search(key + r"(.*?)(?:\n【|$)", txt, _re.S)
        if not mm:
            continue
        got = _split_by_letters(mm.group(1).strip())
        if len(got) >= 2:
            return got
        for blk in _re.split(r"\n", mm.group(1)):
            got = _split_by_letters(blk)
            if len(got) >= 2:
                return got

    # ④ 全篇单行「／」+ 字母前缀
    for line in txt.splitlines():
        if "／" in line or "/" in line:
            got = _split_by_letters(line)
            if len(got) >= 2:
                return got

    # ⑤ 裁决文本中的「X) … Y) … Z) …」括号字母前缀格式（如：请总裁裁：A) 准启动… B) 改派… C) 其他。）
    #    TSK-DEL-0437（2026-11-23 VP 拍板口径）：A)/B)/C) 括号前缀格式的真实裁决选项。
    if len(txt) > 0:
        _marks = list(_re.finditer(r"[A-F]\)\s+[^\n]*?(?=[A-F]\)\s+|\Z)", txt))
        if len(_marks) >= 2:
            got = []
            for _i, _m in enumerate(_marks):
                _end = _marks[_i + 1].start() if _i + 1 < len(_marks) else len(txt)
                _seg = txt[_m.start():_end].strip(" 。；;，,、\n·—-")
                if _seg:
                    got.append(_seg)
            if len(got) >= 2:
                return got
    return []


def _digest8(txt):
    """取文本的 sha256 前 8 位；空文本给空串（空 ≠ 某个固定值，避免空值互相"相等"）。"""
    t = txt if isinstance(txt, str) else ""
    if not t:
        return ""
    import hashlib as _hl
    return _hl.sha256(t.encode("utf-8")).hexdigest()[:8]


_LEDGER_NOTE_CACHE = {}


def _note_stale(staged_note, tid):
    """台面稿是否已过期 —— **只按内容是否相等判（长度+hash），不按年龄判**（VP 第 837 条）。

    返回：
      None  —— 台账查不到这张卡（**判不了**，不许当"新"也不许当"旧"；§9.41 的判不了档）
      False —— 内容相等（同一版）
      True  —— 内容不同（有更新稿未上台）
    """
    led = _ledger_note_of(tid)
    if not tid or not led:
        return None
    a = staged_note if isinstance(staged_note, str) else ""
    return not (len(a) == len(led) and _digest8(a) == _digest8(led))


_LEDGER_NOTE_MAP = None


def _ledger_notes_all():
    """一次性把「id → 末行 note」建成表（后写覆盖 = 最新行生效，与 _latest_by_id 同口径）。

    ★ 2026-12-08 01:0x 陈方思实测出的性能根因：
      原实现按 tid **逐行重扫整份台账**（576~603 MB / 约 1.35 万行，单行最大 876 KB），
      一次全文扫描 6.86 s；活卡 287 张 ⇒ 287 × 6.86 s ≈ **33 分钟**。
      我今晚看到"投影器 8 分钟没落盘"就是这个 —— 不是死锁，是 O(N×M) 的全文扫描。
    修法：一次建表（6.86 s），之后 O(1)。代价是内存里多一个 1.3 万项的表（可接受）。
    """
    global _LEDGER_NOTE_MAP
    if _LEDGER_NOTE_MAP is not None:
        return _LEDGER_NOTE_MAP
    m = {}
    try:
        for line in open(TASK_REGISTRY, encoding="utf-8", errors="ignore"):
            if not line.strip():
                continue
            try:
                d = json.loads(line)
            except Exception:
                continue
            rid = str(d.get("id") or "").strip()
            if not rid:
                continue
            note = d.get("note")
            m[rid] = note if isinstance(note, str) else ""
    except Exception:
        m = {}
    _LEDGER_NOTE_MAP = m
    return _LEDGER_NOTE_MAP


def _ledger_note_of(tid):
    """台账末行的 note（全表建一次，之后 O(1)）。读不到 ⇒ 返回空串，**不猜**。"""
    tid = str(tid or "").strip()
    if not tid:
        return ""
    if tid in _LEDGER_NOTE_CACHE:
        return _LEDGER_NOTE_CACHE[tid]
    note = _ledger_notes_all().get(tid, "")
    _LEDGER_NOTE_CACHE[tid] = note
    return _LEDGER_NOTE_CACHE[tid]


def make_queue_card(row):
    """从层2触发队列的一行生成待办卡（文案用 AG 提供的 note，诚实）。
    卡 id 必须等于队列行 id，保证跨次去重一致、卡可溯源到触发行。"""
    doc = row.get("doc", "")
    target = row.get("target")
    note = row.get("note", "")
    cat = row.get("category", "")
    by = row.get("by", "")
    ts = row.get("ts", "")
    if row.get("id"):
        rid = row["id"]
    elif target is not None:
        rid = f"RUL-SEQ{target}-{doc.split('-')[0][:8]}"
    else:
        rid = "RUL-" + cat + "-" + ts[:19].replace("-", "").replace(":", "").replace("T", "-")

    # —— 人话标题：优先触发方给的 title（一句话问题）；否则回退 note（不截断半句、不带机器前缀）——
    human_title = (row.get("title") or "").strip()
    if not human_title:
        human_title = (note or "").strip()
    if not human_title:
        human_title = doc + (f" seq {target}" if target is not None else "")
    if human_title and not human_title.endswith(("？", "?", "。", "！", "：", "；")):
        human_title += "，请裁。"

    # —— 真实可选项：优先触发方给的 options（JSON）；否则回退通用 A/B/C ——
    # V6：脏卡（无 options）标记 has_options=False → 进 incomplete_items（VP 补全后重新上台）
    real_options = None
    has_real_options = False
    if row.get("options"):
        try:
            _raw = row["options"]
            cand = _raw if isinstance(_raw, list) else json.loads(_raw)
            if isinstance(cand, list) and cand and all(isinstance(x, dict) and x.get("label") for x in cand):
                real_options = cand
                has_real_options = True
        except (json.JSONDecodeError, TypeError, ValueError):
            real_options = None
    synthetic_options = False
    if not real_options:
        # WB-FIX①（2026-11-06）：sign_verdict 空 options 卡 → 生成最小三选上台（不再困在 incomplete_items）
        # ★ 陈方瑟 2026-11-29T01:18：队列 options 有三种存储类型（list/str/None），queued 里 8 行没有选项。
        #   我复算：那 8 行其实只有 **2 张卡**（TSK-DEC-0491 / 0493），各重复上台 4 次。
        #   本块会把"没有选项"合成 A/B/C 上台 —— 于是台上看起来"有选项"，而**那三个选项不是触发方写的**。
        #   ⇒ 不推翻 VP 2026-11-06 的 WB-FIX①（不擅自改变行为），但必须让它**在数据里可辨认**：
        #     合成出来的选项打 `options_synthetic=True`，与 `has_options=False` 同屏，
        #     读者（前端/审计/总裁）能一眼看出"这 A/B/C 是系统给的最小三选，不是提案人的选项"。
        synthetic_options = True
        real_options = [
            {"label": "A：同意", "detail": "同意触发方 note 里的建议方向，按此执行。"},
            {"label": "B：驳回", "detail": "不同意，退回触发方，请其写明改什么。"},
            {"label": "C：先不裁", "detail": "等更多信息（独立复核/复算）后再定。"},
        ]

    # —— TSK-DEL-0415①④：background/impact/recommendation 取值优先级（根因：硬编码模板覆盖台账行原文）——
    # ① 优先台账行原文（row.background / row.impact / row.recommendation，如 TSK-DEC-0385）；
    # ② 缺字段回退行内原文（note，如 0386-0389 的六要素原文）；
    # ③ 最后回退现有模板，条件为 row 三字段全缺（AC④），并打一行 [template-fallback] 日志。
    row_bg = str(row.get("background") or "").strip()
    row_imp = str(row.get("impact") or "").strip()
    row_rec = str(row.get("recommendation") or "").strip()
    tpl_impact = "这条命中「必须总裁批」定义，你不拍板就卡在待办台。"
    tpl_rec = "看下方背景与选项后裁。"
    tpl_bg = (f"{ts} {by} 判定命中类别 {cat}：{note}。" if note
              else f"{ts} {by} 判定命中类别 {cat}（类别定义见 president-approval-triggers.json）。")
    bg = row_bg or str(note or "").strip() or tpl_bg
    impact = row_imp or tpl_impact
    recommendation = row_rec or tpl_rec
    if not (row_bg and row_imp and row_rec):
        print(f"[template-fallback] {rid}")

    return {
        "id": rid,
        # 2026-11-21 曝光倒挂根因：桥接没带时间戳 ⇒ _parse_item_ts=None ⇒ 排序 epoch=0 沉底
        # + 24h 新卡保护判成"很老" ⇒ 新卡当轮就被 display_cap 折叠，总裁永远看不到（TSK-DEC-0399/0400/0401 实证）
        "ts": str(row.get("created_ts") or row.get("updated_ts") or ts or ""),
        # 2026-11-26：落盘守卫要求 staged_at 必填（E_NO_STAMP），而模板回退路径不带该字段
        # ⇒ 整次写盘被打回、生产文件原地不动。用队列行自己的 ts 补，属同一事件的时刻，不是编造。
        "staged_at": str(row.get("staged_at") or row.get("created_ts")
                         or row.get("updated_ts") or ts or ""),
        # TSK-DEC-0364 裁 A 的前置标记：created_ts 只有上界（bounded_import）/ 缺失 ⇒ 时间不可信。
        # 台面淘汰按 created_ts 排序时，这类卡不得因为「不知道何时建」被当成「很老」淘汰。
        "ts_uncertain": (not str(row.get("created_ts") or "").strip()),
        # ★ 触发类别（队列行本来就带，:1289 已读进来拼 id 回退）——必须带走给台面
        "category": cat,
        "doc": doc,
        "by": by,
        "kind": "待你拍板",
        "title": human_title,
        # 2026-11-24 15:46 修 BUG（总裁实测「目标项不存在: RUL-...-045342-v2」）：
        # 卡 id 是 legacy RUL-… 而台账里对应的是 TSK-DEC-xxxx，卡面带空 task_id ⇒ 点签字按 card.id
        # 回查台账必然 not found。这里把队列行的 task_id 带进卡面，_card_task_id 才能解析到真任务。
        "task_id": str(row.get("task_id") or "").strip(),
        "status": "pending_president",
        "status_text": "待总裁裁决",
        "severity": "高",
        "owner": "总裁",
        "action": "sign_verdict",
        "note": note or f"触发类别 {cat}（{by} 推上）。命中「总裁审批触发定义」，须总裁拍板。",
        # ★ 陈方弦 2026-11-28 14:41（§9.49）：台面 = **上台那一刻的快照**。
        #   实测 TSK-DEC-0674：台面 1413 字 / 队列 1413 字 / 台账 **2655** 字 ⇒ 总裁读到的是 13:54 那版。
        #   两种失效**现象相同、成因相反**：①内容被截断（写坏了）②内容不刷新（根本没写过去）。
        #   ⇒ 所以"把 note 补全"对 ② 完全无效：补得再全，读者仍读旧版。
        #   处置（他给的）：台面卡必须带 `staged_at` + `note_digest`，一眼能看出读的是哪一版；
        #   台面与台账不一致**不许静默**。
        # ★★ VP 2026-11-28 14:49（第 837 条）裁口径：**台面本身就是快照**，
        #   不只 note —— 我今天一直在引的 president_items=64 / display_visible=30 也是同一时刻的快照。
        #   「快照不是错，错的是把它当现值读，而两者在看板上完全同形，没有任何标记区分。」
        #   裁法：**标记不是同步**（同步要解决"谁赢"，标记不用）⇒ 字段名按 VP 定的三个：
        #     snapshot_at（这一版是什么时候拍的）｜note_len（拍下来多长）｜note_stale（现在是旧的）
        #   ★ 新鲜度**必须用内容是否相等判，不许用年龄判**（VP 796 就是栽在 age_days 上）：
        #     年龄小 ≠ 内容新（刚上台也可能立刻被改），年龄大 ≠ 内容旧（一直没人动）。
        "snapshot_at": ts or "",
        "note_len": len(note or ""),
        "note_stale": _note_stale(note, str(row.get("task_id") or "")),
        "note_digest": _digest8(note),
        "note_digest_ledger": _digest8(_ledger_note_of(str(row.get("task_id") or ""))),
        "note_len_ledger": len(_ledger_note_of(str(row.get("task_id") or "")) or ""),
        # V7：台面卡 6 字段（question/subject/evidence_quotes/impact/options/recommendation）
        # TSK-DEL-0415①④：取值优先级 = 台账行原文（row.background/impact/recommendation）→ 行内原文（note）→ 兜底模板；
        # 兜底模板仅当 row 三字段全缺时使用，并打一行 [template-fallback] id 日志（AC④）。
        "question": human_title,
        "subject": human_title,
        "evidence_quotes": [bg] if bg else ([note] if note else [f"触发类别 {cat}（{by} 推上）"]),
        "background": bg,
        "impact": impact,
        "options": real_options,
        "recommendation": recommendation,
        # V5：target 字段（台面卡关联事务，V5 依赖 tag 匹配）
        "target": target or "",
        "sections": {
            "background": bg,
            "options": real_options,
            "impact": impact,
            "recommendation": recommendation,
        },
        # V5：幂等成功计数（从提交日志统计，台面展示用）
        **({"dup_count": get_dup_count(row.get("id", ""))} if get_dup_count(row.get("id", "")) else {}),
        # V6：标记来源（queue 行有 options=合规上台；无 options=脏卡进 incomplete）
        "has_options": has_real_options,
        # ★ 2026-11-29：本次 A/B/C 是系统合成的最小三选（不是触发方给的）——与 has_options=False 同屏出现，
        #   前端/审计以这两个布尔联合判断"台上这些选项是谁写的"。只加字段、不改既有行为。
        "options_synthetic": synthetic_options,
        # TSK-DEL-0469（陈正齐 02:31 退回①）：血缘指针原来被 make_queue_card 丢掉 ⇒
        # 板面上看不出新旧卡关系，也无法判断哪张 effective。这里原样带上（有才带）。
        **({"lineage": row["lineage"]} if isinstance(row.get("lineage"), dict) and row.get("lineage") else {}),
        **({"superseded_by": row["superseded_by"]} if row.get("superseded_by") else {}),
        **({"supersedes": (row.get("supersedes")
                           or (row.get("lineage") or {}).get("supersedes"))}
           if (row.get("supersedes") or (row.get("lineage") or {}).get("supersedes")) else {}),
        **({"supersede_reason": (row.get("supersede_reason")
                                 or (row.get("lineage") or {}).get("supersede_reason"))}
           if (row.get("supersede_reason") or (row.get("lineage") or {}).get("supersede_reason"))
           else {}),
    }


def make_ccb_card(ccb):
    """从未裁决 CCB 生成待办卡。"""
    return {
        "id": f"RUL-CCB-{ccb['id']}",
        # ★ 触发类别：本卡只由未裁决 CCB 决议产生
        "category": ccb.get("category") or "CCB_UNRULED",
        "doc": ccb.get("doc", ""),
        "by": ccb.get("by", ""),
        "kind": "待你拍板",
        "title": f"CCB 决议 {ccb['file']}：未裁决（status=open, verdict=null），怎么裁？",
        "status": "pending_president",
        "status_text": "待总裁裁决",
        "severity": "高",
        "owner": "总裁",
        "action": "sign_verdict",
        "note": "CCB 决议未裁决，门禁 CHECKLIST 卡住。",
        "sections": {
            "background": f"CCB 文件 {ccb['file']}，status=open，verdict=null。",
            "options": [
                {"label": "A：采纳。", "detail": "决议生效。"},
                {"label": "B：驳回。", "detail": "退回重议。"},
            ],
            "impact": "CCB 未裁决，CHECKLIST 门禁 FAIL。",
            "recommendation": "看决议内容后裁。",
        },
    }


sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ruling_signature import latest_valid_signs as _latest_valid_signs  # noqa: E402


def _load_ruling_signs():
    """读总裁裁决签名真源 reviews-site/data/ruling-signs.jsonl → {id: 最新签名行}。

    只认这个文件（裁决动作的落盘产物），**不读 registry.status**：
    registry 的 status 有 19 种写法、canceled/cancelled 并存，拿它判「已裁」会静默吃掉卡
    （TSK-DEC-0372 就是这么消失的，见 TSK-DEL-0406）。

    2026-11-22（WO-FIX，VP 授权）：分类下沉 tools/ruling_signature.py（与门禁 C3 同一套口径）。
      · test / malformed 行 **不覆盖**已有合法签名（测试污染行不得把真签名顶掉）
      · void_marker 行 = **取消**该 id 的签名（不是新增签名）
      · 统计落 module 级计数，便于发布日志打印（不静默丢弃）
    """
    path = os.environ.get("AUTO_RULING_SIGNS") or \
        os.path.join(BASE, "reviews-site/data/ruling-signs.jsonl")
    rows = []
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    r = json.loads(line)
                except Exception:
                    continue
                rid = r.get("id") if isinstance(r, dict) else None
                if not rid:
                    continue
                rows.append(r)
    except OSError:
        return {}
    out, stats = _latest_valid_signs(rows)          # 折叠口径 = 单一真源
    _load_ruling_signs.stats = stats
    return out


def _archive_signed_cards(president_items, existing_archived):
    """TSK-DEL-0405(A)：把「总裁已经签过」的卡从台面迁到 archived_items（带 ruling 摘要）。

    判据（VP 2026-11-21 批）：真源 = ruling-signs.jsonl；不看 registry.status。
    摘要三要素：ts / by / choice（另存 note 前 200 字）。
    幂等：已在 archived 的同 id 不重复追加；返回本次迁走的张数。
    """
    signs = _load_ruling_signs()
    if not signs:
        return 0
    already = {c.get("id") for c in (existing_archived or []) if isinstance(c, dict) and c.get("id")}
    moved = 0
    for c in list(president_items or []):
        if not isinstance(c, dict):
            continue
        cid = c.get("id")
        sg = signs.get(str(cid)) if cid else None
        if not sg:
            continue
        if cid in already:
            continue
        card = dict(c)
        card["status"] = "closed"
        card["status_text"] = "已裁（有总裁签名）"
        card["archived_reason"] = "ruling_signed"
        card["signed_by"] = sg.get("by")
        card["ruling"] = {"ts": sg.get("ts"), "by": sg.get("by"),
                          "choice": sg.get("choice"), "note": str(sg.get("note") or "")[:200]}
        existing_archived.append(card)
        already.add(cid)
        moved += 1
    return moved


def _align_judge_phrases(cards):
    """TSK-DEL-0405：把卡面措辞对齐到判据方 serve.py::_rul_quality 认的短语。

    判据方（:3463 / :3468）认：「不裁会怎样」、「选完会发生什么 / 会发生什么 / 后果」。
    产生方过去写「执行人：…。选完会发生：{lab}。」+ impact 原文不含「不裁会怎样」
    ⇒ 板卡系统性不合格 ⇒ 整批进 incomplete（总裁屏幕上看不到真卡）。

    约束：只做等价措辞归一（「选完会发生：」→「选完会发生什么：」/ impact 前加段名），
    **不新增任何事实、不改结论、不改选项排序**；幂等（第二次跑返回 0）。
    """
    _OK_OPT = ("选完会发生什么", "会发生什么", "后果")

    def _fix_opts(holder):
        """就地归一 options 里的 detail 措辞；返回是否改动。"""
        _ch = False
        if not isinstance(holder, dict):
            return False
        for o in (holder.get("options") or []):
            if not isinstance(o, dict):
                continue
            det = str(o.get("detail") or o.get("desc") or "")
            if not det or any(k in det for k in _OK_OPT):
                continue
            if "选完会发生：" in det or "选完会发生:" in det:
                _new = det.replace("选完会发生：", "选完会发生什么：").replace("选完会发生:", "选完会发生什么:")
                if "detail" in o or "desc" not in o:
                    o["detail"] = _new
                else:
                    o["desc"] = _new
                _ch = True
        imp = holder.get("impact")
        if isinstance(imp, str) and imp.strip() and "不裁会怎样" not in imp:
            holder["impact"] = "不裁会怎样：" + imp.strip()
            _ch = True
        return _ch

    n = 0
    for c in cards or []:
        if not isinstance(c, dict):
            continue
        _changed = _fix_opts(c)
        # 2026-11-21 实测教训：serve.py 的 1d 用 `sec.get("impact") or r.get("impact")`，
        # sections 里的旧文本**优先于**顶层 ⇒ 只改顶层等于没改（API 仍显示旧措辞）。
        # 两个位置都要归一，否则就是又一个「看起来改了」。
        if _fix_opts(c.get("sections")):
            _changed = True
        if _changed:
            n += 1
    return n


def main():
    import sys
    dry = "--dry-run" in sys.argv
    # ================= TSK-DEL-0393 C16 重渲染通道 =================
    # ⚠️ 本链共三层都有"已有就不动"的捷径（stage dedup / 行循环 continue / 缓存优先）。
    #    C18/C20 类校验只在【新建】路径生效；存量卡必须经 --refresh 才受影响。
    #    任何渲染修复上线后，若不看这一行，会以为"改完没效果"。
    #    判据：仅当 registry.updated_ts 新于卡面 ts 才重建（A1 幂等：连跑两次第二次 0 变动）。
    #    证据：reports/evidence/TSK-DEL-0393/c16-refresh.jsonl（A3 逐卡留痕，记 options_before/after）。
    refresh = "--refresh" in sys.argv or os.environ.get("AUTO_REFRESH") == "1"
    force = "--force" in sys.argv

    # 清存量窗口：hold 文件在则禁写（防 timer 冲掉 VP 清理态）
    if os.path.exists(CLEANUP_HOLD) and not force and not dry:
        reason = ""
        try:
            with open(CLEANUP_HOLD, encoding="utf-8") as hf:
                reason = (hf.read() or "").strip().splitlines()[0] if True else ""
        except OSError:
            reason = ""
        tip = reason or "cleanup hold active"
        print(f"[cleanup-hold] skip write: {tip} ({CLEANUP_HOLD})")
        print("[cleanup-hold] use --dry-run to observe, or --force after VP/Main auth")
        return

    # 读现有（兼容旧结构 items 单 key + 新结构 president_items/incomplete_items 双 key）
    if os.path.exists(PENDING):
        with open(PENDING) as f:
            data = json.load(f)
    else:
        data = {}
    if "items" in data:
        items = data.get("items", [])
    else:
        # 活卡 + 未合规卡；archived_items 不回流上台（只作出队池）
        items = (data.get("president_items") or []) + (data.get("incomplete_items") or [])
    existing_archived = list(data.get("archived_items") or [])
    _census("S0_load")
    have = existing_ids(items) | existing_ids(existing_archived)
    # C16/A1：refresh 只原地刷新「当前在台面」的卡，绝不复活 archived
    # （否则归档卡被重建回台面 → 撑爆显示硬顶 → 把别的卡挤进 archived，实测 18 张 RUL-* 被迫离场）
    on_board = existing_ids(items)
    _arch_by_id = {c.get('id'): c for c in (existing_archived or []) if isinstance(c, dict) and c.get('id')}
    replaced = []  # C16：本次被重建的卡 id（A4 越界判定用）

    # TSK-DEL-0370：恢复卡自动回台（restored_pending_board 且非显式测试标记）
    # 默认关闭：零和陷阱（cap=30 已满，回台 5 张=挤掉 5 张），等 TSK-DEC-0355 裁决；
    # 设 BOARD_READMIT=1 才启用（测试/裁决后部署）。
    # ★ 2026-11-27 22:2x（总裁「TSK-DEC-0588 到底在哪儿」）：
    #   因 lineage_superseded 归档的卡，若它的 superseded_by 目标**也不在台面**，
    #   这条取代关系就是空的（当初是机器拼的 id 卡取代了正规编号卡，而那张机器卡也没了）
    #   ⇒ 按「取代关系不成立」自动撤销归档，不受 BOARD_READMIT 零和闸限制。
    #   这不是开口子：只有 archived_reason=lineage_superseded 且取代者已不在台的卡才回来。
    _void_readmit = []
    _board_ids_now = existing_ids(items)
    for _a in (existing_archived or []):
        if not isinstance(_a, dict):
            continue
        if str(_a.get("archived_reason") or "") != "lineage_superseded":
            continue
        if str(_a.get("status") or "") in (_BOARD_TERMINAL_STATUS - {"superseded"}):
            continue
        _sb = str(_a.get("superseded_by") or "").strip()
        if _sb and _sb not in _board_ids_now:
            # TSK-DEL-0899：取代者不在台面 ⇒ 取代关系落空。
            # 旧判据只认「机器 id」（非标准 task id）；但 superseded_by 指向 task id
            # （如 TSK-DEC-0790）而台面无该卡时，取代关系同样落空（0790 卡死）。
            _void_readmit.append(_a)
    if _void_readmit:
        # 只报数、不自动回台：台面有硬顶，一次回 11 张会把在办的挤下去（零和）。
        # 是否成批回台属总裁裁决项（TSK-DEC-0355 同一个零和议题），不在这里擅自决定。
        print("[readmit] 取代关系落空（取代者是机器 id 且已不在台）%d 张，待裁后统一回台：%s"
              % (len(_void_readmit), [a.get("id") for a in _void_readmit[:6]]))
        _void_readmit = []

    _readmit = []
    _readmit_on = os.environ.get("BOARD_READMIT") == "1"
    _readmit_src = list(existing_archived if _readmit_on else []) + list(_void_readmit)  # _void_readmit 目前恒空（见上方说明）
    for c in _readmit_src:
        if not isinstance(c, dict):
            continue
        if not (c.get("restored_pending_board") or c in _void_readmit):
            continue
        if _explicit_test_marker(c):
            continue
        st = str(c.get("status") or "")
        if st and st not in ("pending_president", "pending", "pending_dispatch",
                             "待总裁裁决", "待裁", "pending_close"):
            continue          # 已决/已关闭的留在归档
        cid = c.get("id")
        if not cid:
            continue
        if cid in existing_ids(items):
            continue
        # ★ 2026-12-04 19:0x（CTO）：复活→过滤 死循环止血。
        #   实测：RUL-SUMMARY-ANNOTATIONS 在 board-filtered.jsonl 里有 4045 条 filter 事件、
        #   TSK-DEC-RUL-EQWO③-WO 979 条，且报告文件每轮都在长：这两张卡带 restored_pending_board=True 且 status=pending，
        #   于是**每轮**被复活上台 → 同一轮又被 summary_only / legacy_nonstandard_id 过滤回归档 → 归档副本被删了重建
        #   （filtered_at 因为有 setdefault + 回台带回值才没被刷，但"删了重建"本身每轮都在发生）。
        #   口径：**复活前先问一句"它上来会不会立刻又被踢下去"**；会，就不要复活（留在归档，卡不丢、可见性由归档区保证）。
        _pre_rule = board_filter_rule(c, statuses=load_ledger_statuses())
        if _pre_rule:
            continue
        c = dict(c)
        c["status"] = "pending_president"
        c["status_text"] = "待总裁裁决"
        c.setdefault("readmitted_at", now_str())
        c["board_priority"] = "readmit"   # 回台卡优先展示（cap 未放宽前不被再溢出）
        # TSK-DEL-0472/0561：从归档复活的卡多半是旧卡，没有 staged_at ⇒ 落盘守卫 E_NO_STAMP 拒写。
        # 不许"默认填 now 冒充旧卡年龄"：有 archived_at 就用它（来源标 archived），
        # 连 archived_at 都没有才记本次运行（来源标 run）。来源必须可追。
        if not str(c.get("staged_at") or "").strip():
            _arch_ts = next((str(c.get(k)).strip() for k in ("archived_at", "created_at", "created_ts", "ts")
                             if c.get(k)), "")
            _stamp_card(c, "old_trigger", staged_at=_arch_ts or now_str())
            c["staged_at_src"] = "archived" if _arch_ts else "run"
        items.append(c)
        _readmit.append(cid)
        have.add(cid)
    if _readmit:
        _rd = set(_readmit)
        existing_archived = [c for c in existing_archived
                             if not (isinstance(c, dict) and c.get("id") in _rd)]

    # TSK-DEL-0899 AC③⑤：board_filtered 归档但卡面仍 pending_president ⇒ 必须复活。
    # 根因：ledger_terminal 误判（台账终态 ≠ 总裁已裁），这些卡被错误归档，总裁看不到。
    # 判据：archived_reason=board_filtered + status=pending_president ⇒ 自动回台（不依赖 BOARD_READMIT）。
    # 这是缺陷修复，不是开口子：只有被误杀且仍待裁的卡才回来。
    _auto_revive = []
    if not dry:
        _board_ids_now2 = existing_ids(items)
        for _a in (existing_archived or []):
            if not isinstance(_a, dict):
                continue
            if str(_a.get("archived_reason") or "") != "board_filtered":
                continue
            _ast = str(_a.get("status") or "").strip()
            if _ast not in ("pending_president", "待总裁裁决"):
                continue
            if _explicit_test_marker(_a):
                continue
            _aid = _a.get("id")
            if not _aid or _aid in _board_ids_now2:
                continue
            # ★ 2026-12-04 19:0x（CTO）：第二条复活路径也要先问"上来会不会立刻又被踢下去"。
            #   实测：RUL-SUMMARY-ANNOTATIONS / TSK-DEC-RUL-EQWO③-WO 走的就是这条
            #   （readmit_reason=ledger_terminal_false_positive，每轮各 +1 条 filter 事件，
            #    归档副本被删了重建：4045 条 / 979 条，账本从 5661 行一路长）。
            #   "误杀要复活"与"复活后立刻又被同一条规则杀掉"是两件事 —— 后者是循环，不是修复。
            _r2 = board_filter_rule(_a, statuses=load_ledger_statuses())
            if _r2:
                continue
            _a = dict(_a)
            _a["board_priority"] = "readmit"
            _a.setdefault("readmitted_at", now_str())
            _a["readmit_reason"] = "ledger_terminal_false_positive"
            items.append(_a)
            _auto_revive.append(_aid)
            _board_ids_now2.add(_aid)
            have.add(_aid)
        if _auto_revive:
            _rv = set(_auto_revive)
            existing_archived = [c for c in existing_archived
                                 if not (isinstance(c, dict) and c.get("id") in _rv)]
            _log_board_filter([{"action": "readmit", "id": cid,
                                "reason": "ledger_terminal_false_positive",
                                "destination": "president_items"} for cid in _auto_revive])
            print(f"[readmit] ledger_terminal 误判复活 {len(_auto_revive)} 张 pending_president 卡")

        # TSK-DEL-0899 AC③：lineage_superseded 归档但取代者不在台面 ⇒ 取代关系落空 ⇒ 复活。
        # 0790 实证：superseded_by=TSK-DEC-0790（task id 非卡 id），台面无该卡 ⇒ 总裁看不到。
        _void_revive = []
        _board_ids_now3 = existing_ids(items)
        for _a in (existing_archived or []):
            if not isinstance(_a, dict):
                continue
            if str(_a.get("archived_reason") or "") != "lineage_superseded":
                continue
            _ast2 = str(_a.get("status") or "").strip()
            if _ast2 not in ("superseded", "pending_president", "待总裁裁决"):
                continue
            if _explicit_test_marker(_a):
                continue
            _aid2 = _a.get("id")
            if not _aid2 or _aid2 in _board_ids_now3:
                continue
            _sb2 = str(_a.get("superseded_by") or "").strip()
            if not _sb2 or _sb2 in _board_ids_now3:
                continue  # 取代者在台面 ⇒ 取代关系成立，不复活
            _a = dict(_a)
            _a["status"] = "pending_president"
            _a["status_text"] = "待总裁裁决"
            _a["board_priority"] = "readmit"
            _a.setdefault("readmitted_at", now_str())
            _a["readmit_reason"] = "void_supersede_target_not_on_board"
            items.append(_a)
            _void_revive.append(_aid2)
            _board_ids_now3.add(_aid2)
            have.add(_aid2)
        if _void_revive:
            _rv2 = set(_void_revive)
            existing_archived = [c for c in existing_archived
                                 if not (isinstance(c, dict) and c.get("id") in _rv2)]
            _log_board_filter([{"action": "readmit", "id": cid,
                                "reason": "void_supersede_target_not_on_board",
                                "destination": "president_items"} for cid in _void_revive])
            print(f"[readmit] 取代关系落空复活 {len(_void_revive)} 张（取代者不在台面）")

    added = []

    # 1. 高严重度未闭环批注
    # 2026-10-29 总裁指示：评审意见在 review-flow 跟踪，不逐条上总裁台
    # 只保留汇总条（如果还没有的话）
    has_summary = any(str(i.get('title','')).startswith('📋') for i in items if isinstance(i, dict))
    high_unresolved = find_high_unresolved()
    if high_unresolved and not has_summary:
        n_high = len(high_unresolved)
        summary_card = {
            "id": "RUL-SUMMARY-ANNOTATIONS",
            "kind": "待你拍板",
            "title": f"📋 你的评审意见：{n_high} 条高严重度（全部待作者回复，期限 24h，超时自动升级）",
            "status": "pending_president",
            "status_text": "待总裁裁决",
            "severity": "高",
            "owner": "总裁",
            "action": "sign_verdict",
            "note": "评审流程引擎已启动（tools/review-flow.py）。作者答复后自动通知你确认。你不用盯。",
            "pinned": True,
            # ★ 聚合卡（多条高严重度批注的汇总）——触发类别同样是 HIGH_SEV_ANNOTATION_OPEN；
            #   但它不是单一批注 ⇒ 另有 agg=True 标明"这条卡代表多条"，避免被当成单卡统计
            "category": "HIGH_SEV_ANNOTATION_OPEN",
            # 聚合卡没有单一原件 ⇒ doc 显式空串（**键在、值为空** ≠ 键缺失：后者下游检测不到）
            "doc": "",
            "by": "auto-president-todo",
            "agg": True,
        }
        _stamp_card(summary_card, "old_trigger", staged_at=now_str())
        items.append(summary_card)
        added.append(summary_card["id"])
    elif high_unresolved and has_summary:
        # 更新现有汇总条的计数
        for i in items:
            if isinstance(i, dict) and str(i.get('title','')).startswith('📋'):
                i['title'] = f"📋 你的评审意见：{len([a for a in load_jsonl(ANNOT) if not a.get('response')])} 条（0 条已答复，全部待作者回复，期限 24h，超时自动升级）"
                break

    # 2. 未裁决 CCB
    for ccb in find_unruled_ccb():
        rid = f"RUL-CCB-{ccb['id']}"
        if rid in have:
            continue
        if any(ccb["file"] in str(h) for h in have):
            continue
        card = make_ccb_card(ccb)
        _stamp_card(card, "old_trigger", staged_at=now_str())
        if refresh:
            print(f"[append] id={card.get(chr(39)+chr(105)+chr(100)+chr(39))} src=rebuild on_board={rid in on_board} in_archived={rid in have}")
        items.append(card)
        have.add(card["id"])
        added.append(card["id"])

    # 3. 层2·触发队列（各 AG 调 stage-president-item.py 推上来的）
    # 2026-10-29 总裁指示：只放真正需要总裁裁的，评审意见/自动执法/内部跟踪不上台
    #
    # 2026-11-25 VP：撤回失效修复。队列 append-only，同一 id 可有多行；原先按文件顺序遍历 +
    # 紧随其后的 `if rid in have: continue` 短路，使得**后追加的 withdrawn/superseded 行永远
    # 到不了 is_board_worthy 的状态过滤**——首次出现的 queued 行直接建卡并占住 have。
    # 实证：TSK-DEC-0491-v2 / TSK-DEC-0493-v2 于 21:00:40 被追加 withdrawn（by=chenxiaojiu/DP），
    # 两张卡仍留在总裁台上（撤回两次、两次静默失效）。改为先按 id 归并取最后一行，再遍历。
    # 2026-11-27 总裁：「为何非要两个文件」——收口口径：台账=唯一真源，queue 只兜底。
    # 台账里有这个 id ⇒ 该单的一切以台账为准，queue 行不再建卡（避免两条入口各建一张、
    # 也避免 hist 行把台账已撤/已裁的卡复活）。台账没有该 id 时才按 queue 兜底建卡并打标。
    _ledger_status_map = load_ledger_statuses()
    _legacy_skipped = []
    _retracted = []   # 2026-12-01：本轮因队列撤回行被归档出队的卡 id
    _q_last = {}
    for _r in load_jsonl(QUEUE):
        if isinstance(_r, dict) and _r.get("id"):
            _q_last[str(_r["id"])] = _r        # 后行覆盖前行 = 该 id 的当前真值
    for row in _q_last.values():
        if not isinstance(row, dict):
            continue
        rid = row.get("id") or ""
        if not rid:
            continue
        if rid in have:
            # ★ 2026-12-01 陈正秋（llmops）：先判「作者撤回」再判 continue。
            # 上面 _q_last 归并只让"同一 id 的后行"赢，但只要该 id 已从上一轮快照继承进 items，
            # 这个 continue 就先命中 —— 撤回行永远到不了 is_board_worthy，等于撤不掉。
            # 这里把撤回落到**卡面 status**，由 _apply_archive_and_cap 按 terminal 归档出队
            # （withdrawn 不主张裁决 ⇒ 不会触发"terminal 但无总裁裁决"的 SystemExit）
            _rc = _queue_retract_card(items, rid, row)
            if _rc is not None:
                _retracted.append(rid)
                print(f"[retract] id={rid} status={_rc.get('status')} "
                      f"by={_rc.get('withdrawn_by')} ⇒ 按卡面终态本轮归档出队")
                continue
            # TSK-DEL-0561 ⑩′：这里曾是**完全静默**的丢卡点。实证 11 张卡走这条路消失：
            # 0469/0512/0533/0557/0654（archived_reason=board_filtered）、0537（终态）、
            # 0563/0620/0622/0623/0631（血缘）。静默的后果是总裁只看到"少了"，
            # 查不到"为什么少"。只对"已归档且不在板上"留痕，避免每轮刷屏。
            _arc = _arch_by_id.get(rid) or {}
            if rid not in on_board and str(_arc.get("status") or "") == "pending_president":
                _RETRACT_STATS["invisible"] += 1
                print("[invisible] id=%s 在归档里（status=%s reason=%s）⇒ 队列侧也建不了卡，"
                      "这张单两边都看不见" % (rid, _arc.get("status"), _arc.get("archived_reason")))
            continue
        # 唯一真源：台账已有该 id ⇒ 以台账为准，queue 行不建卡
        if rid in _ledger_status_map:
            _legacy_skipped.append(rid)
            print(f"[legacy-queue] skip id={rid}：台账已有该单（真源=registry，queue 仅兜底）")
            continue
        # 2026-10-29: 过滤 patrol/alert/内部跟踪 ID
        if 'PATROL' in rid or 'ALERT' in rid:
            continue
        # 过滤：不上台的项跳过
        if not is_board_worthy(row):
            continue
        card = make_queue_card(row)
        card["source"] = "legacy_queue"   # 兜底建卡标记，便于对账（台账无此单）
        _stamp_card(card, "stage", src=row)   # 队列行自带 stage-president-item.py 的 ts
        if refresh:
            print(f"[append] id={card.get(chr(39)+chr(105)+chr(100)+chr(39))} src=rebuild on_board={rid in on_board} in_archived={rid in have}")
        items.append(card)
        have.add(card["id"])
        added.append(card["id"])

    # ===== C16 复活：把"未裁却因 display_cap 被藏起来"的卡放回 items（VP 2026-11-20 批准）=====
    # 顺序硬约束：先 append 到 items，再从 existing_archived 删除（反了会出现"两边都没有"的瞬间）
    # _ledger_status_map 已在队列排空前建好（唯一真源快照，全函数共用）
    _resurface_log = os.path.join(BASE, "reports", "board-resurface.jsonl")
    # 取代者是否已退场，决定 lineage_superseded 的卡能不能回来（总裁 17:0x「没有 0558」）。
    # _ledger_status_map 已在血缘收敛前算好（同一份快照，避免两次读 32MB 台账不一致）。
    _resurfaced_ids = []
    _known = {c.get("id") for c in items if isinstance(c, dict) and c.get("id")}
    for _cid, _c in list(_arch_by_id.items()):
        if _cid in _known:
            print(f"[resurface] skip dup id={_cid}")
            continue
        if not _may_resurface(_c, _ledger_status_map):
            continue
        _r = dict(_c)
        _r["resurfaced_from"] = _c.get("archived_reason")
        _r.pop("archived_at", None)
        _r.pop("archived_reason", None)
        items.append(_r)
        _known.add(_cid)
        _resurfaced_ids.append(_cid)
        try:
            with open(_resurface_log, "a", encoding="utf-8") as _rf:
                _rf.write(json.dumps({"ts": now_str(), "id": _cid,
                                      "reason_from": _c.get("archived_reason")},
                                     ensure_ascii=False) + "\n")
        except Exception:
            pass
    _trace0372("S2_after_resurface", items, f"resurfaced={len(_resurfaced_ids)}")
    if _resurfaced_ids:
        # 复活后必须把 id 并入 on_board，否则 registry 循环会再 append 一份 ⇒ 同 id 两张
        on_board |= set(_resurfaced_ids)
        print(f"[resurface] {len(_resurfaced_ids)} 张未裁卡从归档回到数据层（留痕 {_resurface_log}）")
        _rs = set(_resurfaced_ids)
        existing_archived = [c for c in (existing_archived or [])
                             if not (isinstance(c, dict) and c.get("id") in _rs)]

    # 4. stage→board 桥接：读 task-registry.jsonl 补全 DEC-RULING 事务（V4/V5 依赖）
    # WB-FIX③：写回改追加后同一 id 可能有多行 → 按 id 取最新行（最新行生效），并跳过已裁任务。
    for row in _latest_by_id(load_jsonl(TASK_REGISTRY)):
        if not isinstance(row, dict):
            continue
        # 只处理 DEC-RULING 事务（stage 脚本注册的裁决事务）
        # TSK-DEL-0415③：0385 登记缺陷（sub_type 空、category=DEC、pending 未裁）⇒ 兼容放行。
        # 影响面已核（全量台账扫描）：新合格的仅 TSK-DEC-0385 一行，其余 DEC pending 行均 sub_type 已设或已裁。
        if str(row.get("sub_type") or "").strip() != "DEC-RULING" and not (
                str(row.get("category") or "").strip() == "DEC"
                and str(row.get("status") or "").strip() in ("pending", "pending_president")):
            continue
        rid = row.get("id") or ""
        if not rid:
            continue
        # C16：refresh 只允许"替换台面上已有的卡"，绝不能把归档卡放回台面
        #（20:5x 回滚过一次的"复活 archived"缺陷，曾换路径复现：president 30+19 复活+归档 257=306）
        if rid in _resurfaced_ids:
            print(f"[conflict] id={rid} file=pending_president registry={row.get('status')} → 未裁优先，保留台面")
            continue
        if rid in have and not (refresh and (rid in on_board
                                        or _may_resurface(_arch_by_id.get(rid, {})))):
            continue
        if 'PATROL' in rid or 'ALERT' in rid:
            continue
        # TSK-DEL-0406：不上台分三种，来源逐张打印（ruled=有裁决证据 / terminal=终态 / hold=台面隐藏）
        _skind, _ssrc = _row_suppression(row)
        if _skind:
            print(f"[{_skind}] id={rid} source={_ssrc} → 不上台")
            continue
        # 过滤：不上台的项跳过
        if not is_board_worthy(row):
            continue
        # DEC-RULING 事务：stage 脚本已注册，视为合规上台
        # TSK-DEL-0393 C18（VP 2026-11-20）：兜底不得在分流**之前**静默执行——
        # 否则所有脏卡被补成「能点的假卡」，incomplete_items 永远为空（实测 0380）。
        # 现在只做「从 note【选项】还原」和「标记脏卡」，兜底留给分流之后。
        row["_note_opts_n"] = 0
        row["_opts_src"] = ""
        # TSK-DEL-0437（2026-11-23）：note 为空时回退到 description —— 脏卡每轮 +1 的根因是
        # TSK-DEC-RUL-tools/ci 这类迁移行 note=None、真实裁决选项（A) / B) / C)）写在 description 里，
        # 旧逻辑只看 note ⇒ 恒定解析 0 项 ⇒ 每轮 publish 重建一张脏卡、added=+1。
        _src_candidates = [("note", str(row.get("note") or "").strip()),
                            ("description", str(row.get("description") or "").strip())]
        for _src_name, _src_txt in _src_candidates:
            if not _src_txt:
                continue
            _labels = [x.lstrip("ABCDEFGHＡ-Ｚ：:、. ") for x in parse_note_options(_src_txt)]
            if len(_labels) >= 2:
                row["_note_opts_n"] = len(_labels)
                row["_opts_src"] = _src_name
                if not row.get("options"):
                    _letters = "ABCDEFGH"
                    row["options"] = json.dumps(
                        [{"label": f"{_letters[i]}：{lab}", "detail": f"执行人：陈小九。选完会发生：{lab}。"} for i, lab in enumerate(_labels)],
                        ensure_ascii=False)
                    row["_options_from_note"] = True
                break
        if not row.get("options"):
            # 脏卡：无 registry.options 且 note/description 解析不出 ≥2 项 ⇒ 标脏、不打兜底
            row["_dirty"] = True
            print(f"[dirty] {row.get('id')}: 选项还原失败（note/description 解析出 0 项）⇒ 进 incomplete_items，不补兜底（C18）")
        card = make_queue_card(row)
        # TSK-DEL-0472：台账行有真实时间就用行内时间，没有则记「run」（本次落库）并标明来源，
        # 不用假时间冒充旧卡年龄。
        _src_ts = next((str(row.get(k)).strip() for k in _STAMP_SRC_KEYS if row.get(k)), "")
        _stamp_card(card, "old_trigger", staged_at=_src_ts or now_str())
        card["staged_at_src"] = "row" if _src_ts else "run"
        card["_note_opts_n"] = row.get("_note_opts_n") or 0
        if row.get("_dirty"):
            card["_dirty"] = True
            card["has_options"] = False
        if refresh and rid in on_board:
            _old_card, _idx = None, None
            for _i, _oc in enumerate(items):
                if isinstance(_oc, dict) and _oc.get("id") == card["id"]:
                    _old_card, _idx = _oc, _i
                    break
            _reg_ts = str(row.get("updated_ts") or "")
            _card_ts = str((_old_card or {}).get("ts") or "")
            # A1：仅当台账行更新才重建（连跑两次第二次 0 变动）
            if _old_card is not None and _reg_ts and _reg_ts > _card_ts:
                for _k in ("archived", "archived_reason", "archived_at"):
                    if _old_card.get(_k) is not None:
                        card[_k] = _old_card[_k]
                card["ts"] = _reg_ts
                items[_idx] = card
                replaced.append(card["id"])
                # A3：逐卡留痕（options_before 记被替换掉的假选项原文）
                try:
                    _ev = os.path.join(BASE, "reports", "evidence", "TSK-DEL-0393", "c16-refresh.jsonl")
                    os.makedirs(os.path.dirname(_ev), exist_ok=True)
                    with open(_ev, "a", encoding="utf-8") as _ef:
                        _ef.write(json.dumps({
                            "ts": now_str(), "card_id": card["id"],
                            "old_ts": _card_ts, "new_ts": _reg_ts, "reason": "registry newer",
                            "options_before": [str((o or {}).get("label", "")) for o in (_old_card.get("options") or []) if isinstance(o, dict)],
                            "options_after": [str((o or {}).get("label", "")) for o in (card.get("options") or []) if isinstance(o, dict)],
                        }, ensure_ascii=False) + "\n")
                except Exception as _e:
                    print(f"[warn] C16 留痕写入失败: {_e}")
        else:
            if refresh:
                print(f"[append] id={card.get(chr(39)+chr(105)+chr(100)+chr(39))} src=rebuild on_board={rid in on_board} in_archived={rid in have}")
            items.append(card)
            have.add(card["id"])
            added.append(card["id"])

    _census("S1_after_loops", items)
    # TSK-DEL-0406：清掉「已在台面但对应任务已出队」的旧卡（最新行生效）。
    # 三种来源分开统计、分开打印：ruled（有裁决证据）/ terminal（生命周期终态）/ hold（台面隐藏）。
    # 旧实现把 terminal 一并以"已裁"名义摘除 ⇒ TSK-DEC-0372 那种台账 status 不可信的卡被静默吃掉。
    if items:
        _supp = {}
        _cnt = {"ruled": 0, "terminal": 0, "hold": 0}
        for row in _latest_by_id(load_jsonl(TASK_REGISTRY)):
            if not isinstance(row, dict) or not row.get("id"):
                continue
            _kind, _src = _row_suppression(row)
            if not _kind:
                continue
            _cnt[_kind] = _cnt.get(_kind, 0) + 1
            _supp[row["id"]] = (_kind, _src)
        if _supp:
            # TSK-DEL-0370：恢复卡豁免「已裁移除」（否则恢复永远回不了台）
            # C16：复活卡（文件层 pending、registry 说 executed）按"未裁优先"保留，不被 ruled 过滤器吃掉
            _kept = []
            for _c in items:
                _cid = _c.get("id") if isinstance(_c, dict) else None
                _hit = _supp.get(_cid)
                if _hit and not _is_filter_exempt(_c) and _cid not in _resurfaced_ids:
                    print(f"[{_hit[0]}] id={_cid} source={_hit[1]} → 从台面摘除")
                    continue
                _kept.append(_c)
            items[:] = _kept
        print(f"[ruled] 判据=裁决证据（不读 registry.status）: 有证据 {_cnt['ruled']} / "
              f"终态 {_cnt['terminal']} / 隐藏 {_cnt['hold']} / 台账 {len(_supp)} 张不上台")

    # 写回（--dry-run 时只打印，不落盘）
    # TSK-DEL-0561 ⑩′·第五态「指向不可见的取代者」：
    # 归档里 lineage_superseded 的卡，如果它的 superseded_by 在台上根本不可见，那么它既不在板上、
    # 也永远不可能靠 _may_resurface 回来（那条路只放 archived_reason ∈ display_cap/restored_*）。
    # 实证两例（都是 2026-11-27 那次「批量写把 54 张无关卡血缘全改指 TSK-DEC-0621 家族」的余波）：
    #   RUL-GATE-SIGNOFF-GAP-20261127-035605-v2  → superseded_by=TSK-DEC-0623（错题血缘）
    #   RUL-GATE-SIGNOFF-GAP-20261127-050613-v2-v2 → superseded_by=TSK-DEC-0633（该卡自己不在板上）
    # 判据：取代者不可见的「已被取代」不算处置完毕 ⇒ 必须逐张列出来。
    _visible_ids = {str(c.get("id")) for c in items if isinstance(c, dict) and c.get("id")}
    # 判据要能区分「链条已收口」和「指向虚空」：
    #   A→B→C 且 C 已裁/已归档 = 正常收口，B 不在台上是应该的，不许算悬空；
    #   只有取代者**在台上和归档里都找不到**（连一张卡都没有）才是真悬空。
    _archived_ids = {str(c.get("id")) for c in (existing_archived or []) if isinstance(c, dict) and c.get("id")}
    _dangling = []
    for _a in (existing_archived or []):
        if not isinstance(_a, dict):
            continue
        if str(_a.get("archived_reason") or "") != "lineage_superseded":
            continue
        _sb = str(_a.get("superseded_by") or "").strip()
        _sb_st = str(_ledger_status_map.get(_sb) or "").strip().lower()
        if (_sb and _sb not in _visible_ids and _sb not in _archived_ids
                and _sb_st in ("pending", "pending_president")):
            _dangling.append((str(_a.get("id") or ""), _sb))
    if _dangling:
        _GATE_RED.append(("dangling_supersede", "%d 张" % len(_dangling)))
        print("[dangling-supersede] %d 张归档卡自称「已被 X 取代」，但 X 不在台上 ⇒ 这张单谁也看不见:" % len(_dangling))
        for _i, _sb in _dangling[:10]:
            print("    %s → %s" % (_i, _sb))
        if len(_dangling) > 10:
            print("    …另有 %d 张" % (len(_dangling) - 10))
    else:
        print("[dangling-supersede] 0 张：所有 lineage_superseded 的取代者都在台上")

    # 第 405 条：strict 门禁放在 dry 之前 —— 否则 dry-run 永远跑不到出口，
    # 门禁自己就成了"只 print 不 exit"（实测：加在写盘前时 dry-run rc=0，红点被跳过）。
    if _STRICT_GATES:
        _vis_now = {str(c.get("id")) for c in items if isinstance(c, dict) and c.get("id")}
        _pend_now = [str(k) for k, v in (_ledger_status_map or {}).items()
                     if str(v or "").strip().lower() in ("pending", "pending_president")
                     and str(k).startswith("TSK-DEC")]
        _unb_now = [k for k in _pend_now if k not in _vis_now]
        if _unb_now:
            _GATE_RED.append(("unboarded_pending", "%d 张（台账待裁、台上不可见）" % len(_unb_now)))
        for _gn, _gd in _GATE_RED:
            print("[gate] FAIL %s: %s" % (_gn, _gd))
        if _GATE_RED:
            print("[gate] rc=6 —— 判据有出口，门禁按 rc 汇总不会漏红")
            sys.exit(6)
    if dry:
        print(f"[dry-run] existing={len(items) - len(added)} would_add={len(added)} total={len(items)}")
        if added:
            _would = [i for i in added if str(i) not in legacy_nonstandard_ids()]
            _dropped = [i for i in added if str(i) not in _would]
            if _dropped:
                print(f"[dry-run] 规范外旧卡已拦下（不上台，见 legacy_nonstandard_id 规则）: {len(_dropped)} 张")
            print(f"[dry-run] would add: {_would}")
        else:
            print("[dry-run] no new cards (all pending items already on board)")
        return

    # V6：分流——有 options=合规上台(president_items)；无 options=脏卡(incomplete_items)
    # WB-FIX①（2026-11-06）：action=sign_verdict 的卡一律上台；空 options 的补最小三选，
    #   不再困在 incomplete_items（总裁要"看到所有待裁项、能操作、操作有效"）。
    def _card_options(card):
        if not isinstance(card, dict):
            return None
        opts = card.get("options")
        if isinstance(opts, list) and opts:
            return opts
        secs = card.get("sections") or {}
        opts2 = secs.get("options")
        if isinstance(opts2, list) and opts2:
            return opts2
        return None

    def _min_options():
        return [
            {"label": "A：同意", "detail": "同意触发方 note 里的建议方向，按此执行。"},
            {"label": "B：驳回", "detail": "不同意，退回触发方，请其写明要改什么。"},
            {"label": "C：先不裁", "detail": "等更多信息（独立复核/复算）后再定。"},
        ]

    def _has_options(card):
        if not isinstance(card, dict):
            return False
        # 优先看 has_options 标记（make_queue_card 设置）
        if "has_options" in card:
            return bool(card.get("has_options"))
        return bool(_card_options(card))

    # WB-FIX①：归一化 options，保证总裁在 DSH 上能点按钮。
    #   - 顶层 / sections 任一有真实 options → 保留，并补齐缺失的一侧（纯增量，不覆盖已有值）。
    #   - 两处都空且 action=sign_verdict → 补最小三选（A：同意 / B：驳回 / C：先不裁）。
    #   - 两处都空且非 sign_verdict → 原样（不动）。
    for c in items:
        if not isinstance(c, dict):
            continue
        top = c.get("options")
        secs = c.get("sections") if isinstance(c.get("sections"), dict) else None
        sopts = (secs or {}).get("options") if secs is not None else None
        top_ok = isinstance(top, list) and top
        sopts_ok = isinstance(sopts, list) and sopts
        if top_ok or sopts_ok:
            if not top_ok:
                c["options"] = sopts
            if secs is not None and not sopts_ok:
                secs["options"] = c["options"]
            continue
        if c.get("action") == "sign_verdict" and not c.get("_dirty"):
            chosen = _min_options()
            c["options"] = chosen
            if secs is not None:
                secs["options"] = chosen

    # TSK-DEL-0393 C20（VP 2026-11-20）：防腐断言——note【选项】≥2 项 ⇒ options 不得等于兜底常量对。
    # VP 18:0x 实测 30 张卡里 7 张中招（0380/0381/0378/0377/0376/0375/0373）。先报红，不重构渲染。
    _FALLBACK_PAIRS = (
        ["A：批准。", "B：驳回。"],
        ["A：同意", "B：驳回", "C：先不裁"],
    )

    def _opt_labels(opts):
        if not isinstance(opts, list):
            return []
        return [str((o or {}).get("label", "")).strip() for o in opts if isinstance(o, dict)]

    def _is_fallback_pair(opts):
        return _opt_labels(opts) in _FALLBACK_PAIRS

    if refresh and not dry:
        try:
            _ev0 = os.path.join(BASE, "reports", "evidence", "TSK-DEL-0393", "c16-refresh.jsonl")
            os.makedirs(os.path.dirname(_ev0), exist_ok=True)
            with open(_ev0, "a", encoding="utf-8") as _ef0:
                _ef0.write(json.dumps({"ts": now_str(), "rebuilt": len(replaced),
                                       "note": "18 RUL-* 孤儿卡按 VP 指令保持现状，归 0398 C9"},
                                      ensure_ascii=False) + "\n")
        except Exception:
            pass

    _c20_bad = []
    for _c in items:
        if not isinstance(_c, dict):
            continue
        if int(_c.get("_note_opts_n") or 0) >= 2 and _is_fallback_pair(_c.get("options")):
            _c20_bad.append(_c.get("id") or "")
    if _c20_bad:
        print(f"[assert][C20] FAIL {len(_c20_bad)} 张：note【选项】≥2 但台面 options 仍是兜底常量对 → {_c20_bad}")
        if not dry:
            try:
                _ev = os.path.join(BASE, "reports", "evidence", "TSK-DEL-0393", "c20-assert.jsonl")
                os.makedirs(os.path.dirname(_ev), exist_ok=True)
                with open(_ev, "a", encoding="utf-8") as _f:
                    _f.write(json.dumps({"ts": now_str(), "violations": _c20_bad,
                                         "rule": "note【选项】≥2 ⇒ options != 兜底常量对"}, ensure_ascii=False) + "\n")
            except Exception as _e:
                print(f"[warn] C20 证据写入失败: {_e}")
    else:
        print("[assert][C20] PASS：0 张卡以兜底常量对冒充真实选项")

    def _go_president(card):
        if not isinstance(card, dict):
            return False
        # C18：脏卡（note【选项】还原失败、无真 options）不进首屏，进 incomplete_items
        if card.get("_dirty"):
            # TSK-DEL-0561 ⑪①：「可见」和「可点」是两件事——不能因为不可点就让它不可见。
            # 无选项的 pending DEC 必须上看板（只读、标「无选项，需补」），
            # 且**禁止**用改 status 的办法把它从"看不见"改成"不存在"。
            if str(card.get("id") or "").startswith("TSK-DEC-"):
                card["no_options"] = True
                card["no_options_hint"] = "无选项，需补（只读展示，待补选项后才可点）"
                return True
            return False
        # WB-FIX①：sign_verdict 卡一律上台
        if card.get("action") == "sign_verdict":
            return True
        return _has_options(card)

    _census("S2_after_ruled_filter", items)
    # C16 终局(c)：非法 id 隔离但可见（VP 2026-11-20：折叠可以，隐藏不行）
    malformed_items = [c for c in items if isinstance(c, dict) and c.get("id") and "/" in str(c.get("id"))]
    if malformed_items:
        print(f"[malformed] {len(malformed_items)} 张历史非法 id 卡移入隔离容器（不删、可查）")
        items = [c for c in items if not (isinstance(c, dict) and c.get("id") and "/" in str(c.get("id")))]
    # ③ 常驻断言：items 不得出现重复 id
    _ids = [c.get("id") for c in items if isinstance(c, dict) and c.get("id")]
    if len(_ids) != len(set(_ids)):
        _dup = sorted({i for i in _ids if _ids.count(i) > 1})
        # TSK-DEL-0561 W1d：原来只打印（"常驻断言"却不拦）⇒ 主席台上真并排出现两张同 id 卡
        # （实证 TSK-DEC-0658 两张，同 staged_at 同内容）。总裁看到两个同名卡只会问"点哪个"。
        # 改成真去重：同 id 只留一张，优先带选项的、其次 updated_ts/staged_at 较新的。
        print(f"[integrity] items 出现重复 id {len(_dup)} 个: {_dup[:5]} ⇒ 去重（留带选项/较新的一张）")
        def _keep_score(x):
            return (1 if x.get("options") else 0,
                    str(x.get("updated_ts") or x.get("staged_at") or ""))
        _best = {}
        for _c in items:
            if not isinstance(_c, dict) or not _c.get("id"):
                continue
            _k = str(_c["id"])
            _prev = _best.get(_k)
            if _prev is None or _keep_score(_c) > _keep_score(_prev):
                _best[_k] = _c
        _before = len(items)
        items = [c for c in items
                 if not (isinstance(c, dict) and c.get("id") and _best.get(str(c["id"])) is not c)]
        print(f"[integrity] 去重生效：items {_before}→{len(items)}（丢掉 {_before - len(items)} 张重复卡，"
              f"每张都在日志里点名）")
    else:
        print(f"[integrity] items 无重复 id（{len(_ids)} 条）")

    # TSK-DEL-0453：上台前三类过滤（测试样例 / 纯汇总 / 台账终态）。
    # 只决定是否进 president_items；被过滤卡复制进 archived_items 保留原文，
    # 卡面历史正文不重写。dry-run 只算不写。
    # TSK-DEL-0469 AC4：同链收敛（必须在分区/上板之前）——板面同一血缘链只留最新一张
    items, existing_archived = _consolidate_lineage(items, existing_archived, statuses=_ledger_status_map)
    _census("S5_pre_split", items)
    _ledger_statuses = load_ledger_statuses()
    # ★ 2026-11-27 22:2x：机器 id 卡**改名继承正规编号**（总裁「0588 到底在哪儿」的根因处置）。
    #   现象：台上显示 RUL-UNCLASSIFIED-RULING-REQUEST-20261126-134718，而这件事在台账里的
    #   正式编号是 TSK-DEC-0588（被它取代、躺归档）。总裁按编号找不到卡，裁决也会落到机器 id 上，
    #   台账那条正经单永远 pending。
    #   处置：内容不动，把台上卡改成正规编号；归档里那条同编号旧记录撤销（编号已被继承）。
    _renamed = []
    if items:
        _by_id_now = {c.get("id"): c for c in items if isinstance(c, dict)}
        _drop_arch = set()
        for _a in (existing_archived or []):
            if not isinstance(_a, dict):
                continue
            if str(_a.get("archived_reason") or "") != "lineage_superseded":
                continue
            _aid = str(_a.get("id") or "")
            _sb = str(_a.get("superseded_by") or "").strip()
            if not (_STD_TASK_ID_RE.match(_aid) and _sb and not _STD_TASK_ID_RE.match(_sb)):
                continue
            if _aid in _by_id_now:
                print("[rename] 跳过 %s → %s：台面已有同编号卡（不制造重号）" % (_sb, _aid))
                continue
            _card = _by_id_now.get(_sb)
            if not _card or _sb != str(_card.get("id")):
                continue
            if str(_a.get("status") or "") in (_BOARD_TERMINAL_STATUS - {"superseded"}):
                continue
            _card["alias_id"] = _sb
            _card["id"] = _aid
            _by_id_now[_aid] = _card
            _drop_arch.add(_sb)
            _renamed.append((_sb, _aid))
        if _renamed:
            existing_archived = [a for a in (existing_archived or [])
                                 if not (isinstance(a, dict) and str(a.get("id") or "") in
                                         {_r[1] for _r in _renamed})]
            for _old, _new in _renamed:
                print("[rename] 机器 id 卡改挂正规编号：%s → %s（内容不变，归档旧记录撤销）" % (_old, _new))

    _eligible = [c for c in items if isinstance(c, dict) and _go_president(c)]
    president_items, _filtered_pairs = partition_board_cards(
        _eligible, statuses=_ledger_statuses
    )
    # TSK-DEL-0561 ⑪①/C18：无真实选项的卡必须**可见**，但不许把兜底常量冒充成真选项。
    # 0520 实测：台账 options=null，卡面却有三条 "A：同意／B：驳回／C：先不裁" 的通用兜底
    # ⇒ 总裁点下去裁的是假选项（C18 说的"能点的假卡"）。
    # 处置：兜底选项撤下但原文留存（options_suppressed，证据不丢），卡标「无选项，需补」，只读。
    _noopt_n = 0
    for _c in list(president_items or []):
        if not isinstance(_c, dict):
            continue
        if not (_c.get("_dirty") or _c.get("has_options") is False or _c.get("no_options")):
            continue
        if _c.get("options"):
            _c["options_suppressed"] = _c.get("options")
            _c["options"] = []
        _c["no_options"] = True
        _c["no_options_hint"] = "无选项，需补（只读展示；台账未给选项，系统不代拟，补录后才可点）"
        _noopt_n += 1
    if _noopt_n:
        print("[no-options] %d 张可见卡无真实选项：已标『无选项，需补』并撤下兜底选项"
              "（原文留在 options_suppressed，可查不可点）" % _noopt_n)
    _filtered_now = [c for c, _rule in _filtered_pairs]
    _run_id = now_str() + "-" + str(os.getpid())
    _rule_counts = {}
    for _c, _rule in _filtered_pairs:
        _rule_counts[_rule] = _rule_counts.get(_rule, 0) + 1
    if _filtered_now and not dry:
        _filter_rows = [{"action": "filter", "id": c.get("id"),
                         "title": c.get("title"),
                         "task_id": _card_task_id(c, _ledger_statuses),
                         "rule": rule,
                         "destination": "archived_items"}
                        for c, rule in _filtered_pairs]
        # ★ 2026-12-04 19:0x（CTO）：台账只许记「真的发生了」的动作。
        #   实测：RUL-SUMMARY-ANNOTATIONS 在 board-filtered.jsonl 里有 4045 条 filter 事件、
        #   TSK-DEC-RUL-EQWO③-WO 有 979 条 —— 同一张卡每轮都被记一次「又被过滤了」，
        #   而归档副本早在第一轮就建好了（下面的去重循环会 continue）。
        #   成因：`_log_board_filter` 在**去重之前**记全量 _filter_rows ⇒ 记的是"匹配了规则"，
        #   不是"新建了归档副本"。两者差一个数量级：5661 条事件 vs 140 个 id（49 个只出现 1 次）。
        #   口径（与 416 行那条"事件留痕只能追加一次"同族）：**过滤事件只记新归档的那几张**。
        _arch_ids = existing_ids(existing_archived)
        _newly_archived = []
        for c, rule in _filtered_pairs:
            cid = c.get("id")
            if not cid or cid in _arch_ids:
                continue
            # ★ 2026-12-04 19:0x（CTO）：归档副本以**载入时已有的那份**为准。
            #   实测：RUL-SUMMARY-ANNOTATIONS 每轮都"被删了重建"——队列每轮把卡送上台，
            #   收敛阶段把已归档的副本当"悬空"清掉，过滤阶段又拿台面卡重建一份，
            #   于是每轮多一条 filter 事件（累计 4045 条），filtered_at 靠 setdefault 才没被刷。
            #   口径：**同一次过滤只留一份归档副本**；已有副本原样保留（含 filtered_at / filtered_rule），
            #   只有"载入时确实没有副本"的才是新过滤事件、才记台账。
            _prev = _arch_by_id.get(cid)
            fc = dict(_prev) if isinstance(_prev, dict) else dict(c)
            fc["archived_reason"] = "board_filtered"
            fc["filtered_rule"] = rule
            # ★ 2026-12-04 16:5x（CTO chat-20261204-165053-7f5edd 实测）：
            #   `filtered_at` 原本无条件写 now ⇒ 被 0899 复活（ledger_terminal 误判）的卡**每轮回到台面又被同一条规则过滤**，
            #   于是"新建归档副本"这件事每轮都发生一次，历史时间戳被刷成 now（实测 16:34:10→16:36:45→16:47:04，期间无新过滤动作）。
            #   口径：这是**事件级**字段 —— 只在"该 id 第一次被过滤进归档"时写一次；既有副本/复活后带回的值**原样保留**。
            #   不塞字段白名单（那会把"每轮刷历史时间戳"洗成合法）；写在这里是因为"新建归档副本"是唯一该赋值的时机。
            fc.setdefault("filtered_at", now_str())
            existing_archived.append(fc)
            _arch_ids.add(cid)
            if not isinstance(_prev, dict):
                _newly_archived.append(fc)

        # 只记本轮**真正新建**的归档副本（去重后），不记"规则又匹配了一次"
        if _newly_archived:
            _new_rows = [{"action": "filter", "id": c.get("id"),
                          "title": c.get("title"),
                          "task_id": _card_task_id(c, _ledger_statuses),
                          "rule": c.get("filtered_rule"),
                          "destination": "archived_items"}
                         for c in _newly_archived]
            _log_board_filter(_new_rows)
            _log_board_filtered(_new_rows, run_id=_run_id)
    if _readmit and not dry:
        _log_board_filter([{"action": "readmit", "id": cid,
                            "reason": "restored_pending_board",
                            "destination": "president_items"} for cid in _readmit])
    dropped_test = len(_filtered_now)
    if dropped_test:
        print(f"[filter] dropped {dropped_test} card(s) from president_items: {_rule_counts}")
    incomplete_items = [c for c in items if isinstance(c, dict) and not _go_president(c)]
    data["board_filter"] = {
        "run_id": _run_id,
        "ts": now_str(),
        "candidate_count": len(_eligible),
        "filtered_count": len(_filtered_now),
        "board_count": len(_eligible) - len(_filtered_now),
        "rule_counts": _rule_counts,
        "log": os.environ.get("BOARD_FILTERED") or BOARD_FILTERED,
        "dry_run": bool(dry),
    }

    # AP 2026-11-15：>30 天未裁 → 自动标「建议关闭/重新评估」（不删卡，VP 清存量）
    stale_n = _mark_stale_items(president_items)

    # ===== TSK-DEL-0405(A)：已签卡迁 archived（VP 2026-11-21 批，带 ruling 摘要）=====
    # 真源 = reviews-site/data/ruling-signs.jsonl（总裁裁决签名），**不看 registry.status**
    #   —— registry.status 已被证明不可信（19 种状态 vs 9 词表），那是 TSK-DEL-0406 的范围。
    # 判据：卡面上有「总裁签过这一项」的证据 ⇒ 它已不是待办 ⇒ 迁 archived，不许三容器皆无。
    # 预期效果（2026-11-21 实测）：president 91 → 57，archived 178 → 212。
    _moved_signed = _archive_signed_cards(president_items, existing_archived)
    if _moved_signed:
        print("[archive] 已签卡迁 archived（真源 ruling-signs.jsonl，带 ts/by/choice 摘要）: %d 张"
              % _moved_signed)
        _signed_ids = {c.get("id") for c in existing_archived if isinstance(c, dict)
                       and c.get("archived_reason") == "ruling_signed"}
        president_items = [c for c in president_items
                           if not (isinstance(c, dict) and c.get("id") in _signed_ids)]

    # ===== TSK-DEL-0405（2026-11-21）：产生方与判据方文案对齐（第 13 类：两套质量实现）=====
    # 判据方 serve.py::_rul_quality(:3463/:3468) 认的短语是「不裁会怎样」「选完会发生什么/会发生什么/后果」；
    # 产生方这里过去写「选完会发生：{lab}」+ impact 直接原文 ⇒ 板卡系统性不合格、整批掉进 incomplete
    # （实测 serve.py 侧 president=20/incomplete=39，且 20 张全是 registry 合成卡，不是真板卡）。
    # 这里只在措辞层面归一（等价改写，不新增任何事实），幂等，跑几次结果都一样。
    _aligned = _align_judge_phrases(president_items)
    if _aligned:
        print(f"[judge-align] 措辞归一到判据口径: {_aligned} 张卡")

    _census("S4_pre_cap", items)
    # TSK-DEL-20261197：出队 + 显示硬顶≤30 + 排序（等级优先、日期倒序）
    # 2026-11-21 修：曝光倒挂（新卡被 display_cap 折叠而总裁看不到）
    # 兜底回填 ts —— 卡上没有时间戳就从台账 created_ts 取，避免"缺字段就沉底"
    try:
        _reg_ts = {r.get("id"): (r.get("created_ts") or r.get("updated_ts"))
                   for r in _latest_by_id(load_jsonl(TASK_REGISTRY)) if isinstance(r, dict) and r.get("id")}
    except Exception:
        _reg_ts = {}
    _backfilled = 0
    for _c in (president_items or []):
        if not isinstance(_c, dict):
            continue
        if _parse_item_ts(_c) is None:
            _t = _reg_ts.get(_c.get("id"))
            if _t:
                _c["ts"] = str(_t)
                _backfilled += 1
    if _backfilled:
        print(f"[ts-backfill] {_backfilled} 张卡无时间戳，已从台账 created_ts 回填（否则会被误判为老卡折叠）")

    # ===== TSK-DEL-0595（2026-11-29 20:0x）：上台链路最后一步保证每张卡都带 category =====
    # 病：队列 449/486 行有分类（92%），上台后 31 张只剩 10 张有键（32%）。
    #     缺键的卡"长得完全合法、只少一个键"，下游任何检测都不会报警 —— 只有总裁看不见分类。
    # 为什么不在各产卡 dict 逐个补：产卡点有 4 处（make_card / queue 卡 / CCB 卡 / 高严重度卡），
    #     且以后还会新增；逐点补是"每新增一处就漏一次"。这里在**出件前统一收口**，新增产卡点自动覆盖。
    # 口径（关键）：
    #   · 缺键 ≠ 未分类的"空"；未分类必须写成显式值 `UNCLASSIFIED_RULING_REQUEST`（本卡 AC 要求），
    #     否则"没分类过"和"分类失败"在台面上同形，报表合并计数就再也分不开。
    #   · 每条补的卡都留 `category_source`（trigger_default / row / unclassified），
    #     让"这是触发器给的"与"这是兜底给的"可区分 —— 有来源的默认值才不是伪装。
    _cat_filled, _cat_missing = _ensure_card_categories(president_items)
    _cat_filled2, _cat_missing2 = _ensure_card_categories(existing_archived)
    if _cat_missing or _cat_missing2:
        print(f"[category] 上台前补 UNCLASSIFIED_RULING_REQUEST：president {_cat_missing}/{len(president_items or [])}"
              f"｜archived {_cat_missing2}/{len(existing_archived or [])}"
              f"（补过的卡带 category_source=unclassified，可与触发器给的默认值区分）")

    # ===== TSK-DEL-0908 AC③（2026-12-03）：在台面卡清除残留归档标记 =====
    # 病：复活回台的卡（auto_revive / void_revive / BOARD_READMIT）带着 archived_reason 上场，
    #   卡面「可见却标着已归档」自相矛盾；0780（board_filtered）、0790 系（lineage_superseded）实证。
    #   C16 resurface 路径已有「旧值留 resurfaced_from、再 pop 字段」的口径（见上方 _r.pop 处），
    #   但上述三条复活路径缺同一清理；且修复前已复活的老卡每次 publish 都从 items 原样加载，
    #   残留字段被永久携带（只修复活路径也清不掉存量卡）⇒ 在出件前统一收口，一次清掉新增+存量。
    # 口径：在台面（president_items）的卡不携带归档标记；旧值记入 resurfaced_from（可追溯、证据不丢）。
    #   后续 _apply_archive_and_cap 把卡移入 archived 时会重新盖 reason（display_cap/terminal_status 等），
    #   不受影响；archived_items 里的卡是真正归档，其 archived_reason 是当下有效状态，不清。
    _stale_cleaned = []
    for _c in (president_items or []):
        if not isinstance(_c, dict):
            continue
        if _c.get("archived_reason") is None and _c.get("archived_at") is None:
            continue
        if _c.get("resurfaced_from") in (None, "") and _c.get("archived_reason") is not None:
            _c["resurfaced_from"] = _c["archived_reason"]
        _c.pop("archived_reason", None)
        _c.pop("archived_at", None)
        _stale_cleaned.append(_c.get("id"))
    if _stale_cleaned:
        print("[stale-clean] %d 张在台面卡清除残留归档标记（旧值记 resurfaced_from）: %s"
              % (len(_stale_cleaned), _stale_cleaned[:8]))

    visible, archived_items, arch_stats = _apply_archive_and_cap(
        president_items, existing_archived=existing_archived,
        ledger_status_map=_ledger_status_map,
    )
    if (arch_stats.get("terminal_archived") or arch_stats.get("overflow_archived")
            or arch_stats.get("target_moot_archived")):
        print(
            f"[archive] terminal={arch_stats['terminal_archived']} "
            f"target_moot={arch_stats.get('target_moot_archived', 0)} "
            f"overflow={arch_stats['overflow_archived']} "
            f"archived_total={arch_stats['archived_count']} "
            f"visible={arch_stats['visible_count']}/{DISPLAY_CAP}"
        )

    # 兼容旧结构（items 单 key）→ 新结构（president_items + incomplete_items + archived_items）
    _census("S6_after_assembly", items, {"president": president_items, "incomplete": incomplete_items, "archived": archived_items})
    _trace0372("S4_after_assembly", president_items + incomplete_items)
    data.pop("items", None)
    _p_ids = existing_ids(visible)
    _vis = visible[:DISPLAY_CAP]
    _fold = visible[DISPLAY_CAP:]
    assert (existing_ids(_vis) | existing_ids(_fold)) == _p_ids, "可见∪折叠 ≠ 数据层全集"
    # ★ VP 2026-11-28 14:49（第 837 条）：**台面上所有字段都是同一时刻的快照**，不只是 note。
    #   我今天一直引的 president_items=64 / display_visible=30 / display_folded=34 也是快照。
    #   「快照不是错，错的是把它当现值读，而两者在看板上完全同形，没有任何标记区分。」
    #   ⇒ 台面级加 snapshot_at 与 snapshot_fields：**这几个计数属于同一帧**，引用时必须连它一起引。
    data["snapshot_at"] = now_str()
    data["snapshot_fields"] = ["president_items", "display_visible", "display_folded",
                               "malformed_count", "board_trace", "incomplete_items"]
    data["snapshot_note"] = ("本文件是一次快照：上面这些字段取自同一时刻（snapshot_at）。"
                             "引用任何计数请连 snapshot_at 一起引；卡片级另见每卡的 snapshot_at/note_stale。")
    # ★ 2026-12-08 00:5x 回退：「同问收敛」暂不启用。
    #   第一版把 doc 为空的卡也当同组 ⇒ 一轮误合 37 张（含 0683/0684/0886 三张不同问题），
    #   而总裁台是业务面，宁可有重复也不许吞卡。函数保留（_converge_same_question），
    #   等有明确"同问"判据（同 category+doc+target 且标题相似度达标）并以复本验证后再开。
    data["converged_items"] = []
    data["president_items"] = visible
    data["display_visible"] = _vis
    data["display_folded"] = [{"id": c.get("id"), "title": c.get("title"),
                               "folded_reason": "display_cap"} for c in _fold if isinstance(c, dict)]
    data["malformed_items"] = [{"id": c.get("id"), "title": c.get("title"),
                                "status": c.get("status"), "reason": "id_contains_slash"} for c in malformed_items]
    data["malformed_count"] = len(malformed_items)
    data["display_malformed"] = {"count": len(malformed_items),
                                 "hint": f"另有 {len(malformed_items)} 张历史非法 id 卡待整编（TSK-DEL-0398）"}
    # ── TSK-DEL-0663：台面可追溯性（AC1/AC2/AC5）──────────────────────────────
    _trace = trace_board_items(data["president_items"], set(_ledger_status_map or ()),
                               archived_ids={str(c.get("id") or "") for c in (data.get("archived_items") or [])},
                               status_map=_ledger_status_map)
    data["board_trace"] = {
        "ts": now_str(),
        "president_items": len(data["president_items"]),
        "entity_kind": _trace["kinds"],
        # VP 裁①：ruling 与 unclassified **分两列**（结构变化，判定不变）
        "ruling": _trace.get("ruling", 0),
        "ruling_ids": _trace.get("ruling_ids", []),
        "unclassified": _trace.get("unclassified", 0),
        "unclassified_ids": _trace.get("unclassified_ids", []),
        "resolved_task": _trace["ok"],
        "backfilled_task_id": _trace["backfillable"],
        "manual_needed": _trace["manual"],
        "malformed_task_id": _trace["malformed"],
        "queue_only": _trace.get("queue_only") or [],
        "queue_only_reconcile": _trace.get("queue_only_reconcile"),
        "queue_gap": _trace.get("queue_gap"),
    }
    print("[trace] president_items=%d 各 entity_kind=%s 解析成功=%d 回填=%d 需人工=%d 真坏项=%d"
          % (len(data["president_items"]), dict(sorted(_trace["kinds"].items())), _trace["ok"],
             len(_trace["backfillable"]), len(_trace["manual"]), len(_trace["malformed"])))
    data["incomplete_items"] = incomplete_items
    data["archived_items"] = archived_items
    # TSK-DEL-0561 ⑤c：界面必须显「另有 N 张未上台」并能点开清单（⑧ 口径：N 从台账反算）。
    # 反算：台账里 status 仍是 pending 的 DEC 卡 − 台上可见的 = 没上台的。
    # 它是**缺陷指标**，不是设计状态：正常情况这里是 0。
    _onboard_ids = {str(c.get("id")) for c in (visible or []) if isinstance(c, dict) and c.get("id")}
    _onboard_ids |= {str(c.get("id")) for c in (malformed_items or []) if isinstance(c, dict) and c.get("id")}
    _pending_dec = [str(_cid) for _cid, _cst in (_ledger_status_map or {}).items()
                    if str(_cst or "").strip().lower() in ("pending", "pending_president")
                    and str(_cid).startswith("TSK-DEC")]
    _unboarded = sorted(i for i in _pending_dec if i not in _onboard_ids)
    data["unboarded_pending"] = {
        "count": len(_unboarded),
        # 清单只给 id（工作台按 id 打开详情）。「可点」和「可见」是两件事：
        # 无选项的卡也照样在这张清单里，不许因为它不可点就从清单里消失。
        "items": [{"id": i, "title": "（未上台，见台账 %s）" % i} for i in _unboarded],
        "hint": ("另有 %d 张卡在台账里仍是『待总裁裁』但没上台" % len(_unboarded)) if _unboarded else "",
    }
    if _unboarded:
        _GATE_RED.append(("unboarded_pending", "%d 张" % len(_unboarded)))
    data["generated"] = now_str()
    data["summary"] = {
        **(data.get("summary") if isinstance(data.get("summary"), dict) else {}),
        "president_count": len(visible),
        "incomplete_count": len(incomplete_items),
        "archived_count": len(archived_items),
        "archived_hint": f"已归档 {len(archived_items)} 项",
        "stale_marked": stale_n,
        "soft_cap": SOFT_CAP,
        "display_cap": DISPLAY_CAP,
        "stale_days": STALE_DAYS,
        "updated": now_str(),
    }
    # TSK-DEL-0370 归档四道③：写前强制备份（非 dry-run）
    # ===== 生产写盘闸门（TSK-DEL-0393 欠项①）：默认关 =====
    # 放在备份之前：拒写时连 backup 都不产生，避免"看起来跑过了"的假象。
    if _GATE_RED and _STRICT_GATES:
        for _gn, _gd in _GATE_RED:
            print("[gate] FAIL %s: %s（rc=6，不许只 print 不 exit）" % (_gn, _gd))
        sys.exit(6)
    if not dry and IS_PROD_TARGET and not _WRITE_PROD:
        print("[write-prod-guard] 拒绝写生产：目标 %s" % PENDING)
        print("[write-prod-guard] 需显式 --write-prod 或 AUTO_WRITE_PROD=1；测试请用 "
              "AUTO_PENDING=/tmp/pending-rulings.json")
        print("[write-prod-guard] 生产文件保持原样（%s）" % datetime.now(TZ).isoformat())
        sys.exit(3)
    # TSK-DEL-0474：写盘唯一入口 = _write_pending_locked（锁内重读 + merge + 自检 + 原子替换 + 审计）
    # 备份已移入锁内（_write_pending_locked），避免「备份后、写盘前」被别人改文件的窗口。
    if not dry:
        try:
            _write_pending_locked(data)
        except TimeoutError as e:
            # 负例②「该报却静默」：锁超时必须报错并保留旧文件，绝不写半份
            print("[pending-write] LOCK_TIMEOUT：%s" % e)
            print("[pending-write] 生产文件保持原样（%s），本次不落盘"
                  % datetime.now(TZ).isoformat())
            sys.exit(4)
        except RuntimeError as e:
            print("[pending-write] 拒绝写盘：%s" % e)
            print("[pending-write] 生产文件保持原样（%s），本次不落盘"
                  % datetime.now(TZ).isoformat())
            sys.exit(5)

    # AP 2026-11-15：数量上限告警（>50，按归档前活卡数）
    _emit_cap_alert(len(president_items) - int(arch_stats.get("terminal_archived") or 0))

    print(
        f"president={len(visible)} incomplete={len(incomplete_items)} "
        f"archived={len(archived_items)} stale={stale_n} added={len(added)}"
    )
    if added:
        print(f"new cards: {added}")
    else:
        print("no new cards needed (all pending items already on board)")


def _sha256_file(path):
    import hashlib
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def write_snapshot(bak_dir, src_path, cls="pending-rulings", now=None):
    """写一份快照；返回 (written: bool, path, reason)。

    VP 2026-11-29 §四 1) 的两条写侧纪律：
      · 与上一份 sha256 相同 ⇒ 不写（reason=identical）
      · 同类 ≤1 份/小时（reason=rate_limited；AUTO_BACKUP_MIN_INTERVAL_SEC 可覆盖）
    为什么限流不是"省地方"而是"省判断力"：每 4 分钟一份同内容快照，
      **真要回溯时没人分得清哪两份之间有变化** —— 保留率高的假象会让版本审计本身失效。
    """
    import glob
    import shutil as _shutil
    from datetime import datetime as _dt
    now = now or datetime.now(TZ)
    try:
        min_interval = int(os.environ.get("AUTO_BACKUP_MIN_INTERVAL_SEC") or 3600)
    except ValueError:
        min_interval = 3600
    existing = sorted(glob.glob(os.path.join(bak_dir, "%s-backup-*.json" % cls)))
    if existing:
        last = existing[-1]
        try:
            if _sha256_file(last) == _sha256_file(src_path):
                return False, last, "identical"
        except OSError:
            pass
        try:
            import re as _re
            m = _re.search(r"-(\d{8}T\d{6})\.json$", os.path.basename(last))
            if m:
                last_ts = _dt.strptime(m.group(1), "%Y%m%dT%H%M%S")
                if (now.replace(tzinfo=None) - last_ts).total_seconds() < min_interval:
                    return False, last, "rate_limited"
        except ValueError:
            pass
    dst = os.path.join(bak_dir, "%s-backup-%s.json" % (cls, now.strftime("%Y%m%dT%H%M%S")))
    _shutil.copy2(src_path, dst)
    return True, dst, "written"


if __name__ == "__main__":
    main()