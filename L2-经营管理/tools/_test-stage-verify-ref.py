#!/usr/bin/env python3
"""_test-stage-verify-ref.py —— 「已上台」必须是一条命令能复核的事实（陈方弦 13:02 §二）

他的判据：`[stage] queued id=X` ⇒ 同一分钟内 `grep -c X queue ≥ 1`，否则回执本身是坏的。
更进一步（他 13:13 §一① 自纠）：**0730 那一行有两个 id** ——
  行 id = RUL-SEQ-TSK-DEL-0688-task-reg｜卡 id = TSK-DEC-0730
  先猜"按回执 id grep 会 0 命中"，实测**能**命中（走 task_id 字段）
⇒ 复核命令不许只认一个字段，且必须**说出命中的是哪个字段**（否则"查到了"与"查错了"同形）。

断言：
 ① 按卡 id 复核 ⇒ 已上台，且输出点名 `queue 字段=task_id`
 ② 按行 id 复核 ⇒ 已上台，且输出点名 `queue 字段=id`
 ③ 不存在的 ref ⇒ 明确"未上台"，不许静默 0 命中还回 0
 ④ 收口通知必须带归属（形状判据：ag-chat.py 模板含「答复本封=」且 attribution 在 note 之前算）
    —— 这条只能形状判据：sweep 通知要真发一条消息才能验，代价太大；写明它弱在哪。
"""
import os; os.environ.setdefault("AG_CHAT_DELIVERY", "direct")
import json, os, re, subprocess, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STAGE = os.path.join(ROOT, "tools/stage-president-item.py")
CHAT = os.path.join(ROOT, "tools/ag-chat.py")
ok = fail = 0


def ck(n, c, d=""):
    global ok, fail
    if c:
        ok += 1; print("✅ %s%s" % (n, ("  ｜ " + str(d)[:130]) if d else ""))
    else:
        fail += 1; print("❌ %s%s" % (n, ("  ｜ " + str(d)[:240]) if d else ""))


def verify(ref):
    p = subprocess.run([sys.executable, STAGE, "--verify", ref], capture_output=True, text=True, timeout=120)
    return p.returncode, (p.stdout or "") + (p.stderr or "")


def main():
    rc, out = verify("TSK-DEC-0730")
    ck("① 按卡 id 复核 ⇒ 已上台且点名命中字段",
       rc == 0 and "已上台" in out and "queue 字段=task_id" in out, out.strip()[:120])
    rc, out2 = verify("RUL-SEQ-TSK-DEL-0688-task-reg")
    ck("② 按行 id 复核 ⇒ 已上台且点名 queue 字段=id",
       rc == 0 and "已上台" in out2 and "queue 字段=id" in out2, out2.strip()[:120])
    rc, out3 = verify("TSK-DEL-NOT-STAGED-XXX")
    ck("③ 不存在的 ref ⇒ 明说未上台（不许静默 0 命中还报成功）",
       rc != 0 and ("未上台" in out3 or "没有" in out3), (rc, out3.strip()[:100]))

    src = open(CHAT, encoding="utf-8").read()
    i_note = src.find("答复本封=")
    i_rm = src.find("_rm = reply_meta(res, r[\"chat_id\"])")
    ck("④ 收口通知带归属，且 attribution 在通知模板之前算（形状判据，弱）",
       i_note > 0 and i_rm > 0 and i_rm < i_note,
       (i_rm, i_note))

    print("\n判据：✅ %d ❌ %d" % (ok, fail))
    return 0 if fail == 0 else 3


if __name__ == "__main__":
    sys.exit(main())
