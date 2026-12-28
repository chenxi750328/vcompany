import json, sys
import _cli
_cli.parse_args(prog="tools/extract-agentlist-text.py",
                description="extract-agentlist-text")

raw = open('/tmp/agents-page-read.json', encoding='utf-8').read()

# The CLI output embeds literal newlines inside the JSON string; fall back to a tolerant scan.
try:
    d = json.loads(raw)
    t = d['text']
except Exception:
    t = raw

i = t.find('AGENT LIST（缺口①')
if i < 0:
    print("AGENT LIST heading not found in page text")
else:
    print(t[i:i + 1200])

j = t.find('唯一席位')
if j >= 0:
    print("---count note---")
    print(t[j:j + 200])
