#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""_test-flow-template.py — 判据：模版可注册、可覆盖、且不许静默改已有模版

要证的命题（块 B / 验收第①②步的前提）：
  ① `flow-instance.py create` 必须认 `TEMPLATES_JSON` 覆盖（现在硬编码
     config/flow/templates.json ⇒ 验证环境里的模版看不见 ⇒ `rc=20 E_TEMPLATE_NOT_DOCUMENTED`）。
  ② `flow-template.py create` 重名 ⇒ rc=3（不许覆盖既有模版）。
  ③ 空阶段链 ⇒ rc=2（模版没有阶段就没有"流程"）。
  ④ 改已有模版必须显式 `--gov-change`，否则 rc=4（机制变更要走 GOV-CHANGE，不许顺手改）。
  ⑤ 成功创建必须留痕一行到 `TEMPLATE_CHANGES`（append-only）。
  ⑥ 负控：把重名检查挖掉 ⇒ ② 必须红。

只读：模版集/留痕全在 /tmp，生产 config/flow/templates.json 不碰。
用法：python3 tools/_test-flow-template.py
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PY = sys.executable
FT = os.path.join(ROOT, "tools/flow-template.py")
FI = os.path.join(ROOT, "tools/flow-instance.py")
FAILS, CELLS = [], []


def cell(name, ok, detail=""):
    CELLS.append(name)
    if not ok:
        FAILS.append(name)
    print(("%s %s" % ("✅" if ok else "❌", name)) + ("  ｜ " + detail if detail else ""))


class Box:
    def __init__(self):
        self.dir = tempfile.mkdtemp(prefix="tpl-")
        self.tpl = os.path.join(self.dir, "templates.json")
        self.changes = os.path.join(self.dir, "template-changes.jsonl")
        self.reg = os.path.join(self.dir, "reg.jsonl")
        self.flowdir = os.path.join(self.dir, "flows")
        os.makedirs(self.flowdir, exist_ok=True)
        json.dump({"meta": {"note": "判据用"}, "templates": {
            "BASE": {"id": "BASE", "name": "基础", "based_on": "WO-FIX",
                     "stages": [{"id": "S1", "name": "登记"}, {"id": "S2", "name": "开发"}],
                     "stage_ids": ["S1", "S2"],
                     "status_map": {"open": "登记", "in_progress": "开发"}}}},
            open(self.tpl, "w", encoding="utf-8"), ensure_ascii=False)

    def env(self):
        return dict(os.environ, TEMPLATES_JSON=self.tpl, TEMPLATE_CHANGES=self.changes,
                    TASK_REGISTRY=self.reg, FLOW_DIR=self.flowdir, WF_DEF_DIR=self.flowdir,
                    FLOW_ACTOR="judge")

    def run(self, argv):
        p = subprocess.run([PY] + argv, capture_output=True, text=True, env=self.env(),
                           cwd=ROOT, timeout=120)
        return p.returncode, (p.stdout or "") + (p.stderr or "")

    def tpls(self):
        return json.load(open(self.tpl, encoding="utf-8")).get("templates") or {}

    def close(self):
        shutil.rmtree(self.dir, ignore_errors=True)


def main():
    print("=" * 72)
    print("判据：模版注册（TEMPLATES_JSON 覆盖 / 重名 / 空链 / GOV-CHANGE / 留痕）")
    print("=" * 72)

    b = Box()

    # ① TEMPLATES_JSON 覆盖生效（flow-instance 认出临时模版集里的 BASE）
    with open(b.reg, "w", encoding="utf-8") as f:
        f.write(json.dumps({"id": "TSK-T", "status": "open"}) + "\n")
    rc1, out1 = b.run([FI, "create", "--template", "BASE", "--title", "判据实例",
                       "--project", "STEP0", "--basis", "判据"])
    cell("① flow-instance 认 TEMPLATES_JSON 覆盖（不再 rc=20）",
         rc1 == 0 and "FLW-" in out1, "rc=%d %s" % (rc1, out1.strip()[:110]))

    # ② 重名 ⇒ rc=3
    rc2, out2 = b.run([FT, "create", "--id", "BASE", "--name", "重名", "--stages", "S1:甲,S2:乙"])
    cell("② 重名 ⇒ rc=3（不许覆盖既有模版）", rc2 == 3, "rc=%d %s" % (rc2, out2.strip()[:90]))

    # ③ 空阶段链 ⇒ rc=2
    rc3, out3 = b.run([FT, "create", "--id", "EMPTY", "--name", "空链", "--stages", ""])
    # ③ 必须区分"真件报空链"与"文件根本不存在"（后者同样 rc=2，是假绿）
    cell("③ 空阶段链 ⇒ rc=2 且由真件报 E_STAGES_INVALID",
         rc3 == 2 and os.path.exists(FT) and "E_STAGES_INVALID" in out3,
         "rc=%d %s" % (rc3, out3.strip()[:90]))

    # ④ 改已有模版未走 GOV-CHANGE ⇒ rc=4
    rc4, out4 = b.run([FT, "create", "--id", "BASE", "--name", "改名", "--stages", "S1:登记",
                       "--update"])
    cell("④ 改已有模版无 --gov-change ⇒ rc=4", rc4 == 4, "rc=%d %s" % (rc4, out4.strip()[:90]))

    # ⑤ 新建成功 + 留痕一行
    rc5, out5 = b.run([FT, "create", "--id", "NEW1", "--name", "新模版",
                       "--stages", "A1:需求,A2:开发,A3:测试"])
    log = [json.loads(l) for l in open(b.changes, encoding="utf-8")] if os.path.exists(b.changes) else []
    cell("⑤ 新建成功且留痕一行（append-only）",
         rc5 == 0 and "NEW1" in b.tpls() and len(log) == 1 and log[0].get("id") == "NEW1",
         "rc=%d 留痕=%d" % (rc5, len(log)))

    # ⑥ 负控：挖掉重名检查 ⇒ ② 必须红
    src = open(FT, encoding="utf-8").read() if os.path.exists(FT) else ""
    mut = os.path.join(b.dir, "ft-mutant.py")
    mutated = src.replace("if a.id in tpls and not a.update:", 'if False:') if src else ""
    open(mut, "w", encoding="utf-8").write(mutated or "# missing\n")
    p6 = subprocess.run([PY, mut, "create", "--id", "BASE", "--name", "重名",
                         "--stages", "S1:甲"], capture_output=True, text=True,
                        env=b.env(), cwd=ROOT, timeout=60)
    cell("⑥ 负控：挖掉重名检查 ⇒ 重名不再被拒（判据真在测检查）",
         bool(src) and mutated != src and p6.returncode != 3,
         "变异生效=%s 变异后 rc=%d" % (bool(src) and mutated != src, p6.returncode))

    b.close()
    print("-" * 72)
    print("判据：✅ %d ❌ %d" % (len(CELLS) - len(FAILS), len(FAILS)))
    return 0 if not FAILS else 1


if __name__ == "__main__":
    sys.exit(main())
