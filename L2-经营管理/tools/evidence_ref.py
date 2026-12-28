#!/usr/bin/env python3
"""evidence_ref.py — 证据 ref 单一解析函数（CCB-20261210 STAGE-JUDGE 决议 §2.2 / TSK-DEL-0954 T4）。

决议七条（reports/ccb/CCB-20261210-会议纪要.md commit=d1c41ee0 §2.2 :82-90）：
  ① 单一解析函数 evidence_ref → (kind, target, valid, reason)，只一处实现，
     门禁（task-gate.py C2）与催办（exception-candidates.py）都只调它；
  ② 卡A语义 `stage:<task_id>:<queue_id>` = 已上台等待裁决合法；
     stage: 纳入 kind 白名单，并强制校验 queue_id 真实存在于总裁台面；
  ③ 反例 `stage:TSK-XXX:not-exist`（台面无此 id）⇒ invalid ⇒ 门禁 C2 fail、催办不计合法等待；
  ④ acceptance1：同一输入 ⇒ 同一结论（纯函数 + 表驱动验证 tools/_test-evidence-ref.py）；
  ⑦ late_evidence 保留（本函数只管判，不管时序）。

设计口径（交付件 TSK-DEL-0954 记录）：
  - 纯 ref 函数：不吃 card_id 上下文。否则催办侧（有卡 id）与门禁侧（只有 ref）
    对同一 ref 仍可能不同结论，§2.1 冲突未消解。
  - stage 台面 = 队列 ∪ board 两层（stage-orphan-check.py:72-84 先例）：
      队列层：reports/president-pending-queue.jsonl 每行的 id / task_id 字段；
      board 层：reviews-site/data/pending-rulings.json 的
        president_items / archived_items / display_visible / display_folded
        × task_id / id / card_id / target 字段。
    CCB §2.2.2 字面只写队列；board 层是 v1 教训「只查队列 = 把部分判据当判据」
    （31 孤儿中 27 在 board）的修正，两层合并后判据才是「总裁台面」全集。
  - 规范形态强校验：segs[0] 匹配 TSK-<CAT>-<NUM> 时按 §2.2.2 卡A语义，
    只认末段（queue_id）命中台面；其余形态按任一段命中。
    真实卡面 4 段形态 stage:<category>:<doc>[:<target>]（stage-president-item.py:1735 写入）
    的 segs[0] 是类别 id（6 官方类别 + 扩展），不会是 TSK-*，两分支不冲突。
  - fail-closed：台面文件缺失/不可读 ⇒ 该层贡献空集 ⇒ stage 判 invalid（不静默放行）。
  - 队列行不删除（CCB 字面是存在性）：queued/superseded/withdrawn/closed 任意 status
    的行都算「在台面」；status 过滤是 stage-orphan-check.py 的活，不是本函数的活。
"""
import datetime as dt
import json
import os
import re
import subprocess

__all__ = ["parse_evidence_ref", "load_stage_surface"]

_KINDS = ("commit", "ci", "browser", "log", "stage")
_CANONICAL_TASK_RE = re.compile(r"^TSK-[A-Z]+-[0-9]+$")
_STALE_SECONDS = 90 * 86400  # 与 task-gate C2 原口径一致：产物超 90 天不作为证据


def _default_root():
    return os.environ.get("DPT_ROOT") or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def load_stage_surface(queue_path=None, board_path=None):
    """总裁台面 id 全集 = 队列 {id, task_id} ∪ board {四列表 × 四字段}。

    返回 (surface: set[str], meta: dict)。文件缺失 ⇒ 该层贡献空集（fail-closed 由调用方语义保证）。
    """
    root = _default_root()
    queue_path = queue_path or os.path.join(root, "reports", "president-pending-queue.jsonl")
    board_path = board_path or os.path.join(root, "reviews-site", "data", "pending-rulings.json")
    surface, meta = set(), {"queue_path": queue_path, "board_path": board_path,
                            "queue_rows": 0, "board_items": 0, "queue_readable": False,
                            "board_readable": False}
    if os.path.exists(queue_path):
        try:
            with open(queue_path, encoding="utf-8", errors="replace") as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        d = json.loads(line)
                    except Exception:
                        continue
                    for key in ("id", "task_id"):
                        v = d.get(key)
                        if v:
                            surface.add(str(v))
                    meta["queue_rows"] += 1
            meta["queue_readable"] = True
        except Exception:
            pass
    if os.path.exists(board_path):
        try:
            with open(board_path, encoding="utf-8", errors="replace") as f:
                bd = json.load(f)
            for k in ("president_items", "archived_items", "display_visible", "display_folded"):
                for it in (bd.get(k) or []):
                    if not isinstance(it, dict):
                        continue
                    for kk in ("task_id", "id", "card_id", "target"):
                        v = it.get(kk)
                        if v:
                            surface.add(str(v))
                    meta["board_items"] += 1
            meta["board_readable"] = True
        except Exception:
            pass
    meta["surface_size"] = len(surface)
    return surface, meta


def _parse_commit(ident, root):
    if not re.fullmatch(r"[0-9a-f]{7,40}", ident):
        return False, {}, "commit 需 7–40 位 hex"
    try:
        out = subprocess.run(["git", "-C", root, "show", "-s",
                              "--format=%H%x1f%an%x1f%ae%x1f%ad", "--date=iso-strict", ident],
                             capture_output=True, text=True, timeout=20)
    except Exception as e:
        return False, {}, "git 调用失败: %s" % e
    if out.returncode != 0 or not out.stdout.strip():
        return False, {}, "commit 不存在: %s" % ident
    h, an, ae, ad = out.stdout.strip().split("\x1f")
    if "@vcompany.local" not in ae:
        return False, {}, "commit 作者非公司身份（%s <%s>），不可作为证据" % (an, ae)
    return True, {"kind": "commit", "sha": h, "author": an, "email": ae, "at_iso": ad}, ""


def _parse_artifact(kind, ident, root):
    p = ident if os.path.isabs(ident) else os.path.join(root, ident)
    if not os.path.exists(p):
        return False, {}, "%s 产物不存在: %s" % (kind, p)
    st = os.stat(p)
    if st.st_size == 0:
        return False, {}, "%s 产物为空: %s" % (kind, p)
    if st.st_mtime < (dt.datetime.now().timestamp() - _STALE_SECONDS):
        return False, {}, "%s 产物超过 90 天，不作为本次证据" % kind
    rel = os.path.relpath(p, root) if p.startswith(root) else p
    return True, {"kind": kind, "path": rel, "bytes": st.st_size, "mtime": int(st.st_mtime)}, ""


def _parse_stage(rest, queue_path, board_path):
    segs = [s.strip() for s in rest.split(":") if s.strip()]
    surface, meta = load_stage_surface(queue_path=queue_path, board_path=board_path)
    if not segs:
        return False, {"kind": "stage", "segments": [], "surface_size": meta["surface_size"]}, \
            "stage: 缺少内容（规范形态 stage:<task_id>:<queue_id>）"
    canonical = bool(_CANONICAL_TASK_RE.match(segs[0]))
    if canonical:
        # §2.2.2 卡A语义：强制校验 queue_id（末段）真实存在于台面
        qid = segs[-1]
        info = {"kind": "stage", "segments": segs, "canonical": True, "target": qid,
                "surface_size": meta["surface_size"],
                "surface_readable": meta["queue_readable"] or meta["board_readable"]}
        if qid in surface:
            return True, info, "已上台等待裁决（规范形态 queue_id 在台面: %s）" % qid
        return False, info, "stage 队列 id 不存在于总裁台面: %s（queue ∪ board 均无命中；规范形态按 §2.2.2 强校验末段）" % qid
    hits = [s for s in segs if s in surface]
    info = {"kind": "stage", "segments": segs, "canonical": False,
            "target": hits[0] if hits else segs[-1],
            "surface_size": meta["surface_size"],
            "surface_readable": meta["queue_readable"] or meta["board_readable"]}
    if hits:
        return True, info, "已上台等待裁决（台面命中: %s）" % hits[0]
    return False, info, "stage 证据未命中总裁台面（各段均未命中 queue ∪ board；台面 id 数=%d）" % meta["surface_size"]


def parse_evidence_ref(ref, root=None, queue_path=None, board_path=None):
    """解析证据 ref → {"kind", "target", "valid", "reason", "info"}。

    kind ∈ commit|ci|browser|log|stage。纯函数：同一输入 ⇒ 同一结论（§2.2.4）。
    root 只影响 ci/browser/log 的相对路径与 commit 的 git -C；台面路径可注入（测试用 tempfile 隔离）。
    """
    root = root or _default_root()
    ref = str(ref or "")
    if ":" not in ref:
        return {"kind": None, "target": None, "valid": False,
                "reason": "证据格式应为 <kind>:<id>（允许 commit|ci|browser|log|stage）", "info": {}}
    kind, rest = ref.split(":", 1)
    kind, rest = kind.strip().lower(), rest.strip()
    if kind == "commit":
        ok, info, reason = _parse_commit(rest, root)
        return {"kind": "commit" if ok else None, "target": info.get("sha"),
                "valid": ok, "reason": reason or "commit 证据有效", "info": info if ok else {}}
    if kind in ("ci", "browser", "log"):
        ok, info, reason = _parse_artifact(kind, rest, root)
        return {"kind": kind if ok else None, "target": info.get("path"),
                "valid": ok, "reason": reason or "%s 产物证据有效" % kind, "info": info if ok else {}}
    if kind == "stage":
        ok, info, reason = _parse_stage(rest, queue_path, board_path)
        return {"kind": "stage" if ok else None, "target": info.get("target"),
                "valid": ok, "reason": reason, "info": info if ok else {}}
    return {"kind": None, "target": None, "valid": False,
            "reason": "未知证据类型: %s（允许 commit|ci|browser|log|stage）" % kind, "info": {}}


if __name__ == "__main__":
    import sys as _sys
    _ref = _sys.argv[1] if len(_sys.argv) > 1 else ""
    print(json.dumps(parse_evidence_ref(_ref), ensure_ascii=False, indent=1))