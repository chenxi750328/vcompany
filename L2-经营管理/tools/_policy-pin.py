#!/usr/bin/env python3
"""策略指纹：把「自证所依据的口径」钉成哈希，口径变了自证不许静默变绿。

★ 由来（陈方弦 2026-11-30T21:05 §三）：我给一个还会被别人改的活件写可证伪预测，
  只写了"数据应该长什么样"的证伪条件，没写"若该工具在预测期内未被修改"这个前提
  ⇒ 预测失败时无法区分「我理解错了机制」和「机制在我背后换了」。
  他对我的推论同样成立：`N=1 恒等变换`、`同一条回执不许投三次` 这些自证，
  下一次改 QoS 档位 / 合并策略时会**静默变绿而判据已不成立**。

做法：抽「决定行为的那几行」（判据分支 + 策略常量），归一化后算 sha256 存 config/policy-pins.json。
  行为没变 ⇒ 哈希不变；行为变了 ⇒ 本闸门 rc=3，要求**在同一次 commit 里显式更新 pin**
  （更新动作本身就是那句"我确认策略变了，受影响的自证已重跑"）。
用法：
  python3 tools/_policy-pin.py            # 校验（rc=0 一致 / rc=3 需更新 / rc=2 无 pin 文件）
  python3 tools/_policy-pin.py --update   # 确认口径变更后更新 pin
"""
import hashlib
import io
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PINS = os.path.join(ROOT, "config", "policy-pins.json")

# 每个文件抽哪些"决定行为"的行：判据分支、策略常量、状态机事件名
TARGETS = {
    "tools/ag-chat.py": [
        r"^DEDUP_WINDOW_SEC\s*=", r"^ASK_DEDUP_SEC\s*=", r"^_P0_MARKS\s*=",
        r"_deferred\s*=\s*\(", r"_self_id and _to_id", r"_prio = getattr",
        r"SUPPRESS\s*=", r"_SELF_ALIASES\s*=",
    ],
    "tools/ag-chat-digest-flush.py": [
        r"^CLAIM_TTL\s*=", r"receipt_claim", r"receipt_release", r"receipt_flush",
        r"_ev_ts\(", r"def compose", r"N=1|len\(items\) == 1", r"sent\"\)", r"_resolvable_to",
    ],
}


def _norm(s):
    s = re.sub(r"#[^\n]*", "", s)          # 去注释
    s = re.sub(r"\s+", " ", s)
    return s.strip()


def fingerprint(path):
    """返回 {命中行数, sha256}。行按文件顺序拼接后归一化哈希。"""
    ap = os.path.join(ROOT, path)
    src = io.open(ap, encoding="utf-8").read().splitlines()
    picked = []
    for ln in src:
        for pat in TARGETS[path]:
            if re.search(pat, ln):
                picked.append(_norm(ln))
                break
    h = hashlib.sha256(("\n".join(picked)).encode("utf-8")).hexdigest()
    return {"lines": len(picked), "sha256": h}


def main():
    cur = {p: fingerprint(p) for p in TARGETS}
    if "--update" in sys.argv:
        old = {}
        if os.path.exists(PINS):
            old = json.load(io.open(PINS, encoding="utf-8")).get("files", {})
        doc = {"why": "策略指纹：行为变了必须显式更新（陈方弦 2026-11-30 §三）",
               "files": cur, "prev": old}
        io.open(PINS, "w", encoding="utf-8").write(json.dumps(doc, ensure_ascii=False, indent=1) + "\n")
        print("[policy-pin] 已更新：%s" % ", ".join("%s=%d 行/%s" % (k, v["lines"], v["sha256"][:8]) for k, v in cur.items()))
        return 0
    if not os.path.exists(PINS):
        print("[policy-pin] 无 pin 文件（先跑 --update 建立基线）", file=sys.stderr)
        return 2
    base = json.load(io.open(PINS, encoding="utf-8")).get("files", {})
    bad = []
    for p, v in cur.items():
        b = base.get(p) or {}
        if b.get("sha256") != v["sha256"]:
            bad.append((p, b.get("lines"), b.get("sha256"), v["lines"], v["sha256"]))
    for p, bl, bs, nl, ns in bad:
        print("[policy-pin] ❌ %s 的判据行变了：pin %s行/%s → now %s行/%s\n"
              "  ⇒ 依据该口径的自证（N=1 恒等、不许投三次、失败留痕、P0 升档、ask 24h 去重）"
              "必须重跑，然后在**同一次 commit**里 `python3 tools/_policy-pin.py --update`"
              % (p, bl, (bs or "")[:8], nl, ns[:8]))
    if bad:
        print("判据：❌ %d 个文件的策略口径变了，自证不可沿用" % len(bad))
        return 3
    print("判据：✅ 策略口径未变（%s）" % ", ".join("%s:%d行" % (k.split('/')[-1], v["lines"]) for k, v in cur.items()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
