#!/usr/bin/env python3
"""TSK-DEL-0683 判据 B：`task-update.py --note` 是整行覆盖，且告警只报「N 个卡号消失」。

缺陷（VP 2026-11-28 实测）：3177 字被 772 字覆盖，**丢 2405 字**，告警只说「1 个卡号消失」。

三阶自证：
  一阶 坏实现必红：修前那版会**静默接受**这次覆盖（rc=0，丢了字），且输出里没有 lost_chars。
  二阶 好实现必绿：默认拒写（rc=1 / E_NOTE_LOSS / lost_chars=实测差值 / 台账未变）；
       --force-overwrite-note 才写（change_history 带 lost_chars + mode）；--note-append 追加不丢字。
  三阶 变异必红：把拒写块删掉 ⇒ ② 必须翻红（判的是行为，不是文案）。
"""
import json
import os
import subprocess
import sys
import tempfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TU = os.path.join(BASE, "tools", "task-update.py")
OK = FAIL = 0

OLD_NOTE = "【背景】" + "A" * 300 + " 关联 TSK-DEL-0674 / TSK-DEL-0478。" + "B" * 2800
NEW_NOTE = "【进展】只补一句" + "C" * 760
EXPECT_LOSS = len(OLD_NOTE) - len(NEW_NOTE)


def ck(name, cond, detail=""):
    global OK, FAIL
    if cond:
        OK += 1
        print("  ✅ %s" % name)
    else:
        FAIL += 1
        print("  ❌ %s  %s" % (name, str(detail)[:300]))


def seed(path, note=OLD_NOTE, status="in_progress"):
    open(path, "w", encoding="utf-8").write(json.dumps(
        {"id": "TSK-DEL-9902", "category": "DEL", "status": status,
         "owner_seat": "chenzhengfei", "note": note,
         "subject": "夹具", "title": "夹具"}, ensure_ascii=False) + "\n")


def last_row(path):
    return [json.loads(l) for l in open(path, encoding="utf-8") if l.strip()][-1]


def run(path, *args, tool=TU):
    env = dict(os.environ, TASK_REGISTRY=path)
    return subprocess.run([sys.executable, tool, "--id", "TSK-DEL-9902"] + list(args),
                          capture_output=True, text=True, env=env, timeout=300)


def main():
    tmp = tempfile.mkdtemp(prefix="note683-")
    reg = os.path.join(tmp, "reg.jsonl")

    print("[① 一阶：修前那版会静默接受「丢 %d 字」的覆盖]" % EXPECT_LOSS)
    old_sha = subprocess.run(["git", "-C", BASE, "log", "--format=%H", "-1", "--before",
                              "2026-11-28T18:30:00", "--", "tools/task-update.py"],
                             capture_output=True, text=True).stdout.strip()
    old_src = subprocess.run(["git", "-C", BASE, "show", "%s:tools/task-update.py" % old_sha],
                             capture_output=True, text=True).stdout
    ck("①-1 修前源码取到（sha %s，不是 HEAD）" % old_sha[:8], bool(old_src.strip()), "")
    ck("①-2 修前源码里没有 lost_chars / E_NOTE_LOSS / force-overwrite-note",
       all(k not in old_src for k in ("lost_chars", "E_NOTE_LOSS", "force-overwrite-note")), "")
    oldp = os.path.join(BASE, "tools", "_old-tu-0683.py")
    open(oldp, "w", encoding="utf-8").write(old_src)
    seed(reg)
    r = run(reg, "--note", NEW_NOTE, tool=oldp)
    _after = last_row(reg)["note"]
    ck("①-3 修前：rc=0（覆盖被接受）且台账 note 真的从 %d 字变成 %d 字"
       % (len(OLD_NOTE), len(NEW_NOTE)), r.returncode == 0 and len(_after) == len(NEW_NOTE),
       (r.returncode, len(_after)))
    ck("①-4 修前：丢掉 %d 字这件事在输出里**一个字都没有**（只可能提卡号）"
       % EXPECT_LOSS,
       str(EXPECT_LOSS) not in (r.stdout + r.stderr), (r.stdout + r.stderr)[-200:])
    try:
        os.unlink(oldp)
    except OSError:
        pass

    print("\n[② 二阶：默认必须**拒写**，并把丢多少字报出来]")
    seed(reg)
    r = run(reg, "--note", NEW_NOTE)
    try:
        j = json.loads((r.stdout or "").strip().splitlines()[-1])
    except Exception:
        j = {}
    ck("②-1 rc≠0（拒写）", r.returncode != 0, r.returncode)
    ck("②-2 code=E_NOTE_LOSS", j.get("code") == "E_NOTE_LOSS", j.get("code"))
    ck("②-3 lost_chars=%d（净缩短字数，读者能自己复算）" % EXPECT_LOSS,
       j.get("lost_chars") == EXPECT_LOSS, (j.get("lost_chars"), EXPECT_LOSS))
    ck("②-4 old_len / new_len 两数齐（AC5 要求）",
       j.get("old_len") == len(OLD_NOTE) and j.get("new_len") == len(NEW_NOTE),
       (j.get("old_len"), j.get("new_len")))
    ck("②-5 台账**一个字都没变**（拒写必须真的不写）", last_row(reg)["note"] == OLD_NOTE,
       len(last_row(reg)["note"]))

    print("\n[③ 放行方式一：--force-overwrite-note ⇒ 写，但要留痕]")
    seed(reg)
    r = run(reg, "--note", NEW_NOTE, "--force-overwrite-note")
    row = last_row(reg)
    _ch = [c for c in (row.get("change_history") or []) if c.get("action") == "note_overwritten"]
    ck("③-1 rc=0 且 note 已变成新内容", r.returncode == 0 and row["note"] == NEW_NOTE, r.returncode)
    ck("③-2 change_history 里记了 lost_chars=%d 与 mode=force_overwrite" % EXPECT_LOSS,
       bool(_ch) and _ch[-1].get("lost_chars") == EXPECT_LOSS and _ch[-1].get("mode") == "force_overwrite",
       _ch[-1] if _ch else None)

    print("\n[④ 放行方式二：--note-append ⇒ 旧内容原样保留，不丢字，零告警]")
    seed(reg)
    r = run(reg, "--note", "补一句进展", "--note-append")
    row = last_row(reg)
    ck("④-1 rc=0 且旧内容仍在（%d 字的 A 段还在）" % 300, r.returncode == 0 and ("A" * 300) in row["note"],
       r.returncode)
    ck("④-2 新内容也进了（追加在后面）", row["note"].rstrip().endswith("补一句进展"), row["note"][-40:])
    ck("④-3 追加模式不该报「卡号消失」（内容只增不减）",
       "卡号" not in (r.stderr + r.stdout), (r.stderr + r.stdout)[-200:])

    print("\n[⑤ 三阶变异：删掉拒写块 ⇒ ② 必须翻红]")
    src = open(TU, encoding="utf-8").read()
    mut = src.replace('''            if _lost_chars > 0 and not args.note_append and not args.force_overwrite_note:''',
                      '''            if False:  # 变异：拒写块被删''', 1)
    ck("⑤-1 变异确实改到拒写块", mut != src, "")
    mp = os.path.join(BASE, "tools", "_mut-tu-0683.py")
    open(mp, "w", encoding="utf-8").write(mut)
    seed(reg)
    rm = run(reg, "--note", NEW_NOTE, tool=mp)
    ck("⑤-2 变异后同一个调用变成 rc=0 且覆盖成功（= ② 判的是行为）",
       rm.returncode == 0 and last_row(reg)["note"] == NEW_NOTE, rm.returncode)
    try:
        os.unlink(mp)
    except OSError:
        pass

    print("\nTSK-DEL-0683（note 覆盖）判据：✅%d ❌%d" % (OK, FAIL))
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
