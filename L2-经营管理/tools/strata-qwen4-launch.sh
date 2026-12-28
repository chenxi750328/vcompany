#!/usr/bin/env bash
# Qwen4-35B-A3B · strata-q4-lite serve 启动脚本（陈正秋 llmops）
# 真源配置：/home/cx/dptest/config/strata-qwen4-35b-a3b.json（本脚本按环境变量覆盖 PACK/CTX/KV/PORT 后展开）
# 引擎：$HOME/.local/share/strata/components/shapes/q4_lite/engine/0.1.75.1-linux-x86_64-cuda-cuda13/strata-q4-lite
#      （10/10 files[] sha256+bytes 硬校验通过；manifest schema2 / cuda13 变体 / min_driver 580.65 ≤ 610.88）
#      2026-12-06 08:0x 总裁批「同意上升」：0.1.74 → 0.1.75.1（install-file 离线包装，双目录并存可回滚）
# 模型：/mnt/wsl-models/strata-data/qwen4-35b-a3b/（SHA256SUMS 全绿；tokenizer 五件套已按官方 extract_hf 生成并 round-trip 自证）
# ⚠️ 显存：Balanced 需 ~22.6 GB，4090 24 GB 现被 QW27B 占 23.9 GiB ⇒ 必须先停 27B（用户 2026-12-05 21:39 已批）
set -euo pipefail

MD=/mnt/wsl-models/strata-data/qwen4-35b-a3b
ENG_DIR="$HOME/.local/share/strata/components/shapes/q4_lite/engine/0.1.75.1-linux-x86_64-cuda-cuda13"
EXE="$ENG_DIR/strata-q4-lite"
SERVE=/home/cx/src/Strata-0.2.27/terminal
PY="$SERVE/.venv/bin/python"
PORT=${PORT:-8123}
CTX=${CTX:-131072}                  # 128K
PACK=${PACK:-Balanced}              # Balanced 22.64 GB | Compact 11.49 GB
KV=${KV:-int8}
PARALLEL=${PARALLEL:-}              # 车道路数：空/1=单序列；N≥2 ⇒ 引擎 --parallel N --slots N（必须进 cfg["args"]，serve.server 的 CLI 收不到；总裁批 TSK-DEC-0893）
RING=${RING:-16}                    # --ring-slots：每个 slot 的 KV 环形槽（仅 PARALLEL≥2 时下发）
BGROUPS=${BGROUPS:-}                # 空/default=引擎自选 batch_groups；数字=强制分组（勿用名 GROUPS=bash 只读数组）
SLOT_DIR=${SLOT_DIR:-}              # 非空 ⇒ 开 /slots/0?action=save|restore（KV 落盘，KVlane 式换入换出）
export SPEC=${SPEC:-1}              # 默认 1（必须 export：下面的 python 用 os.environ 读，纯赋值读不到 ⇒ 静默丢 --mtp）；2026-12-06 本机 A-B 实测 K=1 比 K=2 快 6.9~13%（K=2 是二进制硬编码的次优默认）；SPEC=2 可退回，SPEC=0 关投机
# —— 照抄 PR #8097（24GB 单卡社区配方）的两条：vram-reserve 与 chunk ——
# RESERVE 依据（双证）：
#   ① 源码 engine/src/q4lite/q4_main.cpp:72 默认 640；:195 `if (!o.mtp.empty() && o.vram_reserve_mb < 1000) o.vram_reserve_mb = 1000;`
#      注释 :192-194「MTP drafter … come out of the reserve. Measured on a 12 GB RTX 3060: 640 MiB ends with
#      "spec: window graph instantiate: out of memory", 900 MiB runs.」⇒ 我们开 MTP，等于一直在用 1000。
#   ② PR #8097（24GB 3090 实机）：「the default --vram-reserve 1000 died with forward: graph instantiate: out of memory
#      near the end of a 2,000-token answer（CUDA graphs captured lazily on a full card）」；--vram-reserve 2560 稳跑。
#   ⇒ 我 2026-12-06 照抄 2560 并实测（同一条 2600 token 长答案，128K ctx，Balanced+PLE-Q4，chunk 512，单卡独占）：
#       RESERVE=1000 → 18 s，decode 170.7 tok/s，峰值 23135/24564 MiB，vram_experts 9744 / host 496，未崩
#       RESERVE=2560 → 20 s，decode 146.2 tok/s，峰值 21963/24564 MiB，vram_experts 9045 / host 1195，未崩
#   ⇒ 结论：2560 慢 14.3%，且 PR 的「1000 在 2000 token 末尾 OOM」在本机不复现。原因：PR 跑 256K 上下文
#     （KV 按 max-ctx 预分配，比我们 128K 多一倍），卡和包也不同（3090 / Ultra+PLE-Q8_0 vs 4090 / Balanced+PLE-Q4）。
#     社区配方里的数字绑定他的上下文长度，不能整段平移。默认回到 1000（= MTP 开启时源码强制的下限），
#     2560 只作「真要上 256K 上下文」时的候选，不作默认。
export RESERVE=${RESERVE:-1000}     # --vram-reserve  MiB（必须 export：内嵌 python 读 os.environ，纯赋值会静默丢）
export CHUNK=${CHUNK:-512}          # prefill 分块；PR 把 CUDA 默认 256 提到 512。本机仅 80-token 短 prompt 测过（prefill 657-780ms），
                                    # 512 的收益未在本机复现（要好 prompt 才看得出），但 PR 的 28K prompt 有 27.7s vs 69.6s 实测 ⇒ 保留
CFG_OUT=${CFG_OUT:-/tmp/strata-qwen4-35b-a3b-$PACK-$CTX.json}

[ -x "$EXE" ] || { echo "[launch] FATAL: 引擎不存在 $EXE" >&2; exit 1; }
[ -f "$MD/Qwen4-35B-A3B-$PACK.strata" ] || { echo "[launch] FATAL: 缺 $PACK.strata" >&2; exit 1; }
[ -f "$MD/tokenizer/vocab.json" ] || { echo "[launch] FATAL: tokenizer 五件套缺失（serve 会 ap.error）" >&2; exit 1; }

# 展开真源配置（只替换可调项，其余键原样保留）
"$PY" - "$CFG_OUT" "$EXE" "$MD" "$PACK" "$CTX" "$KV" "$PORT" "$ENG_DIR" <<'PY'
import json, os, sys, pathlib
out, exe, md, pack, ctx, kv, port, eng = sys.argv[1:9]
cfg = json.loads(pathlib.Path("/home/cx/dptest/config/strata-qwen4-35b-a3b.json").read_text())
cfg["exe"] = exe
cfg["lib_dirs"] = [eng]
cfg["model_name"] = f"qwen4-35b-a3b-{pack.lower()}"
cfg["port"] = int(port)
cfg["args"] = ["--model", f"{md}/Qwen4-35B-A3B-{pack}.strata",
               "--ple-gguf", f"{md}/Qwen4-35B-A3B-PLE-Q4.gguf",
               "--max-ctx", str(ctx), "--kv", kv]
# —— --vram-reserve：2026-12-06 在 24GB 卡上实测过 1000 与 2560（单 slot、~2600 token 长答案）——
#   1000 → 170.7 tok/s，驻留 95.2%，**没有 OOM**；2560 → 146.2 tok/s（-14.3%），驻留 88.3%。
#   即 PR #8097 的 OOM 在本机不可复现，2560 是拿速度换一个没出现的故障 ⇒ 默认取 1000。
# 引擎在开 MTP 时会把 1000 自己抬到 1688（日志可见），显式下发的意义只是让 argv 里看得见（可核验）。
reserve = os.environ.get("RESERVE", "").strip() or "1000"
if not reserve.isdigit():
    raise SystemExit(f"RESERVE 必须是整数（MiB），收到 {reserve!r}")
cfg["args"] += ["--vram-reserve", reserve]
# —— MTP 草稿深度 / prefill 分块（陈正秋 2026-12-06 加，用于 --spec A-B）——
# 0.2.27 的 strata 路径（serve/qwen4_kind.py:226-228）在 "--mtp" 不在 args 里时无条件追加
# mtp_engine_args()，而后者对 .strata 非 metal 硬返回 [--mtp, PATH, *STRATA_SPEC_ARGS(="--spec","2")]
# ⇒ 想自己定 K，必须把 --mtp 也写进 args（否则 serve 再追加一次 --spec 2，后者获胜）。
spec = os.environ.get("SPEC", "").strip()
if spec:
    if not spec.isdigit():
        raise SystemExit(f"SPEC 必须是整数，收到 {spec!r}")
    cfg["args"] += ["--mtp", f"{md}/Qwen4-35B-A3B-MTP.strata", "--spec", spec]
chunk = os.environ.get("CHUNK", "").strip()
if chunk:
    if not chunk.isdigit():
        raise SystemExit(f"CHUNK 必须是整数，收到 {chunk!r}")
    cfg["args"] += ["--chunk", chunk]
# —— RAM 会话缓存：本引擎开不了，设了就报错（2026-12-06 审计，实测 + 源码双证）——
# ① 产品层主动剥：terminal/serve/qwen4_kind.py:198  `if a not in qwen4_family.STRATA_SERVE_IGNORED`
#    名单见 terminal/strata_control/qwen4_family.py:266，里面就有 "--conversation-cache-mib"；
#    该处注释（:265）明说这些是 "the engine ACCEPTS AND IGNORES ... options this engine does not have yet"；
#    引擎旗标白名单 STRATA_SERVE_FLAGS（:258-259，24 键）不含它。
# ② 自动定容也算不出：conversation_cache_size.py:33 budget_mib → left = 17752-22636-4096-2560 = -11540 → None。
# ③ 实测：写进 cfg["args"] 后引擎 argv 无该键；/metrics conversation_cache.enabled=false / budget_mib=null。
# ⇒ CACHE 在这里不可能生效，显式拒绝而不是静默吞，免得以后误以为打开了。
#   详见 reports/qwen4-35b-cache-switch-audit-20261206.md
cache = os.environ.get("CACHE", "").strip()
if cache:
    raise SystemExit(
        "CACHE 无效：strata-q4-lite 0.1.75.1 把 --conversation-cache-mib 列入 STRATA_SERVE_IGNORED"
        "（strata_control/qwen4_family.py:266），serve 会静默剥离，引擎收不到 → 缓存不会开。"
        "该引擎尚未实现 RAM 会话缓存，别设 CACHE。"
        "详见 /home/cx/dptest/reports/qwen4-35b-cache-switch-audit-20261206.md"
    )
# —— 多路 128K 车道（总裁 2026-12-06 批 TSK-DEC-0893 选项 A）——
# 引擎侧真旗标是 --parallel / --slots / --ring-slots；serve.server 的 CLI 只认自己的参数，
# 车窗必须和 --mtp/--spec 一样写进 cfg["args"]，否则 serve 的启动行里根本没有它。
lanes = os.environ.get("PARALLEL", "").strip()
if lanes and lanes != "1":
    if not lanes.isdigit() or int(lanes) < 2:
        raise SystemExit(f"PARALLEL 必须是 ≥2 的整数，收到 {lanes!r}")
    ring = os.environ.get("RING", "16").strip() or "16"
    if not ring.isdigit():
        raise SystemExit(f"RING 必须是整数，收到 {ring!r}")
    cfg["args"] += ["--parallel", lanes, "--slots", lanes, "--ring-slots", ring]
pathlib.Path(out).write_text(json.dumps(cfg, indent=1, ensure_ascii=False) + "\n")
print(f"[launch] 配置展开 → {out}")
PY

echo "[launch] port=$PORT ctx=$CTX pack=$PACK kv=$KV lanes=${PARALLEL:-1} ring=${RING:-16} groups=${BGROUPS:-default} spec=${SPEC:-engine-default(2)} chunk=${CHUNK:-engine-default} reserve=${RESERVE:-1000}"
# —— 启动前环境门禁（硬闸，2026-12-07 加）——
# 之前这里只「打印一下显存」，靠人肉记得先停 27B。两次被污染的数据（27B 被 CLI 拉回来、
# 端口已被别的包装占着）说明「打印」不是门禁。现在改成 rc 闸：不干净 ⇒ 不起。
# 判据真源 tools/strata-qwen4-pregate.sh（C1 探针 / C2 常驻模型 / C3 显存 / C4 端口 + W1 时钟告警）。
# DRY_RUN 只做报告（report-only），不阻断配置展开自测。
export PORT
if [ -n "${DRY_RUN:-}" ]; then
  bash /home/cx/dptest/tools/strata-qwen4-pregate.sh --report-only || true
else
  bash /home/cx/dptest/tools/strata-qwen4-pregate.sh || {
    rc=$?
    echo "[launch] FATAL: 启动前环境门禁拒绝（pregate rc=$rc）" >&2
    exit "$rc"
  }
fi

if [ -n "${DRY_RUN:-}" ]; then
  echo "[launch] DRY_RUN=1：只展开配置不启动引擎 → $CFG_OUT"
  exit 0
fi

cd "$SERVE"
export LD_LIBRARY_PATH="$ENG_DIR:${LD_LIBRARY_PATH:-}"
EXTRA=()
if [ -n "$BGROUPS" ]; then EXTRA+=(--batch-groups "$BGROUPS"); fi
if [ -n "$SLOT_DIR" ]; then EXTRA+=(--slot-save-path "$SLOT_DIR"); fi
exec "$PY" -m serve.server --engine strata --config "$CFG_OUT" --port "$PORT" "${EXTRA[@]}"
