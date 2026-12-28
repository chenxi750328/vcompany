#!/usr/bin/env python3
"""判据件 · TSK-DEL-0847（实现裁决 TSK-DEC-0779=A）

裁决口径：剔除压缩横幅前缀 + 改报压缩次数/context-overflow + 每条告警带快照时刻。

三阶自证（R-20261211 要求）：
  一阶「坏实现仍须红」：把 is_checkpoint_banner / is_compaction_summary 打桩回**修前行为**
      ⇒ 同一份日志必须报出「同一消息重复 12 次」⇒ 证明这台机器不是把判据一起关掉了。
  二阶「真故障仍须红」：横幅/摘要/闭合标签三类压缩件不报；真重复（同一条真人消息 ×7）与
      悬空 turn 仍然报。
  三阶「时刻缺失 ⇒ unproven 而非从报告消失」：HEALTH_PROBE_TS=missing ⇒ 每条告警 state=unproven、
      渲染显式标出、仍然出现在告警列表里且 ok 仍为 false；且时刻不进去重指纹。

另附两条防腐断言：
  · judge() 里每一条 bad.append(...) 必须走 mk_alert(...)（防以后有人塞裸字符串，绕过时刻要求）
  · 同 code|text 不同快照时刻 ⇒ alert_fingerprint 相同（防 6h 去重被每轮新时刻打散）

跑法：python3 tools/_test-health-probe-compact-0847.py   （rc 0 = 全绿）
"""
import ast
import importlib.util
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import time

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
NOW_MS = int(time.time() * 1000)
LO_MS = NOW_MS - 3600 * 1000

BANNER = ("This is an automatically generated checkpoint condensing an earlier span of the "
          "conversation to free up context. Treat the captured context as established background "
          "and build on it without restating it. Continue the task directly from the messages "
          "that follow, without acknowledging this checkpoint.")
SUMMARY_BODY = ("## Primary Request and Intent\n"
                + ("- 复述第 N 条历史要求，用于撑到 1000 字节以上，模拟真实压缩摘要体。\n" * 60))
TAG = "</compacted-summary>"
REAL_REPEAT = "【回执·无需动作】p0 插队探针"


def mklog(records):
    """records = [(type, text|None, ms)] → 真 zstd 会话文件（走 scan_session 实际读路径）"""
    d = tempfile.mkdtemp(prefix="hp0847-")
    raw = pathlib.Path(d) / "session.v4.jsonl"
    with raw.open("w", encoding="utf-8") as f:
        for ty, text, ms in records:
            if ty == "user/message":
                o = {"type": "user/message", "time": ms,
                     "data": {"content": [{"type": "text", "text": text}]}}
            else:
                o = {"type": ty, "time": ms, "data": {}}
            f.write(json.dumps(o, ensure_ascii=False) + "\n")
    z = pathlib.Path(d) / "session.v4.jsonl.zstd"
    subprocess.run(["zstd", "-q", "-f", str(raw), "-o", str(z)], check=True)
    return z


def compaction_records(n, t0):
    """一次压缩 = 横幅 + 摘要体 + 闭合标签（1:1:1，同一毫秒），实测形态"""
    recs = []
    for i in range(n):
        t = t0 + i * 1000
        recs.append(("user/message", BANNER, t))
        recs.append(("user/message", SUMMARY_BODY, t))
        recs.append(("user/message", TAG, t))
    return recs


print("=" * 70)
print("A. 单元：压缩件识别（不许把真人消息误判成压缩件）")
print("=" * 70)
for p in ("This is an automatically generated checkpoint",
          "This is an automatically generated checkpoint.",
          "自动生成的检查点", "这是自动生成的检查点"):
    ck(f"A1 横幅识别「{p[:28]}」", hp.is_checkpoint_banner(p + " …正文…"), repr(p))
ck("A2 闭合标签 </compacted-summary> 判为压缩件", hp.is_compaction_summary(TAG, 1, set()))
ck("A3 开标签 <compacted-summary> 判为压缩件", hp.is_compaction_summary("<compacted-summary>", 1, set()))
ck("A4 摘要体（首行 ## Primary Request and Intent）判为压缩件",
   hp.is_compaction_summary(SUMMARY_BODY, NOW_MS, set()))
ck("A5 与横幅同毫秒的记录判为压缩件（同批 1:1:1）",
   hp.is_compaction_summary("## 主要请求与意图\n" + "x" * 1200, 777, {777}))
ck("A6 真人短消息不误判", not hp.is_compaction_summary("？", NOW_MS, set()))
ck("A7 真人长消息（含 ## 标题但不是摘要首行）不误判",
   not hp.is_compaction_summary("## 我的问题\n" + "正文" * 900, NOW_MS, set()))
ck("A8 真重复样本本身不被当压缩件",
   not hp.is_checkpoint_banner(REAL_REPEAT) and not hp.is_compaction_summary(REAL_REPEAT, NOW_MS, set()))

print()
print("=" * 70)
print("B. 集成（真 zstd 文件 → scan_session）：12 次压缩 + 1 条真消息 ×2")
print("=" * 70)
recs = compaction_records(12, NOW_MS - 600 * 1000)
recs += [("user/message", REAL_REPEAT, NOW_MS - 120 * 1000)] * 2
zpath = mklog(recs)
sc = hp.scan_session(zpath, LO_MS)
print("   scan:", {k: sc.get(k) for k in ("compact_1h", "msg_total_1h", "msg_distinct_1h",
                                        "top_repeat_count", "top_repeat_text")})
ck("B1 压缩次数 = 12（三类压缩件合并计 1 次/次压缩）", sc.get("compact_1h") == 12, str(sc.get("compact_1h")))
ck("B2 压缩件不进消息分母：msg_total_1h = 2", sc.get("msg_total_1h") == 2, str(sc.get("msg_total_1h")))
ck("B3 重复判据只看真消息：top_repeat_count = 2", sc.get("top_repeat_count") == 2, str(sc.get("top_repeat_count")))
ck("B4 重复样本是真文本，不是 </compacted-summary>",
   sc.get("top_repeat_text", "").startswith("【回执·无需动作】"), repr(sc.get("top_repeat_text")))

print()
print("── 一阶自证：打桩回修前实现，同一份日志必须红 ──")
_orig_banner, _orig_sum = hp.is_checkpoint_banner, hp.is_compaction_summary
hp.is_checkpoint_banner = lambda x: False
hp.is_compaction_summary = lambda x, t, ts: False
sc_pre = hp.scan_session(zpath, LO_MS)
hp.is_checkpoint_banner, hp.is_compaction_summary = _orig_banner, _orig_sum
print("   修前桩 scan:", {k: sc_pre.get(k) for k in ("compact_1h", "msg_total_1h", "top_repeat_count")})
ck("B5 【一阶】修前实现下同一日志报「重复 12 次」（判据真能红，不是被关掉）",
   sc_pre.get("top_repeat_count") == 12, str(sc_pre.get("top_repeat_count")))
_pre_txt = sc_pre.get("top_repeat_text", "")
ck("B6 【一阶】修前实现下被当成重复的正是「压缩件」文本（复现缺陷现场）",
   hp.is_checkpoint_banner(_pre_txt) or _pre_txt.strip().startswith(("## Primary Request and Intent", "</compacted-summary>")),
   repr(_pre_txt)[:60])
ck("B6b 修复后被计入的消息只剩真人那条（压缩件一条没进分母）",
   sc.get("msg_distinct_1h") == 1 and sc.get("msg_total_1h") == 2,
   f"distinct={sc.get('msg_distinct_1h')} total={sc.get('msg_total_1h')}")

print()
print("=" * 70)
print("C. judge 层：噪声不报｜真故障仍报｜时刻缺失判 unproven")
print("=" * 70)
SID = "84 07 test"
_orig_wl = hp._roster_whitelist
hp._roster_whitelist = lambda: {SID}
QW = {"ollama_ok": True, "llama8093_ok": True}
SDK = {"cursor_sdk_ok": True, "cursor_sdk_proxy_ok": True, "sdk_error_rate": None}
TS = "2026-11-30T21:00:00+0800"

a_noise = hp.judge({SID: sc}, QW, SDK, {}, TS)
codes = [a.get("code") for a in a_noise]
ck("C1 横幅噪声不报重复（无 repeat_msg）", "repeat_msg" not in codes, str(codes))
ck("C2 压缩次数单独成项 ctx_compact 报出", "ctx_compact" in codes, str(codes))
txt = next((a["text"] for a in a_noise if a.get("code") == "ctx_compact"), "")
ck("C3 压缩告警印阈值", "阈值 3 次/1h" in txt, txt)
ck("C4 压缩告警印本次值", "自动压缩 12 次" in txt, txt)
ck("C5 压缩告警印分母（含分母数值 2 条）", "分母：" in txt and "2 条" in txt, txt)
ck("C6 proven 告警渲染带快照时刻",
   all(hp.render_alert(a).startswith("[快照 2026-11-30T21:00:00+0800]") for a in a_noise),
   hp.render_alert(a_noise[0]) if a_noise else "")

# 真故障①：同一条真人消息 ×7 ⇒ 必须红
recs_rep = [("user/message", REAL_REPEAT, NOW_MS - 60 * 1000)] * 7
sc_rep = hp.scan_session(mklog(recs_rep), LO_MS)
a_rep = hp.judge({SID: sc_rep}, QW, SDK, {}, TS)
codes_rep = [a.get("code") for a in a_rep]
ck("C7 【二阶】真重复（同一条真人消息 7 次）仍然红", "repeat_msg" in codes_rep, str(codes_rep))
ck("C8 真重复告警带快照时刻",
   all(hp.render_alert(a).startswith("[快照 ") for a in a_rep if a.get("code") == "repeat_msg"))

# 真故障②：悬空 turn ⇒ 必须红
sc_dang = dict(sc)
sc_dang["dangling_turn_min"] = 30.9
a_dang = hp.judge({SID: sc_dang}, QW, SDK, {}, TS)
codes_dang = [a.get("code") for a in a_dang]
ck("C9 【二阶】turn 悬空 30.9 分钟仍然红", "turn_dangling" in codes_dang, str(codes_dang))

# 三阶：时刻缺失
os.environ["HEALTH_PROBE_TS"] = "missing"
hp_snap = hp.snapshot_ts()
a_miss = hp.judge({SID: sc}, QW, SDK, {})
os.environ.pop("HEALTH_PROBE_TS", None)
ck("C10 【三阶】HEALTH_PROBE_TS=missing ⇒ snapshot_ts 为 None", hp_snap is None, repr(hp_snap))
ck("C11 【三阶】时刻缺失时告警不从报告消失（条数与 proven 时一致）",
   len(a_miss) == len(a_noise), f"{len(a_miss)} vs {len(a_noise)}")
ck("C12 【三阶】时刻缺失时 state 全为 unproven",
   bool(a_miss) and all(a.get("state") == "unproven" for a in a_miss),
   str([a.get("state") for a in a_miss]))
ck("C13 【三阶】时刻缺失时渲染显式标注，不静默、不当绿",
   all(hp.render_alert(a).startswith("[时刻缺失·unproven]") for a in a_miss),
   hp.render_alert(a_miss[0]) if a_miss else "")
ck("C14 时刻缺失仍判不健康（调用方 ok 由 alerts 非空决定，不被当成绿）", len(a_miss) > 0, str(len(a_miss)))

# 指纹：时刻不进指纹
fp_a = hp.alert_fingerprint(a_noise)
fp_b = hp.alert_fingerprint(a_miss)
ck("C15 同 code|text、不同快照时刻 ⇒ 去重指纹相同（6h 去重不被时刻打散）", fp_a == fp_b, f"{fp_a} vs {fp_b}")
fp_c = hp.alert_fingerprint(hp.judge({SID: sc}, QW, SDK, {}, "2027-01-01T00:00:00+0800"))
ck("C16 换一个完全不同的快照时刻，指纹仍相同", fp_a == fp_c, f"{fp_a} vs {fp_c}")
fp_d = hp.alert_fingerprint(hp.judge({SID: sc_dang}, QW, SDK, {}, TS))
ck("C17 内容变了（多一条悬空）⇒ 指纹变了", fp_d != fp_a, f"{fp_d} vs {fp_a}")
hp._roster_whitelist = _orig_wl

print()
print("=" * 70)
print("D. 接线防腐：judge 里每条告警必须走 mk_alert；main 必须落 snapshot_ts/unproven_count")
print("=" * 70)
src = PROBE.read_text(encoding="utf-8")
tree = ast.parse(src)
judge_fn = next((n for n in ast.walk(tree)
                 if isinstance(n, ast.FunctionDef) and n.name == "judge"), None)
ck("D1 找到 judge()", judge_fn is not None)
raw_appends = []
mk_appends = 0
if judge_fn:
    for n in ast.walk(judge_fn):
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "append" \
                and isinstance(n.func.value, ast.Name) and n.func.value.id == "bad":
            v = n.args[0] if n.args else None
            if isinstance(v, ast.Call) and isinstance(v.func, ast.Name) and v.func.id == "mk_alert":
                mk_appends += 1
            else:
                raw_appends.append(getattr(n, "lineno", 0))
ck("D2 judge 内无裸字符串告警（全部走 mk_alert）", not raw_appends, f"裸 append 行号={raw_appends}")
ck("D3 mk_alert 告警站点数 ≥ 15（覆盖全部判据）", mk_appends >= 15, str(mk_appends))
ck("D4 main 落 rec 的 snapshot_ts 字段", '"snapshot_ts":' in src)
ck("D5 main 落 rec 的 unproven_count 字段", '"unproven_count":' in src)
ck("D6 main 落 rec 的 alerts_v2（结构化，带 state）", '"alerts_v2":' in src)
_key_body = src.split("def alert_key")[1].split("\ndef ")[0] if "def alert_key" in src else ""
ck("D7 alert_key 只取 code|text，不取 ts", "code" in _key_body and "text" in _key_body
   and "'ts'" not in _key_body and '"ts"' not in _key_body, _key_body.strip()[:80])

print()
print("=" * 70)
print(f"结果：✅ {OK}  ❌ {BAD}")
print("=" * 70)
sys.exit(0 if BAD == 0 else 1)
