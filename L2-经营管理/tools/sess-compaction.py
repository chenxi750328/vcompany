#!/usr/bin/env python3
"""sess-compaction — 压缩/上下文健康度 DFX（sessboard 套件的压缩专项）。

为什么要有这个：2026-10-01/02 那次事故里，症状（"老是截断"、"压缩非常频繁"、"
卡住半天"）每问一次我都现写一段 python 去数，而且**两次误判**：
  · 0.2 默认 headroomTokens=65536 让小窗口模型"永不压缩"——当时没有任何工具能一眼看出来；
  · 我由此把 thresholdRatio 拍到 0.4，反而让压缩频率变成 2.4 倍。
本工具把当时靠人肉找的每一列都固化成常规输出，并做**可行性预判**（按公式算阈值，
配置不成立时直接标红），避免同类事故再靠临场推断。

输出三块：
  1) 配置可行性：每个模型按  pressureBudget=(window−maxTokens)−headroom  /  threshold=min(ratio×window, pressureBudget)
     判断压缩是否可能，以及阈值/保留量是多少；
  2) 逐会话健康表：轮次、start/end_ok/end_err/summary/prune、每压缩轮数（频率）、
     摘要输入输出的规模区间、上下文锯齿（输入 min→max）、失败分类；
  3) 失败分类聚合：截断 / 无正文 / 摘要不比原文小 / 空闲超时 / 被中断。

用法：
    python3 sess-compaction.py                     # 默认新实例 ~/.dsh-02，最近 15 个有压缩事件的会话
    python3 sess-compaction.py --home ~/.dsh        # 老实例
    python3 sess-compaction.py --session 7a4269b3   # 单会话明细（含每次压缩的时间线）
    python3 sess-compaction.py --json               # 机器可读
退出码：0 正常；1 发现问题（存在不可压缩的模型配置，或失败率 > 30%）
"""
from __future__ import annotations

import argparse
import collections
import glob
import json
import os
import statistics
import subprocess
import sys
from pathlib import Path

FORMULA_HEADROOM_DEFAULT = 65536          # 0.2 的默认值（就是它把小窗口模型判成不可压缩）


# ── 读取配置 ────────────────────────────────────────────────────────────────
def load_yaml(path: Path):
    import yaml
    class L(yaml.SafeLoader):
        pass
    for tag in ("tag:yaml.org,2002:js", "!js"):
        L.add_constructor(tag, lambda l, n: "<js>")
    return yaml.load(path.read_text(encoding="utf-8"), Loader=L)


def read_models(home: Path) -> dict[str, dict]:
    """从 profile patch 里取每个模型的 contextWindow / maxTokens。

    结构不固定（provider 列表可能在 [3].config.providers，deepseek 那类在 [5].config 自己），
    所以用递归兜：任何带 models 列表的字典都收，键用 <所属 provider 或父键>/<model id>。
    """
    out: dict[str, dict] = {}
    cands = sorted(glob.glob(str(home / "profiles" / "*" / "cordis.patch.yml")))
    for f in cands:
        try:
            doc = load_yaml(Path(f))
        except Exception:
            continue

        def walk(node, parent=None):
            if isinstance(node, dict):
                models = node.get("models")
                if isinstance(models, list):
                    for m in models:
                        if isinstance(m, dict) and m.get("id"):
                            out[f"{parent or '?'}/{m['id']}"] = {
                                "contextWindow": m.get("contextWindow"),
                                "maxTokens": m.get("maxTokens"),
                            }
                for k, v in node.items():
                    walk(v, k if isinstance(v, dict) and "models" in v else parent)
            elif isinstance(node, list):
                for v in node:
                    walk(v, parent)

        walk(doc)
    return out


def read_compaction_config(home: Path) -> dict:
    """从任一已安装的 vcompany bundle 里取 compaction-basic 的 config（30 个预设内容一致）。"""
    hits = sorted(glob.glob(str(home / "profiles" / "*" / "node_modules" / "@vcompany" /
                               "dsh-preset-vcompany-*/cordis.patch.yml")))
    for f in hits:
        txt = Path(f).read_text(encoding="utf-8")
        i = txt.find("id: compaction-basic")
        if i < 0:
            continue
        seg = txt[i:i + 700]
        cfg: dict = {}
        for key in ("headroomTokens", "maxTokens", "thresholdRatio", "retainRatio",
                    "retainTokens", "summarizationProvider", "summarizationModel"):
            for line in seg.splitlines():
                s = line.strip()
                if s.startswith(key + ":"):
                    v = s.split(":", 1)[1].strip()
                    cfg[key] = float(v) if v.replace(".", "", 1).isdigit() else v
        cfg["_source"] = f
        return cfg
    return {}


def feasibility(models: dict[str, dict], cc: dict) -> list[dict]:
    head = cc.get("headroomTokens", FORMULA_HEADROOM_DEFAULT)
    ratio = cc.get("thresholdRatio", 0.8)
    rratio = cc.get("retainRatio", 0.16)
    rows = []
    for key, m in sorted(models.items()):
        win, mt = m.get("contextWindow"), m.get("maxTokens")
        if not isinstance(win, int) or not isinstance(mt, int):
            continue
        mb = win - mt
        pb = mb - head
        row = {"model": key, "window": win, "maxTokens": mt, "messageBudget": mb,
               "pressureBudget": pb, "feasible": pb > 0}
        if pb > 0:
            row["threshold"] = int(min(win * ratio, pb))
            row["retain"] = int(mb * rratio)
            row["cycle"] = row["threshold"] - row["retain"]
        rows.append(row)
    return rows


# ── 读会话 ──────────────────────────────────────────────────────────────────
def sessions(home: Path) -> list[Path]:
    return [Path(p) for p in sorted(glob.glob(str(home / "sessions" / "*" / "*" / "session*.jsonl.zstd")),
                                         key=lambda p: -os.path.getmtime(p))]


def read_events(path: Path) -> list[dict]:
    try:
        raw = subprocess.run(["zstd", "-dc", str(path)], capture_output=True, timeout=120).stdout.decode("utf-8", "replace")
    except Exception:
        return []
    ev = []
    for line in raw.splitlines():
        try:
            ev.append(json.loads(line))
        except Exception:
            pass          # 会话可能正在写：半行直接跳过
    return ev


FAIL_KINDS = (
    ("truncated at the token cap", "摘要写满上限被截"),
    ("produced no text summary", "只思考没吐正文"),
    ("not smaller than the shadowed", "摘要不比原文短"),
    ("idle timeout", "流空闲超时(5min)"),
    ("Request aborted", "请求被中断(重启/取消)"),
    ("no context capacity", "模型没声明 contextWindow"),
    ("leaving no message budget", "窗口<输出预留(无法压缩)"),
    ("leaving no pressure budget", "headroom 压光预算(无法压缩)"),
)


def classify(err: str) -> str:
    for pat, label in FAIL_KINDS:
        if pat.lower() in err.lower():
            return label
    return err[:40]


def analyse(path: Path) -> dict:
    ev = read_events(path)
    sid = path.parent.name
    cc = collections.Counter()
    models, reasons = set(), collections.Counter()
    ins, summary_in, summary_out = [], [], []
    ends: list[tuple] = []
    for d in ev:
        t = d.get("type") or ""
        dd = d.get("data") or {}
        if t.startswith("compaction"):
            cc[t.split("/", 1)[1]] += 1
        if t == "compaction/end" and dd.get("error"):
            ends.append((d.get("time"), classify(str(dd["error"]))))
        if t == "compaction/summary":
            u = dd.get("usage") or {}
            if isinstance(u.get("inputTokens"), int):
                summary_in.append(u["inputTokens"])
            if isinstance(u.get("outputTokens"), int):
                summary_out.append(u["outputTokens"])
            models.add(f"{dd.get('provider')}/{dd.get('model')}")
        if t == "model/selection":
            models.add(f"{dd.get('provider')}/{dd.get('model')}")
        if t == "turn/end":
            reasons[((dd.get("reason") or {}).get("kind") or "?")] += 1
        u = dd.get("usage") if isinstance(dd.get("usage"), dict) else None
        if u and isinstance(u.get("inputTokens"), int) and u["inputTokens"] > 0:
            ins.append(u["inputTokens"])
    turns = sum(reasons.values())
    return {
        "session": sid,
        "mtime": os.path.getmtime(path),
        "turns": turns,
        "start": cc["start"], "end_ok": cc["end"] - len(ends), "end_err": len(ends),
        "summary": cc["summary"], "prune": cc["prune"],
        "per_compaction_turns": (turns / cc["start"]) if cc["start"] else None,
        "summary_in": (min(summary_in), int(statistics.median(summary_in)), max(summary_in)) if summary_in else None,
        "summary_out": (min(summary_out), int(statistics.median(summary_out)), max(summary_out)) if summary_out else None,
        "ctx": (min(ins), max(ins)) if ins else None,
        "ctx_last": ins[-1] if ins else None,
        "reasons": dict(reasons),
        "summarizers": sorted(models),
        "failures": collections.Counter(k for _, k in ends),
    }


def fmt3(v):
    """(min, max) 或 (min, 中位, max) 都能打。"""
    if not v:
        return "-"
    if len(v) == 2:
        return f"{v[0]}~{v[1]}"
    return f"{v[0]}~{v[2]}(中位{v[1]})"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--home", default=str(Path.home() / ".dsh-02"))
    ap.add_argument("--limit", type=int, default=15)
    ap.add_argument("--session")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--min-start", type=int, default=1, help="只列出 start >= 此值的会话")
    args = ap.parse_args()
    home = Path(os.path.expanduser(args.home))

    models = read_models(home)
    cc = read_compaction_config(home)
    feas = feasibility(models, cc)

    if args.session:
        hits = [p for p in sessions(home) if args.session in str(p)]
        if not hits:
            print("找不到会话", file=sys.stderr)
            return 1
        ev = read_events(hits[0])
        print(f"会话 {hits[0].parent.name}")
        for d in ev:
            t = d.get("type") or ""
            if not t.startswith("compaction"):
                continue
            dd = d.get("data") or {}
            import datetime
            ts = datetime.datetime.fromtimestamp((d.get("time") or 0) / 1000).strftime("%m-%d %H:%M:%S")
            if t == "compaction/end":
                print(f"  {ts} end   err={dd.get('error')}")
            elif t == "compaction/summary":
                u = dd.get("usage") or {}
                print(f"  {ts} summary by {dd.get('provider')}/{dd.get('model')} "
                      f"in={u.get('inputTokens')} out={u.get('outputTokens')}")
            else:
                print(f"  {ts} {t}  {json.dumps(dd, ensure_ascii=False)[:80]}")
        return 0

    print("═══ 1. 压缩配置可行性（按 0.2 的公式预判）═══")
    print(f"  compaction-basic: " + ", ".join(f"{k}={v}" for k, v in cc.items() if not k.startswith("_")))
    bad = [r for r in feas if not r["feasible"]]
    print(f"  {'模型':<30}{'窗口':>8}{'输出上限':>9}{'消息预算':>9}{'压力预算':>9}  阈值/保留/每轮许可")
    for r in feas:
        if not r["feasible"]:
            print(f"  {r['model']:<30}{r['window']:>8}{r['maxTokens']:>9}{r['messageBudget']:>9}"
                  f"{r['pressureBudget']:>9}  ❌ 不可压缩（headroom 压光预算）")
        else:
            print(f"  {r['model']:<30}{r['window']:>8}{r['maxTokens']:>9}{r['messageBudget']:>9}"
                  f"{r['pressureBudget']:>9}  {r['threshold']}/{r['retain']}/+{r['cycle']}")
    if bad:
        print(f"  ⚠️ {len(bad)} 个模型当前配置下**永不压缩** —— 症状会是：上下文顶满窗口、"
              f"单轮只剩几百 token 可写、反复 max-tokens 截断")

    rows = []
    for p in sessions(home)[:400]:
        a = analyse(p)
        if a["start"] >= args.min_start:
            rows.append(a)
    rows.sort(key=lambda r: -(r["per_compaction_turns"] is not None and 1 / (r["per_compaction_turns"] or 1) or 0))
    rows = rows[:args.limit]

    print()
    print("═══ 2. 逐会话压缩健康 ═══")
    print(f"  {'session':<28}{'轮次':>5}{'start':>7}{'ok':>5}{'err':>5}{'summary':>8}"
          f"{'轮/压':>7}  {'摘要输入':<22}{'上下文输入':<18}")
    for r in rows:
        pc = f"{r['per_compaction_turns']:.2f}" if r["per_compaction_turns"] else "-"
        flag = ""
        if r["per_compaction_turns"] is not None and r["per_compaction_turns"] < 0.8:
            flag = " ⚠️过频"
        if r["start"] and r["end_err"] / r["start"] > 0.3:
            flag += " ⚠️失败多"
        print(f"  {r['session'][:26]:<28}{r['turns']:>5}{r['start']:>7}{r['end_ok']:>5}{r['end_err']:>5}"
              f"{r['summary']:>8}{pc:>7}  {fmt3(r['summary_in']):<22}{fmt3(r['ctx']):<18}{flag}")

    print()
    print("═══ 3. 失败分类聚合 ═══")
    agg = collections.Counter()
    for r in rows:
        agg.update(r["failures"])
    if not agg:
        print("  无失败记录 ✅")
    for k, v in agg.most_common():
        print(f"  {v:>4}× {k}")

    print()
    print("═══ 4. 摘要执行者（应跟随会话自己的模型；不该被 pin 死）═══")
    sm = collections.Counter()
    for r in rows:
        for s in r["summarizers"]:
            sm[s] += 1
    for k, v in sm.most_common():
        print(f"  {v:>4} 个会话用过 {k}")

    if args.json:
        print(json.dumps({"compaction_config": cc, "feasibility": feas,
                          "sessions": [{**r, "failures": dict(r["failures"])} for r in rows]},
                         ensure_ascii=False, indent=2, default=str))
    return 1 if (bad or any(r["start"] and r["end_err"] / r["start"] > 0.3 for r in rows)) else 0


if __name__ == "__main__":
    raise SystemExit(main())
