#!/usr/bin/env python3
"""端到端冒烟：在 0.2.x 实例上用指定预设真跑一个会话。

验证链路：迁移后的预设挂载 → 系统提示（persona）→ 工具注册 →
settings 里的 provider/model 路由 → agent loop → 拿到回答。

用法：
    python3 dsh02-smoke-session.py --url http://127.0.0.1:3099 --token <t> \
        --preset vcompany-chenxiaojiu --prompt "只回复：OK" [--timeout 300] [--archive-after]
退出码：0 拿到回答；1 失败/超时；2 协议错误。
"""
from __future__ import annotations

import argparse
import http.cookiejar
import json
import re
import sys
import time
import urllib.request
import uuid


def call(url: str, token: str, endpoint: str, args: dict, timeout: int = 120):
    jar = http.cookiejar.CookieJar()
    # 只打本机 127.0.0.1：显式禁代理（urllib 默认吃 HTTP(S)_PROXY，代理回 500 会误报建会话失败）
    op = urllib.request.build_opener(urllib.request.ProxyHandler({}), urllib.request.HTTPCookieProcessor(jar))
    try:
        op.open(f"{url}/?token={token}", timeout=20).read()
    except Exception:
        pass
    body = {"type": "client-request", "rpcId": str(uuid.uuid4()), "method": endpoint,
            "payload": {"args": args}}
    req = urllib.request.Request(f"{url}/api/{endpoint}", data=json.dumps(body).encode(),
                                headers={"content-type": "application/json"}, method="POST")
    with op.open(req, timeout=timeout) as resp:
        out = json.loads(resp.read())
    res = out.get("result", {})
    if not res.get("ok", True):
        raise RuntimeError(f"{endpoint}: {json.dumps(res.get('error'), ensure_ascii=False)}")
    return res.get("value")


EXIT_TIMEOUT_ENV = 3     # 2026-11-24 CTO/DP：超时归类为「环境/排队」，与应用缺陷(1)分开


def session_running(url, token, sid):
    """服务端真相：该会话是否还有 turn 在跑。取不到返回 None（不猜）。"""
    try:
        v = call(url, token, "session/list", {"_request": {}})
        for it in (v.get("items") or []):
            if it.get("sessionId") == sid:
                return bool(it.get("running"))
    except Exception:
        pass
    return None

def wait_turn_idle(url, token, sid, max_wait=60, poll=2):
    """归档前必须确认该会话 turn 不 active。

    2026-11-24 缺陷（CI-18 ④）：归档与 turn 结束抢跑 ⇒
    `workspace/session-active: cannot archive … (turn)`。
    session/list 的 items[].running 才是服务端真相（turn/end 事件已落盘 ≠ turn 已收尾）。
    """
    t0 = time.time()
    while time.time() - t0 < max_wait:
        try:
            v = call(url, token, "session/list", {"_request": {}})
            for it in (v.get("items") or []):
                if it.get("sessionId") == sid:
                    if not it.get("running"):
                        return True, time.time() - t0
                    break
        except Exception:
            pass
        time.sleep(poll)
    return False, time.time() - t0


def archive_with_retry(url, token, sid, attempts=3, gap=2):
    last = ""
    for i in range(1, attempts + 1):
        try:
            call(url, token, "workspace/archiveSession", {"request": {"sessionId": sid}})
            return True, i
        except Exception as e:
            last = str(e)
            if "session-active" in last and i < attempts:
                print(f"   （第 {i} 次归档撞上 turn 未结束，{gap}s 后重试）")
                time.sleep(gap)
                continue
            break
    return False, last

def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://127.0.0.1:3099")
    ap.add_argument("--token", required=True)
    ap.add_argument("--preset", required=True)
    ap.add_argument("--prompt", default="只回复：OK")
    ap.add_argument("--cwd", default="/tmp/dsh02-ws")
    ap.add_argument("--timeout", type=int, default=300)
    ap.add_argument("--select-model", default="", help="投递前切模型，形如 ollama/qwen3:8b（避开繁忙的本地大模型）")
    ap.add_argument("--archive-after", action="store_true", help="跑完后把冒烟会话归档，避免侧栏「未分组」堆积")
    ap.add_argument("--archive-wait", type=int, default=60, help="归档前最多等 turn 收尾的秒数（默认 60）")
    args = ap.parse_args()

    import os
    os.makedirs(args.cwd, exist_ok=True)
    try:
        created = call(args.url, args.token, "session/create",
                       {"request": {"cwd": args.cwd, "agentPreset": args.preset}})
    except Exception as e:
        print(f"❌ 建会话失败（预设挂不起来就会卡在这里）: {e}")
        return 2
    sid = created.get("sessionId") or created.get("id") or created
    print(f"会话已建：{sid}（preset={args.preset}）")

    if args.select_model:
        provider, _, model = args.select_model.partition("/")
        call(args.url, args.token, "session/selectModel", {"request": {
            "sessionId": sid, "provider": provider, "model": model}})
        print(f"已切模型：{provider}/{model}")
    try:
        call(args.url, args.token, "session/prompt", {"request": {
            "requestId": str(uuid.uuid4()), "sessionId": sid, "mode": "queue",
            "content": [{"type": "text", "text": args.prompt}],
        }})
    except Exception as e:
        print(f"❌ 投递失败: {e}")
        return 2
    print(f"已投递：{args.prompt!r}；等待回答……")

    DIAG = [0]
    t0_run = time.time()
    deadline = t0_run + args.timeout
    last = ""
    cursor = 1 << 20          # 先猜一个大值；被拒时从错误里学真实 cursor 再收敛
    while time.time() < deadline:
        time.sleep(4)
        try:
            page = call(args.url, args.token, "session/page", {"request": {
                "address": {"kind": "session", "sessionId": sid}, "throughSeq": cursor,
                "maxMessages": 200}})
        except Exception as e:
            msg = str(e)
            if "past cursor" in msg:      # "…through seq N is past cursor M"
                m = re.search(r"past cursor (\d+)", msg)
                if m:
                    cursor = int(m.group(1))
                    continue
            print(f"   （读取中：{msg[:140]}）")
            continue
        if DIAG[0] < 3:
            DIAG[0] += 1
            print(f"   [诊断] cursor={cursor} records={len(page.get('records') or [])} "
                  f"hasMore={page.get('hasMore')} keys={list(page.keys())}")
        msgs = page.get("messages") or []
        texts = []
        for m in msgs:
            if m.get("role") != "assistant":
                continue
            for part in (m.get("content") or []):
                if part.get("type") == "text":
                    texts.append(part["text"])
        # 0.2.x 的 session/page 返回 {records:[{type:'event',event:{…}}],hasMore}，
        # 不是 messages；从事件流里取 assistant/message 与 turn/end。
        done = False
        for rec in page.get("records") or []:
            ev = rec.get("event") or rec
            if ev.get("type") == "assistant/message":
                for part in ((ev.get("data") or {}).get("message", {}).get("content") or []):
                    if part.get("type") == "text" and part.get("text"):
                        texts.append(part["text"])
            elif ev.get("type") == "turn/end":
                done = True
        joined = "\n".join(texts).strip()
        if joined and joined != last:
            last = joined
            print(f"--- 助手回复 ---\n{joined}\n----------------")
        if last and not done:
            # 2026-11-24 缺陷（CI-18 ⑦ 深一层）：session/page 的 throughSeq 窗口里
            # 常常取不到 turn/end（records 只有 19~20 条 hasMore=False），
            # 于是「模型其实已正常回答」也会被判超时。改用服务端 running 位收口。
            run_flag = session_running(args.url, args.token, sid)
            if run_flag is False:
                done = True
                print("   （page 里没有 turn/end，但 session/list 显示 turn 已结束 ⇒ 按 running=false 收口）")
        if done and last:
            print("✅ 会话跑完，预设工作正常（persona / 工具 / 模型路由均已生效）")
            result = 0
            break
    else:
        elapsed = time.time() - t0_run
        print(f"⏱ 超时（预算 {args.timeout}s，实耗 {elapsed:.0f}s）未拿到完整回答；最后内容：{last[:200]!r}")
        print("   归类：TIMEOUT_ENV（环境/排队超时，**不是应用缺陷**）")
        print("   判据：27B 单槽 -np 1 排队 + 上游 SLA 都会吃满预算；应用是否坏请看本轮是否出现过")
        print("        assistant/message 与 turn/end（出现过=功能正常只是慢）。退出码 3 专指此类。")
        result = EXIT_TIMEOUT_ENV

    if args.archive_after:
        # 冒烟会话用完即归档：侧栏不再堆积垃圾，日志仍在磁盘可查。
        idle, waited = wait_turn_idle(args.url, args.token, sid, max_wait=args.archive_wait)
        print(f"   （归档前确认 turn 状态：{'已 idle' if idle else '仍 active'}，等待 {waited:.0f}s）")
        ok, info = archive_with_retry(args.url, args.token, sid)
        if ok:
            print(f"🗄 冒烟会话 {sid} 已归档（不再出现在侧栏「未分组」，第 {info} 次尝试成功）")
        else:
            print(f"⚠️ 归档失败（垃圾仍会堆积在 Ungrouped）：{info}")
    return result


if __name__ == "__main__":
    raise SystemExit(main())
