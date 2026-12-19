#!/usr/bin/env python3
"""AG 规则闸门的可执行检查 R7-R11 —— 把原来的「无自动检查（嘴炮）」变成真判定。

用法：check-quality-closure.py r7|r8|r9|r10|r11     退出码 0=PASS，1=FAIL（失败原因打到 stdout）

R7  IM 回帖必须回到原渠道：近 6 小时有入站 ⇒ 同 chat 必须有出站；入站超 30 分钟仍无出站 ⇒ FAIL
R8  IM 来源会话不得静默：近 6 小时有飞书入站 ⇒ 出站账本必须有记录
R9  高危操作先有回滚方案：配置改过 ⇒ 必须有更早的 .bak 备份 + 代签台账存在
R10 代签改动可关停且有审计证据：热配置合法、插件在位、审计日志在、看门狗可停
R11 质量门标题≠实现防呆：ci.sh 每条 run "标题"，标题含 ** 通配 ⇒ 实现里必须有 find/globstar，
    否则 FAIL（历史实锤：标题写 tools/** 实现只扫 feishu-bridge，client.js 坏括号漏检）
"""
import json
import os
import pathlib
import subprocess
import sys
import time
from datetime import datetime

# 路径可注入（对抗测试要造故障场景：能 FAIL 的检查才不是嘴炮）
ROOT = pathlib.Path(os.environ.get("AG_ROOT", "/home/cx/dptest"))
CTX = pathlib.Path(os.environ.get("AG_CTX", str(ROOT / "reports" / "im-context")))
SENT = pathlib.Path(os.environ.get("AG_SENT", str(ROOT / "reports" / "sent-messages.jsonl")))
DELIVERED = pathlib.Path(os.environ.get("AG_DELIVERED", "/home/cx/.dsh-02/storages/session-mail/delivered.jsonl"))
PROFILE = pathlib.Path(os.environ.get("AG_PROFILE", "/home/cx/.dsh-02/profiles/web"))
LEDGER = pathlib.Path(os.environ.get("AG_LEDGER", str(ROOT / "reports" / "VP-PROXY-SIGNATURE-LEDGER.md")))
UNIT = pathlib.Path(os.environ.get("AG_UNIT", str(pathlib.Path.home() / ".config/systemd/user/strata-fault-watchdog.service")))
WINDOW = 6 * 3600


def rows(path):
    out = []
    try:
        text = path.read_text(errors="replace")
    except Exception:
        return out
    for line in text.split("\n"):
        line = line.strip()
        if not line:
            continue
        try:
            out.append(json.loads(line))
        except Exception:
            continue
    return out


def epoch(value):
    """接受 epoch 秒/毫秒 或 ISO 字符串，失败返回 0。"""
    if isinstance(value, (int, float)):
        return value / 1000 if value > 1e11 else float(value)
    if isinstance(value, str) and value:
        try:
            return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()
        except Exception:
            return 0
    return 0


def r7():
    now = time.time()
    inbound = {}
    for f in CTX.glob("*.json"):
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
        except Exception:
            continue
        ts = epoch(d.get("ts"))
        if now - ts <= WINDOW and d.get("chat_id"):
            inbound[d["chat_id"]] = max(inbound.get(d["chat_id"], 0), ts)
    if not inbound:
        return "近 6 小时无 IM 入站 ⇒ 无需回帖"
    out_chats = {r.get("chat") for r in rows(SENT) if now - epoch(r.get("ts")) <= WINDOW}
    missing = [c for c, t in inbound.items() if c not in out_chats and now - t > 1800]
    if missing:
        raise SystemExit(f"有入站但 30 分钟无出站回帖: {missing}")
    return f"近 6 小时入站 {len(inbound)} 个渠道，均有出站记录"


def r8():
    now = time.time()
    inbound = [r for r in rows(DELIVERED)
               if str(r.get("from", "")).startswith("feishu:") and now - epoch(r.get("ts")) <= WINDOW]
    outbound = [r for r in rows(SENT) if now - epoch(r.get("ts")) <= WINDOW]
    if inbound and not outbound:
        raise SystemExit(f"近 6 小时有 {len(inbound)} 条飞书入站，但出站账本 0 条 ⇒ 疑似静默")
    return f"入站 {len(inbound)} 条 / 出站 {len(outbound)} 条"


def r9():
    patch = PROFILE / "cordis.patch.yml"
    if not patch.is_file():
        raise SystemExit("cordis.patch.yml 不存在")
    age = time.time() - patch.stat().st_mtime
    if age <= 24 * 3600:
        backups = [p for p in PROFILE.glob("cordis.patch.yml.bak-*") if p.stat().st_mtime < patch.stat().st_mtime]
        if not backups:
            raise SystemExit("配置 24 小时内改过，但没有更早的 .bak 备份 ⇒ 无回滚方案")
        if not (LEDGER.is_file() and LEDGER.stat().st_size > 0):
            raise SystemExit("配置改过但代签台账 reports/VP-PROXY-SIGNATURE-LEDGER.md 缺失/为空")
        return f"配置 {age/3600:.1f}h 前改过，有 {len(backups)} 份更早备份 + 台账在位"
    return "配置 24 小时内未改 ⇒ 无需回滚方案"


def r10():
    problems = []
    temp = ROOT / "config" / "strata-sampling.json"
    try:
        d = json.loads(temp.read_text(encoding="utf-8"))
        t = d.get("temperature")
        if d.get("enabled", True) and not (isinstance(t, (int, float)) and 0 <= float(t) <= 2):
            problems.append(f"温度热配置取值非法: {t}")
    except Exception as exc:
        problems.append(f"温度热配置不可读/非法 JSON: {exc}")
    plugin = PROFILE / "plugins" / "strata-sampling.js"
    if not plugin.is_file():
        problems.append("插件 plugins/strata-sampling.js 不在位")
    if not (ROOT / "reports" / "strata-sampling-audit.log").is_file():
        problems.append("采样审计日志缺失")
    wd = ROOT / "config" / "fault-watchdog.json"
    try:
        w = json.loads(wd.read_text(encoding="utf-8"))
        if not w.get("targets"):
            problems.append("看门狗 targets 为空")
        if not (ROOT / "tools" / "strata-fault-watchdog.py").is_file():
            problems.append("看门狗程序缺失")
    except Exception as exc:
        problems.append(f"看门狗配置不可读/非法 JSON: {exc}")
    if not UNIT.is_file():
        problems.append("看门狗 unit 缺失（不可停 ⇒ 不可关停）")
    if not (LEDGER.is_file() and LEDGER.stat().st_size > 0):
        problems.append("代签台账缺失")
    if problems:
        raise SystemExit("; ".join(problems))
    return "热配置合法、插件在位、审计在、看门狗可停、台账在位"


def r11():
    import re
    ci = pathlib.Path(os.environ.get("AG_CI", str(ROOT / "tools" / "ci.sh")))
    if not ci.is_file():
        raise SystemExit(f"ci.sh 不存在: {ci}")
    bad = []
    total = 0
    for m in re.finditer(r'^\s*run\s+"([^"]+)"\s+(\S.*)$', ci.read_text(encoding="utf-8"), re.M):
        title, impl = m.group(1), m.group(2)
        total += 1
        if "**" in title and "find" not in impl and "**" not in impl:
            bad.append(f"标题含 ** 通配但实现无 find/globstar: 「{title}」")
    if bad:
        raise SystemExit("; ".join(bad))
    return f"ci.sh {total} 条 run 门标题与实现一致（含 ** 者实现均有 find/globstar）"


def main():
    import _cli
    _cli.parse_args(prog="tools/check-quality-closure.py",
                    description="AG 规则闸门的可执行检查 R7-R11 —— 把原来的「无自动检查（嘴炮）」变成真判定。")
    which = (sys.argv[1] if len(sys.argv) > 1 else "").lower()
    fn = {"r7": r7, "r8": r8, "r9": r9, "r10": r10, "r11": r11}.get(which)
    if fn is None:
        raise SystemExit("用法: check-quality-closure.py r7|r8|r9|r10|r11")
    try:
        print(fn())
    except SystemExit as exc:
        print(exc)
        sys.exit(1)


if __name__ == "__main__":
    main()
