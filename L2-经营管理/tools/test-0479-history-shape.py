#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""TSK-DEL-0479 · change_history 形状校验判据（执行者自测，非第二席核验）

四个 AC 的判据化：
  AC1 validate() 拦：缺 ts / ts 非 ISO8601 / 缺 action / action 空串 ⇒ rc≠0 且靶子 sha 不变
  AC2 两条写路径都拦：
        T4 追加原语 task-update.append_row() 直接喂非法尾条目 ⇒ LedgerShapeError + 零写
        T1/T2 官方新行入口 task-register.py ⇒ rc≠0 + 零写
  AC3 回归：tests/test_write_path_negative_0468.py 用例② 由 FAIL 转 PASS（本脚本不重复跑，见回执）
  AC4 负例证据：靶子 sha256 前后相等 + 真台账 sha256 前后相等

设计要点（都来自踩过的坑）：
  - 只校验"本次追加"的条目：台账 append-only，历史行形状不改（存量 3527 条无 action 的老
    记录不能因新门禁连锁失效）⇒ T5 专门证明老格式历史行不被误拒。
  - 必须有正例：只测"能拒"不测"能过"，门禁做过头了没人发现 ⇒ T3/T6 证明合法写入照常。
  - 靶子一律 /tmp 副本，真台账 sha 前后相等作为零副作用证明（与 0468 同一纪律）。

运行：python3 tools/test-0479-history-shape.py     退出码 0=全过
"""
import hashlib
import json
import os
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOLS = os.path.join(ROOT, "tools")
REAL = os.path.join(ROOT, "data", "task-registry.jsonl")
sys.path.insert(0, TOOLS)

RESULTS = []


def _sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for c in iter(lambda: f.read(1 << 20), b""):
            h.update(c)
    return h.hexdigest()


def _lines(p):
    with open(p, encoding="utf-8") as f:
        return sum(1 for ln in f if ln.strip())


def _mktarget(tag):
    t = "/tmp/target-0479-%s-%d.jsonl" % (tag, int(time.time() * 1000) % 1000000)
    with open(REAL, "rb") as s, open(t, "wb") as d:
        d.write(s.read())
    return t


def _run(cmd, target):
    env = dict(os.environ, TASK_REGISTRY=target)
    p = subprocess.run(cmd, cwd=ROOT, env=env, capture_output=True, text=True)
    return p.returncode, p.stdout, p.stderr


def check(name, ok, detail=""):
    RESULTS.append((name, ok, detail))
    print("[%s] %s%s" % ("PASS" if ok else "FAIL", name, (" :: " + detail) if detail else ""))
    return ok


def _register(target, history):
    payload = {
        "category": "DEL",
        "title": "0479-history-shape-selftest",
        "dedup_key": "0479-selftest-%d" % int(time.time() * 1000000),
        "origin": "self",
        "channel": "self",
        "dispatcher": "chenxiaojiu",
        "owner_seat": "chenzhengfei",
        "stage": "测试",
        "acceptance_criteria": "0479自测载体：change_history 形状校验（禁止用于生产）",
        "change_history": history,
    }
    return _run([sys.executable, os.path.join(TOOLS, "task-register.py"),
                 "--json", json.dumps(payload, ensure_ascii=False)], target)


def case_register_rejects(target, name, history, want_code):
    before_sha, before_ln = _sha(target), _lines(target)
    rc, out, err = _register(target, history)
    after_sha, after_ln = _sha(target), _lines(target)
    zero_write = (before_sha == after_sha) and (before_ln == after_ln)
    ok = (rc != 0) and zero_write and (want_code in (out + err))
    return check(name, ok, "exit=%d zero_write=%s 命中%s=%s" %
                 (rc, zero_write, want_code, want_code in (out + err)))


def case_register_accepts(target):
    """正例：ts+action 齐全 ⇒ 照常写入（防门禁做过头）。"""
    before_ln = _lines(target)
    rc, out, err = _register(target, [{"action": "selftest_ok",
                                       "ts": "2026-11-24T02:40:00+08:00",
                                       "by": "selftest", "from": "open", "to": "open"}])
    after_ln = _lines(target)
    ok = (rc == 0) and (after_ln == before_ln + 1)
    return check("T3 正例：合法条目仍可写入", ok, "exit=%d 行数 %d→%d" % (rc, before_ln, after_ln))


def case_append_row_rejects(target):
    """AC2 第二条写路径：追加原语直接喂非法尾条目 ⇒ 抛错且零写。"""
    import importlib
    os.environ["TASK_REGISTRY"] = target
    tu = importlib.import_module("task-update")
    importlib.reload(tu)                       # 让 REGISTRY 指向本靶子
    row = {"id": "TSK-DEL-0479-PROBE", "change_history": [
        {"action": "legacy_ok", "ts": "2026-11-24T02:41:00+08:00", "by": "old"},
        {"action": "no_ts_probe", "by": "selftest"},          # 缺 ts
    ]}
    before_sha, before_ln = _sha(target), _lines(target)
    raised = None
    try:
        tu.append_row(row)
    except Exception as e:                                  # noqa: BLE001
        raised = e
    after_sha, after_ln = _sha(target), _lines(target)
    zero_write = (before_sha == after_sha) and (before_ln == after_ln)
    ok = (raised is not None) and getattr(raised, "code", "") == "E_HISTORY_SHAPE" and zero_write
    return check("T4 追加原语拦非法尾条目（AC2 第二处）", ok,
                 "异常=%s code=%s zero_write=%s" %
                 (type(raised).__name__ if raised else "无",
                  getattr(raised, "code", "-"), zero_write))


def case_append_row_legacy_passthrough(target):
    """老格式历史行（无 action）不得被误拒 —— 只校验本次追加。

    做法：把"老底行"**直接写进靶子文件**（不经 append_row，模拟 3527 条存量老格式历史），
    再用 append_row 追加「老历史 + 1 条合法新条目」。若门禁校验整份历史，这里会误拒。
    """
    import importlib
    legacy = {"from": "open", "to": "in_progress", "ts": "2026-11-20T10:00:00+08:00",
              "by": "chenxiaojiu", "reason": "老格式：无 action"}
    with open(target, "a", encoding="utf-8") as f:
        f.write(json.dumps({"id": "TSK-DEL-0479-PROBE2",
                            "change_history": [legacy]}, ensure_ascii=False) + "\n")
    os.environ["TASK_REGISTRY"] = target
    tu = importlib.import_module("task-update")
    importlib.reload(tu)                       # 让 REGISTRY 指向本靶子
    row = {"id": "TSK-DEL-0479-PROBE2", "change_history": [
        legacy,                                                          # 老历史（不动）
        {"action": "status_change", "ts": "2026-11-24T02:42:00+08:00", "by": "selftest"},
    ]}
    before_ln = _lines(target)
    raised = None
    try:
        tu.append_row(row)
    except Exception as e:                                  # noqa: BLE001
        raised = e
    after_ln = _lines(target)
    ok = raised is None and after_ln == before_ln + 1
    return check("T5 老格式历史行不被误拒（只校验本次追加）", ok,
                 "异常=%s 行数 %d→%d" % (type(raised).__name__ if raised else "无", before_ln, after_ln))


def case_real_flow_still_works(target):
    """真实流转仍可用，且内部追加自带 action（修完门禁不能把自家写入拒掉）。

    用合成探针行（status=in_progress）走 → blocked（带 WAITSEAT: 前缀，总裁裁 A 要求），
    避免依赖任何真实单据的当前状态/双签情况。
    """
    tid = "TSK-DEL-0479-PROBE3"
    with open(target, "a", encoding="utf-8") as f:
        f.write(json.dumps({"id": tid, "category": "DEL", "status": "in_progress",
                            "title": "0479 probe row", "owner_seat": "chenzhengfei",
                            "change_history": []}, ensure_ascii=False) + "\n")
    before_ln = _lines(target)
    rc, out, err = _run([sys.executable, os.path.join(TOOLS, "task-update.py"),
                         "--id", tid, "--status", "blocked",
                         "--reason", "WAITSEAT: 0479 selftest"], target)
    after_ln = _lines(target)
    rows = [json.loads(l) for l in open(target, encoding="utf-8") if l.strip()]
    tail = {}
    for r in rows:
        if r.get("id") == tid:
            tail = (r.get("change_history") or [{}])[-1]
    ok = (rc == 0) and (after_ln == before_ln + 1) and tail.get("action") == "status_change" \
        and bool(tail.get("ts")) and tail.get("to") == "blocked"
    return check("T6 真实流转仍可用且内部追加带 action", ok,
                 "rc=%d 行数 %d→%d tail_action=%r tail_to=%r" %
                 (rc, before_ln, after_ln, tail.get("action"), tail.get("to")))


def main():
    real0 = _sha(REAL)
    t = _mktarget("reg")
    case_register_rejects(t, "T1 缺 ts 被拒（AC1）",
                          [{"action": "x", "by": "selftest"}], "E_HISTORY_SHAPE")
    case_register_rejects(t, "T1b ts 非 ISO8601 被拒（AC1）",
                          [{"action": "x", "ts": "昨天", "by": "selftest"}], "E_HISTORY_SHAPE")
    case_register_rejects(t, "T2 缺 action 被拒（AC1）",
                          [{"ts": "2026-11-24T02:39:00+08:00", "by": "selftest"}], "E_HISTORY_SHAPE")
    case_register_rejects(t, "T2b action 空串被拒（AC1）",
                          [{"action": "  ", "ts": "2026-11-24T02:39:00+08:00"}], "E_HISTORY_SHAPE")
    case_register_accepts(t)

    t2 = _mktarget("append")
    case_append_row_rejects(t2)
    case_append_row_legacy_passthrough(t2)

    t3 = _mktarget("flow")
    case_real_flow_still_works(t3)

    real1 = _sha(REAL)
    print("=" * 60)
    bad = [n for n, ok, _ in RESULTS if not ok]
    print("结果: %d 项，PASS %d，FAIL %d" % (len(RESULTS), len(RESULTS) - len(bad), len(bad)))
    print("真台账 sha256 前后: %s → %s （相等=零副作用）" % (real0, real1))
    if bad:
        print("FAIL 项: %s" % bad)
    print("结论：" + ("全绿" if not bad else "存在未通过项"))
    return 0 if not bad else 1


if __name__ == "__main__":
    sys.exit(main())
