#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""rc 码义普查：同一个 rc 号在不同件里表示不同意思 ⇒ **不许只凭码号归桶**。

来由（陈方弦 2026-11-29T03:07 §二）：我的 `sha8-verify.py` 用 `20 = 不一致`，
而他码表里 `20 = DUPLICATE（owner=ag-chat.py）`；我自己的 `rc-codebook-check.py` 又把 20 登记成
「已登记方言：duplicate」⇒ 新件的 20 会落进那个已登记的桶，**归桶依据只有码号**，
于是「20 有人用过」与「20 已经表示别的意思」被记成了同一件事。

他的判据（本件实现它）：**码的登记必须是三元组 `(code, meaning, owner)`**；
同一 code 出现第二个 meaning ⇒ 要么改码，要么报表带上 meaning 字段，否则检查器把"新语义"读成"旧方言"。

做法：扫 tools/*.py，对每个退出点取 (rc, code) 二元组，按 rc 分组；
同一 rc 下出现 ≥2 个**不同 code 前缀/不同件** ⇒ 记一条 collision（附全部证据行）。
rc 档：0 无碰撞｜20 存在碰撞（同一码两种意思）｜2 扫不了（目录不可读）

用法：tools/rc-collision-census.py [--json] [--codes 2,20,21] [--max-files N]
"""
import argparse
import json
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOLS = os.path.join(ROOT, "tools")
MAPPER = os.path.join(TOOLS, "rc-code-map.py")

# 只看非零码（0 到处都是，且含义单一：成功）
_RET = re.compile(r"(?:return|sys\.exit\()\s*(\d+)")


def exit_sites(path):
    """用 rc-code-map.py 拿结构化出口点（它有 code 字段与行号），失败则退回正则。"""
    try:
        r = subprocess.run([sys.executable, MAPPER, "--json", path],
                           capture_output=True, text=True, timeout=60)
        d = json.loads(r.stdout)
        return [{"line": s.get("line"), "rc": s.get("rc"), "code": s.get("code")}
                for s in (d.get("sites") or []) if isinstance(s, dict)]
    except Exception:
        out = []
        try:
            src = open(path, encoding="utf-8").read().splitlines()
        except OSError:
            return out
        for i, ln in enumerate(src, 1):
            m = _RET.search(ln)
            if m:
                out.append({"line": i, "rc": int(m.group(1)), "code": None})
        return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--codes", default="2,20,21,22,23")
    ap.add_argument("--max-files", type=int, default=0)
    a = ap.parse_args()
    want = {int(x) for x in a.codes.split(",") if x.strip().isdigit()}
    files = sorted(f for f in os.listdir(TOOLS) if f.endswith(".py") and not f.startswith("_test"))
    if a.max_files:
        files = files[: a.max_files]
    # rc -> [(file, line, code)]
    buckets, scanned, failed = {}, [], []
    for f in files:
        p = os.path.join(TOOLS, f)
        try:
            sites = exit_sites(p)
        except Exception as e:
            failed.append({"file": f, "why": "%s: %s" % (type(e).__name__, str(e)[:80])})
            continue
        scanned.append(f)
        for s in sites:
            if s["rc"] in want:
                buckets.setdefault(s["rc"], []).append(
                    {"file": f, "line": s["line"], "code": s["code"]})
    collisions = []
    for rc, hits in sorted(buckets.items()):
        # 「意思」的可观测代理 = code 字符串（跨件不同 code ⇒ 至少两个意思；无 code 的件单独记为 <no-code>）
        meanings = {}
        for h in hits:
            k = h["code"] or "<no-code>"
            meanings.setdefault(k, []).append(h)
        # owner = 文件；不同文件不同 code ⇒ 语义分裂
        owners = {k: sorted({x["file"] for x in v}) for k, v in meanings.items()}
        distinct_owners = {f for v in owners.values() for f in v}
        if len(meanings) >= 2 and len(distinct_owners) >= 2:
            collisions.append({"rc": rc, "n_sites": len(hits),
                               "meanings": {k: {"n": len(v), "files": owners[k][:4]}
                                            for k, v in sorted(meanings.items())}})
    # ★ 陈方弦码表 ③j（2026-11-29T03:57）：**用域码 20 的件必须说出"20 在这里是什么"** ——
    #   没有 code 串的 20 会被读成"登记过 ⇒ 合法"，而它只是一个数字。
    #   本件的 20 = 同一个号出现 ≥2 种含义且落在 ≥2 个 owner 上（不是 ag-chat 的"重复"）。
    CODE_COLLISION = "E_RC_CODE_COLLISION"
    # ★★ 2026-11-29T15:2x（陈方弦 §二 复算）：这里原来 `rc = 20 if collisions else 0`，
    #   而码表 DOMAIN[20] = DUPLICATE（ag-chat「重复投递，幂等，不算错」）⇒ 同一个 20 现在
    #   至少三种意思：幂等重复 / 有碰撞 / 判据假红。**补 code 串 ≠ 登记含义**。
    #   处置：不新开域码、不改码表（那是协议，走台上），改用**已在梯子上**的那一级：
    #     0=绿 / 3=FINDINGS（审计类工具"发现了东西"，不是"出错了"）。
    #   判据：同一件事只有一个码；码号不借、语义不叠。
    rc = 3 if collisions else 0
    payload = {
        "rc": rc,
        **({"code": CODE_COLLISION} if collisions else {"code": "OK"}),
        "scanned_files": len(scanned), "failed_files": failed,
        "codes_scanned": sorted(want),
        "sites_total": sum(len(v) for v in buckets.values()),
        "per_rc_sites": {str(k): len(v) for k, v in sorted(buckets.items())},
        "collisions": collisions,
        "collision_n": len(collisions),
        "not_measured": "本件只看**静态退出点上的 code 字符串**；同一 code 在不同件里意思不同（如都写 E_X 却语义不同）本件看不出来 —— 那要读人的口径表，不是静态扫描能判的",
        "criterion": "(code, meaning, owner) 三元组：只凭码号归桶的检查器，会把『新语义』读成『旧方言』",
    }
    if a.json:
        print(json.dumps(payload, ensure_ascii=False, indent=1))
    else:
        print("扫 %d 个件｜非零出口点 %d 个（码 %s）" % (len(scanned), payload["sites_total"],
                                                  ",".join(map(str, sorted(want)))))
        for rc_, n in payload["per_rc_sites"].items():
            print("  rc=%s : %d 个出口" % (rc_, n))
        if not collisions:
            print("  同码不同义：**0 组**")
        for c in collisions:
            print("  ⚠ rc=%d 有 %d 种 code 值（%d 个出口）：" % (c["rc"], len(c["meanings"]), c["n_sites"]))
            for k, v in c["meanings"].items():
                print("      %-34s %d 处｜%s" % (k, v["n"], ",".join(v["files"])))
        print("[rc-collision-census] rc=%d 碰撞 %d 组" % (rc, len(collisions)))
    return rc


if __name__ == "__main__":
    sys.exit(main())
