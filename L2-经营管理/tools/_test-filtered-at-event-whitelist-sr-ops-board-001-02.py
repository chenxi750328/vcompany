#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判据件：`filtered_at` 事件级白名单（SR-OPS-BOARD-001-02 · CTO 裁决③「丙 + 机械化判据」）

裁决原文（陈小九-CTO `chat-20261204-165021-75f8b2`）：
> 正确形态是**事件级白名单**：只在「本卡本轮确实从 `president_items` 迁入 `archived_items`」时
> 允许写入一次，迁完之后再跑，值必须冻结。这条可机判：**跑两次，第二次该字段必须不变**。

所以本件判的不是"值变没变"，而是"**同一张早已归档的卡，再跑一次会不会被再写一次**"：

  轮1：拿生产副本当输入，跑 auto-president-todo（沙箱，AUTO_PENDING 覆盖）
  轮2：把轮1 的结果当输入，**再跑一次**（同样的输入状态，无新裁决、无新卡）
  断言：轮2 结束时，凡轮1 已存在的 `archived_items` 条目，其 `filtered_at` 必须与轮1 后**逐字相同**

  为什么这一条能抓住缺陷：
    · 只比"前后 sha 不问原因"⇒ 分不清"合法状态转移写的"和"每轮刷 now"
    · 本件把两轮输入做成**同一业务状态**（轮2 没有新事件），此时任何 `filtered_at` 变化
      都只能来自"跑批本身"，而不是业务 ⇒ 变化即为缺陷

用法：
  python3 tools/_test-filtered-at-event-whitelist-sr-ops-board-001-02.py
  python3 tools/_test-filtered-at-event-whitelist-sr-ops-board-001-02.py --selftest
退出码：0 全绿 ／ 1 有红 ／ 12 未检
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = os.path.join(ROOT, "tools", "auto-president-todo.py")
PROD = os.path.join(ROOT, "reviews-site", "data", "pending-rulings.json")

FAIL, SKIP, COUNT = [], [], [0]
FIELD = "filtered_at"


def check(name, cond, detail=""):
    COUNT[0] += 1
    print(("  ✅ " if cond else "  ❌ ") + name + (("  " + detail) if detail else ""))
    if not cond:
        FAIL.append(name)


def skip(name, why=""):
    print("  ⏭️  " + name + (("（未检：%s）" % why) if why else "（未检）"))
    SKIP.append(name)


def archived_map(path):
    """{id: filtered_at} —— 只取 archived_items 桶（源桶，桶内 id 唯一）"""
    d = json.load(open(path, encoding="utf-8"))
    out = {}
    for it in (d.get("archived_items") or []):
        if isinstance(it, dict) and it.get("id"):
            out[str(it["id"])] = it.get(FIELD)
    return out


def run_tool(target):
    env = dict(os.environ)
    env["AUTO_PENDING"] = target
    env["AUTO_BACKUP_DIR"] = os.path.join(os.path.dirname(target), "bak")
    env["AUTO_PENDING_LOCK"] = os.path.join(os.path.dirname(target), ".lock")
    r = subprocess.run([sys.executable, TOOL], capture_output=True, text=True,
                       env=env, cwd=ROOT, timeout=900)
    return r



GATE = os.path.join(ROOT, "tools", "commit-clean-gate.py")


def tool_version_state(tool_path):
    """元判据：委托 tools/commit-clean-gate.py（CTO 2026-12-04, commit ba6cd9a5）作**唯一裁决者**，
    本件只附加被测文件的 blob sha 作复算证据。
    ★ 一处真源：不在这里另立一套"算不算已提交"的判定。"""
    rel = os.path.relpath(tool_path, ROOT)
    try:
        blob = subprocess.run(["git", "rev-parse", "HEAD:" + rel],
                              capture_output=True, text=True, cwd=ROOT, timeout=60)
        head = subprocess.run(["git", "rev-parse", "--short", "HEAD"],
                              capture_output=True, text=True, cwd=ROOT, timeout=60)
        pin = "HEAD=%s blob=%s" % ((head.stdout or "").strip()[:8],
                                   (blob.stdout or "").strip()[:12])
    except Exception:
        pin = "HEAD=? blob=?"
    if not os.path.exists(GATE):
        return "no-gate", "缺 %s（元判据不可判）" % os.path.relpath(GATE, ROOT)
    r = subprocess.run([sys.executable, GATE, "--path", tool_path],
                       capture_output=True, text=True, cwd=ROOT, timeout=120)
    if r.returncode == 0:
        return "committed", pin
    if r.returncode == 1:
        return "dirty", "未提交改动（gate rc=1）｜%s" % pin
    return "ungovernable", "gate rc=%d 不可判（异常路径）｜%s" % (r.returncode, pin)


def _legacy_tool_version_state(tool_path):
    """被测工具与仓库是否一致。返回 (state, detail)：committed / dirty / untracked / error。"""
    rel = os.path.relpath(tool_path, ROOT)
    try:
        st = subprocess.run(["git", "status", "--porcelain", "--", rel],
                            capture_output=True, text=True, cwd=ROOT, timeout=60)
        blob = subprocess.run(["git", "rev-parse", "HEAD:" + rel],
                              capture_output=True, text=True, cwd=ROOT, timeout=60)
        head = subprocess.run(["git", "rev-parse", "--short", "HEAD"],
                              capture_output=True, text=True, cwd=ROOT, timeout=60)
    except Exception as e:
        return "error", str(e)
    line = (st.stdout or "").strip()
    if line.startswith("??"):
        return "untracked", "未跟踪：%s" % line
    if line:
        return "dirty", "有未提交改动：%s" % line
    return "committed", "HEAD=%s blob=%s" % ((head.stdout or "").strip()[:8],
                                             (blob.stdout or "").strip()[:12])


def first_archive_has_value(path_before, path_after):
    """② 首次归档必须有值：轮2 里新出现的 archived 条目，filtered_at 不得为空。
    返回 (已存在的旧条目被刷的列表, 新归档缺值的 id 列表)。"""
    d0 = json.load(open(path_before, encoding="utf-8"))
    d1 = json.load(open(path_after, encoding="utf-8"))
    # ★ ② 只对 archived_reason == 'board_filtered' 的迁移成立，不是"所有归档都必须有值"。
    #   实测（生产 403 张归档）：无 filtered_at 354 张（terminal_status 175 / lineage_superseded 97 /
    #   ruling_signed 71 / restored_from_backup 7 / queue_terminal_status 3 / …）；
    #   board_filtered 41 张 **全部有值、缺 0 张**。
    #   ⇒ filtered_at 的语义是"被**过滤**进归档的时间"，不是"进归档的时间"。
    #     把②写成"所有归档都必须有值"就是写"实现长什么样"，会在 354 张合法历史上恒红。
    ids0 = set(str(it.get("id")) for it in (d0.get("archived_items") or []) if isinstance(it, dict))
    new = [it for it in (d1.get("archived_items") or [])
           if isinstance(it, dict) and str(it.get("id")) not in ids0]
    new_filtered = [it for it in new if it.get("archived_reason") == "board_filtered"]
    new_missing = [str(it.get("id")) for it in new_filtered if not it.get(FIELD)]
    return len(new_filtered), new_missing


def two_round_experiment(verbose=True):
    """返回 (ok, detail)。ok=False 即「早已归档的卡在第二轮被再写一次」。"""
    sb = tempfile.mkdtemp(dir="/tmp", prefix="fat-wl-")
    p = os.path.join(sb, "pending-rulings.json")
    shutil.copy2(PROD, p)

    snap0 = os.path.join(sb, "round0.json")
    shutil.copy2(p, snap0)
    base = archived_map(p)          # 轮1 之前的 archived 快照（生产现状）
    r1 = run_tool(p)
    after1 = archived_map(p)
    n_new1, miss1 = first_archive_has_value(snap0, p)   # 轮1 新归档数 / 缺值（snap0=轮1前，p=轮1后）
    r2 = run_tool(p)
    after2 = archived_map(p)

    if verbose:
        print("  沙箱：%s" % sb)
        print("  轮1 rc=%d ｜ 轮2 rc=%d" % (r1.returncode, r2.returncode))
        print("  archived_items 条目数：base=%d 轮1后=%d 轮2后=%d"
              % (len(base), len(after1), len(after2)))

    # 只看「轮1 时已存在」的条目：它们早已归档，第二轮不该再被写
    stable = [k for k in after1 if k in after2]
    changed = [(k, after1[k], after2[k]) for k in stable if after1[k] != after2[k]]
    return (len(changed) == 0), dict(sb=sb, miss1=miss1, n_new1=n_new1, rc1=r1.returncode, rc2=r2.returncode,
                                     n_base=len(base), n1=len(after1), n2=len(after2),
                                     n_stable=len(stable), changed=changed)


def _selftest():
    """三阶自证：判据件必须自证会红、且红只来自那个出口。全在 /tmp 上跑假工具。"""
    ok = []

    def rep(n, c, d=""):
        ok.append((n, bool(c)))
        print(("  ✅ " if c else "  ❌ ") + n + (("  " + d) if d else ""))

    d = tempfile.mkdtemp(dir="/tmp", prefix="fat-selftest-")

    base_doc = {"archived_items": [
        {"id": "A", "filtered_at": "T1", "archived_reason": "board_filtered"},
        {"id": "B", "filtered_at": "T2", "archived_reason": "board_filtered"},
    ], "president_items": []}

    # 假工具：把「已存在条目的 filtered_at」刷成 now（模拟缺陷）
    bad = os.path.join(d, "bad_writer.py")
    open(bad, "w", encoding="utf-8").write(
        "import json,os,sys\n"
        "p=os.environ['AUTO_PENDING']\n"
        "d=json.load(open(p))\n"
        "for it in d.get('archived_items') or []:\n"
        "    it['filtered_at']='NOW-%s' % os.environ.get('RND','x')\n"
        "json.dump(d,open(p,'w'),ensure_ascii=False,indent=2)\n")

    def run_with(tool, path):
        env = dict(os.environ); env["AUTO_PENDING"] = path
        return subprocess.run([sys.executable, tool], capture_output=True, text=True, env=env, timeout=120)

    # 一阶：坏工具（每轮刷字段）⇒ 两轮间必须出现变化
    p1 = os.path.join(d, "p1.json")
    json.dump(base_doc, open(p1, "w"), ensure_ascii=False)
    run_with(bad, p1)
    a1 = archived_map(p1)
    os.environ["RND"] = "second"
    run_with(bad, p1)
    a2 = archived_map(p1)
    rep("阶1（一阶·坏实现会红）：每轮刷 filtered_at ⇒ 两轮间必然不同",
        any(a1[k] != a2[k] for k in a1), "changed=%d" % sum(1 for k in a1 if a1[k] != a2[k]))
    os.environ.pop("RND", None)

    # 二阶：好工具（只在迁移时写、已存在则冻结）⇒ 两轮间必须完全相同
    good = os.path.join(d, "good_writer.py")
    open(good, "w", encoding="utf-8").write(
        "import json,os\n"
        "p=os.environ['AUTO_PENDING']\n"
        "d=json.load(open(p))\n"
        "for it in d.get('archived_items') or []:\n"
        "    if it.get('filtered_at') is None:\n"
        "        it['filtered_at']='ONCE'\n"
        "json.dump(d,open(p,'w'),ensure_ascii=False,indent=2)\n")
    p2 = os.path.join(d, "p2.json")
    json.dump(base_doc, open(p2, "w"), ensure_ascii=False)
    run_with(good, p2)
    b1 = archived_map(p2)
    run_with(good, p2)
    b2 = archived_map(p2)
    rep("阶2（二阶·不被等价改动骗）：只在缺失时写一次 ⇒ 两轮间必须完全相同",
        all(b1[k] == b2[k] for k in b1), "changed=%d" % sum(1 for k in b1 if b1[k] != b2[k]))

    # 三阶：把好工具打断成"已存在也覆盖" ⇒ 二阶的绿必须转红
    broken = os.path.join(d, "broken_writer.py")
    open(broken, "w", encoding="utf-8").write(
        "import json,os\n"
        "p=os.environ['AUTO_PENDING']\n"
        "d=json.load(open(p))\n"
        "for it in d.get('archived_items') or []:\n"
        "    it['filtered_at']=it.get('filtered_at') or 'ONCE'\n"
        "    if os.environ.get('FORCE')=='1': it['filtered_at']='FORCED'\n"
        "json.dump(d,open(p,'w'),ensure_ascii=False,indent=2)\n")
    p3 = os.path.join(d, "p3.json")
    json.dump(base_doc, open(p3, "w"), ensure_ascii=False)
    run_with(broken, p3)
    c1 = archived_map(p3)
    os.environ["FORCE"] = "1"
    run_with(broken, p3)
    c2 = archived_map(p3)
    rep("阶3（三阶·打断后必红）：把'已存在则冻结'打断成'强制覆盖' ⇒ 判据必须红",
        any(c1[k] != c2[k] for k in c1), "changed=%d" % sum(1 for k in c1 if c1[k] != c2[k]))
    os.environ.pop("FORCE", None)


    # 阶2b（二阶·另一出口）：退化实现「永不写 filtered_at」—— 判据①会绿，**判据②必须红**
    never = os.path.join(d, "never_writes.py")
    open(never, "w", encoding="utf-8").write(
        "import json,os\n"
        "p=os.environ['AUTO_PENDING']\n"
        "d=json.load(open(p))\n"
        # 退化实现：把待办搬进归档，但**不写** filtered_at\n"
        "keep=[]\n"
        "for it in d.get('president_items') or []:\n"
        "    if it.get('id')=='NEW':\n"
        "        it['archived_reason']='board_filtered'\n"
        "        (d.setdefault('archived_items',[])).append(it)\n"
        "    else: keep.append(it)\n"
        "d['president_items']=keep\n"
        "json.dump(d,open(p,'w'),ensure_ascii=False,indent=2)\n")
    p2b0 = os.path.join(d, "p2b0.json")
    json.dump({"archived_items": [{"id": "A", "filtered_at": "T1"}],
               "president_items": [{"id": "NEW"}]}, open(p2b0, "w"), ensure_ascii=False)
    p2b = os.path.join(d, "p2b.json"); shutil.copy2(p2b0, p2b)
    env2b = dict(os.environ, AUTO_PENDING=p2b)
    subprocess.run([sys.executable, never], capture_output=True, env=env2b, timeout=60)
    n2b, miss2b = first_archive_has_value(p2b0, p2b)
    rep("阶2b（二阶·退化解会被抓）：搬迁归档但不写 filtered_at ⇒ 判据②必须红",
        n2b > 0 and len(miss2b) > 0, "新归档=%d 缺值=%s" % (n2b, miss2b))

    # 阶3b（元判据③）：未提交/未跟踪的工具必须记「未提交」，不许记「已提交」
    tmp_untracked = os.path.join(ROOT, "tools", "_selftest-untracked-probe.py")
    try:
        open(tmp_untracked, "w", encoding="utf-8").write("# probe\n")
        st, det = tool_version_state(tmp_untracked)
    finally:
        if os.path.exists(tmp_untracked):
            os.unlink(tmp_untracked)
    rep("阶3b（元判据）：未跟踪/未提交的工具不得被判为「已提交」",
        st in ("untracked", "dirty"), "state=%s" % st)

    print("\n自证：%d/%d 通过" % (sum(1 for _, c in ok if c), len(ok)))
    print("  沙箱目录保留：%s" % d)
    return 0 if all(c for _, c in ok) else 1


def main():
    if "--selftest" in sys.argv:
        return _selftest()
    print("=== filtered_at 事件级白名单：跑两次，第二次该字段必须不变 ===")
    for p, nm in ((TOOL, "auto-president-todo.py"), (PROD, "生产 pending-rulings.json")):
        if not os.path.exists(p):
            skip("全部判据", "缺 %s" % nm)
            return 12
    # ---- 元判据 ③：绿必须在提交之后绿（CTO 2026-12-04T17:00 要求）----
    #   理由：判据件跑的是**工作区版本**。若被测工具改完没提交，换机器/被 checkout 就回退，且回退不报错。
    #   ⇒ 未提交时记「未提交」（rc=12），不许记「已修复」。
    vstate, vdetail = tool_version_state(TOOL)
    if vstate == "committed":
        check("③ 元判据：被测工具与仓库一致（已提交）", True, vdetail)
    else:
        skip("① 早已归档的卡，第二轮跑批不得再写 filtered_at", "被测工具未提交（%s）" % vdetail)
        skip("② 首次归档必须带 filtered_at（防退化实现）", "同上")
        print("\n合计 执行 %d 条 + 未检 %d 条 = 应有 %d 条，失败 %d 条"
              % (COUNT[0], len(SKIP), COUNT[0] + len(SKIP), len(FAIL)))
        print("  ⚠️ 记「**未提交**」，不是「已修复」：%s" % vdetail)
        print("     判据跑的是工作区版本；换机器/被 checkout 会静默回退 ⇒ 绿必须在提交之后绿")
        return 12
    ok, info = two_round_experiment()
    print("  稳定条目（轮1、轮2 都在）= %d ｜ 其中 filtered_at 被再写 = %d"
          % (info["n_stable"], len(info["changed"])))
    for k, a, b in info["changed"][:8]:
        print("     %-40s %r → %r" % (k[:40], a, b))
    if not info.get("n_new1"):
        # ★ 空集上恒真不算通过：本次没有新归档，②的前提根本没发生
        skip("② 首次「过滤」归档（board_filtered）必须带 filtered_at",
             "本次零 board_filtered 新归档（%d 张）⇒ 前提不成立，空集上恒真不算通过"
             % (info.get("n_new1") or 0))
    else:
        check("② 首次「过滤」归档（board_filtered）必须带 filtered_at（防退化实现）",
              not info.get("miss1"), "board_filtered 新归档 %d 张，缺值 %d 张 %s"
              % (info.get("n_new1") or 0, len(info.get("miss1") or []), (info.get("miss1") or [])[:3]))
    check("① 早已归档的卡，第二轮跑批不得再写 filtered_at", ok,
          "被再写 %d 张 %s" % (len(info["changed"]),
                            ("（如 %s：%r→%r）" % (info["changed"][0][0][:24], info["changed"][0][1],
                                                  info["changed"][0][2])) if info["changed"] else ""))

    print("\n合计 执行 %d 条 + 未检 %d 条 = 应有 %d 条，失败 %d 条"
          % (COUNT[0], len(SKIP), COUNT[0] + len(SKIP), len(FAIL)))
    if not ok:
        print("  ⇒ 红：这是 CTO 裁决③要修的形态（filtered_at 应只在新建归档副本时写一次，已存在则保留原值）")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
