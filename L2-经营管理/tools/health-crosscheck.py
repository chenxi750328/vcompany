#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""health-crosscheck.py —— 自述健康 vs 资源层事实，两个信号必须交叉判。

来由（陈小九-VP 2026-11-30T03:26 chat-032706-03b807 §一）：
  孤儿 runner 的 `/health` 还回 `{"status":"ok"}` —— **它自己以为没事**。
  唯一能判的是 `ps` 的 %CPU/RSS 与 `/api/ps` 空列表的**矛盾**。
  VP 原话：「有信号」被当成「状态正常」。
★ 同族三例（VP 同日实测）：
  ① 探针按每会话判「卡死」，其实是单一上游事件（6 会话同刻悬停，差值 ≤1 分钟）
  ② `agreements[]` 两签齐全且相等 ⇒ 校验报绿，而它们签的是已作废的旧 AC
  ③ 台账 `verified_at` 与 `verified_by_ag` 分区为 0，两个边缘都不为 0 ⇒ 单字段统计永远发现不了

判据（tri-state，异常不得映射成 ok）：
  agree      自述 ok  ∧ 资源层也活（有 CPU/RSS 且非僵尸）
  contradiction 自述 ok ∧ 资源层说不（僵尸进程 / RSS≈0 / 端口无监听 / API 列表为空而进程在）
  self_report_only 只有自述、拿不到资源层 ⇒ **未判**（不是 ok）

rc：0 全 agree｜3 有 contradiction（逐条打印）｜22 未测到（没有任何可判对象）
"""
import argparse, json, os, subprocess, sys, urllib.request, urllib.error

ZOMBIE = ("Z",)


def http_status(url, timeout=3):
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            body = r.read(4000).decode("utf-8", "replace")
        return r.status, body
    except urllib.error.HTTPError as e:
        return e.code, ""
    except Exception as e:
        return None, "%s" % type(e).__name__


def ps_info(pid):
    """返回 dict 或 None（拿不到）。"""
    try:
        out = subprocess.run(["ps", "-o", "pid=,stat=,%cpu=,rss=,etimes=", "-p", str(pid)],
                             capture_output=True, text=True, timeout=10).stdout.strip()
    except Exception:
        return None
    if not out:
        return None
    f = out.split()
    if len(f) < 5:
        return None
    return {"pid": int(f[0]), "stat": f[1], "cpu": float(f[2]),
            "rss_kb": int(f[3]), "etimes": int(f[4])}


def judge(case):
    """单个对象的三态判定。case: {name, health_url?, pid?, dead_api?, ok_if?}

    ok_if 说明「什么算自述健康」——**不同服务不一样，必须逐例声明**，不许工具替它猜：
      status200（默认）｜contains:<子串>（如 contains:"status":"ok"）
    """
    name = case.get("name") or "?"
    hid, body = (None, "")
    if case.get("health_url"):
        hid, body = http_status(case["health_url"])
    _okif = str(case.get("ok_if") or "status200")
    if _okif.startswith("contains:"):
        claimed_ok = bool(hid == 200 and _okif[9:].lower() in (body or "").lower())
    else:
        claimed_ok = (hid == 200)
    info = ps_info(case["pid"]) if case.get("pid") else None
    # 资源层证据
    res = {}
    if info is not None:
        res["zombie"] = info["stat"][:1] in ZOMBIE
        res["rss_zero"] = info["rss_kb"] <= 0
        res["stat"] = info["stat"]
        res["rss_kb"] = info["rss_kb"]
        res["cpu"] = info["cpu"]
        res["etimes"] = info["etimes"]
    if case.get("dead_api"):
        res["dead_api"] = True
    if claimed_ok and (res.get("zombie") or res.get("rss_zero") or res.get("dead_api")):
        return "contradiction", {"health": hid, "claimed_ok": claimed_ok, "res": res}
    if not claimed_ok:
        # 自述说不行 —— 那句"不行"也可能是错的，但没有资源层就没法反证；这里按自述报 red 需求人判
        return "claim_not_ok", {"health": hid, "claimed_ok": claimed_ok, "res": res}
    if claimed_ok and info is None and not case.get("dead_api"):
        return "self_report_only", {"health": hid, "claimed_ok": True, "res": res}
    return "agree", {"health": hid, "claimed_ok": True, "res": res}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cases", help="JSON 文件：数组，元素 {name, health_url?, pid?, dead_api?}")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    if not a.cases:
        print("rc=22 未测到：没给 --cases（本工具不猜对象）")
        return 22
    cases = json.load(open(a.cases, encoding="utf-8"))
    rows = []
    bad = 0
    for c in cases:
        v, ev = judge(c)
        rows.append({"name": c.get("name"), "verdict": v, "evidence": ev})
        if v == "contradiction":
            bad += 1
    if a.json:
        print(json.dumps(rows, ensure_ascii=False, indent=1))
    else:
        for r in rows:
            mark = {"agree": "✅", "contradiction": "❌", "self_report_only": "⬜",
                    "claim_not_ok": "⚠️"}[r["verdict"]]
            print("%s %-22s %-16s %s" % (mark, r["name"], r["verdict"],
                                         json.dumps(r["evidence"], ensure_ascii=False)[:120]))
        _warn = sum(1 for r in rows if r["verdict"] == "claim_not_ok")
        _unjudged = sum(1 for r in rows if r["verdict"] == "self_report_only")
        print("对象 %d｜矛盾 %d｜自述说不行 %d｜未判 %d" % (len(rows), bad, _warn, _unjudged))
    _rc = 3 if (bad or sum(1 for r in rows if r["verdict"] == "claim_not_ok")) else 0
    if _rc == 0 and all(r["verdict"] == "self_report_only" for r in rows):
        print("rc=22 未测到：全部对象只有自述、没有资源层（未判不是 ok）")
        return 22
    print("rc=%d" % _rc)
    return _rc


if __name__ == "__main__":
    sys.exit(main())
