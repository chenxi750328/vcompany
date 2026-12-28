#!/usr/bin/env python3
"""改 board_trace 的告警阈值 —— 阈值本身必须有台账（陈方思 2026-12-08 04:00）。

为什么要有这个脚本而不是手改 JSON：
  「只挡上不挡下」的告警，只要有人把 baseline 悄悄改低（3→2→1），就永远不响，
  而**改基线这件事没有任何人会看到**。所以阈值变化必须 append-only 留痕：
      data/audit/board-thresholds.jsonl   （每次变更一行：old / new / by / reason / ts）
  生效值放 data/board-thresholds.json（机器读），一眼能看出当前值来自哪次变更。

用法：
  python3 tools/board-threshold-set.py --malformed-id-baseline 2 --by 陈小九 --reason "真修好 1 条，降基线"
  python3 tools/board-threshold-set.py --show
"""
import argparse, hashlib, json, os, time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CFG = os.path.join(ROOT, "data/board-thresholds.json")
LOG = os.path.join(ROOT, "data/audit/board-thresholds.jsonl")
DEFAULT = {"malformed_id_baseline": 3}


def load():
    try:
        with open(CFG, encoding="utf-8") as f:
            d = json.load(f)
    except Exception:
        d = {}
    out = dict(DEFAULT)
    out.update({k: v for k, v in d.items() if k in DEFAULT})
    out["_changed_at"] = d.get("_changed_at") or ""
    out["_changed_by"] = d.get("_changed_by") or ""
    out["_reason"] = d.get("_reason") or ""
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--malformed-id-baseline", type=int)
    ap.add_argument("--by", default="")
    ap.add_argument("--reason", default="")
    ap.add_argument("--show", action="store_true")
    a = ap.parse_args()
    cur = load()
    if a.show or a.malformed_id_baseline is None:
        print(json.dumps({k: v for k, v in cur.items()}, ensure_ascii=False, indent=1))
        return 0
    old = cur["malformed_id_baseline"]
    new = int(a.malformed_id_baseline)
    if new == old:
        # 值没变但可能缺"封印"（旧台账行没有 file_sha256）⇒ 补一行 hash seal，
        # 否则读取层按 fail-closed 会一直判篡改。值是 3→3，不是变更，reason 里说明即可。
        _need_seal = True
        try:
            with open(LOG, encoding="utf-8") as f:
                _lines = [json.loads(x) for x in f if x.strip()]
            if _lines and _lines[-1].get("file_sha256"):
                _need_seal = False
        except Exception:
            pass
        if not _need_seal:
            print("阈值未变（%d）且已有哈希封印，不写日志" % old)
            return 0
        print("阈值未变（%d），补写哈希封印行" % old)
    if not a.by or not a.reason:
        print("拒绝：改阈值必须带 --by 与 --reason（阈值变更要能被追责）")
        return 2
    ts = time.strftime("%Y-%m-%dT%H:%M:%S%z", time.localtime())
    os.makedirs(os.path.dirname(LOG), exist_ok=True)
    cfg = {"malformed_id_baseline": new, "_changed_at": ts, "_changed_by": a.by, "_reason": a.reason}
    with open(CFG, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=1)
    # ★ 2026-12-08 05:00 陈方思实测出的洞：台账行里没有文件哈希，而 _changed_by/_reason 写在**被改的文件里**，
    #   自报字段谁都能写 ⇒ 手改 JSON（baseline=1、署别人的名）台账一行不增，读取层还会信它。
    #   修法：台账行带**改后文件 sha256**，读取层比对；署名只认台账，不认文件。
    with open(CFG, "rb") as f:
        sha = hashlib.sha256(f.read()).hexdigest()
    rec = {"key": "malformed_id_baseline", "old": old, "new": new, "by": a.by,
           "reason": a.reason, "ts": ts, "file_sha256": sha}
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    print("✅ 阈值 %d → %d（by=%s）已留痕 %s" % (old, new, a.by, LOG))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
