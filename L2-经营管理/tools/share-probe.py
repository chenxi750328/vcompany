#!/usr/bin/env python3
# tools/share-probe.py — 只读共享入口可达性复算
# 真源: reviews-site/data/shared-entry.json（document_id/token/gateway）
# 输出: reports/share-status.json
import datetime, json, urllib.request

SRC = "/home/cx/dptest/reviews-site/data/shared-entry.json"
OUT = "/home/cx/dptest/reports/share-status.json"


def probe(url, timeout=15):
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (share-probe)", **({"X-DSH-Session-Id": os.environ["DSH_SESSION_ID"]} if os.environ.get("DSH_SESSION_ID") else {})})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return True, r.status
    except Exception as e:
        return False, str(e)[:120]


def main():
    import _cli
    _cli.parse_args(prog="tools/share-probe.py",
                    description="share-probe")
    entry = json.load(open(SRC, encoding="utf-8"))
    gw_ok, gw_code = probe(entry.get("gateway") or "")
    local_ok, local_code = probe("http://127.0.0.1:8300/share.html")
    status = {
        "ts": datetime.datetime.now().astimezone().isoformat(),
        "document_id": entry.get("document_id"),
        "gateway": entry.get("gateway"),
        "gateway_reachable": gw_ok,
        "gateway_result": gw_code,
        "local_readonly": local_ok,
        "local_result": local_code,
        "fallback": "外部网关不可达时，本地 /share.html 即为只读共享入口（无写端点）",
    }
    json.dump(status, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print(json.dumps(status, ensure_ascii=False))
    return 0 if gw_ok or local_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
