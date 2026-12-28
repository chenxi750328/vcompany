#!/usr/bin/env python3
"""tools/context-report.py — 像 Cursor 的 Context Usage 面板一样，拆我们的 prompt 构成

背景（总裁 2026-11-02）：Cursor 的 "Context Usage · View Report" 把 prompt 拆成
System prompt / Tool definitions / Rules / Skills / MCP & dynamic tools /
Subagent definitions / Summarized conversation / Conversation 八档。
DSH 没有这个面板，只能估算 —— 本工具按同样的分档统计本会话。

数据来源（全部读会话日志，只读）：
  - request/header.tools      → 工具定义（真实 JSON 文本）
  - system/message 文本       → 系统提示（含 AGENTS.md、运行时上下文、技能目录）
  - usage.inputTokens + cacheReadTokens → 真实 prompt token 总量
  - 其余差额                  → 会话历史

用法：
  python3 tools/context-report.py --session session-cf600dc4-...        # 打印面板
  python3 tools/context-report.py --session <id> --json                 # 机器可读
  python3 tools/context-report.py --session <id> --limit-tokens 131072  # 指定窗口算百分比
"""
import glob
import json
import os
import re
import sys

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

BASE = "/home/cx/dptest"
HOME = "/home/cx/.dsh-02/sessions"
DEFAULT_WINDOW = 1_048_576  # 本实例 flash 会话的窗口（1M）


def est_tokens(text):
    """粗略 token 估算：CJK 约 1 token/1.6 字符，ASCII 约 1 token/4 字符。"""
    if not text:
        return 0
    cjk = len(re.findall(r"[\u4e00-\u9fff\u3000-\u303f\uff00-\uffef]", text))
    other = len(text) - cjk
    return int(round(cjk / 1.6 + other / 4.0))


def find_session(sid):
    hits = glob.glob(os.path.join(HOME, "*", sid, "session.v4.jsonl*"))
    if not hits:
        hits = glob.glob(os.path.join(HOME, "*", "*", f"*{sid}*", "session.v4.jsonl*"))
    return hits[0] if hits else None


def load_lines(path):
    raw = open(path, "rb").read()
    if path.endswith(".zstd"):
        import io
        import zstandard
        text = zstandard.ZstdDecompressor().stream_reader(io.BytesIO(raw), read_across_frames=True).read().decode(
            "utf-8", "replace"
        )
    else:
        text = raw.decode("utf-8", "replace")
    out = []
    for line in text.splitlines():
        if not line.startswith("{"):
            continue
        try:
            out.append(json.loads(line))
        except Exception:
            continue
    return out


def text_of(msg):
    return "".join(c.get("text", "") for c in (msg.get("content") or []) if c.get("type") == "text")


def iter_usage(node):
    """递归找出所有含 cacheReadTokens/inputTokens 的 usage 对象。"""
    if isinstance(node, dict):
        if "cacheReadTokens" in node or ("inputTokens" in node and "totalTokens" in node):
            yield node
        for v in node.values():
            yield from iter_usage(v)
    elif isinstance(node, list):
        for v in node:
            yield from iter_usage(v)


def analyze(sid, window):
    path = find_session(sid)
    if not path:
        print(f"找不到会话 {sid}", file=sys.stderr)
        return None
    events = load_lines(path)

    tools_chars = 0
    tools_count = 0
    prompt_tokens = 0
    sys_texts = []
    usages = []
    for ev in events:
        t = ev.get("type")
        d = ev.get("data") or {}
        if t == "request/header":
            h = d.get("header") or {}
            if h.get("tools"):
                tools_chars = len(json.dumps(h["tools"], ensure_ascii=False))
                tools_count = len(h["tools"])
        elif t == "system/message":
            s = text_of(d.get("message") or {})
            if s:
                sys_texts.append(s)
        # usage 可能出现在 assistant/attempt 的 stream chunk 里，也可能单独成事件
        for u in iter_usage(ev):
            usages.append(int(u.get("inputTokens") or 0) + int(u.get("cacheReadTokens") or 0))

    prompt_tokens = usages[-1] if usages else 0
    # 系统提示：去重后统计（同一段 AGENTS.md 每轮重注入，不能重复累加）
    uniq = []
    seen = set()
    for s in sys_texts:
        key = re.sub(r"\d{4}-\d\d-\d\d[ T][\d:+.Z-]+", "", s)[:400]
        if key in seen:
            continue
        seen.add(key)
        uniq.append(s)
    sys_total_chars = sum(len(s) for s in uniq)
    sys_text = "\n".join(uniq)

    # 从系统提示里切出 Skills 目录（技能清单那段）
    skills_chars = 0
    m = re.search(r"<available_skills>(.*?)</available_skills>", sys_text, re.S)
    if m:
        skills_chars = len(m.group(1))
    rules_chars = 0
    try:
        rules_chars = len(open(os.path.join(BASE, "config/rules/ag-rules.md"), encoding="utf-8").read())
    except Exception:
        pass

    tools_tok = est_tokens(" " * 0) + int(tools_chars / 4.0)
    sys_tok = est_tokens(sys_text)
    skills_tok = int(skills_chars / 4.0)
    rules_tok = est_tokens(open(os.path.join(BASE, "config/rules/ag-rules.md"), encoding="utf-8").read()) if rules_chars else 0

    known = tools_tok + sys_tok + rules_tok
    conv_tok = max(prompt_tokens - known, 0)

    buckets = [
        ("System prompt", sys_tok),
        ("Tool definitions", tools_tok),
        ("Rules", rules_tok),
        ("Skills", skills_tok),
        ("Subagent definitions", 0),
        ("Conversation", conv_tok),
    ]
    return {
        "session": sid,
        "file": path,
        "window": window,
        "prompt_tokens": prompt_tokens,
        "tools_count": tools_count,
        "tools_chars": tools_chars,
        "system_chars": sys_total_chars,
        "buckets": buckets,
    }


def render(r):
    total = r["prompt_tokens"] or sum(v for _, v in r["buckets"])
    print(f"Context Usage · session {r['session'][:20]}…")
    print(f"{total:,} / {r['window']:,} Tokens  ({total / max(r['window'],1) * 100:.0f}% full)")
    print(f"工具：{r['tools_count']} 个，定义 {r['tools_chars']:,} 字符｜系统提示 {r['system_chars']:,} 字符")
    print()
    width = 46
    for label, tok in r["buckets"]:
        pct = tok / max(total, 1)
        bar = "█" * max(int(pct * width), 0 if tok == 0 else 1)
        print(f"  {label:<24}{bar:<{width}} {tok/1000:>6.1f}K  {pct*100:>5.1f}%")


def main():
    ap = _UP()
    ap.add_argument("--session")
    ap.add_argument("--all", action="store_true", help="扫最近 24h 有活动的会话")
    ap.add_argument("--limit-tokens", type=int, default=DEFAULT_WINDOW)
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    if a.all:
        import time
        cut = time.time() - 86400
        rows = []
        for f in glob.glob(os.path.join(HOME, "*", "*", "session.v4.jsonl*")):
            if os.path.getmtime(f) < cut:
                continue
            sid = os.path.basename(os.path.dirname(f))
            rr = analyze(sid, a.limit_tokens)
            if rr:
                rows.append(rr)
        rows.sort(key=lambda x: -x["prompt_tokens"])
        for rr in rows[:15]:
            render(rr)
            print()
        return 0
    if not a.session:
        print("需要 --session 或 --all", file=sys.stderr)
        return 2
    r = analyze(a.session, a.limit_tokens)
    if not r:
        return 1
    if a.json:
        print(json.dumps(r, ensure_ascii=False, indent=1))
    else:
        render(r)
    return 0


if __name__ == "__main__":
    sys.exit(main())
