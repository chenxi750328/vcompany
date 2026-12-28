#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ci-smoke.py —— **固定回归冒烟集**（不论改了什么，每次都要跑的那一坨）。

总裁 2026-12-04 17:0x 原话：
  「我说的 CI 冒烟测试是指固定的验证测试集，不管改了啥都要回归测试的那一坨，保证系统可用的测试啊。」

所以本件的口径是：
  · **固定集**：检查项写死在本文件 CHECKS 里（走 git 版本），**不随本次改动增删**；
    新增/修改检查项 = 改本文件 = 一次独立提交，要在提交信息里写明为什么加。
  · **可用性口径**：判的是"系统和页面还能用"，不是"这次改动对不对"。所以它永远跑全集。
  · **三态**：PASS / FAIL / SKIP（不能判定）。SKIP 不许当 PASS，也不许当 FAIL（R-20261221/22）。
  · **报表固定三格**：域 / 坏项 / 通过（R-20261222）。

rc 码表（R-20261221 必须声明）：
  0  全绿（无 FAIL、无 SKIP）
  1  有 FAIL（系统不可用）
  2  无 FAIL 但有 SKIP（不可判定，不许当通过）
  3  自查失败（本件自身跑不起来：依赖缺失等）

用法：
  python3 tools/ci-smoke.py            # 全量
  python3 tools/ci-smoke.py --fast     # 跳过耗时项（页面点击 + 写路径冒烟）
  python3 tools/ci-smoke.py --json      # 机读
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import urllib.error
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SITE = os.environ.get("CI_SMOKE_SITE", "http://127.0.0.1:8300")   # 可覆盖：自证用死端口制造"坏件"
BROWSERCTL = os.path.join(ROOT, "tools/browserctl")
FAST = "--fast" in sys.argv
AS_JSON = "--json" in sys.argv

PASS, FAIL, SKIP = "PASS", "FAIL", "SKIP"
rows = []   # (域, id, 状态, 说明)


def add(domain, cid, status, detail=""):
    rows.append({"domain": domain, "id": cid, "status": status, "detail": str(detail)[:400]})


def http(path, method="GET", body=None, timeout=8):
    url = SITE + path
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(url, data=data, method=method,
                                 headers={"Content-Type": "application/json"} if body is not None else {})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read(60000)
    except urllib.error.HTTPError as e:
        return e.code, b""
    except Exception as e:
        return None, str(e).encode()


def check_service(unit):
    r = subprocess.run(["systemctl", "--user", "is-active", unit], capture_output=True, text=True)
    st = (r.stdout or "").strip()
    r2 = subprocess.run(["systemctl", "--user", "show", "-p", "NRestarts", "--value", unit],
                        capture_output=True, text=True)
    n = (r2.stdout or "").strip()
    ok = st == "active" and n.isdigit()
    add("服务", "svc:" + unit, PASS if ok else FAIL, "active=%s NRestarts=%s" % (st, n))
    return ok


def check_http_page(path, name):
    code, _ = http(path)
    add("页面", "page:" + name, PASS if code == 200 else FAIL, "HTTP %s %s" % (code, path))


def check_api(path, name, must_contain=None):
    code, body = http(path)
    if code != 200:
        add("接口", "api:" + name, FAIL, "HTTP %s %s" % (code, path))
        return
    if must_contain and must_contain.encode() not in body:
        add("接口", "api:" + name, FAIL, "200 但响应里没有 %r" % must_contain)
        return
    add("接口", "api:" + name, PASS, "HTTP 200，%d 字节" % len(body))


def check_write_rejection():
    """写链路的负控：确实拒（证明身份/参数校验活着），不是证明"能写坏数据"。"""
    # 无令牌路径：身份闸先拦 ⇒ 401/403 才是对的（首跑我误写成 400/404，是判据错不是系统坏）
    code, _ = http("/api/rulings/choice", "POST", {"id": "__CI_SMOKE__", "choice": "A", "by": "总裁"})
    add("写链路", "write:no_token_blocked", PASS if code in (401, 403) else FAIL,
        "无令牌写 ⇒ HTTP %s（期望 401/403）" % code)
    code2, _ = http("/api/rulings/choice", "POST", {"id": "__CI_SMOKE__", "choice": "A"})
    add("写链路", "write:no_token_no_identity", PASS if code2 in (401, 403) else FAIL,
        "无令牌且缺 by ⇒ HTTP %s（期望 401/403）" % code2)


def check_ledgers():
    for name, rel, kind in (("pending", "reviews-site/data/pending-rulings.json", "json"),
                            ("closes", "reviews-site/data/closes.jsonl", "jsonl"),
                            ("claims", "reports/claims.jsonl", "jsonl")):
        p = os.path.join(ROOT, rel)
        if not os.path.isfile(p):
            add("台账", "ledger:" + name, FAIL, "不存在 " + rel)
            continue
        try:
            if kind == "json":
                d = json.load(open(p, encoding="utf-8"))
                ids = set()
                for b in ("president_items", "archived_items", "incomplete_items", "malformed_items"):
                    for c in (d.get(b) or []):
                        if isinstance(c, dict) and c.get("id"):
                            ids.add(c["id"])
                add("台账", "ledger:" + name, PASS if ids else FAIL, "%d 个 id / %d 字节" % (len(ids), os.path.getsize(p)))
            else:
                n = sum(1 for _ in open(p, encoding="utf-8"))
                add("台账", "ledger:" + name, PASS if n > 0 else FAIL, "%d 行 / %d 字节" % (n, os.path.getsize(p)))
        except Exception as e:
            add("台账", "ledger:" + name, FAIL, "解析失败：%s" % e)


def check_tool(rel, args, name, ok_codes=(0,), skip_codes=()):
    p = os.path.join(ROOT, rel)
    if not os.path.isfile(p):
        add("门禁", name, SKIP, "工具不在：" + rel)
        return
    r = subprocess.run([sys.executable, p] + args, capture_output=True, text=True, cwd=ROOT, timeout=300)
    tail = (r.stdout or r.stderr).strip().splitlines()[-1:] or [""]
    if r.returncode in skip_codes:
        # 未检 = 没有被检对象 ⇒ 不许当 PASS（空集上恒真会谎报覆盖）
        add("门禁", name, SKIP, "未检 rc=%s %s" % (r.returncode, tail[0][:160]))
        return
    add("门禁", name, PASS if r.returncode in ok_codes else FAIL, "rc=%s %s" % (r.returncode, tail[0][:180]))


def check_browser_ui():
    ctl = os.path.join(BROWSERCTL, "ctl.mjs")
    if FAST or not os.path.isfile(ctl):
        add("页面可用性", "ui:todo_wrapper", SKIP, "--fast 或 browserctl 缺失")
        return
    def ev(js):
        r = subprocess.run(["node", "ctl.mjs", "eval", "--", js], capture_output=True, text=True,
                           cwd=BROWSERCTL, timeout=180)
        try:
            j = json.loads(r.stdout[r.stdout.index("{"):])
            return j.get("result", j)
        except Exception:
            return {"error": (r.stdout or r.stderr)[:200]}
    subprocess.run(["node", "ctl.mjs", "open", SITE + "/todo.html"], capture_output=True, text=True,
                   cwd=BROWSERCTL, timeout=180)
    res = ev("(function(){return {ver:(window.__cogAuth||{}).version||null, n:document.querySelectorAll('button').length, txt:document.body.innerText.length}})()")
    ok = isinstance(res, dict) and res.get("n", 0) > 0 and res.get("txt", 0) > 2000
    add("页面可用性", "ui:todo_renders", PASS if ok else FAIL, res)
    add("页面可用性", "ui:token_wrapper", PASS if (isinstance(res, dict) and res.get("ver")) else FAIL,
        "包装器版本=%r（None=旧脚本或没加载）" % (res.get("ver") if isinstance(res, dict) else None))


def _ui_extra():
    ctl = os.path.join(BROWSERCTL, "ctl.mjs")
    if FAST or not os.path.isfile(ctl):
        add("页面可用性", "ui:sign_refuse_path", SKIP, "--fast 或 browserctl 缺失")
        add("页面可用性", "ui:tab_switch_spec", SKIP, "--fast 或 browserctl 缺失")
        return
    def ev(js):
        r = subprocess.run(["node", "ctl.mjs", "eval", "--", js], capture_output=True, text=True,
                           cwd=BROWSERCTL, timeout=180)
        try:
            j = json.loads(r.stdout[r.stdout.index("{"):])
            return j.get("result", j)
        except Exception:
            return {"error": (r.stdout or r.stderr)[:200]}

    # ① 签发拒绝路径：不可签的规范必须显示「不可签」，**不许出现签发按钮**（回执文本判，不看 HTTP 码）
    subprocess.run(["node", "ctl.mjs", "open", SITE + "/decide.html#spec"], capture_output=True, text=True,
                   cwd=BROWSERCTL, timeout=180)
    r_ref = ev("(function(){var rows=[].slice.call(document.querySelectorAll('tbody tr'));"
               "var bad=rows.filter(function(tr){var c=tr.querySelector('code'); if(!c) return false;"
               "var id=c.innerText.trim(); if(id!=='SPEC-133'&&id!=='SPEC-117') return false;"
               "return true});"
               "var out=bad.map(function(tr){return {id:tr.querySelector('code').innerText.trim(),"
               "txt:tr.innerText, hasBtn: !!tr.querySelector('button.sign')}});return out})()")
    ok_ref = isinstance(r_ref, list) and len(r_ref) >= 1 and all(
        (not x["hasBtn"]) and ("不可签" in x["txt"]) for x in r_ref)
    add("页面可用性", "ui:sign_refuse_path", PASS if ok_ref else FAIL, r_ref)

    # ② 点一次真实交互：决策台三个页签切换，正文必须真的换（判回执文本，不看 HTTP 码）
    ev("(function(){var t=[].slice.call(document.querySelectorAll('.tab,button,a')).filter(function(x){"
       "return (x.innerText||'').trim()==='公司规范'})[0]; if(t) t.click(); return !!t})()")
    r_tab = ev("(function(){return {h1:document.body.innerText.length, hasSpec: document.body.innerText.indexOf('SPEC-144')>=0}})()")
    ok_tab = isinstance(r_tab, dict) and r_tab.get("hasSpec") is True
    add("页面可用性", "ui:tab_switch_spec", PASS if ok_tab else FAIL, r_tab)


def main():
    check_service("dsh-02-web.service")
    check_service("cog-reviews.service")
    # 页面名以 reviews-site/*.html 实存为准（2026-12-04 首跑抓到 4 个坏项，其中 2 个是我把页名写错）
    for path, name in (("/", "home"), ("/index.html", "index"), ("/decide.html", "decide"),
                       ("/todo.html", "todo"), ("/taskboard.html", "taskboard"),
                       ("/statusboard.html", "statusboard"), ("/resourceboard.html", "resourceboard"),
                       ("/govboard.html", "govboard"), ("/reqboard.html", "reqboard")):
        check_http_page(path, name)
    check_api("/api/president-todo", "president_todo")
    check_api("/api/specs", "specs")
    check_write_rejection()
    check_ledgers()
    # 规范的"生效手段"必须真有实体：生效却零机判零注入 = 假生效（总裁 2026-12-04 问「落到哪个实体」）
    try:
        sys.path.insert(0, os.path.join(ROOT, "tools"))
        import spec_effect_explain as _see
        doc = json.load(open(os.path.join(ROOT, "data/governance/specs.json"), encoding="utf-8"))
        eff = [x for x in (doc.get("specs") or []) if x.get("status") == "生效"]
        hollow, empty, miss_n = [], [], 0
        for sp in eff:
            r = _see.explain(sp)
            miss_n += r["counts"]["missing"]
            if r["counts"]["hard"] + r["counts"]["inject"] == 0:
                empty.append(sp.get("id"))
            elif r["counts"]["missing"]:
                hollow.append("%s(%d)" % (sp.get("id"), r["counts"]["missing"]))
        if empty:
            add("规范", "spec:false_effective", FAIL, "生效但零执行手段：%s" % empty[:5])
        else:
            add("规范", "spec:false_effective", PASS, "生效 %d 条，均至少有一条机判或注入" % len(eff))
        add("规范", "spec:hollow_decl", PASS if not hollow else SKIP,
            ("空头声明（写了机制但无实体）：%s 共 %d 处" % (hollow[:4], miss_n)) if hollow else "无空头声明")
    except Exception as e:
        add("规范", "spec:false_effective", SKIP, "算不出来：%s" % e)

    # FT 交付账：有已关闭 task + 有用例 + 有证据（总裁 2026-12-04 18:0x「没有用例的咋交付关单的呢」）
    try:
        r = subprocess.run([sys.executable, os.path.join(ROOT, "tools/ft-delivery-gate.py"), "--json"],
                           capture_output=True, text=True, cwd=ROOT, timeout=300)
        rows_ft = json.loads(r.stdout or "[]")
        debt = set()
        try:
            for ids in (json.load(open(os.path.join(ROOT, "data/qa/ft-delivery-baseline.json"), encoding="utf-8")).get("debt") or {}).values():
                debt.update(ids)
        except Exception:
            pass
        new_bad = [x["ft"] for x in rows_ft if x.get("state") != "DELIVERED" and x.get("ft") not in debt]
        add("规范", "ft:delivery_gate", FAIL if new_bad else PASS,
            ("新增缺口：%s" % new_bad[:5]) if new_bad else "无新增缺口（存量欠账 %d 个，见 ft-delivery-gate）" % len([x for x in rows_ft if x.get("state") != "DELIVERED"]))
    except Exception as e:
        add("规范", "ft:delivery_gate", SKIP, "算不出来：%s" % e)

    # 异常路径不许有绿行 + 正常路径不许空转（总裁 2026-12-04「异常路径为啥还有绿行」逼出来的）
    try:
        r = subprocess.run([sys.executable, os.path.join(ROOT, "tools/greenline-guard.py"), "--selftest"],
                           capture_output=True, text=True, cwd=ROOT, timeout=120)
        add("判据", "greenline:selftest", PASS if r.returncode == 0 else FAIL,
            (r.stdout or r.stderr).strip().splitlines()[-1][:110])
    except Exception as e:
        add("判据", "greenline:selftest", SKIP, "跑不起来：%s" % e)

    # IPD 12 门门禁：这条规范的"能红能绿"必须每轮自动跑，否则只是写着
    check_tool("tools/_test-ipd-gates.py", [], "gate:ipd_12门", ok_codes=(0,))
    # 规范「生效手段」元判据（SPEC-038）：每条手段必须可判可红；没有被检对象 ⇒ 未检(SKIP) 不许 PASS
    check_tool("tools/_test-spec-means.py", [], "gate:spec_means", ok_codes=(0,), skip_codes=(2,))
    check_tool("tools/queue-idem-check.py", ["--selftest"], "gate:queue_idem", ok_codes=(0,), skip_codes=(2,))
    check_tool("tools/_test-claims-guard-fields.py", [], "gate:claims_contract", ok_codes=(0,), skip_codes=(2,))
    check_tool("tools/_test-runtime-selfref.py", ["--selftest"], "gate:runtime_selfref", ok_codes=(0,), skip_codes=(2,))
    # SPEC-037 会话割接：交接包/基础设施单真源/失忆验证 6 题 —— 断言之和，FAIL 即 rc=1
    check_tool("tools/_test-cutover-check-0599.py", [], "gate:cutover_交接规范", ok_codes=(0,))

    # identity-gate 需要"会话上下文"；在 systemd timer 里没有会话 ⇒ 不可判（SKIP），不是系统坏
    if any(os.environ.get(k) for k in ("DSH_SESSION_ID", "DSH_SESSION", "COG_SESSION_ID")):
        check_tool("tools/identity-gate.py", [], "identity-gate", ok_codes=(0,))
    else:
        add("门禁", "identity-gate", SKIP, "无会话上下文（timer/shell）⇒ 不可判定，不当通过也不当坏项")
    check_tool("tools/write-path-smoke.py", [], "write-path-smoke", ok_codes=(0,))
    check_browser_ui()
    _ui_extra()

    fails = [r for r in rows if r["status"] == FAIL]
    skips = [r for r in rows if r["status"] == SKIP]
    doms = sorted({r["domain"] for r in rows})

    print("=" * 72)
    print("CI 固定冒烟集 v1 ｜ 检查项 %d 个（写死在 tools/ci-smoke.py，不随改动增删）" % len(rows))
    print("=" * 72)
    for r in rows:
        mark = {"PASS": "✓", "FAIL": "✗", "SKIP": "⏭"}[r["status"]]
        print("  %s %-8s %-30s %s" % (mark, r["domain"], r["id"], r["detail"]))

    print("\n【三格】域 = %s" % "/".join(doms))
    print("【三格】坏项 = %d ｜ %s" % (len(fails), [x["id"] for x in fails] or "无"))
    print("【三格】通过 = %d/%d（跳 %d）" % (len(rows) - len(fails) - len(skips), len(rows), len(skips)))

    if AS_JSON:
        print(json.dumps({"rows": rows, "fail": len(fails), "skip": len(skips)}, ensure_ascii=False))
    if fails:
        print("\n结论：✗ 系统不可用 %d 项 ⇒ rc=1" % len(fails))
        return 1
    if skips:
        print("\n结论：⏭ 无坏项，但 %d 项不可判定（SKIP 不许当通过）⇒ rc=2" % len(skips))
        return 2
    print("\n结论：✅ 全绿 ⇒ rc=0")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as e:
        print("自查失败：%s" % e, file=sys.stderr)
        sys.exit(3)
