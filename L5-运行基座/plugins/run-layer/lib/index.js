/**
 * @vcompany/run-layer —— DSH 的 RUN 层（0 层）能力
 *
 * 总裁 2026-11-23：「session 只是 RUN 内部的实现方式……调度器调完了根本不知道 AG 是 run 完了、
 * 还是没 run 完、结果是啥、超时了还是咋的」「允许改 DSH，这就是 DSH 基础设施能力建设，
 * 以后迁移到别的 AGENT，内部也要有这个实现层」。
 *
 * 设计：本插件是唯一入口（工具），实现复用已实测的 CLI（tools/run-layer.py），
 *       单点实现、可换实现不改接口。session 文件不参与判定。
 * 判据：终态 = completed|failed|timeout|cancelled|cannot_start；缺结果 ⇒ exit 66。
 */
import { defineTool } from "@deepseek-ai/dsh-tools";
import { execFile } from "node:child_process";

const CLI = "/home/cx/dptest/tools/run-layer.py";

function run(args, timeoutMs = 300000) {
  return new Promise(resolve => {
    execFile("python3", [CLI, ...args], { timeout: timeoutMs, maxBuffer: 4 << 20 }, (err, stdout, stderr) => {
      const out = String(stdout || "").trim();
      let parsed = null;
      try { parsed = JSON.parse(out.split("\n").filter(Boolean).pop()); } catch {}
      resolve({ ok: !err, rc: err && typeof err.code === "number" ? err.code : 0, json: parsed, text: out || String(stderr || "").trim() });
    });
  });
}

const inject = ["tools"];  // cordis 硬要求：访问 ctx.tools 必须先声明（同 memory-mem0 约定）

function apply(ctx) {
  ctx.tools.register(
    defineTool({
      name: "run_start",
      description:
        "发起一次 AG 执行（RUN 层）。返回 run_id 与终态/受理状态；完成信号来自会话 running 位翻转，不读会话文件。" +
        "mode=wait 时阻塞到终态（等价 run_wait）。派单后调度器应以此为准，不得靠人工查看。",
      parameters: {
        ag: { type: "string", description: "席位名或 ag_id（如 陈正齐 / chenzhengqi）" },
        text: { type: "string", description: "给 AG 的完整指令" },
        task: { type: "string", description: "关联任务号（可选，会写进 task 头 current_run_id）" },
        sla_sec: { type: "integer", description: "SLA 秒数（按任务等级×AG 能力定，不写死）" },
        mode: { type: "string", description: "async（默认，立即返回 running）或 wait（阻塞到终态）" },
      },
      output: { schema: { type: "object", additionalProperties: true }, render: (_a, v) => [{ type: "text", text: JSON.stringify(v, null, 1) }] },
      isConcurrencySafe: () => false,
      async execute(args) {
        const cliArgs = ["start", "--ag", String(args.ag || ""), "--text", String(args.text || "")];
        if (args.task) cliArgs.push("--task", String(args.task));
        if (args.sla_sec) cliArgs.push("--sla", String(Number(args.sla_sec)));
        const r = await run(cliArgs);
        if (!r.ok || !r.json) return { ok: false, error: r.text.slice(0, 400) };
        if (String(args.mode || "async") === "wait" && r.json.run_id) {
          const w = await run(["wait", r.json.run_id, "--timeout", String(Number(args.sla_sec) || 1800)], (Number(args.sla_sec) || 1800) * 1000 + 30000);
          return { ok: true, run: r.json, final: w.json };
        }
        return { ok: true, run: r.json };
      },
    }),
    "run-layer.run_start()",
  );

  ctx.tools.register(
    defineTool({
      name: "run_wait",
      description: "等一次执行到终态。rc: 0 completed / 1 failed / 2 timeout / 3 cannot_start。终态唯一且稳定。",
      parameters: {
        run_id: { type: "string", description: "run_start 返回的 run_id" },
        timeout_sec: { type: "integer", description: "最长等待秒数（默认取该 run 的 SLA）" },
      },
      output: { schema: { type: "object", additionalProperties: true }, render: (_a, v) => [{ type: "text", text: JSON.stringify(v, null, 1) }] },
      isConcurrencySafe: () => true,
      async execute(args) {
        const r = await run(["wait", String(args.run_id), "--timeout", String(Number(args.timeout_sec) || 0)], 3600000);
        return { rc: r.rc, ...(r.json || { error: r.text.slice(0, 300) }) };
      },
    }),
    "run-layer.run_wait()",
  );

  ctx.tools.register(
    defineTool({
      name: "run_status",
      description: "查 run 表：单次执行状态或全表汇总（live / zombies / 各状态计数）。zombies=干完没回收。",
      parameters: { run_id: { type: "string", description: "可选；不填返回全表汇总" } },
      output: { schema: { type: "object", additionalProperties: true }, render: (_a, v) => [{ type: "text", text: JSON.stringify(v, null, 1) }] },
      isConcurrencySafe: () => true,
      async execute(args) {
        const r = await run(["status", ...(args.run_id ? [String(args.run_id)] : [])], 30000);
        return r.json || { error: r.text.slice(0, 300) };
      },
    }),
    "run-layer.run_status()",
  );

  ctx.tools.register(
    defineTool({
      name: "run_result",
      description: "取一次执行的结果。completed 但无结果文件 ⇒ exit_code 66（硬判据）；timeout 后结果才到 ⇒ late_result=true。",
      parameters: { run_id: { type: "string", description: "run_id" } },
      output: { schema: { type: "object", additionalProperties: true }, render: (_a, v) => [{ type: "text", text: JSON.stringify(v, null, 1) }] },
      isConcurrencySafe: () => true,
      async execute(args) {
        const r = await run(["result", String(args.run_id)], 30000);
        return { rc: r.rc, ...(r.json || { error: r.text.slice(0, 300) }) };
      },
    }),
    "run-layer.run_result()",
  );

  ctx.tools.register(
    defineTool({
      name: "run_reap",
      description: "回收已终态的 run（记 reaped_at）。不回收即僵尸：调度器看不见成果。",
      parameters: {},
      output: { schema: { type: "object", additionalProperties: true }, render: (_a, v) => [{ type: "text", text: JSON.stringify(v, null, 1) }] },
      isConcurrencySafe: () => false,
      async execute() {
        const r = await run(["reap", "--all"], 60000);
        return r.json || { error: r.text.slice(0, 300) };
      },
    }),
    "run-layer.run_reap()",
  );
}

export { apply, inject };  // 与 memory-mem0 完全同形：具名导出，无 default
