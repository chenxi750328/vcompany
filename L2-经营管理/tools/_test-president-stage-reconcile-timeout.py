#!/usr/bin/env python3
"""TSK-DEC-20261159(a) 验收自测（R-20261211 三阶自证，总裁授权后开发席陈正飞自跑）。

被测件：tools/president-stage-reconcile.py（fetch_api 超时 6s→30s，一行；判据逻辑不变）
rc 表（docstring L22）：0=全绿 / 10=有缺口 / 2=真源不可读或 API 不可达 / 64=用法错

一阶：正控绿（HTTP 200 正常返回 rc=0）
      负控①（停服务 rc=2）
      负控②（缺卡 rc=10）
      改点落地（timeout 默认值确已=30）
      慢 200（8s 延迟仍在 30s 内 ⇒ rc=0；旧 6s 下此即 08:30 误报假红）
二阶：等价不变（响应体重排键序/空白、registry 追加旧行 ⇒ 判定摘要不变）
三阶：打断判定出口（变异体 A：api_ok 分支失效；变异体 B：rc=10 出口恒 0）
      ⇒ 一阶对应断言必红

hermetic：假服务（127.0.0.1 随机端口）+ 合成台账（/tmp），生产文件只读；
生产 8300 不动（停真服务会影响全公司工作台，负控①用等价假服务复现同一代码路径：
urlopen 异常 ⇒ fetch_api 返回 (None, err) ⇒ api_ok=False ⇒ return 2）。
"""
import contextlib
import hashlib
import importlib.util
import io
import json
import os
import shutil
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "tools"))  # 被测件的 usage_rc 依赖走这里
import importlib.util as _iu  # noqa: E402

# 被测件（真源）：文件名含连字符，只能按路径加载
_spec = _iu.spec_from_file_location("prs_under_test",
                                    os.path.join(BASE, "tools", "president-stage-reconcile.py"))
PRS = _iu.module_from_spec(_spec)
_spec.loader.exec_module(PRS)

OK = FAIL = 0


def ck(name, cond, detail=None):
    global OK, FAIL
    if cond:
        OK += 1
        print("✅ %s" % name)
    else:
        FAIL += 1
        print("❌ %s%s" % (name, (" | " + str(detail)) if detail is not None else ""))


class _H(BaseHTTPRequestHandler):
    body = b'{"items": []}'
    delay = 0.0

    def do_GET(self):
        if self.delay:
            time.sleep(self.delay)
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(self.body)

    def log_message(self, *a):
        pass


class Fake:
    """假服务：随机端口的 /api/president-todo，可配 body / 延迟 / 停机。"""

    def __init__(self):
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), _H)
        self.port = self.httpd.server_address[1]
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    @property
    def api(self):
        return "http://127.0.0.1:%d/api/president-todo" % self.port

    def stop(self):
        self.httpd.shutdown()
        self.httpd.server_close()


def setup(m, fake, regfile):
    m.REG = regfile
    m.API = fake.api
    m.QUEUE = "/nonexistent-queue-for-test"
    m.OUTDIR = "/tmp/prs-test-outdir"
    os.makedirs("/tmp/prs-test-outdir", exist_ok=True)


def run_main(m):
    argv = sys.argv
    sys.argv = ["prs", "--no-write", "--json"]
    buf = io.StringIO()
    try:
        with contextlib.redirect_stdout(buf):
            rc = m.main()
    finally:
        sys.argv = argv
    return rc, buf.getvalue()


def recon_line(out):
    for ln in out.splitlines():
        if ln.startswith("RECONCILE "):
            return ln
    return None


def load_mutant(label, anchor, replacement):
    """源码单锚点替换（锚点不唯一即拒）⇒ 变异体模块。"""
    src = open(os.path.join(BASE, "tools", "president-stage-reconcile.py"), encoding="utf-8").read()
    if src.count(anchor) != 1:
        raise SystemExit("MUTANT-ANCHOR-AMBIGUOUS %s (count=%d)" % (label, src.count(anchor)))
    path = os.path.join(BASE, "tools", "_mut_prs_%s.py" % label)
    try:
        with open(path, "w", encoding="utf-8") as f:
            f.write(src.replace(anchor, replacement, 1))
        spec = importlib.util.spec_from_file_location("_prs_mut_%s" % label, path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod
    finally:
        if os.path.exists(path):
            os.unlink(path)


def main():
    sandbox = "/tmp/prs-test-%d" % os.getpid()
    shutil.rmtree(sandbox, ignore_errors=True)
    os.makedirs(sandbox, exist_ok=True)

    # 合成台账：1 张待裁 DEC，doc 指向存在的仓库文件（只读）
    reg = os.path.join(sandbox, "registry.jsonl")
    card = {"id": "TSK-DEC-0001", "category": "DEC", "status": "pending",
            "ruling": {"status": "pending", "by": "test"},
            "doc": "tools/president-stage-reconcile.py"}
    with open(reg, "w", encoding="utf-8") as f:
        f.write(json.dumps(card, ensure_ascii=False) + "\n")
    reg_extra = os.path.join(sandbox, "registry-extra.jsonl")
    with open(reg_extra, "w", encoding="utf-8") as f:
        f.write(json.dumps(dict(card, status="withdrawn", ruling="old"), ensure_ascii=False) + "\n")
        f.write(json.dumps(card, ensure_ascii=False) + "\n")

    body_green = json.dumps({"items": [{"id": "TSK-DEC-0001"}]}).encode()
    body_empty = json.dumps({"items": []}).encode()

    def prod_sha():
        out = {}
        for p in ("data/task-registry.jsonl", "reports/president-pending-queue.jsonl",
                  "reviews-site/data/pending-rulings.json"):
            fp = os.path.join(BASE, p)
            out[p] = hashlib.sha256(open(fp, "rb").read()).hexdigest()
        return out

    sha_before = prod_sha()

    # ── 改点落地 ────────────────────────────────────────────────
    print("\n[0 改点落地]")
    ck("timeout 默认值已 = 30（总裁授权 6→30）", PRS.fetch_api.__defaults__ == (30,),
       PRS.fetch_api.__defaults__)

    # ── 一阶：正控 / 负控① / 负控② ─────────────────────────────
    print("\n[一阶 正控 + 负控]")
    fake = Fake()
    _H.body, _H.delay = body_green, 0.0
    setup(PRS, fake, reg)
    rc1, out1 = run_main(PRS)
    ck("正控：HTTP 200 正常返回 ⇒ rc=0", rc1 == 0, "rc=%s %s" % (rc1, recon_line(out1)))

    fake.stop()  # 停服务（等价于总裁验收口径的「停服务」；不动生产 8300）
    rc2, out2 = run_main(PRS)
    ck("负控①：停服务 ⇒ rc=2", rc2 == 2, "rc=%s %s" % (rc2, recon_line(out2)))

    fake = Fake()
    _H.body, _H.delay = body_empty, 0.0
    setup(PRS, fake, reg)
    rc3, out3 = run_main(PRS)
    ck("负控②：缺卡 ⇒ rc=10", rc3 == 10, "rc=%s %s" % (rc3, recon_line(out3)))
    fake.stop()

    # ── 一阶：慢 200（08:30 误报的回归守卫）────────────────────
    print("\n[一阶 慢200：8s 延迟在 30s 预算内 ⇒ 不得误红]")
    fake = Fake()
    _H.body, _H.delay = body_green, 8.0
    setup(PRS, fake, reg)
    t0 = time.time()
    rc4, out4 = run_main(PRS)
    ck("慢200（8s>旧6s，<新30s）⇒ rc=0（旧超时下此即假红 rc=2）",
       rc4 == 0, "rc=%s elapsed=%.1fs %s" % (rc4, time.time() - t0, recon_line(out4)))
    fake.stop()

    # ── 二阶：等价不变 ─────────────────────────────────────────
    print("\n[二阶 等价改动 ⇒ 判定不变]")
    fake = Fake()
    _H.body, _H.delay = (json.dumps({"items": [{"id": "TSK-DEC-0001"}]}, sort_keys=True,
                                    indent=3).encode()), 0.0  # 键序+空白不同
    setup(PRS, fake, reg)
    rc5, out5 = run_main(PRS)
    ck("响应体重排键序/空白 ⇒ 判定摘要不变", rc5 == rc1 == 0 and recon_line(out5) == recon_line(out1),
       (recon_line(out1), recon_line(out5)))
    fake.stop()

    fake = Fake()
    _H.body, _H.delay = body_green, 0.0
    setup(PRS, fake, reg_extra)  # 台账追加一行旧状态（last-wins 语义）
    rc6, out6 = run_main(PRS)
    ck("registry 追加旧行（同 id last-wins）⇒ 判定摘要不变",
       rc6 == rc1 == 0 and recon_line(out6) == recon_line(out1),
       (recon_line(out1), recon_line(out6)))
    fake.stop()

    # ── 三阶：打断判定出口 ⇒ 一阶必红 ─────────────────────────
    print("\n[三阶 变异体（打断判定出口）⇒ 一阶对应断言必红]")
    m_a = load_mutant("A", "    if not api_ok:\n        return 2",
                      "    if not api_ok:\n        pass  # MUTANT-A")
    fake = Fake()
    _H.body, _H.delay = body_green, 0.0
    setup(m_a, fake, reg)
    rca1, _ = run_main(m_a)
    fake.stop()
    rca2, outa2 = run_main(m_a)
    ck("变异A（api_ok 分支失效）⇒「停服务 rc=2」断言必红（实得 rc=%s）" % rca2,
       rca1 == 0 and rca2 != 2, (rca1, rca2, recon_line(outa2)))

    m_b = load_mutant("B", "    return 0 if ok else 10",
                      "    return 0  # MUTANT-B")
    fake = Fake()
    _H.body, _H.delay = body_empty, 0.0
    setup(m_b, fake, reg)
    rcb3, outb3 = run_main(m_b)
    ck("变异B（rc=10 出口恒 0）⇒「缺卡 rc=10」断言必红（实得 rc=%s）" % rcb3,
       rcb3 != 10, (rcb3, recon_line(outb3)))
    fake.stop()

    # ── 纯洁性 ─────────────────────────────────────────────────
    print("\n[纯洁性]")
    ck("生产三文件 sha256 不变（台账/队列/看板只读）", prod_sha() == sha_before)
    ck("变异体临时文件已清理", not [p for p in os.listdir(os.path.join(BASE, "tools"))
                                   if p.startswith("_mut_prs_")])
    shutil.rmtree(sandbox, ignore_errors=True)

    print("\n判据：✅%d ❌%d" % (OK, FAIL))
    print(json.dumps({"judge_ok": FAIL == 0, "cases_ok": OK, "cases_fail": FAIL,
                      "subject": "tools/president-stage-reconcile.py@fetch_timeout_6_to_30",
                      "task": "TSK-DEC-20261159", "by": "tools/_test-president-stage-reconcile-timeout.py"},
                     ensure_ascii=False))
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
