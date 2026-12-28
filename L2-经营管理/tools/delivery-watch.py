#!/usr/bin/env python3
"""delivery-watch.py —— 让"静默失败"冒泡：投递预检 + 回信 SLA 看门狗

背景（总裁 2026-10-07）：广播发到 7 个会话，只有 1 个回了，其余既没回也没报错。
根因：session_send 的 delivered=true 只代表"排成了一个回合"，不代表模型产出了回答；
     后端异常（provider/模型未加载/strata 忙）与会话"答了但没发布到飞书"都无法区分。

本工具做两件事：
  ① 预检：本地后端健康（Strata /health、ollama /api/ps）+ 环境事实
  ② 看门狗：对最近 N 分钟的投递，检查每个目标是否在 reports/im-published.jsonl 里有发布
     没发布 ⇒ 记台账 + 汇总报告（可 --notify 发飞书）

用法：
  delivery-watch.py                 # 看最近 30 分钟
  delivery-watch.py --minutes 60 --notify
"""
from __future__ import annotations
import json, pathlib, subprocess, sys, time, urllib.request

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

MB = pathlib.Path('/home/cx/.dsh-02/storages/session-mail')
PUB = pathlib.Path('/home/cx/dptest/reports/im-published.jsonl')
LEDGER = pathlib.Path('/home/cx/dptest/reports/delivery-watch.jsonl')
ALERTED = pathlib.Path('/home/cx/dptest/reports/delivery-alerted.jsonl')   # 已告警去重（同一会话+同日只报一次）
TITLES = pathlib.Path('/home/cx/.dsh-02/storages/session_projcache/sessions')


def title_of(sid: str) -> str:
    try:
        j = json.loads((TITLES / f'{sid}.json').read_text(encoding='utf-8'))
        t = ((j.get('record') or {}).get('rows') or {}).get('title') or {}
        return (t.get('val') if isinstance(t, dict) else '') or sid[:16]
    except Exception:
        return sid[:16]


def provider_preflight() -> dict:
    out = {}
    try:
        with urllib.request.urlopen('http://127.0.0.1:8080/health', timeout=5) as r:
            d = json.loads(r.read())
        out['strata'] = {'ok': bool(d.get('loaded')), 'detail': f"loaded={d.get('loaded')}"}
    except Exception as e:
        out['strata'] = {'ok': False, 'detail': f'不可达: {e}'}
    try:
        with urllib.request.urlopen('http://127.0.0.1:11434/api/ps', timeout=5) as r:
            ms = (json.loads(r.read()) or {}).get('models') or []
        out['ollama'] = {'ok': True, 'detail': f"常驻模型 {len(ms)} 个{('：' + ','.join(m.get('name','?') for m in ms)) if ms else '（无）'}"}
    except Exception as e:
        out['ollama'] = {'ok': False, 'detail': f'不可达: {e}'}
    return out


def backend_errors(minutes: float) -> list[dict]:
    """扫 DSH journal，抓 provider 侧错误（额度/限流/鉴权）——这类错误此前不冒泡到飞书"""
    import re
    pat = re.compile(r"(quota|insufficient|credit|402|429|rate.?limit|balance|unauthorized|401|额度|余额)", re.I)
    out = []
    try:
        r = subprocess.run(["journalctl", "--user", "-u", "dsh-02-web", "--since", f"-{int(minutes)}min", "--no-pager"],
                           capture_output=True, text=True, timeout=30)
        for line in r.stdout.splitlines():
            if pat.search(line):
                out.append({"line": line[:200]})
    except Exception as e:
        out.append({"error": str(e)[:120]})
    return out[-20:]


def main() -> int:
    ap = _UP()
    ap.add_argument('--minutes', type=float, default=30)
    ap.add_argument('--notify', action='store_true')
    a = ap.parse_args()
    now = time.time(); cutoff = now - a.minutes * 60

    delivered = []
    try:
        for l in (MB / 'delivered.jsonl').read_text(errors='replace').splitlines():
            if l.strip():
                d = json.loads(l)
                ts = d.get('ts', '')
                try:
                    import datetime as _dt
                    t = _dt.datetime.fromisoformat(ts.replace('Z', '+00:00')).timestamp()
                except Exception:
                    continue
                if t >= cutoff:
                    delivered.append({'to': d.get('to'), 'ts': t})
    except Exception:
        pass

    published = set()
    if PUB.exists():
        for l in PUB.read_text(errors='replace').splitlines():
            if not l.strip():
                continue
            try:
                r = json.loads(l)
                if r.get('code') == 0 and r.get('session'):
                    published.add(r['session'])
            except Exception:
                pass

    pre = provider_preflight()
    groups = {}
    for d in delivered:
        groups.setdefault(d['to'], []).append(d['ts'])
    rows = []
    for sid, ts_list in groups.items():
        rows.append({'sid': sid, 'title': title_of(sid), 'deliveries': len(ts_list),
                     'published': sid in published, 'last_delivery': max(ts_list)})
    rows.sort(key=lambda r: (r['published'], -r['deliveries']))

    errs = backend_errors(a.minutes)
    print(f"  === 预检（{time.strftime('%F %T')}）===")
    for k, v in pre.items():
        print(f"   · {k:8s} {'✅' if v['ok'] else '❌'} {v['detail']}")
    print(f"  === 近 {a.minutes:g} 分钟投递与发布（delivered {len(delivered)} 条 → {len(groups)} 个会话）===")
    missing = []
    for r in rows:
        flag = '✅ 已发布' if r['published'] else '❌ 未发布'
        print(f"   · {r['title'][:20]:22s} 投递 {r['deliveries']} 次  {flag}")
        if not r['published']:
            missing.append(r)
    rec = {'ts': time.time(), 'window_min': a.minutes, 'preflight': pre,
           'targets': len(groups), 'missing': [{'title': m['title'], 'sid': m['sid']} for m in missing]}
    LEDGER.parent.mkdir(parents=True, exist_ok=True)
    with open(LEDGER, 'a', encoding='utf-8') as fh:
        fh.write(json.dumps(rec, ensure_ascii=False) + '\n')
    # ★ 2026-12-08 06:5x error-key-audit v2 判「恒真」：backend_errors() 失败时返回 {"error": ...}，
    #   而非空 ⇒ `if errs:` 在"取数失败"与"真有错"两种情况下都成立，且下面按 list 迭代会把它当条目。
    #   显式分开：取数失败要说"看不到"，不能冒充"没有错误"。
    if isinstance(errs, dict) and errs.get("error"):
        print("  === ⚠ 后端错误取数失败（不是「没有错误」）：" + str(errs.get("error"))[:160])
    elif isinstance(errs, list) and errs:
        print(f"  === 后端错误（近 {a.minutes:g} 分钟，{len(errs)} 条）===")
        for e in errs[-6:]:
            print("   · " + str(e.get("line") or e.get("error", ""))[:160])
    # 去重：同一会话同一天只告警一次（避免刷屏）
    import datetime as _dt
    today = _dt.date.today().isoformat()
    seen = set()
    if ALERTED.exists():
        for l in ALERTED.read_text(errors="replace").splitlines():
            try:
                d = json.loads(l)
                if d.get("day") == today: seen.add(d.get("sid"))
            except Exception: pass
    fresh = [m for m in missing if m["sid"] not in seen]
    if fresh:
        with open(ALERTED, "a", encoding="utf-8") as fh:
            for m in fresh: fh.write(json.dumps({"day": today, "sid": m["sid"], "title": m["title"]}) + "\n")
    if (fresh or errs) and a.notify:
        prov = {}
        try:
            import pathlib as _p
            for sid0 in [m["sid"] for m in fresh]:
                j = json.loads((_p.Path('/home/cx/.dsh-02/storages/session_projcache/sessions') / f'{sid0}.json').read_text(encoding='utf-8'))
                t = json.dumps(j, ensure_ascii=False)
                import re as _re
                pv = (_re.findall(r'provider"\s*:\s*"([^"]+)', t) or ['?'])[0]
                md = (_re.findall(r'model"\s*:\s*"([^"]+)', t) or ['?'])[0]
                prov[sid0] = f"{pv}/{md}"
        except Exception:
            pass
        body = (f"⚠️【后端未回应告警】近 {a.minutes:.0f} 分钟有 {len(fresh)} 个会话收到消息但未在飞书回应（疑似后端错误/额度耗尽）：\n"
                + "\n".join(f"· {m['title']}（投递 {m['deliveries']} 次，后端 {prov.get(m['sid'], '?')}）" for m in fresh)
                + "\n后端预检：" + "；".join(f"{k}={'ok' if v['ok'] else 'FAIL(' + v['detail'][:30] + ')'}" for k, v in pre.items()))
        subprocess.run([sys.executable, '/home/cx/dptest/tools/feishu-bridge/send.py', body], capture_output=True, timeout=40)
        print("  （已把未发布清单发到飞书）")
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
