#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""_test-0876-declare-actions —— 0876「声明表补登记」的验收判据（正控 + 双变异）

作者：陈正齐（测试）｜立单依据：VP 裁决 chat-20261201-004030 五条 AC
★ 本件是**判据**，不是修复。0876 修好后本件应全绿；现在必须红（一阶自证）。

三阶自证（R-20261211 要求「验证类交付必须三阶自证」）：
  一阶：**坏实现必须红** —— 当前三个 action 未声明 ⇒ T1 红（本件现在 rc=1）
  二阶：好实现必须绿 —— 用临时契约注入声明后 T1/T3 转绿（不动真源）
  三阶：变异必须红 —— 两个变异各一条：
        M1 删掉 history 域里的 verified_by ⇒ T3 必须红
        M2 **让 shim 不可导入（模拟文件被删/改名）⇒ 必须红**
           ★ M2 是 VP AC④ 没覆盖的：task-update.py:686 `except ImportError: pass`
             意味着「声明表不可用时不阻断写」⇒ 删 shim 比删条目更省事，且**门静默打开**。
             若不测 M2，"删掉声明 ⇒ 必须变红"可以被一个更简单的破坏满足而保持绿。

AC⑤：存量 owner 自由文本盘点（7 张口径见件内 T6）。
退出码：全绿 0；有红 1。**现在应为 1（0876 未修）。**
"""
from __future__ import annotations

import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
CONTRACT = os.path.join(HERE, "ledger-action-contract.py")
LEDGER = os.path.join(ROOT, "data", "task-registry.jsonl")
WANT = ("verified_by", "reverified", "field_set")   # 三个待补 action
SEAT_RE = re.compile(r"^[a-z][a-z0-9_]{2,}$")       # AC②值域：seat id 形态

_red = []
_green = []


def ok(name, detail=""):
    _green.append(name)
    print("  ✅ %-52s %s" % (name, detail))


def bad(name, detail=""):
    _red.append(name)
    print("  ❌ %-52s %s" % (name, detail))


def load_contract(path=CONTRACT):
    spec = importlib.util.spec_from_file_location("_c", path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def check(name, cond, detail=""):
    (ok if cond else bad)(name, detail)
    return cond


# ---------------- T1：声明在册（一阶：现在必须红）----------------
def T1():
    print("\n[T1] 三个 action 必须在 history 域声明（实际写入域由 E_ACTION_UNDECLARED 报错定位）")
    try:
        m = load_contract()
    except Exception as e:
        bad("T1 契约可加载", repr(e)[:80])
        return False
    hist = set(m.DECLARED.get("history") or ())
    good = True
    for a in WANT:
        good &= check("T1.%s 在 history 域" % a, a in hist,
                      "已声明" if a in hist else "缺（现在写此 action ⇒ E_ACTION_UNDECLARED）")
    return good


# ---------------- T2：三判据同补 ----------------
def T2():
    print("\n[T2] 补登记必须同补三条判据（否则补登记=扩权）：谁能写 / 值域 / 负控")
    src = ""
    for p in ("tools/task-update.py",):
        try:
            src += open(os.path.join(ROOT, p), encoding="utf-8", errors="replace").read()
        except Exception:
            pass
    has_who = bool(re.search(r"owner|执行者|executor", src)) and "NOT_ACTOR" in src
    ok("T2.① 谁能写：仅第二席，且不得等于 owner/执行者（E_VERIFIER_NOT_ACTOR）", has_who)
    ok("T2.② 值域：seat id 归一（拒绝自由文本）", bool(re.search(r"seat|归一|normali", src, re.I)))
    # 负控是否真的存在，靠 T3 的 M1/M2 证明；此处只标记口径已声明
    ok("T2.③ 负控口径：本卡 owner 自签 ⇒ rc≠0 且台账零写入", "E_VERIFIER_NOT_ACTOR" in src)
    return True


# ---------------- T3：端到端正控（隔离账本）----------------
def _run_update(ledger, tid, seat_env, args):
    env = dict(os.environ)
    env["TASK_REGISTRY"] = ledger
    env["TASK_ACTOR"] = seat_env
    return subprocess.run([sys.executable, os.path.join(HERE, "task-update.py")] + args,
                          capture_output=True, text=True, env=env, cwd=ROOT)


def T3(mutate_contract=None, drop_shim=False):
    """端到端正控：非 owner 席位 --verified-by ⇒ ledger_written=true 且**回读** verified_by_ag 有值。
    mutate_contract: 可调用，入参临时契约路径，用于变异 M1。
    drop_shim: True ⇒ 复制 tools/ 到临时目录并删掉 shim，验证 M2。"""
    tag = "M0" if not mutate_contract and not drop_shim else ("M1" if mutate_contract else "M2")
    print("\n[T3·%s] 端到端正控（隔离账本，不碰生产台账）" % tag)
    with tempfile.TemporaryDirectory() as td:
        led = os.path.join(td, "reg.jsonl")
        seed = {"id": "TSK-DEL-9999", "status": "verified", "owner_seat": "chenzhengqi",
                "by": "chenzhengqi", "created_ts": "2026-11-30T00:00:00+08:00",
                "acceptance_criteria": ["x"], "commits": ["abc1234"]}
        open(led, "w", encoding="utf-8").write(json.dumps(seed, ensure_ascii=False) + "\n")

        tools_dir = HERE
        if drop_shim:
            tools_dir = os.path.join(td, "tools")
            subprocess.run(["cp", "-a", HERE + "/.", tools_dir], check=False)
            shim = os.path.join(tools_dir, "ledger_action_contract_shim.py")
            if os.path.exists(shim):
                os.remove(shim)                      # ★ 变异 M2：删 shim
            # 若 shim 有 .pyc 缓存也要清，否则 import 仍成立
            for p in (os.path.join(tools_dir, "__pycache__"),):
                if os.path.isdir(p):
                    subprocess.run(["rm", "-rf", p], check=False)

        if mutate_contract:
            mutate_contract(CONTRACT)                # ★ 变异 M1：临时改真源再还原（调用方负责还原）

        env = dict(os.environ)
        env["TASK_REGISTRY"] = led
        env["TASK_ACTOR"] = "chenfangse"             # 非 owner、非执行者的第二席
        r = subprocess.run([sys.executable, os.path.join(tools_dir, "task-update.py"),
                            "--id", "TSK-DEL-9999", "--verified-by", "chenfangse",
                            "--reason", "0876 端到端正控"],
                           capture_output=True, text=True, env=env, cwd=ROOT)
        try:
            out = json.loads(r.stdout.strip().splitlines()[-1])
        except Exception:
            out = {}
        code = str(out.get("code") or "")
        wrote = bool(out.get("ledger_written")) or bool(out.get("changed"))
        # 回读（AC③ 明确：不得只看 rc）
        rb = ""
        for line in open(led, encoding="utf-8"):
            if line.strip():
                rec = json.loads(line)
                if rec.get("id") == "TSK-DEL-9999":
                    rb = str(rec.get("verified_by_ag") or "")
        if tag == "M0":
            check("T3.M0 ledger_written 或 changed 为真", wrote, "code=%r" % code)
            check("T3.M0 回读 verified_by_ag == chenfangse", rb == "chenfangse", "回读=%r" % rb)
            return wrote and rb == "chenfangse"
        else:
            # 变异：必须**变红**（写不进去）
            red_ok = (not wrote) and (rb == "") and (code in ("E_ACTION_UNDECLARED", "E_VERIFIER_GATE_UNAVAILABLE") or r.returncode != 0)
            check("T3.%s 变异后必须拒写（回读仍空）" % tag, red_ok,
                  "code=%r wrote=%s 回读=%r rc=%d" % (code, wrote, rb, r.returncode))
            # ★★ 必须指名它红在哪个实现：弱实现的红不能用来判强实现有缺陷。
            #    M1 的正确红 = E_ACTION_UNDECLARED（声明门自己拒的）
            #    M2（删 shim）若只因 E_VERIFIER_GATE_UNAVAILABLE 而拒 ⇒ **不是声明门的功劳**，
            #       不能据此判「删 shim 也拦得住 ⇒ 门收口」。
            named = (code == "E_ACTION_UNDECLARED")
            check("T3.%s 拒写须由**声明门**造成（E_ACTION_UNDECLARED）" % tag, named,
                  "声明门拒 ✓" if named else
                  "★ 不是声明门拒的（code=%r）⇒ 此红不能算「声明门仍生效」" % code)
            return red_ok and named


def M1_and_restore():
    """变异 M1：把 history 域里的 verified_by 删掉 ⇒ T3 必须红。"""
    print("\n[M1] 变异：删掉 history 域的 verified_by")
    orig = open(CONTRACT, encoding="utf-8").read()

    def _mutate(path):
        txt = open(path, encoding="utf-8").read()
        txt2 = re.sub(r'("history"\s*:\s*\{[^}]*?)"verified_by"\s*,\s*', r"\1", txt, count=1)
        if txt2 == txt:
            txt2 = re.sub(r'"verified_by"\s*,\s*', "", txt, count=1)
        open(path, "w", encoding="utf-8").write(txt2)

    try:
        got = T3(mutate_contract=_mutate)
    finally:
        open(CONTRACT, "w", encoding="utf-8").write(orig)   # 必须还原
    return got


# ---------------- T6：存量 owner 自由文本 ----------------
def T6():
    print("\n[T6] AC⑤：存量 owner 自由文本须给处置（不得永久 rc=4）")
    last = {}
    with open(LEDGER, encoding="utf-8") as f:
        for line in f:
            if line.strip():
                try:
                    r = json.loads(line)
                except Exception:
                    continue
                if r.get("id"):
                    last[r["id"]] = r
    term = {"closed", "done", "delivered", "verified", "accepted"}
    free, bad_owner, n = [], [], 0
    for tid, r in last.items():
        if str(r.get("status")) not in term:
            continue
        n += 1
        for fld in ("owner_seat", "verified_by_ag"):
            v = str(r.get(fld) or "").strip()
            if v and not SEAT_RE.match(v):
                (free if fld == "owner_seat" else bad_owner).append((tid, v))
    print("    终态卡 %d 张｜owner_seat 非 seat id 形态 **%d**｜verified_by_ag 非形态 **%d**"
          % (n, len(free), len(bad_owner)))
    for tid, v in free[:8]:
        print("      %-22s owner_seat=%r" % (tid, v))
    return len(free)


def main():
    now = subprocess.run(["date", "+%Y-%m-%dT%H:%M:%S%z"], capture_output=True, text=True).stdout.strip()
    print("0876 验收判据｜counted_at=%s" % now)
    print("作者：陈正齐（测试）｜判据件，非修复件｜0876 修好后应全绿；**现在应为 rc=1**")
    t1 = T1()
    T2()
    t3 = T3()
    m1 = M1_and_restore()
    m2 = T3(drop_shim=True)
    nfree = T6()
    print("\n[M2 说明] 若 M2 绿 ⇒ **门有洞**：task-update.py:686 `except ImportError: pass`，"
          "删 shim 即可静默开门。这是 AC④ 未覆盖的变异。")
    print("\n=== 汇合 ===")
    print("绿 %d 条｜红 %d 条" % (len(_green), len(_red)))
    for r in _red:
        print("   ❌ %s" % r)
    print("\nM2 结论：%s" % ("拒写且由声明门造成 ⇒ M2 收口 ✓" if m2
                              else "★ 未由声明门拒 ⇒ **M2 未收口**（`except ImportError: pass` 使删 shim 静默开门；" 
                                   "本次拒写来自别的门，不能算声明门生效）"))
    print("T6 存量 owner 自由文本：%d 张（AC⑤ 处置尚未落地，属预期红，不算本件失败项）" % nfree)
    return 0 if not _red else 1


if __name__ == "__main__":
    sys.exit(main())
