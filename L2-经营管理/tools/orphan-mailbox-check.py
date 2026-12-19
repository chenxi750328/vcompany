#!/usr/bin/env python3
"""orphan-mailbox-check · 孤悬信箱盘查（只读 · 零写入 · 不重启）

背景（2026-11-24）：`session_inbox` 对带前缀 sid 只读一个文件
（`canonicalSid(raw)===raw` 时 `queueFile(cto) === queueFile(raw)`），
落在截断名 / 错后缀文件里的真实消息对该会话**永久不可见**。
DP 实例：陈方锦给 DP 的 0443 两轮评审回报 2 条，DP 从未收到。
陈正飞全库普查：34 个孤悬文件 / 49 条收不到的消息（10-26 ~ 11-23）。

**关键教训（陈正飞 2026-11-24 踩过）**：不能只看"文件名像不像 uuid"——
`session-xxxx-2e8f-4ba1-…jsonl` 是**完全合法的 uuid 形态**，但那个会话不存在。
判据必须是 **「文件名里的 sid 是否真实存在」**。

本工具只做检测与清单，**不改读路径、不改任何信箱文件、不写任何会话数据**。

用法：
  python3 tools/orphan-mailbox-check.py --scan            # 人类可读清单
  python3 tools/orphan-mailbox-check.py --scan --json     # 机读
  python3 tools/orphan-mailbox-check.py --selftest        # 4 正 3 负，临时目录，不碰真实信箱

退出码：0 = 无孤悬；1 = 有孤悬消息（需人工认领）；2 = 用法错
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

def _mailbox_files(mail_dir):
    """白名单取邮件箱文件：session-* 前缀 或 裸 uuid / 裸 8 位；其余一律排除。

    为什么白名单而不是黑名单（陈正飞 2026-11-24 发现）：同目录里躺着
    gpu-mutex-warnings.jsonl（4419 行 GPU guard-state 日志），扩展名 .jsonl、
    不在任何保留名单里 ⇒ 被当成信箱扫进去，把 `to` 空值数从 16 灌成 4435。
    以后同目录还可能塞别的日志，黑名单永远追不上。
    """
    if not os.path.isdir(mail_dir):
        return [], []
    keep, drop = [], []
    for f in sorted(os.listdir(mail_dir)):
        if not f.endswith(".jsonl") or f in RESERVED:
            continue
        kind, _ = classify(f)
        if kind != "other":
            keep.append(f)
            continue
        # 名字完全不像信箱：再看内容——含 from/text 的行仍是"投错名的真消息"，不能丢
        rows, _bad = read_rows(os.path.join(mail_dir, f))
        if any(("from" in r) or ("text" in r) for r in rows):
            keep.append(f)          # 保留为可疑文件（它本身就是孤悬成因之一）
        else:
            drop.append(f)          # 纯日志（如 gpu-mutex-warnings.jsonl）⇒ 真排除
    return keep, drop


def _home():
    """每次调用现读环境变量（自测会临时改 DSH_HOME；import 时固化会读到真实家目录）。"""
    return os.environ.get("DSH_HOME") or os.path.expanduser("~/.dsh-02")


def _mail_dir():
    return os.path.join(_home(), "storages", "session-mail")
RESERVED = {"read.jsonl", "delivered.jsonl", "dead.jsonl"}
UUID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", re.I)


# ── 会话存在性：磁盘目录 ∪ config/dispatch/sessions.json ∪ roster ──
def live_sids(root_hint=None):
    sids = set()
    home = _home()
    for base in [os.path.join(home, "sessions"), os.path.join(home, "archive"),
                 os.path.join(home, "quarantine")]:
        if not os.path.isdir(base):
            continue
        for dirpath, dirnames, _ in os.walk(base):
            for d in dirnames:
                if d.startswith("session-"):
                    sids.add(d)
    return sids


def table_sids(root):
    """config/dispatch/sessions.json + roster 里登记的 sid（dict 或 list 都吃）。"""
    out = set()
    for rel in ("config/dispatch/sessions.json", "reports/smartag-roster.json",
                "config/dispatch/roster.json"):
        p = os.path.join(root, rel)
        if not os.path.isfile(p):
            continue
        try:
            d = json.load(open(p, encoding="utf-8"))
        except Exception:
            continue
        stack = [d]
        while stack:
            cur = stack.pop()
            if isinstance(cur, dict):
                for k, v in cur.items():
                    if isinstance(v, str) and v.startswith("session-"):
                        out.add(v)
                    elif isinstance(v, (dict, list)):
                        stack.append(v)
            elif isinstance(cur, list):
                stack.extend(cur)
    return out


def read_rows(path):
    """返回 (rows, bad_lines)。bad_lines=[(行号, 前40字节可打印)] —— 只报不修。"""
    rows, bad = [], []
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            for lineno, line in enumerate(f, 1):
                line = line.strip()
                if not line:
                    continue
                try:
                    r = json.loads(line)
                except Exception:
                    bad.append((lineno, repr(line[:40])))
                    continue
                if isinstance(r, dict):
                    rows.append(r)
    except OSError:
        pass
    return rows, bad


def classify(name):
    """返回 (kind, sid)。

    kind ∈ uuid / short8 / truncated / deadbeef / alias_uuid / alias_short8 / other
    - 带 session- 前缀：uuid / short8 / truncated / deadbeef
    - **不带前缀**（裸 uuid / 裸 8 位）= 历史 dispatch-poll 落盘形态 ⇒ alias_*，sid 归一补前缀
      （这类文件同样不被 session_inbox 读取：exec 传进来的永远是带前缀的会话 id）
    """
    if not name.endswith(".jsonl"):
        return "other", None
    stem = name[: -len(".jsonl")]
    if not stem.startswith("session-"):
        if UUID_RE.match(stem):
            return "alias_uuid", "session-" + stem
        if re.fullmatch(r"[0-9a-f]{8}", stem, re.I):
            return "alias_short8", "session-" + stem
        if re.match(r"^[0-9a-f]{8}-", stem, re.I):
            return "alias_truncated", "session-" + stem   # 裸前缀 + uuid 截断
        return "other", stem
    sid = stem
    body = stem[len("session-"):]
    if UUID_RE.match(body):
        return "uuid", sid                      # uuid 形态（是否真实存在另行判定）
    if re.fullmatch(r"[0-9a-f]{8}", body, re.I) and "dead" not in body:
        return "short8", sid                    # 只留前 8 位
    if "dead-beef" in body.lower():
        return "deadbeef", sid
    if UUID_RE.match(body[:36]) is None and len(body) < 36:
        return "truncated", sid                 # uuid 被截断
    return "other", sid


def scan(mail_dir=None, root="/home/cx/dptest"):
    mail_dir = mail_dir or _mail_dir()
    known = {d[len("session-"):] for d in live_sids()} | {s[len("session-"):] for s in table_sids(root)}
    known_full = {("session-" + k) for k in known}

    files, excluded = _mailbox_files(mail_dir)

    invalid_json = []   # 非法 JSON 行（只报不修；readJsonl 已单行跳过，不连坐）
    canonical = {}      # sid -> set(ids)
    suspects = []       # (file, kind, sid, rows)
    for f in files:
        path = os.path.join(mail_dir, f)
        kind, sid = classify(f)
        rows, bad = read_rows(path)
        if bad:
            invalid_json.append({"file": f, "bad_lines": len(bad), "samples": bad[:3]})
        if kind == "uuid" and sid in known_full:
            canonical[sid] = {r.get("id") for r in rows if r.get("id")}
        else:
            suspects.append({"file": f, "kind": kind, "sid": sid, "rows": rows})

    canon_ids = set().union(*canonical.values()) if canonical else set()
    out = {"mail_dir": mail_dir, "canonical_files": len(canonical), "suspect_files": [],
           "orphan_messages": [], "invalid_json": invalid_json,
           "scanned_files": len(files), "excluded_files": excluded}
    for s in suspects:
        ids = [r.get("id") for r in s["rows"] if r.get("id")]
        orphan = [r for r in s["rows"] if r.get("id") and r.get("id") not in canon_ids]
        # 文件名里的 sid 是否存在（这是判据核心，不是名字形态）
        exists = bool(s["sid"] and s["sid"] in known_full)
        prefix_owner = None
        if s["sid"]:
            body8 = s["sid"][len("session-"):][:8]
            hits = [k for k in known_full if k[len("session-"):][:8] == body8]
            if hits:
                prefix_owner = sorted(hits)  # 前缀指向哪些真会话（可能多个 ⇒ 不能按前缀模糊并入）
        out["suspect_files"].append({
            "file": s["file"], "kind": s["kind"], "sid": s["sid"],
            "sid_exists": exists, "messages": len(s["rows"]),
            "orphans": len(orphan), "prefix_owner": prefix_owner,
        })
        for r in orphan:
            out["orphan_messages"].append({
                "file": s["file"], "id": r.get("id"), "from": r.get("from"),
                "ts": r.get("ts"), "text": str(r.get("text") or "")[:80],
                "prefix_owner": prefix_owner,
            })
    out["orphan_total"] = len(out["orphan_messages"])
    return out


# ── `to` 字段形态分布（另一维：文件可读性 ≠ 收件人有效） ──
def classify_to(to):
    """返回 kind ∈ empty / full / bare_uuid / bare8 / truncated / garbage"""
    t = (to or "").strip()
    if not t:
        return "empty"
    body = t[len("session-"):] if t.startswith("session-") else t
    if UUID_RE.match(body):
        return "full" if t.startswith("session-") else "bare_uuid"
    if re.fullmatch(r"[0-9a-f]{8}", body, re.I):
        return "bare8"
    if t.startswith("session-") or UUID_RE.match(body[:23] or "-"):
        return "truncated"
    return "garbage"


def _looks_like_message(r):
    """消息形状判据：有 id，且至少有一个消息字段（text / from / to）。

    gpu-mutex-warnings.jsonl 的行全是 {ts, action, models, vram_free_mib, policy} ⇒ 判为非消息。
    这条按内容判、不按文件名判 —— 将来谁往同目录塞日志都污染不到分母。
    """
    if not isinstance(r, dict) or not r.get("id"):
        return False
    return any(k in r for k in ("text", "from", "to"))


def scan_to_shapes(mail_dir=None, root="/home/cx/dptest"):
    """全库扫 `to` 形态。区分两件事：① sid 是否有效 ② 消息落在哪个文件（别名文件永不被读）。"""
    mail_dir = mail_dir or _mail_dir()
    known = {"session-" + d[len("session-"):] for d in live_sids()} | table_sids(root)
    buckets = {}
    detail = []
    skipped_nonmsg = 0   # 非消息行（无 id 且无 text/from/to）——不论落在哪个文件都不进分母
    files, excluded = _mailbox_files(mail_dir)
    for f in files:
        kind_f, sid_f = classify(f)
        for r in read_rows(os.path.join(mail_dir, f))[0]:
            if not _looks_like_message(r):
                skipped_nonmsg += 1
                continue
            k = classify_to(r.get("to"))
            buckets[k] = buckets.get(k, 0) + 1
            if k in ("truncated", "garbage", "bare8", "bare_uuid"):
                canon = r.get("to") or ""
                if not canon.startswith("session-") and UUID_RE.match(canon):
                    canon = "session-" + canon
                valid = canon in known
                detail.append({"file": f, "file_kind": kind_f, "to": r.get("to"), "to_kind": k,
                               "sid_valid": valid, "id": r.get("id"), "from": r.get("from"),
                               "ts": r.get("ts"), "text": str(r.get("text") or "")[:60]})
    return {"mail_dir": mail_dir, "buckets": buckets, "detail": detail,
            "detail_total": len(detail), "scanned_files": len(files), "excluded_files": excluded,
            "skipped_nonmessage_rows": skipped_nonmsg}


def print_to_shapes(res):
    print(f"`to` 字段形态分布（{res['mail_dir']}）")
    print(f"范围: 扫 {res.get('scanned_files','?')} 个信箱文件；排除非信箱 {len(res.get('excluded_files') or [])} 个"
          + (f" = {', '.join(res['excluded_files'][:5])}" if res.get("excluded_files") else ""))
    for k in ("empty", "full", "bare_uuid", "bare8", "truncated", "garbage"):
        if k in res["buckets"]:
            print(f"  {k:10} {res['buckets'][k]}")
    print(f"\n非完整 sid 明细 {res['detail_total']} 条：")
    for d in res["detail"][:40]:
        print(f"  [{d['to_kind']:9}] sid有效={'是' if d['sid_valid'] else '否'}  to={str(d['to'])[:44]}")
        print(f"              文件={d['file'][:52]}  from={str(d['from'])[:22]}  {d['text'][:40]}")
    if res["detail_total"] > 40:
        print(f"  …另有 {res['detail_total']-40} 条")


def print_human(res):
    print(f"信箱目录: {res['mail_dir']}")
    print(f"范围: 扫 {res.get('scanned_files','?')} 个信箱文件；排除非信箱 {len(res.get('excluded_files') or [])} 个"
          + (f" = {', '.join(res['excluded_files'][:5])}" if res.get("excluded_files") else ""))
    print(f"正规信箱文件: {res['canonical_files']} 个；可疑文件: {len(res['suspect_files'])} 个")
    for s in res["suspect_files"]:
        tag = "存在" if s["sid_exists"] else "不存在"
        own = ",".join(x[:24] for x in (s["prefix_owner"] or [])) or "无"
        print(f"  [{s['kind']:9}] 会话{tag}  {s['file']}")
        print(f"             消息={s['messages']} 孤悬={s['orphans']} 前缀指向={own}")
    print(f"\n孤悬消息合计: {res['orphan_total']} 条")
    for m in res["orphan_messages"][:50]:
        print(f"  - {m['ts']}  from={str(m['from'])[:26]}  {m['text'][:60]}")
    if res["orphan_total"] > 50:
        print(f"  …另有 {res['orphan_total']-50} 条（--json 看全量）")
    inv = res.get("invalid_json") or []
    print(f"\n非法 JSON 行（只报不修；readJsonl 单行跳过不连坐）：{len(inv)} 个文件")
    for x in inv[:10]:
        print(f"  - {x['file']}  坏行 {x['bad_lines']} 处  例：行{x['samples'][0][0]} {x['samples'][0][1][:40]}")


def selftest():
    """4 正 3 负：造临时信箱目录，验证分类与孤悬判定（不碰真实数据）。"""
    tmp = tempfile.mkdtemp(prefix="orphan-test-")
    mail = os.path.join(tmp, "mail")
    os.makedirs(mail)
    sess = os.path.join(tmp, "sessions", "--p--", "session-aaaaaaaa-1111-4111-8111-111111111111")
    os.makedirs(sess)
    canonical_sid = "session-aaaaaaaa-1111-4111-8111-111111111111"
    files = {
        canonical_sid + ".jsonl": [{"id": "m1", "from": "x", "ts": "t", "text": "正常"}],
        "session-aaaaaaaa.jsonl": [{"id": "m2", "from": "y", "ts": "t", "text": "8位截断"}],
        "session-aaaaaaaa-2222-4222-8222-222222222222.jsonl": [{"id": "m3", "from": "z", "ts": "t", "text": "错后缀"}],
        "session-dead-beef-0000-0000-0000-000000000000.jsonl": [{"id": "m4", "from": "t", "ts": "t", "text": "测试残留"}],
        "read.jsonl": [{"id": "m1", "ts": "t"}],
    }
    # 坏行文件：合法行 + 一行 80 个 NUL（readJsonl 单行跳过，不连坐）
    bad_name = "session-aaaaaaaa-3333-4333-8333-333333333333.jsonl"
    with open(os.path.join(mail, bad_name), "w", encoding="utf-8") as f:
        f.write(json.dumps({"id": "m5", "from": "q", "ts": "t", "text": "好行"}) + "\n")
        f.write("\0" * 80 + "\n")
    for name, rows in files.items():
        with open(os.path.join(mail, name), "w", encoding="utf-8") as f:
            for r in rows:
                f.write(json.dumps(r) + "\n")

    old_home = os.environ.get("DSH_HOME")
    os.environ["DSH_HOME"] = tmp
    res = scan(mail_dir=mail, root=tmp)
    os.environ["DSH_HOME"] = old_home if old_home is not None else ""

    kinds = {s["file"]: (s["kind"], s["sid_exists"]) for s in res["suspect_files"]}
    cases = [
        ("正1 正规文件被认作正规", res["canonical_files"], 1),
        ("正2 8位截断识别", kinds.get("session-aaaaaaaa.jsonl", ("", None))[0], "short8"),
        ("正3 错后缀识别为 uuid 但会话不存在",
         (kinds.get("session-aaaaaaaa-2222-4222-8222-222222222222.jsonl", ("", None))), ("uuid", False)),
        ("正4 dead-beef 识别", kinds.get("session-dead-beef-0000-0000-0000-000000000000.jsonl", ("", None))[0], "deadbeef"),
        ("负1 孤悬消息数 = 4（不含正规文件那条；含坏行文件里的合法行 m5）", res["orphan_total"], 4),
        ("负2 前缀指向必须命中真会话", bool([s for s in res["suspect_files"] if s["prefix_owner"]]), True),
        ("负3 read.jsonl 不得被当信箱文件", any(s["file"] == "read.jsonl" for s in res["suspect_files"]), False),
        ("负4 非法 JSON 行被盘点出来（只报不修）",
         [x["file"] for x in res.get("invalid_json", [])], ["session-aaaaaaaa-3333-4333-8333-333333333333.jsonl"]),
        ("负5 坏行文件的合法行仍被计入孤悬", 
         [x["orphans"] for x in res["suspect_files"] if x["file"].startswith("session-aaaaaaaa-3333")], [1]),
    ]
    # ── 同目录非信箱文件：纯日志必须排除；坏名字但含消息必须保留（陈正飞 2026-11-24 发现） ──
    junk_mail = os.path.join(tmp, "mail3")
    os.makedirs(junk_mail)
    with open(os.path.join(junk_mail, "gpu-mutex-warnings.jsonl"), "w", encoding="utf-8") as f:
        for i in range(3):
            f.write(json.dumps({"ts": "t", "action": "guard-state", "vram_free_mib": 4427}) + "\n")
    with open(os.path.join(junk_mail, "--home-cx-dptest--.jsonl"), "w", encoding="utf-8") as f:
        f.write(json.dumps({"id": "g1", "from": "x", "to": "--home-cx-dptest--", "ts": "t", "text": "投错名的真消息"}) + "\n")
    os.environ["DSH_HOME"] = tmp
    junk_res = scan(mail_dir=junk_mail, root=tmp)
    os.environ["DSH_HOME"] = old_home if old_home is not None else ""
    junk_names = [x["file"] for x in junk_res["suspect_files"]]
    cases += [
        ("负9 纯日志 .jsonl 不得被当信箱（gpu-mutex-warnings）",
         junk_res["excluded_files"], ["gpu-mutex-warnings.jsonl"]),
        ("负10 坏名字但含消息的文件必须保留为可疑（不得当垃圾丢掉）",
         junk_names, ["--home-cx-dptest--.jsonl"]),
    ]

    # ── 消息形状过滤：同目录塞 4400 行非消息日志，--to-shapes 的 empty 不得变化 ──
    noise_mail = os.path.join(tmp, "mail4")
    os.makedirs(noise_mail)
    with open(os.path.join(noise_mail, canonical_sid + ".jsonl"), "w", encoding="utf-8") as f:
        f.write(json.dumps({"id": "e1", "from": "x", "ts": "t", "text": "真消息，缺 to"}) + "\n")
        f.write(json.dumps({"id": "e2", "from": "x", "to": "session-aaaaaaaa-1111-4111-8111-111111111111", "ts": "t", "text": "真消息"}) + "\n")
        for i in range(4400):
            f.write(json.dumps({"ts": "t", "action": "guard-state", "vram_free_mib": 4427}) + "\n")
    os.environ["DSH_HOME"] = tmp
    noise_res = scan_to_shapes(mail_dir=noise_mail, root=tmp)
    os.environ["DSH_HOME"] = old_home if old_home is not None else ""
    cases += [
        ("负11 4400 行非消息日志不得进入 to 桶（empty 仍为 1）", noise_res["buckets"].get("empty"), 1),
        ("负12 非消息行数被单独计数而不是静默丢弃", noise_res.get("skipped_nonmessage_rows"), 4400),
        ("负13 真消息仍被计入（full=1 / empty=1 合计 2）", sum(noise_res["buckets"].values()), 2),
    ]

    # ── `to` 形态自测（临时目录里造 6 类，走真实的 scan_to_shapes，不是只测辅助函数） ──
    to_mail = os.path.join(tmp, "mail2")
    os.makedirs(to_mail)
    to_rows = [
        {"id": "t1", "to": "", "from": "a", "ts": "t"},
        {"id": "t2", "to": "session-aaaaaaaa-1111-4111-8111-111111111111", "from": "a", "ts": "t"},
        {"id": "t3", "to": "aaaaaaaa-1111-4111-8111-111111111111", "from": "a", "ts": "t"},
        {"id": "t4", "to": "aaaaaaaa", "from": "a", "ts": "t"},
        {"id": "t5", "to": "session-aaaaaaaa-1111-41", "from": "a", "ts": "t"},
        {"id": "t6", "to": "--home-cx-dptest--", "from": "a", "ts": "t"},
    ]
    with open(os.path.join(to_mail, canonical_sid + ".jsonl"), "w", encoding="utf-8") as f:
        for r in to_rows:
            f.write(json.dumps(r) + "\n")
    os.environ["DSH_HOME"] = tmp          # 前面 res=scan() 之后已还原，这里要再设一次
    ts_res = scan_to_shapes(mail_dir=to_mail, root=tmp)
    os.environ["DSH_HOME"] = old_home if old_home is not None else ""
    b = ts_res["buckets"]
    cases += [
        ("正5 to 六类形态各 1 条", [b.get(k, 0) for k in ("empty", "full", "bare_uuid", "bare8", "truncated", "garbage")],
         [1, 1, 1, 1, 1, 1]),
        ("负6 截断 to 标 sid_valid=否", [d["sid_valid"] for d in ts_res["detail"] if d["to_kind"] == "truncated"], [False]),
        ("负7 裸完整 uuid 标 sid_valid=是（sid 有效，只是文件不被读）",
         [d["sid_valid"] for d in ts_res["detail"] if d["to_kind"] == "bare_uuid"], [True]),
        ("负8 垃圾 to 不得被归成 truncated", classify_to("--home-cx-dptest--"), "garbage"),
    ]

    ok = 0
    for name, got, want in cases:
        good = got == want
        ok += good
        print(f"[{'PASS' if good else 'FAIL'}] {name} :: 实测={got} 期望={want}")
    print(f"\n自测 {ok}/{len(cases)} 通过")
    shutil.rmtree(tmp, ignore_errors=True)
    return 0 if ok == len(cases) else 1


def main():
    ap = argparse.ArgumentParser(description="孤悬信箱盘查（只读）")
    ap.add_argument("--scan", action="store_true")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--mail-dir", default=None)
    ap.add_argument("--to-shapes", action="store_true", help="扫 `to` 字段形态分布")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--claim-list", action="store_true",
                    help="出「前缀→真会话→条数→建议动作」归并清单（只读；执行前须 VP 逐批批）")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    if a.to_shapes:
        r = scan_to_shapes(mail_dir=a.mail_dir)
        if a.json:
            print(json.dumps(r, ensure_ascii=False, indent=1))
        else:
            print_to_shapes(r)
        return 0
    if a.claim_list:
        # VP 2026-11-24 04:10 三：准出清单，归并动作逐个批次由 VP 签。
        import subprocess as _sp
        tool = os.path.join(os.path.dirname(os.path.abspath(__file__)), "mailbox-claim-list.py")
        cmd = [sys.executable, tool] + (["--json"] if a.json else [])
        return _sp.run(cmd).returncode
    if not a.scan:
        print("用法：--scan [--json] | --to-shapes [--json] | --selftest | --claim-list [--json]",
              file=sys.stderr)
        return 2
    res = scan(mail_dir=a.mail_dir)
    if a.json:
        print(json.dumps(res, ensure_ascii=False, indent=1))
    else:
        print_human(res)
    return 1 if res["orphan_total"] else 0


if __name__ == "__main__":
    sys.exit(main())
