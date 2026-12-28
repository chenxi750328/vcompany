#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""snapshot-freshness.py —— 派生快照新鲜度判据（`config/flow/templates.json`）

为什么需要（VP 2026-11-30T12:56）：
  `config/flow/templates.json` 是**从真源文档派生**的快照，被 7 个工具读
  （task-register / task-update / stage-president-item / flow-instance / flow-backfill /
    flow-templates-build / test-stage-rc-contract）。
  真源改了而快照没重建 ⇒ **旧模板集继续被当成真源用**（J4 绿了，而建单仍走 8 模板）。
  这与「台账 action ↔ 声明表」是同一族的第二次发作：**两处真源 + 单向血缘 + 无新鲜度校验**。

★★ 算法必须与生成器一致，否则**每份文件都会被判 stale**（假 stale 比不校验更糟）：
  生成器 `tools/flow-templates-build.py:114` 用 `sha256(bytes)[:8]`；
  **不是 git hash-object**（那是 `blob <len>\\0` + 内容的 sha1）。
  实测同一份 V4：sha256[:8]=c62a517d（快照记录的）｜git hash-object[:8]=cd69c183。
  ⇒ 本工具同时打印两者，就是为了让「换了算法」这件事一眼可见。

退出码：0 新鲜｜22 过期（snapshot_stale，不许照读）｜2 判不了（快照/真源缺失、meta 缺字段）
"""
import hashlib
import io
import json
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SNAP = os.path.join(ROOT, "config/flow/templates.json")
def find_readers(root=None):
    """AST 数据流判据：谁**真的读**了快照。三格分开，不许并成一个"命中"。

    ★ VP 2026-11-30T13:56 二：判"读没读"两向都会错 ——
        ① 命中 ≠ 读：文件名出现在 argparse help 文本/注释里（stage-president-item、test-stage-rc-contract）
        ② 不命中 ≠ 不读：路径可能是**拼出来**的（task-update 原 :1653 os.path.join(BASE_DIR, ...)）
      ⇒ 判据必须找 open/json.load 的**调用点**并追一层变量来源；且**间接读**（import flow_snapshot
        再调 require_fresh）也必须算读，否则会把 3 件走公共层的判成"不读"（我的第一版就这么错了）。
    ★ 三格：direct（自己 open/load 该文件）｜indirect（走 flow_snapshot 公共闸门）｜mention_only（只在字符串里出现）
    """
    import ast
    root = root or ROOT
    TAG = "templates.json"
    out = {}
    for name in sorted(os.listdir(os.path.join(root, "tools"))):
        if not name.endswith(".py"):
            continue
        p = os.path.join(root, "tools", name)
        try:
            tree = ast.parse(open(p, encoding="utf-8").read())
        except SyntaxError:
            continue
        # 1) 收集"含 templates.json 的字符串"以及由它们派生出的变量名（含 os.path.join 包装）
        tainted, changed = set(), True
        for n in ast.walk(tree):
            if isinstance(n, ast.Assign) and _mentions(n.value, TAG):
                for t in n.targets:
                    if isinstance(t, ast.Name):
                        tainted.add(t.id)
        while changed:                      # 传递闭包：x = join(y) 里 y 是 tainted
            changed = False
            for n in ast.walk(tree):
                if isinstance(n, ast.Assign) and any(
                        isinstance(t, ast.Name) and t.id not in tainted for t in n.targets):
                    if any(isinstance(x, ast.Name) and x.id in tainted for x in ast.walk(n.value)):
                        for t in n.targets:
                            tainted.add(t.id)
                        changed = True
        direct = sorted({n.lineno for n in ast.walk(tree)
                         if isinstance(n, ast.Call)
                         and (getattr(n.func, "id", "") or getattr(n.func, "attr", "")) in ("open", "load")
                         and _mentions(n, TAG, tainted)})
        indirect = any(isinstance(n, ast.ImportFrom) and n.module == "flow_snapshot" for n in ast.walk(tree))
        mentions = any(isinstance(n, ast.Constant) and isinstance(n.value, str) and TAG in n.value
                       for n in ast.walk(tree))
        # ★ 标记**互不排斥**：一个文件可以既直读、又走公共闸门（flow-instance 就是）。
        #   互斥分桶会把"既直读又过闸门"的算成直读，于是看不见"它有没有过闸门"这个问题。
        if direct or indirect or mentions:
            out[name] = {"direct": bool(direct), "gate": indirect,
                         "mention_only": bool(mentions and not (direct or indirect)),
                         "lines": direct}
    return out


def _mentions(node, tag, tainted=()):
    """节点的子树里是否出现 tag 字面量，或引用了一个 tainted 变量（路径由拼接/变量生成也算）。"""
    import ast
    for x in ast.walk(node):
        if isinstance(x, ast.Constant) and isinstance(x.value, str) and tag in x.value:
            return True
        if isinstance(x, ast.Name) and x.id in tainted:
            return True
    return False


def check(snap=SNAP, root=ROOT):
    """返回 dict：fresh(bool|None) / reason / 各口径 blob / 读它的工具数"""
    if not os.path.exists(snap):
        return {"fresh": None, "reason": "快照不存在：%s" % os.path.relpath(snap, root)}
    try:
        d = json.load(open(snap, encoding="utf-8"))
    except Exception as e:                                      # noqa: BLE001
        return {"fresh": None, "reason": "快照解析失败：%s" % e}
    m = d.get("meta") or {}
    src, rec = m.get("source"), m.get("doc_blob")
    if not src or not rec:
        return {"fresh": None, "reason": "meta 缺 source 或 doc_blob（不可判，不许当新鲜）"}
    # ★ VP 13:53 三：没存算法 ⇒ **不可判**（rc=2），不许当 fresh 也不许当 stale。
    #   理由：值与规则必须成对存储；缺规则时"算出来不等"只能证明"算法或文件变了"之一，
    #   而把这种情况判成 stale，就是判据自己制造假 stale（今天已经踩过一次）。
    algo = m.get("hash_algo")
    if not algo:
        return {"fresh": None, "rc": 2, "source": src, "recorded": rec,
                "reason": "meta 缺 hash_algo ⇒ **不可判**（不知道 doc_blob 是哪种算法："
                          "sha256[:8] 还是 git hash-object；判 stale 会制造假 stale）"}
    if algo != "sha256[:8]":
        return {"fresh": None, "rc": 2, "source": src, "recorded": rec, "hash_algo": algo,
                "reason": "hash_algo=%s；本件只认 sha256[:8] ⇒ 不可判（不猜别的算法）" % algo}
    # ★★ 2026-12-05 12:4x（CTO）：**一份快照可以由多份真源派生**（IPD 两条模板来自 IPD 规范，
    #   其余六条来自 V4）。只比一份 ⇒ 另一份改了查不出来（12:42:58 的静默覆盖就是这么漏的）。
    #   meta.sources 存在时逐份核；缺字段则退回旧的单源口径（不追溯老产物）。
    _srcs = m.get("sources")
    if isinstance(_srcs, dict) and _srcs:
        _bad, _miss = [], []
        for _rel, _rec2 in sorted(_srcs.items()):
            _pp = _rel if os.path.isabs(_rel) else os.path.join(root, _rel)
            if not os.path.exists(_pp):
                _miss.append(_rel)
                continue
            _cur2 = hashlib.sha256(open(_pp, "rb").read()).hexdigest()[:8]
            if _cur2 != _rec2:
                _bad.append("%s（记录 %s ≠ 现算 %s）" % (_rel, _rec2, _cur2))
        if _miss:
            return {"fresh": None, "reason": "快照声明的真源不存在：%s" % "、".join(_miss),
                    "source": src, "recorded": rec}
        if _bad:
            # ★ 多真源漂移时也必须带齐 report() 要用的口径字段（第一版少了 git_hash_object，
            #   结果 stale 这条路上 report() 直接 KeyError —— 判据红的时候崩，比不判还糟）。
            _gp = _srcs and sorted(_srcs)[0]
            _gv = ""
            try:
                _gv = subprocess.run(["git", "hash-object", os.path.join(root, _gp)], cwd=root,
                                     capture_output=True, text=True).stdout.strip()[:8]
            except Exception:                                   # noqa: BLE001
                _gv = ""
            return {"fresh": False, "source": src, "recorded": rec, "current_sha256": "-",
                    "git_hash_object": _gv, "multi_source_bad": _bad,
                    "built_at": m.get("ts"), "built_by": m.get("built_by"),
                    "templates": len(d.get("templates") or {}), "readers": find_readers(root),
                    "has_simple": "SIMPLE" in (d.get("templates") or {})}
    p = src if os.path.isabs(src) else os.path.join(root, src)
    if not os.path.exists(p):
        return {"fresh": None, "reason": "快照声明的真源不存在：%s" % src, "source": src, "recorded": rec}
    raw = open(p, "rb").read()
    cur = hashlib.sha256(raw).hexdigest()[:8]                 # ★ 与生成器同算法
    try:
        gitv = subprocess.run(["git", "hash-object", p], cwd=root,
                              capture_output=True, text=True).stdout.strip()[:8]
    except Exception:                                          # noqa: BLE001
        gitv = ""
    return {"fresh": cur == rec, "source": src, "recorded": rec, "current_sha256": cur,
            "git_hash_object": gitv, "built_at": m.get("ts"), "built_by": m.get("built_by"),
            "templates": len(d.get("templates") or {}),
            "has_simple": "SIMPLE" in (d.get("templates") or {}),
            "readers": find_readers(root)}


def report(r):
    if r["fresh"] is None:
        print("快照新鲜度：**判不了**｜%s" % r["reason"])
        # ★ 不可判 ≠ 坏：这里坏项是 0（没有任何证据说快照错），不能判过的只有"新鲜度"这一格。
        print("三格：域=config/flow/templates.json｜坏项=0｜不可判=1（缺算法/缺字段）｜通过=NO")
        return 2
    print("域=%s｜快照 built_at=%s by=%s｜templates=%d｜含 SIMPLE? %s"
          % (r["source"], r["built_at"], r["built_by"], r["templates"], r["has_simple"]))
    print("blob 双口径（★ 算法必须与生成器一致，否则每份文件都判 stale）：")
    print("   sha256[:8]（生成器用这个）= %s   ← 与记录 %s %s"
          % (r["current_sha256"], r["recorded"], "相同 ✔" if r["fresh"] else "不同 ✗"))
    print("   git hash-object[:8]          = %s   ← 另一套算法，只作对照，不用于判定" % r["git_hash_object"])
    _rd = r.get("readers") or {}
    _d = sorted(k for k, v in _rd.items() if v.get("direct"))
    _i = sorted(k for k, v in _rd.items() if v.get("gate"))
    _m = sorted(k for k, v in _rd.items() if v.get("mention_only"))
    # ★ 真正要抓的是这个：**直读快照但不过公共闸门** ⇒ 自建第二份实现（VP 13:56 三 的病）
    #   但三类是**设计上就该例外**，必须单列（否则数字变噪声，人就不看了 —— "夹具要单列"同族）：
    #   ① 生成器 flow-templates-build（过闸门会自循环）② 闸门自己 ③ 测试件（必须能写坏快照）
    _EXEMPT = {"flow-templates-build.py": "生成器：过闸门会自循环",
               "snapshot-freshness.py": "闸门自己",
               "_test-snapshot-gate-4.py": "测试件：必须能写坏快照"}
    _self_all = [k for k in _d if not _rd[k].get("gate")]
    _self = [k for k in _self_all if k not in _EXEMPT]
    _self_ex = [k for k in _self_all if k in _EXEMPT]
    print("读这份快照：**直读 %d 个**（自己 open/json.load）：%s" % (len(_d), "｜".join(_d) or "无"))
    print("            **经公共闸门 %d 个**（import flow_snapshot 再 require_fresh）：%s"
          % (len(_i), "｜".join(_i) or "无"))
    print("  只提到（help 文本/字符串里出现过，**不读**）%d 个：%s" % (len(_m), "｜".join(_m) or "无"))
    print("  ★ 直读但不过公共闸门：**有豁免 %d 个**（设计上就该例外）：%s"
          % (len(_self_ex), "｜".join("%s(%s)" % (k, _EXEMPT[k]) for k in _self_ex) or "无"))
    print("  ★★ **无豁免 %d 个（真嫌疑：自建第二份实现）**：%s"
          % (len(_self), "｜".join(_self) or "无"))
    if r["fresh"]:
        print("三格：域=config/flow/templates.json｜坏项=0｜不可判=0｜通过=YES｜rc=0")
        return 0
    if r.get("multi_source_bad"):
        print("★ snapshot_stale（多真源）：%s" % "；".join(r["multi_source_bad"]))
    else:
        print("★ snapshot_stale：快照记录 %s 而真源现算 %s ⇒ 真源改了没重建" % (r["recorded"], r["current_sha256"]))
    print("  ⇒ 处置：跑 tools/flow-templates-build.py 重建；**在此之前不许照读这份快照**")
    print("三格：域=config/flow/templates.json｜坏项=1（真源改了没重建）｜不可判=0｜通过=NO｜rc=22")
    return 22


def selftest():
    """四阶：①现状 ②负控假 blob ⇒ stale(22) ③负控的负控（换 git 算法 ⇒ 假 stale）④meta 缺字段 ⇒ 不可判

    ★ 自证里不许出现「硬编码的期望值」——第 ② 格曾经写成 `report(r2) if False else 22`，
      那会把 22 直接印出来，而 report 根本没跑。**这是假绿的标准形状。**
      现在每一格都真调 report() 并取它的**返回值**当 rc。
    """
    import contextlib
    import tempfile
    fails = []

    def run_rc(r):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = report(r)
        return rc, buf.getvalue()

    r0 = check()
    rc0, _ = run_rc(r0)
    print("[① 现状] fresh=%s｜recorded=%s｜sha256=%s｜git=%s｜report rc=%d（应 0）"
          % (r0["fresh"], r0.get("recorded"), r0.get("current_sha256"), r0.get("git_hash_object"), rc0))
    if not (r0["fresh"] is True and rc0 == 0):
        fails.append("正控-现状应新鲜且 rc=0")

    d = json.load(open(SNAP, encoding="utf-8"))
    tmp = tempfile.mkdtemp()

    d2 = json.loads(json.dumps(d))
    d2["meta"]["doc_blob"] = "deadbeef"
    p2 = os.path.join(tmp, "snap-bad.json")
    json.dump(d2, open(p2, "w"), ensure_ascii=False)
    r2 = check(p2)
    rc2, out2 = run_rc(r2)
    print("[② ★负控] 假 blob ⇒ fresh=%s（应 False）｜report rc=%d（应 22）｜输出含 snapshot_stale=%s"
          % (r2["fresh"], rc2, "snapshot_stale" in out2))
    if not (r2["fresh"] is False and rc2 == 22 and "snapshot_stale" in out2):
        fails.append("负控-假blob必须 stale 且 rc=22 且点名 snapshot_stale")

    r3 = check()
    same_algo = (r3.get("git_hash_object") == r3.get("recorded"))
    print("[③ ★负控的负控] 若把算法换成 git hash-object ⇒ 现状会被判 fresh=%s（真值是 True）"
          "⇒ 换算法 = 全盘假 stale，故 ②只证明'比对'不证明'算法对'" % same_algo)
    if same_algo:
        fails.append("负控的负控-两套算法不该碰巧相等")

    d4 = json.loads(json.dumps(d))
    d4["meta"].pop("doc_blob", None)
    p4 = os.path.join(tmp, "snap-nometa.json")
    json.dump(d4, open(p4, "w"), ensure_ascii=False)
    r4 = check(p4)
    rc4, out4 = run_rc(r4)
    print("[④ 不可判] meta 缺 doc_blob ⇒ fresh=%s（应 None）｜report rc=%d（应 2）｜reason=%s"
          % (r4["fresh"], rc4, r4["reason"]))
    if not (r4["fresh"] is None and rc4 == 2):
        fails.append("不可判必须 None 且 rc=2")

    print("\n三格：域=snapshot-freshness 自证｜坏项=%d｜通过=%s" % (len(fails), "YES" if not fails else "NO"))
    for f in fails:
        print("  ✗", f)
    return 0 if not fails else 3


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        sys.exit(selftest())
    sys.exit(report(check()))
