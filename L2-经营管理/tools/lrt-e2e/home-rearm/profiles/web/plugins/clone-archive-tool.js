/**
 * clone-archive-tool —— 用 DSH 原生归档接口归档/恢复分身会话
 *
 * 背景：2026-10-10 总裁裁定「野分身归档」。上一版 tools/clone-archive.py 直接搬
 * 会话目录，绕过了 DSH 的归档语义（索引仍列出会话、点开打不开）。本插件走
 * Host 的 ctx.workspaceController.archiveSession(sessionId, { stopActivity })，
 * 与侧栏「视图选项 → 全部对话（显示已归档）」同一套语义，可恢复、可审计。
 *
 * 复算：DSH 侧栏「视图选项」筛选；台账 reports/clone-archive-ledger.jsonl
 */
import fs from "node:fs";
import { defineTool } from "@deepseek-ai/dsh-tools";

const name = "clone-archive-tool";
const inject = ["tools", "workspaceController"];
const LEDGER = "/home/cx/dptest/reports/clone-archive-ledger.jsonl";

function journal(event, data) {
  try {
    fs.appendFileSync(LEDGER, JSON.stringify({ ts: Date.now(), event, ...data }) + "\n");
  } catch { /* 审计失败不影响主流程 */ }
}

function norm(sid) {
  return String(sid || "").trim();
}

function apply(ctx, config = {}) {
  const raw = ctx.logger && ctx.logger(name);
  const log = (m) => {
    if (typeof raw === "function") raw(m);
    else if (raw && typeof raw.info === "function") raw.info(m);
  };
  const wc = ctx.workspaceController;
  if (!wc) {
    log("clone-archive-tool: ctx.workspaceController 不可用，工具不注册");
    journal("load-failed", { reason: "no workspaceController" });
    return;
  }

  defineTool({
    name: "clone_archive",
    description:
      "通过 DSH 原生接口归档（或恢复）一个会话。会话有运行中的工作时需 stop_activity=true，" +
      "否则 DSH 返回 workspace/session-active。归档后会话在侧栏默认筛选掉，可恢复。",
    parameters: {
      session_id: { type: "string", required: true, description: "会话 id（可带 session- 前缀）" },
      stop_activity: { type: "boolean", description: "先停止运行中的 turn/subagent/job/schedule" },
      unarchive: { type: "boolean", description: "true 则恢复（取消归档）" },
      reason: { type: "string", description: "归档原因，写入台账" },
    },
    output: {
      schema: { type: "json" },
      render: (_args, value) => [{ type: "text", text: JSON.stringify(value, null, 1).slice(0, 3000) }],
    },
    execute: async (args) => {
      const sid = norm(args.session_id);
      if (!sid) return { ok: false, error: "session_id 为空" };
      try {
        const res = args.unarchive
          ? await wc.unarchiveSession(sid)
          : await wc.archiveSession(sid, { stopActivity: !!args.stop_activity });
        journal(args.unarchive ? "unarchive" : "archive", {
          session_id: sid, ok: true, reason: args.reason || "", clone: args.clone_id || null,
        });
        return { ok: true, session_id: sid, action: args.unarchive ? "unarchive" : "archive", result: res };
      } catch (e) {
        journal(args.unarchive ? "unarchive" : "archive", {
          session_id: sid, ok: false, error: String(e && e.message ? e.message : e), reason: args.reason || "",
        });
        return { ok: false, session_id: sid, error: String(e && e.message ? e.message : e) };
      }
    },
  });

  log("clone-archive-tool loaded (原生 archiveSession/unarchiveSession)");
  journal("load", { ok: true });

  // 自检：DSH_ARCHIVE_SELFTEST=<sid> 时走原生归档接口，结果写台账（验证环境用）
  const selfTest = process.env.DSH_ARCHIVE_SELFTEST;
  if (selfTest) {
    const sid = norm(selfTest);
    const errors = [];
    const attempts = [
      ["object", () => wc.archiveSession({ sessionId: sid, stopActivity: true })],
      ["positional", () => wc.archiveSession(sid, { stopActivity: true })],
    ];
    for (const [label, f] of attempts) {
      try {
        const r = f();
        Promise.resolve(r).then((v) => journal("selftest", { session_id: sid, ok: true, via: label, result: v }))
          .catch((e) => journal("selftest", { session_id: sid, ok: false, via: label, error: String(e && e.message ? e.message : e) }));
        break;
      } catch (e) {
        errors.push({ via: label, error: String(e && e.message ? e.message : e) });
      }
    }
    if (errors.length === attempts.length) journal("selftest", { session_id: sid, ok: false, errors });
  }
}

export { apply, inject, name };
