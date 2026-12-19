#!/usr/bin/env python3
"""端到端对抗测试：用**假 DSH home + 合成会话日志**造故障，验证看门狗真的会注入纠偏。

为什么需要：看门狗的关键行为（故障 → 注入）在生产里只在随机时刻发生，无法按需验证；
本测试在隔离环境里造出「撞上限」与「推理退化」两种合成故障，端到端跑 `--once`，
断言：① 会往会话邮箱追加一条 watchdog 记录 ② 字段与 schema 一致 ③ 冷却期内不重复注入
④ 正常内容的会话不误报。**全程不触碰真实会话、真实配置、真实邮箱。**

运行：python3 /home/cx/dptest/tools/test-fault-watchdog-e2e.py   退出码 0 = 全部通过
"""
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import time
import uuid

WATCHDOG = "/home/cx/dptest/tools/strata-fault-watchdog.py"
results = []


def build_home(root, session_id, events):
    """造假 DSH home：会话目录 + zstd 日志。"""
    sdir = root / "sessions" / "--home-cx-dptest--" / session_id
    sdir.mkdir(parents=True, exist_ok=True)
    plain = root / f"{session_id}.jsonl"
    plain.write_text("\n".join(json.dumps(e) for e in events) + "\n", encoding="utf-8")
    out = sdir / "session.v4.jsonl.zstd"
    subprocess.run(["zstd", "-q", "-f", str(plain), "-o", str(out)], check=True)
    plain.unlink()
    (root / "storages" / "session-mail").mkdir(parents=True, exist_ok=True)
    return out


def run_once(root, conf, log, state):
    env = dict(os.environ)
    env.update({
        "DSH_HOME": str(root),
        "FAULT_WATCHDOG_CONF": str(conf),
        "FAULT_WATCHDOG_LOG": str(log),
        "FAULT_WATCHDOG_STATE": str(state),
    })
    return subprocess.run([sys.executable, WATCHDOG, "--once"], capture_output=True, text=True, env=env)


def mailbox_records(root, sid):
    f = root / "storages" / "session-mail" / f"{sid}.jsonl"
    if not f.is_file():
        return []
    return [json.loads(l) for l in f.read_text().split("\n") if l.strip()]


def case(name, ok, detail=""):
    results.append((ok, name, detail))


def main():
    now_ms = int(time.time() * 1000)
    base = pathlib.Path(tempfile.mkdtemp(prefix="wde2e-"))
    conf = base / "conf.json"
    log = base / "wd.log"
    state = base / "state.json"

    def write_conf(targets, **over):
        cfg = {
            "enabled": True, "dry_run": False, "poll_seconds": 60, "window_minutes": 25,
            "cooldown_minutes": 10, "max_injections_per_hour": 6,
            "targets": targets,
            "detect": {"max_tokens_turn": True, "repetition_ratio": 0.4,
                       "min_text_chars": 1500, "min_text_lines": 4},
            "inject_text": "TEST 纠偏文本",
        }
        cfg.update(over)
        conf.write_text(json.dumps(cfg, ensure_ascii=False), encoding="utf-8")

    # ── 场景 1：合成「撞输出上限」 ⇒ 必须注入 ────────────────────────
    sid = "session-" + str(uuid.uuid4())
    build_home(base, sid, [
        {"type": "turn/start", "seq": 0, "time": now_ms - 5000, "data": {"turn": 1}},
        {"type": "assistant/message", "seq": 1, "time": now_ms - 4000,
         "data": {"turn": 1, "message": {"content": [{"type": "text", "text": "短回答"}]}}},
        {"type": "turn/end", "seq": 2, "time": now_ms - 3000,
         "data": {"turn": 1, "reason": {"kind": "max-tokens"}}},
    ])
    write_conf([{"session": sid, "label": "合成-撞上限"}])
    r = run_once(base, conf, log, state)
    recs = mailbox_records(base, sid)
    case("合成撞上限 ⇒ 注入 1 条", len(recs) == 1, f"n={len(recs)} rc={r.returncode}")
    if recs:
        rec = recs[0]
        keys = set(rec.keys())
        case("注入记录 schema 正确（id/from/to/text/ts/tag）",
             {"id", "from", "to", "text", "ts", "tag"} <= keys and rec["to"] == sid
             and rec["from"] == "watchdog:chenxiaojiu" and rec["tag"] == "watchdog",
             json.dumps({k: rec[k] for k in ("from", "to", "tag", "watchdogFault")}, ensure_ascii=False))
    case("故障被记入审计日志", "FAULT max-tokens" in log.read_text(encoding="utf-8", errors="replace"))

    # ── 场景 2：冷却期内再跑 ⇒ 不得重复注入 ─────────────────────────
    run_once(base, conf, log, state)
    recs2 = mailbox_records(base, sid)
    case("冷却期内不重复注入", len(recs2) == 1, f"n={len(recs2)}")

    # ── 场景 3：正常会话（无故障）⇒ 不注入 ──────────────────────────
    sid_ok = "session-" + str(uuid.uuid4())
    build_home(base, sid_ok, [
        {"type": "assistant/message", "seq": 0, "time": now_ms - 1000,
         "data": {"turn": 1, "message": {"content": [{"type": "text", "text": "一切正常，工作完成。"}]}}},
        {"type": "turn/end", "seq": 1, "time": now_ms - 900,
         "data": {"turn": 1, "reason": {"kind": "completed"}}},
    ])
    write_conf([{"session": sid_ok, "label": "合成-正常"}])
    run_once(base, conf, log, state)
    case("正常会话不误报", mailbox_records(base, sid_ok) == [])

    # ── 场景 4：文本退化（长且高度重复）⇒ 必须注入 ──────────────────
    sid_rep = "session-" + str(uuid.uuid4())
    para = "这是一段会被反复复述的退化文本，用来模拟模型卡在重复循环里的情况，长度足够触发判据。"
    build_home(base, sid_rep, [
        {"type": "assistant/message", "seq": 0, "time": now_ms - 1000,
         "data": {"turn": 1, "message": {"content": [{"type": "text", "text": "\n".join([para] * 40)}]}}},
        {"type": "turn/end", "seq": 1, "time": now_ms - 900,
         "data": {"turn": 1, "reason": {"kind": "completed"}}},
    ])
    write_conf([{"session": sid_rep, "label": "合成-退化"}])
    run_once(base, conf, log, state)
    case("文本退化（40 行同段，约 1800 字符）⇒ 注入", len(mailbox_records(base, sid_rep)) == 1,
         f"n={len(mailbox_records(base, sid_rep))}")

    # ── 场景 4b：长文本但重复度不足 ⇒ 不得误报 ──────────────────────
    sid_mix = "session-" + str(uuid.uuid4())
    uniq = "\n".join(
        f"核查项{chr(0x4e00 + i)}：针对第 {i} 类信号做独立验证，结论需与原始证据逐条对应，不得凭印象。"
        for i in range(32))
    build_home(base, sid_mix, [
        {"type": "assistant/message", "seq": 0, "time": now_ms - 1000,
         "data": {"turn": 1, "message": {"content": [{"type": "text", "text": uniq}]}}},
        {"type": "turn/end", "seq": 1, "time": now_ms - 900,
         "data": {"turn": 1, "reason": {"kind": "completed"}}},
    ])
    write_conf([{"session": sid_mix, "label": "合成-低重复"}])
    run_once(base, conf, log, state)
    case("长文本但低重复度 ⇒ 不误报", mailbox_records(base, sid_mix) == [],
         f"n={len(mailbox_records(base, sid_mix))}")

    # ── 场景 4c：退化发生在**推理内部** ⇒ 也必须注入（E4 缺口） ───────
    # 生产实测：撞上限轮的可见正文只有 87~366 字符，退化藏在 reasoning_content 里
    sid_rsn = "session-" + str(uuid.uuid4())
    rpara = "我需要再检查一遍这一步的结论是否正确，并且重复地重新审视同一个问题以确保没有遗漏。"
    build_home(base, sid_rsn, [
        {"type": "assistant/message", "seq": 0, "time": now_ms - 1000,
         "data": {"turn": 1, "message": {"content": [
             {"type": "text", "text": "好的"},                       # 正文极短（真实形态）
             {"type": "reasoning", "text": "\n".join([rpara] * 40)},  # 推理里 40 行同段
         ]}}},
        {"type": "turn/end", "seq": 1, "time": now_ms - 900,
         "data": {"turn": 1, "reason": {"kind": "completed"}}},
    ])
    write_conf([{"session": sid_rsn, "label": "合成-推理退化"}])
    run_once(base, conf, log, state)
    case("推理块退化（正文极短）⇒ 注入", len(mailbox_records(base, sid_rsn)) == 1,
         f"n={len(mailbox_records(base, sid_rsn))}")

    # ── 场景 5：dry_run ⇒ 只判不动 ──────────────────────────────────
    sid_dry = "session-" + str(uuid.uuid4())
    build_home(base, sid_dry, [
        {"type": "turn/end", "seq": 0, "time": now_ms - 1000,
         "data": {"turn": 1, "reason": {"kind": "max-tokens"}}},
    ])
    write_conf([{"session": sid_dry, "label": "合成-dry"}], dry_run=True)
    run_once(base, conf, log, state)
    case("dry_run 不注入", mailbox_records(base, sid_dry) == [])

    # ── 场景 6：enabled=false ⇒ 完全不动作 ──────────────────────────
    write_conf([{"session": sid_dry, "label": "合成-off"}], enabled=False)
    run_once(base, conf, log, state)
    case("enabled=false 不注入", mailbox_records(base, sid_dry) == [])

    bad = 0
    for ok, name, detail in results:
        if not ok:
            bad += 1
        print(f"  {'✅' if ok else '✗ '} {name}" + (f"   [{detail}]" if detail and not ok else ""))
    print(f"\n  {len(results) - bad}/{len(results)} 项通过" + ("  ⇒ 故障→注入链路端到端成立" if bad == 0 else ""))
    shutil.rmtree(base, ignore_errors=True)
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
