#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""task-update.py — 事务状态流转（确定性）

职责：
1. 按状态机校验流转合法性
2. 追加新行到 task-registry.jsonl（不改历史行）
3. 记录状态变更原因
4. 支持：状态流转 / 指派 / 关闭（需验证）/ 重开（需理由）

状态机：
  DEL: open → in_progress → blocked → verified → closed
  GRV: open → in_progress → blocked → closed
  DEC: pending → ruled → executed → closed
       ruled → pending（受控重裁：仅 --rerule 且 --reason 写明依据）
  任何状态 → open（重开，需理由）

用法：
  # 状态流转
  python3 tools/task-update.py --id TSK-DEL-0001 --status in_progress

  # 指派
  python3 tools/task-update.py --id TSK-DEL-0001 --owner chenzhengfei

  # 关闭（需验证）
  python3 tools/task-update.py --id TSK-DEL-0001 --status closed --verify "门禁全绿"

  # 重开（需理由）
  python3 tools/task-update.py --id TSK-DEL-0001 --status open --reason "总裁驳回"

  # DEC 受控重裁（ruled → pending，必须显式 --rerule + --reason）
  python3 tools/task-update.py --id TSK-DEC-0385 --status pending --rerule --reason "0385=A"

  # 修正已回台卡还挂 ruling=decided 的残留（仅 pending → pending）
  python3 tools/task-update.py --id TSK-DEC-0399 --status pending --rerule-fix --reason "0385=A 残留修复"

红线：
- 只追加，不改历史行
- 状态流转必须合法
- 关闭必须有验证
- 重开必须有理由
- 不写 /home/cx/vcompany
"""

import importlib.util
import hashlib
import json
import os
import pathlib
import re
import sys
import glob

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

_GATE_SHARED = {}


def _load_gate_module():
    """模块级取 task-gate（判据函数的**唯一来源**）。

    ★ 为什么要有这个函数（2026-11-29T01:2x 实测）：原来 `_gate()` 是**某个函数内部的闭包**，
      别的代码块调不到它 —— 我在 `--status verified` 那段直接写 `_gate()`，捕获到 NameError 后
      被自己的 except 吞成"解析失败"，表现为"参数没生效"而不是"代码写错了"。
      ⇒ 判据函数必须**一处定义、多处调用**；闭包里的定义等于没有定义（同 §"同一字段多条入口"）。
    """
    if _GATE_SHARED.get("m") is not None:
        return _GATE_SHARED["m"]
    sp = importlib.util.spec_from_file_location("tg_shared", os.path.join(BASE_DIR, "tools", "task-gate.py"))
    m = importlib.util.module_from_spec(sp)
    sp.loader.exec_module(m)
    _GATE_SHARED["m"] = m
    return m
from datetime import datetime, timezone, timedelta

# 台账字段类型规约（唯一实现）：acceptance_criteria=str / test_cases=list[str]
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _ledger_fields as _lf  # noqa: E402

# TSK-GRV-0345：六段判据唯一实现（与 stage-president-item.py 同一份，禁止各写一套）
_SPEC = importlib.util.spec_from_file_location(
    "ruling_six", pathlib.Path(__file__).with_name("ruling-six-sections.py"))
_ruling_six = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(_ruling_six)
SIX_ERR_CODE = _ruling_six.ERR_CODE
BOARD_STATUSES = {"pending", "pending_president", "staged", "on_board"}

# 小脑唤醒闭环共享判定逻辑（设计 §3.3/§3.4/§3.9）；缺失则降级为旧行为（向后兼容）
try:
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import wake_core
except Exception:
    wake_core = None

# TSK-DEL-0479：change_history 形状非法的异常类型（append_row 抛出、调用方转成 rc≠0）
try:
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from ledger_row import LedgerShapeError as _LedgerShapeError
except Exception:                                                    # pragma: no cover
    class _LedgerShapeError(Exception):
        code = "E_HISTORY_SHAPE"
        message = "change_history 形状非法"

# 任务闭环确定性机制 v1（docs/04-ops/任务闭环确定性机制_V1.md）
try:
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import importlib.util as _ilu
    _spec = _ilu.spec_from_file_location("task_gate", os.path.join(
        os.path.dirname(os.path.abspath(__file__)), "task-gate.py"))
    task_gate = _ilu.module_from_spec(_spec)
    _spec.loader.exec_module(task_gate)
except Exception:
    task_gate = None

# TSK-DEL-0975 两根拆分：SW_ROOT=软件根（__file__ 算出，零字面量）；
# LEDGER_ROOT=台账根（registry/活名册/写出账，env 可覆）。本机两根同为仓根。
SW_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LEDGER_ROOT = os.environ.get("VCOMPANY_LEDGER_ROOT") or SW_ROOT
ROOT = LEDGER_ROOT  # 兼容旧引用；新代码按 P0-SPLIT.md 行表用 SW_ROOT/LEDGER_ROOT


def _both_roots():
    """TSK-DEL-0975：证据文件/commit 可能落在软件根或台账根 ⇒ 返回去重后的两根列表。
    本机两根相同 ⇒ 只返回一个根，行为不变；克隆时 env 指台账根则两根都查。"""
    return (BASE_DIR, LEDGER_ROOT) if LEDGER_ROOT != BASE_DIR else (BASE_DIR,)
# 生产=原路径；自测可经 TASK_REGISTRY 指向临时账本（与 task-register.py 一致；不设置时行为完全不变）
# 「不知道」的占位（2026-11-26 陈方弦复核后改）：**JSON null**，不用任何字符串。
#   原用 "0000-00-00T00:00:00+08:00" —— 四家解析器全拒（fromisoformat/strptime/date.fromisoformat/dateutil
#   都抛 "year 0 is out of range"），只骗得过"字符串比较"这一种；而 tools/task-gate.py:707 `_iso_to_ms`
#   是 `except: return 0` ⇒ 解析失败静默变 1970 年（silent fallback）。
#   ★ 更根本的问题不是"非法"，是"**一个有值的格子**"：长度一对齐，task-intent 就从
#     skipped_len_mismatch 变成 checked ⇒ 那几条从未被判过的用例被报告成"判过且没问题" =
#     **把看得见的缺口换成看不见的通过**。故：值必须是 null（不可能被误当成时刻），
#     并由 task-intent 输出第三态 checked_partial_unknown + ts_unknown_indices。
TS_UNKNOWN = None

REGISTRY = os.environ.get("TASK_REGISTRY") or os.path.join(LEDGER_ROOT, "data", "task-registry.jsonl")  # TSK-DEL-0975：台账根
CST = timezone(timedelta(hours=8))

# spec_gap（2026-11-22 VP 裁）：把"缺字段"表达成**可统计的已知缺口**，而不是空着
# 判据（VP 原话）：回填只能搬历史，不能造历史；造出来的判据比缺失更有害
# ★ 2026-11-29 陈方瑟复核 0661 后指出：`--mark-stage-state` **值域无界**（无 choices、写侧 str 强转）
#   ⇒ 手误 `queue-failed` / `Queue_Failed` 会让写侧成功、读侧（判据读 == "queue_failed"）静默不匹配，
#   两边都不报错，判据永远不触发 —— 与"恒跳过"同一退化。
#   同文件 `--spec-gap` 已有正确形态（choices=list(SPEC_GAP_ENUM)），此处照抄。
#   新增值必须同时改这里与读侧判据，否则等于给自己留一条静默通道。
STAGE_STATE_ENUM = (
    "queue_failed",      # 上台队列写入失败（只读/满/权限）—— 判据件 _test-stage-queue-failed-marker 的读侧
)

SPEC_GAP_ENUM = (
    "legacy_no_acceptance",        # 历史单据从未有验收标准（保持缺，不补写）
    "legacy_done_no_acceptance",   # 同上，且已是终态（done/closed/verified/accepted）
    "legacy_no_dedup_key",         # 历史单据从未有 dedup_key（按 id 生成会造假去重键）
)
# 每个 gap 要求对应字段**确实为空**（防止把有值的单据标成缺口）
SPEC_GAP_REQUIRE_EMPTY = {
    "legacy_no_acceptance": "acceptance_criteria",
    "legacy_done_no_acceptance": "acceptance_criteria",
    "legacy_no_dedup_key": "dedup_key",
}
_TERMINAL = {"done", "closed", "verified", "accepted", "canceled", "rejected"}

# 状态机：当前状态 → 允许转到的状态
STATE_MACHINE = {
    "DEL": {
        # v1 闭环机制（2026-11-06）：新增 proposed / done 两个规范状态，旧状态保留（只增不改）
        # TSK-DEV-0001：补 lobby 建单口径的入口状态，使「已建单直接认领」可流转
        "pending_dispatch": ["in_progress", "blocked", "closed"],
        "pending": ["in_progress", "blocked", "closed"],
        "proposed": ["in_progress", "blocked", "closed"],
        "open": ["in_progress", "blocked", "closed"],   # GOV-16 supersede
        "in_progress": ["blocked", "done", "verified", "closed"],
        "blocked": ["in_progress", "closed"],           # GOV-16 supersede
        "done": ["verified", "in_progress", "closed"],
        "verified": ["closed", "in_progress"],
        "closed": ["open", "proposed", "in_progress"],  # 重开
    },
    "GRV": {
        "proposed": ["in_progress", "blocked", "closed"],
        "open": ["in_progress", "blocked", "closed"],   # GOV-16 supersede
        "in_progress": ["blocked", "done", "closed"],
        "blocked": ["in_progress", "closed"],           # GOV-16 supersede
        "done": ["closed", "in_progress"],
        "closed": ["open", "proposed", "in_progress"],
    },
    "DEC": {
        # ★ 2026-11-27（总裁 16:44 裁 A / 并指出「这是 bug，为何还要我裁」）：
        #   原来 DEC 只有 pending→ruled 一条边，撤台只能拿 ruled 凑 ⇒ 会在台账里留一条
        #   **总裁从未做过的裁定**（我今天就这么干过一次，当场撤回）。撤台是机制缺口，不是政策题。
        #   新边语义：pending→withdrawn = 建单方自撤（作废），**不是裁决**；必须带作废理由，
        #   且只允许 DEC（见 main 里的 guard：写 withdrawn 必带 --reason 且理由含作废标记）。
        "pending": ["ruled", "withdrawn"],
        "withdrawn": ["pending"],  # 撤错了可恢复（同 ruled→pending 的受控回退口径）
        "ruled": ["executed", "pending"],  # TSK-DEL-0448：受控重裁边；main 里强制 --rerule+--reason
        "executed": ["closed"],
        "closed": ["open"],  # 重开
        # TSK-DEL-0577（F19）：closed→open 早就声明了，但 open 既不在词表里也没有出边
        #   ⇒ ① 状态校验先拦（"非法状态: open"）② 只补词表则在任何后续流转上撞
        #   "未知状态: open"（死锁从门外搬进门里）。入口与出口必须同一批落地。
        "open": ["pending", "ruled", "closed", "withdrawn"],  # 重开后也可撤台（我今天就把 0575 从 ruled 重开成 open）
    },
    # TSK-DEV-0001（VP 2026-11-18 裁）：DEV 类此前完全缺失 ⇒ 认领/流转全部被拒。
    # pending_dispatch / pending 为 lobby 建单口径（chenzhengluo 批次），保留并可直接认领。
    "DEV": {
        "pending_dispatch": ["in_progress", "blocked", "closed"],
        "pending": ["in_progress", "blocked", "closed"],
        "open": ["in_progress", "blocked"],
        "in_progress": ["blocked", "done", "executed", "verified", "closed"],
        "blocked": ["in_progress"],
        "done": ["verified", "in_progress", "closed"],
        "executed": ["closed", "in_progress"],
        "verified": ["closed", "in_progress"],
        "closed": ["open", "in_progress"],  # 重开
    },
}

# 合法状态集合（用于校验）
VALID_STATUSES = {
    "DEL": {
        "proposed", "open", "in_progress", "blocked", "done", "verified", "closed",
        # 存量口径（只增不改）：lobby 建单与历史批次留下的状态
        "pending", "pending_dispatch", "accepted", "ready", "partial_done", "canceled",
        # ★ 2026-11-29（陈方弦 §9.326）：台账里 **canceled(49) 与 cancelled(6) 两种拼写并存**
        #   （行级实测，registry 同一份）。少一个字母的排除表安静得像一次正确的排除 ⇒ 两个都收。
        "cancelled",
    },
    "DEV": {
        "pending_dispatch", "pending", "open", "in_progress", "blocked",
        "done", "executed", "verified", "closed",
    },
    "GRV": {"proposed", "open", "in_progress", "blocked", "done", "closed"},
    # TSK-DEL-0577（F19）：补 open —— 与 STATE_MACHINE["DEC"]["closed"]=["open"] 的声明对齐
    "DEC": {"pending", "ruled", "executed", "open", "closed", "withdrawn"},
}


def now_iso():
    return datetime.now(CST).strftime("%Y-%m-%dT%H:%M:%S+08:00")


def load_registry():
    """读取 registry，返回所有行"""
    if not os.path.exists(REGISTRY):
        return []
    # 2026-11-27（陈方瑟 15:50：注入一条半行 ⇒ 本工具 JSONDecodeError 全废）：
    # 改走 tools/_ledger_io.read_rows —— 坏行**告警并跳过**，一行脏数据不该让所有写操作崩掉。
    # 坏行本身由 tools/task-ledger-check.py 点名到行号去修，不在这里吞掉。
    from _ledger_io import read_rows
    lines, _bad = read_rows(REGISTRY, who="task-update")
    return lines


def _apply_spec_gap(row, current, gaps):
    """把 spec_gap 合并进行；校验「缺口要求的那一列确实为空」，否则拒（防误标）"""
    if not gaps:
        return row, None
    for g in gaps:
        field = SPEC_GAP_REQUIRE_EMPTY.get(g)
        if field and str(row.get(field) or "").strip():
            return row, ("E_SPEC_GAP_MISMATCH",
                         "标 %s 但 %s 已有值（%r）——缺口标签不能贴在已填字段上"
                         % (g, field, str(row.get(field))[:40]))
        if g == "legacy_done_no_acceptance" and str(row.get("status") or "") not in _TERMINAL:
            return row, ("E_SPEC_GAP_MISMATCH",
                         "legacy_done_no_acceptance 要求终态，当前 status=%r" % (row.get("status")))
    row["spec_gap"] = sorted(set(list(current.get("spec_gap") or []) + list(gaps)))
    return row, None


def get_latest(entry_id):
    """获取某个 id 的最新行"""
    rows = load_registry()
    latest = None
    for row in rows:
        if row.get("id") == entry_id:
            latest = row
    return latest


# ★★ 2026-12-01T08:5x（陈正齐独立验收 TSK-DEL-0778 抓到，实测复现）：
#   `get_latest()` **逐字返回末行**，不合并历史行。一旦某次写入落了"部分行"（缺 status 等键），
#   下一行 `new_row = dict(current)` 就把缺键**继承下来** ⇒ 越写越瘦，最后 status 永久消失。
#   实测量化：全台账末行唯一 1724 张卡，末行无 status 的 = 1（TSK-DEL-0778，3 行 6/6/8 键）。
#   症状：`task-gate` 拿 `status=None` ⇒ «当前状态无法识别» ⇒ **任何状态流转都被拒**
#   ⇒ 自救路径全断（能写 status 的都要过 gate，gate 又要求 status）。
#   修法（陈正齐建议①，本处采纳）：**写路径读合并视图**，部分行只允许"新增字段"，不允许"丢失字段"。
#   注意：只改写路径，**不改 `get_latest()` 的既有口径**（51 个工具按"末行即真值"读，动它风险大）。
def merged_row(entry_id):
    """按 id 合并全部行（后行覆盖前行）——仅写路径用，给"部分行"自愈。

    返回 (merged, sources)：merged 是全字段视图；sources 是合并到的行号列表（便于留痕）。
    """
    rows = load_registry()
    merged, sources = {}, []
    for i, row in enumerate(rows, 1):
        if row.get("id") == entry_id:
            merged.update(row)
            sources.append(i)
    return merged, sources


# 写路径的"必留键"：这些键丢了，卡片会变成不可流转、不可追溯的孤儿。
_MUST_KEEP = ("id", "category", "title", "status", "owner_seat", "created_ts")


def validate_transition(category, from_status, to_status):
    """校验状态流转是否合法"""
    if category not in STATE_MACHINE:
        return False, f"未知类别: {category}"
    
    sm = STATE_MACHINE[category]
    
    # 重开：任何状态 → open（需理由）
    if to_status == "open":
        return True, "重开（需理由）"
    
    if from_status not in sm:
        return False, f"未知状态: {from_status} (类别 {category})"
    
    allowed = sm.get(from_status, [])
    if to_status not in allowed:
        return False, f"非法流转: {from_status} → {to_status} (类别 {category})。允许: {allowed}"
    
    return True, "OK"


# TSK-GRV-0344④：与 serve.py 共用同一把跨进程锁（data/.task-registry.lock），
# 避免「serve 整体重写 vs task-update 追加」互相覆盖；追加用 O_APPEND 单次写，不先读全文。
TASK_REG_LOCK = os.path.join(os.path.dirname(REGISTRY), ".task-registry.lock")


def _task_registry_flock(timeout=30.0):
    """跨进程锁。**可重入**：main() 已持进程级锁时直接借用，不再重复加锁
    （2026-11-27：加了 main 全程锁后，append_row 再对同一文件 flock 会自己等自己 ⇒ TimeoutError）。"""
    import fcntl
    import time as _time

    if _LOCK_FH is not None:
        return _LOCK_FH.fileno()   # 借用外层持锁 fd；调用方 close 前会走到下面的 unlock 分支

    os.makedirs(os.path.dirname(TASK_REG_LOCK), exist_ok=True)
    fd = os.open(TASK_REG_LOCK, os.O_CREAT | os.O_RDWR, 0o644)

    # 2026-11-27（陈方瑟 16:08）：入口分流，别让"忘了先持锁"白等满 timeout。
    # 本文件里 _task_registry_flock 只有 append_row 一个调用点，而 main 已 _acquire_process_lock()
    # 包住 _main_locked() ⇒ 正常路径进来时 _LOCK_FH 必非 None。所以：
    #   ①立刻能拿到锁 ⇒ 没人持有却没人先持锁 = 编程错误（漏了 _acquire_process_lock）=> 立即 raise
    #   ②拿不到锁   ⇒ 别的进程持有 = 正常竞争 => 走下面的带超时等待（这才是 timeout 存在的理由）
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        pass
    else:
        fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)
        raise RuntimeError(
            "_task_registry_flock 被调用时本进程未持锁、且锁当前没人持有 => 调用方漏了 _acquire_process_lock()。"
            "次序：先 _acquire_process_lock()（它设置 _LOCK_FH），之后 _task_registry_flock 才能复用同一把锁。"
            "不等 timeout：这是编程错误，等 30 秒也等不到别人放锁。")

    end = _time.time() + timeout
    while True:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return fd
        except OSError:
            if _time.time() > end:
                os.close(fd)
                raise TimeoutError(
                    "task-registry lock timeout（%.1fs）—— 两种可能：①别的进程正持有台账锁；"
                    "②本进程已持有锁但没走 _acquire_process_lock 的 early return 路径"
                    "（顺序约定：main 里先 _acquire_process_lock()，之后 _task_registry_flock 才能复用）" % timeout)
            _time.sleep(0.05)


def _history_baseline_len(task_id):
    """磁盘上该 id 最新一行的 change_history 条目数（新单=0）。

    TSK-DEL-0479：台账 append-only ⇒ 只有"超出底行的那几条"是本次追加，
    历史形状不改也不因新门禁失效（否则存量 3527 条无 action 的老记录会连锁炸）。
    """
    base = 0
    try:
        with open(REGISTRY, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    d = json.loads(line)
                except Exception:
                    continue
                if (d.get("id") or d.get("task_id")) == task_id:
                    ch = d.get("change_history")
                    base = len(ch) if isinstance(ch, list) else 0
    except FileNotFoundError:
        return 0
    except Exception:
        return 0
    return base


def _current_top_action(task_id):
    """磁盘上该 id 最新一行的**顶层 action**（新单/无则 None）。

    2026-12-04：AC⑦ 写门只该管「本次写入引入或改动的 action」。
    存量行可能带历史 action（note / status_fix / note_append 等，写在声明表生效之前），
    若拿新规则追溯校验，这些卡会被**永久锁死**（TSK-DEC-0007/0041/0728 实测，
    TSK-GRV-0383 也曾被卡）。判断"是不是本次改的"唯一的依据就是磁盘上的上一行。
    """
    act = None
    try:
        with open(REGISTRY, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    d = json.loads(line)
                except Exception:
                    continue
                if (d.get("id") or d.get("task_id")) == task_id:
                    act = d.get("action")
    except FileNotFoundError:
        return None
    except Exception:
        return None
    return act


def _signer_attribution(claimed):
    """核验人归属判定（陈方端 2026-12-05 12:2x 的洞，CTO 落地）。

    现场：`verified_by_ag=chenfangduan` 由**执行方会话**（session-b4aab3f8…，陈方思）写入。
    她确实签了，但机判分不出「我自己写」与「执行方替我写」——
    因为 `--verified-by` 连 sid 都不看，任何会话都能把任何人的名字写成核验人。

    判定（fail-closed 的两档，**没有第三档放行**）：
      attributed   writer 会话可解析，且其 clone == 声明核验人 ⇒ 放行，落 verified_by_ag_source="session"
      mismatched   writer 可解析但 ≠ 声明核验人         ⇒ **拒**（E_VERIFIER_NOT_SIGNER）
      unattributed writer 解析不出（没 sid / 不在 clones.json）⇒ 允许写但要落
                   verified_by_ag_source="unattributed"，并由 C4b 在**关单时拒**
                   （写入口留一条路，关单口必须关：否则历史脚本全废，而洞照样开）

    为什么不是"解析不出就拒"：_test-* 夹具与批处理没有 sid，一刀切会把正常路径一起关掉；
    但"没有归属的核验"绝不能关单 —— 那是本洞的实质。
    """
    claim = str(claimed or "").strip()
    sid = os.environ.get("DSH_SESSION_ID", "").strip()
    writer = _clone_of_session() if sid else ""
    if not claim:
        return ("", "", "空核验人")
    if not writer:
        return ("unattributed", "", "写入会话解析不出席位（sid=%r）" % (sid or "(无)"))
    try:
        _rs = _resolve_seat(claim)          # ★ 返回 (seat, how) 二元组，不是标量（本判据首跑就踩了这个）
        claimed_seat = _rs[0] if isinstance(_rs, (tuple, list)) else _rs
    except Exception:
        claimed_seat = None
    if not claimed_seat:
        # 解析不出的名字交给既有的 rc=22 路径（E_VERIFIED_BY_UNKNOWN）—— 这里不抢它的判定，
        # 否则"写了个瞎名字"与"代签真名字"会被压成同一个码，两种病分不开。
        return ("unresolvable", writer, "声明核验人 %r 解析不出席位" % claim)
    if claimed_seat == writer:
        return ("session", writer, "写入会话 %s == 声明核验人 %s" % (writer, claimed_seat))
    return ("mismatched", writer,
            "写入会话 %s ≠ 声明核验人 %r（解析为 %r）" % (writer, claim, claimed_seat))


def _clone_of_session():
    """DSH_SESSION_ID → clones.json 的 clone_id（解析不到返回 ""，绝不猜、不自报）。"""
    sid = os.environ.get("DSH_SESSION_ID", "").strip()
    if not sid:
        return ""
    try:
        with open(os.path.join(LEDGER_ROOT, "config", "agnet", "clones.json"), encoding="utf-8") as _f:  # TSK-DEL-0975：活名册走台账根
            _d = json.load(_f)
        for _c in (_d.get("clones") or []):
            if str(_c.get("sid_current") or "").strip() == sid and _c.get("clone_id"):
                return str(_c["clone_id"])
    except Exception:
        return ""
    return ""


def _actor_fields(purpose="change"):
    """TSK-DEL-0524 问题③：`by` 不得硬编码 chenxiaojiu（5741 条里 94% 都是它，174 条是命令行参数）。

    取值域（VP 2026-11-26 23:07 提醒的坑，写清在字段名上，别让读者误以为是分身级）：
      by_session = 会话 sid（分身级，最细）
      by_clone   = clones.json 的 ledger_actor（**clone 级**；一个 clone 可有多个分身）
      by         = 兼容旧读者，逐字等于 by_clone（语义=clone 级，不是分身级）
      ★ sid → clone 可推；clone → sid **不可推**（一 clone 4 分身时无从回指）
    解析不到 ⇒ 写 "unknown:<no-session>"，绝不自报成别人（宁可留洞，不留假证据）。
    """
    sid = os.environ.get("DSH_SESSION_ID", "").strip()
    explicit = os.environ.get("TASK_ACTOR", "").strip()
    clone_id, actor = _clone_and_actor_of_session()
    if explicit:
        clone_id, actor = clone_id or explicit, explicit
    if not actor:
        return {"by": "unknown:<no-session>", "by_clone": "unknown:<no-session>",
                "by_session": sid or "(unknown)"}
    # by      = 台账 actor（clones.json 的 ledger_actor；旧行的 `by` 就是这个取值域）
    # by_clone = clone_id（更粗一层：main / chenfangjin…；与 actor 可能不同名，如 main→chenxiaojiu）
    return {"by": actor, "by_clone": clone_id or actor, "by_session": sid or "(unknown)"}


def _clone_and_actor_of_session():
    """sid → (clone_id, ledger_actor)。解析不到返回 ("", "")，绝不猜、不自报成别人。"""
    sid = os.environ.get("DSH_SESSION_ID", "").strip()
    if not sid:
        return "", ""
    try:
        with open(os.path.join(LEDGER_ROOT, "config", "agnet", "clones.json"), encoding="utf-8") as _f:  # TSK-DEL-0975：活名册走台账根
            _d = json.load(_f)
        for _c in (_d.get("clones") or []):
            if str(_c.get("sid_current") or _c.get("session_id") or "").strip() == sid:
                return (str(_c.get("clone_id") or ""),
                        str(_c.get("ledger_actor") or _c.get("clone_id") or ""))
    except Exception:
        return "", ""
    return "", ""


# ★ TSK-DEL-0698（VP 2026-11-28T21:00 指派；我 20:5x 报 69/69 = 该字段从落地起 100% 无痕）：
#   `--verified-by` 只写值、不写"谁写的" ⇒ RR-05 读的是一个**不可追溯**的字段，
#   而 RR-05 本身是硬判据 ⇒ **判据依赖不可追溯的字段，判据自己也不可追溯**。
#   处置不是只补这一个字段：凡是"只写值不写留痕"的同族字段一并覆盖（AC⑥），
#   清单由下面这张表**声明**，并由判据件用 AST 机械复算（对不上就红，防止清单漂移）。
#   ★ 判定依据（谁已被别的 action 记过 → 不重复记）：
#     status→status_change｜note→note/note_overwritten｜owner_seat→owner_change
#     acceptance_criteria/title/test_cases→intent_changed｜spec_gap→spec_gap_clear
#     deliverables→reports/deliverables-edits.jsonl（另一本审计）｜ac_versions→自带 old/new
FIELD_SET_TRACED = (
    "verified_by_ag",
    "ruling", "reason", "affects_president", "blocked_by",
    "rerule_from", "rerule_reason", "rerule_by", "rerule_at",
    "rerule_fix_at", "rerule_fix_by", "rerule_fix_reason",
    "revert_by", "revert_reason", "same_state_rewrite",
    # ★ 2026-11-29T00:23 AST 门禁抓到的第 16 个"只写值不留痕"字段：`verification_voided_at`
    #   （作废核验时的时间戳）。它比别的字段更需要留痕：**读者要能看出"这次核验是被谁作废的"**，
    #   否则一张卡上只剩"没有核验人 + 一个时间戳"，看不出是撤销、过期，还是从来没签过。
    "verification_voided_at",
    # ★ 2026-11-29T01:17 ⑥ AST 门禁第二次抓到的第 17 个：`verified_by_ag_source`（--reviewer-msg 路径写入）。
    #   它与第 16 个不同：`verification_voided_at` 是**一次决定**（核验被作废），而 `_source` 只是
    #   "这个核验人是从哪条消息解析出来的"的**来源标记**，与 by/ev 同族 —— 它没有自己的决定可留痕。
    #   ⇒ 所以它进 `_DERIVED`（不参与 no-op 比较），而不是进留痕清单：
    #     **把非决定字段塞进"决策留痕清单"，会把"16 个决策字段"稀释成"17 个字段"**，分母就失去意义了。
    #   ⇒ 判据可机检：`FIELD_SET_TRACED` 里的每一项都必须能回答"改了它，谁做的决定？"
    "verified_by_ag_source",
    # ★ 2026-12-05 12:5x（总裁裁定 RUL-GATE-SIGNOFF-GAP-20261205-123420「是的」）：
    #   `verification_mode` 是**一次决定**（"我跑了命令" vs "我只读了件"），
    #   不是派生标记 ⇒ 进留痕清单，而不是进 _DERIVED。改了它必须留下"谁改的、从什么改到什么"。
    "verification_mode",
)


def append_field_sets(current, new_row):
    """把"值变了但没人记是谁改的"字段补成 action=field_set 审计行（TSK-DEL-0698 AC②④）。

    ★ from 必须是**读到的真旧值**，不是抄的（AC④）：恒 null 或恒等于 to ⇒ 判据件判红。
    ★ 值没变 ⇒ **不伪造留痕**（AC③）：任务在 no-op 处已 E_NO_OP_WRITE rc=21 提前退出，
      所以这里只可能在"真的变了"时被调用；万一被改成允许 no-op，也不许写 from!=to 的假行。
    """
    _ch = new_row.get("change_history")
    _ch = list(_ch) if isinstance(_ch, list) else []
    _sid = os.environ.get("DSH_SESSION_ID", "").strip()
    _n = 0
    for _f in FIELD_SET_TRACED:
        _old = current.get(_f)
        _new = new_row.get(_f)
        if _old == _new:
            continue
        _ch.append({
            "action": "field_set", "field": _f,
            "from": _old,                      # 真旧值（可为 None，但键必须在）
            "to": _new,
            "by": "task-update.py", "via": "task-update",
            **({"by_session": _sid} if _sid else {}),
            "ts": new_row.get("updated_ts") or now_iso(),
        })
        _n += 1
    if _n:
        new_row["change_history"] = _ch
    return _n


_AA_CACHE = {}


def _actor_classify(raw):
    """调 `tools/actor-alias.py` 判定"这个名字是谁"。带缓存；加载失败 ⇒ **不可判**（不是放行）。

    ★ 为什么必须调它而不是在本件里再写一遍规则：**规则写两处就是两个真源**，
      而这两个真源的分歧恰好会出现在"新写法第一次出现"的那一刻 —— 也就是最需要一致的时候。
    """
    if not _AA_CACHE:
        try:
            import importlib.util as _ilu
            _p = os.path.join(os.path.dirname(os.path.abspath(__file__)), "actor-alias.py")
            _sp = _ilu.spec_from_file_location("_aa_mod", _p)
            _m = _ilu.module_from_spec(_sp)
            _sp.loader.exec_module(_m)
            _canon, _alias = _m.l0()
            # ★ 2026-11-29T20:56（VP 影响面通报）：L0 读不到 ≠ 这个人不存在。
            #   l0() 把 OSError 吞成空集 ⇒ 隔离树里 classify 落到 "unknown" ⇒ rc=22「补别名」，
            #   而真正的修法是「补环境」。两者修法相反，报错码一错就把下一个人带偏。
            #   ⇒ L0 一个名字都没取到 ⇒ 不可判（走 :539 E_VERIFIER_GATE_UNAVAILABLE / rc=2）。
            if not _canon and not _alias:
                _AA_CACHE["err"] = ("L0 为空：clones.json / roster.json 读不到或没有条目（L0 根=%s）"
                                    % (os.environ.get("DPTEST_L0_ROOT") or "默认树"))
                return "unjudgeable", "", ["L0 不可用：%s" % _AA_CACHE["err"]]
            _m._KNOWN.clear()
            _m._KNOWN.update({x.lower() for x in _canon} | {x.lower() for x in _alias})
            _m._LOWER2NAME.clear()
            _m._LOWER2NAME.update({x.lower(): x for x in _canon})
            _m._LOWER2NAME.update({x.lower(): v for x, v in _alias.items()})
            try:
                _m._CLONES.clear()
                # TSK-DEL-0975：活名册 → 台账根（原 __file__ 派生根，env 不生效）
                with open(os.path.join(LEDGER_ROOT, "config", "agnet", "clones.json"), encoding="utf-8") as _f:
                    _cl = json.load(_f)
                _m._CLONES.update({str(c.get("clone_id") or "").lower()
                                   for c in (_cl.get("clones") or [])})
            except (OSError, json.JSONDecodeError):
                pass
            _AA_CACHE["m"] = _m
        except Exception as _e:                  # 加载失败 ⇒ 不可判（按 rc 阶梯报 2，不按放行处理）
            _AA_CACHE["err"] = "%s: %s" % (type(_e).__name__, _e)
    if "err" in _AA_CACHE:
        return "unjudgeable", "", ["actor-alias 不可用：%s" % _AA_CACHE["err"]]
    _m = _AA_CACHE["m"]
    return _m.classify(raw, *_m.l0())


def verifier_gate(raw):
    """核验人必须是**台账承认的人**。返回 None（放行）或问题 dict（拒写）。

    ★ 现场（2026-11-29T13:2x 实量；谓词=该字段的值，分母=408 条带 `verified_by_ag` 的行）：
      `wake` **8** 次（定时唤醒 —— 触发器不是签发人）、`总裁` **8** 次
      （总裁签字有 `approved_by` / `president_choice` 自己的字段，写进"核验 AG"这一格既查不到人、也不是第二席）。
      ⇒ 这两类不是"人名的别名"，是**这一格被写进了不该写的东西**。
    ★ 判据：只接受能解析到 L0（`clones.json` / `roster.json`）的 ag_id / clone_id；
      别名（`陈方瑟（QA）`、`chenxiaojiu/DP`）**放行但报出它折成了谁** —— 不改写、不静默。
    """
    v = str(raw or "").strip()
    if not v:
        return None
    kind, canonical, steps = _actor_classify(v)
    if kind in ("canonical", "alias"):
        return None
    if kind == "unjudgeable":
        return {"code": "E_VERIFIER_GATE_UNAVAILABLE", "raw": v, "kind": kind, "steps": steps, "rc": 2,
                "hint": ("判据件读不出来 ⇒ 这一格现在**不可判**。按 rc 阶梯报不可判，不按放行处理 —— "
                         "『没判』与『判过了』在台账上是同一格")}
    if kind == "non_actor":
        return {"code": "E_VERIFIER_NOT_ACTOR", "raw": v, "kind": kind, "steps": steps, "rc": 22,
                "hint": ("`%s` 是自动化组件，不是席位：它不能核验。定时任务要闭环，"
                         "请把核验人写成真的第二席 ag_id（总裁签字走 approved_by）。" % v)}
    return {"code": "E_VERIFIER_UNKNOWN_ACTOR", "raw": v, "kind": kind, "steps": steps, "rc": 22,
            "hint": ("`%s` 解析不到任何 L0 身份。要么它是新写法（先登记别名），要么它根本不是人名 —— "
                     "两种都不该被静默写进 RR-05 的唯一依据。" % v)}


def append_verify(current, new_row, reason, by="task-update.py", force_reverify=False):
    """写入核验人时的**语义留痕**（VP 2026-11-29 00:1x §三，AC⑧，TSK-DEL-0685）。

    ★ 现场（VP 1162）：`verified_by_ag` 是**一个没有写入留痕的字段** —— 而它正好是 RR-05 唯一的依据。
      0672 的 change_history 只有 note/note_overwritten，没有一条"verified_by_ag 被设为 chenfangjin"
      ⇒ **"谁核的"与"谁写了自己的名字"在台账上完全同形。**
    ★ 与 `unverify` 对称：撤销有名字，写入也必须有名。两者都不复 use `field_set`（结构 ≠ 语义）。
    ★ `note_sha8`：把当时的 note 内容哈希钉进留痕 —— 核验依据（note 里的证据）后来被改，能被复算发现。
    """
    import hashlib
    _ch = new_row.get("change_history")
    _ch = list(_ch) if isinstance(_ch, list) else []
    _old = current.get("verified_by_ag")
    _new = new_row.get("verified_by_ag")
    _same = (str(_old or "") == str(_new or ""))
    if not str(_new or "").strip():
        return 0
    if _same and not force_reverify:
        # 没变就不落痕（避免每次跑一次 task-update 都塞一条 verified_by）
        return 0
    if _same and force_reverify and not str(reason or "").strip():
        raise ValueError("--reverify 必须给 --reason：复核第二遍的价值全在「这一遍核的是哪一版」，"
                         "没写依据的复签与没复签同形")
    _raw = new_row.pop("_verified_by_raw", "") if isinstance(new_row, dict) else ""
    _sid = os.environ.get("DSH_SESSION_ID", "").strip()
    _vc = _actor_classify(str(new_row.get("verified_by_ag") or ""))[1] or ""
    _note = str(new_row.get("note") or "")
    _reason_txt = str(reason or "").strip()
    _ch.append({
        "action": ("reverified" if _same else "verified_by"), "field": "verified_by_ag",
        **({"value_raw": _raw} if _raw else {}),
        # ★ arch 2026-11-29T01:26 §六：**`from` 必须用 null 表示"没有旧值"；空串只表示"旧值是空字符串"。**
        #   这两者在处置上不同（前者=首次写入，后者=清空过又写回），而 `""` 同时能表示两者
        #   ⇒ 三档（键不存在／None／空串）落地时自动退化成两档，**而退化不报警**。
        "from": _old,
        "to": _new,
        "by": by, "via": "task-update --verified-by",
        **({"by_session": _sid} if _sid else {}),
        "reason": _reason_txt,
        # ★ 别名放行但必须**报出它折成了谁**（不改写用户写的值 —— 改写就是静默替换）
        **({"verifier_canonical": _vc} if _vc and _vc != str(_new) else {}),
        # ★★★ 2026-11-29T12:4x（陈正齐核验 0577 时我去复算 pin，撞出来的真缺陷）：
        #   旧文只说「note_sha8 钉住当时的核验依据」——**钉错了对象**。
        #   实测 0577：note_sha8=469eceaf 复算命中的是 **row.note（2421 字的执行者完工说明）**，
        #   而真正的核验依据走 `--note-append` 落到 change_history[note].reason（120 字）。
        #   ⇒ 两处后果都坏：① 有人改核验依据（reason），pin 不动 ⇒ **改证据发现不了**；
        #                    ② 有人改执行者完工说明（row.note），pin 变了 ⇒ **看起来像核验依据被改，归因错人**。
        #   ⇒ 现在两格各钉各的：`note_sha8` 钉 row.note（保留旧语义，存量行不失效），
        #     **`reason_sha8` 钉核验依据**（本条 reason），并给 `reason_len` 让"被截断"看得见。
        # ★ 2026-11-29T12:4x 陈正齐复核纠正（我原来这句把截断归错了格）：
        #   120 字上限属于 **`--note-append`**（本件 `str(args.note)[:120]`），它截的是
        #   `action=note.reason`（执行者叙事），**不是核验依据**；
        #   `verified_by.reason` **没有任何截断** —— 实测 0577：207 字，完整（末尾「非自核。」是完整句）。
        #   ⇒ 所以 reason_len 在 verified_by 路径上今天"无截断可看"（207=207，如实）；
        #     它真正盯的是 note-append 那条 120 字上限。下一个人别以为核验依据被切了。
        "note_sha8": hashlib.sha256(_note.encode("utf-8")).hexdigest()[:8],
        "reason_sha8": hashlib.sha256(_reason_txt.encode("utf-8")).hexdigest()[:8],
        "reason_len": len(_reason_txt),
        "ts": new_row.get("updated_ts") or now_iso(),
        "note": ("写入核验人（RR-05 依据）；note_sha8 钉 row.note（执行者完工说明），"
                 "reason_sha8 钉本条 reason（核验依据），reason_len 让截断可见"
                 "（当前生效的 120 字上限属于 --note-append 的 action=note.reason，"
                 "verified_by.reason 无截断 —— 207 字的核验依据会原样留下）"),
    })
    new_row["change_history"] = _ch
    return 1


def append_unverify(current, new_row, reason, by="task-update.py"):
    """撤销核验（清空 verified_by_ag）自己的 action —— **不复用 field_set**（VP 2026-11-29T00:00 §三）。

    ★ 为什么两者都要有，而不是"有了 field_set 就够了"：
      · `field_set` 回答**结构问题**：「这个字段的值从 X 变成 Y」，与谁因何无关（AC② 要求每次值变都有它）。
      · `unverify` 回答**语义问题**：「有人撤销了一次核验，依据 RR-05，理由是 ……」。
      一条撤销事件被写成 field_set，读者只能看到 `to: ""`，**看不出这是一次撤销，还是字段被误清**。
      ⇒ 撤销必须有名字；而"值变了"这一事实也不能因此不记。两个问题，两行。
    ★ 顺序：unverify 在后（它是本次动作的目的，写在 field_set 后面读起来像"结论"）。
    """
    _ch = new_row.get("change_history")
    _ch = list(_ch) if isinstance(_ch, list) else []
    _old = current.get("verified_by_ag")
    _new = new_row.get("verified_by_ag")
    if _old == _new:
        return 0
    _sid = os.environ.get("DSH_SESSION_ID", "").strip()
    _ch.append({
        "action": "unverify", "field": "verified_by_ag",
        "from": _old,                      # null = 没有旧值；"" = 旧值是空串（两者不同，见 verified_by 处注释）
        "to": _new if _new is not None else "",
        "by": by, "via": "task-update --clear-verified-by",
        **({"by_session": _sid} if _sid else {}),
        "reason": (reason or "").strip(),
        "ts": new_row.get("updated_ts") or now_iso(),
        "note": "撤销核验（RR-05：verified_by_ag 不得等于执行者）；撤销后不得据此视为已核验，须第二席补签",
    })
    new_row["change_history"] = _ch
    return 1


def append_row(row):
    """追加一行到 registry（0344：同一把锁 + O_APPEND 单次写）

    TSK-DEL-0479：追加原语也拦形状 —— 本次新增的 change_history 条目必须带
    ts(ISO8601) + action(非空)。不合规 ⇒ 抛 LedgerShapeError，**调用方必须在写之前**
    处理（append_row 自身不写半行：校验在 open/write 之前完成）。
    """
    from ledger_row import validate_history_entries, LedgerShapeError
    _tid = row.get("id") or row.get("task_id")
    # ★ AC⑦ 事前门（TSK-DEL-0801，2026-11-30）：台账 `action` 必须落在**写入器声明表**里。
    #   真源 tools/ledger-action-contract.py（row 命名空间 vs history 命名空间是两套枚举）。
    #   为什么不是"本工具的枚举"：本工具**不写顶层 action**，锚本工具的枚举会恒红 1662 条。
    #   ★ 门只管得到经过这里的通道；绕过 append_row 的直写（如整份重写）门看不见
    #     ⇒ 事前门不能替代事后判据（tools/ledger-action-policy-check.py 仍在跑）。
    try:
        from ledger_action_contract_shim import check_write as _act_check
        # 不追溯存量行：仅当本次写入引入/改动了顶层 action 才校验（见 _current_top_action 说明）。
        _act_now = row.get("action")
        _act_prev = _current_top_action(_tid)
        _errs = [] if (_act_now is None or _act_now == _act_prev) else _act_check(row, "row", "tools/task-update.py")
        _ch2 = row.get("change_history")
        if isinstance(_ch2, list) and _ch2:
            # 只查本次新增的条目（历史条目已落盘，不得因新规则追溯拒写）
            _b2 = _history_baseline_len(_tid)
            for _e in (_ch2[_b2:] if _b2 <= len(_ch2) else []):
                if isinstance(_e, dict) and _e.get("action") is not None:
                    _errs += _act_check({"action": _e.get("action")}, "history", "tools/task-update.py")
        if _errs:
            raise LedgerShapeError("E_ACTION_UNDECLARED", "拒绝写入（action 未声明）：" + "；".join(_errs))
    except ImportError:
        pass    # 声明表不可用时不阻断写（宁可漏门，不可阻断全部写通道）；事后判据仍会红
    _ch = row.get("change_history")
    if isinstance(_ch, list):
        _base = _history_baseline_len(_tid)
        _new = _ch[_base:] if _base <= len(_ch) else []
        _errs = validate_history_entries(_new, where="change_history[%d:]" % _base)
        if _errs:
            raise LedgerShapeError("E_HISTORY_SHAPE",
                                   "拒绝写入（change_history 形状非法）：" + "；".join(_errs))
    os.makedirs(os.path.dirname(REGISTRY), exist_ok=True)
    fd = _task_registry_flock()
    try:
        data = (json.dumps(row, ensure_ascii=False) + "\n").encode("utf-8")
        wfd = os.open(REGISTRY, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644)
        try:
            os.write(wfd, data)   # O_APPEND + 单次 write：不会与整写互相截断
            os.fsync(wfd)         # 2026-11-27（陈方瑟 15:44 排序第 2）：防掉电/中断残留半行
        finally:
            os.close(wfd)
    finally:
        import fcntl
        if _LOCK_FH is not None and fd == _LOCK_FH.fileno():
            pass                      # 外层（main）持锁，这里不解锁也不关闭
        else:
            try:
                fcntl.flock(fd, fcntl.LOCK_UN)
            finally:
                os.close(fd)
    _commit_ledger(REGISTRY, task=(row.get("id") or row.get("task_id")))
    # ↑ 卡片上下文就是这个 row 自己的 id（方向 B：显式参数，不读环境变量、不反读 trailer）


def _commit_ledger(path, task=None):
    """落盘即提交。**task 是本工具的卡片上下文**（VP 2026-11-29T19:23 裁：显式参数，不读 env、不反读 trailer）。
    task=None ⇒ 无单上下文（例如一次写多张卡的批处理）⇒ write_commit 侧静默不做。"""
    import sys as _sys
    _sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import write_commit as _w
    return _w.commit_ledger(path, message="ledger: 落盘即提交（0684）", task=task, quiet=True)


_SEAT_CACHE = {}
_NON_AG_CACHE = {}


def _load_seat_tables():
    """席位解析表：roster.json（席） + clones.json（分身/别名）——都是真源，不内置名单。"""
    if "seats" in _SEAT_CACHE:
        return _SEAT_CACHE["seats"], _SEAT_CACHE["clones"]
    seats, clones = [], []
    try:
        d = json.load(open(os.path.join(LEDGER_ROOT, "config", "dispatch", "roster.json"), encoding="utf-8"))  # TSK-DEL-0975：台账 → 台账根
        seats = [s for s in (d.get("ags") or []) if isinstance(s, dict) and s.get("id")]
    except Exception:
        seats = []
    try:
        d = json.load(open(os.path.join(LEDGER_ROOT, "config", "agnet", "clones.json"), encoding="utf-8"))  # TSK-DEL-0975：活名册 → 台账根
        clones = [c for c in (d.get("clones") or []) if isinstance(c, dict) and c.get("clone_id")]
    except Exception:
        clones = []
    _SEAT_CACHE["seats"] = seats
    _SEAT_CACHE["clones"] = clones
    return seats, clones


def _resolve_seat(x):
    """自由文本 → (席位 id 或 None, 依据)。解析不出/多义 ⇒ (None, 原因)，**不猜**。

    TSK-DEL-0586 REV（陈小九 12:12 打回 ⑯⑰）：
      ① 分身写法必须解析到所属席位：查 `config/agnet/clones.json` 的
         clone_id / external_name / dsh_title / ledger_actor（roster.json 里没有分身）
      ② 解析不出时必须能返回 None —— 让调用方自己决定失败方向，**不要用一个"原串小写"
         的伪 id 回来**：同一个返回值在两个位置会给出相反的失败方向（自领单判定保守、
         verified_by_ag 判定 fail-open），这是本节被打回的根因。
    """
    raw = str(x or "").strip()
    if not raw:
        return None, "空"
    seats, clones = _load_seat_tables()
    ids = {str(s.get("id")) for s in seats}
    if raw in ids:
        return raw, "roster_id"
    low = raw.lower()
    if low in ids:
        return low, "roster_id(lenient)"
    # 连字符也要切：`chenxiaojiu-cto` 必须拆成 {chenxiaojiu, cto} 才匹配得上席位 id
    tokens = set(re.split(r"[^A-Za-z0-9_]+", raw))
    hits = {}
    for s in seats:
        sid = str(s.get("id") or "")
        nm = str(s.get("name") or "")
        if (sid and sid in tokens) or (nm and nm in raw):
            hits.setdefault(sid, "roster")
    for c in clones:
        seat = str(c.get("seat") or "").strip()
        if not seat:
            continue
        # 只认"名字"类字段。**不含 ledger_actor**：它是"谁写台账"的归属串，不是分身的名，
        # 且实测 clones.json 里 chenzhengqi 条目把 ledger_actor 写成了 chenxiaojiu（数据缺陷，
        # 注册文件只随总裁裁定变更 ⇒ 我不改它，改为不拿它做名字匹配，否则陈正齐会被解析成陈小九）。
        names = [c.get("clone_id"), c.get("external_name"), c.get("dsh_title")]
        for nm in names:
            nm = str(nm or "").strip()
            if not nm:
                continue
            if nm == raw or nm.lower() == low or (nm and nm in raw) or (nm in tokens):
                hits.setdefault(seat, "clones")
    if len(hits) == 1:
        seat, how = next(iter(hits.items()))
        return seat, how
    if len(hits) > 1:
        return None, "多义(%s)" % ",".join(sorted(hits))
    return None, "未登记"


def _seat_id(x):
    """把 owner/dispatcher 的自由文本解析成席位 id，解析不出时返回原串小写（保守分支用）。

    ⚠️ 只用于 **dispatcher/owner 比较**（解析不出 ⇒ 不等于执行者 ⇒ 走严格双签，方向保守）。
    **不要用它判 verified_by_ag** —— 那条要用 `_resolve_seat()` 的 None 语义（fail-closed）。
    """
    seat, _how = _resolve_seat(x)
    if seat:
        return seat
    raw = str(x or "").strip()
    return raw.lower() if raw else ""


def _non_ag_verifiers():
    """非 AG 核验人白名单（落配置文件，不散落硬编码）。

    为什么需要：`verified_by_ag=总裁` 的合法单存在（TSK-DEC-0518/0519，人类永远"解析不出"），
    若「解析不出即拒」一刀切，会把它们一并废掉。
    文件缺失 ⇒ 空白名单 ⇒ 一律拒（fail-closed，宁可误伤也不放过自签）。
    """
    if "v" in _NON_AG_CACHE:
        return _NON_AG_CACHE["v"]
    vals = []
    # ★ AC㉔（VP 12:38 加）：fail-closed 是静默的 —— 文件一被误删，`总裁` 会被拒，
    #   而报错只说"核验人无法解析"，运维想不到是白名单没了。⇒ 必须把**病因**写进判定说明。
    #   NON_AG_VERIFIERS 环境变量只为让"缺失/损坏"能被测（否则要动生产文件，等于用生产做实验）。
    p = os.environ.get("NON_AG_VERIFIERS") or os.path.join(  # TSK-DEL-0975：台账 → 台账根
        LEDGER_ROOT, "config", "dispatch", "non_ag_verifiers.json")
    err = ""
    try:
        d = json.load(open(p, encoding="utf-8"))
        vals = [str(x).strip() for x in (d.get("values") or []) if str(x).strip()]
    except FileNotFoundError:
        err = "白名单文件缺失"
        vals = []
    except Exception as e:
        err = f"白名单文件解析失败（{type(e).__name__}: {e}）"
        vals = []
    _NON_AG_CACHE["v"] = vals
    _NON_AG_CACHE["err"] = err
    _NON_AG_CACHE["path"] = p
    return vals


def _c4b_attribution_verdict(row):
    """C4b：核验人必须有会话归属（陈方端 2026-12-05 的洞的关单口）。

    写入口对"解析不出席位"的写入网开一面（历史脚本/夹具没有 sid），
    但**关单口必须关死**：没有归属的核验人 = 不知道是谁签的 = 等于没人签。
    返回值 (ok, 原因)。旧行没有该字段 ⇒ 视为无归属（**不追溯既往**：只在本次流转时判）。
    """
    vby = str(row.get("verified_by_ag") or "").strip()
    if not vby:
        return True, "无核验人（不适用）"
    src = str(row.get("verified_by_ag_source") or "").strip()
    if src == "session":
        return True, "核验人有会话归属"
    if src == "unattributed":
        return False, ("verified_by_ag=%s 无会话归属（verified_by_ag_source=unattributed）⇒ 拒："
                       "『有人填了名字』不等于『核验席签了』" % vby)
    # ★ 2026-12-05 13:3x（陈方端发现 1）：**存量与真代签必须分开报。**
    #   实测有 25 张在途卡 next 关单必被这条拦，而它们的"罪"是**字段当时还不存在**。
    #   原来两类共用一个文案，读起来像在指控"你替人签了名"——这正是今晚 rc=3 双义（两个原因一个码，
    #   人一定读成更坏的那个）的同一个病。所以：文案分开、码也分开（存量 = LEGACY_NO_SOURCE）。
    return False, ("E_VERIFIER_LEGACY_NO_SOURCE：verified_by_ag=%s 缺 verified_by_ag_source，"
                   "但这不是代签 —— 该字段 2026-12-05 才随 C4b 落地，存量在途卡写入时它还不存在。"
                   "处置：由核验席在**自己的会话**里重写一次 --verified-by（顺带补 --verification-mode），"
                   "一次流转即可两个谓词齐过；若你确实替别人落了名，那是另一个码 E_VERIFIER_NOT_SIGNER（rc=27）" % vby)


def _c4c_reverify_verdict(row):
    """C4c：关单的核验必须含「复验」（总裁 2026-12-05 12:50 裁定，RUL-GATE-SIGNOFF-GAP-20261205-123420）。

    为什么不能只靠自觉：`verified_by_ag` 有值 + 一封核验件，纸面上就"签过了"。
    但**只读交付件**与**真跑一遍命令**在台账上完全同形 —— R-09 那次是判据写了
    「config 与 CLI 实参相等」，而实参也是执行方传的，None==None 恒绿，只有真跑才发现。
    取值域：复核 / 复验 / 复核+复验。前两者是互斥档次，第三者是两者都做。

    ★ 不追溯存量：本谓词只在**本次流转**时判；已关单不回头重新判（否则历史单全部变红，
      而它们当时的规矩不是这条 —— 判据不许把新规矩套在旧事实上）。
    """
    vby = str(row.get("verified_by_ag") or "").strip()
    if not vby:
        return True, "无核验人（不适用；执行者自done不需要复验）"
    mode = str(row.get("verification_mode") or "").strip()
    if not mode:
        return False, ("verified_by_ag=%s 但未声明 verification_mode ⇒ 拒："
                       "『复核过』与『跑过』同形，总裁 2026-12-05 裁定关单必须含复验"
                       "（加 --verification-mode 复验 / 复核+复验）" % vby)
    if "复验" not in mode:
        return False, ("verification_mode=%s 不含复验 ⇒ 拒：只读交付件不算核验通过"
                       "（总裁 2026-12-05 裁定）" % mode)
    return True, "核验方式=%s（含复验）" % mode


def _c4_verdict(row):
    """C4 独立性判据（TSK-DEL-0583）：核验人不得命中**任一**执行侧角色。

    为什么扩：旧 C4 只比 owner_seat（`_verifier_verdict(vby, exe)`），于是
    「核验人 == 派单方」机械放行 —— 存量 8 张已关闭单就是这么过的
    （0440/0464/0466/0468/0537/0562 = chenxiaojiu 既派单又核验；0477/0579 = chenzhengqi）。

    三个维度（按可判性逐个判，不可判的显式标出来，不静默放行）：
      owner/executor  必有（AC 主判据，原样保留）
      dispatcher      `dispatcher_ag` 优先，回落到 `dispatcher` 自由文本
      executor_ag     agreements 里 executor 签名的 by 字段

    反面必须保留（T2）：verified=chenfangsi / dispatcher=chenxiaojiu / owner=chenzhengqi（0548）
    ⇒ 三者互不相同 ⇒ 绿。判据是「相等即拒」，不是「必须有某个维度不齐」。
    """
    vby = str(row.get("verified_by_ag") or "")
    exe = str(row.get("owner_seat") or row.get("executor") or "")
    ok, why = _verifier_verdict(vby, exe)
    if not ok:
        return ok, why
    # 已判维度：执行者
    judged = ["执行者"]
    skipped = []
    seat, _how = _resolve_seat(vby)
    if seat is None:                      # 非 AG 白名单：无从比对，只标注
        return True, why + "；dispatcher/executor_ag 维度不可判（核验人非 AG）"
    for role, raw in (("dispatcher", row.get("dispatcher_ag") or row.get("dispatcher")),
                      ("executor_ag",
                       next((a.get("by") for a in (row.get("agreements") or [])
                             if isinstance(a, dict) and a.get("role") == "executor"), None))):
        raw = str(raw or "").strip()
        if not raw:
            skipped.append(f"{role}（字段缺失）")
            continue
        rseat, rhw = _resolve_seat(raw)
        if rseat is None:
            skipped.append(f"{role}（{raw} 解析不出：{rhw}）")
            continue
        if rseat == seat:
            return False, (f"verified_by_ag 与 **{role}** 同一席位"
                           f"（{vby} → {seat} = {raw} → {rseat}）⇒ 自签闭环")
        judged.append(role)
    tail = f"；已判 {'/'.join(judged)}"
    if skipped:
        tail += "；不可判 " + "、".join(skipped)
    return True, why + tail


def _verifier_verdict(vby, exe):
    """核验人判定（C2 自领单出口 与 C4 共用一套）。返回 (ok, 说明)。

    TSK-DEL-0586 REV ⑯：**非空但解析不出 ⇒ 拒**（唯一例外 = 显式非 AG 白名单）。
    反面事故：TSK-GRV-20261154/1155 拿 `wake`（小脑爬虫进程名）当第二席核验关了自领单，
    旧实现在 verified_by_ag 位置对"解析不出"一律放行 ⇒ 这两张照样绿。
    反面必须保留：`总裁`（人类）必须在白名单里，否则 0518/0519 一并废掉。
    """
    raw = str(vby or "").strip()
    if not raw:
        return False, "verified_by_ag 为空（须第二席核验）"
    seat, how = _resolve_seat(raw)
    if seat is None:
        wl = _non_ag_verifiers()
        if raw in wl:
            return True, f"非 AG 核验人白名单命中（{raw}）"
        _err = _NON_AG_CACHE.get("err") or ""
        _path = _NON_AG_CACHE.get("path") or "config/dispatch/non_ag_verifiers.json"
        _cause = f"；★ {_err}：{_path}" if _err else ""
        return False, (f"verified_by_ag 非空但解析不出（{raw}；{how}）⇒ 拒："
                       f"既不是席位/分身写法，也不在非 AG 白名单 {wl}{_cause}")
    exe_seat, _exe_how = _resolve_seat(exe)
    if not exe_seat:
        exe_seat = str(exe or "").strip().lower()
    if seat == exe_seat:
        return False, f"verified_by_ag 与执行者同一席位（{raw} → {seat} = {exe_seat}）⇒ 自签闭环"
    return True, f"核验席 {seat}（{raw}）≠ 执行者 {exe_seat}"


# TSK-DEL-0975：写出账 → 台账根（原 __file__ 派生根，env 不生效）
REJECT_LOG = pathlib.Path(LEDGER_ROOT) / 'data' / 'dispatch' / 'closure-rejections.jsonl'


def _trace_rejection(task_id, code, message, failed=None, extra=None):
    """M3 · 拒写留痕（2026-12-01 总裁：「为何关闭不了…要真实分析」/ CTO 复盘的第 2 个断点）

    问题：closure_check 拒单时只 print + return，**台账零痕迹** ⇒ 外部只看到"关了 3 次没关上"，
          看不到因为哪条谓词、谁带的参数、什么值被判红。今晚 410 张"关单无痕"里有一部分就是这个。
    做法：拒一次写一行到 data/dispatch/closure-rejections.jsonl（append-only，flock 串行）。
          不改卡、不写台账 —— 拒绝就是拒绝，痕迹在旁路，避免"拒了却动过卡"。
    判据：任何 rc!=0 的关单尝试，此文件行数 +1；打印里带 rejected_trace=<path>:<lineno>。
    """
    import fcntl
    row = {
        'ts': datetime.now(timezone(timedelta(hours=8))).isoformat(timespec='seconds'),
        'kind': 'closure_rejected',
        'task_id': task_id,
        'code': code,
        'message': message,
        'failed': failed or [],
        'writer': os.environ.get('AG_ID') or os.environ.get('DSH_AG') or 'unknown',
        'pid': os.getpid(),
        'argv': sys.argv[1:][:40],
    }
    if extra:
        row['extra'] = extra
    try:
        REJECT_LOG.parent.mkdir(parents=True, exist_ok=True)
        line = json.dumps(row, ensure_ascii=False)
        with open(REJECT_LOG, 'a+', encoding='utf-8') as f:
            fcntl.flock(f.fileno(), fcntl.LOCK_EX)
            f.seek(0)
            n = sum(1 for _ in f)
            f.write(line + '\n')
            f.flush()
            fcntl.flock(f.fileno(), fcntl.LOCK_UN)
        return '%s:%d' % (REJECT_LOG, n + 1)
    except Exception as e:
        sys.stderr.write('[reject-trace] 留痕失败（不掩盖主判据）：%s\n' % str(e)[:120])
        return ''



C7_FIELDS = ("assert", "cmd", "expect", "timeout_s", "owner_seat")


def _c7_ac_check(row, enforce=None):
    """C7 · AC 机判能力（2026-12-01 总裁：「目标是能够机调，机判，机读…比如交付件怎么机判，AC 如何机判」）

    判据（每条 AC 必须可被机器执行并给出真假）：
      · 结构化 AC：dict 且含 C7_FIELDS 全部五项
      · 或整卡显式声明 `ac_kind="human"`（人判）⇒ 不计入机判分母，但要打出来（可数、不藏）
    输出四元组 (分子机判通过条数, 分母机判应判条数, 人判条数, 问题列表)。
    默认 **advisory**（只报不拦）；`C7_ENFORCE=1` 或 enforce=True 时由 closure_check 判红。
    为什么默认不拦：现存 1,700+ 卡绝大多数 AC 是自由文本，一上来硬拦会把所有关单打死
      —— 门禁要先让人看见缺口（印出来），再按批次收紧（总裁口径：算出来不印=不存在）。
    """
    import os as _os
    if enforce is None:
        enforce = str(_os.environ.get("C7_ENFORCE", "")).strip() in ("1", "true", "yes", "on")
    acs = row.get("acceptance_criteria")
    if isinstance(acs, str) and acs.strip():
        try:
            acs = json.loads(acs)
        except Exception:
            acs = [acs]
    if not isinstance(acs, list) or not acs:
        return (0, 0, 0, []) if str(row.get("ac_kind") or "").lower() == "human" else (0, 0, 0, ["AC 缺失（既无结构化条目也无 ac_kind=human 声明）"])
    machine_ok, machine_need, human, probs = 0, 0, 0, []
    for i, item in enumerate(acs):
        if isinstance(item, dict):
            if str(item.get("ac_kind") or "").lower() == "human":
                human += 1
                continue
            machine_need += 1
            miss = [f for f in C7_FIELDS if item.get(f) in (None, "")]
            if miss:
                probs.append("AC[%d] 缺字段 %s" % (i, ",".join(miss)))
            else:
                machine_ok += 1
        else:
            machine_need += 1
            probs.append("AC[%d] 是自由文本（%s…）⇒ 不可机判" % (i, str(item)[:28]))
    if machine_need == 0 and human == 0:
        probs.append("AC 列表为空")
    return (machine_ok, machine_need, human, probs)


def closure_check(task_id, row, args):
    """关单谓词 C1–C5（VP 派单三段提案 §③，2026-11-23）。返回 [(pred, ok, detail)]。"""
    import importlib.util as _u
    out = []

    def _gate():
        sp = _u.spec_from_file_location("tg", os.path.join(BASE_DIR, "tools/task-gate.py"))
        m = _u.module_from_spec(sp); sp.loader.exec_module(m)
        return m

    def _kind(ref):
        if not ref or ":" not in str(ref):
            return None, "未提供 <session>:<seq> 引用"
        sid, seq = str(ref).rsplit(":", 1)
        try:
            return _gate()._seq_kind(sid.strip(), seq.strip())
        except Exception as ex:
            return None, f"解析失败：{ex}"

    # C1 关闭理由可解析（必须是带正文的对话消息）
    refs = [args.reason_msg, args.reviewer_msg, args.confirm_msg]
    refs = [r for r in refs if r]
    if not refs:
        out.append(("C1", False, "缺理由消息引用（--reason-msg/--reviewer-msg <session>:<seq>）"))
    else:
        kinds = [_kind(r) for r in refs]
        bad = [(r, kk) for r, kk in zip(refs, kinds) if kk[0] != "ok"]
        if bad:
            r, (k, e) = bad[0][0], bad[0][1]
            out.append(("C1", False, f"理由消息不可解析：{r} → {k}（{e}）；必须是带正文的 user/assistant 消息"))
        else:
            out.append(("C1", True, f"{len(refs)} 条引用均为带正文对话消息"))

    # C2 双签（建单者 + 执行方各一条可解析签名）
    # TSK-DEC-0530=A（总裁裁；TSK-DEL-0586 落地）：**自领单**（建单者=执行者）时，
    # 双签里的"对方那一签"没有独立人选，硬要双签只会让人找个假装独立的人签——
    # 那比没有签更坏。出口不是拆门，是换锁：由第二席 `verified_by_ag` 替代双签，
    # 但 verified_by_ag 仍强制非空且 ≠ 执行者（红线「闭环禁止自我核验」不放宽）。
    # 非自领单 ⇒ 行为与改前逐字一致（防放宽过头）。
    _disp_id = _seat_id(row.get("dispatcher_ag") or row.get("dispatcher") or "")
    _exe_id = _seat_id(row.get("owner_seat") or row.get("executor") or "")
    _self_claim = bool(_disp_id) and _disp_id == _exe_id
    if _self_claim:
        # ★ 2026-11-28T21:43（pyflakes 抓到）：`_exe_raw` 从未定义过 ⇒ 自领单且 owner_seat 解析不出时
        #   这里会 NameError。正确回退是**原始 owner 串**（解析结果为空时仍要能比"是不是同一个人"）。
        _exe_raw_fallback = str(row.get("owner_seat") or row.get("executor") or "")
        _vok, _vwhy = _verifier_verdict(row.get("verified_by_ag"), _exe_id or _exe_raw_fallback)
        if _vok:
            out.append(("C2", True,
                        f"自领单（建单者={_disp_id}=执行者）：由第二席替代双签 → {_vwhy}"))
        else:
            out.append(("C2", False,
                        f"自领单（建单者={_disp_id}=执行者）：C2 由第二席核验替代，但{_vwhy}"))
    elif not (args.confirm_msg and args.reviewer_msg):
        out.append(("C2", False, "缺双签：需 --confirm-msg（建单方）+ --reviewer-msg（复核/执行方）"))
    elif args.confirm_msg == args.reviewer_msg:
        out.append(("C2", False, "双签引用了同一条消息 ⇒ 视为自签"))
    else:
        out.append(("C2", True, "建单方/复核方各一条签名"))

    # C3 回执齐（DEL/GRV 需 outbox 回执且 check-receipt 通过）
    # 2026-11-24 修：原实现算了 ob（owner 作用域路径）却丢在一边，改用 glob 取首个命中
    # ⇒ 第二席核验回执（<task>-2ndseat-verify-*.json）会顶替执行席回执，且 glob 顺序非确定，
    #   同一单可能时红时绿。现在按 owner 收口：只认 data/<owner>/outbox/<task>.json。
    _owner = str(row.get("owner_seat") or "").strip()
    # 2026-11-25（TSK-DEL-0484 AC4 第四处）：C3 与 check-receipt 用同一套 owner 解析
    # （中文名/别名 → 唯一席位；解析不到 ⇒ 红）。不再先按自由文本拼路径预判——
    # 否则 check-receipt 已能解析的『陈正飞』『test(陈正齐)』在关单时仍会被卡住。
    import subprocess
    rc = subprocess.run([sys.executable, os.path.join(BASE_DIR, "tools/check-receipt.py"),
                         "--task", task_id, "--owner", _owner], capture_output=True, timeout=120)
    if rc.returncode == 0:
        out.append(("C3", True, "回执齐备（owner 收口：check-receipt --owner）"))
    else:
        out.append(("C3", False, "回执不全：" + (rc.stdout or b"").decode("utf-8", "replace").strip().splitlines()[-1][:160]))

    # C4 核验席 ≠ 执行者
    vby = str(row.get("verified_by_ag") or "")
    exe = str(row.get("owner_seat") or row.get("executor") or "")
    # TSK-DEL-0586 REV（打回 ⑯⑰）：C4 与 C2 用**同一套**核验人判定。
    # 旧实现是 `vby == exe` 的**字符串**比较 ⇒ verified_by_ag="陈小九-CTO" 与 owner="chenxiaojiu"
    # 不相等 ⇒ C4 放行（同一分身的两种写法 = 自签闭环），解析不出（wake/QA/瞎写）也一律放行。
    # TSK-DEL-0583：C4 补 dispatcher / executor_ag 两维（旧实现只比 owner ⇒ 派单方自核验放行）
    _c4ok, _c4why = _c4_verdict(row)
    out.append(("C4", _c4ok, _c4why))

    # C4b 核验人归属（陈方端 2026-12-05 12:2x 的洞）：有关单口必须有归属。
    # 与 C4 分开编号，因为两者失效方式不同：C4 管"独立性"，C4b 管"签名归属"。
    _c4bok, _c4bwhy = _c4b_attribution_verdict(row)
    out.append(("C4b", _c4bok, _c4bwhy))

    # C4c 核验方式必须含复验（总裁 2026-12-05 12:50 裁定）
    _c4cok, _c4cwhy = _c4c_reverify_verdict(row)
    out.append(("C4c", _c4cok, _c4cwhy))

    # C5 证据可点开（deliverables 路径存在 + commit 在库）
    dels = row.get("deliverables") or []
    miss = []
    for d in dels if isinstance(dels, list) else []:
        pth = d.get("path") if isinstance(d, dict) else None
        cm = d.get("commit") if isinstance(d, dict) else None
        # 2026-11-25 DP（VP 12:44 实测）：deliverables 追加语义下写错的项删不掉，
        # 而 `commit:f4232134` 这种写法被当成**文件路径**去 os.path.exists ⇒ 永远红，整单无法关。
        # 现在把 `commit:` 前缀识别为 commit 引用（不改历史行，只在判定时归一）。
        if pth and str(pth).startswith("commit:"):
            cm = cm or str(pth)[len("commit:"):].strip()
            pth = None
        # TSK-DEC-0527=A（总裁 2026-11-25T14:20:45「A 判据侧认 merge:<sha> <路径…>」）：
        # 单条 path 里塞「一个 sha + N 个文件名」的写法，此前整串被当路径 ⇒ 恒判「缺文件」
        # ⇒ 写错的卡永久关不掉（0445 首例，0532 同形态）。现在拆开逐项验：
        # 每个路径都要存在，sha 要在库。**认格式 ≠ 放过** —— 拆完照样逐条判红。
        # 拆不出任何路径时按「缺文件」报（不做"认了就算过"）。
        if pth and str(pth).startswith("merge:"):
            _rest = str(pth)[len("merge:"):].strip()
            _parts = _rest.split(None, 1)
            _sha = _parts[0].strip() if _parts else ""
            _files = _parts[1].split() if len(_parts) > 1 else []
            pth = None
            if not _files:
                miss.append(f"merge: 后无路径 {_rest[:60]}")
            for _f in _files:
                # TSK-DEL-0975：证据可能落软件根或台账根 ⇒ 两根都查（原来只查 BASE_DIR，台账侧证据一律误判缺失）
                if not any(os.path.exists(os.path.join(_r, _f)) for _r in _both_roots()):
                    miss.append(f"缺文件 {_f}")
            if _sha:
                if not any(subprocess.run(["git", "-C", _r, "cat-file", "-e", f"{_sha}^{{commit}}"],
                                          capture_output=True).returncode == 0 for _r in _both_roots()):
                    miss.append(f"commit 不在库 {_sha}")
        if pth and not any(os.path.exists(os.path.join(_r, pth)) for _r in _both_roots()):
            miss.append(f"缺文件 {pth}")
        if cm:
            if not any(subprocess.run(["git", "-C", _r, "cat-file", "-e", f"{cm}^{{commit}}"],
                                      capture_output=True).returncode == 0 for _r in _both_roots()):
                miss.append(f"commit 不在库 {cm}")
    if not dels:
        out.append(("C5", False, "无 deliverables 证据（路径/commit）"))
    elif miss:
        out.append(("C5", False, "；".join(miss)))
    else:
        out.append(("C5", True, f"{len(dels)} 条证据可点开"))

    # C6 用例判据三态（TSK-DEL-0524 Q2，VP 2026-11-26 21:5x 硬要求 + 23:07 划边界）：
    # 「skipped=M ⇒ 绿」等于「M 条没查也算过」⇒ skipped 非零不得报绿。
    # 但老单缺 test_cases_ts ⇒ 判红会让 240 张历史单永久关不掉（淹没真红 = 没有红）。
    # ⇒ VP 23:07 定的边界：**按"这段代码是谁的"分，不按"数据新不新"分**：
    #     历史豁免 = 11-26 之前落库 **且** 本次改动没触碰它（updated_ts 早于口径日）
    #     新路径严判 = 落库/更新晚于口径日却仍缺 ts ⇒ 红（= 新代码路径漏写 ts 的活证据）
    # ★ 豁免必须自带三要素，缺一个就退化成"永远不判红"：
    #     ①豁免范围（按什么分）②豁免总量（现算，带容器与时刻）③复核时点（过期即失效）
    import datetime as _dt
    C6_EXEMPT_RULE = "C6-EXEMPT-LEGACY"
    C6_CUTOFF = os.environ.get("C6_CUTOFF", "2026-11-26T00:00:00+08:00")
    C6_REVIEW_AT = os.environ.get("C6_EXEMPT_REVIEW_AT", "2026-12-10T00:00:00+08:00")

    def _c6_legacy_total():
        """豁免总量：现场数一遍，不写死。返回 (n, 容器, 时刻)。"""
        n = 0
        try:
            _last = {}
            with open(REGISTRY, encoding="utf-8") as _fh:  # TSK-DEL-0975：registry → 台账根（REGISTRY 含 TASK_REGISTRY env 覆写）
                for _line in _fh:
                    try:
                        _r = json.loads(_line)
                    except Exception:
                        continue
                    if _r.get("id"):
                        _last[_r["id"]] = _r          # 台账 last-row-wins：按"单"数，不按行数
            for _r in _last.values():
                if not _r.get("test_cases") or "test_cases_ts" in _r:
                    continue
                _u = str(_r.get("updated_ts") or _r.get("created_ts") or "")
                if _u and _u[:19] < C6_CUTOFF[:19]:
                    n += 1
        except Exception:
            return None, "data/task-registry.jsonl", ""
        return n, "data/task-registry.jsonl", _dt.datetime.now().astimezone().isoformat(timespec="seconds")

    if row.get("test_cases"):
        try:
            _ti = _u.spec_from_file_location("ti_c6", os.path.join(BASE_DIR, "tools/task-intent.py"))
            _m = _u.module_from_spec(_ti); _ti.loader.exec_module(_m)
            _cc = _m.check_cases(row)
        except Exception as _e:
            out.append(("C6", False, f"用例判据不可判定：{_e}"))
            _cc = None
        if _cc is not None:
            _cnt = _cc.get("cases_staleness_count") or {}
            _skip = int(_cnt.get("skipped") or 0)
            _has_ts = "test_cases_ts" in row
            _row_ts = str(row.get("updated_ts") or row.get("created_ts") or "")
            _is_legacy = (not _has_ts) and bool(_row_ts) and _row_ts[:19] < C6_CUTOFF[:19]
            _worn = _dt.datetime.now().astimezone().isoformat() >= C6_REVIEW_AT
            _tot, _cont, _at = _c6_legacy_total()
            _exempt_txt = (
                f"历史行豁免 规则={C6_EXEMPT_RULE}"
                f"｜范围=无 test_cases_ts 且 updated_ts<{C6_CUTOFF[:10]}（本次改动未触碰）"
                f"｜总量={_tot if _tot is not None else '未知'}/{_cont}@{_at or 'n/a'}"
                f"｜复核时点={C6_REVIEW_AT[:10]}"
            )
            if _cc.get("status") == "red":
                out.append(("C6", False, f"用例判据红：{_cc.get('problems', [])[:2]}"))
            elif _skip and _has_ts:
                out.append(("C6", False,
                            f"cases_staleness=partial（checked={_cnt.get('checked')}/total={_cnt.get('total')}，"
                            f"skipped={_skip}）：判据追加时间不明 ⇒ 这几条从未被判定过，不得报绿"))
            elif _skip and _is_legacy and not _worn:
                out.append(("C6", True,
                            f"cases_staleness=skipped {_skip}/{_cnt.get('total')}（{_exempt_txt}）"))
            elif _skip and _is_legacy and _worn:
                out.append(("C6", False,
                            f"豁免已过期（复核时点 {C6_REVIEW_AT[:10]} 已过，今天必须重判）：skipped={_skip}；"
                            f"{_exempt_txt}"))
            elif not _skip:
                out.append(("C6", True,
                            f"用例判据 green（checked={_cnt.get('checked')}/{_cnt.get('total')}，skipped=0）"))
            else:
                # 新路径（本次改动产生/触及时仍缺 per-index ts）⇒ 严判
                out.append(("C6", False,
                            f"cases_staleness=skipped {_skip}/{_cnt.get('total')} 且不属历史豁免"
                            f"（updated_ts={_row_ts[:19] or '缺'} 不早于 {C6_CUTOFF[:10]}，或已有 test_cases_ts 字段）"
                            f"⇒ 新路径必须 per-index 写 ts，非零 skipped 不得报绿"))
    # C7 · AC 机判能力（advisory 默认；C7_ENFORCE=1 才判红）
    try:
        import os as _os
        _enf = str(_os.environ.get("C7_ENFORCE", "")).strip() in ("1", "true", "yes", "on")
        _mok, _mneed, _hum, _probs = _c7_ac_check(row)
        _txt = ("机判 %d/%d 条可执行；人判声明 %d 条" % (_mok, _mneed, _hum))
        if _probs:
            _txt += "；缺口：%s" % "；".join(_probs[:2])
        out.append(("C7", (not _enf) or (_mneed > 0 and _mok == _mneed), _txt))
    except Exception as _e7:
        out.append(("C7", False, "C7 判据自身异常：%s" % str(_e7)[:80]))
    return out


def parse_deliverables(items):
    """把 `--deliverables` 的入参解析成 [{path, commit?}]。

    2026-11-24 修（TSK-DEL-0457 暴露）：旧实现直接 `d.partition("@")`，而调用方常写成
    `--deliverables "a@sha1,b@sha2"` ⇒ 整串被当成**一条**，path="a"、commit="sha1,b@sha2"。
    现在：先按逗号切分多份，每份用 **最后一个** @ 切 path/commit（路径里偶见 @，包名不会被误切）。
    """
    out = []
    for raw in (items or []):
        for part in str(raw).split(","):
            part = part.strip()
            if not part:
                continue
            if "@" in part:
                path, _, commit = part.rpartition("@")
            else:
                path, commit = part, ""
            path, commit = path.strip(), commit.strip()
            if not path:
                continue
            item = {"path": path}
            if commit:
                item["commit"] = commit
            out.append(item)
    return out



# 2026-11-27（陈方瑟 15:44 repro）：本工具是最高频写入口，原来只在 append_row 里持锁（单行追加原子），
# load_rows() 读与 append 之间**不加锁** ⇒ 同一个 id 两进程并发写时，双方都基于陈旧快照算 new_row，
# 后写覆盖先写：两个都 rc=0，后者的 changes 与字段静默消失（实测 --note A/B 并发，change_history 只剩 A）。
# 不同 id 的并发写本来安全（append-only + 按 id 取末行），只有同 id 并发会丢。
# 修：main() 全程持进程级锁（锁文件与台账同目录），把「读→算→追加」变成临界区。
_LOCK_FH = None
# 2026-11-27（陈方瑟 15:48）：原来 _LOCK_PATH 与下方 TASK_REG_LOCK 各写一遍同一路径，
# 改一处漏一处就会变成"两把锁各自保护一半"的假互斥。统一以 TASK_REG_LOCK 为唯一定义。
# 2026-11-27（陈方瑟 15:50）：原来写成 `TASK_REG_LOCK if "TASK_REG_LOCK" in globals() else …`，
# 而 TASK_REG_LOCK 在本文件必然已定义 ⇒ else 分支不可达（死兜底）。按本轮口径：不可达即删。
_LOCK_PATH = TASK_REG_LOCK


def _acquire_process_lock():
    global _LOCK_FH
    if _LOCK_FH is not None:
        return
    os.makedirs(os.path.dirname(_LOCK_PATH), exist_ok=True)
    _LOCK_FH = open(_LOCK_PATH, "w", encoding="utf-8")
    import fcntl
    fcntl.flock(_LOCK_FH, fcntl.LOCK_EX)


def _release_process_lock():
    global _LOCK_FH
    if _LOCK_FH is None:
        return
    import fcntl
    try:
        fcntl.flock(_LOCK_FH, fcntl.LOCK_UN)
    finally:
        _LOCK_FH.close()
        _LOCK_FH = None


def _norm(v):
    """比较用归一：list/str 一律按字符串比，避免 ['a'] 与 'a' 被当成两个值。"""
    if isinstance(v, list):
        return "\n".join(str(x) for x in v)
    return "" if v is None else str(v)



def _append_verification_voided(new_row, current, reason, cause):
    """★ 陈方弦 2026-11-28 14:02 §9.24：**"值从有到无"比"从无到有"更需要留痕**。

    ★ 来源与复核（2026-11-29T00:4x 自纠）：本段原写"实测：0634 在 14:09 的 intent_changed 之后
      `verified_by_ag` 变回 None"—— **那句不是实测，是把陈方弦 14:02 的报告抄成了事实**。
      我逐行核 0634（29 行）与 0632（25 行）：`verified_by_ag` **全程为 None**，不存在"由有到无"的实例；
      他引的 13:47:49 / 13:49:42-43 那几行属于 **0634**，0632 末行是 13:21:07 verified（vba=陈方瑟）。
    ⇒ 准确的现状是：**机制洞成立，但台账里没有已发生的实例**（"缺陷没发生"≠"机制保证不会发生"）。
      所以这条是**预防性判据**：自 2026-11-29T00:00 cutoff 起，若再出现"由有到无且无痕"即红。
    ⇒ "我核过了"与"我核过又被作废了"在台账上长得一样，都表现为"字段为空"，
      于是"空"的唯一解释权落在人的记忆里 —— 记忆正是台账要替代的东西。
    判据（他给的机检形态）：vba 为空 **且** 历史里出现过非空 ⇒ 必须存在一条 verification_voided，否则红。
    这条函数只负责**在作废的那一刻把话写下来**；是否满足，由 verification-voided-check.py 判。
    """
    old_vba = str(current.get("verified_by_ag") or "").strip()
    if not old_vba:
        return None
    rec = {
        "ts": now_iso(), "at": now_iso(), "by": "task-update.py",
        "action": "verification_voided",
        "voided_by": cause,
        "voided_ag": old_vba,
        "reason": reason,
        "by_session": os.environ.get("DSH_SESSION_ID", "").strip(),
        "note": "核验因内容/状态变更失效；本条只记录『作废』这一事实，不记录新结论",
    }
    if not rec["by_session"]:
        rec.pop("by_session")
    # ★ fail-closed 的另一半：只记"作废"而不把状态退回 ⇒ **绿着并附一条注释**，
    #   比不记更糟（读者会以为 status=verified 仍然成立）。退回目标取 done：
    #   执行侧完成、核验空缺 —— 与 0634 现在的形状一致。
    if str(new_row.get("status") or "") == "verified":
        rec["from_status"] = "verified"
        rec["to_status"] = "done"
        new_row["status"] = "done"
        new_row["verified_by_ag"] = None
    hist = new_row.get("change_history")
    if not isinstance(hist, list):
        hist = []
    hist.append(rec)
    new_row["change_history"] = hist
    new_row["verification_voided_at"] = rec["ts"]
    return rec


def main():
    _acquire_process_lock()
    try:
        return _main_locked()
    finally:
        _release_process_lock()


def _main_locked():
    # ★ arch 2026-11-29T01:26 §四：他把 `--note-append "<文本>"` 写错（它是 store_true）⇒ argparse 退出 2
    #   ⇒ **"我把参数写错了"与"工具崩了"在外形上是同一个数**，排查方向会从"看用法"跳到"看环境"。
    #   ⇒ 本件改用 UsageParser：用法错 exit 64（EX_USAGE），rc=2 只留给"崩溃/缺依赖"。
    _rc64_sys = __import__("sys")
    _rc64_sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from usage_rc import UsageParser as _UP
    p = _UP(description="事务状态流转")
    p.add_argument("--id", required=True, help="事务 id，如 TSK-DEL-0001")
    p.add_argument("--status", help="目标状态")
    p.add_argument("--owner", help="指派责任席（AG id）")
    p.add_argument("--substage", help="卡内执行阶段（枚举=该卡 process_template 的阶段 id，见 config/flow/templates.json）")
    p.add_argument("--verify", help="关闭验证（--status closed 时必填）")
    p.add_argument("--reason", help="重开/阻塞/重裁理由（--status open/blocked/重裁时必填）")
    p.add_argument("--rerule", action="store_true", help="受控重裁：显式允许 ruled→pending（必须同时给 --reason）")
    p.add_argument("--rerule-fix", action="store_true",
                   help="修正已回台卡：pending 且 ruling.status=decided 时清回 ruling.status=pending（必须给 --reason）")
    p.add_argument("--note", help="备注（GOV-16 supersede 关闭时：须引用总裁裁定 id TSK-DEC-\\d+）。"
                    "★落点规则（陈方瑟 2026-11-28 实测四条后确认）：**带 --status 状态流转时**，"
                    "--note 只写进 change_history[].reason，**不覆盖 row.note**；"
                    "**不带流转（只 --note）时**，同时写 row.note 与 change_history(action=note)。"
                    "⇒ 「我写了 note」与「row.note 里查不到」可以同时为真。"
                    "查声明请用 tools/task-grep.py（同时搜 row.note 与 change_history[].reason），"
                    "不要只 grep note 字段就断言「没落盘」。")
    # TSK-DEL-0683 AC3/AC4：note 是覆盖写，但"吞掉多少"必须被量化，且**量化后默认拒写**。
    #   VP 实证：3177 字 → 772 字，丢 2405 字，而旧告警只说「1 个卡号消失」。
    p.add_argument("--note-append", action="store_true",
                   help="把 --note 作为**追加段**接到旧 note 后（不覆盖、不丢字）")
    p.add_argument("--force-overwrite-note", action="store_true",
                   help="明知会丢字仍覆盖写（lost_chars>0 时的唯一放行方式；会记进 change_history）")
    p.add_argument("--note-clear-reason", default="",
                   help="显式允许把非空 note 清空（会被记进 change_history）；默认为空 = 拒写（E_NOTE_CLEAR）")
    p.add_argument("--receipt_id", help="回执 id（wake_id）：可选，关单不看（TSK-DEL-20261139：小脑回执与任务关单解耦，设计 §3.10 V1.6）")
    p.add_argument("--last_executed_epoch", default=None, help="（保留字段，拒写）传了即 FIELD_RESERVED（设计 §3.4）")
    # 任务闭环门禁 V2 参数（docs/04-ops/任务闭环确定性机制_V2.md）
    # 只收"系统信道引用"，不收执行者自述（V1 的 --confirm-by/--evidence 自证参数已删除）
    p.add_argument("--confirm-msg", default="", help="② C1 派单方确认消息引用 <session_id>:<seq>")
    p.add_argument("--evidence-ref", action="append", default=[], help="③ C2 证据 <kind>:<id>（commit|ci|browser|log）")
    p.add_argument("--president-action", default="", help="⑤ C3 总裁动作记录 id（serve.py 写入路径）")
    p.add_argument("--reviewer-msg", default="", help="核验人指派消息引用 <session_id>:<seq>")
    p.add_argument("--reason-msg", default="", help="重开/关闭理由消息引用 <session_id>:<seq>")
    # GOV-16 supersede 关闭通道（TSK-DEC-20261202=A）
    p.add_argument("--superseded-by", default="", help="GOV-16：继任单 id（改派/取代关闭）")
    # 运维通道（VP 2026-11-20 批准，A1-A4）：只补归属，不做状态流转
    p.add_argument("--spec-gap", action="append", default=[], choices=list(SPEC_GAP_ENUM),
                   help="标已知缺口（可多次）：legacy_no_acceptance / legacy_done_no_acceptance / legacy_no_dedup_key")
    p.add_argument("--clear-spec-gap", action="append", default=[], choices=list(SPEC_GAP_ENUM),
                   help="撤销误标的缺口标签（必须同时给 --reason；追加一行，不改历史）")
    p.add_argument("--deliverables", action="append", default=[],
                   help="交付物证据（可多次）：<path> 或 <path>@<commit>（追加进台账；C5 判据读它）")
    # TSK-DEC-0529=A（总裁 2026-11-25 15:56「A 加 replace + drop（推荐）」）：
    # 原写侧只有 extend ⇒ 一旦写错一条路径进台账，关单判据是累积判定（任一条不过即红）
    # ⇒ 错一次就永红、回不了头，只能绕开工具手改台账（红线禁止）。
    # 现在给两个撤销通道，append 语义保持不变（向后兼容）：
    p.add_argument("--deliverables-replace", action="append", default=[],
                   help="整体替换交付物数组（可多次；解析规则同 --deliverables）。与 --deliverables 同给时先替换后追加")
    p.add_argument("--deliverables-drop", action="append", default=[],
                   help="按 path 删除交付物项（可多次）。与 replace/append 同给时最后执行，便于先补正确项再删坏项")
    # 陈正齐 2026-11-25 16:1x 指出（0535 结构问题）：acceptance_criteria 历史写法是
    # 一整条字符串、四条挤一行 ⇒ 门禁读不了，关单只能"人读一遍说都满足"。
    # 现在允许写成 list[str]（多次传 --acceptance-criteria，每条一条）。
    # 兼容：不传则保持原值不动；传一条也写成 list（单元素），语义不变但机器可判。
    p.add_argument("--acceptance-criteria", action="append", default=[], metavar="ITEM",
                   help="验收标准（可多次，每次一条）⇒ 落成 list[str]，供门禁逐条机判")
    p.add_argument("--verified-by", default="",
                   help="第二席核验人 AG id（写 verified_by_ag；C4 判自签）")
    # ★★ 总裁 2026-12-05 12:50 裁定（RUL-GATE-SIGNOFF-GAP-20261205-123420：「是的」）：
    #   关单的核验必须含**复验**（不只是复盘/复核）——「我复核过」与「我跑过命令」在纸面上同形，
    #   R-09 是判例（判据比对 config 与 CLI 实参，实参也是执行方传的 ⇒ None==None 恒绿）。
    #   取值域由总裁选项给定，三档：复核（只读件）／复验（真跑命令）／复核+复验（两者都做）。
    p.add_argument("--verification-mode", default="", choices=["", "复核", "复验", "复核+复验"],
                   help="核验方式（写 verification_mode）：复核=只读交付件｜复验=真跑命令拿 rc｜复核+复验=两者。"
                        "关单时 verified_by_ag 非空 ⇒ 必须含『复验』（总裁 2026-12-05 裁定）")
    # ★★★ 2026-11-29T12:5x（陈正齐 11:42 给 0680 签 PASS，我 12:47 又改了那件 ⇒ 签名当场失效）：
    #   现场暴露的真洞：**「同一个人又核了一遍」在台账上没有地方落**。
    #   append_verify 在 old==new 时 return 0 ⇒ 复核第二遍（因为代码改了必须重核）**零留痕**
    #   ⇒ 「核过一遍」与「核过两遍且第二遍覆盖了新代码」在台账上同形。
    #   ⇒ 新增一等动作：--reverify（必须同时给 --reason，落 action=reverified，带 ts/by_session/reason_sha8）。
    p.add_argument("--reverify", action="store_true",
                   help="同一位核验人**再核一遍**（代码改过之后的复签）。必须配 --reason；落 action=reverified")
    # ★ 2026-11-29T00:00（VP 2026-11-28T23:16 裁定 2 引出）：**"清空"不是一等动作** ——
    #   `--verified-by ""` 与"没给这个参数"在参数面上同形，于是清空要么被 no-op 门挡（rc=21），
    #   要么根本走不到写入。而 RR-05 命中的卡（verified_by_ag == owner_seat）**唯一处置就是清空**再等第二席补签。
    #   ⇒ 显式动作 + 必带理由 + 走同一条 field_set 留痕（from=旧值, to=""），不留"我什么都没做"的假象。
    p.add_argument("--clear-verified-by", dest="clear_verified_by", action="store_true",
                   help="清空 verified_by_ag（RR-05 自签处置用）。必须同时给 --reason；会落 action=field_set 留痕")
    p.add_argument("--blocked-by", action="append", default=[], metavar="ID",
                   help="整体替换依赖指针（可多次）。2026-11-28 陈方瑟查单：全库 1302 张卡里 blocked_by 非空仅 7 张，"
                        "且**没有任何通道能在建单后修正**——建单时写错（例如按期望单号写、建单器却重编号）就永久悬空。"
                        "本参数校验目标单号必须存在，且禁止自依赖。")
    p.add_argument("--test-cases-replace", action="append", default=[], metavar="CASE",
                   help="**整份覆盖**验收用例（可多次，按顺序成数组）。陈方弦 2026-11-28 09:3x 拒绝 0632 现 4 条时提的缺口："
                        "只追加不替换 ⇒ 写错的用例在结构上无法撤销，判据按 index 逐条判 ⇒ 死条目永久在位、"
                        "每条都要 evidence_ref 而它给不出。覆盖同样落 intent_changed 审计行，须给 --reason。")
    p.add_argument("--test-cases-drop", action="append", default=[], type=int, metavar="INDEX",
                   help="按 0 基 index 删除一条用例（未命中即报错、不静默）。")
    p.add_argument("--test-cases", action="append", default=[], metavar="CASE",
                   help="补验收用例（可多次）。2026-11-24：建单漏 test_cases 会让 task-sign 直接 E_INTENT_INCOMPLETE，"
                        "而此前**没有任何通道能补**（只能重开单）。本参数纯加法，不改状态。")
    p.add_argument("--mark-stage-state", metavar="VALUE", default=None, choices=list(STAGE_STATE_ENUM),
                   help="★ 机器标记通道（不是裁决正文）：把 row.stage_state=VALUE 落盘 + 一条 "
                        "change_history(action=stage_state, from, to, reason)。"
                        "存在理由（2026-11-29 00:27 实测）：stage-president-item 在队列写入失败时用 "
                        "--note 往卡上补 stage_state=queue_failed，而该 note 会被**裁决卡 V2 校验**拒掉"
                        "（RUL_V2_REJECTED：选项缺『选完会发生什么』）⇒ **兜底留痕自己被兜底对象拒写**，"
                        "『半条痕迹』根本没落盘。机器标记不该受裁决正文校验管辖。")
    p.add_argument("--owner-only", action="store_true",
                   help="只改 owner_seat，status 原样不动（A1）；必须同时给 --owner 与 --reason-msg（A2）")
    args = p.parse_args()

    # ---- --mark-stage-state：机器标记通道（先于一切正文校验）----
    if getattr(args, "mark_stage_state", None) is not None:
        _cur = get_latest(args.id)
        if not _cur:
            print(json.dumps({"success": False, "code": "E_NO_CARD",
                              "message": "事务不存在: %s" % args.id}, ensure_ascii=False))
            sys.exit(1)
        _new = dict(_cur)
        _from = _cur.get("stage_state")
        # 值域闸：argparse choices 已拦命令行；这里再拦"程序化调用/参数注入"这条路，
        # 且**不 str 强转**（强转会把 None / 列表 / 数字都变成合法字符串，等于闸门自己造假）。
        # ★ 陈方瑟 2026-11-29T01:40 §二①：`.strip()` 是一处**轻度强转** —— 程序化调用传
        #   `" queue_failed "` 会被改成 `queue_failed` 并写进卡，调用方无从知道自己传的值被改过。
        #   ⇒ 严格到**字节**：不 strip、不 lower、不 str 强转；不合法就拒，并回显原始值（repr）供其自查。
        # ★ 另一条（她同日 §二②）：本闸从 CLI **不可达**（argparse choices 先拦），
        #   它的价值全在"将来有人程序化调用"这一情形 ⇒ 件头/此处写明"预防性防线，当前无 CLI 用例覆盖"。
        _raw = args.mark_stage_state
        _to = _raw if isinstance(_raw, str) else None
        if _to not in STAGE_STATE_ENUM:
            print(json.dumps({"success": False, "code": "E_STAGE_STATE_UNKNOWN",
                              "input_raw": repr(_raw),
                              "message": "stage_state 值不在枚举内：%r；允许值 %s"
                                         % (_raw, list(STAGE_STATE_ENUM)),
                              "id": args.id}, ensure_ascii=False))
            sys.exit(20)
        _now = now_iso()
        _new["stage_state"] = _to
        _new["stage_state_at"] = _now
        _new["updated_ts"] = _now
        _hist = list(_new.get("change_history") or [])
        _hist.append({"ts": _now, "at": _now, "by": "task-update.py",
                      "action": "stage_state", "from": _from, "to": _to,
                      "reason": (args.reason_msg or args.reason or "标记 stage_state"),
                      **({"by_session": os.environ.get("DSH_SESSION_ID", "").strip()}
                         if os.environ.get("DSH_SESSION_ID", "").strip() else {})})
        _new["change_history"] = _hist
        append_row(_new)
        print(json.dumps({"success": True, "code": "STAGE_STATE_SET", "id": args.id,
                          "stage_state": _to, "from": _from, "ts": _now,
                          "status_unchanged": _new.get("status") == _cur.get("status"),
                          "status": _new.get("status")}, ensure_ascii=False))
        return 0

    # FIELD_RESERVED（设计 §3.4）：last_executed_epoch 是小脑保留字段，task-update 拒写
    if args.last_executed_epoch is not None:
        print(json.dumps({"success": False, "code": "FIELD_RESERVED",
                          "message": "last_executed_epoch 为小脑保留字段（设计 §3.4），task-update 拒写。唯一写者是小脑（回执 verdict==executed 后推进）。"}, ensure_ascii=False))
        sys.exit(20)

    # 获取当前状态
    current = get_latest(args.id)
    if not current:
        print(json.dumps({"success": False, "message": f"事务不存在: {args.id}"}, ensure_ascii=False))
        sys.exit(1)

    category = current.get("category", "DEL")
    from_status = current.get("status", "open")

    # ---- A1~A4：--owner-only 运维通道（只改归属，不碰状态机）----
    if getattr(args, "owner_only", False):
        if not args.owner:
            print(json.dumps({"success": False, "code": "OWNER_MISSING",
                              "message": "--owner-only 必须同时给 --owner"}, ensure_ascii=False))
            sys.exit(21)
        if not args.reason_msg:
            print(json.dumps({"success": False, "code": "REASON_MSG_REQUIRED",
                              "message": "A2：--owner-only 必须带 --reason-msg（写进 note）"}, ensure_ascii=False))
            sys.exit(22)
        # A4：目标 owner 必须过 canonical 校验（同 STRICT 规则）
        import importlib.util as _iu, os as _os
        _sp = _iu.spec_from_file_location(
            "_doc", _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "dfx-session-doctor.py"))
        _m = _iu.module_from_spec(_sp); _sp.loader.exec_module(_m)
        _b = _m.owner_bucket(args.owner)
        if _b["bucket"] == "retired":   # A5
            print(json.dumps({"success": False, "code": "OWNER_RETIRED",
                              "message": _b.get("message")}, ensure_ascii=False))
            sys.exit(24)
        if _b["bucket"] != "ok":
            _cands = " ｜ ".join("%s→%s(%.2f)" % (args.owner, a, r) for k, a, r in _b.get("candidates") or [])
            print(json.dumps({"success": False, "code": "OWNER_" + _b["bucket"].upper(),
                              "message": "A4：目标 owner=%r 未通过 canonical 校验（%s）。%s" % (
                                  args.owner, _b.get("kind") or _b["bucket"], _cands)}, ensure_ascii=False))
            sys.exit(23)
        _old = current.get("owner_seat")
        from ledger_row import sanitize_row
        new_row = sanitize_row(dict(current))
        new_row["owner_seat"] = _b["ag"]           # A1：只改这一个字段
        # TSK-DEL-0750 死旗修复：--owner-only 已过 canonical 校验（bucket=ok ⇒ 真实席），
        # 卡已回答「谁执行」⇒ 置 owner_is_default=False；否则新行仍带死旗，
        # 归属门（:2051）永远拦，且报错 hint 指向的 --owner 路径也清不掉（正是本单病灶）。
        new_row["owner_is_default"] = False
        new_row["updated_ts"] = now_iso()
        _hist = list(current.get("change_history") or [])
        _hist.append({"from": _old, "to": _b["ag"], "ts": new_row["updated_ts"],
                      "by": "task-update --owner-only", "reason_msg": args.reason_msg,
                      # TSK-DEL-0479：内部追加也必须带 action（否则新门禁会拒掉自家写入）
                      "action": "owner_change",
                      # ★★ 2026-11-29T02:5x 实测：本条原先**不带 by_session** ⇒ 界后新行缺 by_session
                      #   ⇒ ledger-merge-check 按 VP 2026-11-27 04:29 裁决第②条判红。
                      #   全库界后缺 sid 的 1119 行里，**399 行就是这个通道自己写的**（35.6%）——
                      #   **工具在别人身上执行的规矩，它自己的写入路径不执行**。
                      **({"by_session": os.environ.get("DSH_SESSION_ID", "").strip()}
                         if os.environ.get("DSH_SESSION_ID", "").strip() else {})})
        new_row["change_history"] = _hist
        new_row["note"] = (str(current.get("note") or "") + " ｜ " +
                           "owner 补登 %s → %s（%s）" % (_old, _b["ag"], args.reason_msg)).strip()
        new_row, _gap_err = _apply_spec_gap(new_row, current, getattr(args, "spec_gap", []) or [])
        if _gap_err:
            print(json.dumps({"success": False, "code": _gap_err[0], "message": _gap_err[1]},
                             ensure_ascii=False))
            sys.exit(25)
        try:
            append_row(new_row)
        except _LedgerShapeError as _e:          # TSK-DEL-0479：形状非法 ⇒ 拒写、rc≠0
            print(json.dumps({"success": False, "code": _e.code, "message": _e.message},
                             ensure_ascii=False))
            sys.exit(27)
        # A3：输出改前 → 改后
        print(json.dumps({"success": True, "task_id": args.id, "status": current.get("status"),
                          "owner_seat": {"before": _old, "after": _b["ag"]},
                          "reason_msg": args.reason_msg}, ensure_ascii=False))
        return 0

    # 构建新行
    from ledger_row import sanitize_row
    # ★ 2026-12-01T08:5x：写路径改用**合并视图**（部分行自愈）。理由见 merged_row() 上方注释。
    #   若 current（末行）缺 status 而历史行有 ⇒ 这里自动补回，下一次写入即恢复为全字段行。
    _merged, _srcs = merged_row(args.id)
    _base = dict(_merged) if _merged else dict(current)
    new_row = sanitize_row(_base)  # 复制所有字段（task-update 是全量写，不是 delta）
    new_row["updated_ts"] = now_iso()
    # ★ 2026-12-02 03:5x（陈正齐独立复核 F8 抓到）：8 张 E2E 卡 `closed_ts` **全部为 None** ——
    #   关单只写了 status，没写"什么时候关的"。后果：任何按时间统计"关单数/关单时长"的判据
    #   只能拿 updated_ts 兜底，而 updated_ts 会被后续任何一次 amend 刷新 ⇒ 关单时刻被覆盖。
    #   关单时间必须**只在进入 closed 那一刻写一次**，之后不许改（与 append-only 同纪律）。
    _prev_status = str(_base.get("status") or "")
    if str(getattr(args, "status", "") or "") == "closed" and not new_row.get("closed_ts"):
        new_row["closed_ts"] = new_row["updated_ts"]
    # 陈正齐独立复核 F2-1：只写一次 ⇒ 重开后再关仍记**首次**关单时间，且没有重开痕迹。
    #   语义定为：closed_ts = 「本次关闭的时刻」。离开 closed ⇒ 清空（历史仍可从台账前一行读到，
    #   append-only 不丢），再关时写新时刻。这样"关单时长"不会被重开污染。
    elif _prev_status == "closed" and getattr(args, "status", None) and str(args.status) != "closed":
        # ★ 06:0x 自查抓到自己写的 bug：原先条件写成 `str(args.status or "") != "closed"`，
        #   于是**任何不带 --status 的更新**（改备注/证据/AC）都被当成"离开 closed" ⇒ 把 closed_ts 清空。
        #   实测：关单后跑一次 `--reason 探针`，closed_ts 直接变 None（F2-4 探针正是这样抓到它的）。
        #   口径：只有**显式指定**了非 closed 的新状态才算"离开 closed"。
        new_row["closed_ts"] = None
    # ★ TSK-DEL-0954/T2⑤（CCB-20261210 §1.2.2⑤）：六终态的 closed_ts 处置口径。
    #   _TERMINAL = {done, closed, verified, accepted, canceled, rejected}（:152）。
    #   口径：closed_ts **专属 closed**（语义=「关闭的时刻」，与 F2-1/F2-4 复核一致）；
    #   其余五个终态不写 closed_ts —— done 属议题 out_of_scope 明定；verified/accepted/
    #   canceled/rejected 是业务终态而非「关闭」，写 closed_ts 会污染关单率/关单时长口径
    #   （它们的时刻由 updated_ts 承载）。T3 门禁只判 closed⇒closed_ts，与本口径一致。
    #   判据：tools/_test-status-edge-validation.py + 交付件《开发设计说明书》§⑤。
    # C4/C5 写入路径（2026-11-23：此前只有读没有写 ⇒ C4/C5 结构性永远红）
    # TSK-DEC-0529=A（已批提案 reports/gov-changes/proposals/PROP-20261125-DELIVERABLES-WRITE-CHANNEL.md
    # §1 通道表 / §3 允许态 / §4 三阶自证）：三条写侧通道**互斥**，一次只准走一条：
    #   --deliverables-replace  整份覆盖（必须 --reason；落审计行）
    #   --deliverables          追加（旧语义一字不改，向后兼容；不强制 --reason）
    #   --deliverables-drop     按 path 精确删（必须 --reason；未命中即报错，不静默成功）
    #   §4 三阶② 原文只写「与 --deliverables 同用 ⇒ 拒」（append 与另两条的组合），
    #   **没有**写 replace+drop 也互斥 —— 那一条是落地时加严的，留痕在提案 §4.1（追加节），
    #   不记在这里就会被半年后的人当成「批文要求」。加严方向只收紧不放宽。
    #   组合一律拒的理由不是洁癖：组合会让"这次到底改了什么"一句话说不清，
    #   而审计行必须一行对应一次语义明确的改动。
    #   §1 明写 closed 单一律拒绝改交付物（E_DELIVERABLES_LOCKED_ON_CLOSED）：关单即锁证据面，
    #   要改先按 0499 流程重开（重开本身就要 --reason），不给"关完偷偷改证据"留路。
    _dl_drop = [str(x).strip() for x in (getattr(args, "deliverables_drop", None) or []) if str(x).strip()]
    _dl_repl = getattr(args, "deliverables_replace", None) or []
    _dl_app  = getattr(args, "deliverables", None) or []
    _dl_audit = None                                 # 写成功后据此落审计行（见 append_row 之后）
    if _dl_repl or _dl_app or _dl_drop:
        _kinds = [k for k, v in (("replace", bool(_dl_repl)),
                                 ("append", bool(_dl_app)),
                                 ("drop", bool(_dl_drop))) if v]
        if len(_kinds) > 1:
            print(json.dumps({"success": False, "code": "E_DELIVERABLES_MODE_CONFLICT",
                              "message": "交付物三条写侧通道互斥，一次只能给一条（批文 §4② 只要求 append 不与另两条同用；replace+drop 互斥是落地加严，见提案 §4.1）",
                              "got": _kinds,
                              "hint": "整份错了就 --deliverables-replace 一次换完；只错一条就先 --deliverables 补对的、"
                                      "再单独跑一次 --deliverables-drop 删错的（两次命令、两行审计）。"},
                             ensure_ascii=False))
            sys.exit(28)
        _op = _kinds[0]
        if str(current.get("status")) == "closed":
            print(json.dumps({"success": False, "code": "E_DELIVERABLES_LOCKED_ON_CLOSED",
                              "message": "%s 已 closed，交付物证据面锁定，拒绝 %s（提案 §1）" % (args.id, _op),
                              "status": "closed", "op": _op,
                              "hint": "确需改先重开（重开会留痕，不许原地偷改）："
                                      "① python3 tools/task-update.py --id %s --status open "
                                      "--reason '为什么解冻' --reason-msg <session_id>:<seq> ；"
                                      "② 再跑本条（replace/drop 还须带 --reason）。"
                                      "缺 --reason-msg 会被关单门禁挡回（需 C1 中的理由消息，"
                                      "它和 --reason 不是同一个参数）" % args.id},
                             ensure_ascii=False))
            sys.exit(30)
        if _op in ("replace", "drop") and not str(args.reason or "").strip():
            print(json.dumps({"success": False, "code": "E_DELIVERABLES_REASON_REQUIRED",
                              "message": "--deliverables-%s 必须同时给 --reason（提案 §1）："
                                         "换掉/删掉的是什么、为什么，必须由人写明，不许只留在 commit 里靠猜" % _op,
                              "op": _op}, ensure_ascii=False))
            sys.exit(29)
        _dl_before_list = list(new_row.get("deliverables") or [])
        if _op == "replace":
            dels = parse_deliverables(_dl_repl)                       # 整份替换
        elif _op == "append":
            dels = _dl_before_list + parse_deliverables(_dl_app)      # 追加（旧语义）
        else:
            _drop_set = set(_dl_drop)
            dels = [d for d in _dl_before_list
                    if str((d.get("path") if isinstance(d, dict) else d) or "") not in _drop_set]
            # drop 一条都没删到 = 调用方以为删了其实没删 ⇒ 明确报出来（提案 §4 三阶④）
            if len(dels) == len(_dl_before_list):
                print(json.dumps({"success": False, "code": "E_DELIVERABLES_DROP_MISS",
                                  "message": "deliverables-drop 未命中任何项: %s（现有 path: %s）"
                                             % (_dl_drop, [d.get("path") for d in _dl_before_list
                                                           if isinstance(d, dict)])},
                                 ensure_ascii=False))
                sys.exit(31)
        new_row["deliverables"] = dels
        args._dl_written = True                  # 让 C1–C5 探针用写后的最终数组（不要拿旧数组判）
        _dl_audit = {"op": _op, "before": _dl_before_list, "after": dels,
                     "reason": str(args.reason or "").strip()}
    if getattr(args, "acceptance_criteria", None):
        # 2026-11-27（陈方瑟）：原来写 list 且**整体替换**——(a) 台账 92% 的 AC 是 str，写一次就改类型，
        # 消费方 str(...) 会把 list 渲染成 "['a']"；(b) 无 before/after 留痕，原文只能去上一行捞。
        # 现在：保持 str（追加在后）+ ac_versions 记 before/after（与 task-amend --set-ac 同一形状）。
        _before_ac = current.get("acceptance_criteria")
        # ★★ 陈方弦 2026-11-29T05:10 §四（已交 CTO）：形态扩展不许靠改旧内容。
        #   写侧必须拒绝"把 stale_ok 写进旧 str 卡"（E_AC_SHAPE_OLD），不能靠"大家记得别写" ——
        #   而读取层已把旧 str 读作 [{text, stale_ok: null}] ⇒ 不写也能表达"没有这个概念"。
        _sp_ac = __import__("importlib.util", fromlist=["x"]).spec_from_file_location(
            "ac_shape", os.path.join(SW_ROOT, "tools", "ac_shape.py"))  # TSK-DEL-0975：软件根
        _ac_sh = __import__("importlib.util", fromlist=["x"]).module_from_spec(_sp_ac)
        _sp_ac.loader.exec_module(_ac_sh)
        _shape_problem = _ac_sh.check_write(current, args.acceptance_criteria)
        if _shape_problem:
            print(json.dumps({"success": False, "code": _shape_problem["code"],
                              "message": _shape_problem["why"], "next": _shape_problem["next"]},
                             ensure_ascii=False))
            sys.exit(64)
        _ac_merged, _ac_added = _lf.append_ac(_before_ac, args.acceptance_criteria)
        # ★★ 2026-11-28 20:12（TSK-DEL-0679 现场）：`--acceptance-criteria` 是**追加**语义，
        #   于是「把整段 AC 重写一遍再追加」会得到**两版并存**的 AC：
        #     旧行「回归七件必须全绿」+ 新行「11 项绿或已立卡收口」同存一张卡 ⇒ 读者自上而下先撞旧的不可满足那句。
        #   VP 的口径是「结论字段只能装一个值」，这里是它的加强版：**同一字段里两版并存，等于两句话都作废**。
        #   机械判据（不猜语义）：**AC 里不许出现两条归一后完全相同的非空行** ——
        #   重复行在数据上就是"同一句话被写了两遍"，而它的成因几乎总是"想替换却用了追加"。
        def _ac_norm(x):
            return " ".join(str(x).replace("\r", "").split())

        _ac_lines = [_ac_norm(l) for l in str(_ac_merged).split("\n") if _ac_norm(l)]
        _dups = sorted({l for l in _ac_lines if _ac_lines.count(l) > 1})
        if _dups:
            sys.stderr.write("[task-update] ❌ AC 里出现 %d 条重复行 ⇒ 拒绝写（两版并存=两句话都作废）\n" % len(_dups))
            for _d in _dups[:3]:
                sys.stderr.write("           重复行：%s\n" % _d[:110])
            sys.stderr.write("[task-update]    想替换请用 `tools/task-amend.py --set-ac`（替换语义）；"
                             "--acceptance-criteria 是追加语义。\n")
            print(json.dumps({"ok": False,
                              "problems": ["E_AC_DUP_LINES: AC 归一后出现重复行 %d 条" % len(_dups),
                                           "追加会与既有行并存 ⇒ 读者会先撞旧结论；要改请用 task-amend --set-ac"],
                              "dup_lines": _dups[:10]}, ensure_ascii=False))
            sys.exit(20)
        if _ac_added:
            new_row["acceptance_criteria"] = _ac_merged
            _vers = list(new_row.get("ac_versions") or [])
            _vers.append({"old": ("" if _before_ac is None else str(_before_ac)),
                          "new": _ac_merged,
                          "reason": str(getattr(args, "reason", "") or "task-update --acceptance-criteria").strip()[:200],
                          "by": "task-update", "ts": now_iso()})
            new_row["ac_versions"] = _vers
    if getattr(args, "clear_verified_by", False):
        if not str(getattr(args, "reason", "") or "").strip():
            print(json.dumps({"success": False, "code": "E_CLEAR_VERIFIED_REASON_REQUIRED",
                              "message": "--clear-verified-by 必须带 --reason（谁、依据哪条裁定、为什么清）"},
                             ensure_ascii=False))
            sys.exit(26)
        _old_vby = current.get("verified_by_ag")
        # ★ 2026-11-29T20:50（陈方弦 chat-…162828 §二 实核）：原来落 **空串 `""`**，它对两种读法给相反结论 ——
        #     `if r.get("verified_by_ag"):`     ⇒ 假 ⇒ 未核验 ✔
        #     `if r.get("verified_by_ag") is not None:` ⇒ 真 ⇒ **已核验** ✗
        #   而"从未写过"是 None、"写过又撤了"是 ""、"核过"是 ag_id —— **三态被压成两个可读值**。
        #   ⇒ 值域定为 `null | canonical ag_id`（两态）；"撤回过"是 history 里 unverify 行的事实，不是字段的值。
        new_row["verified_by_ag"] = None
        print("[task-update] 清空 verified_by_ag（旧值 %r → null；撤销事实见 history.unverify）⇒ 需第二席补签"
              % (_old_vby,), file=sys.stderr)
    elif getattr(args, "verified_by", ""):
        new_row["verified_by_ag"] = args.verified_by.strip()
        _SIGNER_PENDING = args.verified_by.strip()   # 归属判定放到 reason 校验之后（见下方）
        # ★★ 2026-11-29T15:0x（陈正齐 11:36/11:58 两次指路）：C1–C5 谓词只在 `status == "closed"` 跑，
        #   `done` 路径完全不调 `closure_check` ⇒ **同一个"关单"语义有两个出口，只有一个出口有判据**。
        #   于是他建议我"走 done 就能关，不用等裁定"—— 那正是这扇门。
        #   本笔只堵了这一种：**done 且本次写了 --verified-by ⇒ 必须过 C4 独立性判定**。
        #   不写核验人的 done（执行者自己干完）照旧放行：done 的语义是"执行完成"，本就不该有核验人。
        #   反面必须保留（否则会把正常路径一起关掉）：executor 自己的 done（不带 --verified-by）必须仍能过。
        if str(args.status) == "done":
            _pv = dict(current)
            _pv["verified_by_ag"] = args.verified_by.strip()
            _c4ok_d, _c4why_d = _c4_verdict(_pv)
            if not _c4ok_d:
                print(json.dumps({"success": False, "code": "E_DONE_SELF_VERIFY",
                                  "message": ("done 路径写了核验人，但核验人不独立 ⇒ 拒（C4）：" + _c4why_d
                                              + "｜done 是不触发 C1–C5 的出口，若这里放行，"
                                                "『自签闭环』只需换一个状态名就能过。"),
                                  "detail": {"status": args.status, "verified_by_ag": args.verified_by.strip(),
                                             "owner_seat": current.get("owner_seat") or current.get("executor"),
                                             "dispatcher": current.get("dispatcher_ag") or current.get("dispatcher"),
                                             "verdict": _c4why_d}},
                                 ensure_ascii=False))
                sys.exit(3)
    # ★★ 2026-11-29T15:3x（总裁口径：模版=调度层（母卡+门级子卡），substage=卡内执行层，两层都要有）
    #   推进阶段必须过枚举：否则 substage 会变成第二个"自由文本 stage"（台账里已有 658 行这种）。
    if getattr(args, "substage", None) is not None:
        _t = str(new_row.get("process_template") or current.get("process_template") or "").strip()
        _tpls = {}
        # ★ 2026-11-30T13:2x（VP）：读派生快照前先校验**新鲜度**。
        #   快照 stale 时照读 = 拿旧模板集当新规范（建单/改单会静默走 8 模板而不含 SIMPLE）。
        #   旧写法 `except Exception: _tpls = {}` 是"沉默的 0"：读不到与读错了同形。
        # ★★ VP 2026-11-30T13:56 三：本件原来**内联了第二份闸门实现**（os.path.join + json.load +
        #   自己判 stale + 自己 print）⇒ 实际形态是"3 件走 flow_snapshot，1 件自建"，
        #   而这 1 件正是**最先接线的那件**（模式：先做的那件最容易成为例外，因为做完之后才有人想到抽公共层）。
        #   ⇒ 现改为 import flow_snapshot，删掉内联判定；失败用 SystemExit(22)（库函数不许 return int
        #     让调用方当 dict 用 —— 那种误用不会当场报错，会在远处以另一种面目炸，归因就指错了）。
        try:
            import sys as _s
            _s.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
            from flow_snapshot import require_fresh as _rf
            _ok, _msg = _rf()
            if not _ok:
                print(_msg)
                raise SystemExit(22)
        except SystemExit:
            raise
        except Exception as _e:                                # noqa: BLE001
            print("✗ 新鲜度闸门跑不起来：%s ⇒ 不许按空表继续" % _e)
            raise SystemExit(22)
        # ★ VP 13:56 五：兜底返回空表必须带"为什么空"（empty_kind），否则"空"与"失败"在报表上同形。
        try:
            _tpls = json.load(open(os.path.join(BASE_DIR, "config/flow/templates.json"),
                                   encoding="utf-8")).get("templates") or {}
        except Exception as _e:                                # noqa: BLE001
            print("✗ 快照读不出来：%s（empty_kind=unreadable，**不是空表**，是不可判）" % _e)
            return 2
        _ids = (_tpls.get(_t) or {}).get("stage_ids") or []
        _want = str(args.substage).strip()
        if not _t:
            print(json.dumps({"success": False, "code": "E_NO_TEMPLATE",
                              "message": "本卡没有 process_template ⇒ 没有阶段枚举可校验，先补模版再推进阶段"},
                             ensure_ascii=False))
            return 20
        if not _ids:
            print(json.dumps({"success": False, "code": "E_TEMPLATE_NOT_DOCUMENTED",
                              "message": "模版 %s 不在 config/flow/templates.json ⇒ 阶段无法校验（补文档属 GOV-CHANGE）" % _t},
                             ensure_ascii=False))
            return 20
        if _want not in _ids:
            print(json.dumps({"success": False, "code": "E_SUBSTAGE_NOT_IN_ENUM",
                              "message": "substage=%r 不在 %s 的枚举 %s 里" % (_want, _t, _ids),
                              "allowed": _ids}, ensure_ascii=False))
            return 20
        new_row["substage"] = _want
        new_row["substage_auto"] = False
        new_row["substage_set_ts"] = __import__("datetime").datetime.now().astimezone().isoformat(timespec="seconds")

    # 2026-11-22（第 8 实例）：底行若本身残缺（历史上有写入者只写 4~10 个键），
    # 全量写会把残缺**原样传下去**（WB-FIX 的 title/acceptance 就这么一路丢到 09:16:34）。
    # 修法不是改读取语义（那要所有读者 merge），而是写入前用「历史最后非空值」补齐底行：
    # 缺的字段只要历史里出现过，就搬回来；历史从没有的，保持缺（那是真缺口，交 spec_gap）。
    _hist_rows = []
    try:
        for _l in open(REGISTRY, encoding="utf-8"):
            _l = _l.strip()
            if _l:
                _d = json.loads(_l)
                if (_d.get("id") or _d.get("task_id")) == args.id:
                    _hist_rows.append(_d)
    except Exception:
        _hist_rows = []
    for _f in ("status", "owner_seat", "category", "created_ts", "dedup_key", "period",
               "title", "acceptance_criteria"):
        if str(new_row.get(_f) or "").strip():
            continue
        _vals = [d.get(_f) for d in _hist_rows if str(d.get(_f) or "").strip()]
        if _vals:
            new_row[_f] = _vals[-1]
            new_row.setdefault("_base_filled", []).append(_f)
    new_row["by"] = "task-update"
    new_row["ev"] = new_row.get("ev") or "update"
    # spec_gap 撤销：误标必须能撤（准入与撤销都留痕）。注意必须作用在 new_row 上——
    # 2026-11-22 首次实现作用在 current 上，而 new_row 早已复制完，撤销静默失效（标签仍被写回）
    if getattr(args, "clear_spec_gap", None):
        if not str(args.reason or "").strip():
            print(json.dumps({"success": False, "code": "E_CLEAR_GAP_REASON_REQUIRED",
                              "message": "--clear-spec-gap 必须带 --reason（谁、为什么撤）"}, ensure_ascii=False))
            sys.exit(26)
        cur_gap = list(new_row.get("spec_gap") or [])
        keep = [g for g in cur_gap if g not in args.clear_spec_gap]
        ch = list(new_row.get("change_history") or [])
        ch.append({"from": cur_gap, "to": keep, "ts": new_row.get("updated_ts") or now_iso(),
                   "by": "task-update --clear-spec-gap", "reason": args.reason,
                   # TSK-DEL-0479：内部追加也必须带 action
                   "action": "spec_gap_clear"})
        new_row["spec_gap"] = keep
        new_row["change_history"] = ch

    # spec_gap：先把缺口标签合并进来（校验"该字段确实为空"），后续状态流转不影响它
    new_row, _gap_err = _apply_spec_gap(new_row, current, getattr(args, "spec_gap", []) or [])
    if _gap_err:
        print(json.dumps({"success": False, "code": _gap_err[0], "message": _gap_err[1]},
                         ensure_ascii=False))
        sys.exit(25)
    new_row["change_history"] = current.get("change_history", [])
    
    # 状态流转
    if args.status:
        # TSK-DEC-0685 AC③（VP 925：214 张默认 owner，173 张走完全程）：
        # 「谁执行」没被回答的卡，不许推进到执行态。这是把「字段存在」变成「字段被读」的唯一办法 ——
        # 否则 owner_is_default 就只是一个记录，214 张样本证明没有一处逻辑读过它。
        # 拦的执行态：executed / closed / done / verified / accepted（AC③ 原文）。
        # 不拦 ruled：DEC 的 ruled 是**裁决态**不是执行态，连它一起拦会挡掉总裁裁决落库路径 ——
        # 那是比"归属没填"更坏的阻塞。ruled 侧的存量由 owner-default-census.py --check 报数。
        _EXEC_STATES = ("executed", "closed", "done", "verified", "accepted")
        _owner_unresolved = (current.get("owner_is_default") is True
                             or str(current.get("owner_seat") or "") == "owner_unresolved")
        if _owner_unresolved and args.status in _EXEC_STATES:
            _why = ("owner_is_default=true" if current.get("owner_is_default") is True
                    else "owner_seat=owner_unresolved")
            print(json.dumps({
                "success": False, "code": "E_OWNER_UNRESOLVED",
                "message": ("%s ⇒ 不许推进到 %s：这张卡从未回答『谁执行』（TSK-DEC-0685）。"
                            "先把 owner_seat 指到真实执行席（--owner），再推进。"
                            "默认值填成具体值会让『没人被指定』看起来像『已有指定』。"
                            % (_why, args.status)),
                "hint": "python3 tools/task-update.py --id <id> --owner <ag_id> --reason '<为什么是他>'"},
                ensure_ascii=False))
            sys.exit(23)
        # ★ pending→withdrawn 的护栏（总裁 2026-11-27 16:44 裁 A）：撤台 = 建单方自撤，**不是裁决**。
        #   必须同时满足：① 只对 DEC ② 带 --reason ③ 理由含作废标记（作废/撤台/样例/无效/不该上台）
        #   —— 没有③就等于允许"无理由撤掉一张待裁卡"，那会变成新的暗门。
        if args.status == "withdrawn":
            _reason = str(getattr(args, "reason", "") or "")
            _marks = ("作废", "撤台", "撤下", "样例", "无效", "重复", "不该上台", "误上台")
            if category != "DEC":
                print(json.dumps({"success": False,
                                  "message": f"withdrawn 只用于 DEC 撤台；类别 {category} 请走各自状态"}, ensure_ascii=False))
                sys.exit(1)
            if not _reason.strip() or not any(m in _reason for m in _marks):
                print(json.dumps({"success": False,
                                  "message": "withdrawn 必须带 --reason 且写明作废理由（含 作废/撤台/样例/重复 等标记）"}, ensure_ascii=False))
                sys.exit(1)

        if args.status not in VALID_STATUSES.get(category, set()):
            print(json.dumps({
                "success": False,
                # ★ 2026-11-29T12:4x（陈正齐「逐字一致」核验，我一复算发现比对不可能稳定）：
                #   集合的 repr 顺序取决于 PYTHONHASHSEED（每次进程随机）⇒ 同一份代码两次运行的报错文本不同
                #   ⇒ 任何"逐字比对 evidence"的判据都会随机红。产物侧必须自己排好序：
                "message": (f"非法状态: {args.status} (类别 {category})。合法: "
                            f"{sorted(VALID_STATUSES.get(category) or ())}")
            }, ensure_ascii=False))
            sys.exit(1)

        # 重开需要理由
        if args.status == "open" and from_status != "open" and not args.reason:
            print(json.dumps({
                "success": False,
                "message": "重开必须提供 --reason"
            }, ensure_ascii=False))
            sys.exit(1)

        # 关闭需要验证（GOV-16 supersede 通道：带 --superseded-by + 引用裁定的 --note 可顶 --verify）
        _supersede = bool(str(args.superseded_by or "").strip())
        # === TSK-DEL-0499：关单入口收敛（唯一收口点，不复制谓词）=================
        # 病灶：谓词原只挂在 done→closed 一条边上（`and current.status == "done"`），
        # 于是 in_progress→closed / open→closed / blocked→closed 直跳时谓词一次都不跑
        # （实测 365 单走过这条路）。修法按 VP AC2 方案②**从结构上**收口：
        # 对 DEL/GRV，进入 closed 只允许两条路：
        #   ① done/verified → closed  —— 必过 C1–C5 谓词（下面这段，仍只调一次）；
        #   ② 任意态 → closed 带 --superseded-by —— GOV-16 顶替通道（有它自己的裁定校验）。
        # 除此之外的直达边一律在此拒绝，报错文案指明缺什么。
        # 判据自证：见 tools/_test-closure-gate-0499.py —— 枚举所有 (类别, 前态) 组合，
        # 逐一断言「要么走到谓词，要么被这条收口点拒」，不存在第三条静默通路。
        if args.status == "closed" and category in ("DEL", "GRV") and not _supersede:
            _from = str(current.get("status"))
            if _from not in ("done", "verified"):
                _tr = _trace_rejection(args.id, 'E_CLOSED_NEEDS_DONE',
                                       '非法直跳 %s → closed（须先 done/verified 或走 supersede）' % _from,
                                       [], {"from": _from, "status": args.status})
                print(json.dumps({
                    "success": False, "code": "E_CLOSED_NEEDS_DONE",
                    "message": ("关单入口收敛（TSK-DEL-0499）：%s 类不允许 %s → closed 直跳。"
                                "先置 done（先跑 C1–C5 谓词），或用 --superseded-by + 引用裁定的 --note 走 GOV-16 顶替。"
                                % (category, _from)),
                    "from": _from, "allowed": ["done", "verified", "supersede"],
                    "rejected_trace": _tr,
                }, ensure_ascii=False))
                sys.exit(1)
        # 2026-11-25 陈正齐复核 FAIL⑤-b：verified 这一步没有判据 —— 执行者可以
        # `--status verified --verified-by <自己>` 拿到 rc=0 并落账（实测 TSK-DEL-REV541）。
        # 红线「闭环禁止自我核验」必须在这条路径上也生效。
        if args.status == "verified" and category in ("DEL", "GRV"):   # closed 走既有 C1–C5（line 393 已有 C4）
            _vby = str(getattr(args, "verified_by", "") or new_row.get("verified_by_ag") or "").strip()
            _owner = str(new_row.get("owner_seat") or current.get("owner_seat") or "").strip()
            _exec = str(new_row.get("executor_ag") or current.get("executor_ag") or "").strip()
            # ★★ 陈方瑟 2026-11-28 14:19（沙箱 TSK-DEL-9999 实测）：这条边**只认 --verified-by**，
            #   而同一条命令里 `--reviewer-msg`（核验人指派引用）完全不被采纳 ⇒ 干净 done 卡过不去，
            #   只能先手工预置 verified_by_ag 再核 —— 她给的指纹就是我自己的输出 `by_ag_source: "ledger"`。
            #   那等于把"第二席核验"开成只能从后门进：**台账先有名字，才核得动**，而"有名字但没人真核"
            #   正是今晚在查的那一族（0632/0343）。修法：**参数驱动**，与 --evidence-ref 对称——
            #   给了 --reviewer-msg 就解析出核验人；解析不出仍照旧拒（门不放宽，只是补上另一条合法输入）。
            if not _vby and str(getattr(args, "reviewer_msg", "") or "").strip():
                try:
                    _okr, _infor, _pr = _load_gate_module().channel_message(str(args.reviewer_msg))
                except Exception as _ex:
                    _okr, _infor, _pr = False, {}, ["解析失败：%s" % _ex]
                if _okr:
                    # ★ 陈方瑟 2026-11-29T02:10：多名字命中原来按名字集顺序取第一个 ⇒
                    #   「陈小七提到陈方弦」与「陈方弦提到陈小七」给出同一个答案 ⇒ 无法分辨谁核的，
                    #   而**合签**（两人都核过）在单值字段里被静默丢弃。现在：
                    #   唯一才落值；多个 ⇒ E_REVIEWER_AMBIGUOUS；裸扫无核验动词 ⇒ 不认。
                    # ★★★ 2026-11-30T00:2x（我复现陈方弦 apply 红时抓到的**第四处**）：
                    #   本行原读 `_infor["excerpt"]` —— 那是 **160 字的展示件**，而判据必须读 `text` 全文。
                    #   ⇒ 后果：我在 task-gate 里把三处落值点统一成 `_pick_reviewer` 之后，
                    #     **门禁判绿、写入器判红**，同一句话两个实现两个结论（陈方弦看到的 apply 红就是这个）。
                    #   这也解释了为什么"我修好了"和"他还是红"能同时成立：修的是我数过的那份实现。
                    #   ⇒ 判据：**同一判据跨件两份实现时，修一处等于没修**；要么共用函数，要么同一次改齐。
                    _cands = _load_gate_module()._match_reviewers(
                        _infor.get("text") or _infor.get("excerpt", ""))
                    _uniq = sorted({h["name"] for h in _cands})
                    _c0 = _load_gate_module()._pick_reviewer(_cands)
                    new_row["reviewer_candidates"] = _cands
                    if _c0:
                        _vby = _c0["name"]
                        new_row["verified_by_ag"] = _vby
                        new_row["verified_by_ag_source"] = "reviewer_msg"
                        new_row["verified_by_ag_match"] = {
                            "source": _c0["source"], "near_cue": _c0["near_cue"],
                            "cue": _c0["cue"], "start": _c0["start"]}
                    elif len(_uniq) > 1:
                        sys.stderr.write("[task-update] ⚠ E_REVIEWER_AMBIGUOUS: 命中多个席位 %s ⇒ 不落单一名字\n"
                                         % _uniq)
                    elif _c0 is not None:
                        sys.stderr.write("[task-update] ⚠ E_REVIEWER_BARE_SCAN_NO_CUE: 名字无核验动词相邻 ⇒ 不认\n")
                sys.stderr.write("[task-update] --reviewer-msg 解析核验人：%s\n"
                                 % (_vby or "失败（仍按 C4 拒；须补 --verified-by 或改用可解析的消息引用）"))
            if not _vby:
                _tr = _trace_rejection(args.id, 'CLOSURE_PREDICATE_FAILED',
                                       'C4 verified_by_ag 为空（须第二席核验）',
                                       [{"predicate": "C4", "detail": "verified_by_ag 为空"}],
                                       {"status": args.status, "executor": locals().get("_exec"), "owner": locals().get("_owner")})
                print(json.dumps({"success": False, "code": "CLOSURE_PREDICATE_FAILED",
                                  "message": "关单谓词未满足（C1–C5，缺一即拒）",
                                  "problems": ["C4 verified_by_ag 为空（须第二席核验）"],
                                  "rejected_trace": _tr},
                                 ensure_ascii=False))
                return 20
            if _vby in (v for v in (_owner, _exec) if v):
                _tr = _trace_rejection(args.id, 'CLOSURE_PREDICATE_FAILED',
                                       'C4 verified_by_ag == 执行者 ⇒ 自签闭环',
                                       [{"predicate": "C4", "detail": "自签（verified_by_ag == 执行者 %s）" % _vby}],
                                       {"status": args.status, "executor": locals().get("_exec"), "owner": locals().get("_owner"), "by": _vby})
                print(json.dumps({"success": False, "code": "CLOSURE_PREDICATE_FAILED",
                                  "message": "关单谓词未满足（C1–C5，缺一即拒）",
                                  "problems": [f"C4 verified_by_ag == 执行者（{_vby}）⇒ 自签闭环"],
                                  "rejected_trace": _tr},
                                 ensure_ascii=False))
                return 20
        # C1–C5 谓词（TSK-DEL-0499 后：任何 DEL/GRV 的非 supersede 关单都必经此处）
        if args.status == "closed" and category in ("DEL", "GRV") and not _supersede:
            # 2026-11-24 20:06（TSK-DEL-0518 实测缺陷）：这里原来传的是 `current`（**旧行**），
            # 而 --verified-by / --deliverables 是写进 new_row 的 ⇒ 本次命令给的 C4/C5 证据
            # **永远不参与判定**：--verified-by 给谁都报「verified_by_ag 为空」，
            # --deliverables 给多少都报「无 deliverables 证据」。
            # 后果：新单一律无法 closed（除非台账历史行里早就写过这两个字段）。
            # 修法不是放松判据，而是让**本次要写入的值**参与判定；C4 仍要求非空且 ≠ 执行者。
            _probe = dict(current)
            if getattr(args, "verified_by", ""):
                _probe["verified_by_ag"] = args.verified_by.strip()
            # TSK-DEC-0529=A：三条写侧通道都要参与探针，且探针用的必须是**写后的最终数组**
            # （new_row["deliverables"]）。此前只镜像 --deliverables 且自己重算一遍：
            # 走 replace/drop 时探针会拿旧数组判 C5 ⇒ 拿过期证据绿/红，等于判据没跑。
            if getattr(args, "_dl_written", False):
                _probe["deliverables"] = list(new_row.get("deliverables") or [])
            _res = closure_check(args.id, _probe, args)
            _bad = [(p, d) for p, ok, d in _res if not ok]
            sys.stderr.write("[closure] " + " ".join(f"{p}={'✅' if ok else '❌'}" for p, ok, _d in _res) + "\n")
            if _bad:
                _tr = _trace_rejection(args.id, 'CLOSURE_PREDICATE_FAILED',
                                       '关单谓词未满足（C1–C5，缺一即拒）',
                                       [{"predicate": p, "detail": d} for p, d in _bad],
                                       {"status": args.status, "passed": [p for p, ok, _d in _res if ok],
                                        "executor": locals().get("_exec"), "owner": locals().get("_owner")})
                print(json.dumps({"success": False, "code": "CLOSURE_PREDICATE_FAILED",
                                  "message": "关单谓词未满足（C1–C5，缺一即拒）",
                                  "failed": [{"predicate": p, "detail": d} for p, d in _bad],
                                  "rejected_trace": _tr},
                                 ensure_ascii=False))
                return 3
        if args.status == "closed" and not args.verify and not _supersede and category in ("DEL", "GRV"):
            _tr = _trace_rejection(args.id, 'MISSING_VERIFY',
                                   '关闭必须提供 --verify（验证说明）', [],
                                   {"status": args.status})
            print(json.dumps({
                "success": False,
                "message": "关闭必须提供 --verify（验证说明）",
                "rejected_trace": _tr,
            }, ensure_ascii=False))
            sys.exit(1)

        # 阻塞需要理由
        if args.status == "blocked" and not args.reason:
            print(json.dumps({
                "success": False,
                "message": "阻塞必须提供 --reason"
            }, ensure_ascii=False))
            sys.exit(1)

        # TSK-GRV-0345：写「上台/待裁」类状态前过六段判据（此前 0 校验，可绕过入口门）
        # 适用对象：裁决类卡（TSK-DEC-*）且目标状态属于台面态。
        if args.status in BOARD_STATUSES and str(args.id).startswith("TSK-DEC"):
            note_text = args.note if args.note is not None else current.get("note", "")
            six = _ruling_six.check(note_text)
            if not six["ok"]:
                _bits = []
                if six["missing"]:
                    _bits.append("缺 " + "、".join(six["missing"]))
                if six["empty"]:
                    _bits.append("有段但正文为空 " + "、".join(six["empty"]))
                _desc = "；".join(_bits)
                print(json.dumps({
                    "success": False,
                    "code": SIX_ERR_CODE,
                    "id": args.id,
                    "status": args.status,
                    "found_sections": six["found"],
                    "missing_sections": six["missing"],
                    "empty_sections": six["empty"],
                    "message": (f"{SIX_ERR_CODE}: {args.id} 六段不全（{len(six['found'])}/6）：{_desc}。"
                                f"六段=【问题】【背景】【描述】【根因】【措施】【决策建议】。"
                                f"已退回提交人补段后重提；不得以 {args.status} 状态上台。"),
                }, ensure_ascii=False))
                sys.exit(20)

        # 总裁 2026-11-21 裁定 A（TSK-DEC-0400 / CCB_UNRULED）：
        # blocked 一态同时表示「真阻塞」与「从未派单」⇒ 指标被自己抹平（107 条实证）。
        # 现：写 blocked 必须带原因前缀，盘点脚本按前缀分流三张表。
        if args.status == "blocked":
            _PREFIXES = ("NODISPATCH:", "WAITSEAT:", "WAITEXTERNAL:")
            _rsn = str(args.reason or "").strip()
            if not _rsn.upper().startswith(_PREFIXES):
                print(json.dumps({
                    "success": False, "code": "E_BLOCKED_NO_PREFIX",
                    "message": "blocked 必须写明原因前缀（总裁 TSK-DEC-0400 裁定A）",
                    "allowed_prefixes": list(_PREFIXES),
                    "hint": "NODISPATCH:=从未派单 / WAITSEAT:=等席位交付 / WAITEXTERNAL:=等外部条件；"
                            "例：--reason 'NODISPATCH: 建单后无 dispatcher 签名'",
                    "got": _rsn[:60],
                }, ensure_ascii=False))
                sys.exit(21)

        # 校验流转合法性
        # 总裁 2026-11-21 裁定 A（TSK-DEC-0400）配套：存量 blocked 单补原因前缀属"同态重写"
        # （blocked → blocked，只改 revert_reason，不动状态/owner/title）。
        # 不放开这一条，107 条真正要修的存量恰好是改不了的那批。
        # TSK-DEL-0448 修：已回台但 ruling 还挂 decided 的卡，允许一次显式修复。
        _rerule_fix = bool(getattr(args, "rerule_fix", False))
        if _rerule_fix:
            if not (from_status == "pending" and args.status == "pending"):
                print(json.dumps({"success": False, "code": "E_RERULE_FIX_INVALID",
                                  "message": "--rerule-fix 只适用于 pending → pending 的残留修复；当前 %s → %s" % (
                                      from_status, args.status)}, ensure_ascii=False))
                sys.exit(24)
            if not str(args.reason or "").strip():
                print(json.dumps({"success": False, "code": "E_RERULE_FIX_REASON_REQUIRED",
                                  "message": "--rerule-fix 必须带 --reason"}, ensure_ascii=False))
                sys.exit(24)
            _rl = current.get("ruling")
            if not isinstance(_rl, dict) or _rl.get("status") != "decided":
                print(json.dumps({"success": False, "code": "E_RERULE_FIX_NOOP",
                                  "message": "--rerule-fix 仅用于 ruling.status=decided 的 pending 卡"}, ensure_ascii=False))
                sys.exit(24)

        _same_state_rewrite = (args.status == from_status == "blocked") or _rerule_fix
        if _same_state_rewrite and not str(args.reason or "").strip():
            print(json.dumps({"success": False, "code": "E_REWRITE_NO_REASON",
                              "message": "同态重写必须带 --reason（前缀原因），否则视为空改"},
                             ensure_ascii=False))
            sys.exit(22)

        # TSK-DEL-0448：DEC ruled→pending 是受控重裁边，不允许裸流转。
        # 只有显式 --rerule + --reason 才放行；原 ruling 不在这里改写，只追加新行。
        _is_rerule = (from_status == "ruled" and args.status == "pending")
        if getattr(args, "rerule", False) and not _is_rerule:
            print(json.dumps({"success": False, "code": "E_RERULE_INVALID",
                              "message": "--rerule 只适用于 ruled → pending 重裁；当前 %s → %s" % (
                                  from_status, args.status)}, ensure_ascii=False))
            sys.exit(23)
        if _is_rerule:
            if not getattr(args, "rerule", False):
                print(json.dumps({"success": False, "code": "E_RERULE_FLAG_REQUIRED",
                                  "message": "ruled → pending 必须显式带 --rerule（重裁）；裸流转一律拒绝"},
                                 ensure_ascii=False))
                sys.exit(23)
            if not str(args.reason or "").strip():
                print(json.dumps({"success": False, "code": "E_RERULE_REASON_REQUIRED",
                                  "message": "重裁必须带 --reason 写明依据（如 0385=A）"},
                                 ensure_ascii=False))
                sys.exit(23)

        ok, msg = (True, "") if _same_state_rewrite else validate_transition(category, from_status, args.status)
        if not ok:
            print(json.dumps({"success": False, "message": msg}, ensure_ascii=False))
            sys.exit(1)

        # === 任务闭环确定性门禁 v1（②③⑤ + 状态机）===
        if task_gate is not None and not _same_state_rewrite:
            g = task_gate.check(
                args.id, args.status,
                confirm_msg=args.confirm_msg,
                evidence_refs=args.evidence_ref,
                president_action_id=args.president_action,
                reviewer_msg=args.reviewer_msg,
                reason_msg=args.reason_msg,
                rows=[dict(current)], path=REGISTRY,
                superseded_by=args.superseded_by, note=args.note or args.reason or "")
            if not g.get("ok"):
                # ★★ 陈方瑟 2026-11-29T03:42 §五：分层捕获之后，**外层码必须能区分"预期"与"内部"**，
                #   否则分层只活在日志里，不活在机读字段里。
                #   此前：AC 形状不支持 ⇒ 裸 Traceback（rc=1，无码）；修好捕获后若只留 TASK_GATE_BLOCKED，
                #   消费端仍会把它读成"门禁拒绝"（=内容不合格），而真相是"判不了"（=改卡）。
                #   ⇒ 顶层显式给 code_kind + undecidable + inner_codes。
                _und = bool(g.get("undecidable"))
                _inner = [c for c in (g.get("undecidable_codes") or []) if c]
                print(json.dumps({
                    "success": False,
                    "code": "E_GATE_UNJUDGEABLE" if _und else "TASK_GATE_BLOCKED",
                    "code_kind": "expected" if _und else "rejected",
                    "undecidable": _und,
                    **({"inner_codes": _inner} if _inner else {}),
                    "message": ("门禁无法判定（卡上字段形状不支持，非内容不合格）: %s → %s"
                                if _und else "任务闭环门禁拒绝: %s → %s") % (from_status, args.status),
                    "problems": g.get("problems"),
                    "hint": ("把 shape 不支持的字段改成 str / list / 缺键后重跑（改卡后须重签）" if _und else
                             "按提示补系统信道引用：--confirm-msg <session:seq> / --evidence-ref <kind:id> / --president-action <id> / --reviewer-msg <session:seq>"),
                    "gate": g.get("gate")}, ensure_ascii=False))
                sys.exit(20)
            if g.get("applied"):
                new_row.setdefault("gate_applied", {}).update(g["applied"])
                # ★ 我（DP）2026-11-28 14:12 实测：这一层是**白名单**，不在名单里的 applied 键
                #   只沉到 gate_applied，行级读不到。给 task-gate 补了 verification 之后，
                #   它确实写进了 gate_applied.verification，而 `row["verification"]` 仍是 None ——
                #   「记了」与「按名字查得到」又一次不是同一件事（同 evidence_ref 那一族）。
                for k in ("confirm", "evidence", "president_confirmed", "verified_by_ag", "reason",
                          "verification",
                          # GOV-16：原用例由继任单承接，只标 superseded_cases，不写 cases_checked/ok
                          "superseded_by", "superseded_cases", "supersede_ruling"):
                    if k in g["applied"]:
                        new_row[k] = g["applied"][k]
                if g.get("affects_president"):
                    new_row["affects_president"] = True
                # ★ 已撤（VP 2026-11-28 14:45 裁定，陈方弦给了行号）：
                #   原先这里把 evidence[0] 派生成兼容字段 `evidence_ref`，等于**在写侧替读侧做决定** ——
                #   读侧的问题（有人只读 evidence_ref 就判"没证据"）应该在读侧修成"复数读"，
                #   而不是让写侧多写一个永远只等于第 0 条的影子字段：
                #   ①影子字段一旦存在就被当权威（第二真源）；②它只等于 evidence[0]，第 2 条起看不见；
                #   ③"死字段保持 None"是更诚实的形状 —— 查 evidence_ref 是 None 就知道该去读 evidence[]。
                #   ⇒ 按裁定删除本块，evidence_ref 保持恒 None（不改 evidence[] 真源）。
        new_row["status"] = args.status
        if _same_state_rewrite:
            new_row["same_state_rewrite"] = True
        if _rerule_fix:
            new_row["ruling"] = {"status": "pending"}
            new_row["rerule_fix_reason"] = str(args.reason or "").strip()
            new_row["rerule_fix_at"] = now_iso()
            new_row["rerule_fix_by"] = _actor_fields()["by"]
        if _is_rerule:
            # append-only：旧行的 ruling 原样留在历史；新行只加“从哪来回哪去”的凭据字段
            new_row["rerule_from"] = from_status
            new_row["rerule_reason"] = str(args.reason or "").strip()
            new_row["rerule_at"] = now_iso()
            new_row["rerule_by"] = _actor_fields()["by"]
            # 回台后 ruling 不能还挂 decided，否则 is_pending_dec/工作台会当已裁不显示；
            # 旧行的原 ruling 原样留在历史，新行只保留“待裁”状态。
            new_row["ruling"] = {"status": "pending"}
            # 重裁上台必须六段齐全：允许本次补齐的 note 随新行落盘（历史行仍原样）
            if args.note:
                new_row["note"] = args.note
        # 2026-11-21 修③：字段保持性守卫。写过一次就丢的字段（created_ts 已有 120 张单中过招，
        # 丢在 2026-10-31 的旧写手）必须在这里拦住，否则 0402 强制 created_ts 的第一天就有单因改状态而丢字段。
        # ★ 陈方弦 2026-11-28 14:35（§9.46 ③）：`note` 也必须进保持性守卫。
        #   他那张 0465 的 row1 就是"note 从 1722 字变成 None"的实证 —— 那一行没有任何从业路径能解释，
        #   说明存在一条**不经过 --note 的写路径**会把 note 丢掉（正是本守卫要拦的"字段静默消失"）。
        #   ⇒ 保持性守卫名单补 note：任何路径丢了 note ⇒ E_FIELD_LOST，中止写入。
        for _keep in ("created_ts", "dispatcher", "owner_seat", "dedup_key", "acceptance_criteria", "note"):
            if current.get(_keep) and not new_row.get(_keep):
                # ★ 2026-11-28T21:43（pyflakes 抓到）：`_j` 从未定义过 ⇒ 真到"丢字段"那一刻会抛
                #   NameError 而不是 E_FIELD_LOST：**守卫本身会崩，于是守卫永远抓不到它该抓的东西**。
                raise SystemExit(json.dumps({"success": False, "code": "E_FIELD_LOST",
                    "message": f"内部错误：更新会丢掉字段 {_keep}（{current.get(_keep)!r}）。已中止写入。"},
                    ensure_ascii=False))
        # 2026-11-21 修②（VP 实测 0415 发现）：revert_reason 的写入原先挂在「同态重写」分支里，
        # 普通流转 open→blocked 不进那个分支 ⇒ --reason 只落 change_history，
        # 盘点脚本按 revert_reason 前缀分流时看不见 ⇒ G2 只对新写生效、对存量无效。
        # 改为：只要目标是 blocked，就写 revert_reason（前缀门校验的字段与落盘字段从此同一根线）。
        if args.status == "blocked":
            # TSK-DEL-0494 观测（VP 2026-11-24 04:5x）：--reason 只落 revert_reason，
            # 顶层 reason 恒空 ⇒ 任何按 reason 读阻塞理由的消费者都显示「无理由阻塞」。
            # 与 0498 的 [?] 同族：数据在，但不在大家读的那个键上。
            # 处置：两个键都写同一段文本（revert_reason 保前缀门校验，reason 保读侧）。
            _blk_reason = str(args.reason or "").strip()
            new_row["revert_reason"] = _blk_reason
            new_row["reason"] = _blk_reason
            new_row["revert_by"] = _actor_fields()["by"]
        # 陈方弦 2026-11-26 13:52 实测：台账 1325 个相邻行对里 **243 对（18.3%）自称
        # `action=status_change` 而 status 逐字段未变**（其中纯空写 4 对）。
        # 根因就是下面这一行**写死常量**：注释说"值取状态流转，便于按 action 重放"，
        # 但它不取、它写死 ⇒ **按 action 重放会在 243 对上推错状态**。
        # 同族：task-gate.py:480 `superseded_cases = 1`（两次 supersede 也是 1）。
        # 判據：一个字段名若能把 18.3% 的行说成另一件事，它不是判据，是噪声源。
        # 修法（只改写入侧，历史行不动 —— 台账 append-only）：
        #   status 真变 ⇒ status_change；status 没变但有别的字段变 ⇒ field_update（并列出变了的字段）
        # `by`/`ev` 是**写者出处**（by=task-update / ev=update），每次写都重写，不算"内容变化"
        _derived = {"updated_ts", "updated_by", "change_history", "by", "ev"}
        _changed = sorted(k for k in set(new_row) | set(current)
                          if k not in _derived and new_row.get(k) != current.get(k))
        _action = "status_change" if from_status != args.status else (
            "field_update" if _changed else "no_op")
        # ★ TSK-DEL-0954/T2（CCB-20261210 §1.2.2②）：状态边值门。
        #   status_change 边 from 须 ∈ VALID_STATUSES[category]（to 已在 :2073 校验；
        #   from≠to 由 _action 推导保证，ledger_row 形状门双保险）。
        #   遗留状态卡（执行日实测 78 张 rejected/pending_president 等，名单见
        #   closure-fields-disposition.jsonl）被本门拒流转 ⇒ 先修状态再流转。
        #   门只管新写、不追溯存量（append-only）。判据：tools/_test-status-edge-validation.py。
        try:
            from ledger_row import check_status_edge as _cse
        except ImportError:
            _cse = None
        if _cse is not None:
            _edge_err = _cse(_action, from_status, args.status,
                             VALID_STATUSES.get(category, set()))
            if _edge_err:
                print(json.dumps({"success": False, "code": "E_BAD_STATUS_EDGE",
                                  "message": "拒绝写入：%s（CCB-20261210 §1.2.2② 边校验）。"
                                             "遗留/损坏状态走处置清单修复路径，不得带病流转。" % _edge_err},
                                 ensure_ascii=False))
                sys.exit(27)
        new_row["change_history"].append({
            "action": _action,
            "from": from_status,
            "to": args.status,
            **({"changed": _changed} if _action == "field_update" else {}),
            # ★ TSK-DEL-0954/T3（CCB-20261210 §1.2.5，commit=d1c41ee0）：边 ts 与 updated_ts 同钟
            #   （先例：field_set 审计行）。旧写入侧双钟：updated_ts 与本边 ts 各自 now_iso() ⇒
            #   秒级系统偏差（实证 TSK-DEL-0899：closed_ts=01:07:11 vs 末条边 01:07:22，差 11s）
            #   ⇒ CL-01 串相等判据对旧写入侧不可满足。修后 closed_ts==边 ts 构造性成立。
            "ts": new_row.get("updated_ts") or now_iso(),
            **_actor_fields(),
            "reason": args.reason or args.verify or args.note or "",
            **({"mode": "supersede", "superseded_by": args.superseded_by}
               if _supersede else {}),
            **({"mode": "rerule", "rerule_from": from_status,
                "rerule_reason": str(args.reason or "").strip()}
               if _is_rerule else {}),
            **({"mode": "rerule_fix", "rerule_fix_reason": str(args.reason or "").strip()}
               if _rerule_fix else {}),
        })

    # 指派
    if args.owner:
        new_row["owner_seat"] = args.owner
        # TSK-DEL-0750 死旗修复：主 --owner 路径同样要置 owner_is_default=False，
        # 否则归属门（:2051）读 current 的死旗，--owner 之后推进执行态仍被 E_OWNER_UNRESOLVED 拦。
        # 占位值 owner_unresolved 不算真实席（门也读 seat 值），不清旗。
        if str(args.owner).strip() != "owner_unresolved":
            new_row["owner_is_default"] = False
        new_row["change_history"].append({
            "action": "assign",
            "to": args.owner,
            "ts": now_iso(),
            **_actor_fields("assign"),
        })

    # 备注
    # ★ 陈方弦 2026-11-28 12:32 洞二：`--status done --note "…"` 的 note **静默丢弃**（原条件是
    #   `if args.note and not args.status:`）。他的实测：卡片 note 仍是旧的那条、change_history 里
    #   只有 status_change 没有 note 条目，他 12:32:29 又单独跑了一次 --note 才补上。
    #   他的判词：「若我没回查，这张卡就会以『没有任何关单说明』的形状 done。」
    #   ⇒ 这是今晚反复出现的形态：**动作成功了，但解释没跟上**；而门禁只看 status ⇒ 它不会红。
    #   修法：只要传了 --note 就落盘（带不带 --status 都一样），并在两者同传时明确打一行。
    # ★★ 2026-11-29T03:12（0679 AC② 负控实测出的洞）：argparse 把 `--note ''` 与"没传 --note"
    #   都变成 `""`，两者在 `args` 上**完全同形** ⇒ 这道门必须问**原始命令行**，不能问 args。
    #   实测后果：`--note '' --note-clear-reason 理由` 曾 rc=0 报「已更新」而 note 一个字没动
    #   （放行路径什么都没做却报成功 —— 与 1393「假成功让监控变好看」同形）。
    # ★ 2026-12-02 08:45 陈小九/VP 实测（同族第 2 次，与上面 --note '' 同形）：
    #   `--note-append '…'` **单独使用时整块不执行** —— 因为 args.note 为 None 且 _note_given 只认 --note，
    #   ⇒ 走到文件末尾 rc=0、输出 success:true、updated_ts 前进，而 note 一个字没变。
    #   实证：TSK-DEL-0811 的 1424 字 note 未变，我据此差点向两席报告「验收意见已落台账」。
    #   ⇒ 与 --evidence-ref 的处置同口径（L2939 已改 rc=21 拒收）：**声明要写就必须写，写不了必须报错**。
    #   修：_note_given 同时认 --note-append；只给 --note-append 而无 --note 时，
    #       落到下方 E_NOTE_CLEAR 分支（旧 note 非空 + 新内容为空 ⇒ 拒写并说明缺什么）。
    _note_given = any(str(x) == "--note" or str(x).startswith("--note=")
                      or str(x) == "--note-append" or str(x).startswith("--note-append=")
                      for x in sys.argv[1:])
    if args.note or _note_given:
        # 0341②（TSK-GRV-0341）：裁决卡（DEC）写 note 必须过 V2 判据
        # （六要素【问题】【背景】【描述】【根因】【措施】【决策建议】+ 每选项「选完会发生什么」+执行人 + 不裁会怎样）。
        # 历史修复允许多次写至合格（每次写都校验），不设旁路。
        if str(current.get("category") or "") == "DEC":
            try:
                if SW_ROOT not in sys.path:
                    sys.path.insert(0, SW_ROOT)  # TSK-DEL-0975：软件根
                from tools.rul_item_gate import check_note  # type: ignore
            except Exception:
                from rul_item_gate import check_note  # type: ignore
            _res = check_note(args.note)
            if not _res.get("ok"):
                print(json.dumps({
                    "success": False,
                    "code": "RUL_V2_REJECTED",
                    "message": "裁决卡 note 不合格（V2：六要素 + 每选项三件套 + 不裁会怎样）",
                    "problems": _res.get("problems", []),
                }, ensure_ascii=False))
                # TSK-DEL-0352：拒绝必须让进程退出码≠0，否则调用方只看 rc 会把「被拒」当成功
                sys.exit(1)
        # ★★ 陈方弦 2026-11-28 14:35（§9.46，他落 21c4f0c5）：**note 是覆盖写，acceptance_criteria 是追加写**。
        #   他拿 TSK-DEC-0465 实证：同一张卡 note 1722 字 → **None** → 374 字，row2 与 row0 相似度 **0.02**
        #   —— 不是追加、不是保留，是另一种内容；而"下一次"极可能只是为了补一句进展，
        #   没人会想到那句话顺手抹掉了跨卡关联（"我方卡面 → 0465"与"0465 → 0674"两条互引就在 note 里）。
        #   危害形态：半年后审计看到"关联缺失"，会判「当初就没建立」；而事实是「建立过，被覆盖了」。
        #   判词（他的）：**一个字段能不能承载证据，不取决于它写得下多少字，
        #   取决于它下一次被写时会不会把上一次吞掉。**
        # ⇒ 本件做三件事（都不改语义，只让"吞掉"这件事不可静默）：
        #   ① 从有到 None/空 ⇒ **拒写**（E_NOTE_CLEAR），除非 --note-clear-reason 明确给出理由；
        #   ② 覆盖且内容不同 ⇒ 先落一条 change_history(action=note_overwritten)，带旧长度/旧 sha8/
        #      **以及旧 note 里有、新 note 里没有的卡号（lost_refs）** —— 被抹掉的关联必须点名；
        #   ③ stderr 打一行警告（含 lost_refs），别让"覆盖"只在库里可见。
        _prev_note = current.get("note")
        _prev_note_s = _prev_note if isinstance(_prev_note, str) else ""
        _new_note_s = str(args.note or "")
        if args.note_append and _prev_note_s.strip() and _new_note_s.strip():
            # 追加语义：旧 note 原样保留 + 新段接在后面 ⇒ 不丢字。
            # ★ 必须在下游算 lost_refs/lost_chars **之前**合成，否则会拿"增量段"去比旧 note，
            #   把旧 note 里每个卡号都报成"消失"（我第一版就这么假红了一次）。
            _new_note_s = _prev_note_s.rstrip() + "\n\n" + _new_note_s.strip()
            args.note = _new_note_s
        # ★ 2026-11-29T03:12（0679 AC② 负控实测）：`--note ''`（显式空串）目前是**静默空转** ——
        #   rc=0、输出「已更新」，而 note 一个字没变。用户以为"清空成功"，实际是"没执行"。
        #   ⇒ 跳过必须点名：显式给了空串且旧 note 非空 ⇒ 明确说清"这次什么都没写"并给放行路径。
        # ★ 2026-12-02 09:05 陈克劳（独立审计席）实测补漏 —— 这是上面那条的**空集分支**：
        #   `--note-append` 单独用（不配 --note）时：
        #     · note 非空 ⇒ 落到下面 E_NOTE_CLEAR（我 08:45 修的那条）
        #     · **note 为空 ⇒ 下面这个 if 因 _prev_note_s 为空而整条不触发**
        #       ⇒ rc=0 / success:true / 台账只多一行 / note 仍为空 ⇒ **空转成功**
        #   最小复现（他的沙箱）：复制 TSK-GRV-0369 单行（note=None）到 /tmp
        #     python3 tools/task-update.py --id TSK-GRV-0369 --note-append
        #     ⇒ rc=0 {"success": true, "message": "已更新"}，note 仍为空
        #   我先前只测了「note 非空」那种，所以修完 A/B 两路仍漏第三路（C 路）。
        #   修：--note-append 而无 --note 内容，无论旧 note 空不空，一律按用法错拒写。
        if getattr(args, "note_append", False) and not _new_note_s.strip():
            print(json.dumps({
                "success": False, "code": "E_NOTE_APPEND_NEEDS_NOTE",
                "message": "--note-append 需要配合 --note 使用：--note-append 是开关（不取值），"
                           "要追加的内容由 --note 给出。本次只给了开关、没给内容 ⇒ 什么都没写。",
                "detail": "旧 note %d 字。正确用法：--note '<要追加的文本>' --note-append" % len(_prev_note_s),
            }, ensure_ascii=False))
            sys.exit(1)
        if _prev_note_s.strip() and not _new_note_s.strip():
            if not str(getattr(args, "note_clear_reason", "") or "").strip():
                print(json.dumps({
                    "success": False, "code": "E_NOTE_CLEAR",
                    "message": "拒绝把非空 note 清空：note 是覆盖写字段，清空会让此前的约定/互引/证据**不可追**",
                    "detail": "旧 note %d 字。确需清空请给 --note-clear-reason（会被记进 change_history）"
                              % len(_prev_note_s)}, ensure_ascii=False))
                sys.exit(1)
        if _prev_note_s.strip() and _new_note_s.strip() and _prev_note_s != _new_note_s \
                and not getattr(args, "note_append", False):
            import hashlib as _hl
            import re as _re
            _old_ids = set(_re.findall(r"(?:TSK|RUL)-[A-Za-z0-9-]*\d+", _prev_note_s))
            _new_ids = set(_re.findall(r"(?:TSK|RUL)-[A-Za-z0-9-]*\d+", _new_note_s))
            _lost_raw = sorted(_old_ids - _new_ids)
            # ★ VP 898（2026-11-28 16:12）：**它数的是字符串，不是引用。**
            #   VP 把 `TSK-DEL-0674` 缩写写成 `0674`，本件就判他"抹掉了一个卡号"——
            #   而缩写是一种合法写法。**假红比漏报贵（888）：它让人开始不信真红。**
            #   修法：全 id 消失时，看它的**裸数字**是否在新 note 里单独出现；
            #        且该数字在（旧∪新）id 集合里**唯一**（不唯一就没有分辨力，不许算作保留）。
            _all_ids = _old_ids | _new_ids
            _num2ids = {}
            for _i in _all_ids:
                _m = _re.search(r"(\d+)$", _i)
                if _m:
                    _num2ids.setdefault(_m.group(1), set()).add(_i)
            _abbrev, _lost = [], []
            for _i in _lost_raw:
                _m = _re.search(r"(\d+)$", _i)
                _num = _m.group(1) if _m else ""
                # 唯一性：这个数字只对应这一个 id（否则 "06xx" 可能是好几张卡）
                _uniq = bool(_num) and len(_num2ids.get(_num, ())) == 1
                # 裸数字单独出现：前后不能紧贴别的数字/连字符（`TSK-DEL-0674` 里的 0674 不算"缩写"）
                _bare = bool(_num) and _re.search(r"(?<![\d\-])" + _re.escape(_num) + r"(?![\d])",
                                                  _new_note_s) is not None
                if _uniq and _bare:
                    _abbrev.append(_i)     # 缩写保留：不是丢失，但要留痕，别让它悄悄消失
                else:
                    _lost.append(_i)
            # ★ TSK-DEL-0683 AC3/AC4：量化"吞掉多少"，默认拒写。
            _lost_chars = max(0, len(_prev_note_s) - len(_new_note_s))
            if _lost_chars > 0 and not args.note_append and not args.force_overwrite_note:
                # ★ VP 20:16：「『拒写』本身必须可观测 —— rc≠0 且 stderr 给码，不许静默成功」。
                #   此前码只在 stdout 的 JSON 里；把 stdout 丢掉的调用方就看不到"这是拒绝还是没做"。
                print("[task-update] E_NOTE_LOSS 拒写 note：会丢 %d 字（from_len=%d → to_len=%d）；"
                      "放行方式 --note-append / --force-overwrite-note"
                      % (max(0, len(_prev_note_s) - len(_new_note_s)),
                         len(_prev_note_s), len(_new_note_s)), file=sys.stderr)
                print(json.dumps({
                    "success": False, "code": "E_NOTE_LOSS",
                    "message": "拒绝覆盖写 note：本次会丢掉 %d 字（旧 %d → 新 %d）"
                               % (_lost_chars, len(_prev_note_s), len(_new_note_s)),
                    "lost_chars": _lost_chars, "old_len": len(_prev_note_s), "new_len": len(_new_note_s),
                    "lost_refs_preview": _lost[:8],
                    "detail": "三种放行方式：①--note-append 追加（不丢字，最常见）"
                              "②--force-overwrite-note 明知会丢字仍覆盖（记 change_history）"
                              "③先用 tools/note-segment-diff.py 看丢了什么"}, ensure_ascii=False))
                sys.exit(1)
            _ch = list(new_row.get("change_history") or [])
            # ★ VP 20:16 裁定 AC① v2 的字段名是 `from_len` / `to_len`（他给的口径），
            #   而本件此前写的是 `old_len` / `new_len`（0679 AC v3 的写法）。
            #   ⇒ **两个名字都写**：旧名保留（已有判据/消费者在读，改名=丢历史），新名同值。
            #   「一处算、两处用」：值只算一次，名字多写一份并注明哪个是正本（VP v2 为正本）。
            _ch.append({"action": "note_overwritten", "ts": now_iso(), **_actor_fields("note"),
                        "old_len": len(_prev_note_s), "new_len": len(_new_note_s),
                        "from_len": len(_prev_note_s), "to_len": len(_new_note_s),
                        "lost_chars": _lost_chars,
                        "mode": ("append" if args.note_append else
                                 ("force_overwrite" if args.force_overwrite_note else "overwrite")),
                        "old_sha8": _hl.sha256(_prev_note_s.encode("utf-8")).hexdigest()[:8],
                        "lost_refs": _lost,
                        "kept_by_abbrev": _abbrev,
                        "note": "覆盖写：旧 note 只在历史行里；被抹掉的卡号见 lost_refs；"
                                "缩写保留（全id消失但裸数字在）见 kept_by_abbrev"})
            new_row["change_history"] = _ch
            if _lost:
                print("[task-update] ⚠️ note 覆盖写：**丢 %d 字**（旧 %d → 新 %d），且旧 note 里有 %d 个卡号"
                      "在新 note 中消失（%s）；已记 change_history(action=note_overwritten)"
                      % (_lost_chars, len(_prev_note_s), len(_new_note_s), len(_lost), ", ".join(_lost[:8])),
                      file=sys.stderr)
            if _abbrev:
                # ★ 不报警，但要**说出来**：读者得知道"这张卡是被缩写了，不是被删了"
                print("[task-update] ℹ️ note 覆盖写：%d 个卡号以裸数字形式保留（缩写，不算丢失）：%s"
                      % (len(_abbrev), ", ".join(_abbrev[:8])), file=sys.stderr)
        _is_clear = bool(_prev_note_s.strip()) and not _new_note_s.strip() and _note_given
        new_row["note"] = ("" if _is_clear else args.note)
        if _is_clear:
            # ★ 放行路径必须**真的清空**：此前 `--note '' --note-clear-reason X` 会走到这里但不写，
            #   因为 `new_row["note"] = args.note` 拿到的是空串（falsy 时代码另有分支）⇒ 报成功而没写。
            _hc = list(new_row.get("change_history") or [])
            _hc.append({"action": "note_cleared", "ts": now_iso(), **_actor_fields("note"),
                        "old_len": len(_prev_note_s),
                        "old_sha8": __import__("hashlib").sha256(
                            _prev_note_s.encode("utf-8")).hexdigest()[:8],
                        "reason": str(getattr(args, "note_clear_reason", ""))[:200]})
            new_row["change_history"] = _hc
            print("[task-update] ⚠️ 非空 note 已被**清空**（旧 %d 字）；已在 change_history 记 action=note_cleared"
                  % len(_prev_note_s), file=sys.stderr)
        if args.status:
            print("[task-update] note 已随状态流转一同落盘（--status %s + --note，两者都生效）"
                  % args.status, file=sys.stderr)
        # TSK-DEL-0524 AC⑤：--note 只改 note、不落 change_history ⇒ 台账行变了却无人可追
        # （实测：TSK-DEL-0524 自己的 02:05:51 那行就是这样写的，by_session 无处可查）。
        # 现在补一条 note 留痕，带 actor 三字段（与 status_change 同一套 _actor_fields）。
        _h = list(new_row.get("change_history") or [])
        _h.append({"action": "note", "ts": now_iso(), **_actor_fields("note"),
                   "reason": str(args.note)[:120]})
        new_row["change_history"] = _h

    # 2026-11-28：修依赖指针通道（--blocked-by）
    # 背景：TSK-DES/WBS 建单时把 blocked_by 写成「期望单号」，task-register 会按序重编号 ⇒
    # W1–W7 七张卡的 blocked_by 全部指向不存在的 TSK-DEL-0655…0662（悬空 9 处）。
    # 此前没有任何工具能改，只能靠 note 文本描述依赖 ⇒ 依赖关系事实上不参与调度。
    if args.blocked_by:
        try:
            _ALL_IDS = {str(r.get("id")) for r in load_registry() if isinstance(r, dict) and r.get("id")}
        except Exception:
            _ALL_IDS = set()

        _ids = []
        for _b in args.blocked_by:
            _b = str(_b).strip()
            if not _b:
                continue
            if _b == str(current.get("id")):
                print(json.dumps({"success": False, "code": "E_SELF_DEPENDENCY",
                                  "message": f"不能依赖自己: {_b}"}, ensure_ascii=False))
                return 1
            if _b not in _ALL_IDS:
                print(json.dumps({"success": False, "code": "E_BLOCKED_TARGET_MISSING",
                                  "message": f"依赖目标不存在: {_b}",
                                  "hint": "先确认单号（建单器可能重编号）；不要写期望值"},
                                 ensure_ascii=False))
                return 1
            _ids.append(_b)
        new_row["blocked_by"] = _ids
        print(f"[blocked-by] {current.get('id')} ← {_ids or '（清空）'}")

    # 2026-11-24 19:46：补 test_cases 通道（不改状态、不碰其它字段）
    # 背景：TSK-DEL-0518 建单漏了 test_cases ⇒ task-sign 直接 rc=20 E_INTENT_INCOMPLETE，
    # 而 task-update/build 都没有入口补，只能重开单（0519 就是重开的那张）。
    # 这里的口径：只**追加**验收用例，去重合并，绝不覆盖已有（台账 append-only 精神）。
    # 2026-11-28 DP（陈方弦 09:3x 拒绝重写 0632 用例时提的接口缺一格）：
    #   `--test-cases` 只追加不替换 ⇒ 写错的验收用例在结构上无法撤销；判据按 index 逐条判，
    #   于是死条目永久在位，而每条又要求 evidence_ref —— 它给不出。
    # 这里补两条通道，都是**显式**动作（必须给 --reason，都落 intent_changed 审计行）：
    #   --test-cases-replace 整份覆盖（写完 len == 传入条数）
    #   --test-cases-drop    按 0 基 index 删除（未命中 ⇒ 拒写，不静默跳过）
    if args.test_cases_replace or args.test_cases_drop:
        _cur = [str(x) for x in (current.get("test_cases") or [])] if not isinstance(current.get("test_cases"), str) \
            else _lf.append_case(current.get("test_cases"), [])[0]
        if args.test_cases_replace:
            # ★ 2026-12-02 04:5x（陈正齐 P0-D 的下一层）：本入口原先把每条用例强制 str()，
            #   于是传 JSON 对象也会被存成"字符串里包着 JSON" ⇒ 结构化了但仍是 str：
            #   `--check-case i` 勾的是 test_cases[i]，而 P0-D 说"五条判据要能逐条勾" ⇒ 必须真的是 dict。
            #   规则：单条若是 JSON **对象**字面量 ⇒ 解析成 dict 存；若是 JSON 数组 ⇒ 仍拒（E_CASES_NESTED）。
            _new_cases = []
            for _x in args.test_cases_replace:
                _sx = str(_x).strip()
                if _sx.startswith("{") and _sx.endswith("}"):
                    try:
                        _obj = json.loads(_sx)
                        if isinstance(_obj, dict):
                            _new_cases.append(_obj)
                            continue
                    except Exception:
                        pass
                _new_cases.append(str(_x))
            # 2026-11-28 13:47 事故（TSK-DEL-0634）：有人把整份用例写成一段 JSON 传给单条 --test-cases-replace，
            # 结果 test_cases 变成 **1 条**、内容是 `["TC1…","TC2…","TC3…"]` 这一整串 ⇒
            # len(test_cases)=1，而 task-intent 按 index 逐条判 ⇒ E_CASES_COVERAGE_GAP / E_CASES_STALE 全乱。
            # 只追加不替换的通道没法撤销，所以坏值进了台账只能再改一次（又把双方签名作废一次）。
            # 判据：单条用例若是「JSON 数组字面量」⇒ 拒写（不是猜着帮人拆，猜错等于替他重写意图）。
            _nested = []
            for _c in _new_cases:
                if isinstance(_c, dict):      # 结构化用例（2026-12-02 起支持）本身不是嵌套数组风险
                    continue
                _st = str(_c).strip()
                if _st.startswith("[") and _st.endswith("]"):
                    try:
                        if isinstance(json.loads(_st), list):
                            _nested.append(str(_c)[:40])
                    except Exception:
                        pass
            if _nested:
                print(json.dumps({"success": False, "code": "E_CASES_NESTED",
                                  "message": "单条用例不能是 JSON 数组字面量（会被算成 1 条用例）；"
                                             "多条请重复传 --test-cases-replace，每条一次",
                                  "offending": _nested}, ensure_ascii=False))
                return 2
        else:
            _new_cases = list(_cur)
        if args.test_cases_drop:
            _bad = [i for i in args.test_cases_drop if i < 0 or i >= len(_new_cases)]
            if _bad:
                print(json.dumps({"success": False, "code": "E_DROP_INDEX_OUT_OF_RANGE",
                                  "message": "要删的用例 index 越界：%s（当前 %d 条）" % (_bad, len(_new_cases)),
                                  "hint": "先 --show 看 0 基 index，再删；不做静默跳过。"}, ensure_ascii=False))
                sys.exit(28)
            for i in sorted(set(args.test_cases_drop), reverse=True):
                _new_cases.pop(i)
        _reason_tc = (str(getattr(args, "reason", "") or "").strip()
                      or str(getattr(args, "reason_msg", "") or "").strip())
        if not _reason_tc:
            print(json.dumps({"success": False, "code": "E_REASON_REQUIRED",
                              "message": "覆盖/删除验收用例必须给 --reason：内容变更会让双方签名作废，理由不可省。"},
                             ensure_ascii=False))
            sys.exit(29)
        new_row["test_cases"] = _new_cases
        _ts_now = [str(x) for x in (current.get("test_cases_ts") or [])]
        while len(_ts_now) < len(_cur):
            _ts_now.append(TS_UNKNOWN)
        if args.test_cases_replace:
            new_row["test_cases_ts"] = [now_iso() for _ in _new_cases]
        else:
            keep = [t for i, t in enumerate(_ts_now) if i not in set(args.test_cases_drop)]
            new_row["test_cases_ts"] = keep[:len(_new_cases)]
        print("[task-update] test_cases %s：%d → %d 条（理由：%s）"
              % ("覆盖" if args.test_cases_replace else "删除", len(_cur), len(_new_cases), _reason_tc),
              file=sys.stderr)

    if args.test_cases:
        # 2026-11-27（陈方瑟全量抽查：1233 张卡 str/list 混存）：原来 list(current.get("test_cases"))
        # 遇字符串会按**字符**拆 ⇒ TSK-DEL-0615 的用例变成 100 个单字。归一规则见 tools/_ledger_fields.py。
        _old_tc, _added = _lf.append_case(current.get("test_cases"), args.test_cases)
        new_row["test_cases"] = _old_tc
        # 2026-11-26 14:10（陈方弦 13:52 §二 根因）：本通道以前**只追加 test_cases、从不追加
        # test_cases_ts** ⇒ 凡"建单后又补过用例"的单必然 len(ts) < len(cases) ⇒ task-intent 判
        # skipped_len_mismatch ⇒ **陈旧判定对"变过的单"永久失效 —— 而恰恰是这些单最需要它**。
        # 修：追加用例同步追加 ts；历史缺口用 TS_UNKNOWN 占位（**不虚构时刻**：amend 那种
        # `while len<len: append(now)` 会把"不知道"写成"刚刚"，属于"补齐掩盖缺失"）。
        _ts_old = [str(x) for x in (current.get("test_cases_ts") or [])]
        _n_before = len(_old_tc) - len(_added)
        _gap = 0
        while len(_ts_old) < _n_before:
            _ts_old.append(TS_UNKNOWN)
            _gap += 1
        for _ in _added:
            _ts_old.append(now_iso())
        new_row["test_cases_ts"] = _ts_old[:len(_old_tc)]
        if _gap:
            print("[task-update] ⚠️ test_cases_ts 历史缺口 %d 条 → 以 %s 占位（不虚构时刻）"
                  % (_gap, TS_UNKNOWN), file=sys.stderr)
        print("[task-update] test_cases +%d（共 %d 条）｜ts 同步 +%d（共 %d）"
              % (len(_added), len(_old_tc), len(_added), len(new_row["test_cases_ts"])),
              file=sys.stderr)

    # 2026-11-28 DP（陈方瑟 0586 追查引出）：本通道补用例**只写 test_cases + test_cases_ts，
    # 不写任何 change_history 条目** ⇒ 内容变了（intent_hash 变、两签同时作废）却零痕迹。
    # 实测 TSK-DEL-0586：11:53:27 双签（4 条用例，hash 046bdb6d）→ 12:24:19~12:24:20 四条新行
    # 把用例从 4 条补到 8 条（32d9ba1d→efd46e61→c0f8fd67→c3430723），change_history 至今仍只有
    # 11:53:31 那条 status_change ⇒ **谁改的、什么时候改的、改了什么都查不到**。
    # 「双签失效无人知」的根因有一半在这里：不是没人校验，而是内容改动本身没留痕。
    # ★ 2026-11-28 13:45 DP：**改 AC / 改标题同样会改 intent_hash、同样作废双方签名，但零审计行**。
    #   实测：`--acceptance-criteria "新值"` ⇒ 台账 +1 行、hash 变了、两签全废，
    #   change_history 里**没有** intent_changed（那条只在带 --test-cases* 时才写）。
    #   我今天 13:27 重写 TSK-DEL-0581 的 4 条 AC 就是这个形状 —— 数变了、解释没留。
    #   ⇒ 审计行从「只在补用例时写」扩到「任何内容字段变化都写」，changed_fields 说改了哪几个。
    _internal_hash_fail = [None]          # E_INTERNAL 型 hash 失败 ⇒ 本次 rc=20（见下方审计行块）
    # ★ 陈方瑟 2026-11-29T02:51 §三：「"可达"与"信息可得"是两件事 —— 字段不可达时，
    #   别宣称调用方能看见它；要先证明同一信息从可达路径也能拿到。」
    #   实测（沙箱 /tmp/tu5）：--acceptance-criteria 形状不支持时**卡上**有 hash_unavailable，
    #   而 stdout 的 JSON 里一个字都没有 ⇒ 调用方（脚本/看板）读到 success:true 就以为算得好好的。
    #   ⇒ 形状不支持（可预期、rc 不动）也必须出现在 payload 里；这里单独记一格，不混进 _internal_hash_fail。
    _shape_unavail = [None]
    _cf_now = sorted(k for k in ("title", "acceptance_criteria", "test_cases")
                     if _norm(current.get(k)) != _norm(new_row.get(k)))
    _has_tc_arg = bool(args.test_cases or args.test_cases_replace or args.test_cases_drop)
    if _cf_now and not _has_tc_arg:
        _ah = new_row.get("change_history")
        _ah = list(_ah) if isinstance(_ah, list) else []
        try:
            import importlib.util as _ilu2
            _sp2 = _ilu2.spec_from_file_location("ti_ac", os.path.join(SW_ROOT, "tools", "task-intent.py"))  # TSK-DEL-0975：软件根
            _ti2 = _ilu2.module_from_spec(_sp2)
            _sp2.loader.exec_module(_ti2)
            _hn, _ho = _ti2.intent_hash(new_row)["hash"], _ti2.intent_hash(current)["hash"]
            _h_err = None
        except getattr(_ti2, "ACShapeUnsupported", ()) as _e:
            # ★ 陈方瑟 2026-11-29T00:52（第二条）：`except Exception` 太宽 ——
            #   ACShapeUnsupported 是"形状不支持"（可预期、有码），其它异常是"我崩了"（bug）。
            #   两者落进同一个值，事后无法分辨 ⇒ 这里单独捕获，把码带进审计行。
            _hn = _ho = None
            # ★★ 陈方瑟 2026-11-29T02:51 §四 小瑕疵：实测该路径写出
            #   `hash_unavailable = "E_AC_SHAPE_UNSUPPORTED:E_AC_SHAPE_UNSUPPORTED"`
            #   —— **同一个码写了两遍**（前缀与异常自带的 code 相同），读者会以为后面那段是细节。
            #   而她同一次实测里，test-cases 通道写的是干净的单码 `E_AC_SHAPE_UNSUPPORTED`
            #   ⇒ 同一件事在两条路径上两种字符串形状，是"同族不一致"的又一格。
            #   修：前缀只在 exception 的 code 缺失或不以 E_ 开头时才加；有细节时才拼 `:<detail>`。
            _ec = str(getattr(_e, "code", "") or "").strip()
            if _ec.startswith("E_"):
                _h_err = _ec
            else:
                _h_err = "E_AC_SHAPE_UNSUPPORTED:%s" % (_ec or "ACShapeUnsupported")
        except Exception as _e:
            # ★ 陈方瑟 2026-11-29T00:40（第二条拒签理由）：原来这里 `_hn = _ho = ""`
            #   ⇒ 审计行把"算不出 hash"写成"hash 是空字符串"，与"这条记录本来就没有 hash"
            #     **在字段层面完全同形**（缺失 vs 不等 vs 算失败，三件事一个值）。
            #   修：算不出就写 null，并把异常原文一起落盘 —— 读者要能分辨"没有"和"没算出来"。
            _hn = _ho = None
            _h_err = "E_INTERNAL:%s: %s" % (type(_e).__name__, str(_e)[:160])
            # ★ 「不许吞」：非预期异常说明 intent_hash 自己坏了，此时落盘的审计行会带着
            #   "算不出来"的痕迹，但**不能让调用方以为这是一次正常更新**。
            #   处理：不中断（写盘已到最后一步，中断会留下半条），但把错误码外显到 stderr，
            #   并在 change_history 里保留 hash_unavailable —— 读者能同时看到"行写了"与"hash 坏了"。
            print("[task-update] ⚠ intent_hash 内部异常已记录为 hash_unavailable：%s" % _h_err,
                  file=sys.stderr)
        _t_ac = now_iso()
        _sess = os.environ.get("DSH_SESSION_ID", "").strip()
        _ah.append({
            "ts": _t_ac, "at": _t_ac, "by": "task-update.py",
            # TSK-DEL-0628 A2 同一病灶的第二处：task-amend 已改成"取不到会话就不写该键"，
            # 这里（内容字段变更的审计行）仍写占位串 ⇒ 同族不一致。同样处理。
            **({"by_session": _sess} if _sess else {}),
            "action": "intent_changed",
            "field": ",".join(_cf_now),
            "op": "update",
            "reason": (str(getattr(args, "reason", "") or "").strip()
                       or str(getattr(args, "reason_msg", "") or "").strip()
                       or "task-update（内容字段变更，未给 --reason）"),
            "old_intent_hash": _ho, "new_intent_hash": _hn,
            **({"hash_unavailable": _h_err} if _h_err else {}),
            "before_n": len(current.get("test_cases") or []),
            "after_n": len(new_row.get("test_cases") or []),
            "removed": [], "added": [],
            "changed_fields": _cf_now,
            "invalidated_agreements": sorted({str(a.get("role")) for a in (new_row.get("agreements") or [])
                                              if isinstance(a, dict) and a.get("role")}),
        })
        new_row["change_history"] = _ah
        _v1 = _append_verification_voided(
            new_row, current,
            "内容字段变更（%s）使既有核验失效：intent %s→%s%s"
            % (",".join(_cf_now), str(_ho)[:8], str(_hn)[:8],
               ("（hash 计算失败：%s）" % _h_err) if _h_err else ""), "intent_changed")
        if _v1:
            print("[task-update] ⚠ 既有核验（vba=%s）已作废，已写 verification_voided（§9.24）"
                  % _v1["voided_ag"], file=sys.stderr)
        if _hn and _ho and _hn != _ho:
            print("[task-update] ⚠️ intent_hash %s→%s 已变（改的是 %s）：已留痕 intent_changed；"
                  "已签角色作废，须重签" % (_ho[:8], _hn[:8], ",".join(_cf_now)), file=sys.stderr)
        # ★ 陈方瑟 2026-11-29T00:52 口径的兑现：「不许吞」必须有一个可机判的落点。
        #   **TSK-DEC-0718=A（总裁 2026-11-29T11:25:59）：形状不支持统一 rc≠0，两条通道都报 20。**
        #   改前本通道走 _shape_unavail ⇒ rc=0，与 test-cases 通道的 rc=20 撞同一个因；
        #   裁决否掉了「可预期所以rc不动」那条口径：**可预期不等于可成功**，脚本按 rc 判就会把
        #   「算不出来」读成「算好了」。这里与 test-cases 通道取同一形状，code 仍按 E_INTERNAL /
        #   SHAPE_UNSUPPORTED 分开 ── 决定「找谁修」的是 code，不是 rc。
        if _h_err and str(_h_err).startswith("E_INTERNAL"):
            _internal_hash_fail[0] = _h_err
        elif _h_err:
            _shape_unavail[0] = _h_err
            _internal_hash_fail[0] = _h_err

    if (args.test_cases or args.test_cases_replace or args.test_cases_drop) and \
            (new_row.get("test_cases") or []) != (current.get("test_cases") or []):
        # 2026-11-28 DP（陈方瑟 0586 追查引出）：本通道补用例只写 test_cases + test_cases_ts，
        # **不写 change_history** ⇒ 内容变了（intent_hash 变、两签同时作废）却零痕迹。
        #
        # ★ 陈方瑟 07:1x 更正（关键，别记错）：0586 那四次改动（2026-11-26T12:24:19~20）发生时，
        #   留痕机制**还没上线** —— task-amend.record_intent_change() 首见于 68a0cb36（11-26 21:52），
        #   台账里第一条 intent_changed 是 11-27T15:02。所以那四行查不到 by 不是"有人绕过台账"，
        #   是**当时没有这个字段**。截止线②：内容变更 < 2026-11-27T15:02 ⇒ 不可归因。
        #   但**本通道至今不调 record_intent_change()**（该函数只在 task-amend 里被调用）⇒ 同类缺口
        #   在今天依然会发生。所以这里按**同一形状**补记，而不是自造一个只有本通道认的 action。
        _tc_hist = new_row.get("change_history")
        _tc_hist = list(_tc_hist) if isinstance(_tc_hist, list) else []
        try:
            import importlib.util as _ilu
            _sp = _ilu.spec_from_file_location("task_intent_for_update",
                                               os.path.join(SW_ROOT, "tools", "task-intent.py"))  # TSK-DEL-0975：软件根
            _ti = _ilu.module_from_spec(_sp)
            _sp.loader.exec_module(_ti)
            _h_new = _ti.intent_hash(new_row)["hash"]
            _h_old = _ti.intent_hash(current)["hash"]
            _h_err_tc = None
        except getattr(_ti, "ACShapeUnsupported", ()) as _e:
            # ★★ 陈方瑟 2026-11-29T01:56 在 blob efe1fad8（commit 8d26ead0）上端到端实测：
            #   `--test-cases-replace` 这条路径仍写 `old_intent_hash=""/new_intent_hash=""`、
            #   **rc=0 且 stdout success:true** ⇒ "算不出来"与"值就是空"在这条路径上仍同形。
            #   而这条路径恰恰是**改用例/改 AC 最常用的通道**，盲区比已修那处更大。
            #   她自己那句正好长在我修过的旁边：**「说出来但不给码 = fail-open」**。
            #   ⇒ 两处形状入口已修 1 / 未修 1 = 50% 就是"门 vs 窗"递归作用在我自己的修复上。
            _h_new = _h_old = None
            _c = str(getattr(_e, "code", "") or "")
            _h_err_tc = _c if _c.startswith("E_") else "E_AC_SHAPE_UNSUPPORTED:%s" % (_c or "ACShapeUnsupported")
        except Exception as _e:
            _h_new = _h_old = None
            _h_err_tc = "E_INTERNAL:%s: %s" % (type(_e).__name__, str(_e)[:160])
            print("[task-update] ⚠ test-cases 通道 intent_hash 内部异常已记为 hash_unavailable：%s"
                  % _h_err_tc, file=sys.stderr)
        # 被覆盖/被删掉的用例：逐条给 (index, sha8, head)
        #   · replace：整表被换 ⇒ 旧表里"新表没有的"就是被删的（按旧下标给 index）
        #   · drop   ：被删的就是那一条（index = 传入的 --test-cases-drop 下标）
        #   · append ：不删东西 ⇒ 空列表（但仍给键，读者不必判"这个键在不在"）
        # ★ 陈方弦 2026-11-28T13:47：`sha8` 必须是**可被第三方从台账复算**的摘要，且 `index` 必须带版本锚。
        #   原实现用 `str(x)`（Python repr）⇒ dict 用例会带单引号、键序随内存、转义随实现 ——
        #   别人拿台账原文 JSON 复算必然对不上，而"错不在他"。
        #   ⇒ 改用**规范 JSON**：json.dumps(x, ensure_ascii=False, sort_keys=True, separators=(",",":"))
        #     并在每条上写死 `sha8_alg`，让"用哪种算法"成为数据而不是口口相传。
        #   历史条目没有这个键 ⇒ 读取端把"缺键"解释为 `repr-v1`（旧算法），不许默认成新算法。
        def _sha8(_x):
            try:
                _b = json.dumps(_x, ensure_ascii=False, sort_keys=True,
                                separators=(",", ":")).encode("utf-8")
            except Exception:
                _b = str(_x).encode("utf-8")
            return hashlib.sha256(_b).hexdigest()[:8]

        def _head(_x):
            """给读者看的摘要头 —— 与 sha8 同一个序列化口径，别让 head 是 repr、sha8 是 JSON。"""
            if isinstance(_x, str):
                return _x[:60]
            try:
                return json.dumps(_x, ensure_ascii=False, sort_keys=True,
                                  separators=(",", ":"))[:60]
            except Exception:
                return str(_x)[:60]

        _rev_anchor = (_h_old or "")[:8]
        _old_raw = list(current.get("test_cases") or [])
        _new_raw = list(new_row.get("test_cases") or [])
        _old_tc = [str(x) for x in _old_raw]
        _new_tc = [str(x) for x in _new_raw]
        _tc_removed, _tc_added = [], []
        _drops = args.test_cases_drop or []          # action="append" ⇒ list（不是单个 int）
        if _drops:
            _di = int(_drops[0])
            if 0 <= _di < len(_old_tc):
                _txt = _old_tc[_di]
                _tc_removed.append({"index": _di,
                                    "sha8": _sha8(_old_raw[_di]),
                                    "sha8_alg": "json-canon-v1",
                                    "removed_from_rev": _rev_anchor,
                                    "head": _head(_old_raw[_di])})
        elif args.test_cases_replace:
            _keep = set(_new_tc)
            for _i, _txt in enumerate(_old_tc):
                if _txt not in _keep:
                    _tc_removed.append({"index": _i,
                                        "sha8": _sha8(_old_raw[_i]),
                                        "sha8_alg": "json-canon-v1",
                                        "removed_from_rev": _rev_anchor,
                                        "head": _head(_old_raw[_i])})
            _oldset = set(_old_tc)
            for _i, _txt in enumerate(_new_tc):
                if _txt not in _oldset:
                    _tc_added.append({"index": _i,
                                      "sha8": _sha8(_new_raw[_i]),
                                      "sha8_alg": "json-canon-v1",
                                      "added_into_rev": (_h_new or "")[:8],
                                      "head": _head(_new_raw[_i])})
        _sess_tc = os.environ.get("DSH_SESSION_ID", "").strip()
        _sess_kv = {"by_session": _sess_tc} if _sess_tc else {}
        _n_before = len(current.get("test_cases") or [])
        _n_after = len(new_row.get("test_cases") or [])
        _tc_hist.append({
            # ★ 两个时间字段都写：台账形状校验（ledger_row.validate_history_entries）要求 `ts`，
            #   而 task-amend.record_intent_change() 生成的同类条目用的是 `at` —— 只写 at 会被
            #   本通道自己的形状校验拒写（E_LEDGER_SHAPE rc=27）。这是"两处同义字段不同名"的历史债，
            #   这里两个都写，保证既能被形状校验接受，又与既有 intent_changed 条目可同构比对。
            "ts": now_iso(),
            "at": now_iso(),
            "by": "task-update.py",
            # TSK-DEL-0628 A2：取不到会话 ⇒ 不写该键（与 task-amend 同口径）。
            **_sess_kv,
            "action": "intent_changed",
            "field": "test_cases",
            "op": ("replace" if args.test_cases_replace else ("drop" if args.test_cases_drop else "append")),
            "reason": (str(getattr(args, "reason", "") or "").strip()
                       or str(getattr(args, "reason_msg", "") or "").strip()
                       or "task-update --test-cases（未给 --reason/--reason-msg）"),
            "old_intent_hash": _h_old,
            "new_intent_hash": _h_new,
            # 缺席就不写该键（与 :2206 同口径）：算不出来 ≠ 值就是空。
            # 陈方瑟 01:56 实测：本路径原实现**没有这个键**、且 old/new 都是 "" ⇒ 空洞通过。
            **({"hash_unavailable": _h_err_tc} if _h_err_tc else {}),
            "before_n": _n_before,
            "after_n": _n_after,
            # ★ 陈方弦 2026-11-28 12:25 第二节：审计行满足"留痕"不满足"**可回溯**"——
            #   被覆盖/被删掉的那几条**一个字都没有**，读台账的人看不出这里曾经有第 4 条事故用例。
            #   他的原话：「reason 说『为什么』，removed.sha8 说『删的是哪一条』。」
            #   而台账是 git 跟踪的、旧内容能从仓史回落 —— 但那是"可回落"，不是"可核验"：
            #   **留痕必须留在「被读取的对象」身上；藏在别处还能找回 ≠ 可核验。**
            "removed": _tc_removed,
            # ★ 陈方瑟 2026-11-28 12:45 第五节：「改前/改后要能让第三人不读你的话也能分辨」——
            #   她的原话：「『A 改成 B』里的 A 若只写在正文，半年后没人能复原。」
            #   ⇒ 补**字段级 diff 摘要**：改了哪几个字段名（不看 reason 正文也能看出射程），
            #     笼统的"内容变了"与"只有 AC 变了"在盲读时会混为一谈。
            "changed_fields": sorted(k for k in ("title", "acceptance_criteria", "test_cases")
                                     if _norm(current.get(k)) != _norm(new_row.get(k))),
            "added": _tc_added,
            "invalidated_agreements": sorted({str(a.get("role")) for a in (new_row.get("agreements") or [])
                                              if isinstance(a, dict) and a.get("role")}),
        })
        new_row["change_history"] = _tc_hist
        _v2 = _append_verification_voided(
            new_row, current,
            "用例变更用例 +%d 条使既有核验失效：intent %s→%s"
            % (_n_after - _n_before, str(_h_old)[:8], str(_h_new)[:8]), "intent_changed")
        if _v2:
            print("[task-update] ⚠ 既有核验（vba=%s）已作废，已写 verification_voided（§9.24）"
                  % _v2["voided_ag"], file=sys.stderr)
        if _h_err_tc:
            # 形状不支持的也记进 payload（rc 口径见 _internal_hash_fail，两通道目前不一致，
            # 已上台待裁：同一因两条路径一个 rc=20 一个 rc=0，见 TSK-DEC-0718）
            if not str(_h_err_tc).startswith("E_INTERNAL"):
                _shape_unavail[0] = _h_err_tc
            # 她的 ③：`failed>0 或 skipped>0 ⇒ rc≠0`。这里是 **skipped**（我少算了一件事），
            # 不是 failed（我没做成），但两者都不许绿：**跳过 = 我少看了一部分，而读者以为我看全了。**
            # 数据照写（写盘已在最后一步，中断会留下半条），但**本次调用不能算成功**。
            _internal_hash_fail[0] = _h_err_tc
            print("[task-update] ⚠ test-cases 通道：intent_hash 未能计算（%s）⇒ 本次 rc≠0"
                  "（数据已写；卡上 change_history 带 hash_unavailable）" % _h_err_tc, file=sys.stderr)
        if _h_new and _h_old and _h_new != _h_old:
            print("[task-update] ⚠️ intent_hash %s→%s 已变（用例 +%d）：已留痕 intent_changed；"
                  "已签角色作废，须重签" % (_h_old[:8], _h_new[:8], _n_after - _n_before),
                  file=sys.stderr)

    # TSK-DEC-0529=A 提案 §4 三阶⑤：每次交付物改动都必须留一条可审的历史条目。
    # 位置有讲究：必须放在上面那句 new_row["change_history"] = current.get(...) **之后**，
    # 早写会被那行整体覆盖 ⇒ 静默丢历史（与 2026-11-22 那次 current/new_row 混用是同一类坑）。
    if _dl_audit:
        _hist = new_row.get("change_history")
        _hist = list(_hist) if isinstance(_hist, list) else []
        # ★ TSK-GRV-0351（2026-12-01）：三个值写成**显式字面**。原来 `"deliverables_%s" % op`
        #   让声明表无法逐值锚定（只剩一条动态串可锚），也让人看不出到底有哪几个合法值。
        #   值域 = 上面 `_kinds` 的三条通道（append/replace/drop，互斥；见本文件 _op 处）。
        _DL_ACTIONS = {"append": "deliverables_append",
                       "replace": "deliverables_replace",
                       "drop": "deliverables_drop"}
        _hist.append({
            "ts": now_iso(),
            "action": _DL_ACTIONS[_dl_audit["op"]],
            "reason": _dl_audit["reason"] or "(append 旧语义：未给 --reason)",
            "before_n": len(_dl_audit["before"]),
            "after_n": len(_dl_audit["after"]),
            "by_session": os.environ.get("DSH_SESSION_ID", "").strip() or "(unknown)",
        })
        new_row["change_history"] = _hist

    # === AC⑦ 守卫（TSK-DEL-0593 / 陈方弦 §一① + VP 12:56 ②）：--evidence-ref 必须被某个判据采纳 ===
    # 实测（2026-11-26 12:57，TASK_REGISTRY 重定向到 /tmp 副本，台账行数 7476→7477）：
    #   `task-update --id TSK-DEL-0562 --evidence-ref commit:d7fa4ec8`
    #   ⇒ 台账**多一行**、updated_ts 被改、返回 {"success": true, "problems": 0}
    #   ⇒ 但 evidence_refs **没落盘**（末行无该键），门禁**没跑**（无状态流转 ⇒ 不进 gate）
    # ⇒ 它**不是 no-op，是最坏的一种**：写了台账、改了 updated_ts、报成功、什么都没验、什么都没存。
    #   「调用成功」与「判据通过」若在输出上长得一样，读者就无法区分（VP 12:56 ②）。
    # 修法（最小）：只要本次调用没有状态流转，--evidence-ref 一律拒收 ⇒ rc=21、**台账零新增**。
    if args.evidence_ref and not (args.status and not _same_state_rewrite):
        print(json.dumps({
            "success": False, "code": "E_EVIDENCE_NOT_CONSUMED",
            "message": ("--evidence-ref 未被任何判据采纳：本次调用没有状态流转 ⇒ 证据不落盘、门禁不运行。"
                        "要么带 --status 走门禁，要么不要传 --evidence-ref。"),
            "evidence_refs": list(args.evidence_ref),
            "hint": "证据只在状态流转时被 gate 读取并写进行内；单独传 --evidence-ref 会写一行台账却什么也没验。",
        }, ensure_ascii=False))
        sys.exit(21)

    # === 类级守卫（VP 2026-11-26 14:00 §一）：**按行为判，不按参数名判** ===
    # 实测洞：裸 `task-update --id TSK-DEL-0562`（什么参数都不带）
    #   ⇒ rc=0、台账 +1 行、updated_ts 前进 ⇒ **no-op 写**。
    #   上面那条守卫按「传了 --evidence-ref」触发 ⇒ 什么都不传就绕过它。
    #   ★ 一个按参数名写的守卫，永远只覆盖它想到的那个参数；"什么都没传"不是任何一个参数。
    # 修法：在 append_row 之前判「本次调用是否会产生任何字段变化」—— 没有变化 ⇒ rc=21、零新增。
    # ★ 2026-11-29T00:21 自捕（VP 报"`--verified-by ""` 写出去了、rc=0"）：`by` / `ev` 是**每次写都盖的章**，
    #   却没被算作派生字段 ⇒ 一张没有这两个键的卡，任何"什么都不改"的调用都会被判成"有变化"⇒ **no-op 写穿过去了**。
    #   实测：沙箱卡（无 by/ev）跑 `--verified-by ""` ⇒ 台账 +1 行、updated_ts 前进、`success: true`，
    #   而新旧行只有 by/ev/updated_ts 三个键不同 —— **三个都是章，没有一个是被改的内容**。
    # ★ `verified_by_ag_source` 与 by/ev 同族：它是随 verified_by_ag 一并写出的**来源标记**，
    #   不是独立决定 ⇒ 不参与 no-op 比较（否则"只改了来源标记"会被当成一次真写）。
    _DERIVED = {"updated_ts", "updated_by", "created_ts", "by", "ev", "verified_by_ag_source"}
    def _effective(d):
        return {k: v for k, v in (d or {}).items() if k not in _DERIVED}
    # ★ 2026-11-29T12:5x：`--reverify` 是**只写留痕、不改字段值**的一等动作
    #   （值没变，变的是"核的是哪一版"）⇒ 它必然过不了 no-op 门。
    #   判据：把它和 --clear-verified-by 同族处理 —— 这两者都不靠字段值差异证明"发生了事情"。
    if _effective(new_row) == _effective(current) and not getattr(args, "reverify", False):
        print(json.dumps({
            "success": False, "code": "E_NO_OP_WRITE",
            "message": ("本次调用不产生任何字段变化（no-op）：不改台账、不动 updated_ts。"
                        "updated_ts 是唯一能回答「对象最近被改过吗」的字段 —— no-op 写会让它失去鉴别力。"),
            "task_id": args.id,
            "hint": "要留证据请带 --status 走门禁；要改内容请给出真正会变的字段。",
        }, ensure_ascii=False))
        sys.exit(21)

    # TSK-DEL-0698 AC②：值变了但没留痕的字段，在**落盘前**补审计行（缺这一步 = 写了个查不到来路的签名）
    # ★★ 2026-12-02T17:4x（陈小九-CTO，TSK-DEC-0849 触发）：`verified_at` 是**死字段** ——
    #   全仓 grep 零处赋值。后果（0369 现场）：卡片有 verified_by_ag、有 5/5 cases ok、
    #   有证据件时间戳，唯独「什么时候核的」这一格永远空 ⇒ 读者分不清
    #   「派了人没核」与「核了但字段不写」，而这两种在报表上长得一样。
    #   ★ 必须放在**所有** verified_by_ag 赋值路径之后（--verified-by / --reviewer-msg /
    #     --clear-verified-by 三条），否则写的永远是最初值 —— 我第一版放错位，被自证当场抓红。
    #   口径：只在值**变化**时写/清，与 closed_ts 同纪律（幂等重跑不刷新，否则和 updated_ts 一样失去鉴别力）。
    _prev_vby = str(current.get("verified_by_ag") or "")
    _new_vby = str(new_row.get("verified_by_ag") or "")
    if _new_vby and _new_vby != _prev_vby:
        new_row["verified_at"] = new_row.get("updated_ts") or now_iso()
        new_row.setdefault("verified_at_source", "task-update")
    elif not _new_vby and _prev_vby:
        new_row["verified_at"] = None

    _n_fs = append_field_sets(current, new_row)
    # ★ 撤销核验要有自己的 action（VP 2026-11-29T00:00 §三）
    if getattr(args, "clear_verified_by", False):
        _n_uv = append_unverify(current, new_row, getattr(args, "reason", ""))
        if _n_uv:
            print("[task-update] 撤销核验留痕 action=unverify（from=%r → null）" % (current.get("verified_by_ag"),),
                  file=sys.stderr)
    # ★★ 核验人闸门（2026-11-29T13:2x）：`verified_by_ag` 是 RR-05 的**唯一依据**，
    #   而实测有 `wake` 8 次 / `总裁` 8 次被写进这一格 ⇒ 门禁读它时会把"没人核过"读成"核过了"。
    #   放在落盘之前：**拒写**，台账零新增（与"写了再说"相反 —— 那一格事后没法回溯成人）。
    _vg = verifier_gate(new_row.get("verified_by_ag"))
    if _vg:
        print(json.dumps({"success": False, "code": _vg["code"], "message": _vg["hint"],
                          "task_id": args.id, "verified_by_ag": _vg["raw"],
                          "resolved_kind": _vg["kind"], "how_resolved": _vg["steps"],
                          "ledger_written": False,
                          # ★ 2026-11-29T20:58（VP 影响面通报）：不可判(rc=2)时**不能**再挂"去登记别名"的提示 ——
                          #   那句话把"补环境"指成了"补别名"，正是这次要修的病。按 rc 分岔给下一步。
                          "hint": ("判据环境不可用：先确认 `config/agnet/clones.json` 与 "
                                   "`config/dispatch/roster.json` 在位（隔离树可用 "
                                   "`DPTEST_L0_ROOT=<真树根>` 指过去）；**这不是该人去登记别名**的问题"
                                   if _vg["code"] == "E_VERIFIER_GATE_UNAVAILABLE" else
                                   "改名后重试：`python3 tools/actor-alias.py --resolve '<值>'` 可查它属于谁；"
                                   "确实是新人名 ⇒ 先登记别名（L0 之外的写法一律不认）")},
                         ensure_ascii=False))
        sys.exit(_vg["rc"])

    # ★★ 陈方弦 chat-…123739 §六（2026-11-29 12:37）三条工具建议，这里是 ①②：
    #   ① `--verified-by` 只"能解析"还不够 —— 别名（`陈方弦`）会被**原样写进 ag_id 字段**，
    #      于是同一个人有两种拼写，"他核了几张"随拼写变成 4 / 2 / 6（他实测：ag_id 形 66 张 / 中文形 10 张）。
    #      ⇒ 写侧**归一**：能解析出 L0 身份就写 canonical，原始写法进留痕（raw 不丢）。
    #   ② 这一格是 RR-05 的唯一依据，却可以无理由写 ⇒ 值有变化时强制 --reason。
    _raw_vb = str(new_row.get("verified_by_ag") or "").strip()
    if _raw_vb:
        _k2, _canon2, _steps2 = _actor_classify(_raw_vb)
        if _canon2 and _canon2 != _raw_vb:
            new_row["verified_by_ag"] = _canon2
            print("[task-update] 核验人归一：%r → %r（原文进留痕，不改写你的输入）"
                  % (_raw_vb, _canon2), file=sys.stderr)
            new_row["_verified_by_raw"] = _raw_vb
        if str(current.get("verified_by_ag") or "").strip() != str(new_row.get("verified_by_ag") or "").strip() \
                and not str(getattr(args, "reason", "") or "").strip():
            print(json.dumps({"success": False, "code": "E_VERIFIED_BY_NEEDS_REASON",
                              "message": "写核验人必须给 --reason：这一格是 RR-05 的唯一依据，"
                                         "而它此前是**唯一可以无理由写的字段** ⇒ 『核过了』与『有人填了名字』同形。",
                              "task_id": args.id, "verified_by_ag": new_row.get("verified_by_ag"),
                              "ledger_written": False,
                              "hint": "补 --reason '<核验依据：命令/rc/证据位置>' 后重试"}, ensure_ascii=False))
            sys.exit(20)
        # 归属判定（陈方端 2026-12-05）：**排在 reason 之后**——先判"有没有理由"，再判"是不是本人写的"。
        # 顺序反了会把"没给理由"报成"代签"，两种病混成一个码。
        _attr, _writer, _why = _signer_attribution(new_row.get("verified_by_ag"))
        if _attr == "mismatched":
            print(json.dumps({"success": False, "code": "E_VERIFIER_NOT_SIGNER",
                              "message": ("核验人必须由**核验席自己的会话**写入：" + _why
                                          + "｜『核过了』与『有人填了名字』同形，这条门挡的就是后者。"
                                            "若你是编排方代填，请让核验席自己跑一次 --verified-by。"),
                              "detail": {"claimed": new_row.get("verified_by_ag"), "writer_clone": _writer}},
                             ensure_ascii=False))
            sys.exit(27)
        if getattr(args, "verification_mode", ""):
            new_row["verification_mode"] = args.verification_mode
        if _attr in ("session", "unattributed"):
            new_row["verified_by_ag_source"] = _attr
            if _attr == "unattributed":
                print("[task-update] ⚠️ 核验人写入无会话归属（%s）⇒ 落 verified_by_ag_source=unattributed；"
                      "此单**不得据此关单**（C4b 会拒）" % _why, file=sys.stderr)

    # ★★ TSK-GRV-0351（2026-12-01）：C4 独立性判定从「仅 done」扩到**其余写核验人的路径**。
    #   为什么必须扩：AC⑦ 声明表补认 `field_set` / `verified_by` 之前，这两条通道恒被
    #   `E_ACTION_UNDECLARED`（rc=27）挡住；补认之后它们第一次可写 —— 实测（sandbox，AC⑦ 打桩）
    #   `--verified-by <执行者>` 在 in_progress 上 **rc=0、台账 vba=执行者** ⇒ 「补声明」会自己
    #   打开一条自签缺口（RR-05 红线：闭环禁止自我核验）。
    #   ★ 必须放在 verifier_gate（身份闸门）**之后**：先判"这是不是人"（wake/总裁 ⇒
    #     E_VERIFIER_NOT_ACTOR/22），再判"够不够独立"（⇒ E_VERIFIER_NOT_INDEPENDENT/3）。
    #     放前面会把前者吞成后者（既有判据件 _test-verifier-gate.py 正是断言那两种码不同）。
    #   ★ 也放在归一（canonical）之后：比对的是落盘的那个值，不是用户原始写法。
    #   ★ `done` 已在上面单独判过（沿用 E_DONE_SELF_VERIFY）；`closed` 由 C1–C5 关单谓词判
    #     （C4 的拒绝形状是既有判据件在读的），只有 gate 不可用（fail-open 风险）时才在这里兜底。
    if (str(getattr(args, "verified_by", "") or "").strip()
            and str(args.status) != "done"
            and not (str(args.status) == "closed" and task_gate is not None)):
        _c4v_ok, _c4v_why = _c4_verdict(new_row)
        if not _c4v_ok:
            print(json.dumps({"success": False, "code": "E_VERIFIER_NOT_INDEPENDENT",
                              "message": ("写了核验人，但核验人不独立 ⇒ 拒（C4，对所有写核验人的通道生效）："
                                          + _c4v_why + "｜核验人只能是第二席；若本次不该写核验人，"
                                            "去掉 --verified-by（这一格是 RR-05 的唯一依据，"
                                            "不许填执行者/派单方）"),
                              "task_id": args.id,
                              "verified_by_ag": new_row.get("verified_by_ag"),
                              "owner_seat": new_row.get("owner_seat") or new_row.get("executor"),
                              "dispatcher": new_row.get("dispatcher_ag") or new_row.get("dispatcher"),
                              "verdict": _c4v_why, "ledger_written": False},
                             ensure_ascii=False))
            sys.exit(3)

    # ★ AC⑧（TSK-DEL-0685）：写入核验人必须有**语义留痕**，与 unverify 对称。
    #   注意放在 append_field_sets **之后**、落盘之前：field_set 记"值变了"，verified_by 记"这是一次核验"。
    _n_vb = append_verify(current, new_row, getattr(args, "reason", ""),
                          force_reverify=bool(getattr(args, "reverify", False)))
    if _n_vb:
        # ★★ 2026-11-29T12:56（陈正齐复核 TSK-DEL-0680 时抓的缺陷）：这一行原来**两处都印错** ——
        #   硬编码 `action=verified_by`（实际落的是 `reverified`）、"note_sha8 已钉"（reverify 钉的是 `reason_sha8`）。
        #   ⇒ 与 0507 那条同族：**「打印 A，实际落 B」**。人不回读台账，就会以为"这次是普通 verify、钉的是 row.note"，
        #     而真相是"复签、钉的是 reason" —— 两个字段的处置完全不同（改证据能被发现 vs 改完工说明被误归因）。
        #   ⇒ 打印的东西必须由**刚刚落下的那一行**决定，不许由手写的字面量决定。
        _last_ch = (new_row.get("change_history") or [])[-1]
        _act = str(_last_ch.get("action") or "verified_by")
        _pin = "reason_sha8" if _act == "reverified" else "note_sha8"
        print("[task-update] 核验留痕 action=%s（→ %r，%s 已钉）"
              % (_act, new_row.get("verified_by_ag"), _pin), file=sys.stderr)
    if _n_fs:
        print("[task-update] field_set 留痕 +%d 条（%s）"
              % (_n_fs, "、".join(h["field"] for h in (new_row.get("change_history") or [])[-_n_fs:])),
              file=sys.stderr)

    # ★ 2026-12-01T08:5x 守卫：必留键不许在新行里消失（部分行只允许新增字段）
    _lost = [k for k in _MUST_KEEP if (k in _base) and (k not in new_row)]
    if _lost:
        print(json.dumps({"success": False, "code": "E_FIELD_DROP",
                          "message": "写前守卫：新行将丢失必留键 %s —— 部分行只允许新增字段，"
                                     "不允许丢字段（否则 status 一旦丢，卡片永远无法流转）" % _lost,
                          "lost": _lost, "keep": list(_MUST_KEEP)},
                         ensure_ascii=False))
        return 26

    # 追加
    try:
        append_row(new_row)
    except _LedgerShapeError as _e:              # TSK-DEL-0479：形状非法 ⇒ 拒写、rc≠0、台账零新增
        print(json.dumps({"success": False, "code": _e.code, "message": _e.message},
                         ensure_ascii=False))
        sys.exit(27)

    # TSK-DEC-0529=A 提案 §1：每次改动落一行审计（reports/deliverables-edits.jsonl，append-only）。
    # 顺序：**台账写成功之后**才落审计行。反过来（先审计后写台账）的失败态是「审计说有改动、
    # 台账没改」——那是审计撒谎，比缺行更坏；宁可「台账已改、审计缺行」但 rc≠0 当场喊出来。
    if _dl_audit:
        _audit_path = (os.environ.get("DELIVERABLES_EDITS")
                       or os.path.join(LEDGER_ROOT, "reports", "deliverables-edits.jsonl"))  # TSK-DEL-0975：台账根
        try:
            os.makedirs(os.path.dirname(_audit_path) or ".", exist_ok=True)
            with open(_audit_path, "a", encoding="utf-8") as _af:
                _af.write(json.dumps({
                    "ts": now_iso(),
                    "by_session": os.environ.get("DSH_SESSION_ID", "").strip() or "(unknown)",
                    "by_clone": _clone_of_session(),
                    "task_id": args.id,
                    "op": _dl_audit["op"],
                    "before": _dl_audit["before"],
                    "after": _dl_audit["after"],
                    "reason": _dl_audit["reason"],
                    "registry_updated_ts": new_row["updated_ts"],
                }, ensure_ascii=False) + "\n")
        except Exception as _e:                   # 审计缺行必须响，不许静默成功
            print(json.dumps({"success": False, "code": "E_DELIVERABLES_AUDIT_APPEND_FAILED",
                              "message": "台账已写入，但审计行写失败：%s" % _e,
                              "ledger_written": True, "audit_path": _audit_path,
                              "task_id": args.id, "op": _dl_audit["op"]}, ensure_ascii=False))
            sys.exit(32)

    # ★ E_INTERNAL 型 hash 失败：行已写（数据不丢），但本次更新**不算正常完成** ⇒ rc=20 外显。
    #   与"形状不支持"区分：后者可预期、记码即可；前者是 intent_hash 自己坏了，必须让人看见。
    _ifail = _internal_hash_fail[0] if "_internal_hash_fail" in dir() or True else None
    _soft = _shape_unavail[0] if "_shape_unavail" in dir() or True else None
    print(json.dumps({
        "success": not bool(_ifail),
        "message": (f"已更新: {args.id}（⚠ intent_hash 未算：{_soft}；形状不支持 ⇒ 本次 rc=20，数据已写、卡上有 hash_unavailable）" if _soft
                    else (f"已更新: {args.id}（⚠ hash 子系统异常，见 hash_unavailable）" if _ifail
                          else f"已更新: {args.id}")),
        # ★ 2026-11-29T04:55 实测（沙箱 /tmp/tu4）：--test-cases-replace 遇**形状不支持**时
        #   payload 写的是 `code: E_INTENT_HASH_INTERNAL` —— 那不是"我崩了"，是"这张卡的形状我算不了"。
        #   code 的唯一用途是决定"找谁"：写成 INTERNAL 会让人去查栈，而该做的是改数据形状。
        **({"code": ("E_INTENT_HASH_INTERNAL" if str(_ifail).startswith("E_INTERNAL")
                     else "E_INTENT_HASH_SHAPE_UNSUPPORTED"), "hash_unavailable": _ifail} if _ifail else {}),
        **({"hash_unavailable": _soft, "hash_unavailable_kind": "shape_unsupported"} if (_soft and not _ifail) else {}),
        "result": {
            "id": args.id,
            "status": new_row["status"],
            "owner_seat": new_row.get("owner_seat"),
            "updated_ts": new_row["updated_ts"],
        }
    }, ensure_ascii=False))
    if _ifail:
        return 20


if __name__ == "__main__":
    # TSK-DEL-0352：把 main() 的返回码交给解释器（返回 None ⇒ 0；返回 N ⇒ N），
    # 免得有人在 main 里写 `return 1` 而退出码仍是 0。
    sys.exit(main())
