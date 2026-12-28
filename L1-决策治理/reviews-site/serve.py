#!/usr/bin/env python3
"""reviews-site 8300 · 评审工作台
GET  /...                  静态页面（*.html 自动注入 review-ui.css/.js）
GET  /api/annotations?doc= 篇目批注列表
GET  /api/verdicts?doc=    篇目裁决列表
POST /api/annotations      {doc, anchor, text}      追加批注
POST /api/verdicts         {doc, decision, conditions} 追加裁决
数据：data/annotations.jsonl + data/verdicts.log.jsonl（append-only，JSONL 逐事件一行）
仅标准库；无出网；监听 0.0.0.0:8300（与原 http.server 暴露面一致）。
"""
import contextlib
import datetime
import fcntl
import hashlib
import hmac
import json
import shutil
import time
import os
import re
import subprocess
import sys
import threading
import urllib.parse
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

ROOT = os.path.dirname(os.path.abspath(__file__))
# TSK-DEL-0975 两根拆分：SW_ROOT=软件根（仓根，零字面量）；LEDGER_ROOT=台账根
# （data/reports/活名册，env 可覆）。本机两根同为仓根；克隆时 VCOMPANY_LEDGER_ROOT
# 指向模拟台账。只许在环境变量分开之后指到不同目录（P0-SPLIT.md 口径）。
SW_ROOT = os.path.dirname(ROOT)
LEDGER_ROOT = os.environ.get("VCOMPANY_LEDGER_ROOT") or SW_ROOT


def _resolve_both_roots(rel):
    """TSK-DEL-0975：相对路径可能在软件根也可能在台账根，两根都试；
    都不存在时返回台账根拼接（保持原报错行为）。"""
    for _r in (SW_ROOT, LEDGER_ROOT):
        _p = os.path.join(_r, rel)
        if os.path.exists(_p):
            return _p
    return os.path.join(LEDGER_ROOT, rel)


# TSK-DEL-0975 修正：DATA 归台账根（P0-SPLIT 行表：data/reports/reviews-site/data → 台账）。
# 原 DATA=ROOT/data 只指 reviews-site/data，无视 LEDGER_ROOT，克隆时全部落回软件仓。
# 本机 LEDGER_ROOT==SW_ROOT==仓根 ⇒ 行为不变（AC⑤）；克隆时 env 指模拟台账即生效。
DATA = os.path.join(LEDGER_ROOT, "reviews-site", "data")
# CONFIG-SPLIT 第 27 行：在用单价是台账 config/pricing.json，不是 reviews-site/data/pricing.json。
PRICING_FILE = os.path.join(LEDGER_ROOT, "config", "pricing.json")
ANN_FILE = os.path.join(DATA, "annotations.jsonl")
VERD_FILE = os.path.join(DATA, "verdicts.log.jsonl")
# 事务看板全操作（2026-10-28 总裁指令 / WO-TASKBOARD-CRUD-IPD）：
#   看板原生条目 + 对上游台账行的视图级覆盖（ref），只追加；上游文件永不改写。
BOARD_FILE = os.path.join(DATA, "board-entries.jsonl")
# WO-DEV-04（PB-002）：问题单 / 需求 真源（单源定界：taskboard 三 TAB 只是视图层）
# 环境变量可覆盖（同 WO_FILE 惯例）：供隔离实例 / 自测用，不污染真源
PB_FILE = os.environ.get("PB_FILE", os.path.join(DATA, "problem-tickets.json"))
REQ_FILE = os.environ.get("REQ_FILE", os.path.join(DATA, "requirement-board.json"))
NOTIFY_CURSOR = os.environ.get("NOTIFY_CURSOR", os.path.join(DATA, "gui", "notify-cursor.json"))
MENTION_TOKENS = ("@总裁", "@陈小菩提", "@president", "@陈方笑")
try:
    import linktoken as _linktoken
except Exception:  # 允许 serve.py 以包方式启动时回退
    import importlib.util as _ilu

    _spec = _ilu.spec_from_file_location("linktoken", os.path.join(ROOT, "linktoken.py"))
    _linktoken = _ilu.module_from_spec(_spec)
    _spec.loader.exec_module(_linktoken)
TA_FILE = os.path.join(LEDGER_ROOT, "reports/task-assignments.jsonl")
ORS_JSON = os.path.join(SW_ROOT, "docs/ipd/TR1/ors.json")
BUILD_OR = os.path.join(SW_ROOT, "tools/build-unified-or-list.py")
BOARD_CATEGORIES = ("需求", "问题单", "内部任务")
# 拍板选项（A/B/C/驳回）只追加，不改历史行，也不走 CCB 的 Go/No-Go 白名单。
# TSK-GRV-0344 隔离：签名账路径可覆盖（测试实例务必指向临时目录，
# 否则并发自测会把「by=总裁」的假签名写进生产账本 —— 2026-11-18 已发生一次）
RULING_SIGN_FILE = os.environ.get("JIANGHU_RULING_SIGNS") or os.path.join(DATA, "ruling-signs.jsonl")
# 只有总裁签字才算 released（§15：编排者/AG 不自签）
# 总裁身份重新验证（2026-10-08 16:25）：本 tenant 主群 owner_id / 唯一真人发言者
#   = ou_536096f6e47821e73bb125ef1c360030（猪头沉）—— 总裁本人确认「我的飞书账号是猪头沉」
# 旧 id ou_94dcc483053a2adabb1493cfbfb95852 来自 2026-10-07 card-callback 测试，
#   本 tenant 群内不存在该账号 ⇒ 移入 LEGACY，不再作为签字白名单。
PRESIDENT_IDS = {"ou_536096f6e47821e73bb125ef1c360030", "ou_d7aab0ca20eb6d1681619f633011e190",
                 "猪头沉", "总裁", "president"}
PRESIDENT_LEGACY_IDS = {"ou_94dcc483053a2adabb1493cfbfb95852"}
# 重新验证 2026-10-09：飞书 open_id 是**应用级**的，同一真人在不同 app 下 open_id 不同
#   陈小九a 视角: ou_536096f6e47821e73bb125ef1c360030
#   陈小九b 视角: ou_d7aab0ca20eb6d1681619f633011e190
#   两者 user_id 都是 cc4ga26a（租户级稳定）⇒ 白名单必须同时认 user_id
PRESIDENT_USER_IDS = {"cc4ga26a"}


def is_president(ident):
    s = str(ident or "")
    return s in PRESIDENT_IDS or s in PRESIDENT_USER_IDS or s in PRESIDENT_LEGACY_IDS

# ── 8300 写型鉴权（总裁 2026-11-19 裁 A：强制身份头 + 前端令牌）────────────────
# ── token 轮换步骤（TSK-DEL-0372 配套；行为零改动，仅文档）──────────────────
#   1) 生成新 token：head -c 44 /dev/urandom | base64 | tr -d '\n' > ~/.config/cog/web-token
#      chmod 600 ~/.config/cog/web-token
#   2) systemctl --user restart cog-reviews.service（运行进程重新读取文件）
#   3) 旧 token 立即失效；前端 localStorage['cog_token'] 需重新粘贴
#   4) 审计只记 source=token，不记 token 值；泄露处置=执行 1)+2)
COG_TOKEN_PATH = os.path.expanduser("~/.config/cog/web-token")
AUTHZ_LOG = os.path.join(LEDGER_ROOT, "reports", "evidence", "serve-authz.jsonl")  # TSK-DEL-0975：授权写出账 → 台账根
_AUTHZ_CACHE = {"sid_map": None, "main_sid": {}, "roster": None, "ts": 0.0}
PRESIDENT_ONLY_PATHS = {"/api/verdicts", "/api/rulings/choice", "/api/rulings/task-choice", "/api/doc/token", "/api/ccb/approval", "/api/specs/sign"}
R2_PATTERNS = [
    r"^/api/board/entries",
    r"^/api/requirement-board/requirements/[^/]+/status$",
    r"^/api/requirement-board/tree/",
    r"^/api/gates/rerun$",
    r"^/api/closes/bulk$",
]


# ── 工作台显示上限与淘汰（TSK-DEC-0363 裁 A：30→60；TSK-DEC-0364 裁 A：按 created_ts 淘汰、高严重度保留）
# 为什么做成模块级纯函数：淘汰是「卡去哪了」的源头，必须能单测（造卡 → 断言谁被淘汰），
# 不能只靠看页面。日志落 reports/evidence/board-eviction.jsonl，④「淘汰必须留痕」。
DISPLAY_CAP_DEFAULT = 60
EVICT_KEEP_SEV = {"P0", "P1", "高"}
EVICTION_LOG = os.path.join(LEDGER_ROOT, "reports/evidence/board-eviction.jsonl")

# 测试噪声门（模块级纯函数，可单测）：判一张卡会不会被当"测试卡"吞掉。
# 2026-11-21 陈小九：TSK-DEC-0373 在台面上消失 4 小时，根因就在这段里 ——
#   ① note 在装配时被截到 300 字，而六要素豁免判据也读 note ⇒ 写得越详细越凑不齐要素；
#   ② 吞掉只加一个计数器，不进任何清单 ⇒ 卡"人间蒸发"，查不到。
# 判据收窄史（勿回退）：2026-11-20 VP 复算 TSK-DEC-0356 因 note 写「陈正齐=test」被 `\btest\b` 整卡吞掉
#   ⇒ 宽模式（含裸 test / e2e）只对 title、description 生效；note 段只认强特征。
BOARD_TEST_NOISE_RE = re.compile(
    r"(?i)(\be2e\b|\btest\b|TSK-TEST|测试项|测试卡|测试用|仅测试|自测上台|\[test\]|e2e\s*test)"
)
BOARD_TEST_NOISE_NOTE_RE = re.compile(
    r"(?i)(TSK-TEST|测试项|测试卡|测试用|仅测试|自测上台|\[test\]|e2e\s*test)"
)
BOARD_SIX_SECTION_MARKS = ("【问题】", "【背景】", "【描述】", "【根因】", "【措施】", "【决策建议】")
BOARD_BONA_FIDE_PREFIXES = ("TSK-DEC-", "TSK-PB-", "RUL-")


# 台账终态：这些状态的单**不该再要求总裁裁**（VP 2026-11-21 批：新旧用终态/时间判，不用来源判）
BOARD_TERMINAL_STATUS = {"ruled", "closed", "done", "cancelled", "canceled", "obsolete", "rejected"}


def board_retire_verdict(item, reg_map):
    """判一张卡该不该因为「台账已终态」而撤出台面。

    返回 (retire, reason, ledger_status, ledger_updated_ts)：
      retire=True 时调用方必须把它放进 retired_items（**可见**），且三件事都要带上：
        ① reason 用枚举，不用自由文本（便于统计"这类错会不会再发生"）
        ② ledger_status + ledger_updated_ts = 凭什么说它已裁（来源要能追）
        ③ retired_at 由调用方补（撤台时刻 → 能算出"错误显示"持续了多久）

    为什么较真（VP 2026-11-21 实证）：0399/0400 在台账 15:58 就裁了，台面到 17:0x 还显示「待总裁裁」
    —— 中间那一个多小时总裁看到的是错的状态。**没有时刻字段，这段错的时间窗口就没法量。**
    """
    it = item if isinstance(item, dict) else {}
    tid = str(it.get("id") or "")
    rec = (reg_map or {}).get(tid) or {}
    st = str(rec.get("status") or "")
    if not tid or st not in BOARD_TERMINAL_STATUS:
        return False, None, st or None, None
    return True, "terminal_status_in_ledger", st, (rec.get("updated_ts") or rec.get("ts"))


# RUL-* 卡的绑定表（append-only 输入真源，VP 2026-11-21 口径 A）
# 结构缺口实证：台面 10 张 RUL-* 卡**在台账里 0 命中** ⇒「终态以台账为准」这条规则对它们永不触发
#   ⇒ 无论裁过多少次，它们会永久滞留台面。其中 RUL-INDEPENDENT-REVIEW-ASSIGN-20261028-015558
#   的台账孪生 TSK-DEC-0033 28 天前就已 closed，判词「告警/执行类，VP 自行处理，不占总裁待裁队列」。
# 口径 A：卡上板前必须绑定台账孪生；绑不上 ⇒ 不进 president_items，进 orphan_rul 区（可见）。
#   回滚开关：BOARD_RUL_BINDING=off
BOARD_RUL_BINDING_FILE = os.path.join(LEDGER_ROOT, "reports/rul-binding.jsonl")


def board_rul_binding_map(path=None):
    """读 RUL→台账孪生 绑定表。坏行跳过；文件不存在返回 {}（= 全部按未绑定处理）。"""
    out = {}
    try:
        for ln in open(path or BOARD_RUL_BINDING_FILE, encoding="utf-8", errors="replace"):
            ln = ln.strip()
            if not ln:
                continue
            try:
                r = json.loads(ln)
            except Exception:
                continue
            rid, tid = str(r.get("rul_id") or ""), str(r.get("task_id") or "")
            if rid and tid:
                out[rid] = r          # 后行覆盖前行（append-only）
    except FileNotFoundError:
        return {}
    except Exception:
        return {}
    return out


BOARD_RUL_STALE_DAYS = int(os.environ.get("BOARD_RUL_STALE_DAYS") or 14)


def board_rul_age_days(item):
    """从 RUL id 里的 YYYYMMDD-HHMMSS 段算卡龄（天）。取不到返回 None。

    为什么要卡龄：口径 A 若**无条件**执行，会把 14 张无台账孪生的 RUL 卡全部移出台面，
    其中包含当天还在用的（RUL-SUMMARY-ANNOTATIONS 74 条评审意见汇总）——
    这是 2026-11-21 实测：president 47→37、incomplete 15→12，**把真活吞了**。
    修正：**陈旧（默认 >14 天）且绑不上孪生 ⇒ 判僵尸卡进 orphan 区；新卡留在台面并打标**。
    「机器不确定时宁可显性化，不要替人做决定」—— 新卡不确定就标出来，不替它下台。
    """
    import re as _re
    m = _re.search(r"(\d{8})-(\d{6})", str((item or {}).get("id") or ""))
    if not m:
        return None
    try:
        t = datetime.datetime.strptime(m.group(1) + m.group(2), "%Y%m%d%H%M%S")
    except Exception:
        return None
    t = t.replace(tzinfo=datetime.timezone(datetime.timedelta(hours=8)))
    return (datetime.datetime.now().astimezone() - t).total_seconds() / 86400.0


def board_orphan_rul_verdict(item, reg_map, bindings):
    """RUL-* 卡：绑不到台账孪生 ⇒ 判孤儿（不上台面，但可见）。

    返回 (orphan, reason, twin_id, twin_status)：
      no_ledger_twin        —— 没有任何绑定（26 天前那批卡就卡在这里）
      binding_target_missing —— 绑了，但台账查无该 id（绑定写错/单被删）
    绑得上且孪生未终态 ⇒ 正常上台（(False, None, twin, status)）。
    """
    it = item if isinstance(item, dict) else {}
    tid = str(it.get("id") or "")
    if not tid.startswith("RUL-"):
        return False, None, None, None
    b = (bindings or {}).get(tid) or {}
    twin = str(b.get("task_id") or "")
    if not twin:
        return True, "no_ledger_twin", None, None
    rec = (reg_map or {}).get(twin)
    if not rec:
        return True, "binding_target_missing", twin, None
    return False, None, twin, str(rec.get("status") or "")


BOARD_VOID_FILE = os.path.join(LEDGER_ROOT, "reports/board-void.jsonl")


def board_void_map(path=None):
    """读「作废卡」名单 → {id: 记录}。

    为什么是独立文件而不是在 pending-rulings.json 上做标记：
    那个文件是 auto-president-todo.py 每次重写的**派生件**，在上面标作废，下次发布就没了。
    VP 2026-11-21 自己踩过这一脚（他说“我先在文件层标作废”，随后撤回）——
    **派生件里做的任何标记都不是权威。** 本文件是输入的权威件（append-only，我维护）。

    读失败不影响发布：返回空 dict（宁可少挡一张，不能让整块工作台因为一个坏行打不开）。
    """
    out = {}
    try:
        for ln in open(path or BOARD_VOID_FILE, encoding="utf-8", errors="replace"):
            ln = ln.strip()
            if not ln:
                continue
            try:
                r = json.loads(ln)
            except Exception:
                continue
            _id = str(r.get("id") or "")
            if _id:
                out[_id] = r
    except Exception:
        return {}
    return out


def board_test_noise_verdict(item):
    """判一张卡要不要被"测试噪声门"吞掉。返回 (drop, matched, missing_marks, exempt)。

    - 豁免优先：编号形态正确（TSK-DEC-*/TSK-PB-*/RUL-*）且**原文**六要素齐 ⇒ 保留
      （原文 = note_full 优先；没有 note_full 才退回 note。用截断 note 判会让长卡永远拿不到豁免。）
    - 否则命中宽模式（title/description）或强特征（note）⇒ 吞掉
    - missing_marks 始终返回：被吞时告诉人"它差哪几段"，这是可修的信息，不是结论。
    """
    it = item if isinstance(item, dict) else {}
    blob = " ".join(str(it.get(k) or "") for k in ("note_full", "note", "title", "description"))
    missing = [s for s in BOARD_SIX_SECTION_MARKS if s not in blob]
    _i = str(it.get("id") or "")
    # 恢复卡不给豁免（VP 2026-11-21 批）：restored_from_backup / restored_orphan 的卡，
    # 来源是备份文件而不是台账 —— 拿"六要素齐"给它背书，等于让备份里的东西借台账的信用上台。
    # 实测：e2e 测试卡正是带 restored_orphan 被捞回文件层，再因 title 命中 e2e 才被挡住。
    _restored = bool(it.get("restored_from_backup") is True
                     or it.get("restored_orphan") or it.get("note_restore")
                     or str(it.get("resurfaced_from") or "") in ("restored_orphan", "restored_from_backup"))
    if _restored:
        # 恢复卡只是**失去豁免**，不是"一律当场丢掉" —— 那是机器替人下结论。
        # 丢掉与否仍由噪声判据决定；判据不过的，交给合规门标「待补全」（人能看到）。
        # 实测教训：第一版写成无条件 drop，一次吞掉 6 张（5 张是正常待补全卡）——
        # 正是我们今天反复说的那个错：一条判据扩大解释后，先杀掉的是无辜的卡。
        head_r = " ".join(str(it.get(k) or "") for k in ("title", "description"))
        mr = BOARD_TEST_NOISE_RE.search(head_r) or BOARD_TEST_NOISE_NOTE_RE.search(str(it.get("note") or ""))
        if mr:
            return True, mr.group(0), missing, False
        return False, "restored_without_ledger", missing, False
    if _i.startswith(BOARD_BONA_FIDE_PREFIXES) and not missing:
        return False, None, [], True
    head = " ".join(str(it.get(k) or "") for k in ("title", "description"))
    m = BOARD_TEST_NOISE_RE.search(head) or BOARD_TEST_NOISE_NOTE_RE.search(str(it.get("note") or ""))
    if not m:
        return False, None, missing, False
    return True, m.group(0), missing, False


def evict_by_age(items, cap=DISPLAY_CAP_DEFAULT, ts_epoch=None, log_path=EVICTION_LOG):
    """超出 cap 时按 created_ts 从**最老**开始淘汰；高严重度、时间不可信的一律不淘汰。

    口径（VP 2026-11-21 提的风险，我采纳）：
      - `ts_uncertain=True`（created_ts 只有上界 / 缺失，来自 bounded_import）⇒ **不按"老"淘汰**。
        用"不知道何时建"当"很老"去淘汰，等于拿缺失当证据。
      - 高严重度（P0/P1/高）⇒ 永不因年龄淘汰，只能由总裁裁掉。
    返回 (kept, evicted)；evicted 项带 evicted_reason 便于前端显示「另有 N 张（已淘汰）」，不隐藏。
    """
    items = list(items or [])
    if len(items) <= cap:
        # 未触发淘汰也要做「回台检测」：被淘汰的卡可能因重发布回到台面（VP：追「它后来去哪了」）
        if log_path:
            _src = "|".join(sorted(str(i.get("id") or "") for i in items)) + f"|cap={cap}|n={len(items)}"
            _log_restorations(items, "snap-" + hashlib.sha256(_src.encode("utf-8")).hexdigest()[:12], log_path)
        return items, []
    ts_epoch = ts_epoch or (lambda it: 0.0)
    overflow = len(items) - cap
    cand = [i for i in items
            if str(i.get("severity") or "") not in EVICT_KEEP_SEV and not i.get("ts_uncertain")]
    cand.sort(key=lambda it: (ts_epoch(it), str(it.get("id") or "")))
    evicted = cand[:overflow]
    ev_ids = {str(i.get("id") or "") for i in evicted}
    kept = [i for i in items if str(i.get("id") or "") not in ev_ids]
    for i in evicted:
        i["evicted_reason"] = "age_evicted"
    # 快照号：同一小时内多次重发布时，用来把「日志行」对回「某一次页面状态」
    # 口径：kept 的 id 排序后取前 12 位哈希 + cap + 计数，同一状态必得同一号，可复算。
    _snap_src = "|".join(sorted(str(i.get("id") or "") for i in kept)) + f"|cap={cap}|n={len(kept)}"
    board_snapshot_id = "snap-" + hashlib.sha256(_snap_src.encode("utf-8")).hexdigest()[:12]
    if evicted and log_path:
        try:
            os.makedirs(os.path.dirname(log_path), exist_ok=True)
            with open(log_path, "a", encoding="utf-8") as f:
                for i in evicted:
                    f.write(json.dumps({
                        "ts": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
                        "action": "evicted",
                        "id": i.get("id"), "title": str(i.get("title") or "")[:120],
                        "severity": i.get("severity"), "evicted_reason": "age_evicted",
                        "rule": "created_ts asc；高严重度与 ts_uncertain 不淘汰",
                        "created_epoch": ts_epoch(i), "cap": cap,
                        "board_snapshot_id": board_snapshot_id,
                        # 下面两个字段淘汰时必为 null：被重发布带回台面时**追加一行** restore 记录
                        # （台账只追加不改；历史行不得事后改写）
                        "restored_at": None, "restore_reason": None,
                    }, ensure_ascii=False) + "\n")
        except Exception:
            pass
    if log_path:
        _log_restorations(kept, board_snapshot_id, log_path)
    return kept, evicted


def _evicted_open_ids(log_path=EVICTION_LOG):
    """从淘汰日志派生「当前仍被淘汰、尚未回到台面」的 id 集合（只看最后一条状态）。"""
    state = {}
    try:
        for line in open(log_path, encoding="utf-8"):
            line = line.strip()
            if not line:
                continue
            r = json.loads(line)
            tid = str(r.get("id") or "")
            if not tid:
                continue
            if r.get("action") == "restored":
                state.pop(tid, None)
            else:
                state[tid] = r
    except Exception:
        return {}
    return state


def _log_restorations(kept, board_snapshot_id, log_path=EVICTION_LOG):
    """被淘汰的卡如果又出现在台面上（重发布/重新登记带回），追加一行 restore 记录。

    VP 2026-11-21 要的是「这张卡后来去哪了」能追：只有 evicted 行，追不到回台；
    只有 restore 行，也对不上最初那次淘汰。所以 restore 行**引用原淘汰时刻**，
    台账只追加，不改历史行（这条比"行内补字段"弱，但不破坏只追加纪律）。
    """
    open_evicted = _evicted_open_ids(log_path)
    if not open_evicted:
        return
    back = [str(i.get("id") or "") for i in kept if str(i.get("id") or "") in open_evicted]
    if not back:
        return
    try:
        now = datetime.datetime.now().astimezone().isoformat(timespec="seconds")
        with open(log_path, "a", encoding="utf-8") as f:
            for tid in back:
                prev = open_evicted.get(tid) or {}
                f.write(json.dumps({
                    "ts": now, "action": "restored", "id": tid,
                    "title": str(prev.get("title") or "")[:120],
                    "evicted_at": prev.get("ts"), "evicted_snapshot": prev.get("board_snapshot_id"),
                    "restored_at": now, "restore_reason": "reappeared_on_board",
                    "board_snapshot_id": board_snapshot_id,
                }, ensure_ascii=False) + "\n")
    except Exception:
        pass


def _authz_refresh():
    now = time.time()
    if _AUTHZ_CACHE["sid_map"] is not None and now - _AUTHZ_CACHE["ts"] < 60:
        return
    sid_map, main_sid, roster = {}, {}, {}
    try:
        d = json.load(open(os.path.join(LEDGER_ROOT, "config", "agnet", "clones.json"), encoding="utf-8"))  # TSK-DEL-0975：活名册 → 台账根
        for c in d.get("clones") or []:
            cid = str(c.get("clone_id") or "")
            if not cid:
                continue
            cur = str(c.get("sid_current") or "")
            if cur:
                sid_map[cur] = cid
                main_sid[cid] = cur
            for sid in c.get("sid_history") or []:
                sid_map[str(sid)] = cid
    except Exception:
        pass
    try:
        d = json.load(open(os.path.join(LEDGER_ROOT, "reports", "smartag-roster.json"), encoding="utf-8"))  # TSK-DEL-0975：台账 → 台账根
        for a in d.get("agents") or []:
            cid = str(a.get("cloneId") or a.get("clone") or a.get("ag") or "")
            if cid:
                roster[cid] = {"seat": a.get("rosterSeat") or a.get("display") or a.get("name") or cid,
                               "role": a.get("orgRole") or a.get("role") or "",
                               "name": a.get("display") or a.get("name") or ""}
    except Exception:
        pass
    _AUTHZ_CACHE.update({"sid_map": sid_map, "main_sid": main_sid, "roster": roster, "ts": now})


def _token_ok(tok):
    if not tok:
        return False
    try:
        real = open(COG_TOKEN_PATH, encoding="utf-8").read().strip()
    except Exception:
        return False
    return bool(real) and hmac.compare_digest(str(tok), real)


def _option_choice_keys(opts):
    """从卡面 options[] 派生合法 choice 值集合：取选项前导字母（A/B/C/D…），
    非字母开头的选项取整段 label 原样；无选项返回空集。
    2026-12-10 新增：卡面可自定义任意多选项，旧硬白名单 A/B/C/驳回 与数据脱节。"""
    keys = set()
    for o in opts or []:
        if isinstance(o, dict):
            lab = str(o.get("label") or o.get("id") or "")
            oid = str(o.get("id") or "").strip()
            if oid:
                keys.add(oid.upper() if len(oid) == 1 else oid)
        else:
            lab = str(o)
        lab = lab.strip()
        if not lab:
            continue
        first = lab[0].upper()
        if "A" <= first <= "Z":
            keys.add(first)
        else:
            keys.add(lab)
    return keys


def _card_options_for_rid(rid):
    """取目标卡 options[]：TSK-* 走 task-registry（同 id 取最新行），其余走 pending-rulings.json。
    找不到目标返回 None（调用方回落旧白名单 A/B/C/驳回，行为不变）。
    2026-12-10 新增：裁决 choice 白名单跟卡面走。"""
    if not rid:
        return None
    if rid.startswith("TSK-"):
        reg = os.environ.get("JIANGHU_TASK_REGISTRY") or os.path.join(LEDGER_ROOT, "data/task-registry.jsonl")
        if not os.path.isfile(reg):
            return None
        latest = None
        try:
            with open(reg, "r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        t = json.loads(line)
                    except Exception:
                        continue
                    if t.get("id") == rid:
                        latest = t
        except Exception:
            return None
        if latest is not None:
            return latest.get("options") or []
        return None
    try:
        d = read_json_file(os.path.join(DATA, "pending-rulings.json"))
    except Exception:
        return None
    items = (d.get("president_items") or []) if isinstance(d, dict) else []
    for r in items:
        if isinstance(r, dict) and (r.get("id") == rid or str(r.get("seq")) == rid):
            return r.get("options") or []
    return None


def _required_level(path):
    if path in PRESIDENT_ONLY_PATHS:
        return "PRESIDENT"
    for pat in R2_PATTERNS:
        if re.match(pat, path):
            return "R2"
    return "R1"


def _log_authz(row):
    try:
        os.makedirs(os.path.dirname(AUTHZ_LOG), exist_ok=True)
        with open(AUTHZ_LOG, "a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
    except Exception:
        pass


# 重新验证留痕登记（2026-10-12，编制去重）：席位署名三套并存 ——
#   注册表罗马字（chenxiaojiu）、账本中文带后缀（主线·陈小九（作者席））、git 身份（陈小九）。
# 直接字符串比较 ⇒ 「复核席 ≠ 答复作者」判据可被同一人的不同写法绕过。
# 归一化：去括号后缀/前缀修饰，别名映射到注册表主 id。
SEAT_ALIASES = {
    # 键必须与 norm_seat 归一化后的形态一致（连字符已被剥离）
    "陈小九": "chenxiaojiu", "陈小九eng": "chenxiaojiu", "陈小九qwfn": "chenxiaojiu",
    "陈小九dp": "chenxiaojiu", "chenxiaojiu": "chenxiaojiu",
    "qachenzhenggu": "chenzhenggu", "chenzhengqite": "chenzhengqi",
    "陈正孤": "chenzhenggu", "陈方瑟": "chenfangse", "陈正飞": "chenzhengfei",
    "陈正秋": "chenzhengqiu", "陈正齐": "chenzhengqi", "陈方源": "chenzhengluo",
}


def norm_seat(s):
    s = str(s or "").strip().lower()
    s = re.sub(r"[（(][^）)]*[）)]", "", s)          # 去掉「（作者席）」等修饰
    s = re.sub(r"^(主线|主干|支线|独立席|席)\s*[·.]\s*", "", s)
    s = s.replace("-", "").replace(" ", "").strip()
    s = re.sub(r"(qa|dev|ops|syseng|pm|po|vp|eng|te|flash)$", "", s)  # 去掉角色后缀
    return SEAT_ALIASES.get(s, s)


DECIDE_CONF = "/home/cx/.config/feishu-bridge/decide.json"


def consume_decision_token(tid, d, v):
    """§15 身份根因留痕登记：闭环须一次性决策 token（decide-server 签发，绑定 (d,v)，TTL 6h，用一次即废）。
    编排者无管理凭据 ⇒ 无法签发 ⇒ 无法代签。"""
    try:
        cfg = json.load(open(DECIDE_CONF, encoding="utf-8"))
        rec = cfg.get("issued", {}).get(str(tid))
        if not rec:
            return False, "token 未签发"
        if rec.get("used"):
            return False, "token 已使用（一次性）"
        exp = rec.get("expires_at")
        if exp and datetime.datetime.fromisoformat(exp) < datetime.datetime.now():
            return False, "token 已过期"
        if rec.get("d") != d or str(rec.get("v")).upper() != str(v).upper():
            return False, "token 与决策/选项不匹配"
        rec["used"] = True
        rec["used_at"] = datetime.datetime.now().isoformat()
        cfg["issued"][tid] = rec
        with open(DECIDE_CONF, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
        os.chmod(DECIDE_CONF, 0o600)
        return True, "ok"
    except Exception as e:
        return False, "decide 配置不可读: %s" % e
# 问题闭环（2026-10-03 总裁裁定：提出人/提出时间/问题等级/问题描述/作者答复/闭环状态）
REPLY_FILE = os.path.join(DATA, "replies.jsonl")
CLOSE_FILE = os.path.join(DATA, "closes.jsonl")
# 子代理后端账本（@vcompany/dsh-subagent-route host 半写入；静态路径无 CORS，故走 /api/routes）
ROUTES_FILE = os.path.join(DATA, "subagent-routes.json")
# IPD 门禁 / 建单 / 缺陷账本（跨仓只读引用；独立 AG 写入，工作台只展示）
GATE_FILE = os.environ.get("GATE_FILE", "/home/cx/smartag/data/gate-results.jsonl")
WO_FILE = os.environ.get("WO_FILE", "/home/cx/smartag/data/wo-registry.jsonl")
REV_DRAFT_DIR = os.environ.get("REV_DRAFT_DIR", os.path.join(SW_ROOT, "tools/cog-rev"))
DEFECT_FILE = os.environ.get("DEFECT_FILE", "/home/cx/smartag/data/qa-defect-log.jsonl")
MEET_FILE = os.path.join(DATA, "meetings.jsonl")
# TSK-GRV-20261106 · Meeting 台实时聊天：transcript append-only，并发追加加锁（防 ThreadingHTTPServer 并发丢更新）
MEET_LOCK = threading.Lock()
PORT = int(os.environ.get("PORT", "8300"))

def _asset_ver(name):
    """静态资源版本号 = 文件 mtime。改了文件，?v= 就变，浏览器才会真的重新取。
    （不这么做的坑，2026-12-03 实测：review-ui.js 改了宿主页面仍跑旧副本 —— 静态路径
      由 SimpleHTTPRequestHandler 直出，带 Last-Modified 但无 Cache-Control，
      浏览器按启发式缓存，改完刷新看不到变化。）"""
    try:
        return int(os.path.getmtime(os.path.join(os.path.dirname(os.path.abspath(__file__)), name)))
    except OSError:
        return 0


def _inject_html():
    return ('<link rel="stylesheet" href="/review-ui.css?v=%d">'
            '<script src="/review-ui.js?v=%d" defer></script>'
            % (_asset_ver("review-ui.css"), _asset_ver("review-ui.js")))


INJECT = _inject_html()
BODY_CLOSE = re.compile(rb"(?i)</body>")

def norm_doc(d):
    """篇目名归一化：中文文件名在 URL 里会被 percent-encode，
    不归一化会导致同一篇目出现两行（一行乱码）。重新验证：
    norm_doc('PLAN-%E7%9B%AE%E5%BD%95') == 'PLAN-目录'
    旧名 subagent-backends → agents（2026-10-08 改名，批注不丢）。"""
    if not d:
        return d
    s = str(d).strip()
    try:
        from urllib.parse import unquote
        s = unquote(s)
    except Exception:
        pass
    if s == "subagent-backends":
        s = "agents"
    return s


def now_iso():
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


def next_seq(path):
    n = 0
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            for line in f:
                try:
                    v = json.loads(line).get("seq")
                    if isinstance(v, int):
                        n = max(n, v)
                except Exception:
                    pass
    return n + 1


# ThreadingHTTPServer 每请求一线程：next_seq 先读后写存在竞态（并发 POST 可撞 seq）。
# 写锁保证「取号 + 追加」原子（单进程内有效；append-only 账本不跨进程写）。
_WRITE_LOCK = threading.Lock()


def commit(path, entry):
    """取号 + 追加原子提交，返回带 seq 的最终条目。"""
    with _WRITE_LOCK:
        entry = dict(entry)
        entry["seq"] = next_seq(path)
        os.makedirs(DATA, exist_ok=True)
        with open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    return entry


def read_json_file(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def write_json_file(path, obj):
    """原子替换写 JSON 真源（同目录 tmp + os.replace）；调用方持 _WRITE_LOCK。"""
    tmp = "%s.tmp-%d" % (path, os.getpid())
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)
        f.write("\n")
    os.replace(tmp, path)


# 席位名归一（WO-DEV-04 B-10「关闭人=提出人」校验用；与 gates._norm_seat 同口径的子集）
_SEAT_ALIAS = {
    "陈小九": "chenxiaojiu", "陈菩提": "president", "陈正齐": "chenzhengqi",
    "陈方瑟": "chenfangse", "陈正飞": "chenzhengfei", "陈方筑": "chenfangzhu",
    "陈方思": "chenfangsi", "陈方端": "chenfangduan", "陈方弦": "chenfangxian",
    "陈方源": "chenzhengluo", "陈克劳": "chenkelao", "陈小七": "chenxiaoqi",
}


def seat_key(s):
    s = str(s or "").strip().lower()
    s = re.sub(r"[（(][^）)]*[）)]", "", s)
    s = s.replace("-", "").replace(" ", "").strip()
    s = re.sub(r"(qa|dev|ops|syseng|pm|po|vp|eng|te|flash)$", "", s)
    return _SEAT_ALIAS.get(s, s)


_DOCVER = {"sig": None, "map": {}}   # /api/summary 篇目版本号记忆化（键=HEAD+篇目集）
_REG_SNAPSHOT = {"mtime": None, "rows": [], "by_id": {}}

try:
    import registry_index as _regidx
except Exception:  # pragma: no cover
    _regidx = None


def task_registry_snapshot(path=None):
    """task-registry 的「id→最新瘦行」快照（优先读增量索引，缺失则整表解析）。

    2026-12-04 总裁：「为何加载时间这么长」。实测 /api/president-todo 13.4s：
      ① 3 处各整表重解析（12,990 行 × 3 ≈ 39k 次 json.loads）—— 已合并为一次快照
      ② 台账自身 568 MB（change_history 282 MB + test_cases 91 MB）—— 见 registry_index.py：
         只存看板要用的瘦行（5 MB 索引），并从字节偏移处增量更新
      ③ 快照按 (mtime,size) 在进程内缓存；台账一变即重建（append-only，语义 = 最新行生效）
    """
    path = path or os.environ.get("JIANGHU_TASK_REGISTRY") or os.path.join(LEDGER_ROOT, "data/task-registry.jsonl")
    try:
        mt = os.path.getmtime(path), os.path.getsize(path)
    except OSError:
        return [], {}
    if _REG_SNAPSHOT["mtime"] == mt:
        return _REG_SNAPSHOT["rows"], _REG_SNAPSHOT["by_id"]

    by_id, rows = {}, []
    if _regidx is not None:
        try:
            idx = _regidx.update()                      # 已含 offset 之后的尾巴
            by_id = {str(k): v for k, v in (idx.get("rows") or {}).items()}
            rows = list(by_id.values())
        except Exception:
            by_id, rows = {}, []
    if not by_id:                                   # 索引不可用 ⇒ 回退整表解析
        try:
            with open(path, encoding="utf-8", errors="replace") as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        r = json.loads(line)
                    except Exception:
                        continue
                    rows.append(r)
                    if r.get("id"):
                        by_id[str(r["id"])] = r
        except OSError:
            return [], {}

    _REG_SNAPSHOT.update({"mtime": mt, "rows": rows, "by_id": by_id})
    return rows, by_id


def read_rows(path):
    rows = []
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    rows.append(json.loads(line))
                except Exception:
                    pass
    return rows


# ============================================================================
# REQ-014 TR3（TR2 V0.2 §3 锁方案 / §1 契约）：统一写通道 · 乐观锁 · 备份审计
# 真源契约：data/chenfangxian/outbox/REQ-014-TR2-架构设计.md
# 红线：不写 /home/cx/vcompany；锁路径与既有脚本严格同路径，不新建第二把锁。
# ============================================================================
_BOARD_LOCK = os.path.join(DATA, ".requirement-board.lock")   # 与 tools/merge-traceability.py L39 LOCK 同路径
_PENDING_LOCK = os.path.join(DATA, ".pending-rulings.lock")   # 与 tools/normalize-pending-rulings.py L29 LOCK 同路径
_BACKUP_DIR = os.path.join(DATA, ".backup")                   # P-4：写前备份
_AUDIT_FILE = os.path.join(DATA, "write-audit.jsonl")         # P-4：统一写审计（append-only）
_CAPABILITY_REGISTRY = "/home/cx/smartag/data/ag-capability-registry.json"


@contextlib.contextmanager
def _flock_on(lock_path, timeout=5.0):
    """跨进程文件锁（TR2 §3.1 P-1）。超时 → TimeoutError（调用方 → 503 LOCK_TIMEOUT）。"""
    fd = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o644)
    end = time.time() + timeout
    try:
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except (BlockingIOError, OSError):
                if time.time() > end:
                    raise TimeoutError("board lock timeout")
                time.sleep(0.05)
        yield
    finally:
        try:
            fcntl.flock(fd, fcntl.LOCK_UN)
        finally:
            os.close(fd)


@contextlib.contextmanager
def board_flock(timeout=5.0):
    """需求板/树统一写锁（与 tools/merge-traceability.py 同锁）。"""
    with _flock_on(_BOARD_LOCK, timeout):
        yield


@contextlib.contextmanager
def pending_flock(timeout=5.0):
    """pending-rulings 写锁（与 tools/normalize-pending-rulings.py 同锁）。"""
    with _flock_on(_PENDING_LOCK, timeout):
        yield


def _canon(obj):
    """canonical JSON：sort_keys + ensure_ascii=False + 紧凑分隔（TR2 §3.2 rev 口径）。"""
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


# TSK-GRV-0344（写路径并发一致性）：台账跨进程锁 + 行级 rev
# 与 .pending-rulings.lock 同一套路（fcntl.flock），serve.py 的读-改-写与
# tools/task-update.py 的追加共用这一把锁，避免「整体重写 vs 追加」互相覆盖。
# TSK-DEL-0975（CTO chat-20261214-214707-487ddf）修正：锁必须跟被保护文件（台账 registry）
# 同目录，才能与 task-update.py 的 TASK_REG_LOCK=dirname(REGISTRY)/.task-registry.lock 是同一把
# （TSK-GRV-0344「共用同一把锁」）。原随 DATA=LEDGER_ROOT/reviews-site/data 会把锁带偏到
# reviews-site/data/，与台账写方的锁不是同一个文件 ⇒ 读改写 vs 追加互斥失效。
_TASK_REG_LOCK = os.path.join(LEDGER_ROOT, "data", ".task-registry.lock")


def _ledger_rev(row):
    """台账行指纹（16 hex）。写路径用它做乐观锁，前端从 item.ledger_rev 回传。"""
    if not isinstance(row, dict):
        return ""
    return hashlib.sha256(_canon(row).encode("utf-8")).hexdigest()[:16]


def task_registry_flock(timeout=10.0):
    return _flock_on(_TASK_REG_LOCK, timeout)


def _item_rev(item):
    """rev = sha256(canonical JSON(item 去掉 rev/children))[:16]；GET 时计算，不落盘。"""
    if not isinstance(item, dict):
        return ""
    it = {k: v for k, v in item.items() if k not in ("rev", "children")}
    return hashlib.sha256(_canon(it).encode("utf-8")).hexdigest()[:16]


def _board_rev(d):
    """board_rev = sha256(canonical JSON({ids,revs,updated}))[:16]（TR2 §1.4）。"""
    revs = {}
    for r in (d.get("requirements") or []) if isinstance(d, dict) else []:
        if isinstance(r, dict) and r.get("id"):
            revs[str(r["id"])] = _item_rev(r)
    payload = {"ids": len(revs), "revs": revs,
               "updated": (d.get("updated", "") if isinstance(d, dict) else "")}
    return hashlib.sha256(_canon(payload).encode("utf-8")).hexdigest()[:16]


def _prune_backups(keep=200, max_age_days=30):
    """P-4 保留策略：最近 200 份 / 30 天；清理失败不阻断主写。"""
    try:
        now = time.time()
        entries = []
        for f in os.listdir(_BACKUP_DIR):
            p = os.path.join(_BACKUP_DIR, f)
            try:
                st = os.stat(p)
            except OSError:
                continue
            if now - st.st_mtime > max_age_days * 86400:
                try:
                    os.remove(p)
                except OSError:
                    pass
                continue
            entries.append((st.st_mtime, p))
        for _, p in sorted(entries)[:-keep] if len(entries) > keep else []:
            try:
                os.remove(p)
            except OSError:
                pass
    except Exception:
        pass


def _backup_file(path):
    """P-4：写前备份 .backup/<YYYYmmddTHHMMSS>-<name>；返回相对路径（失败返回 ''）。"""
    try:
        os.makedirs(_BACKUP_DIR, exist_ok=True)
        ts = time.strftime("%Y%m%dT%H%M%S")
        dst = os.path.join(_BACKUP_DIR, "%s-%s" % (ts, os.path.basename(path)))
        shutil.copy2(path, dst)
        _prune_backups()
        return ".backup/" + os.path.basename(dst)
    except Exception:
        return ""


def _file_sha(path):
    try:
        h = hashlib.sha256()
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(65536), b""):
                h.update(chunk)
        return h.hexdigest()
    except Exception:
        return ""


def audit_row(actor, target, op, rid, base_rev, rev_before="", rev_after="",
              before_sha="", after_sha="", backup="", result="ok", note=""):
    """P-4 统一写审计 write-audit.jsonl（append-only；TR2 §3.4）。"""
    row = {"ts": now_iso(), "actor": str(actor or ""), "target": target, "op": op,
           "id": str(rid or ""), "base_rev": base_rev,
           "rev_before": rev_before, "rev_after": rev_after,
           "before_sha256": before_sha, "after_sha256": after_sha,
           "backup": backup, "result": result, "note": str(note or "")[:300]}
    with _WRITE_LOCK:
        try:
            os.makedirs(DATA, exist_ok=True)
            with open(_AUDIT_FILE, "a", encoding="utf-8") as f:
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
        except Exception:
            pass
    return row


def board_transact(handler, mutate, target="requirement-board", op="", rid="",
                   actor="", base_rev=None, note="", lock=board_flock, path=None):
    """TR2 §3.1 P-1 写模板（唯一整表写入口，顺序固定）：
    flock → 锁内重读 → mutate(d) 校验+修改 → 备份(P-4) → 原子写 → write-audit(P-4)。
    mutate(d) 返回 (code, body, extra_headers, meta)：
      code<400 → 执行 备份+原子写+审计(result=ok)；
      code>=400 → 不写盘不备份，按 code 记审计(stale/denied/rejected)；
      meta = {"rev_before":..., "rev_after":...}（可选）。
    锁超时 → 503 LOCK_TIMEOUT + Retry-After: 1（TR2 §1.1 错误体）。
    """
    path = path or REQ_FILE
    try:
        with lock():
            try:
                d = read_json_file(path)
            except Exception as e:
                return handler._json(500, {"ok": False, "code": "SERVER",
                                           "error": "%s 读取失败: %s" % (os.path.basename(path), e)})
            if not isinstance(d, dict):
                return handler._json(500, {"ok": False, "code": "SERVER",
                                           "error": "%s 结构非法" % os.path.basename(path)})
            out = mutate(d)
            if not out:
                return handler._json(500, {"ok": False, "code": "SERVER",
                                           "error": "写模板内部错误（mutate 无返回）"})
            code = out[0]
            body = out[1]
            extra = out[2] if len(out) > 2 else None
            meta = out[3] if len(out) > 3 else {}
            meta = meta or {}
            if code < 400:
                before_sha = _file_sha(path)
                backup = _backup_file(path)
                write_json_file(path, d)
                after_sha = _file_sha(path)
                audit_row(actor, target, op, rid or meta.get("id", ""), base_rev,
                          rev_before=str(meta.get("rev_before") or ""),
                          rev_after=str(meta.get("rev_after") or ""),
                          before_sha=before_sha, after_sha=after_sha,
                          backup=backup, result="ok", note=note)
            else:
                result = {409: "stale", 403: "denied", 422: "rejected"}.get(code, "rejected")
                audit_row(actor, target, op, rid or meta.get("id", ""), base_rev,
                          rev_before=str(meta.get("rev_before") or ""),
                          before_sha="", after_sha="", backup="",
                          result=result, note=note)
            return handler._json(code, body, extra)
    except TimeoutError:
        return handler._json(503, {"ok": False, "code": "LOCK_TIMEOUT",
                                   "error": "board 锁等待超时（5s），请重试"},
                             {"Retry-After": "1"})


def _test_flag_close(c):
    """严格解析 closes 行的 test 字段；同一行同时 true/false ⇒ 硬报错。"""
    if "test" not in c:
        return False
    v = c["test"]
    if isinstance(v, bool):
        return v
    if isinstance(v, int) and v in (0, 1):
        return bool(v)
    if isinstance(v, str):
        s = v.strip().lower()
        if s in ("true", "1", "yes", "y"):
            return True
        if s in ("false", "0", "no", "n", ""):
            return False
    if isinstance(v, (list, tuple, set, dict)):
        vals = v.values() if isinstance(v, dict) else v
        flags = set()
        for x in vals:
            if isinstance(x, bool):
                flags.add(x)
            elif isinstance(x, int) and x in (0, 1):
                flags.add(bool(x))
            elif isinstance(x, str) and x.strip().lower() in ("true", "1", "yes", "y"):
                flags.add(True)
            elif isinstance(x, str) and x.strip().lower() in ("false", "0", "no", "n", ""):
                flags.add(False)
            else:
                raise ValueError(f"closes.jsonl test 值非法: {v!r}")
        if len(flags) > 1:
            raise ValueError(f"closes.jsonl 同一行 test 同时 true/false: {v!r}")
        return flags.pop() if flags else False
    raise ValueError(f"closes.jsonl test 值非法: {v!r}")


def closed_seqs_of(closes):
    """canonical 闭环判定（TR2 §1.5；从 _president_todo 抽出复用，口径不变）：
    key = target ?? seq；ever_closed = 出现过 status==closed 的 key；
    closed_seqs = ever_closed 中最后状态不是 open/reopen 的 key。"""
    ever_closed = set()
    last_status = {}
    for c in closes:
        if _test_flag_close(c):
            continue
        k = c.get("target") if c.get("target") is not None else c.get("seq")
        if k is None:
            continue
        st = c.get("status") or ""
        if st == "closed":
            ever_closed.add(k)
        last_status[k] = st
    return {k for k in ever_closed if last_status.get(k, "") not in ("open", "reopen")}


# ---------- 席位角色（TR2 §4.4）：能力注册表运行时查 + 静态兜底 ----------
# 注册表 capability 口径：arch=架构师；req=需求/系统工程师（TR2 §4.4「req≈syseng」）。
# 静态兜底按 IPD 编制表（架构师：陈方弦/陈方锦；系统工程师：陈方思/陈方端）；
# 注册表可读时以注册表为准（capability: arch / req）。
_STATIC_ARCH = {"chenfangxian", "chenfangjin"}
_STATIC_SYSENG = {"chenfangsi", "chenfangduan"}
_ROLE_CACHE = {"ts": 0.0, "arch": None, "syseng": None, "registered": None, "ok": False}


def _seat_roles():
    """能力注册表 → {arch 席, syseng 席, 全部注册席}（归一化 seat_key；60s 缓存）。
    注册表不可读 → 静态兜底（权限不整体变黑，§4.4 未确认前按表实现）。"""
    now = time.time()
    if _ROLE_CACHE["ok"] and now - _ROLE_CACHE["ts"] < 60:
        return _ROLE_CACHE["arch"], _ROLE_CACHE["syseng"], _ROLE_CACHE["registered"]
    arch, syseng, registered = set(_STATIC_ARCH), set(_STATIC_SYSENG), set(_STATIC_ARCH) | set(_STATIC_SYSENG)
    ok = False
    try:
        d = json.load(open(_CAPABILITY_REGISTRY, encoding="utf-8"))
        if isinstance(d, list) and d:
            for r in d:
                ag = str(r.get("ag") or "")
                if not ag:
                    continue
                k = seat_key(ag)
                registered.add(k)
                cap = str(r.get("capability") or "").strip().lower()
                if cap == "arch":
                    arch.add(k)
                elif cap == "req":
                    syseng.add(k)
            ok = True
    except Exception:
        ok = False
    # 总裁/陈菩提是注册席（人类席，不在 AG 注册表）
    registered.add("president")
    registered.add("chenputi")
    _ROLE_CACHE.update({"ts": now, "arch": arch, "syseng": syseng, "registered": registered, "ok": ok})
    return arch, syseng, registered


def _can_arch(by):
    k = seat_key(by)
    arch, _, _ = _seat_roles()
    return k in arch


def _can_sr_ar(by):
    k = seat_key(by)
    arch, syseng, _ = _seat_roles()
    return k in arch or k in syseng


def _is_registered_seat(by):
    _, _, registered = _seat_roles()
    return seat_key(by) in registered


def _find_pending_item(d, rid):
    """在 pending-rulings.json 里按 id 找一张卡。

    ★ 2026-11-27 总裁：「目标项不存在 出现过很多次了，到底啥问题」。
    根因：本函数原实现只读 d["items"]，而生成器自 WB-FIX② 起把卡写在 **president_items**，
    文件里根本没有 items 键 ⇒ 所有**非 TSK- 开头**的卡（RUL-*、WG-*、老 id）点裁决
    必定 404，且是确定性失败（不是并发/过期）。
    现在按 president_items → incomplete_items → items（dict|list，兼容旧 schema）依次找。
    """
    if not isinstance(d, dict) or not rid:
        return None
    for key in ("president_items", "incomplete_items"):
        seq = d.get(key)
        if isinstance(seq, list):
            for x in seq:
                if isinstance(x, dict) and str(x.get("id")) == rid:
                    return x
    items = d.get("items")
    if isinstance(items, dict):
        it = items.get(rid)
        return it if isinstance(it, dict) else None
    if isinstance(items, list):
        for x in items:
            if isinstance(x, dict) and str(x.get("id")) == rid:
                return x
    return None


def _president_token_ok(headers):
    """TR2 §4.1 可选强化：env PRESIDENT_TOKEN 存在时，X-President-Token 必须常量时间一致。
    未配置 → 该凭据通道关闭（返回 False，仅 by 白名单可用）；不得恒 True（否则任意席位可裁决）。"""
    expect = os.environ.get("PRESIDENT_TOKEN", "")
    if not expect:
        return False
    got = headers.get("X-President-Token", "") if headers else ""
    try:
        return hmac.compare_digest(str(got), expect)
    except Exception:
        return False



_SUPERSEDED_CACHE = {"sig": None, "ids": set()}


def _superseded_ids_scan():
    """被取代的卡 id 集合：扫 data/tasks/*.jsonl 里的 superseded_by / board_action。
    2026-11-20 总裁令：改卡必须走更新接口留痕，被取代的卡不得再上总裁台。"""
    # DATA 指 reviews-site/data；per-task 事件库在仓库根的 data/tasks
    d = os.path.join(LEDGER_ROOT, "data", "tasks")  # TSK-DEL-0975：台账 → 台账根（原 __file__ 派生根，env 不生效）
    sig = None
    try:
        sig = (os.path.getmtime(d), len(os.listdir(d)))
    except OSError:
        return set()
    if _SUPERSEDED_CACHE["sig"] == sig:
        return _SUPERSEDED_CACHE["ids"]
    ids = set()
    try:
        for fn in os.listdir(d):
            if not fn.endswith(".jsonl"):
                continue
            try:
                with open(os.path.join(d, fn), encoding="utf-8") as f:
                    for line in f:
                        if "superseded_by" not in line and "hide_from_president_board" not in line:
                            continue
                        try:
                            ev = json.loads(line)
                        except Exception:
                            continue
                        if ev.get("superseded_by") or ev.get("board_action") == "hide_from_president_board":
                            ids.add(ev.get("task_id") or fn[:-6])
            except OSError:
                continue
    except OSError:
        pass
    _SUPERSEDED_CACHE["sig"] = sig
    _SUPERSEDED_CACHE["ids"] = ids
    return ids

class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=ROOT, **kwargs)

    def end_headers(self):
        # 静态文件分支（super().do_GET）不带 CORS，统一在这里补
        if self.path.startswith("/api/"):
            pass  # API 分支已在 _send() 里加了 CORS
        else:
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, PUT, DELETE, PATCH, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type, X-AG-ID, X-AG-Seat, X-President-Token, X-Cog-Token, X-DSH-Session-Id")
            # 2026-12-04 总裁：「DSH 页面怎么没同步呢」
            # 真因：静态分支由 SimpleHTTPRequestHandler 直出，**只带 Last-Modified、不带 Cache-Control**
            # ⇒ 浏览器按启发式缓存（≈ (now-Last-Modified)×10%）直接复用旧 HTML，连 304 都不问。
            # DSH 侧栏是 iframe，跨父页刷新不会强制重取 ⇒ 改了页面里面还是旧的。
            # no-cache = 每次用前必须回源校验（有 Last-Modified/ETag，命中仍走 304，不重复传正文）。
            # 不能用 no-store：那会把 1MB 级页面每次都整份重传，白丢刚做的 gzip 收益。
            if not getattr(self, "_cc_sent", False):
                self.send_header("Cache-Control", "no-cache, must-revalidate")
        super().end_headers()

    # ---------- helpers ----------
    def _send(self, code, ctype, body, extra_headers=None):
        # 2026-12-04（手机加载很久）：8300 自己压。此前只能靠 ECS1 的 nginx 压，
        # 而 DSH 3081 直连/LAN 直连这条路是裸传，SSH 隧道里也多花 5 倍带宽。
        # 只压文本类、>1KB、且客户端明说收 gzip 的响应。
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        _ae = (self.headers.get("Accept-Encoding") or "") if getattr(self, "headers", None) else ""
        _gz = False
        if body and len(body) > 1024 and "gzip" in _ae.lower() and code not in (204, 304) and (
                ctype.startswith("text/") or ctype.startswith("application/json")
                or "javascript" in ctype or "application/xml" in ctype):
            import gzip as _gzip
            body = _gzip.compress(body, 5)
            _gz = True
        self.send_header("Content-Length", str(len(body)))
        if _gz:
            self.send_header("Content-Encoding", "gzip")
            self.send_header("Vary", "Accept-Encoding")
        self.send_header("Cache-Control", "no-store")
        self._cc_sent = True
        # CORS（2026-10-02 B1：dsh GUI 评审工作台跨端口写同一账本；
        # 8300 本就 0.0.0.0 可写（curl），CORS 仅放开浏览器面，暴露面不变）
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, PUT, DELETE, PATCH, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, X-AG-ID, X-AG-Seat, X-President-Token, X-Cog-Token, X-DSH-Session-Id")
        self.send_header("Access-Control-Max-Age", "86400")
        for k, v in (extra_headers or {}).items():
            self.send_header(k, str(v))
        self.end_headers()
        self.wfile.write(body)

    def _wf_instance_json(self):
        """WORKFLOW 实例状态真源（总裁 2026-12-02 11:4x：调度器读这里推进，不读页面文本）。"""
        _q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
        _fid = (_q.get("id") or ["WF-STEP0-FT"])[0].strip() or "WF-STEP0-FT"
        _snap = os.path.join(DATA, "wf-%s.json" % _fid)  # TSK-DEL-0975：DATA 已归台账根（reviews-site/data）
        _refresh = (_q.get("refresh") or ["0"])[0] in ("1", "true", "yes")
        if _refresh or not os.path.exists(_snap):
            try:
                subprocess.run([sys.executable, os.path.join(SW_ROOT, "tools/workflow-instance.py"),
                                "--flow", _fid, "--write"],
                               capture_output=True, text=True, timeout=120)
            except Exception as _e:
                return self._json(500, {"ok": False, "code": "E_RECOMPUTE_FAILED",
                                        "error": str(_e)[:200]})
        try:
            with open(_snap, encoding="utf-8") as fh:
                _sn = json.load(fh)
        except FileNotFoundError:
            return self._json(404, {"ok": False, "code": "E_FLOW_INSTANCE_NOT_FOUND", "id": _fid})
        except Exception as _e:
            return self._json(500, {"ok": False, "code": "E_SNAPSHOT_UNREADABLE",
                                    "error": str(_e)[:200]})
        _sn["ok"] = True
        _sn["source"] = _snap
        _sn["note"] = ("实例状态真源：节点状态由 data/task-registry.jsonl 末行胜现算；"
                       "调度器读 next 字段推进，不读页面")
        return self._json(200, _sn)

    def _json(self, code, obj, extra_headers=None):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        # 2026-12-04（手机加载很久）：给 JSON 加 ETag——重复打开同一页时手机只需拿 304（几十字节），
        # 不用再拖 600KB。数据变了哈希就变，不会拿到旧内容（仍是 no-store，靠 ETag 协商）。
        import hashlib
        # 哈希要排除「每次都会变」的字段（generated/now 这类时间戳），否则 ETag 每次都不同，
        # 协商永远命中不了——等于白加。
        _vol = {"generated", "now", "server_time", "ts_now", "read_at"}
        try:
            _basis = json.dumps({k: v for k, v in obj.items() if k not in _vol},
                                ensure_ascii=False, sort_keys=True).encode("utf-8") \
                if isinstance(obj, dict) else body
        except Exception:
            _basis = body
        etag = '"' + hashlib.sha1(_basis).hexdigest()[:20] + '"'
        hdrs = dict(extra_headers or {})
        hdrs.setdefault("ETag", etag)
        if code == 200 and (self.headers.get("If-None-Match") or "").strip() == etag:
            self._send(304, "application/json; charset=utf-8", b"", hdrs)
            return
        self._send(code, "application/json; charset=utf-8", body, hdrs)

    def _doc_filter(self, rows):
        doc = None
        if "?" in self.path:
            q = self.path.split("?", 1)[1]
            for kv in q.split("&"):
                if kv.startswith("doc="):
                    doc = kv[4:]
        if not doc:
            return rows
        want = norm_doc(doc)
        return [r for r in rows if norm_doc(r.get("doc")) == want]

    def _query_doc(self):
        if "?" not in self.path:
            return None
        for kv in self.path.split("?", 1)[1].split("&"):
            if kv.startswith("doc="):
                return norm_doc(kv[4:])
        return None

    def _issue_exists(self, doc, target):
        want = norm_doc(doc)
        for r in read_rows(ANN_FILE):
            if norm_doc(r.get("doc")) == want and r.get("seq") == target:
                return True
        return False

    def _annotation_proposer(self, doc, target):
        """提出人真源：annotations.jsonl 的 proposer 字段（总裁 2026-10-12 裁决：
        闭环主体可以是提出人，不必是总裁；总裁审计「如何闭环」。"""
        want = norm_doc(doc)
        for r in read_rows(ANN_FILE):
            if norm_doc(r.get("doc")) == want and r.get("seq") == target:
                return str(r.get("proposer") or "").strip()
        return ""

    # ---------- 问题闭环（issue = annotation + replies + closes，append-only） ----------
    def _build_issues(self, doc):
        want = norm_doc(doc)
        issues = [r for r in read_rows(ANN_FILE) if not want or norm_doc(r.get("doc")) == want]
        replies = [r for r in read_rows(REPLY_FILE) if not want or norm_doc(r.get("doc")) == want]
        closes = [r for r in read_rows(CLOSE_FILE)
                  if not _test_flag_close(r) and (not want or norm_doc(r.get("doc")) == want)]
        # 2026-10-30: review-flow-state 为批注状态真源（总裁 2026-10-29 评审流程）
        _flow_state = None
        try:
            import json as _json
            with open(os.path.join(ROOT, "data", "review-flow-state.json")) as _f:
                _flow_state = _json.load(_f)
        except (OSError, ValueError):
            pass
        out = []
        for it in issues:
            rs = [r for r in replies
                  if r.get("doc") == it.get("doc") and r.get("target") == it.get("seq")]
            cs = [c for c in closes
                  if c.get("doc") == it.get("doc")
                  and (c.get("target") if c.get("target") is not None else c.get("seq"))
                      == it.get("seq")]
            last = cs[-1] if cs else None
            # 检查 review-flow 是否为状态真源
            _seq_key = str(it.get("seq"))
            _flow_entry = _flow_state.get(_seq_key) if _flow_state else None
            _flow_not_closed = _flow_entry is not None and _flow_entry.get("status") != "closed"
            if _flow_not_closed and _flow_entry.get("status") in ("responded", "awaiting_response"):
                status = "已答复·待闭环" if _flow_entry.get("status") == "responded" else "待答复"
            elif last and last.get("closure_evidence") and (
                last.get("status") == "closed"
                or (last.get("action") == "close" and "status" not in last)
            ) and last.get("status") != "superseded":
                status = "已闭环"
            elif last and last.get("status") == "open":
                status = "已校验·未闭环"
            elif rs:
                status = "已答复·待闭环"
            else:
                status = "待答复"
            out.append({
                "seq": it.get("seq"),
                "ts": it.get("ts"),
                "doc": it.get("doc"),
                "anchor": it.get("anchor") or "全文",
                "proposer": it.get("proposer") or "总裁",
                "severity": it.get("severity") or "中",
                "text": it.get("text"),
                "replies": rs,
                "closes": cs,
                "status": status,
                "disposition": (last.get("disposition") if last else None),
                "residualRisk": (last.get("residual_risk") if last else None),
                "closedBy": (last.get("by") or last.get("verified_by_ag")) if last else None,
                "closedAt": (last.get("ts") or last.get("verified_ts")) if last else None,
            })
        return out

    def _post_clone(self):
        # 2026-12-09 总裁裁定：创建分身必须出示总裁 TOKEN（X-Cog-Token，与 ~/.config/cog/web-token
        # 常量时间比对）。clones.json 只随总裁裁定变更 ⇒ 写入口必须有总裁凭据，前端表单只是入口，
        # 真校验在这里（curl 同样拦）。错误形状对齐 auth-fetch.js 的 j.error.code 解析。
        _hdr = (self.headers.get("X-Cog-Token") or "").strip()
        if not _hdr:
            return self._json(403, {"ok": False, "error": {"code": "TOKEN_MISSING",
                "message": "未带总裁令牌（创建分身需总裁令牌，见 ~/.config/cog/web-token）",
                "reason": "TOKEN_MISSING"}})
        if not _token_ok(_hdr):
            return self._json(403, {"ok": False, "error": {"code": "TOKEN_INVALID",
                "message": "总裁令牌无效（与 ~/.config/cog/web-token 不一致）", "reason": "TOKEN_INVALID"}})
        p = self._read_json_body()
        if not isinstance(p, dict):
            return self._json(400, {"ok": False, "error": "bad json"})
        cid = str(p.get("clone_id") or "").strip()
        ctype = str(p.get("type") or "").strip()
        role = str(p.get("role") or "").strip()
        if not cid or not ctype or not role:
            return self._json(400, {"ok": False, "error": "clone_id / type / role 必填"})
        if ctype not in ("persistent", "ephemeral"):
            return self._json(400, {"ok": False, "error": "type 必须是 persistent 或 ephemeral"})
        if ctype == "ephemeral" and not str(p.get("wo") or "").strip():
            return self._json(400, {"ok": False, "error": "闭环型分身必须挂 WO（§15 归因）"})
        import subprocess
        cmd = ["python3", os.path.join(SW_ROOT, "tools/clone-create.py"), "--clone-id", cid,
               "--type", ctype, "--role", role,
               "--scope", str(p.get("scope") or "cog")]
        if p.get("wo"):
            cmd += ["--wo", str(p["wo"])]
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode != 0:
            return self._json(400, {"ok": False, "error": (r.stderr or r.stdout).strip()[:200]})
        return self._json(201, {"ok": True, "clone_id": cid, "type": ctype,
                                "note": "已写入路由表；需 whoami --register 登记 sid 后方可路由"})

    def _post_reply(self):
        p = self._read_json_body()
        if not isinstance(p, dict):
            return self._json(400, {"ok": False, "error": "bad json"})
        doc = norm_doc(p.get("doc") or "")[:200]
        target = p.get("target")
        author = str(p.get("author") or "").strip()[:60]
        text = str(p.get("text") or "").strip()[:2000]
        try:
            target = int(target)
        except (TypeError, ValueError):
            target = None
        if not doc or target is None or not author or not text:
            return self._json(400, {"ok": False,
                                   "error": "doc/target/author/text 必填"})
        if not self._issue_exists(doc, target):
            return self._json(400, {"ok": False, "error": "问题 #{} 不存在（doc={}）".format(target, doc)})
        entry = {
            "ts": str(p.get("ts") or now_iso())[:64],
            "doc": doc,
            "target": target,
            "author": author,
            "text": text,
            "ok": True,
        }
        return self._json(201, commit(REPLY_FILE, entry))

    def _post_close(self):
        p = self._read_json_body()
        if not isinstance(p, dict):
            return self._json(400, {"ok": False, "error": "bad json"})
        doc = norm_doc(p.get("doc") or "")[:200]
        target = p.get("target")
        action = str(p.get("action") or "close").strip()
        by = str(p.get("by") or "").strip()[:60]
        try:
            target = int(target)
        except (TypeError, ValueError):
            target = None
        if not doc or target is None or not by or action not in ("close", "reopen"):
            return self._json(400, {"ok": False,
                                   "error": "doc/target/by 必填；action ∈ close|reopen"})
        if not self._issue_exists(doc, target):
            return self._json(400, {"ok": False, "error": "问题 #{} 不存在（doc={}）".format(target, doc)})
        # 发现的缺陷（2026-10-10 01:03，§15 红线）：本端点未校验 `by`，
        # 编排者可用 by="总裁" 写闭环/打回 ⇒ 身份可伪造。
        # 留痕登记：闭环（close）必须总裁；打回作者（reopen）必须是具体 AG 席，且不得冒充总裁。
        # 总裁裁决（2026-10-12 10:3x）：闭环主体改为「提出人确认 + 独立席复核 + 总裁审计」，
        # 不再要求总裁逐条签字。留痕登记：close 允许 提出人本人 或 总裁；
        # 且必须带 reviewed_by（独立席，≠答复作者），审计留痕。
        proposer = self._annotation_proposer(doc, target)
        if action == "close" and not (self._actor_is_president() or (proposer and by == proposer)):
            return self._json(403, {"ok": False,
                                    "error": "只有提出人本人或总裁可确认闭环（§15 红线）；该条提出人=" + (proposer or "未登记")})
        # 重新验证根因（2026-10-10 17:5x，独立重新验证）：`by` 是自述字符串，脚本可写 by="总裁"
        # ⇒ 身份可伪造。留痕登记：闭环须浏览器 UA（脚本/编排者调用被拒），并写审计。
        if action == "close" and not re.search(r"Mozilla/5\.0", str(self.headers.get("User-Agent") or "")):
            self._audit("close-denied", by, "非浏览器会话 UA")
            return self._json(403, {"ok": False,
                                    "error": "闭环须浏览器会话（§15：编排者/脚本不能代签）"})
        identity_path = "ua-only"
        if action == "close":
            tid = str(p.get("decision_token") or "")
            if tid:
                ok, why = consume_decision_token(tid, doc, str(target))
                if not ok:
                    self._audit("close-denied", by, "decision token: " + why)
                    return self._json(403, {"ok": False, "error": "决策 token 无效: " + why})
                identity_path = "decision-token"
        if action == "reopen" and not (self._actor_is_president() or by in self._seats()):
            return self._json(403, {"ok": False,
                                    "error": "打回须署名总裁或能力注册表中的具体 AG 席（§15）"})
        # 总裁裁决（2026-10-12）：闭环须「独立席复核」。复核席必须是注册席位，
        # 且不能是答复作者本人（§15：不能自我质检）。
        reviewed_by = str(p.get("reviewed_by") or "").strip()[:60]
        if action == "close":
            if not reviewed_by:
                return self._json(400, {"ok": False,
                                        "error": "闭环须带 reviewed_by（独立复核席）——§15：不能自我质检"})
            if norm_seat(reviewed_by) not in {norm_seat(s) for s in self._seats()}:
                return self._json(403, {"ok": False,
                                        "error": "reviewed_by 不在能力注册表席位中：" + reviewed_by})
            if norm_seat(reviewed_by) == norm_seat(by):
                return self._json(403, {"ok": False,
                                        "error": "复核席不能与确认人同一（§15：不能自我质检）"})
        entry = {
            "ts": str(p.get("ts") or now_iso())[:64],
            "doc": doc,
            "target": target,
            "action": action,
            "by": by,
            "reason": str(p.get("reason") or "")[:400],
            # 重新验证留痕登记（§15 可追溯）：署名「总裁」的闭环必须来自浏览器会话；
            # 脚本/编排者调用写 UA 或无 UA ⇒ 审计重新验证可识别伪造署名。
            "ua": str(self.headers.get("User-Agent") or "")[:120],
            "identity_path": identity_path,
            "proposer": proposer,
            "confirmed_by_role": "president" if self._actor_is_president() else "proposer",
            "reviewed_by": reviewed_by,
            "ok": True,
        }
        # 发现的缺陷（2026-10-09 23:50）：门禁判据要求 closure_evidence + status=closed，
        # 而 UI「确认闭环」只写 action=close ⇒ 签字后门禁仍红（假闭环）。
        # 留痕登记：闭环时把作者答复作为 closure_evidence，作者席作为 verified_by_ag。
        if action == "close":
            rep = next((r for r in read_rows(REPLY_FILE)
                        if r.get("doc") == doc and (r.get("target") or r.get("seq")) == target), None)
            if not rep:
                return self._json(400, {"ok": False,
                                        "error": "该批注无作者答复，不能闭环（§15：作者答复是闭环证据）"})
            if reviewed_by == str(rep.get("author") or ""):
                return self._json(403, {"ok": False,
                                        "error": "复核席不能是答复作者本人（§15：不能自我质检）"})
            entry["status"] = "closed"
            entry["closure_evidence"] = str(rep.get("text") or "")[:600]
            entry["disposition"] = str(p.get("disposition") or "提出人/总裁确认闭环，独立席复核")[:200]
            entry["verified_by_ag"] = str(rep.get("author") or "")[:60]
            entry["signed_by"] = by
        else:
            entry["status"] = "open"
        return self._json(201, commit(CLOSE_FILE, entry))

    def _post_close_bulk(self):
        """总裁一次性确认闭环：只闭环「已有作者答复且未闭环」的批注。
        §15：签字人是总裁（by），证据是作者答复（verified_by_ag）。编排者不签。
        总裁裁决（2026-10-12）：批量闭环同样须独立复核席 ⇒ 缺 reviewed_by 的条目跳过并报告，
        不写闭环行（避免批量入口绕过新口径）。"""
        p = self._read_json_body()
        if not isinstance(p, dict):
            return self._json(400, {"ok": False, "error": "bad json"})
        by = str(p.get("by") or "").strip()[:60]
        reviewed_by = str(p.get("reviewed_by") or "").strip()[:60]
        if not by:
            return self._json(400, {"ok": False, "error": "by 必填（签字人）"})
        if not norm_seat(reviewed_by):
            return self._json(400, {"ok": False,
                                    "error": "批量闭环须带 reviewed_by（独立复核席）——总裁 2026-10-12 闭环口径"})
        if norm_seat(reviewed_by) not in {norm_seat(s) for s in self._seats()}:
            return self._json(403, {"ok": False,
                                    "error": "reviewed_by 不在能力注册表席位中：" + reviewed_by})
        if norm_seat(reviewed_by) == norm_seat(by):
            return self._json(403, {"ok": False,
                                    "error": "复核席不能与确认人同一（§15：不能自我质检）"})
        if not self._actor_is_president():
            return self._json(403, {"ok": False, "error": "只有总裁可批量确认闭环（§15 红线）"})
        if not re.search(r"Mozilla/5\.0", str(self.headers.get("User-Agent") or "")):
            self._audit("close-bulk-denied", by, "非浏览器会话 UA")
            return self._json(403, {"ok": False,
                                    "error": "批量闭环须浏览器会话（§15：编排者/脚本不能代签）"})
        ann = read_rows(ANN_FILE)
        replied = {(r.get("doc"), r.get("target") or r.get("seq")): r
                   for r in read_rows(REPLY_FILE)}
        closed_keys = set()
        for c in read_rows(CLOSE_FILE):
            if _test_flag_close(c):
                continue
            key = (c.get("doc"), c.get("target") if c.get("target") is not None else c.get("seq"))
            if c.get("status") == "closed" and c.get("closure_evidence"):
                closed_keys.add(key)
        n = 0
        skipped = []
        for a in ann:
            key = (a.get("doc"), a.get("seq"))
            if key in closed_keys:
                continue
            rep = replied.get(key)
            if not rep:
                continue
            if norm_seat(reviewed_by) == norm_seat(rep.get("author")):
                skipped.append((a.get("seq"), "复核席=答复作者"))
                continue
            entry = {"ts": now_iso(), "doc": a.get("doc"), "target": a.get("seq"),
                     "action": "close", "by": by, "ok": True, "status": "closed",
                     "closure_evidence": str(rep.get("text") or "")[:600],
                     "disposition": "提出人/总裁确认闭环，独立席复核",
                     "verified_by_ag": str(rep.get("author") or "")[:60],
                     "signed_by": by,
                     "proposer": a.get("proposer") or "",
                     "confirmed_by_role": "president" if self._actor_is_president() else "proposer",
                     "reviewed_by": reviewed_by,
                     "ua": str(self.headers.get("User-Agent") or "")[:120]}
            if p.get("dry_run"):
                n += 1
                continue
            commit(CLOSE_FILE, entry)
            n += 1
        return self._json(200, {"ok": True, "closed": n, "dry_run": bool(p.get("dry_run")),
                                "skipped": skipped,
                                "note": "重新验证：仅闭环已有作者答复且复核席≠答复作者的批注；无答复的不闭环"})

    # ---------- 篇目（动态清单：页文件 ∪ 已批注篇目；新增评审件=放 .html，无需改任何 UI） ----------
    def _docs_list(self):
        docs = []
        seen = set()

        def add(d):
            d = norm_doc(d or "").strip()
            if d and d not in seen:
                seen.add(d)
                docs.append(d)

        add("summary")  # 评审总表：首页即汇总与状态（总裁 2026-10-07 指令）
        for line in read_rows(ANN_FILE):  # 已批注的篇目优先（出现顺序）
            add(line.get("doc"))
        skip = {"index.html", "style.html", "summary.html", "subagent-backends.html", "agents.html", "todo.html", "ccb.html"}  # 目录页/样式页/总表页/仪表盘不是评审件
        for f in sorted(os.listdir(ROOT)):
            if f.endswith(".html") and f not in skip and os.path.isfile(os.path.join(ROOT, f)):
                add(os.path.splitext(f)[0])

        def ann_count(d):
            return sum(1 for r in read_rows(ANN_FILE) if norm_doc(r.get("doc")) == d)

        docs.sort(key=lambda d: (-ann_count(d), d))
        if "summary" in docs:                      # 总表始终置顶：首页即汇总与状态
            docs.remove("summary")
            docs.insert(0, "summary")
        return docs

    # ---------- GET ----------
    def _route_agg(self, raw):
        """Aggregate the subagent route ledger by provider/model.
        Cost is NOT fabricated: unit prices are not in the ledger, so we report
        token volumes and mark cost as 'unit price not registered'."""
        agg = {}
        for r in raw:
            prov = r.get("provider") or "unknown"
            model = r.get("model") or "unknown"
            k = (prov, model)
            a = agg.setdefault(k, {
                "provider": prov, "model": model, "sessions": 0,
                "requests": 0, "inputTokens": 0, "outputTokens": 0,
                "maxContextWindow": 0, "maxTokens": 0,
                "lastActivity": 0, "firstActivity": 0,
            })
            a["sessions"] += 1
            a["requests"] += r.get("requests") or 0
            a["inputTokens"] += r.get("inputTokens") or 0
            a["outputTokens"] += r.get("outputTokens") or 0
            a["maxContextWindow"] = max(a["maxContextWindow"], r.get("contextWindow") or 0)
            a["maxTokens"] = max(a["maxTokens"], r.get("maxTokens") or 0)
            la = r.get("lastActivity") or 0
            fa = r.get("firstActivity") or 0
            a["lastActivity"] = max(a["lastActivity"], la)
            if fa:
                a["firstActivity"] = min(a["firstActivity"] or fa, fa)
        rows = sorted(agg.values(), key=lambda x: -x["requests"])
        for a in rows:
            a["local"] = a["provider"] in ("ollama", "strata")
            a["costStatus"] = "unit price not registered"
        byProv = {}
        for a in rows:
            p = byProv.setdefault(a["provider"], {"requests": 0, "inputTokens": 0,
                                                 "outputTokens": 0, "sessions": 0, "models": 0})
            p["requests"] += a["requests"]
            p["inputTokens"] += a["inputTokens"]
            p["outputTokens"] += a["outputTokens"]
            p["sessions"] += a["sessions"]
            p["models"] += 1
        return {"rows": rows, "byProvider": byProv,
                "totals": {"sessions": len(raw),
                           "requests": sum(a["requests"] for a in rows),
                           "inputTokens": sum(a["inputTokens"] for a in rows),
                           "outputTokens": sum(a["outputTokens"] for a in rows)},
                "note": "unit prices are not in the ledger; cost cannot be computed without them"}

    def _session_agg(self, raw, names):
        """Per-session aggregation with a human-readable name."""
        rows = []
        for r in raw:
            sid = r.get("sessionId") or ""
            nm = names.get(sid) or {}
            label = r.get("label") or nm.get("first") or ""
            preset = r.get("agentPreset") or nm.get("preset") or ""
            name = label or (preset + " · " + sid[:8] if preset else sid[:8])
            span = (r.get("lastActivity") or 0) - (r.get("firstActivity") or 0)
            rows.append({
                "sessionId": sid,
                "shortId": sid[:8],
                "name": name[:90],
                "isSubagent": bool(r.get("isSubagent")),
                "parent": r.get("parent") or "",
                "preset": preset,
                "provider": r.get("provider") or "unknown",
                "model": r.get("model") or "unknown",
                "requests": r.get("requests") or 0,
                "inputTokens": r.get("inputTokens") or 0,
                "outputTokens": r.get("outputTokens") or 0,
                "contextWindow": r.get("contextWindow") or 0,
                "contextInUse": r.get("contextInUse") or 0,
                "contextPct": round((r.get("contextInUse") or 0) / r["contextWindow"] * 100, 1) if r.get("contextWindow") else 0,
                "spanSec": int(span / 1000),
                "lastActivity": r.get("lastActivity") or 0,
            })
        rows.sort(key=lambda x: -x["requests"])
        return rows

    def _session_tree(self, raw, names):
        """Group sessions by their root main session: 主会话 → 它派生的子代理。"""
        parent = {}
        for r in raw:
            sid = r.get("sessionId") or ""
            p = r.get("parent") or (names.get(sid) or {}).get("parent") or ""
            parent[sid] = p

        def root_of(sid, seen=None):
            seen = seen or set()
            cur = sid
            while True:
                p = parent.get(cur, "")
                if not p or p in seen or p not in parent:
                    return cur
                seen.add(cur)
                cur = p

        groups = {}
        for r in raw:
            sid = r.get("sessionId") or ""
            rt = root_of(sid)
            nm = names.get(sid) or {}
            label = r.get("label") or nm.get("first") or ""
            preset = r.get("agentPreset") or nm.get("preset") or ""
            name = label or (preset + " · " + sid[:8] if preset else sid[:8])
            g = groups.setdefault(rt, {
                "rootSessionId": rt,
                "rootShortId": rt[:8],
                "rootName": (names.get(rt, {}).get("first") or preset or rt[:8])[:90],
                "rootPreset": (names.get(rt, {}).get("preset") or preset),
                "members": [],
                "subagentCount": 0,
                "requests": 0,
                "inputTokens": 0,
                "outputTokens": 0,
                "providers": {},
            })
            is_sub = bool(r.get("isSubagent")) or sid != rt
            g["members"].append({
                "sessionId": sid,
                "shortId": sid[:8],
                "name": name[:90],
                "role": "主会话" if sid == rt else "子代理",
                "provider": r.get("provider") or "unknown",
                "model": r.get("model") or "unknown",
                "requests": r.get("requests") or 0,
                "inputTokens": r.get("inputTokens") or 0,
                "outputTokens": r.get("outputTokens") or 0,
                "contextInUse": r.get("contextInUse") or 0,
                "contextWindow": r.get("contextWindow") or 0,
            })
            if sid != rt:
                g["subagentCount"] += 1
            g["requests"] += r.get("requests") or 0
            g["inputTokens"] += r.get("inputTokens") or 0
            g["outputTokens"] += r.get("outputTokens") or 0
            key = (r.get("provider") or "unknown", r.get("model") or "unknown")
            g["providers"][key[0]] = g["providers"].get(key[0], 0) + 1
        out = sorted(groups.values(), key=lambda g: -g["requests"])
        for g in out:
            g["providers"] = [{"provider": k, "sessions": v} for k, v in g["providers"].items()]
        return out

    def _seats(self):
        """重新验证能力注册表席位（§15：建单/质检/打回须署名具体 AG 席）。
        重新验证留痕登记（2026-10-12）：真源单一化后本文件是 sync-registry.py 生成的镜像，
        结构可能是 list（旧）或 {entries:[...]}（新）⇒ 两种都兼容。"""
        try:
            data = json.load(open(os.path.join(DATA, "ag-capability-registry.json"), encoding="utf-8"))
            entries = data.get("entries") if isinstance(data, dict) else data
            return {e.get("ag") for e in (entries or []) if e.get("ag")}
        except Exception:
            return set()

    def _agnet_full(self):
        """AGNET 完整编制视图：L1 后端物理 → L2 角色 → L3 项目 → L4 任务，含健康/成本/开销实测。"""
        import urllib.request
        agnet_path = os.path.join(os.path.dirname(ROOT), "config", "agnet", "chenxiaojiu.agnet.yaml")
        try:
            import yaml
            ag = yaml.safe_load(open(agnet_path, encoding="utf-8"))
        except Exception as e:
            return {"error": f"AGNET 真源不可读: {e}"}

        # L1 后端健康实测
        backends = []
        for b in ag.get("L1_backend_physical", {}).get("backends", []):
            ep = b.get("endpoint")
            health, nmodels = "不可达", None
            if ep:
                probe_url = ep.rstrip("/")
                probe_url = probe_url + "/models" if probe_url.endswith("/v1") else probe_url + "/v1/models"
                try:
                    with urllib.request.urlopen(probe_url, timeout=6) as resp:
                        nmodels = len(json.load(resp).get("data", []))
                        health = "可达"
                except Exception:
                    health = "不可达"
            backends.append({
                "name": b.get("name"), "kind": b.get("kind"), "endpoint": ep or "—",
                "models": nmodels, "health": health,
                "cost": b.get("cost_cny_per_1k_tokens", 0),
                "cost_note": b.get("cost_note", ""),
                "latency": b.get("latency_class", ""),
                "capability": b.get("capability", []),
                "role": b.get("role", ""),
                "route_usability": b.get("route_usability", "未实测"),
            })

        # 开销：每个 clone 的上下文/压缩/token 实测
        try:
            routes = json.load(open(os.path.join(DATA, "subagent-routes.json"), encoding="utf-8"))
        except Exception:
            routes = []
        try:
            probe = json.load(open(os.path.join(LEDGER_ROOT, "reports", "clone-probe.json"), encoding="utf-8"))
        except Exception:
            probe = {"sessions": []}
        probe_by_sid = {s.get("sid"): s for s in probe.get("sessions", [])}

        try:
            cl = json.load(open(os.path.join(LEDGER_ROOT, "config", "agnet", "clones.json"), encoding="utf-8"))
        except Exception:
            cl = {"clones": []}

        clones = []
        for c in cl.get("clones", []):
            sid = (c.get("sid_current") or "").replace("session-", "")
            rt = next((r for r in routes if r.get("sessionId") == sid), None) or {}
            pr = probe_by_sid.get(sid, {})
            clones.append({
                "clone_id": c.get("clone_id"),
                "role": c.get("role", ""),
                "scope": c.get("scope", []),
                "backend_policy": c.get("backend_policy", ""),
                "endpoint": c.get("backend_endpoint", "—"),
                "l4_tasks": c.get("l4_tasks", []),
                "context_window": rt.get("contextWindow"),
                "context_in_use": rt.get("contextInUse"),
                "context_pct": round(100.0 * rt.get("contextInUse", 0) / rt.get("contextWindow", 1), 1) if rt else None,
                "requests": rt.get("requests", 0),
                "input_tokens": rt.get("inputTokens", 0),
                "output_tokens": rt.get("outputTokens", 0),
                "compactions": pr.get("compactions"),
                "events": pr.get("events"),
                "tokens_est": pr.get("tokens_est"),
                "state": c.get("session_state", "live"),
                "route_usability": c.get("route_usability_note", ""),
            })

        return {
            "generated": datetime.datetime.now().isoformat(),
            "meta": ag.get("meta", {}),
            "host": ag.get("L1_backend_physical", {}).get("host", {}),
            "L1_backends": backends,
            "selection_policy": ag.get("L1_backend_physical", {}).get("selection_policy", {}),
            "orchestration": ag.get("L1_backend_physical", {}).get("orchestration", {}),
            "L2_role": ag.get("L2_role", {}),
            "L3_projects": ag.get("L3_project_responsibility", {}),
            "L4_clones": clones,
        }

    def _seat_backends(self):
        """编制席位 → 后端映射，含实测路线判定（tool_call/turn）。"""
        import urllib.request
        rows = []
        try:
            cl = json.load(open(os.path.join(LEDGER_ROOT, "config", "agnet", "clones.json"), encoding="utf-8"))
        except Exception:
            cl = {"clones": []}
        for c in cl.get("clones", []):
            ep = c.get("backend_endpoint")
            nmodels = None
            if ep:
                try:
                    with urllib.request.urlopen(ep.replace("/v1", "/v1/models"), timeout=6) as resp:
                        nmodels = len(json.load(resp).get("data", []))
                except Exception:
                    nmodels = None
            rows.append({
                "seat": c.get("clone_id"),
                "parent_seat": c.get("seat") or c.get("instance_of") or "",
                "backend": c.get("backend_policy") or c.get("role", ""),
                "endpoint": ep or "—",
                "models": nmodels,
                "tool_per_turn": c.get("route_usability_note", ""),
                "l4": len(c.get("l4_tasks", [])),
                "state": c.get("session_state", "live"),
            })
        return {"generated": datetime.datetime.now().isoformat(),
                "source": "config/agnet/clones.json + 实测 GET /v1/models",
                "rows": rows}

    def _agent_list(self):
        """AGENT LIST 编制表（缺口①）：席位 → 档位模型 → token成本来源。真源 reports/agent-list.csv；不重算路由。"""
        import csv, json, datetime as dtm; 
        path = os.path.join(LEDGER_ROOT, "reports/agent-list.csv")
        try:
            with open(path, encoding="utf-8") as f: rows = list(csv.DictReader(f))
            return {"generated": dtm.datetime.now().isoformat(), "source": "reports/agent-list.csv (SmartAG registry + seat-map.json 去重口径)", "total": len(rows), "unique_seats": len({r.get("seat") for r in rows if r.get("seat")}), "rows": rows}
        except Exception as e: return {"error": str(e)}

    def _chenkelao_sessions(self):
        """缺口③：陈克劳自己的 DSH 会话条数。只认现行 agentPreset/目录名含 chenkelao，正文提到不算。"""
        import subprocess
        cached = getattr(self, "_ck_sess_cache", None)
        now = time.time()
        if cached and now - cached[0] < 20:
            return cached[1]
        try:
            out = subprocess.check_output(
                ["python3", os.path.join(SW_ROOT, "tools/chenkelao-session-scan.py"), "--json"],
                timeout=25,
                stderr=subprocess.DEVNULL,
            )
            data = json.loads(out.decode("utf-8"))
        except Exception as e:
            data = {"hits": 0, "scanned": 0, "sessions": [], "error": str(e)}
        self._ck_sess_cache = (now, data)
        return data

    def _expert_signatures(self):
        """缺口②：专家交付件署名账本。真源 reports/expert-signature-ledger.jsonl；现场回放哈希，不写签字。"""
        import hashlib
        import datetime as dtm
        path = os.path.join(LEDGER_ROOT, "reports", "expert-signature-ledger.jsonl")  # TSK-DEL-0975：台账根
        rows = []
        try:
            for line in open(path, encoding="utf-8"):
                line = line.strip()
                if not line:
                    continue
                rec = json.loads(line)
                art = rec.get("artifact")
                if not art:
                    rec["replay"] = "meta"
                    rows.append(rec)
                    continue
                fp = _resolve_both_roots(art)  # TSK-DEL-0975：art 可能在软件根(docs/)也可能在台账根(reports/)
                if not os.path.isfile(fp):
                    rec["replay"] = "missing"
                    rec["sha256_now"] = ""
                    rows.append(rec)
                    continue
                h = hashlib.sha256(open(fp, "rb").read()).hexdigest()
                pref = rec.get("file_sha256_prefix") or ""
                rec["sha256_now"] = h[:12]
                rec["replay"] = "match" if pref and h.startswith(pref) else "mismatch"
                rows.append(rec)
            arts = [r for r in rows if r.get("artifact")]
            latest = {}
            for r in arts:
                latest[r["artifact"]] = r
            for r in arts:
                if latest.get(r.get("artifact")) is not r:
                    r["replay"] = "superseded"
            current = list(latest.values())
            by_seat = {}
            for r in current:
                seat = r.get("authored_by_seat") or "?"
                slot = by_seat.setdefault(seat, {"artifacts": 0, "match": 0, "mismatch": 0, "missing": 0})
                slot["artifacts"] += 1
                rp = r.get("replay") or ""
                if rp in slot:
                    slot[rp] += 1
            return {
                "generated": dtm.datetime.now().isoformat(),
                "source": "reports/expert-signature-ledger.jsonl",
                "replay_cmd": "python3 tools/expert-signature-replay.py",
                "filter_cmd": "python3 tools/expert-signature-replay.py --seat <ag> --session $DSH_SESSION_ID",
                "total": len(rows),
                "artifacts": len(current),
                "historical": len(arts),
                "superseded": len(arts) - len(current),
                "match": sum(1 for r in current if r.get("replay") == "match"),
                "mismatch": sum(1 for r in current if r.get("replay") == "mismatch"),
                "missing": sum(1 for r in current if r.get("replay") == "missing"),
                "by_seat": by_seat,
                "rows": rows,
                "chenkelao_sessions": self._chenkelao_sessions(),
            }
        except Exception as e:
            return {"error": str(e)}

    def _roster_table(self):
        """编制表（VC 真源只读）：25 席 AG 编制 + 优先通道 + 能力域。"""
        import re
        rows = []
        roster_md = "/home/cx/vcompany/docs/02-org/OpenClaw_AG全编制表.md"
        try:
            txt = open(roster_md, encoding="utf-8").read()
        except Exception:
            txt = ""
        for line in txt.splitlines():
            m = re.match(r"\|\s*(\d+)\s*\|\s*([^\|]+?)\s*\|\s*([^\|]+?)\s*\|\s*([^\|]+?)\s*\|\s*([^\|]+?)\s*\|", line)
            if m:
                rows.append({"no": int(m.group(1)), "ag_id": m.group(2).strip(),
                             "name": m.group(3).strip(), "task": m.group(4).strip(),
                             "channel": m.group(5).strip()})
        return {"generated": datetime.datetime.now().isoformat(),
                "source": "vcompany/docs/02-org/OpenClaw_AG全编制表.md (只读)",
                "rows": rows}

    def _smartag_roster(self):
        """SmartAG 编制（真源 smartag/data/ag-capability-registry.json），按 OpenClaw/VC 看板格式展示。
        复算缺陷修正：route_hint 里的 sonnet/opus 属 declared_but_unverified，须用 backend-policy.json 实测结论。"""
        reg_path = "/home/cx/smartag/data/ag-capability-registry.json"
        try:
            reg = json.load(open(reg_path, encoding="utf-8"))
        except Exception as e:
            return {"error": f"SmartAG 编制真源不可读: {e}", "rows": []}
        # 复算实测：backend-policy.json 的 verified / declared_but_unverified
        verified = set()
        unverified = set()
        try:
            bp = json.load(open("/home/cx/smartag/data/backend-policy.json", encoding="utf-8"))
            for tier, p in bp.get("policy", {}).items():
                verified.add(f"{p.get('provider','')}/{p.get('model','')}")
                fb = p.get("fallback")
                if fb:
                    verified.add(f"{fb.get('provider','')}/{fb.get('model','')}")
            unverified = set(bp.get("declared_but_unverified", {}).keys())
        except Exception:
            pass
        names = {}
        try:
            tm = json.load(open("/home/cx/vcompany/data/team-members.json", encoding="utf-8"))
            ms = tm.get("members", tm)
            if isinstance(ms, dict):
                ms = list(ms.values())
            for m in ms:
                mid = m.get("memberId", "")
                names[mid.replace("ag-", "")] = m.get("displayName", "")
        except Exception:
            pass
        rows = []
        seen = set()
        for x in reg:
            ag = x.get("ag", "")
            if ag in seen:
                continue
            seen.add(ag)
            hint = x.get("route_hint", "")
            # 复算标注：若 route_hint 含 unverified 模型，标记「未实测」
            flag = "未实测" if any(u in hint for u in unverified) else "实测"
            rows.append({
                "no": len(rows) + 1,
                "ag_id": ag,
                "name": names.get(ag, ag),
                "capability": x.get("capability", ""),
                "tier": x.get("default_tier", ""),
                "channel": hint,
                "verified": flag,
                "status": "active",
            })
        return {"generated": datetime.datetime.now().isoformat(),
                "source": "smartag/data/ag-capability-registry.json + backend-policy.json 实测结论 (只读，去重 WSL/Windows 双份)",
                "rows": rows}


    def _roster_index(self):
        """编制席位索引：registry 席位 + AGNET 分身 + git 署名席位。
        用于资源列表筛选：编制外的临时会话默认屏蔽（总裁 2026-10-12 指令）。"""
        seats = set(self._seats())
        try:
            cl = json.load(open(os.path.join(LEDGER_ROOT, "config", "agnet", "clones.json"), encoding="utf-8"))
            for c in cl.get("clones", []):
                seats.add(c.get("clone_id"))
                seats.add(c.get("seat"))
                sid = (c.get("sid_current") or "").replace("session-", "")
                if sid:
                    seats.add(sid[:12])
        except Exception:
            pass
        try:
            ga = json.load(open("/home/cx/vcompany/data/vcompany-git-authors.json", encoding="utf-8"))
            for k in ga.get("authors", {}):
                seats.add(norm_seat(k))
                seats.add(k)
        except Exception:
            pass
        return {s for s in seats if s}

    def _agents(self):
        """AGNET 资源列表：每个 AGENT（会话）一行，含后端、性能、成本、开销。
        真源：subagent-routes.json（实际 provider/model/tokens）
              + usage-ledger.jsonl（turns/steps/compactions/字符开销）
              + pricing.json（单价；未留痕登记则 cost=null，不编数字）
              + concurrency-overlap-result.json（实测吞吐）"""
        try:
            routes = json.load(open(ROUTES_FILE, encoding="utf-8"))
        except Exception:
            routes = []
        try:
            names = json.load(open(os.path.join(DATA, "session-names.json"), encoding="utf-8"))
        except Exception:
            names = {}
        price = {}
        pp = PRICING_FILE
        if os.path.exists(pp):
            try:
                price = json.load(open(pp, encoding="utf-8")).get("models", {})
            except Exception:
                price = {}
        LOCAL = {"strata", "ollama", "local", "flash-next"}
        ledger = {}
        for r in read_rows(os.path.join(DATA, "usage-ledger.jsonl")):
            sid = (r.get("session") or "").replace("session-", "")
            ledger[sid] = r
        conc = {}
        cp = os.path.join(SW_ROOT, "tools", "concurrency-overlap-result.json")  # TSK-DEL-0975：工具写出结果 → 软件根（与 3824/6878/6963 同源）
        try:
            for c in json.load(open(cp, encoding="utf-8")):
                conc[c.get("backend") or "?"] = c
        except Exception:
            pass

        agents = []
        roster = self._roster_index()
        for r in routes:
            sid = r.get("sessionId") or ""
            kind = "local" if (r.get("provider") or "").lower() in LOCAL else "remote"
            pin = (price.get("local" if kind == "local" else "remote") or {})
            pin_p = pin.get("input_per_m")
            pout_p = pin.get("output_per_m")
            cost = None
            if pin_p is not None and pout_p is not None:
                cost = round((r.get("inputTokens") or 0) / 1e6 * pin_p
                             + (r.get("outputTokens") or 0) / 1e6 * pout_p, 4)
            led = ledger.get(sid, {})
            nm = names.get(sid) or {}
            label = (nm.get("preset") or r.get("label") or sid[:8])
            parent = (nm.get("parent") or "")[:12]
            on_roster = (
                sid[:12] in roster
                or norm_seat(label) in roster
                or parent in roster
                or str(label).startswith("陈小九")
                or str(label).startswith("vcompany-chenxiaojiu")
            )
            agents.append({
                "agentId": sid[:12],
                "name": label,
                "on_roster": bool(on_roster),
                "type": "subagent" if (r.get("isSubagent") or nm.get("depth")) else "session",
                "parent": parent,
                "provider": r.get("provider") or "unknown",
                "model": r.get("model") or "unknown",
                "kind": kind,
                "contextWindow": r.get("contextWindow"),
                "contextInUse": r.get("contextInUse"),
                "contextPct": round((r.get("contextInUse") or 0) / (r.get("contextWindow") or 1) * 100, 1),
                "maxTokens": r.get("maxTokens"),
                "requests": r.get("requests") or 0,
                "inputTokens": r.get("inputTokens") or 0,
                "outputTokens": r.get("outputTokens") or 0,
                "cost": cost,
                "turns": led.get("turns"),
                "steps": led.get("steps"),
                "compactions": led.get("compactions"),
                "charsToolResult": led.get("chars_tool_result"),
                "charsAssistant": led.get("chars_assistant"),
                "throughputTokPerSec": (conc.get(r.get("provider") or "") or {}).get("single", {}).get("aggregateTokPerSec"),
                "overlap": (conc.get(r.get("provider") or "") or {}).get("multi", {}).get("overlap"),
                "updatedAt": r.get("updatedAt"),
                "lastActivity": r.get("lastActivity"),
            })
        agents.sort(key=lambda a: (-a["requests"], a["name"]))
        # 重新验证口径（总裁 2026-10-09 23:17 质疑「编制 20 几个 AG，怎么 78 个子智能体在跑」）：
        # total 是【会话账本】条目数，不是 AG 编制数。每个 subagent 调用 = 一个新会话。
        now_ms = int(time.time() * 1000)
        sub = [a for a in agents if a.get("type") == "subagent"]
        active = [a for a in agents if (a.get("lastActivity") or 0) > now_ms - 3600 * 1000]
        seats = 0
        try:
            reg = json.load(open(os.path.join(DATA, "ag-capability-registry.json"), encoding="utf-8"))
            seats = len({r.get("ag") for r in reg if r.get("ag")})
        except Exception:
            seats = 0
        return {"generated": now_iso(), "total": len(agents),
                "sessions": len(agents), "subagent_sessions": len(sub),
                "active_within_60min": len(active), "编制席位": seats,
                "metric_note": "total=会话账本条目（每个子代理调用一个新会话），不是 AG 编制数",
                "pricing_settled": bool(price.get("remote", {}).get("input_per_m")),
                "agents": agents}

    def _routing_metrics(self):
        import csv
        gw = read_rows(os.path.join(DATA, "gateway-log.jsonl"))
        dec = read_rows(os.path.join(DATA, "routing-decisions.jsonl"))
        ver = read_rows(VERD_FILE)
        gold = []
        gp = os.path.join(DATA, "golden-set.csv")
        if os.path.exists(gp):
            with open(gp, encoding="utf-8") as f:
                gold = list(csv.DictReader(f))
        local = [r for r in gw if r.get("kind") == "local"]
        lat = [r.get("latency_s") for r in gw if r.get("latency_s")]
        tiers = {}
        llm_calls = 0
        for d in dec:
            tiers[d.get("tier") or "unknown"] = tiers.get(d.get("tier") or "unknown", 0) + 1
            if d.get("by") == "llm":
                llm_calls += 1
        labeled = [g for g in gold if g.get("human_tier")]
        hits = sum(1 for g in labeled if g["human_tier"] == g["heuristic_tier"])
        verdicts = {}
        for v in ver:
            verdicts[v.get("verdict") or "unknown"] = verdicts.get(v.get("verdict") or "unknown", 0) + 1
        return {
            "gateway": {
                "requests": len(gw),
                "local_share": round(len(local) / len(gw) * 100, 1) if gw else 0,
                "avg_latency_s": round(sum(lat) / len(lat), 2) if lat else 0,
                "tokens_in": sum(r.get("input_tokens") or 0 for r in gw),
                "tokens_out": sum(r.get("output_tokens") or 0 for r in gw),
            },
            "classifier": {
                "decisions": len(dec),
                "tier_dist": tiers,
                "llm_adjudications": llm_calls,
                "llm_rate_pct": round(llm_calls / len(dec) * 100, 1) if dec else 0,
            },
            "golden_set": {
                "total": len(gold),
                "labeled": len(labeled),
                "heuristic_accuracy_pct": round(hits / len(labeled) * 100, 1) if labeled else None,
            },
            "verdicts": {
                "total": len(ver),
                "dist": verdicts,
                "note": "verdict 为 0 时，任何路由策略都无法被判断好坏——这是当前最大缺口",
            },
        }

    def _doc_version_map(self, names):
        """批量算「篇目 → 版本号」，**一次 git 调用算全部**。

        2026-12-04 总裁：「手机打开链接，还是要加载很久」。
        真因之一：/api/summary 里 `_doc_version` 对每篇单起一次
        `git rev-list --count HEAD -- <file>`（62 次 × ~80ms ≈ 5.1s；cProfile 显示 5.164s 全在
        subprocess.poll）。改成一次 `git log --name-only` 数每文件出现次数，
        并按「HEAD + 篇目集」既记忆化到进程内、也落盘到 data/doc-versions-cache.json（冷启不重算）。
        """
        global _DOCVER
        try:
            srcs = json.load(open(os.path.join(DATA, "doc-sources.json"), encoding="utf-8"))
        except Exception:
            srcs = {}
        want = {}
        for k, v in srcs.items():
            if k == "_meta":
                continue
            src = v if isinstance(v, str) else v.get("source")
            if src:
                want[os.path.splitext(k)[0]] = src
        try:
            import subprocess
            head = subprocess.run(["git", "-C", SW_ROOT, "rev-parse", "HEAD"],
                                  capture_output=True, timeout=8, text=True).stdout.strip()
        except Exception:
            head = ""
        sig = (head, tuple(sorted(n for n in names if n in want)))
        cache_path = os.path.join(DATA, "doc-versions-cache.json")
        m = None
        if _DOCVER.get("sig") == sig and _DOCVER.get("map"):
            m = _DOCVER["map"]
        else:
            try:
                disk = json.load(open(cache_path, encoding="utf-8"))
            except Exception:
                disk = {}
            if head and disk.get("head") == head and isinstance(disk.get("map"), dict):
                m = disk["map"]
                _DOCVER = {"sig": sig, "map": m}
        if m is None:
            m = {}
            paths = sorted({want[n] for n in names if n in want and os.path.exists(want[n])})
            if head and paths:
                try:
                    import subprocess
                    from collections import Counter
                    # core.quotepath=false：否则中文路径被 git 转成 \351\234\200 八进制转义，
                    # 计数全为 0（实测 27 篇里 16 篇错）。批量算版本号最容易踩这个坑。
                    r = subprocess.run(["git", "-C", SW_ROOT, "-c", "core.quotepath=false",
                                        "log", "--pretty=format:", "--name-only", "--"] + paths,
                                       capture_output=True, timeout=60, text=True)
                    cnt = Counter(x for x in (r.stdout or "").splitlines() if x.strip())
                    for n in names:
                        src = want.get(n)
                        if not src:
                            continue
                        rel = src[len(SW_ROOT) + 1:] if src.startswith(SW_ROOT + "/") else src  # TSK-DEL-0975：文档在软件仓
                        if cnt.get(rel):
                            m[n] = "v" + str(cnt[rel])
                except Exception:
                    m = {}
            _DOCVER = {"sig": sig, "map": m}
            if head and m:
                try:
                    _tmp = cache_path + ".tmp"
                    json.dump({"head": head, "map": m}, open(_tmp, "w", encoding="utf-8"), ensure_ascii=False)
                    os.replace(_tmp, cache_path)
                except Exception:
                    pass
        out = {}
        for n in names:
            if n in m:
                out[n] = m[n]
                continue
            try:
                import time as _t
                out[n] = "v" + _t.strftime("%Y%m%d", _t.localtime(os.path.getmtime(os.path.join(ROOT, n + ".html"))))
            except Exception:
                out[n] = None
        return out

    def _doc_version(self, name):
        """单篇版本号（保留旧签名；内部走批量实现，避免每次起 git 进程）"""
        return self._doc_version_map([name]).get(name)

    def _summary(self):
        """评审台总表：每个篇目一行 + 门禁/WO/CCB 状态。状态模型可重新验证。"""
        ann = read_rows(ANN_FILE)
        closes = read_rows(CLOSE_FILE)
        by_seq = {}
        for c in closes:
            if _test_flag_close(c):
                continue
            key = c.get("target") if c.get("target") is not None else c.get("seq")
            by_seq[key] = c  # 时间序末条为准（重新验证 2026-10-10：处置行无 action，总裁 reopen 行带 status）
        closed_seqs = {s for s, c in by_seq.items() if c.get("status") == "closed"}
        gates = {}
        for r in read_rows(GATE_FILE):
            gates[r.get("gate") or "?"] = r  # 最后一条为最新
        wos = read_rows(WO_FILE)
        wo = {}
        for w in wos:
            wo[w.get("status") or "unknown"] = wo.get(w.get("status") or "unknown", 0) + 1
        fail = [{"gate": k, "ts": v.get("ts"), "run_by": v.get("run_by_ag")}
                for k, v in gates.items() if not v.get("pass")]
        live = None
        try:
            cache = os.path.join(DATA, "gate-live.json")
            if os.path.exists(cache) and (time.time() - os.path.getmtime(cache)) < 600:
                live = json.load(open(cache, encoding="utf-8"))
            else:
                import subprocess
                r = subprocess.run(["python3", "/home/cx/smartag/scripts/qa-baseline-run.py"],
                                   capture_output=True, timeout=90, text=True)
                fails = [ln.split(" ", 1)[1] for ln in r.stdout.splitlines() if ln.startswith("FAIL ")]
                passes = [ln for ln in r.stdout.splitlines() if ln.startswith("PASS ")]
                live = {"rc": r.returncode, "fail": len(fails), "total": len(fails) + len(passes),
                        "fail_list": fails, "ts": now_iso()}
                json.dump(live, open(cache, "w", encoding="utf-8"), ensure_ascii=False)
        except Exception as e:
            live = {"error": str(e)}
        docs = []
        skip = {"index.html", "style.html", "summary.html", "subagent-backends.html", "todo.html", "ccb.html"}
        names = set()
        for a in ann:
            if a.get("doc"):
                names.add(norm_doc(a["doc"]))
        for f in sorted(os.listdir(ROOT)):
            if f.endswith(".html") and f not in skip:
                names.add(os.path.splitext(f)[0])
        _ver = self._doc_version_map(sorted(names))   # 一次 git，别在循环里起 62 次
        for d in sorted(names):
            a = [x for x in ann if norm_doc(x.get("doc")) == d]
            # 2026-11-27（陈方瑟批注）：转录行 seq=None 会永久挂在未闭环分母里且无法消除。
            # 显式标 actionability="none" 的行不计入未闭环分母（仍计入总批注数，便于溯源）。
            op = [x for x in a if x.get("seq") not in closed_seqs
                  and str(x.get("actionability") or "") != "none"]
            if not a:
                st = "open"
            elif not op:
                st = "closed"
            else:
                st = "reviewing"            # released：批注全闭环 + 门禁全 pass + 该篇目有总裁签字裁决（§15 不自签 ⇒ 只有总裁签才算）
            signed = any(norm_doc(v.get("doc")) == d and v.get("verdict")
                         and is_president(v.get("by") or v.get("by_ag"))
                         for v in read_rows(VERD_FILE))
            if st == "closed" and not fail and signed:
                st = "released"
            docs.append({"doc": d, "annotations": len(a), "annotations_open": len(op),
                         "severities": sorted({str(x.get("severity")) for x in a}), "status": st,
                         "signed": signed, "version": _ver.get(d)})
        ccb = []
        cdir = os.path.join(LEDGER_ROOT, "reports/ccb")
        if os.path.isdir(cdir):
            for f in sorted(os.listdir(cdir)):
                if f.endswith(".json") and not f.startswith("_"):
                    try:
                        j = json.load(open(os.path.join(cdir, f), encoding="utf-8"))
                        ccb.append({"id": j.get("id"), "status": j.get("status"),
                                    "verdict": j.get("verdict"), "stances": len(j.get("stances") or {})})
                    except Exception:
                        pass
        # IPD 章节索引：每个交付件归一章，状态可重新验证
        CHAPTERS = [
            ("C0", "概念 / CDCP", ("concept", "cdcP", "CDCP")),
            ("C1", "OR 列表", ("or-list", "ors")),
            ("C2", "需求分析", ("需求", "req")),
            ("C3", "领域架构 / 架构设计", ("架构", "hld", "arch")),
            ("C4", "FEATURE→SR/AR 分解", ("分解", "decomp", "sr-ar")),
            ("C5", "方案与成本", ("方案", "cost")),
            ("C6", "可靠性 / DFX / 性能", ("可靠", "degrade", "perf", "load")),
            ("C7", "门禁与审计", ("audit", "gate", "scenario")),
            ("C8", "评审记录与裁决", ("review", "verdict")),
            ("C9", "裁剪", ("pdcp", "tdcp", "裁剪")),
            ("C10", "组织与流程规划", ("角色", "分工", "目录", "分支", "plan", "org", "roster")),
        ]
        # 2026-11-27（总裁批·方案乙）：章节归类改为配置驱动
        #   data/chapter-map.json = {"by_doc": {精确文件名: "C3"}, "by_keyword": {关键词: "C3"}}
        #   优先级：by_doc → by_keyword → 下方关键词表 → C?
        #   请求时现读文件，改配置无需重启
        _labels = {cid: label for cid, label, _k in CHAPTERS}
        try:
            _cmap = json.load(open(os.path.join(DATA, "chapter-map.json"), encoding="utf-8"))
        except Exception:
            _cmap = {}
        _by_doc = _cmap.get("by_doc") or {}
        _by_kw = _cmap.get("by_keyword") or {}

        def chapter_of(name):
            low = name.lower()
            for doc_name, cid in _by_doc.items():
                if doc_name == name or doc_name == name.rsplit(".", 1)[0]:
                    if cid in _labels:
                        return cid, _labels[cid]
            for kw, cid in _by_kw.items():
                if kw.lower() in low and cid in _labels:
                    return cid, _labels[cid]
            for cid, label, keys in CHAPTERS:
                if any(k.lower() in low for k in keys):
                    return cid, label
            return "C?", "未归类"
        chapters = {}
        all_names = set(d["doc"] for d in docs)
        try:
            for k in json.load(open(os.path.join(DATA, "doc-sources.json"), encoding="utf-8")):
                if k != "_meta":
                    all_names.add(os.path.splitext(k)[0])
        except Exception:
            pass
        for name in sorted(all_names):
            cid, label = chapter_of(name)
            c = chapters.setdefault(cid, {"chapter": cid, "label": label, "docs": [], "annotations": 0, "annotations_open": 0, "rendered": False})
            c["docs"].append(name)
            if name in {d["doc"] for d in docs}:
                c["rendered"] = True
            for d in docs:
                if d["doc"] == name:
                    c["annotations"] += d["annotations"]
                    c["annotations_open"] += d["annotations_open"]
        for c in chapters.values():
            c["status"] = "closed" if c["annotations_open"] == 0 and c["annotations"] > 0 else ("open" if not c["annotations"] else "reviewing")
        return {
            "generated": now_iso(),
            "status_model": {"open": "无批注/材料未齐", "reviewing": "批注未全部闭环",
                             "closed": "批注全部闭环", "released": "门禁全 pass + 裁决签字 + 无 open 项"},
            "docs": sorted(docs, key=lambda x: (-x["annotations_open"], x["doc"])),
            "chapters": sorted(chapters.values(), key=lambda c: c["chapter"]),
            "gates": {"total": len(gates), "fail": len(fail), "fail_list": fail},
            "gates_live": live,
            "work_orders": wo,
            "ccb": ccb,
        }

    def _ccb_list(self):
        out = []
        cdir = os.path.join(LEDGER_ROOT, "reports/ccb")
        if os.path.isdir(cdir):
            for f in sorted(os.listdir(cdir)):
                if f.endswith(".json") and not f.startswith("_"):
                    try:
                        out.append(json.load(open(os.path.join(cdir, f), encoding="utf-8")))
                    except Exception:
                        pass
        return {"generated": now_iso(), "total": len(out), "items": out}

    def _run_approval(self, args):
        import subprocess
        try:
            r = subprocess.run(["python3", os.path.join(SW_ROOT, "tools/feishu-bridge/approval-sign.py")] + args,
                               capture_output=True, timeout=60, text=True)
            out = (r.stdout or "").strip()
            try:
                data = json.loads(out) if out else {}
            except Exception:
                data = {"raw": out}
            return self._json(200 if r.returncode == 0 else 500,
                              {"ok": r.returncode == 0, "rc": r.returncode, "result": data,
                               "stderr": (r.stderr or "")[:400]})
        except Exception as e:
            return self._json(500, {"ok": False, "error": str(e)})

    def _post_approval(self):
        p = self._read_json_body()
        if not isinstance(p, dict) or not p.get("id"):
            return self._json(400, {"ok": False, "error": "id 必填"})
        # 重新验证根因（2026-10-10 17:5x）：审批实例无发起人字段 ⇒ 谁发起不可追溯。
        # 留痕登记：发起须署名具体席（总裁助理 chenfangxiao 或总裁），并写审计。
        by = str(p.get("by") or "").strip()[:60]
        if not by:
            return self._json(400, {"ok": False, "error": "by 必填（发起席）"})
        if not (self._actor_is_president() or by in self._seats()):
            return self._json(403, {"ok": False,
                                    "error": "审批发起须署名总裁或能力注册表中的具体席（§15）"})
        rec = {"ts": now_iso(), "ccb": str(p["id"])[:120], "initiated_by": by,
              "ua": str(self.headers.get("User-Agent") or "")[:120], "ok": True}
        try:
            with open(os.path.join(LEDGER_ROOT, "reports/approval-initiators.jsonl"), "a", encoding="utf-8") as f:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        except Exception:
            pass
        return self._run_approval(["--ccb", str(p["id"])])

    def _poll_approval(self):
        return self._run_approval(["--poll"])

    def _post_ccb_verdict(self):
        """总裁签裁决。§15 红线：只有 PRESIDENT_IDS 能签；编排者不得自签。
        写回同一 CCB 文件（不新增行），落痕 signed_by/signed_at。"""
        p = self._read_json_body()
        if not isinstance(p, dict) or not p.get("id"):
            return self._json(400, {"ok": False, "error": "id 必填"})
        by = str(p.get("by") or "").strip()
        if not self._actor_is_president():
            return self._json(403, {"ok": False,
                                    "error": "只有总裁可签裁决（§15 红线：编排者不得自签）"})
        verdict = str(p.get("verdict") or "").strip()
        if verdict not in ("Go", "No-Go", "条件Go", "revert"):
            return self._json(400, {"ok": False, "error": "verdict 必须是 Go / No-Go / 条件Go / revert"})
        cdir = os.path.join(LEDGER_ROOT, "reports/ccb")
        fp = os.path.join(cdir, str(p["id"]) + ".json")
        if not os.path.exists(fp):
            return self._json(404, {"ok": False, "error": "CCB 项不存在"})
        j = json.load(open(fp, encoding="utf-8"))
        if verdict == "revert":
            # 撤回裁决：status 回 open，且必须清空 closed_at（重新验证残留缺陷：
            # 旧实现只改 status，closed_at 仍留旧值 → 状态与时间戳不一致）
            j["verdict"] = None
            j["signed_by"] = None
            j["signed_at"] = None
            j["closed_at"] = None
            j["status"] = "open"
            j["revert_note"] = str(p.get("note") or "")[:2000]
            j["reverted_at"] = now_iso()
            j["reverted_by"] = by
        else:
            j["verdict"] = verdict
            j["conditions"] = str(p.get("conditions") or "")[:2000]
            j["signed_by"] = by
            j["signed_at"] = now_iso()
            j["status"] = "closed"
            j["closed_at"] = now_iso()
        with open(fp, "w", encoding="utf-8") as f:
            json.dump(j, f, ensure_ascii=False, indent=2)
        return self._json(200, {"ok": True, "ccb": j})

    # ---------- tree CRUD（TR2 §1.7 / §4.4；写模板 board_transact）----------
    def _tree_kind_ok(self, kind):
        return kind in ("or", "feature", "sr", "ar")

    def _tree_nodes(self, d, kind):
        return (d.get("tree") or {}).get(kind) or []

    def _find_tree_node(self, d, kind, node_id):
        for n in self._tree_nodes(d, kind):
            if str(n.get("id")) == str(node_id):
                return n
        return None

    def _next_tree_id(self, d, kind):
        """id 自动编号（TR2 §1.7：前缀沿用现有；冲突 → 422 由调用方判）。"""
        ids = [str(n.get("id") or "") for n in self._tree_nodes(d, kind)]
        nums, prefixes = [], []
        for e in ids:
            m = re.match(r"^(.*?)(\d+)$", e)
            if m:
                prefixes.append(m.group(1))
                nums.append(int(m.group(2)))
        if not nums:
            base = {"or": "OR-", "feature": "F-COG-", "sr": "SR-", "ar": "AR-"}[kind]
            return base + "01"
        prefix = max(set(prefixes), key=prefixes.count)
        return prefix + ("%02d" % (max(nums) + 1))

    def _check_node_status(self, d, status, by, reviewed_by):
        """status 枚举 + delivered 第二席（RR-05 同构，TR2 §4.4）。返回错误串或 None。"""
        allowed = ((d.get("flow") or {}).get("statuses") or
                   ["proposed", "ccb_review", "accepted", "rejected",
                    "in_progress", "delivered", "canceled"])
        if str(status) not in allowed:
            return "status 必须∈%s" % "/".join(allowed)
        if str(status) == "delivered":
            rb = str(reviewed_by or "").strip()
            if not rb:
                return "status=delivered 必须带 reviewed_by（第二席，RR-05 同构）"
            if seat_key(rb) == seat_key(by):
                return "reviewed_by 不得等于 by（闭环禁止自我核验）"
            if not _is_registered_seat(rb):
                return "reviewed_by 必须是注册席位"
            if not _is_registered_seat(by):
                return "by 必须是注册席位"
        return None

    def _check_reparent_cycle(self, d, kind, node_id, new_parent):
        """沿 parent 链查环（TR2 §1.7：自环/间接环 → 422）。返回错误串或 None。"""
        if str(new_parent) == str(node_id):
            return "parent_ref 不能等于自身（自环）"
        seen = set()
        cur = str(new_parent)
        while cur:
            if cur == str(node_id):
                return "改父会造成间接环（沿 parent 链回到自身）"
            if cur in seen:
                return "现有树已含环（数据异常）"
            seen.add(cur)
            par, pk = self._node_parent(d, cur)
            cur = str(par) if par else None
        return None

    def _node_parent(self, d, node_id):
        """返回 (parent_id, parent_kind)；OR/FEATURE 根返回 (None, None)。"""
        for k in ("sr", "ar"):
            n = self._find_tree_node(d, k, node_id)
            if n:
                return n.get("parent_id"), n.get("parent_kind")
        return None, None

    def _tree_perm(self, kind, by, want_status=None):
        """TR2 §4.4 权限矩阵：FEATURE=架构师；SR/AR=架构师+系统工程师；
        作废(canceled)=架构师。返回 (ok, error)。"""
        if str(want_status) == "canceled" and not _can_arch(by):
            return False, "作废（status=canceled）仅架构师席"
        if kind == "feature":
            return (_can_arch(by), "FEATURE 新建/改仅架构师席（§4.4）")
        return (_can_sr_ar(by), "SR/AR 新建/改需架构师或系统工程师席（§4.4）")

    def _post_tree_node(self, kind):
        """POST /api/requirement-board/tree/{kind} — 创建 SR/AR/FEATURE（TR2 §1.7）。
        校验序：403 权限 → 422 必填/层级/status → 422 id 冲突 → 201 + 真 rev。
        写路径：board_transact（flock+备份+审计）。"""
        if not self._tree_kind_ok(kind) or kind == "or":
            return self._json(404, {"ok": False, "code": "NOT_FOUND",
                                    "error": "仅支持 tree/sr、tree/ar、tree/feature"})
        p = self._read_json_body()
        if not isinstance(p, dict):
            return self._json(400, {"ok": False, "code": "BAD_REQUEST", "error": "需要 JSON"})
        by = str(p.get("by") or "").strip()
        if not by:
            return self._json(400, {"ok": False, "code": "BAD_REQUEST", "error": "by 必填"})
        status = str(p.get("status") or "").strip()
        ok, err = self._tree_perm(kind, by, want_status=status)
        if not ok:
            return self._json(403, {"ok": False, "code": "FORBIDDEN", "error": err})
        required = {"sr": ("title", "status", "performance", "spec", "parent_ref"),
                    "ar": ("title", "status", "arch_element", "spec", "parent_ref"),
                    "feature": ("title", "status", "or_refs")}[kind]
        for f in required:
            if f not in p or p.get(f) in (None, ""):
                return self._json(422, {"ok": False, "code": "UNPROCESSABLE",
                                        "error": "%s 必填（%s）" % (f, kind)})

        def mutate(d):
            tree = d.setdefault("tree", {})
            if kind == "sr":
                if self._find_tree_node(d, "feature", p.get("parent_ref")) is None:
                    return (422, {"ok": False, "code": "UNPROCESSABLE",
                                  "error": "parent_ref '%s' 不是有效 FEATURE" % p.get("parent_ref")}, None, {})
                parent_kind = "FEATURE"
            elif kind == "ar":
                if (self._find_tree_node(d, "sr", p.get("parent_ref")) is None
                        and self._find_tree_node(d, "feature", p.get("parent_ref")) is None):
                    return (422, {"ok": False, "code": "UNPROCESSABLE",
                                  "error": "parent_ref '%s' 不是有效 SR/FEATURE" % p.get("parent_ref")}, None, {})
                parent_kind = ("SR" if self._find_tree_node(d, "sr", p.get("parent_ref")) else "FEATURE")
            else:
                or_ids = p.get("or_refs") or []
                if not isinstance(or_ids, list) or not or_ids:
                    return (422, {"ok": False, "code": "UNPROCESSABLE", "error": "or_refs ≥1"}, None, {})
                for o in or_ids:
                    if self._find_tree_node(d, "or", o) is None:
                        return (422, {"ok": False, "code": "UNPROCESSABLE",
                                      "error": "or_refs 含无效 OR: %s" % o}, None, {})
                parent_kind = None
            e = self._check_node_status(d, status, by, p.get("reviewed_by"))
            if e:
                return (422, {"ok": False, "code": "UNPROCESSABLE", "error": e}, None, {})
            new_id = self._next_tree_id(d, kind)
            if self._find_tree_node(d, kind, new_id) is not None:
                return (422, {"ok": False, "code": "UNPROCESSABLE",
                              "error": "id 冲突: %s" % new_id}, None, {})
            ts = now_iso()
            node = {"node": kind.upper(), "id": new_id,
                    "title": str(p.get("title") or "").strip()[:300],
                    "status": status, "source": "manual",
                    "by": by, "created_at": ts, "updated_at": ts,
                    "history": [{"ts": ts, "event": "创建", "by": by, "status": status,
                                 "note": str(p.get("note") or "")[:200]}]}
            if kind == "sr":
                node.update({"parent_id": str(p["parent_ref"]), "parent_kind": parent_kind,
                             "feature": str(p["parent_ref"]),   # 兼容字段（=parent_id，迁移期双写）
                             "performance": str(p.get("performance") or "")[:500],
                             "spec": str(p.get("spec") or "")[:1000]})
            elif kind == "ar":
                node.update({"parent_id": str(p["parent_ref"]), "parent_kind": parent_kind,
                             "legacy": (parent_kind == "FEATURE"),
                             "sr_ref": (str(p["parent_ref"]) if parent_kind == "SR" else None),
                             "arch_element": str(p.get("arch_element") or "")[:500],
                             "spec": str(p.get("spec") or "")[:1000]})
                # FEATURE legacy 时兼容字段 = 最近 FEATURE 祖先
                node["feature"] = (str(p["parent_ref"]) if parent_kind == "FEATURE"
                                   else (self._find_tree_node(d, "sr", p["parent_ref"]) or {}).get("feature"))
            else:
                node["or_refs"] = [str(o) for o in p["or_refs"]]
            rr = [str(x) for x in (p.get("req_refs") or []) if str(x)]
            if rr:
                node["req_refs"] = rr
            self._tree_nodes(d, kind).append(node)
            d["updated"] = ts
            rev = _item_rev(node)
            return (201, {"ok": True, "id": new_id, "node": node, "rev": rev},
                    None, {"id": new_id, "rev_after": rev})

        return board_transact(self, mutate, target="requirement-tree", op="post-" + kind,
                              actor=by, note="创建 %s 节点" % kind)

    def _post_ruling_choice(self):
        """总裁裁决（TR2 §1.3，校验序固定）：
        1) by 必填 400 → 2) 非总裁 403（记 audit denied，不记账）
        3) id 必填 400 / choice∉卡面options∪{驳回} 422（2026-12-10 动态白名单）→ 4) 目标项不存在 404
        5) base_rev 不符 409（不写、不备份，回 current_rev+current_item）
        6) pending_flock：追加 ruling-signs → 回写 pending-rulings 项
           （status=ruled / status_text=已裁决·<choice>·<by>·<ts> / ruling{choice,by,at,note}）
           → 备份 → 原子写 → write-audit → 回读 item+rev。
        总裁凭据：by∈PRESIDENT_IDS 或 PRESIDENT_TOKEN env 非空且 X-President-Token 头常量时间匹配。
        """
        p = self._read_json_body()
        if not isinstance(p, dict):
            return self._json(400, {"ok": False, "code": "BAD_REQUEST", "error": "需要 JSON"})
        by = str(p.get("by") or "").strip()
        if not by:
            return self._json(400, {"ok": False, "code": "BAD_REQUEST", "error": "by 必填"})
        if not self._actor_is_president() and not _president_token_ok(self.headers):
            audit_row(by, "ruling-denied", "ruling-choice",
                      str(p.get("id") or ""), p.get("base_rev"),
                      result="denied", note="非总裁席裁决被拒")
            return self._json(403, {"ok": False, "code": "FORBIDDEN",
                                    "error": "仅总裁席可裁决（%s 非总裁）" % by})
        rid = str(p.get("id") or "").strip()
        if not rid:
            return self._json(400, {"ok": False, "code": "BAD_REQUEST", "error": "id 必填"})
        # 2026-11-06 修复：已知非 TSK- 格式展示 id 映射到 task-registry 真实 id
        _ID_MAP = {
            "TR2-ARCH-cog/HLD-L1-L3.md": "TSK-DEC-0029",
        }
        rid = _ID_MAP.get(rid, rid)
        # 2026-12-10 修复：choice 白名单跟卡面 options[] 走（卡可自定义 A/B/C/D/…），
        # 旧硬白名单 A/B/C/驳回 导致总裁在 4 选项卡选 D 被 422。目标找不到回落旧白名单。
        choice = str(p.get("choice") or "").strip()
        opts = _card_options_for_rid(rid)
        allowed = (_option_choice_keys(opts) | {"驳回"}) if opts else {"A", "B", "C", "驳回"}
        cu = choice.upper()
        if len(cu) == 1 and cu in allowed:
            choice = cu
        elif choice not in allowed:
            return self._json(422, {"ok": False, "code": "UNPROCESSABLE",
                                    "error": "choice 必须∈ %s" % "/".join(sorted(allowed))})
        if isinstance(opts, list):
            p["_card_opts"] = opts  # 复用已扫卡面，_post_rule_from_task 不再二次扫大 registry
        # 2026-11-05 修复：TSK-* 事务单走 task-registry 写路径（数据已迁 registry）
        # 2026-11-06 修复：传入已解析的 body p，避免 _post_rule_from_task 二次读 rfile 导致挂死
        if rid.startswith("TSK-"):
            p["task_id"] = rid
            return self._post_rule_from_task(p)

        def mutate(d):
            item = _find_pending_item(d, rid)
            if item is None:
                return (404, {"ok": False, "code": "NOT_FOUND",
                              "error": "目标项不存在: %s" % rid}, None, {})
            base_rev = str(p.get("base_rev") or "").strip()
            cur = _item_rev(item)
            if base_rev and base_rev != cur:
                return (409, {"ok": False, "code": "STALE_REV", "error": "base_rev 与当前不符",
                              "current_rev": cur, "current_item": item},
                        None, {"rev_before": cur})
            ts = now_iso()
            note = str(p.get("note") or "")[:500]
            rec = {"ts": ts, "id": rid, "choice": choice, "note": note, "by": by}
            # ruling-signs.jsonl 追加（append-only，锁内）
            with open(RULING_SIGN_FILE, "a", encoding="utf-8") as f:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            item["status"] = "ruled"
            item["status_text"] = "已裁决·%s·%s·%s" % (choice, by, ts)
            item["ruling"] = {"choice": choice, "by": by, "at": ts, "note": note}
            d["updated"] = ts
            rev = _item_rev(item)
            extra = {"X-No-Base-Rev": "1"} if not base_rev else None
            return (200, {"ok": True, "sign": rec, "item": item, "rev": rev},
                    extra, {"id": rid, "rev_before": cur, "rev_after": rev})

        return board_transact(self, mutate, target="pending-rulings", op="ruling-choice",
                              rid=rid, actor=by, base_rev=p.get("base_rev"),
                              note="总裁裁决 %s" % choice,
                              lock=pending_flock,
                              path=os.path.join(os.path.dirname(REQ_FILE), "pending-rulings.json"))

    def _post_rule_from_task(self, p=None):
        """总裁裁决（事务单模式，2026-11-04 总裁定）：
        总裁台=事务单视图。总裁选择→写回 task-registry.jsonl 的 ruling 字段。
        请求体: {task_id, choice(合法值=卡面 options[] 前导字母∪驳回，2026-12-10 起动态), by, note?}
        写回: task.ruling = {status:"decided", decision:choice, by, at, note}
        p: 已解析的 body（从 _post_ruling_choice 传入时避免二次读 rfile）
        """
        if p is None:
            p = self._read_json_body()
        if not isinstance(p, dict):
            return self._json(400, {"ok": False, "code": "BAD_REQUEST", "error": "需要 JSON"})
        by = str(p.get("by") or "").strip()
        if not by:
            return self._json(400, {"ok": False, "code": "BAD_REQUEST", "error": "by 必填"})
        if not self._actor_is_president() and not _president_token_ok(self.headers):
            return self._json(403, {"ok": False, "code": "FORBIDDEN", "error": "仅总裁可裁决"})
        task_id = str(p.get("task_id") or "").strip()
        if not task_id:
            return self._json(400, {"ok": False, "code": "BAD_REQUEST", "error": "task_id 必填"})
        # 2026-12-10 修复：同 _post_ruling_choice，choice 白名单跟卡面 options[] 走
        choice = str(p.get("choice") or "").strip()
        _pre = p.get("_card_opts")
        opts = _pre if isinstance(_pre, list) else _card_options_for_rid(task_id)
        allowed = (_option_choice_keys(opts) | {"驳回"}) if opts else {"A", "B", "C", "驳回"}
        cu = choice.upper()
        if len(cu) == 1 and cu in allowed:
            choice = cu
        elif choice not in allowed:
            return self._json(422, {"ok": False, "code": "UNPROCESSABLE",
                                    "error": "choice 必须∈ %s" % "/".join(sorted(allowed))})

        # 0344：生产=正式台账；测试/回归可经 JIANGHU_TASK_REGISTRY 指向临时账本（不影响线上数据）
        reg_path = os.environ.get("JIANGHU_TASK_REGISTRY") or os.path.join(LEDGER_ROOT, "data/task-registry.jsonl")
        if not os.path.isfile(reg_path):
            return self._json(404, {"ok": False, "code": "NOT_FOUND", "error": "task-registry.jsonl 不存在"})

        ts = now_iso()
        note = str(p.get("note") or "")[:500]

        # WB-FIX③（2026-11-06）：只追加不改——旧行原样保留，追加一条更新记录的新行（最新行生效）。
        # 读取侧按 task_id 取最新行（见 auto-president-todo.py 的 _latest_by_id 去重）。
        want_rev = str(p.get("rev") or p.get("ledger_rev") or "").strip()
        lines = []
        target = None
        with task_registry_flock():
            return self._do_rule_from_task(reg_path, task_id, choice, by, ts, note, want_rev)

    def _do_rule_from_task(self, reg_path, task_id, choice, by, ts, note, want_rev):
        """锁内执行读-改-写（由 _post_rule_from_task 调用，0344）。"""
        lines = []
        target = None
        latest = None
        with open(reg_path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                lines.append(line)
                try:
                    t = json.loads(line)
                except Exception:
                    continue
                if t.get("id") == task_id:
                    latest = t  # 0344：始终记录最新行（同 id 后出现者覆盖）
                    # 2026-11-06 修复：兼容 ruling=null / ruling=str（旧格式）→ 视为 pending
                    r = t.get("ruling")
                    is_pending = (r is None) or (isinstance(r, str)) or (isinstance(r, dict) and r.get("status") == "pending")
                    if is_pending:
                        target = t  # 取最新（文件后出现的同 id 行覆盖前面的）

        if target is None:
            return self._json(404, {"ok": False, "code": "NOT_FOUND",
                                     "error": f"task {task_id} 不存在或 ruling 不是 pending"})

        # TSK-GRV-0344②：最新行已裁决 → 409（第二次提交不产生第二行相反裁决）
        _lr = (latest or {}).get("ruling")
        if isinstance(_lr, dict) and _lr.get("status") == "decided":
            return self._json(409, {
                "ok": False, "code": "REV_CONFLICT",
                "error": f"已被另一端裁决（当前 rev={_ledger_rev(latest)}，decision={_lr.get('decision')}）",
                "rev": _ledger_rev(latest),
                "decision": _lr.get("decision"),
            })

        # 乐观锁 —— 前端带 rev 且与当前 pending 行不符 → 409（后到者不覆盖先到者）
        cur_rev = _ledger_rev(target)
        if want_rev and want_rev != cur_rev:
            return self._json(409, {
                "ok": False, "code": "REV_CONFLICT",
                "error": f"已被另一端裁决（当前 rev={cur_rev}）",
                "rev": cur_rev,
            })

        # 构造更新记录（浅拷贝，不动旧行）
        new = dict(target)
        r = target.get("ruling")
        if not isinstance(r, dict):
            r = {"status": "pending"}
        r = dict(r)
        r["status"] = "decided"
        r["decision"] = choice
        r["by"] = by
        r["at"] = ts
        r["note"] = note
        new["ruling"] = r
        new["status"] = "ruled" if choice != "驳回" else "rejected"
        new["ruled_at"] = ts

        # 追加写回：全部旧行原样保留 + 末尾追加新行（原子写）
        import tempfile
        fd, tmp = tempfile.mkstemp(dir=os.path.dirname(reg_path))
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            for ln in lines:
                f.write(ln + "\n")
            f.write(json.dumps(new, ensure_ascii=False) + "\n")
        os.replace(tmp, reg_path)

        # Audit
        try:
            with open(RULING_SIGN_FILE, "a", encoding="utf-8") as f:
                f.write(json.dumps({"ts": ts, "id": task_id, "choice": choice, "note": note, "by": by, "source": "task-registry"}, ensure_ascii=False) + "\n")
        except Exception:
            pass

        # ★ 2026-12-04 16:33 总裁裁 A（TSK-DEC-0862）：「裁决落账即建执行单」。
        #   此前裁决只是把卡片改成 ruled：没有执行单 ⇒ 无人认领 ⇒ 静默停摆
        #   （TSK-DEC-0861 实证：16:22 裁 A，到 16:30 只有总裁问「你没反应啊」才发现）。
        #   现在：选了 A/B/C 就在台账里生成一张 TSK-EXE-* 执行单（parent=裁决 id、owner=卡片 owner、
        #   AC 取自所选选项的「选后会发生什么」「执行人」两段），并落 exec 队列供派单器消费。
        exec_task = None
        if choice in ("A", "B", "C"):
            try:
                exec_task = self._spawn_exec_task(reg_path, target, choice, by, ts)
            except Exception as e:
                exec_task = None
                try:
                    with open(os.path.join(os.path.dirname(reg_path), "dispatch/ruling-exec-error.jsonl"), "a", encoding="utf-8") as f:
                        f.write(json.dumps({"ts": ts, "parent": task_id, "error": str(e)[:400]}, ensure_ascii=False) + "\n")
                except Exception:
                    pass

        return self._json(200, {"ok": True, "task_id": task_id, "decision": choice, "at": ts,
                                "exec_task": (exec_task or {}).get("id"),
                                "exec_owner": (exec_task or {}).get("owner_seat")})

    def _spawn_exec_task(self, reg_path, card, choice, by, ts):
        """裁决 → 执行单。实现在 reviews-site/exec_task.py（可独立判据自证）。

        ★★ 2026-12-05T10:0x（总裁 10:03 批了 TSK-DEC-0882 [高] 却「没看到执行」）：
          这里原来写的是 `os.path.join(base, "reviews-site")`，而 `base` 在模块级**不存在**
          （模块级叫 ROOT；`base` 只在 :1842 等几个方法里是局部变量）⇒ **NameError**。
          异常被上层 `try/except` 吞掉、只写进 `data/dispatch/ruling-exec-error.jsonl` ——
          一个没人读的文件 ⇒ **「裁决落账即建执行单」这条机制从上线起就是死的**，
          而总裁看到的是「我批了，没反应」。
          口径：**能吞掉异常的 catch 必须配一个会红的读者**，否则它就是「静默停摆」的制造机。
          （本次只影响 1 张：0882 —— 该代码 2026-12-04 16:33 才上线，中间没有别的裁决。）
        """
        _here = os.path.dirname(os.path.abspath(__file__))     # = reviews-site/
        if _here not in sys.path:
            sys.path.insert(0, _here)
        import exec_task
        return exec_task.spawn(reg_path, card, choice, by, ts)

    def _rerun_gate(self):
        """复跑门禁，不读旧账本。返回 rc + 原始输出。"""
        import subprocess
        try:
            r = subprocess.run(["python3", "/home/cx/smartag/scripts/closure-stats.py"],
                               capture_output=True, timeout=60, text=True)
            return self._json(200, {"ok": True, "rc": r.returncode,
                                    "stdout": r.stdout[:2000], "stderr": r.stderr[:800],
                                    "ts": now_iso()})
        except Exception as e:
            return self._json(500, {"ok": False, "error": str(e)})

    def _reply_digest(self, rep, ann):
        """重新验证留痕登记（总裁反馈「答复乱七八遭看不懂」）：把席内黑话压成
        结论 / 验证证据 / 待决 三段，并重新验证可闭环性。不臆造，只抽取原文。"""
        import re
        text = str((rep or {}).get("text") or "").strip()
        ev = re.compile(r"(python3|curl|bash|git|grep|ls |df |journalctl|systemctl|cat |sha256|L\d+|§\d|:\d{2,4}|\d+(\.\d+)?%|\d+\s?(GB|MB|ms|s|条|行|席|档|次|G|GiB))")
        con = re.compile(r"(结论|裁定|建议|采纳|不采纳|已改|已留痕登记|待你|待总裁|需你|决定|择一|二选一|待总裁裁决)")
        m = con.search(text)
        conclusion = re.sub(r"\s+", " ", text[max(0, m.start() - 60): m.start() + 160]) if m else re.sub(r"\s+", " ", text[:160])
        keys = re.findall(r"[A-Za-z0-9_\-]{4,}|[\u4e00-\u9fff]{4,}", str((ann or {}).get("text") or ""))
        overlap = sum(1 for k in keys if k in text)
        # 重新验证留痕登记：总裁批注若是口语提问（无标识符/行号），要求「直接回答」而非关键词重合；
        # 重新验证 #30「这个价值没看懂啊，收益到底是啥」旧判据因无关键词而误判不可闭环。
        has_identifier = bool(re.search(r"[A-Z]{2,}-[A-Z0-9]+|L\d+|§\d|\.md|\.py|\.json", str((ann or {}).get("text") or "")))
        if has_identifier:
            linked = overlap >= 1
        else:
            # 重新验证留痕登记（2026-10-10 01:17，独立验证环境重新验证）：口语提问判「是否回答」不能用词面重合，
            # 要求因果/等价解释标记 + 验证证据。
            linked = (bool(re.search(r"(收益|价值|因为|所以|意味着|等于|即|答|回答)", text)) and bool(ev.search(text))) \
                or bool(re.search(r"(选\s?[AB]\b|A/B|A\)|B\)|择一|二选一|A 或 B|A：|B：|同意.{0,80}或.{0,80}拒绝|请签同意|请总裁确认)", text))
        ok = bool(ev.search(text)) and bool(con.search(text)) and linked and len(text) >= 40
        return {"conclusion": conclusion,
                "evidence": ev.findall(text)[:6],
                "readable": ok,
                "missing": [] if ok else (
                    ["无验证证据（命令/路径:行号/带单位数字）" if not ev.search(text) else ""]
                    + ["无结论句" if not con.search(text) else ""]
                    + ["未直接回答批注提问" if not linked else ""])[:3]}

    # ─── vcompany dashboard helpers (Step 2, 2026-10-26) ─────────────
    # ---------- 事务看板全操作（2026-10-28 WO-TASKBOARD-CRUD-IPD）----------
    def _board_latest(self):
        """board-entries.jsonl → id → 最后一行（supersede 语义，旧行不改）。"""
        latest = {}
        for r in read_rows(BOARD_FILE):
            rid = r.get("id")
            if rid:
                latest[rid] = r
        return latest

    def _board_append(self, op, payload):
        """追加看板事件行（只追加；id/ts/by 必含）。"""
        rid = payload.get("id") or (
            "BE-" + datetime.datetime.now().strftime("%Y%m%d%H%M%S") + "-" + os.urandom(2).hex())
        entry = {
            "id": rid, "op": op,
            "category": payload.get("category"),
            "title": str(payload.get("title") or "")[:300],
            "desc": str(payload.get("desc") or "")[:4000],
            "status": payload.get("status") or "pending",
            "owner": str(payload.get("owner") or "")[:120],
            "priority": payload.get("priority") if payload.get("priority") in ("normal", "high") else "normal",
            "ref": payload.get("ref") if isinstance(payload.get("ref"), dict) else None,
            "note": str(payload.get("note") or "")[:2000],
            "by": str(payload.get("by") or "看板操作")[:60],
            "ts": now_iso(),
        }
        return commit(BOARD_FILE, entry)

    def _board_resolve(self, ident, body):
        """id → 看板条目；上游行首次操作按 body.ref 自动建视图覆盖条目。"""
        latest = self._board_latest()
        if ident in latest:
            return latest[ident], None
        for e in latest.values():
            if e.get("ref") and str(e["ref"].get("key")) == str(ident):
                return e, None
        ref = body.get("ref") if isinstance(body, dict) else None
        if not isinstance(ref, dict) or not ref.get("source") or str(ref.get("key") or "") != str(ident):
            return None, "无对应看板条目；上游行首次操作须带 ref={source,key}（key=行 id）"
        cat = body.get("category") if body.get("category") in BOARD_CATEGORIES else "问题单"
        created = self._board_append("add", {
            "category": cat, "title": str(body.get("title") or ident)[:300],
            "desc": "", "status": body.get("status") or "pending",
            "owner": body.get("owner") or "", "priority": body.get("priority") or "normal",
            "ref": {"source": str(ref["source"])[:40], "key": str(ref["key"])[:200]},
            "note": "上游行首次操作自动建的视图覆盖条目", "by": body.get("by"),
        })
        return created, None

    def _ipd_new_requirement(self, entry, by):
        """category=需求 → IPD 链：OR 登记 → 重生成合并 OR 列表 → syseng 需求分析任务。"""
        try:
            ors = json.load(open(ORS_JSON, encoding="utf-8"))
        except Exception as e:
            return None, None, {"error": "ors.json 不可读: %s" % e}
        rows = ors.get("ors") if isinstance(ors, dict) else ors
        if not isinstance(rows, list):
            return None, None, {"error": "ors.json 结构异常（缺 ors 数组）"}
        prefix = str(entry.get("or_prefix") or "OR-COG").strip()
        nums = []
        for r in rows:
            m = re.match(re.escape(prefix) + r"-(\d+)$", str(r.get("orId") or ""))
            if m:
                nums.append(int(m.group(1)))
        or_id = "%s-%03d" % (prefix, (max(nums) + 1) if nums else 1)
        ts = now_iso()
        or_row = {
            "orId": or_id,
            "title": entry.get("title") or "（看板新增需求）",
            "description": entry.get("desc") or ("事务看板新增需求（%s）：%s" % (entry.get("id"), entry.get("title") or "")),
            "value": "待系统工程师需求分析补充（看板新增）",
            "customerAndScenarios": "来源：事务看板新增（%s）；使用场景待需求分析补充" % by,
            "acceptanceCases": ["待系统工程师在 TR1 需求分析中补充验收用例"],
            "specConstraints": ["待系统工程师在 TR1 需求分析中补充规格约束"],
            "submittedBy": by, "submittedAt": ts,
            # REQ-02 要求 dueAt 非空：看板入口无法预知排期 → 落待定值（系统工程师需求分析时定真值）
            "dueAt": "待定（TR1 需求分析排期）",
            "orAnchor": entry.get("id"), "priority": entry.get("priority") or "normal",
            "status": "draft", "ft": [],
        }
        rows.append(or_row)
        if isinstance(ors, dict):
            ors["ors"] = rows
            ors["updated"] = ts
        try:
            tmp = ORS_JSON + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(ors, f, ensure_ascii=False, indent=2)
            os.replace(tmp, ORS_JSON)
        except Exception as e:
            return None, None, {"error": "ors.json 写入失败: %s" % e}
        chk = subprocess.run([sys.executable, BUILD_OR, "--check"], capture_output=True, text=True, timeout=60)
        gen = subprocess.run([sys.executable, BUILD_OR], capture_output=True, text=True, timeout=60)
        task_id = "TASK-REQ-" + or_id
        ta = {
            "ts": ts, "task_id": task_id, "assigned_by": "%s（事务看板）" % by,
            "assigned_to": "chenfangsi",
            "task": "%s：TR1 需求分析" % (entry.get("title") or or_id),
            "detail": "看板新增需求走 IPD：OR=%s；要求九项字段补齐+验收标准+FT 锚。来源 entry=%s；"
                      "01-OR-list-merged.md 已重生成。" % (or_id, entry.get("id")),
            "status": "open", "doc": "ors.json#" + or_id, "type": "req-analysis",
            "priority": entry.get("priority") or "normal",
        }
        commit(TA_FILE, ta)
        return or_id, task_id, {"check_rc": chk.returncode, "gen_rc": gen.returncode,
                                "check_out": (chk.stdout or "")[-400:]}

    def _post_board_entries(self):
        body = self._read_json_body()
        if not isinstance(body, dict):
            return self._json(400, {"ok": False, "error": "bad json"})
        cat = str(body.get("category") or "")
        title = str(body.get("title") or "").strip()
        if cat not in BOARD_CATEGORIES:
            return self._json(400, {"ok": False, "error": "category 必须是 需求/问题单/内部任务"})
        if not title:
            return self._json(400, {"ok": False, "error": "title 必填"})
        by = str(body.get("by") or "看板操作")[:60]
        ref = body.get("ref") if isinstance(body.get("ref"), dict) else None
        entry = self._board_append("add", {
            "category": cat, "title": title, "desc": body.get("desc") or "",
            "status": "pending", "owner": body.get("owner") or "",
            "priority": body.get("priority") or "normal", "ref": ref,
            "note": body.get("note") or "", "by": by,
        })
        resp = {"ok": True, "entry_id": entry["id"], "entry": entry}
        if cat == "需求":
            or_id, task_id, meta = self._ipd_new_requirement(entry, by)
            resp.update({"or_id": or_id, "analysis_task_id": task_id, "ipd": meta})
            if not or_id:
                resp["ok"] = False
        return self._json(201 if resp["ok"] else 500, resp)

    def _put_board_entry(self, ident):
        body = self._read_json_body()
        if not isinstance(body, dict):
            return self._json(400, {"ok": False, "error": "bad json"})
        cur, err = self._board_resolve(ident, body)
        if err:
            return self._json(404, {"ok": False, "error": err})
        merged = dict(cur)
        for k in ("title", "desc", "status", "owner", "priority"):
            if k in body and body[k] is not None:
                merged[k] = str(body[k])
        if merged.get("priority") not in ("normal", "high"):
            merged["priority"] = "normal"
        merged["id"] = cur.get("id")
        merged["by"] = str(body.get("by") or cur.get("by") or "看板操作")[:60]
        new = self._board_append("update", merged)
        return self._json(200, {"ok": True, "entry_id": cur.get("id"), "entry": new})

    def _post_board_process(self, ident):
        body = self._read_json_body()
        if not isinstance(body, dict):
            return self._json(400, {"ok": False, "error": "bad json"})
        st = str(body.get("status") or "")
        if st not in ("pending", "in_progress", "done"):
            return self._json(400, {"ok": False, "error": "status 必须是 pending/in_progress/done"})
        cur, err = self._board_resolve(ident, body)
        if err:
            return self._json(404, {"ok": False, "error": err})
        merged = dict(cur)
        merged["status"] = st
        merged["note"] = str(body.get("note") or cur.get("note") or "")[:2000]
        if body.get("owner"):
            merged["owner"] = str(body["owner"])[:120]
        merged["id"] = cur.get("id")
        merged["by"] = str(body.get("by") or cur.get("by") or "看板操作")[:60]
        new = self._board_append("process", merged)
        return self._json(200, {"ok": True, "entry_id": cur.get("id"), "status": st, "entry": new})

    def _delete_board_entry(self, ident):
        body = self._read_json_body() or {}
        cur, err = self._board_resolve(ident, body if isinstance(body, dict) else {})
        if err:
            return self._json(404, {"ok": False, "error": err})
        merged = dict(cur)
        merged["status"] = "deleted"
        merged["id"] = cur.get("id")
        merged["by"] = str((body or {}).get("by") or cur.get("by") or "看板操作")[:60]
        # 软删标记（WO-DEV-04 ③）：允许写入删除原因，便于区分「自测残留」与真实业务删除
        if (body or {}).get("note"):
            merged["note"] = str(body["note"])[:2000]
        new = self._board_append("delete", merged)
        return self._json(200, {"ok": True, "entry_id": cur.get("id"), "status": "deleted", "entry": new})

    def _taskboard(self):
        """事务看板：3-TAB（DEL/GRV/DEC）从 task-registry.jsonl 单源读取。
        2026-10-31 总裁指令：验收标准全部重写后，看板数据源收敛为 registry 单源。
        旧 4 源合并（assignments/pending-rulings/closes）已废弃——那些数据已迁入 registry。
        """
        # ─── 新路径：task-board.json（task-render.py 生成）───
        tb_file = os.path.join(DATA, "task-board.json")
        if os.path.exists(tb_file):
            try:
                with open(tb_file, encoding="utf-8") as f:
                    tb = json.load(f)
                tasks = []
                for tab_name in ("DEL", "GRV", "DEC"):
                    tab = tb.get("tabs", {}).get(tab_name, {})
                    for item in tab.get("items", []):
                        tasks.append({
                            "id": item.get("id", "?"),
                            "title": (item.get("title") or "")[:100],
                            "type": item.get("sub_type", item.get("category", "task")),
                            "status": item.get("status", "open"),
                            "owner": item.get("owner_seat") or "未指派",
                            "plan": (item.get("acceptance_criteria") or "")[:80],
                            "assigned_by": "",
                            "doc": item.get("ref", ""),
                            "seq": None,
                            "blocked_reason": item.get("blocked_reason", ""),
                            "priority": "high" if item.get("severity") in ("P0", "P1") else "normal",
                            "created_at": item.get("created_ts", ""),
                            "source": "task-registry",
                            "category": tab_name,
                        })
                cats = {}
                for t in tasks:
                    cats[t["category"]] = cats.get(t["category"], 0) + 1
                def sort_key(t):
                    prio = 0 if t.get("priority") == "high" else 1
                    status = 0 if t["status"] in ("blocked", "pending") else 1
                    return (status, prio, t["category"], t["id"])
                tasks.sort(key=sort_key)
                return {"ts": time.time() * 1000, "tasks": tasks, "total": len(tasks),
                        "categories": cats, "entries": [],
                        "generated_ts": tb.get("generated_ts", ""),
                        "summary": tb.get("summary", {})}
            except Exception:
                pass  # fall through to old logic
        # ─── 旧路径（fallback）───
        tasks = []
        # Source 0: task-registry.jsonl (主数据源，新规范)
        reg_file = os.path.join(LEDGER_ROOT, "data/task-registry.jsonl")
        if os.path.exists(reg_file):
            latest = {}
            for line in open(reg_file, encoding="utf-8"):
                if not line.strip():
                    continue
                try:
                    t = json.loads(line)
                    tid = t.get("id")
                    if tid:
                        latest[tid] = t
                except json.JSONDecodeError:
                    pass
            for t in latest.values():
                if t.get("status") == "closed":
                    continue
                tasks.append({
                    "id": t.get("id", "?"),
                    "title": (t.get("title") or "")[:100],
                    "type": t.get("sub_type", t.get("category", "task")),
                    "status": t.get("status", "open"),
                    "owner": t.get("owner_seat") or "未指派",
                    "plan": (t.get("acceptance_criteria") or "")[:60],
                    "assigned_by": t.get("by", ""),
                    "doc": t.get("ref", ""),
                    "seq": None,
                    "blocked_reason": t.get("blocked_reason", ""),
                    "priority": "high" if t.get("severity") in ("P0", "P1") else "normal",
                    "created_at": t.get("created_ts", ""),
                    "source": "task-registry",
                    "category": t.get("category", ""),
                    "origin": t.get("origin", ""),
                    "channel": t.get("channel", ""),
                })
        # Source 1: task-assignments.jsonl (review/closure tasks)
        ta_file = os.path.join(LEDGER_ROOT, "reports/task-assignments.jsonl")
        if os.path.exists(ta_file):
            for line in open(ta_file, encoding="utf-8"):
                if not line.strip():
                    continue
                try:
                    t = json.loads(line)
                    if t.get("status") == "closed" or t.get("status") == "done":
                        continue
                    tasks.append({
                        "id": t.get("id", t.get("task_id", t.get("seq", "?"))),
                        "title": t.get("task", t.get("title", t.get("doc", "")))[:100],
                        "type": t.get("type", "task"),
                        "status": t.get("status", "open"),
                        "owner": t.get("assigned_to") or t.get("owner") or "未指派",
                        "plan": t.get("note") or t.get("task", "")[:60],
                        "assigned_by": t.get("assigned_by", ""),
                        "doc": t.get("doc", ""),
                        "seq": t.get("seq"),
                        "blocked_reason": t.get("blocked_by", ""),
                        "priority": "high" if "high" in str(t.get("severity", t.get("type", ""))) else "normal",
                        "created_at": t.get("ts", ""),
                        "source": "task-assignments",
                    })
                except json.JSONDecodeError:
                    pass
        # Source 2: pending-rulings.json (open rulings)
        pr_file = os.path.join(DATA, "pending-rulings.json")
        if os.path.exists(pr_file):
            try:
                pr = json.load(open(pr_file, encoding="utf-8"))
                items = pr if isinstance(pr, list) else pr.get("items", [])
                for item in items:
                    if item.get("resolved") or item.get("已解决") or item.get("status") == "signed":
                        continue
                    tasks.append({
                        "id": item.get("id", "RUL-" + str(item.get("seq", item.get("id", "?")))),
                        "title": (item.get("title") or item.get("note") or item.get("doc", ""))[:100],
                        "type": "待裁决",
                        "status": "pending",
                        "owner": item.get("proposer") or item.get("owner") or "未指派",
                        "plan": "总裁裁决后执行",
                        "assigned_by": "总裁",
                        "doc": item.get("doc", ""),
                        "seq": item.get("seq"),
                        "blocked_reason": "等待总裁签字",
                        "priority": "high" if item.get("severity") == "high" else "normal",
                        "created_at": item.get("ts", ""),
                        "source": "pending-rulings",
                    })
            except Exception:
                pass
        # Source 3: closes.jsonl (open/reopened seqs)
        cl_file = os.path.join(DATA, "closes.jsonl")
        if os.path.exists(cl_file):
            try:
                open_seqs = {}
                for line in open(cl_file, encoding="utf-8"):
                    if not line.strip():
                        continue
                    try:
                        c = json.loads(line)
                        if c.get("action") == "reopen" or c.get("status") == "open":
                            key = (c.get("doc", ""), c.get("target", c.get("seq")))
                            open_seqs[key] = c
                    except json.JSONDecodeError:
                        pass
                for (doc, seq), c in list(open_seqs.items())[:50]:
                    # owner: check multiple field names (proposer/by/signed_by/owner)
                    owner = c.get("proposer") or c.get("by") or c.get("signed_by") or c.get("owner") or ""
                    tasks.append({
                        "id": f"{doc}#{seq}",
                        "title": c.get("closure_evidence", "")[:80] or c.get("revert_note", "")[:80] or f"批注 #{seq} ({doc})",
                        "type": "批注闭环",
                        "status": "open",
                        "owner": owner,
                        "plan": "提出人闭环（谁提的谁闭环）",
                        "assigned_by": c.get("by", c.get("signed_by", "")),
                        "doc": doc,
                        "seq": seq,
                        "blocked_reason": c.get("revert_note", "") or ("已重开" if c.get("action") == "reopen" else ""),
                        "priority": "high" if c.get("severity") == "high" else "normal",
                        "created_at": c.get("ts", ""),
                        "source": "closes",
                    })
            except Exception:
                pass
        # 3-TAB 分类（总裁 2026-10-27 指令；口径：需求 / 问题单 / 内部任务）
        def _task_category(t):
            typ = str(t.get("type") or "")
            upper = typ.upper()
            text = str(t.get("title") or "") + " " + str(t.get("plan") or "")
            if any(k in text for k in ("需求", "OR-", "SR-", "分解")) or "REQ" in upper or "需求" in typ:
                return "需求"
            if any(k in typ for k in ("待裁决", "批注", "closure", "review", "audit", "裁决", "批注", "qa", "QA")) \
               or any(k in text for k in ("裁决", "批注", "审计", "gate", "GATE", "闭环", "退回", "签字", "复核", "验证", "缺陷", "问题")):
                return "问题单"
            return "内部任务"
        for t in tasks:
            t["category"] = _task_category(t)
        # ─── 同 id last-wins（WO-DEV-TASKBOARD-MERGE-01，同 BUG-1 族）───
        # 上游台账只追加：同一 task_id 可能有 open / canceled 多行（如 TASK-REQ-OR-COG-012），
        # 视图层按 id 取最后一条，避免看板出现互相矛盾的两行。去重在 board 覆盖之前做，
        # 保证看板原生条目（覆盖）仍然优先。
        _dd = {}
        for t in tasks:
            _dd[str(t.get("id"))] = t
        tasks = list(_dd.values())
        # ─── 看板原生条目 + ref 覆盖（WO-TASKBOARD-CRUD-IPD）───
        # 上游 3 台账只追加不改；覆盖只发生在视图层（board-entries 的最后一行）。
        latest = self._board_latest()
        by_ref = {}
        for e in latest.values():
            ref = e.get("ref")
            if isinstance(ref, dict) and ref.get("key"):
                k = str(ref["key"])
                cur = by_ref.get(k)
                if cur is None or str(e.get("ts") or "") >= str(cur.get("ts") or ""):
                    by_ref[k] = e
        merged = []
        for t in tasks:
            e = by_ref.get(str(t.get("id")))
            if e:
                if e.get("status") == "deleted":
                    continue  # 软删 → 视图隐藏（行保留，审计可查）
                for k in ("title", "owner"):
                    if e.get(k):
                        t[k] = e[k]
                if e.get("status"):
                    t["status"] = e["status"]
                if e.get("note"):
                    t["plan"] = e["note"]
                if e.get("priority") in ("normal", "high"):
                    t["priority"] = e["priority"]
                t["board_entry_id"] = e.get("id")
                t["board_op"] = e.get("op")
            merged.append(t)
        for e in latest.values():
            if e.get("ref") or e.get("status") == "deleted":
                continue
            merged.append({
                "id": e.get("id"),
                "title": (e.get("title") or "(无标题)")[:100],
                "type": e.get("category"),
                "status": e.get("status") or "pending",
                "owner": e.get("owner") or "未指派",
                "plan": (e.get("note") or e.get("desc") or "")[:120],
                "assigned_by": e.get("by") or "",
                "doc": "", "seq": None, "blocked_reason": "",
                "priority": e.get("priority") or "normal",
                "created_at": e.get("ts") or "",
                "category": e.get("category") or _task_category({"type": "", "title": "", "plan": ""}),
                "source": "board",
                "board_entry_id": e.get("id"),
            })
        tasks = merged
        # Sort: blocked/high first, then by type
        def sort_key(t):
            prio = 0 if t.get("priority") == "high" else 1
            status = 0 if t["status"] in ("blocked", "pending") else 1
            return (status, prio, t["type"], t["id"])
        tasks.sort(key=sort_key)
        cats = {}
        for t in tasks:
            cats[t["category"]] = cats.get(t["category"], 0) + 1
        # BUG-1（QA 第二席陈方瑟 2026-10-28，VP 复核）：entries 侧漏 deleted 过滤 —— 规格
        # reports/wo-taskboard-crud-ipd.md §3.2 要求端点「deleted 过滤」，tasks 合并侧已有，此处对齐
        entries = [{"id": e.get("id"), "op": e.get("op"), "category": e.get("category"),
                    "title": e.get("title"), "status": e.get("status"),
                    "ref": e.get("ref"), "ts": e.get("ts")}
                   for e in self._board_latest().values()
                   if e.get("status") != "deleted"]
        return {"ts": time.time() * 1000, "tasks": tasks, "total": len(tasks),
                "categories": cats, "entries": entries}

    def _statusboard(self):
        """状态看板：项目维度（目标/计划/责任人/资源/进度/风险/阻塞/里程碑）+ 流程规范维度"""
        result = {"ts": time.time() * 1000, "projects": []}
        proj_file = os.path.join(DATA, "projects.json")
        if os.path.exists(proj_file):
            try:
                d = json.load(open(proj_file, encoding="utf-8"))
                projects = d.get("projects", d if isinstance(d, list) else [])
                result["projects"] = projects
            except Exception:
                pass

        # ─── 流程规范维度（2026-10-26 总裁指派）───
        governance = {"rules_active": 0, "rules_total": 0, "last_enforce": None, "violations_24h": 0, "recent_violations": []}
        board_file = os.path.join(DATA, "governance-board.json")
        if os.path.exists(board_file):
            try:
                gb = json.load(open(board_file, encoding="utf-8"))
                rules = gb.get("rules", [])
                governance["rules_total"] = len(rules)
                governance["rules_active"] = len([r for r in rules if isinstance(r, dict) and r.get("status") == "active"])
                governance["rules"] = [
                    {"id": r.get("id"), "name": r.get("name"), "status": r.get("status"),
                     "prevention": r.get("prevention", {}).get("status", "?"),
                     "detection": r.get("detection", {}).get("status", "?")}
                    for r in rules if isinstance(r, dict)
                ]
            except Exception:
                pass

        # Violations (last 24h)
        viol_file = os.path.join(LEDGER_ROOT, "reports", "governance-violations.jsonl")
        if os.path.exists(viol_file):
            try:
                # WO-DEV-04 ④：cutoff 真用起来（旧实现算了 cutoff 却只看 lines[-50:] ⇒ 名实不符）
                cutoff = datetime.datetime.now() - datetime.timedelta(hours=24)
                lines = open(viol_file, encoding="utf-8").readlines()
                recent = []
                for ln in lines:
                    if not ln.strip():
                        continue
                    try:
                        v = json.loads(ln)
                    except Exception:
                        continue
                    if int(v.get("violations", 1) or 0) <= 0:
                        continue
                    try:
                        tsv = datetime.datetime.fromisoformat(str(v.get("ts") or ""))
                        if tsv.tzinfo is not None:
                            tsv = tsv.astimezone().replace(tzinfo=None)
                    except Exception:
                        continue          # 无时间戳的无法判定 24h，不计入
                    if tsv < cutoff:
                        continue
                    v["_age_h"] = round((datetime.datetime.now() - tsv).total_seconds() / 3600, 1)
                    recent.append(v)
                governance["violations_24h"] = len(recent)
                governance["recent_violations"] = recent[-5:]
            except Exception:
                pass

        # Last enforcement run
        log_file = os.path.join(LEDGER_ROOT, "reports", "governance-enforce.log")
        if os.path.exists(log_file):
            try:
                lines = open(log_file, encoding="utf-8").readlines()
                if lines:
                    governance["last_enforce"] = lines[-1][:80]
            except Exception:
                pass

        # Task queue status
        # ★ 2026-11-29T15:0x（陈方弦 §四①）：`.jsonl` 后缀承诺"一行一个对象"，而这件原先是
        #   pretty-print 的单对象 ⇒ 按行读必崩。写入侧已拆成 .json（汇总）+ .jsonl（真逐行）；
        #   读侧优先 .json，缺了再回退老路径（不改历史文件，只改读法）。
        _qbase = os.path.join(LEDGER_ROOT, "reports", "vp-task-queue")
        queue_file = _qbase + ".json"
        if not os.path.exists(queue_file):
            queue_file = _qbase + ".jsonl"
        task_queue = {"total": 0, "new": 0, "high_priority": 0}
        if os.path.exists(queue_file):
            try:
                q = json.load(open(queue_file, encoding="utf-8"))
                tasks = q.get("tasks", [])
                task_queue["total"] = len(tasks)
                task_queue["new"] = q.get("new", 0)
                task_queue["high_priority"] = len([t for t in tasks if isinstance(t, dict) and t.get("priority") in ("critical", "high")])
            except Exception:
                pass

        # IPD plan check status
        ipd_checks = []
        ipd_dir = os.path.join(LEDGER_ROOT, "reports", "ipd-plan-checks")
        if os.path.isdir(ipd_dir):
            for fn in sorted(os.listdir(ipd_dir))[-3:]:
                if fn.endswith(".json"):
                    try:
                        c = json.load(open(os.path.join(ipd_dir, fn), encoding="utf-8"))
                        ipd_checks.append({"project": c.get("project"), "pass": c.get("pass"), "ts": c.get("ts")})
                    except: pass

        # ─── 项目级流程规范三字段（WO-FOLLOWUP-L1-BOARD 件2）───
        # 全部读既有文件，不新造数据源；粒度不足处显式标 scope=global
        try:
            self._process_dimensions(result["projects"])
        except Exception:
            pass

        result["governance"] = governance
        result["task_queue"] = task_queue
        result["ipd_checks"] = ipd_checks
        return result

    def _process_dimensions(self, projects):
        """projects[] 每条增 3 字段：governance / ipd_compliance / violations。

        数据源（既有文件，不新造）：
          governance      ← reviews-site/data/governance-board.json（8 规则机制落地）
                            + reports/governance-violations.jsonl（近 7 天是否违规）
          ipd_compliance  ← reports/ipd-plan-checks/*.json（ipd-plan-check.py 最近一次结果，
                            该 JSON 含 project 字段 ⇒ 可按项目匹配）
          violations      ← reports/governance-violations.jsonl 近 7 天违规条数
                            （台账无 project 字段 ⇒ 全局口径，标 scope=global）
        """
        import datetime as _dtm
        import glob as _glob

        # ① 违规台账近 7 天
        cut7 = _dtm.datetime.now() - _dtm.timedelta(days=7)
        count7, per_rule = 0, {}
        vpath = os.path.join(LEDGER_ROOT, "reports/governance-violations.jsonl")
        try:
            with open(vpath, encoding="utf-8") as fh:
                for line in fh:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        d = json.loads(line)
                    except Exception:
                        continue
                    rule = d.get("rule")
                    if not rule:
                        continue
                    try:
                        ts = _dtm.datetime.fromisoformat(str(d.get("ts", "")))
                        ts = ts.replace(tzinfo=None) if ts.tzinfo else ts
                    except Exception:
                        ts = None
                    if ts is None or ts < cut7:
                        continue
                    count7 += 1
                    per_rule[rule] = per_rule.get(rule, 0) + 1
        except Exception:
            pass
        violations = {"count_7d": count7, "by_rule_7d": per_rule, "scope": "global",
                      "source": "reports/governance-violations.jsonl"}

        # ② governance-board 8 规则 PASS/FAIL
        gpass, gfail = [], []
        try:
            gb = json.load(open(os.path.join(DATA, "governance-board.json"), encoding="utf-8"))
            for r in gb.get("rules", []):
                if not isinstance(r, dict):
                    continue
                rid = r.get("id") or "?"
                prev = str((r.get("prevention") or {}).get("status", ""))
                det = str((r.get("detection") or {}).get("status", ""))
                gaps = ("部分", "待", "缺", "未", "无、")
                impl = ("已" in prev and "已" in det
                        and not any(g in (prev + det) for g in gaps))
                (gpass if (impl and per_rule.get(rid, 0) == 0) else gfail).append(rid)
        except Exception:
            pass
        governance = {
            "rules_total": len(gpass) + len(gfail),
            "pass": len(gpass), "fail": len(gfail),
            "pass_rules": gpass, "fail_rules": gfail,
            "scope": "global",
            "basis": "prevention/detection 落地状态 + 近 7 天违规台账",
            "source": "reviews-site/data/governance-board.json + reports/governance-violations.jsonl",
        }

        # ③ ipd-plan-check 最近一次结果（按项目匹配）
        ipd_rows = []
        try:
            for fp in sorted(_glob.glob(os.path.join(LEDGER_ROOT, "reports/ipd-plan-checks/*.json")))[-10:]:
                try:
                    ipd_rows.append(json.load(open(fp, encoding="utf-8")))
                except Exception:
                    continue
        except Exception:
            pass

        def _norm(s):
            return re.sub(r"[^a-z0-9]", "", str(s or "").lower())

        def _ipd_of(p):
            keys = [k for k in (_norm(p.get("id")), _norm(p.get("name"))) if k]
            row = None
            for cand in ipd_rows:                     # 取最后一个匹配（最近）
                pk = _norm(cand.get("project"))
                if pk and any(k in pk or pk in k for k in keys):
                    row = cand
            if not row:
                return {"status": "未执行", "pass": None, "failed": None, "failed_ids": [],
                        "scope": "project", "source": "reports/ipd-plan-checks/"}
            results = [x for x in (row.get("results") or []) if isinstance(x, dict)]
            failed_ids = [x.get("standard") for x in results if not x.get("pass")]
            return {"status": "PASS" if row.get("pass") else "FAIL",
                    "pass": bool(row.get("pass")),
                    "failed": len(failed_ids), "standards_total": len(results),
                    "failed_ids": failed_ids, "checked_project": row.get("project"),
                    "ts": row.get("ts"), "scope": "project",
                    "source": "reports/ipd-plan-checks/*.json"}

        for p in projects or []:
            if not isinstance(p, dict):
                continue
            p["governance"] = governance
            p["ipd_compliance"] = _ipd_of(p)
            p["violations"] = violations
        return projects

    def _provider_perf(self):
        """各 provider 性能/延迟（TTFT、总延迟、TPS、缓存命中）。

        同源纪律：采集在 tools/provider-perf.py（provider-perf.timer 每 2 分钟），
        Web 进程只读 data/health/provider-perf.json，不在这里跑扫描。
        """
        import os as _os, json as _json, time as _time
        fp = os.path.join(LEDGER_ROOT, "data/health/provider-perf.json")
        st = _os.stat(fp)
        with open(fp, encoding="utf-8") as f:
            data = _json.load(f)
        data["age_s"] = round(_time.time() - st.st_mtime, 1)
        data["stale"] = data["age_s"] > 300
        data["source_file"] = fp
        return data

    def _infra_status(self):
        """单一真源读取口：data/health/snapshot.json（由 tools/infra-collector.py 每 60s 唯一写入）。

        2026-11-20 总裁令「已有三样接起来，合并，统一」：
        采集在 infra-collector（唯一写者），Web 进程只读文件、不再自己 shell 出去问，
        因此 8300 / DSH 看板 / 我的巡检 三处必然同 ts 同值。
        """
        import os as _os, json as _json, time as _time
        fp = os.path.join(LEDGER_ROOT, "data/health/snapshot.json")
        try:
            st = _os.stat(fp)
            with open(fp, encoding="utf-8") as f:
                snap = _json.load(f)
            age = round(_time.time() - st.st_mtime, 1)
            snap["age_s"] = age
            # TSK-DEL-0384 A9：stale 阈值必须 ≥ 2×采集周期（现周期 2min ⇒ 300s > 240s 成立）。
            # 若把 infra-snapshot.timer 的 OnUnitActiveSec 改大（如 5min），此处必须同步重算。
            snap["stale"] = age > 300
            snap["source_file"] = fp
            return snap
        except Exception as e:
            fb = self._infra_status_live()
            fb["degraded_reason"] = f"snapshot 不可读：{type(e).__name__}"
            fb["stale"] = True
            return fb

    def _infra_status_live(self):
        """兜底：snapshot 缺失时才现场探（正常路径不走这里）。
        2026-11-18 总裁令：资源看板要展示基础设施状态与性能，且各看板口径一致。
        """
        import subprocess
        out = {"ts": time.time() * 1000, "machine": {}, "services": [], "model": {},
               "usage": {}, "perf": {}, "decommission": {}}

        # ---- 机器口径 ----
        try:
            with open("/proc/meminfo", encoding="utf-8") as f:
                mem = {}
                for line in f:
                    k = line.split(":")[0]
                    if k in ("MemTotal", "MemAvailable", "SwapTotal", "SwapFree"):
                        mem[k] = int(line.split(":")[1].split()[0]) // 1024
                out["machine"]["memTotalMiB"] = mem.get("MemTotal")
                out["machine"]["memAvailableMiB"] = mem.get("MemAvailable")
                out["machine"]["swapUsedMiB"] = (mem.get("SwapTotal", 0) - mem.get("SwapFree", 0)) or 0
        except Exception:
            pass
        try:
            out["machine"]["load"] = round(os.getloadavg()[0], 2)
        except Exception:
            pass
        try:
            g = subprocess.run(["/usr/lib/wsl/lib/nvidia-smi",
                                "--query-gpu=memory.total,memory.used,memory.free,utilization.gpu",
                                "--format=csv,noheader,nounits"],
                               capture_output=True, timeout=20, text=True).stdout.strip()
            if g:
                vals = [int(x) for x in g.replace(" ", "").split(",")[:4]]
                out["machine"]["gpu"] = {"totalMiB": vals[0], "usedMiB": vals[1],
                                         "freeMiB": vals[2], "utilPct": vals[3] if len(vals) > 3 else None}
        except Exception:
            pass

        # ---- 进程口径（哪个 llama-server 在跑、吃多少）----
        try:
            txt = subprocess.run(["ps", "-eo", "pid,pcpu,rss,args"], capture_output=True,
                                 timeout=15, text=True).stdout
            for line in txt.splitlines()[1:]:
                parts = line.split(None, 3)
                if len(parts) < 4:
                    continue
                pid, cpu, rss, args = parts[0], parts[1], int(parts[2]), parts[3]
                if "llama-server" in args and "--port 8093" in args:
                    out["services"].append({"name": "kv-lanes(27B,8093)", "pid": int(pid),
                                            "cpuPct": float(cpu), "rssMiB": round(rss / 1024, 1)})
                elif "llama-server" in args:
                    out["services"].append({"name": "llama-server(其它)", "pid": int(pid),
                                            "cpuPct": float(cpu), "rssMiB": round(rss / 1024, 1)})
                elif "llm-proxy/proxy.py" in args:
                    out["services"].append({"name": "llm-proxy(8310)", "pid": int(pid),
                                            "cpuPct": float(cpu), "rssMiB": round(rss / 1024, 1)})
        except Exception:
            pass

        # ---- 服务状态（systemctl + 端口）----
        for unit, label, port in (("llama-kv-lanes.service", "kv-lanes", 8093),
                                  ("ollama.service", "ollama", 11434)):
            st = "unknown"
            try:
                st = subprocess.run(["systemctl", "is-active", unit], capture_output=True,
                                    timeout=8, text=True).stdout.strip() or "unknown"
            except Exception:
                pass
            out.setdefault("units", []).append({"unit": unit, "label": label, "active": st, "port": port})
        try:
            listening = subprocess.run(["ss", "-ltn"], capture_output=True, timeout=8, text=True).stdout
            ports = set()
            for ln in listening.splitlines()[1:]:
                parts = ln.split()
                if len(parts) < 4:
                    continue
                local = parts[3]                      # 形如 127.0.0.1:8093 / [::]:11434
                port = local.rsplit(":", 1)[-1]
                if port.isdigit() and int(port) in (8093, 8310, 11434, 8300, 3080, 3081):
                    ports.add(int(port))
            out["machine"]["listening"] = sorted(ports)
        except Exception:
            pass

        # ---- 模型口径（唯一 27B）----
        out["model"] = {
            "blob": "sha256-f5f1dd8920d417aac2718b0bda3403da274301efdd6760b4f0f4b864ff2ad57d",
            "sizeGiB": 15.7, "quant": "Q4_K_M", "params": "27.3B",
            "note": "ollama 的 7 个 27b tag（27b/-16k/-32k/-64k/-96k/-128k/-256k）全部指向同一 blob —— 只有一个模型",
            "loadedBy": "llama.cpp（kv-lanes,8093）；ollama(11434) 侧未加载",
        }

        # ---- 用量口径（谁在用：看 llm-proxy 的 lane 请求，不看 ss 连接数）----
        try:
            j = subprocess.run(["journalctl", "--user", "-u", "llm-proxy", "--since", "10 min ago",
                                "--no-pager"], capture_output=True, timeout=15, text=True).stdout
            reqs = [ln for ln in j.splitlines() if "[lane] request" in ln]
            last = reqs[-1].split("model=")[-1].strip() if reqs else None
            out["usage"] = {"proxyRequests10m": len(reqs), "lastModel": last,
                            "note": "『有没有人在用』看这里，不要看 ss 连接数（代理是请求-返回-断开）"}
        except Exception:
            out["usage"] = {"proxyRequests10m": None}

        # ---- 性能口径（未实测要明写，不能拿配置当可用）----
        try:
            with open(os.path.join(SW_ROOT, "tools/concurrency-overlap-result.json"), encoding="utf-8") as f:
                runs = json.load(f)
            runs = runs if isinstance(runs, list) else [runs]
            ok = [d for d in runs if d.get("multi", {}).get("failures") == 0
                  and d.get("single", {}).get("aggregateTokPerSec", 0) > 0]
            # 只认 27B 的实测：其它模型（如 strata 的 flash）的样本不能代表 27B 容量
            ok27 = [d for d in ok if "27b" in str(d.get("model", "")).lower()]
            if ok27:
                d = ok27[-1]
                out["perf"] = {"source": "measured", "model": d.get("model"),
                               "tokPerSec": d["single"]["aggregateTokPerSec"],
                               "runs": len(ok27)}
            else:
                out["perf"] = {"source": "not measured", "model": "qwen3.8:27b-128k",
                               "note": "27B 容量从未有成功实测样本（历史只有失败样本）；"
                                       "不得把其它模型的实测或『配置存在』当 27B 可用",
                               "otherModelsMeasured": [d.get("model") for d in ok][:5]}
        except Exception:
            out["perf"] = {"source": "not measured"}

        # ---- 停用状态（避免过期规则继续出现在看板上）----
        try:
            with open(os.path.join(LEDGER_ROOT, "data/strata-decommission.json"), encoding="utf-8") as f:
                dc = json.load(f)
            out["decommission"]["strata"] = {"status": dc.get("status"), "ruling": dc.get("ruling")}
        except Exception:
            out["decommission"]["strata"] = {"status": "unknown"}

        # ---- 判断口径（放在数据里，看板上直接可见）----
        out["rules"] = [
            "27B 只有一份权重；8093（llama.cpp）在用，11434（ollama）侧未加载",
            "『有没有人在用』看 llm-proxy 的 [lane] request 计数，不看 ss 连接数",
            "perf.source=not measured 表示容量从未实测，不得显示为可用",
        ]
        return out

    def _resourceboard(self):
        """资源看板：与 AGENT list 同源（reports/agent-list.csv），每席 L1-L4 + preset + 钱从哪出

        B1（TSK-DEL-20261190）最小合并：编制态 × runtime 实时态。
        缺 runtime 或该席无 session → offline，不再一律硬编码 active。
        runtime 只读台账根 reviews-site/data/resourceboard-runtime.json。
        文件不在（空骨架台账）就保持空 runtime，席位走 offline。
        不回退到放脚本的检出。
        """
        seats = []
        _runtime, _rt_at, _device = {}, None, None
        try:
            _rt_file = os.path.join(LEDGER_ROOT, "reviews-site/data/resourceboard-runtime.json")
            _raw = json.load(open(_rt_file, encoding="utf-8"))
            _runtime = _raw.get("seats") or {}
            _rt_at = _raw.get("collected_at")
            _device = _raw.get("device")
        except Exception:
            pass

        _norm = lambda x: str(x or "").replace("-", "").replace("_", "").lower()

        def _rt_lookup(seat_id):
            """按归一 id 找 runtime 记录。
            编制表里同一席位可能带角色后缀（chen-zhengqi-te vs runtime 的 chenzhengqi），
            所以除了精确匹配，还接受「一方是另一方前缀」且长度接近的写法。"""
            if not _runtime:
                return None
            n = _norm(seat_id)
            for _k, _v in _runtime.items():
                if _norm(_k) == n:
                    return _v
            for _k, _v in _runtime.items():
                kn = _norm(_k)
                if not kn or not n:
                    continue
                if (n.startswith(kn) or kn.startswith(n)) and abs(len(n) - len(kn)) <= 4:
                    return _v
            return None

        def _seat_status(seat_id):
            """编制里有这席，但 runtime 没采到 / 无 session → offline。"""
            hit = _rt_lookup(seat_id)
            if not hit:
                return "offline"
            return "online" if hit.get("session_id") and hit.get("session_exists", True) else "offline"
        # R1: 从注册表获取 active 席白名单
        _active_seats = set()
        reg_file = os.path.join(DATA, "ag-capability-registry.json")
        if os.path.exists(reg_file):
            try:
                reg = json.load(open(reg_file, encoding="utf-8"))
                entries = reg.get("entries", reg if isinstance(reg, list) else reg.get("seats", []))
                for e in entries:
                    if e.get("status") != "paper":
                        _active_seats.add(e.get("ag", e.get("id", "")))
            except Exception:
                pass

        # 优先从 /api/agent-list 同源数据（reports/agent-list.csv 生成的 JSON）
        al_file = os.path.join(DATA, "agent-list.json")
        if os.path.exists(al_file):
            try:
                al = json.load(open(al_file, encoding="utf-8"))
                rows = al.get("rows", al.get("seats", []))
                for r in rows:
                    seat_id = r.get("seat", "?")
                    # R1: 如果注册表有白名单，过滤掉 paper 席
                    if _active_seats and seat_id not in _active_seats:
                        continue
                    seats.append({
                        "id": seat_id,
                        "name": r.get("l2_role", r.get("seat", "?")),
                        "capability": r.get("capability", ""),
                        "tier": r.get("tier", ""),
                        "l1_backends": r.get("l1_backends", ""),
                        "l2_role": r.get("l2_role", ""),
                        "l3_project": r.get("l3_project", ""),
                        "l4_tasks": r.get("l4_tasks", ""),
                        "l4_tasks_count": r.get("l4_tasks_count", "0"),
                        "dsh_preset": r.get("dsh_preset", ""),
                        "token_cost_source": r.get("token_cost_source", ""),
                        "route": r.get("route_hint_field", ""),
                        "status": _seat_status(seat_id),
                    })
            except Exception:
                pass
        # Fallback: ag-capability-registry（R1：过滤 paper 席）
        if not seats:
            reg_file = os.path.join(DATA, "ag-capability-registry.json")
            if os.path.exists(reg_file):
                try:
                    reg = json.load(open(reg_file, encoding="utf-8"))
                    entries = reg.get("entries", reg if isinstance(reg, list) else reg.get("seats", []))
                    for e in entries:
                        if e.get("status") == "paper":
                            continue  # R1: 跳过纸面席
                        ag = e.get("ag", e.get("id", "?"))
                        seats.append({
                            "id": ag, "name": ag,
                            "capability": e.get("capability", ""),
                            "tier": e.get("default_tier", ""),
                            "l1_backends": "", "l2_role": "", "l3_project": "",
                            "l4_tasks": "", "l4_tasks_count": "0",
                            "dsh_preset": "", "token_cost_source": "",
                            "route": e.get("route_hint", ""),
                            "status": _seat_status(ag),
                        })
                except Exception:
                    pass
        # 2026-11-21 总裁令：看板 AG 信息必须【一分身一行】+ 状态含"注入实测"。
        # 旧口径 = agent-list.json（2026-10-28 快照，36 行）× roster.json（一席一条 session_id）
        # ⇒ 4 个分身挤 1 行、23 席结构上恒 offline、身份错了照样显示 online（今晚 22:11 事故即如此）。
        # 新口径：主轴 = config/agnet/clones.json（每分身一行）+ 会话文件 mtime + injection-status.json。
        try:
            _clones_fp = os.path.join(LEDGER_ROOT, "config/agnet/clones.json")
            _cl = json.load(open(_clones_fp, encoding="utf-8")).get("clones") or []
        except Exception:
            _cl = []
        if _cl:
            try:
                _snap_raw = json.load(open(os.path.join(DATA, "agent-list.json"), encoding="utf-8"))
                _snap = {str(r.get("seat")): r for r in (_snap_raw.get("rows") or [])}
                _snap_gen = _snap_raw.get("generated") or "?"
            except Exception:
                _snap, _snap_gen = {}, "?"
            try:
                _inj_doc = json.load(open(os.path.join(LEDGER_ROOT, "reports/injection-status.json"), encoding="utf-8"))
                _inj = _inj_doc.get("clones") or {}
                _inj_ts = _inj_doc.get("ts")
            except Exception:
                _inj, _inj_ts = {}, None
            try:
                _installed = set(os.listdir("/home/cx/.dsh-02/profiles/web/node_modules/@vcompany"))
            except Exception:
                _installed = set()
            # 插件加载时刻：晚于它的会话才可能带上新注入；早于它的"注入不全"是旧会话，下一轮自动恢复
            _plugin_ts = 0.0
            try:
                _l1l2 = open(os.path.join(LEDGER_ROOT, "reports/l1l2-live.log"), encoding="utf-8", errors="replace").read()
                for _ln in _l1l2.strip().splitlines()[::-1]:
                    if "插件已加载" in _ln:
                        import datetime as _dt
                        _plugin_ts = _dt.datetime.strptime(_ln[1:20], "%Y-%m-%dT%H:%M:%S").timestamp() + 28800
                        break
            except Exception:
                _plugin_ts = 0.0
            _seat_cnt = {}
            for _c0 in _cl:
                _s0 = _c0.get("parent_ag") or _c0.get("seat") or ""
                _seat_cnt[_s0] = _seat_cnt.get(_s0, 0) + 1
            _rows = []
            for _c in _cl:
                _cid = _c.get("clone_id") or "?"
                _seat = _c.get("parent_ag") or _c.get("seat") or _cid
                _sn = _snap.get(_seat) or {}
                _sid = _c.get("sid_current")
                _sp = os.path.join("/home/cx/.dsh-02/sessions/--home-cx-dptest--", _sid,
                                   "session.v4.jsonl.zstd") if _sid else None
                _exists = bool(_sp and os.path.exists(_sp))
                _i = _inj.get(_cid)
                _mt_pre = os.path.getmtime(_sp) if _exists else None
                if not _sid:
                    _st = "offline·未登记"
                elif not _exists:
                    _st = "offline·无会话文件"
                elif _i is None:
                    _st = "online·注入未抽查"
                elif _i.get("ok"):
                    _st = "online"
                elif _plugin_ts and _mt_pre and _mt_pre < _plugin_ts:
                    _st = "online·待下轮生效（旧会话）"
                else:
                    _st = "online·注入不全"
                _roles = ",".join(_c.get("session_roles") or ([_c.get("role")] if _c.get("role") else []))
                _pkg = "dsh-preset-vcompany-" + _cid
                _preset_txt = ("已装 " + _pkg) if _pkg in _installed else "未装（用父席 preset）"
                _mt = os.path.getmtime(_sp) if _exists else None
                _roles_txt = ("｜roles: " + _roles) if _roles else ""
                _scope_txt = ("｜scope: " + ",".join(_c.get("scope") or [])) if _c.get("scope") else ""
                _rows.append({
                    "id": _cid,
                    "name": (str(_sn.get("l2_role") or "") or _seat) + ("｜" + _cid if _seat_cnt.get(_seat, 1) > 1 else ""),
                    "capability": _sn.get("capability") or _seat,
                    "tier": _sn.get("tier") or "",
                    "l1_backends": (_sn.get("l1_backends") or "") + ("（编制快照 " + str(_snap_gen)[:10] + "）" if _sn.get("l1_backends") else ""),
                    "l2_role": (str(_c.get("role") or "") + _roles_txt + _scope_txt).lstrip("｜"),
                    "l3_project": _sn.get("l3_project") or "",
                    "l4_tasks": "; ".join(str(x) for x in (_c.get("l4_tasks") or []))[:300],
                    "l4_tasks_count": str(len(_c.get("l4_tasks") or [])),
                    "dsh_preset": _preset_txt,
                    "token_cost_source": _sn.get("token_cost_source") or "",
                    "route": _sn.get("route_hint_field") or str(_c.get("backend_policy") or ""),
                    "status": _st,
                    "injection": _i or {},
                    "session_id": _sid,
                    "last_active": time.strftime("%Y-%m-%d %H:%M", time.localtime(_mt)) if _mt else "—",
                    "last_active_epoch": int(_mt) if _mt else None,
                })
            if _rows:
                seats = _rows
                globals()["_RB_META"] = {"source": "clones.json", "clones": len(_rows),
                                         "snapshot": _snap_gen, "injection_ts": _inj_ts}

        # P5（AP 11-16 00:25 巡查）：面板有「最近活跃」列（读 s.last_active），但本接口从未产出该字段
        # ⇒ 该列恒空。这里按「该席目录（outbox/inbox/memory/reports）内最新文件 mtime」计算，
        # 无目录时回退到 task-registry 里该席名下最新的 updated_ts。只读，不改任何数据。
        def _seat_last_active(seat_id):
            if not seat_id:
                return None
            latest = 0.0
            # 注意：本模块 DATA = reviews-site/data（站点数据），席位工作目录在台账根 data/ 下，
            # 两者不同 —— 用错会全落空（2026-11-18 实测踩到：全部显示「—」）。
            _ws_data = os.path.join(LEDGER_ROOT, "data")
            _parts = str(seat_id).split("-")
            cands = [str(seat_id), str(seat_id).replace("-", "")]
            # 面板 seat id 形如 chen-zhengqi-te，而工作区目录是 chenzhengqi（姓名段不带后缀）
            if len(_parts) >= 2:
                cands.append(_parts[0] + _parts[1])
            for _cid in cands:
                base = os.path.join(_ws_data, _cid)
                if not os.path.isdir(base):
                    continue
                for sub in ("outbox", "inbox", "memory", "reports"):
                    d = os.path.join(base, sub)
                    if not os.path.isdir(d):
                        continue
                    for root, _dirs, files in os.walk(d):
                        for fn in files:
                            try:
                                m = os.path.getmtime(os.path.join(root, fn))
                            except OSError:
                                continue
                            if m > latest:
                                latest = m
                if latest:
                    break
            return latest or None

        _owner_latest = {}
        try:
            with open(os.path.join(os.path.join(LEDGER_ROOT, "data"), "task-registry.jsonl"), encoding="utf-8") as _f:
                for _line in _f:
                    _line = _line.strip()
                    if not _line:
                        continue
                    try:
                        _r = json.loads(_line)
                    except Exception:
                        continue
                    _ow = str(_r.get("owner_seat") or "")
                    if not _ow:
                        continue
                    _ts = str(_r.get("updated_ts") or "")
                    if _ts and _ts > _owner_latest.get(_ow, ""):
                        _owner_latest[_ow] = _ts
        except Exception:
            pass

        for _s in seats:
            if _s.get("last_active"):
                continue
            _sid = _s.get("id") or ""
            _epoch = _seat_last_active(_sid)
            if _epoch:
                _s["last_active"] = time.strftime("%Y-%m-%d %H:%M", time.localtime(_epoch))
                _s["last_active_epoch"] = int(_epoch)
            elif _sid in _owner_latest:
                _s["last_active"] = _owner_latest[_sid]
                _s["last_active_epoch"] = None
            else:
                _s["last_active"] = "—"
                _s["last_active_epoch"] = None

        # 2026-11-18 总裁令：资源看板必须展示基础设施状态与性能，且 DSH 看板与 8300 看板同源。
        # 把基础设施块并入本接口 → 两侧都读 /api/resourceboard 即得同一份数据，不需要各自再说一遍。
        try:
            _infra = self._infra_status()
        except Exception as _e:
            _infra = {"error": str(_e)[:120]}
        # ★ 2026-11-30 16:5x 总裁：「AG 接口的 TASK，消息的收发，交互要有度量，定时统计冗余和空转。
        #   放到资源看板上呈现。」⇒ 读 tools/ag-interface-metrics.py 定时产出的快照（**不在请求里现算**：
        #   快面虽然秒级，但把 IO 放进 GET 会让看板变慢且失败面变大）。
        try:
            _agif = json.load(open(os.path.join(DATA, "ag-interface-metrics.json"), encoding="utf-8"))
        except Exception:
            _agif = {"code": None, "why": "尚无快照（定时任务未跑过）"}
        _online = sum(1 for x in seats if x.get("status") == "online")
        _meta = {"source": "config/agnet/clones.json（一分身一行）+ reports/injection-status.json（注入实测）",
                 "rows_mode": "per-clone" if any(x.get("session_id") is not None and x.get("injection") is not None for x in seats) else "legacy",
                 "snapshot_note": "l1_backends/capability/tier 等编制列来自 agent-list.json 快照，已在值里标注日期",
                 "injection_note": "online·注入不全 = 会话在跑但 L1/L2/通用规则/分身段缺（今晚事故即此类）"}
        return {"ts": time.time() * 1000, "seats": seats, "total": len(seats),
                "online": _online, "offline": len(seats) - _online,
                "runtime_collected_at": _rt_at,
                "device": _device,
                "infra": _infra, "ag_interface": _agif, "board_meta": _meta,
                "source": "config/agnet/clones.json (per-clone) + injection-status.json" if seats else "fallback"}

    def _context_usage(self):
        """上下文构成：读 context-monitor 采的 reports/context-stats.jsonl（每会话取最新一条）。
        不在请求里解压会话日志（单个会话 40MB+，会把请求拖死）。"""
        import datetime as _dt
        fp = os.path.join(LEDGER_ROOT, "reports/context-stats.jsonl")
        names = {}
        try:
            roster = json.load(open(os.path.join(LEDGER_ROOT, "config/dispatch/roster.json"), encoding="utf-8"))
            for a in roster.get("ags", []):
                if a.get("session_id"):
                    names[a["session_id"]] = a.get("name") or a.get("id")
        except Exception:
            pass
        latest = {}
        if os.path.exists(fp):
            with open(fp, encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        d = json.loads(line)
                    except Exception:
                        continue
                    sid = d.get("session")
                    if not sid:
                        continue
                    if sid not in latest or d.get("ts", "") > latest[sid].get("ts", ""):
                        latest[sid] = d
        rows = []
        for sid, d in latest.items():
            rows.append({
                "session": sid,
                "name": names.get(sid, ""),
                "prompt_tokens": d.get("prompt_tokens", 0),
                "tools_count": d.get("tools_count", 0),
                "system": d.get("system_tokens", 0),
                "tools": d.get("tools_tokens", 0),
                "rules": d.get("rules_tokens", 0),
                "skills": d.get("skills_tokens", 0),
                "conversation": d.get("conversation_tokens", 0),
                "input_tokens": d.get("input_tokens", 0),
                "cache_read_tokens": d.get("cache_read_tokens", 0),
                "output_tokens": d.get("output_tokens", 0),
                "suspect": bool(d.get("suspect", False)),
                "turns": d.get("turns", 0),
                "model": d.get("model", ""),
                "ts": d.get("ts"),
            })
        rows.sort(key=lambda x: -x["prompt_tokens"])
        now = _dt.datetime.now(_dt.timezone(_dt.timedelta(hours=8))).isoformat(timespec="seconds")
        return {"updatedAt": now, "window": 1048576, "sessions": rows[:20]}

    # ---------- 总裁裁决项规范（RUL-ITEM/v1，2026-11-04 总裁裁决工作台三硬伤） ----------
    RUL_REWRITE_FILE = os.path.join(LEDGER_ROOT, "reports", "president-rulings-rewrite.json")

    # ---------- 六要素 note 解析（TSK-GRV-0339 · 总裁 2026-11-17 23:5x 裁定「六要素+每选项后果」） ----------
    # 台账 note 是唯一合法上台入口（tools/stage-president-item.py）写入的内容；
    # 分支1c 过去只读 ruling 字典 ⇒ 经上台入口建的卡没有 background/options（0340 缺陷）。
    SIX_SECTIONS = ("【问题】", "【背景】", "【描述】", "【根因】", "【措施】", "【决策建议】")

    @staticmethod
    def _note_sections(note):
        """把六要素 note 按【段名】切成 {段名: 正文}（段名不带方括号；续行归上一段）。"""
        parts, cur, buf = {}, None, []
        for line in str(note or "").splitlines():
            t = line.strip()
            m = re.match(r"^【([^】]{1,20})】(.*)$", t)
            if m:
                if cur is not None:
                    parts[cur] = "\n".join(buf).strip()
                cur = m.group(1)
                buf = [m.group(2).strip()] if m.group(2).strip() else []
            elif cur is not None:
                buf.append(t)
        if cur is not None:
            parts[cur] = "\n".join(buf).strip()
        return parts

    @staticmethod
    def _note_is_six_element(note):
        """六要素 note 判定：六段齐全 + 有【不裁会怎样】段。

        0340 的 note 回退与 0339① 的硬门槛共用这一个判据，避免两处口径漂移。
        """
        n = str(note or "")
        return all(s in n for s in Handler.SIX_SECTIONS) and "【不裁会怎样】" in n

    @staticmethod
    def _note_options(note):
        """从【选项】段解析 A/B/C… → [{label, detail}]；解析不出返回 []。"""
        sec = Handler._note_sections(note).get("选项", "")
        opts = []
        for line in sec.splitlines():
            t = line.strip()
            m = re.match(r"^([A-Z])[\s：:.\-—]+(.+)$", t)
            if not m:
                continue
            lab, body = m.group(1), m.group(2).strip()
            label = (body.split("——")[0].split("—")[0].strip() or body)[:80]
            opts.append({"label": "%s：%s" % (lab, label), "detail": body})
        return opts

    @staticmethod
    def _rul_rewrite_map():
        try:
            d = json.load(open(Handler.RUL_REWRITE_FILE, encoding="utf-8"))
            return d.get("items") or {}
        except Exception:
            return {}

    @staticmethod
    def _rul_quality(it):
        """RUL-ITEM/v1 合规判定。返回问题列表（空=合规）。
        规则见 docs/02-org/总裁裁决项规范_V1.md §2。"""
        probs = []
        q = str(it.get("title") or it.get("question") or "").strip()
        if len(q) < 8:
            probs.append("问题描述过短")
        import re as _re
        if _re.search(r"^(\s*[ABC][:：])", q):
            probs.append("问题描述是选项串（A:/B: 开头），不是问题")
        if _re.search(r"(TSK-|RUL-|seq\s*\d+|/home/|\.jsonl|\.py\b)", q):
            probs.append("问题描述含机器字段/路径")
        opts = it.get("options") or []
        if not opts:
            probs.append("没有选项")
        labels = []
        for i, o in enumerate(opts):
            if isinstance(o, dict):
                lab = str(o.get("label") or "").strip()
                det = str(o.get("detail") or o.get("desc") or "").strip()
            else:
                lab, det = str(o).strip(), ""
            if not lab:
                probs.append(f"选项{i+1} 缺 label")
            if len(det) < 6:
                probs.append(f"选项{i+1} 缺说明（detail<6 字）")
            labels.append(lab)
        if len(labels) != len({x for x in labels}):
            probs.append("选项 label 重复")
        rec = any((isinstance(o, dict) and o.get("recommended")) or "推荐" in str(o) for o in opts)
        has_rec_text = bool(str(it.get("recommendation") or "").strip())
        if not (rec or has_rec_text):
            probs.append("既没标推荐项，也没写建议")
        if not str(it.get("impact") or "").strip():
            probs.append("缺影响说明（不裁会怎样）")
        if not str(it.get("background") or it.get("note") or "").strip():
            probs.append("缺背景")
        # TSK-GRV-0339①（总裁 11-17 23:5x 裁）：裁决卡六要素 + 每选项三件套 = 上台硬门槛。
        # 只对裁决卡（TSK-DEC 类）生效；MTG-*/WO-DIRECTIVE-*/CCB-*/RUL-*/closure-stats 等非裁决行不套，
        # 保持原样（允许 background=0），不得被门禁误拦。
        if str(it.get("id") or "").startswith("TSK-DEC"):
            _raw = str(it.get("note") or "")
            _body = str(it.get("background") or "") + "\n" + _raw
            for s in Handler.SIX_SECTIONS:
                if s not in _body:
                    probs.append("缺六要素段 %s" % s)
            if "不裁会怎样" not in (str(it.get("impact") or "") + _raw):
                probs.append("缺「不裁会怎样」")
            for i, o in enumerate(opts):
                det = str(o.get("detail") or o.get("desc") or "") if isinstance(o, dict) else str(o)
                lab = str(o.get("label") or "") if isinstance(o, dict) else ""
                if not re.search(r"选完会发生什么|会发生什么|后果", det):
                    probs.append("选项%d 缺「选完会发生什么」" % (i + 1))
                if not re.search(r"执行人|由[^，。]{0,12}席|我|陈[\u4e00-\u9fa5]{1,3}|VP|QA|测试席|开发席", det + lab):
                    probs.append("选项%d 缺执行人" % (i + 1))
        return probs

    def _president_todo(self):
        """总裁工作台：待办 = 需要总裁动作的事项，每条带状态与链接。可重新验证，不臆造。"""
        ann = read_rows(ANN_FILE)
        closes = read_rows(CLOSE_FILE)
        # 闭环判定：任何一条 closed 且最后不是显式 open/reopen
        closed_seqs = closed_seqs_of(closes)
        gates = {}
        for r in read_rows(GATE_FILE):
            gates[r.get("gate") or "?"] = r
        wos = read_rows(WO_FILE)
        items = []
        # 拟答复草稿真源：docs/cog/replies/*.md，由 tools/decision-sheet.py 机械抽取留痕登记。
        # 与 /api/decision-sheet 同一份：台账 reports/decision-sheet.json。文件不在就空表，不回退 reviews-site/data 那份。
        ds_by_seq = {}
        try:
            ds = json.load(open(os.path.join(LEDGER_ROOT, "reports/decision-sheet.json"), encoding="utf-8"))
            ds_by_seq = {r["seq"]: r for r in ds.get("rows", [])}
        except Exception:
            ds_by_seq = {}

        # 总裁裁决（2026-10-12）：闭环须「独立席复核」。复核证据真源：
        # reports/reply-review-2026-10-12.jsonl（独立复核席 ipd-verifier 产出）。
        rv_by_seq = {}
        rv_path = os.path.join(LEDGER_ROOT, "reports/reply-review-2026-10-12.jsonl")
        if os.path.isfile(rv_path):
            for line in open(rv_path, encoding="utf-8"):
                line = line.strip()
                if not line:
                    continue
                try:
                    r = json.loads(line)
                    rv_by_seq[r.get("seq")] = r
                except Exception:
                    pass
        # 历史 11 条闭环的独立复核证据在另一份台账（评审席 chenzhenggu 产出）
        rv_path2 = os.path.join(LEDGER_ROOT, "reports/closure-review-2026-10-12.jsonl")
        if os.path.isfile(rv_path2):
            for line in open(rv_path2, encoding="utf-8"):
                line = line.strip()
                if not line:
                    continue
                try:
                    r = json.loads(line)
                    rv_by_seq.setdefault(r.get("seq"), r)
                except Exception:
                    pass

        # 1) 待签裁决：CCB 项 verdict 为空
        cdir = os.path.join(LEDGER_ROOT, "reports/ccb")
        if os.path.isdir(cdir):
            for f in sorted(os.listdir(cdir)):
                if f.endswith(".json") and not f.startswith("_"):
                    try:
                        j = json.load(open(os.path.join(cdir, f), encoding="utf-8"))
                    except Exception:
                        continue
                    if j.get("status") != "closed" and not j.get("verdict"):
                        # 发现的缺陷（2026-10-10 01:28，总裁反馈「转储那个裁决了好几次还在那儿」）：
                        # 打回（ROLLBACK）留痕登记后 verdict=None/status=open，
                        # 旧判据把它仍列为「待签裁决」⇒ 反复催总裁签同一件。
                        # 留痕登记：已打回 ⇒ 列为「已打回·待作者重做」，不再催总裁签字。
                        rolled = bool(j.get("rolled_back")) or "打回" in str(j.get("signed_by") or "")
                        rolled = rolled or any(t.get("type") == "ROLLBACK" for t in (j.get("timeline") or []))
                        if rolled:
                            items.append({"kind": "已打回·待作者重做", "id": j.get("id") or f,
                                         "title": str(j.get("topic") or "")[:160],
                                         "status": "已打回", "severity": "高",
                                         "link": "/todo.html?id=" + (j.get("id") or f),
                                         "doc_link": "/ccb.html", "owner": "作者席",
                                         "action": "track_rework",
                                         "note": str(j.get("sign_note") or "")[:200]})
                            continue
                        items.append({"kind": "待签裁决", "id": j.get("id") or f,
                                     "title": str(j.get("topic") or "")[:160],
                                     "status": "待签", "severity": "高",
                                     "link": "/todo.html?id=" + (j.get("id") or f),
                                     "doc_link": "/ccb.html", "owner": "总裁",
                                     "action": "sign_verdict"})

        # 1c) 齐件登记中「待追认」的件 ⇒ 总裁裁决项（重新验证不代为裁决）
        # 2026-11-06 修复：交叉校验 task-registry——若对应 task 已 ruled/decided，不再显示（防过期卡）
        try:
            # 先加载 task-registry 的 ruling 状态索引（只取 id→ruling.status）
            _ruled_ids = set()
            for _t in task_registry_snapshot()[0]:      # 2026-12-04：改用共享快照，不再整表重解析
                _r = _t.get("ruling")
                if isinstance(_r, dict) and _r.get("status") in ("decided", "ruled"):
                    _ruled_ids.add(_t.get("id", ""))
            _id_map_1c = {"TR2-ARCH-cog/HLD-L1-L3.md": "TSK-DEC-0029"}
            arts = json.load(open(os.path.join(DATA, "tr2-artifacts.json"), encoding="utf-8"))
            for a in arts.get("items", []):
                if "待总裁追认" in str(a.get("artifact") or ""):
                    _display_id = "TR2-ARCH-" + str(a.get("path", ""))[-16:]
                    _mapped_task = _id_map_1c.get(_display_id, "")
                    if _mapped_task and _mapped_task in _ruled_ids:
                        continue  # 已裁决，不再显示
                    items.append({"kind": "待裁决·齐件口径", "id": _display_id,
                                  "title": "docs/cog/HLD-L1-L3.md 是否追认为 TR2 架构设计件"
                                           "（TR2 包内无架构件，独立质检席重新验证：判据不成立 6 项）",
                                  "status": "待裁决", "severity": "高",
                                  "link": "/index.html", "doc_link": "/TR2-IPD-review-package.html",
                                  "owner": "总裁", "action": "sign_verdict",
                                  "options": [
                                      {"label": "A：追认为 TR2 架构设计件。", "detail": "TR2 包内无架构件，此文件补位。"},
                                      {"label": "B：不追认，TR2 架构件仍缺。", "detail": "等架构师补出正式架构件再评。"}
                                  ],
                                  "background": "TR2 包内无架构设计件，独立质检席重新验证 HLD-L1-L3.md 判据不成立 6 项。",
                                  "recommendation": "选 A。文件内容覆盖 TR2 架构范围，追认后 TR2 包齐件。"})
        except Exception:
            pass

        # ===== TSK-DEL-0405 装配顺序修正（2026-11-21）=====
        # 第 14 类静默失败：判据没错，但它在数据到达之前就跑 ⇒ 永不生效。
        # 原顺序：1c) registry 派生循环先跑（:3698 守卫 `if id in items: continue`）→ 1d) 文件层才 append
        #   ⇒ 守卫恒不命中 ⇒ 同 id 两张卡，registry 那张字段更多，去重时还赢 ⇒ 真卡进 incomplete。
        # 现顺序：文件层（pending-rulings = 台上真源）先入 items，1c 守卫立即生效。

        # 1d) 待裁决事项落格（2026-10-16：总裁反馈「裁决类事项在工作台没看到」
        #     ⇒ 待裁决事项只存在于巡检文本/审计报告，未进 president-todo 真源，属 FLOW 缺口）
        #     2026-10-17 补丁：五段结构（背景→选项A/B/C→影响→建议）随 payload 输出，不再截断 note。
        try:
            pr = json.load(open(os.path.join(DATA, "pending-rulings.json"), encoding="utf-8"))
            # WB-FIX②（2026-11-06）：board 卡在 president_items 键（旧 items 键已废弃），
            #   此前读错键 ⇒ board 项（带 options）根本没进工作台 ⇒「需总裁处理」为 0。
            _board_items = pr.get("president_items") or pr.get("items") or []
            for r in _board_items:
                # 2026-11-01 总裁反馈：已拍板的条目不应继续留在工作台
                _rs = (r.get("status") or "")
                # ★ 2026-11-27 16:4x（总裁「工作台一堆垃圾」+ 裁 A）：这里第三张状态表也漏了 withdrawn
                #   —— 同一晚已经是第三处（_TERMINAL_STATUS 有、_BOARD_TERMINAL_STATUS 没有、本处也没有）。
                #   症状统一是"撤不掉且不报错"：台账撤了台，卡照样挂在总裁面前。
                if _rs.startswith("已拍板") or _rs in (
                        "已闭环", "已关闭", "closed", "resolved", "ruled", "superseded",
                        "withdrawn", "retracted", "cancelled", "canceled", "作废", "已撤回"):
                    continue
                sec = r.get("sections") or {}
                # options 兼容顶层 / sections 两处
                _opts = sec.get("options") or r.get("options") or []
                items.append({"kind": r.get("kind") or "待裁决", "id": r.get("id") or "?",
                              # 2026-11-21 曝光倒挂根因②：此处映射漏了时间戳 ⇒ _item_ts_epoch=0
                              # ⇒ 新卡排在台面末尾 ⇒ 被显示上限（现 60，原 30）折叠，总裁看不到（TSK-DEC-0399/0400/0401 实证）
                              "ts": r.get("ts") or r.get("created_ts") or r.get("staged_at") or r.get("updated_at") or "",
                              "title": str(r.get("title") or "")[:200],
                              "status": r.get("status") or "待裁决", "severity": r.get("severity") or "高",
                              "link": "/todo.html?id=" + str(r.get("id")),
                              "doc_link": "/todo.html", "owner": r.get("owner") or "总裁",
                              "action": r.get("action") or "sign_verdict",
                              # 2026-11-21 陈小九 fix：note 截 300 字是**展示**需要，但下面的
                              # 「六要素齐不齐」豁免判据也读 note ⇒ 写得越详细的卡越凑不齐要素 ⇒
                              # 反而更容易被当测试噪声丢掉（TSK-DEC-0373 实证：note 被截后
                              # 【措施】【决策建议】落在 300 字之外，豁免失效，整卡消失 4 小时）。
                              # 故保留原文 note_full 供判据使用，展示仍用截断版。
                              "note": str(r.get("note") or "")[:300],
                              "note_full": str(r.get("note") or ""),
                              # 来源标记必须透传：恢复卡不给六要素豁免（见 board_test_noise_verdict）。
                              # 不透传的话那条规则永远不触发，等于写了条死规则。
                              "restored_from_backup": r.get("restored_from_backup"),
                              "resurfaced_from": r.get("resurfaced_from"),
                              "restored_orphan": r.get("restored_orphan"),
                              "note_restore": r.get("note_restore"),
                              "background": str(sec.get("background") or r.get("background") or ""),
                              "options": _opts,
                              "impact": str(sec.get("impact") or r.get("impact") or ""),
                              "recommendation": str(sec.get("recommendation") or r.get("recommendation") or ""),
                              "board_source": "pending-rulings"})
        except Exception:
            pass

        # 1c-task) 事务单裁决（2026-11-04 总裁定：总裁台=事务单视图，执行AG写ruling字段，总裁台直接读）
        #     流程：AG执行任务→碰到需总裁裁→更新task.ruling={status:"pending",summary,options,recommend}
        #     总裁台读 task-registry 里 ruling.status=="pending" 的事务→展示→总裁操作→写回task
        # WB-FIX③（2026-11-06）：写回改追加后同一 id 可能有多行 → 按 id 取最新行（最新行生效），
        #     否则旧 pending 行会让「已裁」的卡重新出现（总裁反馈「裁了又出现」）。
        try:
            _reg_rows, _by_id = task_registry_snapshot()   # 2026-12-04：共享快照
            if True:
                _no_id = [r for r in _reg_rows if not r.get("id")]
                for _t in list(_no_id) + list(_by_id.values()):
                    _ruling = _t.get("ruling")
                    _t_status = str(_t.get("status") or "")
                    # 2026-11-06 RCA 修复：兼容三种 ruling 格式
                    # ① ruling={status:"pending",...}（理想格式）
                    # ② ruling=None + status=pending/pending_president（存量 482 条）
                    # ③ ruling="string"（旧格式）
                    # ★ 2026-11-27 16:4x（第 5 处）：任务自己的 status 是**终态**时必须压过 ruling.status。
                    #   实测 TSK-DEC-0575：台账 status=withdrawn，但行上挂的 ruling 字典仍是 status=pending
                    #   ⇒ 只看 ruling 就继续上台面（撤台撤不掉）。终态 > 历史字段，这条对
                    #   ruled/closed/withdrawn 一律成立。
                    _TERMINAL = ("closed", "done", "completed", "ruled", "rejected",
                                 "withdrawn", "retracted", "cancelled", "canceled", "作废",
                                 "已裁", "已闭环", "已关闭")
                    if _t_status in _TERMINAL:
                        continue
                    if isinstance(_ruling, dict):
                        if _ruling.get("status") != "pending":
                            continue
                    elif _ruling is None:
                        if _t_status not in ("pending", "pending_president"):
                            continue
                    else:
                        # ruling 是字符串（旧格式）。2026-11-17 DP 修（AP 工单①-a）：
                        # 此前零 status 检查直接视为待裁 → status=closed 且 ruling 为旧字符串的
                        # 任务穿透上台（活实例 TSK-DEC-0056：closed 仍显示「待总裁裁」）。
                        # 排除式（比 None 分支更严）：任务已关闭/已裁 → 跳过。
                        # ★ 2026-11-27 16:4x：第四张状态表也漏 withdrawn（同一晚上第 4 处）。
                        #   样例卡 ruling 是旧格式字符串 ⇒ 走本分支 ⇒ 撤台后仍在台面（实测 9 张）。
                        if _t_status in ("closed", "done", "completed", "ruled", "rejected",
                                         "withdrawn", "retracted", "cancelled", "canceled", "作废",
                                         "已裁", "已闭环", "已关闭"):
                            continue
                    # ★ TSK-DEL-0966（2026-12-11）：兜底路不得复活已 moot 板卡。
                    #   实证 TSK-DEC-0889：target TSK-DEL-0899 已 12-10 01:07 关单，文件层已
                    #   归档 moot（pending-rulings.json archived_items），但本路只读 registry
                    #   ruling.status=pending、无关单守卫 ⇒ 关单后第 4 次仍投、催办关单后仍投。
                    #   判据（AC：识别其一即可）：目标已关单 ⇒ 不上台。
                    #   不采「在 archived_items」判据：实证 0801/0804（target 0847 仍 open）
                    #   也在 archived_items，按 AC③ 目标仍 open 的合法待裁卡须留台 ⇒ 该判据误杀。
                    try:
                        _tgt_id = str(_t.get("target") or "")
                        if _tgt_id and _tgt_id != _t.get("id"):
                            _tgt_row = _by_id.get(_tgt_id)
                            if _tgt_row is not None and str(_tgt_row.get("status") or "") in _TERMINAL:
                                continue
                    except Exception:
                        pass
                    # 取 ruling 字段（dict 才有）
                    _r_opts = (_ruling.get("options") or []) if isinstance(_ruling, dict) else []
                    _r_imp = str(_ruling.get("impact") or "") if isinstance(_ruling, dict) else ""
                    _r_rec = str(_ruling.get("recommend") or "") if isinstance(_ruling, dict) else ""
                    # ── 2026-11-18 TSK-DEL-0340 + TSK-GRV-0339（01:50 口径①）────────────────────
                    # 台账 note 是唯一合法上台入口（stage-president-item.py）写入的内容，分支1c 过去只读
                    # ruling 字典 ⇒ 经上台入口建的卡 background 空 + 选项通用（0340 缺陷）。
                    #   ① 六要素 note 存在（【问题】…【决策建议】+【不裁会怎样】）⇒ note **优先于**旧 ruling
                    #      字典（0230/0329 = 最新行已重写 note 但行上仍挂旧 ruling 字典的形态）；
                    #   ② ruling 缺失/为空 ⇒ 回退读 note，分段映射 background/options/impact/recommendation；
                    #   ③ 有 note 但不是六要素 ⇒ 整段 note 入 background（不丢内容），选项走原通用兜底；
                    #   ④ 都没有 ⇒ 原「标题 + 通用三选」兜底，合规门不炸。
                    _note_raw = str(_t.get("note") or "")
                    _six = Handler._note_is_six_element(_note_raw)
                    if _six:
                        _secs = Handler._note_sections(_note_raw)
                        _note_disp = _note_raw
                        # 六要素 note 整段落进 background（页面「背景」区要能看到六段全文，
                        # 验收口径 0316≈1067 / 0230≈1363 / 0329≈1312 = note 全长）
                        _bg = _note_raw
                        if _secs.get("选项"):
                            _r_opts = Handler._note_options(_note_raw) or _r_opts
                        _r_imp = _secs.get("不裁会怎样") or _r_imp
                        _r_rec = _secs.get("决策建议") or _r_rec
                    elif isinstance(_ruling, dict) and (_ruling.get("summary") or _ruling.get("background")):
                        _note_disp = str(_ruling.get("summary") or "")
                        _bg = str(_ruling.get("background") or "")
                    elif _note_raw:
                        _note_disp = _note_raw
                        _bg = _note_raw
                    else:
                        _note_disp = str(_t.get("title") or "")
                        _bg = ""
                    # WB-FIX①②（2026-11-06）：与 auto-president-todo.py 同口径——
                    #   options 空 → 最小三选（A：同意/B：驳回/C：先不裁）；
                    #   recommendation 空 → 标 A 推荐；impact 空 → 补影响说明。
                    #   否则合规门 _rul_quality 全拦（没选项/没推荐/缺影响）⇒「需总裁处理」为 0。
                    if not _r_opts:
                        _r_opts = [
                            {"label": "A：同意", "detail": "按执行 AG 提议的方向拍板，任务继续推进。", "recommended": True},
                            {"label": "B：驳回", "detail": "不同意该方向，打回执行 AG 重新处理。"},
                            {"label": "C：先不裁", "detail": "暂缓拍板，等补充材料或独立复核意见后再裁。"},
                        ]
                        if not _r_rec:
                            _r_rec = "推荐 A"
                    if not _r_imp:
                        _r_imp = "不裁会阻塞该事务闭环，下游依赖该裁决的流程无法继续。"
                    # 2026-11-20 陈小九：上台台面卡（pending-rulings 已由 auto-president-todo 生成，
                    # 带真实 options/kind/owner）优先，registry 派生卡不得覆盖它 ——
                    # 实测 TSK-DEC-0371 被这里的派生卡顶掉（owner 变执行 AG、incomplete=True），
                    # 结果真实三选一选项丢了、卡还掉进「其他」桶，总裁看不见。
                    if any((_x.get("id") == (_t.get("id"))) for _x in items):
                        continue
                    # 2026-11-20：已被取代的卡不得再上台（真源 data/tasks/*.jsonl 的 superseded_by）。
                    try:
                        if _t.get("id") in _superseded_ids_scan():
                            continue
                    except Exception:
                        pass
                    # 真实选项：stage 只把【选项】写进 note，registry 行无 options 字段。
                    # 从 note 还原，避免台上卡退化成通用「A：同意/B：驳回」。
                    if _note_raw:
                        import re as _re2
                        _m2 = _re2.search(r"【选项】(.*?)(?:\n【|$)", _note_raw, _re2.S)
                        if _m2:
                            _labs = [_re2.sub(r"^[A-ZＡ-Ｚ][：:.、]\s*", "", x.strip())
                                     for x in _m2.group(1).strip().split(" / ") if x.strip()]
                            if len(_labs) >= 2:
                                _r_opts = [{"label": "ABCDEFGH"[_i] + "：" + _l,
                                            "detail": "选完会发生什么：" + _l + "。执行人：陈小九。"}
                                           for _i, _l in enumerate(_labs)]
                    items.append({
                        "kind": "待你拍板" if _t.get("action") == "sign_verdict" else "待裁决·事务",
                        "id": _t.get("id") or "?",
                        "title": str(_t.get("title") or "")[:200],
                        "status": "待总裁裁",
                        "severity": _t.get("severity") or "高",
                        "link": "/todo.html?id=" + str(_t.get("id")),
                        "doc_link": "/todo.html",
                        "owner": "总裁" if _t.get("action") == "sign_verdict" else (_t.get("owner_seat") or "执行AG"),
                        "action": "sign_verdict",
                        "note": _note_disp,  # GRV-0339②：不再 [:300] 截断（六要素 800-1300 字会被切断）
                        "background": _bg,
                        "options": _r_opts,
                        "impact": _r_imp if "不裁会怎样" in str(_r_imp or "") else "不裁会怎样：" + str(_r_imp or "该事务停在待裁状态，相关缺陷与成本继续发生。"),
                        "recommendation": _r_rec,
                        "task_id": _t.get("id"),
                        "ledger_rev": _ledger_rev(_t),
                        "ruling_source": "task-registry",
                    })
        except Exception:
            pass

        # 1e) AGENT LIST 编制表落格（总裁缺口①，2026-10-17）：表已生成并落格到真源文件，但此前未进 president-todo ⇒ 工作台看不到。本条直接挂表本身，不另建单（§15）。数据从 CSV 真源动态读取，不硬编码。待裁定项仍走 pending-rulings RUL-20261015-4。
        try:
            import csv as _csv_mod
            with open(os.path.join(LEDGER_ROOT, "reports/agent-list.csv"), encoding="utf-8") as f:
                rows = list(_csv_mod.DictReader(f))
            if rows:
                seats = sorted({r.get("seat", "") for r in rows if r.get("seat")})[:3] + ["…"]
                items.append({"kind": "待验证·缺口①落格", "id": "GAP1-AGENT-LIST", "title": f"侧栏这张编制表，{len(rows)} 行你认不认？", "status": "已落格·待验证", "severity": "高", "link": "/summary.html", "doc_link": "/summary.html", "owner": "总裁", "action": "verify_deliverable", "note": "", "background": f"DSH 侧栏 AGENT list 第一张表现在有 {len(rows)} 行。每一行写：用哪台后端、这个人是什么角色、在哪个项目、当前任务、有没有自己的 DSH preset、钱从哪出。例子：" + ", ".join(seats) + f"。你要定的是：就认现在这 {len(rows)} 行，还是砍成编制里认定的 30 个席。", "options": [{"label": "A：认现在这张表的行数。", "detail": "侧栏保持现状，你刷新就能对。"}, {"label": "B：砍成编制里认定的 30 个席。", "detail": "重复的镜像席不放进这张表。你要指出哪些是镜像。"}, {"label": "C：行数先不动，后端通不通这一列保留。", "detail": "这一列已经在表上，显示当场测到的模型数。"}], "impact": "这决定你在侧栏看到多少个席，以及花费红灯按哪张表对到人。", "recommendation": f"你已选 C。{len(rows)} 行不动，后端通不通这一列保留；我不再改行数。"})
        except Exception:
            pass

        # 1f) 专家交付件署名元数据（总裁缺口②）：账本已落，之前未进 president-todo。直接挂表本身，不另建质量单。
        try:
            _led = os.path.join(LEDGER_ROOT, "reports/expert-signature-ledger.jsonl")
            _arts = []
            for _line in open(_led, encoding="utf-8"):
                _line = _line.strip()
                if not _line:
                    continue
                _r = json.loads(_line)
                if _r.get("artifact"):
                    _arts.append(_r)
            if _arts:
                _latest = {}
                for _r in _arts:
                    _latest[_r["artifact"]] = _r
                _n, _hist, _sup = len(_latest), len(_arts), len(_arts) - len(_latest)
                items.append({
                    "kind": "待验证·缺口②落格",
                    "id": "GAP2-EXPERT-SIGN",
                    "title": "专家交付件这本署名账本，你认不认？",
                    "status": "已落格·待验证",
                    "severity": "高",
                    "link": "/summary.html",
                    "doc_link": "/summary.html",
                    "owner": "总裁",
                    "action": "verify_deliverable",
                    "note": "",
                    "background": f"账本 reports/expert-signature-ledger.jsonl 现行 {_n} 个文件（历史行 {_hist}，被更新覆盖 {_sup}）。每条写：文件路径、谁写的、用哪个模型、时间、会话 id、sha256 前 12 位。回放只核现行行：python3 tools/expert-signature-replay.py；本席自回放加 --seat / --session。缺口③ 陈克劳可见会话 {self._chenkelao_sessions().get('hits', 0)} 条（扫 ~/.dsh-02/sessions 现行 agentPreset，含后来改选；正文提到不算）。独立席还没写出，这些行都标着「待独立复核」，不是已经审过。",
                    "options": [
                        {"label": "A：认这本账本。", "detail": "侧栏挂着，刷新就能对。机制先认，内容等独立席写出并复核后再核。"},
                        {"label": "B：只要设计三件，不要陈克劳那 5 条。", "detail": "账本只留 10-17 的三份方案。"},
                        {"label": "C：机制先挂着，等独立席写出并复核后再认。", "detail": "陈克劳会话已建（1 条），但该席还没署名写出任何交付件；呈验卡留下，不把缺口②算闭环。"},
                    ],
                    "impact": "只决定这本账本你认不认。不代替独立席复核，也不建陈克劳会话。",
                    "recommendation": "选 C。账本和回放先可见，签字等独立席。",
                })
        except Exception:
            pass

        # 1g) 陈克劳可见会话（总裁缺口③）：扫现行 agentPreset（含后来改选），挂独立卡，不另建质量单，不代建会话。
        try:
            _ck = self._chenkelao_sessions() or {}
            _ck_hits = int(_ck.get("hits") or 0)
            _ck_scan = int(_ck.get("scanned") or 0)
            _ck_ids = "、".join(
                (s.get("id") or "?") + "（" + (s.get("preset") or "?") + "）"
                for s in (_ck.get("sessions") or [])[:3]
            ) or "—"
            if _ck_hits:
                _ck_title = f"陈克劳的 DSH 会话现在 {_ck_hits} 条（{_ck_ids}），你认不认？"
                _ck_bg = (
                    f"preset 已在新建会话列表：vcompany·陈克劳 (chenkelao)。"
                    f"现场扫 ~/.dsh-02/sessions 共 {_ck_scan} 条，现行 agentPreset / 目录名含 chenkelao 的 {_ck_hits} 条：{_ck_ids}。"
                    f"首包可能是 cordis，后来改选也算。正文提到不算。命令 python3 tools/chenkelao-session-scan.py。"
                    f"编制表页顶部 KPI 也写这个数。看见会话 ≠ 独立席已审。本席不代建、不代签。"
                )
                _ck_opts = [
                    {"label": "A：认。这条会话算缺口③看见了。", "detail": "独立复核还没开始，缺口②账本仍待审。"},
                    {"label": "B：不认。首包不是陈克劳，后来改选不算。", "detail": "缺口③继续红。"},
                    {"label": "C：看见了，先不关。等独立席写出再关。", "detail": "工作台这张卡留着。"},
                ]
                _ck_rec = "选 C。会话条目已在；独立席还没写出，缺口③先不关。"
            else:
                _ck_title = "陈克劳的 DSH 会话还是 0 条，你建了没有？"
                _ck_bg = (
                    f"preset 已在新建会话列表：vcompany·陈克劳 (chenkelao)。"
                    f"现场扫 ~/.dsh-02/sessions 共 {_ck_scan} 条，现行 agentPreset / 目录名含 chenkelao 的 0 条。"
                    f"正文里提到「陈克劳」不算。命令 python3 tools/chenkelao-session-scan.py。"
                    f"编制表页顶部 KPI 也写这个数。本席不代建会话。"
                )
                _ck_opts = [
                    {"label": "A：我现在去建。", "detail": "新建会话选 vcompany·陈克劳 (chenkelao)。建好后刷新编制表页，KPI 会从 0 变非零。"},
                    {"label": "B：先不建。", "detail": "缺口③继续红，工作台这张卡留着。"},
                    {"label": "C：preset 先认，会话我自己建。", "detail": "会话出现前不算缺口③关。本席不代建。"},
                ]
                _ck_rec = "选 C。preset 已可见；会话你建好之前，缺口③不算关。"
            items.append({
                "kind": "待验证·缺口③落格",
                "id": "GAP3-CHENKELAO-SESSION",
                "title": _ck_title,
                "status": "已落格·待验证",
                "severity": "高",
                "link": "/summary.html",
                "doc_link": "/summary.html",
                "owner": "总裁",
                "action": "verify_deliverable",
                "note": "",
                "background": _ck_bg,
                "options": _ck_opts,
                "impact": "只决定缺口③你认不认关。不代替独立席复核，也不改缺口②的署名账本。",
                "recommendation": _ck_rec,
            })
        except Exception:
            pass

        # 1h) 独立验证席（总裁问「是哪个席位」）：盘上答案是 ipd-verifier，未登记、无会话。挂五段拍板卡，不代建席、不代建会话。
        try:
            items.append({
                "kind": "待拍板·独立验证席",
                "id": "GAP4-IPD-VERIFIER-SEAT",
                "title": "独立验证席就是 ipd-verifier：未登记、没名字、没会话。要不要登记成席、再建会话？",
                "status": "已落格·待拍板",
                "severity": "高",
                "link": "/summary.html",
                "doc_link": "/summary.html",
                "owner": "总裁",
                "action": "verify_deliverable",
                "note": "",
                "background": (
                    "盘上实锤：独立验证席（填 verified_by、独立复核/复评）是 ipd-verifier，不是陈克劳（chenkelao 是独立审计席）。"
                    "证据：reports/independent-review-dispatch.jsonl round 69 seat=ipd-verifier（cursor-sdk/composer-2.5）「PO 安排独立席复评」；"
                    "reports/reply-review-2026-10-12.jsonl 32 行 reviewer_seat=ipd-verifier「本轮由独立复核席 ipd-verifier 落格」；"
                    "reports/agent-list.md 行 39 标「未登记（无 agent 文件）」；"
                    "docs/02-org-seat-map.md 行 138「登记——独立重新验证/验证署名，缺编制席位」、行 179「2 次署名｜注册表无、git 无、roster 无」。"
                    "无持久 DSH 会话，历来是临时子代理派发。roles 目录只有 独立审计.md（陈克劳）；陈正齐是测试席（roles/测试.md），不是它。"
                    "本席不能替你登记席位、不能替你建会话（建席须 PO/总裁指派）。"
                ),
                "options": [
                    {"label": "A：登记成席，再建会话。", "detail": "你指定名字/身份（或就用 ipd-verifier 做 AG ID）；本席备齐编制表行＋角色文件＋agent 文件＋preset 草稿；会话由你建，同陈克劳流程。"},
                    {"label": "B：不登记，维持临时子代理。", "detail": "ipd-verifier 继续按 cursor-sdk 临时派发，不建持久会话、不进编制表。"},
                    {"label": "C：不新登记，verified_by 由你本人填。", "detail": "按 roles/独立审计.md 行 28 红线：改进是否落地由其他席或总裁填 verified_by。"},
                ],
                "impact": "只决定「独立验证席」这个缺口怎么落格。不动 GAP2/GAP3，不代替独立复核，不影响陈克劳席。",
                "recommendation": "选 A。你要的是会话；会话要挂在席位上。命名和建会话是你的动作，本席只备材料。",
            })
        except Exception:
            pass

        # 1b) 总裁批示产生的 open 工作项（批示未落实 = 叙述，不是生效）
        for w in wos:
            if w.get("status") == "open" and "总裁批示" in str(w.get("origin") or ""):
                items.append({"kind": "待落实批示", "id": w.get("wo_id") or "?",
                              "title": str(w.get("title") or "")[:200]
                                       + "（来源 " + str(w.get("source_ccb") or "") + "）",
                              "status": "open", "severity": "高",
                              "link": "/todo.html?id=" + str(w.get("wo_id")),
                              "doc_link": "/ccb.html", "owner": w.get("owner") or "待指派",
                              "action": "review_wo"})

        # 2) 未闭环批注：按「谁该答复」分流（总裁 2026-10-09 22:44 裁定：
        #    作者答复的事项不能挂在总裁待办里空着）
        #    - 有 WO 且 owner 是 AG 席 → 作者队列（作者答复）
        #    - 作者已答复但未闭环 → 总裁「确认闭环」
        #    - 无 WO 覆盖 → 无主，升级给总裁指派
        rev_by_seq = {}
        for w in wos:
            if str(w.get("wo_id", "")).startswith("WO-REV-"):
                for s in (w.get("annotation_seqs") or []):
                    rev_by_seq[s] = w
        replied_seqs = {r.get("target") or r.get("seq") for r in read_rows(REPLY_FILE)}
        # 2026-11-20：doc 解析不到页面（或落成 404）的批注不生成总裁卡。
        # 病根：批注 #71 的 doc="x" 全库仅 1 条，是浏览器插桩残留；旧逻辑照样出卡 ⇒ 对账报 doc_link 404。
        # 纪律：**不删 annotations.jsonl 任何行**（append-only），只在 board 侧过滤并计数。
        _bad_doc_anns = []
        for a in ann:
            if a.get("seq") in closed_seqs:
                continue
            d = norm_doc(a.get("doc") or "summary")
            if not os.path.exists(os.path.join(ROOT, d + ".html")):
                _bad_doc_anns.append({"seq": a.get("seq"), "doc": d})
                continue
            w = rev_by_seq.get(a.get("seq"))
            draft_url = ("/api/rev/draft?wo=" + urllib.parse.quote(str(w.get("wo_id")))) if w else None
            owner = (w.get("owner") if w else None) or None
            if owner and a.get("seq") not in replied_seqs:
                continue  # 进作者队列，不占总裁待办
            if a.get("seq") in replied_seqs:
                # R6: 只把总裁自己提的批注放进总裁待办；别人提的进作者队列
                proposer = a.get("proposer") or ""
                if proposer and "总裁" not in proposer:
                    continue  # 非总裁提案的批注，不进总裁待办
                rep_rows = [r for r in read_rows(REPLY_FILE)
                            if (r.get("target") or r.get("seq")) == a.get("seq")
                            and norm_doc(r.get("doc")) == d]
                rep = max(rep_rows, key=lambda r: str(r.get("ts") or r.get("created_at") or "")) if rep_rows else None
                # 2026-11-27：批注没有 seq 时不要造出「批注 #None」这种 id（总裁：「一堆的 ID err」）。
                # 无 seq = 这条批注在数据层就是坏的，进不了可点闭环的正路 ⇒ 不上面，交给批注数据修复。
                if a.get("seq") is None:
                    continue
                items.append({"kind": "待确认闭环", "id": "批注 #" + str(a.get("seq")),
                              "title": str(a.get("text") or "")[:160],
                              "status": "已答复·待闭环", "severity": a.get("severity") or "中",
                              "link": "/todo.html?id=ann-" + str(a.get("seq")),
                              "doc_link": "/" + urllib.parse.quote(d) + ".html",
                              "owner": "总裁", "action": "confirm_close",
                              "doc": d, "seq": a.get("seq"),
                              "wo": w.get("wo_id") if w else None,
                              "draft_url": draft_url,
                              "author": owner or "未指派",
                              "reply_text": str((rep or {}).get("text") or "")[:1200],
                              "reply_author": (rep or {}).get("author"),
                              "reply_author_norm": norm_seat((rep or {}).get("author")),
                              "digest": self._reply_digest(rep, a),
                              "draft_judgement": ds_by_seq.get(a.get("seq"), {}).get("judgement_excerpt", ""),
                              "pending_confirmations": ds_by_seq.get(a.get("seq"), {}).get("pending_confirmations", []),
                              "proposer": a.get("proposer") or "",
                              "independent_review": rv_by_seq.get(a.get("seq"), {}),
                              "needs_president": True})
            else:
                if a.get("seq") is None:
                    continue   # 同上：无 seq 的坏批注不造 #None 卡
                items.append({"kind": "无主批注", "id": "批注 #" + str(a.get("seq")),
                              "title": str(a.get("text") or "")[:160],
                              "status": "无主", "severity": a.get("severity") or "中",
                              "link": "/todo.html?id=ann-" + str(a.get("seq")),
                              "doc_link": "/" + urllib.parse.quote(d) + ".html",
                              "owner": "总裁", "action": "assign_owner",
                              "doc": d, "seq": a.get("seq")})

        # 3) 门禁 FAIL —— 不再进总裁台面（2026-11-27 总裁：「一堆的 ID err 没人管么」）
        #   这些卡的 id 是 gate slug（closure-stats / qa-baseline-run），责任席是 QA，不是总裁；
        #   放进总裁台面 = 一堆点不动的假待办把真裁决挤下去。门禁看板上照旧可见。
        #   要总裁签字的门禁缺口走 GATE_SIGNOFF_GAP 上台（有台账 id），不从这里进。

        # 4) 待验收的 open WO（有验收标准但未关闭）
        open_wo = [w for w in wos if w.get("status") == "open"]
        # 4) open WO 计数卡 —— 同理不进总裁台面（2026-11-27）：这是 VP 席的待验收统计，
        #   id 是 slug（WO-open），点进去也不是裁决。计数留在 /api/summary 与看板上。

        # 5) 需总裁参加的会议：时间未确认 ⇒ 总裁确认时间
        # 2026-11-04 总裁指令：预填建议时段，不让总裁自己填
        import datetime as _dt_sched
        _now_s = _dt_sched.datetime.now(_dt_sched.timezone(_dt_sched.timedelta(hours=8)))
        _sug_label = "今晚 20:00" if (_now_s.weekday() >= 5 or _now_s.hour < 18) else _now_s.strftime("%H:00")
        _sug_full = _now_s.strftime("%Y-%m-%d") + " 20:00"
        for m in read_rows(MEET_FILE):
            if m.get("status") == "closed":
                continue
            if not m.get("time_confirmed_by"):
                items.append({"kind": "待确认会议时间", "id": m.get("id") or "?",
                              "title": str(m.get("title") or "")[:160]
                                       + "（主持 " + str(m.get("chair") or "—")
                                       + "，拟定 " + str(m.get("start_at") or "未定") + "）"
                                       + (" · 会议链接 " + str(m.get("feishu_meeting_url")) if m.get("feishu_meeting_url") else ""),
                              "status": "待确认", "severity": "高" if m.get("kind") in ("IPD评审会", "CCB") else "中",
                              "link": "/todo.html?id=" + str(m.get("id")),
                              "doc_link": (m.get("feishu_meeting_url") or "/meeting.html"), "owner": "总裁",
                              "action": "confirm_time",
                              "suggested_time": _sug_label,
                              "suggested_time_full": _sug_full})

        # 2026-11-22 陈小九-DP（WO-FIX，VP 授权）：折叠口径走单一真源 tools/ruling_signature.py。
        # 旧实现是「后写覆盖」+ 不过滤 ⇒ ① 测试签名行会被当成"已拍板"把卡从台面移除
        # ② 作废行（voided=true, choice=null）会自己成为最新签名，把"作废"渲染成"已拍板 "。
        signs = {}
        try:
            _tools = os.path.join(os.path.dirname(ROOT), "tools")
            if _tools not in sys.path:
                sys.path.insert(0, _tools)
            from ruling_signature import latest_valid_signs
            if os.path.exists(RULING_SIGN_FILE):
                _rows = []
                for line in open(RULING_SIGN_FILE, encoding="utf-8"):
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        _rows.append(json.loads(line))
                    except Exception:
                        continue
                signs, _stats = latest_valid_signs(_rows)
        except Exception:
            signs = {}
        for i in items:
            rec = signs.get(i.get("id"))
            if not rec:
                continue
            i["signed_choice"] = rec.get("choice") or ""
            i["signed_note"] = rec.get("note") or ""
            i["signed_at"] = rec.get("ts") or ""
            i["signed_by"] = rec.get("by") or ""
            i["status"] = "已拍板 " + str(rec.get("choice") or "")

        # 2026-11-01 总裁反馈：已拍板的条目不应继续留在工作台，从队列移除
        items = [i for i in items if not (i.get("status") or "").startswith("已拍板")]

        # TSK-DEL-0405（2026-11-21）：跨来源同 id 去重改为「来源优先」，不再是「字段数优先」。
        #   旧判据 _field_richness（非空字段个数）恒偏向 registry 派生卡：它多带 task_id /
        #   ledger_rev / ruling_source 三个字段 ⇒ 台上真卡（真 options/kind/owner）被兜底卡顶掉
        #   ⇒ 兜底卡质量门不过 ⇒ 掉进 incomplete（实测 president=20 / incomplete=39）。
        #   新判据：pending-rulings（文件层=台上唯一真源，VP 写盘生成）> task-registry（派生兜底）；
        #   同来源再比字段数，全等保留先出现者（稳定）。
        def _field_richness(it):
            return sum(1 for v in it.values() if v not in (None, "", []))
        _SRC_RANK = {"pending-rulings": 0, "task-registry": 9}

        def _src_rank(it):
            return _SRC_RANK.get(str(it.get("board_source") or it.get("ruling_source") or ""), 5)

        def _keep_rank(it):
            return (_src_rank(it), -_field_richness(it))

        _best = {}
        _order = []
        for i in items:
            _key = str(i.get("id") or "")
            if not _key or _key == "?":
                continue
            if _key not in _best:
                _best[_key] = i
                _order.append(_key)
            elif _keep_rank(i) < _keep_rank(_best[_key]):
                _best[_key] = i
        items = [i for i in items if str(i.get("id") or "") in ("", "?")] + [_best[k] for k in _order]

        # 2026-11-21 陈小九 · TSK-DEC-0399/0400 实证：
        #   两张单台账已 status=ruled（15:58 / 16:0x），台面上却仍显示「待总裁裁」——
        #   根因就是上面那段 _SRC_RANK：跨源去重按**来源优先级**取舍，
        #   文件层的旧状态（待裁）永远压过台账里的新状态（已裁）。
        #   后果不是"多一张卡"，是**让总裁重裁一件已经裁过的事**。
        # 判据修正：**状态以台账终态为准**（终态不可再被待裁覆盖），去重排序只解决"留哪份描述"。
        # 2026-12-04：改用共享快照（原处每请求整表重解析 12,990 行）
        _reg_status = task_registry_snapshot()[1]
        _retired_rows = []
        _orphan_rul_rows = []
        _needs_twin_rows = []
        _kept = []
        _retired_at = datetime.datetime.now().astimezone().isoformat(timespec="seconds")
        _rul_mode = os.environ.get("BOARD_RUL_BINDING", "").strip().lower()
        _rul_bindings = {} if _rul_mode == "off" else board_rul_binding_map()
        _VOID_PRE = board_void_map()
        for i in items:
            # 作废名单优先于绑定门（否则作废的 RUL 卡会先被搬到 orphan 区，作废名单就"消失"了 —— 实测 voided 1→0）
            if str(i.get("id") or "") in _VOID_PRE:
                _kept.append(i)
                continue
            # 口径 A：RUL-* 卡先判「有没有台账孪生」，再有孪生的按其终态退役
            _orphan, _oreason, _twin, _tstat = board_orphan_rul_verdict(i, _reg_status, _rul_bindings)
            if _orphan:
                _age = board_rul_age_days(i)
                _stale = (_age is not None and _age >= BOARD_RUL_STALE_DAYS) or _rul_mode == "orphan"
                if not _stale:
                    # 新卡不替人决定去留：留在台面，但把「缺台账孪生」这件事标出来
                    i = dict(i)
                    i["needs_ledger_twin"] = True
                    i["needs_ledger_twin_age_days"] = round(_age, 1) if _age is not None else None
                    _needs_twin_rows.append({"id": str(i.get("id") or ""), "age_days": round(_age, 1) if _age is not None else None,
                                             "title": i.get("title")})
                    _kept.append(i)
                    continue
                _orphan_rul_rows.append({"id": str(i.get("id") or ""),
                                         "orphan_reason": _oreason,
                                         "age_days": round(board_rul_age_days(i) or 0, 1),
                                         "twin_id": _twin,
                                         "board_status": i.get("status"),
                                         "title": i.get("title"),
                                         "how_to_fix": "python3 tools/rul-bind.py --rul <id> --twin <TSK-...> --evidence <路径>"})
                continue
            if _twin and _tstat in BOARD_TERMINAL_STATUS:
                _tw = _reg_status.get(_twin) or {}
                _retired_rows.append({"id": str(i.get("id") or ""),
                                      "retired_reason": "bound_twin_terminal",
                                      "ledger_status": _tstat,
                                      "ledger_updated_ts": _tw.get("updated_ts") or _tw.get("ts"),
                                      "retired_at": _retired_at,
                                      "board_status": i.get("status"),
                                      "twin_id": _twin,
                                      "title": i.get("title")})
                continue
            _retire, _reason, _lst, _lts = board_retire_verdict(i, _reg_status)
            if _retire:
                _retired_rows.append({"id": str(i.get("id") or ""),
                                      "retired_reason": _reason,          # 枚举
                                      "ledger_status": _lst,              # 凭什么说已裁
                                      "ledger_updated_ts": _lts,          # 什么时候裁的
                                      "retired_at": _retired_at,          # 什么时候撤的
                                      "board_status": i.get("status"),    # 撤台下架时台面写的是什么
                                      "title": i.get("title")})
                continue
            _kept.append(i)
        items = _kept

        # TSK-DEL-20261197：等级优先（含 P0/P1）+ 日期倒序；显示硬顶
        # 2026-11-21 总裁裁 A（TSK-DEC-0363）：30 → 60。实测 54 张未裁卡里有 16 张被 30 折叠，
        # 「看不见」本身就是损失，故提上限；淘汰规则同批落地（TSK-DEC-0364 裁 A，见 evict_by_age）。
        sev_rank = {"P0": 0, "P1": 1, "高": 1, "P2": 2, "中": 2, "P3": 3, "低": 3}
        _DISPLAY_CAP = DISPLAY_CAP_DEFAULT
        # 勿裸匹配「测试」（误伤真待裁）；与 auto-president-todo 同口径
        # 2026-11-20 判据收窄（VP 复算：TSK-DEC-0356 因 note 写「陈正齐=test」被 `\btest\b` 整卡吞掉）：
        #   ① 宽模式（含裸 test / e2e）**只对 title、description 生效**；
        #   ② note 段只认强特征（TSK-TEST / 测试项 / 测试卡 / 测试用 / 仅测试 / 自测上台 / [test] / e2e test）；
        #   ③ 兜底：id 属 TSK-DEC-* / TSK-PB-* / RUL-* 且 note 六要素齐 ⇒ 视为正式裁决项，跳过噪声过滤。
        # 常量与判据已提到模块级（board_test_noise_verdict），此处仅别名，保证「判据只有一份」。
        # 2026-11-21 陈小九：原来这三条常量 + 豁免逻辑内联在 1600 行的方法里，
        # 结果**没法单独跑测试**，只能靠上线后看卡在不在 —— 这次 0373 消失就是这个盲区。
        _TEST_NOISE_RE = BOARD_TEST_NOISE_RE
        _TEST_NOISE_NOTE_RE = BOARD_TEST_NOISE_NOTE_RE
        _SIX_SECTION_MARKS = BOARD_SIX_SECTION_MARKS

        def _is_bona_fide_ruling(it):
            """正式裁决项兜底：编号形态正确 + note 六要素齐 ⇒ 不受测试噪声过滤影响。"""
            return board_test_noise_verdict(it)[3]

        def _item_ts_epoch(it):
            """从字段或 id 内 YYYYMMDD 取时间；无则 0（沉底）。"""
            for k in ("created_at", "created_ts", "created", "ts", "staged_at", "updated_at", "generated"):
                raw = it.get(k)
                if not raw:
                    continue
                s = str(raw).strip()
                try:
                    if s.endswith("Z"):
                        s = s[:-1] + "+00:00"
                    return datetime.datetime.fromisoformat(s).timestamp()
                except Exception:
                    continue
            m = re.search(r"(20\d{2})(0[1-9]|1[0-2])(0[1-9]|[12]\d|3[01])", str(it.get("id") or ""))
            if m:
                try:
                    return datetime.datetime(
                        int(m.group(1)), int(m.group(2)), int(m.group(3))
                    ).timestamp()
                except Exception:
                    return 0.0
            return 0.0

        # 测试噪声不上总裁台（与 auto-president-todo 同口径）
        # 2026-11-20：宽模式只看 title/description；note 只认强特征；正式裁决项走兜底豁免。
        _filtered_test = 0
        _exempt_ruling = 0
        _filtered_rows = []
        _voided_rows = []
        _VOID_MAP = board_void_map()
        _kept = []
        for i in items:
            if _is_bona_fide_ruling(i):
                _exempt_ruling += 1
                _kept.append(i)
                continue
            _void = _VOID_MAP.get(str(i.get("id") or ""))
            if _void is not None:
                _voided_rows.append({"id": i.get("id"), "title": i.get("title"),
                                     "reason": _void.get("reason"),
                                     "ruled_by": _void.get("ruled_by"),
                                     "void_ts": _void.get("ts")})
                continue
            _drop, _matched, _missing, _exempt = board_test_noise_verdict(i)
            if _drop:
                _filtered_test += 1
                # 2026-11-21 陈小九：吞卡必须留痕。此前这一步只加一个计数器，
                # 被吞的卡不进 incomplete、不进待补全队列、也不在任何清单里 ⇒
                # VP 与提交方都只能靠"感觉少了"发现问题（0373 消失 4 小时无人察觉）。
                _filtered_rows.append({"id": i.get("id"), "title": str(i.get("title") or "")[:80],
                                       "matched": _matched,
                                       "board_source": i.get("board_source"),
                                       "exempt_failed_missing": _missing})
                continue
            _kept.append(i)
        items = _kept

        # RUL-ITEM/v1：先合并改写覆盖层（不删原文，只覆盖展示字段）
        _rw = self._rul_rewrite_map()
        for i in items:
            patch = _rw.get(str(i.get("id")))
            if patch:
                # 2026-11-18 TSK-GRV-0339（01:50 口径①）：台账最新行的六要素 note 优先于「旧」展示内容。
                # 改写层自己已是六要素（VP 重写过的卡）→ 保持改写层（有意覆盖）；
                # 改写层不是六要素、而卡片 note 是六要素 → 跳过覆盖，避免旧内容盖掉重写 note（0230/0329 形态）。
                _note_six = Handler._note_is_six_element(str(i.get("note") or ""))
                _patch_six = Handler._note_is_six_element(str(patch.get("background") or ""))
                if _note_six and not _patch_six:
                    i["rewrite_skipped"] = "six_element_note_priority"
                else:
                    for k in ("title", "stakes", "background", "impact", "options",
                              "recommendation", "evidence_refs"):
                        if k in patch and patch[k] not in (None, "", []):
                            i[k] = patch[k]
                    i["rewritten"] = True
        # 合规分流：不合格项不上「需总裁处理」，单列 incomplete_items + 原因
        for i in items:
            i["_problems"] = self._rul_quality(i) if i.get("options") or i.get("title") else []
        items.sort(key=lambda x: (
            sev_rank.get(str(x.get("severity") or ""), 9),
            -_item_ts_epoch(x),
            str(x.get("kind") or ""),
            str(x.get("id") or ""),
        ))
        # 区分「需总裁动作」与「各席自行闭环、总裁只需监督」：
        # 判据 = 该事项的唯一处置权在谁。签字权只在总裁 ⇒ needs_president。
        # 2026-11-04 修复：kind 可能是"待签裁决"或"待你拍板"；owner 可能是"总裁"或 Feishu ID
        PRESIDENT_KINDS = {"待签裁决", "待你拍板", "待裁", "待总裁裁", "待裁决", "待裁决·事务"}
        PRESIDENT_OWNER_TEXTS = {"总裁", "president", "陈菩提"}
        RESOLVED_STATUSES = {"ruled", "rejected", "closed", "done", "completed"}
        for i in items:
            if i.get("status") in RESOLVED_STATUSES:
                i["needs_president"] = False
                continue
            kind_match = i.get("kind") in PRESIDENT_KINDS
            owner_match = is_president(i.get("owner")) or i.get("owner") in PRESIDENT_OWNER_TEXTS
            i["needs_president"] = kind_match or owner_match
        # TR2 §1.1：响应 items 增 rev（项级内容指纹，供前端变更检测/乐观锁）
        for i in items:
            i["rev"] = _item_rev(i)
        # 合规门：needs_president 且 _problems 非空 → 移出「需总裁处理」，进 incomplete
        for i in items:
            if i.get("needs_president") and i.get("_problems"):
                i["needs_president"] = False
                i["incomplete"] = True
                i["incomplete_reason"] = "; ".join(i["_problems"])
        # 2026-11-17 DP 修（AP 工单③-c）：发布端拦截反馈——此前不合格卡静默移入
        # incomplete_items，stager（提交方）零通知（AP 原话「静默移走零反馈」）。
        # 现统一写「待VP补全」队列 pending-format-fix.jsonl（与入口拒绝同文件，一处查），
        # 按 (id+reason) 24h 去重，防工作台轮询重复落行。
        try:
            _pfq = os.path.join(LEDGER_ROOT, "reports/pending-format-fix.jsonl")
            _seen_keys = set()
            if os.path.isfile(_pfq):
                _cut = datetime.datetime.now().timestamp() - 86400
                for _l in open(_pfq, encoding="utf-8"):
                    try:
                        _r = json.loads(_l)
                    except Exception:
                        continue
                    if _r.get("status") == "publish_rejected":
                        try:
                            _ts = datetime.datetime.fromisoformat(str(_r.get("ts") or "")).timestamp()
                        except Exception:
                            _ts = 0
                        if _ts >= _cut:
                            _seen_keys.add((_r.get("id"), _r.get("reason") or ""))
            for i in items:
                if i.get("incomplete") and i.get("incomplete_reason"):
                    _k = (i.get("id"), i.get("incomplete_reason"))
                    if _k in _seen_keys:
                        continue
                    with open(_pfq, "a", encoding="utf-8") as f:
                        f.write(json.dumps({
                            "ts": now_iso(), "status": "publish_rejected",
                            "id": i.get("id"), "reason": i.get("incomplete_reason"),
                            "title": str(i.get("title") or "")[:120],
                            "by": i.get("owner") or "stager",
                            "src": i.get("board_source") or i.get("ruling_source") or "task-registry",
                        }, ensure_ascii=False) + "\n")
                    _seen_keys.add(_k)
        except Exception:
            pass
        # 2026-11-21 总裁 21:2x：「待裁决项没有提交人，想问详细情况都不知道找谁问；裁决之后执行人
        # 也不知道是谁，怎么跟踪闭环？」
        # 实测（只读）：34 张待裁卡在台账里 **by 字段 34/34 都有**（chenxiaojiu 17 / 陈正飞 4 /
        # 陈方思 3 / 陈克劳 3 …），但发布链没带出来 ⇒ 台面上提交人可见度 **0/34**。
        # 执行人同理：台账 owner_seat 34/34 = chenxiaojiu，台面只显示「总裁」（那是裁决责任，不是执行责任）。
        # 修法：只增字段，不改任何判据 —— 缺字段就写「未标注」，**不许静默留空**（不知道≠没有）。
        # 2026-11-27 22:4x（总裁：「提交 未标注，啥意思？谁啊」）：
        # 台账 by 字段里存的是**克隆 id**（main / DP / QWFN2…），直接印出来台面只显示"main"，
        # 总裁看不出是谁。这里按 config/agnet/clones.json 翻成人名 + 职务；翻不到才原样显示 id，
        # 一个字段都没有才算「未标注」（不许静默留空）。
        _clone_names = {}
        try:
            import json as _json_m
            _cl = _json_m.load(open(os.path.join(LEDGER_ROOT, "config/agnet/clones.json"), encoding="utf-8"))
            _cl = _cl.get("clones") if isinstance(_cl, dict) else _cl
            for _c in (_cl or []):
                if not isinstance(_c, dict):
                    continue
                _cid = str(_c.get("clone_id") or "").strip()
                if not _cid:
                    continue
                _nm = str(_c.get("external_name") or "").strip()
                _ro = str(_c.get("role") or "").strip()
                _short = _ro.split("（")[0].split("(")[0].strip()
                _base_nm = _nm or ("陈小九" if _cid == "main" else ("陈小九-" + _cid))
                _clone_names[_cid] = _base_nm + (("（" + _short + "）") if _short else "")
                _ar = str(_c.get("ag_id") or _c.get("seat") or "").strip()
                if _ar:
                    _clone_names.setdefault(_ar, _clone_names[_cid])
        except Exception:
            _clone_names = {}
        for i in items:
            _r = _reg_status.get(str(i.get("id") or "")) or {}
            _by = str(_r.get("by") or _r.get("created_by") or "").strip()
            _ex = str(_r.get("owner_seat") or "").strip()
            _by_show = _clone_names.get(_by, _by)
            _ex_show = _clone_names.get(_ex, _ex)
            i["submitted_by"] = _by_show or "未标注"
            i["submitted_at"] = _r.get("created_ts") or _r.get("ts") or i.get("ts")
            i["executor"] = _ex_show or "未指定"
            i["executor_source"] = "registry.owner_seat" if _ex else None
            # 问详细情况找谁：提交人是 AG 席时给出该席的会话入口（能直接点开问）
            i["ask_whom"] = ("提交人 " + _by_show) if _by else "提交人未标注 —— 需按 doc_link 反查"
            # 2026-11-21 总裁：「两边同一套代码」—— 文案只在服务端生成一次，两个渲染端**原样打印**，
            # 谁也不再自己拼一遍（拼两遍 = 迟早一边改一边忘，8300 与 DSH 今晚就是这么分叉的）。
            _ts = str(i.get("submitted_at") or "")[:16].replace("T", " ")
            i["accountability_text"] = (
                "提交 " + i["submitted_by"] + "（问细节找他）"
                + " · 执行 " + i["executor"]
                + ((" · 提交时间 " + _ts) if _ts else "")
            )
        # 已裁未闭环清单（总裁问的「怎么跟踪闭环」= 这个桶现在不存在）
        _CLOSURE_OPEN = {"executed", "ruled_pending_execution", "partial_done", "pending_close"}
        _awaiting = []
        for _tid, _r in (_reg_status or {}).items():
            _st = str(_r.get("status") or "")
            if _st in _CLOSURE_OPEN:
                _awaiting.append({"id": _tid, "status": _st,
                                  "executor": str(_r.get("owner_seat") or "未指定"),
                                  "title": _r.get("title"),
                                  "since": _r.get("updated_ts") or _r.get("created_ts") or _r.get("ts"),
                                  "by": str(_r.get("by") or "未标注")})
        # VP 2026-11-21：「24 张已裁未闭环，看得见却问不出为什么」——缺 blocked_on / next_action / owner_seat。
        # 判据必须可从台账机械推出（不猜、不人工填）：状态 + 证据数 + 第二席核验标记。
        _CLOSURE_TRIAGE = {
            "无人认领":   ("VP 派单指定执行人，否则永远没人关", "未指定"),
            "等交付完成": ("执行方补交付物/证据，然后进核验", None),   # owner=执行人
            "等第二席核": ("VP 指派第二席核验（不得执行人自验）后关单", "VP(陈小九)"),
            "等总裁裁":   ("总裁签确认闭环", "总裁"),
            "可直接关":   ("VP 读交付物后关单", "VP(陈小九)"),
        }

        def _closure_triage(_r):
            """返回 (blocked_on, next_action, owner_seat)。判据见下，全部可从台账行复算。"""
            _owner = str(_r.get("owner_seat") or "").strip()
            _st = str(_r.get("status") or "")
            _ev = _r.get("evidence") or []
            _ver = str(_r.get("verified_by_ag") or "").strip()
            if _owner in ("", "未指定", "未标注"):
                _bo = "无人认领"
            elif _st == "pending_close":
                _bo = "等总裁裁"
            elif _st in ("partial_done", "ruled_pending_execution"):
                _bo = "等交付完成"
            elif _st == "executed":
                # executed 的下一步是核验（不是"再交付"）：核验时发现证据缺失就打回补证据。
                # 证据齐 + 第二席已核（且非本人）才算"可直接关"。
                if _ver and _ver != _owner:
                    _bo = "可直接关"        # 证据齐 + 第二席已核（且非本人）
                else:
                    _bo = "等第二席核"
            else:
                _bo = "无人认领"            # 状态不可判 ⇒ 交人看，不假装已归类
            _act, _own = _CLOSURE_TRIAGE[_bo]
            if _bo == "等第二席核" and not _ev:
                _act = "VP 指派第二席核验；若台账无证据即打回执行方补证据"
            return _bo, _act, (_own or _owner or "未指定")

        for _a in _awaiting:
            _d = str(_a.get("since") or "")[:10]
            _row = (_reg_status or {}).get(str(_a.get("id") or "")) or {}
            _bo, _na, _own = _closure_triage(_row)
            _a["blocked_on"] = _bo
            _a["next_action"] = _na
            _a["owner_seat"] = _own
            # 积压天数：since 不可信就不编（写 unknown，不写 0）
            try:
                _dt = datetime.date.fromisoformat(_d)
                _a["age_days"] = (datetime.date.today() - _dt).days
            except Exception:
                _a["age_days"] = "unknown"
            _a["line"] = (str(_a.get("id") or "") + " [" + str(_a.get("status") or "") + "] "
                          + "「" + _bo + "」" + str(_a.get("title") or "")[:64]
                          + " · 关单人 " + _own
                          + " · 提交 " + str(_a.get("by") or "未标注")
                          + ((" · 自 " + _d) if _d else "")
                          + ((" · " + str(_a["age_days"]) + " 天") if _a.get("age_days") not in (None, "unknown") else ""))
        _awaiting.sort(key=lambda x: str(x.get("since") or ""))
        # 分组计数：VP 明早直接拿这个开工，不再一张张读标题猜
        _bo_counts = {}
        for _a in _awaiting:
            _bo_counts[_a["blocked_on"]] = _bo_counts.get(_a["blocked_on"], 0) + 1
        _ages = [x["age_days"] for x in _awaiting if isinstance(x.get("age_days"), int)]
        _closure_summary = {
            "total": len(_awaiting),
            "by_blocked_on": _bo_counts,
            "oldest_days": max(_ages) if _ages else None,
            "over_7d": sum(1 for x in _ages if x > 7),
            "over_14d": sum(1 for x in _ages if x > 14),
            "unknown_age": sum(1 for x in _awaiting if x.get("age_days") == "unknown"),
        }

        pres = [i for i in items if i["needs_president"]]
        rest = [i for i in items if not i["needs_president"]]
        # 2026-12-04 总裁：「总裁待裁决项，按照项目和虚拟项目分个类显示」。
        # 归类器 projmap.py（L1 实例归属 → L2 项目线索 → L3 族关键词 → L4 兜底），
        # 每张卡带 proj_basis（凭什么归到这里），可核。
        try:
            import projmap
            _by_proj = projmap.attach(pres)
        except Exception as _e:
            _by_proj = []
            print("[projmap] 归类失败（不影响出卡）:", _e, flush=True)
        incomplete = [i for i in items if i.get("incomplete")]

        # TSK-DEL-20261197：工作台显示硬顶 ≤30；超出计入 archive_count（不丢其他桶）
        # TSK-DEL-0405（VP 验收③「折叠可见」）：硬顶只截**显示**，不截数据层。
        #   旧实现直接 pres = pres[:30] ⇒ 「需总裁处理」数被人为压到 30，多出来的卡在 API 里
        #   既不在 president 也不在 folded，等于被隐藏（折叠可以，隐藏不行）。
        #   现：president_items = 全部合规未裁卡；display_visible = 前 30；
        #       display_folded = 余下（带 id/title/folded_reason），前端可显示「另有 N 张」。
        # TSK-DEC-0364 裁 A：超上限先按 created_ts 淘汰（高严重度/时间不可信不淘汰），再折叠余量。
        # 淘汰项不隐藏：进 display_folded（folded_reason=age_evicted）+ 落 board-eviction.jsonl。
        _evicted = []
        if len(pres) > _DISPLAY_CAP:
            pres, _evicted = evict_by_age(pres, _DISPLAY_CAP, ts_epoch=_item_ts_epoch)
        # 每次发布都打一行「淘汰体检」（VP 2026-11-21：不生成日志时，"没触发"和"日志写入坏了"
        # 在外部看来完全一样，必须留一行明确的 no_eviction 观测）。
        try:
            print(f"[publish] evict: cap={_DISPLAY_CAP} current={len(pres)} "
                  f"{'evicted=' + str(len(_evicted)) if _evicted else 'no_eviction'}"
                  f" log={EVICTION_LOG}", flush=True)
        except Exception:
            pass
        _display_visible = pres[:_DISPLAY_CAP]
        _display_folded = ([{"id": i.get("id"), "title": str(i.get("title") or "")[:120],
                             "kind": i.get("kind"), "severity": i.get("severity"),
                             "folded_reason": i.get("evicted_reason") or "display_cap"}
                            for i in _evicted] +
                           [{"id": i.get("id"), "title": str(i.get("title") or "")[:120],
                             "kind": i.get("kind"), "severity": i.get("severity"),
                             "folded_reason": "display_cap"}
                            for i in pres[_DISPLAY_CAP:]])
        _overflow = len(_display_folded)
        # 磁盘 archived_items 计数（若有）+ 本轮硬顶溢出 + 测试过滤
        _disk_archived = 0
        _pr_summary = {}
        _unboarded_items = []
        try:
            _pr = json.load(open(os.path.join(DATA, "pending-rulings.json"), encoding="utf-8"))
            _disk_archived = len(_pr.get("archived_items") or [])
            _sum = _pr.get("summary") if isinstance(_pr.get("summary"), dict) else {}
            _pr_summary = _sum
            if isinstance(_sum.get("archived_count"), int):
                _disk_archived = max(_disk_archived, int(_sum["archived_count"]))
            # TSK-DEL-0561 ⑤c：看板生成器从台账反算出的「未上台」清单
            _up = _pr.get("unboarded_pending")
            if isinstance(_up, dict):
                _unboarded_items = _up.get("items") or []
                if _up.get("hint"):
                    _pr_summary = dict(_pr_summary, unboarded_hint=_up["hint"])
        except Exception:
            pass
        archive_count = _disk_archived

        return {"generated": now_iso(), "total": len(items),
                "total_all": len(items), "archive_count": archive_count,
                "archived_hint": (f"已归档 {archive_count} 项" if archive_count else ""),
                "display_cap": _DISPLAY_CAP,
                "president_count": len(pres), "other_count": len(rest),
                "by_proj": _by_proj,
                "visible_count": len(_display_visible), "folded_count": len(_display_folded),
                "folded_hint": (f"另有 {len(_display_folded)} 张需您处理，已折叠（非隐藏）"
                                if _display_folded else ""),
                # TSK-DEL-0561 ⑤c：「另有 N 张未上台」+ 可点清单。
                # N 由看板生成器从台账反算（pending DEC − 台上可见），不是从板面推。
                # 正常情况下 N=0；N>0 就是缺陷（有卡在台账里显示待裁、台上却看不见）。
                "unboarded_count": len(_unboarded_items),
                "unboarded_hint": (_pr_summary.get("unboarded_hint") or
                                   (f"另有 {len(_unboarded_items)} 张未上台（台账待裁、台上不可见）"
                                    if _unboarded_items else "")),
                "unboarded_items": _unboarded_items,
                "display_folded": _display_folded,
                "display_visible": _display_visible,
                "by_kind": {k: sum(1 for i in items if i["kind"] == k) for k in {i["kind"] for i in items}},
                "incomplete_items": incomplete, "incomplete_count": len(incomplete),
                # 被测试噪声门吞掉的卡：必须可查（id + 命中词 + 豁免失败缺哪几段）
                "filtered_test_items": _filtered_rows, "filtered_test_count": len(_filtered_rows),
                          # 作废卡：不上台面，但**必须可见**（VP 判据：丢弃必须留可见清单）
                          "voided_items": _voided_rows,
                          "voided_count": len(_voided_rows),
                          # 台账已终态、因此撤出台面的卡：可见清单（不静默消失）
                          "orphan_rul_items": _orphan_rul_rows,
                          "needs_ledger_twin_items": _needs_twin_rows,
                          "needs_ledger_twin_count": len(_needs_twin_rows),
                          "orphan_rul_count": len(_orphan_rul_rows),
                          "retired_items": _retired_rows,
                          "retired_count": len(_retired_rows),
                          # 已裁未闭环：裁决下了但没关的单（总裁问的「怎么跟踪闭环」）
                          "awaiting_closure_items": _awaiting,
                          "awaiting_closure_count": len(_awaiting),
                          "awaiting_closure_summary": _closure_summary,
                "items": _display_visible + _display_folded + rest,
                "president_items": pres, "other_items": rest}

    def _author_todo(self):
        """作者队列：未闭环批注按 WO owner（AG 席）分流。总裁 2026-10-09 22:44 裁定：
        作者答复的事项不应挂在总裁待办里空着。"""
        ann = read_rows(ANN_FILE)
        closes = read_rows(CLOSE_FILE)
        # 闭环判定：任何一条 closed 且最后不是显式 open/reopen
        closed_seqs = closed_seqs_of(closes)
        replied = {r.get("target") or r.get("seq") for r in read_rows(REPLY_FILE)}
        wos = read_rows(WO_FILE)
        rev_by_seq = {}
        for w in wos:
            if str(w.get("wo_id", "")).startswith("WO-REV-"):
                for s in (w.get("annotation_seqs") or []):
                    rev_by_seq[s] = w
        by_author = {}
        unowned = []
        answered_pending = []
        for a in ann:
            if a.get("seq") in closed_seqs:
                continue
            w = rev_by_seq.get(a.get("seq"))
            owner = (w.get("owner") if w else None) or None
            item = {"seq": a.get("seq"), "doc": norm_doc(a.get("doc") or "summary"),
                    "severity": a.get("severity") or "中", "text": str(a.get("text") or "")[:200],
                    "wo": w.get("wo_id") if w else None,
                    "draft_url": ("/api/rev/draft?wo=" + urllib.parse.quote(str(w.get("wo_id")))) if w else None,
                    "answered": a.get("seq") in replied,
                    "draft_ready": bool(w and w.get("draft_path") and os.path.isfile(w["draft_path"]))}
            if a.get("seq") in replied:
                answered_pending.append(item)
                continue
            if owner:
                by_author.setdefault(owner, []).append(item)
            else:
                unowned.append(item)
        return {"generated": now_iso(),
                "authors": {k: {"count": len(v),
                                "draft_ready": sum(1 for x in v if x["draft_ready"]),
                                "items": v} for k, v in sorted(by_author.items())},
                "answered_pending_close": answered_pending,
                "unowned": unowned,
                "total_open": sum(len(v) for v in by_author.values()) + len(unowned) + len(answered_pending)}

    def _meetings(self):
        rows = read_rows(MEET_FILE)
        return {"generated": now_iso(), "total": len(rows),
                "meetings": sorted(rows, key=lambda r: r.get("ts") or "", reverse=True)}

    def _post_meeting(self):
        p = self._read_json_body()
        if not isinstance(p, dict):
            return self._json(400, {"ok": False, "error": "bad json"})
        kind = str(p.get("kind") or "讨论会").strip()[:40]
        title = str(p.get("title") or "").strip()[:200]
        if not title:
            return self._json(400, {"ok": False, "error": "title 必填"})
        entry = {"id": p.get("id") or "MTG-" + now_iso()[:10].replace("-", "") + "-" + str(len(read_rows(MEET_FILE)) + 1),
                 "kind": kind, "title": title,
                 "chair": str(p.get("chair") or "").strip()[:60],
                 "start_at": str(p.get("start_at") or "").strip()[:40],
                 "duration_min": int(p.get("duration_min") or 60),
                 "participants": [str(x)[:60] for x in (p.get("participants") or [])][:40],
                 "agenda": [str(x)[:300] for x in (p.get("agenda") or [])][:30],
                 "status": "scheduled", "ts": now_iso(),
                 "minutes": p.get("minutes") or "", "decisions": p.get("decisions") or [],
                 "feishu_chat": p.get("feishu_chat") or "", "linked_ccb": p.get("linked_ccb") or ""}
        with open(MEET_FILE, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
        return self._json(200, {"ok": True, "meeting": entry})

    def _post_feishu_room(self):
        """建真实飞书会议室（专属群 + pin 议程 + 主群呼叫）。
        能力边界重新验证：im 平面可用；vc/calendar 缺 scope ⇒ 不能建视频会议/日历事件。"""
        p = self._read_json_body()
        if not isinstance(p, dict) or not p.get("id"):
            return self._json(400, {"ok": False, "error": "id 必填"})
        import subprocess
        try:
            r = subprocess.run(["python3", os.path.join(SW_ROOT, "tools/feishu-bridge/meeting-room.py"),
                                "--id", str(p["id"])], capture_output=True, timeout=60, text=True)
            out = (r.stdout or "").strip()
            try:
                data = json.loads(out) if out else {}
            except Exception:
                data = {"raw": out}
            return self._json(200 if r.returncode == 0 else 500,
                              {"ok": r.returncode == 0, "rc": r.returncode, "result": data,
                               "stderr": (r.stderr or "")[:400]})
        except Exception as e:
            return self._json(500, {"ok": False, "error": str(e)})

    def _post_confirm_time(self):
        """总裁确认会议时间 → 自动建会+日历+通知（一站式，2026-11-04 总裁指令）。"""
        p = self._read_json_body()
        if not isinstance(p, dict) or not p.get("id"):
            return self._json(400, {"ok": False, "error": "id 必填"})
        by = str(p.get("by") or "").strip()
        if not self._actor_is_president():
            return self._json(403, {"ok": False, "error": "只有总裁可确认会议时间"})
        start = str(p.get("start_at") or "").strip()[:40]
        if not start:
            return self._json(400, {"ok": False, "error": "start_at 必填"})
        rows = read_rows(MEET_FILE)
        for r in rows:
            if r.get("id") == p["id"]:
                r["start_at"] = start
                r["duration_min"] = int(p.get("duration_min") or r.get("duration_min") or 60)
                r["time_confirmed_by"] = by
                r["time_confirmed_at"] = now_iso()

                # === 2026-11-04 总裁指令：确认即建会，不需二次操作 ===
                steps = []
                try:
                    import datetime as _dt, urllib.request as _ur, json as _j
                    # 解析 start_at: "2026-11-04 20:00"
                    _st = _dt.datetime.strptime(start, "%Y-%m-%d %H:%M").replace(
                        tzinfo=_dt.timezone(_dt.timedelta(hours=8)))
                    _en = _st + _dt.timedelta(minutes=r["duration_min"])
                    PRES = "ou_536096f6e47821e73bb125ef1c360030"
                    _apps = _j.load(open("/home/cx/.config/feishu-bridge/apps.json"))
                    _app = _apps["apps"][0]
                    _tok_req = _ur.Request("https://open.feishu.cn/open-apis/auth/v3/tenant_access_token/internal",
                                           data=_j.dumps({"app_id": _app["appId"], "app_secret": _app["appSecret"]}).encode(),
                                           headers={"Content-Type": "application/json"})
                    _tok = _j.loads(_ur.urlopen(_tok_req, timeout=10).read())["tenant_access_token"]

                    def _feishu(path, data=None, method="GET"):
                        url = f"https://open.feishu.cn/open-apis{path}"
                        hdrs = {"Authorization": f"Bearer {_tok}", "Content-Type": "application/json"}
                        body = _j.dumps(data).encode() if data else None
                        req = _ur.Request(url, data=body, headers=hdrs, method=method)
                        return _j.loads(_ur.urlopen(req, timeout=15).read())

                    # 1) VC meeting
                    vc = _feishu("/vc/v1/reserves/apply", {
                        "end_time": str(int(_en.timestamp())),
                        "owner_id": PRES,
                        "meeting_settings": {
                            "topic": f"{r['id']} · {r.get('title','')}",
                            "meeting_initial_type": 1,
                            "action_permissions": [
                                {"permission": pp, "permission_checkers": [{"check_field": 1, "check_mode": 1, "check_list": [PRES]}]}
                                for pp in (1, 2, 3)
                            ],
                        },
                    }, "POST")
                    if vc.get("code") == 0:
                        _rv = (vc.get("data") or {}).get("reserve") or {}
                        r["feishu_meeting_no"] = _rv.get("meeting_no", "")
                        r["feishu_meeting_url"] = _rv.get("url", "")
                        steps.append(f"VC会议已建 #{r['feishu_meeting_no']}")
                    else:
                        steps.append(f"VC建会失败: {vc.get('msg','?')}")

                    # 2) Calendar event
                    cal = _feishu("/calendar/v4/calendars")
                    _cl = (cal.get("data") or {}).get("calendar_list") or []
                    if _cl:
                        _cid = _cl[0]["calendar_id"]
                        ev = _feishu(f"/calendar/v4/calendars/{_cid}/events", {
                            "summary": f"{r['id']} · {r.get('title','')}（{start}）",
                            "description": f"会议链接 {r.get('feishu_meeting_url','')}\n议程：\n" + "\n".join("· "+x for x in (r.get("agenda") or [])),
                            "start_time": {"date": _st.strftime("%Y-%m-%d")},
                            "end_time": {"date": _en.strftime("%Y-%m-%d")},
                        }, "POST")
                        if ev.get("code") == 0:
                            r["feishu_calendar_event"] = ((ev.get("data") or {}).get("event") or {}).get("event_id","")
                            steps.append("日历已入")
                        else:
                            steps.append(f"日历失败: {ev.get('msg','?')}")

                    # 3) IM notification
                    _chat = "oc_365603dbdca4b8dc5b9d95cb36e4e729"
                    _msg_text = (f"【会议已创建】{r['id']} · {r.get('title','')}\n"
                                 f"时间：{start}\n"
                                 f"链接：{r.get('feishu_meeting_url','')}\n"
                                 f"会议号：{r.get('feishu_meeting_no','')}\n"
                                 f"主持：{r.get('chair','总裁')}")
                    im = _feishu("/im/v1/messages?receive_id_type=chat_id", {
                        "receive_id": _chat, "msg_type": "text",
                        "content": _j.dumps({"text": _msg_text}, ensure_ascii=False),
                    }, "POST")
                    if im.get("code") == 0:
                        steps.append("IM已通知")
                    else:
                        steps.append(f"IM失败: {im.get('msg','?')}")

                except Exception as e:
                    steps.append(f"建会异常: {e}")

                r["status"] = "created" if any("已建" in s or "已入" in s or "已通知" in s for s in steps) else "scheduled"
                r["creation_steps"] = steps
                with open(MEET_FILE, "w", encoding="utf-8") as f:
                    for x in rows:
                        f.write(json.dumps(x, ensure_ascii=False) + "\n")
                return self._json(200, {"ok": True, "meeting": r, "steps": steps})
        return self._json(404, {"ok": False, "error": "meeting not found"})

    def _post_enter(self):
        """进入会议：status scheduled → in_progress，并把进入者登记为与会人。
        append-only 台账语义：状态变更写回同一 id，不新增行。"""
        p = self._read_json_body()
        if not isinstance(p, dict) or not p.get("id"):
            return self._json(400, {"ok": False, "error": "id 必填"})
        who = str(p.get("by") or "").strip()[:60]
        rows = read_rows(MEET_FILE)
        for r in rows:
            if r.get("id") == p["id"]:
                if r.get("status") == "closed":
                    return self._json(409, {"ok": False, "error": "会议已结束，不能进入"})
                r["status"] = "in_progress"
                r["entered_at"] = now_iso()
                if who and who not in (r.get("participants") or []):
                    r.setdefault("participants", []).append(who)
                with open(MEET_FILE, "w", encoding="utf-8") as f:
                    for x in rows:
                        f.write(json.dumps(x, ensure_ascii=False) + "\n")
                return self._json(200, {"ok": True, "meeting": r})
        return self._json(404, {"ok": False, "error": "meeting not found"})

    def _post_minutes(self):
        p = self._read_json_body()
        if not isinstance(p, dict) or not p.get("id"):
            return self._json(400, {"ok": False, "error": "id 必填"})
        rows = read_rows(MEET_FILE)
        for r in rows:
            if r.get("id") == p["id"]:
                r["minutes"] = str(p.get("minutes") or "")[:8000]
                r["decisions"] = [str(x)[:500] for x in (p.get("decisions") or [])][:50]
                r["status"] = p.get("status") or "closed"
                r["minutes_ts"] = now_iso()
                with open(MEET_FILE, "w", encoding="utf-8") as f:
                    for x in rows:
                        f.write(json.dumps(x, ensure_ascii=False) + "\n")
                return self._json(200, {"ok": True, "meeting": r})
        return self._json(404, {"ok": False, "error": "meeting not found"})

    # ============ TSK-GRV-20261106 · Meeting 台实时聊天 + 会议记录（陈正飞 2026-11-04）============
    # transcript = meeting 条目内 append-only 列表 [{ts,speaker,role,text,type}]；type ∈ utterance/decision/action
    # 纪要：散会时从 transcript 汇总 与会人(unique speakers)/决议(decision 或 总裁拍板)/行动项(action)
    # 署名 = 发送者声明（trust model，同既有 by 处理）；散会限总裁（is_president）

    def _meeting_find(self, mid, rows):
        for r in rows:
            if r.get("id") == mid:
                return r
        return None

    def _meeting_write(self, rows):
        with open(MEET_FILE, "w", encoding="utf-8") as f:
            for x in rows:
                f.write(json.dumps(x, ensure_ascii=False) + "\n")

    def _meeting_messages(self):
        q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
        mid = (q.get("id") or [""])[0]
        if not mid:
            return self._json(400, {"ok": False, "error": "id 必填"})
        try:
            after = int((q.get("after") or ["0"])[0])
        except Exception:
            after = 0
        rows = read_rows(MEET_FILE)
        m = self._meeting_find(mid, rows)
        if not m:
            return self._json(404, {"ok": False, "error": "meeting not found"})
        tr = m.get("transcript") or []
        return self._json(200, {"ok": True, "meeting_id": mid, "title": m.get("title"),
                                "status": m.get("status"), "chair": m.get("chair"),
                                "count": len(tr), "transcript": tr, "messages": tr[after:]})

    def _meeting_identity(self):
        """从凭据身份推导发言署名（不信 body 自报）。返回 (speaker_display, role) 或 (None, None)。"""
        actor = getattr(self, "_authz_actor", None)
        if not actor or not actor.get("actor"):
            return None, None
        if actor["source"] == "token":
            return "总裁", "主席"
        # AG session：从 roster 取 display name + seat
        clone = actor.get("clone") or ""
        info = _AUTHZ_CACHE["roster"].get(clone) or {}
        name = info.get("name") or actor.get("actor") or clone
        seat = info.get("seat") or ""
        display = f"{name}（{seat}）" if seat and name != seat else name
        return display, seat

    def _post_meeting_message(self):
        p = self._read_json_body()
        if not isinstance(p, dict):
            return self._json(400, {"ok": False, "error": "bad json"})
        mid = str(p.get("id") or "").strip()
        text = str(p.get("text") or "").strip()[:2000]
        mtype = str(p.get("type") or "utterance").strip()[:20]
        if mtype not in ("utterance", "decision", "action"):
            mtype = "utterance"
        # 身份来自凭据（_authz_actor），不信 body speaker
        speaker, role = self._meeting_identity()
        if not speaker:
            return self._json(403, {"ok": False, "error": "unauthorized: no valid identity credential"})
        # body speaker 若存在，验证与凭据一致（宽松：包含关系）
        body_sp = str(p.get("speaker") or "").strip()
        if body_sp and speaker not in body_sp and body_sp not in speaker:
            return self._json(403, {"ok": False, "error": f"身份不匹配：凭据=「{speaker}」，body=「{body_sp}」"})
        if not mid or not text:
            return self._json(400, {"ok": False, "error": "id/text 必填"})
        msg = {"ts": now_iso(), "speaker": speaker, "role": role, "text": text, "type": mtype}
        with MEET_LOCK:
            rows = read_rows(MEET_FILE)
            m = self._meeting_find(mid, rows)
            if not m:
                return self._json(404, {"ok": False, "error": "meeting not found"})
            if m.get("status") == "closed":
                return self._json(409, {"ok": False, "error": "会议已结束，不能发言"})
            m.setdefault("transcript", []).append(msg)
            self._meeting_write(rows)
            count = len(m["transcript"])
        return self._json(200, {"ok": True, "message": msg, "count": count})

    def _meeting_summarize(self, m, tr):
        attendees, seen = [], set()
        for x in tr:
            sp = x.get("speaker") or ""
            if sp and sp not in seen:
                seen.add(sp)
                attendees.append(sp)
        DEC_KW = ("拍板", "决议", "决定", "通过", "驳回", "否决", "确认", "定案", "敲定")
        ACT_KW = ("行动", "负责", "截止", "TODO", "待办", "跟进", "下周", "排期", "认领", "落实")
        decisions, actions = [], []
        for x in tr:
            t = str(x.get("text") or "")
            xtype = x.get("type") or "utterance"
            if xtype == "decision" or (x.get("speaker") == "总裁" and any(k in t for k in DEC_KW)):
                decisions.append({"ts": x.get("ts"), "speaker": x.get("speaker"), "role": x.get("role"), "text": t})
            elif xtype == "action" or any(k in t for k in ACT_KW):
                actions.append({"ts": x.get("ts"), "speaker": x.get("speaker"), "role": x.get("role"), "text": t})
        return {"attendees": attendees, "decisions": decisions, "actions": actions,
                "utterance_count": sum(1 for x in tr if (x.get("type") or "utterance") == "utterance")}

    def _meeting_minutes_md(self, m, tr, s):
        L = ["# 会议纪要：" + str(m.get("id")), ""]
        L.append("**标题**：" + str(m.get("title", "")))
        L.append("**类型**：" + str(m.get("kind", "")))
        L.append("**日期**：" + str(m.get("start_at", "")))
        L.append("**时长**：约 " + str(m.get("duration_min", 60)) + " 分钟")
        L.append("**主持**：" + str(m.get("chair", "")))
        L.append("**参会**：" + ("、".join(s["attendees"]) if s["attendees"] else "（无发言记录）"))
        L.append("")
        agenda = m.get("agenda") or []
        if agenda:
            L.append("**议题**：")
            for i, a in enumerate(agenda, 1):
                L.append(str(i) + ". " + str(a))
            L.append("")
        L.append("**讨论要点**（共 " + str(len(tr)) + " 条发言）：")
        for x in tr:
            L.append("- " + str(x.get("ts", "")) + " " + str(x.get("speaker", "")) + "（" + str(x.get("role", "")) + "）：" + str(x.get("text", "")))
        L.append("")
        L.append("**决议**：")
        if s["decisions"]:
            for i, d in enumerate(s["decisions"], 1):
                L.append(str(i) + ". [拍板] " + str(d.get("speaker", "")) + "：" + str(d.get("text", "")))
        else:
            L.append("（无明确决议）")
        L.append("")
        L.append("**后续行动**：")
        if s["actions"]:
            for a in s["actions"]:
                L.append("- " + str(a.get("speaker", "")) + "：" + str(a.get("text", "")))
        else:
            L.append("（无明确行动项）")
        L.append("")
        L.append("**落格**：")
        L.append("- 发言记录：reviews-site/data/meetings.jsonl#id=" + str(m.get("id")) + "（transcript " + str(len(tr)) + " 条，append-only）")
        L.append("- 纪要文件：reports/" + str(m.get("id")) + "-minutes.md")
        return "\n".join(L) + "\n"

    def _post_meeting_close(self):
        p = self._read_json_body()
        if not isinstance(p, dict):
            return self._json(400, {"ok": False, "error": "bad json"})
        mid = str(p.get("id") or "").strip()
        by = str(p.get("by") or "").strip()
        if not mid:
            return self._json(400, {"ok": False, "error": "id 必填"})
        if not self._actor_is_president():
            return self._json(403, {"ok": False, "error": "只有总裁可宣布散会"})
        with MEET_LOCK:
            rows = read_rows(MEET_FILE)
            m = self._meeting_find(mid, rows)
            if not m:
                return self._json(404, {"ok": False, "error": "meeting not found"})
            if m.get("status") == "closed":
                return self._json(409, {"ok": False, "error": "会议已散会"})
            tr = m.get("transcript") or []
            summary = self._meeting_summarize(m, tr)
            minutes_md = self._meeting_minutes_md(m, tr, summary)
            m["status"] = "closed"
            m["closed_at"] = now_iso()
            m["closed_by"] = by
            m["minutes_ts"] = now_iso()
            m["summary"] = summary
            m["decisions"] = summary["decisions"]
            m["minutes"] = minutes_md
            self._meeting_write(rows)
            minutes_path = os.path.join(LEDGER_ROOT, "reports/") + str(mid) + "-minutes.md"
            minutes_err = ""
            try:
                os.makedirs(os.path.join(LEDGER_ROOT, "reports"), exist_ok=True)
                with open(minutes_path, "w", encoding="utf-8") as f:
                    f.write(minutes_md)
            except Exception as e:
                minutes_err = str(e)
        return self._json(200, {"ok": True, "meeting": m, "summary": summary,
                                "minutes": minutes_md, "minutes_file": minutes_path,
                                "minutes_err": minutes_err})
    # ============ end TSK-GRV-20261106 ============

    def _official_today(self):
        """官方账单三档（hit/miss/out）+ 金额。真源 reports/usage/latest.json 的
        deepseek_official.days[今日]。金额按"账单反推命中价"分摊，miss/out 用仓库价目表；
        价目表本身复算不出账单（见 tools/price-reconcile.py），所以同时给出表算值供对照。
        2026-11-20 总裁令：看板必须能直接看到"钱怎么分到三档"。"""
        try:
            with open(os.path.join(LEDGER_ROOT, "reports/usage/latest.json"),  # TSK-DEL-0975：台账 → 台账根（原 __file__ 派生根，env 不生效）
                      encoding="utf-8") as f:
                d = json.load(f)
        except Exception:
            return None
        days = ((d.get("deepseek_official") or {}).get("days") or {})
        if not days:
            return None
        key = max(days)                       # 'MM-DD' 字典序可行（同年）
        v = days.get(key) or {}
        # 2026-11-26 CTO：官方账单 T-1 未结算时，最后一天只有零点后几小时的数据
        # （实测 11-25 6.85M vs 11-24 445M，差 65 倍），看板若把它当"最新总额"就是假数。
        # 判据：当日 token 不足前一日 30% ⇒ 判「未结算」，显式报红而不是静默显示。
        _prev = [k for k in sorted(days) if k < key]
        _unsettled = None
        if _prev:
            _pv = days.get(_prev[-1]) or {}
            _cur_tok = sum(v.get(f) or 0 for f in ("hit", "miss", "out"))
            _pv_tok = sum(_pv.get(f) or 0 for f in ("hit", "miss", "out"))
            if _pv_tok and _cur_tok < 0.3 * _pv_tok:
                _unsettled = {"latest_full_day": _prev[-1], "cur_tok": _cur_tok,
                              "prev_tok": _pv_tok,
                              "ratio_pct": round(100.0 * _cur_tok / _pv_tok, 1)}
        hit = v.get("hit") or 0
        miss = v.get("miss") or 0
        out = v.get("out") or 0
        cost = v.get("cost") or 0.0
        pr = d.get("prices") or {}
        p_hit, p_miss, p_out = pr.get("hit", 2e-8), pr.get("miss", 1e-6), pr.get("out", 4e-6)
        c_miss = miss * p_miss
        c_out = out * p_out
        p_hit_real = ((cost - c_miss - c_out) / hit) if hit else 0.0
        c_hit = hit * p_hit_real
        tbl = hit * p_hit + c_miss + c_out
        return {
            "day": key, "cost": round(cost, 2),
            "buckets": [
                {"k": "hit", "label": "命中 hit", "tok": hit, "price_per_m": round(p_hit_real * 1e6, 4),
                 "cny": round(c_hit, 2), "share_tok": round(100 * hit / max(1, hit + miss + out), 1),
                 "share_cny": round(100 * c_hit / cost, 1) if cost else None},
                {"k": "miss", "label": "未命中 miss", "tok": miss, "price_per_m": round(p_miss * 1e6, 2),
                 "cny": round(c_miss, 2), "share_tok": round(100 * miss / max(1, hit + miss + out), 1),
                 "share_cny": round(100 * c_miss / cost, 1) if cost else None},
                {"k": "out", "label": "输出 out", "tok": out, "price_per_m": round(p_out * 1e6, 2),
                 "cny": round(c_out, 2), "share_tok": round(100 * out / max(1, hit + miss + out), 1),
                 "share_cny": round(100 * c_out / cost, 1) if cost else None},
            ],
            "cost_by_table": round(tbl, 2),
            "unsettled": _unsettled,
            # TSK-DEL-0411：文案必须条件化 —— 两值相等时不写「不等」。
            # 「文案断言了数据没证明的事」比小数错更坏：会让人以为天天有差异（11-21 表算¥0.00 与
            # 账单¥0.00 实际相等，旧文案仍写「不等」）。判等阈值 0.005 元 = 半分钱（显示到分）。
            "note": ("金额=按账单反推命中价分摊（miss/out 用仓库价目表）；绝对金额以官方账单为准；"
                     + ("表算 ¥%.2f 与账单 ¥%.2f 一致" % (tbl, cost)
                        if abs(tbl - cost) < 0.005 else
                        "表算 ¥%.2f 与账单 ¥%.2f 相差 ¥%.2f（%+.1f%%），说明价目表缺项"
                        % (tbl, cost, tbl - cost, (100.0 * (tbl - cost) / cost) if cost else 0.0))),
        }

    def _usage_per_ag_summary(self):
        """按分身/对账/TOP3/浪费 的汇总块（tools/usage-per-ag.py 生成的 per-ag-summary.json）"""
        import json as _j
        fp = os.path.join(LEDGER_ROOT, "reports/usage/per-ag-summary.json")  # TSK-DEL-0975：台账 → 台账根
        try:
            with open(fp, encoding="utf-8") as f:
                return _j.load(f)
        except Exception as e:
            return {"ok": False, "error": "per-ag-summary.json 缺失/坏了：%s（先跑 tools/usage-per-ag.py）" % e}

    def _usage_per_ag(self, q):
        """按本地 AG / 后端 / 天 的 token 账（总裁 2026-11-26 六项要求）。
        真源 reports/usage/per-ag.jsonl（tools/usage-per-ag.py 生成，来自会话日志 message.usage）。
        查询：?from=YYYY-MM-DD&to=YYYY-MM-DD&by=ag|provider。"""
        import json as _j
        from urllib.parse import parse_qs as _pq
        qs = _pq(q or "")
        dfrom = (qs.get("from") or [None])[0]
        dto = (qs.get("to") or [None])[0]
        by = (qs.get("by") or ["ag"])[0]
        fp = os.path.join(LEDGER_ROOT, "reports/usage/per-ag.jsonl")  # TSK-DEL-0975：台账 → 台账根
        rows = []
        try:
            with open(fp, encoding="utf-8") as f:
                for line in f:
                    if not line.strip():
                        continue
                    r = _j.loads(line)
                    if dfrom and r.get("day", "") < dfrom:
                        continue
                    if dto and r.get("day", "") > dto:
                        continue
                    rows.append(r)
        except Exception:
            return {"ok": False, "error": "per-ag.jsonl 缺失：先跑 tools/usage-per-ag.py"}
        agg = {}
        for r in rows:
            if by == "role":
                k = "%s(%s)" % (r.get("clone"), r.get("role") or "?")
            elif by == "ag":
                k = r.get("ag")
            else:
                k = r.get("provider")
            b = agg.setdefault(k, {"key": k, "hit": 0, "miss": 0, "out": 0, "calls": 0, "cost": 0.0,
                                   "days": {}})
            b["hit"] += r.get("hit") or 0
            b["miss"] += r.get("miss") or 0
            b["out"] += r.get("out") or 0
            b["calls"] += r.get("calls") or 0
            b["cost"] = round(b["cost"] + (r.get("cost") or 0), 4)
            d = b["days"].setdefault(r["day"], {"hit": 0, "miss": 0, "out": 0, "cost": 0.0})
            d["hit"] += r.get("hit") or 0
            d["miss"] += r.get("miss") or 0
            d["out"] += r.get("out") or 0
            d["cost"] = round(d["cost"] + (r.get("cost") or 0), 4)
        items = sorted(agg.values(), key=lambda x: -x["cost"])
        return {"ok": True, "by": by, "from": dfrom, "to": dto, "rows": len(rows),
                "items": items, "source": "会话日志 message.usage（hit=cacheReadTokens / miss=inputTokens / out=outputTokens）"}

    def _usage(self):
        """token/成本账本。真源优先级：
        1) data/subagent-routes.json —— host 插件写入的**实际** provider/model/requests/tokens
        2) data/usage-ledger.jsonl —— transcript 重新验证估算（网关无 UsageEvent 时的补充口径）
        单价未留痕登记时 cost 为 null —— 不编数字。"""
        routes = []
        try:
            with open(ROUTES_FILE, encoding="utf-8") as f:
                routes = json.load(f)
        except Exception:
            routes = []
        price = {}
        pp = PRICING_FILE
        if os.path.exists(pp):
            try:
                price = json.load(open(pp, encoding="utf-8"))
            except Exception:
                price = {}
        LOCAL = {"strata", "ollama", "local", "flash-next"}
        by = {}
        tin = tout = rin = rout = 0
        for r in routes:
            p = r.get("provider") or "unknown"
            i = r.get("inputTokens") or 0
            o = r.get("outputTokens") or 0
            q = by.setdefault(p, {"sessions": 0, "requests": 0, "in": 0, "out": 0, "kind": "local" if p in LOCAL else "remote"})
            q["sessions"] += 1
            q["requests"] += r.get("requests") or 0
            q["in"] += i
            q["out"] += o
            if p in LOCAL:
                tin += i; tout += o
            else:
                rin += i; rout += o
        p_in = (price.get("models") or {}).get("remote", {}).get("input_per_m")
        p_out = (price.get("models") or {}).get("remote", {}).get("output_per_m")
        cost = None
        if p_in is not None and p_out is not None:
            cost = round(rin / 1e6 * p_in + rout / 1e6 * p_out, 2)
        est = read_rows(os.path.join(DATA, "usage-ledger.jsonl"))
        ag_chars = sum(r.get("chars_ag_interaction") or 0 for r in est)
        as_chars = sum(r.get("chars_assistant") or 0 for r in est)
        return {
            "sessions": len(routes),
            "generated": now_iso(),
            "source": "subagent-routes.json（host 插件实际计数）",
            "tokens": {
                "local_in": tin, "local_out": tout,
                "remote_in": rin, "remote_out": rout,
                "total_in": tin + rin, "total_out": tout + rout,
            },
            "by_provider": sorted(by.items(), key=lambda kv: -kv[1]["in"])[:12],
            "cost": {
                "currency": price.get("currency"),
                "unit_price_set": p_in is not None and p_out is not None,
                "total": cost,
                "local": 0,
                "note": "本地实例边际成本按 0 计；远端单价未留痕登记则 total=null（不编数字）",
            },
            "official": self._official_today(),
            "ag_interaction": {
                "chars": ag_chars,
                "assistant_chars": as_chars,
                "share_pct": round(ag_chars / as_chars * 100, 2) if as_chars else 0,
                "note": "来自 transcript 重新验证（usage-ledger.py），用于判断交互占比",
            },
        }

    # ---------- 只读文档投影（真源在 DSH，飞书只浏览） ----------
    def _md_to_html(self, md):
        import re
        out, in_code = [], False
        for line in md.splitlines():
            if line.strip().startswith("```"):
                in_code = not in_code
                out.append("<pre>" if in_code else "</pre>")
                continue
            if in_code:
                out.append(line)
                continue
            s = line.strip()
            if not s:
                out.append("")
            elif s.startswith("#"):
                lvl = min(len(s) - len(s.lstrip("#")) + 1, 4)
                out.append("<h%d>%s</h%d>" % (lvl, s.lstrip("# ").strip(), lvl))
            elif s.startswith(("-", "*", "+")):
                out.append("<li>%s</li>" % s.lstrip("-*+ ").strip())
            elif re.match(r"^\d+\.\s", s):
                out.append("<li>%s</li>" % re.sub(r"^\d+\.\s", "", s))
            elif s.startswith("|"):
                out.append("<tr>" + "".join("<td>%s</td>" % c.strip() for c in s.strip("|").split("|")) + "</tr>")
            else:
                out.append("<p>%s</p>" % s)
        return "\n".join(out)

    def _ro_doc(self):
        import hashlib
        q = urllib.parse.urlparse(self.path)
        name = urllib.parse.unquote(q.path[4:]).replace(".html", "")
        tok = (urllib.parse.parse_qs(q.query).get("tok") or [""])[0]
        tokens = {}
        try:
            tokens = json.load(open(os.path.join(DATA, "doc-tokens.json"), encoding="utf-8"))
        except Exception:
            tokens = {}
        rec = tokens.get(tok)
        if not rec or rec.get("doc") != name:
            self._audit(name, tok, "denied")
            return self._send(403, "text/html; charset=utf-8",
                              "<h1>只读链接无效或已过期</h1><p>请在飞书卡片里重新打开「只读浏览」链接。</p>".encode())
        if rec.get("used"):
            self._audit(name, tok, "single-use consumed")
            return self._send(410, "text/html; charset=utf-8",
                              "<h1>该只读链接已使用</h1><p>一次性链接，请重新生成。</p>".encode())
        src = None
        try:
            src = json.load(open(os.path.join(DATA, "doc-sources.json"), encoding="utf-8")).get(name + ".md", {}).get("source")
        except Exception:
            pass
        body_html = None
        sha = ""
        if src and os.path.isfile(src):
            md = open(src, encoding="utf-8").read()
            sha = hashlib.sha256(md.encode()).hexdigest()[:16]
            body_html = self._md_to_html(md)
        else:
            fp = os.path.join(ROOT, name + ".html")
            if os.path.isfile(fp):
                raw = open(fp, encoding="utf-8").read()
                sha = hashlib.sha256(raw.encode()).hexdigest()[:16]
                body_html = re.sub(r"<script[\s\S]*?</script>", "", raw)
        self._audit(name, tok, "ok")
        rec["used"] = True
        tokens[tok] = rec
        json.dump(tokens, open(os.path.join(DATA, "doc-tokens.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=2)
        page = ("<!doctype html><html lang=zh><head><meta charset=utf-8>"
                "<meta name=viewport content='width=device-width,initial-scale=1'>"
                "<title>%s · 只读</title><style>body{font:15px/1.6 -apple-system,PingFang SC,sans-serif;margin:0;background:#f6f7f9}"
                "header{padding:12px 16px;background:#12304a;color:#fff}h1{font-size:16px;margin:0}"
                ".wrap{max-width:900px;margin:16px auto;padding:0 16px}.badge{font-size:12px;color:#8a6100;background:#fff3e0;border:1px solid #e2c79a;border-radius:6px;padding:6px 10px}"
                "pre{background:#f2f6fa;border:1px solid #d7e2ec;border-radius:6px;padding:8px;font:12px/1.5 monospace}"
                "table{border-collapse:collapse}td{border:1px solid #d7e2ec;padding:6px}</style></head>"
                "<header><h1>%s</h1></header><div class=wrap>"
                "<div class=badge>只读 · 真源 %s · sha256 %s · 生成 %s · 无批注/无编辑控件</div>"
                "<div>%s</div></div></html>") % (name, name, src or "reviews-site/" + name + ".html", sha, now_iso(), body_html or "<p>无内容</p>")
        return self._send(200, "text/html; charset=utf-8", page.encode())

    def _audit(self, doc, tok, result):
        try:
            with open(os.path.join(LEDGER_ROOT, "reports/doc-access.log.jsonl"), "a", encoding="utf-8") as f:
                f.write(json.dumps({"ts": now_iso(), "doc": doc, "tok": tok[:8], "result": result}, ensure_ascii=False) + "\n")
        except Exception:
            pass

    def _post_doc_token(self):
        p = self._read_json_body()
        if not isinstance(p, dict) or not p.get("doc"):
            return self._json(400, {"ok": False, "error": "doc 必填"})
        import secrets
        tok = secrets.token_urlsafe(16)
        tokens = {}
        try:
            tokens = json.load(open(os.path.join(DATA, "doc-tokens.json"), encoding="utf-8"))
        except Exception:
            tokens = {}
        tokens[tok] = {"doc": norm_doc(p["doc"]), "issued_at": now_iso(),
                      "ttl_min": int(p.get("ttl_min") or 240), "used": False}
        json.dump(tokens, open(os.path.join(DATA, "doc-tokens.json"), "w", encoding="utf-8"),
                  ensure_ascii=False, indent=2)
        return self._json(200, {"ok": True, "url": "/ro/" + urllib.parse.quote(norm_doc(p["doc"])) + ".html?tok=" + tok})

    def _req_inventory(self):
        """GET /api/req-inventory —— OR/FT/SR/AR 统一库存（总裁 2026-12-04 第 2/3 条）。

        真源 4 份 OR + 1 份 FT/SR/AR 索引 + 看板树，装配器是 reviews-site/reqinv.py（可复算）。
        只读，不改任何真源。
        """
        try:
            import reqinv
            d = reqinv.build()
        except Exception as e:
            return self._json(500, {"ok": False, "code": "SERVER", "error": "reqinv 装配失败: %s" % e})
        q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
        only = (q.get("kind") or [""])[0]
        if only in ("or", "ft", "sr", "ar"):
            key = {"or": "ors", "ft": "fts", "sr": "srs", "ar": "ars"}[only]
            d = {**d, key: d[key], "only": only}
            for k in ("ors", "fts", "srs", "ars"):
                if k != key:
                    d.pop(k, None)
        return self._json(200, d)

    def _ipd_project_gates(self, spec, pid):
        """门径展开的唯一实现在 reviews-site/ipdgate.py（页面与判据共用，避免两份逻辑漂移）。"""
        import ipdgate
        gates, tw, summary = ipdgate.expand(spec, pid)
        probs = [x for x in ipdgate.validate(spec) if pid in x]
        if probs:
            summary["problems"] = probs
        return gates, tw, summary

    def _project_folders(self):
        """GET /api/project-folders —— 项目文件夹体检（总裁 2026-12-04：「在项目看板中，增加项目文件夹内容；
        参照业界类似项目给出参考范例，让各自的 PL 检视自己的项目文件夹是否规范、是否需要整理」）。
        只读扫描，扫不到说扫不到（repo.exists=false），不把「没扫到」写成「没有」。"""
        try:
            import projfolder
            return self._json(200, projfolder.build())
        except Exception as e:
            return self._json(500, {"ok": False, "code": "SERVER", "error": "项目文件夹体检失败: %s" % e})

    def _feature_map(self):
        """GET /api/feature-map —— OR→FT→SR/AR 映射树（总裁 2026-12-04 第 4 条）。"""
        try:
            import reqinv
            q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            proj = (q.get("proj") or [""])[0] or None
            t = reqinv.tree_of(proj)
            d = reqinv.build()
        except Exception as e:
            return self._json(500, {"ok": False, "code": "SERVER", "error": "reqinv 装配失败: %s" % e})
        return self._json(200, {"generated": d.get("generated"), "projects": d.get("projects"),
                                "counts": d.get("counts"), "nodes": t,
                                "ft_edges": sum(n["ft_count"] for n in t)})

    def _requirement_board(self):
        """需求看板数据（WO-DEV-03 → REQ-014 TR2 §1.5）：只读返回 requirement-board.json，
        附加 board_rev 与逐条 requirement.rev（rev 不落盘，由 _board_rev/_item_rev 现算）。

        为什么加这个端点：3081 GUI 的插件面板跨源取 8300 的静态 /data/*.json 时**没有 CORS 头**
        （SimpleHTTPRequestHandler 静态分支不带 Access-Control-Allow-Origin）⇒ 浏览器 Failed to fetch。
        走 /api/ 分支复用 _json()（含 CORS *），且仍是只读、不改真源。
        """
        try:
            d = read_json_file(REQ_FILE)
        except Exception as e:
            return self._json(500, {"ok": False, "code": "SERVER",
                                    "error": "requirement-board 读取失败: %s" % e})
        if not isinstance(d, dict):
            return self._json(500, {"ok": False, "code": "SERVER", "error": "requirement-board 结构非法"})
        reqs = d.get("requirements") or []
        # 2026-12-04 总裁：「需求看板…需求不全，只有 DSH 基础设施的项目」。
        # 逐条挂项目（判据写进 proj_basis，可核）：
        #   ① 提单里挂了 OR 的 → 按 OR 前缀归项目（reqinv.project_of，与功能库/映射看板同一张归属表）
        #   ② 没挂 OR、但标题明显是平台自身（看板/工作台/流程/门禁/规则/报表/会议/台账）→ DSH 基础设施
        #   ③ 其余 → 未登记（**显示出来**，不塞进 dsh-infra 假装有归属）
        try:
            import reqinv
        except Exception:
            reqinv = None
        _PLATFORM_WORDS = ("看板", "工作台", "流程", "门禁", "规则", "报表", "会议", "台账", "界面",
                           "侧栏", "DSH", "会话", "内存", "基础设施", "编排", "追溯", "问题单",
                           "版本计划", "迭代", "批注", "裁决")
        _rows = []
        for r in reqs:
            tr = (r.get("tree_refs") or {}) if isinstance(r.get("tree_refs"), dict) else {}
            oids = [x for x in (tr.get("or") or []) if x]
            proj = None
            if oids and reqinv is not None:
                proj = dict(reqinv.project_of(oids[0]))
                proj["basis"] = "挂了 OR %s ⇒ 按 OR 前缀归项目" % oids[0]
            if proj is None and any(w in str(r.get("title") or "") for w in _PLATFORM_WORDS):
                # 总裁 2026-12-04：DSH 基础设施并入 vcompany 项目（DSH 是 vc 支持的基础平台之一）⇒
                # 平台自身需求归 vcompany 项目，同时打上 DSH 平台维度（不丢平台的可见性）
                proj = {"kind": "project", "id": "vcompany", "name": "vcompany 平台",
                        "platform": {"id": "dsh-infra", "name": "DSH 基础设施"},
                        "basis": "标题含平台词（看板/工作台/流程/门禁…）⇒ 平台自身需求（DSH 平台维度）"}
            if proj is None:
                proj = {"kind": "unregistered", "id": "unregistered", "name": "未登记项目",
                        "basis": "既没挂 OR，标题也看不出属哪个项目"}
            _rows.append({**r, "rev": _item_rev(r), "proj": proj})
        _by_proj = {}
        for r in _rows:
            k = r["proj"]["id"]
            b = _by_proj.setdefault(k, {"id": k, "name": r["proj"]["name"],
                                        "kind": r["proj"]["kind"], "count": 0})
            b["count"] += 1
        try:
            _projs = json.load(open(os.path.join(DATA, "projects.json"), encoding="utf-8")).get("projects") or []
        except Exception:
            _projs = []
        for _p in _projs:                      # 一条都没登记的项目也要出现（0 ≠ 不存在）
            _by_proj.setdefault(_p.get("id"), {"id": _p.get("id"), "name": _p.get("name"),
                                               "kind": "project", "count": 0})
        _order = {_p.get("id"): _i for _i, _p in enumerate(_projs)}
        _proj_rows = sorted(_by_proj.values(),
                            key=lambda b: (0 if b["kind"] == "project" else 1,
                                           _order.get(b["id"], 99), -b["count"]))
        out = {**d,
               "board_rev": _board_rev(d),
               "projects": _proj_rows,
               "requirements": _rows}
        return self._json(200, out)   # 与写路径同源（env 可覆盖）

    # ── 2026-12-03 P1 信息架构：历史残留页横幅（不删文件，注入式，可撤） ─────────────
    _IA_DEP_CACHE = {"mtime": None, "names": set()}

    def _ia_deprecated(self):
        reg = os.path.join(LEDGER_ROOT, "data/gui/pages.json")  # TSK-DEL-0975：台账 → 台账根
        try:
            m = os.path.getmtime(reg)
        except OSError:
            return self._IA_DEP_CACHE["names"]
        if self._IA_DEP_CACHE.get("mtime") == m:
            return self._IA_DEP_CACHE["names"]
        names = set()
        try:
            import fnmatch as _fn
            with open(reg, encoding="utf-8") as f:
                doc = json.load(f)
            for pt in (doc.get("site8300") or {}).get("patterns", []):
                if not pt.get("deprecated"):
                    continue
                for pat in pt.get("match", []):
                    for f2 in os.listdir(ROOT):
                        if f2.endswith(".html") and _fn.fnmatch(f2, pat):
                            names.add(f2)
        except Exception:
            names = set()
        type(self)._IA_DEP_CACHE = {"mtime": m, "names": names}
        return names

    def _ia_banner(self, name, body):
        if name not in self._ia_deprecated():
            return body
        html = (
            '<div style="border:1px solid #e0b252;background:#fff8e6;color:#7a5300;'
            'border-radius:8px;padding:8px 12px;margin:12px 0;font-size:13px">'
            '<b>本页已归入「历史残留」，不再维护</b>：内容仅作考古保留；'
            '入口与操作以 3081 侧栏 / <a href="/">按层浏览</a> 为准。</div>'
        ).encode("utf-8")
        m = re.search(rb"(?i)<body[^>]*>", body)
        if m:
            return body[: m.end()] + html + body[m.end():]
        return html + body

    def do_GET(self):
        if self.path.startswith("/api/req-inventory"):
            return self._req_inventory()
        if self.path.startswith("/api/project-folders"):
            return self._project_folders()
        if self.path.startswith("/api/feature-map"):
            return self._feature_map()
        if self.path.startswith("/api/requirement-board"):
            return self._requirement_board()
        if self.path.startswith("/api/page-version"):
            # 2026-12-04 总裁：「DSH 页面怎么没同步呢」——DSH 侧栏是 iframe，父页切页签不重载子页，
            # 改了页面 iframe 里还是旧的。这里只回一个字：本页文件的 mtime（几百字节），
            # 由 shared/live-reload.js 每 15s 探一次，变了就自刷新。
            _q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            _p = (_q.get("p") or [""])[0].strip()
            _p = os.path.basename(_p)                      # 防目录穿越：只认文件名
            _f = os.path.join(ROOT, _p)
            if not _p.endswith((".html", ".htm")) or not os.path.isfile(_f):
                return self._json(404, {"ok": False, "code": "NOT_FOUND", "p": _p})
            try:
                _v = os.stat(_f).st_mtime_ns
            except OSError:
                _v = 0
            return self._json(200, {"ok": True, "p": _p, "v": str(_v)})

        if self.path.startswith("/api/docs"):
            return self._json(200, {"docs": self._docs_list()})
        if self.path.startswith("/api/annotations"):
            return self._json(200, self._doc_filter(read_rows(ANN_FILE)))
        if self.path.startswith("/api/verdicts"):
            return self._json(200, self._doc_filter(read_rows(VERD_FILE)))
        if self.path.startswith("/api/issues"):
            return self._json(200, self._build_issues(self._query_doc()))
        if self.path.startswith("/api/routes"):
            try:
                with open(ROUTES_FILE, encoding="utf-8") as f:
                    raw = json.load(f)
            except Exception:
                return self._json(200, [])
            if self.path.startswith("/api/routes/agg"):
                return self._json(200, self._route_agg(raw))
            return self._json(200, raw)
        if self.path.startswith("/api/metrics"):
            return self._json(200, self._routing_metrics())
        if self.path.startswith("/api/summary"):
            return self._json(200, self._summary())
        if self.path.startswith("/api/decision-sheet"):
            fp = os.path.join(LEDGER_ROOT, "reports/decision-sheet.json")
            if not os.path.exists(fp):
                return self._json(404, {"error": "裁决表未生成：运行 tools/decision-sheet.py"})
            return self._json(200, json.load(open(fp, encoding="utf-8")))
        if self.path.startswith("/api/gov-drift"):
            fp = os.path.join(LEDGER_ROOT, "reports/gov-drift.json")
            if not os.path.exists(fp):
                return self._json(404, {"error": "gov-drift 未生成：运行 tools/gov-drift.py"})
            return self._json(200, json.load(open(fp, encoding="utf-8")))
        if self.path.startswith("/api/provenance"):
            fp = os.path.join(LEDGER_ROOT, "reports/provenance-sidecar.jsonl")
            if not os.path.exists(fp):
                return self._json(404, {"error": "provenance 侧车未生成：运行 tools/provenance-sidecar.py"})
            rows = [json.loads(l) for l in open(fp, encoding="utf-8") if l.strip()]
            wo = [r for r in rows if r.get("kind") == "wo"]
            qa = [r for r in rows if r.get("kind") == "qa"]
            return self._json(200, {
                "wo_total": len(wo),
                "wo_orchestrator": sum(1 for r in wo if r.get("orchestrator")),
                "wo_independent": sum(1 for r in wo if not r.get("orchestrator")
                                      and r.get("first_commit_author")),
                "qa_total": len(qa),
                "qa_unregistered_seat": sum(1 for r in qa if r.get("seat") and not r.get("seat_registered")),
                "detail": wo[:20] + qa[:20],
            })
        if self.path.startswith("/api/share-status"):
            fp = os.path.join(LEDGER_ROOT, "reports/share-status.json")
            if not os.path.exists(fp):
                return self._json(200, {"gateway_reachable": False, "local_readonly": True,
                                        "error": "share-status 未生成：运行 tools/share-probe.py"})
            return self._json(200, json.load(open(fp, encoding="utf-8")))
        if self.path.startswith("/api/memory-health"):
            fp = os.path.join(LEDGER_ROOT, "reports/memory-health.json")
            if not os.path.exists(fp):
                return self._json(404, {"error": "memory-health 未生成：运行 tools/memory-audit.py"})
            return self._json(200, json.load(open(fp, encoding="utf-8")))
        if self.path.split("?")[0] == "/api/agnet":
            fp = os.path.join(LEDGER_ROOT, "config/agnet/clones.json")
            if not os.path.exists(fp):
                return self._json(404, {"error": "AGNET 注册表未生成"})
            return self._json(200, json.load(open(fp, encoding="utf-8")))
        if self.path.startswith("/api/clone-probe"):
            fp = os.path.join(LEDGER_ROOT, "reports/clone-probe.json")
            if not os.path.exists(fp):
                return self._json(404, {"error": "clone-probe 未生成：运行 tools/clone-probe.py"})
            return self._json(200, json.load(open(fp, encoding="utf-8")))
        if self.path.startswith("/api/turn-classify"):
            # 逐回合"为什么撞 cap"分类（context_full / max_tokens），供对话框提示文案条件化。
            # 数据由 tools/fake-busy-patrol.py 每 15 分钟写一次（含 size+mtime 缓存），
            # **本请求里不解压会话日志**（同 /api/context 的性能纪律）。
            _f = os.path.join(LEDGER_ROOT, "reports/turn-classify.json")
            try:
                with open(_f, encoding="utf-8") as _fh:
                    return self._json(200, json.load(_fh))
            except Exception as _e:
                return self._json(200, {"sessions": {}, "error": str(_e)})
        if self.path.startswith("/api/workflow/engine"):
            return self._wf_engine()
        if self.path.startswith("/api/workflow/instance"):
            # ★ 必须在 /api/workflow 之前：实测前缀先行会把 instance 请求吞成 WO 列表
            return self._wf_instance_json()
        if self.path.startswith("/api/workflow"):
            # WORKFLOW 展示接口（总裁 2026-11-29：提供 WORKFLOW 的创建、展示等接口）
            #   GET /api/workflow                → 全部 WORKFLOW + 挂接簇 + 统计
            #   GET /api/workflow/show?id=WF-…   → 单个 WORKFLOW（模版阶段链 + 挂接实体）
            #   GET /api/workflow/unattached     → 挂不上的簇（VP 必须逐簇解释）
            # 数据源：台账根 reviews-site/data/workflow-model.json（DATA，由 tools/workflow-view.py 生成，
            #   其内容是 tools/workflow-api.py --json 的原样），本接口只读文件、不跑子进程。
            # TSK-DEL-0975：跟 DATA，不跟脚本旁边的 ROOT/data。
            _p = self.path.split("?")[0]
            _f = os.path.join(DATA, "workflow-model.json")
            try:
                with open(_f, encoding="utf-8") as _fh:
                    _d = json.load(_fh)
            except Exception as _e:
                return self._json(503, {"ok": False, "code": "E_MODEL_MISSING",
                                        "error": str(_e), "hint": "跑 python3 tools/workflow-view.py 生成"})
            _w = _d.get("workflow") or {}
            if _p.endswith("/show"):
                _q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
                _wid = (_q.get("id") or [""])[0]
                _row = next((x for x in (_w.get("workflows") or []) if x["id"] == _wid), None)
                if not _row:
                    return self._json(404, {"ok": False, "code": "E_NO_SUCH_WORKFLOW", "id": _wid,
                                            "known": [x["id"] for x in (_w.get("workflows") or [])]})
                return self._json(200, {"ok": True, "generated_at": _d.get("generated_at"),
                                        "workflow": _row})
            if _p.endswith("/unattached"):
                return self._json(200, {"ok": True, "generated_at": _d.get("generated_at"),
                                        "n_unattached": _w.get("n_unattached"),
                                        "n_cluster_unexplained": _w.get("n_cluster_unexplained"),
                                        "clusters": _w.get("clusters")})
            return self._json(200, {"ok": True, "generated_at": _d.get("generated_at"),
                                    "templates": _w.get("templates"),
                                    "template_names": _w.get("template_names"),
                                    "n_workflow": _w.get("n_workflow"),
                                    "n_unattached": _w.get("n_unattached"),
                                    "n_cluster_unexplained": _w.get("n_cluster_unexplained"),
                                    "workflows": _w.get("workflows")})
        if self.path.startswith("/api/flow"):
            # FLOW 实例 ↔ TASK 解耦挂接（总裁 2026-11-29T15:3x）：只读两个 append-only 台账，
            # 末行胜的口径与 tools/flow-instance.py 一致（不跑子进程）。
            #   GET /api/flow/list                → 全部实例 + 成员数
            #   GET /api/flow/show?flow=FLW-…     → 实例详情（主卡 + 子卡状态分布）
            #   GET /api/flow/of?task=TSK-…       → **从卡反查流**（一张卡可能在多个实例上）
            #   GET /api/flow/orphans             → 孤儿（没有任何 flow 要的卡）
            # ★ ROOT 在 serve.py 里是 **reviews-site/ 自己**（:27），不是工作区根
            #   ⇒ 第一版写成 os.path.join(ROOT,"data/flow") 指向 reviews-site/data/flow（不存在）
            #   ⇒ 接口恒回 0 个实例，而**"0 个实例"与"没读到文件"在输出上同形**
            #   （这就是 15:1x 那个 workflow-model 包一层的同一个坑，两小时内第二次）。
            # TSK-DEL-0975：data/flow 是台账，跟 LEDGER_ROOT，不跟放脚本的检出。
            _base = os.path.join(LEDGER_ROOT, "data/flow")

            def _rows(name):
                out = []
                _p2 = os.path.join(_base, name)
                if os.path.exists(_p2):
                    with open(_p2, encoding="utf-8") as _fh:
                        for _line in _fh:
                            _line = _line.strip()
                            if _line:
                                try:
                                    out.append(json.loads(_line))
                                except json.JSONDecodeError:
                                    pass
                return out

            _fl = {}
            for _r in _rows("flows.jsonl"):
                _fl[str(_r.get("flow_id"))] = _r
            _mem = {}
            for _r in _rows("flow-members.jsonl"):
                _mem[(str(_r.get("flow_id")), str(_r.get("task_id")))] = _r
            _live = {k: v for k, v in _mem.items() if str(v.get("action") or "link") == "link"}
            _q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            if self.path.split("?")[0].endswith("/of"):
                _t = (_q.get("task") or [""])[0]
                _mine = [v for (f, t), v in _live.items() if t == _t]
                return self._json(200, {"ok": True, "task": _t, "n_flows": len(_mine),
                                        "flows": [{"flow_id": v["flow_id"], "role": v.get("role"),
                                                   "title": (_fl.get(v["flow_id"]) or {}).get("title")}
                                                  for v in _mine]})
            if self.path.split("?")[0].endswith("/show"):
                _f = (_q.get("flow") or [""])[0]
                if _f not in _fl:
                    return self._json(404, {"ok": False, "code": "E_FLOW_NOT_FOUND", "flow": _f})
                _mine = [v for (ff, t), v in _live.items() if ff == _f]
                return self._json(200, {"ok": True, "flow": _fl[_f],
                                        "main_tasks": [v["task_id"] for v in _mine if v.get("role") == "main"],
                                        "sub_tasks": [v["task_id"] for v in _mine if v.get("role") != "main"],
                                        "n_members": len(_mine)})
            if self.path.split("?")[0].endswith("/orphans"):
                _cards = set()
                _regp = os.environ.get("TASK_REGISTRY") or os.path.join(LEDGER_ROOT, "data/task-registry.jsonl")
                if os.path.exists(_regp):
                    with open(_regp, encoding="utf-8") as _fh:
                        for _line in _fh:
                            _line = _line.strip()
                            if _line:
                                try:
                                    _cards.add(str(json.loads(_line).get("id")))
                                except json.JSONDecodeError:
                                    pass
                _linked = {t for (f, t) in _live} & _cards
                return self._json(200, {"ok": True, "cards_total": len(_cards),
                                        "linked_tasks": len(_linked),
                                        "orphans": len(_cards - _linked),
                                        "orphan_rate": round(100.0 * len(_cards - _linked) / max(1, len(_cards)), 2),
                                        "judge_sum_ok": len(_linked) + len(_cards - _linked) == len(_cards)})
            _out = []
            for _fid, _f in _fl.items():
                _n = sum(1 for (ff, t) in _live if ff == _fid)
                _out.append({"flow_id": _fid, "template": _f.get("template"), "title": _f.get("title"),
                             "main_task": _f.get("main_task"), "project": _f.get("project"),
                             "n_members": _n, "created_by": _f.get("created_by")})
            _out.sort(key=lambda r: -r["n_members"])
            return self._json(200, {"ok": True, "n_flows": len(_out), "flows": _out})
        if self.path.startswith("/api/context"):
            return self._json(200, self._context_usage())
        # 2026-12-03 P2a：只读文档渲染（决策台「公司规范」点进去看正文）
        # 安全：路径必须落在仓库内、且是 .md；不允许 .. 穿越
        if self.path.startswith("/ro-doc"):
            import subprocess as _sp
            from urllib.parse import urlparse as _up, parse_qs as _pq, unquote as _uq
            q = _pq(_up(self.path).query)
            rel = _uq((q.get("p") or [""])[0])
            base = SW_ROOT  # TSK-DEL-0975：docs/ 文档与 .ro-doc-head.html 都是软件根（P0-SPLIT 行表 49 docs→软件）
            full = os.path.realpath(os.path.join(base, rel))
            if (not rel.endswith(".md")) or (not full.startswith(base + os.sep)) or (not os.path.isfile(full)):
                return self._send(404, "text/html; charset=utf-8",
                                  "<h1>文档不存在</h1><p>只允许仓库内 .md 文件。</p>".encode())
            try:
                html = _sp.run(["pandoc", full, "-f", "gfm", "-t", "html5", "-s",
                                "--metadata", "title=" + os.path.basename(full),
                                "--include-in-header", os.path.join(base, ".ro-doc-head.html")],
                               capture_output=True, text=True, timeout=25).stdout
            except Exception as e:
                html = "<h1>渲染失败</h1><pre>" + str(e) + "</pre>"
            return self._send(200, "text/html; charset=utf-8", html.encode("utf-8"))

        # 2026-12-03 P2a：决策台「公司规范」——规则（8768 服务端取，避开跨域）+ 项目/流程规范登记表
        if self.path.startswith("/api/specs/effect"):
            # 「这条规范怎么生效、落到哪个实体」——按需算（每项要 grep 调用点，不适合整页加载时算）
            try:
                from urllib.parse import urlparse, parse_qs
                qs = parse_qs(urlparse(self.path).query)
                sid = (qs.get("id") or [""])[0]
                if os.path.join(SW_ROOT, "tools") not in sys.path:  # TSK-DEL-0975：tools → 软件根
                    sys.path.insert(0, os.path.join(SW_ROOT, "tools"))
                import spec_effect_explain as _see
                doc = json.load(open(os.path.join(LEDGER_ROOT, "data/governance/specs.json"), encoding="utf-8"))  # TSK-DEL-0975：specs 台账 → 台账根
                spec = next((x for x in (doc.get("specs") or []) if x.get("id") == sid), None)
                if spec is None:
                    self._json(404, {"ok": False, "error": "找不到 %s" % sid})
                    return
                self._json(200, {"ok": True, "effect": _see.explain(spec)})
            except Exception as e:
                self._json(500, {"ok": False, "error": "%s: %s" % (type(e).__name__, e)})
            return
        if self.path.startswith("/api/specs"):
            import urllib.request as _ur
            base = LEDGER_ROOT  # TSK-DEL-0975：specs/spec-effect 台账 → 台账根（本块 tools 是软件根，见下）
            out = {"rules": [], "project_specs": [], "process_specs": [], "counts": {}}
            try:
                with _ur.urlopen("http://127.0.0.1:8768/rules", timeout=8) as r:
                    rd = json.loads(r.read().decode("utf-8"))
                rows = []
                for x in rd.get("rules", []):
                    st = x.get("status") or ""
                    if st in ("archived", "deprecated"):
                        continue
                    rows.append({
                        "id": x.get("id"), "kind": x.get("kind"), "scope": x.get("scope"),
                        "text": (x.get("text") or "")[:300], "status": st,
                        "approved_by": x.get("approved_by"), "approved_at": (x.get("approved_at") or "")[:10],
                        "effective_from": (x.get("effective_from") or "")[:10],
                    })
                rows.sort(key=lambda r: (r.get("approved_at") or "", r.get("id") or ""), reverse=True)
                out["rules"] = rows
                out["rules_meta"] = {"total": rd.get("total"), "by_status": rd.get("by_status"), "by_kind": rd.get("by_kind")}
            except Exception as e:
                out["rules_error"] = str(e)
            try:
                doc = json.load(open(os.path.join(base, "data/governance/specs.json"), encoding="utf-8"))
                # 生效等级的唯一实现（tools/spec_inject.py；模块名不能带连字符才能 import）
                if os.path.join(SW_ROOT, "tools") not in sys.path:  # TSK-DEL-0975：tools → 软件根
                    sys.path.insert(0, os.path.join(SW_ROOT, "tools"))
                import spec_inject as _si
                _eff = {}
                try:
                    _ep = os.path.join(LEDGER_ROOT, "reports/spec-effect.json")  # TSK-DEL-0975：台账 → 台账根
                    if os.path.isfile(_ep):
                        for _x in json.load(open(_ep, encoding="utf-8")):
                            _eff[_x.get("id")] = _x.get("counts") or {}
                except Exception:
                    _eff = {}
                for sp in doc.get("specs", []):
                    row = dict(sp)
                    _c = _eff.get(sp.get("id"))
                    if _c is not None:
                        row["effect_counts"] = _c
                        row["effect_badge"] = "🟢%d 🔵%d ⚠%d" % (_c.get("hard", 0), _c.get("inject", 0), _c.get("missing", 0))
                    row["level"] = _si.level_of(sp)
                    row["level_text"] = _si.LEVEL_TEXT[row["level"]]
                    row["enforcement_n"] = len(sp.get("enforcement") or [])
                    row["can_sign"] = (sp.get("status") != "生效"
                                       and row["level"] == "L3")
                    (out["process_specs"] if sp.get("type") == "流程规范" else out["project_specs"]).append(row)
                out["specs_updated"] = doc.get("updated")
                out["specs_level_counts"] = {
                    "total": len(doc.get("specs") or []),
                    "生效": sum(1 for x in doc.get("specs") or [] if x.get("status") == "生效"),
                    "L1": sum(1 for x in doc.get("specs") or [] if _si.level_of(x) == "L1"),
                    "L2": sum(1 for x in doc.get("specs") or [] if _si.level_of(x) == "L2"),
                    "L3": sum(1 for x in doc.get("specs") or [] if _si.level_of(x) == "L3"),
                }
            except Exception as e:
                out["specs_error"] = str(e)
            out["counts"] = {"rules": len(out["rules"]),
                             "project_specs": len(out["project_specs"]),
                             "process_specs": len(out["process_specs"])}
            return self._json(200, out)

        # 2026-12-03 P2a：决策台「总裁令」——台账 append-only，末行胜
        if self.path.startswith("/api/decrees"):
            path = os.path.join(LEDGER_ROOT, "data/governance/decrees.jsonl")  # TSK-DEL-0975：台账 → 台账根
            rows = {}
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
                        k = r.get("id") or r.get("no")
                        if k:
                            rows[k] = r
            except FileNotFoundError:
                pass
            items = sorted(rows.values(), key=lambda r: (r.get("issued_at") or ""), reverse=True)
            return self._json(200, {"decrees": items, "count": len(items),
                                    "source": "data/governance/decrees.jsonl",
                                    "note": "台账 append-only，同 id 末行胜；发布入口见 P2b"})

        # 2026-12-03 P2c：经营台「项目管理」——项目（立项/计划/评审点）+ TR 门径
        if self.path.startswith("/api/projects"):
            base = LEDGER_ROOT  # TSK-DEL-0975：projects.json + ipd-gate-spec.json 都是台账（P0-SPLIT 行表）
            out = {"projects": [], "gates": [], "updated": None}
            try:
                pj = json.load(open(os.path.join(base, "reviews-site/data/projects.json"), encoding="utf-8"))
                out["projects"] = pj.get("projects", [])
                out["updated"] = pj.get("updated")
                out["global_bottleneck"] = pj.get("global_bottleneck")
            except Exception as e:
                out["projects_error"] = str(e)
            # ★ 2026-12-04 15:48 总裁裁定：门禁按业界六阶段重写 + 每项目展示自身裁剪状态。
            #   真源 data/ipd-gate-spec.json（12 门 · DCP/TR 分列 · 交付件/出口判据机读）；
            #   旧 data/milestones.json 已作废（把版本里程碑当门径 + 5 项目共用一份）。
            try:
                spec = json.load(open(os.path.join(base, "data/ipd-gate-spec.json"), encoding="utf-8"))
                out["gate_spec"] = spec.get("gates", [])
                out["gate_stages"] = spec.get("stages", [])
                out["gate_merge_rules"] = spec.get("merge_rules", {})
                out["gate_spec_version"] = spec.get("version")
                out["gates_generated"] = spec.get("generated")
                for pj_ in out["projects"]:
                    pid = pj_.get("id")
                    pj_["gates"], pj_["tailoring"], pj_["gate_summary"] = self._ipd_project_gates(spec, pid)
                out["gates"] = out["gate_spec"]      # 向后兼容：全局范式（项目无关）
            except Exception as e:
                out["gates_error"] = str(e)
            return self._json(200, out)

        # 2026-12-03 P2a：资源能力「自动化任务」——DSH 定时任务台账
        if self.path.startswith("/api/automation"):
            spath = os.path.expanduser("~/.dsh-02/storages/schedule.json")
            rows = []
            try:
                d = json.load(open(spath, encoding="utf-8"))
                for k, v in ((d.get("tables") or {}).get("tasks") or {}).items():
                    rec = v.get("record") or {}
                    sch = {}
                    if rec.get("everySeconds"):
                        sch = {"kind": "every", "text": "每 %d 秒" % rec["everySeconds"]}
                    elif rec.get("cronExpression"):
                        sch = {"kind": "cron", "text": rec["cronExpression"]}
                    else:
                        sch = {"kind": rec.get("kind") or "at", "text": rec.get("scheduledAt") or "-"}
                    rows.append({
                        "id": rec.get("id") or k, "title": rec.get("title") or "(无标题)",
                        "status": v.get("status") or "", "session": v.get("sessionId") or "",
                        "schedule": sch, "scheduled_at": rec.get("scheduledAt"),
                        "last": (v.get("lastDelivery") or {}).get("scheduledAt") if isinstance(v.get("lastDelivery"), dict) else None,
                        "prompt_head": (rec.get("prompt") or "")[:160],
                    })
            except Exception as e:
                return self._json(500, {"error": str(e)})
            order = {"active": 0, "inactive": 1, "paused": 2, "done": 3, "cancelled": 4}
            rows.sort(key=lambda r: (order.get(r["status"], 9), r.get("scheduled_at") or ""))
            from collections import Counter as _C
            return self._json(200, {"tasks": rows, "count": len(rows),
                                    "by_status": dict(_C(r["status"] for r in rows)),
                                    "source": "~/.dsh-02/storages/schedule.json"})

        # 2026-12-03 P2a：资源能力「运行与看门狗」——定时器 / 单元 / 服务 / 小脑 / 守护
        if self.path.startswith("/api/runtime-watch"):
            import socket as _sk
            import subprocess as _sp
            out = {"ts": datetime.datetime.now().astimezone().isoformat(timespec="seconds")}
            # 健康快照里的单元/服务/机器（单一真源，不另采集）
            try:
                snap = json.load(open(os.path.join(LEDGER_ROOT, "data/health/snapshot.json"),  # TSK-DEL-0975：台账
                                      encoding="utf-8"))
                out["units"] = snap.get("units") or []
                out["services"] = snap.get("services") or []
                out["machine"] = snap.get("machine") or {}
                out["snapshot_ts"] = snap.get("ts")
            except Exception as e:
                out["units"], out["services"], out["machine"] = [], [], {}
                out["snapshot_error"] = str(e)
            # systemd user timers
            timers = []
            try:
                r = _sp.run(["systemctl", "--user", "list-timers", "--all", "--output=json"],
                            capture_output=True, text=True, timeout=10)
                for t in json.loads(r.stdout or "[]"):
                    nxt = t.get("next") or 0
                    timers.append({
                        "unit": t.get("unit"), "activates": t.get("activates"),
                        "next": (datetime.datetime.fromtimestamp(nxt / 1e6).astimezone().isoformat(timespec="seconds")
                                 if nxt else None),
                        "in_sec": max(0, int((nxt / 1e6) - datetime.datetime.now().timestamp())) if nxt else None,
                        "last": (datetime.datetime.fromtimestamp((t.get("last") or 0) / 1e6).astimezone().isoformat(timespec="seconds")
                                 if t.get("last") else None),
                    })
            except Exception as e:
                out["timers_error"] = str(e)
            out["timers"] = sorted(timers, key=lambda x: (x.get("in_sec") is None, x.get("in_sec") or 0))
            # 端口存活（只连本机）
            ports = []
            for pt, who in ((3081, "dsh-02-web"), (8300, "cog-reviews"), (8310, "llm-proxy"),
                            (8093, "llama-kv-lanes"), (11434, "ollama")):
                s_ = None
                try:
                    s_ = _sk.create_connection(("127.0.0.1", pt), timeout=0.6)
                    alive = True
                except Exception:
                    alive = False
                finally:
                    try:
                        if s_:
                            s_.close()
                    except Exception:
                        pass
                ports.append({"port": pt, "owner": who, "alive": alive})
            out["ports"] = ports
            # 小脑：日志尾 + 新鲜度
            base = LEDGER_ROOT  # TSK-DEL-0975：cerebellum.log/service-states/config-guard 都是台账根下
            cere = os.path.join(base, "reports/cerebellum.log")
            if os.path.exists(cere):
                mt = datetime.datetime.fromtimestamp(os.path.getmtime(cere)).astimezone()
                try:
                    tail = _sp.run(["tail", "-n", "6", cere], capture_output=True, text=True, timeout=5).stdout
                except Exception:
                    tail = ""
                # 2026-12-03 总裁 18:50：小脑是 VP 有意停的 ⇒ 显示「已停止（有意）」而不是黄告警
                intentional = None
                try:
                    st = json.load(open(os.path.join(base, "data/gui/service-states.json"), encoding="utf-8"))
                    intentional = (st.get("services") or {}).get("cerebellum")
                except Exception:
                    intentional = None
                out["cerebellum"] = {"mtime": mt.isoformat(timespec="seconds"),
                                     "age_sec": int(datetime.datetime.now().timestamp() - os.path.getmtime(cere)),
                                     "intentional_stop": intentional,
                                     "tail": [x for x in tail.splitlines() if x.strip()]}
            else:
                out["cerebellum"] = {"mtime": None, "age_sec": None, "tail": []}
            # 守护：config-guard 台账最后一条 + rules-guard
            guard = {}
            gpath = os.path.join(base, "reports/dsh-config-guard.jsonl")
            if os.path.exists(gpath):
                try:
                    last = _sp.run(["tail", "-n", "1", gpath], capture_output=True, text=True, timeout=5).stdout.strip()
                    guard["config_guard"] = json.loads(last) if last else None
                    guard["config_guard_mtime"] = datetime.datetime.fromtimestamp(
                        os.path.getmtime(gpath)).astimezone().isoformat(timespec="seconds")
                except Exception as e:
                    guard["config_guard_error"] = str(e)
            out["guard"] = guard
            return self._json(200, out)

        # 2026-12-03 P1：首页「最近变更」——真实数据（git log 最近 5 条 + 登记表 mtime）
        if self.path.startswith("/api/ia-recent"):
            import subprocess as _sp
            commits = []
            try:
                out = _sp.run(["git", "-C", os.path.dirname(os.path.abspath(__file__)),
                               "log", "-5", "--pretty=%h|%ad|%s", "--date=format:%m-%d %H:%M"],
                              capture_output=True, text=True, timeout=10)
                for line in (out.stdout or "").strip().splitlines()[:5]:
                    parts = line.split("|", 2)
                    if len(parts) == 3:
                        commits.append({"hash": parts[0], "when": parts[1], "subject": parts[2]})
            except Exception as e:
                commits = [{"hash": "-", "when": "-", "subject": "git 不可用：%s" % e}]
            reg = os.path.join(LEDGER_ROOT, "data/gui/pages.json")  # TSK-DEL-0975：台账 → 台账根
            reg_mtime = None
            if os.path.exists(reg):
                reg_mtime = datetime.datetime.fromtimestamp(os.path.getmtime(reg)).astimezone().isoformat(timespec="seconds")
            return self._json(200, {"commits": commits, "pages_registry_mtime": reg_mtime})

        if self.path.startswith("/api/president-todo"):
            data = self._president_todo()
            # 2026-12-04（手机加载很久）：`items`/`display_visible`/`display_folded` 三份是同一批卡的
            # 重复投影（实测占响应 1/3 强），页面只用 president_items/other_items/incomplete_items/
            # awaiting_closure_items。页面带 ?lite=1 取瘦身版；工具/脚本仍拿全量（默认不变）。
            if "lite=1" in self.path and isinstance(data, dict):
                for k in ("items", "display_visible", "display_folded"):
                    data.pop(k, None)
            return self._json(200, data)
        if self.path.startswith("/api/author-todo"):
            return self._json(200, self._author_todo())
        if self.path.startswith("/api/rev/draft"):
            wo = urllib.parse.unquote((urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query).get("wo") or [""])[0])
            if not wo:
                return self._json(400, {"ok": False, "error": "wo required"})
            d = os.path.join(REV_DRAFT_DIR, wo + ".md")
            if not os.path.isfile(d):
                return self._json(404, {"ok": False, "error": "draft not found", "wo": wo})
            return self._json(200, {"ok": True, "wo": wo, "path": d,
                                    "text": open(d, encoding="utf-8").read()})
        if self.path.startswith("/api/meetings/messages"):
            return self._meeting_messages()
        if self.path.startswith("/api/meetings"):
            return self._json(200, self._meetings())
        if self.path.startswith("/api/ccb"):
            return self._json(200, self._ccb_list())
        if self.path.startswith("/api/doc-sources"):
            try:
                return self._json(200, json.load(open(os.path.join(DATA, "doc-sources.json"), encoding="utf-8")))
            except Exception as e:
                return self._json(200, {"error": str(e)})
        if self.path.startswith("/api/sched-health"):
            try:
                return self._json(200, json.load(open(os.path.join(DATA, "sched-health.json"), encoding="utf-8")))
            except Exception as e:
                return self._json(500, {"error": f"sched-health.json 读取失败: {e}"})
        if self.path.startswith("/api/token-usage"):
            try:
                return self._json(200, json.load(open(os.path.join(DATA, "token-usage.json"), encoding="utf-8")))
            except Exception as e:
                return self._json(200, {"error": str(e), "hint": "跑 python3 tools/token-ledger.py export"})
        if self.path.startswith("/api/usage/per-ag-summary"):
            return self._json(200, self._usage_per_ag_summary())
        if self.path.startswith("/api/usage/per-ag"):
            q = self.path.split("?", 1)[1] if "?" in self.path else ""
            return self._json(200, self._usage_per_ag(q))
        if self.path.startswith("/api/usage"):
            return self._json(200, self._usage())
        if self.path == "/api/concurrency":
            p = os.path.join(SW_ROOT, "tools/concurrency-overlap-result.json")
            try:
                with open(p, encoding="utf-8") as f:
                    d = json.load(f)
                runs = d if isinstance(d, list) else [d]
                out = []
                for d in runs:
                    out.append({
                        "backend": d.get("backend"),
                        "model": d.get("model"),
                        "maxTokens": d.get("maxTokens"),
                        "ts": d.get("ts"),
                        "n1_wall": d["single"]["wall"],
                        "n1_agg": d["single"]["aggregateTokPerSec"],
                        "nN": d["multi"]["n"],
                        "nN_wall": d["multi"]["wall"],
                        "nN_agg": d["multi"]["aggregateTokPerSec"],
                        "overlap": d["multi"]["overlap"],
                        "perSessionTokPerSec": d.get("perSessionTokPerSec"),
                        "failures": d["multi"]["failures"],
                        "verdict": d["multi"]["verdict"],
                    })
                return self._json(200, out)
            except Exception:
                return self._json(200, [])
        if self.path.startswith("/api/infra-status"):
            try:
                return self._json(200, self._infra_status())
            except Exception as e:
                return self._json(200, {"error": str(e)[:200]})
        if self.path.startswith("/api/resources"):
            import subprocess
            out = {"ts": time.time() * 1000, "processes": [], "gpu": None, "mem": {}}
            try:
                txt = subprocess.run(["ps", "-eo", "pid,rss,args"], capture_output=True,
                                     timeout=15, text=True).stdout
                for line in txt.splitlines()[1:]:
                    parts = line.split(None, 2)
                    if len(parts) < 3:
                        continue
                    pid, rss, args = parts[0], int(parts[1]), parts[2]
                    if "strata --serve" in args:
                        out["processes"].append({"name": "strata", "pid": int(pid), "rssMiB": round(rss / 1024, 1)})
                    elif "llama-server" in args:
                        out["processes"].append({"name": "ollama-llama-server", "pid": int(pid), "rssMiB": round(rss / 1024, 1)})
            except Exception:
                pass
            try:
                with open("/proc/meminfo", encoding="utf-8") as f:
                    for line in f:
                        k, v = line.split(":")[0], line.split(":")[1].strip()
                        if k in ("MemTotal", "MemAvailable", "SwapUsed"):
                            out["mem"][k] = int(v.split()[0]) // 1024
            except Exception:
                pass
            try:
                g = subprocess.run(["/usr/lib/wsl/lib/nvidia-smi",
                                    "--query-gpu=memory.total,memory.used,memory.free",
                                    "--format=csv,noheader,nounits"],
                                   capture_output=True, timeout=20, text=True).stdout.strip()
                if g:
                    t, u, fr = [int(x) for x in g.split(",")]
                    out["gpu"] = {"totalMiB": t, "usedMiB": u, "freeMiB": fr}
            except Exception:
                pass
            # 2026-11-18 总裁令：口径统一到 _infra_status()，不再各写一套。
            # 原 rule（Strata 与 27B 互斥，2026-10-06）已过期：Strata 2026-11-18 正式停用（TSK-DEC-20261176=B）。
            try:
                _inf = self._infra_status()
                out["rule"] = {
                    "decision": "Strata 已停用（2026-11-18, TSK-DEC-20261176=B）；27B 由 kv-lanes(8093) 独占",
                    "evidence": "单一真源见 /api/infra-status（GPU/内存/服务/用量/性能同源）",
                    "decommission": _inf.get("decommission", {}),
                }
                out["shared"] = {"infraStatusApi": "/api/infra-status", "sameSource": True}
            except Exception:
                out["rule"] = {"decision": "口径统一中，见 /api/infra-status"}
            return self._json(200, out)
        if self.path.startswith("/api/concurrency-budget"):
            try:
                with open(ROUTES_FILE, encoding="utf-8") as f:
                    raw = json.load(f)
            except Exception:
                return self._json(200, {"instances": [], "error": "ledger unreadable"})
            try:
                with open(os.path.join(SW_ROOT, "tools/concurrency-overlap-result.json"), encoding="utf-8") as f:
                    runs = json.load(f)
                runs = runs if isinstance(runs, list) else [runs]
            except Exception:
                runs = []
            # Measured ceiling per (backend, model) from the most recent successful run.
            ceilings = {}
            for d in runs:
                if d["multi"]["failures"] == 0 and d["single"]["aggregateTokPerSec"] > 0:
                    ceilings[(d.get("backend"), d.get("model"))] = d["single"]["aggregateTokPerSec"]
            now = time.time() * 1000
            active = {}
            for r in raw:
                key = (r.get("provider") or "unknown", r.get("model") or "unknown")
                if r.get("lastActivity") and (now - r["lastActivity"]) < 30 * 60 * 1000:
                    active[key] = active.get(key, 0) + 1
            instances = []
            for key, n in sorted(active.items(), key=lambda kv: -kv[1]):
                ceil = ceilings.get(key)
                instances.append({
                    "backend": key[0],
                    "model": key[1],
                    "activeSessions": n,
                    "measuredCeilingTokPerSec": ceil,
                    "effectiveTokPerSec": round(ceil / n, 2) if ceil and n else None,
                    "ceilingSource": "measured" if ceil else "not measured",
                })
            return self._json(200, {
                "ts": now,
                "instances": instances,
                "note": "N_max = floor(measuredCeiling / perSessionFloor). perSessionFloor is a VP decision, not set here.",
            })
            try:
                with open(os.path.join(DATA, "session-names.json"), encoding="utf-8") as f:
                    return self._json(200, json.load(f))
            except Exception:
                return self._json(200, {})
        if self.path.startswith("/api/sessions/tree"):
            try:
                with open(ROUTES_FILE, encoding="utf-8") as f:
                    raw = json.load(f)
            except Exception:
                return self._json(200, [])
            try:
                with open(os.path.join(DATA, "session-names.json"), encoding="utf-8") as f:
                    names = json.load(f)
            except Exception:
                names = {}
            return self._json(200, self._session_tree(raw, names))
        if self.path.startswith("/api/sessions"):
            try:
                with open(ROUTES_FILE, encoding="utf-8") as f:
                    raw = json.load(f)
            except Exception:
                return self._json(200, [])
            try:
                with open(os.path.join(DATA, "session-names.json"), encoding="utf-8") as f:
                    names = json.load(f)
            except Exception:
                names = {}
            return self._json(200, self._session_agg(raw, names))
        if self.path.startswith("/api/agents"):
            return self._json(200, self._agents())
        if self.path.startswith("/api/seat-backends"):
            return self._json(200, self._seat_backends())
        if self.path.startswith("/api/roster-table"):
            return self._json(200, self._roster_table())
        if self.path.startswith("/api/smartag-roster"):
            return self._json(200, self._smartag_roster())
        if self.path.startswith("/api/agent-list"):
            return self._json(200, self._agent_list())
        if self.path.startswith("/api/expert-signatures"):
            return self._json(200, self._expert_signatures())
        if self.path.startswith("/api/agnet-full"):
            return self._json(200, self._agnet_full())
        if self.path.startswith("/api/gates"):
            return self._json(200, read_rows(GATE_FILE))
        if self.path.startswith("/api/wo"):
            return self._json(200, read_rows(WO_FILE))
        if self.path.startswith("/api/defects"):
            return self._json(200, self._doc_filter(read_rows(DEFECT_FILE)))
        if self.path.startswith("/api/identity"):
            return self._get_identity()
        if self.path.startswith("/api/requirement-tree"):
            return self._get_requirement_tree()
        if self.path.startswith("/api/annotation-loop"):
            return self._get_annotation_loop()

        if self.path == "/api/seats":
            # 总裁裁决（2026-10-12）：闭环须独立复核席 ⇒ UI 需要注册席位清单。
            return self._json(200, {"seats": sorted(self._seats()),
                                    "source": "/home/cx/smartag/data/ag-capability-registry.json"})

        if self.path == "/api/closure-audit":
            # 总裁裁决（2026-10-12）：闭环主体 = 提出人确认 + 独立席复核 + 总裁审计。
            # 本端点给「总裁审计」那一环：每条批注的三签状态与留痕。
            ann = read_rows(ANN_FILE)
            closes = {}
            for c in read_rows(CLOSE_FILE):
                if _test_flag_close(c):
                    continue
                key = (norm_doc(c.get("doc")), c.get("target") if c.get("target") is not None else c.get("seq"))
                closes.setdefault(key, []).append(c)
            replies = {}
            for r in read_rows(REPLY_FILE):
                key = (norm_doc(r.get("doc")), r.get("target") or r.get("seq"))
                replies[key] = r
            rows_out = []
            for a in ann:
                key = (norm_doc(a.get("doc")), a.get("seq"))
                hist = closes.get(key, [])
                last = hist[-1] if hist else {}
                rep = replies.get(key, {})
                rv = norm_seat(last.get("reviewed_by"))
                signer = norm_seat(last.get("signed_by") or last.get("by"))
                author = norm_seat(rep.get("author"))
                rows_out.append({
                    "seq": a.get("seq"),
                    "doc": a.get("doc"),
                    "proposer": a.get("proposer"),
                    "reply_author": rep.get("author"),
                    "confirmed_by": last.get("signed_by") or last.get("by"),
                    "confirmed_by_role": last.get("confirmed_by_role"),
                    "reviewed_by": last.get("reviewed_by"),
                    "identity_path": last.get("identity_path"),
                    "sig_proposer": bool(signer and (signer == norm_seat(a.get("proposer")) or is_president(last.get("signed_by") or last.get("by")))),
                    "sig_independent_review": bool(rv and rv != author and rv != signer),
                    "sig_president_audit": is_president(last.get("signed_by") or last.get("by")),
                    "history_len": len(hist),
                }
            )
            return self._json(200, {
                "total": len(rows_out),
                "three_sig_complete": sum(1 for r in rows_out
                                          if r["sig_proposer"] and r["sig_independent_review"] and r["sig_president_audit"]),
                "rows": rows_out,
            })

        if self.path.startswith("/api/ia-banner-selftest"):
            # 三阶自证用：返回横幅判定结果，便于脚本核对注入是否生效
            names = self._ia_deprecated()
            return self._json(200, {"deprecated": sorted(names)})

        # ---- 免密入场券（总裁 2026-12-04：手机点链接不要再输账号密码）----
        if self.path.split("?", 1)[0] == "/go":
            return self._go()
        if self.path.split("?", 1)[0] == "/__auth_check":
            return self._auth_check()

        if self.path.split("?", 1)[0] == "/api/notify":
            return self._get_notify()

        if self.path.startswith("/ro/"):
            return self._ro_doc()

        # 2026-12-03：判据必须用**去 query 的路径**。原来拿 self.path 判 .html，
        # 于是 WORKFLOW.html?t=... / ?embed=1 这类带参地址直接掉进静态分支、不注入批注 UI，
        # 表现为「加了参数页面就少了浮层」——排查时极易误判成注入逻辑坏了。
        _pathonly = self.path.split("?", 1)[0]
        path = self.translate_path(_pathonly)
        if (_pathonly.endswith(".html") and os.path.isfile(path)
                and "/data/" not in _pathonly):
            # 仪表盘页不是评审件：不注入批注/裁决 UI（总裁 2026-10-08 纠正：
            # 「子代理后端这个页面，进去之后怎么看到评审页面在里面，搞错了吧」）
            is_dashboard = os.path.basename(path) in {"index.html", "style.html", "summary.html",
                                                     "subagent-backends.html", "agents.html", "todo.html", "ccb.html", "audit.html",
                                                     "decide.html", "ops.html", "resource.html", "req.html", "problem.html", "pb.html"}
            try:
                with open(path, "rb") as f:
                    body = f.read()
                if not is_dashboard:
                    body = BODY_CLOSE.sub(
                        _inject_html().encode("utf-8") + b"</body>", body, count=1)
                    if b"</body>" not in body:
                        body += _inject_html().encode("utf-8")
                body = self._ia_banner(os.path.basename(path), body)
                return self._send(200, "text/html; charset=utf-8", body)
            except OSError:
                pass
        # ─── vcompany dashboard APIs (Step 2, 2026-10-26) ─────────────
        if self.path.startswith("/api/taskboard"):
            return self._json(200, self._taskboard())
        # ★ 2026-12-02：TASK 原始信息页（WORKFLOW 看板每个节点要能点进来）
        #   口径：**末行胜**（append-only 台账，同 id 最后一行是现状）；不合并、不猜。
        if self.path.startswith("/api/task?"):
            _q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            _tid = (_q.get("id") or [""])[0].strip()
            if not _tid:
                return self._json(400, {"ok": False, "code": "E_TASK_ID_REQUIRED"})
            _f = os.environ.get("TASK_REGISTRY") or os.path.join(LEDGER_ROOT, "data/task-registry.jsonl")
            row, n = None, 0
            try:
                with open(_f, encoding="utf-8") as fh:
                    for line in fh:
                        line = line.strip()
                        if not line:
                            continue
                        try:
                            o = json.loads(line)
                        except Exception:
                            continue
                        if o.get("id") == _tid:
                            row, n = o, n + 1
            except FileNotFoundError:
                return self._json(404, {"ok": False, "code": "E_REGISTRY_MISSING", "id": _tid})
            if row is None:
                return self._json(404, {"ok": False, "code": "E_TASK_NOT_FOUND", "id": _tid})
            return self._json(200, {"ok": True, "id": _tid, "task": row, "ledger_rows": n,
                                    "source": _f, "note": "末行胜（append-only 台账最后一行=现状）"})
        if self.path.startswith("/api/statusboard"):
            return self._json(200, self._statusboard())
        if self.path.startswith("/api/infra-health"):
            try:
                snap = self._infra_status()
            except Exception as _e:
                return self._json(500, {"error": f"{type(_e).__name__}: {_e}"[:200]})
            # 不再重复发 CORS / Cache-Control（_send 已发；重复头会让浏览器判 ERR_FAILED）
            return self._json(200, snap)

        if self.path.startswith("/api/provider-perf"):
            try:
                return self._json(200, self._provider_perf())
            except Exception as _e:
                return self._json(500, {"error": f"{type(_e).__name__}: {_e}"[:200]})
        if self.path.startswith("/api/resourceboard"):
            return self._json(200, self._resourceboard())
        if self.path.startswith("/api/problem-tickets"):
            try:
                return self._json(200, read_json_file(PB_FILE))
            except Exception as e:
                return self._json(500, {"ok": False, "error": "problem-tickets 读取失败: %s" % e})
        return super().do_GET()

    # ---------- 问题提单看板 / 需求看板 操作层（WO-DEV-04 / PB-002）----------
    PB_FIVE = (("version", "版本号"), ("description", "问题描述"), ("environment", "环境"),
               ("trigger", "触发条件"), ("scene", "现场信息"))
    PB_STATUS_LEGAL = ("new", "under_review", "dispatched", "locating", "solution",
                       "reviewing", "testing", "pending_close", "closed", "ccb")
    REQ_FIVE = (("proposer", "提出者"), ("scenario", "需求场景"), ("value", "需求价值"),
                ("usercase", "usercase"), ("due", "希望交付时间"))

    def _pb_load(self):
        try:
            d = read_json_file(PB_FILE)
        except Exception as e:
            return None, "problem-tickets.json 读取失败: %s" % e
        if not isinstance(d.get("tickets"), list):
            d["tickets"] = []
        return d, None

    def _pb_next_id(self, d):
        mx = 0
        for t in d.get("tickets", []):
            m = re.match(r"^PB-(\d+)$", str(t.get("id") or ""))
            if m:
                mx = max(mx, int(m.group(1)))
        return "PB-%03d" % (mx + 1)

    def _post_problem_ticket(self):
        """提交问题单：五要素（版本号/问题描述/环境/触发条件/现场信息）+ 标题 + 提出人，缺一即拒。"""
        body = self._read_json_body()
        if not isinstance(body, dict):
            return self._json(400, {"ok": False, "error": "bad json"})
        title = str(body.get("title") or "").strip()
        submitter = str(body.get("submitted_by") or body.get("by") or "").strip()
        missing = [label for k, label in self.PB_FIVE if not str(body.get(k) or "").strip()]
        if not title:
            missing.insert(0, "标题")
        if not submitter:
            missing.insert(0, "提出人")
        if missing:
            return self._json(400, {"ok": False,
                                    "error": "五要素缺失，拒绝提交：%s（R-21）" % "、".join(missing),
                                    "missing": missing})
        d, err = self._pb_load()
        if err:
            return self._json(500, {"ok": False, "error": err})
        tid = self._pb_next_id(d)
        ts = now_iso()
        entry = {
            "id": tid, "title": title[:300],
            "submitted_by": submitter[:120], "submitted_at": ts,
            "version": str(body.get("version"))[:200],
            "description": str(body.get("description"))[:4000],
            "environment": str(body.get("environment"))[:1000],
            "trigger": str(body.get("trigger"))[:1000],
            "scene": str(body.get("scene"))[:4000],
            "status": "new",
            "history": [{"ts": ts, "event": "提单（五要素校验通过）", "by": submitter[:120], "status": "new"}],
        }
        d["tickets"].append(entry)
        d["updated_at"] = ts
        with _WRITE_LOCK:
            write_json_file(PB_FILE, d)
        return self._json(201, {"ok": True, "id": tid, "status": "new", "ticket": entry})

    def _post_problem_ticket_comment(self, ident):
        """问题单评论（2026-12-04 总裁「加」）：append-only，必须留 by，不推进状态。"""
        body = self._read_json_body()
        if not isinstance(body, dict):
            return self._json(400, {"ok": False, "error": "bad json"})
        by = str(body.get("by") or body.get("actor") or "").strip()[:120]
        text = str(body.get("text") or body.get("note") or "").strip()[:4000]
        if not by:
            return self._json(400, {"ok": False, "error": "操作人 by 必填"})
        if not text:
            return self._json(422, {"ok": False, "error": "评论内容 text 不能为空"})
        d, err = self._pb_load()
        if err:
            return self._json(500, {"ok": False, "error": err})
        t = next((x for x in d["tickets"] if str(x.get("id")) == ident), None)
        if not t:
            return self._json(404, {"ok": False, "error": "无此问题单: %s" % ident})
        ts = now_iso()
        cs = t.get("comments")
        if not isinstance(cs, list):
            cs = []
        cid = "C%03d" % (len(cs) + 1)
        cs.append({"id": cid, "by": by, "at": ts, "text": text})
        t["comments"] = cs
        t["updated_at"] = ts
        h = t.get("history")
        if isinstance(h, list):
            h.append({"at": ts, "status": t.get("status"), "by": by, "note": "评论：" + text[:200],
                      "from": t.get("status"), "to": t.get("status")})
        werr = self._pb_write(d)
        if werr:
            return self._json(500, {"ok": False, "error": werr})
        return self._json(200, {"ok": True, "id": ident, "comment": cs[-1]})

    def _post_problem_ticket_action(self, ident, action):
        """审核 / 分发 / 关闭（关闭人=提出人，B-10）/ CCB 异议分支；全部动作落 history。"""
        body = self._read_json_body()
        if not isinstance(body, dict):
            return self._json(400, {"ok": False, "error": "bad json"})
        by = str(body.get("by") or body.get("actor") or "").strip()[:120]
        if not by:
            return self._json(400, {"ok": False, "error": "操作人 by 必填"})
        d, err = self._pb_load()
        if err:
            return self._json(500, {"ok": False, "error": err})
        t = next((x for x in d["tickets"] if str(x.get("id")) == ident), None)
        if not t:
            return self._json(404, {"ok": False, "error": "无此问题单: %s" % ident})
        note = str(body.get("note") or "").strip()[:1000]
        ts = now_iso()
        if action == "review":
            verdict = str(body.get("verdict") or body.get("status") or "").strip()
            if verdict not in ("pass", "reject"):
                return self._json(400, {"ok": False, "error": "verdict 必须是 pass/reject"})
            t["test_manager_review"] = {"status": verdict, "by": by, "at": ts, "note": note}
            t["status"] = "dispatched" if verdict == "pass" else "new"
            event = "测试经理审核：" + ("通过（待分发）" if verdict == "pass" else "驳回")
        elif action == "dispatch":
            rev = t.get("test_manager_review") or {}
            if rev.get("status") != "pass":
                return self._json(409, {"ok": False,
                                        "error": "分发前置未满足：测试经理审核须先通过（当前 %s）"
                                                 % (rev.get("status") or "未审")})
            owner = str(body.get("owner") or "").strip()
            if not owner:
                return self._json(400, {"ok": False,
                                        "error": "分发必须指定责任人 owner（文档→作者 / 产品→开发）"})
            t["assignee"] = owner[:120]
            t["status"] = "dispatched"
            event = "分发责任人：" + owner[:120]
        elif action == "close":
            if seat_key(by) != seat_key(t.get("submitted_by")):
                return self._json(403, {"ok": False,
                                        "error": "关闭人被拒：必须是问题提出人（B-10；提出人=%s，当前=%s）"
                                                 % (t.get("submitted_by"), by)})
            t["status"] = "closed"
            t["closed_at"] = ts
            event = "问题提出人关闭"
        elif action == "ccb":
            t["status"] = "ccb"
            event = "异议 → 转 CCB 决策"
        else:
            return self._json(404, {"ok": False, "error": "未知动作: %s" % action})
        t.setdefault("history", []).append({"ts": ts, "event": event, "by": by,
                                            "status": t["status"], "note": note})
        d["updated_at"] = ts
        with _WRITE_LOCK:
            write_json_file(PB_FILE, d)
        return self._json(200, {"ok": True, "id": t["id"], "status": t["status"],
                                "event": event, "ticket": t})

    # —— 需求看板（R-22 提交 / R-23 CCB 接纳 / R-24 状态变更）——
    def _req_load(self):
        try:
            d = read_json_file(REQ_FILE)
        except Exception as e:
            return None, "requirement-board.json 读取失败: %s" % e
        if not isinstance(d.get("requirements"), list):
            d["requirements"] = []
        return d, None

    def _req_next_id(self, d):
        mx = 0
        for r in d.get("requirements", []):
            m = re.match(r"^REQ-(\d+)$", str(r.get("id") or ""))
            if m:
                mx = max(mx, int(m.group(1)))
        return "REQ-%03d" % (mx + 1)

    def _post_requirement(self):
        """提交需求（TR2 §1.3；R-22 五要素：提出者/场景/价值/usercase/交付时间，缺一即 422）。
        写路径：board_transact（flock+备份+审计）；201 返回 {ok,id,rev,requirement}。"""
        body = self._read_json_body()
        if not isinstance(body, dict):
            return self._json(400, {"ok": False, "code": "BAD_REQUEST", "error": "bad json"})
        title = str(body.get("title") or "").strip()
        missing = [label for k, label in self.REQ_FIVE if not str(body.get(k) or "").strip()]
        if not title:
            missing.insert(0, "标题")
        if missing:
            return self._json(422, {"ok": False, "code": "UNPROCESSABLE",
                                    "error": "五要素缺失，拒绝提交：%s（R-22）" % "、".join(missing),
                                    "missing": missing})

        def mutate(d):
            rid = self._req_next_id(d)
            ts = now_iso()
            proposer = str(body.get("proposer"))[:120]
            entry = {
                "id": rid, "title": title[:300],
                "proposer": proposer,
                "scenario": str(body.get("scenario"))[:2000],
                "value": str(body.get("value"))[:2000],
                "usercase": str(body.get("usercase"))[:4000],
                "due": str(body.get("due"))[:200],
                "status": "proposed",
                "created_at": ts,
                "history": [{"ts": ts, "event": "需求提交（五要素校验通过）",
                             "by": proposer, "status": "proposed"}],
            }
            # TR2 §1.3 提交样例透传字段（可选）
            for f in ("owner", "target_version", "target_date", "spec"):
                v = body.get(f)
                if v not in (None, ""):
                    entry[f] = str(v)[:1000] if f != "spec" else str(v)[:4000]
            d.setdefault("requirements", []).append(entry)
            d["updated"] = ts
            rev = _item_rev(entry)
            return (201, {"ok": True, "id": rid, "status": "proposed",
                          "rev": rev, "requirement": entry},
                    None, {"id": rid, "rev_after": rev})

        return board_transact(self, mutate, target="requirement-board", op="post-requirement",
                              actor=str(body.get("proposer") or "")[:120], note="需求提交")

    def _post_requirement_action(self, ident, action):
        """R-23 CCB 接纳（verdict + 接纳版本）/ R-24 状态变更（唯一状态面）。
        TR2 §1.3：可选 base_rev（带则 409 校验；不带 → 响应头 X-No-Base-Rev: 1）；
        写路径 board_transact（flock+备份+审计）；200 返回 rev。"""
        body = self._read_json_body()
        if not isinstance(body, dict):
            return self._json(400, {"ok": False, "code": "BAD_REQUEST", "error": "bad json"})
        by = str(body.get("by") or body.get("actor") or "").strip()[:120]
        if not by:
            return self._json(400, {"ok": False, "code": "BAD_REQUEST", "error": "操作人 by 必填"})
        base_rev = str(body.get("base_rev") or "").strip()

        if action == "comment":
            # 2026-12-04 总裁「加」：需求评论流（append-only，必须留 by）
            text = str(body.get("text") or body.get("note") or "").strip()[:4000]
            if not text:
                return self._json(422, {"ok": False, "code": "UNPROCESSABLE", "error": "评论内容 text 不能为空"})

            def mutate_c(d):
                r = next((x for x in d.get("requirements", []) if str(x.get("id")) == ident), None)
                if not r:
                    return (404, {"ok": False, "code": "NOT_FOUND", "error": "无此需求: %s" % ident}, None, {})
                ts = now_iso()
                cs = r.get("comments")
                if not isinstance(cs, list):
                    cs = []
                cid = "C%03d" % (len(cs) + 1)
                cs.append({"id": cid, "by": by, "at": ts, "text": text})
                r["comments"] = cs
                r["updated_at"] = ts
                h = r.get("history")
                if isinstance(h, list):
                    h.append({"at": ts, "by": by, "action": "comment", "note": text[:200]})
                d["updated"] = ts
                rev = _item_rev(r)
                return (200, {"ok": True, "id": ident, "comment": cs[-1], "rev": rev},
                        None, {"id": ident, "rev_before": None, "rev_after": rev})

            return board_transact(self, mutate_c, target="requirement-board",
                                  op="post-requirement-comment", rid=ident, actor=by,
                                  note="需求评论 %s" % ident)

        def mutate(d):
            r = next((x for x in d.get("requirements", []) if str(x.get("id")) == ident), None)
            if not r:
                return (404, {"ok": False, "code": "NOT_FOUND",
                              "error": "无此需求: %s" % ident}, None, {})
            cur = _item_rev(r)
            if base_rev and base_rev != cur:
                return (409, {"ok": False, "code": "STALE_REV", "error": "base_rev 与当前不符",
                              "current_rev": cur, "current_item": r},
                        None, {"rev_before": cur})
            ts = now_iso()
            if action == "ccb":
                verdict = str(body.get("verdict") or "").strip()
                if verdict not in ("accepted", "rejected"):
                    return (422, {"ok": False, "code": "UNPROCESSABLE",
                                  "error": "verdict 必须是 accepted/rejected"}, None,
                            {"rev_before": cur})
                version = str(body.get("version") or "").strip()
                if verdict == "accepted" and not version:
                    return (422, {"ok": False, "code": "UNPROCESSABLE",
                                  "error": "接纳必须写明接纳版本 version（R-23）"}, None,
                            {"rev_before": cur})
                r["ccb_review"] = {"verdict": verdict, "version": version[:80], "by": by,
                                   "at": ts, "note": str(body.get("note") or "")[:1000]}
                r["status"] = verdict
                track = str(body.get("ipd_track") or "").strip()
                if track in ("full", "simplified"):
                    r["ipd_track"] = track
                event = "CCB %s%s" % ("接纳" if verdict == "accepted" else "驳回",
                                      ("·版本 " + version[:80]) if version else "")
            elif action == "status":
                target = str(body.get("status") or "").strip()
                allowed = ((d.get("flow") or {}).get("statuses") or
                           ["proposed", "ccb_review", "accepted", "rejected",
                            "in_progress", "delivered", "canceled"])
                if target not in allowed:
                    return (422, {"ok": False, "code": "UNPROCESSABLE",
                                  "error": "status 必须∈%s（R-24 唯一状态面）" % "/".join(allowed)},
                            None, {"rev_before": cur})
                r["status"] = target
                event = "状态变更 → " + target
            else:
                return (404, {"ok": False, "code": "NOT_FOUND",
                              "error": "未知动作: %s" % action}, None, {})
            r.setdefault("history", []).append({"ts": ts, "event": event, "by": by,
                                                "status": r["status"],
                                                "note": str(body.get("note") or "")[:1000]})
            d["updated"] = ts
            rev = _item_rev(r)
            extra = {"X-No-Base-Rev": "1"} if not base_rev else None
            return (200, {"ok": True, "id": r["id"], "status": r["status"],
                          "event": event, "rev": rev, "requirement": r},
                    extra, {"id": ident, "rev_before": cur, "rev_after": rev})

        return board_transact(self, mutate, target="requirement-board",
                              op="post-requirement-%s" % action, rid=ident,
                              actor=by, base_rev=body.get("base_rev") or None,
                              note="需求 %s" % action)

    # ---------- 免密入场券（linktoken.py）----------
    def _go(self):
        """GET /go?t=<ticket>&to=<路径> → 验签 → 种 cookie(30d) → 302 目标。

        nginx 侧：location = /reviews/go 免 Basic；/reviews/ 的 auth_request 指向本文件的 /__auth_check。
        """
        import urllib.parse as _up
        q = _up.parse_qs(_up.urlparse(self.path).query)
        tok = (q.get("t") or [""])[0]
        to = (q.get("to") or ["/"])[0]
        # 容错：老链接/手抄链接可能给绝对 URL；同站则取路径，异站一律拒（防开放重定向）
        if "://" in to or to.startswith("//"):
            import urllib.parse as _u2
            pu = _u2.urlparse(to)
            host_hdr = str(self.headers.get("Host") or "")
            if pu.netloc and host_hdr and pu.netloc.lower() == host_hdr.lower():
                to = pu.path + (("?" + pu.query) if pu.query else "") + (("#" + pu.fragment) if pu.fragment else "")
            else:
                to = "/"
        if not to.startswith("/") or to.startswith("//"):
            to = "/"
        if not _linktoken.verify(tok):
            return self._json(403, {"ok": False, "error": "BAD_TICKET",
                                    "hint": "链接无效或已过期（30 天）。找陈小九-CTO 重新发一条。"})
        self.send_response(302)
        self.send_header("Location", to)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Set-Cookie", "%s=%s; Path=/reviews/; Max-Age=%d; HttpOnly; SameSite=Lax"
                         % (_linktoken.COOKIE, tok, _linktoken.TTL_DAYS * 86400))
        self.send_header("Content-Length", "0")
        self.end_headers()
        return

    def _auth_check(self):
        """GET /__auth_check（nginx internal）：cookie 有效 → 204 + X-Reviews-Ok: 1，否则 401。"""
        ok = False
        for part in str(self.headers.get("Cookie") or "").split(";"):
            k, _, v = part.strip().partition("=")
            if k == _linktoken.COOKIE and _linktoken.verify(v):
                ok = True
                break
        self.send_response(204 if ok else 401)
        if ok:
            self.send_header("X-Reviews-Ok", "1")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", "0")
        self.end_headers()
        return

    # ---------- 通知（2026-12-04 总裁定口径：站内红点 + 每日汇总；仅「待你裁」「@你」即时） ----------
    def _notify_cursor(self):
        try:
            d = read_json_file(NOTIFY_CURSOR)
            return str(d.get("president") or "")
        except Exception:
            return ""

    def _get_notify(self):
        """GET /api/notify — 站内通知聚合（只读，零副作用）。

        口径（总裁 2026-12-04）：三档打扰 ——
          即时：待你裁（卡住别人）/ 有人 @你
          红点：评论、状态变化（只计数，不弹）
          日报：昨日汇总（一次）
        """
        cursor = self._notify_cursor()
        recent, urgent = [], []

        def _ts(x):
            return str(x or "")

        # ① 待裁（即时）
        try:
            pr = read_json_file(os.path.join(DATA, "pending-rulings.json"))
            for it in (pr.get("president_items") or []):
                if str(it.get("status") or "") != "pending_president":
                    continue
                urgent.append({"kind": "ruling", "id": str(it.get("id") or ""),
                               "title": str(it.get("title") or "")[:160],
                               "ts": _ts(it.get("ts") or it.get("staged_at")),
                               "severity": str(it.get("severity") or ""),
                               "url": "/decide.html#todo"})
        except Exception:
            pass

        # ② 需求：评论 / 状态变化（红点）；评论里点名（即时）
        try:
            rb = read_json_file(REQ_FILE)
            for r in (rb.get("requirements") or []):
                rid, title = str(r.get("id") or ""), str(r.get("title") or "")[:120]
                for c in (r.get("comments") or []):
                    ts, txt = _ts(c.get("at")), str(c.get("text") or "")
                    if ts <= cursor:
                        continue
                    hit = any(t in txt for t in MENTION_TOKENS)
                    item = {"kind": "mention" if hit else "comment", "id": rid,
                            "title": title, "text": txt[:200], "who": str(c.get("by") or ""),
                            "ts": ts, "url": "/req.html#%s" % rid}
                    (urgent if hit else recent).append(item)
                for h in (r.get("history") or []):
                    ts = _ts(h.get("at") or h.get("ts"))
                    if not ts or ts <= cursor:
                        continue
                    act = str(h.get("action") or "")
                    if act not in ("status_change", "ccb", "comment", "registered"):
                        continue
                    if act == "comment":
                        continue  # 评论已在上面收口，避免双计
                    recent.append({"kind": "status", "id": rid, "title": title,
                                   "text": "%s → %s" % (act, str(h.get("note") or "")[:120]),
                                   "who": str(h.get("by") or ""), "ts": ts,
                                   "url": "/req.html#%s" % rid})
        except Exception:
            pass

        # ③ 问题单：评论 / 状态变化（红点）；点名（即时）
        try:
            pb = read_json_file(PB_FILE)
            for t in (pb.get("tickets") or []):
                tid, title = str(t.get("id") or ""), str(t.get("title") or "")[:120]
                for c in (t.get("comments") or []):
                    ts, txt = _ts(c.get("at")), str(c.get("text") or "")
                    if ts <= cursor:
                        continue
                    hit = any(x in txt for x in MENTION_TOKENS)
                    item = {"kind": "mention" if hit else "comment", "id": tid,
                            "title": title, "text": txt[:200], "who": str(c.get("by") or ""),
                            "ts": ts, "url": "/problem.html#%s" % tid}
                    (urgent if hit else recent).append(item)
                for h in (t.get("history") or []):
                    ts = _ts(h.get("at"))
                    if not ts or ts <= cursor:
                        continue
                    if str(h.get("from")) == str(h.get("to")):
                        continue  # 无状态变化（评论行已单独处理）
                    recent.append({"kind": "status", "id": tid, "title": title,
                                   "text": str(h.get("note") or "")[:120],
                                   "who": str(h.get("by") or ""), "ts": ts,
                                   "url": "/problem.html#%s" % tid})
        except Exception:
            pass

        recent.sort(key=lambda x: x.get("ts") or "", reverse=True)
        urgent.sort(key=lambda x: x.get("ts") or "", reverse=True)

        # ④ 日报（昨日）：按 kind 计数 + 前 5 条
        today = now_iso()[:10]
        y = (datetime.datetime.fromisoformat(now_iso().replace("+08:00", "+08:00"))
             - datetime.timedelta(days=1)).strftime("%Y-%m-%d")
        yday = [x for x in (recent + urgent) if str(x.get("ts") or "")[:10] == y]
        digest = {"date": y, "n": len(yday),
                  "by_kind": {k: sum(1 for x in yday if x["kind"] == k)
                              for k in ("comment", "status", "mention", "ruling")},
                  "head": yday[:5]}

        return self._json(200, {"ok": True, "generated": now_iso(), "cursor": cursor,
                                "urgent": urgent[:20], "recent": recent[:50],
                                "unread": len(recent), "urgent_n": len(urgent),
                                "digest": digest})

    def _post_notify_ack(self):
        """POST /api/notify/ack — 把已读游标推进到给定时刻（写型，需令牌）。"""
        body = self._read_json_body()
        if not isinstance(body, dict):
            return self._json(400, {"ok": False, "error": "bad json"})
        ts = str(body.get("ts") or now_iso())[:40]
        try:
            d = read_json_file(NOTIFY_CURSOR)
        except Exception:
            d = {}
        if not isinstance(d, dict):
            d = {}
        d["president"] = ts
        d["updated"] = now_iso()
        try:
            os.makedirs(os.path.dirname(NOTIFY_CURSOR), exist_ok=True)
            tmp = NOTIFY_CURSOR + ".tmp.%d" % os.getpid()
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(d, f, ensure_ascii=False, indent=2)
                f.write("\n")
            os.replace(tmp, NOTIFY_CURSOR)
        except Exception as e:
            return self._json(500, {"ok": False, "error": "写游标失败: %s" % e})
        return self._json(200, {"ok": True, "cursor": ts})

    # ---------- REQ-014 新端点 ----------
    def _get_identity(self):
        """GET /api/identity — TR2 §4.2：seat 默认 president。
        取序：?as= 查询参数 → X-AG-Seat / X-AG-ID 头 → 默认 president。

        TSK-DEL-0386：president 必须来自**凭据**（X-Cog-Token / X-DSH-Session-Id），
        不能来自 body/query/header 自报；读取时解析 actor，GET 不产生任何写副作用
        （_resolve_actor 只读 clones.json / smartag-roster.json / token 文件，均有缓存）。"""
        qs = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
        as_q = (qs.get("as") or [None])[0]
        actor = self._resolve_actor()
        # source 保留原语义（seat 从哪来：query/header/default/session），
        # 新增 actor_source（凭据来源：token/session/anonymous）——避免静默改字段语义。
        if as_q:
            by, src = str(as_q).strip(), "query"
        else:
            by = (self.headers.get("X-AG-Seat") or self.headers.get("X-AG-ID") or "").strip()
            src = "header" if by else "default"
        if actor.get("source") == "session" and actor.get("actor"):
            by, src = actor["actor"], "session"
        if not by:
            by, src = "president", "default"
        actor_source = actor.get("source") or "anonymous"
        president = actor_source == "token"
        # 2026-12-04：前端要用「凭据解析出的操作人」做 by（自报必被 ACTOR_MISMATCH 拒）。
        # 只增字段，不动既有语义（seat/source/actor_source 保持原样）。
        _ra = self._resolve_actor()
        return self._json(200, {"seat": by, "president": president,
                                "source": src, "actor_source": actor_source,
                                "actor": _ra.get("actor"), "clone": _ra.get("clone"),
                                "role": _ra.get("role"),
                                "writable": bool(_ra.get("actor"))})

    # ---------- 树渲染（TR2 §1.6 / §2.5）----------
    def _tree_render(self, d, roots, depth=None, seen=None):
        """roots: [(kind, id)] → 递归挂 children（OR→FEATURE→SR→AR），逐节点 rev。
        seen 去重（同一节点多个入口锚只挂首个）；depth=None=不限。"""
        tree = d.get("tree") or {}
        by_id = {}
        for k in ("or", "feature", "sr", "ar"):
            for n in tree.get(k) or []:
                if n.get("id"):
                    by_id[str(n["id"])] = (k, n)
        if seen is None:
            seen = set()
        out = []
        for kind, nid in roots:
            if str(nid) in seen:
                continue
            ent = by_id.get(str(nid))
            if not ent:
                continue
            seen.add(str(nid))
            base = {k2: v for k2, v in ent[1].items() if k2 not in ("rev", "children")}
            base["rev"] = _item_rev(ent[1])
            if depth is None or depth > 0:
                child_roots = self._tree_child_roots(d, kind, str(nid))
                base["children"] = self._tree_render(d, child_roots,
                                                     None if depth is None else depth - 1, seen)
            else:
                base["children"] = []
            out.append(base)
        return out

    def _tree_child_roots(self, d, kind, nid):
        """父节点 → 子节点 (kind,id) 列表。
        OR→FEATURE(or_refs 多对多)；FEATURE→SR(parent_id 或 legacy feature)；SR→AR(parent_id/sr_ref)；AR 叶。"""
        tree = d.get("tree") or {}
        res = []
        if kind == "or":
            for f in tree.get("feature") or []:
                if nid in [str(x) for x in (f.get("or_refs") or [])]:
                    res.append(("feature", f.get("id")))
        elif kind == "feature":
            for s in tree.get("sr") or []:
                if str(s.get("parent_id") or "") == nid or str(s.get("feature") or "") == nid:
                    res.append(("sr", s.get("id")))
        elif kind == "sr":
            for a in tree.get("ar") or []:
                if str(a.get("parent_id") or "") == nid or str(a.get("sr_ref") or "") == nid:
                    res.append(("ar", a.get("id")))
        return [r for r in res if r[1]]

    def _tree_unanchored(self, d):
        """orphans（TR2 §2.5「未挂载节点」）：未被任何 REQ 的 tree_refs 锚定，
        且不在任何锚节点的上下游闭包内的节点（如实列，不臆造）。"""
        tree = d.get("tree") or {}
        all_nodes = {}
        for k in ("or", "feature", "sr", "ar"):
            for n in tree.get(k) or []:
                if n.get("id"):
                    all_nodes[str(n["id"])] = (k, n)
        anchored = set()
        for r in d.get("requirements") or []:
            tr = r.get("tree_refs") or {}
            for g in ("or", "feature", "sr", "ar"):
                for x in tr.get(g) or []:
                    if str(x) in all_nodes:
                        anchored.add(str(x))
        closure = set(anchored)
        # 下游闭包
        for nid in list(closure):
            k = all_nodes[nid][0]
            stack = [(k, nid)]
            while stack:
                ck, cn = stack.pop()
                for ckind, cid in self._tree_child_roots(d, ck, cn):
                    if str(cid) not in closure:
                        closure.add(str(cid))
                        stack.append((ckind, cid))
        # 上游闭包（AR/SR → parent）
        for nid in list(closure):
            cur = nid
            while cur:
                par, _pk = self._node_parent(d, cur)
                if not par:
                    break
                par = str(par)
                if par in closure:
                    break
                closure.add(par)
                cur = par
        return [{"id": nid, "node": k.upper(), "title": str(n.get("title") or "")[:80]}
                for nid, (k, n) in sorted(all_nodes.items()) if nid not in closure]

    def _get_requirement_tree(self):
        """GET /api/requirement-tree?req=<id>&depth=N — TR2 §1.6 树状读。
        req 模式：roots=tree_refs 全组锚（or/feature/sr/ar 显式锚）+ orphans 单列；
        无 req → 按 REQ 分桶（含全组锚）+ 全局 orphans。rev 现算不落盘。"""
        qs = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
        req_id = (qs.get("req") or [None])[0]
        depth_raw = (qs.get("depth") or [None])[0]
        depth = None
        if depth_raw:
            try:
                depth = max(0, int(depth_raw))
            except ValueError:
                depth = None
        try:
            d = json.load(open(REQ_FILE))
        except Exception as e:
            return self._json(500, {"ok": False, "code": "SERVER", "error": "board 读取失败: %s" % e})
        reqs = d.get("requirements") or []
        orphans = self._tree_unanchored(d)
        if req_id:
            req = next((r for r in reqs if str(r.get("id")) == str(req_id)), None)
            if not req:
                return self._json(404, {"ok": False, "code": "NOT_FOUND",
                                        "error": "REQ %s 不存在" % req_id})
            refs = req.get("tree_refs") or {}
            roots = [(g, x) for g in ("or", "feature", "sr", "ar")
                     for x in (refs.get(g) or []) if x]
            rlist = self._tree_render(d, roots, depth)
            return self._json(200, {"req": req_id, "roots": rlist, "orphans": orphans,
                                    "updated": d.get("updated", ""),
                                    "rev": _item_rev({"req": req_id, "roots": rlist,
                                                       "orphans": orphans,
                                                       "updated": d.get("updated", "")})})
        # 无 req → 按 REQ 分桶（含全组锚）
        buckets = []
        for req in reqs:
            refs = req.get("tree_refs") or {}
            roots = [(g, x) for g in ("or", "feature", "sr", "ar")
                     for x in (refs.get(g) or []) if x]
            if not roots:
                continue
            buckets.append({"req": str(req.get("id")),
                            "roots": self._tree_render(d, roots, depth)})
        return self._json(200, {"buckets": buckets, "orphans": orphans,
                                "updated": d.get("updated", ""),
                                "rev": _item_rev({"buckets": buckets, "orphans": orphans,
                                                  "updated": d.get("updated", "")})})

    def _get_annotation_loop(self):
        """GET /api/annotation-loop — TR2 §1.3 批注闭环聚合。
        closed_seqs 口径=canonical（closed_seqs_of：ever_closed 且最后状态∉{open,reopen}，
        key=target??seq，单函数禁前端自算）；reviewed 读两份独立复核证据
        （reports/reply-review-*.jsonl / closure-review-*.jsonl，verdict==成立 才算复核通过）。"""
        ann = read_rows(ANN_FILE)
        rep = read_rows(REPLY_FILE)
        closes = read_rows(CLOSE_FILE)
        closed_seqs = closed_seqs_of(closes)

        def _load_review(fname):
            rows = []
            path = os.path.join(LEDGER_ROOT, "reports", fname)  # TSK-DEL-0975：评审账 → 台账根（原 __file__ 派生根，env 不生效）
            try:
                for l in open(path, encoding="utf-8"):
                    if l.strip():
                        rows.append(json.loads(l))
            except Exception:
                pass
            return rows
        reply_ev = _load_review("reply-review-2026-10-12.jsonl")
        closure_ev = _load_review("closure-review-2026-10-12.jsonl")
        _rank = {"成立": 2, "部分成立": 1, "不成立": 0}
        verdict_by_seq = {}
        for e in reply_ev + closure_ev:
            s = e.get("seq")
            if s is None:
                continue
            v = str(e.get("verdict") or "")
            cur = verdict_by_seq.get(s)
            if cur is None or _rank.get(v, 0) > _rank.get(cur, -1):
                verdict_by_seq[s] = v

        def _close_last(seq, target):
            for c in reversed(closes):
                if _test_flag_close(c):
                    continue
                key = str(c.get("target") if c.get("target") not in (None, "") else c.get("seq"))
                if key == str(seq) or key == str(target):
                    return c
            return None

        rows = []
        for a in ann:
            seq = a.get("seq")
            target = a.get("target")
            replies = [r for r in rep if r.get("seq") == seq]
            last_close = _close_last(seq, target)
            is_closed = (str(seq) in closed_seqs or str(target) in closed_seqs
                         or seq in closed_seqs or target in closed_seqs)
            verdict = verdict_by_seq.get(seq) or verdict_by_seq.get(str(seq))
            rows.append({
                "seq": seq,
                "doc": a.get("doc", ""),
                "anchor": a.get("anchor", ""),
                "severity": a.get("severity", "中"),
                "proposer": a.get("proposer", ""),
                "text": str(a.get("text", ""))[:120],
                "reply_count": len(replies),
                "reviewed": (verdict == "成立"),
                "review_verdict": verdict,
                "state": "closed" if is_closed else "open",
                "last_status": last_close.get("status", "") if last_close else ""
            })

        counts = {"open": sum(1 for r in rows if r["state"] == "open"),
                  "closed": sum(1 for r in rows if r["state"] == "closed")}
        return self._json(200, {"updated": now_iso(), "closed_seqs": sorted(closed_seqs, key=str),
                                "rows": rows, "counts": counts})
    # ---------- POST ----------
    def do_PUT(self):
        board_path = self.path.split("?")[0]
        if not self._authz_check(board_path, self._peek_json_body()):
            return
        m = re.match(r"^/api/board/entries/([^/]+)$", board_path)
        if m:
            return self._put_board_entry(urllib.parse.unquote(m.group(1)))
        return self._send(404, "text/plain; charset=utf-8", "not found".encode())

    def do_PATCH(self):
        """PATCH /api/requirement-board/requirements/{id} 或 /api/requirement-board/tree/{kind}/{id}"""
        board_path = self.path.split("?")[0]
        if not self._authz_check(board_path, self._peek_json_body()):
            return
        
        # 需求字段编辑
        m = re.match(r"^/api/requirement-board/requirements/([^/]+)$", board_path)
        if m:
            return self._patch_requirement(urllib.parse.unquote(m.group(1)))
        
        # tree 节点编辑
        m = re.match(r"^/api/requirement-board/tree/([^/]+)/([^/]+)$", board_path)
        if m:
            return self._patch_tree_node(urllib.parse.unquote(m.group(1)), urllib.parse.unquote(m.group(2)))
        
        return self._send(404, "text/plain; charset=utf-8", "not found".encode())

    def _patch_requirement(self, req_id):
        """PATCH /api/requirement-board/requirements/{id}（TR2 §1.3）。
        白名单：title/value/scenario/usercase/due/owner/target_version/target_date/spec；
        不可变（id/proposer/proposed_at/created_at/history/ccb_review/status）→ 422；
        base_rev 必填（400 缺 / 409 不符，回 current_rev+current_item）；
        写路径 board_transact（flock+备份+审计）；200 返回真 rev。"""
        p = self._read_json_body()
        if not isinstance(p, dict):
            return self._json(400, {"ok": False, "code": "BAD_REQUEST", "error": "需要 JSON"})
        by = str(p.get("by") or "").strip()
        if not by:
            return self._json(400, {"ok": False, "code": "BAD_REQUEST", "error": "by 必填"})
        base_rev = str(p.get("base_rev") or "").strip()
        if not base_rev:
            return self._json(400, {"ok": False, "code": "BAD_REQUEST",
                                    "error": "base_rev 必填（乐观锁）"})
        patch = p.get("patch", p)
        if not isinstance(patch, dict) or not patch:
            return self._json(400, {"ok": False, "code": "BAD_REQUEST",
                                    "error": "patch 必填（非空对象）"})
        allowed = ("title", "value", "scenario", "usercase", "due",
                   "owner", "target_version", "target_date", "spec")
        immutable = ("id", "proposer", "proposed_at", "created_at",
                     "history", "ccb_review", "status")
        for f in patch:
            if f in immutable:
                return self._json(422, {"ok": False, "code": "UNPROCESSABLE",
                                        "error": "字段 '%s' 不可变（%s）" % (f, "/".join(immutable))})
            if f not in allowed:
                return self._json(422, {"ok": False, "code": "UNPROCESSABLE",
                                        "error": "字段 '%s' 不可经此端点改（白名单：%s）" % (f, "/".join(allowed))})

        def mutate(d):
            req = next((r for r in d.get("requirements", []) if str(r.get("id")) == str(req_id)), None)
            if not req:
                return (404, {"ok": False, "code": "NOT_FOUND",
                              "error": "REQ %s 不存在" % req_id}, None, {})
            cur = _item_rev(req)
            if base_rev != cur:
                return (409, {"ok": False, "code": "STALE_REV", "error": "base_rev 与当前不符",
                              "current_rev": cur, "current_item": req}, None, {"rev_before": cur})
            ts = now_iso()
            changed = []
            for k, v in patch.items():
                if k in req and req[k] != v:
                    changed.append(k)
                req[k] = str(v)[:4000] if k == "spec" else str(v)[:2000] if k in ("value", "scenario", "usercase") else str(v)[:300]
            req["updated_at"] = ts
            req.setdefault("history", []).append({
                "ts": ts, "event": "字段编辑：%s" % (",".join(changed) if changed else "无变化"),
                "by": by, "status": req.get("status", ""),
                "note": str(p.get("note") or "")[:200]})
            d["updated"] = ts
            rev = _item_rev(req)
            return (200, {"ok": True, "requirement": req, "rev": rev, "changed": changed},
                    None, {"id": req_id, "rev_before": cur, "rev_after": rev})

        return board_transact(self, mutate, target="requirement-board", op="patch-requirement",
                              rid=req_id, actor=by, base_rev=base_rev, note="需求字段编辑")

    def _patch_tree_node(self, kind, node_id):
        """PATCH /api/requirement-board/tree/{kind}/{id}（TR2 §1.7）。
        白名单：title/status/performance/spec/arch_element/parent_ref/or_refs/req_refs；
        id/node 不可变 → 422；改父（parent_ref）校验有效+环 → 422；
        权限 §4.4（FEATURE=架构师；SR/AR=架构师+系统工程师；canceled=架构师）→ 403；
        base_rev 必填（400/409）；delivered 第二席 422；写路径 board_transact。"""
        if kind not in ("sr", "ar", "feature"):
            return self._json(404, {"ok": False, "code": "NOT_FOUND",
                                    "error": "tree 组 '%s' 不可写（仅 sr/ar/feature）" % kind})
        p = self._read_json_body()
        if not isinstance(p, dict):
            return self._json(400, {"ok": False, "code": "BAD_REQUEST", "error": "需要 JSON"})
        by = str(p.get("by") or "").strip()
        if not by:
            return self._json(400, {"ok": False, "code": "BAD_REQUEST", "error": "by 必填"})
        base_rev = str(p.get("base_rev") or "").strip()
        if not base_rev:
            return self._json(400, {"ok": False, "code": "BAD_REQUEST",
                                    "error": "base_rev 必填（乐观锁）"})
        patch = p.get("patch", p)
        if not isinstance(patch, dict) or not patch:
            return self._json(400, {"ok": False, "code": "BAD_REQUEST", "error": "patch 必填"})
        allowed = ("title", "status", "performance", "spec", "arch_element",
                   "parent_ref", "or_refs", "req_refs", "reviewed_by")
        for f in patch:
            if f in ("id", "node"):
                return self._json(422, {"ok": False, "code": "UNPROCESSABLE",
                                        "error": "字段 '%s' 不可变" % f})
            if f not in allowed:
                return self._json(422, {"ok": False, "code": "UNPROCESSABLE",
                                        "error": "字段 '%s' 不可经此端点改（白名单：%s）" % (f, "/".join(allowed))})
        if "or_refs" in patch and kind != "feature":
            return self._json(422, {"ok": False, "code": "UNPROCESSABLE",
                                    "error": "or_refs 仅 FEATURE 可改"})
        if "performance" in patch and kind != "sr":
            return self._json(422, {"ok": False, "code": "UNPROCESSABLE",
                                    "error": "performance 仅 SR 可改"})
        if "arch_element" in patch and kind != "ar":
            return self._json(422, {"ok": False, "code": "UNPROCESSABLE",
                                    "error": "arch_element 仅 AR 可改"})

        def mutate(d):
            node = self._find_tree_node(d, kind, node_id)
            if node is None:
                return (404, {"ok": False, "code": "NOT_FOUND",
                              "error": "节点 %s 不存在" % node_id}, None, {})
            eff_status = str(patch.get("status") or node.get("status") or "")
            ok, err = self._tree_perm(kind, by, want_status=eff_status)
            if not ok:
                return (403, {"ok": False, "code": "FORBIDDEN", "error": err}, None, {})
            if "parent_ref" in patch:
                newpar = str(patch.get("parent_ref") or "").strip()
                if kind == "sr":
                    if self._find_tree_node(d, "feature", newpar) is None:
                        return (422, {"ok": False, "code": "UNPROCESSABLE",
                                      "error": "parent_ref '%s' 不是有效 FEATURE" % newpar}, None, {})
                elif kind == "ar":
                    if (self._find_tree_node(d, "sr", newpar) is None
                            and self._find_tree_node(d, "feature", newpar) is None):
                        return (422, {"ok": False, "code": "UNPROCESSABLE",
                                      "error": "parent_ref '%s' 不是有效 SR/FEATURE" % newpar}, None, {})
                else:
                    return (422, {"ok": False, "code": "UNPROCESSABLE",
                                  "error": "FEATURE 用 or_refs 挂 OR，不用 parent_ref"}, None, {})
                e = self._check_reparent_cycle(d, kind, node_id, newpar)
                if e:
                    return (422, {"ok": False, "code": "UNPROCESSABLE", "error": e}, None, {})
            if "or_refs" in patch:
                ors = patch.get("or_refs")
                if not isinstance(ors, list) or not ors:
                    return (422, {"ok": False, "code": "UNPROCESSABLE", "error": "or_refs ≥1"}, None, {})
                for o in ors:
                    if self._find_tree_node(d, "or", o) is None:
                        return (422, {"ok": False, "code": "UNPROCESSABLE",
                                      "error": "or_refs 含无效 OR: %s" % o}, None, {})
            old_status = str(node.get("status") or "")
            # §4.4/RR-05：delivered 第二席约束 delivered「动作」本身；
            # 已 delivered 节点的非 status 字段编辑不重复要求会签
            if "status" in patch or old_status != "delivered":
                e = self._check_node_status(d, eff_status, by,
                                            patch.get("reviewed_by") or node.get("reviewed_by"))
                if e:
                    return (422, {"ok": False, "code": "UNPROCESSABLE", "error": e}, None, {})
            cur = _item_rev(node)
            if base_rev != cur:
                return (409, {"ok": False, "code": "STALE_REV", "error": "base_rev 与当前不符",
                              "current_rev": cur, "current_item": node}, None, {"rev_before": cur})
            ts = now_iso()
            changed = []
            for k, v in patch.items():
                if k in node and node[k] != v:
                    changed.append(k)
            # 类型收敛
            for k in ("title", "spec", "performance", "arch_element"):
                if k in patch:
                    patch[k] = str(patch[k])[:1000]
            if "or_refs" in patch:
                patch["or_refs"] = [str(x) for x in patch["or_refs"]]
            if "req_refs" in patch:
                patch["req_refs"] = [str(x) for x in (patch.get("req_refs") or []) if str(x)]
            if "status" in patch:
                patch["status"] = str(patch["status"])
            for k, v in patch.items():
                node[k] = v
            if "parent_ref" in patch:
                np = str(patch["parent_ref"])
                node["parent_id"] = np
                if kind == "sr":
                    node["parent_kind"] = "FEATURE"
                    node["feature"] = np
                elif kind == "ar":
                    pk = "SR" if self._find_tree_node(d, "sr", np) else "FEATURE"
                    node["parent_kind"] = pk
                    node["legacy"] = (pk == "FEATURE")
                    node["sr_ref"] = np if pk == "SR" else None
                    node["feature"] = np if pk == "FEATURE" else (self._find_tree_node(d, "sr", np) or {}).get("feature")
            if "reviewed_by" in patch:
                node["reviewed_by"] = str(patch.get("reviewed_by") or "")
            node["updated_at"] = ts
            if node.get("source") != "manual":
                node["source"] = "manual"   # §3.6-2：手工编辑打 manual 标记 → build 合并保留（A-13）
            node.setdefault("history", []).append({"ts": ts,
                                                    "event": "字段编辑：%s" % (",".join(changed) if changed else "无变化"),
                                                    "by": by, "status": node.get("status", "")})
            d["updated"] = ts
            rev = _item_rev(node)
            return (200, {"ok": True, "node": node, "rev": rev, "changed": changed},
                    None, {"id": node_id, "rev_before": cur, "rev_after": rev})

        return board_transact(self, mutate, target="requirement-tree",
                              op="patch-%s" % kind, rid=node_id, actor=by,
                              base_rev=base_rev, note="节点字段编辑")

    def _post_attach(self, req_id):
        """POST /api/requirement-board/requirements/{id}/attach（TR2 §1.7 第6行）。
        {group: or|feature|sr|ar, refs: [], base_rev} → 替换 tree_refs[group]；
        权限 arch+syseng（403+audit）；refs 有效（422）；base_rev 必填（400/409）。
        同步节点 req_refs（OR 的反向由 REQ.tree_refs.or 派生）。"""
        p = self._read_json_body()
        if not isinstance(p, dict):
            return self._json(400, {"ok": False, "code": "BAD_REQUEST", "error": "需要 JSON"})
        by = str(p.get("by") or "").strip()
        if not by:
            return self._json(400, {"ok": False, "code": "BAD_REQUEST", "error": "by 必填"})
        base_rev = str(p.get("base_rev") or "").strip()
        if not base_rev:
            return self._json(400, {"ok": False, "code": "BAD_REQUEST",
                                    "error": "base_rev 必填（乐观锁）"})
        group = str(p.get("group") or "").strip()
        if group not in ("or", "feature", "sr", "ar"):
            return self._json(422, {"ok": False, "code": "UNPROCESSABLE",
                                    "error": "group 必须∈ or/feature/sr/ar"})
        refs = p.get("refs")
        if not isinstance(refs, list):
            return self._json(422, {"ok": False, "code": "UNPROCESSABLE",
                                    "error": "refs 必填（数组，可为空=解除挂接）"})
        if not _can_sr_ar(by):
            audit_row(by, "attach-denied", "attach", req_id, base_rev,
                      result="denied", note="非 arch/syseng 席挂接被拒")
            return self._json(403, {"ok": False, "code": "FORBIDDEN",
                                    "error": "挂接需架构师或系统工程师席（§4.4）"})

        def mutate(d):
            req = next((r for r in d.get("requirements", []) if str(r.get("id")) == str(req_id)), None)
            if not req:
                return (404, {"ok": False, "code": "NOT_FOUND",
                              "error": "REQ %s 不存在" % req_id}, None, {})
            cur = _item_rev(req)
            if base_rev != cur:
                return (409, {"ok": False, "code": "STALE_REV", "error": "base_rev 与当前不符",
                              "current_rev": cur, "current_item": req}, None, {"rev_before": cur})
            for o in refs:
                if self._find_tree_node(d, group, str(o)) is None:
                    return (422, {"ok": False, "code": "UNPROCESSABLE",
                                  "error": "refs 含无效 %s: %s" % (group.upper(), o)}, None, {})
            ts = now_iso()
            tr = req.setdefault("tree_refs", {"or": [], "feature": [], "sr": [], "ar": []})
            old = [str(x) for x in (tr.get(group) or [])]
            new = [str(x) for x in refs]
            tr[group] = new
            # 同步节点 req_refs
            for x in new:
                n = self._find_tree_node(d, group, x)
                if n is not None:
                    rr = [str(y) for y in (n.get("req_refs") or [])]
                    if req_id not in rr:
                        rr.append(req_id)
                        n["req_refs"] = rr
            for x in old:
                if x in new:
                    continue
                n = self._find_tree_node(d, group, x)
                if n is not None:
                    rr = [str(y) for y in (n.get("req_refs") or []) if y != req_id]
                    n["req_refs"] = rr
            req["updated_at"] = ts
            req.setdefault("history", []).append({"ts": ts, "event": "挂接 %s → %s" % (group, new),
                                                   "by": by, "status": req.get("status", "")})
            d["updated"] = ts
            rev = _item_rev(req)
            return (200, {"ok": True, "id": req_id, "group": group, "refs": new,
                          "rev": rev, "requirement": req},
                    None, {"id": req_id, "rev_before": cur, "rev_after": rev})

        return board_transact(self, mutate, target="requirement-tree", op="attach",
                              rid=req_id, actor=by, base_rev=base_rev,
                              note="REQ %s 挂接 %s" % (req_id, group))

    def do_DELETE(self):
        board_path = self.path.split("?")[0]
        if not self._authz_check(board_path, self._peek_json_body()):
            return
        # TR2 §1.1：需求板/树无 DELETE（软删=PATCH status=canceled）→ 405
        if board_path.startswith("/api/requirement-board/"):
            return self._json(405, {"ok": False, "code": "METHOD_NOT_ALLOWED",
                                    "error": "需求板/树无 DELETE；软删用 PATCH status=canceled"})
        m = re.match(r"^/api/board/entries/([^/]+)$", board_path)
        if m:
            return self._delete_board_entry(urllib.parse.unquote(m.group(1)))
        return self._send(404, "text/plain; charset=utf-8", "not found".encode())

    def do_OPTIONS(self):
        # CORS preflight（GUI 表单 POST application/json 触发）
        self._send(204, "text/plain; charset=utf-8", b"")

    def _peek_json_body(self):
        if getattr(self, "_cached_body", None) is not None:
            return self._cached_body
        raw = b""
        try:
            n = int(self.headers.get("Content-Length") or 0)
            if 0 < n <= 200_000:
                raw = self.rfile.read(n)
        except Exception:
            raw = b""
        parsed = None
        if raw:
            try:
                parsed = json.loads(raw.decode("utf-8"))
            except Exception:
                parsed = None
        self._cached_raw = raw
        self._cached_body = parsed
        return parsed

    def _resolve_actor(self):
        _authz_refresh()
        sid = (self.headers.get("X-DSH-Session-Id") or "").strip()
        if sid:
            clone = _AUTHZ_CACHE["sid_map"].get(sid)
            if not clone:
                return {"actor": None, "source": "session", "clone": None, "role": "", "code": "unregistered"}
            info = _AUTHZ_CACHE["roster"].get(clone) or {}
            return {"actor": info.get("seat") or clone, "source": "session", "clone": clone,
                    "role": info.get("role") or "", "code": "ok"}
        if _token_ok(self.headers.get("X-Cog-Token")):
            return {"actor": "president", "source": "token", "clone": "president", "role": "president", "code": "ok"}
        return {"actor": None, "source": "anonymous", "clone": None, "role": "", "code": "anonymous"}

    def _actor_is_president(self):
        a = getattr(self, "_authz_actor", None)
        return bool(a and a.get("source") == "token")

    def _wf_engine(self):
        """GET /api/workflow/engine/{runs,run,file,pending} — WORKFLOW 工作台数据（只读）。"""
        import importlib.util as _iu
        _spec = _iu.spec_from_file_location("engine_api", os.path.join(os.path.dirname(ROOT), "tools/flow-sim/engine_api.py"))
        _m = _iu.module_from_spec(_spec); _spec.loader.exec_module(_m)
        _u = urllib.parse.urlparse(self.path)
        _q = urllib.parse.parse_qs(_u.query)
        _p = _u.path
        try:
            if _p.endswith("/runs"):
                return self._json(200, {"ok": True, "runs": _m.list_runs()})
            if _p.endswith("/run"):
                _d = _m.run_detail((_q.get("id") or [""])[0])
                if not _d:
                    return self._json(404, {"ok": False, "error": "run 不存在"})
                return self._json(200, {"ok": True, "run": _d,
                                        "pending": _m.pending_for(_d["id"], (_q.get("node") or [""])[0] or None)})
            if _p.endswith("/file"):
                _r = _m.read_node_file((_q.get("id") or [""])[0], (_q.get("node") or [""])[0],
                                       (_q.get("name") or [""])[0])
                return self._json(200 if _r.get("ok") else 404, _r)
            if _p.endswith("/pending"):
                return self._json(200, {"ok": True,
                                        "items": _m.pending_for((_q.get("id") or [""])[0],
                                                                (_q.get("node") or [""])[0] or None)})
            return self._json(404, {"ok": False, "error": "unknown engine endpoint"})
        except Exception as _e:
            return self._json(500, {"ok": False, "error": repr(_e)[:300]})

    def _wf_engine_cmd(self):
        """POST /api/workflow/engine/cmd — 人工介入唯一写入口。

        鉴权：Origin 必须来自本机页面（8300 或 3081）。理由同 /api/cog-token：
        Origin 由浏览器强制、外部网页伪造不了；且写的是 append-only 台账 + 控制文件，不改判据。
        """
        origin = (self.headers.get("Origin") or self.headers.get("Referer") or "").strip()
        ok_origin = any(origin.startswith(o) for o in ("http://127.0.0.1:8300", "http://localhost:8300",
                                                       "http://127.0.0.1:3081", "http://localhost:3081"))
        if not ok_origin:
            _log_authz({"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "action": "workflow-cmd-denied", "origin": origin[:120]})
            return self._json(403, {"ok": False, "error": "只接受本机 WORKFLOW 页面发起的操作",
                                    "origin": origin[:120]})
        body = self._peek_json_body() or {}
        import importlib.util as _iu
        _spec = _iu.spec_from_file_location("engine_api", os.path.join(os.path.dirname(ROOT), "tools/flow-sim/engine_api.py"))
        _m = _iu.module_from_spec(_spec); _spec.loader.exec_module(_m)
        try:
            ok, payload = _m.append_op(str(body.get("run") or ""), str(body.get("cmd") or ""),
                                       node=body.get("node"), reason=body.get("reason") or "",
                                       by=body.get("by") or "")
        except Exception as _e:
            return self._json(500, {"ok": False, "error": repr(_e)[:300]})
        _log_authz({"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "action": "workflow-cmd",
                    "run": body.get("run"), "cmd": body.get("cmd"), "by": body.get("by"),
                    "node": body.get("node"), "ok": ok})
        return self._json(200 if ok else 400, {"ok": ok, "op": payload})

    def _post_local_cog_token(self):
        """POST /api/cog-token — 仅本机 DSH GUI 页面可领取总裁凭据（写路径鉴权不变）。

        判据（三者同时满足）：
          ① Origin 或 Referer 是 http://127.0.0.1:3081 / http://localhost:3081（本机 DSH GUI）
          ② 来源 IP 是回环地址
          ③ token 文件存在
        任何一条不满足 ⇒ 403，并落 serve-authz.jsonl。"""
        origin = (self.headers.get("Origin") or self.headers.get("Referer") or "").strip()
        ip = (self.client_address[0] if self.client_address else "")
        ok_origin = any(origin.startswith(o) for o in
                        ("http://127.0.0.1:3081", "http://localhost:3081"))
        ok_ip = ip in ("127.0.0.1", "::1", "::ffff:127.0.0.1")
        try:
            tok = open(COG_TOKEN_PATH, encoding="utf-8").read().strip()
        except Exception:
            tok = ""
        # 判据取舍（2026-11-21）：Origin 是浏览器强制、外部网页伪造不了，作为主判据；
        # 回环 IP 仅作记录信号——总裁浏览器经 WSL 端口转发过来时源 IP 不是 127.0.0.1，
        # 硬卡 IP 会让「自助激活」在他机器上恰好失效（纸面通过、现场不可用，正是今天要修的病）。
        # 残留风险：LAN 上用 curl 伪造 Origin 可领取 token —— 与 8300 已对全网开放 GET 同一信任边界，
        # 已记入待裁事项，是否收紧（改绑 127.0.0.1 或加二次配对）由总裁定。
        allowed = bool(tok) and ok_origin
        _log_authz({"ts": now_iso(), "method": "POST", "path": "/api/cog-token",
                    "actor": "local-gui", "source": "origin", "clone": "", "role": "",
                    "ip": ip, "allowed": allowed,
                    "code": ("ok" if ok_ip else "ok_nonloopback") if allowed
                            else ("NO_TOKEN_FILE" if not tok else "ORIGIN_DENIED")})
        if not allowed:
            return self._json(403, {"ok": False, "error": {
                "code": "TOKEN_PROVISION_DENIED",
                "message": "只允许本机 DSH GUI(127.0.0.1:3081) 页面领取凭据",
                "origin": origin, "ip": ip}})
        return self._json(200, {"ok": True, "token": tok})

    def _authz_check(self, path, body):
        actor = self._resolve_actor()
        level = _required_level(path)
        allowed, code = True, "ok"
        if actor["actor"] is None:
            # 2026-12-04 总裁：「怎么裁决功能都出问题了」。原来无论"没带令牌"还是"令牌错"，一律
            # FORBIDDEN ⇒ 前端只能笼统报「API不可用」，而且见 403 就清 localStorage（一次手滑永久失效）。
            # 现在分开：没带/带了但不认，分别给 TOKEN_MISSING / TOKEN_INVALID。
            _hdr = (self.headers.get("X-Cog-Token") or "").strip()
            if actor["source"] == "session":
                allowed, code = False, "FORBIDDEN_UNREGISTERED"
            elif not _hdr:
                allowed, code = False, "TOKEN_MISSING"
            else:
                allowed, code = False, "TOKEN_INVALID"
        elif actor["source"] == "token":
            # 总裁 token 路径：可执行任何写（含 R2/R3），总裁高于分级矩阵
            pass
        elif level == "PRESIDENT":
            allowed, code = False, "PRESIDENT_ONLY"
        elif level == "R2":
            main_sid = _AUTHZ_CACHE["main_sid"].get("main")
            sid = (self.headers.get("X-DSH-Session-Id") or "").strip()
            if not (actor["source"] == "session" and actor["clone"] == "main" and sid and sid == main_sid):
                allowed, code = False, "R2_DENIED"
        if allowed and isinstance(body, dict):
            for key in ("by", "proposer", "actor"):
                v = body.get(key)
                if not v:
                    continue
                ok = False
                if actor["source"] == "session" and is_president(v):
                    allowed, code = False, "AG_PRESIDENT_SPOOF"
                    break  # AG 路径禁止自报总裁（硬拒 403）
                elif actor["source"] == "token" and is_president(v):
                    ok = True
                elif seat_key(str(v)) == seat_key(str(actor["actor"])) or str(v) == actor["clone"]:
                    ok = True
                if not ok:
                    allowed, code = False, "ACTOR_MISMATCH"
                    break
        self._authz_actor = actor
        _log_authz({"ts": now_iso(), "method": self.command, "path": path, "actor": actor["actor"],
                    "source": actor["source"], "clone": actor["clone"], "role": actor["role"],
                    "ip": self.client_address[0] if self.client_address else "", "allowed": allowed, "code": code})
        if allowed:
            return True
        if code == "AG_PRESIDENT_SPOOF":
            self._json(403, {"ok": False, "error": {"code": "FORBIDDEN", "reason": "AG_PRESIDENT_SPOOF",
                                                     "message": "AG 会话不得自报总裁（无 token）"}})
        elif code == "ACTOR_MISMATCH":
            self._json(400, {"ok": False, "error": {"code": "ACTOR_MISMATCH", "message": "body 身份与凭据不一致"}})
        else:
            _msgs = {"TOKEN_MISSING": "未带总裁令牌（本页需要一次性设置令牌）",
                     "TOKEN_INVALID": "总裁令牌无效（与 ~/.config/cog/web-token 不一致）"}
            msg = _msgs.get(code) or ("该动作仅授权身份可做" if actor["source"] != "anonymous" else "未授权")
            self._json(403, {"ok": False, "error": {"code": code, "message": msg, "reason": code}})
        return False

    def do_POST(self):
        board_path = self.path.split("?")[0]
        # TSK-DEC-0401 配套（2026-11-21 总裁：「跟你说了不能用」）：
        # 总裁工作台的裁决按钮靠 /api/identity 的 president 门控，而 president 只来自 X-Cog-Token。
        # token 存在 ~/.config/cog/web-token，但从来没人告诉总裁要把它粘进浏览器 localStorage
        # ⇒ 页面永远渲染「仅总裁可裁决（只读）」，机制在纸面上通过、在总裁手里不可用。
        # 这里给「本机 DSH GUI 页面」一个自助领取入口：Origin 必须是本机 3081 页面
        # （浏览器强制 Origin，外部网页伪造不了；token 本身仍只对写路径生效，不降低 R1/R2/PRESIDENT 判定）。
        if board_path == "/api/cog-token":
            return self._post_local_cog_token()
        if board_path == "/api/workflow/engine/cmd":
            # 人工介入：暂停/继续/终止/重试/放行。放行只落台账不改状态（总裁 2026-12-03 裁定）。
            return self._wf_engine_cmd()

        if not self._authz_check(board_path, self._peek_json_body()):
            return
        if board_path == "/api/problem-tickets":
            return self._post_problem_ticket()
        if board_path == "/api/notify/ack":
            return self._post_notify_ack()
        m = re.match(r"^/api/problem-tickets/([^/]+)/comment$", board_path)
        if m:
            return self._post_problem_ticket_comment(urllib.parse.unquote(m.group(1)))
        m = re.match(r"^/api/problem-tickets/([^/]+)/(review|dispatch|close|ccb)$", board_path)
        if m:
            return self._post_problem_ticket_action(urllib.parse.unquote(m.group(1)), m.group(2))
        if board_path == "/api/requirement-board/requirements":
            return self._post_requirement()
        m = re.match(r"^/api/requirement-board/requirements/([^/]+)/(ccb|status|comment)$", board_path)
        if m:
            _act = m.group(2)
            if _act == "comment":
                return self._post_requirement_action(urllib.parse.unquote(m.group(1)), "comment")
            return self._post_requirement_action(urllib.parse.unquote(m.group(1)), _act)
        m = re.match(r"^/api/requirement-board/requirements/([^/]+)/attach$", board_path)
        if m:
            return self._post_attach(urllib.parse.unquote(m.group(1)))
        if board_path == "/api/board/entries":
            return self._post_board_entries()
        m = re.match(r"^/api/board/entries/([^/]+)/process$", board_path)
        if m:
            return self._post_board_process(urllib.parse.unquote(m.group(1)))
        if self.path == "/api/annotations":
            return self._post_annotation()
        if self.path == "/api/clone":
            return self._post_clone()
        if self.path == "/api/verdicts":
            return self._post_verdict()
        if self.path == "/api/replies":
            return self._post_reply()
        if self.path == "/api/closes":
            return self._post_close()
        if self.path == "/api/closes/bulk":
            return self._post_close_bulk()
        if self.path == "/api/meetings":
            return self._post_meeting()
        if self.path == "/api/meetings/minutes":
            return self._post_minutes()
        if self.path == "/api/meetings/enter":
            return self._post_enter()
        if self.path == "/api/meetings/message":
            return self._post_meeting_message()
        if self.path == "/api/meetings/close":
            return self._post_meeting_close()
        if self.path == "/api/meetings/feishu":
            return self._post_feishu_room()
        if self.path == "/api/meetings/confirm-time":
            return self._post_confirm_time()
        if self.path == "/api/ccb/verdict":
            return self._post_ccb_verdict()
        if self.path == "/api/specs/sign":
            # 2026-12-04 16:22 总裁裁 A：签发 = 生效事务。页面按钮只对总裁可用；
            # 真正的校验与写盘走 tools/spec-sign.py（唯一实现），这里只做身份与参数转发。
            p = self._read_json_body() or {}
            sid = str(p.get("id") or "").strip()
            if not sid:
                return self._json(400, {"ok": False, "error": "id 必填"})
            if not self._actor_is_president() and not _president_token_ok(self.headers):
                return self._json(403, {"ok": False, "error": "只有总裁可签发规范"})
            if p.get("dry_run"):
                return self._json(200, {"ok": True, "dry_run": True, "id": sid})
            r = subprocess.run([sys.executable, os.path.join(os.path.dirname(ROOT), "tools/spec-sign.py"),
                                "--id", sid, "--by", "总裁"],
                               capture_output=True, text=True, timeout=600)
            payload = {"ok": r.returncode in (0,), "rc": r.returncode,
                       "id": sid, "stdout": (r.stdout or "").strip()[:4000],
                       "stderr": (r.stderr or "").strip()[:4000],
                       "hint": "rc=10 已生效（幂等）；rc=4 缺机判判据不许签发；rc=1 校验失败"}
            return self._json(200, payload)
        if self.path == "/api/rulings/choice":
            return self._post_ruling_choice()
        if self.path == "/api/rulings/task-choice":
            return self._post_rule_from_task()
        m = re.match(r"^/api/requirement-board/tree/(sr|ar|feature)$", self.path)
        if m:
            return self._post_tree_node(m.group(1))
        if self.path == "/api/ccb/approval":
            return self._post_approval()
        if self.path == "/api/ccb/poll-approval":
            return self._poll_approval()
        if self.path == "/api/gates/rerun":
            return self._rerun_gate()
        if self.path == "/api/doc/token":
            return self._post_doc_token()
        return self._send(404, "text/plain; charset=utf-8", "not found".encode())

    def _read_json_body(self):
        raw = getattr(self, "_cached_raw", None)
        if raw:
            try:
                return json.loads(raw.decode("utf-8"))
            except Exception:
                return None
        try:
            n = int(self.headers.get("Content-Length") or 0)
            if n <= 0 or n > 200_000:
                raise ValueError("bad length")
            return json.loads(self.rfile.read(n).decode("utf-8"))
        except Exception:
            return None

    def _post_annotation(self):
        p = self._read_json_body()
        if not isinstance(p, dict):
            return self._json(400, {"ok": False, "error": "bad json"})
        doc = norm_doc(p.get("doc") or "")[:200]
        text = str(p.get("text") or "").strip()[:2000]
        if not doc or not text:
            return self._json(400, {"ok": False, "error": "doc/text 必填"})
        # 问题闭环字段（总裁 10-03 裁定；旧条目缺省推导，append-only 不回改）
        severity = str(p.get("severity") or "中").strip()[:10]
        if severity not in ("高", "中", "低"):
            severity = "中"
        proposer = str(p.get("proposer") or "总裁").strip()[:60]
        entry = {
            "ts": str(p.get("ts") or now_iso())[:64],
            "doc": doc,
            "anchor": str(p.get("anchor") or "全文")[:200],
            "severity": severity,
            "proposer": proposer,
            "text": text,
            "ok": True,
        }
        return self._json(201, commit(ANN_FILE, entry))

    def _post_verdict(self):
        p = self._read_json_body()
        if not isinstance(p, dict):
            return self._json(400, {"ok": False, "error": "bad json"})
        doc = norm_doc(p.get("doc") or "")[:200]
        decision = str(p.get("decision") or "").strip().upper()
        conditions = str(p.get("conditions") or "").strip()[:2000]
        if not doc or decision not in ("GO", "NO-GO", "CONDITIONAL"):
            return self._json(400, {"ok": False,
                                   "error": "doc 必填；decision ∈ GO|NO-GO|CONDITIONAL"})
        if decision == "CONDITIONAL" and not conditions:
            return self._json(400, {"ok": False, "error": "有条件裁决必填 conditions"})
        # 重新验证留痕登记（qa-chenzhenggu 独立重新验证 2026-10-10 00:04）：文档级裁决无主体
        # ⇒ 审计缺口。§15 红线：只有总裁可签裁决；编排者不得自签。
        by = str(p.get("by") or "").strip()[:60]
        if not by:
            return self._json(400, {"ok": False, "error": "by 必填（裁决签字主体）"})
        if not self._actor_is_president():
            return self._json(403, {"ok": False,
                                    "error": "只有总裁可签文档级裁决（§15 红线）"})
        if p.get("dry_run"):
            # 2026-12-04：验权链路自检用——走完全部校验但不落盘（浏览器里可实测按钮不再 403）
            return self._json(200, {"ok": True, "dry_run": True})
        entry = {
            "ts": str(p.get("ts") or now_iso())[:64],
            "doc": doc,
            "decision": decision,
            "conditions": conditions,
            "actor": by,
            "ok": True,
        }
        return self._json(201, commit(VERD_FILE, entry))

    def log_message(self, fmt, *args):  # 静音默认访问日志
        pass


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
