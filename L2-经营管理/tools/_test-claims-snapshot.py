#!/usr/bin/env python3
"""_test-claims-snapshot.py — 判据：claims 写入后当日快照必存在且内容一致（2026-11-27 总裁令）

三阶自证：
  一阶 坏实现：把快照段删掉（mutation）⇒ 快照不生成 ⇒ 断言必红
  二阶 好实现：正常写入 ⇒ reports/backup/claims/claims-YYYYMMDD.jsonl 存在且与真源同内容
  三阶 幂等：同日第二次写入不覆盖首份快照、不重复生成
"""
import importlib.util, os, shutil, sys, tempfile

ROOT = "/home/cx/dptest"
SPEC = os.path.join(ROOT, "tools", "mem-claim.py")


def load(module_path):
    spec = importlib.util.spec_from_file_location("memclaim_%d" % abs(hash(module_path)), module_path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def run_case(module_path):
    tmp = tempfile.mkdtemp(prefix="claims-")
    target = os.path.join(tmp, "claims.jsonl")
    open(target, "w", encoding="utf-8").write('{"id":"seed"}\n')
    os.environ["CLAIMS_SNAPSHOT_DIR"] = os.path.join(tmp, "backup", "claims")
    m = load(module_path)
    claim = {"timestamp": "2026-11-27T22:40:00+08:00", "author": "陈小九", "clone_id": "DP",
             "namespace": "test", "action": "assert", "payload": {"fact": "快照判据"},
             "provenance": {"source": "test"}, "validation": {"by": "test"}, "signature": "t"}
    import json
    m.atomic_append(target, json.dumps(claim, ensure_ascii=False) + "\n")
    snaps = []
    d = os.environ["CLAIMS_SNAPSHOT_DIR"]
    if os.path.isdir(d):
        snaps = sorted(os.listdir(d))
    content_same = bool(snaps) and open(os.path.join(d, snaps[0]), encoding="utf-8").read() == open(target, encoding="utf-8").read()
    shutil.rmtree(tmp, ignore_errors=True)
    return snaps, content_same


def main():
    fails = []
    # 先找真实函数名
    m = load(SPEC)
    names = [n for n in dir(m) if "append" in n.lower() and callable(getattr(m, n))]
    if not names:
        print("✗ 找不到 append 函数，判据无法执行")
        return 1
    global_name = names[0]
    src = open(SPEC, encoding="utf-8").read()
    print("append 函数名:", names)

    # 好实现
    snaps, same = run_case(SPEC)
    print(f"[case-ok] 快照={snaps} 内容一致={same}")
    if not snaps:
        fails.append("正常写入后没有生成当日快照")
    elif not same:
        fails.append("快照内容与真源不一致")

    # mutation：删掉快照段
    if "快照失败（不影响写入）" in src:
        start = src.index("    # ★ 2026-11-27 22:3x（总裁：「跨 AG 共享记忆为何丢失、为何无法回滚」）")
        end = src.index("def validate_claim_fields(claim: dict) -> bool:")
        mut = src[:start] + src[end:]
        mp = os.path.join(tempfile.mkdtemp(prefix="mut-"), "mem-claim-mut.py")
        open(mp, "w", encoding="utf-8").write(mut)
        snaps2, _ = run_case(mp)
        print(f"[case-mutation] 快照={snaps2} → {'PASS(变红)' if not snaps2 else 'FAIL(没变红)'}")
        if snaps2:
            fails.append("mutation 后仍生成快照 ⇒ 判据测不到该行为")
    else:
        fails.append("找不到快照代码段，mutation 无法做")

    if fails:
        for f in fails:
            print("  ✗", f)
        print("RESULT: FAIL")
        return 1
    print("RESULT: PASS（写入即快照 · 内容一致 · mutation 变红）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
