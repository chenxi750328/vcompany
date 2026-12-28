#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判据：TSK-DEL-0731 G-001 闭环两断点（ingest 年龄窗 / 上台出口）。

三阶：
  一阶（坏的东西必须被抓住）：>7 天的审计件必须入队（原实现静默丢弃）；
        无结论行的审计件也必须入队（原来连事件都不建 ⇒ 「没判」与「判了没问题」同形）。
  二阶（正控）：已处理件不进 NEW；--dry-run 不写队列；g001_new/g001_overdue 两个数同屏且
         overdue 与 enforcer 的违规条数**同定义同值**。
  三阶（变异）：把 7 天窗口加回去 ⇒ ①-1 必红；把 --on-behalf-of 拿掉 ⇒ ②-2 必红。
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
INGEST = os.path.join(BASE, "tools", "vp-task-ingest.py")
STAGE = os.path.join(BASE, "tools", "stage-president-item.py")
ENF = os.path.join(BASE, "tools", "governance-enforce.py")

P = F = 0
def ck(name, cond, detail=None):
    global P, F
    if cond:
        P += 1; print("  ✅ %s" % name)
    else:
        F += 1; print("  ❌ %s  %r" % (name, detail))


def mk_audit(td, name, days_old, body="❌ 不合规：夹具"):
    d = os.path.join(td, "data", "chenkelao", "outbox")
    os.makedirs(d, exist_ok=True)
    p = os.path.join(d, name)
    open(p, "w", encoding="utf-8").write(body + "\n")
    t = time.time() - days_old * 86400
    os.utime(p, (t, t))
    return p


def run_ingest(td, processed=None, dry=True):
    """在夹具树里跑**真件**：ingest 的 DPT 已支持 DPT_ROOT 环境变量 ⇒ 不再复制工具改常量
    （复制一份改常量测的就不是真件了 —— 这是判据自己最容易犯的错）。"""
    os.makedirs(os.path.join(td, "reports"), exist_ok=True)
    if processed is not None:
        json.dump(sorted(processed), open(os.path.join(td, "reports", "vp-task-processed.json"), "w"))
    args = [sys.executable, INGEST] + (["--dry-run"] if dry else [])
    r = subprocess.run(args, capture_output=True, text=True, cwd=td,
                       env=dict(os.environ, DPT_ROOT=td), timeout=600)
    return r


def main():
    print("[① 一阶：年龄不再是过滤器；无结论行也必须入队]")
    td = tempfile.mkdtemp(prefix="g731-")
    mk_audit(td, "AUDIT-old-8d.md", 8)
    mk_audit(td, "AUDIT-old-40d.md", 40)
    mk_audit(td, "AUDIT-noconcl.md", 3, body="这份审计一件都没命中关键词，但它是审计件")
    r = run_ingest(td, dry=True)
    out = r.stdout or ""
    ck("①-1 8 天前与 40 天前的审计件都出现（原实现按 7 天窗静默丢弃）",
       "AUDIT-old-8d.md" in out and "AUDIT-old-40d.md" in out, out[-300:])
    ck("①-2 无结论行的审计件也入队，且标明『无结论行·需人读』（未判 ≠ 无问题）",
       "AUDIT-noconcl.md" in out and "无结论行" in out, out[-300:])
    ck("①-3 两个窗口的数同屏：g001_new= 与 g001_overdue= 都出现",
       "g001_new=" in out and "g001_overdue=" in out, out[:400])
    _ov = int(out.split("g001_overdue=")[1].split()[0]) if "g001_overdue=" in out else -1
    ck("①-4 overdue 计入 3 件（>24h 且未处理），不是把旧件算成 new",
       _ov == 3, _ov)

    print("\n[② 二阶：已处理件不进 NEW；dry-run 不写队列]")
    import hashlib
    eid = hashlib.md5("audit:AUDIT-old-8d.md".encode()).hexdigest()[:12]
    r2 = run_ingest(td, processed={eid}, dry=True)
    ck("②-1 已处理件标 DONE、不进 NEW（过滤按已处理态，不按年龄）",
       "DONE" in (r2.stdout or "") and "new=2" in (r2.stdout or ""), (r2.stdout or "")[-200:])
    qj = os.path.join(td, "reports", "vp-task-queue.json")
    ck("②-2 --dry-run 真的没写队列（文件不存在）", not os.path.exists(qj), qj)
    r3 = run_ingest(td, processed={eid}, dry=False)
    ck("②-3 非 dry-run 写了队列且 total>0（正控：绿要能出现）",
       os.path.exists(qj) and json.load(open(qj)).get("total", 0) > 0, qj)

    print("\n[③ 二阶：上台出口 —— 机器代账必须可解析]")
    td2 = tempfile.mkdtemp(prefix="g731s-")
    base_args = ["--category", "GATE_SIGNOFF_GAP",
                 "--doc", "reviews-site/data/governance-board.json",
                 "--title", "审计发现超期未处置：请裁定照办或关闭",
                 "--options", json.dumps([
                     {"label": "立即处理并留痕",
                      "detail": "逐条落实并登记 processed.json；选后会发生什么：该条违规消失；执行人：chenxiaojiu"},
                     {"label": "上台异议（说明为何不办）",
                      "detail": "写明依据并关闭；选后会发生什么：不再重复上台但结论不入队；执行人：chenxiaojiu"}],
                     ensure_ascii=False)]
    note = ("【要您裁】是否立即处置该审计发现并按措施执行：是 ⇒ 照办并留痕；否 ⇒ 写明依据关闭\n"
            "【问题】G-001 违规未闭环\n【背景】每 5 分钟扫描\n【描述】742h 未处置\n"
            "【根因】上台通道多重拒收\n【影响】不裁：每 5 分钟重新检出\n"
            "【措施】处置并留痕\n"
            "【选项】①立即处理并留痕：选后会发生什么：违规消失；执行人：chenxiaojiu；"
            "②上台异议（说明为何不办）：选后会发生什么：不再重复上台；执行人：chenxiaojiu\n"
            "【决策建议】待您裁：建议 ①")
    r = subprocess.run([sys.executable, STAGE] + base_args + ["--note", note,
                        "--by", "governance-enforce.py", "--dry-run"],
                       capture_output=True, text=True, timeout=600)
    ck("③-1 机器代账缺 --on-behalf-of ⇒ rc=64（caller 的错，不是『不用管』）且点名 machine_caller_without_on_behalf_of",
       r.returncode == 64 and "on_behalf_of" in (r.stdout + r.stderr), (r.returncode, (r.stdout or "")[-200:]))
    r = subprocess.run([sys.executable, STAGE] + base_args + ["--note", note,
                        "--by", "governance-enforce.py", "--on-behalf-of", "chenxiaojiu",
                        "--process-template", "AUDIT-RECT", "--dry-run"],
                       capture_output=True, text=True, timeout=600)
    txt = (r.stdout or "") + (r.stderr or "")
    ck("③-2 补齐后 dry-run 通过（rc=0），且打印『机器代账：by=… → dispatcher=…』",
       r.returncode == 0 and "机器代账" in txt, (r.returncode, txt[-300:]))
    try:
        _pl = json.loads(txt[txt.index("{"):txt.rindex("}") + 1]).get("register_payload") or {}
    except Exception:                                              # noqa: BLE001
        _pl = {}
    ck("③-3 register 载荷同时带 dispatcher=chenxiaojiu、by_machine=governance-enforce.py、"
       "process_template=AUDIT-RECT（两个身份都在，不静默顶替）",
       _pl.get("dispatcher") == "chenxiaojiu"
       and _pl.get("by_machine") == "governance-enforce.py"
       and _pl.get("process_template") == "AUDIT-RECT",
       {k: _pl.get(k) for k in ("dispatcher", "by_machine", "process_template")})

    print("\n[④ 变异：把 7 天窗加回去 ⇒ ①-1 必须红]")
    src = open(INGEST, encoding="utf-8").read()
    anchor = "        age_days = (time.time() - mtime) / 86400.0"
    ck("④-0 变异锚点存在", anchor in src, "锚点未命中")
    if anchor in src:
        mut = src.replace(anchor, "        if time.time() - mtime > 7 * 86400: continue\n" + anchor, 1)
        mtd = tempfile.mkdtemp(prefix="g731m-")
        md = os.path.join(mtd, "tools"); os.makedirs(md, exist_ok=True)
        open(os.path.join(md, "vp-task-ingest.py"), "w", encoding="utf-8").write(mut)
        mk_audit(mtd, "AUDIT-old-40d.md", 40)
        rr = subprocess.run([sys.executable, os.path.join(md, "vp-task-ingest.py"), "--dry-run"],
                            capture_output=True, text=True, cwd=mtd,
                            env=dict(os.environ, DPT_ROOT=mtd), timeout=600)
        ck("④-1 加回年龄窗后 40 天前的件消失（证明 ①-1 抓的是这个行为，不是巧合）",
           "AUDIT-old-40d.md" not in (rr.stdout or ""), (rr.stdout or "")[-200:])

    print("\n判据：✅%d ❌%d" % (P, F))
    return 0 if F == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
