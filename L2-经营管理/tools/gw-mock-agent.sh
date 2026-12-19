#!/usr/bin/env bash
# Mock cursor-agent for gateway adversarial tests.
# Emits stream-json on STDOUT (like cursor-agent) and records the exact prompt
# it received to $MOCK_LOG so the harness can assert what the gateway sent.
set -u
LOG="${MOCK_LOG:-/tmp/gw-mock.log}"
args=("$@")
prompt="${args[-1]}"
resume=""
model=""
for i in "${!args[@]}"; do
  if [ "${args[$i]}" = "--resume" ]; then resume="${args[$((i+1))]}"; fi
  if [ "${args[$i]}" = "--model" ]; then model="${args[$((i+1))]}"; fi
done
chat="${resume:-mockchat-$RANDOM}"
printf '{"type":"system","subtype":"init","session_id":"%s"}\n' "$chat"
printf '{"type":"assistant","message":{"content":[{"type":"text","text":"PROMPT_BEGIN[%s]PROMPT_END"}]}}\n' "$prompt"
printf '{"type":"result","subtype":"success","result":"PROMPT_BEGIN[%s]PROMPT_END","usage":{"inputTokens":120,"outputTokens":7,"totalTokens":127}}\n' "$prompt"
printf 'spawn|resume=%s|model=%s|promptlen=%s\n' "$resume" "$model" "${#prompt}" >> "$LOG"
printf 'PROMPT_BEGIN[%s]PROMPT_END\n' "$prompt" >> "${MOCK_PROMPT_FILE:-/tmp/gw-adv-prompts.txt}"
exit 0
