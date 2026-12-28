#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""repair-ledger-nul.py —— 台账 NUL(0x00) 填充损伤的**原位修复器**（TSK-DEL-0659）

与 check-ledger-nul.py 的分工（刻意的）：
  · `check-ledger-nul.py` 只读、不动 —— NUL 段是"那次写入失败"的唯一物证，检测器不该顺手改证据。
  · 本工具才动手修，且**先把物证落盘再改**（--evidence-out，默认 reports/evidence/<ts>/）。

修法（0629 A4：append-only 不得靠删行修好）：
  对每条含 0x00 的行：去掉 0x00 后**仍必须是合法 JSON** 才允许替换；行数、行序、其余字节一字不动。
  ⇒ 去掉 NUL 后仍解析不了 ⇒ 该行**拒修**并报出位置（不猜、不补、不删）。

并发安全（chats.jsonl 是活文件，ag-chat 随时可能在 append）：
  改之前记 (size, mtime_ns)，写 tmp 后**重新 stat 原文件**再比对；不一致 ⇒ 说明有人 append 过，
  本轮作废重来（最多 5 次）。绝不"读到旧内容就整篇覆盖"，那会把并发的 append 吞掉。

用法：
    python3 tools/repair-ledger-nul.py --file data/dispatch/chats.jsonl --check
    python3 tools/repair-ledger-nul.py --file data/dispatch/chats.jsonl --apply \
        --evidence-out reports/evidence/TSK-DEL-0659
退出码：0 = 干净或修完；1 = 有拒修行 / CAS 重试用尽；2 = 参数/文件错误
"""
import argparse
import hashlib
import json
import os
import shutil
import sys
import time

ROOT = "/home/cx/dptest"


def _scan_bytes(path):
    with open(path, "rb") as f:
        return f.readlines()


def _parse_lenient(raw: bytes):
    """去 NUL 后能否解析。返回 (ok, obj_or_err)"""
    try:
        return True, json.loads(raw.replace(b"\x00", b"").decode("utf-8"))
    except Exception as e:
        return False, "%s: %s" % (type(e).__name__, e)


def _damaged(lines):
    return [(i, ln) for i, ln in enumerate(lines, 1) if b"\x00" in ln]


def _save_evidence(path, damaged, out_dir):
    os.makedirs(out_dir, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    base = os.path.join(out_dir, "nul-%s" % stamp)
    manifest = {"file": os.path.abspath(path), "ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
                "total_lines": None, "damaged": []}
    for lineno, raw in damaged:
        p = "%s-L%d.orig.bin" % (base, lineno)
        with open(p, "wb") as f:
            f.write(raw)
        manifest["damaged"].append({
            "line": lineno, "bytes": len(raw), "nul_count": raw.count(b"\x00"),
            "starts_with_nul": raw[:1] == b"\x00",
            "sha256": hashlib.sha256(raw).hexdigest(),
            "evidence_file": os.path.relpath(p, ROOT) if p.startswith(ROOT) else p,
        })
    return manifest, base + ".manifest.json"


def _verify_line_count(before, after):
    """A4 不变式：行数守恒（显式判据，不依赖 assert）。"""
    return len(before) == len(after)


def repair_inplace(path, evidence_out):
    """★ 陈方思 14:04 建议的下一版修法：**NUL 原地改写成空格（等长）**。

    这次损伤的形态是"行首/行内 NUL 填充"，而 JSON 允许前后空白 ⇒ 等长替换即可让 json.loads 成功。
    好处（他 /tmp 实测 + 我在这里做判据）：
      · 文件大小不变、**行偏移全不变**（后面每行的字节位置不动）
      · **不换 inode**（并发 append 一个都吞不掉 —— 这是 rename+CAS 做不到的）
      · 不需要 44MB 整份备份（只留行级原件即可）
    前置判据（不满足就**不修**，回落 --apply 的 rename 路径）：
      · 含 NUL 行"把 NUL 换成空格后"必须能解析；否则拒修
    物证：仍先落盘行级原始字节（等长覆盖后文件里再也看不到 NUL，这是唯一物证）。
    """
    st0 = os.stat(path)
    lines = _scan_bytes(path)
    damaged = _damaged(lines)
    if not damaged:
        return {"ok": True, "changed": 0, "reason": "no-nul", "lines": len(lines), "mode": "inplace"}
    if evidence_out:
        manifest, mpath = _save_evidence(path, damaged, evidence_out)
        manifest["total_lines"] = len(lines)
        manifest["mode"] = "inplace(equal-length NUL→space)"
        with open(mpath, "w", encoding="utf-8") as f:
            json.dump(manifest, f, ensure_ascii=False, indent=1)
        print("[evidence] 原始字节已留档：%s" % os.path.relpath(mpath, ROOT))

    # 算出每个 NUL 的**绝对偏移**，并逐行验证"换成空格后可解析"
    offsets, bad = [], []
    pos = 0
    by_line = {n: raw for n, raw in damaged}
    for i, raw in enumerate(lines, 1):
        if i in by_line:
            patched = raw.replace(b"\x00", b" ")
            try:
                json.loads(patched.decode("utf-8"))
                ok = True
            except Exception as e:
                ok, err = False, "%s: %s" % (type(e).__name__, e)
            if not ok:
                bad.append((i, err))
            for j, b in enumerate(raw):
                if b == 0:
                    offsets.append(pos + j)
        pos += len(raw)
    if bad:
        print(json.dumps({"ok": False, "code": 1, "reason": "refused-inplace",
                          "refused": [{"line": n, "why": w} for n, w in bad]}, ensure_ascii=False, indent=1))
        return {"ok": False, "changed": 0, "refused": len(bad), "mode": "inplace"}

    # 等长原地覆盖：只写这些偏移，不新建文件、不换 inode
    with open(path, "r+b") as f:
        for off in offsets:
            f.seek(off)
            f.write(b" ")
        f.flush()
        os.fsync(f.fileno())
    st1 = os.stat(path)
    after_lines = _scan_bytes(path)
    ok = (_verify_line_count(lines, after_lines)
          and st1.st_size == st0.st_size
          and not _damaged(after_lines))
    return {"ok": bool(ok), "changed": len(damaged), "lines": len(after_lines), "mode": "inplace",
            "nul_replaced": len(offsets), "size_before": st0.st_size, "size_after": st1.st_size,
            "ino_changed": os.stat(path).st_ino != st0.st_ino}


def _backup_before_stat(path):
    """在 stat 之前做备份快照，返回 bak 路径（失败返回 ""，不影响修复）。

    ★ 优先 os.link：**O(1) 硬链接快照**，把"44MB 拷贝"从并发窗口里彻底拿掉；
      链接在同一目录（同文件系统）⇒ os.replace 换目录项后，旧 inode 仍由 bak 持有，内容即修复前原件。
      硬链接失败（跨设备/被禁）才回落 shutil.copy2 —— 那时它在 stat 之前，不构成吞 append 的窗口。
    """
    bak = "%s.bak-%s" % (path, time.strftime("%Y%m%d-%H%M%S"))
    try:
        os.link(path, bak)
        return bak
    except Exception:
        pass
    try:
        shutil.copy2(path, bak)
        return bak
    except Exception as e:
        print("[backup] 备份失败（不阻断修复）：%s" % e, file=sys.stderr)
        return ""


def _prune_baks(path, keep=2, max_age_days=30):
    """陈方思 14:04 建议：整份 .bak 只是"核验时省事"的便利件 ⇒ 留最近 keep 份 / 超龄删。"""
    d, base = os.path.split(path)
    try:
        cands = sorted(f for f in os.listdir(d or ".") if f.startswith(base + ".bak-"))
    except Exception:
        return []
    now = time.time()
    removed = []
    for f in cands[:-keep] if keep > 0 else cands:
        fp = os.path.join(d or ".", f)
        try:
            if now - os.stat(fp).st_mtime > max_age_days * 86400:
                os.unlink(fp)
                removed.append(f)
        except Exception:
            pass
    return removed


def repair(path, evidence_out):
    _ev_saved = False
    for attempt in range(1, 6):
        # ★ TSK-DEL-0659-R1（陈方思第二席复核指出）：备份**必须在 stat 之前**。
        # 旧版把 shutil.copy2(44MB, 20~80ms) 放在 st1 比对与 os.replace 之间 ⇒ 该窗口内的并发
        # append 会写进旧 inode，随后 os.replace 换掉目录项 ⇒ **静默消失**；而行数还可能变多，
        # 让"丢了什么"伪装成"多了什么"。故备份前置，check→act 只剩一个原子 os.replace。
        bak = _backup_before_stat(path)
        st0 = os.stat(path)
        lines = _scan_bytes(path)
        damaged = _damaged(lines)
        if not damaged:
            return {"ok": True, "changed": 0, "reason": "no-nul", "lines": len(lines)}

        # ① 物证先落盘（**只落一次**：CAS 重试会再进这个循环，重复落盘会产生多份同名目证）
        if evidence_out and not _ev_saved:
            manifest, mpath = _save_evidence(path, damaged, evidence_out)
            manifest["total_lines"] = len(lines)
            with open(mpath, "w", encoding="utf-8") as f:
                json.dump(manifest, f, ensure_ascii=False, indent=1)
            _ev_saved = True
            print("[evidence] 原始字节已留档：%s" % os.path.relpath(mpath, ROOT))

        # ② 逐行判定：能修才修
        fixed, refused = [], []
        for lineno, raw in damaged:
            ok, obj = _parse_lenient(raw)
            if ok:
                new = raw.replace(b"\x00", b"")
                if not new.endswith(b"\n"):
                    new += b"\n"
                fixed.append((lineno, new))
            else:
                refused.append((lineno, obj))
        if refused:
            print(json.dumps({"ok": False, "code": 1, "reason": "refused",
                              "refused": [{"line": n, "why": w} for n, w in refused]},
                             ensure_ascii=False, indent=1))
            return {"ok": False, "changed": 0, "refused": len(refused)}

        out = []
        fixed_map = dict(fixed)
        for i, ln in enumerate(lines, 1):
            out.append(fixed_map.get(i, ln))

        # ③ CAS：写 tmp 后重 stat 原文件，变了就重来（不吞并发 append）
        tmp = path + ".repair-tmp"
        with open(tmp, "wb") as f:
            f.writelines(out)
        st1 = os.stat(path)
        if (st1.st_size, st1.st_mtime_ns) != (st0.st_size, st0.st_mtime_ns):
            os.unlink(tmp)
            time.sleep(0.05)
            continue
        # 行数守恒自校验（A4：不得靠删行修好）
        # ★ 不许用 assert 表达业务不变式：python3 -O 下断言整体消失 ⇒ 那时这条不变式根本没人查。
        if not _verify_line_count(lines, out):
            os.unlink(tmp)
            print(json.dumps({"ok": False, "code": 1, "reason": "line-count-changed",
                              "before": len(lines), "after": len(out)}, ensure_ascii=False))
            return {"ok": False, "changed": 0, "reason": "line-count-changed"}
        os.replace(tmp, path)
        pruned = _prune_baks(path)
        return {"ok": True, "changed": len(fixed), "lines": len(out), "attempt": attempt,
                "backup": os.path.relpath(bak, ROOT) if bak else "",
                "pruned_baks": pruned, "fixed_lines": [n for n, _ in fixed]}
    return {"ok": False, "code": 1, "reason": "cas-retry-exhausted"}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--file", required=True)
    ap.add_argument("--check", action="store_true", help="只报不改")
    ap.add_argument("--apply", action="store_true", help="真修（先落物证）")
    ap.add_argument("--inplace", action="store_true",
                    help="等长原地覆盖（NUL→空格）：不换 inode、行偏移不变、并发 append 不丢（推荐）")
    ap.add_argument("--evidence-out", default=os.path.join(ROOT, "reports", "evidence", "nul-repair"))
    a = ap.parse_args()
    if not (a.check or a.apply):
        print("须给 --check 或 --apply", file=sys.stderr)
        return 2
    path = a.file if os.path.isabs(a.file) else os.path.join(ROOT, a.file)
    if not os.path.exists(path):
        print("文件不存在: %s" % path, file=sys.stderr)
        return 2
    lines = _scan_bytes(path)
    damaged = _damaged(lines)
    report = {"file": path, "total_lines": len(lines),
              "damaged_count": len(damaged),
              "damaged": [{"line": n, "bytes": len(r), "nul_count": r.count(b"\x00"),
                           "parsable_after_strip": _parse_lenient(r)[0]} for n, r in damaged]}
    if a.check or not damaged:
        print(json.dumps(report, ensure_ascii=False, indent=1))
        return 0 if not damaged else 1
    res = repair_inplace(path, a.evidence_out) if a.inplace else repair(path, a.evidence_out)
    report["repair"] = res
    report["after"] = {"total_lines": len(_scan_bytes(path)),
                       "damaged_count": len(_damaged(_scan_bytes(path)))}
    print(json.dumps(report, ensure_ascii=False, indent=1))
    return 0 if res.get("ok") and report["after"]["damaged_count"] == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
