#!/usr/bin/env python3
"""缺口③：扫 DSH 会话目录里是否已有陈克劳。

真源是 ~/.dsh-02/sessions/<ws>/<sid>/session.v4.jsonl.zstd （或 session.jsonl.zstd）
的前几包：首包 agentPreset，加后来的 agent-preset/selected；并用 projcache 现行值核对。
旧检测只看首包：先建成 cordis/标准、后来改选陈克劳的会话会漏。正文提到「陈克劳」不算。

只读每个 zstd 的前 16KB；按 (path,mtime,size) 缓存。不建会话，不改会话。
退出码 0（含 hits=0）。
"""
import datetime as dtm
import json
import os
import subprocess
import sys

ROOTS = (
    os.path.expanduser("~/.dsh-02/sessions"),
    os.path.expanduser("~/.dsh/sessions"),
)
CACHE = "/home/cx/dptest/reports/chenkelao-session-scan.cache.json"
OUT = "/home/cx/dptest/reports/chenkelao-session-scan.json"
NEEDLES = ("chenkelao",)
HEAD = 16384
CACHE_VER = 3
PROJCACHE_ROOTS = (
    os.path.expanduser("~/.dsh-02/storages/session_projcache/sessions"),
    os.path.expanduser("~/.dsh/storages/session_projcache/sessions"),
)


def _parse_head(text):
    """首包 agentPreset + 窗口内最后一次 agent-preset/selected。不扫正文。"""
    first = ""
    selected = ""
    for raw in (text or "").splitlines():
        line = raw.strip()
        if not line.startswith("{"):
            continue
        try:
            o = json.loads(line)
        except Exception:
            continue
        if not isinstance(o, dict):
            continue
        t = o.get("type")
        if t == "session" and not first:
            first = str(o.get("agentPreset") or "")
        elif t == "agent-preset/selected":
            d = o.get("data") if isinstance(o.get("data"), dict) else {}
            p = str(d.get("agentPreset") or "")
            if p:
                selected = p
    return first, selected


def _projcache_preset(sid):
    if not sid:
        return ""
    for root in PROJCACHE_ROOTS:
        fp = os.path.join(root, sid + ".json")
        if not os.path.isfile(fp):
            continue
        try:
            d = json.load(open(fp, encoding="utf-8"))
        except Exception:
            continue
        rows = ((d.get("record") or {}).get("rows") or {})
        ap = rows.get("agentPreset")
        if isinstance(ap, dict):
            val = ap.get("val")
            if val:
                return str(val)
    return ""


def _current_preset(first, selected, sid):
    # 后来改选的才是现行；首包常是 cordis/standard。projcache 与 GUI 一致，优先当现行。
    live = selected or first or ""
    cache_p = _projcache_preset(sid)
    if cache_p:
        live = cache_p
    return live, cache_p


def _is_hit(preset, sid):
    # 正文提到「陈克劳」不算。只认这个会话自己的现行 preset / 目录名。
    blob = ((preset or "") + " " + (sid or "")).lower()
    return "chenkelao" in blob


def _head(path):
    try:
        p = subprocess.Popen(
            ["zstd", "-dc", path],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        )
        chunk = p.stdout.read(HEAD)
        p.kill()
        p.wait(timeout=2)
        return chunk.decode("utf-8", "replace")
    except Exception:
        return ""


def scan():
    cache = {}
    try:
        cache = json.load(open(CACHE, encoding="utf-8"))
        if not isinstance(cache, dict):
            cache = {}
    except Exception:
        cache = {}
    hits = []
    scanned = 0
    reused = 0
    for root in ROOTS:
        if not os.path.isdir(root):
            continue
        for ws in os.listdir(root):
            wp = os.path.join(root, ws)
            if not os.path.isdir(wp):
                continue
            try:
                names = os.listdir(wp)
            except Exception:
                continue
            for name in names:
                dp = os.path.join(wp, name)
                if not os.path.isdir(dp):
                    continue
                zstd = None
                for fn in ("session.v4.jsonl.zstd", "session.jsonl.zstd"):
                    fp = os.path.join(dp, fn)
                    if os.path.isfile(fp):
                        zstd = fp
                        break
                if not zstd:
                    continue
                scanned += 1
                try:
                    st = os.stat(zstd)
                    key = zstd
                    prev = cache.get(key) or {}
                    if prev.get("v") == CACHE_VER and prev.get("mtime") == st.st_mtime and prev.get("size") == st.st_size:
                        reused += 1
                        if prev.get("hit"):
                            hits.append({
                                "id": prev.get("id") or name,
                                "ws": ws,
                                "preset": prev.get("preset") or "",
                                "first": prev.get("first") or "",
                                "selected": prev.get("selected") or "",
                                "path": zstd,
                            })
                        continue
                    text = _head(zstd)
                    first, selected = _parse_head(text)
                    preset, cache_p = _current_preset(first, selected, name)
                    hit = _is_hit(preset, name)
                    rec = {
                        "v": CACHE_VER,
                        "mtime": st.st_mtime,
                        "size": st.st_size,
                        "hit": bool(hit),
                        "id": name,
                        "preset": preset,
                        "first": first,
                        "selected": selected,
                        "projcache": cache_p,
                    }
                    cache[key] = rec
                    if hit:
                        hits.append({
                            "id": name,
                            "ws": ws,
                            "preset": preset,
                            "first": first,
                            "selected": selected,
                            "path": zstd,
                        })
                except Exception:
                    continue
    try:
        os.makedirs(os.path.dirname(CACHE), exist_ok=True)
        open(CACHE, "w", encoding="utf-8").write(json.dumps(cache, ensure_ascii=False))
    except Exception:
        pass
    result = {
        "ts": dtm.datetime.now().astimezone().isoformat(timespec="seconds"),
        "hits": len(hits),
        "scanned": scanned,
        "cached": reused,
        "roots": [r for r in ROOTS if os.path.isdir(r)],
        "sessions": hits,
        "note": "看 session.v4.jsonl.zstd 首包 + 后来的 agent-preset/selected，以及 projcache 现行 agentPreset。正文提到「陈克劳」不算。本工具不建会话。",
    }
    try:
        open(OUT, "w", encoding="utf-8").write(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    except Exception:
        pass
    return result


def main():
    want_json = "--json" in sys.argv
    r = scan()
    if want_json:
        print(json.dumps(r, ensure_ascii=False))
    else:
        print("hits=%s scanned=%s cached=%s" % (r["hits"], r["scanned"], r["cached"]))
        for s in r["sessions"]:
            print("session", s.get("id"), s.get("preset") or "-")
    return 0


if __name__ == "__main__":
    sys.exit(main())
