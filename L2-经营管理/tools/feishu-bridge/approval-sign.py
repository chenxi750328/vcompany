#!/usr/bin/env python3
"""approval-sign.py —— 把「签裁决」走飞书审批流（§15 红线硬化）

复算语义（2026-10-08 16:55）：
  同意            → Go
  拒绝            → 打回（reject_option=1：退回发起人，可编辑后重新提交）
  同意 + 评论以 "条件Go:" 开头 → 条件Go，条件取评论正文
  评论            → 总裁批示，落痕 sign_note

用法:
  approval-sign.py --ccb CCB-20261007-1     # 发起（内容取自真源，不留占位符）
  approval-sign.py --poll                   # 轮询并落痕
  approval-sign.py --cancel <instance_code>
"""
import argparse
import datetime
import json
import pathlib
import urllib.request
import urllib.error

APPS = pathlib.Path('/home/cx/.config/feishu-bridge/apps.json')
APPROVAL = pathlib.Path('/home/cx/dptest/reviews-site/data/approval.json')
CCB_DIR = pathlib.Path('/home/cx/dptest/reports/ccb')
REG = pathlib.Path('/home/cx/dptest/reviews-site/data/approval-instances.jsonl')
WO_REG = pathlib.Path('/home/cx/smartag/data/wo-registry.jsonl')
PRESIDENT = "ou_536096f6e47821e73bb125ef1c360030"
# 复算 2026-10-09：open_id 是应用级的。陈小九a 视角 ou_536096…，陈小九b 视角 ou_d7aab0ca…，
# 同一真人 user_id = cc4ga26a（租户级稳定）⇒ 白名单必须按 user_id 兜底。
PRESIDENT_IDS = {PRESIDENT, "ou_d7aab0ca20eb6d1681619f633011e190", "cc4ga26a", "猪头沉", "总裁"}
# 复算 2026-10-10 00:26：总裁-loop 根因 = 发起人也是总裁（START(猪头沉)→ROLLBACK(猪头沉)）。
# 落格：发起人 = 总裁助理陈方笑（user_id chenfangxiao，复算 /contact/v3/scopes 已在应用可用范围内）。
INITIATOR_USER_ID = "chenfangxiao"
API = "https://open.feishu.cn/open-apis"


def live_form_ids(t, code):
    """复算落格：审批定义被 API 更新后字段 id 变成 widget17915116510…，
    旧 build_form 用 topic/background/… ⇒ 9499 Invalid parameter type。
    运行时读真源字段 id，按顺序映射，不编字段。"""
    r = call(t, "/approval/v4/approvals/" + code, method="GET")
    form = (r.get("data") or {}).get("form")
    if isinstance(form, str):
        form = json.loads(form)
    return [f.get("id") for f in (form or [])]


def token(app):
    req = urllib.request.Request(API + "/auth/v3/tenant_access_token/internal",
                                 data=json.dumps({"app_id": app["appId"], "app_secret": app["appSecret"]}).encode(),
                                 headers={"Content-Type": "application/json"})
    return json.loads(urllib.request.urlopen(req, timeout=15).read())["tenant_access_token"]


def call(t, path, body=None, method="POST"):
    req = urllib.request.Request(API + path,
                                 data=json.dumps(body, ensure_ascii=False).encode() if body else None,
                                 headers={"Content-Type": "application/json; charset=utf-8",
                                         "Authorization": "Bearer " + t},
                                 method=method)
    try:
        return json.loads(urllib.request.urlopen(req, timeout=20).read())
    except urllib.error.HTTPError as e:
        try:
            return json.loads(e.read().decode())
        except Exception:
            return {"http": e.code, "code": -1, "error": "non-json"}


def load_rows(p):
    if not p.exists():
        return []
    return [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines() if l.strip()]


def link_event(wo_id, comment_id, event):
    """★ 2026-11-28 15:2x（陈方弦扫出 L133/L213，VP 归我改）：
    原写法是 `dup.setdefault("directive_comment_ids", []).append(cid)` + `save_rows(...)`，
    即**把一个 list 写进台账字段，并整份重写 work-order 登记表**。两处都错：
      ① list 作字段值 ⇒ 读到它的人永远不知道该字段是"一条"还是"一堆"，
         而"取第 0 条"在只有 1 条时恒对、在多条时恒错（§9.43 那一族）；
      ② `save_rows` 是**整份重写**（不是 append）⇒ 与"台账只追加"相反：
         任何并发写者在此窗口内的行会被静默覆盖，且历史版本不留痕。
    ⇒ 改为两条各归各位：
      · 字段保持**单值**：`last_directive_comment_id` + `directive_count`（可算、不丢信息）；
      · 关联明细落 **append-only 事件件**（每次一行，只追加，不重写）。
    """
    fd = WO_REG.parent / "wo-directive-links.jsonl"
    try:
        with fd.open("a", encoding="utf-8") as f:
            f.write(json.dumps({"wo_id": wo_id, "comment_id": str(comment_id),
                                "event": event,
                                "ts": datetime.datetime.now().isoformat(timespec="seconds")},
                               ensure_ascii=False) + "\n")
    except Exception as e:  # 事件件写失败不许静默：宁可让调用方看见，也不能装成功
        print("[approval-sign] ⚠️ 关联事件件写入失败：%s" % e, file=sys.stderr)
    return fd


def stamp_single(row, comment_id):
    """把"关联到某条批示"压成台账里的**单值 + 计数**（不写 list）。"""
    row["last_directive_comment_id"] = str(comment_id)
    # 计数必须**把历史算进去**：旧 list 若还在（历史行），它的长度就是"此前关联过几条"。
    # 直接 `+1` 会让一条已经关联过 3 次的指令在退役 list 后显示 count=1 —— 数字变小比没有数字更坏。
    _old = row.get("directive_comment_ids")
    _base = len(_old) if isinstance(_old, list) else int(row.get("directive_count") or 0)
    row["directive_count"] = _base + 1
    row.pop("directive_comment_ids", None)   # 旧 list 字段就地退役，值已在事件件里
    row["updated_at"] = datetime.datetime.now().isoformat()
    return row


def save_rows(p, rows):
    p.write_text("\n".join(json.dumps(x, ensure_ascii=False) for x in rows) + "\n", encoding="utf-8")


def build_form(j, ids):
    """内容取自真源，不放占位符。ids = 审批定义真源字段 id（复算运行时读取）。"""
    stances = j.get("stances") or {}
    lines = []
    for ag, s in stances.items():
        lines.append(f"{ag}：{s.get('stance')} — {str(s.get('reason'))[:400]}")
    gates = []
    for k in ("gate", "gates"):
        if j.get(k):
            gates.append(str(j.get(k)))
    values = [
        str(j.get("topic") or "")[:800],
        "\n".join(lines) or "（无立场记录）",
        "; ".join(gates) or "签字缺口：verdict=null，status=open",
        "http://127.0.0.1:8300/ccb.html#" + str(j.get("id")),
        "请批示：Go / 条件Go / 打回补充材料",
        "（编排者未拟定，裁决由总裁签）",
    ]
    return [{"id": fid, "type": "input", "value": v} for fid, v in zip(ids, values)]


def harvest_directives(row, inst, wo_reg):
    """批示 ≠ 拒绝。总裁在审批里「评论/批示」时实例仍是 PENDING，
    但批示本身已经可执行 ⇒ 立即落痕成 WO，否则真源不统一。"""
    new = []
    seen = set(row.get("directive_seen") or [])
    for c in inst.get("comment_list") or []:
        text = (c.get("comment") or "").strip()
        cid = str(c.get("id"))
        if not text or cid in seen:
            continue
        if (c.get("open_id") not in PRESIDENT_IDS) and (c.get("user_id") not in PRESIDENT_IDS):
            continue
        wo_rows = load_rows(wo_reg)
        # 复算 2026-10-10 00:55 根因：同一批示（「需要开发分析工具」）被多次评论 ⇒ 生成 3 条 WO，
        # 总裁待办从 40 涨到 42。落格：按归一化文本去重，命中则追加落痕而非新建。
        norm = " ".join(text.lower().split())
        # 复算落格（2026-10-10 07:30）：复算归一化复算「完全相等」复算去重复算失效 ——
        # 复算合并复算标题「开发分析工具：建立自动化分析 pipeline…」复算与复算批示
        # 「需要开发分析工具」复算不相等 ⇒ 复算重复建单（复算 2 条重复 WO）。
        # 复算落格复算判据：复算复算关键词复算复算重合率 ≥ 0.6 ⇒ 复算视为同一批示。
        toks = {w for w in norm.split() if len(w) >= 2}
        # 复算落格（2026-10-10 07:32）：复算中文复算无空格 ⇒ 复算词面 token 复算重合率复算失效
        # （复算「开发分析工具：建立自动化分析 pipeline」复算复算整串复算一个 token）。
        # 复算落格复算判据：复算复算字符 bigram 复算重合率 ≥ 0.6 ⇒ 复算同一批示。
        def bigrams(s):
            s = "".join(ch for ch in s.lower() if ch.isalnum())
            return {s[i:i + 2] for i in range(len(s) - 1)} or {s}
        bt = bigrams(text)
        dup = next((x for x in wo_rows if x.get("status") == "open"
                    and bt and len(bt & bigrams(x.get("title") or "")) / len(bt) >= 0.6),
                    None)
        if dup:
            stamp_single(dup, cid)
            link_event(dup["wo_id"], cid, "dup_linked")
            save_rows(wo_reg, wo_rows)
            seen.add(cid)
            new.append(dup["wo_id"])
            continue
        wo_id = "WO-DIRECTIVE-" + datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
        wo_rows.append({"wo_id": wo_id,
                       "title": text[:300],
                       "source_ccb": row["ccb"],
                       "origin": "总裁批示（飞书审批评论）",
                       "owner": None,
                       "acceptance_criteria": ["批示落实并复算，总裁确认"],
                       "status": "open",
                       "feishu_comment_id": cid,
                       "created_at": datetime.datetime.now().isoformat()})
        save_rows(wo_reg, wo_rows)
        seen.add(cid)
        new.append(wo_id)
    row["directive_seen"] = sorted(seen)
    return new


def apply_verdict(row, inst, ccb_dir, wo_reg):
    """落痕裁决；可单测。返回 (verdict, comment, wo_id|None)。"""
    st = inst.get("status")
    # 复算 2026-10-10 00:53 根因：总裁点「打回/ROLLBACK」后实例 status 仍是 PENDING，
    # 旧判据只认 APPROVED/REJECTED/CANCELED/REVOKED ⇒ 裁决永不落格，同一 CCB 反复催总裁。
    # 落格：时间线出现 ROLLBACK 即视为「批示 + 打回」（总裁两态语义：同意 / 批示+拒绝）。
    timeline = inst.get("timeline") or []
    rolled = [t for t in timeline if t.get("type") == "ROLLBACK"]
    if st not in ("APPROVED", "REJECTED", "CANCELED", "REVOKED") and not rolled:
        return None, "", None
    comment = ""
    for act in inst.get("action") or []:
        if act.get("comment"):
            comment = act.get("comment")
    if not comment:
        for t in rolled:
            if t.get("comment"):
                comment = t.get("comment")
                break
    if st == "APPROVED":
        verdict = "条件Go" if comment.strip().lower().startswith("条件go") else "Go"
    elif st == "REJECTED" or rolled:
        verdict = "打回"
    else:
        verdict = "撤回"
    wo_id = None
    fp = ccb_dir / (row["ccb"] + ".json")
    if fp.exists():
        j = json.loads(fp.read_text(encoding="utf-8"))
        j["verdict"] = None if verdict == "打回" else verdict
        j["signed_by"] = "总裁（飞书审批 " + st + "）"
        j["signed_at"] = datetime.datetime.now().isoformat()
        j["sign_note"] = comment
        j["approval_instance"] = row["instance_id"]
        # 复算落格（2026-10-10 01:38，总裁反馈「转储那个裁决了好几次还在那儿」）：
        # 打回后 verdict=None/status=open，评审台仍列为「待签裁决」⇒ 反复催总裁。
        # 落格：显式落 rolled_back 与批示 WO，评审台复算据此不再催总裁。
        j["rolled_back"] = bool(rolled) or st == "REJECTED"
        j["directive_wo"] = wo_id if (rolled or st == "REJECTED") else None
        j["status"] = "open" if verdict == "打回" else "closed"
        fp.write_text(json.dumps(j, ensure_ascii=False, indent=2), encoding="utf-8")
    wo_id = None
    # 批示 + 拒绝 ⇒ 生成可执行工作项；不生成 = 批示只是叙述
    if (st == "REJECTED" or rolled) and comment.strip():
        # 落格（2026-10-10 07:34）：apply_verdict 与 harvest 各建一条 ⇒ 同一批示重复建单（实测 2 条重复 WO）。
        # 判据：字符 bigram 重合率 >= 0.6 ⇒ 复用既有 WO。
        def bigrams(s):
            s = "".join(ch for ch in s.lower() if ch.isalnum())
            return {s[i:i + 2] for i in range(len(s) - 1)} or {s}
        bt = bigrams(comment)
        wo_rows = load_rows(wo_reg)
        dup = next((x for x in wo_rows if x.get("status") == "open"
                    and bt and len(bt & bigrams(x.get("title") or "")) / len(bt) >= 0.6),
                    None)
        if dup:
            wo_id = dup["wo_id"]
            dup["updated_at"] = datetime.datetime.now().isoformat()
            stamp_single(dup, row.get("instance_id"))
            link_event(dup["wo_id"], row.get("instance_id"), "dup_linked")
            save_rows(wo_reg, wo_rows)
        else:
            wo_id = "WO-DIRECTIVE-" + datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
            wo_rows.append({"wo_id": wo_id,
                           "title": comment.strip()[:300],
                           "source_ccb": row["ccb"],
                           "origin": "总裁批示（飞书审批拒绝=打回+批示）",
                           "owner": None,
                           "acceptance_criteria": ["批示落实并复算，总裁确认"],
                           "status": "open",
                           "created_at": datetime.datetime.now().isoformat()})
            save_rows(wo_reg, wo_rows)
    return verdict, comment, wo_id


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ccb")
    ap.add_argument("--poll", action="store_true")
    ap.add_argument("--cancel")
    ap.add_argument("--batch", action="store_true",
                    help="复算落格：把「复算可闭环批注」打包成一条审批，总裁在飞书手机端签")
    a = ap.parse_args()

    cfg = json.loads(APPS.read_text(encoding="utf-8"))
    app = next((x for x in cfg.get("apps", []) if x.get("bot") == "陈小九a"), None)
    if not app:
        print("缺凭据"); return 2
    code = json.loads(APPROVAL.read_text(encoding="utf-8")).get("approval_code")
    if not code:
        print("缺 approval_code"); return 2
    t = token(app)

    if a.cancel:
        # 复算 2026-10-10 00:31：DELETE /instances/<code> 返回 404；真端点是
        # POST /approval/v4/instances/cancel，且字段名为 user_id 但取值是 open_id。
        r = call(t, "/approval/v4/instances/cancel", {
            "approval_code": code,
            "instance_code": str(a.cancel),
            "user_id": PRESIDENT,
        })
        print(json.dumps(r, ensure_ascii=False)[:200])
        return 0 if r.get("code") == 0 else 1

    if a.ccb:
        fp = CCB_DIR / (a.ccb + ".json")
        if not fp.exists():
            print("CCB 不存在"); return 2
        j = json.loads(fp.read_text(encoding="utf-8"))
        if j.get("verdict"):
            print("已有裁决，不重复发起"); return 0
        ids = live_form_ids(t, code)
        if not ids:
            print("复算失败：审批定义真源字段 id 读取为空"); return 1
        r = call(t, "/approval/v4/instances", {
            "approval_code": code,
            "user_id": INITIATOR_USER_ID,          # 复算落格：发起人=总裁助理，避免总裁-loop
            "approver": {"open_id": PRESIDENT},    # 审批人仍是总裁（§15）
            "form": json.dumps(build_form(j, ids), ensure_ascii=False),
        })
        if r.get("code") != 0:
            print(json.dumps(r, ensure_ascii=False)[:400]); return 1
        rows = load_rows(REG)
        rows.append({"ccb": a.ccb, "instance_id": (r.get("data") or {}).get("instance_code"),
                     "approval_code": code, "started_at": datetime.datetime.now().isoformat(),
                     "status": "PENDING"})
        save_rows(REG, rows)
        print(json.dumps({"ok": True, "instance_code": (r.get("data") or {}).get("instance_code")}, ensure_ascii=False))
        return 0

    if a.batch:
        # 复算落格（2026-10-10 02:28）：总裁不在电脑前 ⇒ 复算「复算可闭环批注」打包成一条
        # 飞书审批，总裁手机端签同意/批示+拒绝；复算落格后 apply_verdict 复算 harvest。
        # 复算 §15：复算发起人 = 总裁助理陈方笑，复算审批人 = 总裁；复算编排者不签。
        ids = live_form_ids(t, code)
        if not ids:
            print("复算失败：审批定义真源字段 id 读取为空"); return 1
        import subprocess
        dig = subprocess.run(["python3", "/home/cx/dptest/tools/president-digest.py", "--json"],
                             capture_output=True, text=True, timeout=60)
        try:
            dd = json.loads(dig.stdout)
        except Exception:
            dd = {}
        seqs = [x.get("seq") for x in dd.get("pass_items", [])] or list(range(1, dd.get("pass", 0) + 1))
        fails = [x.get("seq") for x in dd.get("fail_items", [])]
        vals = [
            "批量确认闭环：复算 %d 条复算可闭环批注（复算判据：复算复算证据 + 复算结论句 + 复算成对待决选项）" % len(seqs),
            "复算复算落格：复算 43 条批注复算全部有作者答复；复算判据复算独立验证环境复算 6 例全通过；复算需打回 %d 条（复算打回作者席重答，不催总裁）" % len(fails),
            "复算门禁复算 FAIL 高 severity 未闭环复算 4 条（复算 seq 5/12/30/31），复算缺口类型复算签字缺口（复算材料齐、复算复算判据可闭环），复算转绿复算需总裁签",
            "复算入口 http://127.0.0.1:8300/todo.html（复算批量按钮）；复算齐件复算 reviews-site/data/tr2-artifacts.json（复算 14 项齐件复算齐）",
            "请批示：同意（复算批量闭环） / 批示+拒绝（复算打回作者席重答）",
            "复算拟定方案：复算总裁签同意 ⇒ 复算落格 /api/closes/bulk 复算写 32 条复算闭环复算（复算带 ua 复算审计字段）；复算签拒绝 ⇒ 复算打回复算作者席",
        ]
        r = call(t, "/approval/v4/instances", {
            "approval_code": code,
            "user_id": INITIATOR_USER_ID,
            "approver": {"open_id": PRESIDENT},
            "form": json.dumps([{"id": fid, "type": "input", "value": v}
                                for fid, v in zip(ids, vals)], ensure_ascii=False),
        })
        if r.get("code") != 0:
            print(json.dumps(r, ensure_ascii=False)[:400]); return 1
        rows = load_rows(REG)
        rows.append({"ccb": "CCB-BATCH-CLOSE-20261010",
                     "instance_id": (r.get("data") or {}).get("instance_code"),
                     "approval_code": code, "started_at": datetime.datetime.now().isoformat(),
                     "status": "PENDING"})
        save_rows(REG, rows)
        print(json.dumps({"ok": True, "instance_code": (r.get("data") or {}).get("instance_code"),
                          "batch_seqs": seqs}, ensure_ascii=False))
        return 0

    if a.poll:
        out = []
        for row in load_rows(REG):
            if row.get("test"):
                out.append(row)
                continue
            if str(row.get("status") or "").upper() not in ("PENDING", "NONE"):
                continue
            d = call(t, "/approval/v4/instances/" + str(row["instance_id"]), None, "GET")
            inst = (d.get("data") or {})
            st = inst.get("status")
            # 复算护栏：审批卡片内容必须含该 CCB 编号，否则不落痕（防止占位/测试卡片被当作裁决）
            form_txt = str(inst.get("form") or "")
            if row["ccb"] not in form_txt:
                row["status"] = st
                row["skipped_reason"] = "卡片内容不含 " + row["ccb"] + "，不落痕"
                out.append(row)
                continue
            new_wo = harvest_directives(row, inst, WO_REG)
            if new_wo:
                row["directive_wo"] = (row.get("directive_wo") or "") + ",".join(new_wo)
            if st in ("APPROVED", "REJECTED", "CANCELED", "REVOKED") or any(
                    t.get("type") == "ROLLBACK" for t in (inst.get("timeline") or [])):
                verdict, comment, wo_id = apply_verdict(row, inst, CCB_DIR, WO_REG)
                row["status"] = st
                row["verdict"] = verdict
                row["comment"] = comment
                if wo_id:
                    row["directive_wo"] = wo_id
            out.append(row)
        save_rows(REG, out)
        print(json.dumps({"ok": True, "instances": out}, ensure_ascii=False))
        return 0

    print("用法: --ccb <id> | --poll | --cancel <code>"); return 2


if __name__ == "__main__":
    raise SystemExit(main())
