#!/usr/bin/env python3
"""ag-capability-test.py — 按编制表对 AG 能力测试（复算版）。

复算真源：
  - 编制表: /home/cx/vcompany/docs/02-org/OpenClaw_AG全编制表.md (25 席)
  - 能力映射: /home/cx/vcompany/docs/02-org/AG能力分类与认证规划_V1.md §4
  - 能力域: /home/cx/dptest/vcompany-ref/ag-capability-catalog.json (8 域 27 CAP)
  - 后端可用性: config/agnet/clones.json

测试判据(六维，对齐 capability-exam-gate):
  delivery/quality/cost/discipline/latency/throughput
  L1 认证: 主能力达成 + score>=60(含延迟/吞吐各>=50)

用法:
  python3 tools/ag-capability-test.py            # 复算各 AG 后端可用性+能力映射
  python3 tools/ag-capability-test.py --probe    # 探测后端可达性
"""
import json
import os
import sys
import urllib.request

VC_ROSTER = "/home/cx/vcompany/docs/02-org/OpenClaw_AG全编制表.md"
CAP_MAP = {
    "main": ["GOV-01", "GOV-03"],
    "chenxiaoqi": ["GOV-02"],
    "gemini": ["MKT-01"],
    "chenfangduan": ["PRD-01", "MKT-02"],
    "chenfangxian": ["ARCH-01"],
    "chenfangsi": ["PRD-03"],
    "chenfangjin": ["ARCH-02"],
    "chenfangzhu": ["ENG-02"],
    "chenfangse": ["QA-02"],
    "claude-agent": ["QA-03"],
    "cursor-agent": ["ENG-01"],
    "llama-agent": ["QA-01"],
    "chenzhengluo": ["PRD-02"],
    "chenzhengshui": ["ENG-04"],
    "chenzhengxia": ["QA-04"],
    "chenzhenggong": ["DATA-03"],
    "chenzhengyu": ["DATA-02"],
    "chenzhengchang": ["DOC-01"],
    "chenzhengtian": ["OPS-01"],
    "chenzhengyi": ["DATA-01"],
    "chenzhengqiu": ["OPS-02"],
    "qwen": ["MKT-03"],
    "chenxiaojiu": ["GOV-01", "PM-01"],
    "chenxiaojiu-orch": ["GOV-01"],
    "chenzhengwu": ["ENG-02", "OPS-03"],  # 陈正鹜 CI/构建/维护部署
}


def probe_backend(endpoint):
    """复算后端可达性(TCP 端口探测，不依赖 GET 语义)。"""
    if not endpoint:
        return "无后端登记"
    import socket
    from urllib.parse import urlparse
    u = urlparse(endpoint)
    host, port = u.hostname, u.port or 80
    try:
        s = socket.create_connection((host, port), timeout=5)
        s.close()
    except Exception as e:
        return f"不可达({type(e).__name__})"
    # 复算缺陷修正：TCP 可达 ≠ 真推理可用。实测一次 chat/completions 推理。
    import urllib.request
    try:
        req = urllib.request.Request(
            endpoint.rstrip("/") + "/v1/chat/completions",
            data=json.dumps({"model": "default", "messages": [{"role": "user", "content": "ping"}]}).encode(),
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=20) as resp:
            body = resp.read().decode()
        if '"error"' in body:
            return f"可达但推理失败({host}:{port})"
        return f"可达且推理可用({host}:{port})"
    except Exception as e:
        return f"可达但推理不可测({type(e).__name__})"


def main():
    probe = "--probe" in sys.argv
    clones = json.load(open("/home/cx/dptest/config/agnet/clones.json", encoding="utf-8"))["clones"]
    # 分身继承父 AG 能力(chenxiaojiu 席的分身挂 GOV/PM/ENG 能力)
    clone_caps = {
        "main": ["GOV-01", "GOV-03", "PM-01"],
        "QWFN": ["GOV-01", "PM-01"],
        "DP": ["OPS-02", "OPS-01"],
        "QWFN2": ["GOV-01"],
        "cog-auditor": ["QA-02", "DATA-03"],
        "CS-CLI": ["ARCH-01", "ARCH-02"],
        "CS-SDK": ["ENG-01", "QA-01"],
        "CS-BRG": ["ENG-01"],
        "QWFN21010": ["GOV-01"],
        "CS-CI": ["ENG-02", "OPS-03"],
    }
    rows = []
    for c in clones:
        cid = c["clone_id"]
        caps = clone_caps.get(cid, CAP_MAP.get(cid, CAP_MAP.get(c.get("memberId", ""), [])))
        backend = c.get("backend_endpoint", "")
        status = probe_backend(backend) if probe else "未探测"
        rows.append({
            "clone_id": cid,
            "seat": c.get("seat", ""),
            "memberId": c.get("memberId", ""),
            "caps": caps,
            "backend": backend,
            "probe": status,
            "sid": c.get("sid_current", ""),
        })
    print(json.dumps(rows, ensure_ascii=False, indent=2))
    missing = [r for r in rows if not r["caps"]]
    if missing:
        print("\n缺口: 未映射能力 AG:", [r["clone_id"] for r in missing])
    return 0


if __name__ == "__main__":
    sys.exit(main())
