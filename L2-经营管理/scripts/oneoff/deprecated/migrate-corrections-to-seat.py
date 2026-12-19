#!/usr/bin/env python3

#!/usr/bin/env python3
"""把散落在各分身私有层的「总裁纠错」迁移到席位共享层 seat:<席位>。

背景（2026-11-13 总裁同意迁移）：
  自动纠错原来写 scope="private"（user_id=<分身>），实测：
    chenxiaojiu        27 条 correction
    chenxiaojiu-dp     32 条
    chenxiaojiu-qw2     3 条
    seat:chenxiaojiu    0 条   ← 共享层一条都没有
  ⇒ 每个分身各挨一遍同样的骂、各修一遍同样的错。

做法：
  1. 扫各分身命名空间里 tags 含 correction 的条目
  2. 按归一化正文去重（同一句话在多个分身里都出现过只留一条）
  3. 写入 seat 层（scope=seat，服务端按 split("-")[0] 归一成 seat:<席位>）
     带 provenance：metadata.migrated_from=<原 user_id>、migrated_at
  4. 迁成功后把原私有条目 tombstone（否则同一句话会在召回里出现两次）
  5. 写台账 reports/mem-migrate-corrections.jsonl

用法：
  python3 tools/migrate-corrections-to-seat.py                 # 默认 dry-run，只报告
  python3 tools/migrate-corrections-to-seat.py --apply         # 真迁
  python3 tools/migrate-corrections-to-seat.py --apply --keep-originals   # 迁但不删原件
"""
from __future__ import annotations

import os as _os, sys as _sys
if _os.environ.get("ALLOW_ONEOFF_OVERWRITE") != "1" or "--apply" not in _sys.argv:
    print("REFUSED: 一次性脚本默认不执行（ALLOW_ONEOFF_OVERWRITE=1 + --apply 才写）", file=_sys.stderr)
    _sys.exit(2)

import argparse
import collections
import datetime
import hashlib
import json
import re
import sys
import urllib.request

API = "http://127.0.0.1:8766"
LEDGER = "/home/cx/dptest/reports/mem-migrate-corrections.jsonl"

# 已知的 `chenxiaojiu` 系命名空间（席位 + 各分身）。新分身出现时补进来即可。
NAMESPACES = [
    "chenxiaojiu",
    "chenxiaojiu-dp",
    "chenxiaojiu-qw2",
    "chenxiaojiu-main",
    "chenxiaojiu-qwfn",
    "chenxiaojiu-qwfn2",
    "chenxiaojiu-cs-cli",
    "chenxiaojiu-cs-sdk",
    "chenxiaojiu-cs-brg",
]
SEAT_UID = "seat:chenxiaojiu"


def call(path, payload=None, caller="chenxiaojiu", timeout=90):
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(API + path, data=data,
                                 headers={"content-type": "application/json", "x-ag-id": caller})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode())


def norm(text: str) -> str:
    """归一化：去空白、去全角/半角差异带来的噪声，用于跨分身去重。"""
    t = re.sub(r"\s+", "", str(text or ""))
    t = t.replace("【总裁纠错】", "")
    return t


def key_of(text: str) -> str:
    return hashlib.sha256(norm(text).encode("utf-8")).hexdigest()[:20]


# 明显不是「总裁纠错」的条目：会话间交接消息被 CORRECTION_RE 误判进来的。
# 迁进共享层会污染所有分身的召回，所以在这里剔掉。
NOT_A_CORRECTION = re.compile(
    r"【陈小九-[A-Za-z0-9]+\s*→\s*陈小九-|即将重启|【会话间消息|【设计派单|【小脑】|【修正意见"
)


def is_real_correction(text: str) -> bool:
    return bool(text) and not NOT_A_CORRECTION.search(text)


def collect():
    """返回 {namespace: [item...]}（只要 correction 标签的）。"""
    out = {}
    for uid in NAMESPACES:
        try:
            d = call(f"/list?user_id={uid}&all_states=1&limit=5000")
        except Exception as e:  # noqa: BLE001
            print(f"  跳过 {uid}: {str(e)[:60]}")
            continue
        items = []
        for x in d.get("items") or []:
            md = x.get("metadata") or {}
            tg = [str(t).lower() for t in (md.get("tags") or [])]
            if "correction" not in tg:
                continue
            if str(md.get("state") or "").lower() in ("tombstone", "rejected"):
                continue
            if not is_real_correction(str(x.get("memory") or "")):
                continue
            items.append(x)
        if items:
            out[uid] = items
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true", help="真迁（默认 dry-run）")
    ap.add_argument("--keep-originals", action="store_true", help="迁完不 tombstone 原件")
    a = ap.parse_args()

    print("扫描各分身私有层的 correction …")
    groups = collect()
    if not groups:
        print("没有找到任何 correction 条目")
        return 0

    total = sum(len(v) for v in groups.values())
    print("\n原始分布：")
    for uid, items in groups.items():
        print(f"  {uid:22s} {len(items):>3} 条")

    # 跨分身去重：同一归一化正文只保留一份（优先保留时间最早的那条作为出处）
    seen: dict[str, dict] = {}
    dup = collections.Counter()
    for uid, items in groups.items():
        for x in sorted(items, key=lambda y: str(y.get("created_at") or "")):
            k = key_of(x.get("memory"))
            if k in seen:
                dup[k] += 1
                seen[k]["_also_in"].append(uid)
                continue
            seen[k] = {"item": x, "from": uid, "_also_in": []}

    print(f"\n去重后待迁移：{len(seen)} 条（合并了 {sum(dup.values())} 条重复）")
    print(f"目标命名空间：{SEAT_UID}")

    if not a.apply:
        print("\n[dry-run] 样例（前 5 条）：")
        for k, v in list(seen.items())[:5]:
            txt = str(v["item"].get("memory") or "")[:70]
            print(f"  {v['from']:18s} → seat  「{txt}」")
        print("\n加 --apply 真迁。")
        return 0

    # 真迁
    added = failed = 0
    moved_ids = []
    led = open(LEDGER, "a", encoding="utf-8")
    for k, v in seen.items():
        src = v["item"]
        text = str(src.get("memory") or "").strip()
        if not text:
            continue
        md = {
            "tags": ["correction", "pinned"],
            "pinned": True,
            "migrated_from": v["from"],
            "migrated_at": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
            "also_in": sorted(set(v["_also_in"])),
        }
        try:
            # user_id 传原命名空间，服务端按 split("-")[0] 归一成 seat:<席位>
            call("/add", {"text": text, "scope": "seat", "user_id": v["from"],
                          "pinned": True, "tags": ["correction", "pinned"], "metadata": md})
            added += 1
            moved_ids.append((v["from"], str(src.get("id") or "")))
        except Exception as e:  # noqa: BLE001
            failed += 1
            print(f"  失败: {str(e)[:80]}  ← {text[:40]}")
        led.write(json.dumps({"op": "add_seat", "key": k, "from": v["from"],
                              "text": text[:200]}, ensure_ascii=False) + "\n")
    led.flush()

    # 校验 seat 层条数
    try:
        d = call(f"/recent?uids={SEAT_UID}&include_tags=correction&include_unapproved=1&limit=500")
        seat_n = len(d.get("items") or [])
    except Exception:  # noqa: BLE001
        seat_n = -1
    print(f"\n已写入 seat 层：{added} 条（失败 {failed}）；seat 层当前 correction = {seat_n}")

    if a.keep_originals:
        print("--keep-originals：保留原私有条目（召回里会出现重复）")
        led.close()
        return 0

    # tombstone 原件（只在 seat 写入成功后）
    tomb = 0
    for uid, mid in moved_ids:
        if not mid:
            continue
        try:
            call("/tombstone", {"id": mid, "reason": f"已迁移到 {SEAT_UID}（去重：seat 层保留一份）"}, caller=uid)
            tomb += 1
            led.write(json.dumps({"op": "tombstone_origin", "uid": uid, "id": mid},
                                 ensure_ascii=False) + "\n")
        except Exception as e:  # noqa: BLE001
            print(f"  tombstone 失败 {mid}: {str(e)[:60]}")
    led.close()
    print(f"已 tombstone 原私有条目：{tomb} 条")
    print(f"台账：{LEDGER}")

    # 复核：seat 层应 >= added
    try:
        d = call(f"/recent?uids={SEAT_UID}&include_tags=correction&include_unapproved=1&limit=500")
        print(f"复核 seat 层 correction = {len(d.get('items') or [])}")
    except Exception:  # noqa: BLE001
        pass
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
