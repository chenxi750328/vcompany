#!/usr/bin/env python3
"""COG 共识声明写入器 —— claims.jsonl 的唯一写入入口（flock + append-only + 字段校验 + 落痕）。"""
import argparse
import fcntl
import json
import os
import sys
import tempfile
import time
from pathlib import Path
from datetime import datetime

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# ★ 环境变量可覆盖：夹具要能在不碰真库的前提下证明"空 object 被拒"（否则判据只能靠自觉）
CLAIMS_PATH = os.environ.get("MEM_CLAIMS_PATH") or os.path.join(BASE, "reports", "claims.jsonl")
LOG_PATH = os.path.join(BASE, "reports", "evidence", "claims-writes.jsonl")

# COG claim 层字段定义
COG_CLAIM_FIELDS = {
    "timestamp": str,
    "author": str,
    "clone_id": str,
    "namespace": str,
    "action": str,
    "payload": dict,
    "provenance": list,
    "validation": dict,
    "signature": str,
}

def die(code: str, msg: str, rc: int = 2) -> int:
    """默认 rc=2（历史约定，不改动以免批量改调用方行为）。

    ★ 例外 `E_EMPTY_OBJECT` 用 rc=64：按码表分层，64 是「改命令/改入参」——
      空 object 是**调用方 payload 的形状错**，不是环境也不是被测件；用 2 会与"环境失败"同码。
    """
    print(f"mem-claim: {code} {msg}", file=sys.stderr)
    return rc

def lock_path(path: str) -> str:
    return os.path.abspath(path) + ".lock"

def atomic_append(path: str, data: str) -> None:
    """只追加，不覆盖，带 flock 串行。"""
    directory = os.path.dirname(os.path.abspath(path)) or "."
    os.makedirs(directory, exist_ok=True)
    
    # 写入日志
    log_entry = {
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "agent": os.environ.get("DSH_AG", ""),
        "clone": os.environ.get("DSH_CLONE", ""),
        "session": os.environ.get("DSH_SESSION_ID", ""),
        "action": "append",
        "path": path,
        "data_size": len(data.encode()),
        "thread_id": os.getpid(),
    }
    
    # 落痕必须写进 claims-writes.jsonl 本体，锁只用于串行。
    # 旧实现把 log_entry 写进 lock 句柄（lk.write）→ claims-writes.jsonl 从未生成（2026-11-20 CTO 修）。
    os.makedirs(os.path.dirname(LOG_PATH), exist_ok=True)
    with open(lock_path(LOG_PATH), "a+") as lk:
        fcntl.flock(lk.fileno(), fcntl.LOCK_EX)
        try:
            with open(LOG_PATH, "a", encoding="utf-8") as lf:
                lf.write(json.dumps(log_entry, ensure_ascii=False) + "\n")
                lf.flush()
                os.fsync(lf.fileno())
        finally:
            fcntl.flock(lk.fileno(), fcntl.LOCK_UN)
    
    # 追加到 claims.jsonl
    with open(lock_path(path), "a+") as lk:
        fcntl.flock(lk.fileno(), fcntl.LOCK_EX)
        try:
            with open(path, "a", encoding="utf-8") as f:
                f.write(data)
                if not data.endswith("\n"):
                    f.write("\n")
                f.flush()
                os.fsync(f.fileno())
        finally:
            fcntl.flock(lk.fileno(), fcntl.LOCK_UN)

    # ★ 2026-11-27 22:3x（总裁：「跨 AG 共享记忆为何丢失、为何无法回滚」）：
    #   claims.jsonl 自 2026-11-20 起不在 git 跟踪（.gitignore 注释写明总裁裁决「后续迁独立仓」，
    #   至今未迁）⇒ 写侧一旦被整体重写，磁盘上没有任何历史可回滚（今天 20:58 后即为 0 字节）。
    #   这里补最便宜的写侧保险：每次成功追加后，若当天还没有快照，就留一份当日快照。
    #   只复制、不改真源；快照按天去重；保留最近 N 天（默认 14）。
    try:
        _snap_dir = os.environ.get("CLAIMS_SNAPSHOT_DIR") or os.path.join(
            os.path.dirname(os.path.abspath(path)), "backup", "claims")
        _day = datetime.now().strftime("%Y%m%d")
        _snap = os.path.join(_snap_dir, "claims-%s.jsonl" % _day)
        if not os.path.exists(_snap):
            os.makedirs(_snap_dir, exist_ok=True)
            import shutil as _sh
            _sh.copy2(path, _snap)
            _keep = int(os.environ.get("CLAIMS_SNAPSHOT_KEEP") or "14")
            _all = sorted(f for f in os.listdir(_snap_dir) if f.startswith("claims-"))
            for _old in _all[:-_keep] if len(_all) > _keep else []:
                try:
                    os.remove(os.path.join(_snap_dir, _old))
                except OSError:
                    pass
    except Exception as _e:
        print("mem-claim: 快照失败（不影响写入）：%s" % _e, file=sys.stderr)

    # 2026-11-27 总裁令「迁独立仓」：写入成功后自动提交到 .memory-git（与主仓分支操作完全隔离）。
    # 失败不影响写入（记忆优先），只打一行提示。
    try:
        import subprocess as _sp
        _sp.run(["bash", os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                      "memory-repo-commit.sh"),
                 "memory: claim %s" % time.strftime("%Y-%m-%dT%H:%M:%S")],
                capture_output=True, timeout=20)
    except Exception as _e:
        print("mem-claim: 独立仓提交跳过（不影响写入）：%s" % _e, file=sys.stderr)


def validate_triple(payload):
    """★ 陈小九-VP 2026-11-29T03:42 §三/§四：**三元组承诺一个断言，而 object 是空**。

    实测（我按 author/timestamp/payload.object 复算 VP 的数）：claims.jsonl 855 行，
    payload 形态 597 行里 **object 为空 189 行（32%）**，其中 subject 全为 `version:`、predicate 全为 `version`。
    它不是 claim，是问句 —— 而它与真 claim **同形**（同 action/同 namespace/同 payload 结构），
    下游（含小脑告警）无法区分 ⇒ **22% 的共享认知层是空对象占位符，而按条数统计的人会把它算成"认知在增长"**。

    规则（两条都对下游可见，不许静默）：
      · payload 带 `predicate` 且 `object` 为空 ⇒ **拒写**（rc=64 E_EMPTY_OBJECT），并指出缺的是哪个谓词的值
      · 若作者确实只想记"这里提过 X"（索引项，不是断言）⇒ 必须写 `incomplete: true`，
        入库后带该标记：**"抽到了位置但那里没有值"与"没抽到"是两件事，处置不同**（前者该修抽取器，后者该改语料）
    返回 (ok, code, hint)。
    """
    if not isinstance(payload, dict) or "predicate" not in payload:
        return True, "", ""
    obj = payload.get("object")
    empty = obj is None or (isinstance(obj, str) and not obj.strip())
    if not empty:
        return True, "", ""
    pred = payload.get("predicate")
    subj = payload.get("subject")
    if payload.get("incomplete") is True:
        return True, "", ""       # 索引项：带标记入库，下游可过滤
    return (False, "E_EMPTY_OBJECT",
            "三元组 (subject=%r, predicate=%r) 的 object 为空 —— 这是问句不是断言。"
            "二选一：① 修抽取器让它在 object 为空时报错；② 若只想要索引项，加 \"incomplete\": true 再提交"
            % (subj, pred))


def validate_claim_fields(claim: dict) -> bool:
    """校验 COG claim 层字段完整性。"""
    for field, expected_type in COG_CLAIM_FIELDS.items():
        if field not in claim:
            print(f"mem-claim: 缺失字段 '{field}'", file=sys.stderr)
            return False
        if not isinstance(claim[field], expected_type):
            print(f"mem-claim: 字段 '{field}' 类型错误，期望 {expected_type}，实际 {type(claim[field])}", file=sys.stderr)
            return False
    
    # 必填子字段验证
    required_fields = ["timestamp", "author", "clone_id", "namespace", "action", "payload"]
    for field in required_fields:
        if not claim.get(field):
            print(f"mem-claim: 必填字段 '{field}' 为空", file=sys.stderr)
            return False
    
    return True

def main() -> int:
    parser = argparse.ArgumentParser(description="COG claim 层统一写入入口")
    parser.add_argument("--clone", default=os.environ.get("DSH_CLONE", ""),
                       help="当前分身 ID")
    parser.add_argument("--actor", default="",
                       help="执行者 AG ID（兼容 mem-write）")
    parser.add_argument("--namespace", default="",
                       help="命名空间：seat | ws | clone")
    parser.add_argument("--action", default="write",
                       help="动作类型：write | read | delete")
    parser.add_argument("--payload", default="",
                       help="JSON 格式的载荷数据")
    parser.add_argument("--provenance", default="[]",
                       help="来源列表 JSON 字符串")
    parser.add_argument("--validation", default="{}", help="验证结果 JSON 字符串")
    parser.add_argument("--signature", default="",
                       help="数字签名")
    parser.add_argument("--author", default=os.environ.get("DSH_AG", ""),
                       help="作者 AG ID")
    
    args = parser.parse_args()
    
    # 确定 clone
    clone = args.clone.strip()
    if not clone and args.actor:
        clone = args.actor.strip()
    if not clone:
        return die("CLONE_REQUIRED", "必须提供 --clone")
    
    # 确定作者
    author = args.author.strip()
    if not author:
        author = os.environ.get("DSH_AG", "")
    if not author:
        return die("AUTHOR_REQUIRED", "作者 AG ID 不明")
    
    # 构建 COG claim 记录
    timestamp = time.strftime("%Y-%m-%dT%H:%M:%S%z")
    
    claim = {
        "timestamp": timestamp,
        "author": author,
        "clone_id": clone,
        "namespace": args.namespace or "",
        "action": args.action,
        "payload": json.loads(args.payload) if args.payload else {},
        "provenance": json.loads(args.provenance) if args.provenance else [],
        "validation": json.loads(args.validation) if args.validation else {},
        "signature": args.signature,
    }
    
    # 校验字段
    if not validate_claim_fields(claim):
        return 1
    _ok, _code, _hint = validate_triple(claim["payload"])
    if not _ok:
        return die(_code, _hint, rc=64)   # 64=改入参：数据形状错，不入库
    
    # 写入 claims.jsonl
    claim_line = json.dumps(claim, ensure_ascii=False)
    
    try:
        atomic_append(CLAIMS_PATH, claim_line)
        print(f"mem-claim: 成功写入 claims.jsonl (clone={clone}, action={args.action})")
        return 0
    except Exception as e:
        return die("WRITE_FAILED", f"claims.jsonl 写入失败: {e}")

if __name__ == "__main__":
    raise SystemExit(main())
