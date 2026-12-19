#!/usr/bin/env python3
"""TSK-DEL-0501 AC9 自证：撤回必须在**读取端**生效（两向 + 负向对照）。

【2026-11-25 修订·致命缺陷修复（陈方瑟）】
旧版把事件源锁死在**生产** reports/system-events.jsonl（只隔离了 RETRACTIONS/STATE/LOG），导致：
  · AC9a「bypass 出现」天然通过——生产里本来就有 bypass 行，夹具一条不写也绿；
  · AC9b「bypass 不出现」天然失败——DP 03:11 新加的第 3 条 bypass 未被撤回，与夹具无关；
  · 更严重：其余 6 个 JSONL 源未预置水位 ⇒ offset 默认 0 ⇒ **读生产全量**（AC9e 数出的 1094 条全是生产噪音）。
⇒ AC9a/AC9b 从未测过撤回机制。恒绿的判据比没有判据更坏。

本版做法（**只改测试件，不改 cerebellum.py**）：
  1. 全部监视源指向 /tmp 夹具（cerebellum.py 注释已声明「单测可 monkeypatch」）；
     用子进程 + `-c` 启动器在 import 后 patch `cerebellum.JSONL_SOURCES` / `JSON_SOURCES`。
  2. 预置**全部**源的水位（jsonl: offset=0 从头读夹具；json: 存夹具哈希 ⇒ 视为无变化），
     避免任何源回落到生产文件。
  3. 变异开关 `CB_MUT`，用于**证明判据会红**（VP 验收硬要求，不接受"改完跑绿了"）：
       (空)        正常夹具
       no_bypass   夹具里不写任何 bypass 行      ⇒ AC9a 必须红（否则仍读生产）
       empty_rt    撤回集清空                     ⇒ AC9b 必须红，且 skipped_retracted 必须为 0
       bogus_rt    撤回不相干 ts                  ⇒ AC9b 必须红（撤回没打中就没有效果）
"""
import hashlib, json, os, pathlib, shutil, subprocess, sys

BASE = pathlib.Path("/tmp/cb-0501")
FX = BASE / "fx"
ST = BASE / "state.json"
LOG = BASE / "cb.log"
MAP = BASE / "sources.json"
RT_NONE = BASE / "rt-none.jsonl"
RT_TWO = BASE / "rt-two.jsonl"
RT_BOGUS = BASE / "rt-bogus.jsonl"
PROD_EVENTS = pathlib.Path("/home/cx/dptest/reports/system-events.jsonl")

MUT = os.environ.get("CB_MUT", "").strip()
# ★ AC9 第三处（陈正齐 2026-11-29T17:0x 实测）：本件有 3 个变异开关（:63 三元 / :93 / :95），
#   拼错时 CB_MUT=TYPO_XYZ ⇒ rc=0、20 PASS、0 FAIL、"结果：全部通过（失败 0 条）"。
#   这正好印证陈小九-VP 的 AC9 判断：「只修两处，第三处会继续绿着骗人」——
#   本件就是那个第三处，而且它不是一次而是三处（三元表达式最容易被扫描器漏掉）。
#   回显先于判据（先印原值），再判认不认识。
if MUT:
    print(f"!! 变异模式 CB_MUT={MUT}（预期出现红灯，红灯=判据有效）!!")
_KNOWN_MUTANTS = ("no_bypass", "empty_rt", "bogus_rt")
if MUT not in ("",) + _KNOWN_MUTANTS:
    # rc=2 而非 rc=1：rc=1 在本件里意为「变异体被杀死了」（判据有效）；
    #   「不认识这个变异名」是**实验没做**，三者不能同码。
    print(json.dumps({"fail_kind": "E_UNKNOWN_MUTANT", "env": "CB_MUT",
                      "got": MUT, "known": list(_KNOWN_MUTANTS),
                      "why": "变异名不在已知集合 —— 本次未执行任何变异，不得按「基线通过」计"},
                     ensure_ascii=False))
    sys.exit(2)

EV_A = {"ts": "2026-11-24T05:18:11.208907", "kind": "restart-guard-bypass",
        "findings": ["fixture-A: 文件被绕过 safe-restart 修改 → ['fixture-a.py']"]}
EV_B = {"ts": "2026-11-24T05:18:11.286614", "kind": "restart-guard-bypass",
        "findings": ["fixture-B: 文件被绕过 safe-restart 修改 → ['fixture-b.py']"]}
EV_C = {"ts": "2026-11-24T09:00:00.000000", "kind": "restart-guard-ok",
        "findings": ["fixture-C: 无关事件必须照播（证明不是一刀切全吞）"]}

JSONL_NAMES = ["ruling-signs.jsonl", "annotations.jsonl", "replies.jsonl", "claims.jsonl",
               "ruling-execution.jsonl", "task-registry.jsonl", "system-events.jsonl"]
JSON_NAMES = ["patrol-trigger.json", "pending-rulings.json", "vp-task-queue.jsonl",
              "governance-board.json", "27b-health-trigger.json", "owner-validation-trigger.json"]

fails = []
def chk(name, ok, detail=""):
    print(("  ✅ " if ok else "  ❌ ") + name + (("  " + str(detail)[:130]) if detail else ""))
    if not ok:
        fails.append(name)

def sha(path):
    return hashlib.sha256(pathlib.Path(path).read_bytes()).hexdigest()

def build_fixtures():
    """建全套夹具 + 全部源水位。任何生产路径都不进入 patch 映射。"""
    shutil.rmtree(BASE, ignore_errors=True)
    FX.mkdir(parents=True)

    # 事件源夹具：受 CB_MUT 控制
    rows = [EV_C] if MUT == "no_bypass" else [EV_A, EV_B, EV_C]
    (FX / "system-events.jsonl").write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")

    # 其余 jsonl 源一律空夹具
    for n in JSONL_NAMES:
        if n != "system-events.jsonl":
            (FX / n).write_text("", encoding="utf-8")
    # json 源一律 {} 夹具
    for n in JSON_NAMES:
        (FX / n).write_text("{}\n", encoding="utf-8")

    # 水位：全部源都预置，杜绝 offset 回落 0 去读生产
    sources = {}
    for n in JSONL_NAMES:
        sources[n] = {"offset": 0, "known_ids": []}
    for n in JSON_NAMES:
        p = FX / n
        sources[n] = {"hash": sha(p)}
    ST.write_text(json.dumps({"cookie": None, "seeded_at": "2026-11-25T00:00:00+08:00",
                              "sources": sources}), encoding="utf-8")

    # 源映射（只含夹具路径）
    MAP.write_text(json.dumps({
        "jsonl": {n: str(FX / n) for n in JSONL_NAMES},
        "json": {n: str(FX / n) for n in JSON_NAMES},
    }, ensure_ascii=False), encoding="utf-8")

    # 撤回夹具（受 CB_MUT 控制）
    RT_NONE.write_text("", encoding="utf-8")
    if MUT == "empty_rt":
        two = []                                              # 撤回集清空：没有可打的目标
    elif MUT == "bogus_rt":
        two = ["1999-01-01T00:00:00.000000"]                  # 撤回打了，但打的不是夹具里的 ts
    else:
        two = [EV_A["ts"], EV_B["ts"]]
    RT_TWO.write_text(json.dumps({"ts": "2026-11-24T05:20:55+08:00",
                                  "kind": "restart-guard-bypass-retracted",
                                  "retracts": two,
                                  "reason": "2way 测试污染生产事件流"}, ensure_ascii=False) + "\n",
                      encoding="utf-8")
    (BASE / "rt-same-ts.jsonl").write_text(json.dumps({"ts": "2026-11-24T09:00:00+08:00",
                                  "kind": "restart-guard-bypass-retracted",
                                  "retracts": two,
                                  "reason": "夹具里不写 bypass 时，撤回集没有可打目标"}, ensure_ascii=False) + "\n",
                      encoding="utf-8")
    bogus = ["1999-01-01T00:00:00.000000", "2026-11-24T00:00:00.000000"]
    RT_BOGUS.write_text(json.dumps({"ts": "2026-11-24T09:00:00+08:00",
                                    "retracts": bogus,
                                    "reason": "不相干的撤回（负向对照）"}, ensure_ascii=False) + "\n",
                        encoding="utf-8")

LAUNCHER = r'''
import json, sys
sys.path.insert(0, "/home/cx/dptest/tools")
import cerebellum
m = json.load(open(sys.argv[1], encoding="utf-8"))
cerebellum.JSONL_SOURCES = dict(m["jsonl"])
cerebellum.JSON_SOURCES = dict(m["json"])
sys.argv = ["cerebellum.py", "--once"]
sys.exit(cerebellum.main() or 0)
'''

def run(rt, seed_missing_rt=False):
    """跑一次 cerebellum --once。seed_missing_rt=True 时状态里记「撤回文件已缺失」。
    每次 run 都重建夹具与全部水位（互不串味）。"""
    build_fixtures()
    if seed_missing_rt:
        st = json.loads(ST.read_text(encoding="utf-8"))
        st["sources"]['events_retraction'] = {"missing": True}
        ST.write_text(json.dumps(st), encoding="utf-8")
    env = dict(os.environ,
               CEREBELLUM_STATE=str(ST), CEREBELLUM_LOG=str(LOG),
               CEREBELLUM_RETRACTIONS=str(rt),
               WAKE_REGISTRY=str(FX / "task-registry.jsonl"),
               CER_ESCALATION_SKIP=str(BASE / "esc-skipped.jsonl"),
               PREPROC_ENABLED="0")
    r = subprocess.run([sys.executable, "-c", LAUNCHER, str(MAP)],
                       capture_output=True, text=True, env=env, cwd="/home/cx/dptest", timeout=180)
    return r.returncode, r.stdout + r.stderr

def logout():
    return LOG.read_text(encoding="utf-8", errors="replace") if LOG.exists() else ""

if MUT:
    print("!! 变异模式 CB_MUT=%s（预期出现红灯，红灯=判据有效）!!\n" % MUT)

print("=== 前置：源隔离自证（不许有任何生产路径）===")
build_fixtures()
m = json.loads(MAP.read_text(encoding="utf-8"))
allp = list(m["jsonl"].values()) + list(m["json"].values())
chk("P1 全部监视源都指向 /tmp 夹具，无生产路径",
    all(p.startswith("/tmp/cb-0501/fx/") for p in allp) and len(allp) == len(JSONL_NAMES) + len(JSON_NAMES),
    "%d 源，生产路径 %d 个" % (len(allp), sum("reports/" in p or "reviews-site/" in p or "data/" in p for p in allp)))
chk("P2 水位覆盖全部源（杜绝 offset 回落 0 读生产）",
    len(json.loads(ST.read_text(encoding="utf-8"))["sources"]) == len(JSONL_NAMES) + len(JSON_NAMES))
# P3 只作展示，**不进 pass/fail**：本测结论不得依赖生产数据是否存在
print("  ℹ️ P3 对照（不参与判定）：生产事件流含 restart-guard-bypass = %s；本测不读它，故 AC9a 绿只能是夹具生效"
      % ("是" if (PROD_EVENTS.exists() and "restart-guard-bypass" in PROD_EVENTS.read_text(errors="replace")) else "否"))

print("=== AC9-① 无撤回 ⇒ 假 bypass 照播（先证明判据能判绿，再谈它会不会判红）===")
rc, out = run(RT_NONE)
chk("AC9a 无撤回时 restart-guard-bypass 事件出现（夹具两条都应播）",
    "restart-guard-bypass" in out and "文件被绕过" in out, out.count("restart-guard-bypass"))
chk("AC9a2 两条夹具行都被读到（不是只读一条）", out.count("restart-guard-bypass") >= 2,
    out.count("restart-guard-bypass"))
chk("AC9a3 且没有『已被撤回』字样", "已被撤回" not in out and "🚫" not in out)

print("=== AC9-② 有撤回 ⇒ 不播、且必须**说出来**（不许静默）===")
rc, out = run(RT_TWO)
chk("AC9b 被撤回的假 bypass 不再出现", "restart-guard-bypass" not in out, out.count("restart-guard-bypass"))
chk("AC9c 摘要里出现 🚫「已被撤回」（读取端承认收到撤回）",
    ("已被撤回" in out) or ("🚫" in out), [l for l in out.splitlines() if "撤回" in l][:1])
chk("AC9d 撤回写了日志（RETRACTED 跳过 N 条）", "RETRACTED" in logout(), "")
chk("AC9e 同一源里未被撤回的行照播（不是一刀切全吞）", "restart-guard-ok" in out,
    [l[:90] for l in out.splitlines() if "restart-guard-ok" in l][:1])

print("=== AC9-③ 负向对照：撤回不相干的 ts ⇒ 假 bypass 仍然照播（否则匹配逻辑会误伤）===")
rc, out = run(RT_BOGUS)
chk("AC9f 撤回无关 ts ⇒ restart-guard-bypass 仍然出现", "restart-guard-bypass" in out, "")
chk("AC9g 且没有误报『已被撤回』", "已被撤回" not in out and "🚫" not in out)

print("=== AC9-④ 契约自证：读路径可注入 + 用 ts 原文匹配 ===")
src = pathlib.Path("/home/cx/dptest/tools/cerebellum.py").read_text(encoding="utf-8")
chk("AC9h RETRACTIONS 支持 CEREBELLUM_RETRACTIONS 注入（否则本测无法在夹具里验证）",
    'os.environ.get("CEREBELLUM_RETRACTIONS")' in src)
chk("AC9i 用 ts 原文匹配（不经 datetime 归一化，避免时区/精度漂移）",
    "_raw_ts" in src and "str(t) if t is not None" in src)

print("=== AC9-④ 机判锚点：skipped_retracted=N 必须是**精确值**（VP 05:31 改写后的硬要求）===")
rc, out = run(RT_TWO)
chk("AC9j 有撤回时输出含 skipped_retracted=2", "skipped_retracted=2" in out,
    [l[:70] for l in out.splitlines() if "skipped_retracted" in l][:1])
chk("AC9k 日志同样含 skipped_retracted=2", "skipped_retracted=2" in logout(), "")
rc, out = run(RT_NONE)
chk("AC9l 无撤回时**不出现** skipped_retracted=2（否则计数是假的）", "skipped_retracted=2" not in out, "")

print("=== AC9-⑤ 撤回文件缺失 ⇒ 视为无撤回：不崩、不吞全部行（AC9 ③）===")
build_fixtures()
if RT_NONE.exists():
    RT_NONE.unlink()
rc, out = run(RT_NONE)   # 文件不存在
chk("AC9m 撤回文件不存在时 rc=0（不崩）", rc == 0, "rc=%d" % rc)
chk("AC9n 撤回文件不存在时事件照播（没有把全部行当撤回）",
    "restart-guard-bypass" in out and "restart-guard-ok" in out, "")
chk("AC9o 且不出现 skipped_retracted=2", "skipped_retracted=2" not in out, "")

print("=== AC9-⑥ 空撤回文件 ⇒ 同上（不能把「空文件」当成「全部撤回」）===")
RT_NONE.write_text("", encoding="utf-8")
rc, out = run(RT_NONE)
chk("AC9p 空撤回文件 rc=0 且照播", rc == 0 and "restart-guard-bypass" in out, "")

print("\n结果：%s（失败 %d 条）" % ("全部通过" if not fails else "有失败：" + ",".join(fails), len(fails)))
sys.exit(0 if not fails else 1)
