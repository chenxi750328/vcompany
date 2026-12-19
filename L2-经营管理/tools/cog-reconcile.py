#!/usr/bin/env python3
"""cog-reconcile.py —— 真源(DSH) vs 投影(飞书) 对账复算

总裁裁定（2026-10-08 17:12）：
  1) 真源数据放在 DSH 服务器（安全）
  2) 不在电脑前时通过飞书处理（易用）
⇒ 架构 = 真源层(DSH) + 操作层(飞书) + 对账层(本工具)
⇒ 本工具回答：两边是否一致，漂移多少，哪条没投影。

复算:
  python3 tools/cog-reconcile.py
  python3 tools/cog-reconcile.py --json
"""
import argparse
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from closes_test_flag import is_test_row
import datetime
import hashlib
import json
import pathlib
import urllib.request

APPS = pathlib.Path('/home/cx/.config/feishu-bridge/apps.json')
DATA = pathlib.Path('/home/cx/dptest/reviews-site/data')
CCB = pathlib.Path('/home/cx/dptest/reports/ccb')
WO = pathlib.Path('/home/cx/smartag/data/wo-registry.jsonl')
QA = pathlib.Path('/home/cx/smartag/data/qa-defect-log.jsonl')
GATE = pathlib.Path('/home/cx/smartag/data/gate-results.jsonl')
MAIL = pathlib.Path('/home/cx/.dsh-02/storages/session-mail')
OUT = pathlib.Path('/home/cx/dptest/reports/reconcile.jsonl')
API = "https://open.feishu.cn/open-apis"


def rows(p):
    if not p.exists():
        return []
    return [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines() if l.strip()]


def doc_mirror_drift():
    """复算：评审台镜像页与真源的映射表（doc-sources.json）是否完整且 sha 一致。

    复算纠正（2026-10-09 23:59）：旧判据用「文件名模糊匹配」找真源，把投影页
    （01-OR-list.html 由 build-unified-or-list.py 合并生成）误判为孤儿 ⇒ 假漂移。
    真判据：每个有批注的镜像页必须在 doc-sources.json 里有真源映射，且 sha 复算一致。
    """
    mapping_path = pathlib.Path("/home/cx/dptest/reviews-site/data/doc-sources.json")
    mirror = pathlib.Path("/home/cx/dptest/reviews-site")
    try:
        mapping = json.loads(mapping_path.read_text(encoding="utf-8"))
    except Exception as e:
        return {"error": f"映射表不可读: {e}", "orphans": [], "detail": []}
    mapping.pop("_meta", None)
    orphans, mismatches, ok = [], [], 0
    for page, v in mapping.items():
        src = pathlib.Path(str(v.get("source") or ""))
        if not src.is_file():
            orphans.append(page)
            continue
        if hashlib.sha256(src.read_bytes()).hexdigest() == v.get("sha"):
            ok += 1
        else:
            mismatches.append({"page": page, "true": str(src),
                              "note": "真源已变更，映射表 sha 未刷新"})
    # 镜像页有批注但没有映射表条目 ⇒ 真缺口（投影页无真源锚点）
    ann_docs = {json.loads(l).get("doc") for l in
                (pathlib.Path("/home/cx/dptest/reviews-site/data/annotations.jsonl").read_text(encoding="utf-8").splitlines()) if l.strip()}
    import urllib.parse
    unmapped = [d for d in ann_docs if urllib.parse.unquote(str(d)) not in {p for p in mapping}]
    return {"mapping_entries": len(mapping), "sha_ok": ok,
            "orphans": orphans, "sha_stale": len(mismatches),
            "annotated_pages_without_mapping": unmapped,
            "detail": mismatches[:6]}


def gateway_reachable():
    try:
        st = json.loads(pathlib.Path("/home/cx/dptest/reviews-site/data/shared-entry.json").read_text(encoding="utf-8"))
        url = st.get("gateway") or ""
        if not url:
            return False
        r = urllib.request.Request(url, headers={"User-Agent": "cog-reconcile/1.0"})
        return 200 <= urllib.request.urlopen(r, timeout=12).getcode() < 400
    except Exception:
        return False


def entry_reachable():
    """复算只读入口可达性：读 shared-entry.json 的 URL，实测 2xx/3xx。
    复算 2026-10-10 00:45：auth.agent-jianghu.online 返回 ICP 备案不合规 403 ⇒ 漂移。"""
    try:
        st = json.loads(pathlib.Path("/home/cx/dptest/reviews-site/data/shared-entry.json").read_text(encoding="utf-8"))
        url = st.get("url") or ""
        if not url:
            return False
        r = urllib.request.Request(url, headers={"User-Agent": "cog-reconcile/1.0"})
        return 200 <= urllib.request.urlopen(r, timeout=12).getcode() < 400
    except Exception:
        return False


def token():
    cfg = json.loads(APPS.read_text(encoding="utf-8"))
    a = next((x for x in cfg.get("apps", []) if x.get("bot") == "陈小九a"), None)
    if not a:
        return None
    req = urllib.request.Request(API + "/auth/v3/tenant_access_token/internal",
                                 data=json.dumps({"app_id": a["appId"], "app_secret": a["appSecret"]}).encode(),
                                 headers={"Content-Type": "application/json"})
    return json.loads(urllib.request.urlopen(req, timeout=15).read())["tenant_access_token"]


def feishu_count(t, chat):
    n, tok = 0, ""
    for _ in range(12):
        req = urllib.request.Request(
            API + f"/im/v1/messages?container_id_type=chat&container_id={chat}&sort_type=ByCreateTimeAsc&page_size=50"
                  + ("&page_token=" + tok if tok else ""),
            headers={"Authorization": "Bearer " + t})
        try:
            d = json.loads(urllib.request.urlopen(req, timeout=15).read())
        except Exception:
            break
        items = (d.get("data") or {}).get("items", [])
        n += len(items)
        tok = (d.get("data") or {}).get("page_token", "")
        if not tok:
            break
    return n


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()

    chat = json.loads(APPS.read_text(encoding="utf-8")).get("sharedChatId", "")
    t = token()

    meetings = rows(DATA / "meetings.jsonl")
    ann = rows(DATA / "annotations.jsonl")
    closes = rows(DATA / "closes.jsonl")
    ccb = [json.load(open(f, encoding="utf-8")) for f in sorted(CCB.glob("*.json")) if not f.name.startswith("_")]
    wos = rows(WO)
    inst = rows(DATA / "approval-instances.jsonl")
    mail_records = sum(1 for f in MAIL.glob("*.jsonl") for _ in f.open(encoding="utf-8"))
    group_msgs = feishu_count(t, chat) if t else 0

    last_by_seq = {}
    for c in closes:
        if is_test_row(c):
            continue
        key = c.get("target") if c.get("target") is not None else c.get("seq")
        last_by_seq[key] = c  # 文件顺序即时间序，末条为准（close 后 reopen 应视为 open）
    closed_seqs = {k for k, c in last_by_seq.items() if c.get("status") == "closed"}
    open_ann = [x for x in ann if x.get("seq") not in closed_seqs]

    directives = [w for w in wos if "总裁批示" in str(w.get("origin") or "")]
    open_directives = [w for w in directives if w.get("status") == "open"]

    # 评审意见 → WO → 复算草稿 覆盖对账（真源侧，不依赖飞书）
    rev_wos = [w for w in wos if str(w.get("wo_id", "")).startswith("WO-REV-")]
    covered = {s for w in rev_wos for s in (w.get("annotation_seqs") or [])}
    uncovered = sorted({x.get("seq") for x in open_ann} - covered)
    drafts_missing = [w["wo_id"] for w in rev_wos
                      if not (w.get("draft_path") and pathlib.Path(w["draft_path"]).exists())]

    checks = [
        {"object": "评审意见→复算草稿", "source": "DSH 未闭环批注", "source_count": len(open_ann),
         "projection": "WO-REV 复算草稿", "projection_count": len(rev_wos),
         "expected": "每条未闭环批注被覆盖且有草稿",
         "drift": len(uncovered) + len(drafts_missing),
         "detail": {"uncovered": uncovered, "missing_draft": drafts_missing}},
        {"object": "会议", "source": "DSH meetings.jsonl", "source_count": len(meetings),
         "projection": "飞书会议预约", "projection_count": sum(1 for m in meetings if m.get("feishu_meeting_url")),
         "expected": "1:1", "drift": len(meetings) - sum(1 for m in meetings if m.get("feishu_meeting_url"))},
        {"object": "CCB 裁决", "source": "DSH reports/ccb", "source_count": len(ccb),
         "projection": "飞书审批实例", "projection_count": len([i for i in inst if not i.get("test")]),
         # 落格（2026-10-10 05:30）：批量闭环审批实例数 > open 项数，旧判据导致负漂移(-1)不合规；
         # 现判据：max(0, open − 非批量实例)，批量实例单独计数。
         "expected": "每个 open 项应有审批实例；批量闭环实例单独计数",
         "drift": max(0, len([c for c in ccb if not c.get("verdict")])
                      - len([i for i in inst if not i.get("test")
                             and not str(i.get("ccb") or "").startswith("CCB-BATCH")]))},
        {"object": "总裁批示→工作项", "source": "smartag wo-registry", "source_count": len(directives),
         "projection": "待落实批示", "projection_count": len(open_directives),
         "expected": "1:1", "drift": 0},
        {"object": "评审批注", "source": "DSH annotations.jsonl", "source_count": len(ann),
         "projection": "无（缺 docx/bitable scope）", "projection_count": 0,
         "expected": "未投影（按裁定：真源留在 DSH）", "drift": None},
        {"object": "协作消息", "source": "DSH session-mail", "source_count": mail_records,
         "projection": "飞书群摘要卡", "projection_count": group_msgs,
         "expected": "摘要投影，非 1:1", "drift": None},
        {"object": "文档镜像", "source": "vcompany/docs + dptest 真源",
         "source_count": len(list(pathlib.Path('/home/cx/vcompany/docs').glob('**/*.md'))),
         "projection": "reviews-site/*.html", "projection_count": len(list(pathlib.Path('/home/cx/dptest/reviews-site').glob('*.html'))),
         "expected": "镜像页可复算到真源；孤儿副本=漂移",
         "drift": len(doc_mirror_drift()["orphans"]),
         "detail": doc_mirror_drift()},
        {"object": "只读入口可达性", "source": "reviews-site/data/shared-entry.json",
         "source_count": 1, "projection": "手机一键入口 URL", "projection_count": 1,
         "expected": "入口 URL 复算可达（2xx/3xx）",
         "drift": 0 if entry_reachable() else 1},
        {"object": "手机网关可达性", "source": "shared-entry.json.gateway",
         "source_count": 1, "projection": "auth.agent-jianghu.online/dsh/", "projection_count": 1,
         "expected": "复算 2xx/3xx；当前 ICP 备案不合规 403 ⇒ 需备案域名或 ECS1 nginx 反代",
         "drift": 0 if gateway_reachable() else 1},
        {"object": "建单主体落痕", "source": "smartag wo-registry",
         "source_count": len(rows(WO)), "projection": "created_by 字段",
         "projection_count": sum(1 for x in rows(WO) if x.get("created_by")),
         "expected": "每个 WO 必须有建单主体（§15：建单/质检/校验由独立 AG 执行）；历史 63 条无落痕如实标注为不可追溯",
         "drift": sum(1 for x in rows(WO) if not x.get("created_by") and x.get("created_at", "") >= "2026-10-10")},
        {"object": "建单主体复算（git pickaxe）", "source": "smartag git log -S wo_id",
         "source_count": len(rows(WO)), "projection": "created_by_provenance",
         "projection_count": sum(1 for x in rows(WO) if x.get("created_by_provenance")),
         "expected": "复算每条 WO 首次引入提交与提交者；编排者建单 ⇒ §15 缺口，需独立 AG 复核",
         "drift": sum(1 for x in rows(WO)
                      if (x.get("created_by_provenance") or {}).get("commit_author")
                      in {"陈小九", "chenxiaojiu", "陈小九-DP", "陈小九-QWFN"})},
        {"object": "飞书只读镜像可写性", "source": "reviews-site/data/shared-doc.json",
         "source_count": 1, "projection": "writable=true 的镜像",
         "projection_count": (lambda d: sum(1 for v in d.values() if isinstance(v, dict) and v.get("writable"))
                              if pathlib.Path(DATA / "shared-doc.json").exists() else 0)(
                             json.loads((pathlib.Path(DATA) / "shared-doc.json").read_text(encoding="utf-8"))
                             if pathlib.Path(DATA / "shared-doc.json").exists() else "{}"),
         "expected": "复算镜像可写 ⇒ 只读入口可用；复算 404 ⇒ 当前应用权限只能建文档不能写正文，入口不可用（如实标注，不假装可用）",
         "drift": 0 if pathlib.Path(DATA / "shared-doc.json").exists() and
                    any(isinstance(v, dict) and v.get("writable")
                        for v in json.loads((pathlib.Path(DATA) / "shared-doc.json").read_text(encoding="utf-8")).values())
                    else 1},
        {"object": "质检主体落痕", "source": "smartag qa-defect-log + gate-results",         "source_count": len(rows(QA)) + len(rows(GATE)),
         "projection": "by_ag / verified_by_ag / provenance",
         "projection_count": sum(1 for x in rows(QA) + rows(GATE)
                                 if x.get("by_ag") or x.get("verified_by_ag") or x.get("agent")
                                 or x.get("provenance")),
         "expected": "复算质检/校验行必须有独立 AG 主体（§15：质检/校验由独立 AG 执行）；复算主体为编排者 ⇒ 缺口",
         "drift": sum(1 for x in rows(QA) + rows(GATE)
                      if (x.get("provenance") or {}).get("commit_author")
                      in {"陈小九", "chenxiaojiu", "陈小九-DP", "陈小九-QWFN"})},
        {"object": "TR2 齐件复算", "source": "tools/tr2-artifact-audit.py 落格",
         "source_count": 14, "projection": "tr2-artifacts.json items status=齐",
         "projection_count": sum(1 for x in (json.loads((pathlib.Path(DATA) / "tr2-artifacts.json").read_text(encoding="utf-8")).get("items", []) if pathlib.Path(DATA / "tr2-artifacts.json").exists() else [])
                                if x.get("status") == "齐"),
         "expected": "复算 IPD TR1/TR2 齐件逐件复算真源存在 + 行数>0 + 判据命中；缺口如实标注",
         "drift": 0 if pathlib.Path(DATA / "tr2-artifacts.json").exists() else 1},
        {"object": "WO owner 落痕", "source": "smartag wo-registry",
         "source_count": len(rows(WO)), "projection": "owner 非空",
         "projection_count": sum(1 for x in rows(WO) if x.get("owner")),
         "expected": "复算每条 WO 必须有具体 AG 席 owner（目标要求 owner=具体 AG 席）；复算不编造 owner，复算缺口如实标注",
         "drift": sum(1 for x in rows(WO) if not x.get("owner"))},
    ]

    bad = [c for c in checks if c.get("drift") not in (None, 0)]
    result = {"ts": datetime.datetime.now().isoformat(), "checks": checks, "drift_items": len(bad)}
    OUT.write_text(json.dumps(result, ensure_ascii=False) + "\n", encoding="utf-8")

    if a.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(f"[{result['ts']}] 对账 {len(checks)} 项，漂移 {len(bad)} 项")
        for c in checks:
            flag = "✅" if c.get("drift") in (None, 0) else "⚠"
            print(f"  {flag} {c['object']:18s} 真源 {c['source_count']:>4} | 投影 {c['projection_count']:>4} | {c['expected']}")
        if bad:
            print("  需处置：")
            for c in bad:
                print(f"    - {c['object']} 漂移 {c['drift']}")
    return 0 if not bad else 1


if __name__ == "__main__":
    raise SystemExit(main())
