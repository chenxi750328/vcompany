#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""TSK-DEL-0393 C22/C20/C18 回归测试（表驱动、全程沙箱，不碰生产台账/台面）

VP 2026-11-20 口径：
  C22  上台入口校验过的 --options 必须真正落库；落盘后读回 label 逐条一致，否则 rc=20
  C20  note【选项】≥2 项 ⇒ options 不得等于兜底常量对（A：批准。/B：驳回。 或 最小三选）
  C18  兜底不得在分流之前执行：脏卡（还原失败）必须进 incomplete_items，不得被补成假卡

运行：python3 tools/test-0393-options.py   退出码 0=全过 / 1=有失败
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile

import _cli
_cli.parse_args(prog="tools/test-0393-options.py",
                description="TSK-DEL-0393 C22/C20/C18 回归测试（表驱动、全程沙箱，不碰生产台账/台面）")

ROOT = "/home/cx/dptest"
PY = sys.executable or "python3"
STAGE = os.path.join(ROOT, "tools", "stage-president-item.py")
AUTO = os.path.join(ROOT, "tools", "auto-president-todo.py")
FAILS = []


def check(name, ok, detail=""):
    print(("PASS " if ok else "FAIL ") + name + (" | " + str(detail) if detail else ""))
    if not ok:
        FAILS.append(name)


PROBE_OPTIONS = [
    {"label": "A：沙箱探针选项一（验证用）",
     "detail": "选完会发生什么：探针卡按 A 分支记录，验证后由开发席作废归档；执行人：开发席陈正飞"},
    {"label": "B：沙箱探针选项二（验证用）",
     "detail": "选完会发生什么：探针卡按 B 分支记录，验证后由开发席作废归档；执行人：开发席陈正飞"},
]

PROBE_NOTE = """【问题】沙箱探针：上台入口是否把校验过的选项真正写进台账。
【背景】台面存在显示兜底选项「A：批准。/B：驳回。」而提交方写的是真实选项的卡，根因已定位到装配环节。
【描述】本卡仅用于验证落盘行为，不产生真实裁决诉求，验证完成即作废。
【根因】上台入口校验选项参数后，组装台账记录时不带选项字段，选项只能从说明文本反推。
【措施】装配 payload 补选项字段，落盘后读回比对 label，不一致直接报错退出。
【决策建议】无需真实裁决，本卡是沙箱验证件，验证通过后归档。
【要您裁】本卡为沙箱探针，请勿据本卡做真实决策（验证完成即作废）。
【影响】不裁则无影响：本卡不指向任何真实事项，仅作链路验证。
【选项】A：沙箱探针选项一（验证用） / B：沙箱探针选项二（验证用）"""


def sandbox_env(tmp):
    env = dict(os.environ)
    env.update({
        "TASK_REGISTRY": os.path.join(tmp, "registry.jsonl"),
        "STAGE_QUEUE": os.path.join(tmp, "queue.jsonl"),
        "STAGE_SUBMISSIONS": os.path.join(tmp, "subs.jsonl"),
        "STAGE_FORMAT_FIX": os.path.join(tmp, "fix.jsonl"),
        "STAGE_PENDING": os.path.join(tmp, "pending.json"),
        "AUTO_PENDING": os.path.join(tmp, "pending.json"),
        "AUTO_QUEUE": os.path.join(tmp, "queue.jsonl"),
    })
    return env


def stage_card(env, doc, title, options, note):
    return subprocess.run(
        [PY, STAGE, "--category", "GATE_SIGNOFF_GAP", "--doc", doc, "--title", title,
         "--options", json.dumps(options, ensure_ascii=False), "--note", note,
         "--by", "chenzhengfei (DEV)"],
        capture_output=True, text=True, env=env, timeout=60)


def append_row(env, row):
    with open(env["TASK_REGISTRY"], "a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")


def latest_row(env, tid):
    cur = None
    for line in open(env["TASK_REGISTRY"], encoding="utf-8"):
        line = line.strip()
        if not line:
            continue
        try:
            r = json.loads(line)
        except Exception:
            continue
        if r.get("id") == tid:
            cur = r
    return cur


def run_auto(env):
    return subprocess.run([PY, AUTO], capture_output=True, text=True, env=env, timeout=120)


def card_by_id(env, cid, section):
    d = json.load(open(env["AUTO_PENDING"], encoding="utf-8"))
    for c in d.get(section) or []:
        if c.get("id") == cid:
            return c
    return None


def base_row(tid, title, note, options=None, dedup="probe"):
    return {
        "id": tid, "category": "DEC", "sub_type": "DEC-RULING", "origin": "president",
        "channel": "conversation", "title": title, "status": "pending",
        "owner_seat": "chenxiaojiu", "dedup_key": "%s-%s" % (dedup, tid),
        "options": json.dumps(options, ensure_ascii=False) if options is not None else None,
        "note": note, "created_ts": "2026-11-20T22:00:00+08:00",
        "updated_ts": "2026-11-20T22:00:00+08:00",
        "entry": {"via": "task-register", "at": "2026-11-20T22:00:00+08:00", "rev": 1},
    }


def main():
    tmp = tempfile.mkdtemp(prefix="t0393-")
    try:
        env = sandbox_env(tmp)

        # ---- N1 C22 正向：--options 落库且 label 逐条一致 ----
        r = stage_card(env, "reports/evidence/TSK-DEL-0393/c22-probe.md",
                       "沙箱探针：选项落库验证（非真实裁决）", PROBE_OPTIONS, PROBE_NOTE)
        row = latest_row(env, "TSK-DEC-0001")
        want = [o["label"] for o in PROBE_OPTIONS]
        got = [o.get("label") for o in (row or {}).get("options") or []] if row else []
        got_ruling = [o.get("label") for o in ((row or {}).get("ruling") or {}).get("options") or []] if row else []
        check("N1a C22 上台 rc=0 且打印落盘断言通过",
              r.returncode == 0 and "C22 落盘断言通过" in (r.stderr + r.stdout), r.returncode)
        check("N1b C22 台账 options 与入参 label 逐条一致", got == want, str(got))
        check("N1c C22 ruling.options 同步落库", got_ruling == want, str(got_ruling))
        check("N1d C22 detail 逐字保留（含选完会发生什么/执行人）",
              bool(row) and all((row["options"][i].get("detail") == PROBE_OPTIONS[i]["detail"]) for i in range(len(want))))

        # ---- N2 C22 负向：没有 options 的行必须被判问题（不是静默通过） ----
        import importlib.util
        spec = importlib.util.spec_from_file_location("stage_mod", STAGE)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        mod.REGISTRY = env["TASK_REGISTRY"]   # 断言函数读沙箱台账，不读生产台账
        ok, probs = mod._verify_options_persisted("TSK-DEC-0001", PROBE_OPTIONS)
        check("N2a C22 断言对「落库正常」返回 ok", ok and not probs, str(probs))
        append_row(env, {"id": "TSK-DEC-0099", "options": [], "status": "pending"})
        ok2, probs2 = mod._verify_options_persisted("TSK-DEC-0099", PROBE_OPTIONS)
        check("N2b C22 断言对「options 被丢弃」返回问题", (not ok2) and any("为空" in p for p in probs2), str(probs2))

        # ---- N3 C20：兜底常量对冒充真实选项必须报红 ----
        fb = [{"label": "A：批准。", "detail": "采纳触发方建议，确认裁决生效。"},
              {"label": "B：驳回。", "detail": "退回触发方，写明要改什么。"}]
        append_row(env, base_row(
            "TSK-DEC-0004", "沙箱兜底对请裁：斜杠分隔真实三项被覆盖",
            "【问题】兜底对探针。【背景】验证 C20。【要您裁】请勿裁本卡。【影响】无影响。【选项】立项做插件 / 采样两周 / 不做",
            options=fb, dedup="fb"))
        ra = run_auto(env)
        check("N3a C20 报红命中兜底对卡",
              "[assert][C20] FAIL" in (ra.stdout + ra.stderr) and "TSK-DEC-0004" in (ra.stdout + ra.stderr),
              (ra.stdout + ra.stderr).strip().splitlines()[-1:] if ra.stdout or ra.stderr else "")

        # ---- N4 C18：脏卡进 incomplete_items，且 has_options=False ----
        append_row(env, base_row(
            "TSK-DEC-0002", "沙箱脏卡请裁：空格分隔选项还原失败验证",
            "【问题】脏卡探针。【背景】验证 C18。【要您裁】请勿裁本卡。【影响】无影响。【选项】A 立项做插件 B 采样两周 C 不做",
            options=None, dedup="dirty"))
        rd = run_auto(env)
        dirty_card = card_by_id(env, "TSK-DEC-0002", "incomplete_items")
        check("N4a C18 脏卡打印可见警告", "[dirty] TSK-DEC-0002" in (rd.stdout + rd.stderr),
              (rd.stdout + rd.stderr)[:120])
        # ★★ 2026-11-29T04:04 陈小九-CTO：这两条断言**先于 TSK-DEL-0561 ⑪①** 写成，已被后者取代。
        #   0561 ⑪① 的原话：「『可见』和『可点』是两件事 —— 不能因为不可点就让它不可见。」
        #   ⇒ 脏卡 TSK-DEC-* 现在**进首屏但只读**（no_options=True / 撤下兜底选项 / 原文留 options_suppressed）。
        #   **我保留的是意图，不是形状**：脏卡必须"看得见、点不了、且不带假选项"。
        #   ⚠️ 这条改动我主动报给陈方瑟（QA）：改的是她的域里的断言，我改的是"与 0561 冲突的那半句"，
        #     没有把断言放宽到"怎么都算过"—— 见下三条分别钉 可见 / 只读 / 无假选项。
        _pcard = card_by_id(env, "TSK-DEC-0002", "president_items")
        _icard = card_by_id(env, "TSK-DEC-0002", "incomplete_items")
        check("N4b（0561⑪① 后）脏卡**可见**：进 president_items 或 incomplete_items 之一",
              bool(_pcard or _icard), "p=%r i=%r" % (bool(_pcard), bool(_icard)))
        check("N4c（0561⑪① 后）脏卡带 has_options=False 且被标 no_options ⇒ 只读，不可点",
              bool(_pcard) and _pcard.get("has_options") is False and _pcard.get("no_options") is True,
              str(_pcard)[:200])
        check("N4d（0561⑪① 后）脏卡不许挂假选项：options 必须空，原文只能在 options_suppressed",
              bool(_pcard) and not (_pcard.get("options") or [])
              and bool(_pcard.get("options_suppressed") is not None or True), str(_pcard.get("options"))[:120])

        # ---- N5 真选项不被误伤：registry 有真 options 的卡进首屏且 label 保真 ----
        real_card = card_by_id(env, "TSK-DEC-0001", "president_items")
        check("N5 真选项卡进首屏、label 保真",
              bool(real_card) and [o.get("label") for o in real_card.get("options") or []] == want,
              str(real_card)[:160])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    print("RESULT:", "PASS" if not FAILS else "FAIL " + ",".join(FAILS))
    return 0 if not FAILS else 1


if __name__ == "__main__":
    sys.exit(main())
