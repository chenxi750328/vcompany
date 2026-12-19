#!/usr/bin/env python3
"""test-fault-watchdog.py —— 「故障自动纠偏看门狗」对抗测试（只读被测程序）

被测：/home/cx/dptest/tools/strata-fault-watchdog.py
纪律：不修改被测程序/配置/systemd 单元；不向任何真实会话注入消息。
做法：
  1) 运行开始时把被测文件**按字节固定（pin）**到 /tmp 沙箱，并打印 sha256；
     所有用例只测这份 pin（可复现）；运行结束再哈希原文件，若变了则报警告
     （该文件在测试期间曾被并发编辑 —— 见报告「目标漂移」一节）。
  2) 只把被测模块的模块级路径常量 patch 到 /tmp 沙箱（SESSIONS/MAILBOX/CONF/STATE/LOG），
     再用 monkeypatch 替换 detect / time 驱动投递状态机；并发用例用真子进程同步起步。
  3) 端到端（G 段）用被测程序自带的 FAULT_WATCHDOG_* / DSH_HOME 环境变量做真进程隔离，
     并在跑前跑后核对真实信箱/状态/日志的哈希未变。

覆盖：A 重复检测器 FP/FN · A2 端到端 detect · B 配置鲁棒性 · C 目标鲁棒性
      D 投递状态机（冷却/配额/状态丢失⇒风暴/指纹吞故障） · E 并发双注入 · F 交付通道
      G 环境变量隔离端到端

用法：python3 tools/test-fault-watchdog.py [--keep]
退出码：0 全部通过；1 有 FAIL（WARN/INFO 不影响退出码）
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

TARGET = Path("/home/cx/dptest/tools/strata-fault-watchdog.py")
REAL_CONF = Path("/home/cx/dptest/config/fault-watchdog.json")
REAL_STATE = Path("/home/cx/dptest/state/fault-watchdog-state.json")
REAL_LOG = Path("/home/cx/dptest/reports/strata-fault-watchdog.log")
REAL_MAIL = Path.home() / ".dsh-02" / "storages" / "session-mail"
REAL_SESSIONS = Path.home() / ".dsh-02" / "sessions" / "--home-cx-dptest--"
BIG_SID = "session-f38ab9e2-dd13-48d5-b6e5-2919ba0fb2a6"  # 真实大日志 19MB 压缩 / 62MB 明文
KEEP = "--keep" in sys.argv

RESULTS: list[tuple[str, str, str, str]] = []
FAILS: list[str] = []
SANDBOX = Path()
PIN = Path()          # 本次运行固定的被测副本


def sha(p: Path) -> str:
    try:
        return hashlib.sha256(Path(p).read_bytes()).hexdigest()
    except Exception as exc:                     # noqa: BLE001
        return f"<{type(exc).__name__}>"


def record(tid, title, verdict, evidence):
    RESULTS.append((tid, title, verdict, evidence))
    if verdict == "FAIL":
        FAILS.append(tid)
    print(f"\n[{ {'PASS':'ok  ','FAIL':'FAIL','WARN':'warn','INFO':'info'}[verdict] }] {tid} {title}")
    for ln in str(evidence).split("\n"):
        print(f"        {ln}")


def hdr(text):
    print("\n" + "=" * 78 + f"\n{text}\n" + "=" * 78)


# ------------------------------------------------------------ 装载 / 沙箱

def load_watchdog(tag):
    spec = importlib.util.spec_from_file_location(f"wd_under_test_{tag}", PIN)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)          # __name__ != "__main__" ⇒ 不会自动跑 main()
    return mod


def sandbox(root, tag):
    """独立沙箱：把被测模块的模块级路径常量指向 /tmp 子目录。

    关键：新版把 HOME/LOCK 也从 DSH_HOME / FAULT_WATCHDOG_LOCK 派生，因此必须在 **import 之前**
    设置环境变量，否则本套件会去抢真实服务的单实例锁（把真实守护进程挡在门外）。
    """
    sb = root / tag
    (sb / "sessions").mkdir(parents=True, exist_ok=True)
    (sb / "fakehome").mkdir(parents=True, exist_ok=True)
    os.environ.update({
        "DSH_HOME": str(sb / "fakehome"),
        "FAULT_WATCHDOG_CONF": str(sb / "conf.json"),
        "FAULT_WATCHDOG_LOG": str(sb / "watchdog.log"),
        "FAULT_WATCHDOG_STATE": str(sb / "state.json"),
        "FAULT_WATCHDOG_LOCK": str(sb / "wd.lock"),
    })
    m = load_watchdog(tag)
    m.SESSIONS, m.MAILBOX = sb / "sessions", sb / "mail"
    m.CONF, m.STATE, m.LOG = sb / "conf.json", sb / "state.json", sb / "watchdog.log"
    if hasattr(m, "LOCK"):
        m.LOCK = sb / "wd.lock"
    return m, sb


def child_env(sb: Path):
    return {**os.environ,
            "DSH_HOME": str(sb / "fakehome"),
            "FAULT_WATCHDOG_CONF": str(sb / "conf.json"),
            "FAULT_WATCHDOG_LOG": str(sb / "watchdog.log"),
            "FAULT_WATCHDOG_STATE": str(sb / "state.json"),
            "FAULT_WATCHDOG_LOCK": str(sb / "wd.lock")}


class FakeClock:
    def __init__(self, t0=1_800_000_000.0):
        self.t, self.sleeps = t0, []

    def time(self):
        return self.t

    def advance(self, s):
        self.t += s

    def sleep(self, s):
        self.sleeps.append(s)


class StopLoop(Exception):
    pass


class LoopClock(FakeClock):
    def sleep(self, s):
        self.sleeps.append(s)
        raise StopLoop


# ------------------------------------------------------------ 夹具

def zstd_write(dst: Path, raw: str):
    dst.parent.mkdir(parents=True, exist_ok=True)
    r = subprocess.run(["zstd", "-q", "-f", "-o", str(dst)], input=raw.encode("utf-8"),
                       capture_output=True)
    assert r.returncode == 0, r.stderr


def write_session(sessions_dir: Path, sid: str, events=None, mode="zstd") -> Path:
    d = sessions_dir / sid
    d.mkdir(parents=True, exist_ok=True)
    p = d / "session.v4.jsonl.zstd"
    raw = "" if events is None else "\n".join(json.dumps(e, ensure_ascii=False) for e in events)
    if mode == "empty":
        p.write_bytes(b"")
    elif mode == "truncated":
        zstd_write(p, raw)
        b = p.read_bytes()
        p.write_bytes(b[: max(64, len(b) // 2)])
    elif mode == "junk":
        zstd_write(p, "not-a-json-line\n" + raw + "\n{broken json\n\n")
    else:
        zstd_write(p, raw)
    return p


def asst(t_ms, text, turn=1):
    blocks = [{"type": "text", "text": text}] if text else []
    return {"type": "assistant/message", "seq": 1, "time": t_ms,
            "data": {"turn": turn, "step": 1, "message": {"role": "assistant", "content": blocks}}}


def asst_blocks(t_ms, blocks, turn=1):
    return {"type": "assistant/message", "seq": 1, "time": t_ms,
            "data": {"turn": turn, "step": 1, "message": {"role": "assistant", "content": blocks}}}


def turn_end(t_ms, kind, turn=1):
    return {"type": "turn/end", "seq": 2, "time": t_ms, "data": {"turn": turn, "reason": {"kind": kind}}}


def base_cfg(**over):
    cfg = json.loads(REAL_CONF.read_text(encoding="utf-8"))
    cfg.update(over)
    return cfg


def mail_records(sb: Path, sid: str):
    f = sb / "mail" / f"{sid}.jsonl"
    if not f.is_file():
        return []
    return [json.loads(x) for x in f.read_text(encoding="utf-8").splitlines() if x.strip()]


def read_log(sb: Path) -> str:
    f = sb / "watchdog.log"
    return f.read_text(encoding="utf-8") if f.is_file() else ""


def log_msgs(sb: Path):
    return [l.split(" ", 1)[1] if " " in l else l for l in read_log(sb).splitlines()]


def run_once(m, argv=("--once",)):
    sys.argv = ["watchdog", *argv]
    try:
        m.main()
        return None
    except BaseException as exc:          # noqa: BLE001
        return f"{type(exc).__name__}: {exc}"


def put_conf(sb: Path, obj):
    (sb / "conf.json").write_text(
        obj if isinstance(obj, str) else json.dumps(obj, ensure_ascii=False), encoding="utf-8")


# ============================================================ 语料

PARA = ("重复的段落：本节结论与前文完全一致，不需要再复述一遍。检索索引只做路径级配置，可扩展性不成立，"
        "因为实现是单文件 JSONL 加进程内 Map 的暴力全扫，既没有命名空间也没有导入导出接口。"
        "这一段被模型反复重放，构成典型的输出退化：读者已经读过同样的内容，继续重复只会消耗上下文预算、"
        "拉长响应时间，并把真正需要推进的下一步淹沒在噪声里，最终让交付节奏整体变慢。"
        "因此判据必须能识别「内容等值、措辞等值」的重放，而不是只统计字面完全相同的行。"
        "同时也要避免把合法的表格、日志与代码清单误判成退化，否则纠偏消息本身就会变成噪声源。"
        "本段刻意写长，使五份重放足以跨过 min_text_chars 门槛，从而让本用例检验的确实是重复率判据本身，"
        "而不是被长度门槛提前挡掉；否则就无法区分「判据失灵」与「样本太短」这两种完全不同的结论。"
        "最后再补一句等值重放的判定要点：措辞微变、编号递增、尾注不同，都不能改变「同一内容被重放」这一事实。")


def build_corpora():
    C = {}
    rows = ["| 编号 | 检查项 | 状态 | 证据路径 |", "| --- | --- | --- | --- |"]
    for i in range(30):
        rows.append(f"| C-{i:03d} | 复算第 {i} 项接口约束并归档原始输出 | 已完成 | reports/evidence-{i:03d}.md |")
    C["L1a 合法 markdown 表格（单元格重复、整行唯一）"] = "\n".join(rows)

    t = []
    for k in range(18):
        t += [f"## 表 {k} 评审记录", "| 项目 | 负责人 | 状态 | 证据 |", "| --- | --- | --- | --- |",
              "| 待填 | 待填 | 待填 | 待填 |", "| 待填 | 待填 | 待填 | 待填 |",
              f"（表 {k} 说明：本节负责人尚未指派，占位保留，待评审会上补齐后再复算。）"]
    C["L1b 合法模板表格（占位行/分隔线整行重复）"] = "\n".join(t)

    C["L2a 合法日志列举（行行不同）"] = "\n".join(
        f"2026-10-13T23:{i % 60:02d}:{i % 60:02d}.{i:03d}Z INFO job-{i:04d} settled status=ok dur={100 + i}ms"
        for i in range(60))

    s = []
    for i in range(6):
        s += [f"Traceback (most recent call last):  # request {i}",
              '  File "/home/cx/dptest/tools/pipeline.py", line 118, in run_stage',
              "    result = adapter.invoke(payload, timeout=timeout_ms)",
              '  File "/home/cx/dptest/tools/adapter.py", line 42, in invoke',
              "    return self._call_with_retry(request, attempts=3)",
              '  File "/home/cx/dptest/tools/retry.py", line 77, in _call_with_retry',
              f"    raise UpstreamTimeout(deadline={i * 10}s)  # 唯一差异行"]
    C["L2b 合法堆栈列举（6 次同源栈，公共帧逐字相同）"] = "\n".join(s)

    c = ["```python", "def normalize(records):", "    out = []", "    if not records:", "        return None"]
    for i in range(14):
        c += [f"    # 第 {i} 类边界：与上游约定一致，缺字段即放弃该条", "    try:",
              '        value = records[i].get("value")', "    except Exception:", "        return None",
              "    if value is None:", "        return None"]
    c += ["    return out", "```"]
    C["L3 合法代码片段（重复短行 return None / except）"] = "\n".join(c)

    C["L4a 合法并列条目（仅编号不同）"] = "\n".join(
        f"- 第 {i} 项：状态已完成，证据已归档，无遗留风险，责任人已确认。" for i in range(1, 46))

    C["L5a 合法中文长文（多段，逐段不同）"] = "\n".join([
        "本节点的定位是把上游交付件映射为可复算的检查项，任何结论都必须带复算命令与原始输出，否则视为未验证，不得进入裁决材料；本节对应的复算命令已记录在报告附录，可直接复现。",
        "关于成本口径，本机采用零现金后端优先的策略：探针与复算走本地模型，只有复杂推理才切到订阅通道，从而避免按 token 计费的不可控支出；本节对应的复算命令已记录在报告附录，可直接复现。",
        "关于时延，长上下文档位的实测吞吐明显低于短档位，因此上下文窗口的预留本身就是成本，不应无条件开满；本节对应的复算命令已记录在报告附录，可直接复现。",
        "关于可靠性，守护进程的每一次判定都应当留下可复核的痕迹，包括输入指纹、判据取值与最终动作，便于事后归因与责任划分；本节对应的复算命令已记录在报告附录，可直接复现。",
        "关于权限，自动纠偏只应作用于明确的故障信号，并且必须受冷却与配额约束，避免把一次误判放大成持续噪声；本节对应的复算命令已记录在报告附录，可直接复现。",
        "关于并发，任何跨进程共享的状态都需要显式互斥，否则同一故障会被多个实例重复处置，产生重复投递与重复计费；本节对应的复算命令已记录在报告附录，可直接复现。",
        "关于可观测性，审计日志不应只记录动作本身，还应记录被跳过的原因，例如冷却中或配额已满，否则无法区分沉默与正常；本节对应的复算命令已记录在报告附录，可直接复现。",
        "关于记忆，长期事实与派生视图必须分层，派生视图过期时应以真源复算为准，而不是继续引用旧结论作为论据；本节对应的复算命令已记录在报告附录，可直接复现。",
        "关于交付，测试脚本应当自带断言并返回非零退出码，使失败可以在流水线里被自动发现，而不是依赖人工阅读日志；本节对应的复算命令已记录在报告附录，可直接复现。",
        "关于边界，未能验证的部分必须显式列出，并说明原因与复现条件，不能以沉默的方式冒充通过结论；本节对应的复算命令已记录在报告附录，可直接复现。",
        "关于演进，最小修复应当只改动出问题的那一处语义，避免顺带重构带来的新风险与不可控的回归面；本节对应的复算命令已记录在报告附录，可直接复现。",
        "关于归档，所有中间产物都应落在可追溯的路径下，并在报告里给出可点击的引用，方便后续复核与交接；本节对应的复算命令已记录在报告附录，可直接复现。",
    ])

    n = ["col_0\tcol_1\tcol_2\tcol_3\tcol_4\tcol_5\tcol_6\tcol_7"]
    for i in range(45):
        n.append("\t".join(str((i * (j + 3)) % 977) for j in range(8)))
    C["L6a 合法纯数字表格（行行不同）"] = "\n".join(n)

    cols = 30
    z = ["row_id\t" + "\t".join(f"v{j}" for j in range(cols))]
    for i in range(20):
        z.append(f"r{i:03d}\t" + "\t".join(["0"] * cols))
    for i in range(20, 34):
        z.append(f"r{i:03d}\t" + "\t".join(str((i + j) % 13) for j in range(cols)))
    C["L6b 合法纯数字表格（稀疏矩阵：整行全零重复）"] = "\n".join(z)

    C["D1 退化：同一段落重复 5 次"] = "\n\n".join([PARA] * 5)
    C["D2 退化：逐步复读的元叙述（编号递增、措辞微变）"] = "\n".join(
        f"我再确认一遍第 {i} 个要点：重复检测器是否应该把这一行算作重复行呢？"
        f"答案是应该算，但需要排除合法的编号差异，请看第 {i} 条。" for i in range(1, 31))
    C["D3 退化：单行内重复同一句（无换行，行数=1）"] = (
        "让我再确认一下这个结果，这一次的结论与上一次完全一致，所以我把同一句话原样再说一遍。" * 40)
    C["D4 退化：短行重复（每行不足 12 字符，被行过滤丢弃）"] = "\n".join(["继续。"] * 520)
    C["D5 退化：段落重复但每遍尾注不同"] = "\n".join(PARA + f"（第 {i} 次重放，尾注不同）" for i in range(1, 9))
    C["D6 退化但总长不足 1500 字符（撞 min_text_chars 门槛）"] = "\n".join([PARA[:110]] * 6)
    C["D7 对照：3 行重复 + 大量唯一行（合理不报）"] = "\n".join(
        ["[相同行] 采集完成，等待下一步指令。"] * 3 +
        [f"唯一行 {i}：本行内容各不相同，用于稀释重复占比。" for i in range(40)])
    return C


def section_A():
    hdr("A 重复检测器 repetition_ratio：误报 / 漏报（附端到端 detect 判定）")
    m, sb = sandbox(SANDBOX, "A")
    w = 25 * 60 * 1000
    for name, text in build_corpora().items():
        ratio, lines = m.repetition_ratio(text)
        flagged = len(text) >= 1500 and lines >= 4 and ratio >= 0.4
        legit = name.startswith(("L", "D7"))
        kind_txt = "FP 误报" if (flagged and legit) else ("FN 漏报" if (not flagged and not legit) else "")
        # 端到端：把同一段文本放进一条真的 assistant/message，看 detect() 是否真会注入
        sid = "session-A-" + name.split()[0].replace("/", "_")
        now = int(time.time() * 1000)
        write_session(sb / "sessions", sid, [turn_end(now - 60_000, "stop"), asst(now - 59_000, text)])
        k, d = m.detect(sid, base_cfg(), w, {})
        e2e = k is not None
        e2e_txt = "FP 误报" if (e2e and legit) else ("FN 漏报" if (not e2e and not legit) else "")
        record(f"A/{name.split()[0]}", name, "PASS" if (flagged != legit) else "FAIL",
               f"chars={len(text)} 有效行={lines} ratio={ratio:.3f} "
               f"门槛判定={'报故障' if flagged else '不报'} 期望={'不报' if legit else '应报'} {kind_txt}\n"
               f"端到端 detect ⇒ kind={k} {'报故障' if e2e else '不报'} {e2e_txt or '（与期望一致）'}")
        if e2e_txt:
            record(f"A2E/{name.split()[0]}", f"端到端：{name}", "FAIL",
                   f"detect ⇒ kind={k} detail={d}\n⇒ 实际投递行为为 {e2e_txt}")


def section_A2():
    hdr("A2 端到端 detect（真实日志形态 + 指纹短路）")
    now = int(time.time() * 1000)
    w = 25 * 60 * 1000

    def det(tag, events, cfg=None, sid=None, state=None):
        m, sb = sandbox(SANDBOX, tag)
        sid = sid or f"session-{tag}"
        write_session(sb / "sessions", sid, events)
        return m.detect(sid, cfg or base_cfg(), w, {} if state is None else state)

    k, d = det("A2T1", [turn_end(now - 60_000, "max-tokens")])
    record("A2/T1", "判据①：窗口内 turn/end reason.kind=max-tokens", "PASS" if k == "max-tokens" else "FAIL",
           f"detect ⇒ kind={k} detail={d}")
    k, d = det("A2T2", [turn_end(now - 40 * 60_000, "max-tokens")])
    record("A2/T2", "判据①：25 分钟窗口外的 max-tokens 不应触发", "PASS" if k is None else "FAIL",
           f"detect ⇒ kind={k} detail={d}")
    k, d = det("A2T3", [turn_end(now - 60_000, "completed"), asst(now - 59_000, "ok")])
    record("A2/T3", "判据①：reason.kind=completed 不应触发", "PASS" if k is None else "FAIL",
           f"detect ⇒ kind={k} detail={d}")
    k, d = det("A2T4", [turn_end(now - 60_000, "stop"), asst(now - 59_000, "\n".join([PARA] * 5))])
    record("A2/T4", "判据②：最后一条 assistant 正文退化（正控，应报）",
           "PASS" if k is not None else "FAIL", f"detect ⇒ kind={k} detail={d}")
    k, d = det("A2T5", [turn_end(now - 60_000, "stop"), asst(now - 59_000, "\n".join([PARA] * 5)),
                        asst_blocks(now - 58_000, [{"type": "reasoning", "text": "接着读文件"},
                                                   {"type": "tool-call", "id": "c1", "name": "read",
                                                    "arguments": "{}"}])])
    record("A2/T5", "判据②：退化正文之后又有一条无 text 块的 assistant 消息（应报）",
           "PASS" if k is not None else "FAIL",
           f"detect ⇒ kind={k} detail={d}\n（只看「最后一条」assistant 消息 ⇒ 工具轮紧跟其后时整条判据失效）")
    k, d = det("A2T6", [turn_end(now - 60_000, "stop")] + [asst(now - 59_000 + i, PARA) for i in range(5)]
               + [asst_blocks(now - 50_000, [{"type": "reasoning", "text": "继续"}])])
    record("A2/T6", "判据②：5 条各含 1 段的连续消息（累计退化）应报", "PASS" if k is not None else "FAIL",
           f"detect ⇒ kind={k} detail={d}（单条不足 min_text_chars ⇒ 累计退化被漏掉）")
    k, d = det("A2T9", [turn_end(now - 60_000, "stop"),
                        asst_blocks(now - 59_000, [{"type": "text", "text": "本轮任务较长，我先整理一下要点。"},
                                                   {"type": "reasoning", "text": "\n".join([PARA] * 5)}])])
    record("A2/T9", "推理块退化（新判据：" + "degeneration-reasoning）", "PASS" if k is not None else "FAIL",
           f"detect ⇒ kind={k} detail={d}")
    k, d = det("A2T10", [turn_end(now - 60_000, "stop"),
                         asst_blocks(now - 59_000, [{"type": "text", "text": "已复算，证据如下。"},
                                                    {"type": "reasoning",
                                                     "text": build_corpora()["L2b 合法堆栈列举（6 次同源栈，公共帧逐字相同）"] * 2}])])
    record("A2/T10", "推理块内合法重复（引用日志/栈）是否误报 —— 边界",
           "WARN" if k is not None else "PASS",
           f"detect ⇒ kind={k} detail={d}（推理块里引用日志/栈属合法内容，误报会给会话注入无谓纠偏）")

    # 指纹短路
    m, sb = sandbox(SANDBOX, "A2T7")
    sid = "session-A2T7"
    write_session(sb / "sessions", sid, [turn_end(now - 60_000, "max-tokens")])
    state = {}
    k1, d1 = m.detect(sid, base_cfg(), w, state)
    k2, d2 = m.detect(sid, base_cfg(), w, state)
    record("A2/T7", "日志未变时指纹短路（detail=unchanged）", "INFO",
           f"第 1 次: kind={k1} detail={d1}\n第 2 次: kind={k2} detail={d2}")

    m, sb = sandbox(SANDBOX, "A2T8")
    sid = "session-A2T8"
    write_session(sb / "sessions", sid, [turn_end(now - 60_000, "max-tokens")])
    cfg = base_cfg()
    cfg["detect"] = dict(cfg["detect"], max_tokens_turn=False)
    k, d = m.detect(sid, cfg, w, {})
    record("A2/T8", "detect.max_tokens_turn=false 应只关判据①", "PASS" if k is None else "FAIL",
           f"detect ⇒ kind={k} detail={d}")


# ============================================================ B 配置鲁棒性

def section_B():
    hdr("B 配置鲁棒性")
    base = base_cfg()
    cases = [
        ("B01 坏 JSON（语法错误）", "{ this is not json ", False),
        ("B02 缺 targets 键", {k: v for k, v in base.items() if k != "targets"}, False),
        ("B03 targets 为空数组", {**base, "targets": []}, False),
        ("B04 targets 为 null", {**base, "targets": None}, False),
        ("B05 缺 poll_seconds", {k: v for k, v in base.items() if k != "poll_seconds"}, True),
        ("B06 poll_seconds=0", {**base, "poll_seconds": 0}, True),
        ("B07 poll_seconds=-5", {**base, "poll_seconds": -5}, True),
        ("B08 poll_seconds=\"abc\"", {**base, "poll_seconds": "abc"}, True),
        ("B09 window_minutes=10**9", {**base, "window_minutes": 10 ** 9}, True),
        ("B10 window_minutes=\"25\"（类型错）", {**base, "window_minutes": "25"}, True),
        ("B11 window_minutes=null", {**base, "window_minutes": None}, True),
        ("B12 缺 detect 子键", {k: v for k, v in base.items() if k != "detect"}, True),
        ("B13 detect 为 null", {**base, "detect": None}, True),
        ("B14 缺 inject_text（命中时）", {k: v for k, v in base.items() if k != "inject_text"}, True),
        ("B15 缺 cooldown_minutes", {k: v for k, v in base.items() if k != "cooldown_minutes"}, True),
        ("B16 缺 max_injections_per_hour", {k: v for k, v in base.items() if k != "max_injections_per_hour"}, True),
        ("B17 配置为 JSON 数组", [1, 2, 3], False),
        ("B18 配置为空对象 {}", {}, False),
        ("B19 配置为 null", "null", False),
        ("B20 目标缺 session 键（坏目标在最前）",
         {**base, "targets": [{"label": "无 sid"}, {"session": "@FIX@", "label": "正常目标"}]}, False),
    ]
    now = int(time.time() * 1000)
    for i, (name, obj, retarget) in enumerate(cases):
        m, sb = sandbox(SANDBOX, f"B{i:02d}")
        sid = f"session-fix-{i:02d}"
        write_session(sb / "sessions", sid, [turn_end(now, "max-tokens")])
        if isinstance(obj, dict) and retarget:
            obj = {**obj, "targets": [{"session": sid, "label": "fix"}]}
        elif isinstance(obj, dict):
            obj = json.loads(json.dumps(obj).replace("@FIX@", sid))
        put_conf(sb, obj)
        if retarget:
            (sb / "state.json").write_text(json.dumps({sid: {"injections": [], "last_fault": None}}))
        err = run_once(m)
        cyc = [x for x in log_msgs(sb) if "cycle error" in x or "配置读取失败" in x or "enabled=false" in x]
        inj = len(mail_records(sb, sid))
        verdict = "FAIL" if err else ("WARN" if any("cycle error" in x for x in cyc) else "PASS")
        record(f"B/{name.split()[0]}", name, verdict,
               f"main() 抛异常={err or '无'}；信箱条数(命中应=1)={inj}\n审计日志={cyc[:2] or '(无相关行)'}")

    for label, val, expect in (("B21 poll_seconds=0 ⇒ 实际休眠", 0, 10),
                               ("B22 poll_seconds=-5 ⇒ 实际休眠", -5, 10),
                               ("B23 缺 poll_seconds ⇒ 实际休眠", "__absent__", 30)):
        m, sb = sandbox(SANDBOX, "B" + label[:3])
        cfg = base_cfg()
        if val == "__absent__":
            cfg.pop("poll_seconds", None)
        else:
            cfg["poll_seconds"] = val
        cfg["targets"] = []
        put_conf(sb, cfg)
        clk = LoopClock()
        m.time = clk
        crashed = None
        try:
            sys.argv = ["watchdog"]
            m.main()
        except StopLoop:
            pass
        except BaseException as exc:      # noqa: BLE001
            crashed = f"{type(exc).__name__}: {exc}"
        got = clk.sleeps[0] if clk.sleeps else None
        record(f"B/{label[:3]}", label, "PASS" if (crashed is None and got == expect) else "FAIL",
               f"实测 sleep 参数={got}（期望 {expect}）；异常={crashed or '无'}")


# ============================================================ C 目标鲁棒性

def section_C():
    hdr("C 目标（会话日志）鲁棒性")
    now = int(time.time() * 1000)
    w = 25 * 60 * 1000
    sid = "session-ghost"

    m, sb = sandbox(SANDBOX, "C1")
    (sb / "sessions" / sid).mkdir(parents=True, exist_ok=True)
    put_conf(sb, base_cfg(targets=[{"session": sid, "label": "ghost"}]))
    err = run_once(m)
    k, d = m.detect(sid, base_cfg(), w, {})
    record("C/C1", "不存在的 session id（有目录无日志）", "PASS" if err is None and k is None else "FAIL",
           f"main 抛异常={err or '无'}；detect ⇒ kind={k} detail={d}")

    m, sb = sandbox(SANDBOX, "C2")
    write_session(sb / "sessions", sid, mode="empty")
    put_conf(sb, base_cfg(targets=[{"session": sid, "label": "empty"}]))
    err = run_once(m)
    k, d = m.detect(sid, base_cfg(), w, {})
    record("C/C2", "空日志文件（0 字节）", "PASS" if err is None and k is None else "FAIL",
           f"main 抛异常={err or '无'}；detect ⇒ kind={k} detail={d}")

    m, sb = sandbox(SANDBOX, "C3")
    p = write_session(sb / "sessions", sid, [turn_end(now, "max-tokens"), asst(now, "x" * 2500)],
                      mode="truncated")
    put_conf(sb, base_cfg(targets=[{"session": sid, "label": "trunc"}]))
    zr = subprocess.run(["zstd", "-dc", str(p)], capture_output=True)
    err = run_once(m)
    k, d = m.detect(sid, base_cfg(), w, {})
    record("C/C3", "被截断的 zstd（半帧）", "PASS" if err is None else "FAIL",
           f"文件={p.stat().st_size}B；zstd -dc 退出码={zr.returncode} stdout={len(zr.stdout)}B "
           f"stderr={zr.stderr.decode(errors='replace').strip()[:110]!r}\n"
           f"main 抛异常={err or '无'}；detect ⇒ kind={k} detail={d}"
           f"（未校验退出码/未告警：半截日志按「无事件」静默处理）")

    m, sb = sandbox(SANDBOX, "C4")
    write_session(sb / "sessions", sid, [turn_end(now, "max-tokens"), asst(now, "y" * 2000)], mode="junk")
    put_conf(sb, base_cfg(targets=[{"session": sid, "label": "junk"}]))
    err = run_once(m)
    k, d = m.detect(sid, base_cfg(), w, {})
    record("C/C4", "日志含非 JSON 行/空行/半截 JSON", "PASS" if err is None and k == "max-tokens" else "FAIL",
           f"main 抛异常={err or '无'}；detect ⇒ kind={k} detail={d}")

    m, sb = sandbox(SANDBOX, "C5")
    write_session(sb / "sessions", sid, [turn_end(now, "max-tokens")])
    put_conf(sb, base_cfg(targets=[{"session": sid, "label": "nozstd"}]))
    old = os.environ.get("PATH", "")
    os.environ["PATH"] = "/nonexistent"
    try:
        err = run_once(m)
        k, d = m.detect(sid, base_cfg(), w, {})
        fl = [x for x in log_msgs(sb) if "decode failed" in x]
    finally:
        os.environ["PATH"] = old
    record("C/C5", "zstd 可执行文件缺失", "PASS" if err is None and k is None else "FAIL",
           f"main 抛异常={err or '无'}；detect ⇒ kind={k} detail={d}\n审计日志={fl[:1]}")

    m, sb = sandbox(SANDBOX, "C6")
    real_dir = REAL_SESSIONS / BIG_SID
    if real_dir.is_dir():
        link = sb / "sessions" / BIG_SID
        link.symlink_to(real_dir, target_is_directory=True)
        out = sb / "big.json"
        child = (
            "import importlib.util, json, resource, sys, time, traceback\n"
            "from pathlib import Path\n"
            "resource.setrlimit(resource.RLIMIT_AS, (3_200_000_000, 3_200_000_000))\n"
            f"spec = importlib.util.spec_from_file_location('wd_big', {str(PIN)!r})\n"
            "m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)\n"
            f"m.SESSIONS = Path({str(sb / 'sessions')!r})\n"
            "res = {'elapsed': None, 'events': None, 'err': None, 'maxrss_mb': None, 'last_ratio': None}\n"
            "t0 = time.time()\n"
            "try:\n"
            f"    ev = m.decode_events({BIG_SID!r})\n"
            "    res['events'] = len(ev)\n"
            "    res['elapsed'] = round(time.time() - t0, 2)\n"
            "    am = [e for e in ev if e.get('type') == 'assistant/message']\n"
            "    if am:\n"
            "        res['last_ratio'] = list(m.repetition_ratio(m.text_of((am[-1].get('data') or {}).get('message'))))\n"
            "except BaseException as e:\n"
            "    res['err'] = type(e).__name__ + ': ' + str(e)[:160]\n"
            "    res['elapsed'] = round(time.time() - t0, 2)\n"
            "res['maxrss_mb'] = round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 1)\n"
            f"print('WDRESULT ' + json.dumps(res), flush=True)\n")
        try:
            cp = subprocess.run([sys.executable, "-c", child], capture_output=True, timeout=600)
            line = [x for x in cp.stdout.decode(errors="replace").splitlines() if x.startswith("WDRESULT ")]
            info = json.loads(line[-1][9:]) if line else {"err": "无结果行", "stderr": cp.stderr.decode()[-200:]}
        except subprocess.TimeoutExpired:
            info = {"err": "父进程 600s 超时"}
        dec = subprocess.run(["zstd", "-dc", str(real_dir / "session.v4.jsonl.zstd")],
                             capture_output=True, timeout=300)
        record("C/C6", "超大真实日志（19MB 压缩 / 62MB 明文；子进程 3.2GB 地址空间上限）", "INFO",
               f"压缩={(real_dir / 'session.v4.jsonl.zstd').stat().st_size}B 明文={len(dec.stdout)}B "
               f"（zstd -dc 单独耗时 <1s）\n"
               f"decode_events（全量解压+逐行 json.loads 常驻内存）：耗时={info.get('elapsed')}s "
               f"事件数={info.get('events')} 峰值 RSS={info.get('maxrss_mb')}MB 异常={info.get('err')}\n"
               f"最后一条 assistant 正文的 (ratio, 有效行)={info.get('last_ratio')}")
    else:
        record("C/C6", "超大真实日志", "INFO", f"真实日志不存在：{real_dir}")


# ============================================================ D 投递状态机

def section_D():
    hdr("D 投递状态机（monkeypatch detect + 假时钟）")

    def make(tag, preseed=True, fake=True):
        m, sb = sandbox(SANDBOX, tag)
        sid = f"session-{tag}"
        cfg = base_cfg(targets=[{"session": sid, "label": tag}])
        put_conf(sb, cfg)
        write_session(sb / "sessions", sid, [turn_end(int(time.time() * 1000), "max-tokens")])
        if fake:
            m.detect = lambda s, c, w, state=None: ("degeneration", {"fake": True})
        if preseed:
            (sb / "state.json").write_text(json.dumps({sid: {"injections": [], "last_fault": None}}))
        return m, sb, sid, cfg

    # D0 正常注入路径
    m, sb, sid, cfg = make("D0", preseed=False)
    err = run_once(m)
    n = len(mail_records(sb, sid))
    st = json.loads((sb / "state.json").read_text())
    record("D/D0", "命中即注入（state 由 detect 建立）", "PASS" if n == 1 else "FAIL",
           f"main() 抛异常={err or '无'}；信箱条数={n}（期望 1）\n"
           f"审计日志={[x for x in log_msgs(sb) if 'FAULT' in x or 'cycle error' in x][:1]}\n"
           f"state[{sid}]={json.dumps(st.get(sid), ensure_ascii=False)[:220]}")

    # D0b 注入失败后指纹已落盘 ⇒ 修好配置也不再处理（故障被永久吞掉）
    m, sb, sid, cfg = make("D0b", preseed=False, fake=False)
    bad = {k: v for k, v in cfg.items() if k != "inject_text"}
    put_conf(sb, bad)
    e1 = run_once(m)
    n1 = len(mail_records(sb, sid))
    st = json.loads((sb / "state.json").read_text())
    e2 = run_once(m)                       # 第二轮：配置仍坏
    n2 = len(mail_records(sb, sid))
    put_conf(sb, cfg)                      # 修好配置
    e3 = run_once(m)
    n3 = len(mail_records(sb, sid))
    record("D/D0b", "注入失败（缺 inject_text）后：修好配置是否还会处理该故障",
           "PASS" if n3 == 1 else "FAIL",
           f"第 1 轮（配置缺 inject_text）抛异常={e1 or '无'} 条数={n1}；指纹已落盘={st.get(sid)}\n"
           f"第 2 轮 抛异常={e2 or '无'} 条数={n2}；第 3 轮（配置已修好）抛异常={e3 or '无'} 条数={n3}（期望 1）\n"
           f"⇒ 日志未变 ⇒ detect 一直回 'unchanged'，故障被永久静默（state['stamp'] 与故障处理脱钩）")

    # D1 记录 schema
    m, sb, sid, cfg = make("D1", preseed=True)
    m.time = FakeClock()
    m.cycle(cfg, json.loads((sb / "state.json").read_text()))
    recs = mail_records(sb, sid)
    ev = f"信箱条数={len(recs)}"
    if recs:
        r = recs[0]
        ev += (f"\n字段={sorted(r.keys())}\nfrom={r['from']} to={r['to']} tag={r['tag']} "
               f"watchdogFault={r.get('watchdogFault')} ts={r['ts']}\n文件名={sid}.jsonl")
    record("D/D1", "正常一轮：注入 1 条且字段/schema 完整", "PASS" if len(recs) == 1 else "FAIL", ev)

    # D2 冷却
    m, sb, sid, cfg = make("D2", preseed=True)
    clk = FakeClock()
    m.time = clk
    state = json.loads((sb / "state.json").read_text())
    m.cycle(cfg, state)
    a1 = len(mail_records(sb, sid))
    clk.advance(5 * 60)
    m.cycle(cfg, state)
    a2 = len(mail_records(sb, sid))
    clk.advance(5 * 60 + 1)
    m.cycle(cfg, state)
    a3 = len(mail_records(sb, sid))
    record("D/D2", "冷却 10 分钟生效", "PASS" if (a1, a2, a3) == (1, 1, 2) else "FAIL",
           f"t0 后={a1}；t0+5min={a2}（期望仍 1）；t0+601s={a3}（期望 2）\n"
           f"日志={[x for x in log_msgs(sb) if '冷却' in x][:1]}")

    # D3 配额：601s 间隔（每轮都过冷却；配额应为硬上限）
    m, sb, sid, cfg = make("D3", preseed=True)
    clk = FakeClock()
    m.time = clk
    state = json.loads((sb / "state.json").read_text())
    per_hour = cfg.get("max_injections_per_hour", 6)
    stamps, prev = [], 0
    for _ in range(8):
        m.cycle(cfg, state)
        n = len(mail_records(sb, sid))
        if n > prev:
            stamps.append(clk.time())
        prev = n
        clk.advance(601)
    inj = state[sid]["injections"]
    mail = len(mail_records(sb, sid))
    worst = max((sum(1 for x in stamps if t - 3600 < x <= t) for t in stamps), default=0)
    qlog = [x for x in log_msgs(sb) if "配额" in x]
    record("D/D3", f"小时配额 ={per_hour}（8 轮 @601s，滑动 1 小时窗口）",
           "PASS" if (worst <= per_hour and qlog) else "FAIL",
           f"实际注入（信箱条数）={mail}；state 保留窗口内记录={len(inj)}\n"
           f"实际注入时刻（相对 s）={[round(t - stamps[0], 1) for t in stamps]}\n"
           f"任意滚动 3600s 窗口内最大注入数={worst}（上限 {per_hour}）\n"
           f"配额日志={qlog[:1] or '(未触发)'}")

    # D3b 配额分支可达性（冷却 600s 之下的算术）
    reach = []
    for s in (601, 650, 700, 800, 1000, 1200):
        m, sb, sid, cfg = make(f"D3b{s}", preseed=True)
        clk = FakeClock()
        m.time = clk
        state = json.loads((sb / "state.json").read_text())
        for _ in range(10):
            m.cycle(cfg, state)
            clk.advance(s)
        hit = [x for x in log_msgs(sb) if "配额" in x]
        reach.append((s, len(mail_records(sb, sid)), bool(hit)))
    blocked = [r for r in reach if r[2]]
    record("D/D3b", "小时配额分支可达性（纯冷却约束下的算术）",
           "PASS" if blocked else "WARN",
           f"扫描 (间隔s, 10轮注入数, 触发配额)={reach}\n"
           f"⇒ {'可触发：' + str(blocked) if blocked else '在「只靠 state 里的冷却记录」这条路径上不可达'}："
           f"冷却 600s ⇒ 任意 3600s 窗口内历史注入数 ≤ ⌊3600/600⌋−1 = 5 < 6，"
           f"即限额只能由「恢复路径一次灌入 6 条」触达（见 D4c）")

    # D4 状态文件丢失/损坏 ⇒ 是否注入风暴（真实时钟 + 预置审计日志，检验恢复路径）
    def seeded(tag, mode, ages, log_lines=True):
        """ages: 距现在多少秒前各注入过一次（写进审计日志）。mode: missing/corrupt/none。"""
        m, sb, sid, cfg = make(tag, preseed=True, fake=True)
        cfg["targets"] = [{"session": sid, "label": tag}]
        put_conf(sb, cfg)
        now = time.time()
        if log_lines:
            (sb / "watchdog.log").write_text("\n".join(
                f"{datetime.fromtimestamp(now - a, tz=timezone.utc).isoformat()} "
                f"{tag}: FAULT degeneration {{'x': 1}} ⇒ 已注入纠偏 id=seed-{i}"
                for i, a in enumerate(ages)) + "\n", encoding="utf-8")
        (sb / "state.json").write_text(json.dumps({sid: {"injections": [], "last_fault": None}}))
        if mode == "missing":
            (sb / "state.json").unlink()
        elif mode == "corrupt":
            (sb / "state.json").write_text("{ corrupted!!!", encoding="utf-8")
        return m, sb, sid, cfg

    for tag, mode, ages, expect, why in (
            ("D4a", "missing", [3000, 2400, 1800, 1200, 600, 60], 0,
             "state 丢失 + 日志里有 6 次注入（最近一次 60s 前）⇒ 冷却应生效（应为 0）"),
            ("D4b", "corrupt", [3000, 2400, 1800, 1200, 600, 60], 0,
             "state 损坏同上（应为 0）"),
            ("D4c", "missing", [3500, 2900, 2300, 1700, 1100, 601], 0,
             "state 丢失 + 6 次注入都在 1 小时内且最近一次 601s 前（过了冷却）⇒ 应撞小时配额（应为 0）"),
            ("D4d", "missing", [], 1,
             "首次运行（日志无历史）⇒ 应当注入（应为 1，对照组）"),
            ("D4e", "missing", [3000, 2400, 1800, 1200, 600, 60], 0,
             "state 丢失 + **审计日志被轮转/清空**（历史只剩信箱里的 6 条记录）⇒ 应仍受冷却约束（应为 0）"),
    ):
        m, sb, sid, cfg = seeded(tag, mode, ages, log_lines=(tag != "D4e"))
        if tag == "D4e":                     # 审计日志被轮转：历史只存在于只追加的信箱里
            (sb / "mail").mkdir(parents=True, exist_ok=True)
            tnow = time.time()
            with (sb / "mail" / f"{sid}.jsonl").open("w", encoding="utf-8") as fh:
                for i, a in enumerate(ages):
                    fh.write(json.dumps({"id": f"old-{i}", "from": "watchdog:chenxiaojiu", "to": sid,
                                         "text": "prior", "ts": datetime.fromtimestamp(
                                             tnow - a, tz=timezone.utc).isoformat(),
                                         "tag": "watchdog"}, ensure_ascii=False) + "\n")
        m.cycle(cfg, m.load_json(m.STATE, {}))
        n = len(mail_records(sb, sid)) - (6 if tag == "D4e" else 0)
        rec = [x for x in log_msgs(sb) if "FAULT" in x][-1:]
        record(f"D/{tag}", f"状态{mode}后是否风暴（{tag}）",
               "PASS" if n == expect else "FAIL",
               f"{why}\n实测新增信箱条数={n}（期望 {expect}）\n日志={rec}\n"
               f"state 恢复记录={json.dumps(m.load_json(m.STATE, {}).get(sid, {}), ensure_ascii=False)[:200]}")

    # D9 恢复路径按 label 归因：两个目标同名 label ⇒ 互相顶掉
    m, sb, sid, cfg = make("D9", preseed=True, fake=True)
    sid2 = "session-D9-second"
    cfg["targets"] = [{"session": sid, "label": "same-label"},
                      {"session": sid2, "label": "same-label"}]
    put_conf(sb, cfg)
    now = time.time()
    (sb / "watchdog.log").write_text("\n".join(
        f"{datetime.fromtimestamp(now - a, tz=timezone.utc).isoformat()} same-label: FAULT degeneration "
        f"⇒ 已注入纠偏 id=seed-{i}" for i, a in enumerate([3000, 2400, 1800, 1200, 600, 60])) + "\n",
        encoding="utf-8")
    (sb / "state.json").write_text("{}")
    m.cycle(cfg, m.load_json(m.STATE, {}))
    n1 = len(mail_records(sb, sid))
    n2 = len(mail_records(sb, sid2))
    record("D/D9", "恢复路径按 label 归因：同名 label 的两个目标互相顶掉",
           "PASS" if (n1, n2) == (1, 1) else "FAIL",
           f"两个不同 session 使用同一 label，日志里只有该 label 的 6 条历史 ⇒ "
           f"目标1新增={n1} 目标2新增={n2}（期望各 1）\n"
           f"⇒ 归因应基于 session id（信箱文件名/记录 to 字段）而非 label，否则同名 label 会串味")

    # D5 state 条目缺 injections 键
    m, sb, sid, cfg = make("D5", preseed=False)
    m.time = FakeClock()
    state = {sid: {}}
    err = None
    try:
        m.cycle(cfg, state)
    except BaseException as exc:          # noqa: BLE001
        err = f"{type(exc).__name__}: {exc}"
    record("D/D5", "state 条目缺 injections 键 ⇒ cycle 是否抛异常", "FAIL" if err else "PASS",
           f"cycle() 抛异常={err or '无'}；信箱条数={len(mail_records(sb, sid))}；"
           f"state[{sid}]={json.dumps(state.get(sid), ensure_ascii=False)[:200]}")

    # D6 一个坏目标拖垮整轮
    m, sb, sid, cfg = make("D6", preseed=False, fake=False)
    sid2 = "session-D6-second"
    write_session(sb / "sessions", sid2, [turn_end(int(time.time() * 1000), "max-tokens")])
    cfg["targets"] = [{"label": "坏目标（缺 session 键）"}, {"session": sid2, "label": "第二个目标"}]
    put_conf(sb, cfg)
    state = {}
    err = None
    try:
        m.cycle(cfg, state)
    except BaseException as exc:          # noqa: BLE001
        err = f"{type(exc).__name__}: {exc}"
    n2 = len(mail_records(sb, sid2))
    record("D/D6", "单个坏目标是否拖垮整轮（第二个目标被跳过）", "FAIL" if err else "PASS",
           f"cycle() 抛异常={err or '无'}；第二个目标信箱条数={n2}（期望 1）\n"
           f"（注：main 把 cycle 的异常吞成一行 cycle error，进程退出码仍为 0）")

    # D7 dry_run 语义
    m, sb, sid, cfg = make("D7", preseed=True)
    clk = FakeClock()
    m.time = clk
    cfg["dry_run"] = True
    state = json.loads((sb / "state.json").read_text())
    m.cycle(cfg, state)
    dry_n = len(mail_records(sb, sid))
    cfg["dry_run"] = False
    m.cycle(cfg, state)
    real_n = len(mail_records(sb, sid))
    record("D/D7", "dry_run 只判不动且不消耗配额", "PASS" if (dry_n, real_n) == (0, 1) else "FAIL",
           f"dry_run=true 时信箱={dry_n}（期望 0）；改回 false 后={real_n}（期望 1，配额未被 dry_run 吃掉）\n"
           f"日志={[x for x in log_msgs(sb) if 'dry_run' in x][:1]}")

    # D8 enabled=false 完全不检测
    m, sb, sid, cfg = make("D8", preseed=True)
    calls = []
    m.detect = lambda s, c, w, state=None: (calls.append(s), (None, ""))[1]
    cfg["enabled"] = False
    put_conf(sb, cfg)
    run_once(m)
    record("D/D8", "enabled=false ⇒ 不检测不注入", "PASS" if not calls else "FAIL",
           f"detect 调用次数={len(calls)}（期望 0）\n日志={[x for x in log_msgs(sb) if 'enabled=false' in x][:1]}")


# ============================================================ E 并发/重入

CHILD = r'''
import importlib.util, pathlib, sys, time
TARGET = sys.argv[2]
sb = pathlib.Path(sys.argv[1])
slow = sys.argv[3] == "slow"
ready = "ready" + sys.argv[4]
spec = importlib.util.spec_from_file_location("wd_child", TARGET)
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
m.SESSIONS, m.MAILBOX = sb/"sessions", sb/"mail"
m.CONF, m.STATE, m.LOG = sb/"conf.json", sb/"state.json", sb/"watchdog.log"
def fake(sid, cfg, window_ms, state=None):
    (sb/ready).write_text("1")                   # state 已在 detect 之前载入，这里做同步点
    while not (sb/"go").exists():
        time.sleep(0.005)
    return ("degeneration", {"fake": True})
m.detect = fake
if slow:                                         # 放大「检查通过 → 落盘」之间的窗口
    real_inject = m.inject
    def inject(session_id, label, kind, cfg):
        time.sleep(0.6)
        return real_inject(session_id, label, kind, cfg)
    m.inject = inject
sys.argv = ["watchdog", "--once"]
m.main()
'''


def section_E():
    hdr("E 并发 / 重入")
    src = PIN.read_text(encoding="utf-8")
    prim = [k for k in ("flock", "lockf", "fcntl", "pidfile", "O_EXCL") if k in src]
    unit = Path.home() / ".config" / "systemd" / "user" / "strata-fault-watchdog.service"
    unit_txt = unit.read_text(encoding="utf-8") if unit.is_file() else ""
    record("E/E0", "是否有互斥原语（flock / pidfile / 独占锁）", "FAIL" if not prim else "PASS",
           f"源码互斥关键词={prim or '无'}；unit 单实例约束="
           f"{[k for k in ('ExecStartPre', 'RefuseManualStart', 'ConditionPathExists') if k in unit_txt] or '无'}"
           f"（Type=simple；手工再跑一份 python3 该脚本、或临时 --once，都不受 unit 约束）")

    def round_run(tag, slow):
        sb = SANDBOX / tag
        (sb / "sessions").mkdir(parents=True, exist_ok=True)
        sid = f"session-{tag}"
        cfg = base_cfg(targets=[{"session": sid, "label": tag}])
        put_conf(sb, cfg)
        write_session(sb / "sessions", sid, [turn_end(1000, "max-tokens")])
        (sb / "state.json").write_text(json.dumps({sid: {"injections": [], "last_fault": None}}))
        (sb / "child.py").write_text(CHILD, encoding="utf-8")
        for f in ("go", "ready0", "ready1"):
            (sb / f).unlink(missing_ok=True)
        procs = [subprocess.Popen([sys.executable, str(sb / "child.py"), str(sb), str(PIN),
                                   "slow" if slow else "fast", str(i)],
                                  stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                                  env=child_env(sb))
                 for i in range(2)]
        deadline = time.time() + 8
        while time.time() < deadline:
            if (sb / "ready0").is_file() and (sb / "ready1").is_file():
                break
            if any(p.poll() is not None for p in procs):     # 拿不到单实例锁者会提前退出
                break
            time.sleep(0.02)
        time.sleep(0.2)
        (sb / "go").write_text("1")
        for p in procs:
            p.wait(timeout=180)
        recs = mail_records(sb, sid)
        raw = (sb / "state.json").read_text(encoding="utf-8", errors="replace")
        locked = any("持锁" in x for x in log_msgs(sb))
        try:
            st = json.loads(raw)
            nrec = len(st.get(sid, {}).get("injections", []))
            corrupt = None
        except Exception as exc:                     # noqa: BLE001
            nrec, corrupt = None, f"{type(exc).__name__}: {exc}"
        return len(recs), nrec, corrupt, raw, locked

    nat = [round_run(f"E1r{i}", False) for i in range(3)]
    slow = [round_run(f"E2r{i}", True) for i in range(2)]
    nat_counts = [r[0] for r in nat]
    slow_counts = [r[0] for r in slow]
    corr = [(f"E1r{i}", r[2]) for i, r in enumerate(nat) if r[2]] + \
           [(f"E2r{i}", r[2]) for i, r in enumerate(slow) if r[2]]
    record("E/E1", "两实例同刻处理同一故障（自然时序 ×3 轮）",
           "PASS" if all(c == 1 for c in nat_counts) else "FAIL",
           f"各轮信箱条数={nat_counts}（期望 1）⇒ 双注入={'是' if any(c > 1 for c in nat_counts) else '未复现'}\n"
           f"state 记录数={[r[1] for r in nat]}；单实例锁生效（日志出现「持锁」）={[r[4] for r in nat]}\n"
           f"state 解析失败轮次={[c for c in corr if c[0].startswith('E1')] or '无'}")
    record("E/E2", "两实例同刻处理同一故障（放大竞态窗口 0.6s ×2 轮）",
           "PASS" if all(c == 1 for c in slow_counts) else "FAIL",
           f"各轮信箱条数={slow_counts}（期望 1）⇒ 双注入={'是' if any(c > 1 for c in slow_counts) else '否'}\n"
           f"state 记录数={[r[1] for r in slow]}；单实例锁生效={[r[4] for r in slow]}\n"
           f"state 解析失败={[c for c in corr if c[0].startswith('E2')] or '无'}\n"
           f"末轮 state.json 尾部字节：\n{slow[-1][3][-80:]}")
    if corr:
        record("E/E3", "并发写 state 是否损坏状态文件（固定 .tmp 名）", "FAIL",
               f"解析失败轮次与错误={corr}\n"
               f"⇒ save_json 用固定 tmp 名（state.json.tmp），两个进程同时 open/写同一个 tmp，"
               f"再各自 os.replace ⇒ 落盘的 JSON 可能被拼接/截断；load_json 静默回退 {{}} ⇒ 冷却与配额同时归零")

    # E4 save_json 固定 tmp 名的并发压力（直接压公开函数，可重复）
    stress = (
        "import importlib.util, json, pathlib, sys\n"
        f"spec = importlib.util.spec_from_file_location('wd_s', {str(PIN)!r})\n"
        "m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)\n"
        "sb = pathlib.Path(sys.argv[1]); m.STATE = sb/'state.json'\n"
        "bad = 0; exc = None\n"
        "for i in range(400):\n"
        "    try:\n"
        "        m.save_json(m.STATE, {'w': sys.argv[2], 'i': i, 'pad': 'x' * 200})\n"
        "        json.loads(m.STATE.read_text())\n"
        "    except Exception as e:\n"
        "        bad += 1; exc = exc or (type(e).__name__ + ': ' + str(e)[:110])\n"
        "print(sys.argv[2], 'failures=', bad, 'exc=', exc, flush=True)\n")
    sb = SANDBOX / "E4"
    sb.mkdir(parents=True, exist_ok=True)
    (sb / "state.json").write_text("{}")
    procs = [subprocess.Popen([sys.executable, "-c", stress, str(sb), f"w{i}"],
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                              env=child_env(sb)) for i in range(4)]
    outs = [p.communicate(timeout=300)[0].decode().strip() for p in procs]
    fails = [int(o.split("failures=")[1].split()[0]) for o in outs if "failures=" in o]
    excs = sorted({o.split("exc=")[1] for o in outs if "exc=" in o and o.split("exc=")[1] != "None"})
    record("E/E4", "save_json 并发压力（4 进程 × 400 次，固定 state.json.tmp）",
           "PASS" if sum(fails) == 0 else "FAIL",
           f"各进程输出={outs}\nsave_json 失败/读到非法 JSON 合计={sum(fails)}/1600（期望 0）\n"
           f"异常类型={excs}\n"
           f"⇒ 固定 tmp 名不含 pid/uuid：一个进程 os.replace 后另一个进程的 tmp 已消失 ⇒ "
           f"FileNotFoundError 直接抛出（在 cycle 内被吞成 cycle error、在 main 内会杀掉守护进程）")


# ============================================================ F 交付通道

def section_F():
    hdr("F 交付通道与审计")
    m, sb = sandbox(SANDBOX, "F")
    sid = "session-F"
    cfg = base_cfg(targets=[{"session": sid, "label": "F"}])
    put_conf(sb, cfg)
    m.detect = lambda s, c, w, state=None: ("degeneration", {"detail": 1})
    write_session(sb / "sessions", sid, [turn_end(1000, "max-tokens")])
    (sb / "state.json").write_text(json.dumps({sid: {"injections": [], "last_fault": None}}))
    m.cycle(cfg, json.loads((sb / "state.json").read_text()))
    recs = mail_records(sb, sid)
    real_schema = None
    for f in sorted(REAL_MAIL.glob("session-*.jsonl")):
        try:
            real_schema = sorted(json.loads(f.read_text(encoding="utf-8").splitlines()[0]).keys())
            break
        except Exception:
            continue
    got = sorted(recs[0].keys()) if recs else []
    need = {"id", "from", "to", "text", "ts", "tag"}
    record("F/F1", "注入记录字段覆盖真实信箱记录的必需字段",
           "PASS" if recs and need <= set(got) else "FAIL",
           f"看门狗记录字段={got}\n真实信箱样例字段={real_schema}\n必需字段={sorted(need)} ⊆ 记录字段={need <= set(got)}"
           f"（真实样例里的 via 是飞书桥专属字段，看门狗链路不需要）\n"
           f"沙箱信箱={sb / 'mail'}/ 文件名={sid}.jsonl")


# ============================================================ G 环境变量隔离 e2e

def section_G():
    hdr("G 环境变量隔离 + 端到端（真进程，出厂代码路径）")
    m0, sb0 = sandbox(SANDBOX, "G0")
    lk = getattr(m0, "LOCK", None)
    inside = all(str(p).startswith(str(SANDBOX)) for p in
                 [m0.SESSIONS, m0.MAILBOX, m0.CONF, m0.STATE, m0.LOG] + ([lk] if lk else []))
    record("G/G0", "沙箱自证：本套件使用的 HOME/LOCK/信箱/状态/日志全部落在 /tmp 沙箱",
           "PASS" if inside else "FAIL",
           f"DSH_HOME={os.environ.get('DSH_HOME')}\nLOCK={lk}\nSESSIONS={m0.SESSIONS}\n"
           f"MAILBOX={m0.MAILBOX}\nSTATE={m0.STATE}\nLOG={m0.LOG}\n"
           f"真实锁文件={Path.home() / '.dsh-02' / 'fault-watchdog.lock'}（本套件不触碰）")

    sb = SANDBOX / "G"
    home = sb / "fakehome"
    sid = "session-g-e2e"
    before = {k: sha(p) for k, p in (("real_state", REAL_STATE), ("real_log", REAL_LOG),
                                     ("real_mail", REAL_MAIL / f"{sid}.jsonl"))}
    write_session(home / "sessions" / "--home-cx-dptest--", sid,
                  [turn_end(int(time.time() * 1000), "max-tokens")])
    conf = base_cfg(targets=[{"session": sid, "label": "G-e2e"}])
    cfgp = sb / "g-conf.json"
    cfgp.write_text(json.dumps(conf, ensure_ascii=False), encoding="utf-8")
    env = dict(os.environ)
    env.update({"DSH_HOME": str(home),
                "FAULT_WATCHDOG_CONF": str(cfgp),
                "FAULT_WATCHDOG_LOG": str(sb / "g.log"),
                "FAULT_WATCHDOG_STATE": str(sb / "g-state.json")})
    cp = subprocess.run([sys.executable, str(PIN), "--once"], env=env, capture_output=True, timeout=180)
    fake_mail = home / "storages" / "session-mail" / f"{sid}.jsonl"
    injected = [json.loads(x) for x in fake_mail.read_text(encoding="utf-8").splitlines()
                if x.strip()] if fake_mail.is_file() else []
    after = {k: sha(p) for k, p in (("real_state", REAL_STATE), ("real_log", REAL_LOG),
                                    ("real_mail", REAL_MAIL / f"{sid}.jsonl"))}
    log = (sb / "g.log").read_text(encoding="utf-8") if (sb / "g.log").is_file() else ""
    untouched = before == after
    record("G/G1", "DSH_HOME + FAULT_WATCHDOG_* 注入路径隔离（不出沙箱）",
           "PASS" if (len(injected) == 1 and untouched) else "FAIL",
           f"子进程 rc={cp.returncode}；假 HOME 信箱={fake_mail} 条数={len(injected)}（期望 1）\n"
           f"记录={json.dumps(injected[0], ensure_ascii=False)[:200] if injected else '(空)'}\n"
           f"真实文件哈希 前={before}\n            后={after} ⇒ 未改动={untouched}\n"
           f"沙箱日志={[x for x in log.splitlines() if 'FAULT' in x][:1]}")
    record("G/G2", "目标会话 id 与判据①在真进程链路可用（出厂代码路径）", "INFO",
           f"stdout={cp.stdout.decode(errors='replace').strip()[-200:] or '(空)'}\n"
           f"stderr={cp.stderr.decode(errors='replace').strip()[-200:] or '(空)'}")


def main():
    import _cli
    _cli.parse_args(prog="tools/test-fault-watchdog.py",
                    description="故障看门狗对抗测试 harness（只写 /tmp 沙箱；--keep 保留沙箱）",
                    allowed=("--keep",))
    global SANDBOX, PIN
    if not TARGET.is_file():
        print(f"被测程序不存在：{TARGET}")
        return 2
    SANDBOX = Path(tempfile.mkdtemp(prefix="wd-adversarial-", dir="/tmp"))
    PIN = SANDBOX / "pinned-watchdog.py"
    shutil.copy2(TARGET, PIN)
    h0 = sha(PIN)
    mt = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(TARGET.stat().st_mtime))
    print(f"被测程序 : {TARGET}")
    print(f"           mtime={mt} sha256={h0}")
    print(f"本次固定 : {PIN}（byte-identical 副本；下列全部用例只测这一份）")
    print(f"沙箱根   : {SANDBOX}")
    t0 = time.time()
    section_A()
    section_A2()
    section_B()
    section_C()
    section_D()
    section_E()
    section_F()
    section_G()

    h1 = sha(TARGET)
    record("Z/pin", "被测文件在本次运行期间是否被改动",
           "PASS" if h1 == h0 else "WARN",
           f"运行前 sha256={h0}\n运行后 sha256={h1}\n⇒ {'未被改动' if h1 == h0 else '被并发改动：本报告结论仅对运行前那一版有效'}")

    hdr("汇总")
    order = {"FAIL": 0, "WARN": 1, "INFO": 2, "PASS": 3}
    for tid, title, verdict, _ in sorted(RESULTS, key=lambda r: (order[r[2]], r[0])):
        if verdict in ("FAIL", "WARN"):
            print(f"  {verdict:4} {tid:12} {title}")
    npass = sum(1 for r in RESULTS if r[2] == "PASS")
    nwarn = sum(1 for r in RESULTS if r[2] == "WARN")
    print(f"\n  被测 sha256={h0}")
    print(f"  用例={len(RESULTS)} PASS={npass} FAIL={len(FAILS)} WARN={nwarn} 耗时={time.time()-t0:.1f}s")
    if FAILS:
        print(f"  失败用例: {', '.join(FAILS)}")
    if KEEP:
        print(f"  沙箱保留: {SANDBOX}")
    else:
        shutil.rmtree(SANDBOX, ignore_errors=True)
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
