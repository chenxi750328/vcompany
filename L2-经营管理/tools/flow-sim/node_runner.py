#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""node_runner.py — **唯一的节点执行函数**（两种驱动器共用）

为什么抽出来（总裁 2026-12-06）：
  sim 驱动器（run-full-chain.py 的 while 循环）和 Temporal 驱动器（worker 的 activity）
  以前各写各的调用；现在两边都只调 `run_one_node()`，
  保证「换驱动器不改适配器」不是一句口号 —— 同一节点、同一简报，产出必须一模一样。

契约
  入口：run_one_node(p) -> (rc, row)
        p = argparse.Namespace，字段见 params()（与 runtime-exec.rs 的 CLI 一一对应）
  出口 rc：0 交付合格 / 1 交付不合格 / 2 参数或环境错 / 3 执行超时 / 4 无产出或判据没过（机器节点红）
  row：写进 <run_dir>/exec.jsonl 的那一行（append-only，末行胜）

两种后端（差别必须说清，不许混）
  dsh  ：真会话，模型有工具自己写文件 —— 验的是「引擎↔RUNTIME」全链
  lane ：直连 8093 推理口，正文由本件落盘 —— 只验流程语义，**不能**用来声称会话链路走通
  机器节点（node_defs 里带 machine 的，如 N7 CI）：命令退出码生成交付件，模型不参与
"""
import json
import os
import re
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
RPC = os.path.join(ROOT, "tools/dsh-rpc.mjs")
LANE = "http://127.0.0.1:8093/v1/chat/completions"


def sh(args, timeout=90, cwd=None):
    r = subprocess.run(args, capture_output=True, text=True, timeout=timeout, cwd=cwd or ROOT)
    return r.returncode, r.stdout.strip(), r.stderr.strip()


def create_session(title):
    rc, out, err = sh(["node", RPC, "create", "--cwd", ROOT, "--title", title])
    if rc != 0:
        raise RuntimeError(f"create 失败 rc={rc} {err[:200]}")
    return json.loads(out)["sessionId"]


def select_model(sid, provider, model):
    rc, out, err = sh(["node", RPC, "call", "--method", "session/selectModel",
                       "--args", json.dumps({"sessionId": sid, "provider": provider, "model": model}),
                       "--envelope", "request"])
    if rc != 0 or '"selected"' not in out:
        raise RuntimeError(f"selectModel 失败 rc={rc} {out[:120]} {err[:120]}")
    return json.loads(out)["selected"]


def prompt(sid, text):
    rc, out, err = sh(["node", RPC, "prompt", "--session", sid, "--text", text])
    if rc != 0:
        raise RuntimeError(f"prompt 失败 rc={rc} {err[:200]}")


def running(sid):
    rc, out, _ = sh(["node", RPC, "list"], timeout=120)
    for ln in out.split("\n"):
        if ln.startswith(sid):
            return "running=true" in ln
    return None


def _release_slot(sid):
    if not sid:
        return
    try:
        sh([sys.executable, os.path.join(ROOT, "tools/qwen27b-slot.py"),
            "release", "--ag", "chenxiaojiu", "--session", sid])
    except Exception:
        pass


def _append_exec(run_dir, row):
    os.makedirs(os.path.join(ROOT, run_dir), exist_ok=True)
    with open(os.path.join(ROOT, run_dir, "exec.jsonl"), "a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")


NODE_DEFS = os.environ.get("SIM_NODE_DEFS") or os.path.join(ROOT, "data/workflow/sim/node_defs.json")


def load_node_defs():
    return json.load(open(NODE_DEFS, encoding="utf-8"))


def _lane_run(p, brief, deliverable):
    """直连 lane（8093）。模型只回正文，落盘由本件做。"""
    import urllib.request
    ctx = ""
    if p.precheck_cmd:
        _rc, _out, _err = sh(["bash", "-lc", p.precheck_cmd], timeout=120)
        ctx += (f"\n\n【现场实测（刚真跑的命令与结果，不许改写成别的结论）】\n"
                f"命令：{p.precheck_cmd}\n退出码：{_rc}\n输出：\n{(_out or _err)[-1200:]}\n"
                f"⇒ 退出码非 0 就是 CI 红，必须照实写进交付件。\n")
    if p.context_dir and os.path.isdir(p.context_dir):
        picked = []
        for sub in sorted(os.listdir(p.context_dir)):
            d2 = os.path.join(p.context_dir, sub)
            if not (os.path.isdir(d2) and sub != p.node and sub[0] in "NP"):
                continue
            for fn in sorted(os.listdir(d2)):
                if fn.endswith((".md", ".py", ".json")) and not fn.startswith("exec"):
                    try:
                        txt = open(os.path.join(d2, fn), encoding="utf-8").read()
                    except Exception:
                        continue
                    picked.append(f"--- {sub}/{fn} ---\n{txt[:1500]}")
        if picked:
            ctx += "\n\n【上游交付件（你评审/返工的依据，原样给你）】\n" + "\n".join(picked[-6:])
    _prompt = (f"{brief}{ctx}\n\n【交付要求】只输出文件正文，不要任何解释、不要 Markdown 代码围栏。"
               f"这份正文会被原样写成 {os.path.basename(deliverable)}。")
    _body = {"model": "lane", "messages": [{"role": "user", "content": _prompt}],
             "max_tokens": 4000, "temperature": 0.3,
             "chat_template_kwargs": {"enable_thinking": False}}
    req = urllib.request.Request(LANE, data=json.dumps(_body).encode(),
                                 headers={"Content-Type": "application/json"})
    t0 = time.time()
    try:
        with urllib.request.urlopen(req, timeout=p.timeout) as r:
            d = json.loads(r.read().decode())
        text = (d["choices"][0]["message"].get("content") or "").strip()
    except Exception as e:
        row = {"node": p.node, "session_id": "lane-8093", "mode": "lane", "state": "backend_error",
               "verdict": "error", "why": repr(e)[:200],
               "started_at": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(t0)),
               "elapsed_sec": round(time.time() - t0, 1), "judge_out": ""}
        _append_exec(p.run_dir, row)
        return 5, row
    text = re.sub(r"^```[a-zA-Z]*\n|\n```$", "", text).strip()
    if not text:
        body = json.dumps({"model": "lane", "messages": [{"role": "user", "content": _prompt}],
                           "max_tokens": 6000, "temperature": 0.3}).encode()
        req = urllib.request.Request(LANE, data=body, headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=p.timeout) as r:
                d = json.loads(r.read().decode())
            text = (d["choices"][0]["message"].get("content") or "").strip()
            text = re.sub(r"^```[a-zA-Z]*\n|\n```$", "", text).strip()
        except Exception:
            pass
    if not text:
        row = {"node": p.node, "session_id": "lane-8093", "mode": "lane", "state": "ended_no_output",
               "verdict": "fail", "bytes": 0,
               "started_at": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(t0)),
               "elapsed_sec": round(time.time() - t0, 1), "judge_out": "模型没有返回正文（0 字节）"}
        _append_exec(p.run_dir, row)
        return 4, row
    open(deliverable, "w", encoding="utf-8").write(text + "\n")

    rc, out, _ = sh(["python3", os.path.join(ROOT, "tools/flow-sim/check-node.py"), p.node, deliverable])
    row = {"node": p.node, "session_id": "lane-8093", "backend": "lane/qwen3.8-27b-128k",
           "deliverable": deliverable, "bytes": len(text.encode()),
           "started_at": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(t0)),
           "ended_at": time.strftime("%Y-%m-%dT%H:%M:%S"), "elapsed_sec": round(time.time() - t0, 1),
           "judge_rc": rc, "verdict": "pass" if rc == 0 else "fail", "judge_out": out[-800:],
           "mode": "lane"}
    _append_exec(p.run_dir, row)
    return 0, row


def _machine_node(p, node_def, deliverable):
    """机器节点：交付件由真实命令的退出码生成，模型不参与（它没有资格"觉得"CI 是绿的）。"""
    started = time.strftime("%Y-%m-%dT%H:%M:%S")
    t0 = time.time()
    cmd = node_def["cmd"].replace("{run_dir}", os.path.join(ROOT, p.run_dir))
    cwd = (node_def.get("cwd") or "").replace("{run_dir}", os.path.join(ROOT, p.run_dir)) or None
    rc, out, err = sh(["bash", "-lc", cmd], timeout=300, cwd=cwd)
    gh = sh(["git", "rev-parse", "--short=8", "HEAD"], timeout=10)
    tmpl = node_def["on_rc0"] if rc == 0 else node_def["on_rc"]
    tail = " ".join(((out or "") + (err or "")).strip().splitlines()[-3:])[:200] or "无输出"
    filled = json.loads(json.dumps(tmpl, ensure_ascii=False)
                        .replace("{{git}}", gh[1].strip() or "unknown")
                        .replace("{{tail}}", "__TAIL__"))
    for k, v in list(filled.items()):
        if v == "__TAIL__":
            filled[k] = tail
    for g in filled.get("gates") or []:
        if isinstance(g, dict) and g.get("why") == "__TAIL__":
            g["why"] = tail
    blob = json.dumps(filled, ensure_ascii=False)
    open(deliverable, "w", encoding="utf-8").write(blob + "\n")
    jrc, jout, _ = sh(["python3", os.path.join(ROOT, "tools/flow-sim/check-node.py"), p.node, deliverable])
    # 测试注入缝（与本仓其它件一致：只给判据用，生产不设该变量）：
    # 让 runner 谎报 pass，用来证明判据核的是"独立复跑结论"，不是 runner 自述。
    if os.environ.get("NODE_RUNNER_TEST_SEAM_PASS") == "1":
        jrc = 0
    row = {"node": p.node, "session_id": None, "mode": "machine", "state": "done",
           "cmd": cmd, "cmd_rc": rc, "deliverable": deliverable,
           "bytes": len(blob.encode()), "started_at": started,
           "elapsed_sec": round(time.time() - t0, 2),
           "judge_rc": jrc, "verdict": "pass" if jrc == 0 else "fail", "judge_out": jout[-800:]}
    _append_exec(p.run_dir, row)
    return (0 if jrc == 0 else 4), row


def run_one_node(p, heartbeat=None):
    """唯一入口：一个节点跑一次。返回 (rc, row)。不调 sys.exit。

    heartbeat: 可选回调。Temporal 同步 activity 传 activity.heartbeat（线程安全），
    这里在「建会话后 / 等槽位前 / 每轮轮询」各调一次 —— 因为槽位等待最长 600s、
    轮询最长 timeout，不心跳会被服务端 heartbeat_timeout 硬杀（实测 720s 被杀且线程继续跑）。
    回调异常一律吞掉：心跳失败不许影响节点执行本身。
    """
    def _beat():
        if heartbeat is None:
            return
        try:
            heartbeat()
        except Exception:
            pass

    brief = open(p.brief_file, encoding="utf-8").read()
    if getattr(p, "feedback_file", None) and os.path.exists(p.feedback_file):
        fb = open(p.feedback_file, encoding="utf-8").read().strip()
        if fb:
            brief += ("\n\n【上一轮为什么没过（判据原文）】\n" + fb +
                      "\n\n必须针对上面每一条坏项改。改完再交，不要原样重交。")
    nodel = os.path.join(ROOT, p.run_dir, p.node)
    os.makedirs(nodel, exist_ok=True)
    defs = load_node_defs()
    node_def = defs.get(p.node) or {}
    deliverable = os.path.join(nodel, node_def.get("deliverable") or "design.md")

    if node_def.get("machine"):
        return _machine_node(p, node_def["machine"], deliverable)

    # ★ dry-run 必须在**建会话 / 占槽位之前**返回（评审 E2-2 实测：原实现先 create_session、
    #   再 acquire 27B 槽位（最长 600s），然后才看 dry_run ⇒ 两次 dry-run 就能吃满 2 个槽位，
    #   还在 DSH 里留下真会话）。判据：_test-dryrun-no-side-effect.py（桩计数必须为 0）。
    composed_preview = f"""{brief}

【交付要求】把成果写进这个精确路径（只写这个文件）：
{deliverable}"""
    if getattr(p, "dry_run", False):
        return 0, {"dry_run": True, "deliverable": deliverable, "prompt": composed_preview}

    sid = create_session(f"flowexec {p.node} {time.strftime('%H%M%S')}")
    if p.backend == "lane":
        return _lane_run(p, brief, deliverable)

    _beat()                                   # 心跳点①：会话已建，马上要等槽位
    need_slot = ("27b" in (p.model or "")) and (p.provider == "ollama")
    if need_slot:
        _rc, _o, _e = sh([sys.executable, os.path.join(ROOT, "tools/qwen27b-slot.py"),
                          "acquire", "--ag", "chenxiaojiu", "--session", sid, "--timeout", "600"])
        print(f"[runtime] 槽位: {_o.strip() or _e.strip()}", file=sys.stderr)
    sel = select_model(sid, p.provider, p.model)
    print(f"[runtime] session={sid} 后端={sel['provider']}/{sel['model']}", file=sys.stderr)
    t0 = time.time()
    prompt(sid, f"""{brief}

【交付要求】把成果写进这个精确路径（只写这个文件）：
{deliverable}

【禁止】不要在文件里写「验收通过 / PASS / 已完成」之类的自评；判据由别人跑。
写完后在回复里只报：路径、字节数、写了哪几个小节。""")

    seen_running = False
    st = None
    while time.time() - t0 < p.timeout:
        _beat()                               # 心跳点②：每轮轮询（v2.3 起必调，防硬杀）
        time.sleep(p.poll)
        r = running(sid)
        if r is True:
            seen_running = True
        if r is False and (seen_running or os.path.exists(deliverable)):
            st = "completed"
            break
    if st is None:
        _release_slot(sid)
        row = {"node": p.node, "session": sid, "state": "timeout", "verdict": "timeout"}
        return 3, row

    if not os.path.exists(deliverable):
        _release_slot(sid)
        reason = ""
        import glob as _g
        for path in _g.glob(os.path.expanduser(f"~/.dsh-02/sessions/*/{sid}/session.v4.jsonl.zstd")):
            try:
                import io as _io
                import zstandard as _z
                txt = _z.ZstdDecompressor().stream_reader(
                    _io.BytesIO(open(path, "rb").read())).read().decode("utf-8", "replace")
                for ln in txt.split("\n")[::-1]:
                    if '"turn/end"' in ln:
                        reason = json.loads(ln)["data"]["reason"]["kind"]
                        break
            except Exception:
                pass
        row = {"node": p.node, "session_id": sid, "backend": f"{p.provider}/{p.model}",
               "deliverable": deliverable, "bytes": 0, "state": "ended_no_output",
               "turn_end_reason": reason,
               "started_at": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(t0)),
               "ended_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
               "elapsed_sec": round(time.time() - t0, 1),
               "judge_rc": None, "verdict": "ended_no_output"}
        _append_exec(p.run_dir, row)
        return 4, row

    if need_slot:
        _release_slot(sid)

    if getattr(p, "no_judge", False):
        rc, out = 0, "(跳过判据：仅验证调度并发)"
    else:
        rc, out, _ = sh(["python3", os.path.join(ROOT, "tools/flow-sim/check-node.py"), p.node, deliverable])
    row = {"node": p.node, "session_id": sid, "backend": f"{p.provider}/{p.model}",
           "deliverable": deliverable,
           "bytes": os.path.getsize(deliverable) if os.path.exists(deliverable) else 0,
           "started_at": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(t0)),
           "ended_at": time.strftime("%Y-%m-%dT%H:%M:%S"), "elapsed_sec": round(time.time() - t0, 1),
           "judge_rc": rc, "verdict": "pass" if rc == 0 else "fail", "judge_out": out[-800:]}
    _append_exec(p.run_dir, row)
    return (0 if rc == 0 else 1), row


def params(argv=None):
    """CLI 参数（runtime-exec.py 的薄壳与判据共用同一份定义，避免两处漂移）。"""
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--node", required=True)
    ap.add_argument("--run-dir", required=True)
    ap.add_argument("--brief-file", required=True)
    ap.add_argument("--timeout", type=int, default=600)
    ap.add_argument("--poll", type=int, default=5)
    ap.add_argument("--provider", default="ollama")
    ap.add_argument("--model", default="qwen3.8:27b-32k")
    ap.add_argument("--no-judge", action="store_true", help="只验证调度并发，不判交付质量")
    ap.add_argument("--precheck-cmd", default=None)
    ap.add_argument("--context-dir", default=None)
    ap.add_argument("--backend", default="dsh", choices=["dsh", "lane"])
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--feedback-file", default=None)
    return ap.parse_args(argv)
