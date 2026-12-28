#!/usr/bin/env python3
"""判据件 · turn_dangling 判据拆两类（悬空≠卡死）

背景（2026-12-02 02:00 真实误报，VP 判定并修）：
  reports/monitor/latest.json 对会话 fe5eeb94 报了
    {"code":"turn_dangling","state":"proven","text":"…悬空 52.6 分钟未结束"}
  同一份快照里还有 last_llm_ok_min_ago = 4.5 —— LLM 4.5 分钟前才成功返回过，turn 一直在推进。
  该轮跑的是 27B 单槽队列，prompt 数万 tokens（实测 eval 41.67s / 1940 tok/s），
  一轮几十分钟是正常的。

根因：同文件里两条判据用两把尺子
  llm_stall    ：lm > 30 且 turns>0 且 not running 且 (悬空 or 末轮 error)  ← 双条件，正确
  turn_dangling：dangling_turn_min > 30                                    ← 单条件，把「慢」判成「死」
  同一份快照 → 两条判据给出相反结论（一条说卡死、一条说正常）。这是「一件事实多个答案」的又一例。

修法：拆两类，都不放过
  turn_dangling = 悬空 + (lm is None or lm > llm_stall_min)  ⇒ 真卡死
  turn_longrun  = 悬空 + LLM 仍在工作                        ⇒ 慢，不是死

三阶自证（R-20261211）：
  一阶「坏实现仍须红」：把判据打桩回修前单条件实现 ⇒ 同一份「慢但活着」的快照必须报 turn_dangling
       （证明本件真的能红，不是把断言一起关掉）。
  二阶「真故障仍须红」：悬空 + LLM 也停 ⇒ 必须报 turn_dangling。
  三阶「边界不漏」：lm 为 None（无成功记录）⇒ 报 turn_dangling，不得因缺字段静默放过；
       未超阈值（dangling 5 分钟）⇒ 两类都不报。

另附防腐断言：
  · 报警文本必须能区分「真卡死」与「长跑」，不得两类共用同一句（防以后合并回去）
  · turn_longrun 的新文本里必须含「LLM 仍在工作」与分钟数（人能看懂是慢不是死）

跑法：python3 tools/_test-health-probe-turnclasses.py    （rc 0 = 全绿）
"""
import importlib.util
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
PROBE = ROOT / "tools" / "health-probe.py"

OK = 0
BAD = 0


def ck(name, cond, detail=""):
    global OK, BAD
    if cond:
        OK += 1
        print(f"✅ {name}")
    else:
        BAD += 1
        print(f"❌ {name}   {detail}")


def load_probe():
    spec = importlib.util.spec_from_file_location("hp", PROBE)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


hp = load_probe()
SID = "turncls test"
TS = "2026-12-02T02:00:54+0800"

# 打桩：让本测试会话进编制白名单，且不判 wake 丢弃
hp._roster_whitelist = lambda: {SID}
hp.wakes_dropped = lambda: False

QW = {"ollama_ok": True, "llama8093_ok": True}
SDK = {"cursor_sdk_ok": True, "cursor_sdk_proxy_ok": True, "sdk_error_rate": None}


def mk(dangling_min, llm_min, turns=1, end_kind="completed", start_min=None):
    """造一份最小 session 快照；字段取全，避免 judge 里其它判据 KeyError 抢戏。"""
    return {
        "turns": turns,
        "turns_with_tool": 0,
        "patrol_turns": 0,
        "patrol_tool_turns": 0,
        "patrol_prod_turns": 0,
        "productive_turns": 0,
        "productive_kinds": {},
        "idle_ratio": None,
        "dangling_turn_min": dangling_min,
        "last_llm_ok_min_ago": llm_min,
        "last_turn_start_min_ago": dangling_min if start_min is None else start_min,
        "last_turn_end_kind": end_kind,
        "compact_1h": 0, "msg_total_1h": 0, "msg_distinct_1h": 0,
        "ctx_overflow_1h": 0, "llm_calls_1h": 0,
        "top_repeat_count": 0, "top_repeat_text": "",
        "io_ratio": None, "input_tokens": 0, "output_tokens": 0,
        "ctx_overflows": 0,
    }


def codes_of(sess):
    return [a.get("code") for a in hp.judge({SID: sess}, QW, SDK, {}, TS)]


print("=" * 70)
print("A. 二阶：真故障真报（真卡死）")
print("=" * 70)
c_dead = codes_of(mk(52.6, 45.0))          # 悬空 52.6 且 LLM 45 分钟没动
ck("A1 悬空 52.6 + LLM 45 分钟未动 ⇒ 报 turn_dangling（真卡死）",
   "turn_dangling" in c_dead, str(c_dead))
ck("A2 真卡死不误报为 turn_longrun",
   "turn_longrun" not in c_dead, str(c_dead))
_txt_dead = next((a["text"] for a in hp.judge({SID: mk(52.6, 45.0)}, QW, SDK, {}, TS)
                  if a.get("code") == "turn_dangling"), "")
ck("A3 真卡死的告警文本含「真卡死」且给出 LM 分钟数",
   "真卡死" in _txt_dead and "45" in _txt_dead, _txt_dead[:90])

print()
print("=" * 70)
print("B. 三阶：边界不漏（缺字段 / 未超阈值）")
print("=" * 70)
c_nolm = codes_of(mk(52.6, None))
ck("B1 悬空 52.6 但无成功 LLM 记录（lm=None）⇒ 仍报 turn_dangling，不得静默放过",
   "turn_dangling" in c_nolm, str(c_nolm))
c_short = codes_of(mk(5.0, 3.0))
ck("B2 悬空仅 5 分钟（未超 30 阈值）⇒ 两类都不报",
   "turn_dangling" not in c_short and "turn_longrun" not in c_short, str(c_short))

print()
print("=" * 70)
print("C. 本件真正的目标：慢 ≠ 死（2026-12-02 误报现场）")
print("=" * 70)
c_slow = codes_of(mk(52.6, 4.5))           # ← fe5eeb94 真实取值
ck("C1 【现场复现】悬空 52.6 + LLM 4.5 分钟前还在工作 ⇒ 不得报 turn_dangling",
   "turn_dangling" not in c_slow, str(c_slow))
ck("C2 【现场复现】同一快照改报 turn_longrun（慢，不是死）",
   "turn_longrun" in c_slow, str(c_slow))
_txt_slow = next((a["text"] for a in hp.judge({SID: mk(52.6, 4.5)}, QW, SDK, {}, TS)
                  if a.get("code") == "turn_longrun"), "")
ck("C3 长跑文本含「LLM 仍在工作」与「52.6」，人能看懂是慢不是死",
   "LLM 仍在工作" in _txt_slow and "52.6" in _txt_slow, _txt_slow[:110])
ck("C4 两类文本不得完全相同（防以后合并回一句话）",
   _txt_dead != _txt_slow, f"dead={_txt_dead[:40]!r} slow={_txt_slow[:40]!r}")

print()
print("=" * 70)
print("D. 一阶自证：打桩回修前单条件实现 ⇒ 同一份「慢但活着」必须红")
print("=" * 70)
# 修前实现：只比 dangling_min，完全不看 lm
_orig_judge = hp.judge


def judge_old(sess, qw, sdk, cnt, snap_ts=None):
    snap = snap_ts or "2026-12-02T02:00:54+0800"
    out = []
    for sid, s in sess.items():
        if s.get("dangling_turn_min", 0) > hp.TH["dangling_min"]:
            out.append(hp.mk_alert(
                f"会话 {sid} 有 turn 悬空 {s['dangling_turn_min']} 分钟未结束",
                "turn_dangling", snap))
    return out


hp.judge = judge_old
try:
    c_pre = codes_of(mk(52.6, 4.5))
finally:
    hp.judge = _orig_judge
ck("D1 【一阶】修前单条件实现下，同一份「慢但活着」快照确实报 turn_dangling（本件真能红）",
   "turn_dangling" in c_pre, str(c_pre))
c_post = codes_of(mk(52.6, 4.5))
ck("D2 【一阶对照】恢复修后实现，同一份快照不再报 turn_dangling（差异确实由本改动造成）",
   "turn_dangling" not in c_post, str(c_post))

print()
print("=" * 70)
print("E. 防腐：现有测试件 C9 不得被本改动打破")
print("=" * 70)
# 现有件 _test-health-probe-compact-0847.py 的 sc_dang 只设 dangling_turn_min、无 lm
c_legacy = codes_of(mk(30.9, None))
ck("E1 只设 dangling=30.9、无 lm（旧测试件的造法）⇒ 仍报 turn_dangling，旧断言不破",
   "turn_dangling" in c_legacy, str(c_legacy))

print()
print("=" * 70)
print(f"结果：通过 {OK} / 失败 {BAD}")
print("=" * 70)
sys.exit(0 if BAD == 0 else 1)
