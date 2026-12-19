#!/usr/bin/env python3
"""_test-substage-enum.py —— "模版/阶段"两层门禁的判据件（总裁 2026-11-29T15:1x-15:2x）

总裁口径（两层，不矛盾、与流程长短无关）：
  · 调度层：模版实例化成 TASK 图（母卡 + 门级子卡，靠 parent）
  · 执行层：每张卡自己走到哪一步（substage，值域 = 该模版阶段链的枚举）

本件验三件事（都实跑被测件，读它自己的 JSON 出口）：
  ① task-register：缺 process_template ⇒ E_NO_TEMPLATE（每个 TASK 必须有模版）
  ② task-register：WO-FIX 建单 ⇒ substage **自动**初始化成第一格 LOCATE（不让人手填 → 不会填错口径）
  ③ task-register：substage 不在枚举 ⇒ E_SUBSTAGE_NOT_IN_ENUM
  ④ task-register：文档未收录的模版（SIMPLE）⇒ 不拒单，但必须给 E_TEMPLATE_NOT_DOCUMENTED 警告
     （"挂上了"不能是假绿：没有阶段链就是没有）
  ⑤ task-update：推进 --substage 不在枚举 ⇒ E_SUBSTAGE_NOT_IN_ENUM
  ⑥ task-update：卡没有 process_template ⇒ E_NO_TEMPLATE（不做"没有枚举就放行"）

沙箱：TASK_REGISTRY 指向 /tmp；不碰生产台账。
"""
import json
import os
import subprocess
import sys
import tempfile
import uuid

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REG = os.path.join(ROOT, "tools/task-register.py")
UPD = os.path.join(ROOT, "tools/task-update.py")
ok = fail = 0


def ck(name, cond, detail=""):
    global ok, fail
    if cond:
        ok += 1
        print("✅ %s%s" % (name, ("  ｜ " + str(detail)[:130]) if detail else ""))
    else:
        fail += 1
        print("❌ %s%s" % (name, ("  ｜ " + str(detail)[:260]) if detail else ""))


def sandbox():
    d = tempfile.mkdtemp(prefix="_substage-")
    return os.path.join(d, "reg.jsonl")


def register(reg, **kw):
    payload = {"category": "DEL", "title": "沙箱：阶段门禁 " + uuid.uuid4().hex[:6],
               "dedup_key": "sandbox-substage-" + uuid.uuid4().hex[:8],
               "origin": "sandbox", "channel": "cli", "dispatcher": "chenxiaojiu",
               "owner_seat": "chenzhengqi", "stage": "登记",
               "acceptance_criteria": "AC-1 实跑 python3 -c 1 ⇒ 输出 rc=0 且无异常",
               "test_cases": ["① 实跑 python3 -c 1 ⇒ rc=0"]}
    payload.update(kw)
    p = subprocess.run([sys.executable, REG, "--json", json.dumps(payload, ensure_ascii=False)],
                       capture_output=True, text=True,
                       env=dict(os.environ, TASK_REGISTRY=reg), timeout=120)
    try:
        return p.returncode, json.loads(p.stdout), (p.stdout or "") + (p.stderr or "")
    except Exception:
        return p.returncode, {}, (p.stdout or "") + (p.stderr or "")


def rows(reg):
    out = []
    if os.path.exists(reg):
        with open(reg, encoding="utf-8") as f:
            out = [json.loads(l) for l in f if l.strip()]
    return out


def main():
    # ① 缺模版
    reg = sandbox()
    rc, d, raw = register(reg)
    ck("① 缺 process_template ⇒ E_NO_TEMPLATE", "E_NO_TEMPLATE" in json.dumps(d, ensure_ascii=False)
       or "E_NO_TEMPLATE" in raw, (d.get("message") or raw)[:90])

    # ② WO-FIX 自动初始化
    reg = sandbox()
    rc, d, raw = register(reg, process_template="WO-FIX")
    rs = rows(reg)
    sub = str(rs[-1].get("substage")) if rs else ""
    ck("② WO-FIX 建单 ⇒ substage 自动 = LOCATE（auto=True）",
       d.get("success") is True and sub == "LOCATE" and rs[-1].get("substage_auto") is True,
       "substage=%r auto=%r" % (sub, rs[-1].get("substage_auto") if rs else None))

    # ③ 非法 substage
    reg = sandbox()
    rc, d, raw = register(reg, process_template="WO-FIX", substage="不存在的阶段")
    ck("③ 建单 substage 不在枚举 ⇒ E_SUBSTAGE_NOT_IN_ENUM",
       "E_SUBSTAGE_NOT_IN_ENUM" in (json.dumps(d, ensure_ascii=False) + raw)
       and not rows(reg), (d.get("message") or raw)[:120])

    # ④ 文档未收录模版：警告但不拒
    reg = sandbox()
    rc, d, raw = register(reg, process_template="SIMPLE")
    blob = json.dumps(d, ensure_ascii=False) + raw
    ck("④ 文档未收录模版 SIMPLE ⇒ 记 E_TEMPLATE_NOT_DOCUMENTED（不假绿）",
       "E_TEMPLATE_NOT_DOCUMENTED" in blob, "success=%s" % d.get("success"))

    # ⑤⑥ task-update 侧
    reg = sandbox()
    rc, d, raw = register(reg, process_template="WO-FIX")
    tid = (rows(reg)[-1] or {}).get("id") if rows(reg) else ""

    def upd(*args):
        p = subprocess.run([sys.executable, UPD, "--id", tid] + list(args), capture_output=True,
                           text=True, env=dict(os.environ, TASK_REGISTRY=reg), timeout=120)
        try:
            return p.returncode, json.loads(p.stdout)
        except Exception:
            return p.returncode, {"_raw": (p.stdout or p.stderr)[-200:]}

    rc, d = upd("--status", "in_progress", "--substage", "瞎写", "--note", "乱写")
    ck("⑤ 推进 substage 不在枚举 ⇒ E_SUBSTAGE_NOT_IN_ENUM",
       d.get("code") == "E_SUBSTAGE_NOT_IN_ENUM", d.get("code") or d)

    # 造一张无模版老卡
    rs = rows(reg)
    if rs:
        old = dict(rs[-1])
        old["id"] = "TSK-DEL-NOTPL-" + uuid.uuid4().hex[:5]
        old.pop("process_template", None)
        old.pop("substage", None)
        with open(reg, "a", encoding="utf-8") as f:
            f.write(json.dumps(old, ensure_ascii=False) + "\n")
        tid = old["id"]
    rc, d = upd("--status", "in_progress", "--substage", "FIX", "--note", "x")
    ck("⑥ 卡无模版 ⇒ E_NO_TEMPLATE（不做『没有枚举就放行』）", d.get("code") == "E_NO_TEMPLATE",
       d.get("code") or d)

    print("\n判据：✅ %d ❌ %d" % (ok, fail))
    return 0 if fail == 0 else 3


if __name__ == "__main__":
    sys.exit(main())
