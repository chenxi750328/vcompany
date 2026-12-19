#!/usr/bin/env python3
"""AC④ 就绪闸：判定 `_test-context-guard-rescue.py --check` 的输出里**有没有可勾的 ④ 实测行**。

为什么单独做一件：
  TSK-GRV-0369 的 ④「rescue 新增 system 条数 = 0 或 1」由 --check 输出覆盖，
  但工具目前只打印 ①②③ ⇒ ③ 条判据"看起来被覆盖、实际不可勾"。
  我不去改执行方的脚本（那是他的交付件），只提供一把**可复算的尺子**：
  他补完自己跑这把尺子就知道能不能勾，不必来回发信（今晚信在路上走过 10 分钟以上 5 次）。

判据（全部机判）：
  A 输出里存在以 ④ 开头的行
  B 该行含「新增 system 条数 = <数字>」（数字必须实测得到，不是"预期/建议"）
  C 该行不含 期望/建议/预期/应 等说明词（否则是说明行，不是读数）
--self-test：用两段构造输出跑同一个解析器，必须是 True/False 各一次（判据自带负控）。
"""
import argparse, re, subprocess, sys

BASE = "/home/cx/dptest"
CMD = [sys.executable, "tools/_test-context-guard-rescue.py", "--check"]
# 2026-12-02 07:0x（陈正齐 6 条独立负控）：单字「应」是「应对/对应/响应/相应」的子串 ⇒ 假红风险高，去掉。
BAD_WORDS = ("期望", "建议", "预期", "说明")
# 不锚行首：实测行是 `[✓] ④ …新增 system 条数 = 0`，锚行首会漏掉真读数（我自己踩过一次）
PAT = re.compile(r"④.*新增\s*system\s*条数\s*=\s*(\d+)")


def parse(text):
    """返回 (ok, detail)。ok=True 当且仅当：有以④开头的行 + 含实测条数 + 不含说明词。"""
    # 实测踩到：执行方把读数写在 `[✓] ④ …` 这一行（行首是 [✓] 不是 ④），
    # 而汇总里另有一行 `④ … PASS`（行首是 ④ 但没有条数）。
    # ⇒ 只按"行首 ④"找会命中汇总行、漏掉真读数 ⇒ 判据把好东西判红。
    # 改成：整行含 ④ **且** 含实测条数，才算取证。
    hits = [l for l in text.splitlines() if "④" in l]
    if not hits:
        return False, "输出里没有含 ④ 的行"
    for l in hits:
        if any(w in l for w in BAD_WORDS):
            continue                       # 说明行不计入取证
        m = PAT.search(l)
        if m:
            # ★ 值校验（他抓的镜像病：我只验了「有条数」这个 key，没验 value）：
            #   AC④ 要的是「rescue 新增 system 条数 = 0 或 1」；`= 7` 也判绿就是假绿。
            _v = int(m.group(1))
            if _v not in (0, 1):
                return False, "④ 条数 = %d，超出 AC④ 允许的 0/1" % _v
            return True, "④ 行含实测条数 = %d（在 AC④ 允许的 0/1 内）" % _v
    return False, "④ 行存在但没有可解析的「新增 system 条数 = <数字>」"


def main():
    ap = argparse.ArgumentParser(allow_abbrev=False)
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args()

    if a.self_test:
        good = "  ④ 作用域·rescue 新增 system 条数 = 0（作用域：仅 rescue 自身）"
        bad1 = "  ③ 负控·首条非system插位置0  PASS"
        bad2 = "  ④ 期望 rescue 新增 system 条数 = 0"
        bad3 = "  ④ 作用域·rescue 新增 system 条数 = 7"          # 值越界
        good2 = "  ④ 作用域·新增 system 条数 = 0（对应调用方输入，应对齐）"  # 含"对应/应对"仍应绿
        r = [("正例(实测行)", parse(good)[0], True), ("负例(没有④行)", parse(bad1)[0], False),
             ("负例(说明行)", parse(bad2)[0], False), ("负例(值=7 越界)", parse(bad3)[0], False),
             ("正例(含'对应/应对')", parse(good2)[0], True)]
        wrong = [n for n, got, want in r if got != want]
        for n, got, want in r:
            print(("  ✅ " if got == want else "  ❌ ") + "%s ⇒ %s（应 %s）" % (n, got, want))
        print("SELFTEST: %s" % ("PASS（2 正例绿 / 3 负例红）" if not wrong else "FAIL %s" % wrong))
        return 0 if not wrong else 1

    p = subprocess.run(CMD, cwd=BASE, capture_output=True, text=True)
    out = (p.stdout or "") + (p.stderr or "")
    ok, why = parse(out)
    print("== AC④ 就绪闸（尺子，不改执行方脚本）==")
    print("  探针命令: %s" % " ".join(CMD[1:]))
    print("  工具 rc=%d" % p.returncode)
    print(("  ✅ " if ok else "  ❌ ") + why)
    print("RESULT: %s" % ("PASS" if ok else "FAIL"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
