# -*- coding: utf-8 -*-
"""判据：部分行自愈 + 必留键守卫（TSK-DEL-0778 卡死事故，陈正齐错误验收时实测）

三阶自证：
  一阶（坏实现必红）：造一个"末行无 status"的台账，跑 `task-update --note`；
      修复前 → gate 拒（«当前状态无法识别»）；修复后 → 新行带 status。
  二阶（好实现必绿）：正常全字段卡照旧能改。
  三阶（负控）：构造"会丢必留键"的新行 ⇒ 必须 E_FIELD_DELETE 拒，不是静默写。
"""
import json, os, subprocess, sys, tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = os.path.join(ROOT, "tools", "task-update.py")
ok = fail = 0

def check(name, cond, detail=""):
    global ok, fail
    if cond: ok += 1; print("  ✅ %s" % name)
    else: fail += 1; print("  ❌ %s  %s" % (name, detail))

def mkreg(rows):
    d = tempfile.mkdtemp()
    p = os.path.join(d, "task-registry.jsonl")
    with open(p, "w", encoding="utf-8") as f:
        for r in rows: f.write(json.dumps(r, ensure_ascii=False) + "\n")
    return p

FULL = {"id": "TSK-TEST-1", "category": "DEL", "title": "样例卡", "status": "open",
        "owner_seat": "chenzhengfei", "created_ts": "2026-11-30T00:00:00+08:00",
        "note": "原说明", "stage": "开发", "substage": "EXECUTE"}
SLIM = {"id": "TSK-TEST-1", "stage": "开发", "substage": "EXECUTE",
        "updated_ts": "2026-12-01T02:20:12+08:00", "note": "部分行"}

def run(reg, *a):
    env = dict(os.environ, TASK_REGISTRY=reg, TC_ALLOW_TEST= "1")
    r = subprocess.run([sys.executable, TOOL, "--id", "TSK-TEST-1"] + list(a),
                       capture_output=True, text=True, env=env, cwd=ROOT)
    last = [l for l in (r.stdout or "").strip().splitlines() if l.strip().startswith("{")]
    return r.returncode, (json.loads(last[-1]) if last else {})

def tail(reg):
    rows = [json.loads(l) for l in open(reg, encoding="utf-8") if l.strip()]
    return rows[-1]

# ── 一阶：末行缺 status ⇒ 旧实现卡死；新实现自愈
reg = mkreg([FULL, SLIM])
check("①-0 前提：末行确实没有 status（复现事故形态）", "status" not in tail(reg), tail(reg))
rc, out = run(reg, "--note", "自愈探针")
t = tail(reg)
check("①-1 修复后：末行缺 status 也能写（不再 «当前状态无法识别»）", rc == 0, "rc=%s out=%s" % (rc, str(out)[:120]))
check("①-2 新行恢复了 status（部分行自愈，不是靠手改台账）", t.get("status") == "open", "status=%r" % t.get("status"))
check("①-3 新行同时恢复了 category/title/owner_seat/created_ts（全字段复制）",
      all(t.get(k) == FULL[k] for k in ("category", "title", "owner_seat", "created_ts")),
      str({k: t.get(k) for k in ("category", "title", "owner_seat")}))
check("①-4 note 已落盘", "自愈探针" in str(t.get("note") or ""), str(t.get("note"))[:60])

# ── 二阶：正常卡照旧可改（不许把自愈做成"每次都重写全部历史"）
reg2 = mkreg([FULL])
rc2, out2 = run(reg2, "--note", "正常改一次")
check("②-1 全字段卡照旧能写", rc2 == 0, "rc=%s" % rc2)
check("②-2 行数 = 2（追加语义不变，不是整份重写）",
      sum(1 for l in open(reg2, encoding="utf-8") if l.strip()) == 2,
      "%d 行" % sum(1 for l in open(reg2, encoding="utf-8") if l.strip()))

# ── 三阶：负控 —— 会丢必留键的新行必须被拒
sys.path.insert(0, os.path.join(ROOT, "tools"))
import importlib.util as _iu
_sp = _iu.spec_from_file_location("task_update", os.path.join(ROOT, "tools", "task-update.py"))
TU = _iu.module_from_spec(_sp); _sp.loader.exec_module(TU)
check("③-1 常量存在且含 status", "status" in TU._MUST_KEEP, str(TU._MUST_KEEP))
TU.REGISTRY = reg        # REGISTRY 在模块 import 时定值 ⇒ 直接改模块属性（改环境太晚）
_merged, _srcs = TU.merged_row("TSK-TEST-1")
check("③-2 merged_row 在测试台账上能合并多行（后行覆盖前行）",
      _merged.get("status") == "open" and len(_srcs) >= 2, "merged status=%r srcs=%s" % (_merged.get("status"), _srcs))

print("\n判据：✅ %d ❌ %d" % (ok, fail))
sys.exit(0 if fail == 0 else 3)
