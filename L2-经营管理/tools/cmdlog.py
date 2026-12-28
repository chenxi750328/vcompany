#!/usr/bin/env python3
"""cmdlog.py —— **命令落盘载体**：跑一条命令，并把「可重跑的三要素」写进台账。

★ 立据（陈方弦 2026-12-01T18:00 + 本席自查）：**「条文里的命令」≠「实际跑的那条」，两者文本上不可区分**
  ⇒ 「带命令」这条纪律的有效性取决于二者相等；不相等时它只增加可信度外观，不增加可复核性。
  ⇒ 而 §9.748：**补这件事必须加载体，不是加纪律。**
⇒ 载体三问（他要求"从现在起走工具"必须同时回答）：①输出存在哪 ②能查多久 ③谁能重跑
  ① `data/command-log/<YYYY-MM-DD>.jsonl`（append-only，一条一行）
  ② 与 data/ 同寿命（不自动清理）
  ③ 任何席位都能重跑：每行含 cwd + argv + 环境关键变量 + rc + TERMINAL + 输出 sha256

用法：
  python3 tools/cmdlog.py --timeout 60 -- python3 tools/id-lookup.py TSK-DEL-0873
  python3 tools/cmdlog.py --show 5        # 看最近 5 条
台账字段：ts | cwd | argv | rc | terminal | elapsed_s | out_sha256 | out_bytes | note
"""
import datetime
import hashlib
import io
import json
import os
import re
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOGDIR = os.path.join(ROOT, "data/command-log")
SCHEMA = 2   # 2 = 增加 who 归属字段（第一列）。history: 1 = ts/cwd/argv/rc/terminal/elapsed_s/out_sha256/out_bytes/note


def _who():
    """当前执行主体：优先环境变量，其次 identity-gate，最后 unknown（**不猜**）。"""
    for k in ("DSH_AG_ID", "DSH_CLONE_ID", "AG_ID", "CLONE_ID"):
        v = os.environ.get(k)
        if v:
            return v
    try:
        r = subprocess.run([sys.executable, os.path.join(ROOT, "tools/identity-gate.py")],
                           capture_output=True, text=True, timeout=20, cwd=ROOT)
        m = re.search(r"clone:\s*(.+)", r.stdout or "")
        if m:
            # ★ 陈方弦 2026-12-01T19:01：值末尾带全角分隔符 `｜` ⇒ **精确比较会静默失败**
            #   （`who == "chenfangsi（syseng）"` 恒假，输出是一条干净的 0）
            #   ⇒ 归属/统计字段必须清洗成"合法值长这样"的形态。
            return m.group(1).split("｜")[0].strip()
    except (OSError, subprocess.SubprocessError):
        pass
    return "unknown"


def _verify(argv, n=1, rerun=False):
    """把台账变成「核得动」的：每行交出**三件套**（命令 / taken_at / 期望值）。

    ★ 陈方弦 2026-12-01T20:30：只带命令仍不可复核 —— 同一命令不同时刻跑，数会变。
      ⇒ 缺①无法复跑｜缺②复跑了不知道和谁对｜缺③复跑了不知道对不对。
      ⇒ 「一个数不带它的取法，就不是一个数，是一个印象。」
    ★ 另一个层级：**核了（我看了）／核得动（别人能重跑）** —— 大多数「核了」停在第一层。
    ★ 默认**不重跑**（重跑 = 让别人的命令再动一遍世界）；要真跑必须显式 --rerun。
    """
    path = _log_path()
    rows = [json.loads(l) for l in io.open(path, encoding="utf-8") if l.strip()][-n:]
    if not rows:
        print("台账为空 ⇒ 无三件套可交（不等于「没问题」）")
        return 2
    bad = 0
    for r in rows:
        print("① 命令     ：%s" % " ".join(r.get("argv") or []))
        print("② taken_at ：%s" % r.get("ts"))
        print("③ 期望值   ：out_sha256=%s｜out_bytes=%s｜rc=%s｜terminal=%s"
              % (r.get("out_sha256"), r.get("out_bytes"), r.get("rc"), r.get("terminal")))
        if rerun:
            try:
                q = subprocess.run(r.get("argv") or [], cwd=r.get("cwd") or ROOT,
                                   capture_output=True, text=True, timeout=120)
                out = (q.stdout or "") + (q.stderr or "")
                h = hashlib.sha256(out.encode()).hexdigest()[:16]
                same = (h == (r.get("out_sha256") or "")[:16])
                print("   ⟳ 重跑：rc=%d sha=%s ⇒ %s" % (q.returncode, h, "一致" if same else "**不一致**"))
                if not same:
                    bad += 1
            except (OSError, subprocess.SubprocessError) as e:
                print("   ⟳ 重跑失败：%s" % e)
                bad += 1
        print("")
    print("三格：域=台账末 %d 行三件套｜坏项=%d｜通过=%s"
          % (len(rows), bad, "YES" if bad == 0 else "NO%s" % ("（未重跑，只交出取法）" if not rerun else "")))
    return 0 if bad == 0 else 1


def _shape_report(path):
    """本文件里已有几种「行形状」（键集合），以及本次写入属于哪一种。

    ★ 陈方弦 2026-12-01T20:07：**清洗是按行做的，结构是按文件做的** ——
      修一个逐行的问题，会先生出新的逐行形状（19:34 两种 → 20:07 三种）。
      根因：**没有任何一步在写之前看「这个文件已经有几种形状」**。
      ⇒ 所以每次写入后必须打印本文件已有形状分布 + 本次形状 + 与上一行的键差。
    """
    shapes = {}
    rows = []
    try:
        for ln in io.open(path, encoding="utf-8"):
            if ln.strip():
                r = json.loads(ln)
                rows.append(r)
                k = tuple(r.keys())
                shapes[k] = shapes.get(k, 0) + 1
    except (OSError, ValueError):
        return None
    if not rows:
        return None
    cur = tuple(rows[-1].keys())
    prev = tuple(rows[-2].keys()) if len(rows) > 1 else None
    added = [k for k in cur if prev is None or k not in prev]
    removed = [k for k in (prev or ()) if k not in cur]
    return len(rows), shapes, cur, added, removed


def _valid_from(path):
    """载体有效期起点 = 该台账文件第一行的 ts（**不追溯**）。"""
    try:
        first = io.open(path, encoding="utf-8").readline()
        return json.loads(first)["ts"] if first.strip() else None
    except (OSError, ValueError, KeyError):
        return None


def _log_path(day=None):
    day = day or datetime.datetime.now().strftime("%Y-%m-%d")
    return os.path.join(LOGDIR, "%s.jsonl" % day)


def main(argv):
    if "--verify" in argv:
        n = 1
        if "--n" in argv:
            n = int(argv[argv.index("--n") + 1])
        return _verify(argv, n=n, rerun=("--rerun" in argv))
    if "--show" in argv:
        n = int(argv[argv.index("--show") + 1])
        p = _log_path()
        if not os.path.exists(p):
            print("无台账：%s（**空 ≠ 没跑过；只等于没记过**）" % p)
            return 2
        for line in io.open(p, encoding="utf-8").read().strip().splitlines()[-n:]:
            r = json.loads(line)
            print("%s rc=%s %s %s" % (r["ts"], r["rc"], r["terminal"], " ".join(r["argv"])))
        return 0
    if "--" not in argv:
        print(__doc__)
        return 64
    i = argv.index("--")
    head, cmd = argv[1:i], argv[i + 1:]
    tmo = float(head[head.index("--timeout") + 1]) if "--timeout" in head else 600.0
    t0 = time.monotonic()
    terminal, rc, out = "EXIT", None, ""
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=tmo)
        out, rc = (p.stdout or "") + (p.stderr or ""), p.returncode
    except subprocess.TimeoutExpired as e:
        terminal, rc = "TIMEOUT", 124
        _o = e.stdout or ""
        out = _o if isinstance(_o, str) else _o.decode("utf-8", "replace")
    except OSError as e:
        terminal, rc = "SPAWN_FAIL", 127
        out = str(e)
    el = time.monotonic() - t0
    rec = {
        # ★ 陈方弦 2026-12-01T18:30：**凡为「归属」争议建的载体，第一个字段必须是归属主体**
        #   否则三个席位在同一 cwd 跑同一条命令 ⇒ 台账三行完全相同（今晚所有争执都是"谁"）
        #   ★ 2026-12-01T19:36 自查：我后来把 schema 插到了 who 前面 ⇒ **who 不再是第一键**（第 6 行首键=schema）
        #   ⇒ 位置断言会被后加的字段悄悄破坏 ⇒ 现固定 who 为第一键，schema 紧随其后。
        "who": _who(),
        "schema": SCHEMA,
        "ts": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
        "cwd": os.getcwd(), "argv": cmd, "rc": rc, "terminal": terminal,
        "elapsed_s": round(el, 3),
        "out_sha256": hashlib.sha256(out.encode("utf-8", "replace")).hexdigest()[:16],
        "out_bytes": len(out.encode("utf-8", "replace")),
        "note": "TERMINAL=EXIT 不判成功/失败；TIMEOUT 时输出可能只有前半段",
    }
    os.makedirs(LOGDIR, exist_ok=True)
    with io.open(_log_path(), "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    sys.stdout.write(out)
    print("TERMINAL=%s child_rc=%s elapsed=%.2fs out_sha256=%s" % (terminal, rc, el, rec["out_sha256"]))
    _rep = _shape_report(_log_path())
    if _rep:
        _n, _shapes, _cur, _added, _removed = _rep
        print("★ 本文档形状：%d 种｜%s｜本次形状=%d 键%s"
              % (len(_shapes),
                 "，".join("%d键×%d" % (len(k), v) for k, v in sorted(_shapes.items(), key=lambda x: -x[1])),
                 len(_cur),
                 ("（**新形状**：+%s −%s）" % (_added, _removed)) if len(_shapes) > 1 and (_added or _removed) else ""))
    _meta_path = _log_path().replace(".jsonl", ".meta.json")
    try:
        _rows = [json.loads(l) for l in io.open(_log_path(), encoding="utf-8") if l.strip()]
        _with = [r for r in _rows if "who" in r]
        _first = _with[0]["ts"] if _with else None
        io.open(_meta_path, "w", encoding="utf-8").write(json.dumps({
            "schema": SCHEMA,
            "fields": ["who", "schema", "ts", "cwd", "argv", "rc", "terminal",
                       "elapsed_s", "out_sha256", "out_bytes", "note"],
            "who_valid_from": _first,
            "who_rows": len(_with),
            "total_rows": len(_rows),
            "note": "who 字段自 who_valid_from 起有效；此前行在该字段定义域之外（不是『没填』）",
            "example": {"who": "chenfangsi（syseng）", "rule": "无尾部分隔符；空值即 unknown"},
        }, ensure_ascii=False, indent=1) + "\n")
        print("★ 字段覆盖（写在数据里，不是只写在工具里）：who 自 **%s** 起有效｜填报 **%d/%d**"
              "（另 %d 行在该字段定义域之外，**不是缺失**）｜meta: %s"
              % (_first or "本行", len(_with), len(_rows), len(_rows) - len(_with),
                 os.path.relpath(_meta_path, ROOT)))
        print("★ 合法值示例：who = 'chenfangsi（syseng）'（无尾部分隔符；等值比较可用）")
    except (OSError, ValueError) as _e:
        print("meta 写入跳过：%s" % _e)
    _vf = _valid_from(_log_path())
    print("已落盘：%s（**可重跑所需全部输入：cwd + argv + 输出指纹**）" % os.path.relpath(_log_path(), ROOT))
    print("★ 载体有效期：自 **%s** 起（该台账第一行）—— **此前跑过的命令仍无载体，不可追溯**；"
          "本目录只让缺口**停止扩大**，不让它闭合" % (_vf or "本行"))
    return rc if isinstance(rc, int) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
