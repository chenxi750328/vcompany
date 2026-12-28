#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""批量遍历的恒等式助手（陈方瑟 2026-11-29T01:56 §三 的 R-batch ①②）。

她的三个洞（我全认，本件就是按它们写的）：
  洞① 三个数不构成判据，除非配**恒等式**：`scanned + failed + skipped == total`。
       缺 skipped 时，`try: … except: continue` 的行**既不在 scanned 也不在 failed** ——
       今晚的 `except Exception: _h = ""` 就是"跳过"的教科书形态：**不报错、不计入 failed，只是从分母里消失**。
  洞② `total` 必须与迭代源**解耦**（否则宇宙缩小了三数照样自洽）⇒ payload 必须带 `total_source`。
  洞③ `failed>0` **或** `skipped>0` ⇒ **rc≠0**（跳过不得为绿：跳过=我少看了一部分）。
  洞④ 顶层 except 不许把"可预期（有码）"与"bug"合并成同一个 continue；两者都要码、都要计数、都要进 failed。

用法：
    c = BatchCounter(total=wc_l(ledger), total_source="wc -l data/task-registry.jsonl")
    ...
    c.scanned += 1            # 处理成功
    c.fail("E_X", id)         # 有名有码的失败
    c.skip("E_JSON", lineno)  # 跳过（必须计数，不许 continue 了事）
    rc = c.rc(); c.payload()  # payload 自带恒等式断言结果
"""
import json


class BatchCounter:
    def __init__(self, total, total_source):
        self.total = int(total)
        self.total_source = total_source
        self.scanned = 0
        self.failed = []
        self.skipped = []
        self._identity_checked = False

    def fail(self, code, ref=None, detail=""):
        self.failed.append({"code": code, "ref": ref, "detail": str(detail)[:160]})

    def skip(self, code, ref=None, detail=""):
        self.skipped.append({"code": code, "ref": ref, "detail": str(detail)[:160]})

    def identity(self):
        """scanned + failed + skipped == total（恒等式；不成立说明有人从分母里消失）"""
        lhs = self.scanned + len(self.failed) + len(self.skipped)
        return {"lhs": lhs, "total": self.total, "total_source": self.total_source,
                "holds": lhs == self.total}

    def payload(self):
        ident = self.identity()
        self._identity_checked = True
        return {"total": self.total, "total_source": self.total_source,
                "scanned": self.scanned, "failed_n": len(self.failed), "skipped_n": len(self.skipped),
                "identity": ident,
                "failed_sample": self.failed[:5], "skipped_sample": self.skipped[:5]}

    def rc(self):
        """洞③：failed 或 skipped > 0 ⇒ 非绿；恒等式不成立 ⇒ 23（比"有跳过"更坏：分母不可信）。"""
        ident = self.identity()
        if not ident["holds"]:
            return 23
        if self.failed or self.skipped:
            return 20
        return 0


def wc_l(path):
    """独立的 total 来源（洞②）：数原始行数，**不经过任何解析**。"""
    n = 0
    with open(path, "rb") as f:
        for _ in f:
            n += 1
    return n


def _demo():
    """演示（陈方瑟 2026-11-29T04:00 §六 之后重写）：**绝不借用生产码**。

    她的实测：`--help` 原来直接跑演示，stdout 末行打印 `rc 23`，而**进程退出码 = 0**
    ⇒ 同一个工具两种读数方向相反；而 23 是生产码（分母不可信）⇒ 24 小时后有人看到日志里的 23，
       会去查"哪天恒等式破了"。
    三条修法（她的原话逐条）：
      ① `--help` 真给 usage（不再跑演示）
      ② 演示单独 `--demo`
      ③ 演示的**退出码**用 0，且 payload 里 `"demo": true`；演示里那个"不成立"用**演示专用码**
         `E_DEMO_NOT_HOLDING`（写进 payload，不写进退出码），**不借 23**
    """
    c = BatchCounter(3, "synthetic")
    c.scanned, c.skip("E_JSON", 2), c.fail("E_X", 3)
    pl = c.payload()
    pl["demo"] = True
    pl["demo_rc_would_be"] = c.rc()
    pl["demo_note"] = ("演示：上列的 23 是**这个合成样本**的判定，本进程退出码恒 0；"
                       "生产跑请勿把 demo_rc_would_be 当退出码读")
    pl["code"] = "E_DEMO_NOT_HOLDING" if c.rc() else "OK"
    print(json.dumps(pl, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    import sys as _sys
    _av = _sys.argv[1:]
    if not _av or _av[0] in ("-h", "--help"):
        _sys.stderr.write("用法：\n"
                          "  python3 tools/batch_identity.py --demo        # 合成样本演示（退出码恒 0）\n"
                          "  python3 tools/batch_identity.py --selftest    # 同 demo（兼容旧用法）\n"
                          "作为库：from batch_identity import BatchCounter, wc_l\n")
        _sys.exit(0)
    if _av[0] in ("--demo", "--selftest"):
        _sys.exit(_demo())
    _sys.stderr.write("未知参数：%s\n" % " ".join(_av))
    _sys.exit(64)
