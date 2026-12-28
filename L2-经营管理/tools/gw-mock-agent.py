#!/usr/bin/env python3
"""Mock cursor-agent for gateway adversarial tests.

Emits stream-json on stdout like cursor-agent, and records the exact prompt the
gateway handed it to MOCK_PROMPT_FILE so the harness can assert what was sent.
"""
import json, os, random, sys

args = sys.argv[1:]
prompt = args[-1] if args else ""
resume = ""
model = ""
for i, a in enumerate(args):
    if a == "--resume" and i + 1 < len(args): resume = args[i + 1]
    if a == "--model" and i + 1 < len(args): model = args[i + 1]

chat = resume or f"mockchat-{random.randint(1000, 99999)}"
echo = f"PROMPT_BEGIN[{prompt}]PROMPT_END"

print(json.dumps({"type": "system", "subtype": "init", "session_id": chat}))
print(json.dumps({"type": "assistant", "message": {"content": [{"type": "text", "text": echo}]}}))
print(json.dumps({"type": "result", "subtype": "success", "result": echo,
                  "usage": {"inputTokens": 120, "outputTokens": 7, "totalTokens": 127}}))

log = os.environ.get("MOCK_LOG", "/tmp/gw-mock.log")
pf = os.environ.get("MOCK_PROMPT_FILE", "/tmp/gw-adv-prompts.txt")
with open(log, "a") as f:
    f.write(f"spawn|resume={resume}|model={model}|promptlen={len(prompt)}\n")
with open(pf, "a") as f:
    f.write(json.dumps({"prompt": prompt, "resume": resume, "model": model}) + "\n")
