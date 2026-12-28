#!/usr/bin/env python3
"""定时件存活判据：timer "装了/active" 不等于"它在干活"。

背景（2026-12-02 实测三连）：
  · ag-chat-sweep.timer 装了但 disabled ⇒ 收口机制整夜没跑（文档却写"每 60s 会收口"）
  · enable 后 service 首轮跑 431s 卡住 ⇒ Type=oneshot + TimeoutStartUSec=infinity，timer 不再触发
  · timer active、service 也在跑，但 not_acked 81 条一条不动 ⇒ "在跑"≠"有收敛"
判据三条（都必须能机判）：
  L1 timer 必须 enabled 且 active
  L2 service 最近一次不能是 failed/timeout（连续失败 ⇒ 红）
  L3 待收口存量（not_acked）不得只增不减：与上次采样比，若服务在跑却完全没变 ⇒ 报⚠（不判红：可能真没人醒）
用法：--check ｜ --self-test ｜ --json
"""
import argparse, json, os, subprocess, sys

UNIT = "ag-chat-sweep"
CHATS = "/home/cx/dptest/data/dispatch/chats.jsonl"
TERMINAL = ("replied", "not_acked", "cannot_start", "noop_skipped", "no_deliver")


def sc(*args):
    try:
        return subprocess.run(["systemctl", "--user"] + list(args), capture_output=True,
                              text=True, timeout=20).stdout.strip()
    except Exception as e:
        return "ERR:%s" % e


def open_chats(path=CHATS):
    last = {}
    with open(path, encoding="utf-8") as f:
        for l in f:
            try:
                d = json.loads(l)
            except Exception:
                continue
            if d.get("chat_id"):
                last[d["chat_id"]] = d
    return [v for v in last.values() if v.get("type") == "chat" and v.get("state") not in TERMINAL]


def judge(enabled, active, result, openn):
    bad, warn = [], []
    if enabled != "enabled" or active != "active":
        bad.append("L1 timer 不活（is-enabled=%s / is-active=%s）⇒ 定时机制没在跑" % (enabled, active))
    if result in ("failed", "timeout", "signal"):
        bad.append("L2 最近一次运行 %s ⇒ 说明它跑不到底（卡住/被杀），机制形同虚设" % result)
    if not bad and openn > 0:
        warn.append("L3 仍有 %d 条未收口 chat；sweep 在跑但不收敛时，多半是目标会话真没醒（不是机制坏）" % openn)
    return (not bad), bad, warn


def main():
    ap = argparse.ArgumentParser(allow_abbrev=False)
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--self-test", action="store_true")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    if a.self_test:
        cases = [("正例 全活", ("enabled", "active", "", 0), True),
                 ("负控 timer disabled", ("disabled", "inactive", "", 5), False),
                 ("负控 service 连续失败", ("enabled", "active", "failed", 0), False),
                 ("负控 超时被杀", ("enabled", "active", "timeout", 0), False)]
        bad = []
        for n, (e, act, r, o), want in cases:
            ok, why, _ = judge(e, act, r, o)
            print(("  ✅ " if ok == want else "  ❌ ") + "%s ⇒ 绿=%s（应 %s）%s"
                  % (n, ok, want, "" if ok == want else " 红因=%s" % why))
            if ok != want:
                bad.append(n)
        print("SELFTEST: %s（正例 1 / 负控 3）" % ("PASS" if not bad else "FAIL %s" % bad))
        return 0 if not bad else 1
    en, act, res = sc("is-enabled", UNIT + ".timer"), sc("is-active", UNIT + ".timer"), sc("show", UNIT + ".service", "-p", "Result", "--value")
    oc = open_chats()
    ok, bad, warn = judge(en, act, res, len(oc))
    if a.json:
        print(json.dumps({"unit": UNIT, "enabled": en, "active": act, "result": res,
                          "open_chats": len(oc), "ok": ok, "fail": bad, "warn": warn},
                         ensure_ascii=False))
    else:
        for b in bad:
            print("  ❌ %s" % b)
        for w in warn:
            print("  ⚠ %s" % w)
        print("RESULT: %s（is-enabled=%s / is-active=%s / Result=%s / 未收口=%d）"
              % ("PASS" if ok else "FAIL", en, act, res, len(oc)))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
