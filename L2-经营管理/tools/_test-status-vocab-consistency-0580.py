#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判据：状态词表的**两处真源**必须一致（写入侧 VALID_STATUSES ⊆ 读侧 classes.json）。

来由（陈方瑟 2026-11-28 15:05 实测，我独立复现）：
  真台账 DEC 里有 `withdrawn` 25 张 + `superseded` 1 张，而 config/task-status-classes.json 两个词都没有
  ⇒ field-source-gate 读侧抛 UnknownState ⇒ `_test-field-source-20261126.py` 51/53 红。
  ★ 根因不是"词表少两个词"，是**状态词表有两处真源**：写入侧放行的，读侧不认识。

三阶：
  一阶 坏世界必红：沙箱词表**故意缺词** ⇒ 工具必须报不一致、rc=1（不是恒绿）
  二阶 修好必绿：沙箱词表补齐 ⇒ ok=True、rc=0（且 A/B 都空）
  三阶 尺子能红（mutation）：从已补齐的词表里**删掉一个词** ⇒ 必须重新变红
  ④ 真台账现状：A 里必须出现 DEC/withdrawn，B 里必须出现 DEC/superseded（今天这两个是实体）
"""
import json
import os
import subprocess
import sys
import tempfile

BASE = "/home/cx/dptest"
sys.path.insert(0, os.path.join(BASE, "tools"))
from _judge_guard import guard_begin, guard_end      # ★ 陈方瑟 19:07 §三：跑前跑后取 sha，不同则作废
TOOL = os.path.join(BASE, "tools", "status-vocab-consistency.py")
REAL_CLASSES = os.path.join(BASE, "config", "task-status-classes.json")
PY = sys.executable
OK = FAIL = 0


def ck(name, cond, detail=""):
    global OK, FAIL
    if cond:
        OK += 1
        print("  ✅ %s" % name)
    else:
        FAIL += 1
        print("  ❌ %s %s" % (name, str(detail)[:300]))


def run(classes, registry=None, js=True):
    cmd = [PY, TOOL, "--classes", classes]
    if registry:
        cmd += ["--registry", registry]
    if js:
        cmd += ["--json"]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
    try:
        return json.loads(r.stdout), r.returncode
    except Exception:
        return {}, r.returncode


def write_classes(path, statuses):
    """statuses: 一个全集列表 ⇒ 放进单一 class 里（本判据只关心词表对不对，不关心怎么分类）"""
    json.dump({"version": "test", "classes": {"active": {"desc": "t", "statuses": list(statuses)}}},
              open(path, "w", encoding="utf-8"), ensure_ascii=False)


_GUARD = guard_begin([TOOL, os.path.join(BASE, "tools", "task-update.py"),
                      os.path.join(BASE, "config", "task-status-classes.json")])


def main():
    global OK, FAIL
    tmp = tempfile.mkdtemp(prefix="statusvocab-")
    try:
        print("[① 坏世界必红：沙箱词表故意缺词 ⇒ 必须报不一致]")
        real = json.load(open(REAL_CLASSES, encoding="utf-8"))
        full = sorted({s for b in (real.get("classes") or {}).values() for s in (b.get("statuses") or [])})
        short = [s for s in full if s not in ("withdrawn", "superseded")]
        p_short = os.path.join(tmp, "classes-short.json")
        write_classes(p_short, short)
        d1, rc1 = run(p_short)
        ck("①-1 缺词 ⇒ ok=False 且 rc=1（工具会响）", d1.get("ok") is False and rc1 == 1, (d1.get("ok"), rc1))
        ck("①-2 缺的正是 DEC/withdrawn（A 档逐条点名，不是只给个数）",
           any(x.get("category") == "DEC" and x.get("status") == "withdrawn"
               for x in (d1.get("A_write_allows_not_in_vocab") or [])),
           d1.get("A_write_allows_not_in_vocab"))

        print("\n[② 修好必绿：词表补齐 ⇒ ok=True / rc=0 / A、B 都空]")
        p_full = os.path.join(tmp, "classes-full.json")
        write_classes(p_full, full + ["withdrawn", "superseded", "pending_dispatch", "ready"])
        d2, rc2 = run(p_full)
        ck("②-1 补齐后 ok=True 且 rc=0", d2.get("ok") is True and rc2 == 0, (d2.get("ok"), rc2))
        ck("②-2 A 档清空（写入侧允许的都在词表里）", not d2.get("A_write_allows_not_in_vocab"),
           d2.get("A_write_allows_not_in_vocab"))
        ck("②-3 B 档清空（台账里已存在的也都在词表里）", not d2.get("B_ledger_has_neither"),
           d2.get("B_ledger_has_neither"))

        print("\n[③ mutation：从已补齐的词表里删一个词 ⇒ 必须重新变红]")
        mutated = [s for s in (full + ["withdrawn", "superseded", "pending_dispatch", "ready"])
                   if s != "superseded"]
        p_mut = os.path.join(tmp, "classes-mut.json")
        write_classes(p_mut, mutated)
        d3, rc3 = run(p_mut)
        ck("③-1 删掉 superseded ⇒ 又变红（证明 ② 的绿不是恒绿）", d3.get("ok") is False and rc3 == 1,
           (d3.get("ok"), rc3))
        ck("③-2 且这次是 B 档（台账已有、两边都没有），与 A 档不混",
           any(x.get("status") == "superseded" for x in (d3.get("B_ledger_has_neither") or [])),
           d3.get("B_ledger_has_neither"))

        print("\n[④ 真台账现状：这两个实体必须在册]")
        d4, rc4 = run(REAL_CLASSES)
        ck("④-1 真配置下不一致（今天的事实，rc=1）", d4.get("ok") is False and rc4 == 1, rc4)
        ck("④-2 A 档含 DEC/withdrawn（写入侧放行、词表没有）",
           any(x.get("category") == "DEC" and x.get("status") == "withdrawn"
               for x in (d4.get("A_write_allows_not_in_vocab") or [])),
           d4.get("A_write_allows_not_in_vocab"))
        ck("④-3 B 档含 DEC/superseded（GOV-16 顶替通道留下，两边都没有）",
           any(x.get("status") == "superseded" for x in (d4.get("B_ledger_has_neither") or [])),
           d4.get("B_ledger_has_neither"))
        ck("④-4 三档分开报（A/B/C 各自是列表，不许并成一个数）",
           all(isinstance(d4.get(k), list) for k in
               ("A_write_allows_not_in_vocab", "B_ledger_has_neither", "C_vocab_only")), "")

        print("\n[⑤ 已发生 vs 潜在必须分开（陈方瑟 2026-11-28 15:56）]")
        # 她原话：「"已经在炸" 与 "下一次就会炸" 不是一个数」
        #   我原来用 A=4 把 25 张在台账的 DEC/withdrawn 与 3 个"台账 0 张"的捆在一起。
        _env5 = {k: v for k, v in os.environ.items() if k != "TASK_REGISTRY"}
        _r5 = subprocess.run([sys.executable, os.path.join(BASE, "tools", "status-vocab-consistency.py"),
                              "--json"], capture_output=True, text=True, timeout=180, env=_env5)
        try:
            _j5 = json.loads(_r5.stdout)
        except Exception:
            _j5 = {}
        ck("⑤-1 found/potential 两档都在（不许只报一个 A 总数）",
           "found_count" in _j5 and "potential_count" in _j5, list(_j5)[:8])
        ck("⑤-2 分项加得齐：A+B == found + potential",
           _j5.get("partition_ok") is True
           and (_j5.get("found_count") or 0) + (_j5.get("potential_count") or 0)
           == len(_j5.get("A_write_allows_not_in_vocab") or []) + len(_j5.get("B_ledger_has_neither") or []),
           (_j5.get("found_count"), _j5.get("potential_count")))
        # 语义：台账 0 张的必须落在 potential，不许落 found
        _pot = [x for x in (_j5.get("A_write_allows_not_in_vocab") or []) if x.get("in_ledger") == 0]
        ck("⑤-3 台账 0 张的一律落『潜在』（潜在数 == A 里 in_ledger==0 的项数）",
           _j5.get("potential_count") == len(_pot), (_j5.get("potential_count"), len(_pot)))
        ck("⑤-4 『已发生』必须能点名到卡（found_cards > 0 且 >= found_count）",
           (_j5.get("found_cards") or 0) >= (_j5.get("found_count") or 0) > 0,
           (_j5.get("found_cards"), _j5.get("found_count")))
        # mutation：把"分离"改成"全归 found" ⇒ ⑤-3 必须红（恒真断言不许过关）
        _src5 = open(os.path.join(BASE, "tools", "status-vocab-consistency.py"), encoding="utf-8").read()
        _mut5 = _src5.replace('potential = [x for x in A if x["in_ledger"] == 0]',
                              'potential = []  # 变异：不分档', 1)
        ck("⑤-5 mutation 确实改到分档处", _mut5 != _src5, "")
        _mp5 = os.path.join(BASE, "tools", "_mut-statusvocab.py")
        open(_mp5, "w", encoding="utf-8").write(_mut5)
        try:
            _rm5 = subprocess.run([sys.executable, _mp5, "--json"], capture_output=True,
                                  text=True, timeout=180, env=_env5)
            try:
                _jm5 = json.loads(_rm5.stdout)
            except Exception:
                _jm5 = {}
            ck("⑤-6 变异后『潜在』归零（这档是被算出来的，不是常量）",
               _jm5.get("potential_count") == 0, _jm5.get("potential_count"))
        finally:
            try:
                os.unlink(_mp5)
            except OSError:
                pass

        print("\n[⑥ 陈方瑟 19:07 §五 要求的两条反例：『我声明了 fail-closed』≠『它真的 fail-closed』]")
        import importlib.util

        def _load_mod(path, name):
            spec = importlib.util.spec_from_file_location(name, path)
            mm = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mm)
            return mm

        svc = _load_mod(TOOL, "svc_for_0580_judge")
        # ⑥-1 写入侧属性被删 ⇒ reconcile 必须 AttributeError（不许静默空集 ⇒ A 变全量 ⇒ 假绿）
        tu_src = open(os.path.join(BASE, "tools", "task-update.py"), encoding="utf-8").read()
        lin = [i for i, l in enumerate(tu_src.splitlines(), 1) if l.startswith("VALID_STATUSES")]
        mut_src = tu_src
        if lin:
            start = lin[0]
            body = tu_src.splitlines()
            end = start                      # 0-based 下标：指向"要删的下一行"
            # 多行字面量：一直删到收尾的 `}`（列 0）为止；单行值则只删这一行
            while end < len(body):
                cur = body[end]
                stripped = cur.strip()
                end += 1
                if stripped == "}":          # 多行 dict 的收尾
                    break
                if cur[:1] not in (" ", "\t") and stripped:
                    break                    # 下一句列 0 的代码 ⇒ 上一行就是结尾
            mut_src = "\n".join(body[:start - 1] + body[end:])
        ck("⑥-0 夹具自检：确实删掉了写入侧 VALID_STATUSES", "VALID_STATUSES = " not in mut_src, lin)
        mp = os.path.join(BASE, "tools", "_mut-task-update-nostatus.py")
        open(mp, "w", encoding="utf-8").write(mut_src)
        try:
            mut_mod = _load_mod(mp, "tu_mutant_0580")
            _orig = svc._load
            svc._load = lambda path, name: mut_mod
            try:
                svc.reconcile()
                raised = None
            except AttributeError as e:
                raised = "AttributeError: %s" % e
            except Exception as e:                                  # noqa: BLE001
                raised = "%s: %s" % (type(e).__name__, e)
            finally:
                svc._load = _orig
            ck("⑥-1 删掉 VALID_STATUSES ⇒ reconcile 必须崩（AttributeError，不许静默空集）",
               str(raised).startswith("AttributeError"), raised)
        finally:
            try:
                os.unlink(mp)
            except OSError:
                pass
        # ⑥-2 读侧结构改名（classes → kinds）⇒ 词表读成空 ⇒ A 变全量 ⇒ 必须红
        cfg = json.load(open(REAL_CLASSES, encoding="utf-8"))
        cfg2 = {"kinds": cfg.get("classes") or {}}
        p2 = os.path.join(tmp, "classes-renamed.json")
        open(p2, "w", encoding="utf-8").write(json.dumps(cfg2, ensure_ascii=False))
        r_ren = svc.reconcile(classes_path=p2)
        ck("⑥-2 读侧结构改名 ⇒ 词表读成空、A 变全量（%d 项）⇒ 判据会红，不是静默绿"
           % len(r_ren.get("A_write_allows_not_in_vocab") or []),
           r_ren.get("classes_vocab_size") == 0 and len(r_ren.get("A_write_allows_not_in_vocab") or []) > 0,
           (r_ren.get("classes_vocab_size"), len(r_ren.get("A_write_allows_not_in_vocab") or [])))

        print("\n[⑦ 陈方瑟 §四：『不可信』必须是一个字段（vocab_complete / vocab_gap）]")
        r_real = run(REAL_CLASSES, js=True)[1] if isinstance(run(REAL_CLASSES, js=True), tuple) else {}
        import importlib.util as _ilu
        _spec = _ilu.spec_from_file_location("svc_for_0580_⑦", TOOL)
        _svc = _ilu.module_from_spec(_spec); _spec.loader.exec_module(_svc)
        r7 = _svc.reconcile()
        ck("⑦-1 真仓：vocab_complete 必须是 False 且 vocab_gap 非空（词表今天没闭合）",
           r7.get("vocab_complete") is False and bool(r7.get("vocab_gap")),
           (r7.get("vocab_complete"), r7.get("vocab_gap")))
        ck("⑦-2 vocab_gap 的每一项都能点成 category/status（不是一句散文）",
           all("/" in str(x) for x in (r7.get("vocab_gap") or [])), r7.get("vocab_gap"))
        txt = subprocess.run([PY, TOOL], capture_output=True, text=True, timeout=120).stdout
        ck("⑦-3 文本模式也必须打 vocab_complete（只出 JSON 的话，读报表的人看不见）",
           "vocab_complete=" in txt, txt[-200:])
        # 补齐的沙箱词表 ⇒ complete=True（字段是算出来的，不是常量 False）
        cfg = json.load(open(REAL_CLASSES, encoding="utf-8"))
        classes = cfg.get("classes") or {}
        for x in (r7.get("vocab_gap") or []):
            cat, st = str(x).split("/", 1)
            classes.setdefault(cat, {"statuses": []}).setdefault("statuses", []).append(st)
        p_ok = os.path.join(tmp, "classes-complete.json")
        open(p_ok, "w", encoding="utf-8").write(json.dumps({"classes": classes}, ensure_ascii=False))
        r8 = _svc.reconcile(classes_path=p_ok)
        ck("⑦-4 补齐后 vocab_complete=True（否则它是个恒假字段）",
           r8.get("vocab_complete") is True and not r8.get("vocab_gap"),
           (r8.get("vocab_complete"), r8.get("vocab_gap")))

        from _judge_guard import summary_line        # ★ 陈方瑟 19:00 §二 §四
        summary_line("TSK-DEL-0580", OK, FAIL, guard=_GUARD)
        if not guard_end(_GUARD):
            return 2                      # 作废，不是红：跑的过程中被测件被改了
        return 0 if FAIL == 0 else 1
    finally:
        import shutil
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
