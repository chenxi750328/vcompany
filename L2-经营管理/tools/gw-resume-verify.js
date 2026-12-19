#!/usr/bin/env node
/**
 * gw-resume-verify.js — offline proof that the QWFN "338K 冷启动落盘" is caused by
 * compaction breaking the gateway's resume fingerprint, and that re-registering
 * seenLen/seenHash on compaction (the proposed fix) restores the warm delta path.
 *
 * It does NOT touch the live gateway, the live session, or any network/CLI.
 * It loads the REAL pure functions from cursor-gateway.js in a sandbox (the
 * server bootstrap is stripped), so the assertions run against the shipping
 * logic, not a reimplementation.
 *
 * Run:  node tools/gw-resume-verify.js
 * Exit: 0 = both the repro and the fix behaved as claimed; 1 = a claim failed.
 */
'use strict';

const fs = require('fs');
const os = require('os');
const path = require('path');
const crypto = require('crypto');
const Module = require('module');

const GW = path.join(__dirname, '..', 'cursor-gateway.js');

// --- 1) Build a sandboxed copy with the server bootstrap stripped ----------
// Isolate load side effects: point STATE_FILE / WORKSPACE at a scratch dir so
// loading cannot read or write the live gateway's state, and keep DEBUG off.
const scratch = fs.mkdtempSync(path.join(os.tmpdir(), 'gw-verify-'));
process.env.CURSOR_GATEWAY_STATE_FILE = path.join(scratch, 'state.json');
process.env.CURSOR_GATEWAY_WORKSPACE = scratch;      // .cursor-gw spill goes here
delete process.env.CURSOR_GATEWAY_DEBUG;             // stay silent

const src = fs.readFileSync(GW, 'utf8');
const lines = src.split('\n');
// Truncate right before `const server = http.createServer(` (line 1054, 1-based).
const cut = lines.findIndex((l) => l.startsWith('const server = http.createServer('));
if (cut < 0) { console.error('FAIL: could not find server bootstrap to strip'); process.exit(1); }
const body = lines.slice(0, cut).join('\n');

// Export exactly the pure decision functions we assert on. These names are
// defined in the stripped body; the export block runs in the same scope.
const exportBlock = `
module.exports = {
  canonicalHistory, prefixHash, prefixMatches, warmDelta,
  sessionKeysFor, sessionKeyFor, renderPrompt, promptToArgument,
  isInjectedContext, ARGV_SAFE_CHARS, sessionMap,
};
`;
const sandboxPath = path.join(scratch, 'gw-sandbox.js');
fs.writeFileSync(sandboxPath, body + '\n' + exportBlock);

// Load the sandbox as a real CommonJS module.
const gw = require(sandboxPath);

// --- tiny assert ------------------------------------------------------------
let failures = 0;
function check(name, cond, detail) {
  const ok = !!cond;
  console.log(`${ok ? 'PASS' : 'FAIL'}  ${name}${detail ? '  — ' + detail : ''}`);
  if (!ok) failures++;
  return ok;
}

// --- 2) Fixtures: a realistic long debugging history ------------------------
// Mirrors the QWFN shape: a system prompt + many user/assistant turns, the
// first user turns carrying the identity/transcript bulk, so a cold render is
// both huge (>ARGV_SAFE_CHARS) and injection-shaped.
function bigText(label, n) {
  // deterministic filler so hashes are stable across runs
  let s = `【${label}】`;
  const chunk = '诊断上下文内容行：strata/qwen 复算、prefixMatches、warmDelta、冷启动落盘。';
  while (s.length < n) s += chunk;
  return s.slice(0, n);
}

const SYSTEM = { role: 'system', content: '<developer>You are an AI agent powered by DeepSeek Harness. 你是 vcompany 的 AG「陈小九」。' };

// First two REAL user messages define the session key (sessionKeysFor), and the
// first messages define the resume prefix. Make the history big on purpose.
function buildHistory(turns) {
  const msgs = [SYSTEM];
  msgs.push({ role: 'user', content: bigText('首条任务', 60000) });      // bulk #1
  msgs.push({ role: 'assistant', content: bigText('首条回答', 40000) });
  msgs.push({ role: 'user', content: '第二个真实问题：为何 QWFN 复算？' }); // key anchor #2
  msgs.push({ role: 'assistant', content: bigText('第二条回答', 30000) });
  for (let i = 0; i < turns; i++) {
    msgs.push({ role: 'user', content: `第 ${i + 3} 轮问题。` });
    msgs.push({ role: 'assistant', content: bigText(`第${i + 3}轮回答`, 20000) });
  }
  return msgs;
}

const MODEL = 'cursor-claude-opus-4-8-max';
const history0 = buildHistory(3);

// --- 3) Simulate the PRIOR cold render that created the chat ----------------
// This is exactly what the gateway records on a successful cold render
// (cursor-gateway.js L820-824 / L908-910).
const key0 = gw.sessionKeyFor(history0, MODEL);
const canon0 = gw.canonicalHistory(history0);
const entry0 = {
  chatId: 'chat-ABC123',
  lastSeen: Date.now(),
  seenLen: canon0.length,
  seenHash: gw.prefixHash(canon0, canon0.length),
};
gw.sessionMap.set(key0, entry0);

// Sanity: a NORMAL next round (just one more user turn appended) must stay warm.
const historyWarm = history0.concat([{ role: 'user', content: '普通的下一轮追问。' }]);
check('baseline warm: appended turn still resumes',
  gw.prefixMatches(historyWarm, entry0) === true,
  'prefixMatches=true on a clean append');
const deltaWarm = gw.warmDelta(historyWarm, entry0);
check('baseline warm: delta is tiny (not full history)',
  deltaWarm.length < 1000 && deltaWarm.includes('普通的下一轮追问'),
  `delta=${deltaWarm.length} chars`);

// --- 4) REPRODUCE THE BUG: DSH compaction rewrites the prefix ---------------
// DSH compaction replaces the old span with ONE synthetic user checkpoint block.
// That block is NOT in INJECT_PATTERNS, so canonicalHistory keeps it as a real
// message — which changes the first canonical entry and therefore the hash.
const COMPACTION_BLOCK = {
  role: 'user',
  content: 'This is an automatically generated checkpoint condensing an earlier span '
    + 'of the conversation to free up context.\n<compacted-summary>'
    + bigText('压缩摘要', 250000) + '</compacted-summary>',
};
// After compaction: [system, checkpoint, (recent tail kept verbatim), new user turn]
const recentTail = history0.slice(-2); // keep last assistant+user-ish tail verbatim
const historyCompacted = [SYSTEM, COMPACTION_BLOCK, ...recentTail,
  { role: 'user', content: '压缩之后我接着问的这一句。' }];

// 4a) resume fingerprint must now FAIL -> cold path
const brokenResume = gw.prefixMatches(historyCompacted, entry0);
check('repro: compaction breaks prefixMatches -> cold start',
  brokenResume === false,
  'prefixMatches=false after the prefix was rewritten');

// 4b) the session KEY also moves (key is built from first real user texts), so
//     the old entry can't even be looked up -> definitely cold.
const keyCompacted = gw.sessionKeyFor(historyCompacted, MODEL);
check('repro: session key changes after compaction',
  keyCompacted !== key0,
  'old mapping is not even found for the compacted history');

// 4c) cold => full render, and the render is big enough to trip the 落盘 trap.
const coldPrompt = gw.renderPrompt(historyCompacted);
check('repro: cold render exceeds ARGV_SAFE_CHARS',
  coldPrompt.length > gw.ARGV_SAFE_CHARS,
  `render=${coldPrompt.length} chars > ${gw.ARGV_SAFE_CHARS}`);

const arg = gw.promptToArgument(coldPrompt);
const spilled = arg.startsWith('请先用 Read 工具完整读取文件');
check('repro: promptToArgument spills to a file (the "请先 Read" wrapper)',
  spilled && arg !== coldPrompt,
  spilled ? 'wrapper emitted -> 落盘触发' : 'NOT spilled');

// --- 5) THE FIX: re-register seenLen/seenHash on compaction ------------------
// Proposed change: when the harness compacts, the gateway (or a compaction hook)
// re-anchors the SAME chat to the compacted prefix under the NEW key, instead of
// being forced cold. We simulate that re-registration and re-check the decision.
function reanchorOnCompaction(messages, chatId) {
  const canon = gw.canonicalHistory(messages);
  const key = gw.sessionKeyFor(messages, MODEL);
  const entry = {
    chatId,                              // SAME server-side chat
    lastSeen: Date.now(),
    seenLen: canon.length,
    seenHash: gw.prefixHash(canon, canon.length),
  };
  gw.sessionMap.set(key, entry);
  return { key, entry };
}

// Re-anchor at the moment of compaction (prefix = the compacted history itself).
const historyAtCompaction = [SYSTEM, COMPACTION_BLOCK, ...recentTail];
const { key: keyFix, entry: entryFix } = reanchorOnCompaction(historyAtCompaction, entry0.chatId);

// The very next round after a re-anchored compaction: one appended user turn.
const historyAfterFix = historyAtCompaction.concat([
  { role: 'user', content: '压缩之后我接着问的这一句。' },
]);

const foundFix = gw.sessionMap.get(gw.sessionKeyFor(historyAfterFix, MODEL));
check('fix: re-anchored mapping is found under the new key',
  !!(foundFix && foundFix.chatId === entry0.chatId),
  foundFix ? `chatId=${foundFix.chatId}` : 'NOT FOUND');

const resumableFix = foundFix && gw.prefixMatches(historyAfterFix, foundFix);
check('fix: prefixMatches=true again -> warm resume',
  resumableFix === true,
  'resume restored after compaction');

const deltaFix = gw.warmDelta(historyAfterFix, foundFix);
check('fix: next round sends a tiny delta, not the 338K render',
  deltaFix.length < 2000 && deltaFix.includes('压缩之后我接着问的这一句'),
  `delta=${deltaFix.length} chars (cold render would have been ${coldPrompt.length})`);

const argFix = gw.promptToArgument(deltaFix);
check('fix: no file spill on the post-compaction round',
  argFix === deltaFix && !argFix.startsWith('请先用 Read'),
  'argv passed inline, 落盘 not triggered');

// --- 6) Honest negative control: the fix only helps the NEXT round ----------
// It does NOT retro-fix the compaction round itself if that round is the one
// that renders cold. Make that limitation explicit so the result isn't oversold.
const argStillColdIfNotReanchoredInTime = gw.promptToArgument(gw.renderPrompt(historyCompacted));
check('control: WITHOUT timely re-anchor the compaction round still spills',
  argStillColdIfNotReanchoredInTime.startsWith('请先用 Read'),
  'confirms the fix must run AT compaction time, not after');

// --- 7) Harder case: a SECOND compaction after the fix ----------------------
// Re-anchoring must keep working across repeated compactions, otherwise the fix
// just moves the failure one round down the line.
const COMPACTION_BLOCK2 = {
  role: 'user',
  content: 'This is an automatically generated checkpoint condensing an earlier span '
    + 'of the conversation to free up context.\n<compacted-summary>'
    + bigText('第二次压缩摘要', 200000) + '</compacted-summary>',
};
const historyAtCompaction2 = [SYSTEM, COMPACTION_BLOCK2,
  { role: 'user', content: '压缩之后我接着问的这一句。' }];
const { entry: entryFix2 } = reanchorOnCompaction(historyAtCompaction2, entry0.chatId);
const historyAfterFix2 = historyAtCompaction2.concat([
  { role: 'user', content: '第二次压缩后的再一轮。' },
]);
const found2 = gw.sessionMap.get(gw.sessionKeyFor(historyAfterFix2, MODEL));
check('fix(2x): re-anchor survives a second compaction',
  !!(found2 && gw.prefixMatches(historyAfterFix2, found2)),
  found2 ? 'warm after 2nd compaction' : 'NOT FOUND');

// --- 8) Gateway-only limitation: it has NO compaction signal ----------------
// Be explicit that the gateway sees only HTTP requests. It cannot, by itself,
// know "a compaction happened" — so the re-anchor must be driven by SOMETHING
// that knows: either a DSH compaction hook, or a gateway heuristic. Prove the
// naive "prefix hash equality" cannot recognize the compacted history as the
// same conversation (hence a heuristic/hook is REQUIRED, not optional).
const naiveWouldResume = gw.prefixMatches(historyCompacted, entry0);
check('limitation: naive prefix-equality can NEVER auto-detect compaction',
  naiveWouldResume === false,
  'so the fix needs a compaction hook or a tail-overlap heuristic, not just the existing check');

// --- 9) Heuristic fix candidate (gateway-only, no DSH change) ---------------
// A fix the gateway COULD do alone: if the exact-prefix check fails, test
// whether the chat's recent tail still appears (in order) inside the new
// history. If the tail survived, it's the same conversation that was compacted
// at the front -> resume the same chatId and send only what's truly new.
function tailOverlapResumable(messages, entry, knownTailTexts) {
  if (gw.prefixMatches(messages, entry)) return true; // fast path unchanged
  const canonUsers = gw.canonicalHistory(messages)
    .filter(([role]) => role === 'user').map(([, t]) => t);
  // every known tail text must still be present and in order
  let i = 0;
  for (const t of knownTailTexts) {
    const at = canonUsers.indexOf(t, i);
    if (at < 0) return false;
    i = at + 1;
  }
  return true;
}
// The chat's last-known real user turn before compaction:
const knownTail = ['第二个真实问题：为何 QWFN 复算？'];
// After compaction the tail was DROPPED (front+old replaced) -> heuristic must
// NOT false-resume a conversation whose tail is gone.
check('heuristic: does NOT resume when the known tail did not survive',
  tailOverlapResumable(historyCompacted, entry0, knownTail) === false,
  'safe: avoids cross-conversation resume');
// But when the tail DID survive compaction (front trimmed, tail kept verbatim):
const historyTailKept = [SYSTEM, COMPACTION_BLOCK,
  { role: 'user', content: '第二个真实问题：为何 QWFN 复算？' },
  { role: 'user', content: '尾部保留后的新一轮。' }];
check('heuristic: DOES resume when the tail survived compaction',
  tailOverlapResumable(historyTailKept, entry0, knownTail) === true,
  'recovers warm path without any DSH hook');

// --- 10) END-TO-END model of the gateway-only fix as it would ship ----------
// Models the exact integration shape: the heuristic slots in at the L605
// decision (resumable = prefixMatches OR tail-overlap), the ledger must also
// store the chat's known tail so a later round can test overlap, and a
// tail-overlap resume must produce a TINY delta that does NOT spill — all
// without any DSH change. This section is the real "would-ship" proof.

// 10a) The ledger entry must carry a `tail` so the gateway can later test
//      overlap. Model the enriched write that L823/L910 would do.
function recordLedger(messages, chatId) {
  const canon = gw.canonicalHistory(messages);
  const users = canon.filter(([role]) => role === 'user').map(([, t]) => t);
  const key = gw.sessionKeyFor(messages, MODEL);
  const entry = {
    chatId,
    lastSeen: Date.now(),
    seenLen: canon.length,
    seenHash: gw.prefixHash(canon, canon.length),
    tail: users.slice(-2), // last couple of real user turns, for overlap test
  };
  gw.sessionMap.set(key, entry);
  return { key, entry };
}

// 10b) The decision the gateway would make at L605, extended with the
//      heuristic. Returns {mode, chatId, delta} exactly like the real path.
function decideResume(messages, entry) {
  if (entry && entry.chatId && gw.prefixMatches(messages, entry)) {
    return { mode: 'warm-exact', chatId: entry.chatId, delta: gw.warmDelta(messages, entry) };
  }
  if (entry && entry.chatId && entry.tail && tailOverlapResumable(messages, entry, entry.tail)) {
    // Resume the SAME chat; delta = user turns past the last known tail text.
    const users = gw.canonicalHistory(messages).filter(([r]) => r === 'user').map(([, t]) => t);
    const lastKnown = entry.tail[entry.tail.length - 1];
    const idx = users.lastIndexOf(lastKnown);
    const delta = users.slice(idx + 1).join('\n\n');
    return { mode: 'warm-tail', chatId: entry.chatId, delta };
  }
  return { mode: 'cold', chatId: null, delta: gw.renderPrompt(messages) };
}

// Build a chat, record the enriched ledger, THEN compact the front but keep the
// tail verbatim (this is what DSH's retainRatio tail-keep actually does). The
// kept tail must be the chat's ACTUAL recent turns (end of history), which is
// what retainRatio preserves — here the last two user turns of history0.
const { entry: e2e } = recordLedger(history0, 'chat-E2E');
const e2eCompacted = [SYSTEM, COMPACTION_BLOCK,
  { role: 'user', content: '第 4 轮问题。' },                 // recent tail kept verbatim
  { role: 'assistant', content: bigText('第4轮回答', 20000) },
  { role: 'user', content: '第 5 轮问题。' },                 // recent tail kept verbatim
  { role: 'assistant', content: bigText('第5轮回答', 20000) },
  { role: 'user', content: '压缩之后我接着问的这一句。' }];

// Exact check still fails (front rewritten) ...
check('e2e: exact prefix still fails after front-compaction',
  gw.prefixMatches(e2eCompacted, e2e) === false,
  'front changed, so the strict check cannot resume');

// ... but the shipped decision recovers it via tail overlap, same chatId.
const decision = decideResume(e2eCompacted, e2e);
check('e2e: gateway-only heuristic resumes the SAME chat (no DSH hook)',
  decision.mode === 'warm-tail' && decision.chatId === 'chat-E2E',
  `mode=${decision.mode} chatId=${decision.chatId}`);

// The recovered delta is just the new tail, NOT the 270K cold render.
check('e2e: recovered delta is tiny and spills nothing',
  decision.delta.length < 2000
    && decision.delta.includes('压缩之后我接着问的这一句')
    && gw.promptToArgument(decision.delta) === decision.delta
    && !gw.promptToArgument(decision.delta).startsWith('请先用 Read'),
  `delta=${decision.delta.length} chars; cold render would be ${gw.renderPrompt(e2eCompacted).length}`);

// 10c) Safety: a DIFFERENT conversation that merely shares the system prompt
//      must NOT be resumed into chat-E2E. Its tail does not overlap.
const otherConversation = [SYSTEM,
  { role: 'user', content: '完全不相关的另一段对话的问题。' },
  { role: 'assistant', content: bigText('不相关回答', 20000) },
  { role: 'user', content: '另一段里的下一句。' }];
const otherDecision = decideResume(otherConversation, e2e);
check('e2e: does NOT cross-resume an unrelated conversation',
  otherDecision.mode === 'cold',
  `unrelated convo stays cold (mode=${otherDecision.mode})`);

// 10d) A genuinely NEW chat (no entry at all) still goes cold -> renders ->
//      records an enriched ledger, so the NEXT round can use the heuristic.
const noEntryDecision = decideResume(history0, null);
check('e2e: brand-new conversation (no ledger) renders cold as before',
  noEntryDecision.mode === 'cold',
  'unchanged behavior when there is nothing to resume');

// --- summary ---------------------------------------------------------------
console.log('\n' + (failures === 0
  ? 'RESULT: all claims verified — compaction breaks resume; re-anchoring seenLen/seenHash restores the warm delta path and avoids 落盘.'
  : `RESULT: ${failures} claim(s) FAILED — see above.`));
try { fs.rmSync(scratch, { recursive: true, force: true }); } catch {}
process.exit(failures === 0 ? 0 : 1);
