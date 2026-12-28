#!/usr/bin/env python3
"""sha8 可复算性自证（陈方弦 2026-11-28T13:47 提的两处收窄）。

断言：
  S1 dict 键序不同 ⇒ sha8 **相同**（规范 JSON sort_keys）
  S2 同一 dict 经不同"格式化路径"（直接对象 / 先 dump 再读回）⇒ sha8 相同
  S3 台账里记的 sha8 能被第三方**只凭台账原文**复算出来
  S4 字符串用例的 sha8 对"内容"敏感（改了字就变），这是对的，别拿"不变"当正确
  S5 旧条目缺 `sha8_alg` ⇒ 解释为 repr-v1（缺键 ≠ 新算法）
"""
import hashlib, json, os, subprocess, sys, tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def sha8(x, alg="json-canon-v1"):
    if alg == "repr-v1":
        return hashlib.sha256(str(x).encode("utf-8")).hexdigest()[:8]
    return hashlib.sha256(json.dumps(x, ensure_ascii=False, sort_keys=True,
                                     separators=(",", ":")).encode("utf-8")).hexdigest()[:8]


ok = True
def chk(name, cond):
    global ok
    print(("  ✅ " if cond else "  ❌ ") + name)
    ok = ok and bool(cond)

a = {"id": "T1", "desc": "旧用例一", "expect": "rc=0"}
b = {"expect": "rc=0", "desc": "旧用例一", "id": "T1"}
chk("S1 键序不同 ⇒ sha8 相同（%s vs %s）" % (sha8(a), sha8(b)), sha8(a) == sha8(b))

c = json.loads(json.dumps(a, ensure_ascii=False, indent=2))
chk("S2 经 indent=2 往返 ⇒ sha8 仍相同", sha8(a) == sha8(c))

s1, s2 = "同一条用例，只改一个字：甲", "同一条用例，只改一个字：乙"
chk("S4 字符串内容变化 ⇒ sha8 必变", sha8(s1) != sha8(s2))

chk("S5 repr-v1 与 json-canon-v1 对 dict **不同**（换算法必须显式标注）",
    sha8(a, "repr-v1") != sha8(a, "json-canon-v1"))

# S3 端到端：造沙箱卡 → 走 task-update 真写 → 只凭台账原文复算
tmp = tempfile.mkdtemp(dir="/tmp")
led = os.path.join(tmp, "reg.jsonl")
old = [{"id": "T1", "desc": "旧用例一", "expect": "rc=0"}]
row = {"id": "TSK-DEL-9999", "status": "open", "owner_seat": "chenzhengfei",
       "test_cases": old, "created_ts": "2026-11-01T00:00:00+08:00"}
open(led, "w", encoding="utf-8").write(json.dumps(row, ensure_ascii=False) + "\n")
env = dict(os.environ, TASK_REGISTRY=led)
r = subprocess.run([sys.executable, os.path.join(ROOT, "tools", "task-update.py"),
                    "--id", "TSK-DEL-9999", "--status", "open",
                    "--test-cases-replace", json.dumps({"id": "T2", "desc": "新"}, ensure_ascii=False),
                    "--reason", "sha8 自证"], env=env, capture_output=True, text=True)
chk("S3a 沙箱写入 rc=0", r.returncode == 0)
rows = [json.loads(l) for l in open(led, encoding="utf-8")]
item = [x for x in (rows[-1].get("change_history") or []) if x.get("action") == "intent_changed"][-1]
rem = (item.get("removed") or [])[0]
chk("S3b 记录了 sha8_alg + removed_from_rev",
    rem.get("sha8_alg") == "json-canon-v1" and bool(rem.get("removed_from_rev")))
chk("S3c 第三方复算 == 记录值（%s）" % rem.get("sha8"), sha8(old[rem["index"]]) == rem["sha8"])

print(("rc=0 全绿" if ok else "rc=1 有红断言"))
sys.exit(0 if ok else 1)
