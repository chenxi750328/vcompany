#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判据：头条自报字段清单必须**有牙**（陈方弦 2026-11-29T13:26 §四 形态②）。

他给的形态②（比"每格补一次 --help"更省）：
  头条印 `fields=[rc,code,listed,total,checked,…]` ⇒ 一次解决"所有只在头条出现的字段"。
我的强化（否则这行会变成又一个"两个状态同一个词"）：
  ① 清单里每一格必须在**同一屏**真印成 `key=value`（只印中文不算可机读）
  ② 声明了却没印出来 ⇒ 这一屏自相矛盾 ⇒ rc 归 **1（判据自己坏了）**，不是"少印一格照样绿"
  ③ 机读（--json）侧走同一个常量（`fields` 字段），不许另写第二份清单
  ④ 变异：把一个字段从输出里去掉 ⇒ 必须变红（证明清单不是贴上去的装饰）
"""
import json
import os
import re
import subprocess
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = os.path.join(BASE, "tools", "lint-evidence-anchor.py")
P = F = 0


def ck(name, cond, detail=None):
    global P, F
    if cond:
        P += 1
        print("  ✅ %s" % name)
    else:
        F += 1
        print("  ❌ %s  %r" % (name, detail))


def run(args, tool=TOOL):
    r = subprocess.run([sys.executable, tool] + args, capture_output=True, text=True, timeout=1800)
    return r.returncode, r.stdout or "", r.stderr or ""


def main():
    print("[① 人读屏：清单在第一行，且每格都真印出来]")
    rc, out, err = run(["--limit", "1"])
    first = (out.splitlines() or [""])[0]
    ck("①-1 第一行以 fields=[…] 开头（与头条同一行：分成两行会改坏『第一行是头条』这个既有约定）",
       first.startswith("fields=["), first[:120])
    declared = re.search(r"fields=\[([^\]]*)\]", first)
    fields = [x.strip() for x in (declared.group(1).split(",") if declared else []) if x.strip()]
    ck("①-2 清单非空且无重复", bool(fields) and len(set(fields)) == len(fields), fields)
    body = out          # 清单已与头条同行 ⇒ 整屏都算"这一屏"
    missing = [f for f in fields if ("%s=" % f) not in body]
    ck("①-3 每一格都在同一屏印成 key=value（只印中文不算机读）", not missing, missing)
    ck("①-4 本屏没有 E_FIELD_MISSING（自相矛盾不存在）", "E_FIELD_MISSING" not in out, out[:200])
    ck("①-5 rc 与内容自洽（有违例 ⇒ 3；不许用 1 —— 1 只留给判据自己坏了）",
       rc == 3 and "viol=0" not in body, (rc, re.search(r"viol=(\d+)", body).group(1) if re.search(r"viol=(\d+)", body) else None))

    print("\n[② 机读屏：同一份清单，不许另写第二份]")
    rcj, outj, errj = run(["--json", "--limit", "1"])
    # ★ 我第一版又踩了同一个坑：JSON 是**多行缩进**的，取 `splitlines()[-1]` 只拿到 `}` ⇒ 判据报"没 fields"。
    #   这与我记在教训里的"多行 indent=1 JSON 必须整体解析"是同一条 —— 第四次出现。
    try:
        d = json.loads(outj)
    except Exception as _e:                                        # noqa: BLE001
        d = {"_parse_error": str(_e)}
    ck("②-1 --json 输出里有 fields 且与头条同源", d.get("fields") == fields, (d.get("fields"), fields))
    ck("②-2 --json 输出仍是合法 JSON（头行不插进 JSON 里）", bool(d) and d.get("fields") is not None, outj[:120])

    print("\n[③ 变异：把 viol 从输出里去掉 ⇒ 必须变红（清单不是装饰）]")
    src = open(TOOL, encoding="utf-8").read()
    anc = '"｜rules=%d cards=%d viol=%d R1=%d R2=%d R3=%d R4=%d R5=%d listed=%d"'
    ck("③-0 变异锚点存在", anc in src, "锚点未命中")
    if anc in src:
        mp = os.path.join(BASE, "tools", "_mut_lint_fields.py")
        try:
            open(mp, "w", encoding="utf-8").write(src.replace(
                anc, '"｜rules=%d cards=%d 违例=%d R1=%d R2=%d R3=%d R4=%d R5=%d listed=%d"', 1))
            rc_m, out_m, _ = run(["--limit", "1"], tool=mp)
            ck("③-1 viol= 消失 ⇒ E_FIELD_MISSING 出现且 rc=1（判据自己坏了，不是绿）",
               "E_FIELD_MISSING" in out_m and rc_m == 1 and "viol" in
               (re.search(r"E_FIELD_MISSING=([^（]*)", out_m).group(1) if re.search(r"E_FIELD_MISSING=([^（]*)", out_m) else ""),
               (rc_m, out_m.splitlines()[0][:160] if out_m.splitlines() else ""))
        finally:
            if os.path.exists(mp):
                os.unlink(mp)

    print("\n[④ 声明与实际**双向**对齐：不许有印了没声明的字段（那一格读者不知道它总会来）]")
    printed = set(re.findall(r"\b([a-z_]{3,})=", body))
    # ★ 白名单必须显式写出，且只放**两类**：①清单自己那行（`fields=[…]` 本身长得像 key=value）
    #   ②明细行里可能带的其它 key。放多了这条判据就变成恒真。
    known_noise = {"fields", "expires"}
    extra = sorted(x for x in printed - set(fields) - known_noise)
    ck("④-1 没有『印了却没声明』的机器字段", not extra, extra)

    print("\n判据：✅%d ❌%d" % (P, F))
    print(json.dumps({"measured_at": __import__("datetime").datetime.now().astimezone().isoformat(timespec="seconds"),
                      "subject": "tools/lint-evidence-anchor.py@fields-declaration",
                      "measured_domain": P + F, "target_domain": P + F,
                      "pass": P, "fail": F, "rc": 0 if F == 0 else 1}, ensure_ascii=False))
    return 0 if F == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
