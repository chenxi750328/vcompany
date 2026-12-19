#!/usr/bin/env python3
"""判据 ③④ 机判脚本的**反例自证**（判据自己也要被判）。

为什么需要这个文件
------------------
一个判据最危险的失败不是"报红"，是**恒绿**：脚本看起来在判，实际对缺陷没有区分力。
所以这里不测"判据能过"，而是测"判据会不会红"，用的手段是**注入已知缺陷**：

    M1 缺陷回归（改前的 ack-probe：rc 恒 0 且输出不含 task_id）
       ⇒ tools/criteria-03-04-ack-dedupe.py --negctl 必须 FAIL（N3-1 红）
    M2 假绿（探针永远回 acked=true）
       ⇒ --negctl 必须 FAIL（N3-1/N3-2 红），而 --check 仍 PASS
          —— 这一条专门证明"只跑正控不够，必须有负控"
    M3 去重被关掉（queued_duplicate 永远 return None）
       ⇒ --check 的 STEP0-4 必须 FAIL（C4-A-DUP 红）

变异体一律落地在 /tmp（不改仓库一个字节），通过环境变量
CRITERIA_RUN_LAYER / CRITERIA_DISPATCH_POLL 指过去；仓库里的
tools/run-layer.py、tools/dispatch-poll.py 只被**读**来做变异体。

另外两条契约测试：
    C1 输出 JSON 必须有 criterion（"STEP0-3"/"STEP0-4"）、verdict、negctl[]、evidence[]
    C2 真工具 --check / --negctl 必须 PASS（否则判据本身坏了）

用法：python3 tools/_test-criteria-03-04.py
退出码：0 全绿；1 有红。
"""
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile

BASE = pathlib.Path(__file__).resolve().parent.parent
CRIT = BASE / "tools" / "criteria-03-04-ack-dedupe.py"
RUN_LAYER = BASE / "tools" / "run-layer.py"
POLL = BASE / "tools" / "dispatch-poll.py"

fails = []
ok_n = 0


def chk(name, cond, detail=""):
    global ok_n
    if cond:
        ok_n += 1
        print("  ✅ " + name)
    else:
        fails.append(name)
        print("  ❌ " + name + ("  ← " + str(detail)[:400] if detail else ""))


def run_crit(mode, env=None, timeout=900):
    """跑机判脚本，返回 (rc, doc, raw)。"""
    e = dict(os.environ)
    e.pop("CRITERIA_ACK_PROBE_CMD", None)
    e.pop("CRITERIA_RUN_LAYER", None)
    e.pop("CRITERIA_DISPATCH_POLL", None)
    e.update(env or {})
    p = subprocess.run([sys.executable, str(CRIT), mode], capture_output=True, text=True,
                       env=e, cwd=str(BASE), timeout=timeout)
    raw = p.stdout or ""
    doc = {}
    try:
        doc = json.loads(raw.strip())
    except Exception:
        doc = {"_parse_error": raw[-300:]}
    return p.returncode, doc, raw


def block(doc, crit):
    for b in doc.get("criteria") or []:
        if b.get("criterion") == crit:
            return b
    return {}


def check_by_id(b, cid):
    for c in b.get("checks") or []:
        if c.get("id") == cid:
            return c
    return {}


def swap_func(src_text, func_name, new_src):
    """把源文本里某个顶层 def 整段换成 new_src（不碰别的函数）。"""
    start = src_text.find("def %s(" % func_name)
    if start < 0:
        raise SystemExit("变异失败：找不到 def %s" % func_name)
    nxt = src_text.find("\n\ndef ", start)
    if nxt < 0:
        raise SystemExit("变异失败：找不到 def %s 的下一个顶层 def" % func_name)
    return src_text[:start] + new_src + src_text[nxt:]


MUT_ACK_PREFIX = '''def cmd_ack_probe(a):
    """变异体 M1＝**改前实现**（缺陷回归夹具）：rc 恒 0、输出不含 task_id。

    与改前代码同形：判据③的"未醒必须 rc≠0 且输出含 task_id"两边都不成立。
    """
    r = ack_turn(a.session, a.needle, a.since_ms)
    print(json.dumps(r, ensure_ascii=False))
    return 0
'''

MUT_ACK_ALWAYS = '''def cmd_ack_probe(a):
    """变异体 M2＝假绿：无论看什么会话都回 acked=true（数值全编出来）。"""
    r = {"acked": True, "turn": 1, "how": "task_id", "at": "00:00:00",
         "event": "user/message", "task_id": a.needle}
    print(json.dumps(r, ensure_ascii=False))
    return 0
'''

MUT_DUP_OFF = '''def queued_duplicate(events, task_id, sid, spec_hash=None):
    """变异体 M3＝去重被关掉：永远不判重（判据④必须因此报红）。"""
    return None
'''


def make_shadow(dirp, tag, target, mutant_src):
    """造一个"仓库影子"：tools/ 全是符号链接，只 target 换成变异体。

    为什么不能直接把变异体扔 /tmp 单独跑：两个工具的 BASE/ROOT 都由 __file__ 推出来，
    独自放在 /tmp 会让 config/dispatch/roster.json、reports/smartag-roster.json 找不到
    ⇒ 还没跑到判据点就先因为环境红，**归因就错了**（红在环境，不红在被注入的缺陷）。
    影子树保证变异体与真代码只差那一个函数。
    """
    root = pathlib.Path(dirp) / ("mut-dptest-" + tag)
    (root / "tools").mkdir(parents=True, exist_ok=True)
    (root / "data").mkdir(parents=True, exist_ok=True)
    for name in ("config", "reports", "reviews-site"):
        src = BASE / name
        if src.exists():
            (root / name).symlink_to(src, target_is_directory=True)
    for f in sorted((BASE / "tools").iterdir()):
        dst = root / "tools" / f.name
        if dst.exists() or dst.is_symlink() or f.name == target:
            continue
        try:
            dst.symlink_to(f)
        except OSError:
            pass
    (root / "tools" / target).write_text(mutant_src, encoding="utf-8")
    return root / "tools" / target


def run_layer_mutant(dirp, variant):
    src = RUN_LAYER.read_text(encoding="utf-8")
    new = MUT_ACK_PREFIX if variant == "prefix" else MUT_ACK_ALWAYS
    return make_shadow(dirp, "rl-" + variant, "run-layer.py", swap_func(src, "cmd_ack_probe", new))


def poll_mutant(dirp):
    src = POLL.read_text(encoding="utf-8")
    return make_shadow(dirp, "poll", "dispatch-poll.py", swap_func(src, "queued_duplicate", MUT_DUP_OFF))


def main():
    tmp = tempfile.mkdtemp(prefix="crit34-meta-")
    print("反例自证 · 夹具目录 %s" % tmp)
    print("\n[C1] 真工具必须 PASS（否则判据本身坏了）")
    rc1, d1, _ = run_crit("--check")
    chk("--check rc=0 且 verdict=PASS", rc1 == 0 and d1.get("verdict") == "PASS",
        {"rc": rc1, "verdict": d1.get("verdict")})
    rc2, d2, _ = run_crit("--negctl")
    chk("--negctl rc=0 且 verdict=PASS", rc2 == 0 and d2.get("verdict") == "PASS",
        {"rc": rc2, "verdict": d2.get("verdict")})

    print("\n[C2] 输出契约：criterion / verdict / negctl[] / evidence[]")
    for mode, doc in (("--check", d1), ("--negctl", d2)):
        ids = [b.get("criterion") for b in (doc.get("criteria") or [])]
        chk("%s 含 criterion STEP0-3 与 STEP0-4" % mode, ids == ["STEP0-3", "STEP0-4"], ids)
        chk("%s 顶层有 verdict（PASS/FAIL）" % mode, doc.get("verdict") in ("PASS", "FAIL"),
            doc.get("verdict"))
        chk("%s 有 evidence[] 且是 list" % mode, isinstance(doc.get("evidence"), list),
            type(doc.get("evidence")).__name__)
        chk("%s 有 negctl[] 且是 list" % mode, isinstance(doc.get("negctl"), list),
            type(doc.get("negctl")).__name__)
        for b in doc.get("criteria") or []:
            chk("%s %s 自带 verdict/evidence/negctl" % (mode, b.get("criterion")),
                b.get("verdict") in ("PASS", "FAIL")
                and isinstance(b.get("evidence"), list) and isinstance(b.get("negctl"), list), b.keys())
    chk("--check 的 ③ 证据里有真实探针命令 + rc + 原始 stdout",
        any(e.get("kind") == "real_ack_probe" and e.get("cmd") and "rc" in e and e.get("stdout")
            for e in (block(d1, "STEP0-3").get("evidence") or [])),
        [e.get("kind") for e in (block(d1, "STEP0-3").get("evidence") or [])])
    chk("--negctl 的 ③ 至少 3 条负控、④ 至少 2 条负控",
        len(block(d2, "STEP0-3").get("negctl") or []) >= 3
        and len(block(d2, "STEP0-4").get("negctl") or []) >= 2,
        {"3": len(block(d2, "STEP0-3").get("negctl") or []),
         "4": len(block(d2, "STEP0-4").get("negctl") or [])})

    print("\n[M1] 缺陷回归：ack-probe rc 恒 0 + 无 task_id ⇒ ③ 负控必须报红")
    mut1 = run_layer_mutant(tmp, "prefix")
    rc3, d3, _ = run_crit("--negctl", {"CRITERIA_RUN_LAYER": str(mut1)})
    b3 = block(d3, "STEP0-3")
    chk("M1 ⇒ --negctl verdict=FAIL", rc3 == 1 and d3.get("verdict") == "FAIL",
        {"rc": rc3, "verdict": d3.get("verdict")})
    chk("M1 ⇒ N3-1 红（rc≠3 被抓出来）", check_by_id(b3, "N3-1").get("ok") is False,
        check_by_id(b3, "N3-1"))
    chk("M1 ⇒ 红证据里 rc=0（与判据③要求的 rc≠0 冲突）",
        (check_by_id(b3, "N3-1").get("got") or {}).get("rc") == 0,
        (check_by_id(b3, "N3-1").get("got") or {}))

    print("\n[M2] 假绿：探针永远 acked=true ⇒ 负控必须报红，而单靠正控抓不到")
    mut2 = run_layer_mutant(tmp, "always")
    rcv, dv, _ = run_crit("--check", {"CRITERIA_RUN_LAYER": str(mut2)})
    chk("M2 ⇒ --check 仍 PASS（证明只跑正控抓不到假绿）",
        dv.get("verdict") == "PASS" and block(dv, "STEP0-3").get("verdict") == "PASS",
        {"rc": rcv, "verdict": dv.get("verdict")})
    rcn, dn, _ = run_crit("--negctl", {"CRITERIA_RUN_LAYER": str(mut2)})
    bn = block(dn, "STEP0-3")
    chk("M2 ⇒ --negctl verdict=FAIL", rcn == 1 and dn.get("verdict") == "FAIL",
        {"rc": rcn, "verdict": dn.get("verdict")})
    chk("M2 ⇒ N3-1 红（不存在的 needle 被误报 ack）", check_by_id(bn, "N3-1").get("ok") is False,
        check_by_id(bn, "N3-1"))
    chk("M2 ⇒ N3-2 红（另一张真单被误报 ack）", check_by_id(bn, "N3-2").get("ok") is False,
        check_by_id(bn, "N3-2"))

    print("\n[M3] 去重被关掉（queued_duplicate 恒 None）⇒ ④ 正控必须报红")
    mutp = poll_mutant(tmp)
    rc4, d4, _ = run_crit("--check", {"CRITERIA_DISPATCH_POLL": str(mutp)})
    b4 = block(d4, "STEP0-4")
    chk("M3 ⇒ --check verdict=FAIL 且 STEP0-4 红", rc4 == 1 and b4.get("verdict") == "FAIL",
        {"rc": rc4, "verdict": d4.get("verdict"), "c4": b4.get("verdict")})
    chk("M3 ⇒ C4-A-DUP 红（第二次入队没被拒）", check_by_id(b4, "C4-A-DUP").get("ok") is False,
        check_by_id(b4, "C4-A-DUP"))
    chk("M3 ⇒ ③ 仍 PASS（红必须归因到④，不许连坐）",
        block(d4, "STEP0-3").get("verdict") == "PASS", block(d4, "STEP0-3").get("verdict"))

    print("\n[清理] 变异体与影子树 %s" % tmp)
    if os.environ.get("KEEP_META_FIXTURES"):
        print("  （KEEP_META_FIXTURES=1，保留）")
    else:
        shutil.rmtree(tmp, ignore_errors=True)
        print("  已删除")

    print("\n结果：%d 条绿 / %d 条红" % (ok_n, len(fails)))
    if fails:
        for f in fails:
            print("  ❌ " + f)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
