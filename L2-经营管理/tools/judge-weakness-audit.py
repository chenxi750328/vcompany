#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""judge-weakness-audit.py —— 判据三问的机械审计（恒真 / 自指 / 空集）

## 出处（不占功）

陈方端 2026-12-05 在 TSK-DEL-0919 五轮返工里被同一类病咬了三次，把病机械化成了三问：

  ① **恒真问**：判据在「文件不存在／未跟踪／没跑／没人改」时还成立吗？
     实例：`git diff 为空` 被当成"没改过"的证据，而该件未入库 ⇒ 未跟踪文件 diff 恒空。
  ② **自指问**：证据的基线是不是被测方自己给的？
     实例：判据写「config 与 CLI 实参相等」，而实参也是执行方传的 ⇒ `None == None` 恒绿。
  ③ **空集问**：判据成立时，能不能同时是"什么都没发生"？
     实例：`pending 为空` ≠ 全部 done；「零」必须能解释来源（K+D+I == N）。

TSK-DEL-0923 的验收口径因此改为：**扫判据件 → 逐条问三问 → 至少 2 条真改 → 要"改前绿改后红"的实证**。

## 本件做什么（只做机械部分，不做顿悟部分）

三问本身要靠人回答，但「有没有回答」可以机判：

  · 每个判据件在文件里声明三问的答案（缺一 = 未过三问）：
        WEAK3 = {"tautology": "<怎么排除恒真>", "selfref": "<基线从哪来>", "emptyset": "<零怎么解释>"}
  · **空字符串等于没声明**（伪声明要抓，否则谁都能写个空壳过闸）
  · 每个判据件必须至少有一个**负控**标记（`负控`/`反例`/`rc=2`），
    没有负控的判据不可能是"改前红"的

## 三态 rc

  0 = 所有判据件三问齐备且有负控
  1 = 有未过的（逐个点名缺哪一问）—— **这就是 0923 的工作清单**
  2 = 扫描目录读不到（读不到 ≠ 全过）

## 三问自答（本件也要过自己的闸，否则就是"裁判不上场"）

  恒真问：夹具里放一个"没写过任何声明"的判据件 ⇒ 必须被点名；
          文件不存在时本件报 rc=2 而不是 rc=0（读不到≠全过）。
  自指问：声明文本由**被审件自己**提供，所以本件不判"声明说得好不好"，
          只判"声明有没有 + 有没有负控"——**不假装能审质量**。
  空集问：N=0（一个判据件都没扫到）⇒ rc=2，不许当成"全过"。
"""
from __future__ import annotations

import argparse
import ast
import hashlib
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from judge_rc import declare  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOLS = os.environ.get("WEAK3_DIR") or os.path.join(ROOT, "tools")

# 哪些文件算"判据件"：自证件 + 各类 check/gate/parity 件 + 审计件
PATTERNS = (re.compile(r"^_test-.*\.py$"), re.compile(r".*-check.*\.py$"),
            re.compile(r".*-gate.*\.py$"), re.compile(r".*-parity.*\.py$"),
            re.compile(r".*-audit.*\.py$"))
KEYS = ("tautology", "selfref", "emptyset")
# ★★ 2026-12-05 13:1x（陈方端 F1，总裁转来）：**负控不能靠文本扫描。**
#   她做了夹具 A：一个没有任何负控的文件，只 print 了一句「本件 rc=2 表示证据缺失」，
#   加上 WEAK3 三个真答案 ⇒ 旧实现判 ✓ 通过。这正是三问①的教科书形态：
#   「有负控」这个判据，在没有负控时也成立。而且 `rc=2` 是本族工具最爱写进 docstring 的字样。
#   ⇒ 现在「有负控」= 该件**支持变异入口**（`--mutant` / 环境 MUTANT=1 或 MUTATE=1），
#     且**真跑一次 rc 会翻转**（正常 rc vs 变异 rc 不同）。文本只作提示，不作判据。
MUTANT_ARG = "--mutant"
MUTANT_ENVS = ("MUTANT", "MUTATE")
NEG_HINT_MARKERS = ("负控", "反例")     # 只用于"提示"，不参与判定


def regression_judges():
    """回归集里真正在把关的判据件（从 case.cmd 里抽 tools/xxx.py）。

    ★ 为什么要收窄：全 tools/ 扫出 504 个"判据件"，一次给人 504 张 = 等于没派。
      真正决定 CI 红绿的只有回归集里那几个 —— 那才是 0923 的工作清单。
    """
    p = os.path.join(ROOT, "data", "qa", "regression-cases.json")
    try:
        d = json.load(open(p, encoding="utf-8"))
    except (OSError, ValueError):
        return None
    names = set()
    for c in d.get("cases") or []:
        for m in re.finditer(r"tools/([\w.-]+\.py)", str(c.get("cmd") or "")):
            names.add(m.group(1))
    return names


def judge_files(scope="regression"):
    out = []
    if scope == "regression":
        names = regression_judges()
        if names is None:
            return None
        cand = [os.path.join(TOOLS, n) for n in sorted(names)]
        return [p for p in cand if os.path.exists(p)]
    return _scan_all()


def _scan_all():
    out = []
    if not os.path.isdir(TOOLS):
        return out
    for n in sorted(os.listdir(TOOLS)):
        if not n.endswith(".py"):
            continue
        if any(p.match(n) for p in PATTERNS):
            out.append(os.path.join(TOOLS, n))
    return out


def read_weak3(path):
    """取 WEAK3 声明（AST 优先，正则兜底）。返回 (dict, 是否语法可解析)。"""
    src = open(path, encoding="utf-8", errors="replace").read()
    try:
        tree = ast.parse(src)
    except SyntaxError:
        return {}, False
    for node in tree.body:
        # ★ 陈方端 F2（假红）：原来只收 ast.Assign，`WEAK3: Dict[str,str] = {...}`（AnnAssign）
        #   被漏掉 ⇒ 判「缺三问」。危害不是少认一个，而是把作者赶去改**写法**（删类型注解）而不是改**内容**。
        tgt = None
        if isinstance(node, ast.Assign):
            if any(isinstance(t, ast.Name) and t.id == "WEAK3" for t in node.targets):
                tgt = node.value
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) \
                and node.target.id == "WEAK3":
            tgt = node.value
        if tgt is None:
            continue
        try:
            val = ast.literal_eval(tgt)
        except (ValueError, SyntaxError):
            val = None
        if isinstance(val, dict):
            return {str(k): str(v or "") for k, v in val.items()}, True
        # 兜底：`WEAK3 = dict(tautology="…", …)` 这种写法（字面量求值失败但内容可读）
        try:
            _src = ast.get_source_segment(src, tgt) or ""
        except Exception:                                       # noqa: BLE001
            _src = ""
        got = {}
        for k in KEYS:
            m = re.search(r"%s\s*[=:]\s*[\"']([^\"']*)[\"']" % k, _src)
            if m:
                got[k] = m.group(1)
        return got, True
    return {}, True


def has_mutant_entry(src):
    """静态：文件里有没有**真的被判断过**的变异开关。

    ★ 只认 AST 里的**代码**，不扫原始文本里的字符串：
      第一版用正则兜底，结果把"夹具里写着的 --mutant 字样"也算成入口
      ⇒ 自证件被当成有变异入口 ⇒ 审计去跑它 ⇒ 它再跑审计 ⇒ 递归挂死（实测 10 分钟不返回）。
      这就是"文本当行为"的第二次咬人，与陈方端 F1 同族，所以这里连兜底也去掉。
    """
    try:
        tree = ast.parse(src)
    except SyntaxError:
        return False
    for n in ast.walk(tree):
        # 形态①：`if "--mutant" in sys.argv:` / `if os.environ.get("MUTANT"):`
        if isinstance(n, ast.If):
            for c in ast.walk(n.test):
                if isinstance(c, ast.Constant) and isinstance(c.value, str) \
                        and (c.value == MUTANT_ARG or c.value in MUTANT_ENVS):
                    return True
        # 形态①b：`_mutant = "--mutant" in sys.argv`（判断写在赋值里，也在代码里）
        if isinstance(n, ast.Compare):
            for c in [n.left] + list(n.comparators):
                if isinstance(c, ast.Constant) and isinstance(c.value, str) \
                        and (c.value == MUTANT_ARG or c.value in MUTANT_ENVS):
                    return True
        # 形态②：`add_argument("--mutant", action="store_true")`
        if isinstance(n, ast.Call):
            for a in list(n.args) + [k.value for k in (n.keywords or [])]:
                if isinstance(a, ast.Constant) and isinstance(a.value, str) \
                        and (a.value == MUTANT_ARG or a.value in MUTANT_ENVS):
                    return True
        # 形态③：`os.environ["MUTANT"]`
        if isinstance(n, ast.Subscript):
            sl = n.slice
            if isinstance(sl, ast.Constant) and isinstance(sl.value, str) and sl.value in MUTANT_ENVS:
                return True
    return False


def _depth():
    try:
        return int(os.environ.get("WEAK3_AUDIT_DEPTH") or "0")
    except ValueError:
        return 0


def run_judge(path, mutant=False, timeout=90):
    """跑一次判据件，返回 rc（超时返回 'timeout'，起不来返回 'error'）。"""
    import subprocess
    env = dict(os.environ)
    # ★ 递归闸：被审件里可能就有审计（自证件），它跑起来又会来审别人 ⇒ 没有闸会无限套娃
    #   （实测：把它识别出变异入口后，审计挂 10 分钟不返回）。深度写进子进程环境，嵌套时只做静态判定。
    env["WEAK3_AUDIT_DEPTH"] = str(_depth() + 1)
    if mutant:
        for k in MUTANT_ENVS:
            env[k] = "1"
        argv = [sys.executable, path, MUTANT_ARG]
    else:
        for k in MUTANT_ENVS:
            env.pop(k, None)
        argv = [sys.executable, path]
    try:
        r = subprocess.run(argv, capture_output=True, text=True, env=env, timeout=timeout, cwd=ROOT)
        return r.returncode
    except subprocess.TimeoutExpired:
        return "timeout"
    except Exception:                                        # noqa: BLE001
        return "error"


def mutant_verdict(path, src):
    """行为化负控：静态过 + **真跑翻转**。返回 (ok, 说明)。"""
    if not has_mutant_entry(src):
        return False, ("无可验证的负控：没有变异入口（--mutant / MUTANT=1）⇒ "
                       "『有负控』这句话在文本上成立、在行为上不可知（陈方端 F1）")
    if _depth() >= 1:
        # 嵌套审计（被审件自己也是审计器）：**不递归真跑**，只承认静态入口，
        # 并把这句"我没有在第二层验证"写进结果——不假装验证过。
        return True, "嵌套层：仅静态确认有变异入口（外层已行为验证）"
    base = run_judge(path, mutant=False)
    mut = run_judge(path, mutant=True)
    if base in ("timeout", "error") or mut in ("timeout", "error"):
        return False, "变异对照跑不起来（base=%s mutant=%s）⇒ 不可判" % (base, mut)
    if mut == base:
        return False, ("声称有变异入口但 rc 不翻转（base=%s mutant=%s）⇒ 负控是假的" % (base, mut))
    if mut == 0:
        return False, "变异体下 rc=0 ⇒ 声明坏了却还绿（base=%s）" % (base,)
    return True, "变异翻转 base=%s → mutant=%s" % (base, mut)


def audit_one(path):
    weak, parsable = read_weak3(path)
    src = open(path, encoding="utf-8", errors="replace").read()
    missing = [k for k in KEYS if not str(weak.get(k) or "").strip()]
    bad = []
    if not parsable:
        bad.append("语法坏（无法解析，判据本身跑不起来）")
    if missing:
        bad.append("缺三问：" + " / ".join(missing))
    neg_ok, neg_why = mutant_verdict(path, src)
    if not neg_ok:
        bad.append(neg_why)
    return {"file": os.path.basename(path), "bad": bad, "neg": neg_why,
            "declared": [k for k in KEYS if str(weak.get(k) or "").strip()]}


def main(argv=None):
    # ★ 陈方端 F4：`--json` 模式下 stdout 必须是纯 JSON。declare() 会打一行 RC_SEMANTICS
    #   （给人看的），它在 json 模式下必须走 stderr —— 否则下游 `json.loads(首行)` 直接炸。
    _argv = list(sys.argv[1:] if argv is None else argv)
    _json_mode = "--json" in _argv
    _saved = sys.stdout
    if _json_mode:
        sys.stdout = sys.stderr
    try:
        declare(uses=(0, 1, 2), note="扫描目录读不到 / 一个判据件都没扫到（N=0 不算全过）")
    finally:
        sys.stdout = _saved
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--quiet", action="store_true", help="只报汇总与坏项")
    ap.add_argument("--update-baseline", action="store_true", help="把当前清单写成基线（算差集用）")
    ap.add_argument("--scope", default="regression", choices=("regression", "all"),
                    help="regression=只审回归集里在把关的判据件（默认，工作清单就是它）；all=全 tools/")
    a = ap.parse_args(argv)

    if not os.path.isdir(TOOLS):
        print("⏸️ rc=2 不可判：扫描目录读不到（%s）" % TOOLS)
        return 2
    files = judge_files(a.scope)
    if files is None:
        print("⏸️ rc=2 不可判：回归集读不到，无法确定把关判据件清单")
        return 2
    if not files:
        print("⏸️ rc=2 不可判：一个判据件都没扫到（N=0 不许当全过）")
        return 2

    results = [audit_one(p) for p in files]
    bads = [r for r in results if r["bad"]]

    # ★ 陈方端 F3：数字要能被解释，不能只是个总数 —— 分母会动（回归集一加 case 就动）。
    #   所以三格之外再加两样：清单指纹（名字排序后 sha256[:16]）+ 与基线的差集件名。
    names = sorted(r["file"] for r in results)
    fp = hashlib.sha256("\n".join(names).encode("utf-8")).hexdigest()[:16]
    base_path = os.path.join(ROOT, "data", "qa", "judge-weakness-baseline.json")
    added, removed = [], []
    try:
        _b = json.load(open(base_path, encoding="utf-8"))
        _bn = set(_b.get("names") or [])
        added = sorted(set(names) - _bn)
        removed = sorted(_bn - set(names))
    except (OSError, ValueError):
        _b = None
    if getattr(a, "update_baseline", False):
        os.makedirs(os.path.dirname(base_path), exist_ok=True)
        json.dump({"fingerprint": fp, "names": names, "ts": __import__("datetime").datetime.now().astimezone().isoformat(timespec="seconds")},
                  open(base_path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    _payload = {"scanned": len(results), "bad": len(bads), "fingerprint": fp,
                "added": added, "removed": removed,
                "baseline_present": bool(_b),
                "rc_semantics": {"0": "全部三问齐备且负控可验证", "1": "有未过的（工作清单）", "2": "证据缺失（读不到/扫到 0 个）"},
                "results": results}

    if a.json:
        # ★ 陈方端 F4：`--json` 时 stdout 只能是 JSON（原来先打一行 RC_SEMANTICS，下游 json.load 直接炸）
        print(json.dumps(_payload, ensure_ascii=False))
        return 1 if bads else 0

    print("=== 判据三问审计（恒真 / 自指 / 空集）· 口径出处：陈方端 2026-12-05 ===")
    print("【三格】域=%s 判据件 %d 个｜未过三问 %d 个｜通过 %d 个"
          % (a.scope, len(results), len(bads), len(results) - len(bads)))
    print("【清单】指纹 %s｜基线%s｜新增 %d 个%s｜移出 %d 个%s"
          % (fp, "已载入" if _b else "缺失（用 --update-baseline 落基线）",
             len(added), ("：" + "、".join(added[:4])) if added else "",
             len(removed), ("：" + "、".join(removed[:4])) if removed else ""))
    if not a.quiet:
        for r in results:
            if r["bad"]:
                print("  ❌ %-42s %s" % (r["file"], "；".join(r["bad"])))
        ok = [r["file"] for r in results if not r["bad"]]
        if ok:
            print("  ✓ 已过三问 %d 个：%s" % (len(ok), "｜".join(ok[:6]) + ("…" if len(ok) > 6 else "")))
    else:
        for r in bads:
            print("  ❌ %-42s %s" % (r["file"], "；".join(r["bad"])))
    print("\n【说明】本件只判『有没有回答三问』+『负控能不能真跑翻转』，**不判回答得好不好**——后者要靠人。")
    print("         负控不再是文本扫描：要求该件支持 --mutant / MUTANT=1，且**真跑两遍 rc 不同**（陈方端 F1）。")
    print("【结论】rc=%d" % (1 if bads else 0))
    return 1 if bads else 0


if __name__ == "__main__":
    sys.exit(main())
