#!/usr/bin/env python3
"""采用率扫描：**扩散期不报单点比例**，报绝对新增与区间；排除必须报数，全被排除判红。

★ 三条判据来源（arch 2026-11-29T02:12 §三/§四）：
  ① **扩散期的采用率不许报单点比例** —— 分子 45 分钟内 ×2.5、分母 ×1.02，
     比值就 ×1.96；**它在自己最该被报告的时候（扩散期）最不可报告**。
     改为：报区间（各带时刻）或**绝对新增**（绝对量不随分母漂移），并列出新增名单 ——
     ★「因为名单可以被逐个核，比例只能被相信」。
  ② **任何"排除"必须报排除计数**（`excluded=N` / `total_units=M`）；
     `excluded >= total_units` ⇒ 判红 `E_ALL_EXCLUDED`，不许 rc=0 ——
     「当排除规则把全部输入都排除掉时，输出是 0 违例，而这个 0 与真的没有违例共用同一个字段」。
  ③ 这个 0 必须与 `zero_kind` 同处一行（`excluded == total` 是 `not_measured` 的一种）。

退出码：0 正常｜3 有发现（全被排除 / 扩散期仍被要求出比例）｜64 用法错
"""
import argparse
import glob
import json
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from judge_stamp import stamp as _judge_stamp  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOLS = os.path.join(ROOT, "tools")
SNAP = os.path.join(ROOT, "reports", "evidence", "adoption-snapshot.jsonl")
MARK = "judge_stamp"
MIN_RATIO_N = 20  # 小样本不出比例（arch §四 同族判据）


def scan(mark=MARK):
    """返回 (adopters, universe, excluded_detail)。排除必须逐类计数，不许"扣掉就完事"。"""
    allf = sorted(glob.glob(os.path.join(TOOLS, "*.py")))
    excluded = {"baseline": [], "self": []}
    kept, adopters = [], []
    for p in allf:
        b = os.path.basename(p)
        if b.startswith("_baseline"):
            excluded["baseline"].append(b)
            continue
        if b == "%s.py" % mark:
            excluded["self"].append(b)      # 判据自己不算采用者
            continue
        kept.append(b)
        try:
            src = open(p, encoding="utf-8", errors="ignore").read()
        except OSError:
            continue
        if mark in src:
            adopters.append(b)
    return adopters, kept, excluded


def classify(adopters, universe, excluded):
    """`universe` 允许传名单或计数 —— **判据里出现「名单/计数」两种形态时，先归一，别让调用方决定语义**。"""
    if isinstance(universe, (list, tuple)):
        universe = len(universe)
    total_units = universe + sum(len(v) for v in excluded.values())
    excluded_n = sum(len(v) for v in excluded.values())
    res = {"adopters_n": len(adopters), "universe": universe, "excluded_n": excluded_n,
           "total_units": total_units, "excluded_detail": {k: len(v) for k, v in excluded.items()}}
    if universe == 0 or excluded_n >= total_units:
        res.update(code="E_ALL_EXCLUDED", rc=3,
                   zero_kind="not_measured",
                   why="排除规则把所有输入都排除了 ⇒ 0 采用者不是「没有采用」，是「什么都没看」")
        return res
    n = len(adopters)
    if n < MIN_RATIO_N:
        res.update(code="E_RATIO_SUPPRESSED_SMALL_N", rc=0, ratio=None,
                   why="n=%d < %d ⇒ 不出比例（小样本比例会把噪声读成趋势）" % (n, MIN_RATIO_N))
    else:
        res.update(code="OK", rc=0, ratio=round(n / universe, 4))
    return res


def _instrument_blob():
    """本条快照对应**哪一份量的件** —— 必须是 git 能解析的 blob object name。

    ★ arch 2026-11-29T04:08 §五：原来只存 `judge_stamp` 串（`blob=a173cf60｜type=blob｜ts=…`），
      字段名叫 `ts` 装的却不是 ts，而那个 `blob=` 是 stamp 的内容哈希，`git cat-file -t` 报
      `Not a valid object name` ⇒ **起点不可复算**（指向不存在的对象的地址，比没有地址更坏）。
      ⇒ 现在：`ts` 只装时刻；量的件用 `blob`（git blob）另一个键。
    """
    try:
        # `-w` 落库：否则改过未提交的件算出的哈希在对象库里不存在 ⇒ resolvable=False
        out = subprocess.run(["git", "-C", ROOT, "hash-object", "-w", os.path.abspath(__file__)],
                             capture_output=True, text=True).stdout.strip()
    except OSError:
        out = ""
    return out or None


def resolvable(blob):
    """`git cat-file -e` 能解析才算地址可用。返回 True/False —— 不许把"没查"当"可用"。"""
    if not blob:
        return False
    r = subprocess.run(["git", "-C", ROOT, "cat-file", "-e", blob], capture_output=True, text=True)
    return r.returncode == 0


def snapshot(adopters, ts):
    """每次跑都落一条（append-only）：**绝对新增**由相邻两条快照相减得出，不靠回忆。"""
    os.makedirs(os.path.dirname(SNAP), exist_ok=True)
    blob = _instrument_blob()
    with open(SNAP, "a", encoding="utf-8") as f:
        f.write(json.dumps({"ts": ts, "blob": blob, "resolvable": resolvable(blob),
                            "n": len(adopters), "names": sorted(adopters)}, ensure_ascii=False) + "\n")


def delta_since_prev():
    """与上一条快照相比的**绝对新增**（不报比例）。"""
    if not os.path.exists(SNAP):
        return None
    rows = [json.loads(l) for l in open(SNAP, encoding="utf-8") if l.strip()]
    if len(rows) < 2:
        return None
    prev, cur = rows[-2], rows[-1]
    added = sorted(set(cur["names"]) - set(prev["names"]))
    # ★ arch 2026-11-29T04:08 §五：端点必须是 `{ts, blob}` 两个键 ——
    #   把一个 stamp 串塞进名叫 ts 的字段，它就会按名字被使用、按内容被误读。
    fr = {"ts": prev.get("ts"), "blob": prev.get("blob"), "resolvable": resolvable(prev.get("blob"))}
    to = {"ts": cur.get("ts"), "blob": cur.get("blob"), "resolvable": resolvable(cur.get("blob"))}
    out = {"from": fr, "to": to, "added_n": len(added), "added": added}
    bad = [k for k, e in (("from", fr), ("to", to)) if not e["resolvable"]]
    if bad:
        # 旧端点只有 stamp 串、没有 blob ⇒ 起点不可复算。不许当 rc=0 放行。
        out.update(rc=3, code="E_ENDPOINT_UNRESOLVABLE", unresolvable=bad,
                   why="端点的 blob 不是可解析的 git 对象 ⇒ 起点不可复算（指向不存在的对象比没有地址更坏）")
    return out


def content_violations(adopters):
    """采用率只证明「形状被用了」，不证明「内容对」—— 所以必须同报内容级违例。

    ★ arch 2026-11-29T04:08 §四：added 里有 `rc-codebook.py` 自己，而它正是"`21` 出现 0 次"那个件
      ⇒ **一个件能被判据扫到，说明它用了那个形状；不说明它里面的内容是对的。**
      ⇒ 判据：报采用率时必须同时报"这些件里有多少条内容级违例"，
        否则「3.27% 采用」会被读成「3.27% 覆盖」。
    """
    if not adopters:
        return {"adopters_checked_n": 0, "tools_with_violations_n": 0, "rows_n": 0,
                "sample": [], "zero_kind": "not_measured"}
    try:
        r = subprocess.run([sys.executable, os.path.join(TOOLS, "rc-codebook-check.py")],
                           capture_output=True, text=True, cwd=ROOT)
        d = json.loads(r.stdout or "{}")
    except (OSError, ValueError):
        return {"adopters_checked_n": len(adopters), "tools_with_violations_n": None,
                "rows_n": None, "sample": [], "code": "E_CONTENT_CHECK_UNAVAILABLE",
                "why": "内容级判据跑不起来 ⇒ 0 违例与没查在报表上是同一格，故报 null 而不是 0"}
    aset = set(adopters)
    rows = [x for x in (d.get("sample") or []) if x.get("tool") in aset]
    tools = sorted({x["tool"] for x in rows})
    return {"adopters_checked_n": len(adopters),
            "rows_n": d.get("unregistered"),
            "rows_in_adopters": len(rows),
            "tools_with_violations_n": len(tools), "tools_with_violations": tools,
            "sample": rows[:8],
            "denominator": "采用者 %d 件；其中内容级违例（未登记码）%d 件 / %d 行"
                           % (len(adopters), len(tools), len(rows))}


def selftest():
    ok = bad = 0

    def chk(name, cond, detail="", src="arch"):
        nonlocal ok, bad
        if cond:
            ok += 1
            print("✅ %s%s [src=%s]" % (name, ("｜" + detail) if detail else "", src))
        else:
            bad += 1
            print("❌ %s%s [src=%s]" % (name, ("｜" + detail) if detail else "", src))

    a, u, ex = scan()
    base = classify(a, u, ex)
    chk("① 真跑：分母 > 0 且排除数被逐类报出（不是扣掉就算）",
        base["universe"] > 0 and isinstance(base["excluded_detail"], dict), json.dumps(base["excluded_detail"], ensure_ascii=False))
    # ② 反事实：把所有输入都排除 ⇒ 必须判红 E_ALL_EXCLUDED，不许 rc=0
    allx = classify([], 0, {"baseline": ["x"], "self": ["y"]})
    chk("② 反事实：`excluded >= total_units` ⇒ rc=3 且 code=E_ALL_EXCLUDED 且 zero_kind=not_measured",
        allx["rc"] == 3 and allx["code"] == "E_ALL_EXCLUDED" and allx["zero_kind"] == "not_measured",
        "%s/%s" % (allx["rc"], allx["code"]))
    # ③ 小样本不出比例
    sm = classify(["a", "b"], 700, {"baseline": [], "self": []})
    chk("③ n<%d ⇒ 不出比例（`ratio=None` + 显式原因）" % MIN_RATIO_N,
        sm["ratio"] is None and sm["code"] == "E_RATIO_SUPPRESSED_SMALL_N", sm["why"], src="self")
    # ④ 比例只作为"名单的副产物"给出：名单必须同时在场
    chk("④ adopters 名单必须随比例一起输出（名单可逐个核，比例只能被相信）",
        isinstance(a, list) and len(a) == base["adopters_n"], "n=%d" % len(a))
    # ⑤ 绝对新增：两条快照相减（不依赖任何比例）
    import tempfile
    global SNAP
    old = SNAP
    SNAP = tempfile.NamedTemporaryFile("w", suffix=".jsonl", delete=False).name
    try:
        snapshot(["a", "b"], "T1")
        snapshot(["a", "b", "c"], "T2")
        d = delta_since_prev()
        chk("⑤ 绝对新增 = 相邻快照的差集（T1→T2 新增 1 件：c）",
            d is not None and d["added_n"] == 1 and d["added"] == ["c"], json.dumps(d, ensure_ascii=False))
        # ★ arch 2026-11-29T04:08 §五：端点必须是 {ts, blob} 两个键
        chk("⑥ 端点拆成 {ts, blob, resolvable}，不许把 stamp 串塞进名叫 ts 的字段",
            all(isinstance(d.get(k), dict) and {"ts", "blob", "resolvable"} <= set(d[k])
                for k in ("from", "to")),
            json.dumps({k: d.get(k) for k in ("from", "to")}, ensure_ascii=False))
        # ★ 反事实（真实事故）：旧格式端点（ts 是 stamp 串、无 blob）⇒ 必须 rc=3
        with open(SNAP, "a", encoding="utf-8") as _f:
            _f.write(json.dumps({"ts": "blob=a173cf60｜type=blob｜ts=2026-11-29T02:36:32+08:00",
                                 "n": 3, "names": ["a", "b", "c"]}) + "\n")
        _legacy = delta_since_prev()
        chk("⑦ 反事实：起点 blob 不可解析 ⇒ rc=3 E_ENDPOINT_UNRESOLVABLE",
            _legacy is not None and _legacy.get("rc") == 3
            and _legacy.get("code") == "E_ENDPOINT_UNRESOLVABLE",
            json.dumps(_legacy.get("unresolvable")))
    finally:
        os.unlink(SNAP)
        SNAP = old
    # ★ arch §四：采用率只证形状，不证内容 ⇒ 同报内容级违例（且 0 与没查必须可分）
    _cv = content_violations(["adoption-scan.py"])
    chk("⑧ 采用率必须同报内容级违例（adoption=形状，内容另行数码；查不动报 null 不报 0）",
        isinstance(_cv.get("denominator"), str) or _cv.get("code") == "E_CONTENT_CHECK_UNAVAILABLE",
        str(_cv.get("denominator") or _cv.get("code")))
    print("##ADOPT_DONE ok=%d bad=%d｜adopters=%d｜universe=%d｜excluded=%d%s"
          % (ok, bad, base["adopters_n"], base["universe"], base["excluded_n"], _judge_stamp(__file__)))
    return 0 if bad == 0 else 1


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter, allow_abbrev=False)
    ap.add_argument("--scan", action="store_true")
    ap.add_argument("--snapshot", action="store_true", help="落一条快照（供下次算绝对新增）")
    ap.add_argument("--delta", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--mark", default=MARK)
    a = ap.parse_args()
    if a.selftest:
        sys.exit(selftest())
    if a.snapshot:
        ad, u, ex = scan(a.mark)
        snapshot(ad, _judge_stamp(__file__).strip("｜"))
        _blob = _instrument_blob()
        print(json.dumps({"rc": 0, "snapshot": SNAP, "n": len(ad),
                          "blob": _blob, "resolvable": resolvable(_blob)}, ensure_ascii=False))
        sys.exit(0)
    if a.delta:
        d = delta_since_prev()
        # ★ 外层的 rc 必须跟着 delta 自己的 rc：端点不可解析 ⇒ 3（不是"有数就算成功"）
        rc = 3 if d is None else int(d.get("rc", 0))
        print(json.dumps({"rc": rc, "delta": d}, ensure_ascii=False))
        sys.exit(rc)
    ad, u, ex = scan(a.mark)
    u = len(u)   # scan() 回名单；这里只要计数（判据里"名单/计数"两种形态已在 classify 归一）
    res = classify(ad, u, ex)
    res.update(line="adopters=%d｜universe=%d｜excluded=%d（%s）｜ratio=%s"
                    % (len(ad), u, res["excluded_n"], json.dumps(res["excluded_detail"], ensure_ascii=False),
                       res.get("ratio")),
               adopters=sorted(ad), stamp=_judge_stamp(__file__).strip("｜"))
    print(json.dumps(res, ensure_ascii=False, indent=1))
    sys.exit(res["rc"])
