#!/usr/bin/env python3
"""
拟草稿（未签字）—— COG 评审批注 #10/#11 · WO-REV-存量向量迁移
存量向量重嵌入工具（draft，待总裁/VP 批准后方可作为交付件）

用途：
  写侧 putWithMerge 持久化「写入时刻」的 vec；读侧 embedQueryRaw 按当前 config.embedModel 现算。
  换嵌入模型后，存量行（旧模型 vec 或无标签）不可比 → 读侧 skip(model_mismatch) → 存量事实静默不可召回。
  本工具把「不可比」转成「可比」：append-only 重放覆盖（同 eventId 再 put），不原地改写、不删原行。

判据（可复算）：
  J1 --dry-run   : 分类计数 + config-only 边界判定，退出码 0
  J2 --apply     : 追加 op:put 重放行；原行物理保留（R-09）；先落备份 + sha256
  J3 --verify    : 迁移后 active 行 embedModel==config.embedModel 且 embedDim==实测维度 → incomparable=0
  J4 幂等        : 二次 --dry-run 的 to_reembed = 0
  J5 --rollback  : 恢复备份，sha256 == 迁移前值

复算命令见 WO-REV-存量向量迁移.md §4。
"""
import argparse
import datetime
import hashlib
import json
import os
import shutil
import sys
import urllib.request

DEFAULT_CONFIG = "/home/cx/dptest/config/cognition.json"


def now_iso() -> str:
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


def sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def load_cfg(path: str) -> dict:
    with open(path, "r", encoding="utf-8") as fh:
        cfg = json.load(fh)
    home = os.environ.get("DSH_HOME") or os.path.join(os.path.expanduser("~"), ".dsh")
    sp = cfg.get("storePath", "")
    cfg["storePathResolved"] = sp.replace("$DSH_HOME", home)
    return cfg


def probe_dim(endpoint: str, model: str, timeout: int = 20) -> int:
    url = endpoint.rstrip("/") + "/api/embed"
    body = json.dumps({"model": model, "input": ["cog reembed probe"]}).encode()
    req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        j = json.loads(r.read().decode())
    vecs = j.get("embeddings") or []
    if not vecs:
        raise RuntimeError("embed 返回空向量")
    return len(vecs[0])


def embed_batch(endpoint: str, model: str, texts, timeout: int = 60):
    url = endpoint.rstrip("/") + "/api/embed"
    body = json.dumps({"model": model, "input": list(texts)}).encode()
    req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        j = json.loads(r.read().decode())
    vecs = j.get("embeddings") or []
    if len(vecs) != len(texts):
        raise RuntimeError(f"embed 返回 {len(vecs)} 条，期望 {len(texts)}")
    return vecs


def fold(path: str):
    """按插件 store 语义折叠：op:put 覆盖同 eventId，op:stale 置 stale。返回 [(line_no, rec)] 与 active 集合。"""
    recs = {}
    lines = []
    with open(path, "r", encoding="utf-8") as fh:
        for i, ln in enumerate(fh, 1):
            ln = ln.strip()
            if not ln:
                continue
            lines.append((i, ln))
            try:
                o = json.loads(ln)
            except Exception:
                continue
            if o.get("op") == "put" and o.get("eventId"):
                recs[o["eventId"]] = o
            elif o.get("op") == "stale" and o.get("eventId") in recs:
                recs[o["eventId"]]["state"] = "stale"
                recs[o["eventId"]]["staleReason"] = o.get("reason", "unknown")
    return lines, recs


def classify(recs, target_model, target_dim):
    buckets = {"ok": [], "unlabeled": [], "model_diff": [], "dim_diff": [], "no_vec": []}
    for eid, r in recs.items():
        if r.get("state") != "active":
            continue
        if not r.get("vec"):
            buckets["no_vec"].append(eid)
        elif not r.get("embedModel"):
            buckets["unlabeled"].append(eid)
        elif r.get("embedModel") != target_model:
            buckets["model_diff"].append(eid)
        elif r.get("embedDim") is not None and r.get("embedDim") != target_dim:
            buckets["dim_diff"].append(eid)
        else:
            buckets["ok"].append(eid)
    return buckets


def main() -> int:
    ap = argparse.ArgumentParser(description="COG 存量向量重嵌入（拟草稿）")
    ap.add_argument("--store", default=None, help="store 路径（默认取 config.storePath 解析值）")
    ap.add_argument("--config", default=DEFAULT_CONFIG)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--verify", action="store_true")
    ap.add_argument("--rollback", action="store_true")
    ap.add_argument("--backup", default=None, help="备份路径（默认 <store>.bak-<ts>）")
    ap.add_argument("--batch", type=int, default=8, help="嵌入批大小（与插件 C1 一致 = 8）")
    ap.add_argument("--limit", type=int, default=0, help="最多重嵌入行数（0 = 全部）")
    args = ap.parse_args()

    cfg = load_cfg(args.config)
    store = args.store or cfg["storePathResolved"]
    target_model = cfg.get("embedModel")
    endpoint = cfg.get("embedEndpoint", "http://127.0.0.1:11434")

    print(f"[cog-rev] store      = {store}")
    print(f"[cog-rev] config     = {args.config}")
    print(f"[cog-rev] embedModel = {target_model}  endpoint = {endpoint}")

    if not os.path.exists(store):
        print(f"[cog-rev] store 不存在 → 存量 0 行，无需迁移（config-only 边界：成立，因无存量）")
        return 0

    try:
        target_dim = probe_dim(endpoint, target_model)
    except Exception as e:
        print(f"[cog-rev] 嵌入端点探测失败: {e}")
        return 3
    print(f"[cog-rev] 实测维度   = {target_dim}")

    lines, recs = fold(store)
    buckets = classify(recs, target_model, target_dim)
    need = buckets["unlabeled"] + buckets["model_diff"] + buckets["dim_diff"] + buckets["no_vec"]
    total_active = sum(len(v) for v in buckets.values())

    print(f"[cog-rev] 物理行数   = {len(lines)}  active 行 = {total_active}")
    for k in ("ok", "unlabeled", "model_diff", "dim_diff", "no_vec"):
        print(f"[cog-rev]   {k:<10} = {len(buckets[k])}")
    print(f"[cog-rev] 需重嵌入   = {len(need)}")
    print(f"[cog-rev] config-only 成立边界判定: {'成立（存量全部可比）' if not need else '不成立（存量 ' + str(len(need)) + ' 行不可比）'}")

    if args.rollback:
        bak = args.backup
        if not bak or not os.path.exists(bak):
            print("[cog-rev] rollback 需要 --backup 指向存在的备份文件")
            return 2
        before = sha256(bak)
        shutil.copyfile(bak, store)
        after = sha256(store)
        print(f"[cog-rev] rollback backup sha256 = {before}")
        print(f"[cog-rev] rollback store   sha256 = {after}")
        print("[cog-rev] RESULT: ROLLBACK-" + ("OK" if before == after else "FAIL"))
        return 0 if before == after else 1

    if args.dry_run or not args.apply:
        return 0

    if not need:
        print("[cog-rev] 无需重嵌入（幂等：二次运行 to_reembed = 0）")
        if args.verify:
            print("[cog-rev] RESULT: VERIFY-PASS incomparable=0")
        return 0

    backup = args.backup or f"{store}.bak-{datetime.datetime.now().strftime('%Y%m%d-%H%M%S')}"
    shutil.copyfile(store, backup)
    pre = sha256(store)
    print(f"[cog-rev] 备份       = {backup}  sha256(pre) = {pre}")

    ids = need[: args.limit] if args.limit else need
    appended = 0
    with open(store, "a", encoding="utf-8") as fh:
        for i in range(0, len(ids), args.batch):
            chunk = ids[i:i + args.batch]
            texts = [recs[e].get("text", "") for e in chunk]
            vecs = embed_batch(endpoint, target_model, texts)
            ts = now_iso()
            for eid, vec in zip(chunk, vecs):
                rec = dict(recs[eid])
                rec.pop("op", None)
                rec["vec"] = vec
                rec["embedModel"] = target_model
                rec["embedDim"] = len(vec)
                rec["reembeddedAt"] = ts
                rec["vecOrigin"] = "cog-rev-reembed"
                fh.write(json.dumps({"op": "put", **rec}, ensure_ascii=False) + "\n")
                appended += 1
    post = sha256(store)
    print(f"[cog-rev] 追加重放行 = {appended}  sha256(post) = {post}")

    if args.verify:
        _, recs2 = fold(store)
        b2 = classify(recs2, target_model, target_dim)
        inc = len(b2["unlabeled"]) + len(b2["model_diff"]) + len(b2["dim_diff"]) + len(b2["no_vec"])
        print(f"[cog-rev] verify: active={sum(len(v) for v in b2.values())} ok={len(b2['ok'])} incomparable={inc}")
        print("[cog-rev] RESULT: VERIFY-" + ("PASS" if inc == 0 else "FAIL"))
        return 0 if inc == 0 else 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
