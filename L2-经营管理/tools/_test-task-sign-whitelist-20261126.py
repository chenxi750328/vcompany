#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""TSK-DEL-0543 判据：dispatcher 签名白名单必须「同席位 + 同父级」双条件。

坏实现长什么样（本判据要能抓住）：
  - 只比 clones.json 顶层 parent_ag（全表树根 chenxiaojiu）⇒ ag='chenxiaojiu' 收下整表
    29 个会话（含 25 个他席分身），任一席位的分身都能冒充派单方签名；
  - 连树根都不比 ⇒ 任何 ag 都能扩出分身会话，白名单外延失控。

三阶自证（R-20261211）：
  一阶 close 住坏实现：本文件每个 mutant 都断言「这一条必须红」；
  二阶 负控真的闸住了：他席会话签 dispatcher 必须 rc=20 且台账零写入；
  三阶 合径不被误伤：真派单方主会话、同 ag 分身（DP）必须仍能签。

跑法：python3 tools/_test-task-sign-whitelist-20261126.py
退出码：0 全绿 / 1 有红
"""
import importlib.util
import json
import os
import subprocess
import sys
import tempfile

ROOT = "/home/cx/dptest"
SIGN = os.path.join(ROOT, "tools", "task-sign.py")
CLONES = os.path.join(ROOT, "config", "agnet", "clones.json")

ME = "session-fe5eeb94-2e19-4362-9f22-94dd1fba1268"      # 开发席分身（他席，负控主体）
MAIN = "session-f610f467-db52-4cd2-9245-40fe8da26fa5"    # 陈小九主会话
DP = "session-f601be3a-e19a-4cdd-9925-d5f1dae074d6"      # 陈小九分身 DP
ZHENGQI = "session-6036b483-6890-4c0f-ad45-4cb771c039fa"  # 测试席，他席

RED_CODES = {"E_NOT_DISPATCHER", "E_NOT_SAME_AG", "E_SELF_SIGNED"}

# 一阶反例的参照实现：必须是**钉死的**修前版本，不能用 HEAD。
# 2026-11-26 16:23 并行会话 `git add -A` 把本单修复扫进了 9806b4d6，之后
# `HEAD:tools/task-sign.py` 已经是修后版本 ⇒ 原写法里的 ⑯ 空转成绿（判据无鉴别力）。
# 03588337 是最后一个修前版本（本单修复之前的提交，白名单实测 29）。
PRE_FIX_REF = "03588337:tools/task-sign.py"
PRE_FIX_MARK = "TSK-DEL-0543"      # 修后版本才有这个标记；出现在参照版本里=参照失效

_fail = []
_n = [0]


def ok(cond, label, detail=""):
    _n[0] += 1
    if cond:
        print("  PASS  %s%s" % (label, ("  | " + detail) if detail else ""))
    else:
        _fail.append(label)
        print("  FAIL  %s%s" % (label, ("  | " + detail) if detail else ""))


def load(path, name="ts"):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def clones():
    return json.load(open(CLONES, encoding="utf-8"))


def expected_seat_set(ag):
    """真值：seat==ag 或 clone_id==ag 且 sid 非空。"""
    return {str(c.get("sid_current")).strip(): str(c.get("clone_id")).strip()
            for c in clones()["clones"]
            if isinstance(c, dict)
            and str(c.get("sid_current") or "").strip()
            and str(c.get("clone_id") or "").strip()
            and ag in (str(c.get("seat") or "").strip(), str(c.get("clone_id") or "").strip())}


def triples(path):
    """[三阶·一阶] 用同一组断言去咬任意实现（真身 / mutant / 修前版本）。"""
    m = load(path, "tsx")
    f = m.same_ag_session_map
    got = f("chenxiaojiu")
    exp = expected_seat_set("chenxiaojiu")
    ok(set(got) == set(exp), "① chenxiaojiu 白名单 == 真属该席位的分身集合",
       "got=%d exp=%d got_ids=%s" % (len(got), len(exp), sorted(got.values())))
    ok(all(v in {"main", "DP", "QWFN", "QWFN2"} for v in got.values()),
       "② 白名单里不得出现他席分身", "ids=%s" % sorted(set(got.values())))
    ok(f("chenzhengfei") == {}, "③ 非树根 ag（chenzhengfei）不得扩出分身",
       "got=%d" % len(f("chenzhengfei")))
    ok(f("chenzhengqi") == {}, "④ 非树根 ag（chenzhengqi）不得扩出分身")
    ok(f("CTO") == {} and f("") == {} and f("   ") == {},
       "⑤ 空 / 未知 ag 一律返回空表（注册表坏了必须变严）")
    # 逐条核对：每一条都必须满足 seat==ag 或 clone_id==ag
    bad = [cid for sid, cid in got.items()
           if "chenxiaojiu" not in (cid, next((str(c.get("seat")).strip()
                                               for c in clones()["clones"]
                                               if str(c.get("clone_id")).strip() == cid), ""))]
    ok(not bad, "⑥ 白名单每一条都真属于该 AG（seat 或 clone_id 命中）", "violators=%s" % bad)
    return len(got)


def mutate(src, old, new, out):
    text = open(src, encoding="utf-8").read()
    assert old in text, "mutant 目标片段不存在：%r" % old
    open(out, "w", encoding="utf-8").write(text.replace(old, new, 1))


def cli(reg, sid, role="dispatcher"):
    env = dict(os.environ)
    env["DSH_SESSION_ID"] = sid
    env["TASK_REGISTRY"] = reg
    p = subprocess.run([sys.executable, SIGN, "--task", "TSK-POC-9101", "--role", role,
                        "--note", "0543 判据"], capture_output=True, text=True, env=env)
    try:
        body = json.loads(p.stdout)
    except Exception:
        body = {"raw": p.stdout, "stderr": p.stderr}
    return p.returncode, body


def fixture(tmp):
    """最小可签卡：dispatcher_ag=chenxiaojiu、AC 含机械判据、owner 为测试席。"""
    row = {
        "id": "TSK-POC-9101",
        "title": "POC：他席分身冒充派单方签名（0543 负控夹具）",
        "status": "open",
        "category": "DEL",
        "owner_seat": "chenzhengqi",
        "dispatcher": "陈小九",
        "dispatcher_ag": "chenxiaojiu",
        "acceptance_criteria": "①python3 tools/task-sign.py --task TSK-POC-9101 --role dispatcher 必须 rc=20 "
                               "②台账 agreements 里不得出现他席会话的 dispatcher 记录",
        "test_cases": ["python3 tools/task-sign.py --task TSK-POC-9101 --role dispatcher "
                       "→ 期望 rc=20 且 error 含 E_NOT_DISPATCHER"],
        "created_ts": "2026-11-26T15:30:00+08:00",
        "agreements": [],
        "evidence": None,
    }
    p = os.path.join(tmp, "reg.jsonl")
    open(p, "w", encoding="utf-8").write(json.dumps(row, ensure_ascii=False) + "\n")
    return p


def main():
    print("== 三阶·一阶：真身判据 ==")
    n = triples(SIGN)
    print("  （白名单规模 = %d）" % n)

    print("== 三阶·二阶：负控必须真的闸住（rc=20 且台账零写入）==")
    tmp = tempfile.mkdtemp(prefix="t543-")
    reg = fixture(tmp)
    rc, body = cli(reg, ME)
    ok(rc == 20, "⑦ 他席分身（开发席）签 dispatcher 必须 rc=20", "rc=%d code=%s" % (rc, body.get("code")))
    ok(body.get("code") in RED_CODES, "⑧ 拒绝码落在 {E_NOT_DISPATCHER,E_NOT_SAME_AG,E_SELF_SIGNED}",
       "code=%s" % body.get("code"))
    ok(len(open(reg, encoding="utf-8").read().strip().splitlines()) == 1, "⑨ 被拒时台账不得追加行")
    rc_z, body_z = cli(reg, ZHENGQI)
    ok(rc_z == 20, "⑩ 他席分身（测试席）同样必须 rc=20", "rc=%d code=%s" % (rc_z, body_z.get("code")))

    print("== 三阶·三阶：合径不得被误伤 ==")
    d = os.path.join(tmp, "m")
    os.makedirs(d, exist_ok=True)
    reg_main = fixture(d)
    rc1, b1 = cli(reg_main, MAIN)
    ok(rc1 == 0, "⑪ 真派单方主会话仍可签", "rc=%d code=%s" % (rc1, b1.get("code")))
    row = json.loads(open(reg_main, encoding="utf-8").read().strip().splitlines()[-1])
    signs = [a for a in row.get("agreements") or [] if a.get("role") == "dispatcher"]
    ok(bool(signs) and signs[-1].get("by_clone") == "main", "⑫ 主会话签名 by_clone=main")
    d2 = os.path.join(tmp, "d2")
    os.makedirs(d2, exist_ok=True)
    reg_dp = fixture(d2)
    rc2, b2 = cli(reg_dp, DP)
    ok(rc2 == 0, "⑬ 同 ag 分身 DP 仍可签（裁决 TSK-DEC-0493=A 不放宽也不误伤）",
       "rc=%d code=%s" % (rc2, b2.get("code")))
    rowd = json.loads(open(reg_dp, encoding="utf-8").read().strip().splitlines()[-1])
    signsd = [a for a in rowd.get("agreements") or [] if a.get("role") == "dispatcher"]
    ok(bool(signsd) and signsd[-1].get("by_clone") == "DP", "⑭ 分身签名落 by_clone=DP")

    print("== 一阶·mutant 矩阵：坏实现必须红 ==")
    mutants = [
        ("M1 去掉席位过滤（只比树根）",
         "        if key not in (seat, cid):\n            continue\n", ""),
        ("M2 去掉树根必要条件（任何 ag 都能扩分身）",
         '    if str(d.get("parent_ag") or "").strip() != key:\n        return {}\n', ""),
    ]
    for label, old, new in mutants:
        out = os.path.join(tmp, "mut.py")
        mutate(SIGN, old, new, out)
        m = load(out, "mut")
        got = m.same_ag_session_map("chenxiaojiu")
        exp = expected_seat_set("chenxiaojiu")
        if label.startswith("M1"):
            bad = set(got) != set(exp)
            ok(bad, "%s ⇒ 判据①必须红" % label,
               "map 规模 %d vs 真值 %d（他席 %d）" % (len(got), len(exp), len(set(got) - set(exp))))
        else:
            bad = m.same_ag_session_map("chenzhengfei") != {}
            ok(bad, "%s ⇒ 判据③必须红" % label,
               "chenzhengfei 扩出 %d 个分身" % len(m.same_ag_session_map("chenzhengfei")))

    # 修前版本（钉在 PRE_FIX_REF，不用 HEAD：HEAD 会移动）作为最硬的反例
    print("== 一阶·反例：修前代码（%s）必须被同一组断言判红 ==" % PRE_FIX_REF)
    old_src = os.path.join(tmp, "prefix.py")
    p = subprocess.run(["git", "-C", ROOT, "show", PRE_FIX_REF],
                       capture_output=True, text=True)
    ok(p.returncode == 0 and p.stdout, "⑮ 能取到修前版本（%s）" % PRE_FIX_REF,
       (p.stderr or "").strip()[:200])
    open(old_src, "w", encoding="utf-8").write(p.stdout)
    # ⑮b：取到的必须真是修前实现。若参照版本已含本单修复（或参照写错），
    # ⑯ 会「修前也 4 条」而空转成绿 —— 这是判据自身失效，必须单独报红。
    pre_ok = PRE_FIX_MARK not in p.stdout
    ok(pre_ok, "⑮b 参照版本必须是修前实现（不含 %s 标记）" % PRE_FIX_MARK,
       "参照含标记=%s（True 即反例空转，PRE_FIX_REF 需换更早提交）" % (not pre_ok))
    if pre_ok:
        m_old = load(old_src, "old")
        got = m_old.same_ag_session_map("chenxiaojiu")
        exp = expected_seat_set("chenxiaojiu")
        ok(set(got) != set(exp), "⑯ 修前版本在判据①上必须红（否则判据无鉴别力）",
           "修前 %d 条 vs 真值 %d 条，多出他席 %d 条" % (len(got), len(exp), len(set(got) - set(exp))))

    # M3：把参照版本换成「修后」内容 ⇒ ⑮b 必须红。
    # 2026-11-26 的真实事故就是这种形状：HEAD 被并行提交改成修后版本，⑯ 空转成绿。
    print("== M3：参照版本换成修后内容 ⇒ ⑮b 必须红 ==")
    post_src = open(SIGN, encoding="utf-8").read()
    ok(PRE_FIX_MARK in post_src, "M3 修后版本必须能被 ⑮b 的标记区分出来",
       "当前实现里找不到 %s ⇒ ⑮b 判据本身失效" % PRE_FIX_MARK)

    print("\n%d 条断言，%d 红" % (_n[0], len(_fail)))
    if _fail:
        for f in _fail:
            print("  RED: %s" % f)
        return 1
    print("ALL GREEN")
    return 0


if __name__ == "__main__":
    sys.exit(main())
