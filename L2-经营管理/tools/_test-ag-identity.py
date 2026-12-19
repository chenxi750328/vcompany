#!/usr/bin/env python3
"""判据：AG 身份消歧 —— 任何写法 → 唯一 ag_id；解析不了必须给形态与候选（VP 20:01 §二④）。

来由：`--by chenxiaojiu (VP)` 被 register 报「不是有效 ag_id」；而 `--as`（commit）反过来要中文名。
**两个工具对「我是谁」期望的格式相反，报错都只说「不是有效 ag_id」，不说明该用哪个形态。**
处置：不让两个角色分开记，而是让入口自己消歧（VP：立一条归属纪律的成本高于消除歧义的成本）。
"""
import importlib.util
import json
import os
import subprocess
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STAGE = os.path.join(BASE, "tools", "stage-president-item.py")
OK = FAIL = 0


def load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def ck(name, cond, detail=""):
    global OK, FAIL
    if cond:
        OK += 1
        print("  ✅ %s" % name)
    else:
        FAIL += 1
        print("  ❌ %s %s" % (name, str(detail)[:240]))


def main():
    ai = load(os.path.join(BASE, "tools", "_ag_identity.py"), "agid")
    print("[① 四种写法 → 同一个 ag_id]")
    forms = ["chenxiaojiu", "chenxiaojiu (VP)", "陈小九-VP", "陈小九"]
    got = [ai.resolve(f)[0] for f in forms]
    ck("①-1 四种写法都解析成 chenxiaojiu（不是各自一个 id）", got == ["chenxiaojiu"] * 4, got)
    ck("①-2 解析方式被记下来（'怎么解析出来的'也要可审）",
       all(ai.resolve(f)[1] for f in forms), [ai.resolve(f)[1] for f in forms])

    print("\n[② 解析不了：必须给形态与候选，不许只说「不是有效」]")
    ag, how = ai.resolve("不存在-xyz")
    ck("②-1 ag_id 为 None", ag is None, ag)
    ck("②-2 列出接受形态（≥3 种）", len(how.get("accepted_forms") or []) >= 3, how.get("accepted_forms"))
    ck("②-3 说明两个工具期望相反（这一句是本次修复的存在理由）",
       "相反" in (how.get("hint") or ""), how.get("hint"))

    print("\n[③ 变异：把 dsh_title 匹配短路 ⇒ 中文写法必须失败（证明映射是被读的）]")
    src = open(os.path.join(BASE, "tools", "_ag_identity.py"), encoding="utf-8").read()
    mut = src.replace('''    for e in entries:
        for title in e["titles"]:
            if t == title or t == _norm(title):
                return e["ag_id"], "dsh_title 匹配（%s）" % title''',
'''    pass  # 变异：中文名不再映射''', 1)
    ck("③-0 变异改到了映射段", mut != src, "没找到映射代码")
    mp = os.path.join(BASE, "tools", "_mut-agid.py")
    open(mp, "w", encoding="utf-8").write(mut)
    try:
        m2 = load(mp, "agid_mut")
        ck("③-1 变异后「陈小九-VP」解析不出来 ⇒ ①-1 的断言不成立",
           m2.resolve("陈小九-VP")[0] is None, m2.resolve("陈小九-VP"))
    finally:
        os.unlink(mp)

    print("\n[④ 入口集成：stage 必须自己消歧（不是靠 register 报错）]")
    env = dict(os.environ, STAGE_QUEUE="/tmp/_test-q.jsonl", STAGE_PENDING="/tmp/_test-p.json")
    r = subprocess.run([sys.executable, STAGE, "--category", "GATE_SIGNOFF_GAP", "--doc", "docs/x.md",
                        "--note", "判据夹具", "--options", "a", "--by", "陈小九-VP"],
                       capture_output=True, text=True, env=env, timeout=180)
    out = (r.stdout or "") + (r.stderr or "")
    ck("④-1 打印了规范化（'陈小九-VP' → chenxiaojiu），没有静默改", "规范化" in out and "chenxiaojiu" in out, out[-200:])
    r2 = subprocess.run([sys.executable, STAGE, "--category", "GATE_SIGNOFF_GAP", "--doc", "docs/x.md",
                         "--note", "判据夹具", "--options", "a", "--by", "不存在-xyz"],
                        capture_output=True, text=True, env=env, timeout=180)
    out2 = (r2.stdout or "") + (r2.stderr or "")
    ck("④-2 解析不了 ⇒ rc=64（caller 给了不可解析的 --by；旧值 20=DUPLICATE/不用管，等于不派给人）", r2.returncode == 64, r2.returncode)
    ck("④-3 早退在 register 之前（不出现 dispatcher= 这条 register 文案）",
       "dispatcher=" not in out2, out2[-200:])
    ck("④-4 早退信息里给了候选/形态（不是只报 rc）", "接受的形态" in out2, out2[-200:])

    print("\n判据：✅%d ❌%d" % (OK, FAIL))
    import datetime
    print(json.dumps({"measured_at": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
                      "subject": "tools/_ag_identity.py + stage-president-item.py",
                      "measured_domain": OK + FAIL, "target_domain": 11,
                      "pass": OK, "fail": FAIL, "rc": 0 if FAIL == 0 else 1}, ensure_ascii=False))
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
