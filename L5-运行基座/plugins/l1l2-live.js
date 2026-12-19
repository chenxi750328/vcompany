/**
 * l1l2-live —— L1 身份 + L2 职权/项目附加 的动态注入
 *
 * 总裁 2026-11-02 令：「接着做 L1 L2 动态生效功能」。
 *
 * 与静态 persona 的区别：
 *   persona 里的 L1~L4 是生成时灌进去的快照，改 L1/L2 文件要重新生成 + 重启；
 *   本插件在**每次组装 system prompt 时**现读文件，改文件 → 下一次请求即生效。
 *
 * 真源（全部只读）：
 *   L1：/home/cx/dptest/data/<ag>/AGENTS.md（缺则回落 /home/cx/vcompany/data/<ag>/AGENTS.md）
 *   L2 基线：/home/cx/vcompany/docs/04-ops/roles/<岗位>.md
 *   L2 项目附加：/home/cx/dptest/config/roles/<岗位>.md
 *   编制：/home/cx/dptest/reports/smartag-roster.json（取 extent 的 orgRole/seat）
 *   会话 role 多值化：/home/cx/dptest/config/agnet/clones.json（clones[].session_roles）
 *
 * 约束：
 *   - text 传函数：DSH systemPrompt.section 支持 `text: (context) => string`
 *   - 同步读 + (mtime,size) 缓存；未变更零成本
 *   - 总长度硬上限（默认 3600 字符），超出截断并标注
 *   - 任何异常返回空串，绝不阻断 prompt 组装
 */
import fs from 'node:fs';
import path from 'node:path';

const name = 'l1l2-live';
const inject = ['systemPrompt'];

const ROSTER = '/home/cx/dptest/reports/smartag-roster.json';
const CLONES = '/home/cx/dptest/config/agnet/clones.json';
const L1_DIRS = ['/home/cx/dptest/data', '/home/cx/vcompany/data'];
const ROLE_DOC_DIR = '/home/cx/vcompany/docs/04-ops/roles';
const OVERLAY_DIR = '/home/cx/dptest/config/roles';
const RULES_FILE = '/home/cx/dptest/config/rules/ag-rules.md';
const LOG = '/home/cx/dptest/reports/l1l2-live.log';
const DUMP_DIR = '/home/cx/dptest/reports/l1l2-inject';  // 每 AG 实际注入的文本（可核对，不是"文件里有"）
const MAX_CHARS = 3600;

const ROLE_FILE = {
  arch: '架构师.md', syseng: '系统工程师.md', req: '系统工程师.md', dev: '开发.md',
  test: '测试.md', qa: 'QA.md', audit: 'QA.md', ccb: 'CCB.md', ccb_chair: 'CCB.md',
  pl: 'PL.md', po: 'PO.md', pm_po: 'PO.md', vp: '副总裁.md', market: '市场.md',
  ops: '环境维护.md', probe: '运维探针.md', general: '执行器.md', other: '执行器.md',
};

const cache = new Map();

function slog(line) {
  try {
    fs.mkdirSync(path.dirname(LOG), { recursive: true });
    fs.appendFileSync(LOG, `[${new Date().toISOString()}] ${line}\n`);
  } catch {}
}

function readHead(file, maxChars) {
  try {
    const st = fs.statSync(file);
    const text = fs.readFileSync(file, 'utf8');
    return { text: text.length > maxChars ? text.slice(0, maxChars) + `\n…（已截断，完整见原文件）` : text, sig: `${st.mtimeMs}:${st.size}` };
  } catch {
    return null;
  }
}

function seatOf(roster, ag) {
  const row = (roster.agents || []).find((x) => x.ag === ag);
  return row ? row.orgRole || row.rosterSeat || '' : '';
}

/**
 * 会话级 role 多值化（TSK-DEL-0339 · 总裁 2026-11-17 裁 A，提案 TSK-DEC-20261205）
 *
 * 口径：
 *   - 有 session_roles → 只认它（⊆ roles_allowed 的才算；越界的丢弃并落日志，闸门侧 identity-gate.py 会拒）
 *   - 无 session_roles → 回退原口径（roster orgRole），行为与改前完全一致
 *   - 多 role 渲染取【并集】：各 role 的 L2 基线/项目附加依次拼接，去重
 *     （红线同理取并集不是交集——见 tools/identity-gate.py 的 ROLE_REDLINES 注释 3）
 */
function cloneOf(sessionId) {
  try {
    const cl = JSON.parse(fs.readFileSync(CLONES, 'utf8'));
    return (cl.clones || []).find((x) => x.sid_current === sessionId || x.session_id === sessionId) || null;
  } catch {
    return null;
  }
}

function sessionRoles(sessionId) {
  try {
    const c = cloneOf(sessionId);
    if (!c) return null;
    const sess = c.session_roles;
    if (!Array.isArray(sess) || !sess.length) return null; // 存量 clone → 回退
    const allowed = Array.isArray(c.roles_allowed) ? c.roles_allowed : [];
    const bad = sess.filter((r) => !allowed.includes(r));
    if (bad.length) slog(`session_roles 越界 clone=${c.clone_id} bad=${bad.join(',')} allowed=${allowed.join(',')}`);
    return sess.filter((r) => allowed.includes(r) && ROLE_FILE[r]);
  } catch {
    return null;
  }
}

function render(ag, sessionId) {
  let roster;
  try {
    roster = JSON.parse(fs.readFileSync(ROSTER, 'utf8'));
  } catch {
    roster = { agents: [] };
  }
  const seat = seatOf(roster, ag);

  // role 文件集合（并集）：session_roles 优先，缺省回退 roster orgRole
  const roles = sessionRoles(sessionId);
  const roleFiles = roles && roles.length
    ? [...new Set(roles.map((r) => ROLE_FILE[r]).filter(Boolean))]
    : [ROLE_FILE[seat]].filter(Boolean);

  const clone = cloneOf(sessionId);
  const parts = [];
  let sig = `${seat}|${roleFiles.join(',')}`;

  // L2 分身身份（2026-11-21 补：此前只按 role 选岗位文档，分身行缺席 ⇒ 静态 persona 里的席位画像成为唯一"身份"）
  if (clone) {
    const cr = Array.isArray(clone.session_roles) && clone.session_roles.length
      ? clone.session_roles
      : (Array.isArray(clone.roles_allowed) ? clone.roles_allowed : []);
    sig += `|CLONE:${clone.clone_id}:${cr.join(',')}:${(clone.scope || []).join(',')}`;
    parts.push([
      `【L2 分身 · 真源 config/agnet/clones.json（本会话 sid=${sessionId || '-'}）】`,
      `分身：${clone.clone_id}（${clone.role || '?'}）｜台账 actor：${clone.ledger_actor || '?'}｜type：${clone.type || '?'}`,
      `称呼：${clone.dsh_title || ('陈小九-' + clone.clone_id)}（会话标题口径；对外自称、回执署名一律用这个。席位只是组织归属，**职务一律以本行「分身」role 为准**）`,
      `roles：${cr.join(',') || '-'}（session_roles ⊆ roles_allowed=${(clone.roles_allowed || []).join(',') || '-'}；多 role 红线取并集）`,
      `scope：${(clone.scope || []).join(',') || '-'}｜can_self_verdict：${String(clone.can_self_verdict)}`,
      `后端：${clone.backend_policy || '-'}`,
      `注意：上方静态 persona 是席位级画像（组织归属 + 职级），**本分身职务以本段 role 为准**；两者冲突时以 clones.json + identity-gate.py 为准。`,
    ].join('\n'));
  }

  // L1
  let l1 = null;
  for (const dir of L1_DIRS) {
    for (const f of [`${dir}/${ag}/AGENTS.md`, `${dir}/${ag}/GEMINI.md`]) {
      l1 = readHead(f, 800);
      if (l1) { sig += `|L1:${f}:${l1.sig}`; parts.push(`【L1 身份 · 真源 ${f}】\n${l1.text.trim()}`); break; }
    }
    if (l1) break;
  }
  if (!l1) parts.push(`【L1 身份】（未找到 data/${ag}/AGENTS.md 或 vcompany 同名文件）`);

  // L2 基线（多 role 取并集，每个 role 只取前 400 字，避免挤占）
  for (const roleFile of roleFiles) {
    const base = readHead(path.join(ROLE_DOC_DIR, roleFile), 600);
    if (base) {
      sig += `|L2:${roleFile}:${base.sig}`;
      parts.push(`【L2 岗位基线 · vcompany docs/04-ops/roles/${roleFile}】\n${base.text.trim()}`);
    }
  }

  // L2 项目附加（有内容才注入；骨架含「待填」视为空）
  for (const roleFile of roleFiles) {
    let ovFull = null;
    try {
      ovFull = fs.readFileSync(path.join(OVERLAY_DIR, roleFile), 'utf8');
    } catch {}
    const ov = readHead(path.join(OVERLAY_DIR, roleFile), 400);
    if (ov && ovFull && !ovFull.includes('（待填）')) {
      sig += `|OV:${roleFile}:${ov.sig}`;
      parts.push(`【L2 项目附加 · config/roles/${roleFile}】\n${ov.text.trim()}`);
    }
  }

  // 通用规则（动态）：改 config/rules/ag-rules.md → 下一请求生效
  const rules = readHead(RULES_FILE, 2400);
  if (rules) {
    sig += `|R:${rules.sig}`;
    parts.push(`【通用规则 · 真源 config/rules/ag-rules.md】\n${rules.text.trim()}`);
  }

  let out = parts.join('\n\n');
  if (out.length > MAX_CHARS) out = out.slice(0, MAX_CHARS) + '\n…（超出上限已截断）';
  return { text: out, sig };
}

function renderCached(ag, sessionId) {
  const { text, sig } = render(ag, sessionId);
  const key = `${ag}|${sessionId || ''}`;
  try {  // 落盘：供 "上下文看板" 与人工核对，证明注入的不是文件而是这段文本
    fs.mkdirSync(DUMP_DIR, { recursive: true });
    const f = `${DUMP_DIR}/${ag}${sessionId ? '.' + sessionId : ''}.txt`;
    fs.writeFileSync(f, `${text}\n\n---\nag=${ag} session=${sessionId || '-'} chars=${text.length} at=${new Date().toISOString()}\n`);
  } catch {}
  const hit = cache.get(key);
  if (hit && hit.sig === sig) return hit.text;
  cache.set(key, { sig, text });
  if (hit) slog(`refreshed ag=${ag} session=${sessionId || '-'} chars=${text.length}`);
  return text;
}

function lookupAg(sessionId) {
  if (typeof sessionId !== 'string' || !sessionId) return null; // 匿名会话不得被误判成某个分身
  // ① 派单路由表（一席一会话，老口径）
  try {
    const bySid = JSON.parse(fs.readFileSync('/home/cx/dptest/config/dispatch/roster.json', 'utf8')).ags || [];
    const hit = bySid.find((a) => a.session_id === sessionId);
    if (hit) return hit.id;
  } catch {}
  // ② 分身表兜底（2026-11-21 修：dispatch roster 一个席位只登记一个 session_id，
  //    分身会话不在表里 ⇒ 之前 DP 会话 lookupAg 返回 null，整段 L1/L2 动态注入为 0 字符，
  //    于是"身份"只剩 preset 里的静态席位画像 ⇒ 分身把自己当成 main/VP）
  try {
    const cl = JSON.parse(fs.readFileSync(CLONES, 'utf8'));
    for (const c of cl.clones || []) {
      const sids = [c.sid_current, c.session_id, ...(c.sid_history || []).map((h) => h && h.sid)]
        .filter((x) => typeof x === 'string' && x);
      if (sids.includes(sessionId)) return c.parent_ag || c.seat || cl.parent_ag || null;
    }
  } catch {}
  return null;
}

function apply(ctx) {
  ctx.effect(
    () =>
      ctx.systemPrompt.section({
        name: 'persona:l1l2-live',
        order: 2,
        text: (context) => {
          try {
            const sessionId = context?.agent?.id;
            const ag = lookupAg(sessionId);
            return ag ? renderCached(ag, sessionId) : '';
          } catch (error) {
            slog(`section failed: ${String(error)}`);
            return '';
          }
        },
      }),
    'l1l2-live.section()',
  );
  slog('插件已加载（L1/L2 动态注入，上限 3600 字符）');
}

export { apply, inject, name, render };
