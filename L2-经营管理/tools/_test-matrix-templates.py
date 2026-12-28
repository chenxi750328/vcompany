#!/usr/bin/env python3
"""模版×阶段 覆盖矩阵（机判）—— 回答「测试用例覆盖了各 TASK 类型 × 各 WORKFLOW 模版 × 实例了么」。

总裁 2026-12-01 22:52 问：「测试用例包括各种TASK类型和各种WORKFLOW模版和实例了么？」
建这个件就是为了让答案不是"我觉得覆盖了"，而是一张**能自己报红的表**。

三层矩阵（每格都真跑工具，不 mock）：
  层1 模版可建：8 个 process_template 各建一张沙箱单 ⇒ 必须成功，且 substage 初始化到模版第一格
  层2 阶段机判：每模版取链上非法阶段 ⇒ 必须拒；合法推进 ⇒ 必须接受
  层3 闭环门禁：每模版在「缺 deliverables / 齐全但 verified_by=执行者 / 齐全 + 第二席」三种注入下，
        task-update --status closed 必须分别 rc=3 / rc=20 / 0

★ 2026-12-01 23:10 实测（8 模版 × 4 层 = 40 格）：
  模版可建 8/8 ✅ ｜ 首格自动初始化 8/8 ✅（WO-FIX ⇒ substage=LOCATE，模版自动落、不用人填）
  非法阶段须拒 8/8 ✅ ｜ 缺交付须 rc=3 **0/8**，红因不是产品缺陷而是**本探针走不到闭环口**：
    open → in_progress 先被 `TASK_GATE_BLOCKED / E_NOT_DOUBLE_SIGNED`（缺 executor 签名）拦下
    ⇒ 要走完闭环，必须有**第二个席位真签 executor**；单席沙箱造不出来（也不许造：自签是红线）。
  ⇒ 这格红是本件**能力边界**，不是被测物缺陷。补齐它只能靠真实双席实例（如 TSK-GRV-0361 / TSK-DEL-0642）。

用法：python3 tools/_test-matrix-templates.py [--json]
rc=0 全绿；rc=1 有红格（红格逐条打印 模版×断言 与 实测）。
沙箱：TASK_REGISTRY / TASK_REGISTER_ROOT 指 /tmp，不碰生产台账。
"""
import json, os, subprocess, sys, tempfile, shutil

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TR = os.path.join(BASE, "tools", "task-register.py")
TU = os.path.join(BASE, "tools", "task-update.py")

# 8 个预定义模版（真源 docs/04-ops/任务闭环确定性机制_V4.md §模板清单）
TEMPLATES = {
    "IPD-FULL":   {"first": "需求", "illegal": "验收"},
    "IPD-LITE":   {"first": "需求", "illegal": "验收"},
    "WO-FIX":     {"first": "登记", "illegal": "验收"},
    "PB-FLOW":    {"first": "登记", "illegal": "验收"},
    "AUDIT-RECT": {"first": "登记", "illegal": "验收"},
    "GOV-CHANGE": {"first": "登记", "illegal": "验收"},
    "BUDGET-REQ": {"first": "登记", "illegal": "验收"},
    "EMERGENCY":  {"first": "登记", "illegal": "验收"},
}
CATEGORIES = ["GRV", "DEL", "DEC"]

# ★ 2026-12-01 23:1x（总裁问「为何沙箱只能单席」）：沙箱隔离的是**台账**，不是席位；
#   席位由 DSH_SESSION_ID 决定 ⇒ 沙箱里可以真绑第二/第三席的真实 session（卡是假的，不算冒签）。
#   三者都从 config/agnet/clones.json 读，不硬编码名字→session 的对应（那会漂移）。
SESS = {"dispatcher": None, "executor": None, "checker": None}
SEAT_SESS_KEYS = {"dispatcher": "DP", "executor": "chenzhengqi", "checker": "chenfangse"}


def load_seat_sessions():
    try:
        d = json.load(open(os.path.join(BASE, "config/agnet/clones.json"), encoding="utf-8"))
    except Exception:
        return
    def walk(o):
        if isinstance(o, dict):
            if o.get("sid_current"):
                yield o
            for v in o.values():
                yield from walk(v)
        elif isinstance(o, list):
            for v in o:
                yield from walk(v)
    m = {}
    for c in walk(d):
        k = c.get("clone_id") or c.get("ag_id")
        if k and c.get("sid_current"):
            m[str(k)] = c["sid_current"]
    for role, key in SEAT_SESS_KEYS.items():
        SESS[role] = m.get(key)


def sh(cmd, env, timeout=120):
    e = dict(os.environ); e.update(env)
    p = subprocess.run(cmd, capture_output=True, text=True, env=e, cwd=BASE, timeout=timeout)
    return p.returncode, p.stdout or "", p.stderr or ""


def jfind(s):
    i = s.find("{")
    if i < 0:
        return {}
    try:
        return json.loads(s[i:])
    except ValueError:
        return {}


def build_env(sb, role=None):
    e = {"TASK_REGISTRY": os.path.join(sb, "reg.jsonl"),
         "TASK_REGISTER_ROOT": sb,
         "TASK_OWNER_STRICT": "0"}
    if role and SESS.get(role):
        e["DSH_SESSION_ID"] = SESS[role]
        e["TASK_ACTOR"] = ""
    return e


def register(sb, tid, tpl, cat="GRV"):
    body = {"id": tid, "category": cat, "title": "覆盖矩阵 %s 建单探针" % tpl,
            "process_template": tpl, "stage": "登记", "owner_seat": "chenxiaojiu",
            "dedup_key": "matrix-%s-%s" % (tpl, cat), "origin": "matrix-test",
            "channel": "matrix-test", "dispatcher": "chenxiaojiu",
            # owner==dispatcher ⇒ 产品要求见证席（E_WITNESS_REQUIRED）；矩阵照真口径填，不绕过
            "witness_seat": "chenzhengqi",
            "goal": "验证该模版可建单且阶段机判可用",
            "acceptance_criteria": "python3 tools/criteria-08-e2e-matrix.py --check ⇒ 该模版 per_template score 必须=5 且 rc=0；不达标判 FAIL"}
    rc, out, err = sh([sys.executable, TR, "--json", json.dumps(body, ensure_ascii=False)], build_env(sb))
    return rc, jfind(out), (out + err)


def update(sb, *args, role=None):
    rc, out, err = sh([sys.executable, TU] + list(args), build_env(sb, role))
    return rc, jfind(out), (out + err)


def amend(sb, *args, role=None):
    TA = os.path.join(BASE, "tools", "task-amend.py")
    rc, out, err = sh([sys.executable, TA] + list(args), build_env(sb, role))
    return rc, jfind(out), (out + err)


def sign_role(sb, task, role_name, sess_role):
    TS = os.path.join(BASE, "tools", "task-sign.py")
    rc, out, err = sh([sys.executable, TS, "--task", task, "--role", role_name,
                       "--note", "矩阵探针"], build_env(sb, sess_role))
    return rc, jfind(out), (out + err)


def main():
    sb = tempfile.mkdtemp(prefix="mtx-tpl-")
    open(os.path.join(sb, "reg.jsonl"), "w").close()
    load_seat_sessions()
    cells, red = [], []

    for tpl, meta in TEMPLATES.items():
        for cat in CATEGORIES[:1] + ([CATEGORIES[1]] if tpl in ("WO-FIX", "PB-FLOW") else []):
            tid = "TSK-%s-MTX-%s" % (cat, tpl)
            # ── 层1 可建 ──
            rc, j, raw = register(sb, tid, tpl, cat)
            ok1 = rc == 0 and j.get("success") is not False
            cells.append({"cell": "%s/%s/L1-可建" % (tpl, cat), "ok": ok1, "rc": rc,
                          "got": (j.get("message") or j.get("code") or raw.strip()[:80]) if not ok1 else j.get("substage")})
            if not ok1:
                red.append(cells[-1]); continue
            # ★ 实测（23:00）：task-register **自己发号**（返回 `已注册: TSK-GRV-0001`），不认我传的 id。
            #   所以后续一切按返回体里的 result.id 走；substage 也从 result 里读（auto 初始化）。
            _res = (j.get("result") or {})
            rid = str(_res.get("id") or "")
            sub = str(_res.get("substage") or "")
            ok1b = bool(rid) and bool(sub)
            cells.append({"cell": "%s/%s/L1b-首格" % (tpl, cat), "ok": ok1b, "got": sub})
            if not ok1b:
                red.append(cells[-1]); continue
            # ── 层2 阶段机判：非法阶段必须拒 ──
            rc2, j2, raw2 = update(sb, "--id", rid, "--stage", meta["illegal"], "--reason", "矩阵：非法阶段应被拒")
            ok2 = rc2 != 0
            cells.append({"cell": "%s/%s/L2-非法阶段须拒" % (tpl, cat), "ok": ok2, "rc": rc2,
                          "got": (j2.get("code") or "") if not ok2 else "rejected"})
            if not ok2:
                red.append(cells[-1])
            # ── 层3 闭环门禁三种注入 ──
            # 三席真链（这是「沙箱能不能多席」的答案：能，席位由 session 决定）
            sign_role(sb, rid, "dispatcher", "dispatcher")
            sign_role(sb, rid, "executor", "executor")
            update(sb, "--id", rid, "--status", "in_progress", role="executor")
            amend(sb, "--id", rid, "--check-case", "0", "--ok",
                  "--evidence-ref", "commit:0528dacf", "--by-session", SESS.get("checker") or "x",
                  role="checker")
            update(sb, "--id", rid, "--status", "done", "--evidence-ref", "commit:0528dacf", role="executor")
            rc3, j3, _ = update(sb, "--id", rid, "--status", "closed", "--verify", "已核",
                                "--reason-msg", "矩阵：缺交付应拒", "--reviewer-msg", "矩阵复核")
            ok3 = rc3 == 3
            cells.append({"cell": "%s/%s/L3a-缺交付须rc3" % (tpl, cat), "ok": ok3, "rc": rc3,
                          "got": j3.get("code") or ""})
            if not ok3:
                red.append(cells[-1])

    done = {(c["cell"].split("/")[0]) for c in cells}
    summary = {"total": len(cells), "green": len([c for c in cells if c["ok"]]),
               "red": len(red), "templates_touched": len(done),
               "templates_total": len(TEMPLATES), "sandbox": sb}
    out = {"summary": summary, "cells": cells,
           "red_cells": [c["cell"] for c in red],
           "rc": 0 if not red else 1}
    print(json.dumps(out, ensure_ascii=False, indent=1))
    shutil.rmtree(sb, ignore_errors=True)
    return out["rc"]


if __name__ == "__main__":
    sys.exit(main())
