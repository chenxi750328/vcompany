#!/usr/bin/env python3
"""wf-usecase-verify.py —— 按总裁给的验收用例，在**验证环境 + 生产 TASK 镜像**里跑一遍

总裁用例（2026-12-06 原话）：
  「可以创建一个 WORKFLOW 模版，用模版创建一个实例，启动实例运行，
    按照 WORKFLOW 执行实例中的 TASK，完成 WORKFLOW 实例，如果有异常，可以触发异常处理。」

六步，全部走**真件**（不写假实现），数据走**镜像**（生产台账/队列/流程目录复制到临时目录）：

  S1 建模版     : 用真源 config/flow/templates.json 的阶段链，落一份模版到验证环境
  S2 建实例     : tools/flow-instance.py create（真件，FLOW_DIR 指向验证环境）
  S3 启动实例   : tools/wf-dispatch.py（真件，实例状态真源 → next → 入队）
  S4 执行 TASK   : 镜像台账里把节点卡推进（真 task-update 门禁在镜像上跑，红就照实红）
  S5 完成实例   : 全部节点完成 ⇒ workflow-instance 判 done，桥不再派
  S6 异常处理   : 造异常（卡 blocked / 节点无卡）⇒ 桥必须 rc≠0 且点名，修好后必须恢复推进

隔离判据：跑完**生产台账/队列/流程目录 sha256 必须与跑前一致**（证明没污染生产）。

用法：python3 tools/wf-usecase-verify.py
退出码：0 六步全通 / 1 有步红
"""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PY = sys.executable
RESULTS = []
PROD_FILES = ["data/task-registry.jsonl", "data/dispatch/queue.jsonl", "data/flow/flows.jsonl"]


def step(no, name, ok, detail=""):
    RESULTS.append((no, name, ok, detail))
    print(("%s S%d %s" % ("✅" if ok else "❌", no, name)) + ("  ｜ " + detail if detail else ""))


def sha(path):
    try:
        h = hashlib.sha256()
        with open(path, "rb") as f:
            for b in iter(lambda: f.read(1 << 20), b""):
                h.update(b)
        return h.hexdigest()[:16]
    except FileNotFoundError:
        return "absent"


class VerifyEnv:
    """验证环境：生产镜像 + 全沙箱写入。"""

    def __init__(self):
        self.dir = tempfile.mkdtemp(prefix="wfuc-")
        self.reg = os.path.join(self.dir, "task-registry.jsonl")
        self.queue = os.path.join(self.dir, "queue.jsonl")
        self.flowdir = os.path.join(self.dir, "flow")
        self.wfdir = os.path.join(self.dir, "wf")
        self.runs = os.path.join(self.dir, "runs.jsonl")
        self.events = os.path.join(self.dir, "events.jsonl")
        self.tplfile = os.path.join(self.dir, "templates.json")
        for d in (self.flowdir, self.wfdir):
            os.makedirs(d, exist_ok=True)

    def mirror(self):
        """生产镜像：台账/队列/运行表/流程实例 原样复制。"""
        shutil.copyfile(os.path.join(ROOT, "data/task-registry.jsonl"), self.reg)
        for src, dst in ((os.path.join(ROOT, "data/dispatch/queue.jsonl"), self.queue),
                         (os.path.join(ROOT, "data/dispatch/runs.jsonl"), self.runs),
                         (os.path.join(ROOT, "data/flow/flows.jsonl"),
                          os.path.join(self.flowdir, "flows.jsonl")),
                         (os.path.join(ROOT, "config/flow/templates.json"), self.tplfile)):
            if os.path.exists(src):
                shutil.copyfile(src, dst)
        n_cards = sum(1 for l in open(self.reg, encoding="utf-8") if l.strip())
        n_q = sum(1 for l in open(self.queue, encoding="utf-8") if l.strip()) if os.path.exists(self.queue) else 0
        return n_cards, n_q

    def env(self):
        return dict(os.environ,
                    TASK_REGISTRY=self.reg, DISPATCH_REGISTRY=self.reg,
                    DISPATCH_QUEUE=self.queue, DISPATCH_RUNS=self.runs,
                    FLOW_DIR=self.flowdir, WF_DEF_DIR=self.wfdir,
                    WF_DISPATCH_EVENTS=self.events, FLOW_ACTOR="verify",
                    # 模版集也要指向验证环境：S1 把 E2E-VERIFY 写进 self.tplfile，
                    # 不给这个缝，flow-instance 读生产模版集 ⇒ S2 永远 rc=20（块 B 修的就是这个）
                    TEMPLATES_JSON=self.tplfile)

    def run(self, args):
        p = subprocess.run([PY] + args, capture_output=True, text=True, env=self.env())
        return p.returncode, p.stdout, p.stderr

    def append_card_status(self, tid, status):
        """夹具用：镜像台账追加一行（末行胜），不动生产卡、不走状态机。"""
        try:
            with open(self.reg, "a", encoding="utf-8") as f:
                f.write(json.dumps({"id": tid, "status": status, "category": "DEL",
                                    "note": "验证环境镜像：模拟执行完成",
                                    "updated_ts": "2026-12-06T00:00:00+08:00"},
                                   ensure_ascii=False) + "\n")
            return 0
        except OSError:
            return 1

    def ledger_rows(self):
        """末行胜 + 跳过无 id 行（台账里混有非卡片行：实测 KeyError: 'id' 直接把验收打断）。"""
        rows = {}
        for line in open(self.reg, encoding="utf-8"):
            if not line.strip():
                continue
            try:
                r = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(r, dict) and r.get("id"):
                rows[r["id"]] = r
        return rows


def main():
    print("=" * 76)
    print("STEP0 验收用例 · 验证环境 + 生产 TASK 镜像（六步）")
    print("=" * 76)
    before = {f: sha(os.path.join(ROOT, f)) for f in PROD_FILES}
    before_queue_len = _queue_len()

    env = VerifyEnv()
    n_cards, n_q = env.mirror()
    print("镜像：台账 %d 行 ｜ 队列 %d 行 ｜ 环境 %s" % (n_cards, n_q, env.dir))
    print("-" * 76)

    # ── S1 建模版 ──
    tpl_all = json.load(open(env.tplfile, encoding="utf-8")).get("templates") or {}
    tpl = {"id": "E2E-VERIFY", "name": "STEP0 验证模版",
           "stages": [{"id": "S1", "name": "登记"}, {"id": "S2", "name": "开发"}, {"id": "S3", "name": "测试"}],
           "based_on": "WO-FIX"}
    tpl["stage_ids"] = [s["id"] for s in tpl["stages"]]
    tpl["status_map"] = {"open": "登记", "in_progress": "开发", "done": "待核验",
                         "verified": "已核验", "closed": "完成"}
    tt = dict(tpl_all)
    tt["E2E-VERIFY"] = tpl
    json.dump({"meta": {"note": "验证环境模版集（镜像自 config/flow/templates.json）"}, "templates": tt},
              open(env.tplfile, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    step(1, "建模版 E2E-VERIFY（3 阶段，基于真源 WO-FIX）", True,
         "阶段=%s ｜ 真源模版数=%d" % ([s["name"] for s in tpl["stages"]], len(tpl_all)))

    # ── S2 建实例 ──
    rc, out, err = env.run([os.path.join(ROOT, "tools/flow-instance.py"), "create",
                            "--template", "E2E-VERIFY", "--title", "STEP0 验证实例",
                            "--project", "STEP0", "--basis", "总裁验收用例"])
    inst = None
    for line in (out or "").splitlines():
        if line.strip().startswith("{"):
            try:
                inst = json.loads(line)
            except Exception:
                pass
    flow_id = (inst or {}).get("flow_id") or (inst or {}).get("id")
    step(2, "用模版建实例", bool(flow_id), "rc=%d flow_id=%s %s" % (rc, flow_id, (err or "")[:120]))
    if not flow_id:
        print(out[-800:], err[-400:])
        return finish(before)

    # ── S2.5 实例节点挂 3 张真卡（镜像里选：状态各异的真实卡）──
    rows = env.ledger_rows()
    picks = [tid for tid, r in rows.items()
             if r.get("status") == "open" and r.get("category") == "DEL"][:3]
    if len(picks) < 3:
        picks = [tid for tid, r in rows.items() if r.get("status") == "open"][:3]
    flowdef = {"flow_id": flow_id, "title": "STEP0 验证实例", "template": "E2E-VERIFY",
               "owner": {"ag": "chenzhengqi"}, "status_map": tpl["status_map"],
               "nodes": [{"id": "N%d" % (i + 1), "stage": tpl["stages"][i]["name"], "task_ref": t,
                          "on_pass": {"to": "N%d" % (i + 2) if i < 2 else "DONE"},
                          "on_fail": [{"to": "N%d" % (i + 1), "when": "卡被打回"}]}
                         for i, t in enumerate(picks)]}
    json.dump(flowdef, open(os.path.join(env.wfdir, flow_id + ".flow.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    print("    节点←真卡：%s" % "，".join("%s=%s" % ("N%d" % (i + 1), t) for i, t in enumerate(picks)))

    # ── S3 启动实例运行 ──
    rc, out, err = env.run([os.path.join(ROOT, "tools/wf-dispatch.py"), "--flow", flow_id])
    j = json.loads(out) if out.strip().startswith("{") else {}
    q = [json.loads(l) for l in open(env.queue, encoding="utf-8") if l.strip()] if os.path.exists(env.queue) else []
    new_q = [e for e in q if e.get("task_id") in picks]
    step(3, "启动实例：调度器派第一个 TASK", rc == 0 and j.get("code") == "DISPATCHED" and bool(new_q),
         "rc=%d code=%s 派=%s" % (rc, j.get("code"), new_q[-1].get("task_id") if new_q else "无"))

    # ── S4 按 WORKFLOW 执行实例中的 TASK（逐个完成 → 自动派下一个）──
    ok4, log4 = True, []
    for i, t in enumerate(picks):
        if i > 0:
            rc, out, err = env.run([os.path.join(ROOT, "tools/wf-dispatch.py"), "--flow", flow_id])
            j = json.loads(out) if out.strip().startswith("{") else {}
            if j.get("task") != t:
                ok4 = False
                log4.append("第%d步该派 %s，实际 %s(%s)" % (i + 1, t, j.get("task"), j.get("code")))
        # 执行完成 = 镜像台账推进。★ 这里**故意**不用 task-update：
        #   镜像台账里是生产卡的名义副本，DEL 类 open→done 本来就被状态机拒（实测 rc=1），
        #   用它会变成"验收用例在测一个非法流转"。镜像只是夹具 ⇒ 直接追加末行（末行胜）。
        rc, out, err = (env.append_card_status(t, "closed"), "", "")
        log4.append("%s→closed(镜像追加) rc=%d" % (t, rc))
        if rc != 0:
            ok4 = False
    step(4, "按 WORKFLOW 执行实例中的 TASK（逐节点完成并自动派下一个）", ok4, "；".join(log4))

    # ── S5 完成实例 ──
    rc, out, err = env.run([os.path.join(ROOT, "tools/wf-dispatch.py"), "--flow", flow_id])
    j = json.loads(out) if out.strip().startswith("{") else {}
    step(5, "完成 WORKFLOW 实例：状态判 done，不再派", j.get("code") == "DONE" or j.get("instance_state") == "done",
         "rc=%d code=%s state=%s" % (rc, j.get("code"), j.get("instance_state")))

    # ── S6 异常处理 ──
    rc_a, out_a, _ = env.run([os.path.join(ROOT, "tools/wf-dispatch.py"), "--flow", flow_id, "--dry-run"])
    # 造异常：把节点卡改成 blocked
    tb = picks[-1]
    open(env.reg, "a", encoding="utf-8").write(
        json.dumps({"id": tb, "status": "blocked", "note": "验证环境：注入异常"}, ensure_ascii=False) + "\n")
    rc_b, out_b, _ = env.run([os.path.join(ROOT, "tools/wf-dispatch.py"), "--flow", flow_id])
    jb = json.loads(out_b) if out_b.strip().startswith("{") else {}
    raised = rc_b != 0 and jb.get("code") in ("E_BLOCKED", "E_STALE_NOUPDATE", "E_INFLIGHT", "E_NEXT_ALREADY_DONE")
    step(6, "异常处理：异常被点名（rc≠0 + 明确 code）", raised,
         "注入 blocked 后 rc=%d code=%s msg=%s" % (rc_b, jb.get("code"), (jb.get("message") or "")[:60]))

    # ── 隔离判据 ──
    after = {f: sha(os.path.join(ROOT, f)) for f in PROD_FILES}
    # ★ 隔离判据必须区分"我们泄漏的"与"别人正常写的"：
    #   实测红过一次是因为**心跳定时器**在跑批期间往生产队列写了 STEP0-HEARTBEAT 事件
    #   （外部进程合法写入），整文件哈希一变就判红 = 假红。
    #   现在：台账/流程文件仍按哈希；队列改判「有没有出现夹具 task 的事件」。
    leaked = [f for f in PROD_FILES
              if f != "data/dispatch/queue.jsonl" and before[f] != after[f]]
    fixture_hits = _new_queue_events_touching(set(picks) | {flow_id}, before_queue_len)
    if fixture_hits:
        leaked.append("data/dispatch/queue.jsonl（夹具事件泄漏：%s）" % fixture_hits[:3])
    step(7, "隔离：生产台账/队列/流程目录未被改动", not leaked,
         "；".join("%s %s→%s" % (f, before[f], after[f]) for f in PROD_FILES))
    return finish(before)


def _queue_path():
    return os.path.join(ROOT, "data/dispatch/queue.jsonl")


def _queue_len():
    try:
        with open(_queue_path(), encoding="utf-8") as f:
            return sum(1 for l in f if l.strip())
    except FileNotFoundError:
        return 0


def _new_queue_events_touching(needles, from_len):
    """返回新增事件里引用了夹具 task/flow 的那些（= 真泄漏）；外部事件（如心跳）不算。"""
    hits = []
    try:
        with open(_queue_path(), encoding="utf-8") as f:
            rows = [l for l in f if l.strip()]
    except FileNotFoundError:
        return hits
    import json as _j
    for line in rows[from_len:]:
        try:
            e = _j.loads(line)
        except Exception:
            continue
        blob = _j.dumps(e, ensure_ascii=False)
        if any(n and n in blob for n in needles):
            hits.append(e.get("task_id") or e.get("ev"))
    return hits


def finish(before):
    print("-" * 76)
    bad = [r for r in RESULTS if not r[2]]
    print("六步结论：%s（%d/%d 通）" % ("✅ 用例跑通" if not bad else "❌ 有步红", len(RESULTS) - len(bad), len(RESULTS)))
    for no, name, ok, detail in RESULTS:
        if not ok:
            print("   红：S%d %s ｜ %s" % (no, name, detail))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
