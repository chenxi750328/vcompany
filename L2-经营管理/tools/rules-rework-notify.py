#!/usr/bin/env python3
"""守则决策 → 触发返工动作（总裁 2026-11-22 14:30「我又处理了，但是没有触发你的动作」）。

问题：总裁在守则看板上点同意/驳回，只落了 registry + 重渲染，**没有任何人被告知**。
      驳回的条目就这样静默消失（注入件里已剔除），提案人不知道要改，守则维护者不知道有欠账。

本工具做三件事：
  1. 把决策记进 reports/rules-events.jsonl（谁、何时、批了还是驳了、批注原文）
  2. 扫出「待返工」清单（status=rejected 的条目：欠账人 / 批注 / 账龄）
  3. 有待返工且 5 分钟内没提示过 → 给守则维护者会话推一条短消息（触发它干活）

用法：
  python3 tools/rules-rework-notify.py --id R-002 --decision reject --by 总裁 --evidence "重复"
  python3 tools/rules-rework-notify.py --pending          # 只看清单
  python3 tools/rules-rework-notify.py --pending --notify # 手动推一次
"""
import argparse
import datetime
import json
import os
import subprocess
import sys

BASE = "/home/cx/dptest"
REG = f"{BASE}/rules/registry.json"
EVENTS = f"{BASE}/reports/rules-events.jsonl"
STATE = f"{BASE}/reports/.rules-notify-state.json"
OWNER_SID = "session-f601be3a-e19a-4cdd-9925-d5f1dae074d6"  # 守则维护者：陈小九-CTO/DP
NOTIFY_GAP_SEC = 300


def now_cn():
    return datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8)))


def pending_rework():
    d = json.load(open(REG, encoding="utf-8"))
    out = []
    for r in d.get("rules", []):
        if r.get("status") not in ("rejected",):
            continue
        out.append({"id": r.get("id"), "owner": r.get("rework_owner") or "陈小九-CTO（守则维护）",
                    "批注": (r.get("evidence") or "")[:120],
                    "rejected_at": r.get("rejected_at") or "",
                    "kind": r.get("kind"), "scope": r.get("scope")})
    return out


def injected_ids():
    """注入件里当前实际生效的守则 id（REGISTRY-AUTO 区块内）。

    2026-11-25 DP 修：原正则只认加粗 `**R-xxx**`，而 rules-render 实际渲染的是裸列表项
    `- R-20261212〔…〕…` ⇒ 一个都抓不到 ⇒ 恒返回 [] ⇒ 每条已批守则都被报成
    「已批但未进注入件；注入件现 0 条」（实测 40 条全在，却报 0）。
    判据的解析格式必须跟渲染格式对齐；两种都接受，避免下次渲染风格变了又静默归零。
    """
    import re
    p = f"{BASE}/config/rules/ag-rules.md"
    try:
        txt = open(p, encoding="utf-8").read()
    except FileNotFoundError:
        return []
    seg = txt
    # ★ 2026-12-06（业界雷达 TSK-DEL-0942 A1 同型）：原实现取 [-1]（最后一个 BEGIN）到第一个 END，
    #   手动拼的"区间"在标记重复时会圈到别处（静默数出错的成员集合）。标记不唯一时就明说数不了。
    n_b = txt.count("<!-- REGISTRY-AUTO:BEGIN -->")
    n_e = txt.count("<!-- REGISTRY-AUTO:END -->")
    if n_b != 1 or n_e != 1:
        print(f"[rules-rework-notify] ⚠️ 注入件标记不唯一（BEGIN×{n_b} END×{n_e}）⇒ "
              f"注入段无法定位，本轮返工计数按 0 处理（不是'没有返工'，是'数不了'）",
              file=sys.stderr)
        return []
    seg = txt.split("<!-- REGISTRY-AUTO:BEGIN -->")[1].split("<!-- REGISTRY-AUTO:END -->")[0]
    # ★★★ 2026-11-30T01:1x（总裁令「核对注入件确实包含本条」时发现）：
    #   原正则只认 `R-` 前缀 ⇒ **GOV-* 规则在计数器里不存在**（实测注入段 48 行，计数器 47）。
    #   这类"计数与文件对不上"就是 §9.429：计数必须能指认成员，否则它只是个数。
    #   现改为首列任意 id 形态（字母开头 + 字母数字.-），与渲染格式 `- <id>〔…〕` 对齐。
    ids = re.findall(r"^\s*-\s+([A-Za-z][A-Za-z0-9._-]*)\s*〔", seg, re.M)   # 裸列表项（现行渲染）
    ids += re.findall(r"\*\*([A-Za-z][A-Za-z0-9._-]*)\*\*\s*〔", seg)        # 加粗（历史/兼容）
    ids += re.findall(r"^\s*-\s+(R-[0-9A-Za-z-]+)", seg, re.M)                  # 旧渲染无〔〕标签的行
    ids += re.findall(r"\*\*(R-[0-9A-Za-z-]+)\*\*", seg)
    out = []
    for i in ids:
        if i not in out:
            out.append(i)
    return out


def approved_message(rid, pend):
    ids = injected_ids()
    if not rid:
        return f"[守则生效] 注入件现 {len(ids)} 条；待返工 {len(pend)} 条"
    d = json.load(open(REG, encoding="utf-8"))
    r = next((x for x in d.get("rules", []) if x.get("id") == rid), None)
    scope = (r or {}).get("scope")
    kind = (r or {}).get("kind")
    if rid in ids:
        head = f"[守则生效] {rid}（{kind}·{scope}）已进注入件；注入件现 {len(ids)} 条"
    else:
        head = (f"[守则生效] {rid}（{kind}·{scope}）已批但**未进注入件**"
                f"——scope 不是全员/all/company 的条目不注入（只留档）；注入件现 {len(ids)} 条")
    if pend:
        head += f"；另有待返工 {len(pend)} 条：" + ",".join(x["id"] for x in pend)
    head += "\n请核对注入件确实包含本条，并向总裁回报一句结论（不要只说「已生效」）。"
    return head


def notify(text):
    """给守则维护者会话推一条消息（触发它一轮）。"""
    try:
        r = subprocess.run(["node", f"{BASE}/tools/dsh-rpc.mjs", "prompt",
                            "--session", OWNER_SID, "--text", text],
                           capture_output=True, text=True, timeout=90)
        return r.returncode == 0, (r.stdout or r.stderr or "")[-160:]
    except Exception as e:  # noqa: BLE001
        return False, str(e)[:160]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--id")
    ap.add_argument("--decision", choices=["approve", "reject", ""], default="")
    ap.add_argument("--by", default="总裁")
    ap.add_argument("--evidence", default="")
    ap.add_argument("--pending", action="store_true")
    ap.add_argument("--notify", action="store_true")
    ap.add_argument("--dry-run", action="store_true", help="只打印消息，不真推送")
    a = ap.parse_args()

    if a.id and a.decision:
        with open(EVENTS, "a", encoding="utf-8") as f:
            f.write(json.dumps({"at": now_cn().isoformat(timespec="seconds"), "id": a.id,
                                "decision": a.decision, "by": a.by,
                                "evidence": a.evidence}, ensure_ascii=False) + "\n")

    pend = pending_rework()
    if a.pending and not a.notify:
        print(f"待返工：{len(pend)} 条")
        for x in pend:
            print(f"  {x['id']}  欠账人={x['owner']}  批注：{x['批注']}")
        return 0

    # 批准侧同样必须触发（总裁 14:33：「我点了，但是你没有被触发」）——
    # 批准不是"什么都不用干"，要有人核对"注入件里真的出现了"，否则只是改了库。
    if a.decision == "approve" or (a.notify and not pend):
        msg = approved_message(a.id, pend)
        ok, out = (True, "(dry-run)") if a.dry_run else notify(msg)
        print(("已推送：" if ok else "推送失败：") + msg.replace("\n", " / ")[:200])
        if not ok:
            print(out, file=sys.stderr)
            return 1
        return 0

    if not pend:
        print("待返工：0 条，无须提示")
        return 0

    if a.decision != "reject" and not a.notify:
        print(f"待返工：{len(pend)} 条（本次不是驳回，不推送）")
        return 0

    # 5 分钟去重：连续点驳回不要刷爆会话
    try:
        st = json.load(open(STATE, encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        st = {}
    last = st.get("last_notify_ts", 0)
    if now_cn().timestamp() - last < NOTIFY_GAP_SEC and not a.notify:
        print(f"待返工：{len(pend)} 条（{NOTIFY_GAP_SEC}s 内已提示过，跳过推送）")
        return 0

    ids = ",".join(x["id"] for x in pend)
    lines = [f"[守则返工] 待返工 {len(pend)} 条：{ids}"]
    for x in pend[:8]:
        lines.append(f"· {x['id']}｜批注：{x['批注'] or '（无）'}")
    lines.append("按批注改写后重提（新提案），旧条归档；24h 内不返工则进归档候选。")
    ok, msg = notify("\n".join(lines))
    if ok:
        json.dump({"last_notify_ts": now_cn().timestamp(), "ids": ids}, open(STATE, "w", encoding="utf-8"))
        print(f"待返工：{len(pend)} 条 → 已推送守则维护者会话")
    else:
        print(f"待返工：{len(pend)} 条 → 推送失败：{msg}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
