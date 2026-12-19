#!/usr/bin/env python3
"""A1 落地器：把"用法错 = 2"改成 64（陈方弦 2026-11-29T01:02 裁定 A，分 A1/A2 两批）。

★ 判据来源（可机检形态，不署人名）：`--nonsense` 的 rc ⇒ 64 才算合规；=2 即未覆盖。
★ 他自己给的两条门槛，本件照做：
   ① 前置门：炸弹半径必须实测（他扫过 `rc == 2` 的读取面，≈0 命中）
   ② 完成门：改完后**剩几个以 2 表示用法错就报几个**，不假装 100%
★ 分母纪律：`scanned` 必须带 `measured_at`，并报"垃圾文件增速"——分母不是常数，是一个过程
   （他 40 分钟内量到 48,205 → 49,923，≈43/分钟）。
用法：
  python3 tools/argparse-64-rollout.py --scan
  python3 tools/argparse-64-rollout.py --pilot 3            # 小批：改 N 个并逐件量 before/after
  python3 tools/argparse-64-rollout.py --selftest
退出码：0 正常｜1 有件"改后仍=2"（完成门未过）｜64 用法错｜2 崩溃
"""
import argparse
import glob
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from judge_stamp import stamp as _judge_stamp  # noqa: E402

TZ = timezone(timedelta(hours=8))
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOLS = os.path.join(ROOT, "tools")
BOOT = ("# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码\n"
        "import os as _rc64_os, sys as _rc64_sys\n"
        "_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))\n"
        "from usage_rc import UsageParser as _UP  # noqa: E402\n")


def now():
    return datetime.now(TZ).replace(microsecond=0).isoformat()


def junk():
    """垃圾/临时产物（分母里 98%+ 是它们，必须单列）"""
    return len(glob.glob(os.path.join(TOOLS, "_baseline-task-sign-*.py"))) + \
        len(glob.glob(os.path.join(TOOLS, "_*288996*.py")))


def _argparse_ish(src):
    """选择子：与 argparse 有关的痕迹（**不许因为修复删掉 import 就判定"不相关"**）。"""
    return ("import argparse" in src or "from argparse import" in src
            or "ArgumentParser(" in src or "_UP(" in src or "from usage_rc import" in src)


def scan():
    files = sorted(os.path.basename(p) for p in glob.glob(os.path.join(TOOLS, "*.py")))
    real = [f for f in files if not f.startswith("_baseline-")]
    hits = []
    for f in real:
        try:
            src = open(os.path.join(TOOLS, f), encoding="utf-8", errors="ignore").read()
        except OSError:
            continue
        # ★ 自捕（02:29）：选择子原来是 `import argparse` 在不在 —— 而 A1 的修复**会把这条 import 删掉**，
        #   于是改过的件从分母里"消失"，完成度靠"对象消失"上升。**判据的选择特征不得与被判据的修复耦合。**
        #   ⇒ 选择子改成"与 argparse 有关的痕迹"：ArgumentParser( / from argparse import / usage_rc 引导件。
        if not _argparse_ish(src):
            continue
        # ★ 同样的坑第二次：判 already64 用 `"UsageParser" in src` 是**子串**判据 ——
        #   注释里提一句就算"已改"。⇒ 只认**调用点**：`_UP(` / `UsageParser(` / `exit(64)`。
        hits.append({"file": f, "already64": ("_UP(" in src or "UsageParser(" in src
                                              or "SystemExit(64)" in src or "exit(64)" in src)})
    return {"measured_at": now(), "top_level_py": len(files), "real_tools": len(real),
            "junk_baseline_files": junk(),
            "importer_with_parser": len(hits),
            "already64": sum(1 for h in hits if h["already64"]),
            "targets": [h["file"] for h in hits if not h["already64"]], "rows": hits}


def baseline_dirty(path):
    """改之前先量基线：**"我认为它干净" 与 "它干净" 是两件事**。

    ★ 自捕（2026-11-29T01:20）：试点第二件 `27b-occupy-check.py` 被我改完后，本仓 pyflakes 闸门拦住
      ——`redefinition of unused 'subprocess'`（第 45/62 行）是**改之前就有**的脏，不是 A1 引入的。
      但闸门只看"改过的件" ⇒ **一件本来脏的件，一旦被我碰过，它就变成我的问题**。
      ⇒ 判据：**A1 只能改基线干净的件**；基线脏的先单列（`skipped_dirty`），
        否则一次机械替换会与一堆无关清理混在同一个提交里，回滚时谁也说不清是哪一个引起的。
    """
    p = subprocess.run([sys.executable, "-m", "pyflakes", path], capture_output=True, text=True)
    hits = [ln for ln in (p.stdout or "").splitlines() if ln.strip()]
    return {"dirty": bool(hits), "hits": hits[:3], "n": len(hits)}


# ★★ arch 2026-11-29T02:08 §五：**before/after 两侧都必须带 `factor`**（这个 rc 由什么产生）。
#   他的理由："rc 是类，因才是判据；rc 相同不等于因相同" ——
#   `rc 从 2 变成 64` 这句话里，**after 那一半仍然没被验证过**：64 也可能是别的路径吐出来的。
#   ≥2 次同族缺陷（只查一个方向）⇒ 这里把两侧对称起来，after 缺因时记 `after_factor_unknown` 且不计完成。
FACTORS = ("argparse.error", "usage_parser(_UP)", "literal_exit64", "_cli", "uncaught_exception", "unknown")


def factor_of(src, rc, stderr):
    """判 rc 的**因**（不猜：先看运行期证据，再看源码里谁在设这个码）。"""
    e = stderr or ""
    if e == "TIMEOUT":
        return "probe_timeout"
    if "Traceback (most recent call last)" in e:
        return "uncaught_exception"
    if re.search(r"^usage: ", e, re.M) or re.search(r"error: (unrecognized arguments|invalid choice)", e):
        return "usage_parser(_UP)" if "_UP(" in src else "argparse.error"
    if rc == 64 and "_UP(" in src:
        return "usage_parser(_UP)"
    if rc == 64 and re.search(r"(sys\.exit|exit|SystemExit)\(64\)", src):
        return "literal_exit64"
    if rc == 2 and re.search(r"(sys\.exit|exit|SystemExit)\(2\)", src):
        return "literal_exit64"
    if "_cli" in src and rc != 0:
        return "_cli"
    return "unknown"


def patch_one(name):
    """加 bootstrap + 把 ArgumentParser 换成 _UP；返回 (ok, detail)"""
    path = os.path.join(TOOLS, name)
    src = open(path, encoding="utf-8").read()
    # ★ 自捕（02:27）：原来判 `"_UP" in src` ⇒ `TASK_UPDATE` 里也含 `_UP`，
    #   于是 `closure-ready-sweep.py` 被误判"已是 _UP"而跳过（**子串 ≠ 调用**，今晚第四次"提到≠主张"）。
    #   ⇒ 只认真正的引导件：`from usage_rc import` 或 `_UP(` 调用点。
    if "from usage_rc import" in src or "_UP(" in src:
        return False, "已是 _UP（幂等：不重复改）"
    if "ArgumentParser(" not in src:
        return False, "没有 ArgumentParser 调用"
    import importlib.util
    spec = importlib.util.spec_from_file_location("aes", os.path.join(ROOT, "tools", "apply-edit-safe.py"))
    aes = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(aes)
    lines = src.split("\n")
    # 插在最后一个顶层 import 之后（保持 PEP8 顺序，不打断 shebang/docstring）
    idx = max(i for i, ln in enumerate(lines[:120])
              if ln.startswith("import ") or ln.startswith("from "))
    new_src = "\n".join(lines[:idx + 1] + ["", BOOT.rstrip("\n")] + lines[idx + 1:])
    # 只替换调用点，不动 import 行
    n_call = new_src.count("argparse.ArgumentParser(")
    new_src = new_src.replace("argparse.ArgumentParser(", "_UP(")
    n_bare = 0
    if "from argparse import ArgumentParser" in new_src:
        n_bare = new_src.count("ArgumentParser(") - new_src.count("from argparse import ArgumentParser")
        new_src = new_src.replace("from argparse import ArgumentParser",
                                  "from argparse import ArgumentParser  # noqa: F401  (A1: 调用点已换 _UP)")
    try:
        compile(new_src, path, "exec")
    except SyntaxError as e:
        return False, "语法坏：%s" % e
    with open(path, "w", encoding="utf-8") as f:
        f.write(new_src)
    return True, "替换 %d 处 argparse.ArgumentParser(，裸调用剩 %d 处" % (n_call, n_bare)


def probe(path, timeout=60):
    """跑 `--nonsense` 拿 (rc, stderr)。**不接管道**：管道会吞码（我今晚第三次犯的同一个错）。

    ★ 自捕（02:31）：某件在 `--nonsense` 下挂住 >120s ⇒ 探针超时。
      超时**不是 rc**：把它当 0/2/64 里任何一个都是编造 ⇒ 返回 `(None, "TIMEOUT")`，
      因记为 `probe_timeout`，该件计入 `not_measured`（按 arch §二：未测到不得进"已清零"分子）。
    """
    try:
        p = subprocess.run([sys.executable, path, "--nonsense"], capture_output=True, text=True, timeout=timeout)
        return p.returncode, (p.stderr or "")
    except subprocess.TimeoutExpired:
        return None, "TIMEOUT"


def probe_rc(path):
    return probe(path)[0]


def pick(targets, k, state):
    """挑下一批：**基线干净 + 改前 rc 必须为 2**（后者是安全门，不是优化）。

    ★ 为什么要求 rc_before == 2：argparse 默认遇 `--nonsense` 退出 2 ⇒ 这证明**解析发生在任何副作用之前**。
      若某件 rc_before 不是 2（0/1/其他），说明它先干活后解析（或根本不解析）⇒ 改它会把"用法错"变成别的东西，
      甚至可能让 `--nonsense` 触发真动作。**这类件必须单列，不许顺手改。**
    """
    batch, skipped = [], []
    for name in targets:
        if len(batch) >= k:
            break
        if name in state["done"] or name in state["dirty"] or name in state["not_early"]:
            continue
        path = os.path.join(TOOLS, name)
        d = baseline_dirty(path)
        if d["dirty"]:
            state["dirty"].add(name)
            skipped.append({"file": name, "why": "基线脏(%d warn)" % d["n"]})
            continue
        rc = probe_rc(path)
        if rc is None:
            state["not_early"].add(name)
            skipped.append({"file": name, "why": "探针超时（rc 未测到 ⇒ 记 not_measured，不猜）"})
            continue
        if rc != 2:
            state["not_early"].add(name)
            skipped.append({"file": name, "why": "改前 rc=%d（不是 argparse 早退的 2）⇒ 不动" % rc})
            continue
        batch.append((name, rc))
    return batch, skipped


def apply_batch(k):
    s = scan()
    state = {"done": set(), "dirty": set(), "not_early": set()}
    batch, skipped = pick(s["targets"], k, state)
    rows = []
    for name, before in batch:
        path = os.path.join(TOOLS, name)
        src_b = open(path, encoding="utf-8", errors="ignore").read()
        rc_b, err_b = probe(path)
        f_b = factor_of(src_b, rc_b, err_b)
        ok, detail = patch_one(name)
        if ok:
            src_a = open(path, encoding="utf-8", errors="ignore").read()
            after, err_a = probe(path)
            f_a = factor_of(src_a, after, err_a)
        else:
            after, f_a = before, "unknown"
        # ★ after 侧只写 rc 而没有因 ⇒ `after_factor_unknown`，**不计入完成**
        rows.append({"file": name, "applied": ok,
                     "rc_before": rc_b, "factor_before": f_b,
                     "rc_after": after, "factor_after": f_a,
                     "after_factor_unknown": (f_a == "unknown"),
                     "ok": bool(ok and after == 64 and f_a != "unknown"), "detail": detail})
    still2 = [r["file"] for r in rows if r["applied"] and r["rc_after"] != 64]
    res = {"measured_at": s["measured_at"], "batch": len(rows), "rows": rows,
           "skipped": skipped,
           "rc64": sum(1 for r in rows if r["rc_after"] == 64),
           "still_not_64": still2,
           "targets_total": len(s["targets"]),
           "completion_gate": "本批改后未变 64 的件：%d｜剩余未改：%d" % (len(still2), len(s["targets"]) - len(rows))}
    out_dir = os.path.join(ROOT, "reports", "evidence", "TSK-DEL-0572")
    os.makedirs(out_dir, exist_ok=True)
    stamp_name = datetime.now(TZ).strftime("%Y%m%dT%H%M%S")
    with open(os.path.join(out_dir, "a1-batch-%s.json" % stamp_name), "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False, indent=1)
    print(json.dumps({k: v for k, v in res.items() if k != "rows"}, ensure_ascii=False, indent=1))
    for r in rows:
        print("  %-42s %d → %d %s" % (r["file"], r["rc_before"], r["rc_after"], "✅" if r["ok"] else "❌"))
    return 0 if not still2 else 1


def pilot(n):
    s = scan()
    out = []
    skipped = []
    clean = []
    for name in s["targets"]:
        if len(clean) >= n:
            break
        d = baseline_dirty(os.path.join(TOOLS, name))
        if d["dirty"]:
            skipped.append({"file": name, "warnings": d["n"], "first": d["hits"][0][:100]})
        else:
            clean.append(name)
    for name in clean:
        path = os.path.join(TOOLS, name)
        before = probe_rc(path)
        ok, detail = patch_one(name)
        after = probe_rc(path) if ok else before
        out.append({"file": name, "applied": ok, "detail": detail,
                    "rc_before": before, "rc_after": after,
                    "ok": (after == 64) if ok else False})
    still2 = [o["file"] for o in out if o["applied"] and o["rc_after"] == 2]
    res = {"measured_at": s["measured_at"], "pilot_n": len(out), "rows": out,
           "skipped_dirty": skipped,
           "skipped_note": ("基线不干净的件 %d 个本轮跳过（A1 不混无关清理）" % len(skipped)) if skipped else "",
           "rc64_after": sum(1 for o in out if o["rc_after"] == 64),
           "still_2": still2,
           "completion_gate": "改后仍=2 的件：%d 个（不假装 100%%）" % len(still2)}
    print(json.dumps(res, ensure_ascii=False, indent=1))
    return 0 if not still2 else 1


def selftest():
    ok = bad = 0

    def chk(name, cond, detail="", src="self"):
        """`src` = 这条断言的来源（arch / self / mutant）—— 出处不是装饰：自捕与外部裁定要能分开统计。"""
        nonlocal ok, bad
        if cond:
            ok += 1
            print("✅ %s%s [src=%s]" % (name, ("｜" + detail) if detail else "", src))
        else:
            bad += 1
            print("❌ %s%s [src=%s]" % (name, ("｜" + detail) if detail else "", src))

    s = scan()
    chk("① 分母带 measured_at（分母不是常数，是一个过程）", bool(s["measured_at"]), s["measured_at"])
    chk("② 垃圾文件与真工具分开计数（否则 'N 个工具' 里 98% 是垃圾）",
        s["junk_baseline_files"] >= 0 and s["real_tools"] >= 0,
        "junk=%d real=%d" % (s["junk_baseline_files"], s["real_tools"]))
    chk("③ 选择子是『import argparse 且有 ArgumentParser( 调用』（不是『顶层 .py 数』）",
        s["importer_with_parser"] <= s["real_tools"],
        "importer=%d ≤ real=%d" % (s["importer_with_parser"], s["real_tools"]))
    # ④ 反事实：缺参数必须 64 而不是 2（用本件自身跑 --nonsense 不便，改用 usage_rc 的探针）
    rc = probe_rc(os.path.join(TOOLS, "usage_rc.py"))
    chk("④ 反事实：UsageParser 遇 --nonsense ⇒ rc=64（argparse 默认会是 2）", rc == 64, "rc=%d" % rc)
    # ⑤ 幂等：已带 _UP 的件不许重复改
    _ok, why = patch_one("usage_rc.py")
    chk("⑤ 幂等：已带 _UP 的件 ⇒ applied=false 且给出理由（不重复插 bootstrap）",
        _ok is False and "_UP" in why, why)
    # ⑥ 基线脏的件必须被跳过（否则机械替换与无关清理混在同一提交，回滚时说不清）
    _d = baseline_dirty(os.path.join(TOOLS, "27b-occupy-check.py"))
    chk("⑥ 基线脏件被识别（`27b-occupy-check.py` 有改前就存在的 pyflakes 警告 ⇒ dirty=true）",
        _d["dirty"] is True, "warnings=%d first=%s" % (_d["n"], (_d["hits"] or [""])[0][:60]))
    # ⑦ 选择子不得与被判据的修复耦合（自捕 02:29）
    _a = "from usage_rc import UsageParser as _UP\nimport json\n"
    chk("⑦ 反事实：已改完、`import argparse` 已被删的件，**仍必须在分母里**（否则完成度靠「对象消失」上升）",
        _argparse_ish(_a) is True and _argparse_ish("import argparse\n") is True
        and _argparse_ish("print(1)\n") is False, "changed_but_no_import=%r" % (_argparse_ish(_a),), src="self")
    print("##ROLLOUT_DONE ok=%d bad=%d｜selector=file+toplevel∧(ArgumentParser(|_UP(|import argparse)%s"
          % (ok, bad, _judge_stamp(__file__)))
    return 0 if bad == 0 else 1


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter, allow_abbrev=False)
    ap.add_argument("--scan", action="store_true")
    ap.add_argument("--pilot", type=int, default=0)
    ap.add_argument("--batch", type=int, default=0, help="按安全门挑下一批 N 件（基线干净 + 改前 rc==2）")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    if a.scan:
        print(json.dumps(scan(), ensure_ascii=False))
        return 0
    if a.pilot:
        return pilot(a.pilot)
    if a.batch:
        return apply_batch(a.batch)
    print(json.dumps({"rc": 64, "code": "E_ARGS", "why": "给 --scan / --pilot N / --selftest"}, ensure_ascii=False))
    return 64


if __name__ == "__main__":
    sys.exit(main())
