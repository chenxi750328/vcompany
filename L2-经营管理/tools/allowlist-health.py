#!/usr/bin/env python3
"""允许清单健康：兜底路由空了必须吵（VP 2026-11-25 13:28 建议）。

背景：2026-11-25 三路全断（27B 加载失败 / DeepSeek 402 / Cursor 额度耗尽），
`fallback_chain` 里的后端全被 `disabled_backends` 覆盖 ⇒ 允许清单为空，
但系统没有任何报警，表现为"任务悄悄 cannot_start，没人知道为什么"。
这和「门禁红了没人看」是同一类：**没有人看的红灯等于没有灯**。

口径（机判，退出码）：
  rc=0  绿：至少 2 条可用（allowlist 有余量）
  rc=2  黄：只剩 1 条可用（它一挂就全停摆）
  rc=1  红：0 条可用（任何需要兜底的任务都会停摆）
  rc=3  配置读不到（不许静默当绿）

用法：python3 tools/allowlist-health.py [--json] [--config <path>]
自证：python3 tools/allowlist-health.py --selftest   （注入空清单必须 rc=1）
"""
import json
import os
import sys
import tempfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT = os.path.join(BASE, "config/dispatch/failover.json")


def _prov(x):
    return str(x.get("provider") or x.get("backend") or "") if isinstance(x, dict) else str(x).split("/")[0]


def _label(x):
    return "%s/%s" % (x.get("provider"), x.get("model") or "") if isinstance(x, dict) else str(x)


def evaluate(cfg_path):
    """返回 (rc, payload)。纯函数：同一份配置必然同一个结论。"""
    try:
        d = json.load(open(cfg_path, encoding="utf-8"))
    except Exception as e:                                          # noqa: BLE001
        return 3, {"verdict": "UNREADABLE", "err": repr(e), "config": cfg_path}
    chain = list(d.get("fallback_chain") or [])
    dis = sorted({_prov(x) for x in (d.get("disabled_backends") or []) if _prov(x)})
    eff = [c for c, x in zip(chain, chain) if _prov(x) not in dis]
    payload = {"config": cfg_path, "chain": [_label(x) for x in chain],
               "disabled": dis, "effective": [_label(x) for x in eff], "n_effective": len(eff)}
    if not eff:
        payload["verdict"] = "EMPTY"
        payload["why"] = ("允许清单为空：fallback_chain 里的后端全在 disabled_backends ⇒ "
                          "任何需要兜底的任务都会停摆。补一条可用后端，或恢复已禁用的后端（充值/额度）")
        return 1, payload
    if len(eff) == 1:
        payload["verdict"] = "SINGLE"
        payload["why"] = "允许清单只剩 1 条，它一挂就全停摆；建议补第二条独立后端"
        return 2, payload
    payload["verdict"] = "OK"
    return 0, payload


def _selftest():
    """反例自证（R-20261211）：空清单必须红、单条必须黄、两条必须绿、坏文件必须 rc=3。"""
    cases = [
        ("空清单", {"fallback_chain": [{"provider": "a", "model": "m"}],
                    "disabled_backends": [{"provider": "a"}]}, 1),
        ("单条", {"fallback_chain": [{"provider": "a", "model": "m"}], "disabled_backends": []}, 2),
        ("两条", {"fallback_chain": [{"provider": "a", "model": "m"}, {"provider": "b", "model": "n"}],
                  "disabled_backends": []}, 0),
    ]
    bad = 0
    for name, cfg, want in cases:
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as f:
            json.dump(cfg, f)
            path = f.name
        rc, _ = evaluate(path)
        ok = rc == want
        bad += 0 if ok else 1
        print("  %s %-6s rc=%d（期望 %d）" % ("✅" if ok else "❌", name, rc, want))
        os.unlink(path)
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as f:
        f.write("{not json")
        path = f.name
    rc, _ = evaluate(path)
    os.unlink(path)
    ok = rc == 3
    bad += 0 if ok else 1
    print("  %s %-6s rc=%d（期望 3）" % ("✅" if ok else "❌", "坏配置", rc))
    print("  结果：%s" % ("自证通过" if bad == 0 else "自证失败 %d 条" % bad))
    return 0 if bad == 0 else 1


def main(argv):
    if "--selftest" in argv:
        return _selftest()
    cfg = DEFAULT
    if "--config" in argv:
        cfg = argv[argv.index("--config") + 1]
    rc, p = evaluate(cfg)
    if "--json" in argv:
        print(json.dumps(p, ensure_ascii=False))
        return rc
    icon = {0: "🟢", 1: "🔴", 2: "🟡", 3: "⚪"}[rc]
    print("%s 允许清单：%s｜可用 %d｜disabled=%s" % (icon, p.get("verdict"), p.get("n_effective", 0),
                                                 p.get("disabled")))
    for c in p.get("effective", []):
        print("   可用：%s" % c)
    if p.get("why"):
        print("   ⇒ %s" % p["why"])
    return rc


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
