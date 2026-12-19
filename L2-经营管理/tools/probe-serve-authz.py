#!/usr/bin/env python3
"""8300 写型 API 鉴权探针（总裁裁 A：强制身份头 + 前端令牌）。
三段验收：
  A 无头/伪 token → 期望 403
  B 已登记 AG 会话头（DSH_SESSION_ID 或 --session）→ R1 接口期望 非403；R2 接口期望 403；总裁专属期望 403
  C 正确 token（读 ~/.config/cog/web-token，不回显）→ 总裁专属期望 非403
用法: python3 tools/probe-serve-authz.py [--base http://127.0.0.1:8300] [--session sid]
退出码：0 全 PASS / 1 有 FAIL
"""
import json, os, sys, urllib.error, urllib.request

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

ap = _UP()
ap.add_argument("--base", default="http://127.0.0.1:8300")
ap.add_argument("--session", default=os.environ.get("DSH_SESSION_ID", ""))
a = ap.parse_args()
TOKEN = ""
try:
    TOKEN = open(os.path.expanduser("~/.config/cog/web-token"), encoding="utf-8").read().strip()
except Exception:
    pass

def req(path, body, headers, method="POST"):
    r = urllib.request.Request(a.base + path, data=json.dumps(body).encode(),
                               headers={"Content-Type": "application/json", **headers}, method=method)
    try:
        with urllib.request.urlopen(r, timeout=6) as x:
            return x.status, x.read(300).decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read(300).decode("utf-8", "replace")
    except Exception as e:
        return -1, str(e)[:120]

fails = []
def check(name, got, want):
    ok = got in want if isinstance(want, (set, tuple, list)) else got == want
    print(("PASS" if ok else "FAIL"), name, "→", got)
    if not ok:
        fails.append(name)

R1 = "/api/annotations"
R2 = "/api/board/entries"
PRES = "/api/verdicts"
CCB = "/api/ccb/approval"
body = {"doc": "probe://authz", "text": "probe"}

# A 无头 / 伪 token
c, _ = req(R1, body, {}); check("A1 无头 R1", c, 403)
c, _ = req(R1, body, {"X-Cog-Token": "deadbeef"}); check("A2 伪 token R1", c, 403)

# B 已登记 AG 会话
if not a.session:
    print("SKIP B: 无 DSH_SESSION_ID/--session")
else:
    h = {"X-DSH-Session-Id": a.session}
    # 用"校验失败但已过鉴权"的请求证明放行，避免往生产批注台账写 probe 行
    c, _ = req("/api/closes", {}, h); check("B1 AG R1 放行(非403)", c, {200, 201, 400})
    c, _ = req(R2, {"x": 1}, h); check("B2 AG R2 拒绝", c, 403)
    c, _ = req(PRES, {"doc": "probe://authz", "decision": "GO", "by": "陈正飞"}, h); check("B3 AG 总裁专属拒绝", c, 403)
    c, _ = req(R1, {"doc": "probe://authz", "text": "p", "proposer": "总裁"}, h); check("B4 AG 自报总裁拒绝(403)", c, 403)
    c, _ = req(CCB, {"x": 1}, h); check("B5 AG ccb/approval 拒绝", c, 403)

# C 正确 token（仅验总裁专属放行；不落业务数据：用无效 body 期望 400/201 均可但不作为放行证据）
if not TOKEN:
    print("SKIP C: 无 token 文件")
else:
    # 同上：{} 触发校验失败（400），证明鉴权已过，不写 verdicts 台账
    c, t = req(PRES, {}, {"X-Cog-Token": TOKEN})
    check("C1 token 总裁专属放行(非403)", c, {200, 201, 400})
    c, t = req(CCB, {"x": 1}, {"X-Cog-Token": TOKEN})
    check("C2 token ccb/approval 放行(非403)", c, {200, 201, 400})

# D 正例：真 VP 主会话 R2 应放行；DP/QWFN2 R2 应拒
try:
    import json as _json
    _clones = {c.get("clone_id"): c.get("sid_current") for c in _json.load(open("/home/cx/dptest/config/agnet/clones.json", encoding="utf-8")).get("clones") or []}
except Exception:
    _clones = {}
def _sid(cid): return _clones.get(cid) or ""
vp, dp, ap = _sid("main"), _sid("DP"), _sid("QWFN2")
if vp:
    c, _ = req(R2, {"x": 1}, {"X-DSH-Session-Id": vp}); check("D1 VP 主会话 R2 放行(非403)", c, {200, 201, 400, 204})
    c, _ = req("/api/closes/bulk", {"items": []}, {"X-DSH-Session-Id": vp}); check("D2 VP 主会话 closes/bulk 放行(非403)", c, {200, 201, 400, 204})
else:
    print("SKIP D1/D2: no main sid")
if dp:
    c, _ = req(R2, {"x": 1}, {"X-DSH-Session-Id": dp}); check("D3 DP(CTO) R2 拒绝", c, 403)
else:
    print("SKIP D3: no DP sid")
if ap:
    c, _ = req(R2, {"x": 1}, {"X-DSH-Session-Id": ap}); check("D4 QWFN2(AP) R2 拒绝", c, 403)
else:
    print("SKIP D4: no QWFN2 sid")

# E 写型新增路由：PUT/PATCH/DELETE 必须过 _authz_check
def req2(path, body, headers, method):
    return req(path, body, headers, method=method)
c, _ = req2("/api/board/entries/__probe_0372__", {"ref": {"source": "probe", "key": "__probe_0372__"}, "title": "x"}, {}, "PUT")
check("E1 匿名 PUT board → 403", c, 403)
c, _ = req2("/api/board/entries/__probe_0372__", {}, {}, "DELETE")
check("E2 匿名 DELETE board → 403", c, 403)
c, _ = req2("/api/requirement-board/requirements/__probe_none__", {"by": "x", "base_rev": "1", "patch": {"title": "x"}}, {}, "PATCH")
check("E3 匿名 PATCH requirement → 403", c, 403)
if TOKEN:
    c, _ = req2("/api/board/entries/__probe_0372__", {"ref": {"source": "probe", "key": "__probe_0372__"}, "title": "probe token"}, {"X-Cog-Token": TOKEN}, "PUT")
    check("E4 token PUT board 放行(非403)", c, {200, 201, 400})
if vp:
    c, _ = req2("/api/board/entries/__probe_0372__", {"ref": {"source": "probe", "key": "__probe_0372__"}, "title": "probe vp"}, {"X-DSH-Session-Id": vp}, "PUT")
    check("E5 VP 主会话 PUT board 放行(非403)", c, {200, 201, 400})
if dp:
    c, _ = req2("/api/board/entries/__probe_0372__", {"ref": {"source": "probe", "key": "__probe_0372__"}, "title": "probe dp"}, {"X-DSH-Session-Id": dp}, "PUT")
    check("E6 DP(CTO) PUT board → 403", c, 403)

print("RESULT:", "PASS" if not fails else f"FAIL {fails}")
sys.exit(0 if not fails else 1)
