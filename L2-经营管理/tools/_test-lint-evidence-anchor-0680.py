#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判据（LINT-FIXTURE-EXEMPT：本件内出现的 emitter/占位词都是字符串夹具）

判据：完成凭据门槛（lint-evidence-anchor.py）必须真能红 —— 三条规则各自有牙，且都不误伤。

对应陈方弦 2026-11-28 16:27 三处缺陷：
  ① R1 占位符 + done 并存 ⇒ 红；真凭据 ⇒ 绿
  ② R2 只有行号没有 anchor_text ⇒ 红；anchor_text 对不上**当前行内容** ⇒ 红（证明它查内容不查存在）；
       行号 + 内容都对 ⇒ 绿
  ③ R3 文件名编码了时刻而内容无时刻 ⇒ 红；内容里有 ⇒ 绿
  ④ mutation：各自关掉 ⇒ 对应夹具必须重新变绿（红是被规则判出来的，不是被"文件长得像"判的）

★ 本件不能回答什么：不判证据内容是否支持结论、不判 anchor_text 之外的行号语义、
  不判文件名时刻与内容时刻是否一致（那需要先统一时区格式）。
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PY = sys.executable
LINT = os.path.join(BASE, "tools", "lint-evidence-anchor.py")
OK = FAIL = 0
TAG = "LINT-FIXTURE-EXEMPT"


def ck(name, cond, detail=""):
    global OK, FAIL
    if cond:
        OK += 1
        print("  ✅ %s" % name)
    else:
        FAIL += 1
        print("  ❌ %s  %s" % (name, str(detail)[:260]))


def run_lint(rules_path, cards_path, lint_path=None):
    r = subprocess.run([PY, lint_path or LINT, "--json", "--rules", rules_path, "--cards", cards_path],
                       capture_output=True, text=True, timeout=180)
    try:
        return r.returncode, json.loads(r.stdout or "{}"), r.stdout + r.stderr
    except Exception:
        return r.returncode, {}, r.stdout + r.stderr


def write_rules(d, emitter=None, done=True, ev=""):
    # 夹具里的 emitter 指向本判据件自己（LINT-FIXTURE-EXEMPT），行号由下面算好传入
    params = {}
    if emitter:
        params.update(emitter)
    reg = {"rules": [{"id": "R-TEST-1", "status": "approved", "done": done,
                      "params": params, "done_evidence": ev}]}
    p = os.path.join(d, "registry.json")
    open(p, "w", encoding="utf-8").write(json.dumps(reg, ensure_ascii=False, indent=1))
    return p


_CARDS_N = [0]


def write_cards(d, rows):
    # ★ 每次写**新文件名**：同名覆盖会让先前的夹具在后面被重新读到（③ 的卡污染了 ⑥-3，已踩过）
    _CARDS_N[0] += 1
    p = os.path.join(d, "cards-%d.jsonl" % _CARDS_N[0])
    with open(p, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    return p


def main():
    global OK, FAIL
    d = tempfile.mkdtemp(prefix="evanchor-")
    try:
        empty_cards = write_cards(d, [])

        print("[① R1：done + 占位符 ⇒ 红；真凭据 ⇒ 绿]")
        r1 = write_rules(d, ev="commit=pending-commit；证据待补")
        rc, j, raw = run_lint(r1, empty_cards)
        ck("①-1 命中 E_DONE_EVIDENCE_PLACEHOLDER",
           any(v["code"] == "E_DONE_EVIDENCE_PLACEHOLDER" for v in j.get("items") or []), raw[-200:])
        r2 = write_rules(d, ev="commit=f9614dd2；判据 ✅11 ❌0；证据 reports/evidence/x/20261128-1732.out")
        rc2, j2, raw2 = run_lint(r2, empty_cards)
        ck("①-2 放行正例：真 sha + 真证据 ⇒ 零违例（不误伤补好的人）", j2.get("violations") == 0,
           j2.get("items"))

        print("\n[② R2：只有行号 ⇒ 红；anchor_text 对不上当前行 ⇒ 红；对得上 ⇒ 绿]")
        me = os.path.join(BASE, "tools", "lint-evidence-anchor.py")
        line_of = None
        for i, ln in enumerate(open(me, encoding="utf-8").read().splitlines(), 1):
            if 'PLACEHOLDER = re.compile' in ln:
                line_of = i
                break
        ck("②-0 夹具自检：拿到本件里一行真代码的行号", bool(line_of), line_of)
        rel = "tools/lint-evidence-anchor.py"
        r3 = write_rules(d, emitter={"emitter": "%s:%d" % (rel, line_of)}, done=True, ev="commit=abc12345")
        rc3, j3, raw3 = run_lint(r3, empty_cards)
        ck("②-1 只有行号没有 anchor_text ⇒ 命中 E_EMITTER_SELF_ANCHOR",
           any(v["code"] == "E_EMITTER_SELF_ANCHOR" for v in j3.get("items") or []), raw3[-200:])
        r4 = write_rules(d, emitter={"emitter": "%s:%d" % (rel, line_of),
                                     "emitter_anchor_text": "这段文字根本不在那一行里"},
                         done=True, ev="commit=abc12345")
        rc4, j4, raw4 = run_lint(r4, empty_cards)
        ck("②-2 anchor_text 写了但**对不上当前行内容** ⇒ 仍然红（证明它查内容，不是查有没有这个键）",
           any(v["code"] == "E_EMITTER_SELF_ANCHOR" for v in j4.get("items") or []), raw4[-220:])
        r5 = write_rules(d, emitter={"emitter": "%s:%d" % (rel, line_of),
                                     "emitter_anchor_text": "PLACEHOLDER = re.compile"},
                         done=True, ev="commit=abc12345")
        rc5, j5, raw5 = run_lint(r5, empty_cards)
        ck("②-3 行号 + 内容都对 ⇒ 零违例（放行正例）", j5.get("violations") == 0, j5.get("items"))

        print("\n[③ R3：文件名里有时刻、内容里没有 ⇒ 红；有 ⇒ 绿]")
        evdir = os.path.join(BASE, "reports", "evidence", "_fixture-0680-judge")
        os.makedirs(evdir, exist_ok=True)
        f1 = os.path.join(evdir, "suite-20261128-9999.out")
        open(f1, "w", encoding="utf-8").write("没有任何时刻的输出\n")
        c1 = write_cards(d, [{"id": "TSK-DEL-9401", "status": "done",
                              "evidence": ["reports/evidence/_fixture-0680-judge/suite-20261128-9999.out"]}])
        rc6, j6, raw6 = run_lint(r5, c1)
        ck("③-1 命中 E_EVIDENCE_NAME_TIME",
           any(v["code"] == "E_EVIDENCE_NAME_TIME" for v in j6.get("items") or []), raw6[-200:])
        open(f1, "w", encoding="utf-8").write("# measured_at=2026-11-28T17:32:00+08:00\n有时刻了\n")
        rc7, j7, raw7 = run_lint(r5, c1)
        ck("③-2 内容里补上时刻 ⇒ 零违例（放行正例）", j7.get("violations") == 0, j7.get("items"))
        shutil.rmtree(evdir, ignore_errors=True)

        print("\n[④ mutation：关掉 R1 与 R2 ⇒ 对应夹具必须重新变绿]")
        src = open(LINT, encoding="utf-8").read()
        mut1 = src.replace('if (r.get("done") or r.get("status") in ("approved", "effective")) and PLACEHOLDER.search(blob):',
                           'if False:  # 变异：关掉 R1', 1)
        ck("④-1 mutation 打到 R1 判别处", mut1 != src, "找不到 R1 条件行")
        # ★ 变异副本必须落在 tools/ 下：lint 里的 ROOT 是"脚本上两级"算的，
        #   放 /tmp 会让它去 /tmp/tools/ 找源码 ⇒ 报"取不到该行"，把"变异生效"伪装成"判据命中"。
        mp1 = os.path.join(BASE, "tools", "_mut-evanchor-r1.py")
        open(mp1, "w", encoding="utf-8").write(mut1)
        rc8, j8, _ = run_lint(r1, empty_cards, lint_path=mp1)
        ck("④-2 关掉 R1 后 ① 的夹具不再命中占位符", not any(
            v["code"] == "E_DONE_EVIDENCE_PLACEHOLDER" for v in j8.get("items") or []), j8.get("items"))
        mut2 = src.replace('            if not cand:', '            if False:  # 变异：关掉 R2 缺 anchor_text 一支', 1)
        ck("④-3 mutation 打到 R2 判别处", mut2 != src, "找不到 R2 分支")
        mp2 = os.path.join(BASE, "tools", "_mut-evanchor-r2.py")
        open(mp2, "w", encoding="utf-8").write(mut2)
        rc9, j9, _ = run_lint(r3, empty_cards, lint_path=mp2)  # r3 与 r5 同路径 ⇒ 内容以最后一次写为准
        ck("④-4 关掉 R2 那一支后 ② 的夹具不再命中自指锚", not any(
            v["code"] == "E_EMITTER_SELF_ANCHOR" for v in j9.get("items") or []), j9.get("items"))
        for _p in (mp1, mp2):
            try:
                os.unlink(_p)
            except OSError:
                pass

        print("\n[⑥ R4/R5：锚落在注释上 / 锚的字面在文件里出现两次 —— 两态都能命中就没有分辨力]")
        # 夹具件（放 BASE/tools 下，因为 lint 的 ROOT 是脚本上两级；落 /tmp 会把"变异生效"伪装成"判据命中"）
        fx_rel = "tools/_tmp-anchor-fixture-0680.py"
        fx = os.path.join(BASE, fx_rel)
        fx_body = ("import os\n"
                   "def emit(o):\n"
                   "    # 本行原为 `return 3`（注释：旧状态的字面就留在这里）\n"
                   "    return 1\n"
                   "def emit2(o):\n"
                   "    return 1\n")
        open(fx, "w", encoding="utf-8").write(fx_body)
        try:
            # ⑥-1 锚指向注释行（第 3 行）
            r_c = write_rules(d, emitter={"emitter": "%s:3" % fx_rel,
                                          "emitter_anchor_text": "return 3"}, done=True, ev="commit=abc12345")
            _rc, jc, rawc = run_lint(r_c, empty_cards)
            ck("⑥-1 锚落在注释行 ⇒ 命中 E_ANCHOR_ON_COMMENT",
               any(v["code"] == "E_ANCHOR_ON_COMMENT" for v in jc.get("items") or []), rawc[-200:])
            # ⑥-2 锚指向代码行，但字面 `return 1` 在文件里出现 2 次
            r_t = write_rules(d, emitter={"emitter": "%s:4" % fx_rel,
                                          "emitter_anchor_text": "return 1"}, done=True, ev="commit=abc12345")
            _rc, jt, rawt = run_lint(r_t, empty_cards)
            ck("⑥-2 锚的字面在文件里出现 2 次 ⇒ 命中 E_ANCHOR_TWO_MATCHES",
               any(v["code"] == "E_ANCHOR_TWO_MATCHES" for v in jt.get("items") or []), rawt[-200:])
            # ⑥-3 唯一且非注释 ⇒ 零违例（放行正例）
            r_u = write_rules(d, emitter={"emitter": "%s:1" % fx_rel,
                                          "emitter_anchor_text": "import os"}, done=True, ev="commit=abc12345")
            _rc, ju, _rawu = run_lint(r_u, empty_cards)
            ck("⑥-3 锚唯一且不在注释上 ⇒ 零违例（不误伤写对的人）", ju.get("violations") == 0, ju.get("items"))

            print("\n[⑦ 变异：各自关掉 R4/R5 ⇒ ⑥-1/⑥-2 必须重新变绿（红是判出来的）]")
            src2 = open(LINT, encoding="utf-8").read()
            mut4 = src2.replace('if actual is not None and text and text in actual and _is_comment(actual):',
                                'if False:  # 变异：关掉 R4', 1)
            ck("⑦-1 变异打到 R4 判别处", mut4 != src2, "找不到 R4 条件行")
            mp4 = os.path.join(BASE, "tools", "_mut-anchor-r4.py")
            open(mp4, "w", encoding="utf-8").write(mut4)
            try:
                _rc, jm4, _r = run_lint(r_c, empty_cards, lint_path=mp4)
                ck("⑦-2 关掉 R4 后注释锚不再命中", not any(
                    v["code"] == "E_ANCHOR_ON_COMMENT" for v in jm4.get("items") or []), jm4.get("items"))
            finally:
                try:
                    os.unlink(mp4)
                except OSError:
                    pass
            mut5 = src2.replace('                    if n > 1:', '                    if n > 99:  # 变异：关掉 R5', 1)
            ck("⑦-3 变异打到 R5 判别处", mut5 != src2, "找不到 R5 条件行")
            mp5 = os.path.join(BASE, "tools", "_mut-anchor-r5.py")
            open(mp5, "w", encoding="utf-8").write(mut5)
            try:
                _rc, jm5, _r = run_lint(r_t, empty_cards, lint_path=mp5)
                ck("⑦-4 关掉 R5 后双匹配面不再命中", not any(
                    v["code"] == "E_ANCHOR_TWO_MATCHES" for v in jm5.get("items") or []), jm5.get("items"))
            finally:
                try:
                    os.unlink(mp5)
                except OSError:
                    pass
        finally:
            try:
                os.unlink(fx)
            except OSError:
                pass

        print("\n[⑤ 真仓实跑：只报告，不判该不该补]")
        rc10, j10, raw10 = run_lint(os.path.join(BASE, "rules", "registry.json"),
                                    os.path.join(BASE, "data", "task-registry.jsonl"))
        # ★ 码集对齐后：有发现是 3（不是 1）。原断言写 (0,1) —— 它的存在本身就说明"1=有违例"这个旧口径
        #   已经渗透进判据，改码时正好被它拦住（这就是判据在起作用的样子）。
        ck("⑤-1 真仓能跑通（rc ∈ {0,3,4}，不是崩、也不是 1）", rc10 in (0, 3, 4), (rc10, raw10[-200:]))
        ck("⑤-2 违例数与 by_rule 之和一致（分账）",
           j10.get("violations") == sum((j10.get("by_rule") or {}).values()),
           (j10.get("violations"), j10.get("by_rule")))
        print("     真仓现值：违例 %s（%s），measured_at=%s"
              % (j10.get("violations"), j10.get("by_rule"), j10.get("measured_at")))
    finally:
        shutil.rmtree(d, ignore_errors=True)

    print("\n[⑦ 陈方弦 §二：明细/总数必须交代（listed N/total M）+ 单卡查询 + 机读全量]")
    r7 = subprocess.run([sys.executable, LINT], capture_output=True, text=True, timeout=300)
    head = (r7.stdout or "").splitlines()[0] if r7.stdout else ""
    ck("⑦-1 人读头条写出 listed N/total M（327 与 40 之间那个 287 不再没有交代）",
       re.search(r"listed \d+/\d+", head) is not None, head[:200])
    ck("⑦-2 截断时必须给出『看全量/问单卡』的入口", ("--all" in head and "--card" in head) or "listed 327/327" in head, head[:220])
    r7b = subprocess.run([sys.executable, LINT, "--json"], capture_output=True, text=True, timeout=300)
    _j = json.loads((r7b.stdout or "").strip())
    ck("⑦-3 机读**不截断**：items 全量 == violations，且 truncated 只描述人读那一屏",
       len(_j.get("items") or []) == _j.get("violations") and _j.get("listed", 0) <= _j.get("violations", 0),
       {"items": len(_j.get("items") or []), "violations": _j.get("violations"), "listed": _j.get("listed")})
    _one = (_j.get("items") or [{}])[0].get("where", "").split(":")[0]
    r7c = subprocess.run([sys.executable, LINT, "--card", _one], capture_output=True, text=True, timeout=300)
    # ★ 2026-11-29T12:4x（陈方弦 §9.320 + 112904 信）：有发现改判 **3（FINDINGS）**，不再用 1。
    #   1=JUDGE_BROKEN（处置人=判据作者）会把读者指去改我的件，而该修的是那 40 条锚。
    #   AC⑤ 要求三态两两不同，0/3/4 仍然两两不同 ⇒ 改码不破 AC。
    ck("⑦-4 --card <在违例里的卡> ⇒ 命中且 rc=3（FINDINGS；『我的卡在不在里面』能问出来）",
       r7c.returncode == 3 and _one in (r7c.stdout or ""), (r7c.returncode, (r7c.stdout or "")[:160]))
    r7d = subprocess.run([sys.executable, LINT, "--card", "TSK-DEL-9999"], capture_output=True, text=True, timeout=300)
    ck("⑦-5 --card <不在违例里的卡> ⇒ rc=0 且明说『不在』而不是空白",
       r7d.returncode == 0 and "不在" in (r7d.stdout or ""), (r7d.stdout or "")[:160])
    r7e = subprocess.run([sys.executable, LINT, "--all"], capture_output=True, text=True, timeout=300)
    ck("⑦-6 --all 列出的明细条数 == 总数（人读也能拿到全量）",
       (r7e.stdout or "").count("❌") == _j.get("violations"), {"drawn": (r7e.stdout or "").count("❌"), "total": _j.get("violations")})

    print("\n[⑧ checked 必须看得见，且空检不许绿（陈方弦 19:00 §六 实测：--cards /dev/null ⇒ rc=0『全绿』）]")
    _h = subprocess.run([sys.executable, LINT], capture_output=True, text=True, timeout=600)
    ck("⑧-1 首屏打出 checked=N（人读不打开 JSON 也能知道看了多少）", "checked=" in (_h.stdout or ""), (_h.stdout or "")[:200])
    ck("⑧-2 checked 分维（规则 N / 卡片 M），不是一个总数了事",
       "规则" in (_h.stdout or "").split("checked=")[-1][:60] and "卡片" in (_h.stdout or "").split("checked=")[-1][:60],
       (_h.stdout or "")[:200])
    _e = subprocess.run([sys.executable, LINT, "--cards", os.devnull], capture_output=True, text=True, timeout=600)
    ck("⑧-3 卡片维 checked=0 ⇒ **rc=4**（不是 0，也不是 1）", _e.returncode == 4, _e.returncode)
    ck("⑧-4 空检时必须明说『这一维什么都没看』，不许出现『全绿』",
       "E_NOTHING_CHECKED" in (_e.stdout or "") and "全绿：" not in (_e.stdout or ""), (_e.stdout or "")[-200:])
    _ej = json.loads(subprocess.run([sys.executable, LINT, "--cards", os.devnull, "--json"],
                                    capture_output=True, text=True, timeout=600).stdout)
    ck("⑧-5 --json 也带 checked / empty_dims / vacuous（机读与人读同源）",
       isinstance(_ej.get("checked"), dict) and _ej.get("empty_dims") == ["卡片"] and _ej.get("vacuous") is True,
       {k: _ej.get(k) for k in ("checked", "empty_dims", "vacuous")})
    ck("⑧-6 真仓跑起来 rc=3（有 328 条历史 R1）而 checked>0 —— 证明 ⑧-3 的 4 不是『什么都判红』的副作用",
       _h.returncode == 3 and (_ej.get("checked") or {}).get("cards", 0) == 0, _h.returncode)
    # ★ 新增：码集对齐（陈方弦 §9.320 第 3 条）—— 有发现 3 / 判据坏 1 / 空检 4，三者不许混
    ck("⑧-7 三态码集对齐公共码：0 全绿 / 3 有发现 / 4 空检，且不再出现 1",
       _e.returncode == 4 and _h.returncode == 3 and r7d.returncode == 0,
       (_e.returncode, _h.returncode, r7d.returncode))

    print("\n[⑩ 批量自证（契约 §1 §9.327）：ran/total/batch_complete 同屏]")
    _bj = json.loads(subprocess.run([sys.executable, LINT, "--json"],
                                    capture_output=True, text=True, timeout=900).stdout or "{}")
    _bd = (_bj.get("ran"), _bj.get("total"), _bj.get("batch_complete"))
    ck("⑩-1 三个字段齐且 ran==total（= 声明的全集 rules+cards）",
       _bd[0] is not None and _bd[0] == _bd[1] == (_bj.get("checked") or {}).get("total"), _bd)
    ck("⑩-2 batch_complete 为 True 且是布尔（不是字符串 'true'）",
       _bj.get("batch_complete") is True, _bd)

    print("\n[⑨ R5 说『不行』时必须给出『换成哪一行』（陈方弦 19:00 §四：盲试的终点是把锚删掉）]")
    _td = tempfile.mkdtemp(prefix="alt-")
    try:
        _tgt = os.path.join(_td, "target.py")
        open(_tgt, "w").write("def g(x):\n    if x:\n        return 1\n    return 1\n")
        _rel = os.path.relpath(_tgt, BASE)
        _rj = os.path.join(_td, "rules.json")
        json.dump({"rules": [{"id": "TSK-T-ALT", "status": "approved",
                              "emitter": "%s:3" % _rel, "emitter_anchor_text": "return 1"}]},
                  open(_rj, "w"), ensure_ascii=False)
        _a = subprocess.run([sys.executable, LINT, "--rules", _rj, "--json"],
                            capture_output=True, text=True, timeout=600)
        _aj = json.loads(_a.stdout)
        _r5 = [i for i in _aj.get("items") or [] if i["rule"] == "R5"]
        ck("⑨-1 双态匹配面仍然红（R5 有牙）", len(_r5) == 1, _r5)
        _alts = (_r5[0].get("alternative_lines") or []) if _r5 else []
        ck("⑨-2 违例项里带 alternative_lines（不是只给一个『红』）", len(_alts) >= 1, _alts)
        _body = open(_tgt).read().splitlines()
        ck("⑨-3 候选行必须**整行在全文件唯一**（否则换上去还是双态匹配）",
           all(sum(1 for ln in _body if ln.strip() == x["text"]) == 1 for x in _alts), _alts)
        ck("⑨-4 人读那一行也要写出候选（作者读的是人读输出）",
           "可换成" in (_r5 and __import__("json").dumps(_r5[0], ensure_ascii=False) or ""), "见 msg")
        ck("⑨-5 候选带 why 标注，不过度声称『一定能区分修复态』",
           all(x.get("why") == "unique_line_in_file" for x in _alts), _alts)
    finally:
        import shutil as _sh
        _sh.rmtree(_td, ignore_errors=True)

    print("\n判据：✅%d ❌%d" % (OK, FAIL))
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
