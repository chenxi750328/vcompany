"""ag_cost_lib — vcompany AG 开销同步公共库（2026-06-06 重建版）。

原源码于 2026-06-06 08:24~08:55 丢失，按已知 API、config 结构、summary 格式重写。
"""
from __future__ import annotations

import json
import re
import subprocess
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

TZ = timezone(timedelta(hours=8))
VC = str(Path(__file__).resolve().parents[1])


# ──────────────────────────────────────────────────────────────────────────────
# Config
# ──────────────────────────────────────────────────────────────────────────────

def load_config() -> dict:
    cfg_path = Path(VC) / "data" / "ag-cost-config.json"
    return json.loads(cfg_path.read_text(encoding="utf-8"))


def now_iso() -> str:
    return datetime.now(TZ).isoformat()


# ──────────────────────────────────────────────────────────────────────────────
# HTTP helper
# ──────────────────────────────────────────────────────────────────────────────

def http_get_json(url: str, bearer: str, timeout: int = 20) -> dict:
    req = Request(url, headers={"Authorization": f"Bearer {bearer}", "Accept": "application/json"})
    try:
        resp = urlopen(req, timeout=timeout)
        return json.loads(resp.read())
    except (HTTPError, URLError):
        return {}


# ──────────────────────────────────────────────────────────────────────────────
# Lingya
# ──────────────────────────────────────────────────────────────────────────────

def resolve_lingya_key(cfg: dict) -> str | None:
    lingya = cfg.get("lingya", {})
    env_var = lingya.get("keyEnvVar", "ANTHROPIC_API_KEY")
    for env_file in lingya.get("keyEnvFiles", []):
        p = Path(env_file)
        if not p.exists():
            continue
        for line in p.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line.startswith(f"{env_var}="):
                val = line.split("=", 1)[1].strip().strip("\"'")
                if val:
                    return val
    return None


def quota_to_cny(quota: int | float, cfg: dict) -> float:
    q = cfg.get("lingya", {}).get("quotaPerCny", 500000)
    return float(quota) / float(q)


def fetch_lingya_token_log(cfg: dict, key: str) -> list[dict]:
    """翻页拉取全量 token 日志（最多 20 页 × 200 条）。"""
    lingya = cfg.get("lingya", {})
    base = lingya.get("apiBase", "https://api.lingyaai.cn")
    path = lingya.get("tokenLogPath", "/api/log/token")
    all_recs: list[dict] = []
    for page in range(1, 21):  # max 20 pages
        url = f"{base}{path}?page={page}&page_size=200"
        data = http_get_json(url, key, timeout=15)
        logs = data.get("data") or []
        if isinstance(logs, dict):
            logs = logs.get("logs") or []
        if not logs:
            break
        all_recs.extend(logs)
    return all_recs


def fetch_lingya_total_usage(cfg: dict, key: str) -> dict:
    """Lingya 账单 API → 返回原始 total_usage（单位不明，仅作参考）。

    OpenAI 兼容端点 /v1/dashboard/billing/usage，但灵芽的 total_usage
    既非美分也非人民币分（实测 35338 不等于用户告知的 ¥2787）。
    累计总额以 token log ÷ quotaPerCny 为准。
    """
    lingya = cfg.get("lingya", {})
    base = lingya.get("apiBase", "https://api.lingyaai.cn")
    path = lingya.get("billingUsagePath", "/v1/dashboard/billing/usage")
    data = http_get_json(f"{base}{path}", key)
    raw = data.get("total_usage")
    if raw is None:
        return {"available": False, "rawTotalUsage": 0}
    return {
        "available": True,
        "rawTotalUsage": float(raw),
        "note": "单位不明，非CNY/USD分；累计总额以token log aggregated 为准",
    }


def map_lingya_surface(cfg: dict, rec: dict) -> str:
    group = rec.get("group", "")
    token_name = rec.get("token_name", "")
    surfaces = cfg.get("consumerSurfaces", {})
    for sid, sv in surfaces.items():
        if isinstance(sv, dict):
            if sv.get("lingyaGroup") and sv["lingyaGroup"] == group:
                return sid
            if sv.get("lingyaGroupNot") and sv["lingyaGroupNot"] != group:
                return sid
            if sv.get("tokenName") and sv["tokenName"] == token_name:
                return sid
    return "unknown"


def map_token_name(cfg: dict, token_name: str) -> dict:
    return cfg.get("tokenNameMap", {}).get(token_name, {"label": token_name})


def model_family(model_name: str) -> str:
    m = model_name.lower()
    if "opus" in m:
        return "opus"
    if "sonnet" in m:
        return "sonnet"
    if "haiku" in m:
        return "haiku"
    if "gpt" in m:
        return "gpt"
    if "gemini" in m:
        return "gemini"
    if "deepseek" in m:
        return "deepseek"
    return "other"


def aggregate_lingya_day(records: list[dict], cfg: dict) -> dict:
    result: dict = {
        "calls": 0, "quota": 0, "cny": 0.0,
        "byModel": {}, "byHour": [], "byTokenName": {},
        "byAgentId": {}, "bySurface": {}, "timeline": [],
    }
    hour_map: dict[str, dict] = {}
    for rec in records:
        q = rec.get("quota", 0)
        ts = rec.get("created_at", 0)
        model = rec.get("model_name", "?")
        dt = datetime.fromtimestamp(ts, tz=TZ) if ts else None
        result["calls"] += 1
        result["quota"] += q
        result["cny"] += quota_to_cny(q, cfg)
        fam = model_family(model)
        if model not in result["byModel"]:
            result["byModel"][model] = {"calls": 0, "quota": 0, "cny": 0.0, "family": fam}
        result["byModel"][model]["calls"] += 1
        result["byModel"][model]["quota"] += q
        result["byModel"][model]["cny"] += quota_to_cny(q, cfg)
        # by hour
        if dt:
            hr = dt.strftime("%H:00")
            if hr not in hour_map:
                hour_map[hr] = {"hour": hr, "calls": 0, "quota": 0, "cny": 0.0}
            hour_map[hr]["calls"] += 1
            hour_map[hr]["quota"] += q
            hour_map[hr]["cny"] += quota_to_cny(q, cfg)
        # by surface
        surface = map_lingya_surface(cfg, rec)
        if surface not in result["bySurface"]:
            surfaces_cfg = cfg.get("consumerSurfaces", {})
            lbl = surfaces_cfg.get(surface, {}).get("label", surface) if isinstance(surfaces_cfg.get(surface), dict) else surface
            result["bySurface"][surface] = {"label": lbl, "calls": 0, "quota": 0, "cny": 0.0}
        result["bySurface"][surface]["calls"] += 1
        result["bySurface"][surface]["quota"] += q
        result["bySurface"][surface]["cny"] += quota_to_cny(q, cfg)
        # timeline
        result["timeline"].append({
            "ts": dt.strftime("%H:%M") if dt else "?",
            "model": model, "cny": quota_to_cny(q, cfg),
        })
    result["byHour"] = sorted(hour_map.values(), key=lambda x: x["hour"])
    result["cny"] = round(result["cny"], 4)
    return result


def load_jsonl_archive(path: Path, day: str) -> list[dict]:
    if not path.exists():
        return []
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            rec = json.loads(line)
            ts = rec.get("created_at", 0)
            dt = datetime.fromtimestamp(ts, tz=TZ)
            if dt.strftime("%Y-%m-%d") == day:
                out.append(rec)
        except Exception:
            pass
    return out


def load_archive_for_date(cfg: dict, day: str) -> list[dict]:
    archive_path = Path(VC) / "data" / "lingya-billing-archive.jsonl"
    return load_jsonl_archive(archive_path, day)


def archive_records(cfg: dict, records: list[dict]) -> tuple[int, int]:
    archive_path = Path(VC) / "data" / "lingya-billing-archive.jsonl"
    existing_ids: set = set()
    if archive_path.exists():
        for line in archive_path.read_text(encoding="utf-8").splitlines():
            try:
                r = json.loads(line)
                existing_ids.add(r.get("id") or r.get("created_at"))
            except Exception:
                pass
    new_records = []
    for rec in records:
        rid = rec.get("id") or rec.get("created_at")
        if rid not in existing_ids:
            new_records.append(rec)
    if new_records:
        with archive_path.open("a", encoding="utf-8") as f:
            for rec in new_records:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    return len(existing_ids), len(new_records)


# ──────────────────────────────────────────────────────────────────────────────
# Cursor
# ──────────────────────────────────────────────────────────────────────────────

def _find_cursor_auth() -> tuple[dict, str]:
    import os
    candidates = [
        Path(os.environ.get("APPDATA", "")) / "Cursor" / "auth.json",
        Path("/mnt/c/Users") / os.environ.get("WIN_USER", "chenx") / "AppData/Roaming/Cursor/auth.json",
        Path.home() / ".config/cursor/auth.json",
    ]
    # Also scan /mnt/c/Users/*/AppData/Roaming/Cursor/auth.json
    try:
        for p in Path("/mnt/c/Users").glob("*/AppData/Roaming/Cursor/auth.json"):
            candidates.append(p)
    except Exception:
        pass
    for p in candidates:
        if p and p.exists():
            try:
                return json.loads(p.read_text(encoding="utf-8")), str(p)
            except Exception:
                pass
    return {}, ""


def collect_cursor_day(cfg: dict, day: str) -> dict:
    result: dict = {
        "available": False, "events": 0, "requests": 0, "calls": 0,
        "costUsd": 0.0, "byHour": [], "byModel": {},
        "membership": None, "cycleQuotaPercent": None,
    }
    cursor_cfg = cfg.get("cursor", {})
    # Try cloud API
    auth, src = _find_cursor_auth()
    token = auth.get("accessToken") or auth.get("apiKey")
    if not token:
        return result
    try:
        url = "https://www.cursor.com/api/dashboard/usage"
        data = http_get_json(url, token, timeout=15)
        if not data:
            return result
        # Parse usage by day
        items = data.get("items") or data.get("data") or []
        hour_map: dict[str, dict] = {}
        for item in items:
            item_day = (item.get("date") or item.get("day") or "")[:10]
            if item_day != day:
                continue
            result["available"] = True
            ev = item.get("events", 0)
            req = item.get("requests", 0)
            cost = item.get("cost", 0.0) or item.get("costUsd", 0.0)
            result["events"] += ev
            result["requests"] += req
            result["costUsd"] += cost
            result["calls"] += req or (1 if ev else 0)
            hr = (item.get("hour") or "00") + ":00"
            if hr not in hour_map:
                hour_map[hr] = {"hour": hr, "events": 0, "costUsd": 0.0}
            hour_map[hr]["events"] += ev
            hour_map[hr]["costUsd"] += cost
        result["byHour"] = sorted(hour_map.values(), key=lambda x: x["hour"])
        result["costUsd"] = round(result["costUsd"], 4)
    except Exception:
        pass
    return result


# ──────────────────────────────────────────────────────────────────────────────
# Gemini
# ──────────────────────────────────────────────────────────────────────────────

def collect_gemini_day(cfg: dict, day: str) -> dict:
    return {
        "available": False, "calls": 0, "sessions": 0, "costUsd": 0.0,
        "source": "gemini-import", "sessionsDetail": [],
        "note": "Gemini 订阅 $ 需 Google 账单页浏览器抓取；此处为活动量",
    }


# ──────────────────────────────────────────────────────────────────────────────
# OpenClaw (DeepSeek via session files + balance snapshots)
# ──────────────────────────────────────────────────────────────────────────────

def infer_channel_from_agent(agent_id: str) -> str:
    m = agent_id.lower()
    if "claude" in m:
        return "lingya-claude-proxy"
    if "gemini" in m:
        return "gemini-ide"
    if "llama" in m or "ollama" in m:
        return "ollama-local"
    return "deepseek-api"


def collect_openclaw_day(cfg: dict, day: str) -> dict:
    oc_cfg = cfg.get("openclaw", {})
    agents_root = Path(oc_cfg.get("agentsRoot", "/root/.openclaw/agents"))
    result: dict = {
        "available": False, "byAgentId": {},
        "deepseekProCalls": 0, "deepseekFlashCalls": 0,
        "totalSessionsMb": 0.0,
    }
    if not agents_root.exists():
        return result
    result["available"] = True
    for agent_dir in agents_root.iterdir():
        agent = agent_dir.name
        sessions_dir = agent_dir / "sessions"
        if not sessions_dir.exists():
            continue
        ag_data: dict = {"sessions": 0, "messages": 0, "embeddedRuns": 0,
                         "deepseekPro": 0, "deepseekFlash": 0, "sizeMb": 0.0}
        for f in sessions_dir.glob("*.jsonl"):
            if "trajectory" in f.name or f.name == "sessions.json":
                continue
            try:
                first_line = f.read_bytes().decode("utf-8", errors="replace").splitlines()[0]
                r = json.loads(first_line)
                ts = r.get("timestamp", "")
                if not ts:
                    continue
                dt = datetime.fromisoformat(ts.replace("Z", "+00:00")).astimezone(TZ)
                if dt.strftime("%Y-%m-%d") != day:
                    continue
                ag_data["sessions"] += 1
                ag_data["sizeMb"] += f.stat().st_size / (1024 * 1024)
                cur_model = ""
                for line in f.read_bytes().decode("utf-8", errors="replace").splitlines():
                    try:
                        r2 = json.loads(line)
                        if r2.get("type") == "model_change":
                            cur_model = r2.get("modelId", "")
                        if r2.get("type") == "message":
                            msg = r2.get("message", {})
                            if msg.get("role") == "user":
                                ag_data["messages"] += 1
                            if msg.get("role") == "assistant":
                                if "pro" in cur_model:
                                    ag_data["deepseekPro"] += 1
                                    result["deepseekProCalls"] += 1
                                elif "flash" in cur_model:
                                    ag_data["deepseekFlash"] += 1
                                    result["deepseekFlashCalls"] += 1
                    except Exception:
                        pass
            except Exception:
                pass
        if ag_data["sessions"] > 0:
            result["byAgentId"][agent] = ag_data
            result["totalSessionsMb"] += ag_data["sizeMb"]
    result["totalSessionsMb"] = round(result["totalSessionsMb"], 2)
    return result


# ──────────────────────────────────────────────────────────────────────────────
# DeepSeek Balance (NEW: 2026-06-06)
# ──────────────────────────────────────────────────────────────────────────────

def _get_deepseek_key(cfg: dict) -> str | None:
    """从 openclaw.json 读 DEEPSEEK_API_KEY。"""
    try:
        oc_json = Path("/root/.openclaw/openclaw.json")
        raw = oc_json.read_text(encoding="utf-8")
        m = re.search(r'"DEEPSEEK_API_KEY"\s*:\s*"(sk-[^"]+)"', raw)
        return m.group(1) if m else None
    except Exception:
        return None


def fetch_deepseek_balance(cfg: dict) -> dict:
    """GET https://api.deepseek.com/user/balance → 返回余额 dict。"""
    key = _get_deepseek_key(cfg)
    if not key:
        return {"available": False, "error": "no DEEPSEEK_API_KEY"}
    data = http_get_json("https://api.deepseek.com/user/balance", key, timeout=10)
    if not data:
        return {"available": False, "error": "API returned empty"}
    infos = data.get("balance_infos", [])
    if not infos:
        return {"available": False, "error": "no balance_infos"}
    b = infos[0]
    return {
        "available": True,
        "currency": b.get("currency", "CNY"),
        "totalBalance": float(b.get("total_balance", 0)),
        "grantedBalance": float(b.get("granted_balance", 0)),
        "toppedUpBalance": float(b.get("topped_up_balance", 0)),
        "ts": now_iso(),
    }


def snapshot_deepseek_balance(cfg: dict) -> dict:
    """读余额并追加到 data/deepseek-balance-snapshots.json，返回当前余额 dict。"""
    snap_path = Path(VC) / "data" / "deepseek-balance-snapshots.json"
    bal = fetch_deepseek_balance(cfg)
    if not bal.get("available"):
        return bal
    snapshots = []
    if snap_path.exists():
        try:
            snapshots = json.loads(snap_path.read_text(encoding="utf-8"))
        except Exception:
            pass
    snapshots.append(bal)
    snapshots = snapshots[-60:]  # keep 60 snapshots
    snap_path.write_text(json.dumps(snapshots, ensure_ascii=False, indent=2), encoding="utf-8")
    return bal


def calc_deepseek_spend_from_snapshots(cfg: dict, day: str) -> dict:
    """从余额快照推算指定日的 DeepSeek 消耗。"""
    snap_path = Path(VC) / "data" / "deepseek-balance-snapshots.json"
    if not snap_path.exists():
        return {"available": False, "spendCny": None, "note": "no snapshots"}
    snapshots = json.loads(snap_path.read_text(encoding="utf-8"))
    
    def _balance(s: dict) -> float:
        return float(s.get("totalBalance") or s.get("total_balance") or 0)
    
    day_snaps = [s for s in snapshots if s.get("ts", "")[:10] == day]
    if len(day_snaps) < 2:
        all_snaps = sorted(snapshots, key=lambda x: x.get("ts", ""))
        before = [s for s in all_snaps if s.get("ts", "")[:10] < day]
        after = [s for s in all_snaps if s.get("ts", "")[:10] > day]
        b_bal = _balance(before[-1]) if before else None
        a_bal = _balance(after[0]) if after else None
        if b_bal is not None and a_bal is not None:
            return {
                "available": True,
                "spendCny": round(b_bal - a_bal, 4),
                "note": f"跨日快照估算（{before[-1]['ts'][:16]} → {after[0]['ts'][:16]}）",
            }
        return {"available": False, "spendCny": None, "note": "快照不足，无法估算"}
    first = min(day_snaps, key=lambda x: x.get("ts", ""))
    last = max(day_snaps, key=lambda x: x.get("ts", ""))
    spend = _balance(first) - _balance(last)
    return {
        "available": True,
        "spendCny": round(spend, 4),
        "note": f"日内快照差值（{first['ts'][:16]} → {last['ts'][:16]}）",
    }


# ──────────────────────────────────────────────────────────────────────────────
# Redis
# ──────────────────────────────────────────────────────────────────────────────

def redis_get(key: str) -> str | None:
    try:
        result = subprocess.run(
            ["redis-cli", "-h", "127.0.0.1", "-p", "6379", "GET", key],
            capture_output=True, text=True, timeout=5,
        )
        val = result.stdout.strip()
        return val if val and val != "(nil)" else None
    except Exception:
        return None


def redis_hgetall(key: str) -> dict[str, str]:
    try:
        result = subprocess.run(
            ["redis-cli", "-h", "127.0.0.1", "-p", "6379", "HGETALL", key],
            capture_output=True, text=True, timeout=5,
        )
        lines = result.stdout.strip().splitlines()
        d: dict = {}
        for i in range(0, len(lines) - 1, 2):
            d[lines[i]] = lines[i + 1]
        return d
    except Exception:
        return {}


def parse_redis_usage(day: str) -> dict:
    key = f"token:usage:{day}"
    data = redis_hgetall(key)
    if not data:
        return {"date": day, "available": False, "byAgentId": {}, "frozen": False}
    frozen_val = redis_get("system:budget:frozen")
    by_agent: dict = {}
    for k, v in data.items():
        try:
            by_agent[k] = json.loads(v)
        except Exception:
            by_agent[k] = v
    return {"date": day, "available": True, "byAgentId": by_agent,
            "frozen": frozen_val == "1"}


# ──────────────────────────────────────────────────────────────────────────────
# Surfaces
# ──────────────────────────────────────────────────────────────────────────────

def build_surfaces_day(
    cfg: dict, day: str, lingya: dict, cursor: dict,
    gemini: dict, openclaw: dict, redis_u: dict,
) -> list[dict]:
    surfaces_cfg = cfg.get("consumerSurfaces", {})
    out = []
    for sid, sv in surfaces_cfg.items():
        if not isinstance(sv, dict):
            continue
        surface: dict = {"id": sid, "label": sv.get("label", sid), "status": "ok",
                         "calls": 0, "cny": 0.0, "usd": 0.0}
        channel = sv.get("channel", "")
        # Map from lingya bySurface
        if "lingya" in channel:
            ls = lingya.get("bySurface", {}).get(sid, {})
            surface["calls"] = ls.get("calls", 0)
            surface["cny"] = ls.get("cny", 0.0)
        elif channel == "cursor-subscription":
            surface["calls"] = cursor.get("calls", 0)
            surface["usd"] = cursor.get("costUsd", 0.0)
        out.append(surface)
    return out


# ──────────────────────────────────────────────────────────────────────────────
# TR1 budget attribution
# ──────────────────────────────────────────────────────────────────────────────

def tr1_pool_attribution(lingya_day: dict) -> dict:
    return {"tr1Pool": None, "note": "TR1 budget tracking placeholder"}


# ──────────────────────────────────────────────────────────────────────────────
# Daily closure
# ──────────────────────────────────────────────────────────────────────────────

def write_daily_closure_snippet(day: str, summary: dict, cfg: dict | None = None) -> Path:
    closure_dir = Path(VC) / "docs" / "04-ops" / "日闭环"
    closure_dir.mkdir(parents=True, exist_ok=True)
    out_path = closure_dir / f"{day}.md"
    day_data = summary.get("days", {}).get(day, {})
    lingya = day_data.get("lingya", {})
    cursor = day_data.get("cursor", {})
    oc = day_data.get("openclaw", {})
    ds = day_data.get("deepseek", {})
    lines = [
        f"# 日闭环 · {day}",
        "",
        f"- **生成**: {now_iso()[:19].replace('T',' ')} · `ag-cost-sync.py`",
        "",
        "## AG 开销 · 消费面对账",
        "",
        "| 消费面 | 状态 | 金额 | 说明 |",
        "|--------|------|------|------|",
    ]
    lingya_status = "ok" if lingya.get("calls", 0) > 0 else "zero"
    lines.append(f"| Claude · VS Code 插件 | {lingya_status} | ¥{lingya.get('cny',0):.2f} | 灵芽 group=ClaudeCode · {lingya.get('calls',0)}次 |")
    cursor_status = "ok" if cursor.get("available") else "missing"
    lines.append(f"| Cursor IDE / Agent 订阅 | {cursor_status} | ${cursor.get('costUsd',0):.2f} | {cursor.get('events',0)}ev/{cursor.get('calls',0)}req |")
    ds_spend = ds.get("spendCny")
    ds_status = "ok" if ds.get("available") else "snapshot"
    ds_note = f"余额快照差值 ¥{ds_spend:.2f}" if ds_spend is not None else ds.get("note", "无快照")
    lines.append(f"| DeepSeek API (OpenClaw) | {ds_status} | {'¥'+str(round(ds_spend,2)) if ds_spend else '?'} | {ds_note} |")
    lines.append(f"| Gemini · VS Code 插件 | missing | — | 需 Google 账单页手动导出 |")
    # 累计灵芽 = token log 汇总（非 billing API）
    total_cny = sum(
        d.get("lingya", {}).get("cny", 0)
        for d in summary.get("days", {}).values()
    )
    if total_cny > 0:
        lines.append(f"| **灵芽累计（全量 token log）** | — | ¥{total_cny:.0f} | quota/{cfg.get('lingya',{}).get('quotaPerCny',277400)} = CNY |")
    lines += ["", "## DeepSeek 调用统计（session 文件）", ""]
    lines.append(f"- V4 Pro 调用：{oc.get('deepseekProCalls',0)} 次")
    lines.append(f"- V4 Flash 调用：{oc.get('deepseekFlashCalls',0)} 次")
    lines.append(f"- Session 总大小：{oc.get('totalSessionsMb',0):.2f} MB")
    out_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return out_path
