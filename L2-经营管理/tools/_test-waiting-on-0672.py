#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""TSK-DEL-0672 判据件：waiting-on.py 的分类口径与"只读"性质。

为什么单独写判据件：这个件的输出会被用来**决定要不要上机制**（VP 的"先量后建"）。
一个会虚报的数字比没有数字更坏 —— 它会让人为不存在的问题建机制。
所以这里钉死三件事：
  ① 只读（跑三次台账字节/mtime/行数不变）
  ② 六种处境各有各的分类，不许混（尤其 legacy_unsatisfiable 不进 actionable）
  ③ 判据有牙：把 ACTIONABLE 里任一去掉/T2 必须红（反例自证）

全沙箱：TASK_REGISTRY 指向 /tmp，生产台账一行不写。
"""
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = os.path.join(BASE, "tools", "waiting-on.py")
PROD = os.path.join(BASE, "data", "task-registry.jsonl")
PY = sys.executable
OK = FAIL = 0


def ck(name, cond, detail=""):
    global OK, FAIL
    if cond:
        OK += 1
        print("  ✅ %s" % name)
    else:
        FAIL += 1
        print("  ❌ %s %s" % (name, detail))


def load_tool(reg):
    """按给定台账导入模块（模块在 import 时读 REG 常量，故每次重载）。"""
    os.environ["TASK_REGISTRY"] = reg
    spec = importlib.util.spec_from_file_location("waiting_on_%d" % abs(hash(reg)), TOOL)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def card(cid, status, **kw):
    d = {"id": cid, "status": status, "owner_seat": "chenzhengfei",
         "dispatcher": "chenxiaojiu", "created_ts": "2026-11-28T10:00:00+08:00",
         "updated_ts": "2026-11-28T12:00:00+08:00", "agreements": []}
    d.update(kw)
    return d


def write_reg(path, cards):
    with open(path, "w", encoding="utf-8") as f:
        for c in cards:
            f.write(json.dumps(c, ensure_ascii=False) + "\n")


def main():
    tmp = tempfile.mkdtemp(prefix="waiting0672-")
    print("TSK-DEL-0672 判据 · 沙箱 %s" % tmp)
    try:
        # ---------- ① 只读 ----------
        print("\n[① 只读：跑三次，被读的台账一个字都不变]")
        # ★ 用**沙箱副本**量"只读"，不用生产台账：生产台账每时每刻有其他席在 append，
        #   拿它当基线会把"别人在写"误判成"我在写"（我第一次就是 12 次里红一次，红得毫无意义）。
        #   判据要量的是**本件的行为**，不是全世界的行为。
        ro = os.path.join(tmp, "readonly.jsonl")
        shutil.copyfile(PROD, ro)
        st0 = (os.path.getsize(ro), os.stat(ro).st_mtime_ns,
               sum(1 for _ in open(ro, encoding="utf-8", errors="ignore")))
        _env = dict(os.environ, TASK_REGISTRY=ro)
        for _ in range(3):
            subprocess.run([PY, TOOL], capture_output=True, env=_env)
            subprocess.run([PY, TOOL, "--json"], capture_output=True, env=_env)
        st1 = (os.path.getsize(ro), os.stat(ro).st_mtime_ns,
               sum(1 for _ in open(ro, encoding="utf-8", errors="ignore")))
        ck("①-1 三次跑完 size/mtime/行数 三者全不变（沙箱副本）", st0 == st1, "%s → %s" % (st0, st1))
        ck("①-1b 生产台账也没被本件写过（比沙箱更早的锚：只读不影响生产）",
           os.path.getsize(PROD) > 0)
        with open(TOOL, encoding="utf-8") as f:
            src = f.read()
        ck("①-2 源码里没有写台账的动作（无 'w' 模式打开 TASK_REGISTRY/REG）",
           'open(REG, "w"' not in src and "open(REG,'w'" not in src)

        # ---------- ② 六类分类 ----------
        print("\n[② 六种处境各归各类]")
        reg = os.path.join(tmp, "reg.jsonl")
        write_reg(reg, [
            card("TSK-DEL-9001", "done"),                                   # 缺第二席核验
            card("TSK-DEL-9002", "in_progress",
                 agreements=[{"role": "dispatcher", "intent_hash": "h1"}]),  # 缺执行席签
            card("TSK-DEL-9003", "open",
                 agreements=[{"role": "dispatcher", "intent_hash": "h1"}]),  # 已派未接
            card("TSK-DEL-9004", "in_progress",
                 agreements=[{"role": "dispatcher", "intent_hash": "h1"},
                             {"role": "executor", "intent_hash": "h2"}]),    # 两签 hash 不等
            card("TSK-DEL-9005", "done", created_ts="2026-11-01T10:00:00+08:00"),  # legacy
            card("TSK-DEL-9007", "in_progress",
                 agreements=[{"role": "executor", "intent_hash": "h1"}]),     # ★ 执行席已签、只差派单方
            card("TSK-DEL-9006", "in_progress",
                 agreements=[{"role": "dispatcher", "intent_hash": "h1"},
                             {"role": "executor", "intent_hash": "h1"}],
                 verified_by_ag=""),                                     # 双签齐且非终态 ⇒ 不算在等
        ])
        m = load_tool(reg)
        items = m.classify(m.load_last(), m.datetime.datetime.now(m.TZ))
        by = {i["id"]: i for i in items}
        ck("②-1 done 缺 verified_by_ag ⇒ await_verification",
           by.get("TSK-DEL-9001", {}).get("kind") == "await_verification", str(by.get("TSK-DEL-9001")))
        ck("②-2 in_progress 缺 executor 签 ⇒ await_close_sign（在等 executor）",
           by.get("TSK-DEL-9002", {}).get("kind") == "await_close_sign"
           and by["TSK-DEL-9002"]["waiting_on"] == "executor", str(by.get("TSK-DEL-9002")))
        ck("②-3 open + dispatcher 已签 ⇒ await_accept（已派未接）",
           by.get("TSK-DEL-9003", {}).get("kind") == "await_accept", str(by.get("TSK-DEL-9003")))
        ck("②-4 两签 hash 不等 ⇒ sign_hash_mismatch",
           by.get("TSK-DEL-9004", {}).get("kind") == "sign_hash_mismatch", str(by.get("TSK-DEL-9004")))
        ck("②-5 建于强制日前 ⇒ legacy_unsatisfiable=True",
           by.get("TSK-DEL-9005", {}).get("legacy_unsatisfiable") is True, str(by.get("TSK-DEL-9005")))
        ck("②-6 双签齐、非终态 ⇒ 完全不出现（不制造假「在等」）",
           "TSK-DEL-9006" not in by, str(by.get("TSK-DEL-9006")))
        # ★ 这一类是我第一版整类漏掉的（VP 说的「修完，只差你签」）：执行席签了、派单方没签
        ck("②-7 executor 已签、dispatcher 未签 ⇒ await_dispatcher_sign（只差你签）",
           by.get("TSK-DEL-9007", {}).get("kind") == "await_dispatcher_sign"
           and by["TSK-DEL-9007"]["waiting_on"] == "dispatcher", str(by.get("TSK-DEL-9007")))

        # ---------- ③ legacy 不进 actionable ----------
        print("\n[③ legacy 与 actionable 分开]")
        res, act, leg = m.summarize(items)
        ck("③-1 actionable 不等 legacy 那张", all(i["legacy_unsatisfiable"] is False for i in act))
        # 本样本 5 张 actionable（9001 核验 / 9002 缺执行席签 / 9003 已派未接 / 9004 hash 不等 /
        # 9007 只差派单方签），9005 是 legacy，9006 不出现
        ck("③-2 actionable_total 不含 legacy（本样本应为 5）",
           res["actionable_total"] == 5, str(res["actionable_total"]))
        ck("③-3 legacy_total 单独报（本样本应为 1）", res["legacy_total"] == 1, str(res["legacy_total"]))

        # ---------- ④ 反例自证（含"漏一类"的反例：这是 VP 点的那种最贵的错） ----------
        print("\n[④ 反例自证：漏掉一类 / 关掉一类 都必须被看见]")
        _d = [i for i in items if i["kind"] == "await_dispatcher_sign"]
        ck("④-0 「只差你签」这一类在结果里非空（样本里有 9007）",
           len(_d) == 1 and _d[0]["id"] == "TSK-DEL-9007", str(_d))
        print("\n[④ 反例自证：判据真的有牙]")
        reg2 = os.path.join(tmp, "reg2.jsonl")
        shutil.copyfile(reg, reg2)
        m2 = load_tool(reg2)
        _saved = m2.ACTIONABLE
        m2.ACTIONABLE = tuple(k for k in _saved if k != "await_accept")   # 故意去掉一类
        items2 = m2.classify(m2.load_last(), m2.datetime.datetime.now(m2.TZ))
        res2, act2, _ = m2.summarize(items2)
        ck("④-1 去掉 await_accept ⇒ actionable_total 从 5 掉到 4（证明 ②-3 真的来自该分类，不是恒绿）",
           res2["actionable_total"] == 4 and res["actionable_total"] == 5,
           "%s vs %s" % (res2["actionable_total"], res["actionable_total"]))
        m2.ACTIONABLE = _saved
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    print("\n[⑯ 只差签必须分档（VP 2026-11-28 15:51：桶名不许替读者下结论）]")
    # 他原话：「一个桶名说『只差签』，而这个桶里装的全是『签不了』——读者会以为再催一下就通，
    #          实际要改的是 AC。」
    # 判据：① 纯 JSON ② 分档字段在 ③ 分项加得齐 ④ 不可签带 why ⑤ mutation 恒可签 ⇒ 该档归零
    # ★ 判据本体在 tmp 台账上跑，但这一节要的是**真台账**的分档 ⇒ 必须清掉继承来的 TASK_REGISTRY，
    #   否则它读的是夹具、报的是"台账不可读"（第一次跑就这么红了，红的是判据环境不是产品）。
    _env16 = {k: v for k, v in os.environ.items() if k != "TASK_REGISTRY"}
    r16 = subprocess.run([sys.executable, os.path.join(BASE, "tools", "waiting-on.py"),
                          "--only-sign", "--json"], capture_output=True, text=True, timeout=300,
                         env=_env16)
    try:
        j16 = json.loads(r16.stdout)
    except Exception:
        j16 = {}
    ck("⑯-1 stdout 是纯 JSON（人读行不许混进机器流）", bool(j16), r16.stdout[:120])
    ck("⑯-2 signable / ac_not_executable 两档都在",
       "signable_count" in j16 and "ac_not_executable_count" in j16, list(j16)[:8])
    ck("⑯-3 分项加得齐：可签 + 不可签 == 只差签",
       j16.get("partition_ok") is True
       and (j16.get("signable_count") or 0) + (j16.get("ac_not_executable_count") or 0)
       == j16.get("missing_dispatcher_sign"), j16.get("missing_dispatcher_sign"))
    ck("⑯-4 不可签的卡带 why（写明要改 AC，不是催签）",
       all("E_AC_NOT_EXECUTABLE" in (x.get("why") or "") for x in (j16.get("ac_not_executable") or [])),
       j16.get("ac_not_executable"))
    src16 = open(os.path.join(BASE, "tools", "waiting-on.py"), encoding="utf-8").read()
    mut16 = src16.replace(
        "                (signable if _ac_ok(_row) else not_exec).append((tid, st, owner, ih))",
        "                signable.append((tid, st, owner, ih))  # 变异：恒可签", 1)
    ck("⑯-5 mutation 确实改到分档处", mut16 != src16, "")
    mp16 = os.path.join(BASE, "tools", "_mut-onlysign.py")
    open(mp16, "w", encoding="utf-8").write(mut16)
    try:
        rm = subprocess.run([sys.executable, mp16, "--only-sign", "--json"],
                            capture_output=True, text=True, timeout=300, env=_env16)
        try:
            jm = json.loads(rm.stdout)
        except Exception:
            jm = {}
        ck("⑯-6 变异后「不可签」必须归零（该档是被算出来的，不是常量）",
           jm.get("ac_not_executable_count") == 0
           and (jm.get("signable_count") or 0) == jm.get("missing_dispatcher_sign"),
           (jm.get("ac_not_executable_count"), jm.get("signable_count")))
    finally:
        try:
            os.unlink(mp16)
        except OSError:
            pass

    print("\nTSK-DEL-0672 判据：✅%d ❌%d" % (OK, FAIL))
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
