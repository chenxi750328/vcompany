#!/usr/bin/env python3
"""STEP0 · S0-5：run 层手工监控的「一行留痕」。

刻意**不自动派单、不自动回收**（那是 STEP2 的事）：本工具只读 RUN 表，输出一行结论，
可 `--append` 到 `reports/evidence/step0-run-monitor/<日期>.md`。
目的：让"我盯进度"这件事有固定节拍和留痕，而不是想起来才看一眼。

判据（每条都能红）：
  - 有终态未回收 ⇒ 僵尸，⚠️ 并点名（僵尸=调度器看不见成果）
  - 有 live run 超过 --sla 分钟还没终态 ⇒ 卡住，⚠️ 点名
  - cannot_start 原因 Top3（说明"派得出去但起不来"的具体卡点）

用法：
  python3 tools/run-monitor-line.py                 # 只看
  python3 tools/run-monitor-line.py --append         # 追加到今天的留痕文件
  python3 tools/run-monitor-line.py --sla 30
  - 留痕文件的最后一条超过 --max-gap 分钟 ⇒ 认定"节拍停了"，⚠️ 报红（S0-5b）
      ※ 这条必须在 append 之前判，否则刚写的那行永远让 gap=0，判据变橡皮章

退出码：0 无异常；1 有僵尸 / 卡住的 live run / 节拍停了
"""
from __future__ import annotations

import argparse
import collections
import datetime
import json
import os
import pathlib
import subprocess
import sys
import time

BASE = pathlib.Path("/home/cx/dptest")
RUNS = pathlib.Path(os.environ.get("DISPATCH_RUNS") or (BASE / "data/dispatch/runs.jsonl"))
OUTDIR = pathlib.Path(os.environ.get("STEP0_MONITOR_DIR") or (BASE / "reports/evidence/step0-run-monitor"))
TERMINAL = ("completed", "failed", "timeout", "cancelled", "cannot_start", "ended_no_output")


def load():
    cur = {}
    if not RUNS.exists():
        return cur
    for line in RUNS.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            r = json.loads(line)
        except Exception:
            continue
        rid = r.get("run_id") or r.get("id")
        if rid:
            cur.setdefault(rid, {}).update(r)   # 同 run 多行：最后一行覆盖
    return cur


def last_beat(f):
    """读留痕文件里最后一条节拍的时间（行格式：- YYYY-MM-DDTHH:MM｜…）。没有则 None。"""
    if not f.exists():
        return None
    for line in reversed(f.read_text(encoding="utf-8").splitlines()):
        line = line.strip()
        if line.startswith("- "):
            stamp = line[2:18]
            try:
                return datetime.datetime.fromisoformat(stamp).astimezone()
            except Exception:
                continue
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--append", action="store_true")
    ap.add_argument("--sla", type=int, default=30, help="live run 允许的最长分钟数")
    # ★ 2026-12-05 03:3x（数据驱动改阈值，不是"让它别红"）：
    #   原阈值 45＝30min 节拍的 1.5 倍，隐含假设「事件直达」。但实际信道是 ag-chat **defer**：
    #   目标会话忙 ⇒ 事件进 digest 队列，由 ag-chat-digest-flush **每 30 分钟**合并投一条。
    #   ⇒ 结构上最坏就是「跳过一轮(30) + 批处理(30) ≈ 60min」，45 根本守不住。
    #   实测（reports/evidence/step0-run-monitor 全部 13 条留痕）：中位 34min、p90 66min、
    #   >45min 占 42% ⇒ 45 这个阈值一直在报红，而心跳本身没漏跑（都是 deferred_busy）。
    #   口径：阈值取 p90 之上留一档 = 75min；**同时**把真实瓶颈（批处理延迟）单独报出来，
    #   不许用提高阈值把病因盖掉（所以新增 defer_busy 占比那一行）。
    ap.add_argument("--max-gap", type=int, default=75,
                    help="节拍最大间隔（分钟）；超过=监控真断了（默认 75＝30min 节拍 + 30min digest 批处理 + 余量）")
    ap.add_argument("--no-cadence", action="store_true", help="跳过节拍新旧检查")
    a = ap.parse_args()

    now = datetime.datetime.now().astimezone()
    cur = load()
    today = str(now)[:10]
    tdy = [r for r in cur.values() if str(r.get("started_at", "")).startswith(today)]
    states = collections.Counter(str(r.get("state")) for r in cur.values())
    # 2026-11-24 修：口径与 run-layer 的 TERMINAL 对齐（原来漏了 cannot_start ⇒ 这类终态 run
    # 既不算僵尸也不被回收，判据⑥ 对它们永远绿；实测 run-20261124-113043-a581d7 挂了 2 小时没人看见）
    zombies = [rid for rid, r in cur.items()
               if r.get("state") in ("completed", "failed", "timeout", "cancelled", "cannot_start")
               and not r.get("reaped_at")]
    # 2026-11-24 15:31：cannot_start ≠ 死了。实测 run-20261124-151429-f9ad8a 判 cannot_start（session_busy），
    # 但目标席陈正飞正在跑（last_flush 2.1min、requests +1）。这类是「目标席占着，等下个空档」，
    # 不是僵尸 —— 直接算僵尸会天天谎报。判据：终态 + 未回收 + **目标席此刻不在跑**。
    false_zombies = []
    in_window = []   # cannot_start 但 late_start 观测窗未过（不可回收，不是僵尸）
    if zombies:
        for rid in list(zombies):
            r = cur.get(rid) or {}
            if str(r.get("state")) != "cannot_start":
                continue
            # 2026-11-24 17:02（16:30 拍误判纠正）：cannot_start 在 late_start 观测窗内
            # （deadline_at 未到）本来就不该回收，reap 也拒收 —— 这不是僵尸。
            # 实测 f9ad8a/470d5a：deadline 17:14/17:19，SLA 7200s，窗还没到。
            _dl = None
            try:
                _dl = datetime.datetime.fromisoformat(str(r.get("deadline_at") or ""))
                if _dl.tzinfo is None:              # 台账里是 naive 本地时间，now 是 aware ⇒ 对齐时区
                    _dl = _dl.astimezone()
            except Exception:
                _dl = None
            # 与 tools/run-layer.py:_late_window_expired 的 grace_sec=600 对齐：
            # reap 在 deadline+600s 之前一律拒收，那 monitor 在这之前就不能报僵尸（否则自相矛盾）
            _dl_ex = _dl + datetime.timedelta(seconds=600) if _dl is not None else None
            if _dl_ex is not None and now < _dl_ex:
                zombies.remove(rid)
                in_window.append(rid)
                continue
            try:
                p = subprocess.run([sys.executable, str(BASE / "tools/run-layer.py"), "explain", rid],
                                   capture_output=True, text=True, timeout=60)
                info = json.loads((p.stdout or "").strip().splitlines()[0])
                if (info.get("target_running") is True) or str((info.get("ag_state") or {}).get("running")).lower() == "true":
                    zombies.remove(rid)
                    false_zombies.append(rid)
            except Exception as _e:   # 不允许静默：拿不到目标席状态就保留「可能僵尸」并留痕
                print(f"[warn] 假僵尸判定失败 {rid}: {_e}", file=sys.stderr)
                continue
    why = collections.Counter()
    for r in tdy:
        if r.get("state") == "cannot_start":
            why[str(r.get("reason") or r.get("last_error") or "?")[:32]] += 1
    stuck = []
    for rid, r in cur.items():
        if r.get("state") in TERMINAL:
            continue
        # 2026-11-24 17:01（STEP0 16:30 拍误报纠正）：unknown 属「已判定」的异常态，
        # 已回收（reaped_at 非空）就不是「在跑」⇒ 不能算卡住 live。
        # 实测 run-20261124-010627-fcded9 于 11:11:21 reaper=cto 已回收，却被算成 live 挂了 14 小时。
        if r.get("state") == "unknown" and r.get("reaped_at"):
            continue
        try:
            t0 = datetime.datetime.fromisoformat(str(r.get("started_at")))
            if (now - t0).total_seconds() / 60 > a.sla:
                stuck.append((rid, str(r.get("ag") or r.get("target_seat")), int((now - t0).total_seconds() / 60)))
        except Exception:
            continue

    # S0-5b：节拍停了必须报红（在 append 之前判，否则刚写的行会让 gap 永远为 0）
    beat_file = OUTDIR / ("%s.md" % today)
    gap_min = None
    beat_warn = None
    if not a.no_cadence:
        last = last_beat(beat_file)
        if last is None:
            # ★ 2026-12-05 00:30（自查）：跨日第一跑必定报「无节拍记录」—— 今天的文件刚建、还没有行。
            #   但 gap 是真实存在的（上一跑是昨天 23:55）。用"今天文件空"当"没有节拍"
            #   = 拿我自己的写入时机冒充被测对象的状态 ⇒ 假红（每天必然触发一次）。
            #   修法：今天无留痕 ⇒ 回看前两天文件取最后一条；两天都没有才算"无记录"。
            _td = datetime.date.fromisoformat(today)
            for _back in (1, 2):
                _lb = last_beat(OUTDIR / ("%s.md" % (_td - datetime.timedelta(days=_back))))
                if _lb is not None:
                    last = _lb
                    break
        if last is None:
            beat_warn = "无节拍记录（近 3 天留痕文件里都查不到任何留痕行）"
        else:
            gap_min = int((now - last).total_seconds() / 60)
            if gap_min > a.max_gap:
                beat_warn = "节拍断了 %dmin（上限 %dmin，最后一条 %s）" % (
                    gap_min, a.max_gap, last.strftime("%H:%M"))
            elif gap_min > 45:
                # 45~75：没断，但慢。要说清"慢在哪"——批处理，不是心跳没跑。
                beat_warn = ("节拍偏慢 %dmin（未超上限 %dmin）⇒ 瓶颈是 ag-chat defer 批处理"
                             "（digest 每 30min 合并投递），不是心跳漏跑" % (gap_min, a.max_gap))

    # ★ 2026-12-05 03:3x：把**送达方式**报出来。心跳慢了到底是谁的问题？
    #   实测 24h：STEP0 队列行里 ack=deferred_busy 有 219 条、acked_running 只有 12 条
    #   ⇒ 绝大多数心跳是"目标在忙 ⇒ 进 digest 队列 ⇒ 最多等 30min"。
    #   这一行就是为了不再把"批处理延迟"误读成"心跳漏跑"。
    # ★★ 2026-12-05 09:3x（第 67 笔）：**同一个数被当成"当前积压"报了一整天**。
    #   原实现把 queue.jsonl 里 STEP0 的所有历史行按 ack 分桶累加 ——
    #   而 queue.jsonl 是 **append-only 历史**（实测 621 行 STEP0 覆盖 11-25 至今）⇒
    #   `deferred_busy 231` 是**自 11-25 起的累计行数**，不是"现在有 231 件在等"。
    #   证据：它每次心跳只增不减（231→231→231…），而队列 pending 一直是 0–2 件。
    #   口径：**累计量与当前量必须分开印，且各自带时间窗**；混着印就是同屏异口径的极端版
    #   （读者会拿一个"从上线到现在"的数当"此刻"的读数）。
    _now_ts = time.time()
    _win = 35 * 60          # 一个节拍 + 余量：这段内的行才算"当前"
    try:
        _bs = _db = _bs_c = _db_c = 0
        for _ln in open(str(BASE / "data/dispatch/queue.jsonl"), encoding="utf-8"):
            _ln = _ln.strip()
            if not _ln or "STEP0-HEARTBEAT" not in _ln:
                continue
            _r = json.loads(_ln)
            if _r.get("task_id") != "STEP0-HEARTBEAT":
                continue
            _a = str(_r.get("ack") or "")
            _is_cur = False
            try:
                _t = datetime.datetime.fromisoformat(str(_r.get("ts") or "")).timestamp()
                _is_cur = (_now_ts - _t) <= _win
            except (ValueError, TypeError):
                _is_cur = False
            if _a == "deferred_busy":
                _db += 1
                _db_c += 1 if _is_cur else 0
            elif _a == "acked_running":
                _bs += 1
                _bs_c += 1 if _is_cur else 0
        deliver_note = ("送达：近 %dmin 内 deferred_busy %d ｜ acked_running %d"
                        "（历史累计 %d / %d 行，**是累计不是当前积压**）"
                        "（前者=目标忙⇒进 digest 队列，最多等 30min）"
                        % (_win // 60, _db_c, _bs_c, _db, _bs))
    except Exception:
        deliver_note = "送达：读不到 queue.jsonl（**不是 0**，是没读到）"

    warn = []
    if beat_warn:
        warn.append("节拍 ⏰ " + beat_warn)
    if zombies:
        warn.append("僵尸 run %d：%s" % (len(zombies), ",".join(zombies[:5])))
    if false_zombies:
        warn.append("假僵尸（cannot_start 但目标席在跑，等空档，不回收）%d：%s" % (len(false_zombies), ",".join(false_zombies[:5])))
    if stuck:
        warn.append("卡住 live %d：%s" % (len(stuck), "；".join("%s(%s,%smin)" % s for s in stuck[:3])))
    no_out = [rid for rid, r in cur.items() if r.get("state") == "ended_no_output" and not r.get("reaped_at")]
    if no_out:
        warn.append("完成但无产出（ended_no_output，completed 必须带交付证据）%d：%s" % (len(no_out), ",".join(no_out[:5])))
    if in_window:
        warn.append("窗口内待观察（cannot_start 但 SLA/late_start 观测窗未过，reap 依规则拒收，不是僵尸）%d：%s"
                    % (len(in_window), ",".join(in_window[:5])))

    tdy_completed = sum(1 for r in tdy if r.get("state") == "completed")
    line = ("%s｜runs=%d（全表 completed %d）今日=%d（completed %d / cannot_start %d）"
            "｜live=%d 僵尸=%d"
            % (now.strftime("%Y-%m-%dT%H:%M"), len(cur), states.get("completed", 0),
               len(tdy), tdy_completed, sum(why.values()),
               len([r for r in cur.values() if r.get("state") not in TERMINAL and not r.get("reaped_at")]), len(zombies)))
    if gap_min is not None:
        line += "｜节拍间隔=%dmin" % gap_min
    line += "｜%s" % deliver_note
    if why:
        line += "｜今日起不来原因 Top3=" + "、".join("%s×%d" % kv for kv in why.most_common(3))
    if warn:
        line += "｜⚠️ " + "；".join(warn)
    else:
        line += "｜✅ 无僵尸、无卡住"
    print(line)

    if a.append:
        OUTDIR.mkdir(parents=True, exist_ok=True)
        f = OUTDIR / ("%s.md" % today)
        new = not f.exists()
        # ★★ 2026-12-05 09:3x（第 67 笔续）：**同一分钟内重复跑 → 节拍间隔=0min → 下一轮读成"心跳跑飞"**。
        #   实测：我改完口径连跑两次，第二条记成 `节拍间隔=0min`；而 0min 与真漂移在读数上不可分。
        #   口径：**append 必须幂等到"每分钟一行"** —— 同分钟已有行就跳过（并明说跳过），
        #   否则"判据被自己的重跑污染"（同一件在证据里出现两种口径，读者无法判断哪个是真的）。
        _last_min = ""
        if not new:
            try:
                with f.open(encoding="utf-8") as fh:
                    for _ln in fh:
                        if _ln.startswith("- "):
                            _last_min = _ln[2:18]      # "- 2026-12-05T09:37｜…"
            except OSError:
                _last_min = ""
        if _last_min == line[:16]:
            print("  同一分钟已有留痕，跳过追加（避免 0min 假节拍）：%s" % line[:16])
        else:
            with f.open("a", encoding="utf-8") as fh:
                if new:
                    fh.write("# STEP0 run 层监控留痕 · %s\n\n"
                             "> 每轮一行：时间 / run 数 / 今日失败原因 / 僵尸与卡住。"
                             "S0-5 判据：有固定节拍且留痕。\n\n" % today)
                fh.write("- " + line + "\n")
            print("  已追加 → %s" % f.relative_to(BASE))

    return 1 if (zombies or stuck or beat_warn) else 0


if __name__ == "__main__":
    sys.exit(main())
