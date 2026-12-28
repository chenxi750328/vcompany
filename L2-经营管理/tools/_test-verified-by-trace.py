#!/usr/bin/env python3
"""判据：写入核验人必须有语义留痕 action=verified_by（TSK-DEL-0685 AC⑧）。

现场（VP 1162）：`verified_by_ag` 是**一个没有写入留痕的字段** —— 而它正好是 RR-05 唯一的依据。
0672 的 change_history 只有 note/note_overwritten，「谁核的」与「谁写了自己的名字」在台账上同形。

三阶：① 写 ⇒ 红？No —— ① 写后有 verified_by 行且 note_sha8 可复算（绿）
      ② 负控：把留痕调用摘掉（变异）⇒ ① 必红
      ③ 撤销路径仍走 unverify（两者不许互相冒充）
"""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TU = os.path.join(BASE, "tools", "task-update.py")
OK = FAIL = 0
PLANNED = 21  # ①b-1..①b-7 七条是把『两个 pin 各钉各的对象』变成可红断言时加的


def ck(name, cond, detail=""):
    global OK, FAIL
    if cond:
        OK += 1
        print("  ✅ %s" % name)
    else:
        FAIL += 1
        print("  ❌ %s %s" % (name, str(detail)[:260]))


def fixture(reg_path):
    row = {"id": "TSK-Y", "title": "t", "status": "in_progress", "owner_seat": "chenzhengqi",
           "dispatcher_ag": "chenxiaojiu", "note": "证据：reports/x.md abcdef12", "acceptance_criteria": "a"}
    open(reg_path, "w", encoding="utf-8").write(json.dumps(row, ensure_ascii=False) + "\n")
    return row


def run_tu(reg, args, tool=TU):
    return subprocess.run([sys.executable, tool] + args, capture_output=True, text=True,
                          env=dict(os.environ, TASK_REGISTRY=reg), timeout=180, cwd=BASE)


def _imp_tu():
    """按路径导入 task-update.py（文件名带连字符，不能直接 import）。"""
    import importlib.util
    sp = importlib.util.spec_from_file_location("_tu_for_judge", TU)
    m = importlib.util.module_from_spec(sp)
    sp.loader.exec_module(m)
    return m


def last_row(reg):
    return [json.loads(l) for l in open(reg, encoding="utf-8") if l.strip()][-1]


def main():
    tmp = tempfile.mkdtemp(prefix="vbt-")
    reg = os.path.join(tmp, "r.jsonl")
    try:
        print("[① 写入核验人 ⇒ 必须有 action=verified_by 且 note_sha8 可复算]")
        fixture(reg)
        r = run_tu(reg, ["--id", "TSK-Y", "--verified-by", "chenfangjin", "--reason", "第二席核验"])
        row = last_row(reg)
        acts = [h.get("action") for h in (row.get("change_history") or [])]
        ck("①-1 rc=0", r.returncode == 0, (r.stdout or "")[-160:])
        ck("①-2 change_history 出现 verified_by（与 field_set 并存，不互相冒充）",
           "verified_by" in acts, acts)
        _vb = next((h for h in row.get("change_history") or [] if h.get("action") == "verified_by"), {})
        ck("①-3 该行带 to / by_session / note_sha8", bool(_vb.get("to")) and bool(_vb.get("by_session"))
           and bool(_vb.get("note_sha8")), _vb)
        ck("①-4 note_sha8 与当时 note 内容一致（可复算，不是随手写的 8 位）",
           _vb.get("note_sha8") == hashlib.sha256(str(row.get("note") or "").encode("utf-8")).hexdigest()[:8],
           (_vb.get("note_sha8"),))

        # ★★★ 2026-11-29T12:4x（陈正齐核验 0577，我按他给的命令去复算 pin 时撞出的真缺陷）：
        #   旧 entry 的 note 写着「note_sha8 钉住当时的**核验依据**」——**钉错了对象**。
        #   实测 0577：note_sha8=469eceaf 复算命中的是 row.note（2421 字执行者完工说明），
        #   而核验依据走 --note-append 落 change_history[note].reason（上游截 120 字）。
        #   后果两条都坏：改核验依据 pin 不动（改证据发现不了）／改完工说明 pin 变了（看起来像核验依据被改，归因错人）。
        print("\n[①b 两个 pin 各钉各的对象（本条 reason vs row.note），且能各自独立红]")
        _rs = str(row.get("note") or "")
        ck("①b-1 reason_sha8 复算命中本条 reason（这才是核验依据）",
           _vb.get("reason_sha8") == hashlib.sha256(str(_vb.get("reason") or "").encode("utf-8")).hexdigest()[:8],
           (_vb.get("reason_sha8"), str(_vb.get("reason"))[:40]))
        ck("①b-2 note_sha8 与 reason_sha8 不是同一个对象的哈希（旧版把两者混成一个）",
           _vb.get("note_sha8") != _vb.get("reason_sha8"), (_vb.get("note_sha8"), _vb.get("reason_sha8")))
        ck("①b-3 reason_len 落盘（上游截 120 字，被截必须看得见）",
           _vb.get("reason_len") == len(str(_vb.get("reason") or "")), (_vb.get("reason_len"),))
        ck("①b-4 entry 的说明文字不再自称『note_sha8 钉核验依据』（说错了比不说更贵）",
           "核验依据" in str(_vb.get("note") or "") and "note_sha8 钉 row.note" in str(_vb.get("note") or ""),
           str(_vb.get("note") or "")[:120])
        # ①b-5 独立性：只改 reason ⇒ reason_sha8 变、note_sha8 不变
        _cur = {"verified_by_ag": None, "note": _rs, "updated_ts": "T"}
        _a = dict(_cur, verified_by_ag="x")
        _b = dict(_cur, verified_by_ag="y")
        _sp = _imp_tu()
        _sp.append_verify(_cur, _a, "核验依据 A")
        _sp.append_verify(_cur, _b, "核验依据 B")
        _ea = [h for h in _a["change_history"] if h["action"] == "verified_by"][-1]
        _eb = [h for h in _b["change_history"] if h["action"] == "verified_by"][-1]
        ck("①b-5 只改核验依据 ⇒ reason_sha8 跟着变、note_sha8 不动（证明是两把尺子）",
           _ea["reason_sha8"] != _eb["reason_sha8"] and _ea["note_sha8"] == _eb["note_sha8"],
           (_ea["reason_sha8"], _eb["reason_sha8"]))
        # ①b-6 反向：只改 row.note ⇒ note_sha8 变、reason_sha8 不动
        _cur2 = {"verified_by_ag": None, "note": _rs + "（改）", "updated_ts": "T"}
        _c = dict(_cur2, verified_by_ag="x")
        _sp.append_verify(_cur2, _c, "核验依据 A")
        _ec = [h for h in _c["change_history"] if h["action"] == "verified_by"][-1]
        # ★ 第一版这条写错了对照物：_ec 的核验依据是 A，却拿去和 _eb（依据 B）比 ⇒ 必然不等。
        #   判据自己红一次才知道"对照组选错"和"被测物错"同形 —— 所以对照物必须是**同 reason 的那个**。
        ck("①b-6 只改完工说明 ⇒ note_sha8 变、reason_sha8 不动（改证据与改说明归因到不同格）",
           _ec["note_sha8"] != _ea["note_sha8"] and _ec["reason_sha8"] == _ea["reason_sha8"],
           (_ec["note_sha8"], _ea["note_sha8"], _ec["reason_sha8"], _ea["reason_sha8"]))
        # ①b-7 变异：把 reason_sha8 改成钉 row.note ⇒ ①b-1 必红（旧缺陷复现）
        _src = open(TU, encoding="utf-8").read()
        _anc = '"reason_sha8": hashlib.sha256(_reason_txt.encode("utf-8")).hexdigest()[:8],'
        _ok_anc = _anc in _src
        _mp2 = os.path.join(BASE, "tools", "_mut-tu-reasonpin.py")
        try:
            open(_mp2, "w", encoding="utf-8").write(
                _src.replace(_anc, '"reason_sha8": hashlib.sha256(_note.encode("utf-8")).hexdigest()[:8],', 1))
            import importlib.util as _iu
            _sp2 = _iu.spec_from_file_location("_tu_mut", _mp2)
            _md = _iu.module_from_spec(_sp2)
            _sp2.loader.exec_module(_md)
            _cm = {"verified_by_ag": None, "note": _rs, "updated_ts": "T"}
            _dm = dict(_cm, verified_by_ag="x")
            _md.append_verify(_cm, _dm, "完全不同的核验依据 ZZZ")
            _em = [h for h in _dm["change_history"] if h["action"] == "verified_by"][-1]
            ck("①b-7 变异（reason_sha8 改钉 row.note）⇒ ①b-1 必红 —— 旧缺陷可被机械复现",
               _ok_anc and _em["reason_sha8"] != hashlib.sha256("完全不同的核验依据 ZZZ".encode()).hexdigest()[:8],
               (_em["reason_sha8"],))
        finally:
            try:
                os.unlink(_mp2)
            except OSError:
                pass

        print("\n[①c 复核第二遍必须留痕（陈正齐 11:42 签 PASS、我 12:47 改代码 ⇒ 签名当场失效，而台账无处落「再核一遍」）]")
        # 同一位核验人再核：默认（不 --reverify）不许塞痕，避免每次 task-update 都写一条
        fixture(reg)
        run_tu(reg, ["--id", "TSK-Y", "--verified-by", "chenfangjin", "--reason", "第一遍"])
        _n0 = len([h for h in last_row(reg).get("change_history") or [] if h.get("action") == "reverified"])
        rv1 = run_tu(reg, ["--id", "TSK-Y", "--verified-by", "chenfangjin", "--note", "顺手改个 note"])
        _n1 = len([h for h in last_row(reg).get("change_history") or [] if h.get("action") == "reverified"])
        ck("①c-1 同一位不带 --reverify ⇒ 不落 reverified（否则每次改卡都塞一条复签）",
           _n0 == 0 and _n1 == 0, (_n0, _n1, rv1.returncode))
        # 带 --reverify + reason ⇒ 必须落 action=reverified 且带 ts/by_session/reason_sha8
        rv2 = run_tu(reg, ["--id", "TSK-Y", "--verified-by", "chenfangjin", "--reverify",
                           "--reason", "代码已改（12:47），按新码复跑判据 rc=0，复核第二遍"])
        _row = last_row(reg)
        _rv = [h for h in _row.get("change_history") or [] if h.get("action") == "reverified"]
        ck("①c-2 --reverify + reason ⇒ rc=0 且落 action=reverified", rv2.returncode == 0 and len(_rv) == 1,
           (rv2.returncode, (rv2.stderr or "")[-160:]))
        ck("①c-3 reverified 带 ts / by_session / reason_sha8（复签也要报基）",
           bool(_rv) and all(_rv[-1].get(k) for k in ("ts", "by_session", "reason_sha8")),
           _rv[-1] if _rv else None)
        ck("①c-4 reverified 的 from==to（值没变，变的是「核的是哪一版」）",
           bool(_rv) and _rv[-1].get("from") == _rv[-1].get("to") == "chenfangjin",
           _rv[-1] if _rv else None)
        # 负控：--reverify 不给 reason ⇒ 必须拒（没写依据的复签与没复签同形）
        rv3 = run_tu(reg, ["--id", "TSK-Y", "--verified-by", "chenfangjin", "--reverify"])
        ck("①c-5 --reverify 缺 --reason ⇒ 拒（rc≠0 且不落 reverified）",
           rv3.returncode != 0 and len([h for h in last_row(reg).get("change_history") or []
                                        if h.get("action") == "reverified"]) == 1,
           (rv3.returncode, (rv3.stderr or "")[-200:]))

        print("\n[② 负控（变异）：摘掉留痕调用 ⇒ ①-2 必红]")
        src = open(TU, encoding="utf-8").read()
        # ★ 调用点在 12:5x 加了 force_reverify 参数 ⇒ 锚点必须跟着改（否则 ②-1 报"未找到调用点"，
        #   而"锚点没找到"与"变异没生效"在结果上都是"②-3 绿" —— 这正是变异判据自己最容易骗人的地方）
        mut = src.replace("    _n_vb = append_verify(current, new_row, getattr(args, \"reason\", \"\"),\n"
                          "                          force_reverify=bool(getattr(args, \"reverify\", False)))",
                          "    _n_vb = 0  # MUTANT: 留痕被摘掉", 1)
        ck("②-1 变异确实改到那个调用点", mut != src, "未找到调用点")
        mp = os.path.join(BASE, "tools", "_mut-task-update-vb.py")
        open(mp, "w", encoding="utf-8").write(mut)
        try:
            fixture(reg)
            r2 = run_tu(reg, ["--id", "TSK-Y", "--verified-by", "chenfangjin", "--reason", "第二席核验"], tool=mp)
            acts2 = [h.get("action") for h in (last_row(reg).get("change_history") or [])]
            ck("②-2 变异体真跑起来了（无 Traceback，不是靠崩溃假绿）",
               "Traceback" not in ((r2.stdout or "") + (r2.stderr or "")), (r2.stderr or "")[-200:])
            ck("②-3 变异后 verified_by 消失 ⇒ ①-2 会红（证明这条留痕是写路径给的，不是别处补的）",
               "verified_by" not in acts2, acts2)
        finally:
            try:
                os.unlink(mp)
            except OSError:
                pass

        print("\n[③ 撤销路径不许冒充（unverify 与 verified_by 是两个动作）]")
        fixture(reg)
        run_tu(reg, ["--id", "TSK-Y", "--verified-by", "chenfangjin", "--reason", "先核"])
        r3 = run_tu(reg, ["--id", "TSK-Y", "--clear-verified-by", "--reason", "RR-05 撤销"])
        row3 = last_row(reg)
        acts3 = [h.get("action") for h in (row3.get("change_history") or [])]
        ck("③-1 撤销后同时有 verified_by 与 unverify 两行（写入与撤销各有名字）",
           "verified_by" in acts3 and "unverify" in acts3, acts3)
        ck("③-2 verified_by_ag 已被清空（不留「核验过」的假象）",
           not str(row3.get("verified_by_ag") or "").strip(), row3.get("verified_by_ag"))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    print("\n判据：✅%d 失败 %d（计划 %d）" % (OK, FAIL, PLANNED))
    import datetime
    print(json.dumps({"measured_at": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
                      "subject": "tools/task-update.py --verified-by 语义留痕",
                      "subject_mtime": datetime.datetime.fromtimestamp(os.path.getmtime(TU)).astimezone().isoformat(timespec="seconds"),
                      "measured_domain": OK + FAIL, "target_domain": PLANNED,
                      "pass": OK, "fail": FAIL, "rc": 0 if FAIL == 0 else 1}, ensure_ascii=False))
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
