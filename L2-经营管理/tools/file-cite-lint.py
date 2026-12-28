#!/usr/bin/env python3
"""引用坐标自检：给一个 `路径[:行号]`，列出仓里**所有同名副本**并指明哪一份是权威。

★ 由来（陈方弦 2026-11-30T22:0x §④）：我信里写 `reviews-site/data/ruling-signs.jsonl:531` 缺目录，
  他说仓里有 3 份副本 —— 现跑是 **12 份**（11 个 .worktrees + 主工作树）。
  这正是我自己在 e3705b 立的规则「file_checked 必须是绝对路径」第三次被踩。
★ 判据：**相对路径不是坐标，是候选集**；引用必须给绝对路径 + 行号 + 该文件的 blob/mtime，
  否则读者无法知道你在指哪一份（而 .worktrees 里的副本会静默过期）。

用法：
  python3 tools/file-cite-lint.py reviews-site/data/ruling-signs.jsonl:531
  python3 tools/file-cite-lint.py --self            # 扫我自己的台账里有没有相对 file_checked
"""
import hashlib
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKIP = {".git", "node_modules", "__pycache__"}


def _sha(path, limit=None):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
            if limit and h.digest():
                pass
    return h.hexdigest()[:12]


def find(rel):
    rel = rel.lstrip("./")
    out = []
    for dp, dns, fns in os.walk(ROOT):
        dns[:] = [d for d in dns if d not in SKIP]
        cand = os.path.relpath(os.path.join(dp, rel), ROOT)
        p = os.path.join(ROOT, cand)
        if os.path.isfile(p) and not os.path.isabs(cand) and not cand.startswith(".."):
            out.append(p)
    return sorted(out)


def main():
    a = sys.argv[1:]
    if not a or a[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    if a[0] == "--self":
        n = bad = 0
        p = os.path.join(ROOT, "reports", "claims.jsonl")
        if os.path.exists(p):
            for ln in open(p, encoding="utf-8"):
                ln = ln.strip()
                if not ln:
                    continue
                r = json.loads(ln)
                fc = r.get("file_checked")
                for c in ([fc] if isinstance(fc, str) else (fc or [])):
                    if not isinstance(c, str) or not c.strip():
                        continue
                    n += 1
                    if not c.split(":")[0].startswith("/"):
                        bad += 1
                        print("[cite] ❌ 相对路径：%s ← %s" % (c, (r.get("subject") or r.get("id"))))
        print("判据：file_checked %d 条｜相对路径 %d 条（0 才算合规）" % (n, bad))
        return 0 if bad == 0 else 3
    cite = a[0]
    rel, _, line = cite.partition(":")
    hits = find(rel)
    if not hits:
        print("[cite] ❌ 仓里找不到 %r" % rel)
        return 3
    main_wt = os.path.join(ROOT, rel.lstrip("./"))
    # ★★ 2026-12-01T05:4x（陈方弦 §9.685，我复算一致）：报"有几个副本"**必须三个数一起报**：
    #     ① 份数（几个文件）      —— 决定"引用会不会指错"
    #     ② 版本数（distinct blob）—— 决定"有几个不同的内容在流通"
    #     ③ 每版份数分布          —— 决定"过期版占多少"
    #   只报份数会让人以为内容也在分裂；只报版本会让人以为只有一处要改。
    #   实测本案：12 份文件 / **2 个版本**（主树 561 行 ×1｜102 行旧版 ×11）/ mtime 3 类
    #   ⇒ 我此前说"5 份是 11-23 的旧版"**把份数当成了版本数**：那 11 份是**同一个 blob**。
    import collections as _c
    _blobs = _c.Counter(_sha(h) for h in hits)
    print("[cite] %r 在仓里命中 **%d 份**｜**%d 个版本**｜mtime 种类 %d" % (
        rel, len(hits), len(_blobs),
        len({__import__("datetime").datetime.fromtimestamp(os.path.getmtime(h)).strftime("%m-%d") for h in hits})))
    for _b, _n in _blobs.most_common():
        _lines = sorted({sum(1 for _ in open(h, encoding="utf-8", errors="replace"))
                         for h in hits if _sha(h) == _b})
        print("     版本 %s：%d 份｜%s 行" % (_b, _n, "/".join(str(x) for x in _lines)))
    for h in hits:
        try:
            n = sum(1 for _ in open(h, encoding="utf-8", errors="replace"))
        except OSError:
            n = -1
        tag = "★权威（主工作树）" if os.path.abspath(h) == os.path.abspath(main_wt) else "副本"
        mt = os.path.getmtime(h)
        import datetime
        print("  %-8s %s\n           %d 行｜blob %s｜mtime %s" % (
            tag, h, n, _sha(h), datetime.datetime.fromtimestamp(mt).strftime("%m-%d %H:%M")))
    if line.isdigit():
        print("\n改用绝对坐标引用：\n  %s:%s" % (os.path.abspath(main_wt), line))
    return 0 if len(hits) == 1 else 3


if __name__ == "__main__":
    sys.exit(main())
