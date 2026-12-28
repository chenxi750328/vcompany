#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""_test-node-runner.py — 判据：node_runner 是不是"唯一节点执行函数"

要证的命题（总裁 2026-12-06「为何和 sim 的方案不统一」）：
  **同一个节点、同一份简报，sim 驱动器与 Temporal 驱动器调同一个函数，产出一致；
  且结论由独立判据复跑决定，不由 runner 自述决定。**

四条判据（全读磁盘事实与独立复跑，不读 runner 的 ok 字段）：
  ① 机器节点（命令 rc=0）⇒ rc=0 / verdict=pass / cmd_rc=0，交付件被判据独立判绿（status=success）
  ② CLI（runtime-exec.py 薄壳）与模块（run_one_node 直调）产出一致（verdict/cmd_rc/judge_rc/bytes）
  ③ 机器节点（命令 rc≠0）⇒ rc=4 / verdict=fail / cmd_rc=1（红必须来自真命令）
  ④ 负控：打开 NODE_RUNNER_TEST_SEAM_PASS 让 runner 谎报 pass
     ⇒ 本判据必须发现「runner 自述 pass」与「独立复跑 check-node 红」不一致；
        若判据信了自述（或 runner 不受影响）⇒ 本格红 = 判据在测空气

用法：python3 tools/_test-node-runner.py          # 应全绿
"""
import copy
import json
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SIM = os.path.join(ROOT, "tools/flow-sim")
PY = sys.executable
FAILS = []
CELLS = []


def cell(name, ok, detail=""):
    CELLS.append(name)
    if not ok:
        FAILS.append(name)
    print(("%s %s" % ("✅" if ok else "❌", name)) + ("  ｜ " + detail if detail else ""))


class Box:
    """沙箱：真 node_defs 深拷贝 + 覆盖 N7 的机器节点命令。"""

    def __init__(self, cmd, on_rc0, on_rc):
        self.dir = tempfile.mkdtemp(prefix="noderun-")
        defs = json.load(open(os.path.join(ROOT, "data/workflow/sim/node_defs.json"), encoding="utf-8"))
        defs = copy.deepcopy(defs)
        defs["N7"]["machine"]["cmd"] = cmd
        defs["N7"]["machine"]["cwd"] = ""
        defs["N7"]["machine"]["on_rc0"] = on_rc0
        defs["N7"]["machine"]["on_rc"] = on_rc
        self.defs = os.path.join(self.dir, "node_defs.json")
        json.dump(defs, open(self.defs, "w", encoding="utf-8"), ensure_ascii=False)
        self.brief = os.path.join(self.dir, "brief.txt")
        open(self.brief, "w", encoding="utf-8").write("判据用简报：只验证节点执行契约。\n")

    def env(self, seam=False):
        e = dict(os.environ, SIM_NODE_DEFS=self.defs)
        e.pop("NODE_RUNNER_TEST_SEAM_PASS", None)
        if seam:
            e["NODE_RUNNER_TEST_SEAM_PASS"] = "1"
        return e

    def run_cli(self, run_dir, seam=False):
        p = subprocess.run([PY, os.path.join(SIM, "runtime-exec.py"), "--node", "N7",
                            "--run-dir", run_dir, "--brief-file", self.brief],
                           capture_output=True, text=True, env=self.env(seam), cwd=ROOT)
        row = {}
        for ln in p.stdout.splitlines():
            if ln.strip().startswith("{"):
                try:
                    row = json.loads(ln)
                except Exception:
                    pass
        return p.returncode, row

    def run_module(self, run_dir, seam=False):
        code = (
            "import json,sys;"
            "sys.path.insert(0, %r);"
            "import node_runner as nr;"
            "p=nr.params(['--node','N7','--run-dir',%r,'--brief-file',%r]);"
            "rc,row=nr.run_one_node(p);"
            "print(json.dumps({'rc':rc,'row':row},ensure_ascii=False))"
            % (SIM, run_dir, self.brief))
        p = subprocess.run([PY, "-c", code], capture_output=True, text=True,
                           env=self.env(seam), cwd=ROOT)
        try:
            d = json.loads(p.stdout.strip().splitlines()[-1])
            return d.get("rc"), d.get("row") or {}
        except Exception:
            return None, {"_err": (p.stdout + p.stderr)[-300:]}

    def close(self):
        shutil.rmtree(self.dir, ignore_errors=True)


def independent_check(run_dir):
    """独立复跑：判据自己去看交付件，不信 runner 的自述。"""
    dl = os.path.join(ROOT, run_dir, "N7", "ci.json")
    if not os.path.exists(dl):
        return 99, "交付件不存在"
    p = subprocess.run([PY, os.path.join(SIM, "check-node.py"), "N7", dl],
                       capture_output=True, text=True, cwd=ROOT)
    return p.returncode, (p.stdout + p.stderr).strip()[-200:]


def main():
    print("=" * 72)
    print("判据：node_runner 唯一执行函数（sim/Temporal 共用）")
    print("=" * 72)

    green0 = {"status": "success", "pipeline": 4412, "gates": [{"name": "selftest", "ok": True}], "commit": "abc12345"}
    greenF = {"status": "failed", "pipeline": 4412, "gates": [{"name": "selftest", "ok": False, "why": "rc=1"}], "commit": "abc12345"}

    # ① + ② 绿路：命令 rc=0
    box = Box("true", green0, greenF)
    cli_dir = os.path.join(box.dir, "run-cli")
    mod_dir = os.path.join(box.dir, "run-mod")
    rc1, row1 = box.run_cli(cli_dir)
    jrc, jout = independent_check(cli_dir)
    cell("① 绿命令：rc=0 / verdict=pass / cmd_rc=0",
         rc1 == 0 and row1.get("verdict") == "pass" and row1.get("cmd_rc") == 0,
         "rc=%d verdict=%s cmd_rc=%s" % (rc1, row1.get("verdict"), row1.get("cmd_rc")))
    cell("①b 独立复跑也绿（结论不是 runner 自己说的）", jrc == 0, "check-node rc=%d" % jrc)

    rc2, row2 = box.run_module(mod_dir)
    same = all(row1.get(k) == row2.get(k) for k in ("verdict", "cmd_rc", "judge_rc", "bytes"))
    cell("② CLI 薄壳与模块直调产出一致", rc2 == rc1 and same,
         "CLI rc=%d %s ｜ 模块 rc=%s %s" % (rc1, {k: row1.get(k) for k in ("verdict", "cmd_rc", "bytes")},
                                           rc2, {k: row2.get(k) for k in ("verdict", "cmd_rc", "bytes")}))
    box.close()

    # ③ 红路：命令 rc≠0 ⇒ 红必须来自真命令
    box = Box("false", green0, greenF)
    red_dir = os.path.join(box.dir, "run-red")
    rc3, row3 = box.run_cli(red_dir)
    jrc3, _ = independent_check(red_dir)
    cell("③ 红命令：rc=4 / verdict=fail / cmd_rc=1",
         rc3 == 4 and row3.get("verdict") == "fail" and row3.get("cmd_rc") == 1,
         "rc=%d verdict=%s cmd_rc=%s" % (rc3, row3.get("verdict"), row3.get("cmd_rc")))
    cell("③b 独立复跑也红", jrc3 != 0, "check-node rc=%d" % jrc3)

    # ④ 负控：让 runner 谎报 pass，判据必须发现不一致
    seam_dir = os.path.join(box.dir, "run-seam")
    rc4, row4 = box.run_cli(seam_dir, seam=True)
    jrc4, _ = independent_check(seam_dir)
    lied = (row4.get("verdict") == "pass") and (jrc4 != 0)
    cell("④ 负控：runner 谎报 pass 时，自述与独立复跑**必须不一致**（判据能抓）", lied,
         "自述 verdict=%s ｜ 独立 check rc=%d" % (row4.get("verdict"), jrc4))
    box.close()

    print("-" * 72)
    print("判据：✅ %d ❌ %d" % (len(CELLS) - len(FAILS), len(FAILS)))
    return 0 if not FAILS else 1


if __name__ == "__main__":
    sys.exit(main())
