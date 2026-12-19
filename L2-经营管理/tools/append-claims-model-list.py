import json, hashlib, datetime, subprocess, sys
import _cli
_cli.parse_args(prog="tools/append-claims-model-list.py",
                description="append-claims-model-list")

BASE = "/home/cx/dptest"

def c(subject, predicate, obj, src, ev, obs):
    ts = datetime.datetime.now(datetime.timezone.utc).isoformat()
    return {
        "id": hashlib.sha1((subject + obj + ts).encode()).hexdigest()[:12],
        "subject": subject,
        "predicate": predicate,
        "rule_type": None,
        "object": obj,
        "source_line": 0,
        "source_text": src,
        "ts": ts,
        "ttl_class": "fact",
        "status": "ok",
        "evidence_cmd": ev,
        "observed": obs,
        "supersedes": None,
        "tool": "chenxiaojiu-QWFN21010",
    }

rows = [
    c(
        "fact:dsh-model-list-expanded",
        "fact",
        "DSH cursor-sdk models 从 9 条扩到 16 条",
        "~/.dsh-02/profiles/web/cordis.patch.yml",
        "subagent_models provider=cursor-sdk",
        "返回 16 条，无需重启 dsh-02-web",
    ),
    c(
        "fact:reasoning_effort-gateway-merge",
        "fact",
        "cursor-openai-gateway 将基座 model + reasoning_effort 合并为 SDK ModelSelection params",
        "src/cursor/modelCatalog.ts applyBodyReasoningEffort",
        "journalctl cursor-sdk | resolved base model plus reasoning_effort",
        "DSH 列表只保留基座 id",
    ),
    c(
        "fact:frontier-call-works",
        "fact",
        "DSH 走 cursor-sdk 调 frontier 成功",
        "subagent_model provider=cursor-sdk",
        "claude-opus-5-5 / gpt-5.5 / gemini-4-argon / muse-spark-1.3 / claude-sonnet-5",
        "全部返回正文，无模型列表拒绝",
    ),
]

# 使用 mem-claim.py 写入 claims.jsonl
for r in rows:
    # 从 claims.jsonl 解析工具
    tool_path = f"{BASE}/tools/mem-claim.py"
    if not os.path.exists(tool_path):
        print("mem-claim.py not found", file=sys.stderr)
        sys.exit(1)
    
    # 构建命令
    cmd = [
        sys.executable,
        tool_path,
        "--clone", "chenxiaojiu-QWFN21010",
        "--author", "chenxiaojiu",
        "--namespace", "ws",
        "--action", "write",
        "--payload", json.dumps(r, ensure_ascii=False),
        "--provenance", "[]",
        "--validation", "{}",
        "--signature", "sig_" + str(hash(json.dumps(r)))
    ]
    
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        print(f"mem-claim.py failed: {result.stderr}", file=sys.stderr)
        sys.exit(1)
    
print("appended", len(rows))
