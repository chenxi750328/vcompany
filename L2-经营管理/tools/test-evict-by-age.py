"""TSK-DEC-0363/0364 验收判据②的机械验证：造 3 张卡（老/老但高严重度/时间不可信）+ 制造超限。"""
import importlib.util as iu, os, json, tempfile
spec = iu.spec_from_file_location("serve", "/home/cx/dptest/reviews-site/serve.py")
m = iu.module_from_spec(spec); spec.loader.exec_module(m)

def ts(it): return float(it.get("_epoch") or 0)
log = tempfile.mktemp(suffix=".jsonl")
items = []
# 70 张普通卡，epoch 递增（越后越新）
for k in range(70):
    items.append({"id": f"T-{k:03d}", "severity": "P2", "_epoch": 1000 + k})
# 三张关键卡
items.append({"id": "OLD-LOW", "severity": "P2", "_epoch": 1})          # 最老、低严重度 → 应被淘汰
items.append({"id": "OLD-HIGH", "severity": "P1", "_epoch": 2})         # 很老、高严重度 → 必须保留
items.append({"id": "OLD-BOUNDED", "severity": "P2", "_epoch": 3, "ts_uncertain": True})  # 时间不可信 → 保留
kept, ev = m.evict_by_age(items, cap=60, ts_epoch=ts, log_path=log)
kids = {i["id"] for i in kept}; eids = {i["id"] for i in ev}
print("输入", len(items), "→ 保留", len(kept), "淘汰", len(ev))
checks = [
    ("总数收敛到 cap", len(kept) == 60),
    ("最老低严重度被淘汰", "OLD-LOW" in eids),
    ("高严重度永不淘汰", "OLD-HIGH" in kids),
    ("时间不可信不淘汰", "OLD-BOUNDED" in kids),
    ("淘汰项带原因", all(i.get("evicted_reason") == "age_evicted" for i in ev)),
    ("留痕文件已写", os.path.exists(log) and sum(1 for _ in open(log)) == len(ev)),
]
ok = True
for name, res in checks:
    print(("  ✅ " if res else "  ❌ ") + name); ok = ok and res
# 不超限不淘汰
k2, e2 = m.evict_by_age([{"id": "A", "severity": "P2", "_epoch": 1}], cap=60, ts_epoch=ts, log_path=None)
print(("  ✅ " if not e2 and len(k2) == 1 else "  ❌ ") + "未超限不淘汰")
print("结论", "PASS" if ok and not e2 else "FAIL")
raise SystemExit(0 if ok and not e2 else 1)
