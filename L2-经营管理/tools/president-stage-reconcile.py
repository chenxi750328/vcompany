#!/usr/bin/env python3
"""总裁台上台链路日对账（TSK-DEC-20261159 A 落地：统一真源 + 修指向 + 补卡）

口径（单一真源，详见 docs/02-org/总裁裁决台数据源单一真源_V1.md）：
  1. 裁决状态真源 = data/task-registry.jsonl（append-only；同 id 取最新行）
  2. 上台唯一入口 = tools/stage-president-item.py（V5 经 task-register.py 写 registry）
  3. reports/president-pending-queue.jsonl = legacy 输入流（V5 后仅兜底，不再作为新卡主源）
  4. reviews-site/data/pending-rulings.json = 生成物（tools/auto-president-todo.py 输出）
  5. reviews-site/serve.py 只读消费 → GET /api/president-todo

校验项：
  1) 已上台必上看板：registry 里每条「待裁 DEC 行」（与 serve.py 分支1c 同判据）必须出现在
     /api/president-todo 的 items 里
  2) 指向可访问：每条待裁行的 doc 文件必须存在（去 # 片段 / 中文括注）
  3) doc_link 全部可访问：工作台每张卡的 doc_link 必须 HTTP 200
  4) 不重复：同一 id 不得在 items 里出现两次（1c/1d 双显）
  5) queue 对账：queue 里带 dedup_key 的条目若与 registry 无交集 → legacy-only（只报数，不判 FAIL）

输出：
  reports/reconcile/reconcile-<YYYYmmdd-HHMMSS>.json  本次明细
  reports/reconcile/index.jsonl                      每次一行摘要（只追加）
退出码：0=全绿 / 10=有缺口 / 2=真源不可读或 API 不可达
"""
import json
import os
import sys
import time
import urllib.request

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# ★ TSK-DEL-0670（VP 2026-11-28T13:27 裁定后落地）：台账路径 env 化，判据件才能在沙箱里跑
#   （与 stage / rules-propose 同一口径；否则每个想验"第 6 张仍红"的人都只能碰生产台账）。
REG = os.environ.get("TASK_REGISTRY") or os.path.join(BASE, "data", "task-registry.jsonl")

# ★ 存量白名单（VP 2026-11-28T13:27 裁定②：这 5 张全是他的卡，且 **doc 没有建后写通道**
#   —— task-amend 无 --set-doc、task-update 无任何 doc 选项 ⇒ 「有权」与「能做」是两件事，缺的是后者）。
#   口径：这 5 张单列 `doc_legacy_prose`，**不进红项计数**；
#   但它**只能收缩**：某张已不再命中（撤台/状态变了/doc 被修好）⇒ 必须输出 LEGACY_STALE 提示删除，
#   不许静默继续豁免（"豁免让门禁永久失效，补数据才让门禁继续有效"）。
DOC_LEGACY_PROSE = {
    "TSK-DEC-0654": "doc 是中文说明段",
    "TSK-DEC-0661": "doc 是人读说明",
    "TSK-DEC-0665": "doc 是人读说明",
    "TSK-DEC-0666": "doc 是人读说明",
}
QUEUE = os.path.join(BASE, "reports", "president-pending-queue.jsonl")
PR = os.path.join(BASE, "reviews-site", "data", "pending-rulings.json")
OUTDIR = os.path.join(BASE, "reports", "reconcile")
API = "http://127.0.0.1:8300/api/president-todo"

TERMINAL = ("closed", "done", "completed", "ruled", "rejected", "已裁", "已闭环",
            # 2026-11-28 05:53：补入「不会再被裁」的终态。原集合缺 withdrawn/superseded，
            # 导致 19 张已撤回的 DEC 卡被日对账长期误报为「待裁未上台」。
            "withdrawn", "superseded", "cancelled", "canceled", "expired", "archived", "obsolete")


def load_registry():
    """按 id 取最新行（serve.py 1c 同口径：后出现的覆盖前面的）。"""
    by_id = {}
    no_id = []
    if not os.path.isfile(REG):
        return by_id, no_id
    with open(REG, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                r = json.loads(line)
            except Exception:
                continue
            rid = r.get("id")
            if rid:
                by_id[rid] = r
            else:
                no_id.append(r)
    return by_id, no_id


def is_pending_dec(r):
    """与 serve.py 分支1c 同判据：DEC 类且仍待裁。

    2026-11-28 05:52（陈正飞，日对账发现）：原实现只看 ruling.status == "pending"，
    **不看卡片自己的 status** ⇒ 19 张 status=withdrawn 的卡因为嵌套 ruling.status 仍是 pending，
    被算成「待裁但没上台」，于是日对账天天报 19 张假缺口。
    判据修正：卡片自身处于终态 ⇒ 一律不是待裁（嵌套字段不得覆盖顶层状态）。
    证据：reconcile-20261128-054731.json，19 张 latest status 全为 withdrawn。
    """
    if r.get("category") != "DEC":
        return False
    if str(r.get("status") or "").lower() in TERMINAL:
        return False
    ruling = r.get("ruling")
    st = str(r.get("status") or "")
    if isinstance(ruling, dict):
        return ruling.get("status") == "pending"
    if ruling is None:
        return st in ("pending", "pending_president")
    # ruling 为字符串的旧格式：排除终态
    return st not in TERMINAL


def norm_doc(doc):
    """doc 字段 → 文件路径（去 # 片段与中文括注/说明）。"""
    if not doc:
        return ""
    d = str(doc).split("#")[0].strip()
    for sep in ("（", "(", " "):
        if sep in d:
            d = d.split(sep)[0].strip()
    if d.startswith("/home/cx/dptest/"):
        return d
    return os.path.join(BASE, d) if d else ""


def _looks_cardref(doc):
    """doc **整字段就是** TSK-xxx / RUL-xxx 卡号 ⇒ 合法（VP 裁定(a)）。
    ★ 刻意不用"句子里含卡号"：那会让 '见 TSK-DEL-0496' 这类人读说明重新混进来，
      正是 doc_missing 的病根。TSK-DEC-0500 的 doc 就是纯卡号 ⇒ 新规则下它**自动合法**，
      所以白名单从 5 张收缩到 4 张（白名单只能收缩，这里就发生了一次）。"""
    import re as _re
    d = str(doc or "").split("#")[0].strip()
    # 不按空格切：'TSK-DEC-0653 裁定 B 的执行前置…' 是句子不是卡号（切了就误判成合法）
    return bool(_re.fullmatch(r"(?:TSK|RUL)-(?:[A-Za-z0-9]+-)*\d+", d))


def fetch_api(timeout=30):
    try:
        with urllib.request.urlopen(API, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8")), None
    except Exception as e:  # noqa: BLE001
        return None, str(e)


def http_code(url, timeout=4):
    try:
        req = urllib.request.Request(url, method="GET")
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status
    except Exception as e:  # noqa: BLE001
        code = getattr(e, "code", None)
        return code or 0


def main():
    ap = _UP(description="总裁台上台链路日对账")
    ap.add_argument("--no-write", action="store_true", help="只打印，不落盘")
    ap.add_argument("--json", action="store_true", help="输出 JSON")
    args = ap.parse_args()

    by_id, no_id = load_registry()
    if not by_id:
        print("RECONCILE_FAIL 真源不可读：%s" % REG)
        return 2

    pending = {rid: r for rid, r in by_id.items() if is_pending_dec(r)}

    # 静态侧：doc 文件存在性
    # ★ 两类分开：doc_missing（红项，必须能消）与 doc_legacy_prose（存量不可满足，单列不混红）
    doc_missing, doc_legacy_prose, legacy_stale = [], [], []
    for rid, r in sorted(pending.items()):
        p = norm_doc(r.get("doc"))
        bad = bool(p) and not os.path.exists(p)
        _is_cardref = _looks_cardref(r.get("doc"))
        bad = bad and not _is_cardref
        if not bad:
            if rid in DOC_LEGACY_PROSE:
                legacy_stale.append({"id": rid, "why": "已不命中（doc 已可解析/卡已不在待裁）"})
            continue
        if rid in DOC_LEGACY_PROSE:
            doc_legacy_prose.append({"id": rid, "doc": r.get("doc"),
                                     "class": "doc_legacy_prose",
                                     "why": DOC_LEGACY_PROSE[rid],
                                     "note": "存量不可满足：doc 只在建单时可写（task-amend 无 --set-doc）"})
        else:
            doc_missing.append({"id": rid, "doc": r.get("doc")})

    # API 侧
    api, err = fetch_api()
    missing, duplicates, doc_link_bad = [], [], []
    board_ids, link_map = [], {}
    api_ok = api is not None
    if api_ok:
        items = api.get("items") or []
        for it in items:
            _id = it.get("id") or it.get("task_id") or "?"
            board_ids.append(_id)
            dl = it.get("doc_link") or ""
            if dl.startswith("/"):
                link_map.setdefault(dl, set()).add(_id)
        seen = {}
        for _id in board_ids:
            seen[_id] = seen.get(_id, 0) + 1
        duplicates = [{"id": k, "count": v} for k, v in seen.items() if v > 1]
        missing = [rid for rid in sorted(pending) if rid not in board_ids]
        for dl in sorted(link_map):
            code = http_code("http://127.0.0.1:8300" + dl)
            if code != 200:
                doc_link_bad.append({"doc_link": dl, "http": code, "cards": sorted(link_map[dl])})

    # queue 对账（legacy 信息项）
    q_total, q_legacy, q_dedup = 0, [], set()
    reg_dedup = {str(r.get("dedup_key")) for r in by_id.values() if r.get("dedup_key")}
    if os.path.isfile(QUEUE):
        for line in open(QUEUE, encoding="utf-8"):
            line = line.strip()
            if not line:
                continue
            try:
                q = json.loads(line)
            except Exception:
                continue
            q_total += 1
            dk = str(q.get("dedup_key") or "")
            if dk:
                q_dedup.add(dk)
                if dk not in reg_dedup:
                    q_legacy.append({"dedup_key": dk, "status": q.get("status"), "doc": q.get("doc")})

    checks = {
        "api_reachable": api_ok,
        "api_error": err,
        "registry_pending_dec": len(pending),
        "registry_pending_ids": sorted(pending),
        "board_items": len(board_ids),
        "missing_on_board": missing,
        "doc_missing": doc_missing,
        "doc_legacy_prose": doc_legacy_prose,
        "legacy_stale": legacy_stale,
        "doc_link_bad": doc_link_bad,
        "duplicates": duplicates,
        "queue_total": q_total,
        "queue_legacy_only": len(q_legacy),
        "queue_legacy_sample": q_legacy[:5],
    }
    ok = api_ok and not missing and not doc_missing and not doc_link_bad and not duplicates
    # doc_legacy_prose 刻意不进 ok：存量不可满足项混进红项，只会训练人跳过这一项（VP 2026-11-28T13:27）
    result = {
        "ts": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "task": "TSK-DEC-20261159",
        "verdict": "PASS" if ok else "FAIL",
        "checks": checks,
    }

    line = "RECONCILE %s | pending_dec=%d board=%d missing=%d doc_missing=%d doc_link_bad=%d dup=%d queue_legacy_only=%d" % (
        result["verdict"], len(pending), len(board_ids), len(missing), len(doc_missing),
        len(doc_link_bad), len(duplicates), len(q_legacy))
    print(line)
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=1))
    else:
        for k, v in (("missing_on_board", missing), ("doc_missing", doc_missing),
                     ("doc_link_bad", doc_link_bad), ("duplicates", duplicates)):
            if v:
                print("  %s: %s" % (k, json.dumps(v, ensure_ascii=False)))

    if not args.no_write:
        os.makedirs(OUTDIR, exist_ok=True)
        stamp = time.strftime("%Y%m%d-%H%M%S")
        out = os.path.join(OUTDIR, "reconcile-%s.json" % stamp)
        with open(out, "w", encoding="utf-8") as f:
            json.dump(result, f, ensure_ascii=False, indent=1)
        with open(os.path.join(OUTDIR, "index.jsonl"), "a", encoding="utf-8") as f:
            f.write(json.dumps({"ts": result["ts"], "verdict": result["verdict"],
                                "pending_dec": len(pending), "missing": len(missing),
                                "doc_missing": len(doc_missing), "doc_link_bad": len(doc_link_bad),
                                "duplicates": len(duplicates)}, ensure_ascii=False) + "\n")
        print("  wrote: %s" % os.path.relpath(out, BASE))

    if not api_ok:
        return 2
    return 0 if ok else 10


if __name__ == "__main__":
    sys.exit(main())
