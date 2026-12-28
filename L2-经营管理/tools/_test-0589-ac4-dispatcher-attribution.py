#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""TSK-DEL-0589 AC④ 判据：派单方为空必须「拒绝」，而不是「兜一个默认人」。

判据要证明的三件事（§三阶自证）：
  ① 坏 fixture 必须红：把历史默认 `or "<某固定人名>"` 注回去，同样一张「派单方两字段
     全空」的卡，必须**不再**报 `E_DISPATCHER_UNKNOWN`（判据有能力变红，不是永远绿）。
  ② 好 fixture 必须绿：现行 `tools/task-sign.py` 对同一张卡报
     `E_DISPATCHER_UNKNOWN` + `resolved_from="none"` + rc≠0。
  ③ 注入即翻转：id 域回退到「只看编制表视图」（`rmap.keys()`、无 L0 会话兜底）时，
     `dispatcher_ag="DP"` 的真卡必须重新变成 `E_DISPATCHER_FREE_TEXT`
     ⇒ 证明「视图 ∪ 身份真源」的并集是承重的，不是装饰。

为什么要 ③：`DP` 是 `config/agnet/clones.json` 里的真分身（`instance_of` 指向父席），
只是编制表这份**派生视图**里没有它。把它判成「自由文本」= 把「视图不全」
说成「这人不是人名」——同一个概念两个读者两个答案，正是 0589 要治的那类缺陷。

★ 只能断言 `code`，不能只断言 rc：`E_DISPATCHER_UNKNOWN` / `E_DISPATCHER_FREE_TEXT` /
  `E_NOT_DISPATCHER` **都是 rc=20**。只比 rc 的判据会把「兜了默认人」和「没兜」
  判成同一个结果——那正是「两种相反修法被报成同一个码」。

fixture 纪律：
  - 用的是**真卡的临时副本**（改 id 前缀 `T-AC4-` 以免与真卡混淆），台账本体只读；
  - `TASK_SIGN_ROOT` 指向临时根，`clones.json` / 编制表 / `tools/*.py` 一并镜像进去
    （`task-sign.py` 会从 ROOT 里 import `task-intent`、`write_commit` 等兄弟模块）；
  - 不写仓库、不碰真台账，跑完即弃。

用法：python3 tools/_test-0589-ac4-dispatcher-attribution.py
退出码：0 全绿 / 1 有红 / 2 环境不可判（缺台账或克隆表）
"""
import json
import os
import subprocess
import sys
import tempfile

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REG = os.path.join(REPO, "data", "task-registry.jsonl")
ROSTER = os.path.join(REPO, "reports", "smartag-roster.json")
CLONES = os.path.join(REPO, "config", "agnet", "clones.json")
SIGN = os.path.join(REPO, "tools", "task-sign.py")

BLANK_TID = "T-AC4-BLANK"      # dispatcher_ag 与 dispatcher 都是空串
DP_TID = "T-AC4-DP"            # dispatcher_ag = DP（真分身，视图里没有）
BLANK_SRC = "TSK-DEL-0608"     # 副本源：真卡，改两个派单方字段
DP_SRC = "TSK-DEL-0631"        # 副本源：真卡，dispatcher_ag=DP

results = []


def check(name, ok, detail=""):
    results.append((name, bool(ok), detail))
    print("%-46s %s%s" % (name, "PASS" if ok else "FAIL", (" | " + detail) if detail else ""))


def latest(rows, tid):
    cur = None
    for r in rows:
        if r.get("id") == tid:
            cur = r
    return cur


def load_rows():
    if not os.path.exists(REG):
        print("SKIP：缺 %s（环境不可判）" % REG)
        sys.exit(2)
    out = []
    with open(REG, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if line:
                out.append(json.loads(line))
    return out


def make_root(base, sign_src):
    """临时根：镜像 config/clones.json + 编制表 + tools/*.py，返回 (root, registry)。"""
    root = os.path.join(base, "root")
    for d in ("config/agnet", "data", "reports", "tools"):
        os.makedirs(os.path.join(root, d), exist_ok=True)
    with open(CLONES, "rb") as fh:
        blob = fh.read()
    with open(os.path.join(root, "config", "agnet", "clones.json"), "wb") as fh:
        fh.write(blob)
    with open(ROSTER, "rb") as fh:
        blob = fh.read()
    with open(os.path.join(root, "reports", "smartag-roster.json"), "wb") as fh:
        fh.write(blob)
    # 兄弟模块：除被替换的 task-sign.py 外全部软链到真仓库（防止「抄一份就分叉」）
    tdir = os.path.join(root, "tools")
    real_tools = os.path.join(REPO, "tools")
    for fn in sorted(os.listdir(real_tools)):
        if not fn.endswith(".py") or fn == "task-sign.py":
            continue
        try:
            os.symlink(os.path.join(real_tools, fn), os.path.join(tdir, fn))
        except OSError:
            pass
    with open(sign_src, "rb") as fh:
        blob = fh.read()
    with open(os.path.join(tdir, "task-sign.py"), "wb") as fh:
        fh.write(blob)
    return root, os.path.join(tdir, "task-sign.py")


def write_registry(root, rows):
    path = os.path.join(root, "data", "task-registry.jsonl")
    with open(path, "w", encoding="utf-8") as fh:
        for r in rows:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")
    return path


def run_sign(root, sign_path, task, note):
    env = dict(os.environ)
    env["TASK_SIGN_ROOT"] = root
    env["TASK_REGISTRY"] = os.path.join(root, "data", "task-registry.jsonl")
    env["TASK_SIGN_ROSTER"] = os.path.join(root, "reports", "smartag-roster.json")
    p = subprocess.run([sys.executable, sign_path, "--task", task, "--role", "dispatcher",
                        "--note", note],
                       capture_output=True, text=True, env=env, cwd=REPO)
    txt = (p.stdout or "") + (p.stderr or "")
    obj = {}
    try:
        obj = json.loads(p.stdout or "")
    except Exception:
        obj = {}
    return p.returncode, obj, txt


def mutate_default(src_text):
    """注入历史默认：空派单方被兜成某个固定人名。"""
    old = ('    raw = str(row.get("dispatcher") or "").strip()\n'
           '    if raw:\n'
           '        return raw, "dispatcher"\n'
           '    return "", "none"')
    new = ('    raw = str(row.get("dispatcher") or "").strip()\n'
           '    if raw:\n'
           '        return raw, "dispatcher"\n'
           '    return str(row.get("dispatcher_ag") or "chenxiaojiu").strip(), "none"')
    if src_text.count(old) != 1:
        return None
    return src_text.replace(old, new)


def mutate_universe(src_text):
    """回退 id 域：只看编制表视图 + 去掉 L0 会话兜底。"""
    a = "    _d_ag_kind = dispatcher_kind(_d_ag_raw, _roster_ids())"
    b = "    _d_ag_kind = dispatcher_kind(_d_ag_raw, list(rmap.keys()))"
    c = '    d_sess = rmap.get(d_ag, "") or clone_session(d_ag)'
    d = '    d_sess = rmap.get(d_ag, "")'
    if src_text.count(a) != 1 or src_text.count(c) != 1:
        return None
    return src_text.replace(a, b).replace(c, d)


def main():
    rows = load_rows()
    clones = json.load(open(CLONES, encoding="utf-8"))
    l0 = {str(c.get("clone_id") or "").strip(): str(c.get("sid_current") or "").strip()
          for c in (clones.get("clones") or []) if isinstance(c, dict)}
    dp_sid = l0.get("DP", "")

    base_blank = latest(rows, BLANK_SRC)
    base_dp = latest(rows, DP_SRC)
    if not (base_blank and base_dp and dp_sid):
        print("SKIP：缺源卡 %s/%s 或 clones.json 里没有 DP 的会话" % (BLANK_SRC, DP_SRC))
        return 2

    blank = dict(base_blank)
    blank["id"] = BLANK_TID
    blank["dispatcher_ag"] = ""
    blank["dispatcher"] = ""
    dp = dict(base_dp)
    dp["id"] = DP_TID
    dp["dispatcher_ag"] = "DP"
    dp["dispatcher"] = "DP"
    cards = [blank, dp]

    src_text = open(SIGN, encoding="utf-8").read()

    with tempfile.TemporaryDirectory(prefix="ac4-") as tmp:
        # ---------- ② 好 fixture（现行代码）----------
        root, sp = make_root(os.path.join(tmp, "good"), SIGN)
        write_registry(root, cards)

        rc, obj, txt = run_sign(root, sp, BLANK_TID, "AC4 空派单方")
        check("A1 空派单方 ⇒ E_DISPATCHER_UNKNOWN",
              obj.get("code") == "E_DISPATCHER_UNKNOWN",
              "code=%r rc=%s" % (obj.get("code"), rc))
        check("A2 空派单方 ⇒ resolved_from=none（没兜默认人）",
              obj.get("resolved_from") == "none", "resolved_from=%r" % obj.get("resolved_from"))
        check("A3 空派单方 ⇒ rc≠0", rc != 0, "rc=%s" % rc)

        rc, obj, txt = run_sign(root, sp, DP_TID, "AC4 真分身派单方")
        res = obj.get("dispatcher_resolution") or {}
        check("A4 DP 不再被判成 free_text",
              obj.get("code") != "E_DISPATCHER_FREE_TEXT", "code=%r" % obj.get("code"))
        check("A5 DP 的 resolved_kind=ag_id", res.get("resolved_kind") == "ag_id",
              "resolved_kind=%r" % res.get("resolved_kind"))
        check("A6 DP 的会话来自 L0（不是查不到会话）",
              obj.get("expected_session") == dp_sid and obj.get("code") != "E_NO_DISPATCHER_SESSION",
              "expected=%r l0=%r" % (obj.get("expected_session"), dp_sid))
        check("A7 DP 只允许自己的会话签（边界不放大）",
              obj.get("allowed_sessions") == [dp_sid], "allowed=%r" % (obj.get("allowed_sessions"),))

        # ---------- ① 坏 fixture：注入历史默认 ----------
        mut = mutate_default(src_text)
        if mut is None:
            check("B1 能注入历史默认（判据可自证）", False, "锚文本没命中 ⇒ _resolve_dispatcher 变了")
        else:
            mpath = os.path.join(tmp, "mut_default.py")
            open(mpath, "w", encoding="utf-8").write(mut)
            root2, sp2 = make_root(os.path.join(tmp, "neg1"), mpath)
            write_registry(root2, cards)
            rc2, obj2, txt2 = run_sign(root2, sp2, BLANK_TID, "AC4 注入默认")
            check("B1 注入历史默认后：空派单方不再被拒",
                  obj2.get("code") != "E_DISPATCHER_UNKNOWN",
                  "code=%r rc=%s" % (obj2.get("code"), rc2))
            check("B2 注入的默认值留下指纹（resolved_kind=ag_id 而 resolved_from=none）",
                  (obj2.get("dispatcher_resolution") or {}).get("resolved_kind") == "ag_id",
                  "resolved_kind=%r" % (obj2.get("dispatcher_resolution") or {}).get("resolved_kind"))

        # ---------- ③ 注入即翻转：回退 id 域 ----------
        mut2 = mutate_universe(src_text)
        if mut2 is None:
            check("C1 能回退 id 域（判据可自证）", False, "锚文本没命中 ⇒ 判据没跟上代码")
        else:
            m2path = os.path.join(tmp, "mut_universe.py")
            open(m2path, "w", encoding="utf-8").write(mut2)
            root3, sp3 = make_root(os.path.join(tmp, "neg2"), m2path)
            write_registry(root3, cards)
            rc3, obj3, txt3 = run_sign(root3, sp3, DP_TID, "AC4 回退 id 域")
            check("C1 回退 id 域后：DP 重新变 free_text（并集承重）",
                  obj3.get("code") == "E_DISPATCHER_FREE_TEXT",
                  "code=%r" % obj3.get("code"))
            rc4, obj4, txt4 = run_sign(root3, sp3, BLANK_TID, "AC4 回退 id 域")
            check("C2 回退 id 域不影响空派单方判据",
                  obj4.get("code") == "E_DISPATCHER_UNKNOWN", "code=%r" % obj4.get("code"))

    # ---------- AC④ 第一肢：唯一解析函数被调用 ----------
    n = src_text.count("_resolve_dispatcher(cur)")
    check("D1 _resolve_dispatcher 单一入口被调用（≥1 处）", n >= 1, "命中 %d 行" % n)

    bad = [r for r in results if not r[1]]
    print("\n合计：%d 条断言 / %d 绿 / %d 红" % (len(results), len(results) - len(bad), len(bad)))
    return 0 if not bad else 1


if __name__ == "__main__":
    sys.exit(main())
