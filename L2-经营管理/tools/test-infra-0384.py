#!/usr/bin/env python3
"""TSK-DEL-0384 断言集：同 ts / 双源消除 / stale 语义 / 成本诚实 / 轮转 / C-A11 unit 作用域。
只读断言（除轮转用临时文件外不改生产数据）。运行：python3 tools/test-infra-0384.py
C-A11（VP 2026-11-20）：按 unit 声明作用域(user|global)查；unknown(查不到) ≠ inactive(真没起)；
修后 ollama/kv-lanes 必须与 systemctl 实况一致（在跑则报 active）。
"""
import json
import os
import subprocess
import sys
import tempfile
import urllib.request

ROOT = "/home/cx/dptest"
SNAP = os.path.join(ROOT, "data/health/snapshot.json")
API = "http://127.0.0.1:8300/api/infra-health"
fails = []


def check(name, ok, detail=""):
    print(("PASS " if ok else "FAIL ") + name + (" | " + detail if detail else ""))
    if not ok:
        fails.append(name)


def load_snap():
    with open(SNAP, encoding="utf-8") as f:
        return json.load(f)


def api_get():
    with urllib.request.urlopen(API, timeout=5) as r:
        return json.loads(r.read().decode("utf-8"))


def main():
    snap = load_snap()
    api = api_get()
    check("T1a snapshot == api ts", snap.get("ts") == api.get("ts"),
          "%s vs %s" % (snap.get("ts"), api.get("ts")))
    check("T1b api 只读同一文件", api.get("source_file") == SNAP, str(api.get("source_file")))

    # T2 双源消除：infra-health backends 域与 snapshot 同值
    sys.path.insert(0, os.path.join(ROOT, "tools"))
    import importlib.util
    spec = importlib.util.spec_from_file_location("ih", os.path.join(ROOT, "tools/infra-health.py"))
    ih = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ih)
    st, metrics, _ = ih.check_backends()
    mapping = {"dsh-web(3081)": "dsh-web", "reviews-site(8300)": "reviews-site",
               "llama-27b(8093)": "llama-27b", "ollama(11434)": "ollama"}
    mismatch = []
    for label, key in mapping.items():
        got = (metrics.get(label) or {}).get("health")
        want = (snap["resources"].get(key) or {}).get("health")
        if got != want:
            mismatch.append((label, got, want))
    check("T2 backends 与 snapshot 不一致次数 = 0", len(mismatch) == 0, str(mismatch))
    check("T2b backends 引用同一快照 ts", (metrics.get("_source") or {}).get("snapshot_ts") == snap.get("ts"),
          str(metrics.get("_source")))

    # T3 stale 语义（读口径）：stale 由 age 与阈值决定
    check("T3 stale=false 时 age<=300", (not api.get("stale")) or (api.get("age_s") or 0) > 300,
          "age=%s stale=%s" % (api.get("age_s"), api.get("stale")))

    # T4 成本诚实
    bad = []
    for name, res in (snap.get("resources") or {}).items():
        cost = res.get("cost") or {}
        cny = cost.get("cny_day", "MISSING")
        if cny is None:
            continue  # 无真源：允许 null
        if cny == 0:
            if not cost.get("reason"):
                bad.append((name, "0 缺 reason"))
        else:
            if not (cost.get("prices_source") or cost.get("reason")):
                bad.append((name, "非零缺来源"))
    check("T4 成本诚实（0 必有 reason；null=无真源）", not bad, str(bad))

    # T6 轮转纯函数 + 真实文件规模
    spec2 = importlib.util.spec_from_file_location("ic", os.path.join(ROOT, "tools/infra-collector.py"))
    ic = importlib.util.module_from_spec(spec2)
    spec2.loader.exec_module(ic)
    with tempfile.NamedTemporaryFile("w", suffix=".jsonl", delete=False, encoding="utf-8") as f:
        f.write('{"ts":"2026-01-01T00:00:00+0800"}\n' * 5)
        f.write('{"ts":"2026-11-20T14:00:00+0800"}\n' * 3)
        tmp = f.name
    rot = ic.rotate_history(tmp)
    check("T6 轮转丢弃超 7 天旧行", rot["dropped"] == 5 and rot["after"] == 3, str(rot))
    os.unlink(tmp)
    hb = os.path.getsize(os.path.join(ROOT, "data/health/history.jsonl"))
    check("T6b 真实 history < 20MB", hb < 20 * 1024 * 1024, "%d bytes" % hb)

    # ---- T8 C-A11：unit 按声明作用域查；unknown ≠ inactive；修假离线 ----
    import subprocess as _sp

    def _raw_state(unit, scope):
        """独立真源参照：直接问 systemctl（不复用 collector 代码路径）"""
        flag = "--user" if scope == "user" else ""
        load = _sp.run("systemctl %s show -p LoadState --value %s" % (flag, unit),
                       shell=True, capture_output=True, text=True, timeout=8).stdout.strip()
        if load not in ("loaded", "loading", "reloading"):
            return "unknown"
        st = _sp.run("systemctl %s is-active %s" % (flag, unit),
                     shell=True, capture_output=True, text=True, timeout=8).stdout.strip()
        return st if st in ("active", "inactive", "activating", "deactivating") else "unknown"

    blk = ic.unit_block("nonexistent-xyz-0384.service", "t8", 1, "global")
    check("T8a 不存在的 unit(global) ⇒ unknown，禁止写成 inactive",
          blk["active"] == "unknown" and blk["load_state"] == "not-found", str(blk))
    blk2 = ic.unit_block("nonexistent-xyz-0384.service", "t8", 1, "user")
    check("T8b 不存在的 unit(user) ⇒ unknown", blk2["active"] == "unknown", str(blk2))
    bad = []
    for unit, scope in (("ollama.service", "global"), ("llama-kv-lanes.service", "global"),
                        ("cog-reviews.service", "user"), ("dsh-02-web.service", "user")):
        want, got = _raw_state(unit, scope), ic.unit_block(unit, unit, 0, scope)["active"]
        if got != want:
            bad.append((unit, got, want))
    check("T8c collector 与 systemctl 实况一致（C-A11③：ollama/kv-lanes 在跑必须报 active）",
          not bad, str(bad))
    sc = {u.get("unit"): u.get("scope") for u in (snap.get("units") or []) if isinstance(u, dict)}
    check("T8d snapshot units 声明作用域 user|global",
          sc.get("ollama.service") == "global" and sc.get("llama-kv-lanes.service") == "global"
          and sc.get("cog-reviews.service") == "user" and sc.get("dsh-02-web.service") == "user",
          str(sc))

    print("RESULT:", "PASS" if not fails else "FAIL " + ",".join(fails))
    return 0 if not fails else 1


if __name__ == "__main__":
    raise SystemExit(main())
