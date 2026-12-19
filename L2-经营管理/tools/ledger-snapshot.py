#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ledger-snapshot.py — 台账快照轮转（GIT 策略 V1 · 方案 B 的保险）

背景（总裁 2026-12-07 裁「台账方案 B」）：
  台账（data/*.jsonl 等 append-only 真源）移出版本管理；git 不再存它的历史。
  ⇒ 它的历史必须由**快照轮转**接住，否则"移出 git"就等于"没有历史"。

保留策略（写入 data/git-policy.json 的 retention 段，本件按它执行）：
  · 每天留 1 份最新（keep_daily=7）
  · 每周留 1 份最新（keep_weekly=4）
  · 发布归档永久（文件名带 -release- 前缀，永不删）

用法：
  ledger-snapshot.py --create            # 生成一份快照 + 追加索引
  ledger-snapshot.py --create --tag release-2026.12.07   # 发布归档（永久保留）
  ledger-snapshot.py --prune             # 按保留策略删旧快照（默认 dry-run，--apply 才真删）
  ledger-snapshot.py --list              # 列快照与索引
  ledger-snapshot.py --verify <archive>  # 解压到临时目录 + 逐文件 sha256 比对（恢复演练）

判据：tools/_test-ledger-snapshot.py（① 生成 ② 校验通过 ③ 坏包必红 ④ 保留策略真删 ⑤ 索引可追）

rc：0 成功 ｜ 2 参数错 ｜ 3 IO/外部命令失败 ｜ 4 校验不符（坏包）
"""
import argparse
import datetime as dt
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SNAP_DIR = os.environ.get("SNAP_DIR") or os.path.join(BASE, "data/snapshots/ledger")
INDEX = os.path.join(SNAP_DIR, "index.jsonl")
# 默认纳入快照的路径（相对仓库根，glob 不支持，用目录 + 后缀过滤）
DEFAULT_SRC = ["data"]
SUFFIX = (".jsonl",)

KEEP_DAILY = int(os.environ.get("SNAP_KEEP_DAILY", "7"))
KEEP_WEEKLY = int(os.environ.get("SNAP_KEEP_WEEKLY", "4"))


def _now():
    return dt.datetime.now().astimezone()


def collect(src_roots):
    out = []
    for root in src_roots:
        p = root if os.path.isabs(root) else os.path.join(BASE, root)
        if os.path.isfile(p):
            out.append(p)
            continue
        for dirpath, _dirs, names in os.walk(p):
            if "/snapshots/" in dirpath:
                continue                       # 快照自身不入快照
            for n in names:
                if n.endswith(SUFFIX):
                    out.append(os.path.join(dirpath, n))
    return sorted(out)


def sha256_file(path, chunk=1 << 20):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            b = f.read(chunk)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


def members_from_tar(archive):
    """从快照包里回读每个成员的字节并算 sha256 —— 与包内内容严格一致。

    先 zstd -d 解到临时 tar，再流式读成员（不落盘、不整文件进内存）。
    """
    tmpdir = tempfile.mkdtemp(prefix="snap-sha-")
    try:
        plain = os.path.join(tmpdir, "x.tar")
        r = subprocess.run(["zstd", "-d", "-q", "-f", archive, "-o", plain],
                           capture_output=True, text=True)
        if r.returncode != 0:
            raise RuntimeError("解压失败：%s" % (r.stderr or r.stdout)[:200])
        out = []
        with tarfile.open(plain) as tf:
            for m in tf:
                if not m.isfile():
                    continue
                f = tf.extractfile(m)
                h = hashlib.sha256()
                n = 0
                while True:
                    b = f.read(1 << 20)
                    if not b:
                        break
                    h.update(b)
                    n += len(b)
                out.append({"path": m.name, "bytes": n, "sha256": h.hexdigest()})
        return out
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


def do_create(src_roots, tag, quiet=False):
    members = collect(src_roots)
    if not members:
        print("❌ 没有可快照的文件（src=%s）" % src_roots, file=sys.stderr)
        return 2
    os.makedirs(SNAP_DIR, exist_ok=True)
    stamp = _now().strftime("%Y%m%dT%H%M%S")
    name = "ledger-%s%s.tar.zst" % (("-" + tag) if tag else "", stamp)
    arch = os.path.join(SNAP_DIR, name)
    tmp_tar = arch + ".tar.tmp"
    # ① 先打未压缩 tar（记录每文件 sha256 用同一份字节）
    with tarfile.open(tmp_tar, "w") as tf:
        for m in members:
            tf.add(m, arcname=os.path.relpath(m, BASE))
    try:
        r = subprocess.run(["zstd", "-19", "-q", "-f", tmp_tar, "-o", arch],
                           capture_output=True, text=True)
        if r.returncode != 0:
            print("❌ zstd 失败：%s" % (r.stderr or r.stdout)[:300], file=sys.stderr)
            return 3
    finally:
        if os.path.exists(tmp_tar):
            os.unlink(tmp_tar)
    # ★★ 关键修正（2026-12-07 恢复演练当场抓到）：成员 sha256 **必须从 tar 里的字节算**，
    #   不能 tar 完再回头读工作区文件 —— 台账是 append-only 且**随时在被写**（heartbeat timer 每秒都在写
    #   data/health/*.jsonl），回头读到的已经是新内容 ⇒ 校验必然"sha256 不符"，
    #   等于把"工具算错"伪装成"数据被篡改"。实测：首次真实快照 956 个文件里 2 个不符，正是这两类心跳文件。
    man = {
        "ts": _now().isoformat(timespec="seconds"),
        "archive": name,
        "bytes": os.path.getsize(arch),
        "sha256": sha256_file(arch),
        "tag": tag or "",
        "members": members_from_tar(arch),
    }
    with open(INDEX, "a", encoding="utf-8") as f:
        f.write(json.dumps(man, ensure_ascii=False) + "\n")
    if not quiet:
        print("✅ 快照已生成 %s（%.1f MB，%d 个文件）" % (name, man["bytes"] / 1048576, len(members)))
    return 0


def load_index():
    rows = []
    if not os.path.exists(INDEX):
        return rows
    with open(INDEX, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    return rows


def do_prune(apply):
    """保留策略：日留 KEEP_DAILY、周留 KEEP_WEEKLY、release-* 永久。"""
    rows = load_index()
    if not rows:
        print("（索引为空，无需清理）")
        return 0
    rows = sorted(rows, key=lambda r: r.get("ts") or "")
    keep, seen_day, seen_week = set(), {}, {}
    # 从新到旧：先留每日最新、再留每周最新
    for r in reversed(rows):
        if (r.get("tag") or "").startswith("release"):
            keep.add(r["archive"])
            continue
        ts = r.get("ts") or ""
        day = ts[:10]
        iso = dt.date.fromisoformat(day).isocalendar() if day else None
        week = "%s-W%02d" % (iso[0], iso[1]) if iso else ""
        if day and day not in seen_day and len(seen_day) < KEEP_DAILY:
            seen_day[day] = r["archive"]
            keep.add(r["archive"])
            continue
        if week and week not in seen_week and len(seen_week) < KEEP_WEEKLY:
            seen_week[week] = r["archive"]
            keep.add(r["archive"])
    drop = [r for r in rows if r["archive"] not in keep]
    if not drop:
        print("（无过期快照；%d 份全保留）" % len(rows))
        return 0
    print("%s %d 份过期快照（保留 %d 份）：" % ("将删除" if apply else "[dry-run] 会删除", len(drop), len(keep)))
    for r in drop[:10]:
        print("  - %s（%s）" % (r["archive"], r.get("ts")))
    if len(drop) > 10:
        print("  …共 %d 份" % len(drop))
    if not apply:
        print("（加 --apply 才真删）")
        return 0
    for r in drop:
        p = os.path.join(SNAP_DIR, r["archive"])
        if os.path.exists(p):
            os.unlink(p)
    # 索引同步重写（保留仍在盘上的）
    alive = [r for r in rows if os.path.exists(os.path.join(SNAP_DIR, r["archive"]))]
    with open(INDEX, "w", encoding="utf-8") as f:
        for r in alive:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    print("✅ 已删 %d 份，索引剩 %d 份" % (len(drop), len(alive)))
    return 0


def do_verify(archive):
    """恢复演练：解压到临时目录，逐文件 sha256 与索引比对。"""
    arch = archive if os.path.isabs(archive) else os.path.join(SNAP_DIR, archive)
    if not os.path.exists(arch):
        print("❌ 快照不存在：%s" % arch, file=sys.stderr)
        return 2
    name = os.path.basename(arch)
    man = next((r for r in load_index() if r["archive"] == name), None)
    if not man:
        print("❌ 索引里没有 %s（无法比对）" % name, file=sys.stderr)
        return 2
    if sha256_file(arch) != man.get("sha256"):
        print("❌ 快照整体 sha256 与索引不符（包已损坏或被改）", file=sys.stderr)
        return 4
    tmp = tempfile.mkdtemp(prefix="snap-verify-")
    try:
        r = subprocess.run(["zstd", "-d", "-q", "-f", arch, "-o", os.path.join(tmp, "x.tar")],
                           capture_output=True, text=True)
        if r.returncode != 0:
            print("❌ 解压失败：%s" % (r.stderr or r.stdout)[:300], file=sys.stderr)
            return 4
        with tarfile.open(os.path.join(tmp, "x.tar")) as tf:
            tf.extractall(tmp)
        bad = []
        for m in man.get("members") or []:
            p = os.path.join(tmp, m["path"])
            if not os.path.exists(p):
                bad.append((m["path"], "缺文件"))
            elif sha256_file(p) != m["sha256"]:
                bad.append((m["path"], "sha256 不符"))
        if bad:
            print("❌ 恢复校验失败 %d 处：%s" % (len(bad), bad[:3]), file=sys.stderr)
            return 4
        print("✅ 恢复演练通过：%d 个文件 sha256 全部吻合（%s）" % (len(man["members"]), name))
        return 0
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def do_list():
    rows = load_index()
    if not rows:
        print("（暂无快照；先 --create）")
        return 0
    print("%-44s %10s %8s %s" % ("快照", "MB", "文件数", "时间"))
    for r in rows[-12:]:
        print("%-44s %10.1f %8d %s" % (r["archive"], r.get("bytes", 0) / 1048576,
                                       len(r.get("members") or []), r.get("ts")))
    print("共 %d 份（保留策略：日 %d / 周 %d / release 永久）" % (len(rows), KEEP_DAILY, KEEP_WEEKLY))
    return 0


def main():
    ap = argparse.ArgumentParser(description="台账快照轮转（方案 B 的保险）")
    ap.add_argument("--create", action="store_true")
    ap.add_argument("--tag", default="")
    ap.add_argument("--src", action="append", default=None, help="快照源（可多次，默认 data）")
    ap.add_argument("--prune", action="store_true")
    ap.add_argument("--apply", action="store_true", help="prune 真删（默认 dry-run）")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--verify", default=None, metavar="ARCHIVE")
    a = ap.parse_args()
    if a.create:
        return do_create(a.src or DEFAULT_SRC, a.tag)
    if a.prune:
        return do_prune(a.apply)
    if a.verify:
        return do_verify(a.verify)
    if a.list or True:
        return do_list()


if __name__ == "__main__":
    sys.exit(main())
