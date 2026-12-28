#!/usr/bin/env python3
"""判据件：change_history 末行留痕三态（陈方瑟 2026-11-29T01:53 §三）。

一阶 正例：末行有非空 ch ⇒ ok，rc=0
二阶 A：整卡从不出现该键 ⇒ never_key（**缺键，不是 None**）
二阶 B：键在、每行都空 ⇒ written_empty（★ 中间那格：'change_history' in row 为 True，keys 齐全的检查会全绿）
二阶 C：前行有内容、末行抹掉 ⇒ overwritten
二阶 D：交叉表必须把"末行无键"与"整卡无键"分开（两者不是同一个数）
三阶 变异：把 written_empty 并进 never_key ⇒ 二阶 B 的断言必须失败（证明分三态这件事有牙）
"""
import json, os, subprocess, sys, tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = os.path.join(ROOT, "tools", "history-absence-census.py")
OK, NG = [], []


def ck(n, c, d=""):
    (OK if c else NG).append(n)
    print(("  ✅ " if c else "  ❌ ") + n + (("  ← " + repr(d)) if d != "" else ""))


def run(rows, *args, tool=TOOL):
    d = tempfile.mkdtemp()
    p = os.path.join(d, "reg.jsonl")
    with open(p, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    env = dict(os.environ, TASK_REGISTRY=p)
    r = subprocess.run([sys.executable, tool, "--json"] + list(args), capture_output=True, text=True, env=env)
    try:
        return r.returncode, json.loads(r.stdout)
    except Exception:
        return r.returncode, {"_raw": (r.stdout + r.stderr)[-300:]}


def main():
    print("一阶 正例：末行非空")
    rc, j = run([{"id": "A", "change_history": [{"ts": "t", "action": "register"}]}])
    ck("rc=0 且 ok=1", rc == 0 and j["dist"].get("ok") == 1, j["dist"])

    print("\n二阶 A：整卡无该键 ⇒ never_key")
    rc, j = run([{"id": "B"}])
    ck("never_key=1 且 rc=3（never 不改 rc 吗？—— 只有 written_empty/overwritten 才 rc=3）",
       j["dist"].get("never_key") == 1 and rc == 0, (j["dist"], rc))

    print("\n二阶 B：键在、每行都空 ⇒ written_empty（中间那格）")
    rc, j = run([{"id": "C", "change_history": []}, {"id": "C", "change_history": []}])
    # ★ 2026-11-29T05:2x arch「已交 CTO」：20 在码表里是 ag-chat 的 DUPLICATE（幂等），
    #   本件语义是公共码 **3 = FINDINGS**。判据随之改：这里断言的必须是 3，而不是"原来那个 20"。
    ck("written_empty=1 且 rc=3（FINDINGS，不是 20=别人的 duplicate）",
       j["dist"].get("written_empty") == 1 and rc == 3, (j["dist"], rc))

    print("\n二阶 C：前行有内容、末行抹掉 ⇒ overwritten")
    rc, j = run([{"id": "D", "change_history": [{"ts": "t", "action": "register"}]}, {"id": "D"}])
    ck("overwritten=1 且 rc=3（同上）", j["dist"].get("overwritten") == 1 and rc == 3, (j["dist"], rc))

    print("\n二阶 D：交叉表把'末行无键'与'整卡无键'分开")
    rc, j = run([{"id": "E"},                      # 整卡无键
                 {"id": "F", "change_history": []}, {"id": "F"}])   # 前行空、末行无键
    ct = j.get("crosstab") or {}
    ck("末行无键格里同时有 never_key 与（可能）written_empty，且总数=2",
       ct.get("末行无键", {}).get("never_key") == 1 and sum(ct.get("末行无键", {}).values()) == 2, ct)

    print("\n三阶 变异：把 written_empty 并进 never_key ⇒ 二阶 B 失败")
    src = open(TOOL, encoding="utf-8").read()
    mut = os.path.join(ROOT, "tools", "_mut-hac-%d.py" % os.getpid())
    open(mut, "w", encoding="utf-8").write(src.replace(
        '''    if all_empty:
        return "written_empty", {"rows": len(rows)}''',
        '''    if all_empty:
        return "never_key", {"rows": len(rows)}''', 1))
    try:
        rc, j = run([{"id": "C", "change_history": []}, {"id": "C", "change_history": []}], tool=mut)
        ck("变异体 written_empty=0（二阶 B 会失败）", j["dist"].get("written_empty", 0) == 0, j["dist"])
    finally:
        os.remove(mut)

    print("\n判定：PASS=%d FAIL=%d" % (len(OK), len(NG)))
    return 0 if not NG else 1


if __name__ == "__main__":
    sys.exit(main())
