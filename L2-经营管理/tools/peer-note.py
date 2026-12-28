#!/usr/bin/env python3
"""peer-note.py —— 给其他 AG 发消息的"预算闸 + 批量队列"

规则（回应总裁"控制消息频度"）：
  · 先查 tools/msg-budget.py：超预算（rc=1）→ 不投递，改入队 reports/peer-queue.jsonl
  · 在预算内 → 直接投递（写目标会话信箱，与插件同一路径）
  · `--flush` 把队列合并成一条发出（每小时最多一次）

用法：
  peer-note.py --to <会话id或名字> --text "…"     # 受预算约束
  peer-note.py --queue                               # 查看队列
  peer-note.py --flush --to <会话id>                 # 合并发送
"""
from __future__ import annotations
import argparse, datetime, json, os, pathlib, subprocess, sys, uuid

MB = pathlib.Path('/home/cx/.dsh-02/storages/session-mail')
QUEUE = pathlib.Path('/home/cx/dptest/reports/peer-queue.jsonl')


def _archived_ids() -> set:
    """workspace.json 的归档集合。归档会话的 agent 步会被 DSH 拒（blocked），
    投递进去只会永久积压——实测 fa35b804 被投了 6928 条、一条都没消费。"""
    try:
        ws = json.loads(pathlib.Path('/home/cx/.dsh-02/storages/workspace.json').read_text(encoding='utf-8'))
        return set(((ws.get('global') or {}).get('archivedSessionIds')) or [])
    except Exception:
        return set()


def _roster_sids() -> dict:
    """编制表 名字 → session_id。编制表是唯一真源，路由不该按标题猜。"""
    try:
        r = json.loads(pathlib.Path('/home/cx/dptest/config/dispatch/roster.json').read_text(encoding='utf-8'))
        out = {}
        for a in r.get('ags', []):
            nm = (a.get('name') or '').strip()
            sid = a.get('session_id')
            if nm and sid:
                out[nm] = sid
        return out
    except Exception:
        return {}


def resolve(name_or_sid: str) -> str:
    if name_or_sid.startswith('session-'):
        sid = name_or_sid
    else:
        # ① 先查编制表（唯一真源）
        sid = _roster_sids().get(name_or_sid.strip())
        if sid is None:
            # ② 退回按标题匹配，但只作兜底
            d = pathlib.Path('/home/cx/.dsh-02/storages/session_projcache/sessions')
            for f in d.glob('*.json'):
                try:
                    j = json.loads(f.read_text(encoding='utf-8'))
                    t = ((j.get('record') or {}).get('rows') or {}).get('title') or {}
                    v = t.get('val') if isinstance(t, dict) else None
                    if v and v.strip() == name_or_sid:
                        sid = f.stem
                        break
                except Exception:
                    pass
        if sid is None:
            raise SystemExit(f"找不到会话：{name_or_sid}（编制表里没有，标题也匹配不到）")

    # 归档闸门：归档会话不接受投递（消息只会积压，不会被消费）
    if sid in _archived_ids():
        raise SystemExit(
            f"拒绝投递：会话 {sid[:20]} 已归档。"
            f"归档会话的 agent 步会被拒（blocked），投递只会永久积压。"
            f"请先把目标改成编制表里的现役会话。")
    return sid


def budget() -> int:
    r = subprocess.run([sys.executable, '/home/cx/dptest/tools/msg-budget.py', '--quiet'])
    return r.returncode


def gpu_warning(to_sid: str) -> str:
    """发送前检查：目标是 27B 绑定会话且 Strata 正在服务 ⇒ 附警告（2026-10-07 卡死事故的防线）"""
    try:
        d = pathlib.Path('/home/cx/.dsh-02/storages/session_projcache/sessions')
        title = ''
        f = d / f'{to_sid}.json'
        if f.exists():
            j = json.loads(f.read_text(encoding='utf-8'))
            t = ((j.get('record') or {}).get('rows') or {}).get('title') or {}
            title = (t.get('val') if isinstance(t, dict) else '') or ''
        if '27B' not in title.upper():
            return ''
        import urllib.request as u
        with u.urlopen('http://127.0.0.1:8080/metrics', timeout=6) as r:
            kv = ((json.loads(r.read()) or {}).get('engine') or {}).get('kv')
        if kv:
            return ("\n\n⚠️【互斥警告】Strata 正在服务（kv=%s），本机 24GB 卡不能同时跑 27B。"
                    "请勿在本会话加载/唤醒 27B 模型；如需 27B 工作，先确认 Strata 空闲，或改用 QW-FN。"
                    % kv)
    except Exception:
        return ''
    return ''


def deliver(to_sid: str, text: str, frm: str) -> dict:
    text = text + gpu_warning(to_sid)
    rec = {"id": str(uuid.uuid4()), "from": frm, "to": to_sid, "text": text,
           "ts": datetime.datetime.now(datetime.timezone.utc).isoformat(), "tag": "peer-note"}
    MB.mkdir(parents=True, exist_ok=True)
    with open(MB / f"{to_sid}.jsonl", "a", encoding="utf-8") as fh:
        fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
    return rec


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument('--to'); ap.add_argument('--text'); ap.add_argument('--from', dest='frm', default='陈小九-DP')
    ap.add_argument('--queue', action='store_true'); ap.add_argument('--flush', action='store_true')
    a = ap.parse_args()
    if a.queue:
        rows = [json.loads(l) for l in QUEUE.read_text(errors='replace').splitlines() if l.strip()] if QUEUE.exists() else []
        print(f"  队列 {len(rows)} 条"); [print('   ·', r['text'][:100]) for r in rows[-6:]]
        return 0
    if a.flush:
        rows = [json.loads(l) for l in QUEUE.read_text(errors='replace').splitlines() if l.strip()] if QUEUE.exists() else []
        if not rows:
            print("  队列为空，无需合并"); return 0
        merged = "【批量汇总】" + f"{len(rows)} 条\n" + "\n".join(f"· {r['text'][:300]}" for r in rows)
        rec = deliver(resolve(a.to), merged, a.frm)
        QUEUE.write_text("", encoding='utf-8')
        print(f"  已合并发送 {len(rows)} 条 → {a.to}（id {rec['id'][:8]}）")
        return 0
    if not (a.to and a.text):
        print(__doc__); return 2
    rc = budget()
    if rc == 1:
        QUEUE.parent.mkdir(parents=True, exist_ok=True)
        with open(QUEUE, 'a', encoding='utf-8') as fh:
            fh.write(json.dumps({"to": a.to, "text": a.text, "queued": datetime.datetime.now().isoformat()}, ensure_ascii=False) + "\n")
        print(f"  ⏸ 超预算（rc=1）→ 已入队（{QUEUE.name}），稍后 --flush 合并发送")
        return 1
    rec = deliver(resolve(a.to), a.text, a.frm)
    print(f"  ✅ 已投递（id {rec['id'][:8]}，预算 rc={rc}）")
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
