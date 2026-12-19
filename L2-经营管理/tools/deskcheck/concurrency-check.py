#!/usr/bin/env python3
"""0344 并发一致性检查
模式1（默认，只读）：静态核对写路径是否有锁/乐观锁
模式2（--live --task <id>）：对指定任务并发两次裁决；仅允许 id 含 TEST 的任务
"""
import json, re, sys, threading, urllib.request

SRC = "/home/cx/dptest/reviews-site/serve.py"
out = {"engine": "concurrency-check/v1", "static": [], "live": None, "ok": True}
def st(n, ok, d=""):
    out["static"].append({"check": n, "ok": ok, "detail": d})
    if not ok: out["ok"] = False

src = open(SRC, encoding="utf-8").read()
# 定位 task-choice 处理函数
m = re.search(r"def _post_rule_from_task\(self, p=None\):(.*?)\n    def ", src, re.S)
body = m.group(1) if m else ""
st("能定位 task-choice 实现", bool(body), f"{len(body)} 字符")
st("task-choice 有 flock/文件锁", bool(re.search(r"flock|_flock_on|LOCK", body)), "读-改-写窗口需持锁")
st("task-choice 有乐观锁(rev/base_rev)", bool(re.search(r"base_rev|rev_check|if.*rev.*!=", body)), "无 rev 校验则后写赢")
st("task-choice 用原子替换", "os.replace" in body, "tmp+os.replace")
# 全局：其它写路径
st("pending-rulings 路径有 base_rev", bool(re.search(r"base_rev", src)), "已具备")
st("注册表写有跨进程锁", bool(re.search(r"\.task-registry\.lock|registry.*flock", src)), "若无则与 CLI 并发有覆盖风险")

if "--live" in sys.argv:
    tid = sys.argv[sys.argv.index("--task")+1] if "--task" in sys.argv else ""
    if "TEST" not in tid.upper():
        out["live"] = {"skipped": True, "reason": "拒绝在非 TEST 任务上做写测（红线：不改数据）"}
    else:
        def post(choice):
            _tok = ""
            try:
                _tok = open(os.path.expanduser("~/.config/cog/web-token"), encoding="utf-8").read().strip()
            except Exception:
                _tok = ""
            req = urllib.request.Request("http://127.0.0.1:8300/api/rulings/task-choice",
                data=json.dumps({"task_id": tid, "choice": choice, "by": "总裁", "note": "AP 并发自测"}).encode(),
                headers={"Content-Type": "application/json", **({"X-Cog-Token": _tok} if _tok else {})}, method="POST")
            try:
                with urllib.request.urlopen(req, timeout=10) as r: return r.status, r.read(200).decode()
            except Exception as e: return 0, str(e)[:120]
        res = []
        ths = [threading.Thread(target=lambda: res.append(post("A"))), threading.Thread(target=lambda: res.append(post("B")))]
        [t.start() for t in ths]; [t.join() for t in ths]
        # 统计该 id 的 decided 行数
        n_dec = 0
        for line in open("/home/cx/dptest/data/task-registry.jsonl", encoding="utf-8", errors="ignore"):
            line = line.strip()
            if not line: continue
            try: r = json.loads(line)
            except Exception: continue
            if (r.get("id") or r.get("task_id")) == tid and str((r.get("ruling") or {}).get("status")) == "decided":
                n_dec += 1
        out["live"] = {"responses": res, "decided_rows": n_dec,
                       "ok": n_dec <= 1, "note": "decided 行 >1 即说明两次都写成功（丢一致性）"}
        if n_dec > 1: out["ok"] = False
print(json.dumps(out, ensure_ascii=False, indent=1))
