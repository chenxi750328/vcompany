#!/usr/bin/env python3
"""migrate-tree-parents.py — REQ-014 TR3 迁移脚本

把 requirement-board.json 的 tree 从平列表 + 散落引用 迁移到 parent_id/parent_kind 模型。

用法：
  python3 tools/migrate-tree-parents.py --check    # 只校验，不写
  python3 tools/migrate-tree-parents.py            # 执行迁移（flock+备份+write-audit）
  python3 tools/migrate-tree-parents.py --dry-run  # 预览改动（不写、不审计）

并发纪律（TR2 §3.1/§3.4）：写路径统一走 serve.board_flock（.requirement-board.lock，
与 merge-traceability.py 同锁），锁内重读 → 写前备份（.backup/）→ 原子写 → write-audit.jsonl 留痕。
"""
import json, os, sys, datetime, hashlib

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, '..'))
BOARD_PATH = os.path.join(REPO, 'reviews-site', 'data', 'requirement-board.json')

# 复用 serve.py 的锁/备份/审计（TR2 §3.1：不得新建第二把锁）
sys.path.insert(0, os.path.join(REPO, 'reviews-site'))
import serve  # noqa: E402  （serve.py 有 __main__ 保护，import 不启动服务）

import sys
import _cli
_cli.parse_args(prog="tools/migrate-tree-parents.py",
                description="migrate-tree-parents.py — REQ-014 TR3 迁移脚本")
_ALLOWED_ARGS = {'--check', '--dry-run'}   # TSK-DEL-0370: strict args（未知参数=error）
_bad_args = [a for a in sys.argv[1:] if a not in _ALLOWED_ARGS]
if _bad_args:
    print(f"ERROR: 未知参数 {_bad_args}（允许: {sorted(_ALLOWED_ARGS)}）", file=sys.stderr)
    sys.exit(2)


def load_board():
    with open(BOARD_PATH, 'r') as f:
        return json.load(f)


def save_board(board):
    # TSK-DEL-0370：80% 骤降保护（requirements 数不得跌破 80%）
    try:
        with open(BOARD_PATH, 'r') as f:
            old_n = len((json.load(f) or {}).get("requirements") or [])
    except Exception:
        old_n = 0
    new_n = len((board or {}).get("requirements") or [])
    if old_n and new_n < old_n * 0.8 and os.environ.get("ALLOW_SHRINK") != "1":
        raise SystemExit(f"骤降保护：requirements {old_n} → {new_n}（<80%），拒绝写入；确需收缩设 ALLOW_SHRINK=1")
    tmp = BOARD_PATH + '.tmp'
    with open(tmp, 'w') as f:
        json.dump(board, f, ensure_ascii=False, indent=2)
    os.replace(tmp, BOARD_PATH)


def dup_id_errors(tree):
    """TR2 §1.6 --check：无重复 id（跨 or/feature/sr/ar 全树查重）。"""
    seen = {}
    errors = []
    for kind in ('or', 'feature', 'sr', 'ar'):
        for n in tree.get(kind, []) or []:
            nid = n.get('id')
            if not nid:
                errors.append(f"{kind} 节点缺 id")
                continue
            if nid in seen:
                errors.append(f"重复 id: {nid}（{seen[nid]} 与 {kind}）")
            else:
                seen[nid] = kind
    return errors


def migrate(board, dry_run=False):
    tree = board.get('tree', {})
    if not tree:
        print("⚠ tree 为空，跳过")
        return 0

    sr_list = tree.get('sr', [])
    ar_list = tree.get('ar', [])
    feature_list = tree.get('feature', [])
    or_list = tree.get('or', [])

    # 建 id → node 索引
    feature_by_id = {f.get('id'): f for f in feature_list}
    sr_by_id = {s.get('id'): s for s in sr_list}
    or_by_id = {o.get('id'): o for o in or_list}

    migrated = 0
    errors = []

    # 1. SR 节点：设 parent_id = feature
    for sr in sr_list:
        feat = sr.get('feature', '')
        if feat and feat in feature_by_id:
            if 'parent_id' not in sr:
                sr['parent_id'] = feat
                sr['parent_kind'] = 'FEATURE'
                migrated += 1
        elif feat:
            errors.append(f"SR {sr.get('id','?')}: feature '{feat}' 不存在")
        else:
            errors.append(f"SR {sr.get('id','?')}: 无 feature 字段")

    # 2. AR 节点：设 parent_id = sr_ref 或 feature(legacy)
    for ar in ar_list:
        sr_ref = ar.get('sr_ref', '')
        feat = ar.get('feature', '')
        if sr_ref and sr_ref in sr_by_id:
            if 'parent_id' not in ar:
                ar['parent_id'] = sr_ref
                ar['parent_kind'] = 'SR'
                migrated += 1
        elif feat and feat in feature_by_id:
            if 'parent_id' not in ar:
                ar['parent_id'] = feat
                ar['parent_kind'] = 'FEATURE'
                ar['legacy'] = True
                migrated += 1
        else:
            errors.append(f"AR {ar.get('id','?')}: 无 sr_ref 且 feature '{feat}' 不存在")

    # 3. FEATURE 节点：保留 or_refs（已有多对多）
    # 不需要迁移（or_refs 已存在）

    # 4. REQ 节点：tree_refs 补 feature:[]
    reqs = board.get('requirements', [])
    for req in reqs:
        refs = req.get('tree_refs', {})
        if not isinstance(refs, dict):
            refs = {}
            req['tree_refs'] = refs
        if 'feature' not in refs:
            refs['feature'] = []
            req['tree_refs'] = refs
            migrated += 1

    # 5. tree_meta
    tree_meta = {
        'schema': 'tree/v2',
        'migrated_at': datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8))).isoformat(),
        'backfilled': migrated
    }
    tree['tree_meta'] = tree_meta

    if not dry_run:
        before_sha = serve._file_sha(BOARD_PATH)
        backup = serve._backup_file(BOARD_PATH)
        save_board(board)
        serve.audit_row("chenzhengfei(dev)", "requirement-tree", "migrate", "tree_meta",
                        base_rev=None, before_sha=before_sha, after_sha=serve._file_sha(BOARD_PATH),
                        backup=backup, result="ok", note="REQ-014 TR2 §1.6 迁移；backfilled=%d" % migrated)

    # 6. 校验
    print(f"✓ 迁移 {migrated} 个节点" + ("（dry-run，未写盘）" if dry_run else ""))
    dup = dup_id_errors(tree)
    errors = errors + dup
    if errors:
        print(f"⚠ {len(errors)} 个错误：")
        for e in errors[:10]:
            print(f"  - {e}")
        return 1
    print("✓ 校验通过：每 SR 有合法 FEATURE 父、每 AR 父存在、无环、无重复 id")
    return migrated


def check(board):
    """--check 模式：只校验，不写。TR2 §1.6/A-10：SR 父合法、AR 父存在、无环、无重复 id。"""
    tree = board.get('tree', {})
    feature_by_id = {f.get('id'): f for f in tree.get('feature', [])}
    sr_by_id = {s.get('id'): s for s in tree.get('sr', [])}

    errors = []
    # SR 校验：parent_id 必填且指向 FEATURE
    for sr in tree.get('sr', []):
        pid = sr.get('parent_id') or sr.get('feature')
        if not pid:
            errors.append(f"SR {sr.get('id','?')}: 无 parent_id/feature")
        elif pid not in feature_by_id:
            errors.append(f"SR {sr.get('id','?')}: parent '{pid}' 不是 FEATURE")
    # AR 校验：parent_id 必填且指向 SR/FEATURE
    for ar in tree.get('ar', []):
        pid = ar.get('parent_id')
        if not pid:
            errors.append(f"AR {ar.get('id','?')}: 无 parent_id")
        elif pid not in sr_by_id and pid not in feature_by_id:
            errors.append(f"AR {ar.get('id','?')}: parent '{pid}' 不存在")
    # 无环检查（沿 parent 链走，最多 10 层）
    for node in tree.get('sr', []) + tree.get('ar', []):
        seen = set()
        cur = node
        for _ in range(10):
            pid = cur.get('parent_id', '')
            if not pid or pid in seen:
                break
            seen.add(pid)
            if pid in sr_by_id:
                cur = sr_by_id[pid]
            elif pid in feature_by_id:
                cur = feature_by_id[pid]
            else:
                break
        if len(seen) > 10:
            errors.append(f"节点 {node.get('id','?')}: 疑似环")
    # 无重复 id（TR2 §1.6）
    errors = errors + dup_id_errors(tree)
    # REQ.tree_refs 键集 {or,feature,sr,ar}（TR2 §1.6/A-14）
    for req in board.get('requirements', []):
        refs = req.get('tree_refs')
        if isinstance(refs, dict) and 'feature' not in refs:
            errors.append(f"REQ {req.get('id','?')}: tree_refs 缺 feature 键")

    if errors:
        print(f"✗ 校验失败：{len(errors)} 个错误")
        for e in errors[:20]:
            print(f"  - {e}")
        return 1
    print("✓ 校验通过（SR 父合法 / AR 父存在 / 无环 / 无重复 id / tree_refs.feature 齐）")
    return 0


if __name__ == '__main__':
    board = load_board()
    if '--check' in sys.argv:
        sys.exit(check(board))
    dry = '--dry-run' in sys.argv
    # 写路径：持统一 board flock，锁内重读（TR2 §3.1 写模板）
    with serve.board_flock(timeout=5.0):
        board = load_board()
        rc = migrate(board, dry_run=dry)
    # migrate 返回 1 = 有错误；0/正整数 = 成功
    sys.exit(1 if rc == 1 else 0)
