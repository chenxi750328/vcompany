#!/usr/bin/env python3
"""_test-flow-attribution.py —— 孤儿卡项目归属判据（6 条规则 · 总裁 2026-11-29T15:2x 选 B）

断言（沙箱 FLOW_DIR + TASK_REGISTRY + FLOW_PROJECTS，不碰生产）：
 ① R1 唯一命中 ⇒ 归属该项目（带 rule + evidence）
 ② R1 同时命中两个项目 ⇒ **不归属**（歧义不猜；宁可留在孤儿里）
 ③ R6 无任何证据 ⇒ 仍孤儿（孤儿数是要说出来的数，不是要清零的指标）
 ④ R2 母卡已归属 ⇒ 子卡继承
 ⑤ dry-run 不写任何文件；--apply 写 attribution.jsonl 且挂接数 = 归属数
 ⑥ 通用前缀族（task-）**不**当作 R4 族（否则一批无关卡被拖进某项目）
"""
import json, os, shutil, subprocess, sys, tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = os.path.join(ROOT, "tools/flow-attribution.py")
ok = fail = 0


def ck(n, c, d=""):
    global ok, fail
    if c:
        ok += 1; print("✅ %s%s" % (n, ("  ｜ " + str(d)[:120]) if d else ""))
    else:
        fail += 1; print("❌ %s%s" % (n, ("  ｜ " + str(d)[:220]) if d else ""))


def seed(d):
    reg = os.path.join(d, "reg.jsonl")
    rows = [
        {"id": "TSK-DEL-A1", "category": "DEL", "title": "dsh 注入链路探针", "status": "open"},
        {"id": "TSK-DEL-A2", "category": "DEL", "title": "dsh 与 smartag-cog 两边都要看", "status": "open"},
        {"id": "TSK-DEL-A3", "category": "DEL", "title": "某个没人说过归属的东西", "status": "open"},
        {"id": "TSK-DEL-A4", "category": "DEL", "title": "子卡：跟着母卡走", "status": "open", "parent": "TSK-DEL-A1"},
        {"id": "TSK-DEL-A5", "category": "DEL", "title": "通用前缀族成员甲", "status": "open", "dedup_key": "task-x1"},
        {"id": "TSK-DEL-A6", "category": "DEL", "title": "通用前缀族成员乙", "status": "open", "dedup_key": "task-x2"},
    ]
    with open(reg, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    with open(os.path.join(d, "projects.jsonl"), "w", encoding="utf-8") as f:
        for p in ({"project_id": "DSH-INFRA", "keywords": ["dsh", "注入"]},
                  {"project_id": "smartag-cog", "keywords": ["smartag", "cog"]}):
            f.write(json.dumps(p, ensure_ascii=False) + "\n")
    # 让 DSH-INFRA 有一个实例（A1 会挂进去）
    with open(os.path.join(d, "flows.jsonl"), "w", encoding="utf-8") as f:
        f.write(json.dumps({"flow_id": "FLW-PROJ-DSH-INFRA", "project": "DSH-INFRA",
                            "template": "WO-FIX", "title": "DSH"}, ensure_ascii=False) + "\n")
        f.write(json.dumps({"flow_id": "FLW-PROJ-smartag-cog", "project": "smartag-cog",
                            "template": "WO-FIX", "title": "COG"}, ensure_ascii=False) + "\n")
    # A5/A6 属"已挂接但没有项目"的对照：让 A5 已挂在 DSH-INFRA 上（R4 通用前缀不该传染 A6）
    with open(os.path.join(d, "flow-members.jsonl"), "w", encoding="utf-8") as f:
        f.write(json.dumps({"flow_id": "FLW-PROJ-DSH-INFRA", "task_id": "TSK-DEL-A5",
                            "role": "sub", "action": "link"}, ensure_ascii=False) + "\n")
        f.write(json.dumps({"flow_id": "FLW-PROJ-DSH-INFRA", "task_id": "TSK-DEL-A7",
                            "role": "sub", "action": "link"}, ensure_ascii=False) + "\n")
        f.write(json.dumps({"flow_id": "FLW-PROJ-smartag-cog", "task_id": "TSK-DEL-A8",
                            "role": "sub", "action": "link"}, ensure_ascii=False) + "\n")
    open(os.path.join(d, "projects_empty"), "w").close()
    return reg


def run(d, reg, *extra):
    env = dict(os.environ, FLOW_DIR=d, TASK_REGISTRY=reg,
               FLOW_PROJECTS=os.path.join(d, "projects.jsonl"))
    p = subprocess.run([sys.executable, TOOL] + list(extra), capture_output=True, text=True,
                       env=env, timeout=180)
    try:
        return p.returncode, json.loads(p.stdout)
    except Exception:
        return p.returncode, {"_raw": (p.stdout or p.stderr)[-400:]}


def attr_map(d):
    p = os.path.join(d, "attribution.jsonl")
    if not os.path.exists(p):
        return {}
    return {r["task_id"]: r for r in (json.loads(l) for l in open(p, encoding="utf-8") if l.strip())}


def main():
    d = tempfile.mkdtemp(prefix="_flowattr-")
    reg = seed(d)
    rc, dry = run(d, reg)
    ck("⑤a dry-run 不写 attribution.jsonl", not os.path.exists(os.path.join(d, "attribution.jsonl")),
       dry.get("dry_run"))
    rc, rep = run(d, reg, "--apply")
    am = attr_map(d)
    ck("① R1 唯一命中 ⇒ 归属 DSH-INFRA（带 rule/evidence）",
       am.get("TSK-DEL-A1", {}).get("project") == "DSH-INFRA" and am["TSK-DEL-A1"].get("rule") == "R1",
       am.get("TSK-DEL-A1"))
    ck("② 同时命中两个项目 ⇒ 不归属（歧义不猜）", "TSK-DEL-A2" not in am, am.get("TSK-DEL-A2"))
    ck("③ 无证据 ⇒ 仍孤儿（R6 不是规则，是边界）", "TSK-DEL-A3" not in am, am.get("TSK-DEL-A3"))
    ck("④ 子卡继承母卡归属", am.get("TSK-DEL-A4", {}).get("project") == "DSH-INFRA"
       and am["TSK-DEL-A4"].get("rule") == "R2", am.get("TSK-DEL-A4"))
    ck("⑥ 通用前缀族 task- 不传染（A6 不被 A5 拖进 DSH-INFRA）", "TSK-DEL-A6" not in am, am.get("TSK-DEL-A6"))
    n_links = len([1 for l in open(os.path.join(d, "flow-members.jsonl"), encoding="utf-8")
                   if json.loads(l).get("by", "").startswith("flow-attribution.py")])
    ck("⑤b --apply 挂接数 = 归属数", n_links == len(am), (n_links, len(am)))

    print("\n判据：✅ %d ❌ %d" % (ok, fail))
    return 0 if fail == 0 else 3


if __name__ == "__main__":
    sys.exit(main())
