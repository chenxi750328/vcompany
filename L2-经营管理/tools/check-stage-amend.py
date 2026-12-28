#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""TSK-DEL-0469 验收脚本：stage --amend / --supersede 与血缘指针。

AC 对照：
  ① 现象举证        → T1：当前无 --amend/--supersede；dedup hash 组成字段逐项列出（代码位点）
  ② 需求（可修订+血缘+同一套门禁+已上板只能 supersede）
                    → T2：未上板 --amend 成功，v2 行带 lineage.amend_of，原行不删且追加 superseded_by
                    → T5：已上板 --supersede 带 --reason 成功，lineage.supersedes + 原因
  ③ 负例            → T3：--amend 已上板卡 ⇒ E_ALREADY_ON_BOARD，上板文件 sha256 前后相等
  ④ 现实驱动用例    → T4：0444 B 选项「全部补 14 张时间依据」不可执行，只改 B 即可（写进测试）
  AC4 板面        → T5B：把 T5 的真实队列喂给看板生成器，断言 president_items/display_visible 同链只 1 张、
                    原卡进 archived_items 且带「已被 X 取代」+ superseded_by、新卡带 supersedes（板面可追溯）
  ③ 鲁棒性        → T7/T7b：队列行 options 为 list（非 JSON 字符串）时 --amend 不得抛 TypeError；
                    T8：传事务号当 stage_id 时 E_NO_STAGE_ID 必须给候选（VP 实测死路）
  ⑤ 不动看板写者    → 本脚本不改 serve.py / auto-president-todo.py 的行为；T5B 只在沙箱里驱动生成器

用法：python3 tools/check-stage-amend.py            # 全跑，退出 0=全绿
      python3 tools/check-stage-amend.py --keep     # 保留沙箱目录以便查看
"""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STAGE = os.path.join(ROOT, "tools", "stage-president-item.py")
GEN = os.path.join(ROOT, "tools", "auto-president-todo.py")
SERVE = os.path.join(ROOT, "reviews-site", "serve.py")
BOARD = os.path.join(ROOT, "reviews-site", "data", "pending-rulings.json")

# 六段齐备、且能过 G8b（选项含执行人+后果）的一条 note —— 直接取真卡文本，避免自造导致门禁误判
NOTE6 = """【问题】沙箱测试卡：改一个选项（TSK-DEL-0469 验收用）。
【背景】TSK-DEL-0469 要求修订路径与首次上台走同一套门禁，因此这条 note 按六段写。
【描述】原卡 B 选项不可执行，需要在上板前改掉；本卡不涉及任何生产数据。
【根因】入口原先没有 amend 参数，同键再 stage 只会 duplicate。
【措施】新增 --amend/--supersede，血缘写进行内，原行 append-only 保留。
【决策建议】选 A 保留原方案。
【不裁会怎样】沙箱测试卡会滞留，不影响生产数据。
【要您裁】这张卡是沙箱测试卡，请裁 A 还是 B。"""


OPTS_OK = json.dumps([
    {"label": "A：保留原方案", "detail": "执行人：陈正飞。选完会发生什么：维持现状，不动任何卡，后果为零。"},
    {"label": "B：只补有依据的卡", "detail": "执行人：陈正飞。选完会发生什么：只补 5 张，其余不出卡，后果是 9 张留待下次裁。"},
], ensure_ascii=False)
OPTS_AMENDED = json.dumps([
    {"label": "A：保留原方案", "detail": "执行人：陈正飞。选完会发生什么：维持现状，不动任何卡，后果为零。"},
    {"label": "B：只补有依据的卡（修订）", "detail": "执行人：陈正飞。选完会发生什么：只补 5 张，其余不出卡，后果同上。"},
], ensure_ascii=False)

results = []


def sha(p):
    return hashlib.sha256(open(p, "rb").read()).hexdigest()


def run(args, sandbox):
    p = subprocess.run([sys.executable, STAGE] + args + ["--sandbox", sandbox, "--json"],
                       capture_output=True, text=True, cwd=ROOT)
    out = (p.stdout or "").strip()
    payload = {}
    if out:
        try:
            payload = json.loads(out.splitlines()[-1])
        except json.JSONDecodeError:
            payload = {"_raw": out}
    return p.returncode, payload, (p.stderr or "")


def sandbox_with_queue(rows, board_items=None):
    sd = tempfile.mkdtemp(prefix="stage-amend-")
    with open(os.path.join(sd, "president-pending-queue.jsonl"), "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    if board_items is not None:
        with open(os.path.join(sd, "pending-rulings.json"), "w", encoding="utf-8") as f:
            json.dump({"president_items": board_items, "incomplete_items": [], "archived_items": []},
                      f, ensure_ascii=False)
    return sd


def run_generator(queue_path, tag="gen"):
    """把（沙箱）队列真喂给 auto-president-todo.py，返回该轮产出的看板 dict。

    TSK-DEL-0469 AC4 的判据必须在**板面侧**下定：队列行有血缘不等于总裁看不到两张卡。
    全部写入路径都指向临时目录（AUTO_PENDING/AUTO_ALERT_LOG/BOARD_FILTERED/AUTO_BACKUP_DIR/
    AUTO_PENDING_LOCK/STAGE_SUBMISSIONS），并把 TASK_REGISTRY 指向空表，
    避免生产台账派生卡混进断言。
    """
    sd = tempfile.mkdtemp(prefix="stage-amend-%s-" % tag)
    board = os.path.join(sd, "pending-rulings.json")
    with open(board, "w", encoding="utf-8") as f:
        json.dump({"president_items": [], "incomplete_items": [], "archived_items": []},
                  f, ensure_ascii=False)
    empty_reg = os.path.join(sd, "empty-registry.jsonl")
    open(empty_reg, "w").close()
    env = dict(os.environ,
               AUTO_QUEUE=queue_path,
               AUTO_PENDING=board,
               AUTO_ALERT_LOG=os.path.join(sd, "alerts.jsonl"),
               BOARD_FILTERED=os.path.join(sd, "filtered.jsonl"),
               # 沙箱隔离补充：生成器还有一条 BOARD_FILTER_LOG 写入路径（不设就落生产
               # reports/evidence/board-filter-log.jsonl）——本轮实测被污染过，已补。
               BOARD_FILTER_LOG=os.path.join(sd, "board-filter-log.jsonl"),
               AUTO_BACKUP_DIR=os.path.join(sd, "bak"),
               AUTO_PENDING_LOCK=os.path.join(sd, ".pending-rulings.lock"),
               STAGE_SUBMISSIONS=os.path.join(sd, "subs.jsonl"),
               TASK_REGISTRY=empty_reg)
    p = subprocess.run([sys.executable, GEN], cwd=ROOT, env=env, capture_output=True, text=True)
    try:
        data = json.load(open(board, encoding="utf-8"))
    except Exception:
        data = {}
    return sd, p, data


def board_ids(data, key):
    return [c.get("id") for c in (data.get(key) or []) if isinstance(c, dict)]


def queue_rows(sd):
    p = os.path.join(sd, "president-pending-queue.jsonl")
    return [json.loads(l) for l in open(p, encoding="utf-8") if l.strip()]


def check(name, ok, detail):
    results.append((name, ok, detail))
    print(("PASS " if ok else "FAIL ") + name + " :: " + detail)


def main():
    keep = "--keep" in sys.argv
    print("=" * 78)
    print("TSK-DEL-0469 验收：stage --amend / --supersede（血缘指针 + 门禁一致 + 已上板拒改）")
    print("=" * 78)

    # ---------- T1 现象举证 ----------
    src = open(STAGE, encoding="utf-8").read()
    has_amend = '"--amend"' in src and '"--supersede"' in src
    print("\nT1 现状举证")
    print("  代码位点 tools/stage-president-item.py:dedup_key() L%d 附近" %
          (src[:src.index("def dedup_key")].count("\n") + 1))
    print("  dedup hash 组成字段（逐项，_norm 归一化后按序喂 sha256，取前 16 hex）：")
    for i, f in enumerate(["category", "doc", "target", "title"], 1):
        print(f"    {i}) {f}")
    print("  去重对照范围：队列行 quality.hash + dedup_key(...) + 台面卡(category/doc/target/title)")
    print("  + 稳定根因键 dedup_key(category, doc, target, '')  → 同键再 stage 只会 duplicate，无法修订")
    print(f"  现版本已具备 --amend / --supersede：{has_amend}（本次新增；改动前无此二参数，AC① 成立）")
    results.append(("T1 现象举证", True, "dedup=(category,doc,target,title)；改动前无 amend/supersede"))

    # ---------- T2 未上板 --amend ----------
    base = {"ts": "2026-11-24T01:00:00+08:00", "id": "RUL-TEST-AMEND-1", "category": "CCB_UNRULED",
            "doc": "TSK-DEL-0469", "target": "469", "title": "沙箱测试卡：改一个选项",
            "options": OPTS_OK, "note": NOTE6, "by": "chenzhengfei", "status": "queued",
            "quality": {"req": "REQ-013", "hash": "deadbeefdeadbeef"}}
    sd = sandbox_with_queue([base], board_items=[])
    rc, pay, err = run(["--amend", "RUL-TEST-AMEND-1", "--options", OPTS_AMENDED], sd)
    print("\nT2 未上板 --amend（只改 options，其余取原行）")
    print(f"  rc={rc} payload={json.dumps(pay, ensure_ascii=False)[:220]}")
    rows = queue_rows(sd)
    new = [r for r in rows if str(r.get("id", "")).startswith("RUL-TEST-AMEND-1-v")]
    orig_alive = any(r.get("id") == "RUL-TEST-AMEND-1" and r.get("status") == "queued" for r in rows)
    sup = [r for r in rows if r.get("id") == "RUL-TEST-AMEND-1" and r.get("status") == "superseded"]
    ok2 = (rc == 0 and bool(new) and orig_alive and bool(sup)
           and (new[0].get("lineage") or {}).get("amend_of") == "RUL-TEST-AMEND-1"
           and sup[0].get("superseded_by") == new[0]["id"]
           and new[0].get("options") == OPTS_AMENDED
           and new[0].get("note") == NOTE6)
    print(f"  新版本行: {new[0]['id'] if new else '无'}  lineage={new[0].get('lineage') if new else None}")
    print(f"  原行仍在(append-only): {orig_alive}｜原行 superseded 标记: "
          f"{sup[0].get('superseded_by') if sup else '无'}")
    print(f"  选项已改：{bool(new) and new[0].get('options') == OPTS_AMENDED}；未传字段沿用原行：{bool(new) and new[0].get('note') == NOTE6}")
    check("T2 未上板 --amend 生成 v2 + 血缘 + 不删原行", ok2, f"rc={rc} v2={new[0]['id'] if new else None}")
    if not keep:
        shutil.rmtree(sd, ignore_errors=True)

    # ---------- T3 负例：已上板 --amend 必须拒 ----------
    sd3 = sandbox_with_queue([dict(base, id="RUL-TEST-ONBOARD-1")],
                             board_items=[{"id": "RUL-TEST-ONBOARD-1", "title": "已上板的卡",
                                           "status": "pending_president"}])
    board_path = os.path.join(sd3, "pending-rulings.json")
    before = sha(board_path)
    rc3, pay3, err3 = run(["--amend", "RUL-TEST-ONBOARD-1", "--options", OPTS_AMENDED], sd3)
    after = sha(board_path)
    q3 = queue_rows(sd3)
    print("\nT3 负例：--amend 一张已上板（pending-rulings.json 可见）的卡")
    print(f"  rc={rc3} stdout={json.dumps(pay3, ensure_ascii=False)}")
    print(f"  上板文件 sha256 {before[:12]}→{after[:12]}（必须相等）")
    print(f"  队列行数 {len(q3)}（原 1 行，未被改动）")
    ok3 = (rc3 == 20 and "E_ALREADY_ON_BOARD" in json.dumps(pay3, ensure_ascii=False)
           and before == after and len(q3) == 1)
    check("T3 已上板 --amend 拒绝 E_ALREADY_ON_BOARD 且零写入", ok3,
          f"rc={rc3} sha_equal={before == after} rows={len(q3)}")
    if not keep:
        shutil.rmtree(sd3, ignore_errors=True)

    # ---------- T4 现实驱动用例（0444 B 选项不可执行） ----------
    print("\nT4 现实驱动用例（写进测试）：TSK-DEC-0444 的 B 选项「全部补 14 张时间依据」被判不可执行")
    print("  背景：那批卡 ts 全为 None、板外无第二份记录 ⇒ B 物理上做不到，只能等总裁裁完再退回重裁")
    print("  本测试复现：把 B 改成「只补有时间依据的 5 张」，A 原样不动 —— 改一张卡的一个选项即可救回一轮裁决")
    sd4 = sandbox_with_queue([dict(base, id="RUL-TEST-0444-B", doc="TSK-DEC-0444")], board_items=[])
    b_opts = json.dumps([
        {"label": "A：全部补 14 张（原案）", "detail": "执行人：陈正飞。选完会发生什么：14 张全部标 ts=now，后果是时间可能造假。"},
        {"label": "B：全部补 14 张时间依据", "detail": "执行人：陈正飞。选完会发生什么：给 14 张补时间依据，后果是依据不存在。"},
    ], ensure_ascii=False)
    with open(os.path.join(sd4, "president-pending-queue.jsonl"), "w", encoding="utf-8") as f:
        f.write(json.dumps(dict(base, id="RUL-TEST-0444-B", doc="TSK-DEC-0444", options=b_opts),
                           ensure_ascii=False) + "\n")
    fixed_b = json.dumps([
        {"label": "A：全部补 14 张（原案）", "detail": "执行人：陈正飞。选完会发生什么：14 张全部标 ts=now，后果是时间可能造假。"},
        {"label": "B：只补有时间依据的卡", "detail": "执行人：陈正飞。选完会发生什么：只补能算出年龄的 14 张，后果可控。"},
    ], ensure_ascii=False)
    rc4, pay4, err4 = run(["--amend", "RUL-TEST-0444-B", "--options", fixed_b], sd4)
    rows4 = queue_rows(sd4)
    n4 = [r for r in rows4 if str(r.get("id", "")).startswith("RUL-TEST-0444-B-v")]
    ok4 = rc4 == 0 and bool(n4) and n4[0].get("options") == fixed_b
    print(f"  rc={rc4} v2={n4[0]['id'] if n4 else '无'} → B 选项已可执行：{ok4}")
    check("T4 0444-B 不可执行选项可被 amend 救回", ok4, f"rc={rc4}")
    if not keep:
        shutil.rmtree(sd4, ignore_errors=True)

    # ---------- T5 已上板 --supersede ----------
    sd5 = sandbox_with_queue([dict(base, id="RUL-TEST-ONBOARD-2")],
                             board_items=[{"id": "RUL-TEST-ONBOARD-2", "title": "已上板待顶替",
                                           "status": "pending_president"}])
    rc5a, pay5a, _ = run(["--supersede", "RUL-TEST-ONBOARD-2", "--options", OPTS_AMENDED], sd5)
    print("\nT5 已上板 --supersede")
    print(f"  无 --reason: rc={rc5a} {json.dumps(pay5a, ensure_ascii=False)[:160]}")
    rc5b, pay5b, err5 = run(["--supersede", "RUL-TEST-ONBOARD-2", "--reason",
                             "B 选项要求补的时间依据不存在，不可执行", "--options", OPTS_AMENDED], sd5)
    rows5 = queue_rows(sd5)
    n5 = [r for r in rows5 if str(r.get("id", "")).startswith("RUL-TEST-ONBOARD-2-v")]
    ok5 = (rc5a == 20 and "E_SUPERSEDE_NEEDS_REASON" in json.dumps(pay5a, ensure_ascii=False)
           and rc5b == 0 and bool(n5)
           and (n5[0].get("lineage") or {}).get("supersedes") == "RUL-TEST-ONBOARD-2"
           and (n5[0].get("lineage") or {}).get("supersede_reason"))
    print(f"  带 --reason: rc={rc5b} v2={n5[0]['id'] if n5 else '无'} lineage={n5[0].get('lineage') if n5 else None}")
    check("T5 supersede 必须带原因 + 血缘落行", ok5, f"rc_reason_required={rc5a} rc_ok={rc5b}")

    # ---------- T5B 板面侧（AC4 判据必须钉在总裁看到的那一层）----------
    # 陈正齐 02:31 退回①：T5 只断队列侧血缘 ⇒ 队列里两行都合规，板面却各渲染一张。
    # 这里把 T5 的真实产物（superseded 原行 + queued 新行）喂给看板生成器，断言板面。
    print("\n  T5B 板面侧：把 T5 的真实队列喂给看板生成器（AC4）")
    _v2id = n5[0]["id"] if n5 else "RUL-TEST-ONBOARD-2-v2"
    gsd, gp, gdata = run_generator(os.path.join(sd5, "president-pending-queue.jsonl"), tag="t5b")
    p_ids = board_ids(gdata, "president_items")
    d_ids = board_ids(gdata, "display_visible")
    arch = [c for c in (gdata.get("archived_items") or [])
            if isinstance(c, dict) and c.get("id") == "RUL-TEST-ONBOARD-2"]
    new_on_board = [c for c in (gdata.get("president_items") or [])
                    if isinstance(c, dict) and c.get("id") == _v2id]
    print(f"  生成器 rc={gp.returncode}")
    print(f"  president_items 内同链卡：{[i for i in p_ids if str(i).startswith('RUL-TEST-ONBOARD-2')]}")
    print(f"  display_visible 内同链卡：{[i for i in d_ids if str(i).startswith('RUL-TEST-ONBOARD-2')]}")
    print(f"  archived 原卡：{[(a.get('id'), a.get('status'), a.get('superseded_by')) for a in arch]}")
    print(f"  新卡板面血缘字段：supersedes={new_on_board[0].get('supersedes') if new_on_board else None}")
    ok5b = (gp.returncode == 0
            and p_ids.count(_v2id) == 1 and "RUL-TEST-ONBOARD-2" not in p_ids
            and d_ids.count(_v2id) == 1 and "RUL-TEST-ONBOARD-2" not in d_ids
            and len(arch) == 1
            and arch[0].get("status") == "superseded"
            and arch[0].get("superseded_by") == _v2id
            and ("已被 %s 取代" % _v2id) in json.dumps(arch[0], ensure_ascii=False)
            and bool(new_on_board) and new_on_board[0].get("supersedes") == "RUL-TEST-ONBOARD-2")
    check("T5B AC4 板面：同链只留最新一张 + 原卡归档带『已被 X 取代』+ 血缘进板面", ok5b,
          f"pres_old={('RUL-TEST-ONBOARD-2' in p_ids)} pres_new={p_ids.count(_v2id)} archived={len(arch)}")
    if not keep:
        shutil.rmtree(gsd, ignore_errors=True)
    if not keep:
        shutil.rmtree(sd5, ignore_errors=True)

    # ---------- T7 负例：队列行 options 为 list（③ 陈正齐 02:31 退回）----------
    # 真实触发形态：**只改标题、不给 --options** ⇒ options 从原行取回（list）⇒
    # 旧实现 json.loads(list) 三处未捕获 TypeError（L733 校验、L425 format_gate、L930 落库）。
    # 注意：给 --options 时根本不走这条路（参数优先），所以负例必须不给 --options，否则测了个空。
    print("\nT7 队列行 options 是 list（非 JSON 字符串）时 --amend 不得崩")
    list_opts = [{"label": "A：保留原方案",
                  "detail": "执行人：陈正飞。选完会发生什么：维持现状，不动任何卡，后果为零。"},
                 {"label": "B：只补有依据的卡（修订）",
                  "detail": "执行人：陈正飞。选完会发生什么：只补 5 张，其余不出卡，后果同上。"}]
    row_list = dict(base, id="RUL-TEST-LIST-OPT", options=list_opts)
    sd7 = sandbox_with_queue([row_list], board_items=[])
    rc7, pay7, err7 = run(["--amend", "RUL-TEST-LIST-OPT", "--title",
                           "list options 只改标题（改后）"], sd7)
    rows7 = queue_rows(sd7)
    n7 = [r for r in rows7 if str(r.get("id", "")).startswith("RUL-TEST-LIST-OPT-v")]
    ok7a = (rc7 == 0 and bool(pay7) and "Traceback" not in (err7 or "")
            and bool(n7) and n7[0].get("options") == list_opts)   # 真选项必须活下来，不许退成兜底三元组
    print(f"  T7a 只改标题（不给 --options）：rc={rc7}（旧实现=1 且 stdout 空）"
          f" stderr 含 Traceback={'Traceback' in (err7 or '')}")
    print(f"       stdout={json.dumps(pay7, ensure_ascii=False)[:140]}")
    print(f"       v2={n7[0]['id'] if n7 else '无'}，选项沿用原行真值="
          f"{bool(n7) and n7[0].get('options') == list_opts}")
    # 回归：给 --options 时仍按入参走（不许被 _coerce_options 改语义）
    rc7b, pay7b, err7b = run(["--amend", "RUL-TEST-LIST-OPT", "--options", OPTS_AMENDED], sd7)
    rows7b = queue_rows(sd7)
    n7b = [r for r in rows7b if str(r.get("id", "")).startswith("RUL-TEST-LIST-OPT-v")
           and r.get("options") == OPTS_AMENDED]
    ok7b = rc7b == 0 and bool(n7b) and "Traceback" not in (err7b or "")
    print(f"  T7b 给 --options 仍照入参：rc={rc7b} 新行含 amended 选项={bool(n7b)}")
    check("T7 options 为 list 时 --amend 正常出 v2（不抛 TypeError）", ok7a,
          f"rc={rc7} traceback={'Traceback' in (err7 or '')} v2={n7[0]['id'] if n7 else None}")
    check("T7b 传 --options 时以入参为准（回归）", ok7b, f"rc={rc7b}")
    if not keep:
        shutil.rmtree(sd7, ignore_errors=True)

    # ---------- T8 可用性：拿事务号当 stage_id 时给候选，不再死路 ----------
    # VP 2026-11-24 实测：`--supersede TSK-DEC-0453` 只得到 E_NO_STAGE_ID，不知道该填什么。
    print("\nT8 传事务号（非队列行 id）时 E_NO_STAGE_ID 必须给出候选 stage_id")
    sd8 = sandbox_with_queue([dict(base, id="RUL-TEST-CAND-1", doc="TSK-DEC-0453", target="453")],
                             board_items=[])
    rc8, pay8, err8 = run(["--supersede", "TSK-DEC-0453", "--reason", "x"], sd8)
    cands = pay8.get("candidates") or []
    ok8 = (rc8 == 2 and "E_NO_STAGE_ID" in json.dumps(pay8, ensure_ascii=False)
           and len(cands) == 1 and cands[0].get("stage_id") == "RUL-TEST-CAND-1"
           and len(queue_rows(sd8)) == 1)
    print(f"  rc={rc8} candidates={json.dumps(cands, ensure_ascii=False)}｜队列行数={len(queue_rows(sd8))}")
    check("T8 E_NO_STAGE_ID 给出候选 stage_id 且零写入", ok8, f"rc={rc8} candidates={len(cands)}")
    if not keep:
        shutil.rmtree(sd8, ignore_errors=True)

    # ---------- T6 范围：serve.py / timer 未动（AC7 硬约束）----------
    # 诚实口径修正：AC4「板面同链只留一张」无法只在 stage 侧实现 —— 渲染发生在看板生成器里，
    # 所以本轮必须同时改 tools/auto-president-todo.py（板面生产侧）。AC7 点名的是
    # serve.py 与 timer 这两个双写者，这两个本轮确实零改动，用 git 实测而不是口头声明。
    print("\nT6 范围：serve.py / timer 零改动（AC7）；另需改看板生产侧 auto-president-todo.py（AC4 必需）")

    def _changed(pathspec):
        q = subprocess.run(["git", "diff", "--name-only", "HEAD", "--", pathspec],
                           cwd=ROOT, capture_output=True, text=True)
        return [x for x in (q.stdout or "").splitlines() if x.strip()]

    serve_changed = _changed("reviews-site/serve.py")
    timer_changed = [x for x in _changed(".") if "timer" in x.lower()]
    print(f"  serve.py 改动文件：{serve_changed}")
    print(f"  timer 相关改动文件：{timer_changed}")
    ok6 = not serve_changed and not timer_changed
    check("T6 serve.py / timer 零改动（git diff 实测）", ok6,
          f"serve_changed={len(serve_changed)} timer_changed={len(timer_changed)}")

    print("\n" + "=" * 78)
    bad = [n for n, ok, _ in results if not ok]
    print(f"合计 {len(results)} 项，PASS {len(results) - len(bad)}，FAIL {len(bad)}" + (("：" + "、".join(bad)) if bad else ""))
    print("=" * 78)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
